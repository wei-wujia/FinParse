"""Administrative mapping only. Legacy candidates never enter extraction."""
import re
from collections import Counter
from .common import ROOT,read,write,sha,now
from .closure_v166 import equal,proof_valid,compact,near

def keynorm(v):
    s=compact(v or '').replace('-','').replace('标段','').replace('、包','、')
    return s

def procurement_key(v):
    s=compact(v or '');code=re.search(r'SG\d{4}-\d{4}-\d{5}',s)
    if not code:return None
    suffix=s[code.end():];pk=re.search(r'包(\d+(?:、(?:包)?\d+)*)',suffix)
    if not pk:return None
    return code[0],tuple(re.findall(r'\d+',pk[1]))

def pick(c,field,events,doc,reference):
    key=c.get('source_event_key');old=[x for x in reference if x.get('source_event_key')==key]
    from .equity_sources import identity_names
    named=[e for e in events if compact(key or '') in {compact(n) for n in identity_names(e.get('subject_name'),doc)}] if key else []
    if len(named)==1:return named,'原文明示主体/简称唯一对应；原候选的全称仍单独比较'
    stable={procurement_key(x.get('project_identifier')) for x in old}-{None}
    stable_hits=[e for e in events if procurement_key(e.get('project_identifier')) in stable]
    if len(stable_hits)==1:return stable_hits,'原候选对应参考事件的完整分标编号及包号均一致；不靠共享段落配对'
    # An explicit identifier or project + lot is stronger than a shared
    # header / issuer reference. Never union a unique match with weaker hits.
    matching=[]
    if key and key!='公告关联原文':
        for e in events:
            project=e.get('project_name') or '';identifier=e.get('project_identifier') or ''
            packages=re.search(r'包\d+(?:、包?\d+)*',identifier)
            keys=[identifier,project,project+identifier,project+(packages[0] if packages else '')]
            if any(keynorm(key)==keynorm(v) for v in keys):matching.append(e)
        if len(matching)==1:return matching,'唯一项目/标段标识，优先于共享引用'
    # Match named parties through *explicit source aliases*, then transaction
    # discriminators. Names alone cannot merge repeated independent rows.
    pairs=[]
    for e in events:
        for se in old:
            if 'subject_name' in e:
                same=compact(se.get('subject_name') or '') in {compact(n) for n in identity_names(e.get('subject_name'),doc)}
                if not same:continue
            else:
                # Project+lot key may be present in the current project string.
                if keynorm(key)!=keynorm(e.get('project_name')):continue
            discriminators=[f for f in ('company_amount','shares','holding_before','amount','project_identifier') if se.get(f) is not None and e.get(f) is not None]
            if discriminators and not equal(se[discriminators[0]],e[discriminators[0]]):continue
            pairs.append(e)
    pairs=list({e['record_id']:e for e in pairs}.values())
    if len(pairs)==1:return pairs,'实名主体/明确简称与交易限定，唯一事件'
    ids={x['block_id'] for x in c.get('evidence',[])};bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    physical={i for i in ids if i in bs and bs[i]['block_type']=='table_cell' and re.fullmatch(r'[\d,.，%％]+',compact(bs[i]['text']))}
    anchors=[e for e in events if e.get('source_anchor') in physical]
    if len(anchors)==1:return anchors,'唯一物理数值格锚点'
    if key=='公告关联原文':return events,'公告共同候选；每条独立事件分别核验，不合并'
    if matching:return matching,'项目匹配未唯一'
    # Text overlap is only a final weak diagnostic, never resolves equal rows.
    return [e for e in events if ids.intersection(e.get('evidence',{}).get(field,{}).get('block_ids',[]))],'共享引用不足以唯一定位'

