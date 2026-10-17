"""Source-proven equity relations. No announcement IDs or adjudicated answers."""
import copy,re
from decimal import Decimal
from .business_quality import check as prior_check,literal_dates
from .source_review import blocks,numeric
from .cell_evidence import covers,value_of
from .multitype import set_field
from .multitype_structure import norm,section_at,temporal_at
from .source_cache import source_lookup

VERSION='v1420-equity-source-2'
HOLD=('holding_before','holding_after','holding_ratio_before','holding_ratio_after')
NOTES='''本轮源关系规范优先：完整公司名称与简称只通过原文明确“以下简称”关联，并引用定义。续页持股表须引用经坐标及数据类型确认的上一页分组表头和本页主体/数据格。
拟发生的增持计划，个人拟增持金额下限及全体合计金额均不是确定成交金额，amount=null并写具体理由；在附加处理说明保留个人下限原文。没有计划股数不得用已有持股数替代shares。
计划公告“截至目前持股数”可作为该计划实施前持股，但不能作为变动后持股。史实数字按字面单位处理，百分比统一除100一次，微小百分比不得擅自四舍五入。
计划只有“披露之日起六个月内”等相对期限：date_raw保留完整条款，date_kind=条件日期，date_start/end=null；收到通知日与落款日不能推作计划起日，不按月份推算终日。
实施完成公告以明确实际“自…至…收盘期间”或交易表日期为依据，不能引用旧计划窗口。各主体金额只取同一主体的独立条款，不借合计、其他主体金额；句子换行时引用连续所有相关行。
交易表的“占公司总股本比例”若与减持/增持股数、交易时间、价格属于同一实际交易行，可作本次比例；持股前后表同名比例不可替代。
持股表按个人完整“合计持有股份”行，不取无限售/限售子项。个人合计不等同一致行动人合计；姓名合并格须实际覆盖该行。
所有null_reasons或限定修复null_reason必须非空字符串：非空值填“不适用（已有值）”，空值说明原文缺口；空值的evidence_refs、holding_headers、ratio_unit_refs全为空数组。不得用空字符串。'''

def unique(xs):return list({x['block_id']:x for x in xs}.values())
@source_lookup
def tables(doc):
    out={}
    for b in blocks(doc).values():
        if b['block_type']=='table_cell':out.setdefault((b['page'],b['table_index']),[]).append(b)
    return out

@source_lookup
def aliases(doc):
    out=[]
    for p in doc['pages']:
        ls=[b for b in p['blocks'] if b['block_type']!='table_cell'];s='';sp=[]
        for b in ls:
            a=len(s);s+=norm(b['text']);sp.append((a,len(s),b))
        for m in re.finditer(r'([\u4e00-\u9fffA-Za-z0-9（）()]{4,70}(?:有限公司|有限责任公司))[（(](?:以下简称|简称)((?:[“"][^”"]{1,24}[”"])(?:(?:或|、)[“"][^”"]{1,24}[”"])*)[）)]',s):
            full=m[1]
            # Prose leading role/connector text is not part of the legal company name.
            for lead in ('及其一致行动人','公司的控股股东','本公司控股子公司','公司控股股东','公司控股子公司','公司子公司','持股子公司','子公司','上市公司股东','公司股东','股东','转让给','招标人','其中','以下简称','接受'):
                if lead in full:full=full.split(lead)[-1]
            full=full.lstrip(')）')
            refs=[b for a,z,b in sp if a<m.end() and z>m.start()]
            for short in re.findall(r'[“"]([^”"]+)[”"]',m[2]):out.append({'full':full,'short':short,'refs':refs})
    # Glossary rows explicitly bind one legal person to its short name.
    # Collective definitions cannot create a person alias.
    for local in tables(doc).values():
        for marker in local:
            if norm(marker['text'])!='指':continue
            row=sorted((b for b in local if b['row']==marker['row']),key=lambda b:b['column'])
            if len(row)!=3 or row[1]!=marker:continue
            full=norm(row[2]['text'])
            if re.search('[、；]|签署|通过|报告书|协议',full) or not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9()]{4,70}(?:公司|厂|合伙企业)',full):continue
            for short in re.split('[、，]',norm(row[0]['text'])):
                if short and short not in ('公司','上市公司'):out.append({'full':full,'short':short,'refs':row})
    return out

@source_lookup
def form_aliases(doc):
    known={norm(b['text']) for b in blocks(doc).values() if b['block_type']=='table_cell' and 4<len(norm(b['text']))<90 and re.search('公司|基金|合伙',b['text'])};out=[]
    for p in doc['pages']:
        ls=[b for b in p['blocks'] if b['block_type']!='table_cell'];text='';pos=[]
        for b in ls:
            a=len(text);text+=norm(b['text']);pos.append((a,len(text),b))
        for full in known:
            for m in re.finditer(re.escape(full)+r'\((?:以下简称|简称)[“"]([^”"]{2,24})[”"]\)',text):
                out.append({'full':full,'short':m[1],'refs':[b for a,z,b in pos if a<m.end() and z>m.start()]})
    return out

