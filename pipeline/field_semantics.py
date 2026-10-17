"""Explicit source normalization is distinct from raw model/reference-only stages.

No arithmetic between holdings, no total allocation, no missing-value filling.
"""
import copy,re
from decimal import Decimal
from .source_review import blocks
from .multitype_structure import norm
from .equity_sources import identity_names,tables
from .cell_evidence import covers,value_of
from .field_quality import current,transaction_window
from .multitype import set_field

VERSION='v1425-explicit-unit-time-1'

def money_windows(e,doc):
    """Named current transaction, physical consecutive lines, explicit one amount."""
    names=identity_names(e.get('subject_name'),doc);out=[]
    for page in doc['pages']:
        lines=[b for b in page['blocks'] if b['block_type']!='table_cell' and current(b,doc)]
        for i in range(len(lines)):
            for count in (1,2,3,4):
                g=lines[i:i+count]
                if len(g)!=count or any(not 0<=y['bbox'][1]-x['bbox'][3]<=30 for x,y in zip(g,g[1:])):continue
                text=norm(''.join(b['text'] for b in g))
                if not any(n and n in text for n in names) or not re.search('增持|减持|转让',text) or re.search('不低于|不超过|拟增持|拟减持|上限|下限',text):continue
                ms=list(re.finditer(r'(?:人民币)?(\d[\d,]*(?:\.\d+)?)(亿|万)?元',text))
                if len(ms)!=1:continue
                m=ms[0];v=Decimal(m[1].replace(',',''))*(100000000 if m[2]=='亿' else 10000 if m[2]=='万' else 1)
                out.append({'value':v,'raw_number':Decimal(m[1].replace(',','')),'refs':g,'raw':m[0]})
    minimal=[c for c in out if not any(set(b['block_id'] for b in z['refs'])<set(b['block_id'] for b in c['refs']) for z in out)]
    return minimal

