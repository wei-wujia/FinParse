"""Accept frozen source-only plans; journal receipt before strict offline auditing."""
import copy,json,os,time,sqlite3
from contextlib import contextmanager
from pathlib import Path
from .common import ROOT,CONFIG,read,write,sha,now,fingerprint,load_document
from .provider import BailianClient,MODEL,ModelApiError,FreeTierExhausted
from .source_chunks import part_document,merge
from .model_trial import audit_response
from .multitype import validate
from scripts.prepare_review_v1412 import verify

VERSION='v1413-prepared-acceptance-1'
AUDIT_FILES=('prepared_acceptance.py','model_trial.py','multitype_refs.py','multitype.py','multitype_evidence.py','equity_constraints.py','source_chunks.py','type_specs.py')

def confined(path):
    p=(ROOT/path).resolve()
    if not p.is_relative_to(ROOT.resolve()):raise PermissionError('路径超出项目')
    return p

def loaded(aid):
    report=read(ROOT/'reports/v1412/复杂复验交接清单.json')
    row=next((r for r in report['documents'] if r['announcement_id']==aid),None)
    if not row or row['status']!='prepared_offline':raise PermissionError('未就绪或范围待裁定公告不进入API复验')
    meta,pdf=load_document(aid,training_only=True)
    sealed={m['sec_code'] for name in ('manifest.json','multitype_manifest.json') for m in read(ROOT/'data'/name) if m['split']=='test_candidate'}
    if meta['sec_code'] in sealed:raise PermissionError('公司与封存候选重叠，停止实验')
    packet_path=confined(row['request_plan']);source_path=confined(row['source_parse'])
    if sha(packet_path)!=row['request_plan_sha256']:raise ValueError('输入包哈希变化')
    packet=read(packet_path);doc=read(source_path);signature=packet['signature']
    if signature['source_sha256']!=sha(pdf) or signature['source_parse_sha256']!=sha(source_path):raise ValueError('原文签名变化')
    if doc['source_sha256']!=meta['sha256'] or signature['kind']!=meta['doc_type'] or signature['model']!=MODEL:raise ValueError('输入身份或模型不匹配')
    for name,h in signature['code'].items():
        if sha(ROOT/'pipeline'/name)!=h:raise ValueError('输入代码变化，重新准备后才能请求')
    if signature['max_input_bytes']!=CONFIG['llm']['max_input_tokens']:raise ValueError('输入配置变化')
    requests=packet['requests'];items=packet['plan']['items'];count=packet['plan']['parts']
    if len(requests)!=count or len(items)!=count or [r['part'] for r in requests]!=list(range(1,count+1)) or any(r['parts']!=count for r in requests):raise ValueError('分块编号或数量不完整')
    if [r['part'] for r in items]!=list(range(1,count+1)):raise ValueError('公共分块编号不完整')
    verify(packet,doc,meta['doc_type'])
    cfg=copy.deepcopy(CONFIG['llm']);cfg.update(enabled=True,mode='live',max_retries=0,max_output_tokens=signature['max_output_tokens'])
    cfg['timeout_seconds']=min(cfg['timeout_seconds'],180)
    client=BailianClient(config=cfg)
    parts=[]
    for r,item in zip(requests,items):
        size=len(json.dumps(client.build_body(r['messages'],r['response_format']),ensure_ascii=False).encode('utf-8'))
        if size!=item['request_bytes'] or size>signature['max_input_bytes']:raise ValueError('实际请求字节与计划不一致')
        d=part_document(doc,item['focus_ids'],item['context_ids']) if count>1 else doc
        parts.append({**r,'document':d,'wire':r['response_format']['json_schema']['schema']})
    return row,meta,doc,packet,parts,cfg

@contextmanager
def exclusive(folder):
    """OS lock releases on process exit; retained lock file is not a stale lock."""
    import msvcrt
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/'execution.lock').open('a+b') as f:
        f.seek(0,2)
        if f.tell()==0:f.write(b'0');f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise PermissionError('同一公告已有复验进程，拒绝并发请求')
        try:yield
        finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

def no_secrets(response):
    safe=copy.deepcopy(response);key=os.environ.get(CONFIG['llm']['api_key_env'],'')
    if key:
        def walk(x):
            if isinstance(x,str):return x.replace(key,'[REDACTED_API_KEY]')
            if isinstance(x,list):return [walk(v) for v in x]
            if isinstance(x,dict):return {k:walk(v) for k,v in x.items()}
            return x
        safe=walk(safe)
    return safe

def received(folder,part,response,origin):
    if origin not in ('live_bailian','simulation_fixture'):raise ValueError('响应来源无效')
    path=folder/f'part-{part}'/'received.json';record={'origin':origin,'received_at':now(),'response':no_secrets(response)}
    if path.exists():
        existing=read(path)
        if existing['origin']!=origin or existing['response']!=record['response']:raise ValueError('原始响应已存在，禁止覆盖')
        return path
    write(path,record);return path

