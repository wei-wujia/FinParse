"""Prospective bounded reference arrays; preserve business fields and source aliases."""
import copy,json
from .common import fingerprint

VERSION='v1413-reference-bounds-1'
NOTICE='引用数组只列必要且不同的区块ID，同一数组中的每个ID最多出现一次。禁止重复ID填充数组、禁止输出循环列表。不同字段可引用同一原文。只输出JSON，不解释当前现实年份；公告日期按所给原文处理。'

def bound_request(request):
    out=copy.deepcopy(request);wire=out['response_format']['json_schema']['schema']
    event=wire['properties']['events']['items'];aliases=out['aliases'];changed=[]
    for name in ('evidence_refs','holding_headers','ratio_unit_refs'):
        obj=event['properties'].get(name)
        if obj is None:continue
        for field,array in obj['properties'].items():
            candidates=array['items'].get('enum') or list(aliases)
            # A reference cannot legitimately require more entries than distinct candidates.
            array['maxItems']=len(candidates);changed.append({'group':name,'field':field,'maxItems':len(candidates)})
    out['messages'][0]['content']+='\n'+NOTICE
    return out,changed

def duplicate_refs(raw):
    errors=[]
    for event in raw.get('events',[]):
        for name in ('evidence_refs','holding_headers','ratio_unit_refs'):
            for field,ids in event.get(name,{}).items():
                if len(ids)!=len(set(ids)):errors.append(f'{event.get("record_id")}/{name}/{field}: 引用ID重复')
    return errors
