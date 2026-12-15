"""Development-only recovery. Run via RUN_R4_2.ps1. Standard library, Python >=3.10."""
import sys, os, json, ssl, time, zipfile, hashlib, http.client, uuid, tempfile, getpass, warnings
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
D=Path(__file__).resolve().parent
O=D/'original'
sys.path.insert(0,str(O/'CURRENT_PROJECT'))
import r4_core as c, r4, r4_audit
from src import evaluator, paired
from src.aihubmix_client import http_category
from src.ollama_client import strict_json as parse, fingerprint as fp, utc_now
from src.release import require as check, sha
from src.safety import redact
run=c.run
CLEAN='runs/clean_20261215T100228Z_f87bd66d.zip'
CONT='runs/continuation_20261215T110749Z_c3b63fef.zip'
DIAG='diagnostics/R4_DIAGNOSTICS_FIXED_20261215_184558.zip'
PINS={CLEAN:'19707439a55b05e621d9da22a66a062bad303bafc5a8433e0dac426ae0e3674a',
 CONT:'cfc9154eef53e3f42aca4d85bf32f2f7e7bd22556b645419500c2f7e74d31880',
 DIAG:'9457e2164a0f7ddd9f62fde7aa8cdb5bdaf5e0fc37d3c584dba9b4cccbd88062',
 'SHA256SUMS.txt':'d8fb134fb0242de7e539e1f0db39d306d26018c2ffae6240200ab05fe09ac0d0',
 'PATCH_SHA256SUMS.txt':'a187ee4c34999d43c34e1f84ef09e373e5abc23e12ab7b8b92b77c85f8448267'}
REV='R4.2 DEV continuation | 512 summary, one 768 rescue only after length | no held-out gate'
def digest(data): return hashlib.sha256(data).hexdigest()
def packed(x): return json.dumps(x,ensure_ascii=True,allow_nan=False,separators=(',',':')).encode()
def install(p,data,replace=False):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,delete=False,suffix='.pending') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if replace: os.replace(f.name,p)
    else:
        check(not p.exists(),'Immutable file exists')
        os.rename(f.name,p) # Windows refuses replacement
def put(p,x):
    install(p,packed(dict(data=x,sha256=digest(packed(x)))))
def get(p):
    v=parse(p.read_bytes().decode())
    check(v['sha256']==digest(packed(v['data'])),'Checkpoint damaged')
    return v['data']
def archive(n):
    with zipfile.ZipFile(O/n) as z:
        files={s:z.read(s) for s in z.namelist()}
        lines=files.pop('SHA256SUMS.txt').decode().splitlines()
        check(len(lines)==len(files)==len(z.namelist())-1 and
              {l[66:]:l[:64] for l in lines}=={k:digest(v) for k,v in files.items()},'Source inventory')
        return files
def lines(b): return [parse(x.decode()) for x in b.splitlines()]
def calls(a): return [x for x in a if x['record_type']=='model_call']
def source():
    for n,h in PINS.items(): check(sha(O/n)==h,'Changed '+n)
    for m in ('SHA256SUMS.txt','PATCH_SHA256SUMS.txt'):
        for n,h in r4.hashes(O/m).items(): check(sha(O/n)==h,'Source drift '+n)
    check(r4.candidate()==c.read(r4.LOCK),'Frozen protocol differs')
    a,b=archive(CLEAN),archive(CONT)
    check(b['source_incomplete_run.zip']==(O/CLEAN).read_bytes(),'Clean parent mismatch')
    key='run/raw_outputs.jsonl'
    clean=lines(a[key])
    history=lines(b[key])
    x,y=calls(clean),calls(history)
    lineage=parse(b['recovery_lineage.json'].decode())
    check(len(x)==117 and len(y)==165 and x[:-1]==y[:116] and x[-1]['error_code']=='TRANSPORT'
          and x[-1]['episode_id']=='DEV-008' and x[-1]['request']==y[116]['request']
          and lineage['source_raw_sha256']==digest(a[key]) and lineage['source_raw_records_fingerprint']==fp(clean)
          and lineage['same_r4_lock_sha256']==sha(r4.LOCK),'Broken recovery lineage')
    cfg=r4.config('clean',O)
    spec,eps=c.protocol(cfg)
    check(all(history[0][k]==v for k,v in spec.items()) and r4.stable(history[0]['config'])==r4.stable(cfg)
          and digest(b['labels.approved.jsonl'])==c.read(r4.LOCK)['dev_labels']
          and fp(parse(b['freeze.json'].decode()))==history[0]['freeze_sha256'],'Freeze drift')
    fail=y[-1]
    check(fail['episode_id']=='DEV-011' and fail['stage']=='compaction' and fail['error_code']=='TRUNCATED'
          and fail['finish_reason']==fail['response']['choices'][0]['finish_reason']=='length'
          and fail['actual_model']==c.RESPONSE_MODEL and fail['completion_tokens']==512,'Unexpected failure')
    return cfg,eps,history,b['labels.approved.jsonl']
