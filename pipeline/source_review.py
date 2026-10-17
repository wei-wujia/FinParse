"""Source-derived program corrections, separate from model/reference-only scores."""
import copy,re
from decimal import Decimal
from .multitype_structure import norm
from .multitype import set_field
from .cell_evidence import field_headers,covers,value_of
from .review_batch import check as prior_check,same_value
VERSION='v1417-source-review-1'

def blocks(doc):return {b['block_id']:b for p in doc['pages'] for b in p['blocks']}
def numeric(b):return bool(re.fullmatch(r'\d[\d,]*(?:\.\d+)?[%％]?',norm(b['text'])))

def row_identity(cell,event,local):
    names=[b for b in local if norm(b['text'])==norm(event['subject_name'] or '') and b['bbox'][1]<=(cell['bbox'][1]+cell['bbox'][3])/2<=b['bbox'][3]]
    if len(names)!=1:return []
    heads=[h for h in local if norm(h['text']) in ('姓名','股东名称','股东姓名','持股主体名称','增持主体','减持主体') and covers(h,names[0])]
    return names+heads if len(heads)==1 else []

def datum(event,field,doc):
    bs=blocks(doc);selected=[bs[i] for i in event['evidence'][field]['block_ids'] if i in bs];result=[]
    for cell in selected:
        if cell['block_type']!='table_cell' or not numeric(cell):continue
        local=[b for b in bs.values() if b['block_type']=='table_cell' and b['page']==cell['page'] and b['table_index']==cell['table_index']]
        identity=row_identity(cell,event,local)
        if not identity:continue
        hs=[h for h in local if covers(h,cell) and not numeric(h)]
        if field=='change_ratio':
            heads=[h for h in hs if re.search('增持|减持|变动|转让',norm(h['text'])) and '比例' in norm(h['text']) and not re.search('前|后|持有|累计',norm(h['text']))]
            if len(heads)!=1:continue
            # Literal percentage unit on the datum is sufficient; no borrowing a neighboring column.
            if '%' not in norm(cell['text']).replace('％','%') and not any('%' in h['text'] or '％' in h['text'] for h in heads):continue
        elif field=='amount':
            heads=[h for h in hs if '金额' in norm(h['text']) and '元' in norm(h['text']) and not re.search('计划|拟|前|后',norm(h['text']))]
            if len(heads)!=1:continue
        else:
            heads=field_headers(field,cell,[h for h in local if not numeric(h)])
            if not heads and field in ('holding_before','holding_after'):
                word='前' if field.endswith('before') else '后';opposite='后' if word=='前' else '前'
                group=[h for h in hs if word in h['text'] and re.search('持有股份|权益变动|增持|减持|持股',h['text'])]
                leaf=[h for h in hs if re.fullmatch(r'(?:持股数量|股数)[（(]股[）)]',norm(h['text']))]
                conflict=[h for h in hs if opposite in h['text'] and re.search('持有股份|权益变动|增持|减持|持股',h['text'])]
                if len(group)==1 and len(leaf)==1 and not conflict:heads=group+leaf
            if not heads:continue
        value=value_of(cell,heads,field)
        if value is None:continue
        result.append({'value':value,'refs':list({b['block_id']:b for b in [cell]+heads+identity}.values()),'cell':cell})
    return result[0] if len(result)==1 else None

