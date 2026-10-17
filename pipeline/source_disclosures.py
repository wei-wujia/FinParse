"""Current disclosure views, derived exclusively from physical source blocks.

This module owns the source interpretation consumed by extraction, replay and
gates. It never reads run outcomes, announcement IDs or review annotations.
"""
from .source_text import norm, unique
import re
from .source_cache import source_lookup
from .multitype import blank_event, set_field

NUM = r'\d[\d,，]*(?:\.\d+)?'






def prose(doc):
    return [b for p in doc['pages'] for b in p['blocks']
            if b.get('block_type') != 'table_cell' and norm(b.get('text'))]


def span(refs):
    """Keep offsets so a relation cites only its own intersecting blocks."""
    text, positions = '', []
    for b in refs:
        start = len(text)
        text += norm(b['text'])
        positions.append((start, len(text), b))
    return text, positions


def citing(positions, start, end):
    return unique([b for a, z, b in positions if a < end and z > start])


def issuer(doc):
    found = []
    for b in prose(doc):
        if b['page'] != 1:
            continue
        t = norm(b['text'])
        if re.fullmatch(r'[\u4e00-\u9fffA-Za-z()]{3,60}股份有限公司', t):
            found.append((t, [b]))
    return found[0] if len({n for n, _ in found}) == 1 else (None, [])


def declared_aliases(doc):
    from .equity_sources import aliases
    out=list(aliases(doc))
    text,positions=span(prose(doc))
    pattern=r'([\u4e00-\u9fffA-Za-z()]{4,65}(?:有限公司|有限责任公司))\(以下简称[“"]([^”"]+)[”"][，,]'
    for m in re.finditer(pattern,text):
        name=re.split(r'公司子公司|控股子公司|子公司|与|、',m[1])[-1]
        out.append({'full':name,'short':m[2],'refs':citing(positions,m.start(),m.end())})
    return out


def amount(text):
    from .source_rules import value
    m = re.search('(' + NUM + r')(亿元|万元|元|亿港元|万港元|港元)', text)
    if not m:
        return None
    unit = m[2].replace('港', '')
    return value(m[1], unit), m[0], 'HKD' if '港元' in m[2] else 'CNY' if '人民币' in text else None


def event(kind, refs, subject, project=None, doc=None):
    from .semantic_sources import key
    anchor = refs[0]['block_id']
    e = blank_event(kind, 'source-disclosure-' + key(doc or {}, kind, anchor, subject, project or ''))
    e['source_anchor'] = anchor
    e['source_semantic_key'] = key(doc or {}, kind, anchor, subject, project or '')
    set_field(e, 'winning_entity' if kind == 'bid' else 'subject_name', subject, unique(refs))
    if project:
        set_field(e, 'project_name', project, unique(refs))
    return e


def put(e, field, value, refs):
    if value is not None and refs:
        set_field(e, field, value, unique(refs))


def award_fields(e, refs, candidate=False):
    put(e, 'event_type', '候选中标' if candidate else '正式中标', refs)
    put(e, 'event_status', '候选' if candidate else '已中标', refs)


def price_fields(e, text, refs, scope):
    parsed = amount(text)
    # A rate, unit price, bid quote or project investment is never a total.
    if not parsed or re.search(r'投标报价|项目投资|投资总额|元[/／](?:年|吨|盒|瓶|立方米)|每年|费率|回报率', text):
        for f in ('amount', 'amount_scope', 'company_amount'):
            e['null_reasons'][f] = '原文仅有报价、费率、单价或项目投资额，未披露本事项确定中标总额；不乘数量、期限或份额'
        return
    value, raw, currency = parsed
    put(e, 'amount', value, refs)
    put(e, 'amount_raw', raw, refs)
    put(e, 'amount_scope', scope, refs)
    put(e, 'currency', currency, refs)


