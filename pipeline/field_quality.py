"""Source-only business gates and same-value references; no adjudication imports."""
import copy,re
from decimal import Decimal
from .source_quality import check as previous
from .source_review import blocks
from .equity_sources import tables,identity_names,HOLD,unique
from .cell_evidence import covers,value_of
from .multitype_structure import norm,section_at,temporal_at
from .multitype import set_field
from .model_trial import business

VERSION='v1424-current-source-business-1'

def current(b,doc):
    return section_at(doc,b['page'],b['bbox'][1])!='更正前' and temporal_at(doc,b['page'],b['bbox'][1]) not in ('historical','historical_trade')

def holding_anchor(anchor,doc):
    if not anchor or anchor.get('block_type')!='table_cell':return False
    # Classify the anchor's own column, never every cell in its horizontal row.
    # A mixed table can contain actual quantity and before/after holdings.
    return any(re.fullmatch(r'(?:本次)?(?:权益变动|变动|增持|减持|协议转让)[前后](?:持有股份|持股|持股数量)?',norm(b['text'])) and covers(b,anchor) for b in blocks(doc).values() if b['block_type']=='table_cell')

def clause_groups(selected):
    """Only contiguous physical text lines, never concatenated separate paragraphs."""
    groups=[]
    for b in sorted((b for b in selected if b['block_type']!='table_cell'),key=lambda b:(b['page'],b['bbox'][1],b['bbox'][0])):
        if groups:
            last=groups[-1][-1]
            if b['page']==last['page'] and 0<=b['bbox'][1]-last['bbox'][3]<=24 and not re.match(r'^[一二三四五六七八九十]+[、.]',norm(b['text'])):
                groups[-1].append(b);continue
        groups.append([b])
    return groups

def role_proof(e,doc):
    from .source_business import cited_role_proof
    cited=cited_role_proof(e,doc)
    if cited:return cited
    bs=blocks(doc);selected=[bs[i] for i in e['evidence']['subject_role']['block_ids'] if i in bs and current(bs[i],doc)]
    names=identity_names(e['subject_name'],doc);role=norm(e.get('subject_role') or '')
    if not role:return None
    proof_ids=[]
    for atom in role.split('/'):
        hits=[]
        for g in clause_groups(selected):
            text=norm(''.join(b['text'] for b in g))
            a=re.escape(atom.replace('出让方','转让方'))
            ok=any(re.search(re.escape(n)+r'(?:先生|女士)?(?:为|系|是|[，,](?:是|为|系)?)(?:本公司|公司)?'+a,text) or re.search(a+r'(?:的名称)?[：:]?(?:先生|女士)?'+re.escape(n),text) or re.search(re.escape(n)+r'(?:先生|女士)?'+a,text) for n in names if n)
            if ok:hits.extend(b['block_id'] for b in g)
        if not hits:return None
        proof_ids.extend(hits)
    return list(dict.fromkeys(proof_ids))

