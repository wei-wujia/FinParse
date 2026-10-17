# FinParse 金融公告智能结构化系统

当前源码版本 **v1.6.41**，默认本机地址 `http://127.0.0.1:8896/`。

[在 GitHub Codespaces 中启动完整系统](https://codespaces.new/wei-wujia/FinParse?quickstart=1)

在线运行需要仓库访问权限与 GitHub Codespaces 额度。创建后自动安装 Python/OCR 依赖并启动服务；初始管理员使用随机密码，保存在该 Codespace 的 `data/initial-admin.txt`，不会上传到仓库或输出到公开日志。请在 Codespaces 编辑器中打开此文件查看。线上不创建 `admin/admin`、`user/user` 测试账号。

服务地址形如 `https://<codespace-name>-8896.app.github.dev/`。只有端口设为 **Public** 后其他人才能访问；应用仍要求登录与注册审批。如果自动公开端口未获授权，在 Codespaces 下方 **Ports → 8896 → Port Visibility → Public** 设置。Codespaces 会休眠并有最长连续运行时间，这个入口用于在线演示，不是全天候生产托管；停止后需从 GitHub Codespaces 页面重新启动，删除环境前须另行备份上传数据。

GitHub Pages 只能发布静态介绍/演示页面，无法运行本系统的 Python、OCR、SQLite 和写入操作；本仓库不会用静态页面冒充完整在线处理系统。

支持股权质押、中标和股权变动公告的上传、分类、规则抽取、本地 ONNX CPU OCR、AI 模型抽取、原文证据定位、语义检索、质量检查、问题处理及 JSON/Excel 导出。

管理员可审批注册、管理账号和全部上传公告；普通用户共享查看上传结果，仅可更正本人上传的公告。训练开发数据的访问由后端管理员权限控制。问题处理支持使用已有原文自动修复和人工修正，每次保留独立运行及审计记录；未通过检查的结果保持可见。

## 本地启动

使用 **Python 3.12，Windows x64**。PowerShell 中执行：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.venv\Scripts\python.exe -B -X utf8 run_source.py --demo-accounts
```

打开 `http://127.0.0.1:8896/`。空账号库中会创建测试账号 `admin/admin`、`user/user`；已有账号及密码不会覆盖。也可双击 `启动源码版.cmd`。服务在本机运行，关闭终端后停止。

`run_source.py` 只在文件缺失时创建空登记和本地配置，不导入任何历史公告或处理成绩。OCR 模型和字典已包含，无须安装 Paddle 或下载历史运行环境。

## 使用流程

1. 登录后进入“公告处理”，上传 PDF 并登记类型。
2. 选择“规则抽取（含OCR）”或“规则抽取（仅文本）”，开始处理。
3. 在“结果审阅”查看字段和原文证据；在“质量记录”查看上传公告的实际运行情况。
4. 对待处理问题点击“处理问题”，自动修复并复检，或修改字段并选择对应原文后提交。不能强制通过检查。
5. 用户可从登录页申请注册，管理员在“账号管理”批准后可登录。

## AI 与检索配置

仓库提供 `config/*.example.json`。首次启动复制为同名本地 `.json`，这些本地配置由 Git 忽略。发布包不包含任何 API Key、个人业务空间地址、账户免费余额或调用授权。

需要真实调用时，在本机设置 `DASHSCOPE_API_KEY`，并在两个模型顺序配置及 `retrieval.json` 中填写自己的已确认业务空间地址、模型、免费额度到期日及用完即停设置。现有免费调用预检、耗尽锁定、发送不确定保护及原始响应复用继续执行；缺少配置时调用被拒绝，可使用规则抽取和关键词检索。不要把 Key 写入源码。

## 仓库范围

- 包含：当前前后端源码、字段契约、必要配置模板、冻结/封存边界防护清单、OCR 模型与第三方许可、功能测试源码、启动脚本。
- 本地保留：账号与会话库、上传 PDF、解析图像、训练公告、模型原始收发记录、API 账本、索引与缓存、任务与运行、质量快照、历史报告、版本归档、内置 Python 与虚拟环境。
- 管理员的既有训练报告需从有权限的本地备份恢复，仓库不会生成或伪造历史统计。独立抽取质量保持“未评测”。

`tests/` 中的纯前端与合成单元测试可独立运行；涉及历史公告的回归需另行提供有权限的本地夹具。生产账号、公告和真实调用不应作为测试夹具。

## 结构

| 路径 | 用途 |
| --- | --- |
| `app/` | 本地 HTTP 服务、登录及业务界面 |
| `pipeline/` | 抽取、证据检查、权限、检索、修正、导出 |
| `config/` | 字段契约、边界防护、配置模板与依赖声明 |
| `frozen_baseline/` | 当前规则功能依赖的基线实现 |
| `models/`、`licenses/` | OCR 运行资产与第三方许可 |
| `tests/` | 功能检查与回归源码 |

正式业务接口为 `pipeline.service`、`pipeline.rule_interface`。本仓库不打包任何旧版完整目录。
