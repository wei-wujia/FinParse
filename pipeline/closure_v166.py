"""Administrative old-to-new closure. Never imported by extraction or prompts."""
import re,copy
from collections import Counter
from .common import ROOT,read,write,sha,now

def compact(v):return re.sub(r'\s+','',str(v)).replace('（','(').replace('）',')')
def equal(a,b):
    if a is None or b is None:return a is b
    if isinstance(a,(int,float)) and not isinstance(a,bool) and isinstance(b,(int,float)) and not isinstance(b,bool):return abs(a-b)<=max(1e-9,abs(a)*1e-10)
    return type(a)==type(b) and compact(a)==compact(b)
def proof_valid(e,f,doc):
    v=e.get('evidence',{}).get(f,{})
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    ids=v.get('block_ids',[]);qs=v.get('quotes',[])
    return bool(ids and qs and len(ids)==len(qs) and all(i in bs and q and q in bs[i]['text'] and bs[i]['page'] in v.get('page',[]) for i,q in zip(ids,qs)))
def near(a,b):
    return abs((a[0]+a[2])/2-(b[0]+b[2])/2)<12 and abs((a[1]+a[3])/2-(b[1]+b[3])/2)<8
def map_candidate(c,f,events,doc,reference):
    key=c.get('source_event_key');refs=c.get('evidence',[]);ids={x['block_id'] for x in refs}
    ref=[e for e in reference if e.get('source_event_key')==key]
    hits=[]
    for e in events:
        ev=e.get('evidence',{}).get(f,{})
        direct=bool(ids.intersection(ev.get('block_ids',[])))
        subject_ok=False
        for se in ref:
            sf='subject_name' if 'subject_name' in e else 'winning_entity'
            sn=compact(se.get(sf) or '');en=compact(e.get(sf) or '')
            discriminators=[k for k in ('shares','project_identifier','amount','direction') if se.get(k) is not None and e.get(k) is not None]
            subject_ok=bool(sn and en and (sn in en or en in sn) and discriminators and all(equal(se[k],e[k]) for k in discriminators))
            if subject_ok:break
        # One-to-one direct value without a subject match is insufficient if
        # there are independently repeated rows with the same field value.
        identifier=bool(key and compact(key)==compact(e.get('project_identifier')))
        single_document=(key=='公告关联原文' and len(events)==1)
        common_field=(key=='公告关联原文' and f in ('announcement_date','currency','tenderer'))
        if direct or subject_ok or identifier or single_document or common_field:hits.append(e)
    good=[e for e in hits if equal(e.get(f),c['value']) and proof_valid(e,f,doc)]
    if len(good)==1:return {'status':'已修复','event_id':good[0]['record_id'],'value':good[0][f],'evidence':good[0]['evidence'][f],'mapping':'同字段直接来源或主体及交易限定一致；唯一候选'}
    if len(good)>1:
        if key=='公告关联原文' and f in ('announcement_date','currency','tenderer') and len(good)==len(events):return {'status':'已修复','event_ids':[e['record_id'] for e in good],'values':[e[f] for e in good],'evidence':[e['evidence'][f] for e in good],'mapping':'原候选为公告共同字段；逐事件保留，不合并独立交易'}
        return {'status':'证据不足','event_ids':[e['record_id'] for e in good],'reason':'同值存在多条独立行，缺少唯一交易定位；不按行号猜测配对'}
    if len(hits)==1:return {'status':'仍遗漏' if hits[0].get(f) is None else '证据不足','event_id':hits[0]['record_id'],'value':hits[0].get(f),'reason':'已定位对应事件，但字段仍为空' if hits[0].get(f) is None else '旧候选措辞或业务值与新版不同，不能仅按共享证据判断等价；保留双方值继续核验'}
    return {'status':'证据不足','event_ids':[e['record_id'] for e in hits],'reason':'旧占位事件与新版物理交易不能唯一对应；候选及原页依据保留'}