@source_lookup
def identity_names(subject,doc):
    ns={norm(subject or ''):[]}
    for a in aliases(doc)+form_aliases(doc):
        if norm(subject or '') in (norm(a['full']),norm(a['short'])):
            # Literal identical names do not require an alias conversion.
            # Alternative spellings still require the explicit definition.
            ns.setdefault(norm(a['full']),a['refs']);ns.setdefault(norm(a['short']),a['refs'])
    return ns

def continuation_links(doc):
    ts=tables(doc);pages={p['page']:p for p in doc['pages']};out=[]
    for page in sorted(pages):
        prev=[(k,v) for k,v in ts.items() if k[0]==page];nxt=[(k,v) for k,v in ts.items() if k[0]==page+1]
        if not prev or not nxt:continue
        pk,pv=max(prev,key=lambda kv:max(b['bbox'][3] for b in kv[1]));nk,nv=min(nxt,key=lambda kv:min(b['bbox'][1] for b in kv[1]))
        if max(b['bbox'][3] for b in pv)/pages[page]['height']<.82 or min(b['bbox'][1] for b in nv)/pages[page+1]['height']>.20:continue
        heads=[b for b in pv if re.search('本次.*[前后].*(?:持有|持股|股份)',norm(b['text']))]
        if not any('前' in b['text'] for b in heads) or not any('后' in b['text'] for b in heads):continue
        if any(re.search('前|后|股数|比例',norm(b['text'])) and not numeric(b) for b in nv if b['row']==min(c['row'] for c in nv)):continue
        # Only last/first adjacent tables; no section intervenes above continuation.
        if any(b['block_type']!='table_cell' and b['bbox'][3]<min(x['bbox'][1] for x in nv) and re.match(r'^[一二三四五六七八九十]+[、.]',norm(b['text'])) for b in pages[page+1]['blocks']):continue
        old={};new={}
        for cells,dest in ((pv,old),(nv,new)):
            for col in sorted({b['column'] for b in cells}):
                nums=[b for b in cells if b['column']==col and numeric(b)]
                if not nums:continue
                widths={(round(b['bbox'][0],2),round(b['bbox'][2],2)) for b in nums}
                if len(widths)!=1:continue
                dest[col]=(next(iter(widths)),{'ratio' if '%' in b['text'] else 'number' for b in nums})
        if set(old)!=set(new) or len(old)<4:continue
        ok=True
        for col,(ob,types) in old.items():
            nb,nt=new[col];ow=pages[page]['width'];nw=pages[page+1]['width'];a,z=ob[0]/ow,ob[1]/ow;c,d=nb[0]/nw,nb[1]/nw
            if max(abs(a-c),abs(z-d))>.015 or max(0,min(z,d)-max(a,c))/max(z-a,d-c)<.80 or types!=nt:ok=False
        if ok:out.append({'from':pk,'to':nk,'header_ids':[b['block_id'] for b in pv if not numeric(b) and (re.search('前|后|股数|比例',norm(b['text'])) or norm(b['text']) in ('姓名','股东名称'))],
             'method':'相邻末/首表；底82%/顶20%；归一化边界<=0.015、重叠>=80%、列数据类型一致'})
    return out

def row_name(cell,event,doc,local,headers):
    ns=identity_names(event.get('subject_name'),doc);y=(cell['bbox'][1]+cell['bbox'][3])/2
    names=[b for b in local if norm(b['text']) in ns and b['bbox'][1]<=y<=b['bbox'][3]]
    if len(names)!=1:return []
    name=names[0];hs=[h for h in headers if norm(h['text']) in ('姓名','股东名称','股东姓名','持股主体名称','增持主体','减持主体','股份性质','信息披露义务人') and h['row']<name['row'] and h['bbox'][0]-.5<=(name['bbox'][0]+name['bbox'][2])/2<=h['bbox'][2]+.5]
    hs=[h for h in hs if norm(h['text'])!='信息披露义务人' or any(abs(p['row']-h['row'])<=1 and re.fullmatch(r'(?:本次)?权益变动[前后]',norm(p['text'])) for p in headers)]
    if len(hs)!=1:return []
    return unique([name]+hs+ns[norm(name['text'])])