@source_lookup
def product_rows(doc):
    """A named award followed by an explicit priced '其中，中标' list."""
    from business_relations import sentences
    owner, definitions = issuer(doc)
    if not owner:
        return []
    cs = sentences(doc)
    out = []
    for i, c in enumerate(cs):
        m = re.search(r'其中[，,]中标([^。；]+)', c['text'])
        if not m or i == 0:
            continue
        previous = cs[i - 1]
        # Only immediately preceding same-page company award, no historical
        # headings, different owner, candidate notice or contract-stage total.
        if previous['refs'][-1]['page'] != c['refs'][0]['page']:
            continue
        pm = re.search(r'(?:(?<![\u4e00-\u9fff])公司|(?<=主要内容)公司|' + re.escape(owner) + r')中标[“"]([^”"]+)[”"]项目', previous['text'])
        if not pm or re.search(r'此前|历史|候选|拟|签约', previous['text']):
            continue
        found = list(re.finditer(r'(?:^|[、，,])([^、，,。；\d]{2,40})(' + NUM + r')(亿元|万元|元)', m[1]))
        if len(found) < 2 or any('合计' in x[1] for x in found):
            continue
        for hit in found:
            rr = unique(definitions + previous['refs'] + c['refs'])
            e = event('bid', rr, owner, pm[1] + '—' + hit[1],doc)
            award_fields(e, previous['refs'])
            price_fields(e, hit[0], c['refs'], '标段金额')
            out.append(e)
    return out


@source_lookup
def lot_rows(doc):
    """Current result section, explicit lot-owner-price relation, across pages.

    The section ends at the next numbered heading. Repeated notification text
    is corroboration only when lot, owner and amount agree; not a second event.
    """
    refs = prose(doc)
    starts = [i for i, b in enumerate(refs) if re.search(r'^[一二三四五六七八九十]+[、.]项目(?:进展|中标)情况', norm(b['text']))]
    if len(starts) != 1:
        return []
    start = starts[0] + 1
    end = next((i for i in range(start, len(refs)) if re.match(r'^[一二三四五六七八九十]+[、.]', norm(refs[i]['text']))), len(refs))
    text, positions = span(refs[start:end])
    # Numbered lots are required: arbitrary mentions of a company elsewhere
    # in the section cannot become a winner. A sentence break ends ownership.
    pattern = r'(?:本项目)?(?:设计施工总承包|施工)?(?:\d+|[一二三四五六七八九十])?标段\(([^()]{2,30})\)中标单位为[：:]?([^。；]+?)[，,]中标标价[：:]?(' + NUM + r')元'
    matches = list(re.finditer(pattern, text))
    if not matches:
        return []
    out = []
    for m in matches:
        owner = m[2].strip('，,')
        defs = declared_aliases(doc)
        alias_refs=[]
        # Expand only unique explicitly declared aliases, keeping all joint
        # members. Never select an issuer merely because it is a parent.
        for alias in sorted(defs, key=lambda x: -len(x['short'])):
            short,full=alias['short'],alias['full']
            if short not in ('公司','本公司') and short in owner and len({a['full'] for a in defs if a['short']==short})==1:
                owner = re.sub(re.escape(short)+r'(?=为牵头方|组成的|[，,、。；]|$)',lambda _:full,owner)
                alias_refs+=alias['refs']
        owner = re.sub(r'公司子公司|公司控股子公司|为牵头方|为联合方|牵头方|联合方|组成的的?联合体|的联合体', '', owner)
        owner = owner.strip('，,、')
        if not re.search(r'有限公司|有限责任公司', owner):
            continue
        rr = unique(citing(positions, m.start(), m.end())+alias_refs)
        e = event('bid', rr, owner, m[1],doc)
        from .event_identity import participant_roles
        role_text=m[2]
        for alias in defs:
            if alias['short'] not in ('公司','本公司') and len({a['full'] for a in defs if a['short']==alias['short']})==1:role_text=re.sub(re.escape(alias['short'])+r'(?=为牵头方|组成的|[，,、。；]|$)',lambda _:alias['full'],role_text)
        e['source_participant_roles']=participant_roles(role_text)
        put(e, 'project_identifier', m[1], rr)
        award_fields(e, rr)
        is_joint='联合体' in m[2] or '联合方' in m[2]
        if is_joint and '联合体' not in ''.join(b['text'] for b in rr):
            # Result and notification refer to the same literal lot and price.
            # This admits a joint relationship only from the corroborating
            # current section, never from an unrelated consortium elsewhere.
            joint=re.search(r'[^。；]*联合体[^。；]*'+re.escape(m[1])+r'[^。；]*。中标价[：:]?'+re.escape(m[3])+r'元',text)
            if joint:
                rr=unique(rr+citing(positions,joint.start(),joint.end()))
                put(e,'winning_entity',owner,rr)
            else:
                # The same result clause may itself explicitly say consortium.
                if '联合体' not in m[2]:return []
        price_fields(e, m[3] + '元', rr, '联合体总额' if is_joint else '标段金额')
        if is_joint:
            put(e, 'consortium_members', owner, rr)
        put(e, 'conditions_raw', ' '.join(b['text'] for b in rr), rr)
        following=text[m.end():matches[matches.index(m)+1].start() if matches.index(m)+1<len(matches) else len(text)]
        share=re.search(r'折合预期中标价约为('+NUM+r')元',following)
        if is_joint and share:
            cr=citing(positions,m.end()+share.start(),m.end()+share.end())
            from .source_rules import value
            put(e,'company_amount',value(share[1]),cr)
            put(e,'company_amount_raw',share[0],cr)
            # 工程量96% is not an ownership share; leave share_ratio null.
        out.append(e)
    # Contradictory duplicate lots remain unresolved rather than selecting one.
    by_lot = {}
    for e in out:
        lot = e['project_identifier']
        if lot in by_lot and (e['winning_entity'], e['amount']) != (by_lot[lot]['winning_entity'], by_lot[lot]['amount']):
            return []
        by_lot.setdefault(lot, e)
    return list(by_lot.values())


