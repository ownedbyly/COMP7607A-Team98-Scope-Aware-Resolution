"""Team 98 R4. Offline unless explicitly requested AND approved on the local console."""
import json
import argparse, getpass, os, platform, shutil, sys, tempfile, uuid, zipfile, warnings
from pathlib import Path
from datetime import datetime, timezone
from src import dev12, evaluator, evaluator_r43, paired
from src.phase1 import KEY
from src.safety import redact
from src.validate_dataset import validate_records
from r4_core import (ROOT, BASE, OLD, PLANS, MAX_ATTEMPTS, POLICY, RUN_POLICY, MODEL, RESPONSE_MODEL, read, save,
                     require, sha, run, fingerprint, protocol, replay, generate, utc_now)
from r4_audit import (chain, family_results, rows, dev_approval, digest, labels_blob, inspect_r3, SOURCE)
from r4_3_gate import verify_r42_archive, R42_ARCHIVE, R42_ARCHIVE_SHA256

RUNS=BASE/'runs'
PHRASES={'clean':'APPROVE R4 DEV12','recover':'APPROVE R4 RECOVERY','heldout':'APPROVE R4.3 HELDOUT36'}
SEAL='65ada49976a493d1a803a138eee89244091b157887fa49d8184dabdd0b23805a'
LOCK=BASE/'protocol/R4_3_LOCK.json'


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
    return dict(version='Team98-R4.3',policy=RUN_POLICY,approval='required per invocation',
                settings=stable(cfg),protocol=spec,requests=PLANS,maximum_attempts=MAX_ATTEMPTS,
                summary_rescue={'initial_max_tokens':512,'retry_max_tokens':768,
                                'trigger':'finish_reason=length only','max_rescues_per_episode':1},
                development_evidence={'archive_sha256':R42_ARCHIVE_SHA256,
                    'raw_outputs_sha256':'dc9315f73d8f2499a7c22873a35e4e83c295fe9f636ee154884a90e3eb2c5c97',
                    'decisions':48,'model_calls':195,'heldout_accessed':False},
                wrappers={p.name:sha(p) for p in sorted(ROOT.glob('r4*.py'))},
                support_files={'verify_r42_child.py':sha(ROOT/'verify_r42_child.py'),
                               'evaluator_r43.py':sha(ROOT/'src/evaluator_r43.py')},
                tests={p.name:sha(p) for p in sorted((ROOT/'tests').glob('test_r43*.py'))},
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
    dev=verify_r42_archive()
    print('OFFLINE PASS |',n,'baseline files | R4.2 Development independently replayed:',dev['decisions'],'/48 | no API | Held-out untouched')


def sealed_files(folder):
    require(folder is not None and folder.is_dir(),'Local sealed directory required')
    anchor=BASE/'protocol/HELDOUT_SHA256SUMS.txt'
    require(sha(anchor)==SEAL and sha(folder/'SHA256SUMS.txt')==SEAL,'Seal mismatch')
    for name,h in hashes(anchor).items():
        p=folder/name
        require(p.is_file() and sha(p)==h,'Sealed file mismatch: '+name)


def approve(mode,binding):
    require(os.name=='nt' and sys.stdin.isatty(),'Paid execution needs an interactive Windows terminal')
    print('Team98 R4.3 |',mode,'|',MODEL,'| maximum new API attempts:',MAX_ATTEMPTS[mode])
    if mode=='heldout':
        print('Base plan: 594 requests. Up to 36 additional summary rescues only after finish_reason=length.')
        print('R4.2 Development evidence has been independently replayed and verified at 48/48.')
        print('Approve the 36 sealed Held-out label fields, freeze R4.2 protocol and authorize ONE Held-out run.')
    elif mode=='recover':
        print('Exploratory only. Reuse 132 R3 calls under a documented parser deviation. Cannot release held-out.')
    elif mode=='clean':
        print('Legacy clean DEV12 mode. This release is intended for the single Held-out evaluation.')
    print('Binding SHA-256:',fingerprint(binding))
    answer=input('To confirm scope and funds, type '+PHRASES[mode]+' (Enter cancels): ')
    require(answer==PHRASES[mode],'Cancelled before credentials or transport')
    return dict(statement=answer,source='interactive Windows console',timestamp=utc_now(),
                mode=mode,binding=binding,cap=MAX_ATTEMPTS[mode])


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
    require(owner['mode']==mode and owner['statement']==PHRASES[mode] and owner['cap']==MAX_ATTEMPTS[mode]
            and freeze['release']==owner['binding']['lock']==sha(LOCK) and owner['binding']['mode']==mode
            and owner['binding']['source']==sha(cfg['episodes_path'])
            and freeze['owner']==sha(out/'owner.json') and freeze['mode']==mode
            and freeze['policy']==RUN_POLICY and freeze['protocol']==protocol(cfg)[0]
            and head['freeze_sha256']==fingerprint(freeze) and head['r4_mode']==mode
            and stable(head['config'])==stable(cfg) and head['summary_policy']==RUN_POLICY,
            'Run binding changed')
    if mode=='heldout':
        require(owner['binding'].get('dev_archive_sha256')==R42_ARCHIVE_SHA256
                and owner['binding'].get('dev_raw')=='dc9315f73d8f2499a7c22873a35e4e83c295fe9f636ee154884a90e3eb2c5c97',
                'Held-out run is not bound to the verified R4.2 Development evidence')
    replay(raw,cfg,mode)
    calls=[r for r in raw if r['record_type']=='model_call']
    if mode=='heldout':
        rescues=[c for c in calls if c['stage']=='compaction' and c.get('error_code')=='TRUNCATED']
        require(len(rescues)<=36 and len(calls)==PLANS[mode]+len(rescues)
                and len(calls)<=MAX_ATTEMPTS[mode]
                and sum(c['origin']=='live' for c in calls)==len(calls),
                'Held-out request count or lineage mismatch')
        require(owner['binding'].get('dev_archive_sha256')==R42_ARCHIVE_SHA256,
                'R4.2 Development archive binding mismatch')
    else:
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
        score_engine=evaluator_r43 if mode=='heldout' else evaluator
        score_engine.evaluate_run(tmp,label)
        for f in ('evaluation.jsonl','metrics.csv','condition_comparison.csv','call_usage.csv',
                  'paired_comparison.json','usage_summary.json'):
            parser=rows if f.endswith('.csv') else run.read_records if f.endswith('.jsonl') else read
            require(parser(tmp/f)==parser(directory/f),'Offline scoring drift '+f)
    return fingerprint(raw)


def clean_gate(dev):
    """Accept the pinned R4.2 continuation evidence; retain legacy directory gate for tests."""
    if dev and dev.is_file():
        proof=verify_r42_archive(dev)
        return dict(dev_raw=proof['raw_outputs_sha256'],
                    dev_inventory=proof['results_manifest_sha256'],
                    dev_archive_sha256=proof['archive_sha256'])
    require(dev and dev.is_dir(),'Provide the pinned R4.2 Development archive')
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
            and owner['mode']==binding['mode']==mode and owner['cap']==MAX_ATTEMPTS[mode],
            'Invalid owner binding')
    spec,eps=protocol(cfg)
    if mode=='heldout':
        require(binding['seal']==SEAL and binding['dev_raw'] and binding['dev_inventory']
                and binding.get('dev_archive_sha256')==R42_ARCHIVE_SHA256,'No verified R4.2 DEV closure')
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
    freeze=dict(protocol=spec,policy=RUN_POLICY,owner=sha(out/'owner.json'),mode=mode,
                label_bytes=digest(blob),labels=fingerprint(gt),release=sha(LOCK))
    save(out/'freeze.json',freeze)
    return cfg,freeze