def agreement_relations(doc):
    """Explicit same-section named parties plus a unique transfer clause. Not value-based dedup."""
    result=[]
    for page in doc['pages']:
        lines=[b for b in page['blocks'] if b['block_type']!='table_cell']
        for j,b in enumerate(lines):
            m=re.fullmatch(r'甲方\s*/\s*转让方\s*[：:]\s*(\S.+)',b['text'].strip())
            if not m:continue
            window=lines[j+1:j+9]
            parties=[(x,re.fullmatch(r'乙方\s*/\s*受让方\s*[：:]\s*(\S.+)',x['text'].strip())) for x in window]
            parties=[(x,mm) for x,mm in parties if mm]
            trades=[(x,re.search(r'甲方[^。；]{0,50}向乙方转让[^。；]{0,55}?(\d[\d,]*)股',norm(x['text']))) for x in window]
            trades=[(x,mm) for x,mm in trades if mm]
            if len(parties)!=1 or len(trades)!=1:continue
            cp,cm=parties[0];tx,tm=trades[0]
            # A new numbered section or party definition ends the relation window.
            if any(re.match(r'^(?:三|四|五|六)[、.]',x['text'].strip()) for x in window[:window.index(tx)]):continue
            idx=lines.index(tx);following=lines[idx+1] if idx+1<len(lines) else None
            refs=[b,cp,tx];pct=None
            if following and 0<=following['bbox'][1]-tx['bbox'][3]<=24:
                pm=re.match(r'[（(]占上市公司总股本(\d+(?:\.\d+)?)[%％]',norm(following['text']))
                if pm:pct=Decimal(pm[1])/100;refs.append(following)
            result.append({'subject':m[1].strip(),'counterparty':cm[1].strip(),'shares':int(tm[1].replace(',','')),'anchor':tx['block_id'],
                'party_ids':[b['block_id'],cp['block_id']],'clause_ids':[x['block_id'] for x in refs[2:]],'ratio':pct,
                'refs':refs,'method':'同页相邻明确甲乙方定义和转让条款；不以股数相同合并表行'})
    return result

def relation_for(event,doc):
    chosen=[];bs=blocks(doc)
    for r in agreement_relations(doc):
        if norm(event['subject_name'] or '')!=norm(r['subject']) or event['shares']!=r['shares'] or event['event_type']!='协议转让':continue
        share_refs=[bs[i] for i in event['evidence']['shares']['block_ids'] if i in bs]
        # Both candidates must cite the actual clause, not just identical numeric values.
        if not any(b['block_id']==r['anchor'] for b in share_refs):continue
        chosen.append(r)
    return chosen[0] if len(chosen)==1 else None

def check(payload,doc,kind):
    out=prior_check(payload,doc,kind)
    if kind=='equity':
        bs=blocks(doc)
        if '未实施事件不得推定变动后持股' in out['errors']:
            es=[e for e in payload['events'] if e['event_status']=='未实施' and (e['holding_after'] is not None or e['holding_ratio_after'] is not None)]
            def explicit(e):
                for f in ('holding_after','holding_ratio_after'):
                    if e[f] is None:continue
                    d=datum(e,f,doc)
                    if not d or d['value']!=Decimal(str(e[f])) or not {b['block_id'] for b in d['refs']}.issubset(e['evidence'][f]['block_ids']):return False
                return True
            if es and all(explicit(e) for e in es):out['errors'].remove('未实施事件不得推定变动后持股')
        for e in payload['events']:
            for f in ('change_ratio','holding_ratio_before','holding_ratio_after','amount','holding_before','holding_after'):
                if e[f] is None:continue
                source=datum(e,f,doc)
                msg=f'{e["record_id"]}/{f}: 缺少本次变动股数所对应的直接比例，前后持股比例不能代替'
                if source and source['value']==Decimal(str(e[f])):
                    if f=='change_ratio' and msg in out['errors']:out['errors'].remove(msg)
                elif source:out['errors'].append(f'{e["record_id"]}/{f}: 直接单元格单位换算不匹配')
                if f.startswith('holding'):
                    named=[bs[i]['text'] for i in e['evidence'][f]['block_ids'] if i in bs]
                    if any('一致行动人' in t and '合计' in t for t in named):out['errors'].append(f'{e["record_id"]}/{f}: 主体个人持股不能引用一致行动人合计')
            r=relation_for(e,doc)
            if r and e['change_ratio'] is not None and r['ratio']==Decimal(str(e['change_ratio'])) and set(r['clause_ids']).issubset(e['evidence']['change_ratio']['block_ids']):
                msg=f'{e["record_id"]}/change_ratio: 缺少本次变动股数所对应的直接比例，前后持股比例不能代替'
                if msg in out['errors']:out['errors'].remove(msg)
            if r and e['counterparty'] is not None and norm(e['counterparty'])!=norm(r['counterparty']):out['errors'].append(f'{e["record_id"]}/counterparty: 与直接受让方定义不一致')
    out['errors']=list(dict.fromkeys(out['errors']));out['valid']=not out['errors'];return out