def table_candidates(event,field,doc):
    out=[];bs=blocks(doc);ts=tables(doc);links=continuation_links(doc)
    for key,local in ts.items():
        base=[b for b in local if not numeric(b)];link=next((l for l in links if tuple(l['to'])==key),None)
        prior=[bs[i] for i in link['header_ids']] if link else []
        for cell in local:
            if not numeric(cell) or section_at(doc,cell['page'],cell['bbox'][1])=='更正前' or temporal_at(doc,cell['page'],cell['bbox'][1])=='historical_trade':continue
            identity=row_name(cell,event,doc,local,base+prior)
            if not identity:continue
            # Leaf alignment applies to merged parent columns as well as continuation headers.
            hs=[h for h in base if covers(h,cell)]+[h for h in prior if h['bbox'][0]-.5<=(cell['bbox'][0]+cell['bbox'][2])/2<=h['bbox'][2]+.5]
            heads=[];context=[]
            if field in HOLD:
                word='前' if field.endswith('before') else '后';opp='后' if word=='前' else '前'
                group=lambda h,w: w in norm(h['text']) and bool(re.search('持有股份|增持|减持|持股|权益变动|协议转让',norm(h['text'])))
                parents=[h for h in hs if group(h,word)];conflict=[h for h in hs if group(h,opp)]
                leaf=[h for h in hs if re.fullmatch(r'(?:占(?:公司)?总股本|持股)比例(?:\(%\))?',norm(h['text']))] if 'ratio' in field else [h for h in hs if re.fullmatch(r'(?:持股数量|持股量|股数)\(股\)',norm(h['text']))]
                # Several forms may share one detected table. A transaction
                # ratio header above this holdings group is not its leaf.
                if len(parents)==1:leaf=[h for h in leaf if h['row']>parents[0]['row']]
                if len(parents)==len(leaf)==1 and not conflict:heads=parents+leaf
                elif field.endswith('before') and event.get('event_status')=='拟发生':
                    current=[h for h in base if re.search(r'截至目前持股数|当前持股数',norm(h['text']))]
                    if len(current)==1:
                        if 'ratio' in field:heads=[h for h in hs if re.fullmatch(r'占(?:公司)?总股本比例',norm(h['text']))]
                        else:heads=[h for h in hs if h in current]
                        if len(heads)==1:context=current
                        else:heads=[]
                # A named merged person spanning component holdings requires the explicit personal total.
                components=[b for b in local if b['row']==cell['row'] and '合计持有股份' in norm(b['text'])]
                named=identity[0]
                total_rows=[b for b in local if '合计持有股份' in norm(b['text']) and named['bbox'][1]<=(b['bbox'][1]+b['bbox'][3])/2<=named['bbox'][3]]
                if total_rows and not components:continue
                context+=components
            elif field in ('shares','price','change_ratio'):
                trade=[h for h in base if re.search(r'(?:减持|增持|变动|转让)(?:股数|数量)',norm(h['text'])) and not re.search('计划|拟|前|后|上限',norm(h['text']))]
                timing=[h for h in base if re.search(r'(?:减持|增持|变动|转让)(?:时间|日期|期间)',norm(h['text']))]
                if len(trade)!=1 or not timing:continue
                if field=='shares':heads=[h for h in hs if h in trade]
                elif field=='price':heads=[h for h in hs if '价' in norm(h['text']) and '元' in norm(h['text'])]
                else:heads=[h for h in hs if '比例' in norm(h['text']) and not re.search('前|后|累计|持有',norm(h['text']))];context=trade+timing
            if not heads:continue
            value=value_of(cell,heads,field)
            if value is None and 'ratio' in field and re.fullmatch(r'0(?:\.0+)?',norm(cell['text'])) and any('比例' in norm(h['text']) for h in heads):value=Decimal(0)
            if value is None:continue
            refs=unique([cell]+heads+identity+context)
            out.append({'value':value,'cell':cell,'refs':refs,'relation':'cross_page' if link else 'same_page','link':link})
    return out

def prose_candidates(event,field,doc):
    if field not in ('shares','change_ratio','amount'):return []
    names=identity_names(event.get('subject_name'),doc);out=[]
    for p in doc['pages']:
        ls=[b for b in p['blocks'] if b['block_type']!='table_cell'];text='';positions=[]
        for b in ls:
            a=len(text);text+=norm(b['text']);positions.append((a,len(text),b))
        for name,definition in names.items():
            if not name:continue
            for m in re.finditer(re.escape(name)+r'(?:本次)?(?:增持|减持|转让)(?:公司)?(?:股份|股)?',text):
                end=min([v for v in (text.find('；',m.end()),text.find('。',m.end()),m.end()+160) if v!=-1]);clause=text[m.start():end]
                if re.search('计划|拟|不低于|不超过|合计|下限|上限',clause):continue
                matches=[]
                if field=='shares':matches=re.findall(r'(\d[\d,]*(?:\.\d+)?)(万|亿)?股',clause)
                elif field=='change_ratio':matches=[(n,'') for n in re.findall(r'占(?:公司)?总股本(?:比例)?(?:的)?(\d+(?:\.\d+)?)[%％]',clause)]
                else:matches=re.findall(r'(?:增持|减持|转让)?金额(?:为)?(?:人民币)?(\d[\d,]*(?:\.\d+)?)(万|亿)?元',clause)
                if len(matches)!=1:continue
                n,unit=matches[0];value=Decimal(n.replace(',',''))*(10000 if unit=='万' else 100000000 if unit=='亿' else 1)
                if field=='change_ratio':value/=100
                refs=unique([b for a,z,b in positions if a<end and z>m.start()]+definition)
                # Current historical sections cannot supply an event.
                if any(temporal_at(doc,b['page'],b['bbox'][1])=='historical_trade' for b in refs):continue
                out.append({'value':value,'refs':refs,'clause':clause,'relation':'explicit_named_clause'})
    return out

def base_candidates(event,field,doc):
    from .semantic_sources import field_candidates
    from .source_completion import explicit_candidates,form_candidates
    from .source_business import trade_candidates
    from .agreement_sources import candidates as agreement_candidates
    rows=table_candidates(event,field,doc)+prose_candidates(event,field,doc)+explicit_candidates(event,field,doc)+form_candidates(event,field,doc)+trade_candidates(event,field,doc)+agreement_candidates(event,field,doc)+field_candidates(event,field,doc)
    # Two proof builders can describe the identical physical source cell.
    # Deduplicate proofs only; independent rows and events remain separate.
    return list({(Decimal(str(c['value'])),tuple(sorted(b['block_id'] for b in c['refs']))):c for c in rows}.values())