def labelled_fields(refs):
    """Recognize explicit prose field labels, preserving their source spans."""
    text, positions = span(refs)
    labels = r'项目名称|项目编号|中标人名称|中标人|中标金额|中标总金额|中标总价|中标单价|中标价格|中标价|拟定中标价|采购人|招标人|项目建设单位|工程服务期限|服务期限|服务时间|服务期|施工总工期|工期|成交费率|成交金额|采购代理机构|项目概况|联合体分工情况'
    hits = list(re.finditer('(' + labels + r')[：:]', text))
    out = {}
    for i, hit in enumerate(hits):
        stop = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        value = text[hit.end():stop]
        value = re.split(r'[。；]|(?:[一二三四五六七八九十]+[、.]|\d+[、.])(?=[\u4e00-\u9fff])', value)[0].strip('，,')
        value = re.sub(r'(?:\d+[、.]|\([一二三四五六七八九十]+\))$', '', value)
        if value:
            out.setdefault(hit[1], []).append((value, citing(positions, hit.start(), min(stop, hit.end() + len(value)))))
    return {k: v[0] for k, v in out.items() if len(v) == 1}


@source_lookup
def single_award(doc):
    """One explicitly labelled project with a named current winner/candidate."""
    from business_relations import sentences
    from .field_quality import current
    refs = [b for b in prose(doc) if current(b,doc)]
    fs = labelled_fields(refs)
    owner, definitions = issuer(doc)
    if not owner:
        return []
    project = fs.get('项目名称')
    cs = sentences(doc)
    declared=declared_aliases(doc)
    named_relation=None
    named_subjects=set()
    for c in cs:
        if not all(current(b,doc) for b in c['refs']):continue
        if re.search(r'此前|历史|曾经',c['text']):continue
        for alias in declared:
            for n in (alias['full'],alias['short']):
                if n in ('公司','本公司'):continue
                if re.search(re.escape(n)+r'(?:成功中标|为(?:标包\d+的第\d+)?中标候选人)',c['text']):
                    named_relation=(alias['full'],unique(alias['refs']+c['refs']),c)
                    named_subjects.add(alias['full'])
        explicit=re.search(r'(?:控股子公司|子公司)([\u4e00-\u9fff()]{4,60}有限公司)为该项目标包\d+的中标候选人',c['text'])
        if explicit:named_relation=(explicit[1],c['refs'],c);named_subjects.add(explicit[1])
        explicit=re.search(r'^([\u4e00-\u9fff()]{4,60}有限公司)为标包\d+的第\d+中标候选人',c['text'])
        if explicit:named_relation=(explicit[1],c['refs'],c);named_subjects.add(explicit[1])
    if len(named_subjects)>1:return []
    if not project:
        for c in cs:
            m=re.search(r'成交内容为([^。；，,]+?项目)',c['text'])
            if m and re.search('中标|成交',c['text']):project=(m[1],c['refs']);break
    if not project:
        # A uniquely named notice is a direct project relation too.
        notices = []
        for c in cs:
            for m in re.finditer(r'《([^《》]+?)(?:成交通知书|中标通知书)》', c['text']):
                notices.append((m[1], c['refs']))
        if len({n for n, _ in notices}) == 1 and notices:
            project = notices[0]
    if not project:
        return []
    winner = fs.get('中标人名称') or fs.get('中标人')
    relation = None
    for c in cs:
        if not all(current(b,doc) for b in c['refs']):continue
        t = c['text']
        if re.search(r'分别中标、签约|此前|曾经|2014年', t):
            continue
        if re.search(r'(?:确定公司为|公司(?:再次)?(?:成功)?中标|公司为第一中标候选人|公司成为[^。；]{0,40}候选人)', t) or re.search(re.escape(owner)+r'\(以下简称[^)]*\)中标',t):
            relation = c
            break
        if winner and re.search(r'收到[^。；]{0,100}(?:中标通知书|成交通知书)|中标结果', t):
            relation = c
            break
    if not relation:
        if named_relation:relation=named_relation[2]
        else:return []
    if winner:
        subject, wr = winner
        subject = re.split(r'[，,]中标', subject)[0]
        if not re.search(r'有限公司|有限责任公司', subject):
            return []
    else:
        subject, wr = (named_relation[0],named_relation[1]) if named_relation else (owner, definitions + relation['refs'])
    candidate = bool(re.search(r'候选|拟定', relation['text']))
    # Explicit current candidate evidence takes precedence over an old notice.
    candidate_refs = [b for b in refs if '第一中标候选人' in norm(b['text']) and '中标原因' not in norm(b['text'])]
    if candidate_refs and not winner:
        candidate = True
    rr = unique(wr + relation['refs'] + project[1])
    e = event('bid', rr, subject, project[0],doc)
    put(e, 'project_name', project[0], project[1])
    award_fields(e, candidate_refs or relation['refs'] if candidate else relation['refs'], candidate)
    for label in ('中标总金额', '中标总价', '中标金额', '中标价格', '中标价', '拟定中标价', '成交金额'):
        if label in fs:
            price_fields(e, fs[label][0], fs[label][1], '联合体总额' if '联合体' in subject else '项目总额')
            break
    for label, field in [('招标人', 'tenderer'), ('采购人', 'tenderer'), ('项目编号', 'project_identifier'), ('施工总工期', 'duration_raw'), ('工期', 'duration_raw'), ('服务时间','duration_raw'), ('工程服务期限','duration_raw'), ('服务期限', 'duration_raw'), ('服务期', 'duration_raw')]:
        if label in fs and e.get(field) is None:
            put(e, field, fs[label][0], fs[label][1])
    if e.get('tenderer') is None:
        tenderers=[]
        for c in cs:
            if project[0] not in c['text'] or not all(current(b,doc) for b in c['refs']):continue
            m=re.search(r'该项目招标人为([^。；，,]+)',c['text'])
            if m:tenderers.append((m[1],c['refs']))
        if len({name for name,_ in tenderers})==1 and tenderers:put(e,'tenderer',tenderers[0][0],tenderers[0][1])
    if '联合体' in subject:
        put(e, 'consortium_members', subject, wr)
    condition_refs = [b for b in refs if re.search(r'尚未|拟定|投标报价|中标份额|成交费率|回报率', norm(b['text']))]
    if condition_refs:
        put(e, 'conditions_raw', ' '.join(b['text'] for b in condition_refs), condition_refs)
    return [e]


