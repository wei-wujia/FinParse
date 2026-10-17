"""Business constraints supplement; source-only, unchanged frozen dictionaries."""
import re,copy
from .complex_evidence import check as previous_check
from .type_specs import fields

VERSION='v1419-business-semantics-1'
NOTES='''保持中标18字段、股权变动22字段和质押21字段不变。逐个原表独立项目/主体行记录，合计不是事件，重复交易行保留。
中标主体是实际投标/中标成员，上市披露公司不因其母公司身份自动成为联合体成员。原单元格两个招标人须完整保留，不拆分未分配金额。
明确“预中标金额”可以换算为amount，但状态保持候选；单纯投标报价仅保留amount_raw，不能作确定中标金额，也不得据候选份额推算公司金额。
框架金额不是实际订单或收入。原表以中标公司披露的金额可以记公司份额，联合体未披露分配不得计算。标包号另作来源注释，不能冒充独立项目编号。
计划公告的明示公历起止日期可写date_start/end，event_status须拟发生；quantity、dates的计划含义另存处理注释。只有相对交易日/条件、没有明示窗口时，不推算日期。
实施公告的统计截止日、签署日不能作为实际成交日期。计划期间与实际统计期间有歧义时保留date_raw，实际首末日期null并解释。
报告中的“变动后持股”如系尚待过户的协议完成后结构，必须额外标明条件性，不能展示为当前实际持股。
变动比例分母只取本交易/明确关联正文；持股前后比例表头及旧计划比例不能直接替代本次变动比例分母。
未实施、无成交价和金额时不默认人民币。不用四舍五入均价乘股数推算成交金额。破折号不等于0。
报告主体的协议转让条款记一条事件，受让人记counterparty；对方有独立披露交易行时再记录对方事件。不把一致行动人不变持股、附件重复条款、旧更正行当作新增交易。
更正前/后逐段识别；保留原始、更正后及AI业务修订输出。业务修订不是模型推理结果，不进入真人A/B答案或封存标签。'''

def blocks(doc):return {b['block_id']:b for p in doc['pages'] for b in p['blocks']}
def norm(text):return re.sub(r'\s+','',text or '')
def dates(text):return [f'{int(y):04d}-{int(m):02d}-{int(d):02d}' for y,m,d in re.findall(r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日',text)]

def literal_dates(text):
    result=dates(text)
    result += [f'{int(y):04d}-{int(m):02d}-{int(d):02d}' for y,m,d in re.findall(r'(\d{4})[./-](\d{1,2})[./-](\d{1,2})',text)]
    for y,m,d,mm,dd in re.findall(r'(\d{4})[./](\d{1,2})[./](\d{1,2})\s*[-至]\s*(\d{1,2})[./](\d{1,2})',text):result.append(f'{int(y):04d}-{int(mm):02d}-{int(dd):02d}')
    return set(result)

def explicit_plan_window(event,doc):
    if event.get('event_status')!='拟发生' or event.get('date_kind')!='区间':return False
    bs=blocks(doc)
    source=' '.join(bs[i]['text'] for i in event['evidence']['date_raw']['block_ids'] if i in bs)
    ds=dates(source)
    if len(ds)!=2 or ds[0]>ds[1] or '减持期间' not in source and '增持期间' not in source:return False
    if (event.get('date_start'),event.get('date_end'))!=tuple(ds):return False
    return all(v in dates(' '.join(bs[i]['text'] for i in event['evidence'][f]['block_ids'] if i in bs)) for f,v in (('date_start',ds[0]),('date_end',ds[1])))

def check(payload,doc,kind):
    out=copy.deepcopy(previous_check(payload,doc,kind));exceptions=[];bs=blocks(doc)
    if kind=='equity':
        # A narrow, independently proved plan-window exception; does not admit actual/relative dates.
        for f in ('date_start','date_end'):
            msg=f'{f}: 条件交易窗口不能当确定实际日期'
            affected=[e for e in payload['events'] if e[f] is not None and re.search('交易日|不得|除外|窗口|届满后|自.*披露',' '.join(e['evidence'][f]['quotes']))]
            if msg in out['errors'] and affected and all(explicit_plan_window(e,doc) for e in affected):
                out['errors'].remove(msg);exceptions.append({'field':f,'reason':'拟发生计划，原文同时明示两端公历日期；不是实际成交日或相对条件推算'})
        for e in payload['events']:
            for f in ('date_start','date_end'):
                txt=norm(''.join(e['evidence'][f]['quotes']))
                if e[f] and any(s in txt for s in ('截至','签署日','签署日期','报告签署')):out['errors'].append(f'{e["record_id"]}/{f}: 报告截止/签署日期不能当成交日期')
                if e[f] and e[f] not in literal_dates(txt):out['errors'].append(f'{e["record_id"]}/{f}: 证据没有明示该公历日期，不能根据通知日或相对月份推算')
            monetary=norm(''.join(e['evidence']['amount']['quotes']))
            if e['event_status']=='拟发生' and e['amount'] is not None and any(s in monetary for s in ('不低于','不超过','下限','上限')):out['errors'].append(f'{e["record_id"]}/amount: 计划金额上下限不能作确定成交金额，保留原文/空值')
            if e['currency'] and e['price'] is None and e['amount'] is None:
                out.setdefault('review_flags',[]).append(f'{e["record_id"]}/currency: 无价款的币种须人工核对是否只是表头单位')
    for e in payload['events']:
        for f in fields(kind):
            ev=e['evidence'][f]
            if e[f] is None:
                if not e['null_reasons'][f] or e['null_reasons'][f] in ('未知',''):out['errors'].append(f'{e["record_id"]}/{f}: 空值理由不可占位')
            elif any(q!=bs[i]['text'] for i,q in zip(ev['block_ids'],ev['quotes'])) or len(ev['block_ids'])!=len(ev['quotes']):out['errors'].append(f'{e["record_id"]}/{f}: 逐字段引文须逐块完全相等')
    out.update(valid=not out['errors'],business_exceptions=exceptions,business_quality_accepted=False)
    return out