def identity_candidates(event,field,doc):
    """Same-value identity proof from a named physical row, never a nearby person."""
    out=[];names=identity_names(event.get('subject_name'),doc)
    for local in tables(doc).values():
        for name in local:
            if norm(name['text']) not in names or section_at(doc,name['page'],name['bbox'][1])=='更正前':continue
            nh=[h for h in local if covers(h,name) and norm(h['text']) in ('姓名','股东名称','股东姓名','增持主体','减持主体')]
            if len(nh)!=1:continue
            if field=='subject_name':refs=[name]+nh+names[norm(name['text'])]
            else:
                y=(name['bbox'][1]+name['bbox'][3])/2
                roles=[b for b in local if b['bbox'][1]<=y<=b['bbox'][3] and norm(b['text'])==norm(event.get(field) or '')]
                if len(roles)!=1:continue
                rh=[h for h in local if covers(h,roles[0]) and norm(h['text']) in ('职务','身份','股东身份')]
                if len(rh)!=1:continue
                refs=[roles[0]]+rh+[name]+nh+names[norm(name['text'])]
            out.append({'refs':unique(refs),'name_cell':name,'relation':'named_physical_identity_row'})
    return out

def base_literal_identity(event,field,doc):
    text=norm(''.join(event['evidence'][field]['quotes']))
    if field=='subject_name':return bool(event.get(field)) and norm(event[field]) in text
    if field=='subject_role' and event.get(field) in ('转让方','受让方'):
        from source_relations import party_role
        refs=[blocks(doc)[i] for i in event['evidence'][field]['block_ids'] if i in blocks(doc)]
        if party_role(event,refs,doc):return True
    # A role clause must include its owner. A naked role in a list does not prove who holds it.
    role=norm(event.get(field) or '')
    from .source_business import cited_role_proof
    if field=='subject_role' and cited_role_proof(event,doc):return True
    from .source_completion import role_proven
    if role_proven(event,doc,text):return True
    if '/' in role:
        atoms=role.split('/');names=identity_names(event.get('subject_name'),doc)
        return all(any(re.search(re.escape(a.replace('出让方','转让方'))+r'(?:的名称)?[:：]?'+re.escape(n),text) for n in names if n) for a in atoms)
    direct=bool(role) and any(re.search(re.escape(role)+r'(?:先生|女士)?'+re.escape(n),text) or re.search(re.escape(n)+r'(?:先生|女士)?'+re.escape(role),text) for n in identity_names(event.get('subject_name'),doc) if n)
    if direct:return True
    # An explicit same-role enumeration, ending at a predicate; never carry a role past another role label.
    if role=='高级管理人员':
        for m in re.finditer(re.escape(role)+r'((?:[\u4e00-\u9fff]{2,4}、)*[\u4e00-\u9fff]{2,4})(?=保证|先生|女士|[，。；]|$)',text):
            listed=m[1].split('、')
            if not any(re.search('董事|总裁|总经理|管理|股东',n) for n in listed) and norm(event.get('subject_name') or '') in listed:return True
    return False

def own_identity_continuation(event,field,doc):
    bs=blocks(doc);refs=[bs[i] for i in event['evidence'][field]['block_ids'] if i in bs]
    for ref in list(refs):
        if ref['block_type']=='table_cell':continue
        p=next(p for p in doc['pages'] if p['page']==ref['page']);ls=[b for b in p['blocks'] if b['block_type']!='table_cell'];ix=ls.index(ref)
        if ix+1>=len(ls):continue
        nxt=ls[ix+1]
        if 0<=nxt['bbox'][1]-ref['bbox'][3]<=24 and not re.match(r'^(?:[一二三四五六七八九十]+[、.]|\d+[、])',norm(nxt['text'])):refs.append(nxt)
    if field=='subject_role' and '/' in (event.get(field) or ''):
        for atom in norm(event[field]).split('/'):
            hits=[b for b in bs.values() if b['block_type']!='table_cell' and section_at(doc,b['page'],b['bbox'][1])!='更正前' and any(re.search(re.escape(atom.replace('出让方','转让方'))+r'(?:的名称)?[:：]?'+re.escape(n),norm(b['text'])) for n in identity_names(event.get('subject_name'),doc) if n)]
            if len(hits)==1:refs+=hits
    probe=copy.deepcopy(event);probe['evidence'][field]['quotes']=[b['text'] for b in unique(refs)]
    return unique(refs) if literal_identity(probe,field,doc) else []

def method_tokens(value):return [s for s in ('集中竞价','大宗交易','协议转让','司法划转') if s in norm(value or '')]

def currency_proven(event):
    text=norm(''.join(event['evidence']['currency']['quotes']))
    return '人民币' in text or 'CNY' in text or bool(re.search(r'[(（]元/股[)）]',text)) or bool(re.search(r'(?:价格|均价|单价)[^；，,。]{0,10}元(?:/股)?',text))

