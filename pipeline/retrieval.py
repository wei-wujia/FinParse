"""Source-only retrieval in separate upload and training workspaces."""
import json, re, sqlite3, threading, time, uuid, os, contextvars
from pathlib import Path
from contextlib import contextmanager
import numpy as np
from .common import ROOT, read, write, sha, fingerprint, now
from .release_guard import eligible
from .retrieval_transport import Client, RetrievalError, QuotaExhausted, PoolChanged

SLICE_VERSION='source-slices-1.0.0'
FOLDER=ROOT/'retrieval'
NAMESPACE=contextvars.ContextVar('retrieval_namespace',default='training')
@contextmanager
def workspace(scope):
    if scope not in ('training','uploads'):raise ValueError('无效检索范围')
    token=NAMESPACE.set(scope)
    try:yield
    finally:NAMESPACE.reset(token)
def folder():return FOLDER/'uploads' if NAMESPACE.get()=='uploads' else FOLDER
def namespace():return 'train' if NAMESPACE.get()=='training' else 'uploads'
def corpus_version():return fingerprint([(d['announcement_id'],d['source_parse_sha256'],d.get('doc_type'),d.get('title'),d.get('sha256'),d.get('sec_code'),d.get('sec_name')) for d in source_documents()])

BUILD_LOCK=threading.Lock()
AUTO_LOCK=threading.Lock()
MONITOR_LOCK=threading.Lock()
SEARCH_LOCK=threading.RLock()
HEADER_WORDS=('名称','股东','比例','数量','时间','日期','金额','方式','用途','质权人','起始','到期','标段','项目','股份')

def validate_document(d):
    _,pdf=eligible(d['announcement_id'],live=True)
    if sha(pdf).lower()!=d['sha256'].lower() or sha(ROOT/d['source_parse'])!=d['source_parse_sha256']:raise ValueError('原文来源哈希不符')

def corpus_config():
    cfg=read(ROOT/'config/retrieval-corpus.json')
    if cfg['split']!='train' or cfg.get('answers_used') is not False:raise PermissionError('只允许原文训练索引')
    return cfg

def source_documents():
    if NAMESPACE.get()=='uploads':
        from .upload_sources import documents
        return documents()
    cfg=corpus_config()
    for d in cfg['documents']:validate_document(d)
    return cfg['documents']

def source(aid):
    d=next((d for d in source_documents() if d['announcement_id']==aid),None)
    if not d:raise PermissionError('公告不属于当前可检索范围，或尚未生成可定位原文')
    validate_document(d)
    return d,read(ROOT/d['source_parse'])

def reference(b,start=0,end=None,role='body'):
    end=len(b['text']) if end is None else end
    return {'page':b['page'],'block_id':b['block_id'],'bbox':b['bbox'],'start':start,'end':end,
            'quote':b['text'][start:end],'role':role,'source':b.get('source','native'),
            'engine':b.get('engine'),'confidence':b.get('confidence')}

