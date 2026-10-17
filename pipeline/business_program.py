"""Auditable source correction, distinct from raw and reference-only results."""
import copy,re
from decimal import Decimal
from .source_business import blocks,norm,role_proofs,numeric_candidates,null,put,unique,sentences
from .type_specs import fields

VERSION='source-program-1.6.10-1'
def apply(payload,doc,kind,trace=()):
    if payload is None:return None,[],[]
    p=copy.deepcopy(payload);changes=[];pending=[];bs=blocks(doc)
    def update(e,f,v,refs,why):
        before={'value':e.get(f),'null_reason':e['null_reasons'].get(f),'evidence':copy.deepcopy(e['evidence'].get(f))}
        if v is None:null(e,f,why)
        else:put(e,f,v,refs)
        after={'value':e.get(f),'null_reason':e['null_reasons'].get(f),'evidence':copy.deepcopy(e['evidence'].get(f))}
        if before!=after:changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':after,'reason':why,'method':VERSION,'business_value_changed':before['value']!=v,'not_raw_model_score':True})
    if kind=='pledge':
        from .evidence_links import resolve_row,support
        from .source_rules import timing
        for e in p['events']:
            row=resolve_row(e,doc)
            if not row:pending.append({'record_id':e['record_id'],'reason':'独立交易行无法唯一定位，不改变字段'});continue
            for f in ('shareholder_role','event_type'):
                cs=row['candidates'][f]
                values={c.get('expected_value') for c in cs if c.get('expected_value')}
                if len(values)==1:
                    v=next(iter(values));c=next(c for c in cs if c.get('expected_value')==v)
                    update(e,f,v,[bs[i] for i in c['block_ids']],'本股东明确身份从句或本次再质押标题；不从比例推定')
                elif f=='shareholder_role' and e.get(f) is not None and not any(support(f,e[f],c,bs) for c in cs):
                    update(e,f,None,[],'本交易未找到将细分身份明确绑定至该股东的原文；复合是/否和持股比例不能推定细分身份')
            for flag,word in [('is_extension','(?:展期|延期)'),('is_supplementary_pledge','补充质押')]:
                if e.get(flag) is not False:continue
                refs=[bs[i] for i in e['evidence'][flag]['block_ids'] if i in bs];t=norm(''.join(b['text'] for b in refs))
                no=any(b['block_type']=='table_cell' and norm(b['text'])=='否' for b in refs) and re.search(word,t)
                if not no and not re.search(r'(?:不涉及|未|不|无)'+word,t):update(e,flag,None,[],'本次未披露针对该交易的明确否值；不能因事件类型或未提及推定false')
            for f in ('pledge_start_date','pledge_end_date'):
                raw=e.get(f+'_raw') or ''.join(e['evidence'][f]['quotes'])
                if not re.search('9999|之日|之日起|待办理|以.*为准',raw):continue
                refs=[bs[i] for i in e['evidence'][f+'_raw']['block_ids'] if i in bs] or [bs[i] for i in e['evidence'][f]['block_ids'] if i in bs]
                rawrefs=unique(refs);probe=copy.deepcopy(e);timing(probe,raw,rawrefs,True,f.endswith('end_date'))
                update(e,f,None,[],'原文为9999年占位或条件到期条款，含义/实际终止日未确定；原文另存，不当作确定日历日期')
                if rawrefs:update(e,f+'_raw',raw,rawrefs,'保留占位或条件原文');update(e,f+'_kind','无效日期' if '9999' in raw else '条件日期',rawrefs,'按原文分类，不能猜占位含义')
    elif kind=='equity':
        for e in p['events']:
            # A completed named transfer has participant roles, independently
            # of that participant's corporate identity before/after transfer.
            from source_relations import party_role,reference_repair
            proofs=[]
            if e.get('event_type')=='协议转让':
                from .source_binding import contract_parties
                from .equity_sources import identity_names
                names=identity_names(e.get('subject_name'),doc)
                declared=[x for x in (contract_parties(doc) or []) if x['name'] in names]
                if len(declared)==1:proofs.append((declared[0]['role'],declared[0]['refs']))
            for c in sentences(doc):
                for role in ('转让方','受让方'):
                    probe={**e,'subject_role':role}
                    if party_role(probe,c['refs'],doc):proofs.append((role,c['refs']))
            if e.get('event_type')=='协议转让' and len({r for r,_ in proofs})==1:
                role=proofs[0][0];refs=min((rr for r,rr in proofs if r==role),key=lambda rr:(rr[0]['page'],rr[0]['bbox'][1],len(rr)))
                update(e,'subject_role',role,refs,'本次协议明示的转让/受让语法角色，与变动前后控股身份分开')
            repaired,_=reference_repair({'events':[e]},doc,kind)
            for f in ('subject_role','change_method'):
                r=repaired['events'][0]
                if r.get(f) is not None:update(e,f,r[f],[bs[i] for i in r['evidence'][f]['block_ids']],'同值明确当事人及协议方式引用关联')
            for f in ('holding_before','holding_after','holding_ratio_before','holding_ratio_after','shares','price','amount','change_ratio'):
                if e.get(f) is None:continue
                old=set(e['evidence'][f]['block_ids']);cs=numeric_candidates(e,f,doc)
                chosen=[c for c in cs if c.get('cell',{}).get('block_id') in old]
                chosen += [c for c in cs if c.get('relation')=='explicit_named_actual_prose' and {b['block_id'] for b in c['refs']}<=old]
                anchor=next((t['transaction_anchor'] for t in trace if t['record_id']==e['record_id']),None)
                linked=[c for c in cs if c.get('relation') in ('explicit_named_actual_prose','explicit_named_agreement') and c.get('source_anchor')==anchor]
                # Unique source clause and the event's own registered anchor;
                # complete same-value references, retaining the original stage.
                chosen += [c for c in linked if c['value']==Decimal(str(e[f]))]
                # Correct a cited cell's unit/precision only. Do not select a
                # nearby number just because it would pass a checker.
                if len({str(c['value']) for c in chosen})==1 and chosen:
                    c=min(chosen,key=lambda x:len(x['refs']));update(e,f,float(c['value']),c['refs'],'同主体已引用直接数值格与语义单位；修正量级/微小百分比，不选邻格')
                elif f in ('shares','change_ratio'):
                    from business_relations import completed_transfer_candidates
                    direct=[c for c in completed_transfer_candidates(e,f,doc) if c['value']==Decimal(str(e[f]))]
                    if direct and len({str(c['value']) for c in direct})==1:
                        c=min(direct,key=lambda x:len(x['refs']));update(e,f,e[f],c['refs'],'相同值明确转让条款与本次完成过户依据；不从持股相减')
            rs=role_proofs(e.get('subject_name'),doc)
            if rs and e.get('subject_role') not in ('转让方','受让方'):update(e,'subject_role',rs[0]['value'],rs[0]['refs'],'明确实名身份及统一优先级')
            from business_relations import completed_transfer_candidates
            for f in ('shares','change_ratio'):
                if e.get(f) is not None:continue
                cs=completed_transfer_candidates(e,f,doc)
                anchor=next((t['transaction_anchor'] for t in trace if t['record_id']==e['record_id']),None)
                if anchor and e.get('event_status') in ('已发生','已完成'):
                    cs += [c for c in numeric_candidates(e,f,doc) if c.get('relation')=='explicit_named_actual_prose' and c.get('source_anchor')==anchor]
                if cs and len({str(c['value']) for c in cs})==1:
                    c=min(cs,key=lambda x:len(x['refs']));update(e,f,float(c['value']),c['refs'],'唯一实名转让约定及同次完成过户；补齐明确披露值，不从累计持股推算')
                    if f=='shares' and e.get('shares_raw') is None:update(e,'shares_raw',c['raw'],c['refs'],'保留直接转让股数原文')
                    if f=='change_ratio' and e.get('ratio_denominator') is None:update(e,'ratio_denominator',c['denominator'],c['refs'],'同一转让条款明确公司股份总数分母')
    return p,changes,pending