def source_review(payload,doc,kind,trace):
    fixed,refs,pending=same_value(payload,doc,kind,trace);changes=[];bs=blocks(doc)
    def put(e,f,value,source,reason):
        before={'value':e[f],'evidence':copy.deepcopy(e['evidence'][f]),'null_reason':e['null_reasons'][f]}
        set_field(e,f,value,source)
        if value is None:e['null_reasons'][f]=reason
        e['evidence'][f]['status']='源证据程序处理；与原始模型输出分开保存'
        changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':{'value':value,'evidence':copy.deepcopy(e['evidence'][f]),'null_reason':e['null_reasons'][f]},'method':VERSION,'reason':reason,'business_value_changed':before['value']!=value,'origin':'程序源证据约束，不计为原始模型成绩'})
    if kind=='equity':
        for e in fixed['events']:
            for f in ('change_ratio','holding_ratio_before','holding_ratio_after','amount','holding_before','holding_after'):
                if e[f] is None:continue
                d=datum(e,f,doc)
                if d:
                    raw=Decimal(norm(d['cell']['text']).rstrip('%％').replace(',',''));old=Decimal(str(e[f]))
                    # Only direct raw or already converted numbers; never arbitrary nearby replacement.
                    if old in (raw,d['value']):
                        new=float(d['value']);ids=[b['block_id'] for b in d['refs']]
                        if old!=d['value'] or ids!=e['evidence'][f]['block_ids']:put(e,f,new,d['refs'],'同主体直接数字格、明确列含义和单位；百分比只除100一次，金额按明确单位换算')
            for f in ('shares','amount'):
                selected=[bs[i] for i in e['evidence'][f]['block_ids'] if i in bs]
                if e[f]==0 and any(b['block_type']=='table_cell' and norm(b['text']) in ('-','—','--') for b in selected):
                    put(e,f,None,[],'原交易单元格为破折号，未定义其数值含义；原0值不受原文支持，保留空值待复核')
            if e['event_status'] in ('已发生','已完成') and e['shares']==0:
                selected=[bs[i] for i in e['evidence']['shares']['block_ids'] if i in bs]
                zeros=[b for b in selected if b['block_type']=='table_cell' and norm(b['text'])=='0']
                if len(zeros)==1 and row_identity(zeros[0],e,[b for b in bs.values() if b['block_type']=='table_cell' and b['page']==zeros[0]['page'] and b['table_index']==zeros[0]['table_index']]):put(e,'event_status','未实施',selected,'本次独立交易行明确0股；计划期间已满不能当作已交易')
            if e['event_status']=='已完成' and e['shares'] and '计划原文不能支持实际完成状态' in prior_check({**fixed,'events':[e]},doc,kind)['errors']:
                selected=[bs[i] for i in e['evidence']['shares']['block_ids'] if i in bs]
                data=[b for b in selected if b['block_type']=='table_cell' and numeric(b) and norm(b['text']).replace(',','')==str(e['shares'])]
                if len(data)==1:
                    cell=data[0];local=[b for b in bs.values() if b['block_type']=='table_cell' and b['page']==cell['page'] and b['table_index']==cell['table_index']]
                    heads=field_headers('shares',cell,[b for b in local if not numeric(b)])
                    if heads and all(not re.search('计划|拟|上限',h['text']) for h in heads) and row_identity(cell,e,local):
                        put(e,'event_status','已发生',selected,'直接实际交易行披露正股数；只证明已发生，计划期届满不证明交易计划已完成')
            if e['event_status']=='未实施' and e['shares'] is None:
                put(e,'event_status',None,[],'本行交易股数仅为破折号，整体计划尚未完成不能证明此主体未实施，需人工确认')
            if e['change_ratio'] is not None and not datum(e,'change_ratio',doc) and not relation_for(e,doc):
                selected=[bs[i] for i in e['evidence']['change_ratio']['block_ids'] if i in bs]
                if any(b['block_type']=='table_cell' and any(norm(h['text']) in ('增持后','减持后','本次减持后持有股份') for h in bs.values() if h['block_type']=='table_cell' and covers(h,b)) for b in selected):
                    put(e,'change_ratio',None,[],'原引用为变动后持股比例，并非本次交易比例；不相减或反推，缺少直接依据待复核')
            r=relation_for(e,doc)
            if r and e['change_ratio'] is not None and r['ratio']==Decimal(str(e['change_ratio'])):
                source=[bs[i] for i in r['clause_ids']]
                if e['evidence']['change_ratio']['block_ids']!=r['clause_ids']:put(e,'change_ratio',e['change_ratio'],source,'相邻同协议转让股数与总股本比例条款，业务值不变；排除累计持股横排数字')
    # A same-reference helper may re-label an unchanged datum on replay. Keep
    # its established provenance status when the final value and locations agree.
    originals={e['record_id']:e for e in payload['events']}
    for e in fixed['events']:
        before=originals[e['record_id']]
        for f,ev in e['evidence'].items():
            old=before['evidence'][f]
            if e[f]==before[f] and {k:v for k,v in ev.items() if k!='status'}=={k:v for k,v in old.items() if k!='status'}:
                ev['status']=old['status']
    return fixed,changes,refs,pending

