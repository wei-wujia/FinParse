"""Source-only contextual rows; preserves original blocks and graph snapshot."""
import copy,re
from .multitype_structure import norm

def investment_history(doc,kind):
    out=copy.deepcopy(doc)
    if kind!='bid':return out
    from business_relations import investment_scope
    focal=investment_scope(doc)
    if focal:
        from business_relations import sentences
        occurrences=[s for s in sentences(doc) if re.search(r'\d{4}年\d{1,2}月\d{1,2}日.{0,100}?被确定为.{0,80}?中标方',s['text'])]
        if len(occurrences)==1:
            rr=occurrences[0]['refs'];anchor=rr[0]['block_id']
            focal={**focal,'anchor':anchor,'award_clause_ids':[b['block_id'] for b in rr],'anchor_policy':'唯一明确既有核心项目中标事实；其他重复叙述仅上下文'}
            participant=re.search(r'\d{4}年\d{1,2}月\d{1,2}日[，,]?([^。；]{2,80}作为牵头方的联合体)被确定为([^。；]{2,80}项目)中标方',occurrences[0]['text'])
            if participant:
                focal.update(award_participant_raw=participant[1],award_project_raw=participant[2])
            out['source_graph_before_v1610']=copy.deepcopy(out.get('multitype_structure',{}))
            out.setdefault('multitype_structure',{})['transactions']=[{'anchor':anchor,'row_ids':[b['block_id'] for b in rr],'header_ids':[],'scope':'historical_focal_award','table':'source-prose','page':rr[0]['page']}]
        out['disclosed_focal_scope_v150']=focal
        return out
    prose=[b for p in doc['pages'] for b in p['blocks'] if b['block_type']!='table_cell']
    first=[b for b in prose if b['page']==1]
    titles=[b for b in first if re.fullmatch(r'关于中标项目出资的关联交易公告',norm(b['text']))]
    if len(titles)!=1:return out
    boundaries=[b for b in prose if re.fullmatch(r'[(（]二[)）]项目出资要求及形式',norm(b['text']))]
    if len(boundaries)!=1:return out
    bound=boundaries[0];year_matches=re.findall(r'公告编号[：:]((?:19|20)\d{2})-',norm(''.join(b['text'] for b in first)))
    if len(year_matches)!=1:return out
    year=int(year_matches[0]);before=[b for b in prose if (b['page'],b['bbox'][1])<(bound['page'],bound['bbox'][1])]
    positions={b['block_id']:b for p in doc['pages'] for b in p['blocks']};old=out.get('multitype_structure',{}).get('transactions',[]);kept=[];history=[]
    for tx in old:
        anchor=positions[tx['anchor']];near=[b for b in before if (b['page'],b['bbox'][1])<(anchor['page'],anchor['bbox'][1])][-9:]
        text=norm(''.join(b['text'] for b in near))
        years=[int(y) for y in re.findall(r'((?:19|20)\d{2})年',text)]
        if (anchor['page'],anchor['bbox'][1])<(bound['page'],bound['bbox'][1]) and years and max(years)<year and '中标' in text:
            history.append({**tx,'temporal_scope':'historical','classification_evidence_ids':[titles[0]['block_id'],bound['block_id']]+[b['block_id'] for b in near],'reason':'限定出资公告，项目表位于出资章节前，前置中标/合同年份早于本公告年'})
        else:kept.append(tx)
    if history:
        out['multitype_structure']['transactions']=kept
        out['contextual_transactions_v1423']=history
        out['source_graph_before_v1423']=doc['multitype_structure']
    return out
