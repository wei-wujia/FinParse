import argparse,json
from pipeline.service import run
if __name__=='__main__':
    p=argparse.ArgumentParser(description='公告智析三类统一处理；真实API须显式选择')
    p.add_argument('--id',required=True);p.add_argument('--mode',choices=['rules','ocr_rules','ocr_llm','ocr_llm_live'],default='ocr_rules')
    a=p.parse_args();r=run(a.id,a.mode,progress=print);print(json.dumps(r,ensure_ascii=False));raise SystemExit(0 if r['status']=='completed' else 1)