def build():
    runs={x['announcement_id']:x for x in read(ROOT/'reports/engineering-v165.json')['runs']}
    if (ROOT/'reports/engineering-v166.json').exists():runs.update({x['announcement_id']:x for x in read(ROOT/'reports/engineering-v166.json')['runs']})
    if (ROOT/'reports/pledge-review-runs-v166.json').exists():runs.update({x['announcement_id']:x for x in read(ROOT/'reports/pledge-review-runs-v166.json')})
    docs={};results={}
    for aid,r in runs.items():
        docs[aid]=read(ROOT/'runs'/r['run_id']/'parsed.json');results[aid]=read(ROOT/'runs'/r['run_id']/'result.json')
    rows=[]
    for old in read(ROOT/'reviews/v163/null-decisions.json'):
        if old['category']!='抽取遗漏':continue
        aid=old['announcement_id'];refpath=ROOT/'runs'/('ai-source-v165-'+aid)/'result.json'
        reference=read(refpath)['events'] if refpath.exists() else []
        mapped=[map_candidate(c,old['field'],results[aid]['events'],docs[aid],reference) for c in old.get('recovery_candidates',[])]
        status='已修复' if mapped and all(m['status']=='已修复' for m in mapped) else '仍遗漏' if any(m['status']=='仍遗漏' for m in mapped) else '证据不足'
        rows.append({'id':old['review_id'],'announcement_id':aid,'field':old['field'],'old_event_index':old['event_index'],'old_category':old['category'],'status':status,'reason':'逐候选按来源与交易限定检查，不以新版总事件数代替字段闭环','candidate_mappings':mapped,'old_candidates':old.get('recovery_candidates',[]),'run_id':runs[aid]['run_id'],'source':'reviews/v163/null-decisions.json','source_sha256':sha(ROOT/'reviews/v163/null-decisions.json'),'checked_at':now(),'not_independent_accuracy':True})
    sources=read(ROOT/'reports/source-registration-v166.json')
    pledge=[]
    for n,old in enumerate(read(ROOT/sources['pledge14']['path']),1):
        aid=old['announcement_id'];f=old['field'];doc=docs.get(aid);events=results.get(aid,{}).get('events',[])
        # Source insufficiency is not resolved by substituting an ordinary role
        # or interpreting 9999 as a conventional due date.
        plausible=[e for e in events if any(i in old.get('block_ids',[]) for i in e.get('evidence',{}).get('pledged_shares',{}).get('block_ids',[]))]
        if not plausible and len(events)==1:plausible=events
        status='证据不足';why=old['reason']
        if f=='shareholder_role' and plausible and all(e.get(f) is None and e.get('null_reasons',{}).get(f) for e in plausible):why+=' 新版保留空值及原因，已消除旧身份猜测；信息不足仍未解除。'
        if f=='pledge_end_date':why+=' 新版应保留9999日期原文，确定端点为空；需登记或更正材料说明业务含义。'
        pledge.append({'id':'pledge14-'+str(n),'announcement_id':aid,'field':f,'status':status,'reason':why,'required_evidence':old['required_evidence'],'mapped_event_ids':[e['record_id'] for e in plausible],'current_values':[e.get(f) for e in plausible],'source':sources['pledge14']['path'],'source_sha256':sources['pledge14']['sha256'],'original_record':old,'checked_at':now()})
    oldrun=ROOT/'history/pledge37-original'
    old_result=read(oldrun/'result.json');old_parsed=read(oldrun/'parsed.json');old_bs={b['block_id']:b for p in old_parsed['pages'] for b in p['blocks']}
    new_events=results['1225426711']['events'];newdoc=docs['1225426711'];new_bs={b['block_id']:b for p in newdoc['pages'] for b in p['blocks']}
    links={}
    for e in old_result['events']:
        targets=[]
        for ne in new_events:
            if not equal(e.get('pledged_shares'),ne.get('pledged_shares')):continue
            old_cells=[old_bs[i] for i in e.get('evidence',{}).get('pledged_shares',{}).get('block_ids',[]) if i in old_bs and old_bs[i]['block_type']=='table_cell' and re.search(r'\d',old_bs[i]['text'])]
            new_cells=[new_bs[i] for i in ne.get('evidence',{}).get('pledged_shares',{}).get('block_ids',[]) if i in new_bs and new_bs[i]['block_type']=='table_cell' and re.search(r'\d',new_bs[i]['text'])]
            if any(a['page']==b['page'] and near(a['bbox'],b['bbox']) for a in old_cells for b in new_cells):targets.append(ne)
        links[e['record_id']]=targets
    hints=[]
    for n,old in enumerate(read(ROOT/sources['pledge37']['path']),1):
        head=old['reason'].split(':',1)[0]
        eid,f=head.split('/',1) if '/' in head else (None,head)
        es=links.get(eid,[]);reason='';status='证据不足'
        if len(es)==1:
            e=es[0];ev=e.get('evidence',{}).get(f,{})
            if e.get(f) is None and e.get('null_reasons',{}).get(f):
                status='已修复';reason='原字段为空时现已有具体原因；旧缺原因/OCR引用提示已过期。字段是否未披露或含义不足仍单列，不填值。'
            elif e.get(f) is not None and proof_valid(e,f,newdoc):
                number_cells=[new_bs[i] for i in ev['block_ids'] if new_bs[i]['block_type']=='table_cell' and re.fullmatch(r'[\d,.，%％]+',compact(new_bs[i]['text']))]
                if number_cells and all(b.get('source')!='ocr' or b.get('confidence',0)>=.85 for b in number_cells):status='已修复';reason='已重新识别且关键数值格置信度≥0.85，引用有效；旧未知置信度状态过期。仍不代表业务含义或原图正确率。'
        if not reason:reason='9999年业务含义仍缺登记或更正说明；当前确定端点为空，原文与条件类别保留。' if eid is None and f=='pledge_end_date' else '不能唯一映射原物理行或当前引用未满足核验条件，保留提示。'
        hints.append({'id':'pledge37-'+str(n),'announcement_id':old['announcement_id'],'field':f,'old_event_id':eid,'status':status,'reason':reason,'mapped_event_ids':[e['record_id'] for e in es],'source':sources['pledge37']['path'],'original_record':old,'checked_at':now()})
    out={'version':'1.6.6','time':now(),'omissions':rows,'pledge14':pledge,'historical37':hints,'counts':{k:dict(Counter(x['status'] for x in data)) for k,data in [('omissions',rows),('pledge14',pledge),('historical37',hints)]},'notice':'逐项行政复核；AI参考、自动规则和真实模型分别保留，非独立质量成绩'}
    assert len(rows)==230 and len(pledge)==14 and len(hints)==37
    write(ROOT/'reports/issue-closure-v166.json',out);return out
