"""Team 98 R4. Offline unless explicitly requested AND approved on the local console."""
import json
import argparse, getpass, os, platform, shutil, sys, tempfile, uuid, zipfile, warnings
from pathlib import Path
from datetime import datetime, timezone
from src import dev12, evaluator, paired
from src.phase1 import KEY
from src.safety import redact
from src.validate_dataset import validate_records
from r4_core import (ROOT, BASE, OLD, PLANS, POLICY, MODEL, RESPONSE_MODEL, read, save,
                     require, sha, run, fingerprint, protocol, replay, generate, utc_now)
from r4_audit import (chain, family_results, rows, dev_approval, digest, labels_blob, inspect_r3, SOURCE)

RUNS=BASE/'runs'
PHRASES={'clean':'APPROVE R4 DEV12','recover':'APPROVE R4 RECOVERY','heldout':'APPROVE R4 HELDOUT36'}
SEAL='65ada49976a493d1a803a138eee89244091b157887fa49d8184dabdd0b23805a'
LOCK=BASE/'protocol/R4_LOCK.json'


def inventory(folder):
    return {p.relative_to(folder).as_posix():sha(p) for p in sorted(folder.rglob('*'))
            if p.is_file() and p!=folder/'SHA256SUMS.txt' and '__pycache__' not in p.parts}


def manifest(folder):
    with (folder/'SHA256SUMS.txt').open('x',encoding='utf-8',newline='\n') as f:
        for n,v in inventory(folder).items():
            f.write(v+'  '+n+'\n')


def hashes(path):
    lines=path.read_text(encoding='utf-8').splitlines()
    data={line[66:]:line[:64] for line in lines}
    require(lines and len(lines)==len(data) and all(len(x)>66 and x[64:66]=='  ' for x in lines),
            'Bad hash inventory')
    return data


def verify_manifest(folder,release=False):
    expected=hashes(folder/'SHA256SUMS.txt')
    if release:
        for n,h in expected.items():
            p=folder/n
            require(p.is_file() and sha(p)==h,'Release file missing or modified: '+n)
    else:
        require(expected==inventory(folder),'Run files missing, extra or changed')
    return len(expected)


def config(mode,out,sealed=None):
    cfg=dev12.get_config()
    cfg.pop('pricing_scenario',None)
    cfg.update(output_dir=str(out/'run'),ground_truth_path=str(out/'labels.approved.jsonl'))
    if mode=='heldout':
        cfg.update(split='heldout',episodes_path=str(sealed/'episodes.jsonl'))
    return cfg


def stable(cfg):
    return {k:v for k,v in cfg.items() if not k.endswith('_path') and k!='output_dir'}


def candidate():
    cfg=config('clean',BASE)
    spec,_=protocol(cfg)
    from src import compactor, extractor
    from src.aihubmix_client import PROBE
    return dict(version='Team98-R4.1',policy=POLICY,approval='required per invocation',
                settings=stable(cfg),protocol=spec,requests=PLANS,
                wrappers={p.name:sha(p) for p in sorted(ROOT.glob('r4*.py'))},
                scripts={p.name:sha(p) for p in sorted(BASE.glob('*.ps1'))},
                contracts={k:fingerprint(v) for k,v in dict(summary=compactor.SUMMARY_SCHEMA,
                    extraction=extractor.EXTRACTION_SCHEMA,decision=run.DECISION_SCHEMA,
                    probe=PROBE,summary_prompt=compactor.SUMMARY_PROMPT,
                    extraction_prompt=extractor.EXTRACTION_PROMPT,final_prompt=run.FINAL_PROMPT).items()},
                heldout_manifest=SEAL,r3_raw=SOURCE,dev_labels=digest(dev_approval()))


def check_release():
    require(sys.version_info>=(3,10),'Python 3.10+ required')
    require(sys.flags.optimize==0,'Do not disable assertions')
    n=verify_manifest(BASE,True)
    require(candidate()==read(LOCK),'Current code/config differs from R4 lock')
    require(inspect_r3()==read(BASE/'audit/R3_diagnostics.json'),'R3 forensic mismatch')
    print('OFFLINE PASS |',n,'files | 132 responses replayed | 48 rows checked | no API')


