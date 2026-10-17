"""Source-only pledge request preparation with the shared field-chain contract."""
import copy
import json

from .common import CONFIG, FIELDS
from .model_guidance import attach, constrain_wire, source_groups
from .model_refs import build_request
from .source_chunks import plan
from .table_graph import enrich
from .release_pledge_relations import enrich as completed_relations


def atomic(wire):
    out = copy.deepcopy(wire)
    event = out['properties']['events']['items']
    for field in FIELDS:
        value = copy.deepcopy(event['properties'][field])
        value['type'] = [t for t in value['type'] if t != 'null']
        if 'enum' in value:
            value['enum'] = [v for v in value['enum'] if v is not None]
        refs = {'type': 'array', 'items': {'$ref': '#/$defs/block_ref'}, 'uniqueItems': True}
        present = {'type': 'object', 'properties': {'value': value, 'null_reason': {'type': 'null'},
                   'refs': {**refs, 'minItems': 1}}, 'required': ['value', 'null_reason', 'refs'], 'additionalProperties': False}
        absent = {'type': 'object', 'properties': {'value': {'type': 'null'},
                  'null_reason': {'type': 'string', 'minLength': 5}, 'refs': {**refs, 'maxItems': 0}},
                  'required': ['value', 'null_reason', 'refs'], 'additionalProperties': False}
        # Branch order is a generation hint; the accepted business values stay
        # identical. Evidence gates still reject unsupported false values.
        event['properties'][field] = {'anyOf': [absent, present] if field in
                                     ('is_extension', 'is_supplementary_pledge') else [present, absent]}
    for name in ('null_reasons', 'evidence_refs'):
        event['properties'].pop(name)
        event['required'].remove(name)
    return out


def prepare(doc):
    current = completed_relations(enrich(doc))
    current['model_location_registry'] = source_groups(current, 'pledge')
    cfg = copy.deepcopy(CONFIG['llm'])
    def builder(part, kind, focus=None):
        try:
            request = build_request(part, focus)
        except ValueError as exc:
            if '超出保守预算' in str(exc):
                raise ValueError('完整请求超出分块字节预算') from exc
            raise
        aliases = request['reference_map']
        messages = attach(request['messages'], part, 'pledge', aliases, focus)
        messages[0]['content'] += '\n最后输出采用每字段{value,null_reason,refs}对象，不输出独立null_reasons/evidence_refs。非空值的null_reason=null；空值具体说明缺口、refs=[]。'
        wire = constrain_wire(atomic(request['response_format']['json_schema']['schema']),
                              part, 'pledge', aliases, focus)
        transactions = current.get('table_structure', {}).get('transactions', [])
        if transactions:
            reverse = {v: k for k, v in aliases.items()}
            selected = [r['anchor'] for r in transactions if r['anchor'] in reverse
                        and (focus is None or r['anchor'] in focus)]
            wire['properties']['events'].update(minItems=len(selected), maxItems=len(selected))
            if selected:
                wire['properties']['events']['items']['properties']['transaction_anchor'] = {
                    'type': 'string', 'enum': [reverse[i] for i in selected]}
        return messages, wire, aliases
    requests = plan(current, 'pledge', builder, min(54000, cfg['max_input_tokens']), cfg)
    result = []
    for request in requests:
        result.append({**request, 'reference_map': request['aliases'],
                       'prompt_version': 'pledge-complete-source-chain-1'})
    return current, result
