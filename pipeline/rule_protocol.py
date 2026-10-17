"""Explicit protocol migration for newly generated rule candidates only."""
import copy
from .type_specs import fields
from .quality_metrics import inspect_payload

def normalize(payload,kind):
    p=copy.deepcopy(payload);changes=[]
    def log(path,before,after,reason):
        changes.append({'path':path,'before':before,'after':after,'reason':reason,'origin':'规则协议迁移；非模型修复'})
    # Legacy label is a spelling migration only when no target rows are present.
    if p.get('scope_label')=='相关但非目标' and p.get('events')==[]:
        log('scope_label',p['scope_label'],'相关但非目标公告','旧枚举同义迁移；不改变范围判断')
        p['scope_label']='相关但非目标公告'
    for i,e in enumerate(p.get('events',[])):
        reasons=e.setdefault('null_reasons',{})
        for f in fields(kind):
            if f not in e:continue # Missing business values are errors, never invented.
            if e[f] is None and isinstance(e.get('evidence'),dict) and f not in e['evidence']:
                e['evidence'][f]={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'缺失'}
                log(f'events[{i}].evidence.{f}',{'missing':True},e['evidence'][f],
                    '仅为空字段补空证据槽；不增加肯定证据、不修改业务值')
            if f not in reasons:
                v=None if e[f] is not None else f'冻结规则未定位可确定{f}的直接原文，需复核该字段的披露依据'
                log(f'events[{i}].null_reasons.{f}',{'missing':True},v,'补齐协议条目；业务值及证据保持原样')
                reasons[f]=v
    return p,changes

def check(payload,doc,kind):
    a=inspect_payload(payload,doc,kind,True)
    errors=[{'category':'format',**x} for x in a['structure_errors']]
    for x in a['field_checks']:
        if not x['valid']:errors.append({'category':'evidence','path':str(x['event_id'])+'.'+x['field'],'reason':'；'.join(x['reasons'])})
    if payload.get('scope_label')=='相关但非目标公告' and payload.get('events'):
        errors.append({'category':'business','path':'scope_label','reason':'非目标范围与非空目标事件列表矛盾'})
    if payload.get('scope_label')=='目标公告' and not payload.get('events'):
        errors.append({'category':'business','path':'events','reason':'目标范围未生成事件；不能以零事件证明覆盖完整'})
    return {'valid':a['checkable'] and not errors,'errors':errors,'structure':a,'notice':'格式与逐字引用门禁；不证明业务语义或全部事件覆盖正确','business_quality':'未独立评测'}
