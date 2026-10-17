"""Disposable repair UI fixture using actual failure sources, no inference."""
import json
import shutil
import time
from pathlib import Path
from unittest.mock import patch
from pipeline import result_repairs as repairs,access_control as ac
from pipeline.common import ROOT,read,write
from tests.access_sandbox import Sandbox

output=ROOT.parent/'delivery_checks/repair-browser-session.json'
stop=ROOT.parent/'delivery_checks/repair-browser-stop'
if stop.exists():stop.unlink()
with Sandbox() as s,patch.object(repairs,'ROOT',s.root),patch('pipeline.parser_regions.model_signature',return_value='isolated-weights'),patch('pipeline.model_pool.CapabilityRouter.call',side_effect=AssertionError('No inference')):
    metas=read(s.root/'data/uploads_manifest.json')
    owner=s.a.get('/api/auth/me').json()['user']['id']
    for rid,aid in [('2026-10-17T083147603195+0000-6a026b40','upload-a99019d8cab7753624fc'),('2026-10-17T083235973070+0000-556d55f9','upload-e4d6f4c6170ff8265ddd')]:
        meta=next(d for d in read(ROOT/'data/uploads_manifest.json') if d['announcement_id']==aid)
        metas.append(meta);shutil.copy2(ROOT/'data/pdfs'/meta['filename'],s.root/'data/pdfs'/meta['filename'])
        shutil.copytree(ROOT/'runs'/rid,s.root/'runs'/rid)
        with ac.connect() as db:db.execute('INSERT INTO documents VALUES (?,?,?,?)',(aid,owner,0,time.time()))
    write(s.root/'data/uploads_manifest.json',metas)
    write(output,{'url':s.url,'password':s.password,'root':str(s.root)})
    print('Repair browser fixture ready',s.url,flush=True)
    try:
        while not stop.exists():time.sleep(.3)
    finally:output.unlink(missing_ok=True);stop.unlink(missing_ok=True)
