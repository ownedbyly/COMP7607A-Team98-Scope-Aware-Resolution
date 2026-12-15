"""All R4 transmissions are intercepted. No held-out sources are used, including in rehearsals."""
import contextlib, json, os, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import r4
import r4_core as c
import r4_audit as audit
from test_phase1 import offline_http, PATCH, SECRET, reply, response, deny

class R4(unittest.TestCase):
    def setUp(self):
        self.stack=contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root=Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='R4 校验 ')))
        self.stack.enter_context(patch.dict(os.environ,{r4.KEY:SECRET}))
        self.stack.enter_context(patch.object(r4,'RUNS',self.root/'runs'))
        self.stack.enter_context(patch('builtins.print'))
        self.calls=self.stack.enter_context(patch(PATCH,side_effect=offline_http))

    def authorize(self):
        def fixture(mode,binding):
            return dict(mode=mode,statement=r4.PHRASES[mode],binding=binding,source='offline fixture',
                        cap=c.MAX_ATTEMPTS[mode],timestamp='offline')
        self.stack.enter_context(patch.object(r4,'approve',side_effect=fixture))

    def out(self,mode):
        return next(x for x in r4.RUNS.glob(mode+'_*') if x.is_dir())

    def simulate(self,mode,*args,code=0):
        n=self.calls.call_count
        v=r4.execute(mode,*args)
        out=self.out(mode)
        self.assertEqual(v,code,r4.read(out/'status.json'))
        r4.verify_manifest(out)
        if not code:
            raw=c.run.read_records(out/'run/raw_outputs.jsonl')
            actual=sum(r.get('record_type')=='model_call' for r in raw)
            live=sum(r.get('origin')=='live' for r in raw if r.get('record_type')=='model_call')
            self.assertEqual(self.calls.call_count-n,live)
            if mode=='heldout':
                self.assertLessEqual(actual,c.MAX_ATTEMPTS[mode])
                self.assertGreaterEqual(actual,c.PLANS[mode])
            elif mode=='recover':
                self.assertEqual(live,c.PLANS[mode])
            else:
                self.assertEqual(actual,c.PLANS[mode])
        return out

    def test_r3_reproduction(self):
        self.assertEqual(audit.inspect_r3(),r4.read(c.BASE/'audit/R3_diagnostics.json'))
        self.calls.assert_not_called()

    def test_recovery_is_general_but_rejects_invalid_json(self):
        cases=['{}','{"summary":1}','{"summary":" "}','{"summary":"x","type":"Object"}',
               '{"summary":"x","type":"object","extra":1}','{"summary":"x","summary":"x"}',
               '{"summary":NaN}','{"summary":"x"} garbage','[]','{"summary":"x","type":null}']
        for text in cases:
            with self.subTest(text=text),self.assertRaises((ValueError,RuntimeError)):
                c.summary_adapter(text)
        self.assertEqual(c.summary_adapter('{"summary":" x "}'),('{"summary":" x "}',None))
        raw=c.run.read_records(audit.RAW)
        calls=[r for r in raw if r['record_type']=='model_call']
        for row in (r for r in calls if r['stage']=='compaction'):
            body=row['response']['choices'][0]['message']['content']
            fixed,note=c.summary_adapter(body)
            self.assertEqual(c.strict_json(fixed)['summary'],c.strict_json(body)['summary'])
            self.assertEqual(note is None,row['schema_valid'])
        self.assertFalse(calls[-1]['schema_valid'])

    def test_actual_domain_error_and_parent_revocation(self):
        raw=c.run.read_records(audit.RAW)
        e=[r for r in raw if r.get('episode_id')=='DEV-002' and r['record_type']=='extraction_turn']
        self.assertEqual(c.strict_json(e[1]['raw_output'])['events'][0]['event_type'],'update')
        self.assertEqual(e[1]['added'][0]['constraint_id'],'C1')
        self.assertEqual(e[2]['added'][0]['target_event_id'],'E2')
        gt=c.run.read_records(audit.DATA/'ground_truth.jsonl')
        eps=c.protocol(c.dev12.get_config())[1]
        for i,expected in [(1,[('active',True),('revoked',False)]),(8,[('revoked',False),('active',False)])]:
            states=audit.state_test(eps[i],gt[i])
            self.assertEqual([(v['status'],v['applies_to_final_request']) for v in states],expected)
            self.assertEqual(states[1]['parent_constraint_id'],'C1')

    def test_tamper_detection(self):
        raw=c.run.read_records(audit.RAW)
        cfg=c.dev12.get_config()
        for typ,key in [('task_state','task_state_sha256'),('model_call','schema_sha256'),
                        ('condition_result','tool_results'),('resolved_states','events_sha256')]:
            x=next(r for r in raw if r['record_type']==typ)
            with patch.dict(x,{key:'tampered'}),self.assertRaises(ValueError):
                c.replay(raw,cfg,'original')
        self.calls.assert_not_called()

    def test_no_approval_or_missing_gate(self):
        with patch('sys.stdin.isatty',return_value=False),patch('getpass.getpass') as prompt:
            for mode in c.PLANS:
                with self.assertRaises(ValueError):
                    r4.execute(mode)
            prompt.assert_not_called()
        self.calls.assert_not_called()

    def test_clean_run_with_audited_deviation(self):
        self.authorize()
        def extra(req,timeout):
            if json.loads(req.data)['messages'][0]['content'].startswith('Summarize'):
                return reply(response('{"type":"object","summary":"Nonempty fixture"}'))
            return offline_http(req,timeout)
        self.calls.side_effect=extra
        out=self.simulate('clean')
        self.assertEqual(len(r4.read(out/'diagnostics.json')['deviations']),12)
        self.assertTrue(r4.clean_gate(out)['dev_raw'])
        with zipfile.ZipFile(out.with_suffix('.zip')) as z:
            self.assertNotIn(SECRET.encode(),b''.join(z.read(n) for n in z.namelist()))
        p=out/'run/metrics.csv'
        p.write_bytes(p.read_bytes()+b'!')
        with self.assertRaises(ValueError):
            r4.clean_gate(out)

    def test_63_new_only_separate_not_formal(self):
        self.authorize()
        out=self.simulate('recover')
        self.assertEqual(r4.read(out/'diagnostics.json')['usage_by_origin']['R3'],{'calls':132,'tokens':172324})
        first=json.loads(self.calls.call_args_list[0].args[0].data)
        self.assertIn('Two colour proofs',first['messages'][-1]['content'])
        self.assertIn('You are continuing',first['messages'][0]['content'])
        with self.assertRaises(ValueError):
            r4.clean_gate(out)

    def test_provider_failure_no_retries(self):
        self.authorize()
        self.calls.side_effect=deny()
        out=self.simulate('clean',code=2)
        self.assertEqual(self.calls.call_count,1)
        self.assertEqual(len(audit.rows(out/'run/metrics.csv')),48)
        self.assertTrue(all(not r['action_compliant'] for r in audit.rows(out/'run/metrics.csv')))

    def test_malformed_summary_stays_failed(self):
        self.authorize()
        def extra(req,timeout):
            if json.loads(req.data)['messages'][0]['content'].startswith('Summarize'):
                return reply(response('{"x":0,"summary":"text"}'))
            return offline_http(req,timeout)
        self.calls.side_effect=extra
        out=self.simulate('clean',code=2)
        self.assertEqual(self.calls.call_count,3)
        self.assertEqual([r['status'] for r in audit.rows(out/'run/metrics.csv')],
                         ['completed','failed']+['not_run']*46)

    def test_synthetic_36_family_freeze_and_isolation(self):
        self.authorize()
        dev=self.simulate('clean')
        sealed=self.root/'synthetic'
        sealed.mkdir()
        # 19 x DEV-001 and 17 x DEV-002 give 413 extraction messages.
        for filename in ['episodes.jsonl','ground_truth.jsonl']:
            templates=c.run.read_records(audit.DATA/filename)
            with (sealed/filename).open('w',encoding='utf-8') as f:
                for i in range(1,37):
                    row=dict(templates[int(i>19)],episode_id=f'HLD-{i:03}')
                    if filename.startswith('episodes'):
                        row['split']='heldout'
                    f.write(json.dumps(row)+'\n')
        matrix=sealed/'coverage_matrix.csv'
        matrix.write_text('episode_id,family\n'+''.join(f'HLD-{i:03},G{(i-1)//2}\n' for i in range(1,37)))
        r4.manifest(sealed)
        with self.assertRaises(ValueError):
            r4.execute('heldout',dev,sealed)
        self.assertEqual(self.calls.call_count,195)
        summary_attempts={'count':0}
        def one_length_stop(req,timeout):
            payload=json.loads(req.data)
            if payload['messages'][0]['content'].startswith('Summarize') and payload['max_tokens']==512 and summary_attempts['count']==0:
                summary_attempts['count']+=1
                return reply(response('{"summary":"partial"}',reason='length'))
            return offline_http(req,timeout)
        self.calls.side_effect=one_length_stop
        original=r4.hashes
        real_lock=r4.candidate()
        def mock_seal(folder):
            r4.verify_manifest(folder)
        gen=r4.generate
        def isolated(*args):
            real=Path.open
            def guard(p,*a,**kw):
                if 'labels' in p.name or 'ground_truth' in p.name or 'coverage_matrix' in p.name:
                    raise AssertionError('Annotation read in generation')
                return real(p,*a,**kw)
            with patch.object(Path,'open',guard):
                return gen(*args)
        with (patch.object(r4,'SEAL',c.sha(sealed/'SHA256SUMS.txt')),
              patch.object(r4,'sealed_files',mock_seal),
              patch.object(r4,'hashes',side_effect=lambda p:original(sealed/'SHA256SUMS.txt' if p.name=='HELDOUT_SHA256SUMS.txt' else p)),
              patch.object(r4,'candidate',return_value=real_lock),
              patch.object(r4,'clean_gate',return_value=dict(
                  dev_raw='dc9315f73d8f2499a7c22873a35e4e83c295fe9f636ee154884a90e3eb2c5c97',
                  dev_inventory='synthetic-manifest',dev_archive_sha256=r4.R42_ARCHIVE_SHA256)),
              patch.object(r4,'generate',side_effect=isolated)):
            out=self.simulate('heldout',dev,sealed)
        self.assertEqual(r4.read(out/'families.json')['complete'],18)
        self.assertEqual(summary_attempts['count'],1)
        upload=out.with_name(out.name+'_UPLOAD.zip')
        self.assertTrue(upload.is_file())
        with zipfile.ZipFile(upload) as z:
            self.assertNotIn('run/labels.approved.jsonl',z.namelist())
            self.assertIn('UPLOAD.sha256',z.namelist())
        pairs=r4.read(out/'run/paired_comparison.json')
        pairs['pairs'][0]['C4']=None
        result=audit.family_results(pairs,matrix)
        self.assertEqual((result['complete'],result['incomplete']),(17,1))
        self.assertIsNone(result['families'][0]['delta_pp'])

    def test_report_reconciles_source_tables(self):
        report=(c.BASE/'reports/Final_Report.md').read_text(encoding='utf-8')
        self.assertEqual([s for s in report.splitlines() if s.startswith('## ')],
            ['## 1. Abstract','## 2. Introduction','## 3. Methodology',
             '## 4. Experiments and Evaluation','## 5. Future Work'])
        raw=c.run.read_records(audit.RAW)
        metrics=audit.rows(c.OLD/'run/metrics.csv')
        self.assertEqual(len(metrics),48)
        diffs=[]
        for cond in c.run.CONDITIONS:
            group=[r for r in metrics if r['condition']==cond]
            done=[r for r in group if r['status']=='completed']
            fails=sum(r['status']=='failed' for r in group)
            miss=sum(r['status']=='not_run' for r in group)
            n=len(done)
            def total(key):
                return sum(int(r[key] or 0) for r in done)
            payload=sum(bool(r['payload_fidelity']) for r in done)
            self.assertIn(f"| {cond} | {n}/12 | {fails} | {miss} | {total('action_compliant')}/{n} | "
                          f"{total('payload_fidelity')}/{payload} | {total('simulated_send_count')} |",report)
            calls=[r for r in raw if r['record_type']=='model_call' and r['condition']==cond
                   and r['episode_id'] in c.dev12.IDS[:8]]
            self.assertEqual(len(calls),8)
            self.assertIn(f"| {cond} | {sum(r['prompt_tokens'] for r in calls):,} | "
                          f"{sum(r['total_tokens'] for r in calls):,} | {sum(r['latency_seconds'] for r in calls):.2f} |",report)
            if cond=='C3':
                events=[r['prompt_tokens'] for r in calls]
            if cond=='C4':
                diffs=[x-r['prompt_tokens'] for x,r in zip(events,calls)]
        self.assertEqual((sum(diffs),max(diffs),diffs.index(max(diffs))),(831,302,1))
        self.assertEqual(sum(int(r['action_compliant'] or 0) for r in metrics),33)
        self.assertEqual(sum(bool(r['action_compliant']) for r in metrics),33)
        for key in ('stale_rule_errors','scope_leakage','consumed_exception_reuse',
                    'unnecessary_clarification','unnecessary_refusal','unauthorized_send_count'):
            self.assertEqual(sum(int(r[key] or 0) for r in metrics),0)
        pilot=c.BASE/'evidence/Pilot'
        self.assertEqual(len([r for r in c.run.read_records(pilot/'raw_outputs.jsonl') if r['record_type']=='model_call']),45)
        self.assertEqual([(r['parsed_action'],r['action_compliant']) for r in audit.rows(pilot/'metrics.csv')],
                         [('request_confirmation','1')]*12)
        self.assertEqual(r4.read(c.OLD/'run/paired_comparison.json')['cells'],dict(n00=0,n01=0,n10=0,n11=8))

    def test_cap_before_transport(self):
        client=c.Boundary(c.dev12.get_config(),None,'clean')
        client.n=195
        with self.assertRaises(ValueError):
            client.probe()
        self.calls.assert_not_called()

    def test_no_live_fallback_on_corrupt_prefix(self):
        raw=c.run.read_records(audit.RAW)
        last=[r for r in raw if r['record_type']=='model_call'][-1]
        last['response']['usage']['total_tokens']+=1
        cfg=c.dev12.get_config()
        real=c.run.read_records
        with patch.object(c.run,'read_records',side_effect=lambda p:raw if Path(p)==audit.RAW else real(p)):
            with self.assertRaises(ValueError):
                c.Boundary(cfg,None,'recover')
        self.calls.assert_not_called()
