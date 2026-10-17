"""Budget the actual current prompt and identify explicit individual trade rows."""
import copy,json,re
from .equity_model import build_current,translate,coverage as previous_coverage
from .bid_proofs import NOTES
from .equity_sources import tables,norm,numeric

def individual_rows(doc):
    rows=[]
    for cells in tables(doc).values():
        names=[b for b in cells if norm(b['text']) in ('姓名','股东名称','增持主体','减持主体')]
        qty=[b for b in cells if re.fullmatch(r'(?:已)?(?:增持|减持)(?:公司)?(?:股票|股份)?(?:数量|股数)(?:\(股\))?',norm(b['text']))]
        if len(names)!=1 or len(qty)!=1:continue
        nh,qh=names[0],qty[0]
        for cell in cells:
            if cell['column']!=qh['column'] or cell['row']<=qh['row'] or not numeric(cell):continue
            ns=[b for b in cells if b['row']==cell['row'] and b['column']==nh['column'] and norm(b['text']) not in ('','合计','总计','小计')]
            if len(ns)==1:rows.append({'anchor':cell['block_id'],'subject':norm(ns[0]['text']),'name_id':ns[0]['block_id'],'row_ids':[b['block_id'] for b in cells if b['row']==cell['row']],
                'header_ids':[nh['block_id'],qh['block_id']],'method':'明确姓名列 + 已增/减持股数列 + 同一独立数字行；排除合计'})
    return rows

def build(doc,kind,focus_ids=None):
    msgs,wire,aliases=build_current(doc,kind,focus_ids)
    msgs[0]['content']+='\n'+NOTES
    data=json.loads(msgs[1]['content'])
    rows=individual_rows(doc) if kind=='equity' else []
    focus=set(focus_ids) if focus_ids is not None else {b['block_id'] for p in doc['pages'] for b in p['blocks']}
    rows=[x for x in rows if x['anchor'] in focus]
    reverse={v:k for k,v in aliases.items()}
    data['explicit_individual_trade_rows_v1421']=translate(rows,reverse)
    msgs[0]['content']+='\n独立个人交易行须按源表逐行提取，不能以董高合计一条代替各个人；附件及正文重复不新增事件。主区块没有新交易时events=[]、范围按整份公告判断，不能因一个块只有附属信息就把整份公告判非目标。'
    msgs[1]['content']=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    return msgs,wire,aliases

def coverage(doc,kind,parts,audits):
    cv=previous_coverage(doc,kind,parts,audits)
    if kind=='equity':
        expected=individual_rows(doc);anchors={t['transaction_anchor'] for a in audits for t in a.get('source_trace',[])}
        absent=[r for r in expected if r['anchor'] not in anchors]
        cv['explicit_individual_rows']=expected
        if absent:cv['errors'].append('独立个人交易行未逐行覆盖（合计不能代替）：'+','.join(r['anchor'] for r in absent))
    cv['valid']=not cv['errors'];return cv

def prose_duplicates(payload,trace,doc):
    """Flag, never merge, equal-valued prose events across different chunks."""
    if payload is None:return []
    bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']};rs={t['record_id']:t for t in trace};out=[]
    for n,e in enumerate(payload['events']):
        a=rs.get(e['record_id']);block=bs.get((a or {}).get('transaction_anchor'))
        if not a or not block or block['block_type']=='table_cell' or e.get('amount') is None:continue
        for f in payload['events'][n+1:]:
            b=rs.get(f['record_id']);other=bs.get((b or {}).get('transaction_anchor'))
            if not b or not other or other['block_type']=='table_cell' or a.get('part')==b.get('part'):continue
            if e.get('amount')==f.get('amount') and e.get('event_type')==f.get('event_type') and norm(e.get('tenderer'))==norm(f.get('tenderer')):
                out.append({'records':[e['record_id'],f['record_id']],'anchors':[a['transaction_anchor'],b['transaction_anchor']],
                    'reason':'不同块正文重复披露同额、同招标人、同阶段项目，疑似重复；保留双方，不按数值合并，须原页裁定'})
    return out
