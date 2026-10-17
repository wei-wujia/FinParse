"""Explicit live vector acceptance; never invokes a generative model."""
import sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,read,write,sha,now
from pipeline import retrieval as r
from pipeline.retrieval_transport import Client

def main():
    questions=read(ROOT/'config/retrieval-questions.json')
    assert sha(ROOT/'config/retrieval-questions.json')==read(ROOT/'provenance/retrieval-question-freeze.json')['sha256']
    client=Client();report={'time':now(),'question_sha256':sha(ROOT/'config/retrieval-questions.json'),'generative_requests':0,'phases':[],'checks':[]}
    def save():write(ROOT/'reports/retrieval-acceptance.json',report)
    try:
        d,p=r.source('1225570875');text=p['pages'][0]['blocks'][0]['text'];m=client.selected('embedding')
        started=time.perf_counter();v,u,c=client.embeddings([text],m['model'],m['dimension'],source_key='first-connect-v160')
        rr,model,ru,rc=client.rerank('减持计划',[text,p['pages'][0]['blocks'][2]['text']])
        report['phases'].append({'name':'first_models_connect','embedding_model':m['model'],'dimension':v.shape[1],'rerank_model':model,'usage':{'embedding':u,'rerank':ru},'seconds':time.perf_counter()-started});save();print('First model pools connected',flush=True)
        manifest=r.build(['1225278254','1225394397','1225570875'],client)
        report['phases'].append({'name':'three_types_index','manifest':manifest});save();print('Three-document index ready',flush=True)
        for aid,q in [('1225278254','质押到期日'),('1225394397','联合体中标'),('1225570875','减持时间')]:
            result=r.search(q,{'announcement_id':aid},client=client)
            report['phases'].append({'name':'three_types_search','announcement_id':aid,'method':result['method'],'search_id':result['search_id'],'results':len(result['candidates']),'warnings':result['warnings']});save()
        manifest=r.build(client=client);report['phases'].append({'name':'full31_index','manifest':manifest});save();print('Full 31-document index ready',flush=True)
        chunk_map={c['chunk_id']:c for c in read(r.FOLDER/'slices.json')['chunks']}
        for q in questions['questions']:
            kw=r.search(q['query'],q['filters'],mode='keyword',limit=20,client=client)
            result=r.search(q['query'],q['filters'],mode='hybrid',limit=20,client=client)
            rankings={'keyword':[x[0] for x in kw['rankings']['keyword']], 'fusion':[x['chunk_id'] for x in result['rankings']['fusion']], 'rerank':result['rankings']['final']}
            passed={}
            for method,keys in rankings.items():
                if q['category']=='cross_document':
                    distinct=list(dict.fromkeys(chunk_map[k]['announcement_id'] for k in keys))
                    # A stricter snippet-top5 check is recorded separately.
                    hit=any(chunk_map[k]['announcement_id']==q['expected_announcement_id'] for k in keys[:5])
                    passed[method]={'hit':hit,'announcement_top5':distinct[:5],'distinct_hit':q['expected_announcement_id'] in distinct[:5]}
                else:
                    hit=any(any(ref['page']==q['expected_page'] and ref['block_id']==q['expected_block_id'] for ref in chunk_map[k]['references']) for k in keys[:10])
                    passed[method]={'hit':hit}
            replay=r.search(q['query'],q['filters'],mode='hybrid',limit=20,client=client)
            report['checks'].append({'question_id':q['id'],'category':q['category'],'expected_announcement_id':q['expected_announcement_id'],
                'methods':passed,'method_used':result['method'],'search_id':result['search_id'],'elapsed_seconds':result['elapsed_seconds'],
                'usage':result['new_usage'],'cache_replay':replay['cache_source'],'replay_seconds':replay.get('replay_elapsed_seconds'),'warnings':result['warnings']})
            save();print(q['id'],passed['rerank']['hit'],result['method'],flush=True)
        report['scores']={}
        for method in ('keyword','fusion','rerank'):
            cross=sum(c['methods'][method]['hit'] for c in report['checks'] if c['category']=='cross_document')
            within=sum(c['methods'][method]['hit'] for c in report['checks'] if c['category']=='within_document')
            report['scores'][method]={'cross_document_top5':cross,'within_document_page_block_top10':within}
        final=report['scores']['rerank'];report['retrieval_quality_passed']=final['cross_document_top5']>=10 and final['within_document_page_block_top10']>=5 and all(c['method_used']=='rerank' for c in report['checks'])
        report['state']='completed'
    except Exception as ex:
        report['state']='incomplete';report['error']=str(ex);print('STOP:',str(ex),flush=True)
    report['usage_summary']=client.summary();report['completed_at']=now();save()

if __name__=='__main__':main()
