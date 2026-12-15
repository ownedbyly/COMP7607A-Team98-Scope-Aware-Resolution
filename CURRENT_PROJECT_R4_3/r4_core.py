"""R4 transport boundary. The model-facing R3 builders and run_episode remain unchanged."""
import json
from collections import Counter
from pathlib import Path
from src import experiment_runner as run, dev12
from src.aihubmix_client import AIHubMixClient, PROBE
from src.compactor import SUMMARY_SCHEMA
from src.contract import check_content
from src.ollama_client import strict_json, fingerprint, ModelError, utc_now
from src.release import sha, require, frozen_profile
from src.phase1 import MODEL, RESPONSE_MODEL

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent
OLD = BASE/'evidence/R3'
POLICY = "R4.1-summary-envelope"  # Historical summary-envelope normalization label.
RUN_POLICY = "R4.2-summary-512-one-768-rescue-on-length"
PLANS = {"clean":195, "recover":63, "heldout":594}
MAX_ATTEMPTS = {"clean":195, "recover":63, "heldout":630}


def read(p):
    return strict_json(Path(p).read_text(encoding='utf-8'))


def save(p, obj):
    with Path(p).open('x', encoding='utf-8', newline='\n') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')


def summary_adapter(text):
    """Never infer, trim or rewrite the summary. Strict JSON rejects duplicate keys and NaN."""
    obj = strict_json(text)
    if not isinstance(obj,dict) or not isinstance(obj.get('summary'),str) or not obj['summary'].strip():
        raise ModelError('Invalid compacted summary')
    obj['summary'].encode('utf-8')
    if set(obj)=={'summary'}:
        return text, None
    if set(obj)!={'summary','type'} or obj['type']!='object':
        raise ModelError('Unknown summary envelope')
    result=json.dumps({'summary':obj['summary']},ensure_ascii=False)
    require(check_content(result,SUMMARY_SCHEMA),'Revalidation failed')
    return result, dict(policy=POLICY, removed={'type':'object'}, raw_schema_valid=False,
                        raw_text_sha256=fingerprint(text), canonical_text_sha256=fingerprint(result),
                        unchanged_summary_sha256=fingerprint(obj['summary']))


def check_call(c, payload, schema, key):
    require((c['stage'],c['episode_id'],c['condition'])==key and c['request']==payload
            and c['request_sha256']==fingerprint(payload) and c['schema_sha256']==fingerprint(schema),
            'Request, order or contract drift')
    choice=c['response']['choices'][0]
    body=choice['message']['content']
    require(c['provider']=='aihubmix' and c['attempted'] and c['http_status']==200
            and c['status']=='completed' and c['request']['model']==MODEL
            and c['actual_model']==c['response']['model']==RESPONSE_MODEL
            and c['finish_reason']==choice['finish_reason']=='stop'
            and c['schema_valid'] is check_content(body,schema),'Response drift')
    u=c['response']['usage']
    require(all(type(u[k]) is int and u[k]>=0 and u[k]==c[k]==c['usage'][k]
                for k in ('prompt_tokens','completion_tokens','total_tokens'))
            and u['total_tokens']==u['prompt_tokens']+u['completion_tokens'],'Usage mismatch')
    return body


def normalize(text,stage,eid,write):
    if stage=='compaction':
        text,deviation=summary_adapter(text)
        if deviation:
            write(dict(record_type='summary_deviation',episode_id=eid,**deviation))
    return text


def check_truncated_summary(c, payload, schema, key):
    """Validate a recorded HTTP-200 summary length stop before its single rescue."""
    require((c['stage'],c['episode_id'],c['condition'])==key and c['request']==payload
            and c['request_sha256']==fingerprint(payload) and c['schema_sha256']==fingerprint(schema),
            'Truncated summary request drift')
    choice=c['response']['choices'][0]
    usage=c['response']['usage']
    require(c['provider']=='aihubmix' and c['attempted'] is True and c['http_status']==200
            and c['status']=='failed' and c.get('error_code')=='TRUNCATED'
            and c.get('finish_reason')==choice.get('finish_reason')=='length'
            and c.get('actual_model')==c['response'].get('model')==RESPONSE_MODEL
            and c['request']['model']==MODEL
            and all(type(usage[k]) is int and usage[k]>=0 and usage[k]==c.get(k)==c['usage'][k]
                    for k in ('prompt_tokens','completion_tokens','total_tokens'))
            and usage['total_tokens']==usage['prompt_tokens']+usage['completion_tokens']
            and usage['completion_tokens']<=payload['max_tokens'],
            'Invalid recorded summary length stop')


