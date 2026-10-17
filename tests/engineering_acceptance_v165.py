"""Offline three-type runs. Real HTTP is explicitly disabled for acceptance."""
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,read,write,now
from pipeline.release_runner import run
from pipeline.parser_regions import close_engine
from pipeline.release_export import roundtrip

def main():
    rows=[]
    ids=[p.name for p in sorted((ROOT/'reviews/v163/inputs').iterdir())]
    with patch('pipeline.model_pool_v1425.CapabilityRouter.call',side_effect=AssertionError('本轮不允许真实模型HTTP')):
        for i,aid in enumerate(ids,1):
            print(f'{i}/{len(ids)} {aid}',flush=True)
            r=run(aid,'ocr_rules',progress=lambda s:print('  '+s,flush=True))
            row={**r,'roundtrip':roundtrip(ROOT/'runs'/r['run_id']) if (ROOT/'runs'/r['run_id']/'result.xlsx').exists() else None}
            rows.append(row);write(ROOT/'reports/engineering-v165.json',{'version':'1.6.5','generated_at':now(),'runs':rows,'new_real_API_requests':sum(x['new_api_calls'] for x in rows),'notice':'工程运行及源门禁检查，非独立准确率'})
            print('STATUS',r['status'],r.get('event_count'),r.get('error'),flush=True)
    close_engine()
    print('DONE',len(rows),flush=True)

if __name__=='__main__':main()
