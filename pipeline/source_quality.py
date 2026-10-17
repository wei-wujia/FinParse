"""Source-derived candidates and strict semantic checks. Never imports review answers."""
import copy,re
from decimal import Decimal
from .equity_sources import tables,identity_names,unique,HOLD,table_candidates as old_candidates
from .bid_proofs import check as prior_check
from .multitype_structure import norm,section_at
from .cell_evidence import covers,value_of
from .multitype import blank_event,set_field
from .source_review import blocks,numeric

VERSION='v1422-source-quality-1'
NOTES='''实际增减持表可以同时列变动前后持股与已交易股数；只用“已增持公司股票数量”等实际交易列，不能借合计或持股数量。没有个人实际交易时间时保留截至原文和待复核，不把旧计划窗口当实际日期。减持附注不能用增持表前后持股作本笔减持前后值。
未实施计划保留独立主体及未实施状态；命名持股表如直接披露前后数量不变，可按直接列值记录，不能计算或推定。无交易时股数不借拟减持上限。没有实际起止日期。
持股表“股份性质”列只有在实际数据格内是完整主体名称、前后列和单位均明确时才可按主体列处理；一致行动人合计绝不能给个人作证。万股和万元只按直接语义单位换算。
仅“持股数量”不构成本次增持股数。跨块正文重复项目只列疑似关联，不依据相同金额自动合并；投资合伙协议不等于新的施工合同。
医用耗材拟中选表每个独立产品/分类行分别绑定采购项目和自己的原行，不重复只有总项目名的事件；单价及元/支不能填中标总金额，历史销售收入不能充当中标金额。省际采购联盟和招标人/代理机构联合组织招标都不是投标联合体。只披露多个包的一个合计金额时保留合计记录及包号，不均分金额或复制总额给每个包。'''

def direction_ok(event,headers):
    text=norm(''.join(h['text'] for h in headers))
    return not (event.get('event_type')=='减持' and '增持' in text or event.get('event_type')=='增持' and '减持' in text)

def direct_cells(event,field,doc):
    """Identity, semantic parent/leaf and geometry required together, same page only."""
    found=[];names=identity_names(event.get('subject_name'),doc)
    for local in tables(doc).values():
        for cell in local:
            if not numeric(cell) or section_at(doc,cell['page'],cell['bbox'][1])=='更正前':continue
            y=(cell['bbox'][1]+cell['bbox'][3])/2
            owners=[b for b in local if norm(b['text']) in names and b['bbox'][1]<=y<=b['bbox'][3]]
            if len(owners)!=1:continue
            owner=owners[0]
            nh=[h for h in local if covers(h,owner) and norm(h['text']) in ('姓名','股东名称','股东姓名','股份性质')]
            if len(nh)!=1:continue
            hs=[h for h in local if covers(h,cell) and not numeric(h)]
            if not direction_ok(event,hs):continue
            selected=[]
            if field in HOLD:
                word='前' if field.endswith('before') else '后';opp='后' if word=='前' else '前'
                semantic=lambda h,w: bool(re.fullmatch(r'(?:本次)?(?:变动|增持|减持)?'+w+r'(?:持有股份|持股|持股数量)?',norm(h['text'])))
                parents=[h for h in hs if semantic(h,word)]
                contrary=[h for h in hs if semantic(h,opp)]
                leaf=[h for h in hs if ('比例' in norm(h['text']) and '%' in norm(h['text']))] if 'ratio' in field else [h for h in hs if re.fullmatch(r'(?:持股数量|股数)\((?:万|亿)?股\)',norm(h['text']))]
                if len(parents)!=1 or len(leaf)!=1 or contrary:continue
                total=[b for b in local if '合计持有股份' in norm(b['text']) and owner['bbox'][1]<=(b['bbox'][1]+b['bbox'][3])/2<=owner['bbox'][3]]
                if total and not any(t['row']==cell['row'] for t in total):continue
                selected=parents+leaf
            elif field in ('shares','amount'):
                pattern=r'已(?:增持|减持)(?:公司)?(?:股票|股份)?(?:数量|股数)\((?:万|亿)?股\)' if field=='shares' else r'已(?:增持|减持)金额\((?:万|亿)?元\)'
                selected=[h for h in hs if re.fullmatch(pattern,norm(h['text']))]
                if len(selected)!=1:continue
            else:continue
            value=value_of(cell,selected,field)
            if value is None:continue
            found.append({'value':value,'cell':cell,'refs':unique([cell]+selected+[owner]+nh+names[norm(owner['text'])]),'relation':'named_direct_semantic_cell'})
    return found

def candidates(event,field,doc):
    allc=direct_cells(event,field,doc)
    return list({c['cell']['block_id']:c for c in allc}.values())