def slices(d,p,maximum=1800,target=1200):
    out=[];omitted=[]
    def add(refs,kind,identity):
        # Text has only literal source quotations. Header roles remain explicit.
        if not refs:return
        quote='\n'.join(r['quote'] for r in refs)
        if not quote.strip():return
        out.append({'chunk_id':fingerprint([SLICE_VERSION,d['announcement_id'],identity,refs]),
          'announcement_id':d['announcement_id'],'sec_code':d.get('sec_code'),'company':d.get('sec_name',d.get('company','')),
          'title':d['title'],'doc_type':d['doc_type'],'split':namespace(),'pdf_sha256':d['sha256'],
          'source_parse_sha256':d['source_parse_sha256'],'parser_key':p.get('parser_key'),'parse_version':p.get('schema_version'),
          'slice_version':SLICE_VERSION,'kind':kind,'text':quote,'text_sha256':fingerprint(quote),
          'pages':sorted({r['page'] for r in refs}),'references':refs,'run_id':d.get('run_id'),
          'origin_labels':{'correction':'更正' in d['title'],'cumulative':'累计' in quote,'ocr':any(r['source']=='ocr' for r in refs)}})
    for pg in p['pages']:
        failed_regions=[x for x in pg.get('regions') or [] if x.get('status') in ('failed','timeout','partial_failure','crashed','pending') and x.get('required',True)]
        bounded_failures=NAMESPACE.get()=='uploads' and failed_regions and all(len(r.get('bbox',[]))==4 for r in failed_regions)
        if (failed_regions or pg.get('parse_status') in ('failed','partial_failed','timeout','partial_failure')) and not bounded_failures:
            omitted.append({'page':pg['page'],'reason':'失败或部分失败页面未作为完整原文入库'});continue
        blocks=[b for b in pg['blocks'] if b.get('text','').strip() and len(b.get('bbox',[]))==4]
        if bounded_failures:
            def overlaps(a,b):return a[0]<b[2] and a[2]>b[0] and a[1]<b[3] and a[3]>b[1]
            blocks=[b for b in blocks if not any(overlaps(b['bbox'],r['bbox']) for r in failed_regions)]
            omitted.append({'page':pg['page'],'reason':'失败区域已排除，仅收录其他可定位原文'})
        if not blocks:
            omitted.append({'page':pg['page'],'reason':'页面没有可定位原文，未入库'});continue
        lines=[b for b in blocks if b['block_type']!='table_cell']
        group=[];length=0;n=0
        for b in lines:
            for start in range(0,len(b['text']),maximum):
                ref=reference(b,start,min(start+maximum,len(b['text'])))
                if group and length+len(ref['quote'])+1>target:
                    add(group,'paragraph',[pg['page'],'paragraph',n]);n+=1;group=[];length=0
                group.append(ref);length+=len(ref['quote'])+1
        add(group,'paragraph',[pg['page'],'paragraph',n])
        tables={}
        for b in blocks:
            if b['block_type']=='table_cell':tables.setdefault(b['table_index'],{}).setdefault(b['row'],[]).append(b)
        for ti,rows in tables.items():
            headers=[]
            for ri,cells in sorted(rows.items()):
                cells=sorted(cells,key=lambda b:b['column']);text=' '.join(b['text'] for b in cells)
                # No assumption that row 1 is a header. Do not label a numeric
                # transaction row as a header merely because it says 股份.
                is_header=sum(word in text for word in HEADER_WORDS)>=2 and not re.search(r'\d[\d,]*\.?\d*\s*(?:%|万|股|年)|\d{4}[-./]',text)
                if is_header:
                    headers=[reference(b,role='header') for b in cells];continue
                pending=[];size=0;part=0
                # Confirmed headers accompany each independent physical row.
                for b in cells:
                    for start in range(0,len(b['text']),maximum):
                        ref=reference(b,start,min(start+maximum,len(b['text'])))
                        if pending and size+len(ref['quote'])+1>target:
                            prefix=headers if sum(len(r['quote'])+1 for r in headers)+size<=maximum else []
                            add(prefix+pending,'table_row',[pg['page'],ti,ri,part]);part+=1;pending=[];size=0
                        pending.append(ref);size+=len(ref['quote'])+1
                prefix=headers if sum(len(r['quote'])+1 for r in headers)+size<=maximum else []
                add(prefix+pending,'table_row',[pg['page'],ti,ri,part])
    return out,omitted

def verify_chunk(chunk,doc,parsed):
    if chunk['pdf_sha256']!=doc['sha256'] or chunk['source_parse_sha256']!=doc['source_parse_sha256']:raise ValueError('切片来源哈希不符')
    blocks={(b['page'],b['block_id']):(b,pg) for pg in parsed['pages'] for b in pg['blocks']}
    for ref in chunk['references']:
        b,pg=blocks[(ref['page'],ref['block_id'])]
        if not 0<=ref['start']<ref['end']<=len(b['text']) or b['text'][ref['start']:ref['end']]!=ref['quote'] or b['bbox']!=ref['bbox']:raise ValueError('引文、坐标或字符范围不符')
        x0,y0,x1,y1=ref['bbox']
        if not 0<=x0<=x1<=pg['width']+1 or not 0<=y0<=y1<=pg['height']+1:raise ValueError('坐标超出原页')
    if len(chunk['text'])>1800:raise ValueError('切片超出上限')
    return True

def tokens(text):
    """Chinese unigram/bigrams and complete numeric tokens, FTS-safe ASCII."""
    chars=re.findall(r'[\u3400-\u9fff]',text)
    words=['c'+hex(ord(c))[2:] for c in chars]
    for run in re.findall(r'[\u3400-\u9fff]+',text):words.extend('b'+''.join(hex(ord(c))[2:] for c in run[i:i+2]) for i in range(len(run)-1))
    for n in re.findall(r'\d[\d,]*(?:\.\d+)?(?:[-/]\d{1,4})*',text):words.append('n'+re.sub(r'[^0-9]','x',n.replace(',','')))
    words.extend('a'+w.lower() for w in re.findall(r'[a-zA-Z]+',text))
    return list(dict.fromkeys(words))

