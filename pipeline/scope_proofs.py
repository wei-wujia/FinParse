"""Non-listed subsidiary pledge scope requires a source title and named collateral."""
import re
from .multitype_structure import norm

def subsidiary_pledge(doc):
    lines=[b for p in doc['pages'] for b in p['blocks'] if b['block_type']!='table_cell']
    titles=[b for b in lines if b['page']==1 and re.fullmatch(r'关于[^。；]{0,60}质押全资子公司股权的公告',norm(b['text']))]
    if len(titles)!=1:return None
    names=[]
    for b in lines:
        m=re.fullmatch(r'名称[：:]([\u4e00-\u9fff()]{2,70}(?:有限公司|有限责任公司))',norm(b['text']))
        if m:names.append((m[1],b))
    if len(names)!=1:return None
    name,ref=names[0]
    from .equity_sources import identity_names
    ns=set(identity_names(name,doc));proof=[]
    # The separately labelled legal name anchors the exact short-name definition.
    for p in doc['pages']:
        text=norm(''.join(b['text'] for b in p['blocks'] if b['block_type']!='table_cell'))
        ns.update(re.findall(re.escape(name)+r'\((?:以下简称|简称)[“"]([^”"]+)[”"]\)',text))
    for p in doc['pages']:
        ls=[b for b in p['blocks'] if b['block_type']!='table_cell'];text=norm(''.join(b['text'] for b in ls))
        if any(re.search(r'公司持有'+re.escape(n)+r'100%的股权[，,]'+re.escape(n)+r'为公司全资子公司',text) for n in ns):proof+=ls
    if not proof:return None
    return {'scope_label':'相关但非目标公告','scope_reason':'PDF标题及具名质押标的基本情况明确为上市公司持有的全资子公司股权质押；不属于上市公司股东质押上市公司股份的21字段目标范围','source_ids':[b['block_id'] for b in [titles[0],ref]+proof]}