def repair_same_values(payload,doc,kind):
    out=copy.deepcopy(payload);changes=[]
    if kind!='equity' or out is None:return out,changes
    for e in out['events']:
        for f in HOLD+('shares','amount'):
            if e[f] is None:continue
            cs=[c for c in candidates(e,f,doc) if c['value']==Decimal(str(e[f]))]
            if len(cs)!=1:continue
            before=copy.deepcopy(e['evidence'][f]);set_field(e,f,e[f],cs[0]['refs'])
            if before!=e['evidence'][f]:changes.append({'record_id':e['record_id'],'field':f,'value':e[f],'before':before,'after':copy.deepcopy(e['evidence'][f]),'business_value_unchanged':True,'method':VERSION})
    return out,changes

def explicit_unimplemented(event,doc):
    name=norm(event.get('subject_name') or '')
    return bool(name) and any(name in norm(b['text']) and re.search('未(?:减持|增持).*股份',norm(b['text'])) for b in blocks(doc).values() if b['block_type']!='table_cell')

def check(payload,doc,kind):
    out=copy.deepcopy(prior_check(payload,doc,kind));proofs=[]
    if kind=='bid':
        for e in payload['events']:
            for f in ('amount','company_amount'):
                text=norm(''.join(e['evidence'][f]['quotes']))
                if e[f] is not None and re.search(r'(?:元|美元|港元)/(?:支|件|台|套|个)|单价',text) and not re.search('总额|总金额|合同金额|中标金额',text):out['errors'].append(f'{e["record_id"]}/{f}: 单价或元/支不能当中标总金额')
            text=norm(''.join(e['evidence']['consortium_members']['quotes']))
            if e['consortium_members'] is not None and '联合组织' in text and '招标代理' in text and '联合体' not in text:out['errors'].append(f'{e["record_id"]}/consortium_members: 联合组织招标的代理机构不是投标联合体')
        out.update(valid=not out['errors'],business_quality_accepted=False)
        return out
    if kind!='equity':return out
    for e in payload['events']:
        for f in HOLD+('shares','amount'):
            if e[f] is None:continue
            ids=set(e['evidence'][f]['block_ids'])
            cs=[c for c in candidates(e,f,doc) if c['value']==Decimal(str(e[f])) and {b['block_id'] for b in c['refs']}.issubset(ids)]
            all_candidates=candidates(e,f,doc)
            if all_candidates and not cs:out['errors'].append(f'{e["record_id"]}/{f}: 缺少同主体直接语义格、单位和表头，拒绝合计或邻列')
            if len(cs)==1:
                prefix=f'{e["record_id"]}/{f}: '
                exact=[prefix+s for s in ('数字行股东与事件主体不一致','数字行主体不是事件的独立主体，累计或其他主体不能替代','缺少唯一主体数据格、前后表头与单位证据','v1420缺少独立主体、对应语义数据格与完整源关系证据，或数值单位不符')]
                for msg in exact:
                    if msg in out['errors']:out['errors'].remove(msg);proofs.append({'old_message':msg,'source_ids':[b['block_id'] for b in cs[0]['refs']],'reason':'直接命名语义行+列单位+坐标；不是豁免数值错误'})
            if f in HOLD:
                selected=[blocks(doc)[i] for i in ids if i in blocks(doc)]
                if not direction_ok(e,selected):out['errors'].append(f'{e["record_id"]}/{f}: 增持表前后持股不能作减持附注的前后持股')
            if f=='shares':
                text=norm(''.join(e['evidence'][f]['quotes']))
                if '持股数量' in text and not re.search('已增持|已减持|增持股数|减持股数',text):out['errors'].append(f'{e["record_id"]}/shares: 持股数量不等于本次交易股数')
        for f in ('date_start','date_end'):
            text=norm(''.join(e['evidence'][f]['quotes']))
            if e[f] and e['event_status'] in ('已发生','已完成','未实施') and re.search('计划|期限|之日起',text):out['errors'].append(f'{e["record_id"]}/{f}: 旧计划窗口或期限不作实际交易日期')
    obsolete='未实施事件不得推定变动后持股'
    if obsolete in out['errors']:
        affected=[e for e in payload['events'] if e['event_status']=='未实施' and any(e[f] is not None for f in ('holding_after','holding_ratio_after'))]
        supported=bool(affected)
        for e in affected:
            supported &= explicit_unimplemented(e,doc)
            for f in ('holding_after','holding_ratio_after'):
                if e[f] is None:continue
                cs=candidates(e,f,doc);ids=set(e['evidence'][f]['block_ids'])
                supported &= any(c['value']==Decimal(str(e[f])) and {b['block_id'] for b in c['refs']}.issubset(ids) for c in cs)
        if supported:out['errors'].remove(obsolete);proofs.append({'old_message':obsolete,'reason':'原文明示未实施且独立前后表直接披露，不是推定或计算'})
    out['errors']=list(dict.fromkeys(out['errors']));out.update(valid=not out['errors'],source_proofs_v1422=proofs,business_quality_accepted=False)
    return out

