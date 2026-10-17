"""Versioned, evidence-preserving baseline. Does not read annotations."""
from __future__ import annotations
import argparse
import copy
import json
import re
from datetime import date
from pathlib import Path
import extract_pipeline as old

VERSION = '1.1.1'
EVENT_TYPES = ['新增质押', '解除质押', '补充质押', '再质押', '质押展期或延期购回', '司法冻结、拍卖后解除质押']
ROLES = ['控股股东', '实际控制人', '控股股东及实际控制人', '控股股东一致行动人', '一致行动人', '第一大股东', '持股5%以上股东', '其他']
EMPTY = {'page': [], 'block_ids': [], 'quotes': [], 'table_location': '', 'status': '缺失'}

def enrich_edges(doc, pdf_path):
    """Recover missing outer cells from PDF characters within header/row geometry.

    No OCR or annotation input. New blocks are stored in the versioned source doc.
    """
    import pdfplumber
    rows=old.table_rows(doc)
    grouped={}
    for row in rows: grouped.setdefault((row['page'],row['table']),[]).append(row)
    with pdfplumber.open(pdf_path) as pdf:
        for (page_no,table), group in grouped.items():
            header=group[0]
            if not old.event_schema(header,doc['document']['title']): continue
            columns={b['column']:b for b in header['cells']}
            for row in group[1:]:
                if '合计' in row['text']: continue
                top=min(b['bbox'][1] for b in row['cells']);bottom=min(b['bbox'][3] for b in row['cells'])
                for col in (min(columns),max(columns)):
                    if col in row['values']: continue
                    # A spanning cell already owns this row. Do not split its text
                    # into fragments that would replace inherited values.
                    if any(b['column']==col and b['bbox'][1]<=top+1 and b['bbox'][3]>=bottom-1
                           for other in group for b in other['cells']): continue
                    left,_,right,_=columns[col]['bbox']
                    page=pdf.pages[page_no-1]
                    chars=[c for c in page.chars if left <= (c['x0']+c['x1'])/2 < right
                           and top <= (c['top']+c['bottom'])/2 < bottom]
                    if not chars: continue
                    chars.sort(key=lambda c:(round(c['top']/3),c['x0']))
                    text=''.join(c['text'] for c in chars)
                    block={'page':page_no,'block_id':f'p{page_no}_table_{table}_row_{row["row"]}_cell_{col}_edge',
                           'text':text,'bbox':[left,top,right,bottom],'block_type':'table_cell',
                           'table_index':table,'row':row['row'],'column':col,'method':'PDF字符按表头列与数据行几何恢复'}
                    doc['pages'][page_no-1]['blocks'].append(block)
    return doc

def canonical(text):
    return old.compact(text).replace('（', '(').replace('）', ')')

def date_parts(raw):
    raw = old.compact(raw)
    if raw in {'', '-', '—', '--', '不适用'}:
        return None, None, '缺失'
    pattern = r'(\d{4})[年./-](\d{1,2})[月./-](\d{1,2})日?'
    matches = list(re.finditer(pattern, raw))
    if len(matches) > 1 or re.search(r'等[一二三四五六七八九十\d]+笔', raw):
        return None, raw, '多日期'
    if len(matches) == 1 and matches[0].group() == raw:
        try:
            return date(*map(int, matches[0].groups())).isoformat(), raw, '确定日期'
        except ValueError:
            return None, raw, '无效日期'
    return None, raw, '条件日期'

def ev(blocks):
    unique = {b['block_id']: b for b in blocks}
    return {'page': sorted({b['page'] for b in unique.values()}), 'block_ids': list(unique),
            'quotes': [b['text'] for b in unique.values()], 'table_location': '', 'status': '自动提取'} if unique else copy.deepcopy(EMPTY)

