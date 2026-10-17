"""Source-only bid constraints; no document IDs or reviewed answer values."""
import copy,re
from .equity_sources import check as previous
from .type_specs import fields
from .business_quality import norm,literal_dates
from .multitype_structure import section_at

VERSION='v1421-bid-source-1'
NOTES='''中标新增规范：同一项目已明确共同签署合同，以合同签订/已签约记录最新状态，并保留此前中标阶段说明；精确合同金额的amount_scope为合同金额，不能混用四舍五入的中标金额。合同签字盖章生效、实施风险条件保留conditions_raw。
更正公告以本次落款日期作为announcement_date，正文引用旧公告日期不能替代。更正前表/金额不得给更正后交易作证；只取更正后独立行，不新增合计事件。
中标公司列对应的独立金额可记公司份额；同表同口径统一，联合体未披露分配不推算。更正公告event_type=中标更正/event_status=更正；各行入围/正式中标的底层业务状态在追溯注释保留，不把入围框架金额当订单或收入。
招标人单元格有两个单位须完整照录；禁止外部知识补公司名称。招标人不等于建设单位。标包号/标段另存来源注释，不冒充独立项目编号。候选公示日不是收到中标通知日。
null字段必须有具体缺口理由，不能填“不适用（已有值）”、未知或同上。非空字段null_reasons可用“不适用（已有值）”。原文有明确风险条件不能声称未列出条件。'''

def check(payload,doc,kind):
    out=copy.deepcopy(previous(payload,doc,kind))
    if kind!='bid':return out
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    for e in payload['events']:
        for f in fields(kind):
            if e[f] is None:
                reason=e['null_reasons'][f] or ''
                if reason in ('不适用（已有值）','未知','证据不足：同上。','证据不足：同上。'):
                    out['errors'].append(f'{e["record_id"]}/{f}: 空值必须说明本字段的具体原文缺口')
                if e['evidence'][f]['block_ids']:out['errors'].append(f'{e["record_id"]}/{f}: 空值不能携带支持非空值的证据')
            if e[f] is not None and e.get('event_type')=='中标更正':
                refs=[bs[i] for i in e['evidence'][f]['block_ids'] if i in bs]
                if f in ('amount','amount_raw','company_amount','company_amount_raw','currency','project_name','tenderer','winning_entity') and any(section_at(doc,b['page'],b['bbox'][1])=='更正前' for b in refs):
                    out['errors'].append(f'{e["record_id"]}/{f}: 更正前证据不能支持更正后业务值')
        text=norm(''.join(e['evidence']['announcement_date']['quotes']))
        if e['announcement_date'] and literal_dates(text) and e['announcement_date'] not in literal_dates(text):
            out['errors'].append(f'{e["record_id"]}/announcement_date: 日期与引文不符')
        if e['announcement_date'] and re.search('原公告|披露了|公司于',text) and '更正' in e.get('event_type',''):
            out['errors'].append(f'{e["record_id"]}/announcement_date: 旧公告引用日不能当本次落款日')
        identifier=e['project_identifier']
        if identifier and re.fullmatch(r'(?:包\s*\d+(?:[-/]包?\d+)*|/|[-—])',identifier):
            out['errors'].append(f'{e["record_id"]}/project_identifier: 标包号或斜杠不能冒充项目编号')
        tender_refs=[bs[i] for i in e['evidence']['tenderer']['block_ids'] if i in bs]
        def names_text(s):return re.sub(r'[\s、,，;；/]+','',s or '')
        if e['tenderer'] and any(b['block_type']=='table_cell' for b in tender_refs) and names_text(e['tenderer']) not in names_text(''.join(b['text'] for b in tender_refs)):
            out['errors'].append(f'{e["record_id"]}/tenderer: 原表引用不能支持额外公司名称扩写或遗漏后的组合')
    out.update(valid=not out['errors'],business_quality_accepted=False)
    return out
