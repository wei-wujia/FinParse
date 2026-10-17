"""Budgeted lossless source partitions; context is evidence, never a new row."""
import copy,json
from collections import OrderedDict
from .provider import BailianClient
VERSION='v1412-source-chunks-2'
def part_document(doc,focus,context):
    out=copy.deepcopy(doc);keep=set(focus)|set(context)
    for p in out['pages']:
        p['blocks']=[b for b in p['blocks'] if b['block_id'] in keep]
        p['text']='\n'.join(b['text'] for b in p['blocks'] if b.get('block_type')!='table_cell')
    out['chunk_focus_ids']=list(focus);out['chunk_context_ids']=sorted(set(context)-set(focus));return out
def plan(doc,kind,build,max_bytes,config):
    """Builder accepts (doc, kind, focus_ids), and returns messages/schema/aliases."""
    blocks=[b for p in doc['pages'] for b in p['blocks'] if b['text'].strip()];flat={b['block_id']:b for b in blocks}
    if len(flat)!=len(blocks):raise ValueError('原文区块ID重复，禁止分块')
    client=BailianClient(config=config)
    known_anchors={r['anchor'] for r in doc.get('table_structure' if kind=='pledge' else 'multitype_structure',{}).get('transactions',[])}
    known_anchors.update(v['anchor'] for v in doc.get('source_business_registry_v1610',{}).get('views',[]))
    max_events=config.get('chunk_max_events',8 if kind=='bid' else 6)
    stats={'request_builds':0,'context_groups':0,'source_blocks':len(blocks)}
    def request(d,focus=None):
        selected=list(focus) if focus is not None else list(flat)
        if len(known_anchors & set(selected))>max_events:raise ValueError('预计事件输出超出分块字节预算：按独立行拆分')
        stats['request_builds']+=1
        msgs,wire,aliases=build(d,kind,focus);fmt={'type':'json_schema','json_schema':{'name':kind,'strict':True,'schema':wire}}
        size=len(json.dumps(client.build_body(msgs,fmt),ensure_ascii=False).encode())
        if size>max_bytes:raise ValueError('完整请求超出分块字节预算')
        return {'document':d,'messages':msgs,'wire':wire,'aliases':aliases,'response_format':fmt,'request_bytes':size,'focus_ids':selected,'context_ids':d.get('chunk_context_ids',[])}
    try:
        whole=request(doc);whole.update(part=1,parts=1,planner_stats=dict(stats));return [whole]
    except ValueError as e:
        if '分块字节预算' not in str(e):raise
    groups=OrderedDict()
    for b in blocks:
        key=('table',b['page'],b['table_index'],b['row']) if b['block_type']=='table_cell' else ('prose',b['block_id'])
        groups.setdefault(key,[]).append(b['block_id'])
    graph=doc.get('multitype_structure',{})
    if kind=='pledge':
        graph=doc.get('table_structure',{})
        ts={t['id']:{'effective_headers':[i for h in t['headers'].values() for i in h['ids']]} for t in graph.get('tables',[])}
    else:ts={t['id']:t for t in graph.get('tables',[])}
    global_context={b['block_id'] for b in blocks if b['page']==1 and b['block_type']!='table_cell'}
    # Only the introductory source context travels globally; never the entire long prose.
    global_context=set(sorted(global_context,key=lambda x:flat[x]['bbox'][1])[:14])
    def context(ids):
        ids=set(ids)
        keep=set(global_context);tables={f'p{flat[i]["page"]}:t{flat[i]["table_index"]}' for i in ids if flat[i]['block_type']=='table_cell'}
        focal=doc.get('disclosed_focal_scope_v150',{})
        if focal.get('anchor') in ids:keep.update(i for i in focal.get('source_ids',[]) if i in flat)
        for t in tables:keep.update(x for x in ts.get(t,{}).get('effective_headers',[]) if x in flat)
        for row in doc.get('model_location_registry', []):
            if row['anchor'] in ids:
                keep.update(i for refs in row['fields'].values() for i in refs if i in flat)
                keep.update(i for i in row.get('non_total_price_sources',[]) if i in flat)
        if kind in ('equity','bid'):
            for view in doc.get('source_business_registry_v1610',{}).get('views',[]):
                if view['anchor'] in ids:
                    keep.update(i for i in view.get('name_refs',[]) if i in flat)
            # All field chains are derived once from the full document. A later
            # page may need a role clause, group header or unit on an earlier page.
            # Carry explicitly named before/after rows for this transaction's subject.
            # An empty name, multiple matching rows or an unconfirmed alias is never filled.
            from .multitype_structure import meaning,norm
            for tx in graph.get('transactions',[]):
                if tx['anchor'] not in ids:continue
                tx_headers=[flat[i] for i in tx['header_ids'] if i in flat and meaning(flat[i]['text'])=='subject']
                if len(tx_headers)!=1:continue
                names=[flat[i] for i in tx['row_ids'] if i in flat and flat[i]['column']==tx_headers[0]['column'] and flat[i]['text'].strip()]
                if len(names)!=1:continue
                name=norm(names[0]['text'])
                for ht in graph.get('tables',[]):
                    if ht['role']!='holdings':continue
                    hs=[flat[i] for i in ht['effective_headers'] if i in flat and meaning(flat[i]['text'])=='subject']
                    if len(hs)!=1:continue
                    cells=[b for b in blocks if b['block_type']=='table_cell' and b['page']==ht['page'] and b['table_index']==ht['index']]
                    match=[b for b in cells if b['column']==hs[0]['column'] and norm(b['text'])==name]
                    if len(match)==1:
                        keep.update(b['block_id'] for b in cells if b['row']==match[0]['row']);keep.update(i for i in ht['effective_headers'] if i in flat)
        if not ts:
            keep.update(b['block_id'] for b in blocks if b['block_type']=='table_cell' and b.get('row')==1 and f'p{b["page"]}:t{b["table_index"]}' in tables)
        if kind=='pledge':
            for tx in graph.get('transactions',[]):
                if tx['anchor'] in ids:keep.update(i for cs in tx['candidates'].values() for c in cs for i in c['block_ids'] if i in flat)
        for i in ids:
            b=flat[i];near=[x for x in blocks if x['page']==b['page'] and x['block_type']!='table_cell']
            above=[x for x in near if x['bbox'][3]<=b['bbox'][1]];below=[x for x in near if x['bbox'][1]>=b['bbox'][3]]
            keep.update(x['block_id'] for x in above[-2:]+below[:2])
            import re
            headings=[x for x in blocks if x['block_type']!='table_cell' and re.match(r'^\s*(?:[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十]+[)）])',x['text']) and (x['page']<b['page'] or x['page']==b['page'] and x['bbox'][1]<=b['bbox'][1])]
            if headings:keep.add(max(headings,key=lambda x:(x['page'],x['bbox'][1]))['block_id'])
        return keep
    # Context is a union of source-derived per-row relations. Calculate each
    # atomic group's contribution once instead of rescanning every prefix.
    atomic=list(groups.values());group_context={}
    def make(start,end):
        ids=[i for group in atomic[start:end] for i in group]
        if len(known_anchors & set(ids))>max_events:raise ValueError('预计事件输出超出分块字节预算：按独立行拆分')
        keep=set()
        for index in range(start,end):
            if index not in group_context:
                group_context[index]=context(atomic[index]);stats['context_groups']+=1
            keep.update(group_context[index])
        # Preserve source order in messages and Schema enums, regardless of
        # Python hash seed or caller set insertion order.
        return request(part_document(doc,ids,keep),ids)
    requests=[];start=0;total=len(atomic)
    while start<total:
        try:best=make(start,start+1)
        except ValueError as exc:
            if '分块字节预算' not in str(exc):raise
            raise ValueError('单个原文行和必要上下文超过预算；保留原文，不能拆开交易行或静默截断') from exc
        good=start+1;bad=None;step=2
        while good<total:
            end=min(total,start+step)
            try:trial=make(start,end)
            except ValueError as exc:
                if '分块字节预算' not in str(exc):raise
                bad=end;break
            best=trial;good=end;step*=2
        if bad is not None:
            while bad-good>1:
                end=(good+bad)//2
                try:trial=make(start,end)
                except ValueError as exc:
                    if '分块字节预算' not in str(exc):raise
                    bad=end
                else:best=trial;good=end
        requests.append(best);start=good
    focus=[i for r in requests for i in r['focus_ids']]
    if set(focus)!=set(flat) or len(focus)!=len(flat):raise ValueError('分块主区块覆盖缺失或重复')
    for n,r in enumerate(requests,1):r.update(part=n,parts=len(requests),planner_stats=dict(stats))
    return requests