def holding_candidates(e,f,doc):
    from .field_proofs import plan_holding_candidates
    result=plan_holding_candidates(e,f,doc);names=identity_names(e.get('subject_name'),doc)
    subject=norm(e.get('subject_name') or '')
    def short_name(s):return re.sub(r'(?:股份有限公司|有限公司)$','',norm(s))
    def related_header(h,cell):
        if covers(h,cell):return True
        if h.get('page')!=cell.get('page') or h.get('table_index')!=cell.get('table_index') or h['bbox'][3]>cell['bbox'][1]+.5:return False
        overlap=max(0,min(h['bbox'][2],cell['bbox'][2])-max(h['bbox'][0],cell['bbox'][0]))
        return overlap/max(1,cell['bbox'][2]-cell['bbox'][0])>=.80
    for local in tables(doc).values():
        for cell in local:
            if not current(cell,doc):continue
            y=sum(cell['bbox'][1::2])/2
            owners=[b for b in local if (norm(b['text']) in names or short_name(b['text'])==short_name(subject)) and b['bbox'][1]<=y<=b['bbox'][3]]
            if len(owners)!=1:continue
            owner=owners[0];nh=[h for h in local if (covers(h,owner) or related_header(h,owner)) and norm(h['text']) in ('姓名','股东名称','股东姓名','股份性质','持股主体名称')]
            if len(nh)!=1:continue
            hs=[h for h in local if related_header(h,cell)];side='前' if f.endswith('before') else '后';other='后' if side=='前' else '前'
            def parent(h,w):return bool(re.fullmatch(r'(?:本次)?(?:权益变动|变动|增持|减持|协议转让)?'+w+r'(?:持有股份|持股|持股数量)?',norm(h['text'])))
            ps=[h for h in hs if parent(h,side)];op=[h for h in hs if parent(h,other)]
            leaf=[h for h in hs if '比例' in norm(h['text'])] if 'ratio' in f else [h for h in hs if re.fullmatch(r'(?:持股数|持股数量|股数)\((?:万|亿)?股\)',norm(h['text']))]
            if len(ps)==1:leaf=[h for h in leaf if h['row']>ps[0]['row']]
            if len(ps)!=1 or len(leaf)!=1 or op:continue
            if any(('增持' in norm(h['text']) and e['event_type']=='减持') or ('减持' in norm(h['text']) and e['event_type']=='增持') for h in ps):continue
            total=[b for b in local if '合计持有股份' in norm(b['text']) and owner['bbox'][1]<=(b['bbox'][1]+b['bbox'][3])/2<=owner['bbox'][3]]
            if total and not any(b['row']==cell['row'] for b in total):continue
            v=value_of(cell,ps+leaf,f)
            if v is None or e.get(f) is None or v!=Decimal(str(e[f])):continue
            result.append({'cell':cell,'refs':unique([cell]+ps+leaf+[owner]+nh+names.get(norm(owner['text']),[]))})
    return result

def transaction_window(anchor,doc):
    if not anchor or anchor['block_type']=='table_cell' or not current(anchor,doc):return []
    p=next(p for p in doc['pages'] if p['page']==anchor['page'])
    ls=[b for b in p['blocks'] if b['block_type']!='table_cell'];i=ls.index(anchor);g=[]
    for b in ls[max(0,i-1):i+3]:
        if not current(b,doc):continue
        if g and not (0<=b['bbox'][1]-g[-1]['bbox'][3]<=24):break
        g.append(b)
    text=norm(''.join(b['text'] for b in g))
    return g if re.search(r'(?:买入|卖出|增持|减持|转让).{0,20}[\d,]+(?:\.\d+)?(?:万|亿)?股',text) else []

