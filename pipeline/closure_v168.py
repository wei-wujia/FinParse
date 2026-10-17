"""Administrative review only. Never imported by extraction or model input."""
import re
from collections import Counter
from .common import ROOT,read,write,sha,now
from .closure_v167 import pick,equivalent
from .closure_v166 import proof_valid,compact,equal

def safe_pick(c,field,events,doc,reference):
    from .equity_sources import identity_names
    key=c.get('source_event_key')
    if field=='subject_name':
        hits=[e for e in events if compact(e.get(field) or '')==compact(c['value'])]
        if len(hits)==1:return hits,'主体全称与原表字面一致；不据此推定正文简称'
    if key and key!='公告关联原文' and events and 'subject_name' in events[0]:
        # Legacy keys may append a literal event discriminator, not part of
        # the person name. Require its event type/status as well.
        suffix=re.fullmatch(r'(.+)-(增持完成|减持计划)',key)
        namekey=suffix[1] if suffix else key
        def compatible(e):
            return not suffix or e.get('event_type')==('增持' if suffix[2]=='增持完成' else '减持') and e.get('event_status')==('已完成' if suffix[2]=='增持完成' else '拟发生')
        hits=[e for e in events if compact(namekey) in {compact(n) for n in identity_names(e.get('subject_name'),doc)} and compatible(e)]
        if len(hits)==1:return hits,'原文明示主体/简称唯一对应'
        if not hits:
            from .equity_sources import aliases
            full={compact(a['full']) for a in aliases(doc) if compact(a['short'])==compact(namekey)}
            suspected=[e for e in events if any(compact(z['prose_name']) in full for z in e.get('source_identity_conflicts',[]))]
            if len(suspected)==1:return suspected,'仅对应到明确记录的全称冲突待核项；不确认身份等价、不继承正文数据'
            return [],'原文简称无法唯一关联表单全称；禁止回退到另一主体的共享引用'
        return hits,'同名独立行不合并，需交易限定'
    return pick(c,field,events,doc,reference)

def equivalent168(c,field,e,doc):
    same=equivalent(c,field,e,doc)
    if same:return same
    a,b=c['value'],e.get(field)
    if not isinstance(a,str) or not isinstance(b,str):return None
    if field=='winning_entity':
        clean=lambda s:re.sub(r'【注\d+】','',compact(s)).removeprefix('联合体牵头方')
        if clean(a)==clean(b):return '同一原表主体，牵头方身份及注号保留，不把主体改为整条联合体'
    if field=='company_amount_raw':
        from .source_rules import value
        m=re.fullmatch(r'子公司合同金额(\d[\d,，]*(?:\.\d+)?元)',compact(a))
        if m and value(m[1])==e.get('company_amount') and '子公司合同金额' in compact(b):return '同一直接金额格及元单位表头；旧串与新版引文顺序不同'
    if field=='consortium_members':
        clean=lambda s:re.sub(r'\(原[^)]+\)','',compact(s)).replace('与','；')
        if clean(a)==clean(b):return '同一注释的成员名单，新版保留原公司名称附注'
    return None

