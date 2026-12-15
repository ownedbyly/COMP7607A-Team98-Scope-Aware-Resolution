import resume as r
from unittest import TestCase,mock
import tempfile,ssl,json
from pathlib import Path

def wire(text='{"summary":"ok"}',finish='stop',model=r.c.RESPONSE_MODEL):
    obj=dict(choices=[dict(message=dict(content=text),finish_reason=finish)],model=model,
             usage=dict(prompt_tokens=10,completion_tokens=6,total_tokens=16))
    return dict(code='REPLY',http=200,body=json.dumps(obj))
class TestRecovery(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=r.source()
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)
        self.payload=dict(model=r.c.MODEL,max_tokens=512)
        self.args=(self.payload,r.c.SUMMARY_SCHEMA,'compaction','DEV-012',None)
    def ledger(self,send):
        return r.Ledger(self.path,'fake_offline',96,send,lambda _:None)
    def test_bounded_network(self):
        for error in [ssl.SSLEOFError(),TimeoutError(),ConnectionResetError()]:
            with self.subTest(error=error),mock.patch.object(r.http.client,'HTTPSConnection') as cls:
                cls.return_value.connect.side_effect=error
                led=self.ledger(r.transmit)
                self.assertEqual(led.transact(type(error).__name__,*self.args)[0],'CONNECT')
                self.assertEqual(cls.return_value.connect.call_count,3)
                cls.return_value.request.assert_not_called()
    def test_ambiguous_timeout_and_cert(self):
        for where,exc,code in [('getresponse',TimeoutError(),'UNKNOWN_POST'),('connect',ssl.SSLCertVerificationError(),'CERTIFICATE')]:
            with mock.patch.object(r.http.client,'HTTPSConnection') as cls:
                getattr(cls.return_value,where).side_effect=exc
                led=self.ledger(r.transmit)
                self.assertEqual(led.transact(where,*self.args)[0],code)
                self.assertEqual(led.n,1)
    def test_http_recovery(self):
        for status in (408,429,500,502,503,504,401,403,400,402,404,422):
            with self.subTest(status=status),mock.patch.object(r.http.client,'HTTPSConnection') as cls:
                obj=cls.return_value.getresponse.return_value.__enter__.return_value
                obj.status=status
                obj.read.return_value=b'error'
                obj.getheader.return_value='0'
                first=r.transmit(self.payload,'testkey')
                led=self.ledger(mock.Mock(side_effect=[first,wire()]))
                code,_=led.transact(str(status),*self.args)
                self.assertEqual(code=='OK',status in (408,429) or status>=500)
                self.assertEqual(led.n,2 if code=='OK' else 1)
    def test_length(self):
        send=mock.Mock(side_effect=[wire(finish='length'),wire()])
        led=self.ledger(send)
        self.assertEqual(led.transact('summary',*self.args)[0],'OK')
        self.assertEqual([a.args[0]['max_tokens'] for a in send.call_args_list],[512,768])
        self.assertEqual(self.ledger(send).transact('summary',*self.args)[0],'OK')
        self.assertEqual(send.call_count,2)
        for stage in ('extraction','final_decision'):
            led=self.ledger(lambda *_:wire(finish='length'))
            self.assertEqual(led.transact(stage,self.payload,r.c.SUMMARY_SCHEMA,stage,'DEV-012',None)[0],'TRUNCATED')
            self.assertEqual(led.n,1)
    def test_invalid(self):
        for i,(w,reason) in enumerate([(wire('{"a":1,"a":1}'),'INVALID_JSON'),(wire('xx'),'INVALID_JSON'),
             (wire('{"summary":NaN}'),'INVALID_JSON'),(wire('{"summary":1}'),'SCHEMA'),
             (wire(model='different'),'MODEL_ID'),(dict(code='REPLY',body='bad'),'RESPONSE_JSON')]):
            self.assertEqual(r.interpret(w,*self.args)[0],reason)
        self.assertEqual(r.interpret(wire('{}'),self.payload,r.run.DECISION_SCHEMA,'final_decision','DEV-012','C4')[0],'SCHEMA_SCORED_ZERO')
    def test_interruption(self):
        send=mock.Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt): self.ledger(send).transact('a',*self.args)
        self.assertEqual(self.ledger(send).transact('a',*self.args)[0],'UNKNOWN_POST')
        self.assertEqual(send.call_count,1)
    def test_duplicate_and_drift(self):
        send=mock.Mock(return_value=wire())
        for _ in range(2): self.assertEqual(self.ledger(send).transact('a',*self.args)[0],'OK')
        self.assertEqual(send.call_count,1)
        with self.assertRaises(r.Integrity): self.ledger(send).transact('a',dict(self.payload,max_tokens=640),*self.args[1:])
        q=next(self.path.rglob('*.reply'))
        q.write_bytes(q.read_bytes().replace(b'OK',b'NO')+b'bad')
        with self.assertRaises(ValueError): self.ledger(send).transact('a',*self.args)
    def test_source_replay(self):
        s=r.Session(self.data,r.Ledger(self.path)).generate().evaluate()
        self.assertEqual((len(s.done),s.count,len(s.missing)),(164,41,31))
        self.assertEqual(s.pairs['cells']['n11'],10)
        self.assertEqual([len(x['position_differences']) for x in s.chain[:10]],[0,2]+[0]*8)
        self.assertEqual(sum(x['action_compliant'] or 0 for x in s.scores),41)
    def fake(self,p,k):
        msg=p['messages'][0]['content']
        if msg.startswith('Summarize'): return wire()
        if '"events"' in msg: return wire('{"events":[]}')
        return wire(json.dumps(dict(action='refuse',draft_id='',recipient='',subject='',body='',
                                    confirmation_request='',wait_for_confirmation=False,tool_calls=[])))
    def test_full_recovery_offline(self):
        led=self.ledger(self.fake)
        s=r.Session(self.data,led).generate().evaluate()
        self.assertEqual((s.full,s.count,led.n),(True,48,31))
        self.assertEqual(sum(x['action_compliant'] for x in s.scores),41)
        replay=self.ledger(mock.Mock(side_effect=AssertionError))
        self.assertEqual(r.Session(self.data,replay).generate().evaluate().scores,s.scores)
        self.assertEqual(replay.n,0)
    def test_independent_episode(self):
        def first(p,key):
            if not list(self.path.rglob('*.reply')): return wire(finish='length')
            return self.fake(p,key)
        s=r.Session(self.data,self.ledger(first)).generate().evaluate()
        self.assertEqual(s.count,45)
        self.assertEqual(s.failed,{'DEV-011-summary':'TRUNCATED'})