def sealed_files(folder):
    require(folder is not None and folder.is_dir(),'Local sealed directory required')
    anchor=BASE/'protocol/HELDOUT_SHA256SUMS.txt'
    require(sha(anchor)==SEAL and sha(folder/'SHA256SUMS.txt')==SEAL,'Seal mismatch')
    for name,h in hashes(anchor).items():
        p=folder/name
        require(p.is_file() and sha(p)==h,'Sealed file mismatch: '+name)


def approve(mode,binding):
    require(os.name=='nt' and sys.stdin.isatty(),'Paid execution needs an interactive Windows terminal')
    print('Team98 R4.1 |',mode,'|',MODEL,'| maximum new API calls:',PLANS[mode])
    print('Check local account and project spending room. No automatic retry or recharge.')
    if mode=='heldout':
        print('Approve the sealed GT fields, close clean DEV, freeze its protocol and authorize ONE held-out run.')
    elif mode=='recover':
        print('Exploratory only. Reuse 132 R3 calls under a documented parser deviation. Cannot release held-out.')
    else:
        print('One clean DEV12 only. Same approved labels. Freeze R4 summary adapter. No held-out.')
    print('Binding SHA-256:',fingerprint(binding))
    answer=input('To confirm scope and funds, type '+PHRASES[mode]+' (Enter cancels): ')
    require(answer==PHRASES[mode],'Cancelled before credentials or transport')
    return dict(statement=answer,source='interactive Windows console',timestamp=utc_now(),
                mode=mode,binding=binding,cap=PLANS[mode])


def get_key():
    if not os.environ.get(KEY,'').strip():
        with warnings.catch_warnings():
            warnings.simplefilter('error',getpass.GetPassWarning)
            os.environ[KEY]=getpass.getpass('AIHubMix API key (hidden): ').strip()
    require(len(os.environ[KEY].strip())>=5,'Missing API key')


def verify_complete(out,cfg,mode):
    directory=out/'run'
    raw=run.read_records(directory/'raw_outputs.jsonl')
    freeze=read(out/'freeze.json')
    owner=read(out/'owner.json')
    head=raw[0]
    require(owner['mode']==mode and owner['statement']==PHRASES[mode] and owner['cap']==PLANS[mode]
            and freeze['release']==owner['binding']['lock']==sha(LOCK) and owner['binding']['mode']==mode
            and owner['binding']['source']==sha(cfg['episodes_path'])
            and freeze['owner']==sha(out/'owner.json') and freeze['mode']==mode
            and freeze['policy']==POLICY and freeze['protocol']==protocol(cfg)[0]
            and head['freeze_sha256']==fingerprint(freeze) and head['r4_mode']==mode
            and stable(head['config'])==stable(cfg) and head['summary_policy']==POLICY,
            'Run binding changed')
    replay(raw,cfg,mode)
    calls=[r for r in raw if r['record_type']=='model_call']
    require(sum(c['origin']=='live' for c in calls)==PLANS[mode],'Wrong live count')
    if mode=='recover':
        prefix=[{k:v for k,v in c.items() if k!='origin'} for c in calls[:132]]
        require(prefix==[c for c in run.read_records(OLD/'run/raw_outputs.jsonl') if c['record_type']=='model_call'],
                'Recovery prefix changed')
    proof=read(directory/'evaluation_provenance.json')
    label=Path(cfg['ground_truth_path'])
    require(proof['raw_records_sha256']==fingerprint(raw) and proof['raw_outputs_saved_before_ground_truth_read']
            and proof['ground_truth_bytes_sha256']==sha(label)==freeze['label_bytes']==head['frozen_label_bytes_sha256']
            and proof['ground_truth_sha256']==freeze['labels']==head['frozen_label_sha256'],
            'Scoring provenance mismatch')
    require(read(out/'diagnostics.json')['intermediate']==chain(raw,run.read_records(label)),
            'Diagnostic drift')
    if mode!='heldout':
        require(label.read_bytes()==dev_approval(),'DEV labels drift')
    scores=run.read_records(directory/'evaluation.jsonl')
    require(len(scores)==len(head['episode_ids'])*4 and all(r['status']=='completed'
            and r['task_state_fidelity']==1 for r in scores)
            and paired.contrast(scores,head['episode_ids'])==read(directory/'paired_comparison.json'),
            'Coverage or common task mismatch')
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        shutil.copyfile(directory/'raw_outputs.jsonl',tmp/'raw_outputs.jsonl')
        evaluator.evaluate_run(tmp,label)
        for f in ('evaluation.jsonl','metrics.csv','condition_comparison.csv','call_usage.csv',
                  'paired_comparison.json','usage_summary.json'):
            parser=rows if f.endswith('.csv') else run.read_records if f.endswith('.jsonl') else read
            require(parser(tmp/f)==parser(directory/f),'Offline scoring drift '+f)
    return fingerprint(raw)


