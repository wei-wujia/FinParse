"""A bounded new consumption window; never resets the inherited API ledger."""
import threading
from .common import ROOT,read,write,load_document,now
from .provider import BailianClient
LOCK=threading.Lock()

def slot_path(policy):
    p=(ROOT/policy.get('slot_file','runs/v141_request_slots.json')).resolve()
    if not p.is_relative_to((ROOT/'runs').resolve()) or p.name in ('free_token_ledger.sqlite',):raise PermissionError('请求窗口路径越界')
    return p

def status():
    gate=BailianClient().preflight()
    policy=read(ROOT/'config/live_multitype.json')
    p=slot_path(policy);slots=read(p) if p.exists() else []
    gate['request_limit']=policy['max_requests'];gate['requests_used']=len(slots)
    gate['request_slots_remaining']=max(0,policy['max_requests']-len(slots))
    gate['approved_ids']=policy['ids']
    if not policy['enabled'] or not gate['request_slots_remaining']:
        gate['ready']=False;gate['reasons'].append('本轮新类型真实试跑已结束；可查看历史响应或使用规则/模拟处理')
    return gate
def preflight(aid):
    meta,_=load_document(aid,training_only=True)
    if meta.get('doc_type','pledge') not in ('bid','equity'):raise PermissionError('新类型真实试跑仅中标与股权变动')
    policy=read(ROOT/'config/live_multitype.json')
    if not policy['enabled'] or aid not in policy['ids']:raise PermissionError('本轮仅允许冻结的开发公告真实试跑；其他文件可离线或模拟处理')
    gate=BailianClient().preflight()
    if not gate['ready']:raise PermissionError('；'.join(gate['reasons']))
    return gate
def reserve_slot(aid,key,attempt):
    with LOCK:
        preflight(aid);policy=read(ROOT/'config/live_multitype.json');p=slot_path(policy);slots=read(p) if p.exists() else []
        if any(x['cache_key']==key and x['attempt']==attempt for x in slots):raise PermissionError('请求已有未确定记录；禁止中断后重复发送，请查HTTP原始响应')
        policy=read(ROOT/'config/live_multitype.json')
        if len(slots)>=policy['max_requests']:raise PermissionError('本轮真实请求次数已达上限')
        row={'announcement_id':aid,'cache_key':key,'attempt':attempt,'time':now()};slots.append(row);write(p,slots);return row
