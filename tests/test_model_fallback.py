"""Offline HTTP checks: strict ordered free fallback, no paid fallback."""
import copy,json,tempfile,unittest
from workspace import *
import httpx
from pipeline.model_pool_v1425 import CapabilityRouter
from pipeline.provider import ModelApiError
from pipeline.free_model_pool import PoolUnavailable
from pipeline import live_atomic_v1425 as live
AUTHORIZED=[m for m in read(OUT/'config/免费模型顺序_v1425.json')['models'] if m.get('free_stop_enabled') and m.get('expiry')][-5:]
MODELS=[(m['model'],m['expiry'],m.get('remaining_tokens')) for m in AUTHORIZED]
from transport_schema_v1429 import install,subset,CompatibleClient
install()

class FreePoolTests(unittest.TestCase):
    def pool(self):
        p=copy.deepcopy(read(OUT/'config/免费模型顺序_v1425.json'))
        p['models']=copy.deepcopy(AUTHORIZED)
        for m in p['models']:m['expiry']='2099-12-31'
        return p
    def run_router(self,handler,limit=6):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        cfg=live.config();cfg.update(enabled=True,mode='live',free_only=True)
        events=[];r=CapabilityRouter(self.pool(),cfg,root=Path(self.temp.name),
             environ={cfg['api_key_env']:'OFFLINE_TEST_KEY'},transport=httpx.MockTransport(handler),event=events.append,max_calls=limit)
        return r,events
    @staticmethod
    def reply(model):
        return httpx.Response(200,json={'model':model,'usage':{'total_tokens':12},
             'choices':[{'finish_reason':'stop','message':{'content':'{"ok":true}'}}]})
    def invoke(self,r):
        return r.call([{'role':'user','content':'Return JSON'}],{'type':'json_schema','json_schema':{'name':'test','strict':True,'schema':{'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}}})
    def test_authorized_order_and_no_threshold(self):
        pool=read(OUT/'config/免费模型顺序_v1425.json')
        self.assertEqual([m for m,_,_ in MODELS],[m['model'] for m in pool['models'] if m.get('free_stop_enabled') and m.get('expiry')][-5:])
        self.assertTrue(all(m['free_stop_enabled'] for m in AUTHORIZED))
        self.assertFalse(pool['local_reservation_threshold_enabled'])
    def test_wire_subset_preserves_local_schema_and_named_properties(self):
        full={'type':'object','properties':{'uniqueItems':{'type':'array','uniqueItems':True}},'allOf':[{'if':{'type':'null'}}]}
        before=copy.deepcopy(full);wire=subset(full)
        self.assertEqual(full,before);self.assertIn('uniqueItems',wire['properties'])
        self.assertNotIn('uniqueItems',wire['properties']['uniqueItems']);self.assertNotIn('allOf',wire)
    def test_official_quota_response_switches_in_order_and_persists_halts(self):
        seen=[]
        def http(request):
            model=json.loads(request.content)['model'];seen.append(model)
            if model==MODELS[0][0]:return httpx.Response(403,json={'error':{'code':'AllocationQuota.FreeTierOnly','message':'Free quota exhausted'}})
            return self.reply(model)
        r,events=self.run_router(http);result=self.invoke(r)
        self.assertEqual([MODELS[0][0],MODELS[1][0]],seen);self.assertEqual(MODELS[1][0],result['model'])
        self.invoke(r);self.assertEqual(MODELS[1][0],seen[-1]);self.assertEqual(1,seen.count(MODELS[0][0]))
        self.assertEqual('local_strict',result['schema_enforcement'])
    def test_not_any_http403_switches_model(self):
        seen=[]
        def http(request):
            seen.append(json.loads(request.content)['model'])
            return httpx.Response(403,json={'error':{'code':'AccessDenied','message':'Permission denied'}})
        r,_=self.run_router(http)
        with self.assertRaises(ModelApiError):self.invoke(r)
        self.assertEqual([MODELS[0][0]],seen)
    def test_all_free_models_exhausted_stops_without_paid_fallback(self):
        seen=[]
        def http(request):
            seen.append(json.loads(request.content)['model'])
            return httpx.Response(403,json={'error':{'code':'AllocationQuota.FreeTierOnly'}})
        r,_=self.run_router(http)
        with self.assertRaises(PoolUnavailable):self.invoke(r)
        self.assertEqual([m for m,_,_ in MODELS],seen)
    def test_unconfirmed_free_stop_blocks_request(self):
        seen=[];r,_=self.run_router(lambda request:seen.append(request) or self.reply(MODELS[0][0]))
        r.pool['models'][0]['free_stop_enabled']=False
        with self.assertRaises(PoolUnavailable):self.invoke(r)
        self.assertFalse(seen)
    def test_bounded_http_limit_stops_before_next_model(self):
        seen=[]
        def http(request):
            seen.append(json.loads(request.content)['model'])
            return httpx.Response(403,json={'error':{'code':'AllocationQuota.FreeTierOnly'}})
        r,_=self.run_router(http,limit=1)
        with self.assertRaises(PoolUnavailable):self.invoke(r)
        self.assertEqual([MODELS[0][0]],seen)
    def test_expired_authorized_model_skipped_without_http(self):
        seen=[]
        def http(request):
            m=json.loads(request.content)['model'];seen.append(m);return self.reply(m)
        r,events=self.run_router(http);r.pool['models'][0]['expiry']='2000-01-01'
        self.assertEqual(MODELS[1][0],self.invoke(r)['model']);self.assertEqual([MODELS[1][0]],seen)
        self.assertTrue(any(e['action']=='skip_expired' for e in events))

if __name__=='__main__':unittest.main()