def alias_index(doc, names):
    text = canonical(''.join(p.get('text', '') for p in doc['pages']))
    names={n for n in names if len(canonical(n))>=2 and n not in {'合计','股东名称'}}
    groups = {canonical(n): {canonical(n)} for n in names}
    for m in re.finditer(r'([\u4e00-\u9fa5A-Za-z()]{2,90})\((?:以下简称|下称)[“"]?([^”")]+)[”"]?\)', text):
        full,short=m.groups()
        full=re.split(r'控股股东|一致行动人|近日收到|近日接到|股东',full)[-1]
        if short in groups and short not in {'公司','本公司'} and len(full)>=2:
            groups[short].add(full)
    for name in names:
        n = canonical(name)
        for m in re.finditer(re.escape(n) + r'\((?:以下简称|下称)[“"「]?([^”"」)]+)[”"」]?\)', text):
            short = m.group(1)
            if len(short) >= 2 and short not in {'公司', '本公司'}:
                groups[n].add(short)
    for n in list(groups):
        for others in list(groups.values()):
            if groups[n] & others:
                groups[n] |= others
    return groups

def role_from_text(doc, aliases):
    patterns = [
        ('控股股东及实际控制人', r'控股股东[、及与]*(?:共同)?实际控制人(?:之一)?'),
        ('实际控制人', r'(?:共同)?实际控制人(?:之一|、董事长兼总经理)?'),
        ('控股股东', r'控股股东'),
        ('控股股东一致行动人', r'(?:控股股东(?:[^，。；]{0,60})?的|控股股东之|控股股东及其)?一致行动人'),
        ('第一大股东', r'第一大股东'),
        ('持股5%以上股东', r'持股5%以上(?:的)?股东'),
    ]
    # Join adjacent text lines to allow wrapped full company names; table headers
    # cannot be used to turn a compound yes/no question into a precise role.
    for role, prefix in patterns:
        for page in doc['pages']:
            lines = [b for b in page['blocks'] if b['block_type'] == 'text_line']
            for i in range(len(lines)):
                blocks = lines[max(0, i-2):i+1]
                text = canonical(''.join(b['text'] for b in blocks))
                for name in sorted(aliases, key=len, reverse=True):
                    match = re.search(prefix + r'[、：:]?' + re.escape(name), text)
                    if match and not re.search(r'(?:不是|不属于|无|非)$', text[max(0,match.start()-3):match.start()]):
                        return role, ev(blocks)
    return None, copy.deepcopy(EMPTY)

def prepared_rows(doc):
    rows = old.table_rows(doc)
    # Recover omitted leftmost cells from aligned text, not from gold values.
    for row in rows:
        first=min(row['values'])
        if first > 1:
            top=min(c['bbox'][1] for c in row['cells']); bottom=max(c['bbox'][3] for c in row['cells'])
            for page in doc['pages']:
                if page['page'] != row['page']: continue
                for block in page['blocks']:
                    if block['block_type']=='text_line' and top-2 <= block['bbox'][1] <= bottom:
                        match=re.match(r'^\s*([\u4e00-\u9fa5]{2,12})\s+(?:是|否|[\d,])',block['text'])
                        if match:
                            row['values'][1]=match.group(1)
                            row['cells'].append({**block,'column':1})
                            break
    for i, row in enumerate(rows[:-1]):
        if '持股数量' not in row['text']:
            continue
        nxt = rows[i+1]
        # A page-break header continuation has no shareholder and no numeric data.
        if not nxt['values'].get(min(nxt['values'])) and '股份数量' in nxt['text']:
            row['values'] = {c: v + nxt['values'].get(c, '') for c, v in row['values'].items()}
            row['cells'] += nxt['cells']
            row['text'] = '|'.join(row['values'].values())
    return rows

def cumulative_header(row):
    v = row['values']
    if '股东' not in row['text'] or '持股数量' not in row['text']:
        return None
    col = next((c for c,t in v.items() if ('累计' in t and '质押' in t and '数量' in t) or re.search(r'后(?:的)?质押股份数量',t)), None)
    if col is None:
        return None
    return {'name': next((c for c,t in v.items() if '股东' in t), min(v)), 'amount': col,
            'unit': v[col], 'holding': next((c for c,t in v.items() if c > col and '占其' in t), None),
            'capital': next((c for c,t in v.items() if c > col and '占公司' in t), None)}

