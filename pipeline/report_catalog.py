"""Read-only release roles; validate every configured local report path."""
import json
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parents[1]

def profile(root=None):
    root = Path(root or DEFAULT_ROOT)
    file = root/'config/release-profile.json'
    # Temporary fixtures without release metadata inherit the active role map.
    if not file.is_file(): file = DEFAULT_ROOT/'config/release-profile.json'
    data = json.loads(file.read_text(encoding='utf-8-sig'))
    if not isinstance(data.get('version'), str) or not 1 <= data.get('port',0) <= 65535:
        raise ValueError('Invalid release identity')
    for rel in (list(data.get('reports',{}).values()) + [g['report'] for g in data.get('groups',[])]
                + [g[1] for g in data.get('legacy_groups',[])]):
        safe_report(root, rel)
    keys=[g['key'] for g in data.get('groups',[])]
    if len(keys) != len(set(keys)): raise ValueError('Duplicate report role')
    return data

def safe_report(root, relative):
    root=Path(root).resolve(); rel=Path(relative)
    path=(root/rel).resolve()
    if rel.is_absolute() or '..' in rel.parts or path.suffix != '.json' or not path.is_relative_to(root/'reports'):
        raise ValueError('Unsafe configured report path')
    return path

def report_path(root, role):
    return safe_report(root, profile(root)['reports'][role])

def groups(root=None):
    return [(g['key'],g['report'].removeprefix('reports/'),g['scope'],g['stage']) for g in profile(root)['groups']]
