"""Read-only supplemental investigation; never changes gates or field values."""
import copy
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse


def records(root):
    root = Path(root)
    from .report_catalog import report_path
    file = report_path(root, 'business_evidence')
    if not file.is_file():
        return {}
    report = json.loads(file.read_text(encoding='utf-8-sig'))
    manifests = []
    for name in ('manifest.json','multitype_manifest.json','uploads_manifest.json'):
        path = root/'data'/name
        if path.is_file():
            manifests += json.loads(path.read_text(encoding='utf-8-sig'))
    metadata = {m['announcement_id']: m for m in manifests}
    result = {}
    for item in report.get('documents', []):
        aid = item['announcement_id']
        meta = metadata.get(aid)
        if not meta or meta.get('split') != 'train' or meta.get('sha256') != item.get('original_sha256'):
            continue
        if item.get('decision') != 'retain_pending' or item.get('accepted_as_field_evidence') is not False:
            continue
        valid = True
        for source in item.get('sources', []):
            url = urlparse(source.get('url',''))
            if url.scheme != 'https' or not url.hostname:
                valid = False
            relative = source.get('path','')
            path = (root/relative).resolve()
            if not relative or not path.is_relative_to((root/'evidence-followup').resolve()) or not path.is_file():
                valid = False
                continue
            if hashlib.sha256(path.read_bytes()).hexdigest() != source.get('sha256'):
                valid = False
        if valid:
            result[aid] = copy.deepcopy(item)
    return result