def analyze(out,cfg,mode,sealed):
    d=out/'run'
    score_engine=evaluator_r43 if mode=='heldout' else evaluator
    scored,_=score_engine.evaluate_run(d,cfg['ground_truth_path'])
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


def pack_heldout_upload(out):
    """Create a review package without the sealed answer file or any dataset copy."""
    archive=out.with_name(out.name+'_UPLOAD.zip')
    included=[]
    for p in sorted(out.rglob('*')):
        if not p.is_file():
            continue
        rel=p.relative_to(out).as_posix()
        if rel.endswith('labels.approved.jsonl'):
            continue
        included.append((p,rel))
    manifest=''.join(sha(p)+'  '+rel+'\n' for p,rel in included)
    key=os.environ.get(KEY,'').encode() if os.environ.get(KEY) else b''
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for p,rel in included:
            z.write(p,rel)
        z.writestr('UPLOAD.sha256',manifest)
    with zipfile.ZipFile(archive) as z:
        require(z.testzip() is None,'Held-out upload CRC failure')
        blob=b''.join(z.read(n) for n in z.namelist())
        require(not key or key not in blob,'API key detected in upload package')
        require('run/labels.approved.jsonl' not in z.namelist(),'Held-out labels must not be included in upload')
    print('UPLOAD ZIP:',archive)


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
            rechecked=clean_gate(dev)
            require(rechecked['dev_raw']==binding['dev_raw']
                    and rechecked.get('dev_archive_sha256')==binding.get('dev_archive_sha256'),
                    'R4.2 DEV evidence changed')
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
        if mode=='heldout':
            pack_heldout_upload(out)
        else:
            pack(out)
        if status.get('error'):
            print(status['error'])
    return 0 if status['status']=='VERIFIED' else 2


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=PLANS,default='clean')
    p.add_argument('--review-and-run',action='store_true')
    p.add_argument('--dev',type=Path,default=R42_ARCHIVE)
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