def own_method_refs(event,doc):
    bs=blocks(doc);refs=[bs[i] for i in event['evidence']['change_method']['block_ids'] if i in bs]
    needed=method_tokens(event.get('change_method'))
    if all(s in norm(''.join(b['text'] for b in refs)) for s in needed):return refs
    # A single adjacent continuation line; no new paragraph or unrelated table can supply a method.
    for ref in list(refs):
        if ref['block_type']=='table_cell':continue
        p=next(p for p in doc['pages'] if p['page']==ref['page']);ls=[b for b in p['blocks'] if b['block_type']!='table_cell'];ix=ls.index(ref)
        if ix+1>=len(ls):continue
        nxt=ls[ix+1]
        if 0<=nxt['bbox'][1]-ref['bbox'][3]<=24 and not re.match(r'^(?:[一二三四五六七八九十]+[、.]|\d+[、])',norm(nxt['text'])):refs.append(nxt)
    return unique(refs)

def same_value(payload,doc,kind):
    fixed=copy.deepcopy(payload);changes=[];pending=[]
    if kind!='equity':return fixed,changes,pending
    for e in fixed['events']:
        for f in ('subject_name','subject_role'):
            if e.get(f) is None:continue
            cs=identity_candidates(e,f,doc);old=set(e['evidence'][f]['block_ids'])
            if cs:
                # Prefer the row already proven by this event's holding data. Equal ties remain unresolved.
                related=set(i for h in HOLD for i in e['evidence'][h]['block_ids'])
                def score(c):
                    name=c['name_cell'];bs=blocks(doc)
                    row_overlap=sum(1 for i in related if i in bs and bs[i]['page']==name['page'] and bs[i].get('table_index')==name.get('table_index') and bs[i]['block_type']=='table_cell' and name['bbox'][1]<=(bs[i]['bbox'][1]+bs[i]['bbox'][3])/2<=name['bbox'][3])
                    return (row_overlap,len(related&{b['block_id'] for b in c['refs']}),len(old&{b['block_id'] for b in c['refs']}))
                scores=[score(c) for c in cs]
                best=max(scores);cs=[c for c,s in zip(cs,scores) if s==best]
            if not cs and not literal_identity(e,f,doc):
                own=own_identity_continuation(e,f,doc)
                if own:cs=[{'refs':own,'relation':'own_identity_clause_continuation'}]
            if len(cs)==1 and not {b['block_id'] for b in cs[0]['refs']}.issubset(old):
                before=copy.deepcopy(e['evidence'][f]);set_field(e,f,e[f],cs[0]['refs'])
                e['evidence'][f]['status']='v1420同值身份引用修复；姓名、职务与表头同一物理行'
                changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':copy.deepcopy(e['evidence'][f]),'value':e[f],'business_value_unchanged':True,'method':VERSION,'relation':cs[0]['relation']})
            elif not literal_identity(e,f,doc) and not any({b['block_id'] for b in c['refs']}.issubset(old) for c in cs):pending.append({'record_id':e['record_id'],'field':f,'reason':'本行身份候选不唯一或引用未包含该主体，不借用邻近姓名/职务'})
        mrefs=own_method_refs(e,doc);needed=method_tokens(e.get('change_method'))
        if needed and all(s in norm(''.join(b['text'] for b in mrefs)) for s in needed) and [b['block_id'] for b in mrefs]!=e['evidence']['change_method']['block_ids']:
            before=copy.deepcopy(e['evidence']['change_method']);set_field(e,'change_method',e['change_method'],mrefs)
            changes.append({'record_id':e['record_id'],'field':'change_method','before':before,'after':copy.deepcopy(e['evidence']['change_method']),'value':e['change_method'],'business_value_unchanged':True,'method':VERSION,'relation':'same_paragraph_adjacent_method_continuation'})
        if e.get('currency')=='CNY' and not currency_proven(e) and e.get('price') is not None:
            cs=[c for c in table_candidates(e,'price',doc) if c['value']==Decimal(str(e['price'])) and any(re.search(r'[(（]元/股[)）]',norm(b['text'])) for b in c['refs'])]
            if len(cs)==1:
                before=copy.deepcopy(e['evidence']['currency']);set_field(e,'currency',e['currency'],cs[0]['refs'])
                e['evidence']['currency']['status']='同值币种引用补全；按既有境内A股元/股单位口径，不是数值格本身证明币种'
                changes.append({'record_id':e['record_id'],'field':'currency','before':before,'after':copy.deepcopy(e['evidence']['currency']),'value':e['currency'],'business_value_unchanged':True,'method':VERSION,'relation':'own_trade_price_unit'})
        for f in e['evidence']:
            if e.get(f) is not None or not e['evidence'][f]['block_ids']:continue
            before=copy.deepcopy(e['evidence'][f]);reason=e['null_reasons'][f]
            set_field(e,f,None,[]);e['null_reasons'][f]=reason;e['evidence'][f]['status']='v1420空值附带引用规范化；业务值不变，旧协议强制头标保留在原响应'
            changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':copy.deepcopy(e['evidence'][f]),'value':None,'business_value_unchanged':True,'method':VERSION,'relation':'null_metadata_only'})
        for f in ('date_start','date_end'):
            if e[f] is None or e[f] not in literal_dates(''.join(e['evidence']['date_raw']['quotes'])):continue
            old_ids=e['evidence'][f]['block_ids'];raw_ids=e['evidence']['date_raw']['block_ids'];bs=blocks(doc)
            choices=[bs[i] for i in raw_ids if i in bs and e[f] in literal_dates(bs[i]['text'])]
            if len(choices)==1 and e[f] not in literal_dates(''.join(e['evidence'][f]['quotes'])):
                before=copy.deepcopy(e['evidence'][f]);set_field(e,f,e[f],choices)
                e['evidence'][f]['status']='v1420同值日期引文修复；只取模型已引用完整日期条款'
                changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':copy.deepcopy(e['evidence'][f]),'value':e[f],'business_value_unchanged':True,'method':VERSION,'relation':'literal_date_in_own_date_raw'})
        for f in HOLD+('shares','price','change_ratio','amount'):
            if e[f] is None:continue
            cs=[c for c in candidates(e,f,doc) if c['value']==Decimal(str(e[f]))]
            old=set(e['evidence'][f]['block_ids'])
            physical=[c for c in cs if c.get('cell',{}).get('block_id') in old]
            if physical:
                # Prefer the already-cited unique physical number cell over
                # repeated prose. Independent identical cells remain distinct.
                cells={c['cell']['block_id'] for c in physical}
                if len(cells)==1:cs=list({tuple(b['block_id'] for b in c['refs']):c for c in physical}.values())
            # Resolve repeated identical prose by overlap with the original quoted clause, not announcement ID.
            if len(cs)>1:
                scores=[len(old&{b['block_id'] for b in c['refs']}) for c in cs];best=max(scores)
                cs=[c for c,s in zip(cs,scores) if s==best] if best else cs
            if len(cs)!=1:pending.append({'record_id':e['record_id'],'field':f,'candidate_count':len(cs),'reason':'源主体、语义列/独立条款及同值候选不唯一，不改值'});continue
            refs=cs[0]['refs']
            if [b['block_id'] for b in refs]==e['evidence'][f]['block_ids']:continue
            before=copy.deepcopy(e['evidence'][f]);set_field(e,f,e[f],refs)
            e['evidence'][f]['status']='v1420原文唯一同值引用关联；业务值不变'
            changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':copy.deepcopy(e['evidence'][f]),'value':e[f],
               'business_value_unchanged':True,'method':VERSION,'relation':cs[0]['relation'],'link':cs[0].get('link')})
    return fixed,changes,pending

