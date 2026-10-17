"""Independent conservative business gates, using only parsed source geometry."""
import re
from collections import Counter
from .source_rules import bid_inventory,norm,value

VERSION='business-gate-1.6.16'
def check(payload,doc,kind,inventory=None,source_trace=()):
    from .source_disclosures import scope_proof
    proof=scope_proof(doc,kind)
    if proof:
        errors=[] if (payload or {}).get('scope_label')==proof['scope_label'] and not (payload or {}).get('events') else [{'category':'business','path':'scope_label','reason':'本次非交易事项与历史背景混用；不得把历史购买或拟发行作为新增实际事件','source_ids':proof['source_ids']}]
        return {'version':VERSION,'valid':not errors,'errors':errors,'warnings':[],'coverage':{'source_rows':0,'accounted_rows':0,'unresolved_rows':0,'inventory':[]},'scope_proof':proof,'notice':'非目标事项有原文依据；不代表独立抽取质量'}
    from .source_disclosures import unresolved_mixed_stages
    unresolved=unresolved_mixed_stages(doc,kind)
    if unresolved:
        return {'version':VERSION,'valid':False,'errors':[unresolved],'warnings':[],'coverage':{'source_rows':0,'accounted_rows':0,'unresolved_rows':1,'inventory':[]},'notice':'混合事项的逐项阶段与金额未披露；模型候选也不能消除原文不足'}
    from .semantic_sources import inventory as semantic_inventory,issues as semantic_issues,matches as semantic_match
    shared=semantic_inventory(doc,kind)
    errors=semantic_issues(payload,doc,kind);warnings=[];events=(payload or {}).get('events',[])
    def fail(path,why,refs=None):errors.append({'category':'business','path':path,'reason':why,'source_ids':refs or []})
    if (payload or {}).get('scope_label')=='待复核':fail('scope_label','公告范围尚未完成判定；不能显示完整业务成功')
    if (payload or {}).get('scope_label')=='目标公告' and not events:
        fail('events','目标公告必须形成独立事件；零事件不能证明目标范围已完整处理')
    if inventory is None:
        # Recompute from source rather than trusting a saved candidate's claimed
        # coverage. No OCR/model call and no label/review input is involved.
        recovered=[]
        if doc.get('document') and kind in ('bid','equity'):
            from .source_rules import bid,equity
            from .source_business import direct_rows
            try:
                rows=direct_rows(doc,kind)
                if rows:recovered=[{'anchor':e['source_anchor'],'source_ids':[e['source_anchor']]} for e in rows]
                else:_,trace=(bid if kind=='bid' else equity)(doc,{'scope_label':'待复核','scope_reason':'独立源覆盖检查','events':[]});recovered=trace
            except (KeyError,ValueError,TypeError) as exc:warnings.append({'reason':'独立源清单未完整构建：'+str(exc)})
        if kind=='pledge':inventory=[{'anchor':r['anchor'],'source_ids':[r['anchor']]} for r in doc.get('table_structure',{}).get('transactions',[])]
        elif kind=='bid':
            inventory=recovered or [{'anchor':r['anchor'],'source_ids':[b['block_id'] for b in r['refs']],'amount':r['amount'],'identifier':r['identifier']} for r in bid_inventory(doc)]
            if not inventory:inventory=[{'anchor':r['anchor'],'source_ids':[r['anchor']]} for r in doc.get('multitype_structure',{}).get('transactions',[])]
        else:inventory=recovered or [{'anchor':r['anchor'],'source_ids':[r['anchor']]} for r in doc.get('multitype_structure',{}).get('transactions',[])]
    if shared:inventory=shared
    priced=[]
    if kind=='bid':
        from .bid_anchors import bindings
        priced=bindings(doc)
    accounted=[]
    focal=doc.get('disclosed_focal_scope_v150',{})
    if kind=='bid' and inventory and type(focal.get('disclosed_focal_bid_events'))==int and len(events)!=focal['disclosed_focal_bid_events']:
        fail('events','核心项目中标与本次投资事项必须分离；事件数不符明确披露的核心中标项目，背景投资主体不能新增为中标事件',focal.get('source_ids',[]))
    trace_ids=Counter(t.get('record_id') for t in source_trace)
    trace_anchors={t['record_id']:t.get('transaction_anchor') for t in source_trace if trace_ids[t.get('record_id')]==1}
    trace_identity={t['record_id']:t.get('semantic_key') or t.get('transaction_anchor') for t in source_trace if trace_ids[t.get('record_id')]==1}
    anchor_field={'pledge':'pledged_shares','bid':'project_name','equity':'shares'}[kind]
    # Only literal evidence for the field, never neighbouring rows.
    for row in inventory:
        matches=[]
        for e in events:
            if row.get('semantic_key') and shared:
                if semantic_match(e,row):matches.append(e)
                continue
            anchor=e.get('source_anchor') or trace_anchors.get(e.get('record_id'))
            if anchor==row['anchor']:matches.append(e);continue
            if kind=='bid' and anchor and priced:
                from .bid_anchors import unique_match
                same=unique_match(e,anchor,priced)
                if same and same['logical_anchor']==row['anchor']:matches.append(e);continue
            if anchor:continue # Explicit different physical anchor, including model-selected source trace.
            ids=set(e.get('evidence',{}).get(anchor_field,{}).get('block_ids',[]))
            if kind=='bid':ids.update(e.get('evidence',{}).get('amount',{}).get('block_ids',[]))
            if not ids.intersection(row['source_ids']):continue
            if row.get('amount') is not None and e.get('amount')!=row['amount']:continue
            if row.get('identifier') and norm(row['identifier']) not in norm(e.get('project_identifier') or e.get('project_name') or ''):continue
            matches.append(e)
        if not matches:fail('events','独立源交易/项目行未被覆盖',row['source_ids'])
        elif len(matches)>1:fail('events','同一物理源交易行被重复抽取；不能按相同股数合并其他独立行',row['source_ids'])
        else:accounted.append(row.get('semantic_key') or row['anchor'])
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    from .source_business import direct_rows as direct_source_rows
    direct_bindings=direct_source_rows(doc,kind) if kind in ('equity','bid') else []
    def refs(e,f):return [bs[i] for i in e.get('evidence',{}).get(f,{}).get('block_ids',[]) if i in bs]
    seen=Counter()
    exact_proofs={}
    for n,e in enumerate(events):
        root=f'events[{n}]';subject=e.get('shareholder_name' if kind=='pledge' else 'winning_entity' if kind=='bid' else 'subject_name')
        if direct_bindings:
            from .event_identity import participant_names
            anchor=e.get('source_anchor') or trace_anchors.get(e.get('record_id'))
            cited=set(e.get('evidence',{}).get(anchor_field,{}).get('block_ids',[]))
            owned=[r for r in direct_bindings if r['source_anchor']==anchor or (not anchor and r['source_anchor'] in cited)]
            def same_subject(row):
                expected=row.get('subject_name',row.get('winning_entity'))
                if participant_names(subject)==participant_names(expected):return True
                if kind=='equity':
                    from .equity_sources import identity_names
                    return norm(subject) in identity_names(expected,doc)
                return False
            if owned and not any(same_subject(r) for r in owned):
                fail(root+'.'+('subject_name' if kind=='equity' else 'winning_entity'),
                     '交易锚点属于其他主体；物理行定位不能替代该行主体绑定',
                     [i for r in owned for i in r['evidence']['subject_name' if kind=='equity' else 'winning_entity']['block_ids']])
        if kind in ('bid','equity') and e.get('currency')=='CNY':
            from .field_proofs import currency_proof
            proof=currency_proof(e,doc)
            if proof['rejected_background_ids'] and not proof['valid']:fail(root+'.currency','其他公司的注册资本或财务金额不能证明本次交易币种',proof['rejected_background_ids'])
        if subject and re.fullmatch(r'(合计|总计|小计)[：:]?',norm(subject)):fail(root,'合计行不能作为独立业务事件')
        from .event_identity import source_identity
        # A copied record with a fresh record_id must not escape duplicate
        # checks by omitting its trace. Identical complete citations prove the
        # same event; another physical row with the same values remains valid.
        exact=source_identity({k:v for k,v in e.items() if k not in ('source_anchor','source_semantic_key')},kind)
        if exact:
            physical=e.get('source_semantic_key') or e.get('source_anchor') or trace_identity.get(e.get('record_id'))
            previous=exact_proofs.setdefault(exact,set())
            if previous and (not physical or None in previous or physical in previous):fail(root,'同一事件的完整源引用重复；更换记录编号不能创建独立事件')
            previous.add(physical)
        key=e.get('source_semantic_key') or e.get('source_anchor') or trace_identity.get(e.get('record_id'))
        if key:seen[key]+=1
        if e.get('event_type') is None or e.get('event_status') is None:fail(root,'事件类型或状态缺少可用源依据；未完成业务判定')
        if subject is None:fail(root,'事件主体缺失；格式完整不能代表业务完成')
        numeric_fields=('pledged_shares','cumulative_pledged_shares','shareholder_holding_ratio','total_share_capital_ratio','cumulative_holding_ratio','cumulative_total_capital_ratio') if kind=='pledge' else ('shares','price','change_ratio','holding_before','holding_after','holding_ratio_before','holding_ratio_after') if kind=='equity' else ('amount','company_amount','consortium_share_ratio')
        for f in numeric_fields:
            if e.get(f) is None:continue
            rr=refs(e,f);data=[b for b in rr if b['block_type']=='table_cell' and re.fullmatch(r'[\d,，]+(?:\.\d+)?[%％]?',norm(b['text']))]
            # A direct cell proof must include its unit/denominator header.
            if len(data)!=1:continue
            c=data[0];heads=[h for h in rr if h['block_type']=='table_cell' and h['row']<c['row'] and h['bbox'][0]-.5<=(c['bbox'][0]+c['bbox'][2])/2<=h['bbox'][2]+.5]
            if not heads:continue
            # A spanning process cell is data, not a unit header. Its prose
            # percentages must never rescale the aligned share quantity.
            semantic_units=[h for h in heads if re.fullmatch(r'[^\d。；]{0,35}[（(](?:万|亿)?(?:股|元|%|％)[）)]',norm(h['text']))]
            if semantic_units:heads=semantic_units
            unit=''.join(h['text'] for h in heads);ratio='ratio' in f
            expected=value(c['text'],unit,ratio)
            if expected is not None and abs(float(e[f])-float(expected))>max(1e-9,abs(float(expected))*1e-10):fail(root+'.'+f,'数值与直接单元格及单位/百分比换算不符',[b['block_id'] for b in [c]+heads])
        if kind=='equity':
            from .source_context import role_candidates,ROLE_ORDER
            rs=role_candidates(e,doc)
            if rs and e.get('subject_role') not in ('转让方','受让方'):
                best=min(rs,key=lambda r:ROLE_ORDER.index(r['value']))
                if e.get('subject_role')!=best['value']:
                    fail(root+'.subject_role','实名身份与冻结优先级不符；应保留最优先的明确身份，不借其他主体身份',[b['block_id'] for b in best['refs']])
            from .source_binding import identity_conflicts
            conflicts=identity_conflicts(e,doc)
            if conflicts:
                fail(root+'.subject_name','正文与表单法律主体全称冲突，不能按相似名称自动关联',[i for x in conflicts for i in x['source_ids']])
            if e.get('change_ratio') is not None and not e.get('ratio_denominator'):
                fail(root+'.ratio_denominator','当次比例有值但分母未明确；不能借持股表总股本表头证明交易表比例',[b['block_id'] for b in refs(e,'change_ratio')])
            for f in ('shares','amount','change_ratio'):
                rr=refs(e,f);t=norm(''.join(b['text'] for b in rr))
                if e.get(f) is not None and e.get('event_status') in ('已发生','已完成') and re.search('不超过|不低于|计划上限|金额下限',t):fail(root+'.'+f,'计划上下限被当作实际发生值',[b['block_id'] for b in rr])
                if f=='shares' and e.get(f) is not None:
                    cells=[b for b in rr if b['block_type']=='table_cell' and value(b['text']) is not None]
                    if cells and all(any(re.search('持股|持有|变动前|变动后',norm(h['text'])) for h in rr if h['block_type']=='table_cell' and h['row']<c['row']) for c in cells) and not re.search('增持股数|减持股数|转让股份|增持数量|减持数量|交易股数|股份转让',t):fail(root+'.shares','累计/变动前后持股不能证明本次交易股数；禁止差额推算',[b['block_id'] for b in rr])
            dt=e.get('date_raw') or ''
            if e.get('event_status')=='未实施' and (e.get('date_start') is not None or e.get('date_end') is not None):fail(root+'.date_start','未实施事件没有实际交易日期；计划窗口只能保留原文')
            if re.search('之日起|顺延|9999|待办理',dt) and e.get('date_kind')=='确定日期':fail(root+'.date_kind','相对/条件/占位日期不能标为确定日期')
            if e.get('currency')=='CNY' and not re.search('人民币|RMB|CNY',''.join(b['text'] for b in refs(e,'currency')),re.I):fail(root+'.currency','报价单位元不足以证明人民币币种')
        if kind=='pledge':
            if e.get('is_supplementary_pledge') is False and '补充质押' in norm(e.get('pledge_purpose')):
                fail(root+'.is_supplementary_pledge','本行是/否格与用途补充质押冲突；须保留空值和具体原因，不强行裁定',[b['block_id'] for b in refs(e,'is_supplementary_pledge')+refs(e,'pledge_purpose')])
            for flag,word in [('is_extension','展期'),('is_supplementary_pledge','补充')]:
                if e.get(flag) is False:
                    rr=refs(e,flag);t=norm(''.join(b['text'] for b in rr))
                    direct_no=any(b['block_type']=='table_cell' and norm(b['text'])=='否' for b in rr) and word in t
                    if not direct_no and not re.search(r'(?:不涉及|未|不|无)'+word,t):fail(root+'.'+flag,'缺少明确否值证据，不能用事件类型或未提及推定false',[b['block_id'] for b in rr])
            for f in ('pledge_start_date','pledge_end_date'):
                if str(e.get(f,'')).startswith('9999'):fail(root+'.'+f,'9999年业务含义待核；不能当作确定日期')
            role=e.get('shareholder_role');rr=refs(e,'shareholder_role');t=norm(''.join(b['text'] for b in rr))
            if role and role!='其他股东' and role not in t and '5%' in str(role) and not re.search('持股5%以上|持有5%以上',t):fail(root+'.shareholder_role','身份不能仅从持股比例推定')
        if kind=='bid':
            if e.get('amount') is not None and e.get('amount_scope') in ('项目总额','标段金额','合同金额','联合体总额'):
                amount_refs=refs(e,'amount')+refs(e,'amount_scope');tt=norm(''.join(b['text'] for b in amount_refs))
                explicit_total=bool(re.search(r'(?:合同金额总计|合同总金额|标段总金额|合同总价)[：:]?[\d,]+(?:\.\d+)?元',tt))
                if '子公司合同金额' in tt and not explicit_total:
                    fail(root+'.amount_scope','子公司合同金额只能证明公司份额，不能自动升级为标段或联合体总额',[b['block_id'] for b in amount_refs])
            if e.get('consortium_members') is not None:
                rr=refs(e,'consortium_members');tt=norm(''.join(b['text'] for b in rr))
                if '联合体' not in tt:fail(root+'.consortium_members','多个中标主体同格列名不能证明组成联合体；缺少明确联合体关系',[b['block_id'] for b in rr])
            for f in ('amount','amount_raw','amount_scope'):
                tt=norm(''.join(b['text'] for b in refs(e,f)))
                if e.get(f) is not None and re.search('项目总投资|建设投资|投资规模|项目投资额',tt) and not re.search('中标价|合同价|成交价|中标金额|合同金额|成交金额',tt):
                    fail(root+'.'+f,'项目投资规模不能当作本次中标合同金额；未披露合同价时应留空并说明依据不足',[b['block_id'] for b in refs(e,f)])
            if e.get('currency')=='CNY' and not re.search('人民币|RMB|CNY',''.join(b['text'] for b in refs(e,'currency')),re.I):fail(root+'.currency','元仅为金额单位，不足以证明人民币币种')
            t=norm(''.join(b['text'] for b in refs(e,'company_amount')))
            if e.get('company_amount') is not None and re.search('出资|资本金|设计费',t) and not re.search('公司.*中标|施工.*金额|公司份额',t):fail(root+'.company_amount','投资出资或其他成员设计费不能充作公司合同份额')
            if e.get('event_status')=='已中标' and re.search('尚未收到.*中标通知|候选人公示',norm(''.join(b['text'] for b in refs(e,'event_status')))):fail(root+'.event_status','候选公示尚未收到通知不能当正式中标')
    for anchor,count in seen.items():
        if count>1:fail('events','事件源锚点重复：'+anchor)
    if not inventory and events:warnings.append({'reason':'源覆盖清单未形成，不能声称已自动检查全部交易行'})
    return {'version':VERSION,'valid':not errors,'errors':errors,'warnings':warnings,'coverage':{'unit':'independent_source_view','source_rows':len(inventory),'accounted_rows':len(set(accounted)),'unresolved_rows':len(inventory)-len(set(accounted)),'physical_source_rows':len({r['anchor'] for r in inventory}),'inventory':inventory},'notice':'规则门禁可发现明确反例；不等于独立业务准确率'}