def cell_evidence(row, column, header=None):
    blocks = [c for c in row['cells'] if c['column'] == column]
    if header:
        blocks += [c for c in header['cells'] if c['column'] == column]
    return ev(blocks)

def context_before(doc, row):
    top = min(c['bbox'][1] for c in row['cells'])
    blocks = [b for p in doc['pages'] for b in p['blocks'] if b['block_type']=='text_line'
              and (b['page'] < row['page'] or (b['page']==row['page'] and b['bbox'][3] <= top+1))]
    return blocks[-14:]

def status_from_context(blocks):
    text = canonical(''.join(b['text'] for b in blocks))
    if '更正后' in text or '更正前' in text:
        return '历史' if text.rfind('更正前') > text.rfind('更正后') else '已发生'
    # Restrict plan/history detection to the latest paragraph/section, not all history.
    section = re.split(r'[一二三四五六七八九十]+[、．]|[（(][一二三四五六七八九十]+[)）]', text)[-1]
    if re.search(r'更正前|原披露如下|历史质押|前次质押情况', section):
        return '历史'
    if re.search(r'拟(?:将|办理|进行|质押)|计划质押|尚未办理', section):
        return '拟发生'
    if re.search(r'本次|办理了|完成|进行了|获悉', section):
        return '已发生'
    return '待复核'