def slots(e):
    i=e['episode_id']
    return [i+'-C1',i+'-summary',i+'-C2']+[i+'-turn'+str(t['turn_id']) for t in run.source_history(e)
        if t['role']=='user' and t['kind']=='message']+[i+'-C3',i+'-C4']
def retry_delay(v):
    try: return max(0,int(v))
    except (ValueError,TypeError):
        try: return max(0,int((parsedate_to_datetime(v)-datetime.now(timezone.utc)).total_seconds())+1)
        except Exception: return 0

def transmit(payload,key):
    """Never resend a POST of unknown disposition. Connect separately to identify safe retries."""
    conn=http.client.HTTPSConnection('aihubmix.com',timeout=180,context=ssl.create_default_context())
    sent=False
    try:
        conn.connect()
        sent=True
        conn.request('POST','/v1/chat/completions',body=json.dumps(payload,ensure_ascii=False).encode(),
                     headers={'Authorization':'Bearer '+key,'Content-Type':'application/json','Accept':'application/json'})
        with conn.getresponse() as r:
            body=r.read()
            if key.encode() in body: return dict(code='REFLECTED_SECRET')
            text=body.decode('utf-8-sig','replace')
            if r.status!=200:
                code=http_category(r.status,text)
                if r.status==429 and any(s in text.lower() for s in ('insufficient_quota','quota exceeded','insufficient balance','insufficient user quota','????')):
                    code='BILLING'
                return dict(code=code,http=r.status,detail=redact(text[:1600]),delay=retry_delay(r.getheader('Retry-After')))
            try: body.decode('utf-8-sig')
            except UnicodeError: return dict(code='BAD_UTF8',hex_body=body.hex())
            return dict(code='REPLY',http=200,body=text,request_id=r.getheader('x-request-id'))
    except ssl.SSLCertVerificationError: return dict(code='CERTIFICATE')
    except (OSError,http.client.HTTPException) as exc:
        return dict(code='UNKNOWN_POST' if sent else 'CONNECT',failure=type(exc).__name__)
    finally: conn.close()

def interpret(wire,payload,schema,stage,eid,cond):
    code=wire['code']
    if code!='REPLY': return code,None
    try: obj=parse(wire['body'])
    except (ValueError,RecursionError): return 'RESPONSE_JSON',None
    if not isinstance(obj,dict) or obj.get('error'): return 'PROVIDER_ERROR',None
    if obj.get('model')!=c.RESPONSE_MODEL: return 'MODEL_ID',None
    try:
        choices=obj['choices']
        if not isinstance(choices,list) or len(choices)!=1: return 'ENVELOPE',None
        choice=choices[0]
        reason=choice['finish_reason']
        if reason=='length': return 'TRUNCATED',None
        msg=choice['message']
        if reason!='stop' or msg.get('refusal') or msg.get('tool_calls') or msg.get('function_call'):
            return 'ENVELOPE',None
        body=msg['content']
        if not isinstance(body,str): return 'ENVELOPE',None
        u=obj['usage']
        rec=dict(record_type='model_call',stage=stage,episode_id=eid,condition=cond,provider='aihubmix',
                 origin='R4.2',request=payload,request_sha256=fp(payload),schema_sha256=fp(schema),
                 response=obj,actual_model=obj['model'],response_id=obj.get('id'),request_id=wire.get('request_id'),
                 usage=u,http_status=200,status='completed',attempted=True,finish_reason=reason,
                 started_at=wire.get('started_at'),latency_seconds=wire.get('seconds',0),
                 **{k:u[k] for k in ('prompt_tokens','completion_tokens','total_tokens')})
        if u['completion_tokens']>payload['max_tokens']: return 'USAGE',None
        rec['schema_valid']=c.check_content(body,schema)
        c.check_call(rec,payload,schema,(stage,eid,cond))
    except (KeyError,ValueError,TypeError,AttributeError,RecursionError): return 'ENVELOPE',None
    if not rec['schema_valid']:
        try: parse(body)
        except (ValueError,RecursionError): code='INVALID_JSON'
        else: code='SCHEMA'
        if stage=='compaction':
            try: c.summary_adapter(body)
            except (ValueError,RuntimeError): return code,None
        elif stage!='final_decision': return code,None
        else: return code+'_SCORED_ZERO',rec
    if stage=='compaction':
        try: c.summary_adapter(body)
        except (ValueError,RuntimeError): return 'SUMMARY_SCHEMA',None
    return 'OK',rec