@contextmanager
def connect():
    folder().mkdir(parents=True,exist_ok=True);c=sqlite3.connect(folder()/'index.sqlite',timeout=30);c.row_factory=sqlite3.Row
    c.execute('CREATE TABLE IF NOT EXISTS chunks (id TEXT PRIMARY KEY, aid TEXT, code TEXT, kind TEXT, payload TEXT)')
    c.execute('CREATE VIRTUAL TABLE IF NOT EXISTS keywords USING fts5(id UNINDEXED,tokens)')
    try:
        with c:yield c
    finally:c.close()

def prepare_sources():
    docs=source_documents();chunks=[];omitted=[]
    for d in docs:
        p=read(ROOT/d['source_parse']);cs,miss=slices(d,p)
        for c in cs:verify_chunk(c,d,p)
        chunks.extend(cs);omitted.extend({'announcement_id':d['announcement_id'],**x} for x in miss)
    with connect() as c:
        known={r[0]:json.loads(r[1]) for r in c.execute('SELECT id,payload FROM chunks')}
        if known!={ch['chunk_id']:ch for ch in chunks}:
            c.execute('DELETE FROM chunks');c.execute('DELETE FROM keywords')
            for ch in chunks:
                c.execute('INSERT INTO chunks VALUES (?,?,?,?,?)',(ch['chunk_id'],ch['announcement_id'],ch['sec_code'],ch['doc_type'],json.dumps(ch,ensure_ascii=False)))
                c.execute('INSERT INTO keywords VALUES (?,?)',(ch['chunk_id'],' '.join(tokens(ch['text']+' '+ch['title']+' '+ch['company']+' '+ch['announcement_id']+' '+str(ch['sec_code'])))))
    write(folder()/'slices.json',{'version':SLICE_VERSION,'time':now(),'documents':len(docs),'pages':sum(d['page_count'] for d in docs),'chunks':chunks,'omitted':omitted})
    return chunks

def status():
    active=read(folder()/'active.json') if (folder()/'active.json').exists() else None
    build=read(folder()/'build.json') if (folder()/'build.json').exists() else {'state':'not_started'}
    cl=Client();selected={}
    for pool in ('embedding','rerank'):
        try:selected[pool]=cl.selected(pool)['model']
        except RetrievalError as ex:selected[pool]={'error':str(ex)}
    return {'namespace':namespace(),'documents':len(source_documents()),'pending_documents':max(0,len(__import__('pipeline.upload_quality',fromlist=['records']).records())-len(source_documents())) if NAMESPACE.get()=='uploads' else 0,'pages':sum(d.get('page_count',0) for d in source_documents()),'active':active,'build':build,'models':selected,'usage':cl.summary(),
            'semantic_available':bool(active and active['model']==selected['embedding'] and (NAMESPACE.get()!='uploads' or active.get('corpus_version')==corpus_version())),'generation_calls':0,'backup_real_verified':False}

def recover():
    p=folder()/'build.json'
    if p.exists() and read(p)['state']=='building':write(p,{**read(p),'state':'interrupted','error':'进程中断；成功向量保留，显式续建只补跑缺失切片'})

