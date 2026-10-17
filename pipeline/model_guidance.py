"""Source locations for model input; no review answers or model-value mutation."""
import copy
import json
import re

VERSION = 'model-source-locations-5'
NOTES = '''逐字段源位置提示只含原文ID，不是标注答案。每条事件必须绑定自身anchor和主体/项目，数字引用同时包含本主体原文、当次数值及对应语义/单位/分母；不能仅因数值相同跨主体借证据。
项目编号逐字保留在project_identifier；中文第几标段不能替代原文编号。联合体牵头方与成员不能互换，统一项目名称也不能抹掉独立标段。
currency_sources为空时，元/万元/亿元和人民币普通股均不能证明交易币种；未披露的currency应为null。注册资本、其他项目及历史计划的人民币说明不能绑定当前金额。港币/美元必须引用当前交易明确币种。
回购是公司通过回购专用账户实施的事项；“回购主体”不是股东身份。未披露属于身份字典的身份时subject_role=null；公司抬头加回购条款用于绑定主体与数量。不要借预计注销后的股本表，也不要用前后持股相减推当次量。'''

CURRENCY_EXAMPLES = '''币种输出前最后自检：currency默认null，不存在默认人民币规则。先找当前交易明确币种词，再选择对应refs；找不到就输出{value:null,null_reason:"当前交易仅给出元等金额单位，未明确披露币种",refs:[]}，不得因存在金额、报价、平均价或境内公司而填CNY。
以下是虚构的协议说明例子，不是本公告答案或证据：
原文“甲公司本次中标金额100万元”=>currency=null；原文“甲公司本次中标金额人民币100万元”=>currency=CNY且引用当前这句。
原文“历史计划人民币5亿元；本次实际成交金额40元”=>当前成交currency=null，历史计划的人民币不能沿用。
原文“公司注册资本人民币2亿元，本次中标金额港币3000万元”=>本次currency=HKD，注册资本的人民币不作为成交证据。
请对每个事件逐个执行这个检查，再提交完整JSON。'''


def source_groups(doc, kind):
    if kind not in ('equity', 'bid', 'pledge'):
        return []
    if not isinstance(doc.get('document'),dict):return []
    from .source_business import direct_rows
    from .type_specs import fields
    rows = []
    from .rule_interface import extract
    candidate, trace = extract(doc, kind, {'scope_label': '待复核', 'scope_reason': '源位置登记', 'events': []})
    anchors={r['record_id']:r['transaction_anchor'] for r in trace.get('source_trace',[]) if r.get('record_id') and r.get('transaction_anchor')}
    events = candidate['events']
    if kind == 'pledge':
        # Legacy rule rows may themselves contain an incorrect role/column
        # association. Such a reference must never become a mandatory model
        # citation merely because the rule produced it.
        from .evidence_audit import audit, HARD_FAILURES
        rejected = {(r.get('record_id'), r.get('field')) for r in
                    audit({'events': events}, doc) if r.get('outcome') in HARD_FAILURES}
    else:rejected = set()
    for event in events:
        groups = {field: list(ev.get('block_ids', []))
                  for field, ev in event.get('evidence', {}).items()
                  if field in fields(kind) and ev.get('block_ids')
                  and (event.get('record_id'), field) not in rejected}
        anchor=event.get('source_anchor') or anchors.get(event.get('record_id'))
        if not anchor:continue
        from .source_text import blocks
        source=blocks(doc);cell=source.get(anchor,{})
        unit_price=[b['block_id'] for b in source.values() if kind=='bid'
                    and b.get('page')==cell.get('page') and b.get('table_index')==cell.get('table_index')
                    and b.get('block_type')=='table_cell' and re.search(r'单价|元[/／](?:支|片|粒|瓶|套|平方米|m)',b.get('text',''))]
        rows.append({'anchor': anchor, 'fields': groups,'non_total_price_sources':unit_price})
    return rows


