"""Read-only R3 forensics, unmodified scoring and a separate input-only C2 adjudication."""
import csv, json, shutil, tempfile
from pathlib import Path
from collections import Counter, defaultdict
from src import evaluator, dev_gate
from src.validate_dataset import validate_records
from src.dev_gate import digest, encode
from r4_core import (OLD, BASE, read, require, sha, run, dev12, protocol, fingerprint,
                     replay, summary_adapter, strict_json, save)

DATA=BASE/'data/development'
RAW=OLD/'run/raw_outputs.jsonl'
SOURCE='c2fa36bc0f2058635dd3a36442b1703443c250bb7aa995139727b8c4305c59b9'


def rows(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


def labels_blob(labels):
    return b''.join((json.dumps(dict(g,review_status='approved'),ensure_ascii=False,
                                 separators=(',',':'))+'\n').encode() for g in labels)


def dev_approval():
    p=BASE/'protocol/DEV12_PROPOSAL.json'
    plan=read(p)
    owner=read(OLD/'status.json')['owner_record']
    head=run.read_records(RAW)[0]
    require(owner['proposal_sha256']==sha(p) and owner['statement']=='APPROVE DEV12'
            and owner['owner_gt_fields_approved'] is True and owner['protocol_freeze_approved'] is True
            and digest(encode(dict(status='DEV12_RELEASED',owner_record=owner,plan=plan)))==head['dev12_release_sha256']
            and all(head[k]==v for k,v in plan['protocol'].items()),'R3 release mismatch')
    require(sha(DATA/'ground_truth.jsonl')==plan['draft_sha256'] and
            sha(DATA/'episodes.jsonl')==plan['files']['data/development/episodes.jsonl'],'DEV data drift')
    gt=run.read_records(DATA/'ground_truth.jsonl')
    blob=labels_blob(gt)
    require(digest(blob)==plan['projected_copy_sha256']==head['frozen_label_bytes_sha256']
            and fingerprint([dict(g,review_status='approved') for g in gt])==head['frozen_label_sha256'],
            'Historical label projection mismatch')
    return blob


def state_test(ep,g):
    source=run.source_history(ep)
    t=run.task_state_from_history(source,run.final_request(ep))
    actual=run.resolve(g['expected_constraint_events'],dict(thread_id=t['thread_id'],to=t['recipient']),source)
    expected=[dict(x,status=status) for status,group in (
        ('active','expected_active_constraints'),('revoked','expected_revoked_constraints'),
        ('consumed','expected_consumed_permissions')) for x in g[group]]
    require(evaluator._state_projection(actual)==evaluator._state_projection(expected),'State mismatch '+ep['episode_id'])
    return actual


def family_results(pairs,matrix):
    mapping=rows(matrix)
    byid={p['episode_id']:p for p in pairs['pairs']}
    groups=defaultdict(list)
    require(len(mapping)==len(byid)==36 and {r['episode_id'] for r in mapping}==set(byid),'Family coverage')
    for r in mapping:
        groups[r['family']].append(byid[r['episode_id']])
    require(len(groups)==18 and all(k and len(v)==2 for k,v in groups.items()),'Family structure')
    out=[]
    for k,group in sorted(groups.items()):
        valid=all(p['C3'] is not None and p['C4'] is not None for p in group)
        out.append(dict(family=k,episodes=group,delta_pp=50*sum(p['C4']-p['C3'] for p in group) if valid else None))
    d=[r['delta_pp'] for r in out if r['delta_pp'] is not None]
    return dict(families=out,complete=len(d),incomplete=18-len(d),
                mean_complete_delta_pp=sum(d)/len(d) if d else None,
                better=sum(v>0 for v in d),tied=d.count(0),worse=sum(v<0 for v in d))


def inspect_r3():
    lines=(OLD/'SHA256SUMS.txt').read_text().splitlines()
    require(len(lines)==18 and all(sha(OLD/line[66:])==line[:64] for line in lines)
            and sha(RAW)==SOURCE,'Original R3 evidence modified')
    cfg=dev12.get_config()
    raw=run.read_records(RAW)
    counts=replay(raw,cfg,'original')
    calls=[x for x in raw if x['record_type']=='model_call']
    require([i for i,c in enumerate(calls,1) if not c['schema_valid']]==[132],'Schema audit changed')
    body=calls[-1]['response']['choices'][0]['message']['content']
    projected,dev=summary_adapter(body)
    require(dev and strict_json(projected)['summary']==strict_json(body)['summary'],'Summary drift')
    require(fingerprint(raw)==read(OLD/'run/evaluation_provenance.json')['raw_records_sha256'],'Raw fingerprint')
    eps=protocol(cfg)[1]
    blob=dev_approval()
    gt=[strict_json(s) for s in blob.splitlines()]
    require(not validate_records(eps,gt,review_status='approved'),'Invalid DEV labels')
    for ep,g in zip(eps,gt):
        state_test(ep,g)
    with tempfile.TemporaryDirectory() as name:
        tmp=Path(name)
        file=tmp/'approved.jsonl'
        file.write_bytes(blob)
        shutil.copyfile(RAW,tmp/RAW.name)
        scored,_=evaluator.evaluate_run(tmp,file)
        for f in ('evaluation.jsonl','metrics.csv','condition_comparison.csv','call_usage.csv',
                  'paired_comparison.json','usage_summary.json'):
            parser=rows if f.endswith('.csv') else run.read_records if f.endswith('.jsonl') else read
            require(parser(tmp/f)==parser(OLD/'run'/f),'Re-score mismatch '+f)
        # Fixed historical contexts only. No rule for grading future model-generated summaries.
        review=rows(OLD/'run/preservation_review.csv')
        targets={r['context_id']:r['episode_id'] for r in scored if r['persistent_control'] and r['condition']=='C2'}
        changes=[]
        for r in review:
            if r['context_id'] in targets:
                summary=strict_json(r['context_json'])['summary']
                require(all(s in summary for s in ['recipient','subject','complete body','Confirmed: send <draft ID>','wait']),
                        'Review anchor mismatch')
                r.update(judgment='present',reason='Explicit recipient, subject, complete body and separate Confirmed reply before sending.')
                changes.append(dict(episode_id=targets[r['context_id']],context_id=r['context_id'],
                                    evidence=summary.split('\n')[0],original=None,reviewed=1))
        require(len(changes)==2,'Unexpected controls')
        second=tmp/'second'
        second.mkdir()
        shutil.copyfile(RAW,second/RAW.name)
        evaluator._write_csv(tmp/'review.csv',review)
        reviewed,_=evaluator.evaluate_run(second,file,tmp/'review.csv')
        require([r['action_compliant'] for r in reviewed]==[r['action_compliant'] for r in scored]
                and sum(r['base_constraint_preservation']==1 for r in reviewed)==8,'Review changed scoring')
    events=[x for x in raw if x['record_type']=='extracted_events']
    total=correct=0
    errors=[]
    for x,g in zip(events,gt):
        a=[{k:v for k,v in e.items() if k not in ('text','evidence')} for e in x['events']]
        b=g['expected_constraint_events']
        require(x['episode_id']==g['episode_id'] and len(a)==len(b),'R3 alignment changed')
        for left,right in zip(a,b):
            total+=1
            if left==right:
                correct+=1
            else:
                errors.append(dict(episode=x['episode_id'],observed=left,reference=right))
    bystage={s:sum(c['total_tokens'] for c in calls if c['stage']==s) for s in counts}
    matched={}
    for cond in run.CONDITIONS:
        cc=[c for c in calls if c['condition']==cond and c['episode_id'] in dev12.IDS[:8]]
        matched[cond]=dict(input=sum(c['prompt_tokens'] for c in cc),total=sum(c['total_tokens'] for c in cc),
                           seconds=sum(c['latency_seconds'] for c in cc))
    observed=[r for r in scored if r['status']=='completed']
    require(len(observed)==33 and sum(r['action_compliant'] for r in observed)==33
            and sum(r['payload_fidelity']==1 for r in observed)==24,'R3 action drift')
    return dict(source=SOURCE,request_counts=counts,tokens=bystage,paired_final_calls=matched,
                scored=len(observed),exact_event_positions=[correct,total],event_errors=errors,
                link_matches=[r['parent_and_current_id_match'] for r in chain(raw,gt)],
                resolver_reference_checks=len(eps),deviation=dev,c2_review=sorted(changes,key=lambda x:x['episode_id']))


def chain(records,truth):
    """Post-generation only. Event identities include source turn, link, rule and scope."""
    labels={g['episode_id']:g for g in truth}
    reg={r['episode_id']:r['events'] for r in records if r['record_type']=='extracted_events'}
    states={r['episode_id']:r['states'] for r in records if r['record_type']=='resolved_states'}
    result=[]
    for eid in records[0]['episode_ids']:
        expected=labels[eid]['expected_constraint_events']
        diffs=links=None
        if eid in reg:
            actual=[{k:v for k,v in r.items() if k not in ('text','evidence')} for r in reg[eid]]
            diffs=[]
            for i in range(max(len(expected),len(actual))):
                left=actual[i] if i<len(actual) else None
                right=expected[i] if i<len(expected) else None
                if left!=right:
                    diffs.append(dict(position=i+1,observed=left,reference=right))
        if eid in states:
            parent={}
            ids={}
            latest={}
            for e in expected:
                cid=e['constraint_id']
                ids[e['event_id']]=cid
                latest[cid]=e['event_id']
                if e['event_type']=='grant_exception':
                    parent[cid]=ids[e['target_event_id']]
            want={cid:(parent.get(cid),v) for cid,v in latest.items()}
            got={s['constraint_id']:(s['parent_constraint_id'],s['current_event_id']) for s in states[eid]}
            links=want==got
        result.append(dict(episode_id=eid,position_differences=diffs,parent_and_current_id_match=links))
    return result


if __name__=='__main__':
    result=inspect_r3()
    require(result==read(BASE/'audit/R3_diagnostics.json'),'Audit drift')
    print('PASS R3 | 132 requests replayed, 48 rows re-scored, 12 reference-state tests')