def build(ids=None,client=None):
    if not BUILD_LOCK.acquire(False):raise RuntimeError('已有索引建立任务')
    try:
        version=corpus_version();chunks=prepare_sources();allowed={c['announcement_id'] for c in chunks}
        if ids and (not set(ids)<=allowed):raise PermissionError('只允许冻结训练公告建库')
        chosen=[c for c in chunks if not ids or c['announcement_id'] in ids]
        if NAMESPACE.get()=='uploads':chosen=chunks  # Activate a complete shared library; cached vectors make updates incremental.
        if not chosen:raise ValueError('暂无已解析的可索引原文')
        client=client or Client();cfg=client.config
        while True:
            m=client.selected('embedding');model=m['model'];dim=m['dimension']
            generation=fingerprint([SLICE_VERSION,model,dim,[c['chunk_id'] for c in chosen]])[:24]
            directory=folder()/'generations'/generation;directory.mkdir(parents=True,exist_ok=True)
            cachedir=FOLDER/'vectors'/model;cachedir.mkdir(parents=True,exist_ok=True)
            progress={'state':'building','generation':generation,'model':model,'dimension':dim,'total':len(chosen),'done':0,'cache_hits':0,'started_at':now(),'ids':sorted({c['announcement_id'] for c in chosen})}
            write(folder()/'build.json',progress)
            keys=[fingerprint([model,dim,SLICE_VERSION,c['source_parse_sha256'],c['text_sha256'],'document']) for c in chosen]
            missing=[i for i,k in enumerate(keys) if not (cachedir/(k+'.json')).exists()]
            try:
                for pos in range(0,len(missing),20):
                    indices=missing[pos:pos+20];batch=[chosen[i]['text'] for i in indices]
                    vecs,usage,replay=client.embeddings(batch,model,dim,'document',fingerprint([keys[i] for i in indices]))
                    for i,v in zip(indices,vecs):write(cachedir/(keys[i]+'.json'),{'model':model,'dimension':dim,'vector':v.tolist(),'key':keys[i],'time':now()})
                    progress['done']=len(chosen)-len(missing)+min(pos+20,len(missing));progress['cache_hits']=len(chosen)-len(missing);progress['last_usage']=usage;write(folder()/'build.json',progress)
                cached=[read(cachedir/(k+'.json')) for k in keys]
                if any(x.get('model')!=model or x.get('dimension')!=dim or x.get('key')!=k for k,x in zip(keys,cached)):raise RetrievalError('缓存模型、维度或内容键不符；拒绝混用模型')
                vectors=np.asarray([x['vector'] for x in cached],dtype=np.float32)
                if vectors.shape!=(len(chosen),dim) or not np.isfinite(vectors).all() or (np.linalg.norm(vectors,axis=1)==0).any():raise RetrievalError('缓存向量维度或内容不符')
                vectors/=np.linalg.norm(vectors,axis=1)[:,None]
                with (directory/'vectors.npy.tmp').open('wb') as f:np.save(f,vectors,allow_pickle=False)
                os.replace(directory/'vectors.npy.tmp',directory/'vectors.npy')
                manifest={'corpus_version':version,'generation':generation,'namespace':namespace(),'model':model,'dimension':dim,'slice_version':SLICE_VERSION,
                          'chunks':[c['chunk_id'] for c in chosen],'documents':len({c['announcement_id'] for c in chosen}),
                          'source_hash':fingerprint([c['source_parse_sha256'] for c in chosen]),'vectors_sha256':sha(directory/'vectors.npy'),'time':now()}
                write(directory/'manifest.json',manifest)
                # Validate both files and the current pool before atomic activation.
                if corpus_version()!=version:raise RetrievalError('建库期间原文范围变化，保留旧索引')
                if client.selected('embedding')['model']!=model:raise PoolChanged('建库期间模型切换')
                write(folder()/'active.json',manifest);progress.update(state='completed',done=len(chosen),finished_at=now());write(folder()/'build.json',progress)
                return manifest
            except (QuotaExhausted,PoolChanged):
                progress.update(state='model_switch',error='向量模型已接续；旧索引保留，新模型独立重建');write(folder()/'build.json',progress)
                # Pool switch always rebuilds the entire frozen source corpus.
                chosen=chunks;continue
    except Exception as ex:
        current=read(folder()/'build.json') if (folder()/'build.json').exists() else {}
        write(folder()/'build.json',{**current,'state':'failed','error':str(ex),'finished_at':now()});raise
    finally:BUILD_LOCK.release()

def start_build(ids=None):
    if BUILD_LOCK.locked():raise RuntimeError('已有索引建立任务')
    scope=NAMESPACE.get()
    def worker():
        try:
            with workspace(scope):build(ids)
        except Exception:pass
    threading.Thread(target=worker,daemon=True).start();return {'state':'queued','ids':ids or 'all'}

