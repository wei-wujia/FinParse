"""Freeze this local engineering release without changing previous versions."""
import sys,re,json,zipfile,sqlite3,shutil,importlib.metadata as md
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,read,write,sha,now
from pipeline.type_specs import fields
from pipeline.quality_metrics import summary

def documentation():
    eng=read(ROOT/'reports/engineering-v165.json');ocr=read(ROOT/'reports/ocr-acceptance-v165.json');imp=read(ROOT/'reports/review-integration-v165.json')
    assert len(eng['runs'])==31 and all(r['status']=='completed' and r['export_roundtrip']['exact_roundtrip'] for r in eng['runs'])
    assert ocr['stability_passed'] and ocr['performance_passed']
    log=(ROOT/'reports/unit-tests-v165.log').read_text(encoding='utf-8-sig');assert '\nOK\n' in log.replace('\r','');tests=int(re.search(r'Ran (\d+) tests',log)[1])
    before=after=0;changes=[]
    for r in eng['runs']:
        d=read(ROOT/'runs'/r['run_id']/'result.json');fs=fields(r['doc_type']);raw=d['stages']['rules_raw']['payload']['events']
        a=sum(e.get(f) is not None for e in raw for f in fs);b=sum(e.get(f) is not None for e in d['events'] for f in fs);before+=a;after+=b
        changes.append({'announcement_id':r['announcement_id'],'type':r['doc_type'],'before_events':len(raw),'after_events':len(d['events']),'before_nonempty':a,'after_nonempty':b,'run_id':r['run_id']})
    counts={'documents':changes,'before_nonempty':before,'after_nonempty':after,'before_events':sum(r['before_events'] for r in changes),'after_events':sum(r['after_events'] for r in changes),'notice':'字段和事件粒度发生变化；不是准确率，也不是将旧414项逐一全部关闭'}
    write(ROOT/'reports/field-and-event-changes-v165.json',counts)
    issues=read(ROOT/'history/remaining-issues.json');issues.update(version='1.6.5',time=now())
    for item in issues['items']:
        if item['id']=='rule-business-boundaries-v162':item.update(status='14份范围复核已接入；本批源覆盖门禁通过',reason='AI范围复核37条源事件独立接入；通用规则按物理源行修复。旧414空值为历史库存，128未披露、56证据不足仍保留；230遗漏候选不能因新粒度字段数增加全部关闭。',evidence='reports/review-integration-v165.json',updated_at=now())
        if item['id']=='rule-coverage-new-upload':item.update(status='31份开发回归修复通过；未知新公告覆盖仍需检查',reason='源行覆盖、漏项目、计划与实际、多主体、历史合同背景门禁已加入；只确认当前开发样本，不宣称全库或新上传业务正确。',evidence='reports/engineering-v165.json',updated_at=now())
    additions=[
        ('review-integration-v165','复核成果主系统及导出接入','已完成','19份AI复核参考、51条事件，包括14份范围37条事件、43项安全字段补齐、10条历史合同独立标段；原自动结果保留。','reports/review-integration-v165.json'),
        ('source-coverage-v165','漏事件与字段遗漏修复','本批工程通过；未独立评测',f'31份源规则候选由{counts["before_events"]}条增至{counts["after_events"]}条，非空字段{before}→{after}。新增覆盖及单位、累计、计划、false和日期口径门禁；不能以数量增长作正确率。','reports/field-and-event-changes-v165.json'),
        ('ocr-reliability-v165','OCR与跨页可靠性','本批工程通过',f'真实扫描3页无旧缓存连续3轮；页耗时中位{ocr["median_page_seconds"]}秒、最大{ocr["maximum_page_seconds"]}秒。漏格、数字冲突、缺失表头必须部分失败；重试复用成功页。','reports/ocr-acceptance-v165.json')]
    for key,title,status,reason,source in additions:
        if not any(i['id']==key for i in issues['items']):issues['items'].append({'id':key,'title':title,'status':status,'reason':reason,'evidence':source,'scope':'31份训练开发公告','updated_at':now()})
    write(ROOT/'history/remaining-issues.json',issues)
    quality=summary();write(ROOT/'reports/quality-snapshot-v165.json',quality)
    write(ROOT/'reports/unit-tests-v165.json',{'version':'1.6.5','tests':tests,'passed':tests,'previous_tests':157,'new_real_API_requests':0})
    write(ROOT/'provenance/change-log-v165.json',{'version':'1.6.5','source_version':'1.6.4','port':8824,'time':now(),'changes':['独立AI原页复核阶段与JSON/Excel','源行覆盖、漏事件和字段补齐','格式/引用/业务分层门禁','空格几何与严格跨页合并证明','低置信数字及印刷漏格300DPI重识别','必需区域部分失败、原图与限定失败页重试','结构缓存按实际区域状态隔离'],'new_real_API_requests':0})
    report=f'''# 公告智析 v1.6.5：复核接入、业务门禁与解析可靠性

完成时间：{now()}。新版独立目录使用8824端口，旧版、旧服务及原响应保留。

## 已完成内容

1. 主系统导入19份AI原页复核参考，51条独立源事件。包含14份范围复核37条事件、4份旧粒度候选的43项安全字段补齐，以及28页公告的10条历史合同标段。网页运行历史可选择“AI原页复核参考”，JSON/Excel保留该独立阶段；原模型、引用修复及旧自动候选不覆盖。引用与输入PDF哈希逐项检查。这些结果不称真人双人标注或金标。
2. 通用规则从原文表格、交易股数格、合同金额格及实名段落提取独立事件。覆盖多项目/采购组、多主体计划、转让双方、纠正后交易、跨页新增质押及独立重复行。31份开发公告规则事件从{counts['before_events']}条变为{counts['after_events']}条，非空字段{before}→{after}；粒度变化，数量增加不表示准确率。
3. 业务门禁与格式/引用门禁分开，检查交易锚点覆盖、重复锚点、合计排除、金额/万股/百分比单位、比例分母、计划上下限、累计持股、投资与合同份额、候选与正式状态、条件日期及9999占位。缺少否值证据不能写false；相同股数的独立行保留。原文不足保持空值及原因。
4. 正常文本层保留；图片缺失区域才OCR。小型关键字段图片纳入，页眉装饰图有排除记录。独立ONNX CPU工作进程复用模型，崩溃/超时可恢复；单页预算包含进程重启与降级。低置信关键数字最多一次300DPI复识别，冲突、低置信或预算不足保留部分失败。
5. 表格漏格从PDF字符或原图印刷字符检查。裁剪结果回映射到PDF；原生恢复保留旧区块，OCR主识别在后续失败前落盘。空白无文字不能填值。有印刷字符的空格尝试一次区域重识别，失败不显示完整成功。
6. 跨页仅相邻末表/首表且82%/20%位置、关键列唯一、归一边界差≤.015、列重叠≥80%关联。新章节/冲突表头/累计转换拒绝。28页公告续表缺失项目格通过左竖线、底横线、无内横线恢复空格几何，再以唯一前页项目格及边缘延续证明继承。保留原图及全部来源页。历史合同带时间口径，不计本次新增中标。
7. 必需区域失败，公告显示“部分失败”，网页保留原图、失败原因和“仅重试失败页·本地OCR＋规则”。成功区域缓存复用，原识别/重识别和失败日志分开；结构缓存纳入实际区域状态，不能用历史成功结构遮住本次失败。AI参考和注入验收不计自动处理成功。

## 验收记录

- {tests}项离线检查通过（含既有157项），新增反例覆盖数字冲突、漏格、空值/false、重复独立行、单位及跨页状态隔离。
- 当前31份训练开发公告、134页PDF运行和JSON/Excel精确回读通过；1份非目标零事件不记100%证据率。处理、结构、业务门禁分别记录，当前明确门禁错误0项。
- 真实扫描公告3页，无旧缓存连续3轮共9页识别：页耗时中位{ocr['median_page_seconds']}秒，最大{ocr['maximum_page_seconds']}秒；首次加载、真实识别、缓存回放分开记录，满足60/180秒工程目标。
- 注入首次退出后，其他页继续真实识别，重试保留成功页缓存与记录；实际终止工作进程/模拟等待超时被检测，重启后90行文本识别恢复。故障注入和真实识别记录明确区分。
- 三类上传登记/内容哈希去重、19份参考阶段下载、质量JSON/Excel回读、原图路由和路径边界检查通过。网页验证失败提示、限定重试、跨页2/3页定位、事件粒度和阶段历史；截图位于reports。
- 原414空值库存：230抽取遗漏候选、128未披露、56证据不足保持原审计。43项安全补齐已导入，其余在新事件粒度中保留源候选，不能用414减去新字段数宣称全部补齐。

## 保全与运行

本轮新增真实生成式/向量/重排序API请求均为0。原响应、A/B、封存标签、模型权重及API账本不覆盖；依赖没有新增安装，唯一OCR后端仍为Windows本地CPU ONNX。旧源文件保全明细见provenance/preservation-v165.json，模型及环境见provenance/onnx-environment-v165.json。

双击“启动公告智析.cmd”或运行自带runtime/python/python.exe launch.py，打开 http://127.0.0.1:8824/。选择运行历史中的AI参考或新版OCR＋规则结果；解析失败可在结果页限定重试。浏览、查看证据、下载和质量筛选不发送模型请求。真实调用仍受已有授权模型池和免费额度保护约束。

当前完成本批工程交付；独立业务质量未评测。14项质押历史疑难、9999业务含义、56项证据不足和未披露字段继续保留。验证/封存实验未开展，不宣称全库、新公告或未见版式已全部可靠。Paddle状态仍为“已停用，不纳入当前交付验收”。
'''
    (ROOT/'复核与解析可靠性验收报告_v1.6.5.md').write_text(report,encoding='utf-8')
    oldreadme=ROOT/'history/v165/README.previous.md'
    if not oldreadme.exists():shutil.copy2(ROOT/'README.md',oldreadme)
    (ROOT/'README.md').write_text('# 公告智析 v1.6.5\n\n独立本地版本，端口8824。双击启动公告智析.cmd。\n\n本版完成AI原页复核参考接入、源规则漏事件修复、业务门禁、OCR区域可靠性和严格跨页关联。原模型与AI参考分开保存；必需区域失败显示部分失败并提供原图和限定重试。\n\n详见[验收报告](复核与解析可靠性验收报告_v1.6.5.md)、reports/engineering-v165.json、reports/ocr-acceptance-v165.json。\n\nAI复核不是真人金标；本版没有新增真实API调用，独立抽取质量未评测。\n',encoding='utf-8')

