"""Only source structures are added to model input; review records are never read."""
import json
from .model_sources import build as previous
from .source_quality import NOTES,actual_individuals,explicit_unimplemented,tables,norm

VERSION='v1422-source-input-1'
def build(doc,kind,focus_ids=None):
    msgs,wire,aliases=previous(doc,kind,focus_ids);reverse={v:k for k,v in aliases.items()}
    msgs[0]['content']+='\n'+NOTES
    data=json.loads(msgs[1]['content']);relations=[]
    if kind=='equity':
        es,trace=actual_individuals(doc)
        for e,t in zip(es,trace):
            if t['transaction_anchor'] not in reverse or focus_ids is not None and t['transaction_anchor'] not in focus_ids:continue
            relations.append({'anchor':reverse[t['transaction_anchor']],'kind':'individual_actual_table_row','field_source_ids':{f:[reverse[i] for i in ev['block_ids'] if i in reverse] for f,ev in e['evidence'].items() if ev['block_ids']}})
        for local in tables(doc).values():
            hs=[h for h in local if norm(h['text']) in ('姓名','股东名称')]
            if len(hs)!=1:continue
            for name in local:
                if name['column']!=hs[0]['column'] or name['row']<=hs[0]['row'] or not name['text'].strip() or '合计' in name['text']:continue
                if name['block_id'] not in reverse or focus_ids is not None and name['block_id'] not in focus_ids:continue
                if explicit_unimplemented({'subject_name':name['text']},doc):relations.append({'anchor':reverse[name['block_id']],'kind':'unimplemented_plan_identity_only','name_source':reverse[name['block_id']],'not_trade_quantity':True})
        msgs[0]['content']+='\n未实施计划的独立主体可用source_relations_v1422中已证实的姓名格作身份锚点，标记未实施；该格不是交易股数，不借已有持股/拟减持上限。重复主体锚点仍拒绝。'
    data['source_relations_v1422']=relations
    msgs[1]['content']=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    return msgs,wire,aliases