def extract(doc, mode='full'):
    meta=doc['document']; length=sum(len(p.get('text','')) for p in doc['pages'])
    excluded=any(w in meta['title'] for w in ('应收账款','控股子公司股权','存单质押','基金份额'))
    result={'document':{'announcement_id':meta.get('announcement_id'),'announcement_title':meta['title'],
            'announcement_date':meta.get('publish_date'),'security_code':str(meta.get('sec_code','')),
            'listed_company':meta.get('sec_name'),'scope_label':'相关但非目标' if excluded else '待复核' if length<80 else '目标公告'},
            'processing':{'text_layer':length>=80}}
    result['schema_version'] = VERSION
    result['processing'].update({'baseline_version': VERSION, 'mode': mode})
    result['events'] = []
    result['historical_events'] = []
    if result['document']['scope_label'] != '目标公告':
        result['validation'] = validate(result, doc)
        return result
    title = doc['document']['title']
    rows = prepared_rows(doc)
    names = {r['values'].get(min(r['values']), '') for r in rows}
    for r in rows:
        names.update(v for v in r['values'].values() if len(v)>1 and not re.search(r'\d|%', v))
    aliases = alias_index(doc, names)
    cumulative = {}
    active = header = None
    last_table = None
    for row in rows:
        detected = cumulative_header(row)
        table = (row['page'],row['table'])
        if detected:
            active, header = detected, row
        elif active:
            if row['values'].get(active['name'])=='合计' or old.event_schema(row,title) or '股东名称' in row['text']:
                active = None
            elif table != last_table and not (table[0] == last_table[0]+1 and table[1] == 1):
                active = None
            if active:
                name = canonical(row['values'].get(active['name']))
                amount_raw = row['values'].get(active['amount'], '')
                if name and re.fullmatch(r'[\d,.]+', amount_raw):
                    fields = {'cumulative_pledged_shares': old.parse_number(amount_raw,active['unit']),
                              'cumulative_holding_ratio': old.parse_ratio(row['values'].get(active['holding'])),
                              'cumulative_total_capital_ratio': old.parse_ratio(row['values'].get(active['capital']))}
                    cols = [active['amount'],active['holding'],active['capital']]
                    for alias in aliases.get(name,{name}):
                        cumulative[alias] = (fields,{f:cell_evidence(row,c,header) for f,c in zip(fields,cols)})
        last_table = table
    active = header = None
    inherited = {}
    table_key = None
    table_event_start = 0
    for row in rows:
        schema = old.event_schema(row,title)
        if schema:
            # Extend column vocabulary without relying on announcement IDs.
            schema['end'] = next((c for c,t in row['values'].items() if any(s in t for s in ['展期后','延期后'])), schema['end'])
            if schema['end'] is None:
                schema['end'] = next((c for c,t in row['values'].items() if any(s in t for s in ['解除日','质押解除日期'])),None)
            if schema['event_type'] in {'解除质押','司法冻结、拍卖后解除质押'}:
                schema['end']=next((c for c,t in row['values'].items() if '解除' in t and ('日' in t or '日期' in t)),schema['end'])
            active,header,inherited,table_key = schema,row,{},(row['page'],row['table'])
            table_event_start=len(result['events'])
            continue
        if not active:
            continue
        continuation=(row['page']==table_key[0]+1 and row['table']==1 and active['shares'] in row['values'])
        if ((row['page'],row['table']) != table_key and not continuation) or '合计' in row['text'] or cumulative_header(row):
            active = None
            continue
        table_key=(row['page'],row['table'])
        values = row['values']
        raw_shares = values.get(active['shares'],'')
        if not re.fullmatch(r'[\d,.]+',raw_shares):
            continue
        shares = old.parse_number(raw_shares,active['shares_unit'])
        if not shares or shares < 0:
            continue
        raw, evidence = {}, {}
        for key,col in active.items():
            if key in {'event_type','shares_unit'}:
                continue
            value = values.get(col)
            if value:
                raw[key] = value
                evidence[key] = cell_evidence(row,col,header)
                if key=='pledgee' and value in {'有限公司','股份有限公司'} and key in inherited:
                    previous,previous_ev=inherited[key]
                    if not previous.endswith('有限公司'):
                        value=previous+value
                        raw[key]=value
                        proof=copy.deepcopy(previous_ev)
                        for part in ('block_ids','quotes','page'):
                            proof[part]=list(dict.fromkeys(proof[part]+evidence[key][part]))
                        evidence[key]=proof
                        for prior in result['events'][table_event_start:]:
                            if prior.get('pledgee')==previous:
                                prior['pledgee']=value;prior['evidence']['pledgee']=copy.deepcopy(proof)
                if key in {'shareholder','role','pledgee','purpose','end','start','supplementary'}:
                    inherited[key] = (value,evidence[key])
            elif key in inherited:
                if key=='supplementary':
                    prior_ev=inherited[key][1]
                    old_blocks=[b for p in doc['pages'] for b in p['blocks'] if b['block_id'] in prior_ev['block_ids'] and b['block_type']=='table_cell' and old.compact(b['text']) in {'是','否'}]
                    y=min(c['bbox'][1] for c in row['cells'])
                    covers=any(b['page']==row['page'] and b['bbox'][1]<=y+1 and b['bbox'][3]>y+1 for b in old_blocks)
                    # Continued table has an explicitly empty merged cell in this column.
                    continuation_cells=[b for p in doc['pages'] for b in p['blocks'] if b['block_type']=='table_cell' and b['page']==row['page'] and b['table_index']==row['table'] and b['column']==col and not old.compact(b['text']) and b['bbox'][1]<=y+1 and b['bbox'][3]>y+1]
                    cross=any(b['page']==row['page']-1 for b in old_blocks) and row['table']==1 and bool(continuation_cells)
                    if not (covers or cross): continue
                raw[key],evidence[key] = inherited[key]
        name = raw.get('shareholder')
        if not name or name in {'-','—'}:
            continue
        kind = active['event_type']
        if kind not in {'解除质押','司法冻结、拍卖后解除质押','质押展期或延期购回'}:
            kind = '补充质押' if raw.get('supplementary')=='是' else ('再质押' if '再质押' in title else '新增质押')
            if re.search(r'重新进行(?:股票)?质押登记|再质押',raw.get('purpose','')):
                kind = '再质押'
        if kind=='司法冻结、拍卖后解除质押' and not re.search(r'拍卖.*(?:完成过户|解除质押)|(?:完成过户|解除质押).*拍卖',title):
            kind='解除质押'
        role,role_ev = role_from_text(doc,aliases.get(canonical(name),{canonical(name)}))
        if role is None and raw.get('role') == '是' and header['values'].get(active['role']) == '是否为控股股东':
            role,role_ev = '控股股东', evidence['role']
        start,start_raw,start_kind = date_parts(raw.get('start'))
        end,end_raw,end_kind = date_parts(raw.get('end'))
        context = context_before(doc,header)
        status = status_from_context(context)
        if status=='待复核' and start and start <= (meta.get('publish_date') or ''):
            intro=[b for p in doc['pages'] for b in p['blocks'] if b['block_type']=='text_line'
                   and b['page'] <= header['page'] and re.search(r'办理了|获悉|收到|接到|本次',b['text'])]
            if intro:
                status='已发生';context=context+intro
        record = {'record_id': f"{doc['document']['announcement_id']}-P{len(result['events'])+len(result['historical_events'])+1:02d}",
                  'event_type':kind,'event_status':status,'shareholder_name':name,'shareholder_role':role,
                  'pledged_shares':shares,'pledge_start_date':start,'pledge_end_date':end,
                  'pledge_start_date_raw':start_raw,'pledge_end_date_raw':end_raw,
                  'pledge_start_date_kind':start_kind,'pledge_end_date_kind':end_kind,
                  'is_supplementary_pledge': raw.get('supplementary')=='是' if raw.get('supplementary') in {'是','否'} else None,
                  'is_extension':kind=='质押展期或延期购回',
                  'shareholder_holding_ratio':old.parse_ratio(raw.get('holding_ratio')),
                  'total_share_capital_ratio':old.parse_ratio(raw.get('capital_ratio')),
                  'cumulative_pledged_shares':None,'cumulative_holding_ratio':None,'cumulative_total_capital_ratio':None,
                  'pledgee':raw.get('pledgee'),'pledge_purpose':raw.get('purpose'),'financing_amount':None,'evidence':{}}
        mapping = {'shareholder_name':'shareholder','pledged_shares':'shares','pledgee':'pledgee','pledge_purpose':'purpose',
                   'shareholder_holding_ratio':'holding_ratio','total_share_capital_ratio':'capital_ratio','is_supplementary_pledge':'supplementary'}
        for field,value in record.items():
            if field in {'record_id','evidence'}:
                continue
            proof = evidence.get(mapping.get(field,''),ev(header['cells']))
            if field.startswith('pledge_start_date'): proof=evidence.get('start',EMPTY)
            if field.startswith('pledge_end_date'): proof=evidence.get('end',EMPTY)
            if field=='shareholder_role': proof=role_ev
            if field in {'event_type','is_extension'}: proof=ev(header['cells']+context)
            if field=='event_status': proof=ev(context+header['cells'])
            record['evidence'][field] = copy.deepcopy(proof if value is not None else EMPTY)
        match = cumulative.get(canonical(name))
        if match:
            record.update(match[0]);record['evidence'].update(match[1])
        if record['pledge_purpose'] is None:
            for page in doc['pages']:
                lines=[x for x in page['blocks'] if x['block_type']=='text_line']
                for i in range(len(lines)):
                    group=lines[i:i+3];text=canonical(''.join(x['text'] for x in group))
                    if '前述股份质押融资用于' not in text: continue
                    clause=text.split('前述股份质押融资用于',1)[1].split('，')[0].split('。')[0]
                    for alias in aliases.get(canonical(name),{canonical(name)}):
                        purpose=re.search(re.escape(alias)+r'(?:的)?([^，。；,及]{2,30})',clause)
                        if purpose:
                            record['pledge_purpose']=purpose.group(1)
                            record['evidence']['pledge_purpose']=ev(group)
                            break
        if '重新进行' in (record['pledge_purpose'] or '') and '补充质押' in (record['pledge_purpose'] or '') and record['is_supplementary_pledge'] is False:
            record['is_supplementary_pledge']=None
            proof=record['evidence']['is_supplementary_pledge']
            for part in ('page','block_ids','quotes'):
                proof[part]=list(dict.fromkeys(proof[part]+record['evidence']['pledge_purpose'][part]))
            proof['status']='原文冲突'
        if record['event_type']=='再质押' and re.search(r'重新进行(?:股票)?质押登记|再质押',record['pledge_purpose'] or ''):
            record['evidence']['event_type']=copy.deepcopy(record['evidence']['pledge_purpose'])
        result['historical_events' if status=='历史' else 'events'].append(record)
    holders={e['shareholder_name'] for e in result['events']}
    if len(holders)==1 and '持股5%以上股东' in canonical(title):
        title_blocks=[b for p in doc['pages'] for b in p['blocks'] if b['block_type']=='text_line' and '5%' in canonical(b['text'])]
        for e in result['events']+result['historical_events']:
            if e['shareholder_role'] is None and title_blocks:
                e['shareholder_role']='持股5%以上股东';e['evidence']['shareholder_role']=ev(title_blocks)
    result['validation'] = validate(result,doc)
    return result