def audit_parts(folder,doc,kind,parts,origin):
    signatures={n:sha(ROOT/'pipeline'/n) for n in AUDIT_FILES}
    receipts={r['part']:folder/f'part-{r["part"]}'/'received.json' for r in parts}
    receipt_hashes={str(i):sha(p) for i,p in receipts.items() if p.exists()}
    key=fingerprint({'code':signatures,'receipts':receipt_hashes,'origin':origin,'source':doc['source_sha256']})
    # One hash level avoids Windows MAX_PATH for atomic-save temporary filenames.
    out=ROOT/'runs/prepared-audits-v1413'/key if origin=='live_bailian' else folder/'audits'/key[:16]
    results=[];missing=[];accepted=[]
    for r in parts:
        p=receipts[r['part']]
        if not p.exists():missing.append(r['part']);continue
        raw=read(p)
        if raw['origin']!=origin:raise ValueError('模拟与真实响应不能混用')
        a=audit_response(raw['response'],r,kind,out/f'part-{r["part"]}')
        if raw['response'].get('transport_valid') is False:
            for key in ('raw_validation','reference_repaired_validation'):
                a[key]['valid']=False;a[key]['errors'].append('HTTP已收到但模型拒答/截断，不能按合法完整输出验收')
            write(out/f'part-{r["part"]}'/'audit.json',a)
        results.append({'part':r['part'],**a})
        if a['reference_repaired_validation']['valid']:accepted.append((a['reference_repaired_payload'],a['source_trace']))
    payload=None;trace=[];validation={'valid':False,'errors':['尚有缺块或校验失败'],'review_flags':[]}
    if len(accepted)==len(parts):
        try:
            payload,trace=merge(accepted);validation=validate(payload,doc,kind)
            if payload['scope_label']=='目标公告' and not payload['events']:
                validation['valid']=False;validation['errors'].append('完整目标公告零事件，须复核')
        except (ValueError,KeyError) as exc:validation={'valid':False,'errors':[str(exc)],'review_flags':[]}
    failed=[r['part'] for r in results if not r['reference_repaired_validation']['valid']]
    status='awaiting_parts' if missing else 'validation_failed' if not validation['valid'] else 'checks_passed_pending_business_review'
    result={'version':VERSION,'origin':origin,'status':status,'model_inference':origin=='live_bailian','business_quality_accepted':False,
        'independent_accuracy':False,'missing_parts':missing,'failed_parts':failed,'received_parts':len(results),'total_parts':len(parts),
        'raw_valid':bool(results) and not missing and all(a['raw_validation']['valid'] for a in results),'validation':validation,'payload':payload,'source_trace':trace,
        'part_audits':results,'receipt_hashes':receipt_hashes,'audit_code_sha256':signatures,'audit_path':str(out.relative_to(ROOT)),
        'business_values_unchanged':all(a['business_values_unchanged'] for a in results),'new_repair_HTTP_calls':0,
        'notice':'模拟仅验收工程流程；真实结果仍待业务复核。缺块或非法输出不能展示完整成功。'}
    write(out/'result.json',result);write(folder/'latest_audit.json',{'path':str((out/'result.json').relative_to(ROOT)),'status':status})
    return result

def transient(exc):
    return isinstance(exc,ModelApiError) and not isinstance(exc,FreeTierExhausted) and (exc.status_code in (429,500,502,503,504) or '模型连接失败或超时' in str(exc))

def record_free_halt(http):
    if http.get('status_code')!=403:return False
    try:
        body=json.loads(http['body']);error=body.get('error',{});code=error.get('code') or body.get('code')
        exhausted=code=='AllocationQuota.FreeTierOnly' or code=='insufficient_quota' and 'Free quota exhausted' in error.get('message','')
        if not exhausted:return False
    except (ValueError,AttributeError):return False
    path=ROOT/'runs/free_tier_halt.json'
    if not path.exists():write(path,{'time':now(),'model':MODEL,'code':code,'request_id':http['request_id'],'source':'百炼HTTP响应：免费额度耗尽','automatic_retry':False})
    return True

def ledger_ids():
    with sqlite3.connect((ROOT/'runs/free_token_ledger.sqlite').as_uri()+'?mode=ro',uri=True) as db:return {r[0] for r in db.execute('SELECT id FROM requests')}