def relative_refs(event,doc):
    bs=blocks(doc);refs=[bs[i] for i in event['evidence']['date_raw']['block_ids'] if i in bs]
    original=list(refs)
    for ref in original:
        if ref['block_type']=='table_cell':continue
        p=next(p for p in doc['pages'] if p['page']==ref['page']);ls=[b for b in p['blocks'] if b['block_type']!='table_cell']
        ix=ls.index(ref)
        for a,b in zip(ls[ix:ix+2],ls[ix+1:ix+3]):
            if not 0<=b['bbox'][1]-a['bbox'][3]<=24 or re.match(r'^(?:[一二三四五六七八九十]+[、.]|\d+[、])',norm(b['text'])):break
            refs.append(b)
    return unique(refs)

def relative_window(event,doc):
    refs=relative_refs(event,doc)
    text=norm(''.join(b['text'] for b in refs))
    return event.get('event_status')=='拟发生' and bool(re.search(r'自.{0,20}披露之日起.{0,15}(?:个月|交易日)',text))

def plan_bounds(event,doc):
    found=[]
    for local in tables(doc).values():
        for cell in local:
            if not numeric(cell):continue
            hs=[h for h in local if covers(h,cell) and re.search('拟|计划',norm(h['text'])) and re.search('金额.*(?:下限|上限)',norm(h['text']))]
            ident=row_name(cell,event,doc,local,local)
            if len(hs)==1 and ident:
                value=value_of(cell,hs,'amount')
                if value is not None:found.append({'value':value,'kind':'lower_bound' if '下限' in hs[0]['text'] else 'upper_bound','refs':unique([cell]+hs+ident)})
    return found