def reconcile_index():
    """Rebuild once per selected embedding model; preserve failed/uncertain sends."""
    if not AUTO_LOCK.acquire(False):return {'state':'busy'}
    handle=None
    try:
        if BUILD_LOCK.locked():return {'state':'busy'}
        # Only one automatic index writer across retained release processes.
        handle=(ROOT.parent/'.finparse-retrieval-index.lock').open('a+b')
        if handle.tell()==0:handle.write(b'0');handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:return {'state':'busy'}
        model=Client().selected('embedding')
        active=read(folder()/'active.json') if (folder()/'active.json').exists() else None
        if not active and NAMESPACE.get()=='training':return {'state':'not_started'}
        if NAMESPACE.get()=='uploads' and not source_documents():return {'state':'pending_parse'}
        version=corpus_version() if NAMESPACE.get()=='uploads' else 'frozen-training'
        if active and active.get('model')==model['model'] and active.get('dimension')==model['dimension'] and (NAMESPACE.get()=='training' or active.get('corpus_version')==version):
            return {'state':'ready','model':model['model']}
        path=folder()/'auto-update.json'
        record=read(path) if path.exists() else {'attempts':{}}
        key=fingerprint([model['model'],model['dimension'],SLICE_VERSION] if NAMESPACE.get()=='training' else [model['model'],model['dimension'],SLICE_VERSION,NAMESPACE.get(),version])
        if key in record['attempts']:return {'state':'blocked','attempt':record['attempts'][key]}
        attempt={'state':'running','model':model['model'],'previous_model':active and active.get('model'),'started_at':now()}
        record['attempts'][key]=attempt;write(path,record)
        try:
            result=build()
            attempt.update(state='completed',active_model=result['model'],generation=result['generation'],finished_at=now())
        except Exception as ex:
            attempt.update(state='failed',error=str(ex),finished_at=now())
        write(path,record)
        return attempt
    finally:
        if handle:handle.close()
        AUTO_LOCK.release()

def start_index_monitor(interval=15):
    """Lifecycle worker, independent of read-only HTTP status requests."""
    if not MONITOR_LOCK.acquire(False):return
    def worker():
        while True:
            try:
                pointer=ROOT.parent/'current-release.json'
                if pointer.exists() and read(pointer).get('directory')==ROOT.name:
                    for scope in ('training','uploads'):
                        with workspace(scope):reconcile_index()
            except Exception:pass  # Pool availability is reported by status; no retry sends here.
            time.sleep(interval)
    threading.Thread(target=worker,name='retrieval-index-monitor',daemon=True).start()

def filtered_chunks(filters):
    filters=filters or {}
    if set(filters)-{'announcement_id','sec_code','doc_type','exact_text'}:raise ValueError('不支持的筛选字段')
    docs=source_documents();allowed={d['announcement_id'] for d in docs}
    if filters.get('announcement_id') and filters['announcement_id'] not in allowed:raise PermissionError('封存、隔离或非冻结训练公告禁止查询')
    clauses=[];params=[]
    for key,col in [('announcement_id','aid'),('sec_code','code'),('doc_type','kind')]:
        if filters.get(key):clauses.append(col+'=?');params.append(str(filters[key]))
    with connect() as c:rows=c.execute('SELECT * FROM chunks'+(' WHERE '+' AND '.join(clauses) if clauses else ''),params).fetchall()
    items={r['id']:json.loads(r['payload']) for r in rows if r['aid'] in allowed}
    if filters.get('exact_text'):
        exact=filters['exact_text'];items={k:v for k,v in items.items() if exact in v['text']}
    return items

def keyword_candidates(query,items):
    ts=tokens(query)
    if not ts or not items:return []
    expression=' OR '.join('"'+s+'"' for s in ts)
    with connect() as c:
        # Filters apply before selecting top candidates; no post-top20 leakage.
        marks=','.join('?' for _ in items)
        rows=c.execute(f'SELECT id,bm25(keywords) AS score FROM keywords WHERE keywords MATCH ? AND id IN ({marks}) ORDER BY score LIMIT 20',[expression,*items]).fetchall()
    return [(r['id'],float(-r['score'])) for r in rows]