def guide(doc, kind, aliases, focus_ids=None):
    reverse = {value: key for key, value in aliases.items()}
    source = doc.get('model_location_registry')
    source = source if source is not None else source_groups(doc, kind)
    rows = []
    for row in source:
        anchor = row['anchor']
        if anchor not in reverse or focus_ids is not None and anchor not in focus_ids:
            continue
        groups = {field: [reverse[i] for i in ids if i in reverse]
                  for field, ids in row['fields'].items()}
        groups = {field: ids for field, ids in groups.items() if ids}
        missing = sorted({i for ids in row['fields'].values() for i in ids if i not in reverse})
        # Apply one source-chain contract to identities, table groups and units,
        # not just trade quantities. Missing context never becomes a partial proof.
        complete = {field: ids for field, ids in groups.items()
                    if all(i in reverse for i in row['fields'][field])}
        rows.append({'anchor': reverse[anchor], 'field_sources': groups,
                     'complete_reference_bundles': complete,
                     'currency_sources': groups.get('currency', []),
                     'context_complete': not missing,
                     'non_total_price_sources':[reverse[i] for i in row.get('non_total_price_sources',[]) if i in reverse],
                     'missing_source_ids': missing,
                     'unknown_boolean_fields': [f for f in ('is_extension', 'is_supplementary_pledge')
                                                if kind == 'pledge' and f not in groups]})
    return {'version': VERSION, 'source_only': True, 'uses_AI_annotations': False,
            'contains_normalized_answers': False, 'rows': rows}


def attach(messages, doc, kind, aliases, focus_ids=None):
    messages = copy.deepcopy(messages)
    messages[0]['content'] += '\n' + NOTES + '\n' + CURRENCY_EXAMPLES
    messages[0]['content'] += '''\n表格与否值自检：同主体的前后持股字段分别引用姓名、本列数据格、对应前后组标题及数量/百分比单位。整行其他数值、其他主体的同值不能作该字段依据。amount不能用单价、元/支、元/平方米替代总金额，计划上限不能当实际量。每个登记的当前独立主体/项目锚点在其主区块输出一次；更正前表、累计持股和上下文复述不新增交易。
布尔字段默认null；“新增质押”“解除质押”“未提及展期”均不能证明is_extension=false，也不能证明非补充质押。只有本交易明确的是/否单元格或实名否定从句才输出true/false，并引用该行、表头和主体；unknown_boolean_fields是源规则未找到直接证明的提示，不是字段答案。
虚构反例：甲持股前100、后80；乙持股前80、后60，不能因80相同而交叉引用。表头“持股数量（股）”下面的12不能作为12%；“单价120元/支”不能作项目总金额120元。正文未提展期时输出null，不填false。'''
    messages[0]['content'] += '''\n完整引用链协议：complete_reference_bundles中的每组ID共同构成一条直接源证明。对应字段非空时，refs必须包含该组全部ID；不能只挑含数字的行，不能省略前页的实名/简称定义、当次交易语境或本次分母。组中ID只表示原文位置，不指定字段值；仍须逐字读取原文并自行判断。引用缺失不等于业务未披露，不能为了规避引用约束把已明确披露的数值改为空。若原文本身不足才留空并写具体缺口。
以下是虚构反例：甲公司计划减持100股；乙公司实际减持100股。不能用甲公司的计划证明乙公司的实际交易，也不能以数值相等关联主体。第一页面定义“某集团有限公司（简称某集团）”，第二页面“某集团实际增持”，第三行列股数及占本公司总股本比例；非空股数和比例必须同时引用简称定义、该主体实际增持语境及数值/分母所在行。'''
    data = json.loads(messages[1]['content'])
    data['model_source_locations'] = guide(doc, kind, aliases, focus_ids)
    messages[0]['content']+='\n逐行提交前检查：先对照本块anchor清单逐个建立事件，再填写字段；每个字段只使用该anchor对应的complete_reference_bundles。holding_before/after及比例必须分别保留本列组表头和单位，不整行借证据。non_total_price_sources标示本表明示单价单位，不能作amount或company_amount的项目总额；没有独立总额证明就保留空值。不得为满足数量而复制事件。'
    messages[1]['content'] = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    return messages