def public_plan(requests):
    return {'version':VERSION,'parts':len(requests),'planner_stats':requests[0].get('planner_stats',{}) if requests else {},'coverage':'全部非空原区块恰好一次作为主区块；上下文可重复','items':[{k:r[k] for k in ('part','parts','request_bytes','focus_ids','context_ids')} for r in requests]}
def merge(parts):
    """Pair by source anchor only. Similar values cannot collapse independent rows."""
    events=[];anchors=set();trace=[];scopes=[]
    for i,(payload,records) in enumerate(parts,1):
        scopes.append(payload['scope_label']);record_by_id={r['record_id']:r for r in records}
        for e in payload['events']:
            if e['record_id'] not in record_by_id:raise ValueError('阶段事件缺少同版源锚点：'+e['record_id']+'；保留原响应，不借修复后事件锚点')
            r=record_by_id[e['record_id']];a=r['transaction_anchor']
            if a in anchors:raise ValueError('跨块重复交易锚点，保留响应进入复核，不静默合并')
            anchors.add(a);x=copy.deepcopy(e);x['record_id']=f'part{i}-{e["record_id"]}';events.append(x);trace.append({**r,'record_id':x['record_id'],'part':i,'source_record_id':e['record_id']})
    scope='目标公告' if events else scopes[0] if scopes and len(set(scopes))==1 else '待复核'
    if events and '相关但非目标公告' in scopes:raise ValueError('跨块范围矛盾：目标事件与非目标判断并存，须复核')
    return {'scope_label':scope,'scope_reason':'分块源锚点合并；范围及跨块字段关联仍需业务复核','events':events},trace