def search(query,filters=None,mode='hybrid',limit=10,client=None):
    if not isinstance(query,str) or not query.strip() or len(query)>600:raise ValueError('请输入1—600字符的检索问题')
    if mode not in ('keyword','hybrid'):raise ValueError('非法检索方式')
    if not 1<=int(limit)<=20:raise ValueError('结果数量超出范围')
    query=query.strip();filters=filters or {};client=client or Client();started=time.perf_counter()
    if NAMESPACE.get()=='uploads' or not (folder()/'slices.json').exists():prepare_sources()
    items=filtered_chunks(filters);active=read(folder()/'active.json') if (folder()/'active.json').exists() else None
    selected=None;pool_error=None
    try:selected=client.selected('embedding')['model']
    except RetrievalError as ex:pool_error=str(ex)
    try:rerank_model=client.selected('rerank')['model']
    except RetrievalError:rerank_model=None
    cachekey=fingerprint(['query-v2',NAMESPACE.get(),corpus_version(),query,filters,mode,int(limit),active and active['generation'],selected,rerank_model])
    target=folder()/'queries'/(cachekey+'.json')
    with SEARCH_LOCK:
        if target.exists():
            previous=read(target);return {**previous,'cache_source':'query_cache','replay_elapsed_seconds':time.perf_counter()-started,'new_usage':{}}
        kw=keyword_candidates(query,items);ve=[];warnings=[];usage={};request_usage={};api_cache={};actual_rerank=None
        method='keyword';ranked=[]
        if mode=='hybrid' and items and active and active['model']==selected and (NAMESPACE.get()!='uploads' or active.get('corpus_version')==corpus_version()):
            generation_dir=folder()/'generations'/active['generation']
            if sha(generation_dir/'vectors.npy')!=active['vectors_sha256']:raise RetrievalError('索引向量哈希不符')
            try:
                qv,request_usage['embedding'],replay=client.embeddings([query],active['model'],active['dimension'],'query',fingerprint(['query',query]))
                api_cache['embedding']='response_cache' if replay else 'live';
                if not replay:usage['embedding']=request_usage['embedding']
                vectors=np.load(generation_dir/'vectors.npy',allow_pickle=False)
                if vectors.shape!=(len(active['chunks']),active['dimension']):raise RetrievalError('索引维度不符')
                idx=[i for i,k in enumerate(active['chunks']) if k in items]
                scores=vectors[idx]@(qv[0]/np.linalg.norm(qv[0]));order=np.argsort(-scores,kind='stable')[:20]
                ve=[(active['chunks'][idx[int(i)]],float(scores[int(i)])) for i in order];method='rrf'
            except (QuotaExhausted,PoolChanged) as ex:
                warnings.append(str(ex)+'；仅显示关键词，后台重建')
            except RetrievalError as ex:warnings.append(str(ex)+'；向量失败，显示关键词结果')
        elif mode=='hybrid':
            warnings.append(pool_error or '索引未就绪或模型已切换；本次仅关键词检索')
        fusion={}
        for origin,rows in [('keyword',kw),('vector',ve)]:
            for rank,(key,score) in enumerate(rows,1):
                r=fusion.setdefault(key,{'chunk_id':key,'rrf_score':0});r[origin+'_rank']=rank;r[origin+'_score']=score;r['rrf_score']+=1/(60+rank)
        ranked=sorted(fusion.values(),key=lambda r:(-r['rrf_score'],r['chunk_id']))[:20]
        fused=[{**r} for r in ranked]
        if mode=='hybrid' and ve and ranked:
            try:
                rr,actual_rerank,request_usage['rerank'],replay=client.rerank(query,[items[r['chunk_id']]['text'] for r in ranked])
                api_cache['rerank']='response_cache' if replay else 'live'
                if not replay:usage['rerank']=request_usage['rerank']
                ranked=[{**ranked[r['index']],'rerank_score':r['relevance_score']} for r in sorted(rr,key=lambda x:-x['relevance_score'])];method='rerank'
            except RetrievalError as ex:warnings.append(str(ex)+'；重排序失败，保留融合排序')
        candidates=[]
        for r in ranked[:int(limit)]:
            chunk=items[r['chunk_id']];d,p=source(chunk['announcement_id']);verify_chunk(chunk,d,p)
            candidates.append({**chunk,'ranking':{k:v for k,v in r.items() if k!='chunk_id'},'candidate_only':True})
        result={'search_id':cachekey,'time':now(),'query':query,'filters':filters,'requested_mode':mode,'method':method,
                'namespace':namespace(),'generation':active and active['generation'],'embedding_model':active['model'] if ve else None,
                'rerank_model':actual_rerank,'elapsed_seconds':time.perf_counter()-started,'cache_source':'fresh','new_usage':usage,
                'request_usage':request_usage,'api_cache':api_cache,'warnings':warnings,'candidates':candidates,'rankings':{'keyword':kw,'vector':ve,'fusion':fused,'final':[r['chunk_id'] for r in ranked]},
                'formal_evidence_modified':False,'generation_LLM_calls':0}
        # Failed transient responses are recorded but not frozen as success cache.
        write(folder()/'searches'/(cachekey+'.json'),result)
        if not warnings:write(target,result)
        return result

def exported(search_id):
    if not re.fullmatch(r'[a-f0-9]{64}',search_id):raise ValueError('非法检索记录ID')
    data=read(folder()/'searches'/(search_id+'.json'))
    allowed={d['announcement_id'] for d in source_documents()}
    if any(c['announcement_id'] not in allowed for c in data['candidates']):raise PermissionError('检索原文已移出当前范围')
    return data
