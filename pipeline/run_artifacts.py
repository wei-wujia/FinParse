"""One artifact contract for processing and source-only program replay."""
from .common import write
from .type_specs import fields


def save(folder, info, result, doc, validation, *, response=None, progress=lambda _: None):
    from .failure_triage import build
    from .gates import categorized_errors
    from .semantic_sources import relationships
    from .release_export import excel, roundtrip
    kind = result['document']['doc_type']
    payload = result['stages']['final']['payload']
    if info['status'] == 'running':
        info['status'] = 'completed' if validation['valid'] and doc['status'] == 'parsed' else 'quality_failed'
    processing = result['processing']
    processing['failure_triage'] = build(info, validation, doc, payload)
    write(folder / 'failure-triage.json', processing['failure_triage'])
    processing['semantic_relations'] = relationships(payload, doc, kind, result.get('source_trace', []), response,
                                                    validation.get('business', {}).get('coverage'))
    write(folder / 'semantic-relations.json', processing['semantic_relations'])
    errors = categorized_errors(validation)
    processing['error_records'] = errors
    processing['error_categories'] = {c: sum(e.get('category') == c for e in errors)
                                      for c in ('format', 'evidence', 'business', 'transport')}
    ids = {i for stage in result['stages'].values() for e in (stage.get('payload') or {}).get('events', [])
           for ev in e.get('evidence', {}).values() for i in ev.get('block_ids', [])}
    keys = ('block_id', 'page', 'text', 'bbox', 'block_type', 'source', 'confidence', 'engine', 'row', 'column', 'rowspan', 'colspan')
    result['evidence_blocks'] = [{k: b.get(k) for k in keys} for p in doc['pages'] for b in p['blocks'] if b['block_id'] in ids]
    result['page_geometry'] = [{k: p[k] for k in ('page', 'width', 'height')} for p in doc['pages']]
    write(folder / 'parsed.json', doc)
    write(folder / 'stages.json', result['stages'])
    write(folder / 'result.json', result)
    write(folder / 'export.json', {'fields': fields(kind), 'documents': [result]})
    write(folder / 'validation.json', validation)
    progress('导出字段、证据和全部版本阶段')
    excel(folder)
    info.update(export_roundtrip=roundtrip(folder), event_count=len(result['events']),
                cache_hit=doc.get('cache_hit'), parser_key=doc.get('parser_key'))
    return info