def package():
    inputs=read(ROOT/'provenance/inputs-v165.json');old=Path(inputs['source']);bad=[]
    for row in inputs['files']:
        p=old/row['path']
        if not p.is_file() or sha(p)!=row['sha256']:bad.append(row['path'])
    ledgers=[]
    for rel in ['runs/free_token_ledger.sqlite','retrieval/usage.sqlite']:
        with sqlite3.connect(ROOT/rel) as db:count=db.execute('select count(*) from requests').fetchone()[0]
        same=sha(ROOT/rel)==sha(old/rel);ledgers.append({'path':rel,'rows':count,'sha256':sha(ROOT/rel),'unchanged':same})
        if not same:bad.append(rel)
    reviews=[r for r in inputs['files'] if r['path'].startswith('reviews/v163/')]
    if any(sha(ROOT/r['path'])!=r['sha256'] for r in reviews):bad.append('reviews/v163 changed')
    weights=[{'path':p.relative_to(ROOT).as_posix(),'sha256':sha(p),'bytes':p.stat().st_size} for p in sorted((ROOT/'models/onnx').rglob('*')) if p.is_file()]
    for row in weights:
        if sha(old/row['path'])!=row['sha256']:bad.append(row['path'])
    preserve={'version':'1.6.5','time':now(),'old_source':str(old),'old_source_files_checked':len(inputs['files']),'review_files_unchanged':not any(sha(ROOT/r['path'])!=r['sha256'] for r in reviews),'review_file_count':len(reviews),'ledgers':ledgers,'weights':weights,'mismatches':bad,'new_real_API_requests':0}
    write(ROOT/'provenance/preservation-v165.json',preserve);assert not bad,bad
    dependencies={name:md.version(name) for name in ('rapidocr','onnxruntime','opencv-python','numpy','pillow','pdfplumber','pypdfium2','psutil','openpyxl')}
    write(ROOT/'provenance/onnx-environment-v165.json',{'version':'1.6.5','time':now(),'dependencies':dependencies,'engine':'onnx_mobile','device':'cpu','threads':2,'cuda':False,'fallback':'disabled','requirements_lock_sha256':sha(ROOT/'requirements-lock.txt'),'model_manifest':'provenance/preservation-v165.json'})
    files=[];manifest=ROOT/'provenance/delivery-hashes.json'
    for p in sorted(ROOT.rglob('*')):
        rel=p.relative_to(ROOT).as_posix()
        if not p.is_file() or '__pycache__' in p.parts or p.suffix in ('.pyc','.log') or rel in ('provenance/delivery-hashes.json','provenance/package-v165.json'):continue
        files.append({'path':rel,'sha256':sha(p),'bytes':p.stat().st_size,'mutable_after_launch':rel.startswith(('runs/','jobs/','cache/','quality/cache/','data/pages/','retrieval/')) or rel=='.venv/pyvenv.cfg'})
    write(manifest,{'version':'1.6.5','time':now(),'files':files,'self_excluded':True})
    path=ROOT.parent/'deliverables/公告智析_v1.6.5_2026-10-08_复核与解析可靠性独立运行包.zip'
    if path.exists():raise RuntimeError('禁止覆盖旧交付包')
    print('Building release ZIP...',flush=True)
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for row in files:z.write(ROOT/row['path'],row['path'])
        z.write(manifest,'provenance/delivery-hashes.json')
    with zipfile.ZipFile(path) as z:assert z.testzip() is None
    receipt={'version':'1.6.5','time':now(),'path':str(path),'sha256':sha(path),'bytes':path.stat().st_size,'manifest_files':len(files),'archive_integrity':'passed','new_real_API_requests':0}
    write(ROOT/'provenance/package-v165.json',receipt);print(json.dumps(receipt,ensure_ascii=False))
if __name__=='__main__':
    documentation()
    if '--package' in sys.argv:package()
