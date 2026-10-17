"""Conservative same-value cell repair. Never calculate or alter business values."""
import copy,re
from decimal import Decimal
from .multitype_structure import norm,meaning,section_at
from .multitype import set_field,validate
from .model_trial import business

VERSION='v1415-cell-evidence-1'
NUMERIC=('shares','price','holding_before','holding_after','holding_ratio_before','holding_ratio_after','company_amount')

def covers(h,b):
    return h['page']==b['page'] and h.get('table_index')==b.get('table_index') and h['row']<b['row'] and h['bbox'][0]-.5 <= (b['bbox'][0]+b['bbox'][2])/2 <= h['bbox'][2]+.5

def value_of(cell,headers,field):
    raw=norm(cell['text']).replace('％','%')
    if not re.fullmatch(r'\d[\d,]*(?:\.\d+)?%?',raw):return None
    v=Decimal(raw.rstrip('%').replace(',',''));text=' '.join(h['text'] for h in headers)
    if 'ratio' in field:
        if '%' not in raw and '%' not in text and '％' not in text:return None
        return v/100
    if '%' in raw:return None
    if '亿元' in text or '亿股' in text:return v*100000000
    if '万元' in text or '万股' in text:return v*10000
    if field=='company_amount' and '元' not in text:return None
    if field=='price' and '元' not in text:return None
    if field in ('shares','holding_before','holding_after') and '股' not in text:return None
    return v

def field_headers(field,cell,cells):
    hs=[h for h in cells if covers(h,cell)]
    before='before' in field;word='前' if before else '后'
    if field.startswith('holding_') or field in ('holding_before','holding_after'):
        group=[h for h in hs if word in norm(h['text']) and meaning(h['text']) in ('holding_before','holding_after')]
        opposite=[h for h in hs if ('后' if before else '前') in norm(h['text']) and meaning(h['text']) in ('holding_before','holding_after')]
        leaf=[h for h in hs if ('比例' in h['text'] or '%' in h['text'])] if 'ratio' in field else [h for h in hs if re.search('持股数|持股量',norm(h['text'])) and '比例' not in h['text']]
        if len(group)!=1 or len(leaf)!=1 or opposite:return []
        return list({h['block_id']:h for h in group+leaf}.values())
    role={'shares':'quantity','price':'price','company_amount':'amount'}[field]
    matches=[h for h in hs if meaning(h['text'])==role]
    return matches if len(matches)==1 else []

def row_subject(cell,cells,field,name):
    role='winner' if field=='company_amount' else 'subject'
    hs=[h for h in cells if meaning(h['text'])==role and h['row']<cell['row']]
    if len(hs)!=1 or not name:return []
    h=hs[0]
    # Merged cells require actual vertical coverage; an empty row is never inherited.
    y=(cell['bbox'][1]+cell['bbox'][3])/2
    names=[b for b in cells if b['column']==h['column'] and b['row']>h['row'] and b['bbox'][1]<=y<=b['bbox'][3] and norm(b['text'])==norm(name)]
    if len(names)!=1:return []
    return [h,names[0]]

def candidates(event,field,doc,trace):
    blocks={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    selected=[blocks[i] for i in event['evidence'][field]['block_ids'] if i in blocks]
    anchor=blocks.get(trace.get('transaction_anchor'));scope=selected+([anchor] if anchor else [])
    cells=[b for b in blocks.values() if b['block_type']=='table_cell']
    found=[]
    for b in cells:
        if section_at(doc,b['page'],b['bbox'][1])=='更正前':continue
        if not any(s['page']==b['page'] and (
            s['block_type']=='table_cell' and s.get('table_index')==b.get('table_index') and s['row']==b['row']
            or s['block_type']!='table_cell' and b['bbox'][1]<=(s['bbox'][1]+s['bbox'][3])/2<=b['bbox'][3] and min(s['bbox'][2],b['bbox'][2])>max(s['bbox'][0],b['bbox'][0])) for s in scope):continue
        local=[c for c in cells if c['page']==b['page'] and c['table_index']==b['table_index']]
        headers=field_headers(field,b,local)
        if not headers:continue
        value=value_of(b,headers,field)
        if value is None or abs(value-Decimal(str(event[field])))>Decimal('0.00000001'):continue
        subject=row_subject(b,local,field,event['winning_entity' if field=='company_amount' else 'subject_name'])
        if not subject:continue
        if field=='company_amount' and any('联合体' in x['text'] for x in subject):continue
        found.append([b]+headers+subject)
    return found

def repair(payload,doc,kind,trace):
    fixed=copy.deepcopy(payload);changes=[];unresolved=[];by_id={r['record_id']:r for r in trace}
    for e in fixed['events']:
        for f in NUMERIC:
            if f not in e or e[f] is None:continue
            choices=candidates(e,f,doc,by_id.get(e['record_id'],{}))
            if len(choices)!=1:
                unresolved.append({'record_id':e['record_id'],'field':f,'candidate_count':len(choices),'reason':'没有唯一的同值、同主体、对应语义列候选；不修改值或猜引用'})
                continue
            chosen=choices[0];target=[b['block_id'] for b in chosen];before=copy.deepcopy(e['evidence'][f])
            if before['block_ids']==target:continue
            reason=e['null_reasons'][f]
            set_field(e,f,e[f],chosen);e['null_reasons'][f]=reason;e['evidence'][f]['status']='唯一同值单元格/表头/主体引用修复；业务值不变'
            changes.append({'record_id':e['record_id'],'field':f,'value':e[f],'before':before,'after':copy.deepcopy(e['evidence'][f]),
                'candidate_count':1,'business_value_unchanged':True,'method':VERSION,'reason':'同页表格区域及行范围、直接主体、对应前后/单位列，数值按直接单位与原值完全一致；不读取标签'})
    assert business(payload,kind)==business(fixed,kind)
    return fixed,changes,unresolved

def strict_check(payload,doc,kind):
    result=validate(payload,doc,kind);errors=list(result['errors']);bs={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    if kind=='equity':
        for e in payload['events']:
            if e['change_ratio'] is None:continue
            refs=[bs[i] for i in e['evidence']['change_ratio']['block_ids'] if i in bs]
            text=norm(''.join(b['text'] for b in refs))
            if '比例' in text or '%' in text:
                direct=[]
                for m in re.finditer(r'(?:增持|减持|变动|转让|买入|卖出)[^。；]{0,35}?\d[\d,.]*(?:万|亿)?股([^。；]{0,65}?)(\d[\d.]*[%％])',text):
                    if re.search(r'持有|持股|增持后|减持后|变动后',m[1]):continue
                    direct.append(Decimal(m[2].rstrip('%％'))/100)
                if not any(abs(v-Decimal(str(e['change_ratio'])))<=Decimal('0.00000001') for v in direct):
                    errors.append(f'{e["record_id"]}/change_ratio: 缺少本次变动股数所对应的直接比例，前后持股比例不能代替')
    return {'valid':not errors,'errors':list(dict.fromkeys(errors)),'review_flags':result['review_flags']}
