"""Prepared-input policy for correction notices with explicit direct trades.

All source/evidence blocks remain intact. Only eligible transaction-anchor enums
are narrowed. Existing requests/receipts are never changed or reinterpreted.
"""
import copy,json,re
from .field_quality import current,transaction_window
from .source_review import blocks
from .multitype_structure import norm

VERSION='v1424-correction-anchor-policy-1'

def constrain(request,full_document):
    out=copy.deepcopy(request);bs=blocks(full_document)
    correction=any(re.fullmatch(r'(?:[（(][一二三四五六七八九十\d]+[)）])?(?:补充)?更正[前后][：:]?',norm(b['text'])) for b in bs.values() if b['block_type']!='table_cell')
    direct=[]
    for b in bs.values():
        if b['block_type']=='table_cell' or not current(b,full_document):continue
        t=norm(b['text'])
        if not re.search(r'\d[\d,]*(?:\.\d+)?(?:万|亿)?股',t) or re.search('共计持有|持股数量|持股数|持股比例|累计持有',t):continue
        if transaction_window(b,full_document):direct.append(b['block_id'])
    if not correction or not direct:return out,{'applied':False,'reason':'仅在更正公告有直接当次股数原文时收紧；其他形态沿用原协议，不声称自动完整识别'}
    focus=set(request['focus_ids']);reverse={v:k for k,v in request['aliases'].items()};allowed=[reverse[i] for i in direct if i in focus and i in reverse]
    schema=out['response_format']['json_schema']['schema'];items=schema['properties']['events']['items'];before=copy.deepcopy(items['properties']['transaction_anchor'])
    if allowed:items['properties']['transaction_anchor']['enum']=allowed
    else:schema['properties']['events']['maxItems']=0
    # Zero-event focus chunks still use whole-notice scope; metadata isn't a new trade.
    out['messages'][0]['content']+='\n更正公告的直接交易锚点已按原文收紧；所有原文仍用于证据。仅持股汇总及历史买卖不能新增当前事件。本块没有允许的直接锚点时events必须为空，但scope_label按全公告上下文判断，不因本块无交易改变公告范围。'
    policy={'version':VERSION,'applied':True,'eligible_source_ids':direct,'focus_anchor_aliases':allowed,'empty_focus_requires_zero_events':not allowed,'source_blocks_unchanged':True,'original_anchor_schema':before,'uses_labels_or_announcement_id':False,'real_API_verified':False}
    out['wire']=schema
    return out,policy