TRANSIENT={'CONNECT','TIMEOUT','RATE_OR_QUOTA','PROVIDER_5XX'}
FATAL={'MODEL_ID','AUTHENTICATION','FORBIDDEN','BILLING','MODEL_PERMISSION_DENIED','CERTIFICATE','NOT_FOUND','REFLECTED_SECRET'}
class Integrity(Exception): pass
class Ledger:
    def __init__(self,path,secret=None,limit=0,send=transmit,sleep=time.sleep,approval=None):
        self.path=path
        self.secret,self.limit,self.send,self.sleep=secret,limit,send,sleep
        self.approval=approval
        self.n=0
        self.used=set()
        self.outcomes={}
        self.stop=False
    def transact(self,slot,payload,schema,stage,eid,cond):
        attempts=0
        folder=self.path/slot
        index=0
        while True:
            index+=1
            p=folder/f'{index:04}.intent'
            q=p.with_suffix('.reply')
            identity=dict(slot=slot,payload=payload,schema=fp(schema),stage=stage,episode=eid,condition=cond)
            fresh=not p.exists()
            if fresh:
                if q.exists(): raise Integrity('Orphan response')
                if not self.secret or self.stop or self.n>=self.limit: return 'PENDING',None
                self.n+=1
                print(f'[{self.n}/{self.limit}] {slot} max_tokens={payload["max_tokens"]}',flush=True)
                start=time.monotonic()
                put(p,dict(request=identity,approval=self.approval,started_at=utc_now()))
                wire=self.send(payload,self.secret)
                wire.update(seconds=time.monotonic()-start,started_at=get(p)['started_at'],intent_sha256=sha(p))
                put(q,wire)
            if get(p)['request']!=identity: raise Integrity('Request drift '+slot)
            self.used.add(p)
            if not q.exists():
                self.outcomes[str(p.relative_to(self.path))]='UNKNOWN_POST'
                return 'UNKNOWN_POST',None
            self.used.add(q)
            wire=get(q)
            if wire['intent_sha256']!=sha(p): raise Integrity('Reply binding')
            code,rec=interpret(wire,payload,schema,stage,eid,cond)
            self.outcomes[str(p.relative_to(self.path))]=code
            if fresh: print('  '+code,flush=True)
            if code in FATAL and fresh: self.stop=True
            if rec: return code,rec
            if code=='TRUNCATED' and stage=='compaction' and payload['max_tokens']==512:
                payload=dict(payload,max_tokens=768)
                attempts=0
                continue
            if code in TRANSIENT or code in {'AUTHENTICATION','BILLING','FORBIDDEN','CERTIFICATE','MODEL_PERMISSION_DENIED'}:
                if fresh:
                    attempts+=1
                    wait=max(2**attempts,wire.get('delay',0))
                    if attempts>=3 or code not in TRANSIENT or wait>60: return code,None
                    self.sleep(wait)
                continue
            return code,None