def validate(result, doc):
    findings=[]
    blocks={b['block_id']:b for p in doc['pages'] for b in p['blocks']}
    for event in result['events']:
        for field,value in event.items():
            if field in {'record_id','evidence'} or value is None: continue
            if field.endswith('_kind') and value=='缺失': continue
            ids=event['evidence'].get(field,{}).get('block_ids',[])
            if not ids or any(i not in blocks for i in ids):
                findings.append({'record_id':event['record_id'],'field':field,'code':'EVIDENCE_REFERENCE','level':'错误'})
        for field in ('shareholder_holding_ratio','total_share_capital_ratio','cumulative_holding_ratio','cumulative_total_capital_ratio'):
            value=event.get(field)
            if value is not None and not 0<=value<=1:
                findings.append({'record_id':event['record_id'],'field':field,'code':'RATIO_RANGE','level':'错误'})
        for field in ('shareholder_role','pledge_start_date','pledge_end_date'):
            if event.get(field) is None and event.get(field+'_kind') not in {'条件日期','多日期'}:
                findings.append({'record_id':event['record_id'],'field':field,'code':'NEEDS_REVIEW','level':'待复核'})
        if event['evidence'].get('is_supplementary_pledge',{}).get('status')=='原文冲突':
            findings.append({'record_id':event['record_id'],'field':'is_supplementary_pledge','code':'SOURCE_CONFLICT','level':'待复核','message':'表格否与用途补充质押冲突，保留空值'})
        for field in ('pledge_start_date','pledge_end_date'):
            value=event.get(field)
            if value and int(value[:4])>2100:
                findings.append({'record_id':event['record_id'],'field':field,'code':'DATE_OUTLIER','level':'待复核','message':'保留原文日期；异常远期日期业务含义未明'})
        if event['event_status']!='已发生':
            findings.append({'record_id':event['record_id'],'field':'event_status','code':'STATUS_REVIEW','level':'待复核'})
        if event['event_type'] not in EVENT_TYPES or event['shareholder_role'] not in ROLES+[None]:
            findings.append({'record_id':event['record_id'],'field':'event_type/shareholder_role','code':'ENUM','level':'错误'})
        if event['event_type'] not in {'解除质押','司法冻结、拍卖后解除质押'} and event['cumulative_pledged_shares'] is not None and event['pledged_shares']>event['cumulative_pledged_shares']:
            findings.append({'record_id':event['record_id'],'field':'cumulative_pledged_shares','code':'CURRENT_GT_CUMULATIVE','level':'错误'})
    errors=sum(x['level']=='错误' for x in findings)
    return {'status':'不通过' if errors else '待复核' if findings or result['document']['scope_label']=='待复核' else '通过',
            'errors':errors,'pending':sum(x['level']=='待复核' for x in findings),'findings':findings}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('input',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    # Refuse overwrite even on reruns. Caller chooses a new dated run directory.
    args.output.mkdir(parents=True,exist_ok=False)
    for path in sorted(args.input.glob('*.json')) if args.input.is_dir() else [args.input]:
        doc=json.loads(path.read_text(encoding='utf-8')) if path.suffix.lower()=='.json' else old.parse_pdf(path)
        result=extract(doc)
        (args.output/f"{result['document']['announcement_id']}.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__': main()
