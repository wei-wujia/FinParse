import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import numpy as np
from pipeline import retrieval as r
from pipeline.common import ROOT,read
from pipeline.retrieval_transport import Client,RetrievalError,QuotaExhausted,PoolChanged

def response(url,b):
    if 'rerank' in url:
        return 200,{'output':{'results':[{'index':i,'relevance_score':1/(i+1)} for i in range(len(b['input']['documents']))]},'usage':{'total_tokens':10}}
    texts=b['input'].get('texts',b['input'].get('contents'))
    dim=b.get('parameters',{}).get('dimension',768)
    return 200,{'output':{'embeddings':[{'text_index':i,'embedding':[1.0]+[0.0]*(dim-1)} for i,_ in enumerate(texts)]},'usage':{'total_tokens':len(texts)*10}}

def offline_config():
    """Simulated transport tests must not depend on a real account expiry date."""
    cfg=copy.deepcopy(read(ROOT/'config/retrieval.json'))
    for pool in ('embedding','rerank'):
        for model in cfg[pool]:model['expires']='2099-12-31'
    return cfg

class TransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.cfg=offline_config();self.sent=[]
    def tearDown(self):self.tmp.cleanup()
    def client(self,sender):return Client(self.tmp.name,self.cfg,sender,lambda _:None)
    def test_native_endpoint_and_dimensions(self):
        def send(u,b):self.sent.append((u,b));return response(u,b)
        cl=self.client(send);a,_,_=cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(a.shape,(1,1024));self.assertTrue(self.sent[0][0].endswith('/text-embedding/text-embedding'))
        self.assertEqual(self.sent[0][1]['parameters']['text_type'],'document')
    def test_cache_prevents_resend(self):
        def send(u,b):self.sent.append(1);return response(u,b)
        cl=self.client(send)
        cl.embeddings(['原文'],'qwen3.7-text-embedding',1024);_,_,cached=cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(len(self.sent),1);self.assertTrue(cached)
    def test_response_cache_replays_without_api_key(self):
        cl=self.client(response);cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        with patch.dict('os.environ',{},clear=True):
            offline=Client(self.tmp.name,self.cfg);a,_,cached=offline.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertTrue(cached);self.assertEqual(a.shape,(1,1024))
    def test_official_quota_only_advances_embedding(self):
        cl=self.client(lambda u,b:(403,{'code':'AllocationQuota.FreeTierOnly'}))
        with self.assertRaises(QuotaExhausted):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(cl.selected('embedding')['model'],'qwen3.7-text-embedding-flash')
        self.assertEqual(cl.selected('rerank')['model'],'qwen3.7-text-rerank')
    def test_other_403_does_not_advance(self):
        cl=self.client(lambda u,b:(403,{'code':'AccessDenied'}))
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(cl.selected('embedding')['model'],'qwen3.7-text-embedding')
    def test_rerank_pool_continues(self):
        def send(u,b):
            self.sent.append(b['model'])
            return (403,{'code':'AllocationQuota.FreeTierOnly'}) if b['model']=='qwen3.7-text-rerank' else response(u,b)
        cl=self.client(send);_,model,_,_=cl.rerank('问题',['原文'])
        self.assertEqual(model,'gte-rerank-v2');self.assertEqual(cl.selected('embedding')['model'],'qwen3.7-text-embedding')
    def test_rate_limit_max_two_sends(self):
        def send(u,b):self.sent.append(1);return 429,{'code':'Throttling'}
        cl=self.client(send)
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(len(self.sent),2)
    def test_timeout_uncertainty_is_durable(self):
        def send(u,b):self.sent.append(1);raise httpx.ReadTimeout('offline')
        cl=self.client(send)
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(len(self.sent),2);self.assertIn('uncertain',[x['state'] for x in cl.summary()])
    def test_malformed_vector_not_success(self):
        cl=self.client(lambda u,b:(200,{'output':{'embeddings':[{'text_index':0,'embedding':[1]}]}}))
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(cl.selected('embedding')['model'],'qwen3.7-text-embedding')
    def test_missing_usage_not_zero(self):
        def send(u,b):status,d=response(u,b);d.pop('usage');return status,d
        cl=self.client(send);cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertIsNone(cl.summary()[0]['actual_tokens']);self.assertTrue(cl.summary()[0]['usage_unknown'])
    def test_invalid_rerank_index_rejected(self):
        cl=self.client(lambda u,b:(200,{'output':{'results':[{'index':3,'relevance_score':.5}]}}))
        with self.assertRaises(RetrievalError):cl.rerank('问题',['原文'])
    def test_expiry_and_multimodal_text_only(self):
        self.cfg['embedding'][0]['expires']='2020-01-01';self.cfg['embedding'][1]['expires']='2020-01-01'
        def send(u,b):self.sent.append((u,b));return response(u,b)
        cl=self.client(send);self.assertEqual(cl.selected('embedding')['model'],'tongyi-embedding-vision-flash')
        a,_,_=cl.embeddings(['原文'],'tongyi-embedding-vision-flash',768)
        self.assertEqual(a.shape,(1,768));self.assertEqual(self.sent[0][1]['input']['contents'],[{'text':'原文'}])
    def test_unapproved_host_blocked(self):
        self.cfg['base_url']='https://example.com/compatible-mode/v1';cl=self.client(response)
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
    def test_no_free_confirmation_blocked(self):
        self.cfg['embedding'][0]['free_stop_confirmed']=False
        with self.assertRaises(RetrievalError):self.client(response).selected('embedding')
    def test_flash_adapter_after_quota(self):
        def send(u,b):return (403,{'code':'AllocationQuota.FreeTierOnly'}) if b['model']=='qwen3.7-text-embedding' else response(u,b)
        cl=self.client(send)
        with self.assertRaises(QuotaExhausted):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        a,_,_=cl.embeddings(['原文'],'qwen3.7-text-embedding-flash',1024);self.assertEqual(a.shape,(1,1024))
    def test_raw_http_retained_when_validation_fails(self):
        cl=self.client(lambda u,b:(200,{'output':{'embeddings':[{'text_index':0,'embedding':[1]}]},'usage':{'total_tokens':5}}))
        with self.assertRaises(RetrievalError):cl.embeddings(['原文'],'qwen3.7-text-embedding',1024)
        self.assertEqual(cl.summary()[0]['state'],'validation_error');self.assertEqual(cl.summary()[0]['actual_tokens'],5)

class SourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.docs=r.source_documents()
    def test_corpus_frozen_31_134_training(self):
        self.assertEqual(len(self.docs),31);self.assertEqual(sum(d['page_count'] for d in self.docs),134)
        self.assertEqual({d['split'] for d in self.docs},{'train'})
    def test_source_projection_has_no_answer_keys(self):
        for d in self.docs:
            p=read(ROOT/d['source_parse']);self.assertFalse(set(p)&{'events','event_candidates','stages','result'})
    def test_all_chunk_references_and_limits(self):
        for d in self.docs:
            p=read(ROOT/d['source_parse']);cs,_=r.slices(d,p)
            for c in cs:self.assertTrue(r.verify_chunk(c,d,p));self.assertLessEqual(len(c['text']),1800)
    def test_sealed_and_validation_rejected(self):
        policy=read(ROOT/'config/evaluation-splits.json')['documents']
        for split in ('validation','test_candidate'):
            row=next(d for d in policy if d['legacy_split']==split)
            with self.assertRaises(PermissionError):r.source(row['announcement_id'])
    def test_chinese_and_exact_numbers_tokenized(self):
        ts=r.tokens('联合体39,900 000026 2026-09-15')
        self.assertIn('n39900',ts);self.assertIn('n000026',ts);self.assertIn('n2026x09x15',ts)
        self.assertTrue(any(t.startswith('b') for t in ts))
    def test_duplicate_table_rows_not_merged(self):
        d,p=r.source('1225426711');cs,_=r.slices(d,p)
        first=[c for c in cs if any(x['block_id']=='p2_r1_ocr_table_1_row_2_cell_9' for x in c['references'])]
        second=[c for c in cs if any(x['block_id']=='p2_r1_ocr_table_1_row_3_cell_9' for x in c['references'])]
        self.assertTrue(first and second);self.assertNotEqual(first[0]['chunk_id'],second[0]['chunk_id'])
    def test_frozen_questions_18_and_original_quotes(self):
        qs=read(ROOT/'config/retrieval-questions.json')['questions'];self.assertEqual(len(qs),18)
        for q in qs:
            d,p=r.source(q['expected_announcement_id']);w=q['source_witness']
            self.assertTrue(any(b['block_id']==w['block_id'] and b['text']==w['quote'] for pg in p['pages'] if pg['page']==w['page'] for b in pg['blocks']))
    def test_failed_region_not_complete_source(self):
        d,p=r.source('1225570875');p['pages'][0]['regions']=[{'status':'failed','required':True}]
        cs,missing=r.slices(d,p);self.assertTrue(missing);self.assertFalse(any(1 in c['pages'] for c in cs))
    def test_source_quote_tamper_rejected(self):
        d,p=r.source('1225570875');cs,_=r.slices(d,p);cs[0]['references'][0]['quote']='虚构原文'
        with self.assertRaises(ValueError):r.verify_chunk(cs[0],d,p)

class IndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.folder=Path(self.tmp.name);self.patch=patch.object(r,'FOLDER',self.folder);self.patch.start()
        self.sent=[]
        def send(u,b):self.sent.append(b['model']);return response(u,b)
        self.client=Client(self.folder,offline_config(),send,lambda _:None)
    def tearDown(self):self.patch.stop();self.tmp.cleanup()
    def test_build_activation_and_resume_cache(self):
        m=r.build(['1225570875'],self.client);self.assertEqual(m['documents'],1)
        sent=len(self.sent);r.build(['1225570875'],self.client);self.assertEqual(len(self.sent),sent)
        self.assertEqual(read(self.folder/'build.json')['state'],'completed')
    def test_filters_before_retrieval_and_query_cache(self):
        r.build(['1225570875'],self.client)
        first=r.search('减持时间',{'announcement_id':'1225570875'},client=self.client)
        sent=len(self.sent);second=r.search('减持时间',{'announcement_id':'1225570875'},client=self.client)
        self.assertEqual(len(self.sent),sent);self.assertEqual(second['cache_source'],'query_cache')
        self.assertTrue(all(x['announcement_id']=='1225570875' for x in first['candidates']))
    def test_empty_filter_no_http(self):
        r.prepare_sources();result=r.search('金额',{'sec_code':'999999'},client=self.client)
        self.assertEqual(result['candidates'],[]);self.assertEqual(self.sent,[])
    def test_keyword_only_no_http(self):
        r.prepare_sources();result=r.search('减持',{'sec_code':'000026'},mode='keyword',client=self.client)
        self.assertTrue(result['candidates']);self.assertEqual(self.sent,[])
    def test_bad_build_does_not_replace_active(self):
        m=r.build(['1225570875'],self.client)
        bad=Client(self.folder,offline_config(),lambda u,b:(200,{'bad':True}),lambda _:None)
        with self.assertRaises(RetrievalError):r.build(['1225403325'],bad)
        self.assertEqual(read(self.folder/'active.json')['generation'],m['generation'])
    def test_export_path_boundary(self):
        with self.assertRaises(ValueError):r.exported('../usage.sqlite')
    def test_cache_model_isolation(self):
        r.build(['1225570875'],self.client);cache=next((self.folder/'vectors/qwen3.7-text-embedding').glob('*.json'));v=read(cache);v['model']='another-model';cache.write_text(json.dumps(v),encoding='utf-8')
        with self.assertRaises(RetrievalError):r.build(['1225570875'],self.client)
    def test_interrupted_build_recovers(self):
        r.build(['1225570875'],self.client);p=self.folder/'build.json';v=read(p);v['state']='building';p.write_text(json.dumps(v),encoding='utf-8')
        r.recover();self.assertEqual(read(p)['state'],'interrupted');sent=len(self.sent);r.build(['1225570875'],self.client);self.assertEqual(len(self.sent),sent)
    def test_exact_amount_filter(self):
        r.prepare_sources();out=r.search('李明',{'announcement_id':'1225570875','exact_text':'39,900'},mode='keyword',client=self.client)
        self.assertTrue(out['candidates']);self.assertTrue(all('39,900' in c['text'] for c in out['candidates']))

if __name__=='__main__':unittest.main()