def run_live(aid,allowance,progress=print):
    row,meta,doc,packet,parts,cfg=loaded(aid)
    folder=ROOT/'runs/prepared-live-v1413'/aid/row['request_plan_sha256']
    with exclusive(folder):
        client=BailianClient(config=cfg);calls=0;errors=[]
        for r in parts:
            pf=folder/f'part-{r["part"]}';receipt=pf/'received.json';attempt=pf/'attempt.json'
            if receipt.exists():continue
            if attempt.exists():
                errors.append({'part':r['part'],'reason':'先前请求结果不确定或失败，禁止恢复时自动重发','attempt':read(attempt)['status']});break
            if calls>=allowance:errors.append({'part':r['part'],'reason':'本批请求次数上限'});break
            gate=client.preflight()
            if not gate['ready']:errors.append({'part':r['part'],'reason':'；'.join(gate['reasons'])});break
            attempts=[]
            for number in range(1,4):
                if calls>=allowance:errors.append({'part':r['part'],'reason':'本批请求次数上限'});break
                old_ids=ledger_ids()
                attempts.append({'number':number,'status':'in_flight','time':now()})
                write(attempt,{'status':'in_flight','part':r['part'],'attempts':attempts,'max_attempts':3})
                progress(f'START {aid} part {r["part"]}/{len(parts)} attempt {number}/3',flush=True);calls+=1
                try:
                    response=client.request(r['messages'],r['response_format'],batch=True)
                    received(folder,r['part'],response,'live_bailian');attempts[-1].update(status='received',request_id=response['request_id'])
                    write(attempt,{'status':'received','part':r['part'],'attempts':attempts,'max_attempts':3});break
                except Exception as exc:
                    message=no_secrets({'error':f'{type(exc).__name__}: {exc}'})['error'];retryable=transient(exc)
                    ids=sorted(ledger_ids()-old_ids)
                    attempts[-1].update(status='failed_or_uncertain',error=message,request_ids=ids,retryable=retryable)
                    for request_id in ids:
                        http=ROOT/'runs/http_transport'/request_id/'response.json'
                        if http.exists():
                            saved=read(http);write(pf/f'http-attempt-{number}.json',saved);record_free_halt(saved)
                    write(attempt,{'status':'retryable_failure' if retryable else 'nonretryable_failure','part':r['part'],'attempts':attempts,'max_attempts':3})
                    if retryable and number<3 and calls<allowance:
                        time.sleep(number*2);continue
                    errors.append({'part':r['part'],'reason':message,'retryable':retryable,'attempts':number,'fatal':isinstance(exc,FreeTierExhausted) or getattr(exc,'status_code',None) in (401,403)});break
            if not receipt.exists():break
        result=audit_parts(folder,doc,meta['doc_type'],parts,'live_bailian')
        result.update(announcement_id=aid,doc_type=meta['doc_type'],title=meta['title'],parts=len(parts),new_api_calls=calls,
            errors=errors,stopped_after_transport_error=bool(errors),response_directory=str(folder.relative_to(ROOT)),
            token_usage=[read(folder/f'part-{r["part"]}'/'received.json')['response']['usage'] for r in parts if (folder/f'part-{r["part"]}'/'received.json').exists()])
        write(folder/'run.json',result);return result

def recover_failed_http(aid,verified_request_ids=None):
    """Import a received HTTP diagnostic, without guessing or sending another request."""
    row,meta,doc,packet,parts,cfg=loaded(aid)
    folder=ROOT/'runs/prepared-live-v1413'/aid/row['request_plan_sha256']
    with exclusive(folder):
        for r in parts:
            pf=folder/f'part-{r["part"]}';p=pf/'received.json'
            if p.exists():continue
            candidates=list(pf.glob('http-attempt-*.json'))
            # Legacy receipts require an explicitly verified request ID; never infer
            # announcement identity from the latest response or a nearby timestamp.
            if not candidates and verified_request_ids and r['part'] in verified_request_ids:
                path=ROOT/'runs/http_transport'/verified_request_ids[r['part']]/'response.json'
                if path.exists():candidates.append(path)
            if len(candidates)!=1:continue
            http=read(candidates[0])
            if http['status_code']!=200:continue
            data=json.loads(http['body']);choice=data['choices'][0]
            received(folder,r['part'],{'text':choice['message'].get('content') or '',
                'model':data.get('model'),'usage':data.get('usage',{}),'request_id':http['request_id'],
                'finish_reason':choice.get('finish_reason'),'transport_valid':False,
                'diagnostic_recovery':True,'notice':'失败HTTP原始输出恢复，不重新请求、不认作完整输出'},'live_bailian')
            write(pf/'failed_http.json',http)
        result=audit_parts(folder,doc,meta['doc_type'],parts,'live_bailian')
        result.update(announcement_id=aid,doc_type=meta['doc_type'],title=meta['title'],parts=len(parts),new_api_calls=0,errors=[],
            response_directory=str(folder.relative_to(ROOT)),token_usage=[read(folder/f'part-{r["part"]}'/'received.json')['response']['usage'] for r in parts if (folder/f'part-{r["part"]}'/'received.json').exists()])
        write(folder/'run.json',result);return result
