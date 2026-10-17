"""Freeze evidence, verify previous files/ledgers, and build the local release ZIP."""
import hashlib
import importlib.metadata as md
import json
import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.common import ROOT,read,write,sha,now

def final():
    inputs=read(ROOT/'provenance/inputs-v164.json');old=Path(inputs['source']);bad=[]
    for row in inputs['source_files']:
        file=old/row['path']
        if not file.is_file() or sha(file)!=row['sha256']:bad.append(row['path'])
    for row in inputs['archives']:
        if sha(row['path'])!=row['sha256']:bad.append(row['path'])
    ledgers=[]
    for relative,table in [('runs/free_token_ledger.sqlite','requests'),('retrieval/usage.sqlite','requests')]:
        same=sha(ROOT/relative)==sha(old/relative)
        with sqlite3.connect(ROOT/relative) as db:count=db.execute('select count(*) from '+table).fetchone()[0]
        ledgers.append({'path':relative,'sha256':sha(ROOT/relative),'unchanged':same,'rows':count})
        if not same:bad.append(relative)
    reviews=[r for r in inputs['source_files'] if r['path'].startswith('reviews/v163/')]
    unchanged_reviews=all(sha(ROOT/r['path'])==r['sha256'] for r in reviews)
    if not unchanged_reviews:bad.append('reviews/v163 changed')
    # Pinned official PP-OCRv5 ONNX artifacts are retained byte-for-byte.
    weights=[]
    for p in sorted((ROOT/'models/onnx').rglob('*')):
        if p.is_file() and p.suffix in ('.onnx','.txt','.yaml','.json'):
            rel=p.relative_to(ROOT).as_posix()
            same=(old/rel).is_file() and sha(p)==sha(old/rel)
            weights.append({'path':rel,'sha256':sha(p),'bytes':p.stat().st_size,'unchanged':same})
            if not same:bad.append(rel)
    preserve={'version':'1.6.4','time':now(),'old_source':str(old),'old_source_files_checked':len(inputs['source_files']),
              'archives_checked':len(inputs['archives']),'review_files_unchanged':unchanged_reviews,'review_file_count':len(reviews),
              'ledgers':ledgers,'weights':weights,'mismatches':bad,'new_real_API_requests':0}
    write(ROOT/'provenance/preservation-v164.json',preserve)
    assert not bad,bad
    dependencies={name:md.version(name) for name in ('rapidocr','onnxruntime','opencv-python','numpy','pillow','pdfplumber','pypdfium2','psutil','openpyxl')}
    write(ROOT/'provenance/onnx-environment-v164.json',{'version':'1.6.4','time':now(),'dependencies':dependencies,
          'requirements_lock_sha256':sha(ROOT/'requirements-lock.txt'),'engine':'onnx_mobile','device':'cpu','threads':2,
          'cuda':False,'fallback':'disabled','retired_packages_not_installed':['paddlepaddle','paddleocr','paddlex'],
          'weight_manifest':'provenance/preservation-v164.json','models_notice':'PP-OCRv5 ONNX weights remain; runtime retirement is not weight removal'})
    r=read(ROOT/'reports/onnx-only-acceptance-v164.json');assert r['passed']
    testlog=(ROOT/'reports/unit-tests-v164.log').read_text(encoding='utf-8-sig')
    assert 'Ran 157 tests' in testlog and '\nOK\n' in testlog.replace('\r','')
    shutil.copy2(ROOT/'reports/unit-tests-v164.log',ROOT/'reports/unit-tests-v164.txt')
    write(ROOT/'reports/unit-tests-v164.json',{'version':'1.6.4','tests':157,'passed':157,'failed':0,'previous_tests':149,'new_tests':8,'new_real_API_requests':0})
    report=f'''# 公告智析 v1.6.4：ONNX 单后端验收

版本目录：公告结构化系统_v1.6.4_2026-10-08；网站端口：8822。操作完成时间：{now()}。

## 变更与保全

唯一 OCR 运行路径为 RapidOCR {dependencies['rapidocr']}＋ONNX Runtime {dependencies['onnxruntime']}，Windows 本地 CPU、2 线程。检测与识别显式选择 ONNX Runtime，CUDA 关闭；PP-OCRv5 mobile ONNX 检测、识别权重及字典保留，哈希与原版本相同。锁定依赖没有 Paddle 运行包，复制的独立环境未安装 paddle、paddleocr、paddlex；没有安装新依赖或修改旧环境。

移除工作进程中的 Paddle 初始化/识别分支、Paddle 表格降级和权重目录扫描。旧解析入口转到当前解析器，不再启动旧 OCR；纯数据的历史 PP-Structure JSON 转换器保留，并保留原引擎来源标识。旧代码、旧配置和原问题状态归档于 history/v164，仅供追溯。

Paddle 项状态为 **“已停用，不纳入当前交付验收”**。这不表示 Windows 兼容问题已修复或已通过。新配置若要求旧后端、旧环境、GPU 或降级，必须明确报错，不能静默切换。必要表格恢复失败继续保留部分失败状态，不能伪装成功或发送不完整原文给真实模型。

原 v1.6.3 的 {preserve['old_source_files_checked']} 个文件、{preserve['archives_checked']} 个旧交付 ZIP 重新核验，哈希无变化。v1.6.3 范围与空值复核的 {len(reviews)} 个文件在新副本中逐项保留。生成式账本 {ledgers[0]['rows']} 行、向量/重排序账本 {ledgers[1]['rows']} 行，文件哈希与旧版一致；本轮真实模型 API 请求为 0。原版本、A/B、封存候选、模型原响应和审查候选均未改写。

## 实测验收

- 149 项既有离线检查及 8 项新增检查，共 157 项通过。新增检查覆盖后端拒绝、旧入口转接、历史表格读取、坐标回映射及独立重复行、依赖和质量状态。
- 真实扫描公告 1225426711 共 3 页，在独立新缓存命名空间下重新识别；所有必需区域成功，旧缓存使用为否。三页处理耗时依次为 {', '.join(str(p['timings']['processing_seconds'])+'秒' for p in r['fresh_scan']['page_timings'])}，首次模型加载耗时另列于原记录。
- 模型预热后同一真实扫描页连续三轮识别，中位 {r['warm_median_seconds']:.3f} 秒，最大 {r['warm_max_seconds']:.3f} 秒，满足当前工程性能目标。首次工作进程启动 {r['worker_initialization_seconds']:.3f} 秒；缓存回放与真实识别分别记录。
- 强制工作进程退出、模拟等待超时均被检测，重新启动后识别恢复；成功的新区域缓存可回放。模拟表格结构丢失保持部分失败，不覆盖成功缓存。
- 现有 10 份质押训练工程公告及 2 份中标/股权变动训练公告，共 12 份规则流程回归完成；三类 JSON/Excel 精确回读、网页原页定位和文件下载通过。
- 新网站运行状态明确显示 ONNX CPU 与 Paddle 已停用；质量记录显示历史兼容问题排除当前交付。网页浏览和只读检查没有发起模型调用。截图见 reports/onnx-runtime-v164.jpg、reports/retired-backend-v164.jpg。

第一次网页验收请求未编码运行 ID 中的“+”，得到 HTTP400；测试请求改为 URL 编码后，仅续跑网页检查，已完成的真实 OCR 与导出未重复执行。原失败日志仍保留，该问题属于测试请求构造，不是 OCR 失败。

## 保留的质量边界

移除 Paddle 不改善复杂表格结构、漏行、业务范围或证据语义。已有 AI 原页复核成果与最新规则运行分开保留，质量页中的空值分母仍来自当前运行，而非复核候选。本文只确认后端停用、工程可运行及相关回归；不提供独立抽取准确率，也不将 AI 复核称为人工双人标注。验证集实验、一般漏事件修复及比赛提交材料未在本轮开展。

## 运行与交付

使用自带 runtime/python/python.exe 执行 launch.py（或双击启动公告智析.cmd），打开 http://127.0.0.1:8822/；旧服务保持。解压到独立可写目录后 launcher 会定位本包的 .venv 环境，运行 launch.py --check 可检查本地依赖及权重。

交付清单及哈希位于 provenance/delivery-hashes.json；旧源保全和权重哈希位于 provenance/preservation-v164.json；依赖与实际配置位于 provenance/onnx-environment-v164.json；完整验收明细位于 reports/onnx-only-acceptance-v164.json。
'''
    (ROOT/'ONNX单后端验收报告_v1.6.4.md').write_text(report,encoding='utf-8')
    (ROOT/'history/v164/README.md').write_text('本目录仅供历史追溯；retired_code 中的 Paddle 代码不属于当前运行入口。停用不等于兼容问题已修复。\n',encoding='utf-8')
    write(ROOT/'provenance/change-log-v164.json',{'version':'1.6.4','time':now(),'source_version':'1.6.3','port':8822,
        'removed':['Paddle runtime initialization/prediction','Paddle table fallback','Paddle model hashing','legacy PP-Structure OCR execution'],
        'retained':['PP-OCRv5 ONNX weights','read-only legacy JSON conversion','old versions and audit outputs','API ledgers','parse failure gates'],
        'new_real_API_requests':0})
    # Archive the old delivery manifest, then freeze this version. The manifest itself
    # and the package hash receipt are excluded to avoid recursive hash definitions.
    old_manifest=ROOT/'provenance/delivery-hashes.json'
    shutil.copy2(old_manifest, ROOT/'history/v164/previous-delivery-hashes.json')
    files=[]
    for p in sorted(ROOT.rglob('*')):
        rel=p.relative_to(ROOT).as_posix()
        if not p.is_file() or '__pycache__' in p.parts or p.suffix in ('.pyc','.log') or rel in ('provenance/delivery-hashes.json','provenance/package-v164.json'):continue
        mutable=rel.startswith(('runs/','jobs/','cache/','quality/cache/','data/pages/','retrieval/')) or rel in ('.venv/pyvenv.cfg','data/uploads_manifest.json')
        files.append({'path':rel,'sha256':sha(p),'bytes':p.stat().st_size,'mutable_after_launch':mutable})
    write(old_manifest,{'version':'1.6.4','time':now(),'files':files,'self_excluded':True})
    package=ROOT.parent/'deliverables/公告智析_v1.6.4_2026-10-08_ONNX单后端独立运行包.zip'
    if package.exists():raise RuntimeError('Never overwrite an existing delivery package')
    print('Building standalone ZIP...',flush=True)
    with zipfile.ZipFile(package,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for row in files:z.write(ROOT/row['path'],row['path'])
        z.write(old_manifest,'provenance/delivery-hashes.json')
    with zipfile.ZipFile(package) as z:assert z.testzip() is None
    receipt={'version':'1.6.4','time':now(),'path':str(package),'sha256':sha(package),'bytes':package.stat().st_size,'manifest_files':len(files),'archive_integrity':'passed','new_real_API_requests':0}
    write(ROOT/'provenance/package-v164.json',receipt)
    print(json.dumps(receipt,ensure_ascii=False))

if __name__=='__main__':final()