def repair(payload,doc,kind,trace):
    out=copy.deepcopy(payload);changes=[]
    if payload is None or kind!='equity':return out,changes
    bs=blocks(doc);by={t['record_id']:t for t in trace}
    for e in out['events']:
        def put(f,refs,why):
            if not refs:return
            before=copy.deepcopy(e['evidence'][f]);reason=e['null_reasons'][f]
            set_field(e,f,e[f],refs);e['null_reasons'][f]=reason
            e['evidence'][f]['status']='v1424同值证据修复；'+why
            if before!=e['evidence'][f]:changes.append({'record_id':e['record_id'],'field':f,'value':e[f],'before':before,'after':copy.deepcopy(e['evidence'][f]),'business_value_unchanged':True,'method':VERSION,'reason':why})
        for f in HOLD:
            if e[f] is None:continue
            cs=holding_candidates(e,f,doc);selected=[bs[i] for i in e['evidence'][f]['block_ids'] if i in bs]
            side='前' if f.endswith('before') else '后'
            narrowed=[c for c in cs if any(b['block_id']==c['cell']['block_id'] or b['block_type']!='table_cell' and b['page']==c['cell']['page'] and c['cell']['bbox'][1]<=(b['bbox'][1]+b['bbox'][3])/2<=c['cell']['bbox'][3] or b['block_type']=='table_cell' and covers(b,c['cell']) and re.fullmatch(r'(?:本次)?(?:权益变动|变动|增持|减持)?'+side+r'(?:持有股份|持股|持股数量)?',norm(b['text'])) for b in selected)]
            if len(narrowed)==1:put(f,narrowed[0]['refs'],'原引用所在行的命名主体、前后组表头与直接单位')
            elif len(cs)==1:put(f,cs[0]['refs'],'全原文唯一同主体直接持股格及列单位')
        anchor=bs.get(by.get(e['record_id'],{}).get('transaction_anchor'));g=transaction_window(anchor,doc);text=norm(''.join(b['text'] for b in g))
        for f in ('change_method','ratio_denominator','event_type','direction','event_status'):
            if e.get(f) is None or not g:continue
            tokens={'change_method':['集中竞价','大宗交易','协议转让','司法划转'],'ratio_denominator':['公司总股本','股东持股','流通股本'],'event_type':['增持','减持'],'direction':['增加','减少']}
            supported=False
            if f=='change_method':need=[t for t in tokens[f] if t in norm(e[f])];supported=bool(need) and all(t in text for t in need)
            elif f=='ratio_denominator':supported=e[f]=='公司总股本' and bool(re.search('上市公司股份总数|公司总股本',text))
            elif f=='event_type':supported=e[f]=='增持' and '买入' in text or e[f]=='减持' and '卖出' in text
            elif f=='direction':supported=e[f]=='增加' and '买入' in text or e[f]=='减少' and '卖出' in text
            else:supported=e[f]=='已发生' and bool(re.search('买入|卖出',text)) and not re.search('拟|计划|将于',text)
            if supported:put(f,g,'模型交易锚点所在连续原文，排除更正前及历史月度表')
        if e.get('subject_role') is not None and not role_proof(e,doc):
            if '/' in e['subject_role']:
                combined=[];all_proven=True
                for atom in e['subject_role'].split('/'):
                    probe=copy.deepcopy(e);probe['subject_role']=atom;existing=role_proof(probe,doc)
                    if existing:combined.extend(bs[i] for i in existing);continue
                    hits=[]
                    for b in bs.values():
                        if b['block_type']=='table_cell' or not current(b,doc):continue
                        probe['evidence']['subject_role']={'block_ids':[b['block_id']]}
                        if role_proof(probe,doc):hits.append(b)
                    if len(hits)!=1:all_proven=False;break
                    combined+=hits
                if all_proven:put('subject_role',unique(combined),'每个身份分别有同名直接从句；不跨姓名拼接');continue
            hits=[]
            for group in clause_groups([b for b in bs.values() if current(b,doc)]):
                # Only windows up to two adjacent lines; don't join a whole paragraph/list.
                for i in range(len(group)):
                    refs=group[i:i+2];probe=copy.deepcopy(e);probe['evidence']['subject_role']={'block_ids':[b['block_id'] for b in refs]}
                    if role_proof(probe,doc):hits.append(refs)
            # Exact identical owner clauses can appear twice; keep ambiguity rather than picking one.
            minimal=[h for h in hits if not any(set(b['block_id'] for b in z)<set(b['block_id'] for b in h) for z in hits)]
            if len(minimal)==1:put('subject_role',minimal[0],'明确姓名及为/系/逗号身份从句，禁止借用相邻主体')
    assert business(payload,kind)==business(out,kind)
    return out,changes