def consolidate(audits,doc,parts):
    """Choose the owner of an explicit shared clause; retain excluded outputs and every table row."""
    out=copy.deepcopy(audits);groups={};excluded=[];bs=blocks(doc)
    for a in out:
        traces={t['record_id']:t for t in a['source_trace']}
        for e in a['reference_repaired_payload']['events']:
            t=traces[e['record_id']];anchor=bs.get(t['transaction_anchor']);r=relation_for(e,doc)
            if not r or not anchor or anchor['block_type']=='table_cell':continue
            key=tuple(r['party_ids']+r['clause_ids']);groups.setdefault(key,[]).append((a,e,t,r))
    for key,items in groups.items():
        if len(items)<2 or len({a['part'] for a,_,_,_ in items})!=len(items):continue
        r=items[0][3];owners=[p['part'] for p in parts if r['anchor'] in p['focus_ids']]
        kept=[i for i in items if i[0]['part'] in owners]
        if len(owners)!=1 or len(kept)!=1:continue
        a,e,t,r=kept[0]
        if not check({'scope_label':'目标公告','scope_reason':'明确协议条款归属','events':[e]},doc,'equity')['valid']:continue
        t['original_transaction_anchor']=t['transaction_anchor'];t['transaction_anchor']=r['anchor'];t['source_relation']=list(key)
        for other,oe,ot,_ in items:
            if other is a:continue
            excluded.append({'part':other['part'],'record_id':oe['record_id'],'kept_part':a['part'],'kept_record_id':e['record_id'],'canonical_anchor':r['anchor'],'evidence_ids':list(key),'excluded_payload':copy.deepcopy(oe),'reason':'双方明确引用同一甲乙方定义和转让条款；主区块归属唯一。未按数值相同合并独立表行'})
            other['reference_repaired_payload']['events'].remove(oe);other['source_trace'].remove(ot)
            other['reference_repaired_validation']=check(other['reference_repaired_payload'],doc,'equity')
    return out,excluded
