"""Clarify unsupported nulls without claiming the entire source omits them."""
import copy
from .type_specs import fields,LABELS

def process(payload,kind):
    out=copy.deepcopy(payload);changes=[]
    for e in out['events']:
        for f in fields(kind):
            reason=e['null_reasons'][f]
            if e[f] is not None:continue
            if e['evidence'][f]['block_ids']:
                previous=copy.deepcopy(e['evidence'][f])
                e['evidence'][f]={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'空值弃权，原附加引用另存'}
                changes.append({'record_id':e['record_id'],'field':f,'old_evidence':previous,'business_value_changed':False,
                    'source':'值本来就是null；撤下无取值的附加引用，原引用留在此追溯记录，不冒充非空支持证据','review_required':True})
            if reason not in (None,'','未知','不适用（已有值）','证据不足：同上。'):continue
            fresh=f'本次模型响应未给出{LABELS.get(f,f)}的可靠取值和源证据，保留空值待原页核对；不据此宣称公告未披露'
            e['null_reasons'][f]=fresh
            changes.append({'record_id':e['record_id'],'field':f,'old_null_reason':reason,'null_reason':fresh,'business_value_changed':False,
                'source':'已收模型响应为空且没有证据；只是澄清弃权状态，未新增原文缺失结论','review_required':True})
    return out,changes
