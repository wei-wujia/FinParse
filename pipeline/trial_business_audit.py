"""Post-response source diagnostics; preserve every model business value."""
import re
def audit(payload,doc,kind):
    flags=[];all_text='\n'.join(b['text'] for p in doc['pages'] for b in p['blocks'])
    for e in payload.get('events',[]):
        def add(field,reason):
            ev=e['evidence'][field]
            flags.append({'record_id':e['record_id'],'field':field,'model_value':e[field],'reason':reason,'page':ev['page'],'block_ids':ev['block_ids'],'quotes':ev['quotes'],'status':'待修正/业务验收未通过','business_value_changed':False,'review_method':'程序原文关系检查；非真人双人仲裁'})
        if kind=='bid':
            if e.get('event_type')=='中标更正' and not re.search('更正|修正|勘误',all_text):add('event_type','公告原文没有更正依据，模型选择中标更正缺少语义支持')
            raw=e.get('amount_raw') or ''
            if e.get('amount') is None and re.search(r'\d[\d,.]*\s*(?:亿|万)?\s*(?:港元|人民币|美元|欧元|元)',raw) and not re.search(r'单价|每|元\s*[/／]|元[个只件台]',raw):add('amount','模型已保留明确金额原文，但结构化金额为空；不能把格式通过当字段覆盖完整')
            tq='\n'.join(e['evidence']['tenderer']['quotes'])
            if e.get('tenderer') and not re.search('招标|发包|采购人|业主',tq) and re.search('子公司|成功中标|中标人|中标单位',tq):add('tenderer','所选引文说明中标主体/子公司，没有证明其为招标方；待按原文修正角色')
        if kind=='equity':
            q='\n'.join(e['evidence']['date_raw']['quotes']+e['evidence']['date_kind']['quotes'])
            if re.search('公告之日起|交易日后|交易日后的|禁止减持',q) and e.get('event_status') in ('拟发生','未实施') and e.get('date_kind')!='条件日期':add('date_kind','计划窗口受公告后交易日及禁止交易期间限制，区间类别未表达条件日期')
    return {'format_valid_does_not_imply_business_complete':True,'business_review_complete':False,'passed_this_diagnostic':not flags,'flags':flags,'not_independent_accuracy':True,'no_model_value_changes':True}
