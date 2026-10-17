"""Run source business gates before bounded model repair; retain error classes."""
import copy,re
from .business_gate import check as business_check

VERSION='business-replay-1.6.6'
def combine(validation,payload,doc,kind,partial=False,trace=()):
    out=copy.deepcopy(validation)
    if payload is None:return out
    gate=business_check(payload,doc,kind,inventory=[] if partial else None,source_trace=trace)
    issues=list(out.get('issues',[]));errors=list(out.get('errors',[]))
    for error in gate['errors']:
        path=error['path'];match=re.fullmatch(r'events\[(\d+)\](?:\.(\w+))?',path)
        record=None;field=None
        if match:
            record=payload['events'][int(match[1])]['record_id'];field=match[2]
        message=(record+'/'+field+': ' if record and field else path+': ')+error['reason']
        errors.append(message)
        issues.append({'category':'business','code':'source_row_coverage' if path=='events' else 'source_business_gate','message':message,'record_id':record,'field':field,'source_ids':error['source_ids']})
    out.update(errors=list(dict.fromkeys(errors)),issues=issues,business_gate=gate)
    out['valid']=not out['errors']
    return out

def structural_retry_needed(validation):
    return any(i.get('code')=='source_row_coverage' for i in validation.get('issues',[]))

def categorized_errors(validation):
    """Preserve mixed legacy errors without crashing or losing their category."""
    known={i.get('message'):i for i in validation.get('issues',[]) if isinstance(i,dict)}
    records=[]
    for error in validation.get('errors',[]):
        if isinstance(error,dict):records.append(copy.deepcopy(error));continue
        message=str(error)
        if message in known:records.append({**known[message],'reason':message});continue
        category='evidence' if re.search('证据|引用|引文|invalid_field_association',message) else 'business' if re.search('交易行|累计|口径|范围|单位|股份|主体|股数|中标|业务|否值',message) else 'transport' if re.search('连接|超时|HTTP|收件|传输',message) else 'format'
        records.append({'category':category,'reason':message,'original_error':error})
    return records
