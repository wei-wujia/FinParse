"""Reject unsupported relationships without changing business values."""
import re
from decimal import Decimal
from .multitype_structure import norm,meaning
VERSION='v142-equity-1'
def check(payload,doc):
    errors=[];bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']};graph=doc.get('multitype_structure',{});links=graph.get('links',[])
    def refs(e,f):return [bs[i] for i in e['evidence'][f]['block_ids'] if i in bs]
    for e in payload['events']:
        subject=norm(e['subject_name'] or '')
        source=norm(''.join(b['text'] for b in bs.values() if b['block_type']!='table_cell'))
        aliases={subject}
        if subject:
            aliases.update(re.findall(re.escape(subject)+r'.{0,4}(?:以下简称|下称)[“"]([^”"]+)[”"]',source))
        for f in ('shares','change_ratio','holding_before','holding_after','holding_ratio_before','holding_ratio_after','price','amount'):
            if e[f] is None:continue
            selected=refs(e,f);nums=[b for b in selected if b['block_type']=='table_cell' and re.fullmatch(r'[\d,.%％ ]+',b['text'])]
            if not nums:
                for b in selected:
                    if b['block_type']=='table_cell' or len(re.findall(r'\d+(?:[,.]\d+)*',b['text']))<2:continue
                    if any(t['page']==b['page'] and t['bbox'][1]<=(b['bbox'][1]+b['bbox'][3])/2<=t['bbox'][3] and min(t['bbox'][2],b['bbox'][2])>max(t['bbox'][0],b['bbox'][0]) for t in graph.get('tables',[])):
                        errors.append(f'{f}: 表格整行混入多个数字，须引用对应单元格与表头')
            for n in nums:
                table=[b for b in bs.values() if b['block_type']=='table_cell' and b['page']==n['page'] and b['table_index']==n['table_index']]
                nh=[h for h in table if meaning(h['text'])=='subject' and h['row']<n['row']]
                if f=='shares':
                    quoted_heads=[b for b in selected if b['block_type']=='table_cell' and any(x in b['text'] for x in ('数量','股数','持股','股份'))]
                    if quoted_heads and all(any(x in b['text'] for x in ('前','后','累计')) for b in quoted_heads):errors.append('shares: 持股累计格不能作本次变动股数')
                    trades=[h for h in quoted_heads if meaning(h['text'])=='quantity']
                    if trades and not any(h['bbox'][0]-1<=(n['bbox'][0]+n['bbox'][2])/2<=h['bbox'][2]+1 for h in trades):errors.append('shares: 本次变动表头与数字列不对应')
                if len(nh)==1:
                    h=nh[0];names=[b for b in table if b['column']==h['column'] and (b['row']==n['row'] or b['bbox'][1]<=(n['bbox'][1]+n['bbox'][3])/2<=b['bbox'][3]) and b['row']>h['row'] and b['text'].strip()]
                    if subject and names and all(norm(b['text']) not in aliases for b in names):errors.append(f'{e["record_id"]}/{f}: 数字行股东与事件主体不一致')
                # Numeric datum requires a quoted unit whose geometry covers the column.
                if f.endswith('ratio') or f.startswith('holding_ratio'):
                    units=[u for u in selected if '%' in u['text'] or '百分' in u['text'] or '％' in u['text']]
                    if not units:errors.append(f'{f}: 比例缺少直接百分号单位')
                    elif not any(u['block_type']!='table_cell' or u['block_id']==n['block_id'] or (u['bbox'][0]-1<=(n['bbox'][0]+n['bbox'][2])/2<=u['bbox'][2]+1 and (u['page']==n['page'] and u['table_index']==n['table_index'] or any(l['table']==f'p{n["page"]}:t{n["table_index"]}' and u['block_id'] in l['header_ids'] for l in links))) for u in units):errors.append(f'{f}: 百分号来自相邻列或未确认跨页')
            if f=='change_ratio' and e['ratio_denominator'] not in (None,'待复核'):
                text=' '.join(b['text'] for b in refs(e,'ratio_denominator'))
                if e['ratio_denominator']=='公司总股本' and not any(s in norm(text) for s in ('总股本','总股份','总股数','上市公司股份总数','公司股份总数')):errors.append('change_ratio: 公司总股本分母无直接原文')
        for f in ('date_start','date_end'):
            if e[f] is None:continue
            text=' '.join(b['text'] for b in refs(e,f))
            if re.search('交易日|不得|除外|窗口|届满后|自.*披露',text) and not e['date_kind']=='待复核':errors.append(f'{f}: 条件交易窗口不能当确定实际日期')
        if e['event_status'] in ('未实施','未发生') and (e['holding_after'] is not None or e['holding_ratio_after'] is not None):errors.append('未实施事件不得推定变动后持股')
    return list(dict.fromkeys(errors))