@source_lookup
def scope_proof(doc, kind):
    """Explicit current non-target transactions; positive mixed events veto."""
    refs = prose(doc)
    title = norm(doc.get('document', {}).get('notice_title') or doc.get('document', {}).get('title', ''))
    text, _ = span(refs)
    proof = None
    if kind == 'bid' and re.search(r'(?:国有建设用地|土地(?:使用权)?).*成交确认', title) and re.search(r'竞得|补缴地价', text):
        if not re.search(r'中标通知书|中标单位|成交供应商|第一中标候选人', text):
            proof = '本次为土地使用权竞得或补缴地价，属于资产取得；不是工程、服务或采购中标'
    if kind == 'equity' and re.search(r'终止.*发行|终止.*控制权变更', title):
        if re.search(r'终止协议|撤回.*申请', text) and re.search(r'仍(?:为)?无控股股东|仍(?:为)?无实际控制人|未发生变化', text):
            if not re.search(r'完成.*过户|本次.*(?:已增持|已减持|实际转让)', text):
                proof = '本次终止发行及拟控制权变更，原文未披露新增实际股份交易；历史审批和拟认购不是成交'
    if kind=='equity' and re.search(r'员工.*增持.*事项调整',title):
        from .source_actuals import section
        current_text,_=span(section(doc,r'.*增持计划相关事项调整情况'))
        if re.search(r'存续期延长\d+个月',current_text) and re.search(r'收益率',current_text):
            if not re.search(r'(?:增持|减持|买入|卖出|转让|受让|过户|认购)[^。；]{0,40}\d[\d,]*股|新增购买|追加增持',current_text):
                proof='本次仅调整已完成员工增持计划的存续期及保障收益率；旧购买股数是历史背景，未披露新增股份交易或个人分配'
    if proof:
        source = [b for b in refs if re.search(r'竞得|补缴地价|终止协议|撤回|仍(?:为)?无|未发生变化|存续期延长|收益率', norm(b['text']))]
        return {'scope_label': '相关但非目标公告', 'scope_reason': proof,
                'source_ids': [b['block_id'] for b in source], 'pages': sorted({b['page'] for b in source})}
    return None


@source_lookup
def bid_rows(doc):
    return product_rows(doc) or lot_rows(doc) or single_award(doc)


@source_lookup
def unresolved_mixed_stages(doc,kind):
    """A mixed award/signing total proves neither each stage nor an award total.

    Apply the same boundary to rules, raw model, replay and final candidates.
    A model supplying a name cannot resolve a source disclosure's ambiguity.
    """
    if kind!='bid':return None
    from business_relations import sentences
    from .field_quality import current
    for c in sentences(doc):
        t=c['text']
        if not all(current(b,doc) for b in c['refs']):continue
        if re.search(r'分别(?:中标、签约|签约、中标)',t) and re.search(r'合计[^。；]{0,12}'+NUM+r'(?:亿元|万元|元)',t):
            if re.search(r'此前|历史|上年度',t):continue
            return {'category':'business','code':'mixed_stage_disclosure','path':'events',
                'reason':'本次批量披露分别中标、签约及合计金额，但未逐项目明确阶段或金额；具名子公司不能证明全部项目均已中标，也不能把混合合计作中标总额',
                'source_ids':[b['block_id'] for b in c['refs']]}
    return None
