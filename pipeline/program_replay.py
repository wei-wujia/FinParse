"""New traceable runs from original local sources, with no inference or OCR."""
import copy
import re
import time
import uuid
from .common import ROOT, VERSION, read, write, sha, now
from .source_cache import session


def replay(source_run_id, progress=lambda _: None):
    if not isinstance(source_run_id, str) or not re.fullmatch(r'[A-Za-z0-9+_.-]+', source_run_id):
        raise ValueError('原运行ID非法')
    folder = ROOT / 'runs' / source_run_id
    if folder.is_symlink() or folder.resolve().parent != (ROOT / 'runs').resolve():
        raise ValueError('原运行路径非法')
    original = read(folder / 'run.json')
    from .release_guard import eligible
    meta, pdf = eligible(original['announcement_id'], True)
    if original['run_id'] != source_run_id or original['mode'] in ('ocr_llm', 'ocr_fault_fixture'):
        raise ValueError('不允许将模拟结果作为正式回放来源')
    before = {name: sha(folder / name) for name in ('run.json', 'parsed.json', 'result.json')}
    doc = read(folder / 'parsed.json')
    old = read(folder / 'result.json')
    if any(x['document']['announcement_id'] != meta['announcement_id'] for x in (doc, old)):
        raise ValueError('原文、结果和运行公告不一致')
    if len({v.lower() for v in (meta['sha256'], sha(pdf), doc['source_sha256'], old['source_sha256'])}) != 1:
        raise ValueError('回放原文哈希不一致')
    kind = meta.get('doc_type', 'pledge')
    start = time.monotonic()
    with session():
        from .candidate_validation import prepared
        from .rule_interface import validate_candidate
        current = prepared(copy.deepcopy(doc), kind)
        from .reliability import apply
        current = apply(current)
        prior = old.get('stages', {}).get('final') or {}
        payload = copy.deepcopy(prior.get('payload'))
        trace = copy.deepcopy(prior.get('source_trace', old.get('source_trace', [])))
        validation = validate_candidate(payload, current, kind, trace)
        changes = []
        if not validation['valid']:
            from .source_reconstruction import reconstruct
            candidate, candidate_trace, changes = reconstruct(current, kind)
            if candidate is not None:
                payload, trace = candidate, candidate_trace
                validation = validate_candidate(payload, current, kind, trace)
        if not current['reliability']['valid']:
            validation = {**validation, 'valid': False, 'errors': validation.get('errors', []) + ['必需原文解析不完整']}
        # No failed/uncertain original request is retried or changed here.
        rid = now().replace(':', '').replace('.', '') + '-' + uuid.uuid4().hex[:8]
        target = ROOT / 'runs' / rid
        target.mkdir()
        provenance = {'source_run_id': source_run_id, 'source_run_status': original['status'],
                      'source_file_sha256': before, 'source_pdf_sha256': sha(pdf), 'changes': changes,
                      'new_API_calls': 0, 'not_raw_model_score': True}
        info = {'run_id': rid, 'announcement_id': meta['announcement_id'], 'doc_type': kind,
                'mode': 'ocr_rules', 'processing_origin': 'program_replay', 'replay_of': source_run_id,
                'source_run_status': original['status'], 'version': VERSION, 'started_at': now(),
                'status': 'running', 'new_api_calls': 0, 'provenance': provenance}
        if not validation['valid']:
            info.update(status='quality_failed', errors=validation['errors'], error='源程序回放未通过完整门禁；保留待核')
        stages = {'original_final': {**copy.deepcopy(prior), 'origin': '原运行最终阶段；历史原值，非本轮修正结果'},
                  'source_program': {'payload': payload, 'source_trace': trace, 'validation': validation,
                                     'origin': '本轮源程序候选；非原始模型成绩', 'changes': changes},
                  'final': {'payload': payload, 'source_trace': trace, 'validation': validation,
                            'origin': '本轮源程序回放最终候选；非新增模型推理'}}
        for name in ('raw_model', 'reference_repaired', 'model_repaired', 'rules_raw', 'rules'):
            if name in old.get('stages', {}):
                stages[name] = copy.deepcopy(old['stages'][name])
                stages[name]['retained_from_run'] = source_run_id
        result = {'document': {**meta, 'doc_type': kind, 'scope_label': (payload or {}).get('scope_label', '待复核'),
                               'scope_reason': (payload or {}).get('scope_reason', '')},
                  'events': (payload or {}).get('events', []), 'source_sha256': current['source_sha256'],
                  'stages': stages, 'source_trace': trace, 'saved_at': now(), 'revision': 1,
                  'reviewer': '程序按原文回放', 'workflow_status': '程序候选；非人工金标',
                  'processing': {'mode': 'ocr_rules', 'processing_origin': 'program_replay',
                                 'requires_semantic_recheck': True, 'validation': validation,
                                 'not_independent_accuracy': True, 'provenance': provenance,
                                 'reliability': current['reliability']}}
        from .type_specs import fields, LABELS
        result.update(fields=fields(kind), field_labels=LABELS)
        from .run_artifacts import save
        save(target, info, result, current, validation, progress=progress)
        info.update(finished_at=now(), elapsed_seconds=round(time.monotonic()-start, 3))
        write(target / 'provenance.json', provenance)
        write(target / 'run.json', info)
    if any(sha(folder / name) != value for name, value in before.items()):
        raise RuntimeError('原运行发生变化')
    return info
