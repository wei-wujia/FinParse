"""Only already-parsed, active uploads can enter source retrieval."""
from .common import ROOT,read,sha
from . import access_control as access

def documents():
    from .catalog import catalog
    ids=access.upload_ids();metas={d['announcement_id']:d for d in catalog() if d['announcement_id'] in ids};chosen={}
    for path in (ROOT/'runs').glob('*/run.json'):
        row=read(path);aid=row.get('announcement_id');parsed=path.parent/'parsed.json'
        if aid not in metas or access.run_scope(row)!='uploads' or row.get('is_mock') or row.get('mode')=='ocr_llm' or not parsed.is_file():continue
        rank=(row.get('started_at',''),row['run_id'])
        if aid not in chosen or rank>chosen[aid][0]:chosen[aid]=(rank,row,parsed)
    result=[]
    for aid,(_,row,path) in chosen.items():
        meta=metas[aid];parsed=read(path)
        if parsed.get('document',{}).get('announcement_id')!=aid or parsed.get('source_sha256','').lower()!=meta['sha256'].lower():continue
        if not any(pg.get('blocks') for pg in parsed.get('pages',[])):continue
        identity=meta.get('display_identity') or {}
        result.append({**meta,'sec_name':identity.get('company') or meta.get('sec_name'),'sec_code':identity.get('sec_code') or meta.get('sec_code'),'source_parse':path.relative_to(ROOT).as_posix(),'source_parse_sha256':sha(path),'run_id':row['run_id']})
    return sorted(result,key=lambda d:d['announcement_id'])
