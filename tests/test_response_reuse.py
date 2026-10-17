import copy,json,shutil,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from pipeline.common import ROOT,read,write
from pipeline.live_extraction import config
from pipeline.model_pool import CapabilityRouter
from pipeline.response_store import ReceiptBlocked,rows,request_budget,import_history
from pipeline.provider import ModelApiError

FMT={'type':'json_schema','json_schema':{'name':'test','strict':True,'schema':{'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}}}
MSG=[{'role':'user','content':'source text only'}]

class ResponseReuseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'a';self.root.mkdir();self.sent=[]
        self.pool=copy.deepcopy(read(ROOT/'config/免费模型顺序_v1425.json'))
        self.pool['models']=[entry for entry in self.pool['models'] if entry['model'] in ('qwen3.8-27b','kimi-k3')]
        for entry in self.pool['models']:entry['expiry']='2099-01-01'
        self.cfg=config();self.cfg['receipt_source_sha256']='a'*64
    def reply(self,request):
        self.sent.append(request);return httpx.Response(200,json={'model':json.loads(request.content)['model'],'usage':{'total_tokens':12},'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]})
    def router(self,root=None,handler=None,cfg=None):
        return CapabilityRouter(self.pool,cfg or self.cfg,root=root or self.root,environ={self.cfg['api_key_env']:'TEST_ONLY'},transport=httpx.MockTransport(handler or self.reply),max_calls=8)
    def test_same_body_reuses_receipt_without_mutation(self):
        first=self.router().call(MSG,FMT);before=rows(self.root)
        originals={p:p.read_bytes() for p in (self.root/'runs/http_transport').rglob('*.json')}
        next_router=self.router();second=next_router.call(MSG,FMT)
        self.assertTrue(second['response_reused']);self.assertEqual(first['request_id'],second['request_id'])
        self.assertEqual(1,len(self.sent));self.assertEqual(0,next_router.calls);self.assertEqual(before,rows(self.root))
        self.assertTrue(all(p.read_bytes()==v for p,v in originals.items()))
    def test_version_and_ui_changes_do_not_resend(self):
        first=self.router().call(MSG,FMT);other=Path(self.temp.name)/'b';shutil.copytree(self.root,other)
        write(other/'app/brand.json',{'version':'new','font':'Vineta BT'})
        r=self.router(other);r.confirmed_only=True
        self.assertEqual(first['request_id'],r.call(MSG,FMT)['request_id']);self.assertEqual(1,len(self.sent))
    def test_changed_source_schema_or_output_budget_not_reused(self):
        self.router().call(MSG,FMT)
        for change in ('source','schema','output'):
            cfg=copy.deepcopy(self.cfg);fmt=copy.deepcopy(FMT)
            if change=='source':cfg['receipt_source_sha256']='b'*64
            if change=='schema':fmt['json_schema']['schema']['properties']['ok']['description']='changed meaning'
            if change=='output':cfg['max_output_tokens']-=1
            r=self.router(cfg=cfg);r.confirmed_only=True
            with self.assertRaises(ReceiptBlocked):r.call(MSG,fmt)
        self.assertEqual(1,len(self.sent))
    def test_timeout_survives_version_copy(self):
        def timeout(request):raise httpx.ReadTimeout('unknown delivery',request=request)
        with self.assertRaises(ModelApiError):self.router(handler=timeout).call(MSG,FMT)
        old=rows(self.root);self.assertTrue(any(r['state']=='uncertain' for r in old.values()))
        other=Path(self.temp.name)/'b';shutil.copytree(self.root,other)
        with self.assertRaises(ReceiptBlocked):self.router(other).call(MSG,FMT)
        self.assertEqual(old,rows(other));self.assertEqual([],self.sent)
    def test_tampered_receipt_fails_closed(self):
        first=self.router().call(MSG,FMT);write(self.root/'runs/http_transport'/first['request_id']/'response.json',{'body':'changed'})
        with self.assertRaises(ReceiptBlocked):self.router().call(MSG,FMT)
        self.assertEqual(1,len(self.sent))
    def test_legacy_unfinished_attempt_blocks_without_ledger(self):
        folder=self.root/'cache/live_atomic_v1425/old/part-1'
        write(folder/'request.json',{'messages':MSG,'response_format':FMT});write(folder/'attempt.json',{'state':'sending'})
        with self.assertRaises(ReceiptBlocked):self.router().call(MSG,FMT)
        self.assertEqual({},rows(self.root));self.assertEqual([],self.sent)
    def test_confirmed_receipt_can_be_read_after_expiry_or_halt(self):
        self.router().call(MSG,FMT)
        for entry in self.pool['models']:entry['expiry']='2000-01-01'
        r=self.router();r.environ={};r.max_calls=0
        self.assertTrue(r.call(MSG,FMT)['response_reused']);self.assertEqual(1,len(self.sent))
    def test_transient_retry_is_bounded_to_same_router_call(self):
        def handler(request):
            self.sent.append(request)
            if len(self.sent)==1:return httpx.Response(503,json={'error':{'message':'temporary'}})
            return httpx.Response(200,json={'model':json.loads(request.content)['model'],'usage':{'total_tokens':12},'choices':[{'finish_reason':'stop','message':{'content':'{}'}}]})
        with patch('pipeline.model_pool.time.sleep'):self.router(handler=handler).call(MSG,FMT)
        self.assertEqual(2,len(self.sent));self.assertTrue(self.router().call(MSG,FMT)['response_reused'])
    def test_first_batch_limit_does_not_block_receipt_read(self):
        with request_budget([],1):
            self.router().call(MSG,FMT)
            self.assertTrue(self.router().call(MSG,FMT)['response_reused'])
            with self.assertRaises(ReceiptBlocked):self.router().call([{'role':'user','content':'different source'}],FMT)
        self.assertEqual(1,len(self.sent))
    def test_safe_connect_failure_can_retry(self):
        count=[]
        def handler(request):
            count.append(1)
            if len(count)==1:raise httpx.ConnectError('not connected',request=request)
            return self.reply(request)
        with patch('pipeline.model_pool.time.sleep'):self.router(handler=handler).call(MSG,FMT)
        self.assertEqual(2,len(count))
    def test_concurrent_history_scan_of_inflight_send_does_not_poison_completion(self):
        def handler(request):
            import_history(self.root)
            self.assertTrue(any(read(p)['state']=='uncertain' for p in (self.root/'runs/response_reuse/records').glob('*.json')))
            return self.reply(request)
        first=self.router(handler=handler).call(MSG,FMT)
        self.assertEqual(first['request_id'],self.router().call(MSG,FMT)['request_id'])
        self.assertEqual(1,len(self.sent))
        self.assertTrue(any(read(p)['state']=='uncertain' for p in (self.root/'runs/response_reuse/records').glob('*.json')))
    def test_corrupt_unindexed_capabilities_cannot_fall_back_to_new_send(self):
        first=self.router().call(MSG,FMT)
        other=Path(self.temp.name)/'b';shutil.copytree(self.root,other)
        for file in (other/'runs/response_reuse/records').glob('*.json'):file.unlink()
        write(other/'runs/http_transport'/first['request_id']/'capabilities.json',{'invalid':'capability record'})
        with self.assertRaises(ReceiptBlocked):self.router(other).call(MSG,FMT)
        self.assertEqual(1,len(self.sent))
    def test_completed_request_with_deliberate_output_change_is_distinct_body(self):
        self.router().call(MSG,FMT);cfg=copy.deepcopy(self.cfg);cfg['max_output_tokens']-=1
        changed=self.router(cfg=cfg).call(MSG,FMT)
        self.assertFalse(changed.get('response_reused',False));self.assertEqual(2,len(self.sent))
