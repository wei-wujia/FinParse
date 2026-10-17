"""Source-confirmed document roles; no metadata-only negative labels."""
import re
from .multitype_structure import norm

def role(doc):
    title=norm(doc['document'].get('title',''))
    if not any(s in title for s in ('法律意见','核查意')):return None
    first=doc['pages'][0];blocks=[b for b in first['blocks'] if b['block_type']!='table_cell' and (not first.get('height') or b['bbox'][3]<=first['height']*.75)]
    institutions=[b for b in blocks[:8] if any(s in norm(b['text']) for s in ('律师事务所','律师(','证券股份有限公司'))]
    captions=[b for b in blocks[:8] if re.fullmatch(r'(?:法律意见书|[^《》“”"。]{0,90}(?:财务顾问)?核查意见)',norm(b['text'])) and '公告' not in b['text']]
    if not institutions or len(captions)!=1:return None
    return {'role':'intermediary_opinion','reason':'原文封面为中介法律/核查意见；可能重复披露主公告交易，范围待业务裁定，不自动生成新的交易事件',
            'block_ids':[institutions[0]['block_id'],captions[0]['block_id']],'page':[first['page']],'quotes':[institutions[0]['text'],captions[0]['text']]}

def notice_title(doc,blocks):
    title=norm(doc['document'].get('title',''));first=doc['pages'][0]
    for b in blocks:
        if b['block_type']=='table_cell' or b['page']!=first['page'] or (first.get('height') and b['bbox'][3]>first['height']*.6):continue
        text=norm(b['text'])
        if not any(t in text for t in ('中标','中选','入围','减持','增持','转让')):continue
        stem=re.sub(r'(?:的)?公告$','',text)
        if len(stem)>=5 and (stem in title or title.rstrip('公') in text):return b
    return None
