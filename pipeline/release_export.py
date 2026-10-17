"""Portable product export; standard OOXML, with no Codex/Node dependency."""
import json,os,uuid
from pathlib import Path

def excel(folder):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill,Alignment
    from .common import read
    data=read(Path(folder)/'export.json');wb=Workbook();ws=wb.active;ws.title='字段与证据'
    ws.append(['公告ID','类型','版本阶段','事件ID','字段','值','空值原因','证据页','区块ID','逐字引文','来源与追溯'])
    for d in data['documents']:
        aid=d['document']['announcement_id'];kind=d['document'].get('doc_type','pledge')
        stages=d.get('stages') or {'final':{'payload':{'events':d.get('events',[])}}}
        for stage,item in stages.items():
            payload=item.get('payload') if isinstance(item,dict) else None
            if not payload:continue
            for e in payload['events']:
                for f in d.get('fields',data['fields']):
                    ev=e.get('evidence',{}).get(f,{})
                    value=e.get(f)
                    ws.append([aid,kind,stage,e.get('record_id'),f,value,e.get('null_reasons',{}).get(f),','.join(map(str,ev.get('page',[]))),json.dumps(ev.get('block_ids',[]),ensure_ascii=False),json.dumps(ev.get('quotes',[]),ensure_ascii=False),ev.get('status')])
                    cell=ws.cell(ws.max_row,6)
                    if isinstance(value,str):cell.data_type='s'
                    elif isinstance(value,(int,float)) and not isinstance(value,bool):cell.number_format='0.###############'
    for row in ws:
        for c in row:
            if c.data_type=='f':c.data_type='s'
            c.alignment=Alignment(vertical='top',wrap_text=True)
    for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='193953')
    ws.freeze_panes='F2';ws.auto_filter.ref=ws.dimensions
    for col,width in zip('ABCDEFGHIJK',[24,13,22,30,32,32,56,12,50,75,48]):ws.column_dimensions[col].width=width
    triage=wb.create_sheet('处理说明');triage.append(['公告ID','问题类别','字段或事件','原因','下一步','证据页'])
    for d in data['documents']:
        t=d.get('processing',{}).get('failure_triage',{})
        for x in t.get('issues',[]):triage.append([d['document']['announcement_id'],x['label'],x['path'],x['reason'],x['next_action'],','.join(map(str,x['pages']))])
        for x in t.get('null_dispositions',[]):triage.append([d['document']['announcement_id'],'原文尚不能确定（非执行失败）',x['record_id']+'/'+x['field'],x['reason'],x['next_action'],''])
    for row in triage:
        for c in row:
            if isinstance(c.value,str):c.data_type='s'
    triage.freeze_panes='A2';triage.auto_filter.ref=triage.dimensions
    for col in ('A','B','C','D','E','F'):triage.column_dimensions[col].width=40 if col not in ('D','E') else 80
    raw=wb.create_sheet('完整JSON');raw.append(['序号','JSON片段（按序连接可精确回读）'])
    text=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    for i in range(0,len(text),24000):
        raw.append([i//24000,text[i:i+24000]]);raw.cell(raw.max_row,2).data_type='s'
    raw.column_dimensions['A'].width=12;raw.column_dimensions['B'].width=120;raw.freeze_panes='A2'
    p=Path(folder)/'result.xlsx';tmp=p.with_name(uuid.uuid4().hex+'.xlsx');wb.save(tmp);os.replace(tmp,p);return p

def roundtrip(folder):
    from openpyxl import load_workbook
    from .common import read
    wb=load_workbook(Path(folder)/'result.xlsx',read_only=True,data_only=False)
    rows=list(wb['完整JSON'].values)[1:];value=json.loads(''.join(r[1] for r in sorted(rows)))
    assert value==read(Path(folder)/'export.json'),'Excel完整JSON回读不一致'
    wb.close();return {'exact_roundtrip':True,'documents':len(value['documents'])}