def clean_gate(dev):
    require(dev and dev.is_dir(),'Provide completed clean R4 DEV run directory')
    verify_manifest(dev)
    status=read(dev/'status.json')
    require(status['status']=='VERIFIED' and status['mode']=='clean' and status['new_calls']==195
            and status['lock']==sha(LOCK),'Need verified clean R4 DEV under this lock')
    raw_hash=verify_complete(dev,config('clean',dev),'clean')
    require(status['raw']==raw_hash,'DEV raw mismatch')
    return dict(dev_raw=raw_hash,dev_inventory=sha(dev/'SHA256SUMS.txt'))


def prepare(mode,out,owner,sealed=None):
    cfg=config(mode,out,sealed)
    binding=owner['binding']
    require(owner==read(out/'owner.json') and owner['statement']==PHRASES[mode] and
            binding['lock']==sha(LOCK) and binding['source']==sha(cfg['episodes_path'])
            and owner['mode']==binding['mode']==mode and owner['cap']==PLANS[mode],
            'Invalid owner binding')
    spec,eps=protocol(cfg)
    if mode=='heldout':
        require(binding['seal']==SEAL and binding['dev_raw'] and binding['dev_inventory'],'No DEV closure')
        sealed_files(sealed)
        draft=run.read_records(sealed/'ground_truth.jsonl')
        require(not validate_records(eps,draft,split='heldout',review_status='draft'),'Sealed GT invalid')
        blob=labels_blob(draft)
    else:
        blob=dev_approval()
    gt=[json.loads(line) for line in blob.splitlines()]
    require(not validate_records(eps,gt,split=cfg['split'],review_status='approved'),'Invalid approved projection')
    with Path(cfg['ground_truth_path']).open('xb') as f:
        f.write(blob)
    freeze=dict(protocol=spec,policy=POLICY,owner=sha(out/'owner.json'),mode=mode,
                label_bytes=digest(blob),labels=fingerprint(gt),release=sha(LOCK))
    save(out/'freeze.json',freeze)
    return cfg,freeze


def analyze(out,cfg,mode,sealed):
    d=out/'run'
    scored,_=evaluator.evaluate_run(d,cfg['ground_truth_path'])
    records=run.read_records(d/'raw_outputs.jsonl')
    calls=[c for c in records if c['record_type']=='model_call']
    origins={}
    for origin in ('live','R3'):
        group=[c for c in calls if c['origin']==origin]
        tokens=[c.get('total_tokens') for c in group]
        origins[origin]=dict(calls=len(group),tokens=sum(tokens) if all(type(t)==int for t in tokens) else None)
    anomalies=[{k:r.get(k) for k in ('episode_id','condition','status','diagnostic_flags','failure_stage',
               'failure_kind','action_compliant','events_exact_match','states_exact_match','resolver_match_given_correct_events')}
               for r in scored if r['status']!='completed' or r['diagnostic_flags'] or r['action_compliant']!=1]
    save(out/'diagnostics.json',dict(mode=mode,usage_by_origin=origins,rows=anomalies,
         intermediate=chain(records,run.read_records(cfg['ground_truth_path'])),
         deviations=[r for r in records if r['record_type']=='summary_deviation'],
         rejected=[r for r in records if r['record_type']=='extraction_turn' and r['rejected']],
         schema_failures=[i for i,c in enumerate(calls,1) if c.get('schema_valid') is False]))
    if mode=='heldout':
        sealed_files(sealed)
        save(out/'families.json',family_results(read(d/'paired_comparison.json'),sealed/'coverage_matrix.csv'))
    return sum(r['status']=='completed' for r in scored)


