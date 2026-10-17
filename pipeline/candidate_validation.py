"""Complete source validation shared by model stages and offline development checks."""
import copy
from .source_cache import source_lookup
from .type_specs import fields


@source_lookup
def prepared(doc, kind):
    from .source_text import without_empty_text
    doc = without_empty_text(doc)
    if kind == 'pledge':
        from .table_graph import enrich
        from .release_pledge_relations import enrich as relations
        return relations(enrich(doc))
    from .model_protocol import prepare_document
    return prepare_document(doc, kind)


def validate(payload, doc, kind, source_trace=()):
    if not isinstance(payload, dict):
        return {'valid': False, 'errors': ['未形成候选对象']}
    view = {k: copy.deepcopy(payload[k]) for k in ('scope_label', 'scope_reason', 'events') if k in payload}
    if isinstance(view.get('events'), list):
        allowed = ('record_id', *fields(kind), 'null_reasons', 'evidence')
        view['events'] = [{k: e[k] for k in allowed if k in e} for e in view['events']]
    if kind == 'pledge':
        from .release_pledge import check
        return check(view, prepared(doc, kind))
    from .model_protocol import check
    from .gates import combine
    # Retain explicit physical anchors in rule candidates; never infer an anchor
    # by matching numbers, synthesizing an identity, or reading an AI answer.
    trace = list(source_trace) or [
        {'record_id': e['record_id'], 'transaction_anchor': e['source_anchor']}
        for e in payload.get('events', []) if e.get('source_anchor')]
    current = prepared(doc, kind)
    return combine(check(view, current, kind, trace), view, current, kind, trace=trace)