def source_process(payload,doc,kind):
    """Business-changing source corrections are separately labelled, never raw model scores."""
    fixed,refs,pending=same_value(payload,doc,kind);changes=[];semantics=[]
    if kind!='equity':return fixed,changes,refs,pending,semantics
    def put(e,f,value,source,reason):
        old={'value':e[f],'evidence':copy.deepcopy(e['evidence'][f]),'null_reason':e['null_reasons'][f]}
        set_field(e,f,value,source)
        if value is None:e['null_reasons'][f]=reason
        e['evidence'][f]['status']='v1420源证据程序约束；不是原始模型结果'
        if old['value']==value and old['evidence']['block_ids']==e['evidence'][f]['block_ids'] and old['null_reason']==e['null_reasons'][f]:return
        changes.append({'record_id':e['record_id'],'field':f,'before':old,'after':{'value':value,'evidence':copy.deepcopy(e['evidence'][f]),'null_reason':e['null_reasons'][f]},'business_value_changed':old['value']!=value,'reason':reason,'method':VERSION})
    for e in fixed['events']:
        if e['counterparty'] is None and re.search(r'已有值|^未知$|^不适用$',e['null_reasons'].get('counterparty') or ''):
            methods=norm(''.join(e['evidence']['change_method']['quotes']))
            if re.search('集中竞价|大宗交易',methods):
                put(e,'counterparty',None,[],'原文披露证券市场竞价/大宗等交易方式，未披露该事件具体交易对方；不推测交易对方')
        if e['event_status']=='拟发生':
            bounds=plan_bounds(e,doc)
            if bounds:
                semantics.append({'record_id':e['record_id'],'planned_money_bounds':[{'value':float(b['value']),'kind':b['kind'],'evidence_ids':[x['block_id'] for x in b['refs']],'quotes':[x['text'] for x in b['refs']]} for b in bounds],'notice':'个人计划上下限，不是确定成交金额；不分摊合计'})
                put(e,'amount',None,[],'原文仅披露该主体拟增持金额下限/上限，未披露确定成交金额；计划界限另存原文处理说明')
            if relative_window(e,doc):
                source=relative_refs(e,doc)
                put(e,'date_raw',''.join(b['text'] for b in source),source,'同页相邻行恢复完整相对期限原文；没有公历两端')
                for f in ('date_start','date_end'):put(e,f,None,[],'原文为自计划披露之日起的相对期限，没有明示本计划两端公历日期；通知日及按月份推算不能替代')
                put(e,'date_kind','条件日期',[blocks(doc)[i] for i in e['evidence']['date_raw']['block_ids']],'相对披露日起算的条件期限')
        for f in ('holding_ratio_before','holding_ratio_after','change_ratio'):
            if e[f] is None:continue
            cs=table_candidates(e,f,doc);old=Decimal(str(e[f]));chosen=set(e['evidence'][f]['block_ids'])
            cs=[c for c in cs if c['cell']['block_id'] in chosen and (old==Decimal(norm(c['cell']['text']).rstrip('%').replace(',','')) or old==0 and 0<c['value']<=Decimal('0.00000001')) and c['value']!=old]
            if len(cs)==1:put(e,f,float(cs[0]['value']),cs[0]['refs'],'同主体已引用直接百分比数据格；纠正漏除100或微小百分比被错误取整为0，不选邻近数字、不推算')
    by_id={e['record_id']:e for e in fixed['events']}
    for item in pending:
        e=by_id[item['record_id']];f=item['field'];ids=set(e['evidence'][f]['block_ids'])
        proven=e[f] is not None and any(c['value']==Decimal(str(e[f])) and {b['block_id'] for b in c['refs']}.issubset(ids) for c in candidates(e,f,doc)) if f in HOLD+('shares','price','change_ratio','amount') else literal_identity(e,f,doc) or any({b['block_id'] for b in c['refs']}.issubset(ids) for c in identity_candidates(e,f,doc))
        item.update(status='resolved_by_source_constraints' if proven else 'unresolved',final_value=e[f],final_evidence_ids=e['evidence'][f]['block_ids'],
            resolution_reason='后续源约束已获得同主体直接单元格及语义表头证明；保留初始失败记录' if proven else '没有获得唯一合法证据，继续保留待核')
    return fixed,changes,refs,pending,semantics