def extra_issues(payload,doc,kind,trace):
    issues=[]
    if payload is None:return [{'code':'no_payload','message':'无可展开输出；不能按零事件验收'}]
    bs=blocks(doc);by={t['record_id']:t for t in trace}
    if kind!='equity':return issues
    if not payload.get('events') and re.search(r'(?:持股|累计).{0,150}[，,]构成独立交易锚点',norm(payload.get('scope_reason',''))):
        issues.append({'code':'scope_reason_anchor_contradiction','field':'scope_reason','message':'零事件分块的范围理由却声称持股汇总构成独立交易，解释与源锚点约束矛盾；不能因events为空宣称理解正确'})
    for e in payload['events']:
        rid=e['record_id']
        for f,ev in e['evidence'].items():
            if e.get(f) is None:continue
            old=[i for i in ev['block_ids'] if i in bs and section_at(doc,bs[i]['page'],bs[i]['bbox'][1])=='更正前']
            if old:issues.append({'code':'old_correction_evidence','record_id':rid,'field':f,'source_ids':old,'message':f'{rid}/{f}: 本次字段混入更正前依据，数值相同也不能混用'})
        if e.get('currency') is not None:
            selected=[bs[i] for i in e['evidence']['currency']['block_ids'] if i in bs];text=norm(''.join(b['text'] for b in selected))
            # Split native lines and merged cells may spell 人民币 / 普通股 separately.
            source_context=[]
            for b in selected:
                source_context.append(b['text'])
                source_context.extend(c['text'] for c in bs.values() if c['page']==b['page'] and c['block_type']!='table_cell' and abs(c['bbox'][0]-b['bbox'][0])<2 and 0<=c['bbox'][1]-b['bbox'][3]<=12)
            stock='人民币普通股' in norm(''.join(source_context)) or any(b['block_type']=='table_cell' and re.search('人民币普通股',norm(b['text'])) for b in selected)
            transaction_currency=bool(re.search(r'(?:金额|价款|资金|价格|成交|增持|减持).{0,25}人民币|人民币.{0,15}(?:万元|亿元|金额|价款)|元/股|(?:价格|均价|单价).{0,10}元(?:/股)?',text))
            if stock and not transaction_currency:issues.append({'code':'stock_type_not_currency','record_id':rid,'field':'currency','source_ids':[b['block_id'] for b in selected],'message':f'{rid}/currency: 股票种类人民币普通股不证明本次成交币种'})
        raw=e.get('shares_raw') or ''
        if re.search(r'(?:相减|差值计算|根据前后持股|减去|推算|计算本次)|\d[\d,]*\s*[-－−]\s*\d[\d,]*',raw):issues.append({'code':'derived_shares_raw','record_id':rid,'field':'shares_raw','message':f'{rid}/shares_raw: 含推算或模型解释，不是股数原文'})
        if e.get('event_status')=='拟发生':
            for f in ('shares','change_ratio'):
                text=norm(''.join(e['evidence'][f]['quotes']))
                if e.get(f) is not None and re.search('不超过|最多|上限|不高于|至多',text):issues.append({'code':'plan_upper_bound_as_exact','record_id':rid,'field':f,'message':f'{rid}/{f}: 计划上限不能作确定成交数；保留上限原文和空值原因'})
        anchor=bs.get(by.get(rid,{}).get('transaction_anchor'))
        if anchor:
            if not current(anchor,doc):issues.append({'code':'historical_anchor','record_id':rid,'source_ids':[anchor['block_id']],'message':f'{rid}: 更正前或历史记录不能作本次事件锚点'})
            # A holding summary alone cannot create another actual trade.
            local=[b for b in bs.values() if b['block_type']=='table_cell' and b['page']==anchor['page'] and b.get('table_index')==anchor.get('table_index') and b['bbox'][1]<=(anchor['bbox'][1]+anchor['bbox'][3])/2<=b['bbox'][3]]
            hold=holding_anchor(anchor,doc)
            linked_completed=False
            if hold and e.get('shares') is not None:
                # Holdings can locate a named party, but the quantity must be
                # independently proved by explicit terms AND actual completion.
                from business_relations import completed_transfer_candidates
                literal=set(e['evidence']['shares']['block_ids'])
                linked_completed=any(c['value']==Decimal(str(e['shares'])) and {b['block_id'] for b in c['refs']}.issubset(literal) for c in completed_transfer_candidates(e,'shares',doc))
            if hold and not transaction_window(anchor,doc) and not linked_completed:issues.append({'code':'holding_only_anchor','record_id':rid,'source_ids':[anchor['block_id']],'message':f'{rid}: 仅持股汇总锚点，不能自动新增当次交易；须与直接交易依据关联'})
    return issues