def pack(out):
    archive=out.with_suffix('.zip')
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for p in sorted(out.rglob('*')):
            if p.is_file():
                z.write(p,p.relative_to(out).as_posix())
    with zipfile.ZipFile(archive) as z:
        require(z.testzip() is None,'Collection CRC failure')
    print('Results:',archive)


def execute(mode,dev=None,sealed=None):
    binding=dict(mode=mode,lock=sha(LOCK),source=sha(BASE/'data/development/episodes.jsonl'))
    if mode=='heldout':
        binding.update(clean_gate(dev))
        require(sealed and sha(sealed/'SHA256SUMS.txt')==SEAL,'Need original local seal')
        binding.update(seal=SEAL,source=hashes(BASE/'protocol/HELDOUT_SHA256SUMS.txt')['episodes.jsonl'])
    owner=approve(mode,binding)
    out=RUNS/(mode+'_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8])
    out.mkdir(parents=True,exist_ok=False)
    save(out/'owner.json',owner)
    status=dict(mode=mode,status='FAILED',lock=sha(LOCK),started=utc_now(),
                python=platform.python_version(),platform=platform.system(),stage='freeze')
    try:
        cfg,freeze=prepare(mode,out,owner,sealed)
        status['stage']='credentials'
        get_key()
        require(candidate()==read(LOCK) and binding['lock']==sha(LOCK),'Changed during approval')
        if mode=='heldout':
            require(clean_gate(dev)['dev_raw']==binding['dev_raw'],'DEV changed')
            sealed_files(sealed)
        status['stage']='generation'
        status['generation']=generate(cfg,mode,freeze)
        status['stage']='evaluation'
        status['decisions']=analyze(out,cfg,mode,sealed)
        if status['generation']=='completed':
            status['stage']='verification'
            status['raw']=verify_complete(out,cfg,mode)
            status['status']='VERIFIED'
        else:
            status['status']='INCOMPLETE'
    except (Exception,KeyboardInterrupt) as exc:
        status['error']=redact(type(exc).__name__+' '+str(exc))[:600]
    finally:
        raw=out/'run/raw_outputs.jsonl'
        if raw.exists():
            try:
                status['new_calls']=sum(r.get('origin')=='live' for r in run.read_records(raw))
            except ValueError:
                status['new_calls']=None
        status['ended']=utc_now()
        save(out/'status.json',status)
        manifest(out)
        verify_manifest(out)
        print(status['status'],mode,'new calls',status.get('new_calls'),'decisions',status.get('decisions'))
        print('Evidence:',out)
        if mode!='heldout':
            pack(out)
        if status.get('error'):
            print(status['error'])
    return 0 if status['status']=='VERIFIED' else 2


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=PLANS,default='clean')
    p.add_argument('--review-and-run',action='store_true')
    p.add_argument('--dev',type=Path)
    p.add_argument('--sealed',type=Path)
    args=p.parse_args()
    check_release()
    if not args.review_and_run:
        return 0
    return execute(args.mode,args.dev,args.sealed)


if __name__=='__main__':
    try:
        sys.exit(main())
    except (Exception,KeyboardInterrupt) as exc:
        print('STOP:',redact(str(exc)))
        sys.exit(2)