class Replay(dev12.RecordedCalls):
    """Reconstruct model requests and compare every downstream record, including simulator receipts."""
    def __init__(self,cfg,records,mode):
        super().__init__(cfg,records)
        self.mode=mode
        self.n=0

    def chat(self,messages,schema,stage,episode_id=None,condition=None,num_predict=None):
        c=self.take('model_call')
        self.n+=1
        payload=self.codec._payload(messages,schema,stage,num_predict)
        key=(stage,episode_id,condition)
        if self.mode=='heldout' and stage=='compaction' and c.get('error_code')=='TRUNCATED':
            require(payload['max_tokens']==512 and c.get('origin')=='live',
                    'Summary rescue was not triggered by the frozen 512-token policy')
            check_truncated_summary(c,payload,schema,key)
            rescue=self.take('model_call')
            rescue_payload=self.codec._payload(messages,schema,stage,768)
            body=check_call(rescue,rescue_payload,schema,key)
            require(rescue.get('origin')=='live','Summary rescue lineage mismatch')
        else:
            body=check_call(c,payload,schema,key)
            if self.mode=='original':
                return body
            origin='R3' if self.mode=='recover' and self.n<=132 else 'live'
            require(c.get('origin')==origin,'Wrong request lineage')
        require(stage=='compaction' or c.get('schema_valid') is True,'Non-summary schema failure')
        return normalize(body,stage,episode_id,self.write)


def protocol(cfg):
    frozen_profile(cfg)
    eps, selected=run.select_episodes(cfg,'full')
    spec=run.protocol(cfg,eps,selected)
    held=cfg['split']=='heldout'
    ids=[f'HLD-{i:03d}' for i in range(1,37)] if held else dev12.IDS
    users=sum(t['role']=='user' and t['kind']=='message' for e in selected for t in run.source_history(e))
    require(spec['episode_ids']==ids and len(eps)==len(ids) and users==(413 if held else 134),
            'Invalid source, order or call plan')
    return spec,selected


def replay(records,cfg,mode):
    spec,eps=protocol(cfg)
    s=Replay(cfg,records,mode)
    head=s.take('run_manifest')
    require(head['mode']=='full' and head['ground_truth_accessed'] is False,'Invalid manifest')
    for k,v in spec.items():
        if mode=='original' and k=='implementation_sha256':
            require(all(head[k][n]==h for n,h in v.items() if n in head[k]),'R3 source drift')
        else:
            require(head[k]==v,'Protocol drift '+k)
    result=s.chat([{'role':'user','content':'Return exactly {"ok":true}.'}],PROBE,'preflight',
                  num_predict=cfg['preflight_max_tokens'])
    probe=s.take('preflight')
    require(probe['status']=='passed' and probe['actual_model']==RESPONSE_MODEL and
            probe['checks'][0]['content']==result and strict_json(result)=={'ok':True},'Preflight mismatch')
    for index,ep in enumerate(eps):
        if not run.run_episode(s,ep,s):
            require(mode=='original' and index==8,'Incomplete replay')
            for tail in eps[index+1:]:
                for condition in run.CONDITIONS:
                    s.write(run.unrun_record(tail['episode_id'],condition,'Stopped after pipeline failure in DEV-009'))
            break
    status='incomplete' if mode=='original' else 'completed'
    require(s.take('generation_finished')['status']==status and next(s.stream,None) is None,'Bad tail')
    calls=[x for x in records if x['record_type']=='model_call']
    counts=Counter(x['stage'] for x in calls)
    if mode=='heldout':
        rescues=[x for x in calls if x['stage']=='compaction' and x.get('error_code')=='TRUNCATED']
        require(len(rescues)<=36 and all(x.get('request',{}).get('max_tokens')==512 for x in rescues),
                'Summary rescue count or trigger mismatch')
        expected=dict(preflight=1,compaction=36+len(rescues),extraction=413,final_decision=144)
        require(counts==expected and len(calls)==594+len(rescues), 'Held-out count drift')
        require(all(x.get('status')=='completed' or x in rescues for x in calls),
                'Unexpected failed Held-out call')
    else:
        n=12
        expected=(9,89,33) if mode=='original' else (n,134,n*4)
        require(counts==dict(zip(('preflight','compaction','extraction','final_decision'),(1,*expected))),
                'Count drift')
    return dict(counts)


