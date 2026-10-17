"""Source scope proofs; no announcement IDs, labels, or inferred amounts."""
import re
from decimal import Decimal
from .multitype_structure import norm


def binding_issues(payload, doc, kind):
    """Direct denomination and named-winner checks, shared with model validation."""
    blocks = {b['block_id']: b for p in doc['pages'] for b in p['blocks']}
    issues = []
    def text(event, field):
        ids = event.get('evidence', {}).get(field, {}).get('block_ids', [])
        return norm(''.join(blocks[i]['text'] for i in ids if i in blocks)), ids
    for event in (payload or {}).get('events', []):
        if kind == 'bid' and event.get('winning_entity'):
            from .equity_sources import identity_names
            value = norm(event['winning_entity'])
            name = re.sub(r'(?:作为|为)牵头(?:方|人)的联合体$', '', value)
            names = identity_names(name, doc)
            source, ids = text(event, 'winning_entity')
            if not any(norm(n) in source for n in names if norm(n)):
                issues.append({'record_id': event['record_id'], 'field': 'winning_entity',
                               'source_ids': ids, 'reason': '中标主体不在其引用原文或明确简称定义中，不能借其他主体同额数据'})
            expected=doc.get('disclosed_focal_scope_v150',{}).get('award_participant_raw')
            if expected:
                leader=re.sub(r'(?:作为|为)牵头(?:方|人)的联合体$', '',norm(expected))
                expected_names=identity_names(leader,doc)
                if '联合体' not in value or name not in expected_names:
                    issues.append({'record_id':event['record_id'],'field':'winning_entity','source_ids':ids,
                        'reason':'核心中标从句明确为具名牵头方联合体；上市公司、其子公司及联合体不能互相替换'})
        if kind == 'equity' and event.get('ratio_denominator') not in (None, '待复核'):
            source, ids = text(event, 'ratio_denominator')
            patterns = {
                '公司总股本': r'总股本|(?:上市公司|本公司|公司)股份总数',
                '股东持股': r'(?:占|为|除以).{0,12}(?:其(?:所)?持|股东持有|该股东持有|本人持有|所持(?:有)?股份)|股东持股',
                '流通股本': r'流通(?:股本|股数|股份总数)'}
            if not re.search(patterns.get(event['ratio_denominator'], r'(?!)'), source):
                issues.append({'record_id': event['record_id'], 'field': 'ratio_denominator',
                               'source_ids': ids, 'reason': '比例分母枚举与本字段直接引用不符，不能沿用其他口径或计划分母'})
    return issues

def currency_proof(event,doc):
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    selected=[bs[i] for i in event.get('evidence',{}).get('currency',{}).get('block_ids',[]) if i in bs]
    # A different company's capital or balance-sheet amount cannot establish
    # this transaction's currency even when cited together with the price.
    rejected=[];accepted=[]
    for b in selected:
        text=norm(b['text'])
        if not re.search('人民币|RMB|CNY',text,re.I):continue
        if re.search('注册资本|注册资金|实收资本|营业收入|净资产|总资产|所有者权益|净利润',text) and not re.search('中标(?:标价|金额)|合同金额|转让价款|转让价格|本次(?:增持|减持|交易)金额',text):
            rejected.append(b['block_id']);continue
        accepted.append(b['block_id'])
    return {'valid':bool(accepted),'source_ids':accepted,'rejected_background_ids':rejected}

def plan_holding_candidates(event,field,doc):
    if field not in ('holding_before','holding_ratio_before') or event.get('event_status')!='拟发生' or event.get('event_type') not in ('增持','减持') or event.get(field) is None:return []
    from .equity_sources import tables,identity_names,unique
    from .cell_evidence import covers,value_of
    names=identity_names(event.get('subject_name'),doc);found=[]
    for local in tables(doc).values():
        if not local:continue
        table_top=min(b['bbox'][1] for b in local);pn=local[0]['page']
        above=[b for p in doc['pages'] if p['page']==pn for b in p['blocks'] if b['block_type']!='table_cell' and b['bbox'][3]<=table_top]
        headings=[b for b in above if re.search(r'(?:计划|拟)(?:增持|减持)主体.*(?:基本情况|持股情况)',norm(b['text']))]
        if not headings:continue
        heading=max(headings,key=lambda b:b['bbox'][1])
        if table_top-heading['bbox'][3]>80:continue
        # A subsequent section or completion statement invalidates the context.
        if any(b['bbox'][1]>heading['bbox'][3] and re.search(r'^[一二三四五六七八九十]+[、.]|实施完成|本次已(?:增持|减持)',norm(b['text'])) for b in above):continue
        nh=[b for b in local if norm(b['text']) in ('姓名','股东名称','股东姓名')]
        if len(nh)!=1:continue
        for cell in local:
            if cell['row']<=nh[0]['row']:continue
            y=(cell['bbox'][1]+cell['bbox'][3])/2
            owners=[b for b in local if norm(b['text']) in names and b['bbox'][1]<=y<=b['bbox'][3] and covers(nh[0],b)]
            if len(owners)!=1:continue
            hs=[b for b in local if covers(b,cell)]
            pattern=r'(?:占总股本|持股)比例\(%\)' if 'ratio' in field else r'持股数量\((?:万|亿)?股\)'
            heads=[b for b in hs if re.fullmatch(pattern,norm(b['text']))]
            if len(heads)!=1 or any(re.search('变动|增持后|减持后|合计|上限',norm(b['text'])) for b in hs):continue
            v=value_of(cell,heads,field)
            if v is None or v!=Decimal(str(event[field])):continue
            found.append({'cell':cell,'refs':unique([cell,heads[0],owners[0],nh[0],heading]),'relation':'same_subject_plan_start_holding_not_transaction'})
    return list({c['cell']['block_id']:c for c in found}.values())

def listed_role_proofs(subject,doc):
    from .source_business import sentences,named,current,unique
    from .source_context import ROLE_ORDER
    out=[]
    for clause in sentences(doc):
        if not all(current(b,doc) for b in clause['refs']):continue
        text=norm(clause['text'])
        for name,definitions in named(subject,doc).items():
            for role in ('董事','高级管理人员'):
                prefix=re.escape(role)+(r'(?:、高级管理人员)?' if role=='董事' else '')
                pattern=prefix+r'(?:[\u4e00-\u9fff]{2,4}(?:先生|女士)?、)*'+re.escape(name)+r'(?:先生|女士)?(?=、|，|,|。|；|保证|预计|已|拟|将|通知|$)'
                for match in re.finditer(pattern,text):
                    if re.search(r'(?:非|不是|并非|原|曾任)$',text[max(0,match.start()-5):match.start()]):continue
                    out.append({'value':role,'refs':unique(clause['refs']+definitions),'relation':'explicit_same_role_named_list'})
    return sorted(out,key=lambda r:(ROLE_ORDER.index(r['value']),len(r['refs'])))

def announcement_date_proof(doc):
    from datetime import date
    if not doc['pages']:return None
    p=doc['pages'][-1];lines=sorted((b for b in p['blocks'] if b['block_type']!='table_cell'),key=lambda b:b['bbox'][1]);found=[]
    for i,b in enumerate(lines):
        match=re.fullmatch(r'(\d{4})年(\d{1,2})月(\d{1,2})日',norm(b['text']))
        if not match or i==0:continue
        previous=lines[max(0,i-2):i]
        if not any('董事会' in norm(x['text']) for x in previous):continue
        try:value=date(*map(int,match.groups())).isoformat()
        except ValueError:continue
        found.append({'value':value,'refs':previous+[b]})
    return found[0] if len(found)==1 else None