def check(payload,doc,kind,trace=()):
    out=copy.deepcopy(previous(payload,doc,kind));proofs=[]
    from .field_proofs import binding_issues
    out['errors'] += [f"{x['record_id']}/{x['field']}: {x['reason']}" for x in binding_issues(payload,doc,kind)]
    if kind=='equity':
        for e in payload['events']:
            rid=e['record_id'];p=role_proof(e,doc)
            msg=f'{rid}/subject_role: 引用缺少该主体本行姓名及职务的绑定证据'
            if p and msg in out['errors']:out['errors'].remove(msg);proofs.append({'field':'subject_role','record_id':rid,'source_ids':p,'reason':'明确同姓名为/系或逗号身份从句；不接受邻近角色'})
            from .source_business import cited_transaction_ratio
            anchor=next((t['transaction_anchor'] for t in trace if t['record_id']==rid),None)
            ratio_proof=cited_transaction_ratio(e,doc,anchor)
            if ratio_proof:
                for suffix in ('缺少本次变动股数所对应的直接比例，前后持股比例不能代替','v1420缺少独立主体、对应语义数据格与完整源关系证据，或数值单位不符'):
                    msg=f'{rid}/change_ratio: '+suffix
                    if msg in out['errors']:out['errors'].remove(msg)
                proofs.append({'field':'change_ratio','record_id':rid,'source_ids':ratio_proof,'reason':'唯一实名实际实施或甲乙方约定条款、百分比与总股本分母；未借持股表'})
            for f in HOLD:
                if e[f] is None:continue
                ids=set(e['evidence'][f]['block_ids']);cs=[c for c in holding_candidates(e,f,doc) if {b['block_id'] for b in c['refs']}.issubset(ids)]
                if len(cs)!=1:continue
                removable=[f'{rid}/{f}: '+s for s in ('缺少唯一主体数据格、前后表头与单位证据','v1420缺少独立主体、对应语义数据格与完整源关系证据，或数值单位不符','缺少同主体直接语义格、单位和表头，拒绝合计或邻列')]
                for msg in removable:
                    if msg in out['errors']:out['errors'].remove(msg);proofs.append({'field':f,'record_id':rid,'source_ids':[b['block_id'] for b in cs[0]['refs']],'reason':'本次权益变动前后完整组标题、姓名和直接单位格'})
            # An agreement can disclose the transaction ratio directly in
            # prose (“标的股份…占公司总股本的5%”) without a transaction-row
            # ratio column. Accept that direct denominator proof; never infer
            # it from the before/after holding table.
            if e.get('change_ratio') is not None and '协议转让' in norm(e.get('change_method') or ''):
                txt=norm(''.join(e.get('evidence',{}).get('change_ratio',{}).get('quotes',[])))
                if re.search(r'(?:标的股份|本次交易|协议转让).{0,80}占公司总股本的\s*\d+(?:\.\d+)?%',txt):
                    for msg in (f'{rid}/change_ratio: 缺少本次变动股数所对应的直接比例，前后持股比例不能代替',f'{rid}/change_ratio: v1420缺少独立主体、对应语义数据格与完整源关系证据，或数值单位不符'):
                        if msg in out['errors']:out['errors'].remove(msg)
                    proofs.append({'field':'change_ratio','record_id':rid,'source_ids':e['evidence']['change_ratio']['block_ids'],'reason':'协议转让条款直接披露标的股份占公司总股本比例及分母；未用持股表相减'})
    if kind=='equity':
        from .field_proofs import plan_holding_candidates
        for f in ('holding_before','holding_ratio_before'):
            relevant=[e for e in payload['events'] if e.get(f) is not None]
            supported=[]
            for e in relevant:
                ids=set(e['evidence'][f]['block_ids'])
                cs=[c for c in plan_holding_candidates(e,f,doc) if {b['block_id'] for b in c['refs']}<=ids]
                supported.append(len(cs)==1)
                if len(cs)==1:
                    proofs.append({'field':f,'record_id':e['record_id'],'source_ids':[b['block_id'] for b in cs[0]['refs']],'reason':'计划主体基本情况中同主体直接持股起点；不解释为本次交易股数'})
                    for msg in list(out['errors']):
                        if msg.startswith(e['record_id']+'/'+f+':') and any(s in msg for s in ('前后表头','语义数据格','直接语义格')):out['errors'].remove(msg)
            # Legacy errors lack record IDs. Remove only if every affected value
            # independently has a complete plan-start proof.
            if relevant and all(supported):
                for suffix in ('缺少对应前后列标题','前后表头与数据列不对应'):
                    msg=f+': '+suffix
                    if msg in out['errors']:out['errors'].remove(msg)
    issues=extra_issues(payload,doc,kind,trace);out['errors']=list(dict.fromkeys(out['errors']+[i['message'] for i in issues]));out.update(valid=not out['errors'],business_issues_v1424=issues,source_proofs_v1424=proofs,business_quality_accepted=False)
    return out