def reference_constraint(ids, key='refs'):
    """Non-null values require the source chain, never a prescribed value."""
    return {'if': {'properties': {'value': {'not': {'type': 'null'}}}, 'required': ['value']},
            'then': {'properties': {key: {'allOf': [{'contains': {'const': i}} for i in ids]}}}}


def constrain_wire(wire, doc, kind, aliases, focus_ids=None):
    out = copy.deepcopy(wire)
    event = out['properties']['events']['items']
    rows=guide(doc, kind, aliases, focus_ids)['rows']
    anchors=[r['anchor'] for r in rows]
    if anchors and len(anchors)==len(set(anchors)):
        out['properties']['events'].update(minItems=len(anchors),maxItems=len(anchors))
        event.setdefault('properties',{})['transaction_anchor']={'type':'string','enum':anchors}
        for anchor in anchors:
            out['properties']['events'].setdefault('allOf',[]).append({'contains':{'type':'object','properties':{'transaction_anchor':{'const':anchor}},'required':['transaction_anchor']},'minContains':1,'maxContains':1})
    for row in rows:
        props = {f: {'allOf': [reference_constraint(ids)]}
                 for f, ids in row['complete_reference_bundles'].items()}
        if props:
            event.setdefault('allOf', []).append({
                'if': {'properties': {'transaction_anchor': {'const': row['anchor']}},
                       'required': ['transaction_anchor']},
                'then': {'properties': props}})
    return out


def constrain_patch(wire, doc, kind, aliases, trace, selected):
    """The same source-chain contract for a limited field repair."""
    by = {r['anchor']: r for r in guide(doc, kind, aliases)['rows']}
    reverse = {v: k for k, v in aliases.items()}
    anchors = {t['record_id']: reverse.get(t.get('transaction_anchor')) for t in trace}
    for item in selected:
        row = by.get(anchors.get(item['record_id']), {})
        target = wire['properties']['field_updates']['properties'].get(item['record_id'], {})
        for field, ids in row.get('complete_reference_bundles', {}).items():
            if field in item['field_names'] and field in target.get('properties', {}):
                target['properties'][field].setdefault('allOf', []).append(reference_constraint(ids, 'evidence_refs'))
    return wire


def selected_fields(payload, validation, kind):
    """Support structured paths and legacy record/field errors in one place."""
    from .type_specs import fields
    allowed = set(fields(kind))
    events = payload.get('events', [])
    selected = {e['record_id']: set() for e in events}
    errors = list(validation.get('errors', [])) + list(validation.get('issues', []))
    gate = validation.get('business_gate', {})
    errors += list(gate.get('errors', []))
    for error in errors:
        item = error if isinstance(error, dict) else {'message': str(error)}
        field, record = item.get('field'), item.get('record_id')
        path = item.get('path', '')
        hit = re.match(r'^events\[(\d+)\]\.([A-Za-z_]+)(?:[.\[]|$)', path)
        if hit and int(hit[1]) < len(events):
            record, field = events[int(hit[1])]['record_id'], hit[2]
        if field in allowed and (record is None or record in selected):
            for eid in selected if record is None else (record,):
                selected[eid].add(field)
        message = str(item.get('message', item.get('reason', '')))
        hit = re.match(r'^events\[(\d+)\]\.([A-Za-z_]+):', message)
        if hit and int(hit[1]) < len(events) and hit[2] in allowed:
            selected[events[int(hit[1])]['record_id']].add(hit[2])
        for eid in selected:
            prefix = re.escape(eid) + r'/([A-Za-z_]+):'
            hit = re.search(prefix, message)
            if hit and hit[1] in allowed:
                selected[eid].add(hit[1])
        # An error with no event selector can name a field for every event.
        hit = re.match(r'^/([A-Za-z_]+):', message)
        if hit and hit[1] in allowed:
            for fs in selected.values():
                fs.add(hit[1])
    return [{'record_id': e['record_id'],
             'field_names': [f for f in fields(kind) if f in selected[e['record_id']]],
             'errors': [str(x.get('message', x.get('reason', x))) if isinstance(x, dict) else str(x)
                        for x in validation.get('errors', [])]}
            for e in events if selected[e['record_id']]]
