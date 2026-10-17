"""Independent business dictionaries; pledge retains its original 21 fields."""
from .common import FIELDS as PLEDGE_FIELDS,SPEC as PLEDGE_SPEC

BID={
 'event_type':('enum',['候选中标','正式中标','入围','中选','合同签订','中标更正']),
 'project_name':('string',None),'tenderer':('string',None),'winning_entity':('string',None),
 'event_status':('enum',['候选','已中标','入围','已签约','更正','待复核']),
 'amount':('number',None),'currency':('enum',['CNY','USD','EUR','HKD','其他']),
 'amount_scope':('enum',['项目总额','联合体总额','公司份额','标段金额','合同金额','待复核']),
 'amount_raw':('string',None),'company_amount':('number',None),'company_amount_raw':('string',None),
 'consortium_members':('string',None),'consortium_share_ratio':('ratio',None),
 'announcement_date':('date',None),'notification_date':('date',None),
 'duration_raw':('string',None),'project_identifier':('string',None),'conditions_raw':('string',None)}
EQUITY={
 'event_type':('enum',['增持','减持','协议转让','司法划转','其他股份变动']),
 'subject_name':('string',None),'subject_role':('string',None),
 'direction':('enum',['增加','减少','转让','受让','其他']),
 'change_method':('string',None),'shares':('number',None),'shares_raw':('string',None),
 'change_ratio':('ratio',None),'ratio_denominator':('enum',['公司总股本','股东持股','流通股本','待复核']),
 'date_raw':('string',None),'date_start':('date',None),'date_end':('date',None),
 'date_kind':('enum',['确定日期','区间','条件日期','多日期','缺失','待复核']),
 'price':('number',None),'amount':('number',None),'currency':('enum',['CNY','USD','EUR','HKD','其他']),
 'holding_before':('number',None),'holding_after':('number',None),
 'holding_ratio_before':('ratio',None),'holding_ratio_after':('ratio',None),
 'event_status':('enum',['拟发生','进行中','已发生','已完成','未实施','待复核']),
 'counterparty':('string',None)}
DICTS={'bid':BID,'equity':EQUITY}
LABELS={'event_type':'事件类型','project_name':'项目名称','tenderer':'招标人','winning_entity':'中标主体',
 'event_status':'事件状态','amount':'金额（币种原单位）','currency':'币种','amount_scope':'金额口径',
 'amount_raw':'金额原文','company_amount':'公司份额金额','company_amount_raw':'公司金额原文',
 'consortium_members':'联合体成员','consortium_share_ratio':'联合体份额','announcement_date':'公告日期',
 'notification_date':'通知日期','duration_raw':'期限原文','project_identifier':'项目编号','conditions_raw':'条件原文',
 'subject_name':'变动主体','subject_role':'主体身份','direction':'变动方向','change_method':'变动方式',
 'shares':'变动股数（股）','shares_raw':'股数原文','change_ratio':'变动比例','ratio_denominator':'比例分母',
 'date_raw':'时间原文','date_start':'起始日期','date_end':'结束日期','date_kind':'日期类别','price':'价格',
 'holding_before':'变动前持股（股）','holding_after':'变动后持股（股）','holding_ratio_before':'变动前持股比例',
 'holding_ratio_after':'变动后持股比例','counterparty':'交易对方'}
LABELS.update({'shareholder_name':'股东名称','shareholder_role':'股东身份','pledged_shares':'本次股数（股）',
 'pledge_start_date':'起始日期','pledge_end_date':'到期或解除日期','is_supplementary_pledge':'是否补充质押',
 'is_extension':'是否展期','shareholder_holding_ratio':'占股东持股比例','total_share_capital_ratio':'占总股本比例',
 'cumulative_pledged_shares':'累计质押股数','cumulative_holding_ratio':'累计占持股比例',
 'cumulative_total_capital_ratio':'累计占总股本比例','pledgee':'质权人','pledge_purpose':'质押用途',
 'financing_amount':'融资金额（元）','pledge_start_date_raw':'起始日期原文','pledge_end_date_raw':'到期日期原文',
 'pledge_start_date_kind':'起始日期类别','pledge_end_date_kind':'到期日期类别'})
NOTES='''逐个实际项目或原表独立交易行标注，重复行保留，合计行不新增事件。非目标允许零事件。
数值单位：股数统一为股，比例0到1，金额按原币种主单位；人民币万元转换为元、亿元转换为元，不做汇率换算。
每一非空字段须有区块ID、页码和逐字引文，三个数组均不得为空。分类字段也必须引用依据。
引文必须逐字复制单个区块text；跨行则逐块分别引用，不连接、不省略、不添加称谓。页码取区块page。
数值证据同时引用本交易单元格及单位/表头；持股前后比例分别引用对应列标题。截止日不等于实际交易起止日。
无法找到可靠证据就把业务值设null并解释缺口；禁止用空引用占位换取格式通过。空值注明不适用、未披露或证据不足，并解释依据。
中标：候选不等于正式中标；框架金额不等于实际收入；联合体总额不等于公司份额。没有明确原文，不分摊金额，不推算公司金额。
股权变动：拟减持上限不等于实际减持数量；计划、实施、完成分开。持股数累计行不作交易。协议转让涉及谁增加或减少须按主体分别辨识。
条件日期保留原文，标准日期为null；日期区间保留两端。9999年只照录，业务含义保留复核。更正前后不作为两笔新交易。
标注属于开发样本候选，不能作为独立双人标注或独立测试成绩。'''
def fields(kind):return list(DICTS[kind]) if kind!='pledge' else PLEDGE_FIELDS
def schema(kind):
    props={}
    for f,(t,values) in DICTS[kind].items():
        p={'type':['number' if t in ('number','ratio') else 'string','null']}
        if t=='enum':p['enum']=values+[None]
        if t in ('number','ratio'):p['minimum']=0
        if t=='ratio':p['maximum']=1
        props[f]=p
    ev={'type':'object','properties':{'page':{'type':'array','items':{'type':'integer','minimum':1}},
      'block_ids':{'type':'array','items':{'type':'string'}},'quotes':{'type':'array','items':{'type':'string'}},
      'table_location':{'type':'string'},'status':{'type':'string'}},'required':['page','block_ids','quotes','table_location','status'],'additionalProperties':False}
    props.update(record_id={'type':'string'},null_reasons={'type':'object','properties':{f:{'type':['string','null']} for f in DICTS[kind]},'required':fields(kind),'additionalProperties':False},
      evidence={'type':'object','properties':{f:ev for f in DICTS[kind]},'required':fields(kind),'additionalProperties':False})
    return {'type':'object','properties':{'scope_label':{'type':'string','enum':['目标公告','相关但非目标公告','待复核']},
      'scope_reason':{'type':'string'},'events':{'type':'array','items':{'type':'object','properties':props,'required':list(props),'additionalProperties':False}}},
      'required':['scope_label','scope_reason','events'],'additionalProperties':False}