def normalize(payload,doc,kind,trace=()):
    if payload is None:return None,[],[]
    out=copy.deepcopy(payload);changes=[];observations=[];bs=blocks(doc)
    def put(e,f,v,refs,why):
        old={'value':e[f],'reason':e['null_reasons'][f],'evidence':copy.deepcopy(e['evidence'][f])}
        set_field(e,f,v,refs)
        if v is None:e['null_reasons'][f]=why
        e['evidence'][f]['status']='原文程序处理；不是原始模型成绩'
        changes.append({'record_id':e['record_id'],'field':f,'before':old,'after':{'value':v,'reason':e['null_reasons'][f],'evidence':copy.deepcopy(e['evidence'][f])},'reason':why,'method':VERSION,'not_raw_model_score':True})
    for e in out['events']:
        # Security-class wording (人民币普通股) does not establish the
        # currency of a transaction. Clear a model-supplied CNY only when no
        # price or amount is disclosed and the cited text is solely that
        # stock-class wording.
        if kind=='equity' and e.get('currency')=='CNY' and e.get('price') is None and e.get('amount') is None:
            selected_currency=[bs[i] for i in e.get('evidence',{}).get('currency',{}).get('block_ids',[]) if i in bs]
            if '人民币普通股' in ''.join(b['text'] for b in selected_currency):
                put(e,'currency',None,[],'原文仅说明股票种类为人民币普通股，未披露本次交易币种')
        for f in e['evidence']:
            if e.get(f) is None:continue
            selected=[bs[i] for i in e['evidence'][f]['block_ids'] if i in bs]
            text=norm(''.join(b['text'] for b in selected))
            if kind=='equity' and f in ('holding_ratio_before','holding_ratio_after') and e.get(f)==0 and '%' not in text and '％' not in text:
                observations.append({'record_id':e['record_id'],'field':f,'kind':'zero_ratio_unit_unproved','source_ids':[b['block_id'] for b in selected],'quotes':[b['text'] for b in selected]})
                put(e,f,None,[],'原文表格仅有比例列的0值，未提供直接百分号单位；保留空值，避免把格式化0误作确定比例')
                continue
            if kind=='equity' and e['event_status']=='拟发生' and f in ('shares','change_ratio','amount') and re.search('不超过|不低于|上限|下限|不高于|最多',text):
                observations.append({'record_id':e['record_id'],'field':f,'kind':'plan_bound_not_exact','source_ids':[b['block_id'] for b in selected],'quotes':[b['text'] for b in selected],'bound_value_not_transaction':e[f]})
                put(e,f,None,[],'原文仅披露计划界限，未披露确定成交'+('股数' if f=='shares' else '比例' if f=='change_ratio' else '金额')+'；界限原文另存追溯记录');continue
            if kind=='equity' and f=='shares' and re.search('共计持有|累计持有|增持公司股份至|持股数量|持股数',text) and not re.search(r'已增持.{0,6}数量|买入.{0,15}[\d,]+股|减持股数|增持股数',text):
                observations.append({'record_id':e['record_id'],'field':f,'kind':'cumulative_not_current','source_ids':[b['block_id'] for b in selected],'quotes':[b['text'] for b in selected]})
                put(e,f,None,[],'引用只有累计持股或增持至的数量，未直接披露当次股数；禁止前后相减或借其他公告');continue
            if kind=='bid' and f=='consortium_share_ratio' and re.search('工程量|工作量|施工任务',text):
                observations.append({'record_id':e['record_id'],'field':f,'kind':'workload_not_equity_share','source_ids':[b['block_id'] for b in selected],'quotes':[b['text'] for b in selected]})
                put(e,f,None,[],'原文披露的是工程量/工作量比例，未披露联合体权益份额；不以工程量推定股权比例');continue
            # Correct a missing conversion only when the selected single cell is
            # directly covered by the quoted unit header; never select a new number.
            if f not in ('shares','amount','company_amount','holding_before','holding_after','holding_ratio_before','holding_ratio_after','change_ratio'):continue
            numeric=[b for b in selected if b['block_type']=='table_cell' and re.fullmatch(r'\d[\d,]*(?:\.\d+)?[%％]?',norm(b['text']))]
            if len(numeric)!=1:continue
            cell=numeric[0];heads=[h for h in selected if h['block_type']=='table_cell' and covers(h,cell)]
            if not heads:continue
            v=value_of(cell,heads,f)
            if v is None:continue
            raw=Decimal(norm(cell['text']).replace(',','').rstrip('%％'))
            if Decimal(str(e[f]))==raw and v!=raw:
                put(e,f,float(v),selected,'只换算已引用的唯一直接数值格及覆盖本列的单位，不选邻列、不相减、不分摊')
        if kind=='equity':
            # Missing transaction denominator cannot borrow holdings' total-capital header.
            if e['change_ratio'] is not None:
                ratio_text=norm(''.join(e['evidence']['change_ratio']['quotes']))
                denominator_text=norm(''.join(e['evidence']['ratio_denominator']['quotes']))
                confirmed=e['ratio_denominator'] not in (None,'待复核') and (bool(re.search('总股本|上市公司股份总数|股东持股|流通股本',denominator_text)) and not bool(re.search('变动前|变动后|持股前|持股后',denominator_text)))
                if not confirmed:
                    observations.append({'record_id':e['record_id'],'field':'change_ratio','kind':'transaction_denominator_unproved','source_ids':e['evidence']['change_ratio']['block_ids'],'quotes':e['evidence']['change_ratio']['quotes'],'source_ratio_text':ratio_text})
                    put(e,'change_ratio',None,[],'当次比例原文没有明确分母；持股表比例不能补证，本次比例原文另存追溯记录')
                    if e['ratio_denominator'] is not None:put(e,'ratio_denominator',None,[],'本次变动比例的分母未直接披露；不借累计或前后持股表头')
            selected=[bs[i] for i in e['evidence']['date_raw']['block_ids'] if i in bs];text=norm(''.join(b['text'] for b in selected))
            conditional=bool(re.search('交易日|停牌|顺延|条件.*满足|自.*披露.*(?:个月|日)',text))
            cutoff=bool(re.search('截至|截止',text)) and not re.search(r'\d{4}年.{0,15}(?:至|到)\d{4}年',text)
            if conditional or cutoff:
                date_kind='条件日期' if conditional else '待复核'
                for f in ('date_start','date_end'):
                    if e[f] is not None:put(e,f,None,[],'原文为条件实施窗口或统计截止日，不是可确定的实际交易起止日')
                if e['date_kind']!=date_kind:put(e,'date_kind',date_kind,selected,'按条件期限/统计截止原文分类，不推算公历日期')
            if e['amount'] is not None:
                candidates=[c for c in money_windows(e,doc) if c['value']==Decimal(str(e['amount'])) or c['raw_number']==Decimal(str(e['amount']))]
                ids=set(e['evidence']['amount']['block_ids']);chosen=[c for c in candidates if ids&{b['block_id'] for b in c['refs']}]
                if len(chosen)==1:
                    c=chosen[0]
                    if e['evidence']['amount']['block_ids']!=[b['block_id'] for b in c['refs']] or Decimal(str(e['amount']))!=c['value']:
                        put(e,'amount',float(c['value']),c['refs'],'同主体当前交易连续原文仅有一个明确金额及单位；万元/亿元转换为元，不借历史计划')
    return out,changes,observations