def check(payload,doc,kind):
    out=copy.deepcopy(prior_check(payload,doc,kind));exceptions=[]
    if kind!='equity':return out
    # Only obsolete exact errors are reconsidered, and only when every implicated event has full source proof.
    exact={}
    for e in payload['events']:
        for f in e['evidence']:
            if e.get(f) is None and e['evidence'][f]['block_ids']:out['errors'].append(f'{e["record_id"]}/{f}: 空值不能附带伪造已确定字段的证据')
            if e.get(f) is None and re.search(r'已有值|^未知$|^不适用$',e['null_reasons'].get(f) or ''):out['errors'].append(f'{e["record_id"]}/{f}: 空值原因不能使用已有值或笼统占位')
        for f in ('subject_name','subject_role'):
            if e.get(f) is None:continue
            ids=set(e['evidence'][f]['block_ids']);cs=identity_candidates(e,f,doc)
            if not literal_identity(e,f,doc) and not any({b['block_id'] for b in c['refs']}.issubset(ids) for c in cs):out['errors'].append(f'{e["record_id"]}/{f}: 引用缺少该主体本行姓名及职务的绑定证据')
        if any(s not in norm(''.join(e['evidence']['change_method']['quotes'])) for s in method_tokens(e.get('change_method'))):out['errors'].append(f'{e["record_id"]}/change_method: 引文缺少字段声称的交易方式，不借用其他段落')
        if e.get('currency')=='CNY' and e.get('price') is not None and not currency_proven(e):out['errors'].append(f'{e["record_id"]}/currency: 数值格不能证明币种，须有本次交易币种或价格单位引文')
        for f in HOLD+('shares','price','change_ratio','amount'):
            if e[f] is None:continue
            ids=set(e['evidence'][f]['block_ids']);cs=[c for c in candidates(e,f,doc) if c['value']==Decimal(str(e[f])) and {b['block_id'] for b in c['refs']}.issubset(ids)]
            proof=cs[0] if len(cs)==1 else None
            removable=[f'{e["record_id"]}/{f}: 数字行股东与事件主体不一致',f'{e["record_id"]}/{f}: 数字行主体不是事件的独立主体，累计或其他主体不能替代',f'{e["record_id"]}/{f}: 缺少唯一主体数据格、前后表头与单位证据']
            if f in HOLD:removable += [f'{f}: 缺少对应前后列标题',f'{f}: 前后表头与数据列不对应']
            if f=='change_ratio':removable += [f'{e["record_id"]}/{f}: 缺少本次变动股数所对应的直接比例，前后持股比例不能代替']
            for msg in removable:exact.setdefault(msg,[]).append(proof)
            if candidates(e,f,doc) and not proof:
                out['errors'].append(f'{e["record_id"]}/{f}: v1420缺少独立主体、对应语义数据格与完整源关系证据，或数值单位不符')
        if relative_window(e,doc):
            for f in ('date_start','date_end'):
                if e[f] is not None:out['errors'].append(f'{e["record_id"]}/{f}: 相对披露期限不能以通知/落款日推算公历起止')
        if e['event_status']=='拟发生' and e['amount'] is not None and plan_bounds(e,doc):out['errors'].append(f'{e["record_id"]}/amount: 个人计划金额界限不能作确定成交金额')
        flag=f'{e["record_id"]}/currency: 无价款的币种须人工核对是否只是表头单位'
        if flag in out.get('review_flags',[]) and e['event_status']=='拟发生' and e['currency']=='CNY' and plan_bounds(e,doc) and '人民币' in ''.join(e['evidence']['currency']['quotes']):
            out['review_flags'].remove(flag);exceptions.append({'field':'currency','record_id':e['record_id'],'reason':'原文明确拟增持人民币，计划金额币种已证实；不表示实际成交价款'})
    for msg,proofs in exact.items():
        if msg in out['errors'] and proofs and all(proofs):
            out['errors'].remove(msg);exceptions.append({'old_message':msg,'source_relations':[{'relation':p['relation'],'ids':[b['block_id'] for b in p['refs']]} for p in proofs],'reason':'新增严格源关系证明，保留原校验报告；未放宽单位和主体要求'})
    out['errors']=list(dict.fromkeys(out['errors']));out.update(valid=not out['errors'],source_proof_exceptions_v1420=exceptions,business_quality_accepted=False)
    return out

def completeness(payload,doc):
    """Separate development review: directly disclosed values must not be hidden as missing."""
    errors=[]
    for e in payload['events']:
        for f in HOLD+('shares','change_ratio','amount','price'):
            if e[f] is not None or (e['event_status']=='拟发生' and f in ('shares','amount','price','change_ratio')):continue
            cs=candidates(e,f,doc)
            if cs and len({c['value'] for c in cs})==1:errors.append(f'{e["record_id"]}/{f}: 明确独立源数据已披露但模型输出空值，不能记为原文缺失')
        raw=''.join(e['evidence']['date_raw']['quotes'])
        # Explicit implementation period only; original plan windows and sign/off dates are excluded.
        if e['event_status'] in ('已完成','已发生') and '收盘期间' in norm(raw):
            ds=sorted(literal_dates(raw))
            if len(ds)==2:
                for f,v in zip(('date_start','date_end'),ds):
                    if e[f]!=v:errors.append(f'{e["record_id"]}/{f}: 原文明示本次实际实施区间两端，字段遗漏或混入计划日期')
    return errors

def source_hints(doc):
    """Input only source structures, never model values or adjudicated labels."""
    return {'version':VERSION,'explicit_aliases':[{'full':a['full'],'short':a['short'],'source_ids':[b['block_id'] for b in a['refs']]} for a in aliases(doc)],'confirmed_holding_continuations':continuation_links(doc)}

def normalize_plan_anchors(payload,trace,doc):
    """Map a flattened table line to its exact plan-bound cell, only with geometric proof."""
    out=copy.deepcopy(trace);proofs=[];by_id={e['record_id']:e for e in payload['events']};bs=blocks(doc)
    for t in out:
        e=by_id[t['record_id']];a=bs.get(t['transaction_anchor'])
        if not a or a['block_type']=='table_cell' or e['event_status']!='拟发生':continue
        choices=[]
        for bound in plan_bounds(e,doc):
            c=bound['refs'][0];y=(a['bbox'][1]+a['bbox'][3])/2
            if a['page']!=c['page'] or not c['bbox'][1]<=y<=c['bbox'][3]:continue
            if norm(e['subject_name']) not in norm(a['text']) or norm(c['text']) not in norm(a['text']):continue
            choices.append(c)
        if len(choices)!=1:continue
        t['original_transaction_anchor']=t['transaction_anchor'];t['transaction_anchor']=choices[0]['block_id']
        t['source_anchor_relation']='同页相同物理行：主体姓名与下限数字均在原扁平行，裁剪坐标覆盖'
        proofs.append(copy.deepcopy(t))
    return out,proofs


def candidates(event,field,doc):
    from business_relations import candidates as combined
    return combined(event,field,doc)


def literal_identity(event,field,doc):
    from source_relations import literal
    return literal(event,field,doc)
