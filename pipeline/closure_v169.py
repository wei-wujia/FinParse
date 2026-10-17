"""AI source-page decisions. Administrative output; never extraction input."""
import copy,re
from collections import Counter
from .common import ROOT,read,write,now,sha
from .closure_v168 import candidate,safe_pick
from .closure_v166 import proof_valid

PAGES={'1205592572':[1,2],'1218215238':[1,2],'1221600871':[1,2],'1221981615':[1],'1223056482':[1,2],'1225394397':[3,4],'1225110144':[1,2,3],'1225337942':[1,2],'1225384323':[1,2,3],'1225568376':[1,2,3],'1225573317':[1],'1225573371':[1,2]}
REASONS={
 ('1205592572','conditions_raw'):'原页1特别提示与页2风险条款一致；新版保留项目总投资/履行条款完整原句，旧候选是缩写。',
 ('1218215238','project_name'):'原页1本项目全称与DLSG-1独立标段明确关联；标段字样不是新增项目。',
 ('1218215238','winning_entity'):'原页1同一两个具名成员；新版保留牵头方/联合方角色，旧候选省略角色。',
 ('1218215238','amount_scope'):'同一独立标段联合体中标价；标段金额与联合体总额是两种维度，附加recipient限定保留，不能据此分摊公司份额。',
 ('1221600871','project_name'):'逐项对照页1及页2十个独立产品组/包号；新版保留原文括号、完整监控系统名称及每个包字，不按缩写差异判漏项目。',
 ('1221600871','conditions_raw'):'页2风险提示针对上述所有候选项目；新版完整保留候选公示、未收通知及不确定性，旧候选是概述。',
 ('1221981615','project_name'):'页1招标项目全称、产品名及包1均有明确来源；新版还保留南方电网公司的标题前缀。',
 ('1221981615','project_identifier'):'旧值是采购招标编号，新主字段是独立包号；招标编号已另存procurement_context，不替换包1。',
 ('1223056482','project_name'):'页1首次项目定义的完整EOD名称与后文历史中标同一事项；不将本次投资审批或子公司简介另列中标。',
 ('1223056482','tenderer'):'页1明确“招标人南京江宁滨江经济开发区管理委员会发布”，具名角色可直接恢复。',
 ('1223056482','winning_entity'):'页1明确路桥集团牵头，简称定义可扩全称；保留联合体身份。',
 ('1223056482','amount_scope'):'页1为公司子公司建安费和设计费分项，属于公司份额而非整个项目总额。',
 ('1223056482','company_amount_raw'):'页1公司建安费15.14亿元和设计费0.40亿元分别保留；不相加为单一公司金额。',
 ('1223056482','consortium_members'):'页1牵头方与六个成员方名单完整保留，合计七个具名成员；不把另拟出资项目公司的股东新增为中标人。',
 ('1223056482','duration_raw'):'页2同一项目合作期限25年，明确包含建设5年和运营20年；旧值为概述。',
 ('1225394397','winning_entity'):'页3同一联合体两成员，新版保留牵头人与成员身份；不能因逗号和“联合体”位置判不同主体。',
 ('1225394397','consortium_members'):'页3直接联合体两方与角色明确；名单主值省略角色，原文证据保留角色。',
 ('1225394397','conditions_raw'):'页4明确签字盖章后成立和生效，本合同条款恢复。',
 ('1225110144','subject_role'):'页1及页2明确控股股东盛虹科技及其一致行动人盛虹苏州；两个主体分别对应，不互相继承角色。',
 ('1225110144','change_method'):'页3明确允许方式包括但不限于集中竞价、大宗交易；新版完整原句保留“等方式”的开放范围。',
 ('1225110144','date_raw'):'页3六个月相对起算与停牌复牌后顺延同属本计划，完整保留；不能生成实际成交日期。',
 ('1225384323','date_raw'):'页2本计划共同条款适用于八名具名参与人；六个月、窗口期和停牌顺延全部保留。',
 ('1225384323','currency'):'页2个人金额表紧邻“人民币310万元”计划引导句；八行币种可确认，金额下限不升级为成交金额。',
 ('1225568376','subject_role'):'页3明确同仁堂集团过户后成为控股股东；主字段保持受让方，过户后身份另存additional_identities，未丢弃。',
 ('1225573371','date_raw'):'页1至页2跨页计划条款，包含15交易日起算、起止日和禁止减持期间例外，保留完整原句。',
}