def equivalent(c,field,e,doc):
    if equal(e.get(field),c['value']):return '值相同'
    a,b=c['value'],e.get(field)
    if not isinstance(a,str) or not isinstance(b,str):return None
    if field=='subject_name':
        from .equity_sources import identity_names
        if compact(a) in {compact(n) for n in identity_names(b,doc)}:return '原文明示完整名称与简称相同主体'
    if field in ('project_name','project_identifier'):
        if keynorm(a)==keynorm(b):return '同一项目/标段标识；只规范标段后缀与分隔符'
        if field=='project_identifier' and procurement_key(a) and procurement_key(a)==procurement_key(b):return '同一完整分标编号与逐个包号；产品描述另存，不据共享段落配对'
    if field=='change_method' and compact(a).removesuffix('交易')==compact(b).removesuffix('交易'):return '同一交易方式；仅省略交易字样'
    if field=='consortium_members':
        # Completeness notes remain structured qualifiers; they are not names.
        clean=lambda s:re.sub(r'\((?:牵头方[；;]?)?其他(?:联合体)?成员未列名\)','',compact(s))
        if clean(a)==clean(b) and e.get('qualifiers',{}).get('consortium_members'):return '明确列名成员相同；成员未列全说明已另存，不补造未列名主体'
    if field in ('amount_raw','company_amount_raw','shares_raw'):
        from .source_rules import value
        unit='(?:亿元|万元|元)' if 'amount' in field else '(?:亿股|万股|股)'
        rx=r'(\d[\d,，]*(?:\.\d+)?'+unit+r')';av=[value(x) for x in re.findall(rx,compact(a))];bv=[value(x) for x in re.findall(rx,compact(b))]
        if len(av)==len(bv)==1 and av==bv:
            bounds=['不超过','不低于','上限','下限']
            if any((s in a)!=(s in b) for s in bounds):return None
            if '约' in a and '约' not in b and '约' not in str(e.get('qualifiers',{})):return None
            return '同一明确单位数值与同一计划界限；标签/引文长短不同，约数限定另存'
    if field=='conditions_raw' and len(compact(a))>=12 and compact(a) in compact(b):
        if {x['block_id'] for x in c.get('evidence',[])}.intersection(e.get('evidence',{}).get(field,{}).get('block_ids',[])):return '新版包含同一原文条件句及更多上下文'
    if field=='duration_raw':
        clean=lambda s:re.sub(r'PPP|本项目|项目|本标段|合作期限|合作期|总工期|工期|为|[:：]','',compact(s))
        if clean(a)==clean(b):return '同一期限及建设期限定，仅字段标签不同'
    return None

def map_candidate(c,field,events,doc,reference):
    hits,method=pick(c,field,events,doc,reference)
    good=[e for e in hits if equivalent(c,field,e,doc) and proof_valid(e,field,doc)]
    common=c.get('source_event_key')=='公告关联原文'
    if good and (len(hits)==len(good)==1 or common and len(good)==len(events)):
        return {'status':'已修复','event_ids':[e['record_id'] for e in good],'values':[e[field] for e in good],'evidence':[e['evidence'][field] for e in good],'mapping':method,'equivalence':[equivalent(c,field,e,doc) for e in good]}
    if len(hits)==1:
        e=hits[0]
        return {'status':'仍遗漏' if e.get(field) is None else '证据不足','event_id':e['record_id'],'value':e.get(field),'evidence':e.get('evidence',{}).get(field),'mapping':method,'reason':'已唯一对应事件，但字段仍为空' if e.get(field) is None else '事件已唯一对应，旧值与新值语义尚未核实；不靠归一化吞掉口径差异'}
    return {'status':'证据不足','event_ids':[e['record_id'] for e in hits],'mapping':method,'reason':'独立交易行无法唯一配对或共同字段未逐事件证实；保留原候选，不按行号或同值合并'}

def build():
    runs={x['announcement_id']:x for x in read(ROOT/'reports/engineering-v165.json')['runs']}
    if (ROOT/'reports/engineering-v166.json').exists():runs.update({x['announcement_id']:x for x in read(ROOT/'reports/engineering-v166.json')['runs']})
    if (ROOT/'reports/engineering-v167.json').exists():runs.update({x['announcement_id']:x for x in read(ROOT/'reports/engineering-v167.json')['runs']})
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
    out={'version':'1.6.7','time':now(),'omissions':rows,'pledge14':pledge,'historical37':hints,'counts':{k:dict(Counter(x['status'] for x in data)) for k,data in [('omissions',rows),('pledge14',pledge),('historical37',hints)]},'notice':'逐项行政复核；AI参考、自动规则和真实模型分别保留，非独立质量成绩'}
    assert len(rows)==230 and len(pledge)==14 and len(hints)==37
    write(ROOT/'reports/issue-closure-v167.json',out);return out
