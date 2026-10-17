"""Named completed executions; plans and expected capital changes are excluded."""
import re
from .source_cache import source_lookup
from .source_disclosures import prose, norm, span, citing, unique, issuer, event, put, NUM


def section(doc, title_pattern):
    refs=prose(doc)
    starts=[i for i,b in enumerate(refs) if re.match(r'^[一二三四五六七八九十]+[、.]'+title_pattern,norm(b['text']))]
    if len(starts)!=1:return []
    start=starts[0]+1
    end=next((i for i in range(start,len(refs)) if re.match(r'^[一二三四五六七八九十]+[、.]',norm(refs[i]['text']))),len(refs))
    return refs[start:end]


@source_lookup
def completed_plan(doc):
    from .equity_sources import aliases
    from .source_rules import value
    refs=section(doc,r'(?:增持|减持)计划的完成情况')
    text,positions=span(refs)
    out=[]
    for alias in aliases(doc):
        if alias['short'] in ('公司','本公司'):continue
        pattern=re.escape(alias['short'])+r'通过[^。；]{0,35}?(集中竞价交易|大宗交易)(?:方式)?累计(增持|减持)公司股份('+NUM+r')股[，,]占(公司总股本)(?:的比例)?(?:约)?(?:为)?('+NUM+r')%'
        for m in re.finditer(pattern,text):
            if re.search(r'拟|计划上限|不超过|不低于',m[0]):continue
            rr=unique(citing(positions,m.start(),m.end())+alias['refs'])
            e=event('equity',rr,alias['full'],doc=doc)
            for f,v in [('event_type',m[2]),('direction','增加' if m[2]=='增持' else '减少'),('change_method',m[1]),('shares',value(m[3])),('shares_raw',m[3]+'股'),('change_ratio',value(m[5],ratio=True)),('ratio_denominator',m[4])]:put(e,f,v,rr)
            done=[b for b in refs if re.search(r'实施完毕|完成',norm(b['text']))]
            if not done:return []
            put(e,'event_status','已完成',done)
            am=re.search(r'(?:增持|减持)金额约?为('+NUM+r')元',text[m.end():])
            if am:
                ar=citing(positions,m.end()+am.start(),m.end()+am.end())
                put(e,'amount',value(am[1]),ar)
            for f in ('date_start','date_end','date_raw','date_kind'):
                e['null_reasons'][f]='完成情况未明示实际交易起止日；不把历史计划开始日、六个月窗口或披露截止日当作实际日期'
            out.append(e)
    return list({e['subject_name']:e for e in out}.values())


@source_lookup
def repurchase(doc):
    from .source_rules import value,timing
    name,defs=issuer(doc)
    if not name:return []
    refs=section(doc,r'回购基本情况')
    text,positions=span(refs)
    pattern=r'公司通过回购专用证券账户以(集中竞价交易)方式回购([AB]股)股份('+NUM+r')股[，,]占(公司目前总股本)的('+NUM+r')%'
    hits=list(re.finditer(pattern,text))
    done=re.search(r'本次回购方案已实施完毕[，,]实际回购股份时间区间为(\d{4}年\d{1,2}月\d{1,2}日至\d{4}年\d{1,2}月\d{1,2}日)',text)
    if len(hits)!=1 or not done:return []
    m=hits[0];rr=unique(citing(positions,m.start(),m.end())+defs)
    e=event('equity',rr,name,doc=doc)
    for f,v in [('event_type','其他股份变动'),('direction','其他'),('change_method',m[1]),('shares',value(m[3])),('shares_raw',m[2]+' '+m[3]+'股'),('change_ratio',value(m[5],ratio=True)),('ratio_denominator','公司总股本')]:put(e,f,v,rr)
    dr=citing(positions,done.start(),done.end())
    put(e,'event_status','已完成',dr)
    timing(e,done[1],dr)
    am=re.search(r'成交金额为('+NUM+r')元',text[m.end():done.start()])
    if am:
        ar=citing(positions,m.end()+am.start(),m.end()+am.end())
        put(e,'amount',value(am[1]),ar)
    return [e]


@source_lookup
def direct_rows(doc):
    return completed_plan(doc) or repurchase(doc)
