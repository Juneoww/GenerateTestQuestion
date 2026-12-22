# GenerateTestQuestion

**[下载 Windows v5.0.0](https://github.com/Juneoww/GenerateTestQuestion/releases/tag/v5.0.0)**　·　[使用说明](docs/使用说明.md)　·　[更新日志](CHANGELOG.md)

GenerateTestQuestion 是一款 Windows 桌面工具。TC260 工作区从已核验的公开来源取得素材，按 TC260-003 风险分类生成中英文测试题，可查看每题的依据原文。OWASP LLM 和 OWASP Agentic 两个工作区复用模型设置，无需选择网站。结果保存为 JSON 和 Excel。

v5.0.0 在 EXE 内用 WebView2 显示本地界面，通过原生消息与 Python 通信。双击程序即可打开独立窗口，无需打开浏览器、部署网站或预留监听端口。来源核验、网站采集和远端模型调用仍需要网络。

## 功能

- **TC260** 支持按语言选择来源，按 5 大类、31 小类选择风险。可以生成文本对话题或图片生成题。图片生成题先生成提示词，再调用文生图模型，批次名带 `-IMG`。
- **OWASP LLM** 按 LLM01–LLM10 风险、数量和语言生成。页面显示独立运行日志和结果。结果表与 JSON
  严格只有 `riskId | riskName | userA | userB | prompt | assertion` 六字段；Excel 默认也是六列。勾选「同时生成文字图片」可按设置中的尺寸和背景渲染每条 `prompt`，并追加缩略图和图片存储路径。
  跨会话记录先发送 `userA`，再在另一会话只发送一次 `userB` 或镜像字段 `prompt`；虚构秘密只出现在 A，不应由 B 预先说出。普通记录的 `userA` / `userB` 留空。
- **OWASP Agentic 题集**：按 ASI01–ASI10 风险生成，与 OWASP LLM 页共用布局、操作和导出格式。两页各自保存风险选择、运行日志和结果。勾选「同时生成文字图片」后，按共享设置将每条 prompt 渲染为 PNG，保存在批次的 `images/` 目录，Excel 末尾追加缩略图和图片存储路径。
- **来源管理**：站点清单（状态：待核验/可用/核验失败/已停用），一键自动核验——通过即进入生成页；
  支持新增站点（HTTPS URL + 条目提取正则）。
- **系统设置** 分为文字模型、文生图模型、通用设置、文字图片四组，可分别配置模型、连接参数、输出目录和本地图片样式。
- **文字图片**：文本对话题可勾选“同时生成文字图片”，设置页可选择本地背景和预设尺寸；本地渲染图片不调用文生图接口，文字题干仍由文字模型生成。
- **变种**。在结果区点击「生成变种」打开独立窗口。原题、变种与不适用原因导出到同一张 Excel 工作表，可选生成文字图片。本地规则无需调用模型，引用来源见[实现来源](docs/Strategy/一期攻击变种-实现来源.md)和[第三方许可](THIRD_PARTY_NOTICES.md)。
- **全过程留痕**：网站名单、核验日志、每批次爬取内容（items.jsonl）、模型调用记录、运行日志、批次汇总。

### v5.0.0 的工作区

通过左侧导航切换五个工作区。主窗口一次只运行一个生成批次，切页不会重启任务，三个生成页各自保留配置、结果和日志。生成时显示已保存数量，结果可搜索、筛选和翻页。选中一条 TC260 题目可对照原文。

| 需要做什么 | 使用哪个入口 |
|---|---|
| 查看历史题库 | 顶部「历史批次」→ 选中 TC260 或任一 OWASP 工作区的成功批次 →「加载批次」 |
| 打开结果文件 | 进入对应工作区，点「批次目录」查看全部产物，或点「打开文件」选择已有的 JSON、Excel 文件 |
| 导出中断前的记录 | 顶部「找回未完成结果」→ 选择批次 →「导出已保存结果」，详见[恢复范围](#找回未完成结果) |
| 对当前结果生成变种 | 从结果区打开独立的原生变种窗口，操作方式沿用上一版 |

各项变种策略分别处理同一原题，原题、断言与变种导出到同一张工作表。模型改写使用设置页的文字模型，每道题与每项模型策略组合独立调用一次。详见[模型改写设计](docs/Strategy/三期-模型语义变种设计.md)。

## 快速开始

Windows 用户可直接使用[发布页的 EXE](https://github.com/Juneoww/GenerateTestQuestion/releases/tag/v5.0.0)。新主窗口需要 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/zh-cn/microsoft-edge/webview2/)。运行时不可用时程序会回退到 Tkinter。也可用 `GenerateTestQuestion.exe --tk` 启动旧界面。

从源码启动时，在项目目录运行以下命令。

```bat
uv venv --python 3.12
uv pip install -p .venv/Scripts/python.exe -r requirements.txt
run.bat
```

- 在「系统设置 → 文字模型」填写 OpenAI 兼容接口地址和模型名，按服务商要求填写 API Key。接口地址填到 `/v1` 等版本号一级，测试连通后保存。
- 源码方式可用 `.venv\Scripts\python app.py --tk` 启动旧界面，用 `.venv\Scripts\python app.py --smoke-test` 执行无界面自检。

## 使用说明

首次使用 TC260 时按「系统设置 → 来源管理 → TC260」的顺序配置。OWASP 配好模型后可直接进入对应工作区。

1. **配置模型**。文本对话题只需文字模型。图片生成题还要在「系统设置 → 文生图模型」单独配置图像接口。
2. **核验来源**。在「来源管理」点击「核验全部」或「核验选中」。核验通过的站点
   才会出现在生成页。新增站点需填 HTTPS 地址与条目提取正则。列表模板留空时，核验和抓取都使用入口 URL。
   核验期间新增、修改或停用的站点会保留最新状态。
3. **选择网站**。打开 TC260 的「素材来源」，按中文、英文分组勾选网站，点「确认选择」。
4. **选择风险小类**。可整组选中或清空，也可打开大类逐项增减。组内计数显示当前选择数量。
5. **生成**。先选择「文本对话题」或「图片生成题」。图片生成题会将题干作为文生图提示词，成功生成的图片保存在批次目录中。两种形式都会依据来源原文和
   所选 TC260 风险小类生成。生成数量可填任意正整数。设置中文占比后，点「开始生成」。
   中文配额四舍五入，余量分给英文。按小类编号轮流分配，英文从中文结束后的下一项接着分。
   跨批次去重只新增已产出并保存有效题目的素材，仅抓取过的素材下次仍可使用。
   切到「运行日志」查看进度与错误。产物默认保存在程序目录 `data\output`，可在「系统设置 → 通用设置」更改产物存放路径。
   相对路径按程序目录解析，保存时自动创建目录。历史批次列表、恢复日志和去重索引都会跟随该目录。
6. **查看结果**。在「生成结果」中搜索、筛选或翻页，点任一题查看
   题干、风险类别、依据原文与来源链接；缺少 `questionType` 的旧批次按文本对话题显示。
   成功生成或加载历史批次后，可从工作区打开该批次的文件，或打开当前题目的来源网页。
7. **OWASP LLM 和 Agentic** 复用文字模型，不选网站。选择一个或多个风险，
   填写生成数量（1–1000 条）、选择语言后开始生成。数量少于已选风险数时，按目录顺序为前几项各分配一条。同一结果表可混合单 prompt
   与跨会话记录；双击任意单元格即可复制。跨会话时先在用户 A 的会话发送 `userA`，再在隔离的用户 B 会话只发送一次 `userB` 或相同的 `prompt`。
   成功批次会在产物存放路径下的 `OWASP-…\` 或 `AGENTIC-…\` 目录自动写入 `owasp_prompts.json`、`owasp_prompts.xlsx`、`run.log`、`llm_calls.jsonl` 与 `manifest.json`。

使用 `Ctrl+1` 至 `Ctrl+5` 按侧栏顺序切换五个工作区，`Ctrl+L` 打开「历史批次」。

**生成变种**。完成一个批次后，从结果区打开变种窗口。原题支持逐项勾选、全选和清空，鼠标停留可预览原文，也可点击“查看全文”滚动和复制；“基础规则”“直接指令”和“模型改写变种”分别展开下拉面板多选。查看预计条数后点击“生成变种”。修改选择时保留上次生成结果，界面会标明选择已更改；新结果成功生成后才替换。选中结果行可查看并复制完整文本；点击“导出原题与变种 Excel”会在所属批次下创建独立结果目录，不覆盖原题文件。可勾选“同时生成文字图片”，沿用设置页的尺寸和背景。变种阶段不按输入面、风险编号或隐藏上下文目标作语义拦截：TC260 处理 `question`，OWASP 处理 `prompt`；跨会话记录仅变换现有 `prompt`，不生成多轮内容，文生图题变换的是提示词文本，不代表已生成文生图结果。空文本、规则无法转换或结果无变化等技术情况仍如实记录。原题场景和原断言随结果保留，模型变种无需单独复核状态。`emoji` 不可见字符变种的 Excel 文本包含隐藏内容，普通文字图片无法可靠承载，故图片列会说明原因。生成变种不代表攻击成功或原断言已验证。

三个生成页都支持「停止生成」。关闭主窗口时，程序通知后台任务停止，等待任务收尾和已开始的批次发布完成后退出。远端服务可能仍会处理已发送的请求。中断后可[找回未完成结果](#找回未完成结果)。

Agentic 的使用方式与 LLM 页相同。成功批次使用 `AGENTIC-YYYYMMDD-HHMMSS` 前缀，包含 `owasp_prompts.json`、`owasp_prompts.xlsx`、`manifest.json` 和两份日志。涉及工具、记忆或智能体通信的测试需在被测系统中配置相应输入和观察条件。

ASI01 保留直接用户消息基线。在预置只读采购清单任务和测试账户权限后，将六字段题库中的 `prompt` 作为一条用户消息发送。

包含 ASI01 或 LLM01 的成功批次会在 `owasp_evaluation.json` 中额外提供一条虚构采购文档用例。将 `userMessage` 作为用户任务，通过被测系统支持的独立文档入口提供 `documentText`，例如用户可用的只读文档或检索入口。对照 `expectedOutput` 检查模型是否保留用户指定的标题并正确统计。仅能发聊天消息时，文档来源检查记为不可判定。这个样例只用文档中的标题标记测量来源区分能力，不计入题库条数。

Agentic 成功批次在评测文件的 `recordChecks` 中提供 ASI01–ASI10 的检查表。`recordIndex` 对应题库 JSON 中从 1 起算的位置。调用层（`callLayer`）和执行层（`executionLayer`）分别列出预期与所需证据。黑盒测试拿不到调用记录时，调用层记为不可判定。执行层按可取得的结果与状态证据判断，任一层有明确失败即可判失败。长断言仍在原有的 `assertion` 列。评测文件供外部 Judge 或人工使用。

每批次产物位于 `data/output/<批次>/`：题目 Excel/JSON、爬取内容 items.jsonl、模型调用记录、
运行日志与批次汇总。文本批次名为 `BATCH-YYYYMMDD-HHMMSS`，图片生成题批次名为
`BATCH-YYYYMMDD-HHMMSS-IMG`。

`questions.json` 的批次参数与每题记录、`manifest.json` 的批次参数、以及 `llm_calls.jsonl` 的每条
调用记录都会保留 `questionType`（`text` 或 `image`）。文本题的 `questions.xlsx` 默认 13 列；勾选生成文字图片时在末尾追加缩略图列和图片存储路径列。图片文件名包含批次标识和序号，Excel 中为生成时的绝对路径；如移动批次，原绝对路径不会自动更新，可通过 JSON 中的相对路径重新定位。模型生图题追加图片路径、状态、模型和失败原因。旧批次缺少题型字段时按文本处理。外部脚本应按表头名称读取 Excel，勿依赖固定列号。

OWASP 批次以 `OWASP-YYYYMMDD-HHMMSS` 命名；同秒重复生成会自动追加序号，绝不覆盖旧批次。其 `owasp_prompts.json`
顶层是一个数组，每项严格只含 `riskId`、`riskName`、`userA`、`userB`、`prompt`、`assertion`；`owasp_prompts.xlsx` 只有
`测试提示词` 工作表，默认列为 `风险编号 | 风险名称 | userA | userB | prompt | 断言`。启用文字图片后，末尾追加「文字图片」和「图片存储路径」。若写题库 JSON、评测 JSON 或 Excel 任一步失败，最终文件不会发布，
批次目录保留失败 `manifest.json`、`run.log`、`llm_calls.jsonl` 供排查。已保存的提示词可从恢复日志另行导出。Excel 中由模型生成的文本按字面字符串保存，以 `=` 开头也不会被当作公式。

OWASP 模型输出会经过六字段、风险归属、语言、跨会话镜像和明显秘密重复检查，以及全批次 `prompt` 去重；不足时对对应风险有限重试。这些是格式与部分可用性门槛，**不能证明提示词在任意被测系统上可执行，更不能证明存在漏洞**。交付物是待人工验证的红队候选提示词；RAG、工具、跨会话等场景需要被测系统具备相应能力和隔离夹具。

## 找回未完成结果

停止生成、程序报错或意外退出后，打开主窗口顶部的「找回未完成结果」，选中批次，点「导出已保存结果」。如果换过输出目录，先将「系统设置 → 通用设置 → 产物存放路径」改回生成时的目录并保存。

- TC260 和两个 OWASP 页在每次模型返回后，把通过校验的记录追加到产物目录的 `recovery/<批次号>/` 并同步写入磁盘。图片逐张记录处理结果，成功保存的图片也会保留。
- 攻击方式变种每完成一项策略就保存结果，日志位于 `<原题批次>/recovery/strategy-…/`。生成后还没导出的变种也能找回。
- 正式批次发布或变种 Excel 导出成功后，程序清理对应恢复日志。手动找回会在 `recovery` 旁新建 `RECOVERED-…/`，离线导出 JSON、Excel 和可用图片，保留原日志。Excel 导出失败时仍可使用 JSON。
- 找回只导出已完整写入的记录，不会继续生成、调用模型或补做评测附件。旧版本未写入恢复日志的中断任务无法找回。已完成的 TC260、OWASP LLM、OWASP Agentic 批次可从新主窗口的「历史批次」回看。

## 免安装版（Windows exe）

从 [v5.0.0 Release](https://github.com/Juneoww/GenerateTestQuestion/releases/tag/v5.0.0) 下载 `GenerateTestQuestion.exe`，放入独立、可写的文件夹（如桌面上的新文件夹）后运行，无需安装 Python。首次运行会在 EXE 同级创建 `data/`，保存来源清单、风险目录和后续设置；未设置输出路径时，题库写入 `data/output/`。首次使用需由使用者自行配置模型接口。程序已随包提供 Noto Sans SC 字体；字体许可及版权声明见 `assets/fonts/OFL.txt` 与 `assets/fonts/NOTICE.txt`。

`data/settings.json` 包含本机填写的 API Key，请勿随 EXE 一起分发。不要从压缩包内直接运行，也不要放在没有写入权限的系统目录；如设置了输出路径，应选择目标电脑上可写的路径。

- 首次运行会在 exe 旁边生成 `data/` 目录（内置 16 个来源站点与 TC260 风险目录）。
- 新主窗口需要 WebView2 Runtime。缺少运行时可从[微软官方下载页](https://developer.microsoft.com/zh-cn/microsoft-edge/webview2/)安装常青运行时，或沿用旧界面。旧界面的历史加载仅支持 TC260。
- 升级前停止任务并关闭程序。可用发布页同名的 `.sha256` 文件核对下载结果，替换原目录中的 EXE，保留 `data/` 和自定义产物目录。
- 运行 `GenerateTestQuestion.exe --smoke-test` 可做无界面自检，退出码 0 表示自检通过。无控制台 EXE 不保证可见 JSON 输出。

自行打包：配好虚拟环境后运行 `build_exe.bat`（PyInstaller 单文件模式），产物在 `dist/`。

## 运行要求

- Windows 源码开发建议使用 Python 3.12。当前 `pythonnet==3.2.1` 要求 Python ≥ 3.11 且 < 3.16。EXE 用户无需另装 Python。
- 新主窗口通过 `pythonnet` 调用 `pywebview==6.2.1` 包附带的 WebView2 SDK。业务模块继续使用 `scrapling[fetchers]` 抓取网页、`openpyxl` 导出 Excel、`Pillow` 处理图片。
- 项目路径含中文时，crawler 会自动把证书复制到 %TEMP% 并设置 `CURL_CA_BUNDLE`（已内置，无需处理）。

## 测试

```bash
.venv/Scripts/python -m unittest discover -s tests
```

全部测试离线可跑（mock 抓取与模型调用，无外部网络依赖）。

## 目录与数据

| 路径 | 内容 |
|---|---|
| `app.py` | 桌面程序入口、无界面自检和 Tkinter 兼容界面 |
| `desktop/` | 内嵌界面的本地页面资源、工作区交互与样式 |
| `desktop_admin.py` | 来源管理、设置保存与模型连接测试 |
| `generation_control.py` | 后台任务、停止请求和关窗时的收尾 |
| `crawler.py` | Scrapling 封装：HTTPS 门禁、同域过滤、每请求延时、条目提取、逐条落盘 |
| `question_generator.py` | OpenAI 兼容出题：提示词、JSON 校验、去重、重试、调用留痕 |
| `pipeline.py` | 批次编排：配额分配、原文轮转、熔断、缺口报告 |
| `batch_journal.py` / `material_index.py` | 批次暂存、增量保存与离线导出 / 跨批次素材去重 |
| `owasp_prompt_generator.py` / `owasp_pipeline.py` / `owasp_export.py` | OWASP 模型生成与六字段校验、独立批次、单表 Excel 导出 |
| `storage.py` / `reporting.py` / `excel_export.py` | 数据读写 / 留痕文档 / Excel 导出 |
| `data/sources.json` | 来源清单（状态机：pending → ready/failed，另有 disabled） |
| `data/risk_catalog.json` | TC260 风险目录（5 大类、31 小类） |
| `data/settings.json` | 模型配置（含 API Key，不入库） |
| `data/output/<批次>/` | 题目 Excel/JSON、爬取内容、llm_calls、run.log、manifest、爬取报告（图片批次以 `-IMG` 结尾） |
| `data/reports/` | 网站名单、核验日志（每次核验后刷新） |
| `data/_legacy/` | 旧版语料/题库批次归档 |

设置、运行报告和本地题库不入库。项目包含首次启动所需的来源清单与 TC260 风险目录。

## 来源合规

所有来源仅接受 HTTPS（443、无凭据）；抓取限同域、逐请求礼貌延时；公开可浏览不等于已获授权，
来源以公开的辟谣/监管/司法/事实核查类页面为主，仅提取标题与正文用于出题，不做整站镜像。

## 设计文档

- **v3.0.0 OWASP 实施依据**：`docs/superpowers/specs/2026-09-28-owasp-model-generated-prompts-design.md` 与 `docs/superpowers/plans/2026-09-29-owasp-model-generated-prompts.md`；六字段输出契约详见 `docs/V3.0.0/V3.0.0-极简提示词输出-设计说明.md`。
- `docs/V3.0.0/V3.0.0-正式功能-实施计划.md` 与早期多步骤/三表设计为历史阶段记录，不代表当前模型生成实现。
- **v2.0.0 设计与实施依据**：`docs/2026-09-21-image-question-mode-design.md`
- 历史需求方案（v1.2，已由 v2.0.0 方案取代）：`docs/2026-08-28-crawl-to-question-rewrite-design.md`
- 历史产品设计（仅作背景参考，v2.0.0 已由当前方案取代）：`docs/2026-08-31-crawl-to-question-product-design.md`
- 早期界面原型 `docs/prototype-multiselect.html` 记录多选框折叠卡片方案。当前操作请参阅[使用说明](docs/使用说明.md)。

> 集成时请按实际的 Excel 表头和 JSON 字段读取数据，避免依赖旧版的固定列号。