class Boundary:
    """Physical calls are capped. A recovery replays exactly the authenticated prefix in order."""
    def __init__(self,cfg,store,mode):
        self.config=cfg
        self.store=store
        self.client=AIHubMixClient(cfg,self.log)
        self.limit=MAX_ATTEMPTS[mode]
        self.mode=mode
        self.n=0
        self.prefix=[]
        if mode=='recover':
            old=run.read_records(OLD/'run/raw_outputs.jsonl')
            replay(old,dev12.get_config(),'original')
            self.prefix=[c for c in old if c['record_type']=='model_call']
            self.original_probe=next(c for c in old if c['record_type']=='preflight')

    @property
    def last_error_code(self):
        return self.client.last_error_code

    def log(self,c):
        self.store.write(dict(c,origin='live'))
        print(f'New requests {self.n}/{self.limit}',c['stage'],c['episode_id'] or '',flush=True)

    def reserve(self):
        require(self.n<self.limit,'Approved request cap reached')
        self.n+=1

    def probe(self):
        if self.prefix:
            self.chat([{'role':'user','content':'Return exactly {"ok":true}.'}],PROBE,'preflight',
                      num_predict=self.config['preflight_max_tokens'])
            return self.original_probe
        self.reserve()
        return self.client.preflight()

    def chat(self,messages,schema,stage,episode_id=None,condition=None,num_predict=None):
        if self.prefix:
            c=self.prefix.pop(0)
            text=check_call(c,self.client._payload(messages,schema,stage,num_predict),schema,
                            (stage,episode_id,condition))
            self.store.write(dict(c,origin='R3'))
        else:
            self.reserve()
            try:
                text=self.client.chat(messages,schema,stage,episode_id,condition,num_predict)
            except ModelError:
                if not (self.mode=='heldout' and stage=='compaction' and num_predict==512
                        and self.client.last_error_code=='TRUNCATED'):
                    raise
                # Exactly one predeclared rescue. A second length stop is terminal.
                self.reserve()
                text=self.client.chat(messages,schema,stage,episode_id,condition,768)
        return normalize(text,stage,episode_id,self.store.write)


def generate(cfg,mode,freeze):
    """Only the dialogue path and hashes reach generation. No evaluation or label reader here."""
    spec,eps=protocol(cfg)
    require(freeze['protocol']==spec and mode==freeze['mode'] and freeze['policy']==RUN_POLICY
            and (mode=='heldout')==(spec['split']=='heldout'),'Generation freeze mismatch')
    folder=Path(cfg['output_dir']).parent
    require(freeze==read(folder/'freeze.json') and sha(folder/'owner.json')==freeze['owner']
            and freeze['release']==sha(BASE/'protocol/R4_3_LOCK.json')
            and read(folder/'owner.json')['binding']['source']==sha(cfg['episodes_path']),
            'Owner, lock or source changed before generation')
    store=run.RunStore(cfg['output_dir'])
    try:
        store.write(dict(record_type='run_manifest',created_at=utc_now(),mode='full',r4_mode=mode,
                         config=cfg,**spec,ground_truth_accessed=False,freeze_sha256=fingerprint(freeze),
                         frozen_label_sha256=freeze['labels'],frozen_label_bytes_sha256=freeze['label_bytes'],
                         summary_policy=RUN_POLICY))
        client=Boundary(cfg,store,mode)
        probe=client.probe()
        store.write(probe)
        save(store.directory/'preflight.json',probe)
        status='completed' if probe['status']=='passed' else 'blocked'
        reason=probe.get('blocker','Preflight blocked')
        for ep in eps:
            if status!='completed':
                for cond in run.CONDITIONS:
                    store.write(run.unrun_record(ep['episode_id'],cond,reason))
            elif not run.run_episode(client,ep,store):
                status='incomplete'
                reason='Stopped after pipeline failure in '+ep['episode_id']
        store.write(dict(record_type='generation_finished',status=status,finished_at=utc_now()))
        store.log('Generation closed: '+status)
    finally:
        store.close()
    return status