def build():
    prior=read(ROOT/'reports/issue-closure-v168.json');runs={x['announcement_id']:x for x in read(ROOT/'reports/engineering-v169.json')['runs']};rows=[];review=[]
    for old in prior['omissions']:
        if old['status'] not in ('仍遗漏','证据不足'):rows.append(copy.deepcopy(old));continue
        aid,f=old['announcement_id'],old['field'];r=runs[aid];doc=read(ROOT/'runs'/r['run_id']/'parsed.json');es=read(ROOT/'runs'/r['run_id']/'result.json')['events'];ref=ROOT/'runs'/('ai-source-v165-'+aid)/'result.json';reference=read(ref)['events'] if ref.exists() else [];maps=[]
        for c in old['old_candidates']:
            m=candidate(c,f,es,doc,reference,aid);hits,_=safe_pick(c,f,es,doc,reference)
            if aid=='1221600871' and f=='project_name':
                # This is a reviewed source-row mapping only. Compare exact
                # product and package strings, never assign by array index.
                key=c['source_event_key'];clean=lambda t:re.sub(r'及监控|和变电站计算机监控系统','监控',re.sub(r'[()（）]|包|直流工程','',t)).replace('继电保护监控','继电保护监控')
                hits=[e for e in es if clean(e[f])==clean(key)]
                if not hits and key=='开关柜交流工程包1':hits=[e for e in es if '交流工程' in e[f] and e['project_identifier'].endswith('包1')]
            if aid=='1221981615':hits=es # One independent package, checked on original page1.
            if aid=='1223056482':hits=es # One historical core award, not new investments.
            if aid=='1225394397':hits=es # Single signed EPC contract on original pages3/4.
            if aid=='1225573371':hits=es # Single named plan on original pages1/2.
            checks=[]
            for e in hits:
                status='已修复';why=REASONS.get((aid,f),'保留原候选核验结果');ev=e['evidence'].get(f);v=e.get(f)
                if aid in ('1221600871','1221981615') and f=='tenderer':status='证据不足';why='原页仅有采购项目标题、电子商务平台或通知发出机构，未唯一明确该独立包的招标人法律主体；保持空值，需原招标文件或通知书。';ev={'page':PAGES[aid],'block_ids':[b['block_id'] for b in c['evidence']],'quotes':[b['quote'] for b in c['evidence']]}
                elif aid=='1225337942':
                    if e.get('source_identity_conflicts') or v is None:status='证据不足';why='页1正文与页2表单另一主体全称冲突；无法证明两种全称同一法律主体，不借正文简称继承个人身份、方式或持股。需更正公告或发行人说明。';ev=e['evidence']['subject_name']
                    else:why='已按页1/页2盛虹科技明确原文恢复；另一全称冲突主体仍单独保留，不按合计推算个人当次股数。'
                elif aid=='1223056482' and f in ('amount_raw','conditions_raw'):
                    status='已裁定';why='旧候选把公司费用分项放入项目总额字段；分项已另存company_amount_raw，不补造总额。' if f=='amount_raw' else '页2条件属于本次拟出资事项，不能写入历史已中标事件条件；原文保存在context_matters。';ev=e['evidence']['company_amount_raw'] if f=='amount_raw' else {'page':[2],'block_ids':[b['block_id'] for b in c['evidence']],'quotes':[b['quote'] for b in c['evidence']]}
                elif aid=='1225568376' and f=='subject_role':
                    status='已裁定';extra=next((x for x in e.get('additional_identities',[]) if x['value']==c['value']),None);ev=extra or ev
                    if not extra:status='仍遗漏';why='过户后身份尚未接入附加身份，不能只因主角色是受让方判已解决。'
                elif aid=='1225568376' and f in ('change_ratio','ratio_denominator') and e['subject_role']=='转让方':status='已裁定';why='页2的14.12%和14.36%是变动前持股比例，没有当次出让比例原句；不得由持股变化推算当次比例或借其分母。';ev=e['evidence']['holding_ratio_before']
                elif aid=='1225568376' and f=='ratio_denominator':why='页1受让117,000,000股占公司股份总数28.48%，受让方当次比例分母明确；不向两个出让方传播。'
                elif aid=='1225568376' and f=='change_ratio':why='受让方28.48%有页1明确当次原句；两个出让方的持股比例不能作为当次比例。'
                elif aid=='1225573317':status='证据不足';why='页1交易表仅列减持比例0.02%，未注明分母；后面持股表占总股本表头不能证明前一交易表。需通知函或明确比例口径说明。';ev=e['evidence']['change_ratio']
                elif aid=='1225573371' and f in ('date_start','date_end','date_kind','ratio_denominator'):
                    status='已裁定';why='该条为计划上限及带禁止交易例外的拟减持窗口，不能填实际成交起止日或确定区间；日历计划端点另存planned_window。' if f!='ratio_denominator' else '计划披露不超过股数及不超过总股本比例，属于计划上限；没有确定当次比例时主分母留空，原文上限保留。';ev=e['evidence']['date_raw'] if f!='ratio_denominator' else e['evidence']['subject_name']
                if status=='已修复' and (v is None or not proof_valid(e,f,doc)):status='仍遗漏';why='逐项检查未找到当前非空值的完整直接证据，保留待处理。'
                checks.append({'event_id':e['record_id'],'status':status,'value':v,'evidence':ev,'reason':why,'null_reason':e['null_reasons'].get(f),'mapping':'AI逐页确认的事件对应；不用于抽取输入'})
            if checks:
                ss=[z['status'] for z in checks];status='仍遗漏' if '仍遗漏' in ss else '证据不足' if '证据不足' in ss else '已修复' if all(z=='已修复' for z in ss) else '已裁定';m={'candidate':c,'status':status,'event_ids':[z['event_id'] for z in checks],'checks':checks}
            maps.append(m)
        ss=[m['status'] for m in maps];status='仍遗漏' if '仍遗漏' in ss else '证据不足' if '证据不足' in ss else '已修复' if all(s=='已修复' for s in ss) else '已裁定'
        row={**old,'status':status,'previous_status_v168':old['status'],'candidate_mappings':maps,'run_id':r['run_id'],'checked_at':now(),'review_method':'AI原页业务核验；不是人工双人标注','review_pages':PAGES[aid],'reason':'逐项保留旧候选、新值及原页裁定；口径错误不计为模型提升'};rows.append(row);review.append(row)
    counts={'omissions':dict(Counter(x['status'] for x in rows)),'pledge14':prior['counts']['pledge14'],'historical37':prior['counts']['historical37']}
    out={'version':'1.6.9','time':now(),'omissions':rows,'pledge14':copy.deepcopy(prior['pledge14']),'historical37':copy.deepcopy(prior['historical37']),'counts':counts,'notice':'AI原页裁定与源规则恢复分别记录；原始模型成绩及独立准确率不由此产生。'}
    assert len(rows)==230
    write(ROOT/'reports/issue-closure-v169.json',out)
    write(ROOT/'reviews/v169/source-page-decisions.json',{'version':'1.6.9','time':now(),'review_method':'AI目视原页；非人工双人标注','scope':'12份公告25个相关原页限定字段；不宣称所有页面全部字段再次验收','pages':PAGES,'documents':[{'announcement_id':aid,'pages':[{'page':p,'image':f'reviews/v169/pages/{aid}-p{p}.png','sha256':sha(ROOT/f'reviews/v169/pages/{aid}-p{p}.png')} for p in pages]} for aid,pages in PAGES.items()],'decisions':review,'not_extraction_input':True})
    return out

