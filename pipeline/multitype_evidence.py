"""Unique anchored table evidence repair; business values are immutable."""
import copy,re
from decimal import Decimal,InvalidOperation
from .multitype import set_field
def repair_amount_refs(payload,doc,trace):
    fixed=copy.deepcopy(payload);changes=[]
    blocks={b['block_id']:b for p in doc['pages'] for b in p['blocks']};anchors={x['record_id']:x['transaction_anchor'] for x in trace}
    for e in fixed['events']:
        if e.get('amount') is None:continue
        anchor=blocks.get(anchors.get(e['record_id']))
        if not anchor or anchor['block_type']!='table_cell':continue
        cells=[b for b in blocks.values() if b['block_type']=='table_cell' and b['page']==anchor['page'] and b['table_index']==anchor['table_index']]
        headers=[b for b in cells if b['row']<anchor['row'] and '中标金额' in re.sub(r'\s+','',b['text']) and ('万元' in b['text'] or '亿元' in b['text'] or '元' in b['text'])]
        candidates=[]
        for h in headers:
            for b in cells:
                if b['row']!=anchor['row'] or b['column']!=h['column']:continue
                raw=re.sub(r'\s+','',b['text'])
                if not re.fullmatch(r'\d[\d,]*(?:\.\d+)?',raw):continue
                v=Decimal(raw.replace(',',''))*(100000000 if '亿元' in h['text'] else 10000 if '万元' in h['text'] else 1)
                if abs(v-Decimal(str(e['amount'])))<=Decimal('0.00000001'):candidates.append((b,h))
        if len(candidates)!=1:continue
        b,h=candidates[0];before=copy.deepcopy(e['evidence']['amount']);target=[b['block_id'],h['block_id']]
        if before['block_ids']==target:continue
        set_field(e,'amount',e['amount'],[b,h]);e['evidence']['amount']['status']='唯一交易行及单位表头引用修复/值不变'
        changes.append({'record_id':e['record_id'],'field':'amount','anchor':anchor['block_id'],'before':before,'after':copy.deepcopy(e['evidence']['amount']),
          'value':e['amount'],'business_value_unchanged':True,'unique_candidate_count':1,'reason':'锚点同页同表同行，金额列标题含单位，原始数值按该单位换算精确等于模型值；不查AI标注'})
    return fixed,changes