def actual_individuals(doc):
    """Conservative new rule candidates from explicit completed individual tables."""
    events=[];trace=[];bs=blocks(doc)
    completed=[b for b in bs.values() if b['block_type']!='table_cell' and '已实施完成' in norm(b['text'])]
    if not completed:return events,trace
    for local in tables(doc).values():
        nh=[h for h in local if norm(h['text'])=='姓名'];qh=[h for h in local if re.fullmatch(r'已(?:增持|减持)(?:公司)?(?:股票|股份)?(?:数量|股数)\((?:万|亿)?股\)',norm(h['text']))]
        if len(nh)!=len(qh) or len(nh)!=1:continue
        for name in sorted(local,key=lambda b:(b['row'],b['column'])):
            if name['column']!=nh[0]['column'] or name['row']<=qh[0]['row'] or not norm(name['text']) or re.search('合计|总计',name['text']):continue
            e=blank_event('equity','source-'+name['block_id']);set_field(e,'subject_name',norm(name['text']),[name,nh[0]])
            typ='增持' if '增持' in qh[0]['text'] else '减持'
            set_field(e,'event_type',typ,[qh[0]]);set_field(e,'direction','增加' if typ=='增持' else '减少',[qh[0]])
            cs=candidates(e,'shares',doc)
            if len(cs)!=1:continue
            set_field(e,'shares',float(cs[0]['value']),cs[0]['refs']);set_field(e,'shares_raw',cs[0]['cell']['text'],cs[0]['refs'])
            for f in HOLD+('amount',):
                found=candidates(e,f,doc)
                if len(found)==1:set_field(e,f,float(found[0]['value']),found[0]['refs'])
            roles=[r for r in local if r['row']==name['row'] and not numeric(r) and r['column']!=name['column']]
            if len(roles)==1:
                rh=[h for h in local if covers(h,roles[0]) and norm(h['text'])=='职务']
                if len(rh)==1:set_field(e,'subject_role',norm(roles[0]['text']),[roles[0],rh[0],name,nh[0]])
            set_field(e,'event_status','已完成',completed)
            # Method must be from actual implementation prose, not the old plan section.
            methods=[b for b in bs.values() if b['block_type']!='table_cell' and '集中竞价交易的方式' in norm(b['text']) and '具体明细' in norm(b['text'])]
            if len(methods)==1:set_field(e,'change_method','集中竞价交易',methods)
            for f in ('date_start','date_end'):e['null_reasons'][f]='未披露该个人实际交易起止日；计划期限及统计截止日不能替代'
            e['null_reasons']['price']='表中没有该个人成交价格，不能以金额除股数推算'
            e['null_reasons']['change_ratio']='仅列持股前后比例，未列本次变动比例；禁止相减推算'
            e['null_reasons']['ratio_denominator']='未披露本次增持比例；持股比例表头的总股本分母不能移用为未披露的本次变动比例分母'
            e['null_reasons']['currency']='实际金额表仅写万元，没有该独立行明示币种；不借旧计划人民币措辞'
            e['null_reasons']['counterparty']='公开市场增持明细未披露该个人具体交易对手'
            events.append(e);trace.append({'record_id':e['record_id'],'transaction_anchor':cs[0]['cell']['block_id'],'method':VERSION,'origin':'source_rule_candidate_not_model'})
    return events,trace

def unimplemented_plans(doc):
    """Independent rule candidates; never rewrites an invalid model wire response."""
    bs=blocks(doc);title=[b for b in bs.values() if b['block_type']!='table_cell' and '终止' in norm(b['text']) and '减持计划' in norm(b['text'])]
    if not title:return [],[]
    es=[];trace=[];seen=set()
    for local in tables(doc).values():
        hs=[h for h in local if norm(h['text']) in ('姓名','股东名称')]
        if len(hs)!=1:continue
        for name in sorted(local,key=lambda b:(b['row'],b['column'])):
            n=norm(name['text'])
            if name['column']!=hs[0]['column'] or name['row']<=hs[0]['row'] or not n or re.search('合计|总计',n) or n in seen:continue
            if not explicit_unimplemented({'subject_name':n},doc):continue
            e=blank_event('equity','source-unimplemented-'+name['block_id'])
            set_field(e,'subject_name',n,[name,hs[0]]);set_field(e,'event_type','减持',title);set_field(e,'direction','减少',title)
            stated=[b for b in bs.values() if b['block_type']!='table_cell' and n in norm(b['text']) and re.search('未减持.*股份',norm(b['text']))]
            set_field(e,'event_status','未实施',stated)
            for f in HOLD:
                cs=candidates(e,f,doc)
                if len(cs)==1:set_field(e,f,float(cs[0]['value']),cs[0]['refs'])
            for f in ('shares','shares_raw','change_ratio'):e['null_reasons'][f]='未实施计划明示未减持；没有直接数值交易股数，拟减持上限不能替代，语义零另存状态'
            for f in ('date_start','date_end','date_raw','date_kind'):e['null_reasons'][f]='没有实际交易日期；未执行的计划窗口和公告日期不作为实际时间'
            es.append(e);trace.append({'record_id':e['record_id'],'transaction_anchor':name['block_id'],'anchor_kind':'unimplemented_plan_identity_only','not_actual_trade':True,'method':VERSION});seen.add(n)
    return es,trace
