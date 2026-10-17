"""Source-proven point dates and conservative currency; never holdings differences."""
import copy,re
from datetime import date
from .multitype import set_field
from .multitype_structure import norm
from .equity_sources import tables,identity_names,unique
from .cell_evidence import covers

def apply(payload,doc,kind):
    from .semantic_sources import apply as semantics
    p,changes=semantics(payload,doc,kind)
    if not p:return p,changes
    bs={b['block_id']:b for page in doc['pages'] for b in page['blocks']}
    # 元 is a unit name, not an explicit CNY currency assertion. Keep the raw
    # price/amount and raw response; do not import external market knowledge.
    for e in p['events']:
        if e.get('currency')!='CNY':continue
        ids=e['evidence']['currency']['block_ids']
        text=norm(''.join(bs[i]['text'] for i in ids if i in bs))
        from .field_proofs import currency_proof
        if currency_proof(e,doc)['valid']:continue
        before={'value':e['currency'],'null_reason':e['null_reasons']['currency'],'evidence':copy.deepcopy(e['evidence']['currency'])}
        e['currency']=None
        e['null_reasons']['currency']='本次交易引用未形成明确人民币、RMB或CNY依据；元/股只表示报价单位，其他公司的注册资本/财务币种不能移用。原始报价另保留'
        e['evidence']['currency']={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'币种证据不足，保留空值'}
        changes.append({'record_id':e['record_id'],'field':'currency','before':before,'after':None,'source_ids':ids,'reason':'原引用无明确CNY标识，不把元或元/股推定为人民币；原模型值单独保留','origin':'源程序保守币种检查；不计原始模型正确'})
    if kind=='bid':
        from .field_proofs import announcement_date_proof
        proof=announcement_date_proof(doc)
        if proof:
            for e in p['events']:
                if e.get('announcement_date') is not None:continue
                set_field(e,'announcement_date',proof['value'],proof['refs'])
                changes.append({'record_id':e['record_id'],'field':'announcement_date','before':None,'after':proof['value'],'source_ids':[b['block_id'] for b in proof['refs']],'reason':'末页董事会落款的唯一明确日期；不使用通知日期或其他公司背景日期','origin':'源程序日期补全；不计原模型成绩'})
    if kind!='equity':return p,changes
    for e in p['events']:
        if e.get('event_status')=='未实施':
            for f in ('date_start','date_end'):
                if e.get(f) is None:continue
                before={'value':e[f],'evidence':copy.deepcopy(e['evidence'][f])}
                e[f]=None;e['null_reasons'][f]='本主体原文明示未实施；所列期间是减持/增持计划窗口，没有实际交易日期，原始时间文字另保留'
                e['evidence'][f]={'page':[],'block_ids':[],'quotes':[],'table_location':'','status':'没有实际交易日期'}
                changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':None,'reason':'未实施不生成实际交易日期','origin':'源程序处理，不计原模型成绩'})
        if e['date_kind']!='确定日期' or e['event_status'] not in ('已发生','已完成'):continue
        cited=set(e['evidence']['date_raw']['block_ids']);names=identity_names(e['subject_name'],doc);proof=[]
        for local in tables(doc).values():
            headers=[b for b in local if re.fullmatch(r'(?:减持|增持|变动|转让)(?:时间|日期)',norm(b['text']))]
            if len(headers)!=1:continue
            for c in local:
                if c['block_id'] not in cited or not covers(headers[0],c):continue
                m=re.fullmatch(r'(\d{4})年(\d{1,2})月(\d{1,2})日',norm(c['text']))
                if not m or m[1]=='9999':continue
                y=(c['bbox'][1]+c['bbox'][3])/2
                owners=[b for b in local if norm(b['text']) in names and b['bbox'][1]<=y<=b['bbox'][3]]
                if len(owners)!=1:continue
                nh=[b for b in local if covers(b,owners[0]) and norm(b['text']) in ('姓名','股东姓名','股东名称')]
                if len(nh)!=1:continue
                proof.append((date(*map(int,m.groups())).isoformat(),unique([c,headers[0],owners[0],nh[0]])))
        if len(proof)!=1:continue
        value,refs=proof[0]
        for f in ('date_start','date_end'):
            if e[f] is not None:continue
            before={'value':e[f],'null_reason':e['null_reasons'][f],'evidence':copy.deepcopy(e['evidence'][f])}
            set_field(e,f,value,refs);changes.append({'record_id':e['record_id'],'field':f,'before':before,'after':value,'source_ids':[b['block_id'] for b in refs],'reason':'同主体本次实际交易时间格只载明一个确定日期，点日期的起止同日；不使用公告日、计划期限或累计持股推算','origin':'源程序单日规范化；不计原始模型正确'})
    return p,changes
