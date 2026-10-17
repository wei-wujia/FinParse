from source_relations import *
def source_product_rows(doc, old):
    lines = [b for p in doc['pages'] for b in p['blocks'] if b['block_type'] != 'table_cell']
    text = ''
    sp = []
    for b in lines:
        a = len(text)
        text += norm(b['text'])
        sp.append((a, len(text), b))
    out = []
    trace = []
    annotations = []
    for m in re.finditer('\\(分标编号[：:]([^）)]*)\\)金额约([\\d,.]+)万元', text):
        prev = max(text.rfind('。', 0, m.start()), text.rfind('；', 0, m.start()), text.rfind('，', 0, m.start()))
        label = text[prev + 1:m.start()]
        label = label.split('该项目')[-1]
        label = re.sub('^公司(?:子公司.*?)?预计中标', '', label)
        context = text[max(0, m.start() - 280):m.start()]
        matches = list(re.finditer('公司子公司(.{2,40}?)预计中标该项目', context))
        parent = list(re.finditer('(?<![\\u4e00-\\u9fff])公司预计中标该项目', context))
        subject = matches[-1][1] if matches and (not parent or matches[-1].start() > parent[-1].start()) else doc['document'].get('listed_company')
        if not subject:
            subject = next((e['winning_entity'] for e in old['events'] if '股份有限公司' in (e['winning_entity'] or '')), None)
        refs = [b for a, z, b in sp if a < m.end() and z > prev + 1]
        anchor = next((b for a, z, b in sp if a <= m.start(2) < z))
        project_context = [e for e in old['events'] if e.get('project_identifier') and e['project_identifier'] in text[:m.start()]]
        if not project_context or not refs or (not subject):
            continue
        source = project_context[-1]
        e = copy.deepcopy(source)
        e['record_id'] = 'source-product-' + anchor['block_id']
        set_field(e, 'project_name', source['project_name'] + ' / ' + label + '（' + m[1] + '）', unique([b for b in refs] + [blocks(doc)[i] for i in source['evidence']['project_name']['block_ids']]))
        set_field(e, 'winning_entity', subject, unique(refs + [b for a, z, b in sp if z > max(0, m.start() - 280) and a < m.start() and (subject in norm(b['text']))]))
        v = float(Decimal(m[2].replace(',', '')) * 10000)
        for f in ('amount', 'company_amount'):
            set_field(e, f, v, refs)
        for f in ('amount_raw', 'company_amount_raw'):
            set_field(e, f, m[2] + '万元', refs)
        set_field(e, 'amount_scope', '公司份额', refs)
        annotations.append({'record_id': e['record_id'], 'lots_raw': m[1], 'amount_rule': '原文一条独立金额条款对应一条产品/标包组；多个包只给合计金额时不拆分均分', 'numeric_value': v, 'source_ids': [b['block_id'] for b in refs]})
        out.append(e)
        trace.append({'record_id': e['record_id'], 'transaction_anchor': anchor['block_id'], 'origin': 'source_product_amount_clause_not_raw_model'})
    if len({t['transaction_anchor'] for t in trace}) != len(trace):
        return (None, [], [])
    return ({'scope_label': '目标公告', 'scope_reason': '逐个产品/标包组的直接金额条款记录；同条款多包无各包金额时保留组，不均分或复制总金额', 'events': out}, trace, annotations)