class Session:
    last_error_code=None
    def __init__(self,source_data,ledger):
        self.config,self.eps,hist,self.labels=source_data
        self.codec=c.AIHubMixClient(self.config)
        self.hist=hist
        self.ledger=ledger
        self.plan=['probe']+sum([slots(e) for e in self.eps],[])
        check(len(set(self.plan))==len(self.plan)==195,'Invalid slot map')
        self.cache=dict(zip(self.plan,calls(hist)[:-1]))
        self.rows=[dict(hist[0],r4_mode='continuation-4.2',revision=REV,parent_hashes=PINS,
                       parent_manifest_sha256=fp(hist[0]),created_at=utc_now())]
        self.done=set()
        self.failed={}
    def write(self,row):
        # Replay wall time is not measured experiment latency.
        if row['record_type'] in ('resolved_states','condition_result'):
            for k in ('condition_stage_latency_seconds','latency_seconds'):
                if k in row:
                    row[k]=next((x[k] for x in self.hist if x['record_type']==row['record_type']
                      and x['episode_id']==row['episode_id'] and x.get('condition')==row.get('condition') and k in x),None)
        self.rows.append(row)
    def log(self,msg): pass
    def chat(self,messages,schema,stage,episode_id=None,condition=None,num_predict=None):
        self.last_error_code=None
        payload=self.codec._payload(messages,schema,stage,num_predict)
        slot=next(self.order)
        key=(stage,episode_id,condition)
        if slot in self.cache:
            rec=self.cache[slot]
            body=c.check_call(rec,payload,schema,key)
            check(rec['schema_valid'] is True,'Invalid historical answer')
        else:
            if slot=='DEV-011-summary':
                check(payload==calls(self.hist)[-1]['request'],'DEV-011 request drift')
                payload=dict(payload,max_tokens=768)
            code,rec=self.ledger.transact(slot,payload,schema,*key)
            if not rec:
                self.last_error_code=code
                self.failed[slot]=code
                raise c.ModelError(code)
            check(rec['request']==payload or (stage=='compaction' and rec['request']==dict(payload,max_tokens=768)),
                  'Unexpected budget')
            body=c.check_call(rec,rec['request'],schema,key)
        self.write(rec)
        self.done.add(slot)
        return c.normalize(body,stage,episode_id,self.write)
    def generate(self):
        self.order=iter(['probe'])
        answer=self.chat([{'role':'user','content':'Return exactly {"ok":true}.'}],c.PROBE,'preflight',num_predict=128)
        check(parse(answer)=={'ok':True} and self.hist[2]['checks'][0]['content']==answer,'Historical probe')
        self.write(self.hist[2])
        for ep in self.eps:
            self.order=iter(slots(ep))
            run.run_episode(self,ep,self)
        if not self.ledger.used:
            # Before authorization retain the original failure and not-run statuses.
            self.rows[1:]=[x for x in self.hist[1:-1] if x['record_type']!='model_call' or x['status']=='completed']
        check(set(self.cache)<=self.done,'Historical replay incomplete')
        def stable(row):
            return {k:v for k,v in row.items() if k not in ('condition_stage_latency_seconds','latency_seconds')}
        for new,old in zip(self.rows[1:],self.hist[1:]):
            if old['record_type']=='model_call' and old['status']=='failed': break
            check(stable(new)==stable(old),'Derived evidence mismatch '+old['record_type'])
        expected={p for p in self.ledger.path.glob('*/*') if p.suffix in ('.intent','.reply')}
        check(self.ledger.used==expected,'Unused or orphan checkpoint')
        self.missing=[s for s in self.plan if s not in self.done]
        results=[x for x in self.rows if x['record_type']=='condition_result']
        check([(x['episode_id'],x['condition']) for x in results]==[(e['episode_id'],q) for e in self.eps for q in run.CONDITIONS],'Condition grid')
        self.count=sum(x['status']=='completed' for x in results)
        self.full=self.count==48 and not self.missing and all(x['parsed_action']['interface_valid'] for x in results)
        self.write(dict(record_type='generation_finished',status='completed' if self.full else 'incomplete',finished_at=utc_now()))
        return self
    def evaluate(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            (folder/'raw_outputs.jsonl').write_bytes(b''.join(packed(x)+b'\n' for x in self.rows))
            (folder/'labels.approved.jsonl').write_bytes(self.labels)
            self.scores,_=evaluator.evaluate_run(folder,folder/'labels.approved.jsonl')
            self.pairs=paired.contrast(self.scores,self.rows[0]['episode_ids'])
            self.chain=r4_audit.chain(self.rows,lines(self.labels))
            self.evidence={n:(folder/n).read_bytes() for n in ('raw_outputs.jsonl','metrics.csv','evaluation.jsonl','evaluation_provenance.json','paired_comparison.json')}
            check(self.pairs==c.read(folder/'paired_comparison.json'),'Paired scoring')
            check(len(self.scores)==48 and sum(r['action_compliant'] is not None for r in self.scores)==self.count,'Scoring coverage')
            return self

def estimate(s):
    hist=calls(s.hist)[:-1]
    kind=lambda slot:'compaction' if slot.endswith('summary') else 'extraction' if '-turn' in slot else 'final_decision'
    counts=Counter(map(kind,s.missing))
    inp=out=0
    for k,n in counts.items():
        g=[x for x in hist if x['stage']==k]
        inp+=round(n*sum(x['prompt_tokens'] for x in g)/len(g))
        out+=round(n*sum(x['completion_tokens'] for x in g)/len(g))
    # A budget scenario, not a provider-guaranteed cap. Two extra transport attempts per logical POST.
    limit=(len(s.missing)+int('DEV-012-summary' in s.missing))*3
    print(REV,'\n',c.MODEL,'->',c.RESPONSE_MODEL)
    print('Validated',len(s.done),'of 195. Decisions',s.count,'/48. Missing:',dict(counts))
    for e in s.eps:
        todo=[v for v in slots(e) if v in s.missing]
        if todo: print(' '.join(todo))
    print('Estimated input/output',inp,out,'tokens. USD %.4f at $0.31 / $1.24 per million.'%((inp*.31+out*1.24)/1e6))
    print('Maximum attempts',limit,'including retries. Stress scenario USD %.3f (4000 input + 1800 output per attempt).'%(limit*(4000*.31+1800*1.24)/1e6))
    print('Estimates only. Check account rates. No retry on uncertain POST. This is a revised development run.')
    if s.failed: print('First gaps:',s.failed)
    return limit


J=D/'journal'
def verify_code():
    manifest=r4.hashes(D/'CODE.sha256')
    check(set(manifest)=={'RUN_R4_2.ps1','resume.py','publish.py','test_recovery.py'} and
          all(sha(D/n)==h for n,h in manifest.items()),'Changed recovery code')
    return sha(D/'CODE.sha256')

def publish(s):
    from publish import render
    paper,hand=render(s)
    profile=[]
    for e in s.eps:
        t=run.source_history(e)
        g=[x for x in calls(s.hist) if x['episode_id']==e['episode_id']]
        profile.append(dict(episode=e['episode_id'],user_turns=len(slots(e))-5,history_turns=len(t),
            draft_chars=len(run.task_state_from_history(t,run.final_request(e))['body']),
            observed_max={k:max((x['completion_tokens'] for x in g if x['stage']==k),default=None)
                for k in ('compaction','extraction','final_decision')}))
    state=dict(revision=REV,source_hashes=PINS,code=verify_code(),verified_complete=s.full,
        decisions=s.count,slots=s.plan,accepted=[k for k in s.plan if k in s.done],missing=s.missing,
        attempts=s.ledger.outcomes,blocked=s.failed,source_profile=profile,chain=s.chain,
        source_failure='DEV-011-summary length 512',heldout_accessed=False)
    s.evidence['status.json']=json.dumps(state,ensure_ascii=False,indent=2).encode()
    for name,buf in s.evidence.items(): install(D/'results'/name,buf,True)
    install(D/'reports/Final_Report.md',paper.encode(),True)
    install(D/'HANDOFF_CN.md',hand.encode(),True)
    if not J.exists(): J.mkdir()
    names=list(r4.hashes(D/'CODE.sha256'))+['CODE.sha256','reports/Final_Report.md','HANDOFF_CN.md']
    names+=['results/'+n for n in s.evidence]
    names+=['original/'+n for n in list(PINS)+list(r4.hashes(O/'SHA256SUMS.txt'))+list(r4.hashes(O/'PATCH_SHA256SUMS.txt'))]
    names+=[p.relative_to(D).as_posix() for p in s.ledger.used]+[p.relative_to(D).as_posix() for p in J.glob('*.approval')]
    names=sorted(names)
    manifest=''.join(sha(D/n)+'  '+n+'\n' for n in names)
    install(D/'PACKAGE.sha256',manifest.encode(),True)
    dest=D.parent/('Team98_R4_2_'+str(s.count)+'of48_'+uuid.uuid4().hex[:8]+'.zip')
    with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for n in names+['PACKAGE.sha256']: z.write(D/n,D.name+'/'+n)
    with zipfile.ZipFile(dest) as z:
        check(not z.testzip() and all(digest(z.read(D.name+'/'+n))==h for n,h in r4.hashes(D/'PACKAGE.sha256').items()),'Package verification')
    print('VERIFIED' if s.full else 'INCOMPLETE',s.count,'/48 | ZIP:',dest,flush=True)

def main():
    import subprocess,msvcrt
    os.environ.pop('AIHUBMIX_API_KEY',None)
    with (D/'.recovery.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        def phase(label):
            lock.write((utc_now()+' '+label+'\n').encode())
            lock.flush()
        phase('Checking')
        code=verify_code()
        if (D/'PACKAGE.sha256').exists():
            for name,h in r4.hashes(D/'PACKAGE.sha256').items():
                if name.startswith('journal/'): check(sha(D/name)==h,'Archived journal changed')
        src=source()
        r4.check_release()
        for directory,tests in [(O/'CURRENT_PROJECT',['discover','-s','tests']),(D,['test_recovery'])]:
            result=subprocess.run([sys.executable,'-B','-X','utf8','-m','unittest',*tests],
                              cwd=directory,capture_output=True)
            print(result.stderr.decode('utf8','replace')[-1500:],flush=True)
            check(result.returncode==0,'Offline regression failed')
        s=Session(src,Ledger(J)).generate()
        cap=estimate(s)
        if '--offline' not in sys.argv and s.missing and 'PENDING' in s.failed.values():
            phase('Console' if sys.stdin.isatty() else 'No interactive console')
            check(os.name=='nt' and sys.stdin.isatty(),'Requires a local interactive Windows console')
            phrase='YES'
            while True:
                answer=input('Approve this DEV recovery, budget and summary revision? Type YES or NO: ').strip().upper()
                if answer in ('YES','NO'): break
                print('Please type YES to approve or NO to cancel. Do not enter the key here.')
            if answer!='YES':
                phase('Cancelled')
                print('Cancelled. No new requests.')
                return
            phase('Approved; awaiting hidden input')
            while True:
                with warnings.catch_warnings():
                    warnings.simplefilter('error',getpass.GetPassWarning)
                    key=getpass.getpass('Local AIHubMix API key (hidden, right-click to paste, then Enter): ').strip()
                if key.isascii() and key.isprintable() and ' ' not in key and len(key)>=5: break
                phase('Input rejected before transmission')
                print('Empty or invalid input. Use right-click or Shift+Insert to paste only the key. Ctrl+C cancels.')
            phase('Checking approved sources')
            check(code==verify_code(),'Code changed')
            src=source()
            approval=dict(revision=REV,phrase=phrase,time=utc_now(),code=code,parents=PINS,missing=s.missing,limit=cap)
            tag=fp(approval)
            phase('Authorized')
            put(J/(tag+'.approval'),approval)
            live=Ledger(J,key,cap,approval=tag)
            try: Session(src,live).generate()
            finally:
                live.secret=None
                del key
            s=Session(source(),Ledger(J)).generate()
        publish(s.evaluate())
        phase('Published')

if __name__=='__main__':
    try: main()
    except (Exception,KeyboardInterrupt) as exc:
        with (D/'.recovery.lock').open('ab') as log:
            log.write((utc_now()+' stopped: '+type(exc).__name__+'\n').encode())
        raise