def candidate(c,field,events,doc,reference,aid):
    hits,method=safe_pick(c,field,events,doc,reference)
    checked=[]
    for e in hits:
        same=equivalent168(c,field,e,doc)
        status='已修复' if same and proof_valid(e,field,doc) else '仍遗漏' if e.get(field) is None else '证据不足'
        reason=same or '字段缺少唯一直接证据' if status=='仍遗漏' else same or '新旧业务含义尚未确定'
        ev=e.get('evidence',{}).get(field)
        # Source-page review of this tranche. Decisions are deliberately kept
        # out of the generic extractor; they never supply business values.
        if aid=='1225434080':
            if field in ('amount','amount_raw','amount_scope') and e.get(field) is None and e.get('company_amount') is not None:
                status='原文未披露';reason='原页列名为子公司合同金额；本标段无明确总额，旧候选把公司份额当总额不适用。公司份额已保留，禁止补算。';ev=e['evidence']['company_amount']
            if field=='consortium_members' and e.get(field) is None and re.search('[、，,]',e.get('winning_entity') or ''):
                status='旧候选不适用';reason='原页同格列名多个中标子公司，未明确该行组成联合体；不能把共同中标名单直接转为联合体名单。';ev=e['evidence']['winning_entity']
        if aid=='1225361481':
            if field=='subject_role' and any(x['value']==c['value'] for x in e.get('additional_identities',[])):
                status='已裁定';reason='主字段保留转让方/受让方交易角色；原文控股股东、董事总裁另存additional_identities及来源，未丢弃身份。';ev=next(x for x in e['additional_identities'] if x['value']==c['value'])
            if field=='date_raw' and e.get('date_kind')=='条件日期' and '条件获全部满足' in (e.get(field) or '') and '三十个交易日' in e[field]:
                status='已修复';reason='原页5明确条件满足后三十个交易日办理过户；新版保留逐字原文，旧候选是概述。标准起止日继续为空。'
        if aid=='1225337942' and field=='ratio_denominator' and e.get('change_ratio') is None:
            status='旧候选不适用';reason='本次比例仅披露双主体合计0.96%，个人当次比例未披露；没有个人比例时不填分母来伪装个人数据完整。';ev=e['evidence']['subject_name']
        elif e.get('source_identity_conflicts') and e.get(field) is None:
            status='证据不足';reason='已定位表单的全称冲突待核项，但无法证明正文简称与其同一主体；保持空值，不转为已修复或借另一主体数据。';ev=e['evidence']['subject_name']
        checked.append({'event_id':e['record_id'],'status':status,'value':e.get(field),'evidence':ev,'reason':reason,'equivalence':same,'null_reason':e.get('null_reasons',{}).get(field),'mapping':method})
    if not checked:return {'status':'证据不足','event_ids':[],'mapping':method,'reason':'主体名称冲突或无唯一交易对应；不继承邻行/同段值','candidate':c}
    unresolved=[x for x in checked if x['status'] in ('仍遗漏','证据不足')]
    status='仍遗漏' if any(x['status']=='仍遗漏' for x in unresolved) else '证据不足' if unresolved else '已修复' if all(x['status']=='已修复' for x in checked) else '已裁定'
    return {'status':status,'event_ids':[x['event_id'] for x in checked],'mapping':method,'checks':checked,'candidate':c}

def build():
    runs={x['announcement_id']:x for x in read(ROOT/'reports/engineering-v168.json')['runs']}
    old=read(ROOT/'reports/issue-closure-v167.json');rows=[]
    for previous in old['omissions']:
        aid=previous['announcement_id'];r=runs[aid];doc=read(ROOT/'runs'/r['run_id']/'parsed.json');es=read(ROOT/'runs'/r['run_id']/'result.json')['events'];ref=ROOT/'runs'/('ai-source-v165-'+aid)/'result.json';reference=read(ref)['events'] if ref.exists() else []
        mapped=[candidate(c,previous['field'],es,doc,reference,aid) for c in previous['old_candidates']]
        statuses=[x['status'] for x in mapped]
        status='仍遗漏' if '仍遗漏' in statuses else '证据不足' if '证据不足' in statuses else '已修复' if statuses and all(s=='已修复' for s in statuses) else '已裁定'
        rows.append({**previous,'status':status,'previous_status_v167':previous['status'],'candidate_mappings':mapped,'run_id':r['run_id'],'checked_at':now(),'review_method':'AI原页核验（本批3份10页）＋通用规则回归' if aid in ('1225434080','1225361481','1225337942') else '本版训练源规则回归；未新增原页裁定','reason':'已裁定与已修复分开统计，旧候选口径错误不当作模型改进'})
    out={'version':'1.6.8','time':now(),'omissions':rows,'pledge14':old['pledge14'],'historical37':old['historical37'],'counts':{'omissions':dict(Counter(x['status'] for x in rows)),'pledge14':old['counts']['pledge14'],'historical37':old['counts']['historical37']},'candidate_dispositions':dict(Counter(z['status'] for x in rows for m in x['candidate_mappings'] for z in m.get('checks',[m]))),'notice':'行政问题闭环，原页裁定与自动修复分开；非独立准确率'}
    assert len(rows)==230
    write(ROOT/'reports/issue-closure-v168.json',out);return out
