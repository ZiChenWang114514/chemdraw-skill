# 📘 ChemDraw Skill 安装与运维

本指南从安装讲起，带你生成可编辑的化学结构，并从保存的文件中核对结构。只要 Agent 能读取本地说明、执行 shell 命令，就可以和终端用户一样，通过 `cdx.py` 完成这些操作。

[项目首页](../README.zh-cn.md) / [English guide](guide.md)

| 你手上有什么？ | 从哪里开始？ |
| --- | --- |
| 刚安装的环境 | [安装共享运行时](#首次安装)，然后[检查本机能力](#检查安装)。 |
| 化合物名称、SMILES 或反应式 | [绘制可编辑图件](#绘制与排版新图)，或按[命令速查](#cdxpy-命令速查)运行示例。 |
| 论文中的反应图 | [从原图重建](#复刻论文反应图)，逐项核对保存的结构与版面。 |
| 试剂用量或实验数据 | [生成计算表和报告](#反应计算器与化学报告)，或查看[实测数据和模型预测的对照案例](#预测与分析引擎)。 |

各 Agent 的 Skill 目录、运行时查找顺序和命令权限见 [Agent 集成](../skill/chemdraw/references/agent-integration.md)。运行 `cdx.py COMMAND --help` 可查某条命令的参数。

## <a id="首次安装"></a>🚀 首次安装

把下面这句话发给 Agent，它会完成安装并检查本机环境。

```text
按 https://zichenwang114514.github.io/chemdraw-skill/install.md 安装 ChemDraw Skill
```

手动安装请使用下方命令。[Agent 安装说明](install.md)列出了相同的步骤。

构建运行时需要 64 位 Python 3.10–3.13（3.12 为已测试版本）；安装器本身可在任意 Python 3.9+ 上运行。Python 3.14 及更新版本目前尚未被内置工具包支持：如果你的机器上只有 3.14，请先安装 3.12（例如 `uv python install 3.12`），或用 `--python <解释器>` 指定。可移植的 CDXML/RDKit 工作不需要任何桌面软件，可在 Windows、macOS 和 Linux 上运行。原生输出需要已激活的桌面版 ChemDraw（Windows，或 ChemDraw for macOS）；Office 与 ChemScript 只在对应工作流中才需要。

```bash
git clone https://github.com/ZiChenWang114514/chemdraw-skill.git
cd chemdraw-skill
pwsh ./scripts/check_prerequisites.ps1 -Capabilities core,native     # 可选：只读的 Windows 主机环境报告
python scripts/install.py --agent claude agents --runtime            # 预览
python scripts/install.py --agent claude agents --runtime --apply    # 安装 Skill 副本 + 共享运行时
```

安装报告列出每份 Skill 的实际目录。下文中的 `<skill>` 指安装后的 `chemdraw` 目录，可以在其中运行 `doctor` 检查环境。

<details>
<summary>选择 Agent、安装目录与升级方式</summary>

- **Agent。** `--agent auto` 检测已有目录。主要目标有 `claude`、`agents`（共享目录 `~/.agents/skills`）、`gemini`、`copilot`、`cursor`、`opencode`、`kimi` 和 `pi`，可同时指定多个。
- **别名。** 也可指定 `codex`、`antigravity`、`windsurf`、`cline`、`roo`、`goose`、`trae`、`kiro`、`aider`、`amp`、`qwen`、`continue`、`zed`、`openhands`。搭配 `--mcp --apply` 可在支持的客户端中注册工具包的 MCP 配置。
- **安装目录。** `--project <仓库>` 安装到项目，`--destination <目录>` 指定 Skill 的路径，`--runtime-only --apply` 单独更新共享运行时。
- **运行时。** 用 `--python <解释器>` 指定基础解释器，`--runtime-dir` 选择虚拟环境的位置，`--extras` 选择依赖组。默认安装适用于当前系统的所有扩展。如果基础解释器已删除，可以用 `--rebuild-runtime` 重建环境。
- **升级记录。** 安装报告的 `runtime.toolkit_source` 显示工具包提交号。如果该版本落后于上次拉取的远端默认分支，报告会给出提示。

安装器会暂存并校验 `chemdraw` 及其仅含数据的图库 `chemdraw-figures`。已有副本备份到所有 Skill 目录之外，安装失败时自动还原。`manifest.json` 用于检查文件变化，升级时可复用共享运行时。若自定义路径或相邻的旧 `chemdraw-venv` 影响自动发现，安装器会在各份副本及仓库目录写入 `runtime.local.json`，记录所选运行时。Git 会忽略这个文件，恢复正常发现后安装器会清除它。

</details>

### macOS

```bash
python3 scripts/install.py --agent claude agents --runtime --opsin --apply   # 同时下载 OPSIN JAR（校验 SHA-256）
python3 scripts/install.py --runtime --mapping --apply                       # 可选：RXNMapper 与 LocalMapper 原子映射（各数百 MB）
python3 skill/chemdraw/scripts/cdx.py doctor --native --office --chemscript
```

ChemDraw for macOS 无需配置，会在 `/Applications` 中自动找到（可用 `CHEMDRAW_EXE` 覆盖）。第一次原生调用时，macOS 会询问是否允许终端或 agent 应用控制 ChemDraw；允许一次即可，之后也可在“系统设置 > 隐私与安全性 > 自动化”中修改。ChemScript 由 ChemDraw、OPSIN 和 RDKit 替代，Office 的 PDF 预览需要已激活的 Microsoft 365。macOS 上的全部差异见[运维说明](../skill/chemdraw/references/operations.md#macos)。

运行时由本仓库的 [`toolkit/`](../toolkit) 目录构建，因此总是与你安装的 Skill 版本一致；CI 也以同样方式构建。没有仓库检出的已安装 Skill 副本会退回到 [runtime.json](../skill/chemdraw/runtime.json) 中钉住的精确提交。如需手动构建运行时：

```bash
python3 -m venv <venv>
<venv>/bin/python skill/chemdraw/scripts/install_runtime.py --extras publication scientific
export CHEMDRAW_MCP_PYTHON=<venv>/bin/python      # 仅当 <venv> 不在 cdx.py 搜索的位置时需要
```

`install_runtime.py --print-requirement` 只打印依赖声明而不安装；`--toolkit-path <目录>`（`install.py` 也接受）可从其他 toolkit 源码目录构建。开发 toolkit 时，可在运行时中执行 `python -m pip install -e "./toolkit[dev]"` 进行可编辑安装。

## <a id="检查安装"></a>🩺 检查安装

```bash
python <skill>/scripts/cdx.py doctor              # 版本、可选依赖、漂移、能力矩阵
python <skill>/scripts/cdx.py doctor --text       # 可读诊断清单与最近运行日志摘要
python <skill>/scripts/cdx.py doctor --native     # 额外执行 ChemScript ping 和一次原生 PNG 渲染
python <skill>/scripts/cdx.py doctor --office     # 额外执行 PPTX/DOCX ChemDraw-OLE 探测
python <skill>/scripts/cdx.py doctor --log latest # 查看最近一次 cdx.py 调用的完整日志
```

任何 Python 都可以启动 `cdx.py`，它会自行切换到运行时解释器；无法启动的候选解释器会被跳过。被跳过的探测不算已验证的能力。位数、超时、DECIMER 和故障代码见[运维说明](../skill/chemdraw/references/operations.md)。

在 agent 的命令白名单中放行一次 `python <skill>/scripts/cdx.py` 前缀即可避免反复弹出权限确认；[agent 集成](../skill/chemdraw/references/agent-integration.md#command-permissions)中有示例。该前缀同时涵盖 `cdx.py py`，它能在运行时中执行任意 Python，如果觉得范围太大，请改为逐个放行子命令。

处理保密或需要离线的内容时设置 `CHEMDRAW_OFFLINE=1`：此后 PubChem 查询、Java 运行时下载以及 DECIMER 图片上传都会被拒绝（见 [operations](../skill/chemdraw/references/operations.md#environment-variables)）。

## <a id="可选的预测引擎"></a>📦 可选的预测引擎

先用 `cdx.py engines --recommend ocsr` 查看识别任务需要的引擎和预计下载体积。`cdx.py engines` 列出结构图识别、PDF 分割，以及产物、前体、路线、条件和核磁位移预测等引擎。[比较引擎与实测结果](#预测与分析引擎)

- **安装。** 经用户同意后，用 `cdx.py install-engines --bundle ocsr-standard` 安装，也可以直接指定引擎名或选择 `--task ocsr`。添加 `--dry-run` 可预览占用空间，`cdx.py remove-engines NAME --yes` 可移除已安装的引擎。
- **存储。** 下载文件按固定哈希校验。多数引擎使用独立环境，`decimer-local` 使用工具包运行时。Windows 的 CUDA PyTorch 安装约占 2 MB 至 8.5 GB，CPU 版较小。RetroChimera 运行时还需要约 14 GB 空闲内存。要安装到其他磁盘，请在安装前设置并保留 `CHEMDRAW_ENGINE_HOME`。
- **运行。** 本地模型安装后可离线运行。支持 NVIDIA GPU 的引擎会在有可用显卡时使用它。可用 `CHEMDRAW_ENGINE_DEVICE=cpu` 指定 CPU，每次返回的 `execution.device` 会记录实际设备。单次调用使用独立进程，批量输入、多步搜索或启用 `--accel on`、`CHEMDRAW_ACCEL` 时可复用仅监听本机回环地址的工作进程，用 `cdx.py stop-daemons` 结束。
- **结果与许可。** 模型输出标记为预测，不同识图引擎的分歧会并排列出。MolParser 权重仅限非商业用途，RetroChimera 仅限研究用途。Reacon 的作者未声明许可，仅在用户要求时从其仓库下载。[引擎详情与收录范围](../skill/chemdraw/references/engines.md)

### 无需预测引擎的仪器数据

一维 NMR 支持 Bruker `1r`/`fid`、JCAMP-DX `.jdx`/`.dx`、JEOL `.jdf`、Varian/Agilent `.fid` 和 CSV/FT 数据，可通过 `nmrglue` 读取原生格式。LCMS 工作流接受 Waters PDF、OpenLynx `.rpt`、Waters `.raw`、Shimadzu `.daml`、Agilent `report.txt` 以及开放格式 `mzML`/`mzXML`，支持 Cl/Br `M+2` 同位素核对与内标（`IS`）归一化。

## <a id="绘图风格"></a>🎨 绘图风格

尺寸预设控制键长、线宽与字体，默认使用 `acs1996`。期刊和课题组风格还规定标签摆放和图面编排等细节。

- **选择风格。** `cdx.py styles` 列出 16 个 ChemDraw 预设和 28 个画法风格。风格卡覆盖 23 类图，数据来自对 179 张开放许可插图局部的测量。运行 `cdx.py styles NAME` 可查看一张卡及其来源，MCP 客户端也可读取 `chemdraw://style-guide/{name}`。
- **应用风格。** 运行 `cdx.py draw` 时加 `--style NAME`，或在 draw、scope、mechanism 说明、compose 清单或 `cdx.py build` 规格中设置 `style`。说明文件可设置标题、分图字母、图注、边框和颜色。直接绘制反应时可用 `--reaction` 和 `--compact`，绘制结构网格时可用 `--number --properties mw,formula`。

可逐项查看[期刊与课题组画法风格](#期刊与课题组画法风格)，或在[风格图库](../showcase/house-styles/gallery/README.md)对照风格卡和重绘的文献图。

## <a id="chemdraw-接口覆盖"></a>🧩 ChemDraw 接口覆盖

本 Skill 为 Windows 上的 ChemDraw 22.2 建立了接口目录，并为每一条说明受支持的程度。目录覆盖四层：ChemScript SDK、ChemDraw 的 COM 自动化对象、CDXML 文档模型和菜单命令。每一条都有一个等级：

- **T1**：有专用工具完成该操作（例如用 `chemdraw_object` 读写 CDXML 元素，用 `chemdraw_chemical_properties` 取 ChemDraw 自己计算的分子式、质量和 ClogP，以及 `structure_to_name`、`convert_cdx_cdxml`）。
- **T2**：可通过通用工具（`execute_chemscript_sdk` 或 `chemdraw_com_call`）调用，并且有一个已在 ChemDraw 上实际运行并核对过结果的配方。
- **T3**：仅有文档，并写明原因（内部支撑代码、隐藏或被禁止的成员，或尚未运行过配方）。不要把 T3 条目当作已验证的功能。

| 层 | 条目数 | T1 | T2 | T3 |
| --- | --- | --- | --- | --- |
| ChemScript SDK | 576 | 7 | 9 | 560 |
| COM 自动化对象 | 1,666 | 8 | 17 | 1,641 |
| CDXML 元素 | 50 | 37 | 0 | 13 |
| 菜单命令 | 159 | 1 | 0 | 158 |

查询目录用 `chemdraw_inventory(layer, query, tier)`，也可以直接打开 `skill/chemdraw/references` 下生成的页面（`interface-chemscript.md`、`interface-com.md`、`interface-cdxml-model.md`、`interface-menu.md`、`recipes-chemdraw.md`）。这些页面用 `python <skill>/scripts/cdx.py sync` 重新生成。

不能由此推出的结论：上述数字只在 Windows 上的 ChemDraw 22.2.0 中核对过。macOS 只回答 ChemScript 操作和 SDK 的一个子集，其他 ChemDraw 版本可能不同，二进制 CDX 文件通过 ChemDraw 转换而不是直接编辑，菜单命令（例如 NMR 预测）也没有开放为工具，因为 ChemDraw 只有在可见窗口中才能运行它们；唯一的例外是 Analyze Stoichiometry，`stoichiometry_grid` 会在一个短暂显示的独立 ChemDraw 窗口中运行它。`chemdraw_com_call` 拒绝打印、剪贴板、菜单对象和首选项修改，并且只有在明确允许文件访问时才写文件。

## <a id="mcp可选"></a>🔌 MCP（可选）

命令行已覆盖全部工具，不需要常驻服务器。偏好 MCP 的客户端可以注册 `<runtime-python> -m cdxml_toolkit.mcp_runtime`（无需 profile 参数，或在安装时加上 `--mcp` 自动注册）；`cdx.py doctor` 会打印运行时路径。MCP 服务同时注册了 `@mcp.resource`（`chemdraw://references/{slug}`、`chemdraw://templates/{slug}`、`chemdraw://style-guide/{preset}`，以及交互式 MCP Apps `ui://cdxml-toolkit/molstar-viewer.html` 与 `ui://cdxml-toolkit/drawing-studio.html`，对应工具 `view_molecule_3d` 与 `open_drawing_studio`）和 `@mcp.prompt`（`draw_reaction_scheme`、`reconstruct_figure`、`analyze_nmr_and_lcms`、`build_acs1996_figure`）协议端点，以及非破坏性桌面 ChemDraw 活动窗口连接工具 `live_chemdraw_session` 和 `build_acs_figure`。远程 Windows 主机见[运维说明](../skill/chemdraw/references/operations.md#remote-http-only-when-asked)中的 HTTP 一节。

## <a id="开发验证"></a>✅ 开发验证

```powershell
python skill/chemdraw/scripts/cdx.py sync       # toolkit 改动后执行：重新生成全部生成文件并更新 runtime.json（--check 仅检查）
python scripts/ci_local.py                      # PR 会跑的检查中，输入自上次通过后有改动的那些
python scripts/ci_local.py skill                # 只跑一个阶段（portable、skill、toolkit）
python scripts/ci_local.py --all                # 不管有没有改动，全部检查都跑
```

请把最终结构回读与视觉比对分开验证。只阅读相关的[工作流](../skill/chemdraw/SKILL.md)；精确接口以[生成的签名](../skill/chemdraw/references/mcp-signatures.md)为准。不要把化学数据、源文件和凭据写进日志或公开仓库。仓库内容开源（[AGPL-3.0-only 与 CC BY-SA 4.0](../LICENSING)，上游工具包代码保留 [MIT](../toolkit/LICENSE)）；依赖与桌面软件保留各自的条款。

## <a id="cdxpy-命令速查"></a>⌨️ `cdx.py` 命令速查

Agent 和人都只调用一个入口 `cdx.py`。任何 Python 都能启动它，它会自己切换到 toolkit 运行时里执行。

```bash
# 解析与绘制
python <skill>/scripts/cdx.py resolve aspirin                             # 名称/SMILES/CAS -> SMILES、分子式、分子量
python <skill>/scripts/cdx.py draw --name aspirin aspirin.cdxml --style acs_jacs --render
python <skill>/scripts/cdx.py draw --smiles "c1ccccc1,CC(=O)O" grid.cdxml --columns 2 --number --properties mw,formula --render
python <skill>/scripts/cdx.py draw --reaction "CC(=O)O.CCO>O=S(=O)(O)O>CCOC(C)=O" --yield "88%" rxn.cdxml --render

# 画法风格、结构检查与化学计量
python <skill>/scripts/cdx.py styles                                      # 列出 16 个预设 + 28 种画法风格
python <skill>/scripts/cdx.py inspect rxn.cdxml                           # 结构、分子式、分子量、拓扑
python <skill>/scripts/cdx.py report "OCc1ccccc1.CC(=O)Cl>>CC(=O)OCc1ccccc1" --balance
python <skill>/scripts/cdx.py calc "OCc1ccccc1.CC(=O)Cl>>CC(=O)OCc1ccccc1"

# 图像识别、Office 与诊断
python <skill>/scripts/cdx.py ocsr figure_crop.png                        # 结构识别（或用 decimer）
python <skill>/scripts/cdx.py render figure.cdxml                         # 原生 300 dpi PNG
python <skill>/scripts/cdx.py office-edit deck.pptx                       # 嵌入或更新可编辑的 ChemDraw 对象
python <skill>/scripts/cdx.py call resolve_name -a query=aspirin          # 调用任意已注册工具，参数写成 key=value
python <skill>/scripts/cdx.py studio                                      # 二维结构与检索工作台
python <skill>/scripts/cdx.py molstar aspirin                             # 三维 Mol* 构象与 PDB 查看器
python <skill>/scripts/cdx.py tools                                       # 列出已注册的工具
python <skill>/scripts/cdx.py doctor --text                               # 能力检查与运行日志（--log latest）
```

## <a id="支持的工作"></a>🧪 支持的工作

每个请求都走同样的四步：接收请求或数据；让每个结构都有来源（名称解析、文件解析或你给的文件）；生成原生 CDXML；再用 RDKit 和 ChemScript 把保存的文件读回核对。在这之上有五类工作：

| 工作 | 从哪里开始 | 你得到什么 |
| --- | --- | --- |
| **画一张新图** | [一句话请求](#one-command-figures)、[28 种画法风格](#期刊与课题组画法风格)、[ACS 1996 规格](#acs1996-drawings)、[CSV 或 Excel](#从数据生成可持续修改的论文图) | 读回核对过的 `.cdxml` 和原生 300 dpi `.png` |
| **复刻已有的图** | [文献反应式](#复刻论文反应图)、[专利 Markush 权利要求](#markush-demo) | 可编辑的 `.cdxml`、`.cxsmiles` 和并排对比图 |
| **做化学计算** | [化学计量、SI 表格、表征文字与原子映射](#反应计算器与化学报告) | ChemDraw 计量表的 JSON、ACS 文段、PMI 和原子映射 |
| **预测与识别** | [15 个按需安装的引擎](#预测与分析引擎) | 结构识别、逆合成、产物和核磁的候选结果，每条都标明是预测 |
| **放进 Office** | `cdx.py office-edit` | Word 和 PowerPoint 里可编辑的 ChemDraw 对象，附 PDF 预览 |

<details>
<summary><b>按领域列出的全部能力</b></summary>
<br>

| 领域 | 你得到什么 |
| --- | --- |
| **结构与反应** | 解析名称、CAS 号和 SMILES；绘制、编辑、清理、合并、拆分、转换和渲染 CDXML 或 CDX，不干扰已打开的 ChemDraw 窗口。 |
| **按请求画新图** | 单步反应、线性、汇聚和发散路线、催化循环、底物拓展面板和反应机理，一次完成绘制与核对。 |
| **期刊与课题组风格** | 28 种实测画法风格，量自 179 张开放许可插图、覆盖 23 类图，叠加在 16 个 ChemDraw 自带预设之上。 |
| **试卷、讲义与论文插图** | 用紧凑的 JSON 画 ACS Document 1996 格式的图：`GenericNickname` 缩写、中文注释、带框编号、轨道瓣、过渡态括号和三维模板（椅式、Newman、Haworth、Fischer）。 |
| **数据驱动的图** | 底物拓展图和 SAR 面板按化合物编号与 CSV 或 XLSX 绑定，之后更新数据不会丢掉在 ChemDraw 里的手工修改。 |
| **反应机理** | 按你列出的电子转移画全头和半头弯箭头，坐标、电荷和抗衡离子都准确。 |
| **专利 Markush 通式** | 从专利附图和权利要求得到通式（R 基、可变环、多中心键、重复数），导出 CDXML、CXSMILES 和 V3000 MOL。 |
| **图像识别** | 通过 DECIMER 接口或本地权重得到候选结构，带置信度和位置框。 |
| **引擎与预测** | 15 个按需安装、各自隔离的引擎：6 个结构识别引擎、PDF 结构切分、逆合成、正向产物、反应条件和 1H/13C 化学位移。 |
| **计算与报告** | ChemDraw 化学计量表及 JSON 读回、带 PMI 的批量 SI 物料表、HRMS 与 ACS 表征文字、138 条 GHS 安全提示、路线总收率和原子映射。 |
| **TLC 与装置图** | 原生 TLC 板（点样道、斑点、Rf、共点样、显色、二维板），以及用 ChemDraw 模板搭的实验装置。 |
| **谱图与曲线** | 处理后的一维核磁（Bruker、JCAMP-DX、JEOL、Varian/Agilent），含寻峰、积分、溶剂峰标记、局部放大和堆叠图；数值数据画成曲线。 |
| **实验记录** | LCMS 孔板和色谱报告（Waters、OpenLynx、Shimadzu、Agilent、mzML/mzXML），含 Cl/Br 的 `M+2` 核对、内标比值和 24、96 孔热图；SciFinder RDF。 |
| **分子比较** | 各平台都可用 RDKit 指纹相似度；精确的立体化学一致性由 ChemScript（Windows）或 ChemDraw（macOS）判断。 |
| **Office 文档** | Windows 和 macOS 桌面版 Word、PowerPoint 里可编辑的 ChemDraw 对象。 |
| **ChemScript 与 ChemDraw 接口** | Windows ChemScript SDK 的桥接，以及一份审计过的 ChemDraw 22.2 COM 对象、CDXML 元素和菜单命令目录（[详情](guide.zh-cn.md#chemdraw-接口覆盖)）。 |
| **远程工作站** | 可选的带认证的 Streamable HTTP 服务，用于 Windows ChemDraw 主机，带健康检查和 Prometheus 接口。 |

`cdx.py tools` 列出已注册的工具；自动生成的[公开清单](../toolkit/docs/public-inventory.md)列出内置 toolkit 中审计过的符号。

</details>

## <a id="作品展示"></a>🖼️ 作品展示

每张卡片都是本仓库里某个可编辑 `.cdxml` 文件的 ChemDraw 原生渲染。点击卡片可查看它的流程、源数据和核对记录。

<table>
  <tr>
    <td colspan="3" align="center">
      <a href="#期刊与课题组画法风格"><img src="../assets/readme/gallery/house-style-chemdraw.png" width="82%" alt="按 Studer 课题组画法风格重画的一张已发表自由基探针反应式，新生成的键为红色"></a>
      <br><b>28 种实测期刊与课题组画法风格 + 16 个 ChemDraw 预设</b><br><sub>量自 179 张开放许可插图，覆盖 23 类图；47 个文献复刻案例记录了每种风格复现了什么、哪里不同</sub>
    </td>
  </tr>
  <tr>
    <td colspan="3" align="center">
      <a href="#paper-scheme-demo"><img src="../assets/readme/gallery/paper-scheme-original.png" alt="已发表的反应路线原图"></a>
      <br><sub>论文原图</sub><br><br>
      <a href="#paper-scheme-demo"><img src="../assets/readme/gallery/paper-scheme-chemdraw.png" alt="同一张反应路线重建为可编辑的 ChemDraw 文档"></a>
      <br><b>论文反应路线 → 可编辑的 ChemDraw</b><br><sub>从图片重建五个结构、反应条件、收率和化合物编号</sub>
    </td>
  </tr>
  <tr>
    <td colspan="3" align="center">
      <a href="#markush-demo"><img src="../assets/readme/markush/comparison.png" alt="专利 Markush 附图与可编辑的 ChemDraw 重建并排"></a>
      <br><b>专利 Markush 通式 → 可编辑的 ChemDraw</b><br><sub>专利附图（左）与原生重建（右）：R 基、可变环、一根多中心键和重复数</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" align="center" valign="top">
      <a href="#complex-synthesis-demo"><img src="../assets/readme/gallery/complex-synthesis.png" alt="在 ChemDraw 中重建的复杂多步合成路线"></a>
      <br><b>复杂合成</b><br><sub>带机理箭头的完整多步路线</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="#mechanism-demo"><img src="../assets/readme/gallery/mechanism.png" alt="sceptrin 反应机理的 ChemDraw 原生重建"></a>
      <br><b>反应机理</b><br><sub>电子箭头、电荷和抗衡离子</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="#stereo-reconstruction-demo"><img src="../assets/readme/gallery/twenty-structures.png" alt="在 ChemDraw 中重建的含二十个结构的合成路线"></a>
      <br><b>二十个结构的合成路线</b><br><sub>两种化学软件读出的立体信息一致：20/20</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" align="center" valign="top">
      <a href="#acs1996-drawings"><img src="../assets/readme/gallery/acs1996.png" alt="由 JSON 规格生成的 ACS Document 1996 氢化反应图"></a>
      <br><b>试卷与讲义插图</b><br><sub>用紧凑的 JSON 规格画 ACS Document 1996 格式</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="#scientific-drawings-demo"><img src="../assets/readme/gallery/tlc-apparatus.png" alt="原生 TLC 板与回流装置"></a>
      <br><b>TLC 与装置图</b><br><sub>原生薄层板、Rf 值和 ChemDraw 模板</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="#scientific-drawings-demo"><img src="../assets/readme/gallery/nmr.png" alt="可编辑的实测核磁谱图"></a>
      <br><b>谱图与曲线</b><br><sub>处理后的一维核磁和数值数据曲线</sub>
    </td>
  </tr>
  <tr>
    <td colspan="3" align="center">
      <a href="#预测与分析引擎"><img src="../assets/readme/engines/retro/route-aizynthfinder.png" width="60%" alt="在 ChemDraw 中画出的一条两步预测路线"></a>
      <br><b>按需安装的引擎给出的预测</b><br><sub>逆合成、产物和核磁位移，与实验记录的路线和实测谱图对照，没预测对的也保留</sub>
    </td>
  </tr>
</table>

## <a id="绘制与排版新图"></a>✏️ 绘制与排版新图

结构已知、图还不存在时，一个请求就能画出来、套好风格并核对。

<a id="one-command-figures"></a>

### 一句话生成新图

用一句话提出要求，例如“画水杨酸和乙酸酐生成阿司匹林，H2SO4（催化量），室温，2 h，85%”。Agent 写一份简短的 JSON 说明，一条命令完成绘制、渲染和核对：

```json
{
  "species": [
    {"id": "SA", "smiles": "OC(=O)c1ccccc1O", "label": "1"},
    {"id": "Ac2O", "name": "Ac2O"},
    {"id": "ASP", "smiles": "CC(=O)Oc1ccccc1C(=O)O", "label": "2"}
  ],
  "steps": [
    {"substrates": ["SA", "Ac2O"], "products": ["ASP"],
     "above": ["H2SO4 (cat.)"], "below": ["rt, 2 h"], "yield": "85%"}
  ]
}
```

```bash
python skill/chemdraw/scripts/cdx.py draw brief.json aspirin.cdxml --render
```

<p align="center"><img src="../assets/readme/draw/scheme.png" width="85%" alt="水杨酸与乙酸酐在催化量硫酸、室温下反应 2 小时，以 85% 收率得到阿司匹林"></p>

单步反应可以不写文件：`cdx.py draw --reaction "A.B>reagent>C" out.cdxml`（多步或窄栏排版加 `--compact`）。同一条命令能画四类图：

| 图 | 说明里列什么 | 你得到什么 |
| --- | --- | --- |
| **反应或路线** | 物种、步骤、条件、收率 | 单步反应、线性、汇聚和发散路线或催化循环，支持自动换行、可逆和共振箭头、配位键和自由基 |
| **底物拓展** | 带编号、分组和实测数值的化合物 | 多页网格，每个编号和数值都在对应结构下方；没给的数值显示为短横线，绝不写成 `0` |
| **反应机理** | 物种、步骤和电子转移 | 全头或半头弯箭头，按实际坐标放置，并绕开原子和标签 |
| **分子或结构面板** | 一个或多个结构 | 单个分子或多列网格，可带编号、分子式和分子量说明、环内填色和取代基高亮 |

<table>
  <tr>
    <td width="50%" align="center" valign="top"><img src="../assets/readme/draw/mechanism.png" alt="氢氧根加成到乙醛：一根弯箭头从氢氧根指向羰基碳，另一根从羰基键指向氧"><br><sub>反应机理：氢氧根加成的两根弯箭头</sub></td>
    <td width="50%" align="center" valign="top"><img src="../assets/readme/draw/scope.png" alt="十二个苯甲酰胺分两组排列，每个结构下方标有收率和 ee"><br><sub>底物拓展：一页十二个化合物</sub></td>
  </tr>
</table>

每份说明都要过同一组检查：

- **结构有来源。** 你给的 SMILES 原样使用；名称先查内置试剂表，再查 PubChem（`CHEMDRAW_OFFLINE=1` 时不查）。解析不出的名称会让运行停下。
- **不编造内容。** 你没给的条件保持空白，并在报告里注明。没有电子转移的机理步骤会被拒绝。
- **原子与电荷守恒。** 每一步都检查，缺少的副产物会在报告里点名，绝不悄悄画上去；保存后的结构还会读回，与说明对照。
- **版面经过测量。** 出现重叠、文字过小或超出页宽时，自动用更宽松的布局重排一次，并记入报告。
- **文件安全。** 从不覆盖已有文件。没有桌面版 ChemDraw 时，结果会标为未渲染的草稿；发表前请先看原生 PNG。

说明的完整格式和报告字段见[绘制新的反应路线](../skill/chemdraw/references/scheme-drawing.md)。

<a id="期刊与课题组画法风格"></a>

### 期刊与课题组画法风格

一个 `style` 参数在两层里选：

- **16 个测量预设**，读自 ChemDraw 自带的样式表（默认 `acs1996`，另有 `wiley`、`rsc`、`nature`、`synthesis` 等 11 个）。它们只规定键长、线宽和字体。
- **28 张实测画法风格卡片**，涵盖 13 种期刊，7 种出版社、专利和教材，8 个课题组，量自 81 篇开放许可论文和教材中的 179 张图。一项惯例至少在两张图里一致才会记录。

全部卡片合起来覆盖 23 类图，每张卡片覆盖其中 1 到 7 类。版式、编号、缩写、箭头和线条的几何尺寸以及颜色会自动套用；工具暂时画不了的惯例会作为收尾建议返回。

```bash
python skill/chemdraw/scripts/cdx.py styles                 # 预设与画法风格
python skill/chemdraw/scripts/cdx.py styles studer_group    # 查看一张卡片及其依据
python skill/chemdraw/scripts/cdx.py draw brief.json out.cdxml --style studer_group --render
```

<table>
  <tr>
    <td width="50%" align="center" valign="top"><img src="../assets/readme/gallery/house-style-original.png" alt="Studer 课题组发表在 Nature Communications 上的自由基探针反应式：二烯 10 与溴化物 2a 以 49% 收率得到环戊烷 11"><br><sub>已发表的反应式（Studer 课题组，<i>Nat. Commun.</i> 2024，CC BY 4.0）</sub></td>
    <td width="50%" align="center" valign="top"><img src="../assets/readme/gallery/house-style-chemdraw.png" alt="同一反应式按 studer_group 画法风格由说明绘制并经 ChemDraw 渲染，新生成的键为红色"><br><sub>用 <code>"style": "studer_group"</code> 绘制，由 ChemDraw 渲染</sub></td>
  </tr>
</table>

同一个 Suzuki 偶联、同一份说明，六种画法风格：

<p align="center"><img src="../assets/readme/gallery/house-styles.png" width="88%" alt="同一个 Suzuki 偶联按六种画法风格绘制：acs_jacs、nature_portfolio、baran_group、macmillan_group、science_aaas 和 glorius_group"></p>

<details>
<summary><b>28 种风格一览</b></summary>
<br>

**出版社、专利与教材**

| 风格 | 基础预设 | 画法特点 |
| --- | --- | --- |
| `nature_portfolio` | `nature` | Nature、Nat. Chem.：粗体编号与收率同行（`3a, 85%`），新键红色，底物用青色和蓝色 |
| `science_aaas` | `nature` | Science、Sci. Adv.：收率写在编号行，新键红色，引入的组分蓝色 |
| `wiley_angew` | `wiley` | Angew. Chem.、Chem. Eur. J.：粗体编号，试剂在箭头上、溶剂在箭头下，底物并排 |
| `rsc_journals` | `rsc` | Chem. Sci.、Chem. Commun.：粗体编号，收率写在编号后的括号里 |
| `cell_press_chem` | `wiley` | Chem、Chem Catalysis：粗体编号，收率在箭头下，分图用字母标注 |
| `openstax_chemistry` | `chemdraw_slide` | 教材插图：物种不编号，短的空心箭头，发生变化的原子用暗红色 |
| `uspto_patents` | `j_mol_mod` | 美国专利：黑色线条图，Times 字体标签，普通化合物编号，Markush 通式 |

**期刊**

| 风格 | 基础预设 | 画法特点 |
| --- | --- | --- |
| `acs_jacs` | `acs1996` | JACS、Org. Lett.、J. Org. Chem.：粗体编号，收率跟在编号后，底物用栗色和藏青色 |
| `org_lett` | `acs1996` | Org. Lett.：收率在产物编号下方，底物拓展网格，条件优化表 |
| `jmed_chem` | `acs1996` | J. Med. Chem.：每个箭头上方一个步骤字母，短箭头，SAR 表 |
| `acs_chem_biol` | `acs1996` | ACS Chem. Biol.：多分图，PROTAC 连接链用粉色，结构面板 |
| `jacs_au` | `acs1996` | JACS Au：概念图，光物理示意图，流动装置 |
| `oprd_process` | `acs1996` | Org. Process Res. Dev.：当量和体积，收率在箭头下，注明规模 |
| `jchem_educ` | `acs1996` | J. Chem. Educ.：教学用机理，归属面板，朴素的细箭头 |
| `mdpi_molecules` | `acs1996` | Molecules：新键粗体红色，引入的基团蓝色 |
| `beilstein_joc` | `nature` | Beilstein J. Org. Chem.：通式在上、产物网格在下，`2a: 69%` |
| `chemeurj` | `wiley` | Chem. Eur. J.：ChemDraw 调色板颜色，产物后衬灰色方框 |
| `dalton_transactions` | `rsc` | Dalton Trans.：金属前体写成化学式，杂原子按元素着色 |
| `natural_product_reports` | `rsc` | Nat. Prod. Rep.：箭头下方粗体收率，目标分子名称放在圆角框里 |
| `polymer_chemistry` | `rsc` | Polymer Chem.：重复单元加括号和下标 n，催化剂在箭头上方 |

**课题组**

| 风格 | 基础预设 | 画法特点 |
| --- | --- | --- |
| `baran_group` | `acs1996` | Baran（Scripps）：新键暗红色，大量使用缩写基团 |
| `macmillan_group` | `acs1996` | MacMillan（Princeton）：新键深蓝色，灰色高亮，`6, 76% yield`，不写加号 |
| `lipshutz_group` | `acs1996` | Lipshutz（UCSB）：收率在编号下方，表面活性剂和水写在箭头下 |
| `glorius_group` | `acs1996` | Glorius（Münster）：试剂片段分色，光催化概念图 |
| `houk_group` | `acs1996` | Houk（UCLA）：自由能曲线，过渡态面板，路径图 |
| `list_group` | `nature` | List（MPI Mülheim）：收率与 e.r. 叠放在产物下方，IDPi 催化剂 |
| `sarpong_group` | `nature` | Sarpong（Berkeley）：笼状多环用加粗的前方键，骨架编辑 |
| `studer_group` | `nature` | Studer（Münster）：转移的 H 和新键红色，比值跟在收率后 |

</details>

- **47 个文献复刻案例。** 47 张已发表的图按说明重画，并连同参考图、说明和原生渲染一起存档。每个 `CASE.md` 列出复现了什么，以及与原文的每一处差异；没有一个案例是完全一致的（[风格图库与复刻索引](../showcase/house-styles/gallery/README.md#literature-replicas)）。
- **依据都留着。** 每个风格目录保存它的 CC BY 依据图和来源 DOI，每份绘图报告都写明套用或跳过了哪些惯例及原因。这些风格是实测得到的惯例，不是出版社的官方模板，也不复制原图。
- **单张图的临时样式。** 说明里可以设置 `title`、`panel_label`、各物种的颜色、缩写、朝向、说明文字和方框，不必改动卡片。MCP 客户端通过 `chemdraw://style-guide/{name}` 读取卡片。
- **ChemDraw 的已知限制。** 左侧连接的缩写位置是对的，但 ChemDraw 会把其中一些按从左到右书写（`CO2Me` 而不是 `MeO2C`），执行 **Clean Up Structure** 后才会改过来。

<a id="从数据生成可持续修改的论文图"></a>

### 从 CSV / Excel 生成 SAR 图和底物拓展图

用 CSV 或 XLSX 表格（XLSX 需要 `publication` 功能组）加上可信的结构，生成底物拓展图和 SAR 面板。化合物编号把每个数值绑定到对应的 ChemDraw 对象，之后更新数据或替换结构时，你手工调整的版面和标注都会保留；匹配有歧义时生成冲突草稿，不会猜（[流程与示例](../skill/chemdraw/references/data-driven-figures.md)）。

<a id="acs1996-drawings"></a>

### 试卷与讲义插图：ACS Document 1996 格式

把图写成一份紧凑的 JSON 规格（带 `C10H21` 这类缩写节点的 SMILES、条件、箭头、粗体化合物编号和中文注释），得到可编辑的 ACS 1996 格式 CDXML 和原生 PNG：

```bash
python skill/chemdraw/scripts/cdx.py build skill/chemdraw/assets/acs1996/example.json example.cdxml --render
```

<p align="center"><img src="../skill/chemdraw/assets/acs1996/example.png" width="80%" alt="由 JSON 规格生成的 ACS Document 1996 反应图：带 C10H21 缩写的 α,β-不饱和酯经 H2 和 Pd/C 氢化"></p>

缩写仍是真正的 `GenericNickname` 节点，下标和连接方向都正确；中文用中文字体，拉丁字母、数字和符号保持 Arial（[ACS 1996 绘图指南](../skill/chemdraw/references/acs1996-drawings.md)）。

## <a id="复刻论文反应图"></a>📄 复刻论文反应图

从整张图出发，按八步进行，每一步都留下可以检查的东西：

<p align="center">
  <code>通读全图</code> → <code>裁剪结构</code> → <code>DECIMER</code> → <code>对齐朝向</code> → <code>并排核对</code> → <code>修正化学</code> → <code>组装版面</code> → <code>原生预览</code>
</p>

```text
用 ChemDraw Skill 复刻这张论文图。先通读整张反应路线，裁出每个完整结构，
取得 DECIMER 候选。保持原图朝向，查看真实的并排预览，只修正有问题的结构。
抄录反应条件，最后交付可编辑的 CDXML 和原生预览图。
```

<table>
  <tr>
    <td width="50%" align="center" valign="top"><img src="../skill/chemdraw/assets/paper-replica/nat-commun-ni-ereductive/reference.png" alt="已发表的 Nat. Commun. 反应式：1a 与 2a 在镍催化电还原条件下得到 3a"><br><sub>已发表的反应式（CC BY 4.0）</sub></td>
    <td width="50%" align="center" valign="top"><img src="../skill/chemdraw/assets/paper-replica/nat-commun-ni-ereductive/rendered.png" alt="同一反应式按 Nature Portfolio 画法风格由说明绘制并经 ChemDraw 渲染"><br><sub>由 <code>brief.json</code> 绘制，<code>"style": "nature_portfolio"</code></sub></td>
  </tr>
</table>

三张开放许可的反应式已完整重建，各带参考图、说明和原生渲染：

| 案例 | 画法风格 | 文件 |
| --- | --- | --- |
| 水相 Pd 催化胺化，*JACS Au* 2024 | `lipshutz_group` | [CASE.md](../skill/chemdraw/assets/paper-replica/jacs-au-pd-amination/CASE.md) |
| 用于酰胺偶联的 DPDTC 合成，*Chem. Sci.* 2023 | `rsc_journals` | [CASE.md](../skill/chemdraw/assets/paper-replica/chem-sci-amide-coupling/CASE.md) |
| Ni 催化电还原芳基化，*Nat. Commun.* 2025 | `nature_portfolio` | [CASE.md](../skill/chemdraw/assets/paper-replica/nat-commun-ni-ereductive/CASE.md) |

- **指南。** [图像重建指南](../skill/chemdraw/references/image-visual-review.md)、[任务模板](../skill/chemdraw/assets/paper-replica/task-template.json)、[完整示例](../skill/chemdraw/assets/paper-replica/example/CASE.md)，另有 47 张重画的图见[风格图库](../showcase/house-styles/gallery/README.md#literature-replicas)。
- **辅助工具。** 裁剪、遮罩和对比工具会保留区域与结果的对应关系；折叠链和桥环可按原图坐标描画；立体化学按原子序号明确修改并读回；最终的图按固定坐标组装。
- **哪些内容会离开本机。** 识别时只把你选中的裁剪图上传到 DECIMER 接口。`cdx.py decimer --preflight` 会先列出这些文件，离线模式下什么都不发送。
- **离线重建。** `python skill/chemdraw/scripts/cdx.py py skill/chemdraw/assets/paper-reconstructions/rebuild.py ./paper-figures-output` 可重建下文的两张复杂路线图，不必重新识别（[重建示例](../skill/chemdraw/assets/paper-reconstructions/README.md)）。

## <a id="反应计算器与化学报告"></a>🧮 反应计算器与化学报告

这些工具从你提供的结构（SMILES、MOL/SDF 或 CDXML）出发。精确的化学计量在桌面版 ChemDraw 里算；其余的用 RDKit，在任何系统上都能运行。所有工具都不覆盖已有文件。

| 你想要 | 工具 | 你得到 |
| --- | --- | --- |
| 每种试剂和溶剂该称多少 | `cdx.py calc`、`stoichiometry_grid` | 反应式下方的 ChemDraw 化学计量表，以及表中数字的 JSON |
| 多个反应的 SI 物料表 | `si_materials_tables` | Markdown、CSV、可打印 HTML 或 JSON，最多 100 个反应 |
| HRMS 与表征文字 | `cdx.py report --hrms`、`hrms_line`、`characterization_text` | `HRMS (ESI) m/z calcd for ...` 和按 ACS 顺序排列的文段 |
| 路线的总收率和 PMI | `route_summary` | 线性或汇聚路线的一张汇总表 |
| 哪个原子变成了哪个 | `cdx.py report --map`、`map_reaction_atoms` | 原子映射、键的变化、反应中心 SMARTS、反应类型 |
| 分子式、质量、加合离子、logP | `cdx.py report`、`molecule_report` | 一张性质表 |
| 反应是否配平 | `cdx.py report --balance`、`check_reaction_balance` | 缺少的副产物和建议的系数 |
| 文件里的每个结构 | `cdx.py inspect`、`export_structures` | 结构、分子式、分子量、路线拓扑、SMILES、InChI、CSV 或 SDF |

```bash
python <skill>/scripts/cdx.py calc "OCc1ccccc1.CC(=O)Cl>CCN(CC)CC.ClCCl>CC(=O)OCc1ccccc1"
```

<p align="center">
  <img src="../assets/readme/gallery/stoichiometry-grid.png" width="80%" alt="苄醇乙酰化反应下方的 ChemDraw 化学计量表，1.08 g 苄醇为限量反应物">
</p>

- **ChemDraw 自己的计量表。** `cdx.py calc` 对反应 SMILES 或 `.cdxml` 执行 **Structure &gt; Analyze Stoichiometry**，并写出新文件；你已打开的文档不受影响（菜单命令需要窗口，所以 ChemDraw 窗口会短暂出现）。修改任一质量、体积或当量，ChemDraw 会重算其余各项。
- **数字是读回来的，不是另算的。** `cdx.py calc --read reaction-stoichiometry.cdxml` 把每一行读成 JSON，装没装 ChemDraw 都能用，所以 Agent 引用的是 ChemDraw 的数字。
- **没有 ChemDraw 时。** `si_materials_tables` 可计算最多 100 个反应，给出摩尔浓度、原子经济性和过程质量强度（PMI；E 因子 = PMI − 1）。
- **138 种试剂的安全提示。** `reagent_safety` 附上 GHS 象形图、H 说明、沸点和闪点，以及结构警示（叠氮、过氧化物、有机锂、酰氯、氢化物）。表里没有的化学品显示 `"not listed"`，绝不显示 `"safe"`；以供应商的 SDS 为准。
- **表征文字。** `characterization_text` 用你给的数字为每个化合物写一段按 ACS 顺序排列的文字；1H 总积分或 13C 信号数与结构对不上时给出警告。它从不改动你的峰。
- **原子映射。** `map_reaction_atoms` 内置子结构映射，原子来源有歧义时会标出来，不会猜。`cdx.py install-mappers` 可加装 RXNMapper 和 LocalMapper，`compare: true` 会运行所有已装的映射器。由映射可得到反应中心 SMARTS、19 种反应类型之一，或把映射编号写到路线图的副本上。
- **路线汇总。** `route_summary` 从最终需求量反推线性或汇聚路线，报告最长线性序列收率和累计 PMI。缺少输入时返回 `null` 并给出警告。

输入与规则见[化学报告指南](../skill/chemdraw/references/chemistry-reports.md)。

## <a id="主打案例"></a>⭐ 主打案例

真实的论文图和实验数据。每个案例都有原生预览、与参考图的对比和可编辑的下载文件。

<a id="stereo-reconstruction-demo"></a>

### 20 个结构：修复跨软件立体信息不一致

![在 ChemDraw 中重建的含二十个结构的合成路线](../toolkit/assets/readme/stereo-reconstruction/native.png)

照原图逐笔画出时，20 个结构里有 16 个被 ChemScript 和 RDKit 读成不同的立体化学。保存的修订版让两者在全部 20 个结构上一致，同时保持核对过的分子不变。之后只改三处文字时，原生调用从 8 次降到 2 次，因为核对过的结构有缓存。X 射线图片裁自原论文，不在本仓库许可范围内。

[可编辑 CDXML](../toolkit/assets/readme/stereo-reconstruction/reconstruction.cdxml), [失败分析、流程与版权](../toolkit/assets/readme/stereo-reconstruction/CASE.md), [逐化合物的依据](../toolkit/assets/readme/stereo-reconstruction/verification.json), [增量修改的耗时](../toolkit/assets/readme/stereo-reconstruction/incremental-verification.json)

<a id="paper-scheme-demo"></a>

### 论文反应路线

![论文原图，含化合物 13a、14、15、16 以及 17a/17b 的共用画法](../assets/readme/paper-replica/original.png)

![可编辑的 ChemDraw 重建，保留原图的朝向、条件和化合物编号](../assets/readme/paper-replica/replica.png)

上图是已发表的反应路线，下图是由 ChemDraw 保存的重建结果。从保存的 CDXML 读回的五个结构与参考结构一致，17a/17b 共用的波浪键按原图保留。

[可编辑 CDXML](../assets/readme/paper-replica/replica.cdxml), [逐结构对比](../assets/readme/paper-replica/structure-comparison.png), [来源与核对](../assets/readme/paper-replica/provenance.json)

<a id="mechanism-demo"></a>

### Sceptrin 反应机理

![ChemDraw 原生重建，含八个结构、电子箭头和反应条件](../assets/readme/mechanism/native.png)

八个带编号的结构和六个氯离子，经过 ChemDraw 真实的 CDXML → CDX → CDXML 保存循环后，原子、立体化学和形式电荷都保持不变。R 基与原图一样保留为通用取代基。

[可编辑 CDXML](../assets/readme/mechanism/mechanism.cdxml), [原生 CDX](../assets/readme/mechanism/mechanism.cdx), [论文原图节选](../assets/readme/mechanism/reference.png), [并排对比](../assets/readme/mechanism/comparison.png), [核对详情](../assets/readme/mechanism/provenance.json)

<a id="markush-demo"></a>

### 专利 Markush 通式

![专利 Markush 附图（左）与 ChemDraw 原生重建（右）](../assets/readme/markush/comparison.png)

`cdx.py markush` 从专利附图和权利要求文字重建通式：R 基与连接基、可变环、位置可变的多中心键和重复数。Agent 负责抄录标签、检查读回的图像并对应权利要求条款；几何、CDXML 以及 CXSMILES 和 V3000 的导出由确定性的代码完成。本例的输出与手写的参考结构逐原子一致。

[可编辑 CDXML](../assets/readme/markush/markush.cdxml), [Markush 规格](../assets/readme/markush/markush.json), [CXSMILES](../assets/readme/markush/markush.cxsmiles), [V3000 molfile](../assets/readme/markush/markush.mol), [核对与局限](../assets/readme/markush/provenance.json), [流程](../skill/chemdraw/references/markush.md)

<a id="scientific-drawings-demo"></a>

### 原生科研绘图

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="../assets/readme/scientific/tlc.png" alt="原生 TLC" height="280"><br>
      <b>TLC 板</b><br><sub>可编辑的薄层板、点样道和斑点对象，带 Rf 值, <a href="../assets/readme/scientific/tlc.cdxml">CDXML</a></sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="../assets/readme/scientific/apparatus.png" alt="原生装置图" height="280"><br>
      <b>实验装置</b><br><sub>用 ChemDraw 自带模板组装, <a href="../assets/readme/scientific/apparatus.cdxml">CDXML</a></sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="../assets/readme/scientific/nmr.png" alt="实测核磁"><br>
      <b>实测核磁</b><br><sub>真实的一维处理数据，含寻峰和积分, <a href="../assets/readme/scientific/nmr.cdxml">CDXML</a></sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="../assets/readme/scientific/kinetics.png" alt="模拟的反应动力学"><br>
      <b>反应动力学</b><br><sub>模拟的一级衰减，画成可编辑的曲线, <a href="../assets/readme/scientific/kinetics.cdxml">CDXML</a></sub>
    </td>
  </tr>
</table>

[运行这些示例](../skill/chemdraw/references/scientific-workflows.md), [数据与模板来源](../assets/readme/scientific/provenance.json)

<a id="complex-synthesis-demo"></a>

### 复杂合成：101–112 与 113–122

![复杂合成：101–112](../assets/readme/synthesis-101-112/reconstructed.png)

![复杂合成：113–122](../assets/readme/synthesis-113-122/reconstructed.png)

两张完整的路线图，结构都可编辑。每个化合物编号、反应条件和机理箭头都在，原生保存后连接关系、电荷、同位素和烯烃构型保持不变。[原子级对比](../skill/chemdraw/assets/paper-reconstructions/stereochemistry-check.json)记录了各组分的哈希和原子映射。

101–112：[可编辑 CDXML](../assets/readme/synthesis-101-112/figure.cdxml), [与原图对比](../assets/readme/synthesis-101-112/comparison-full.png), [核对详情](../assets/readme/synthesis-101-112/provenance.json)<br>
113–122：[可编辑 CDXML](../assets/readme/synthesis-113-122/figure.cdxml), [与原图对比](../assets/readme/synthesis-113-122/comparison-full.png), [核对详情](../assets/readme/synthesis-113-122/provenance.json)

## <a id="预测与分析引擎"></a>🔮 预测与分析引擎

十五个按需安装的引擎，用来识别结构图像、从 PDF 里切出结构，以及预测逆合成路线、产物、反应条件和 1H/13C 化学位移。

- **你同意之前什么都不下载。** 每个引擎装在自己的环境里。`cdx.py engines --recommend NEED` 显示一项任务需要什么，`CHEMDRAW_ENGINE_HOME` 可把存储位置换到别的磁盘。
- **本地运行，结果有标注。** 只有 `decimer-api` 会把图片发到网络；14 个本地引擎装好后离线运行。每条输出都标明是模型预测，引擎之间不一致时并排列出，绝不合并。

### 十五个引擎一览

<details>
<summary>比较引擎的安装大小、许可与 GPU 支持</summary>

| 引擎 | 用途 | 磁盘 | 许可 | GPU |
| --- | --- | --- | --- | --- |
| `decimer-api` | 图像转结构，远程服务 | 无 | MIT | 否 |
| `decimer-local` | 同一模型在本机运行 | 2.4 GB | MIT | 否（CPU） |
| `molscribe` | 图像转结构 | 4.7 GB | MIT | 是 |
| `molnextr` | 图像转结构 | 4.8 GB | Apache-2.0 | 是 |
| `molparser` | 图像转结构，支持 Markush | 3.4 GB | 权重仅限非商业 | 是 |
| `molvec` | 图像转结构，基于规则 | 2 MB | Apache-2.0 | 否（Java） |
| `decimer-segmentation` | 在页面上找出结构 | 2.1 GB | MIT | 否 |
| `aizynthfinder` | 逆合成，多步路线 | 1.7 GB | MIT | 否 |
| `synplanner` | 逆合成，多步路线 | 4.8 GB | MIT | 是 |
| `reactiont5-forward` | 产物预测 | 3.9 GB | MIT | 是 |
| `reactiont5-retro` | 单步逆合成 | 3.9 GB | MIT | 是 |
| `retrochimera` | 单步逆合成与多步路线 | 8.5 GB | 仅限科研 | 是 |
| `magnet` | 1H 与 13C 化学位移 | 5.4 GB | MIT | 是 |
| `nmrnet-pp` | 1H 与 13C 化学位移，第二个模型 | 4.5 GB | 代码 MIT，权重 CC BY 4.0 | 是 |
| `reacon` | 催化剂、溶剂和试剂组合 | 3.6 GB | 作者未声明许可 | 是 |

</details>

大小按 Windows 加 CUDA 版 PyTorch 计；CPU 安装更小（[完整注册表](../skill/chemdraw/references/engines.md)）。下面的案例在一台 Windows 笔记本（RTX 5090）上运行，对照核对过的结构、实验记录或实测谱图，没做对的全部保留（[结果与来源](../assets/readme/engines/provenance.json)）。耗时包含模型加载；`--accel on` 会保留一个常驻进程，重复调用 `predict products` 的耗时由 13.7 s 降到 0.6 s。

<details>
<summary><b>结构图像与 PDF</b></summary>
<br>

> **你这样说：**“用所有本地引擎识别这个结构，告诉我它们哪里不一致。”, “把这份 PDF 里的结构都找出来并识别。”

从一张已发表反应式裁出的三张图（化合物 13a、16 和 17，其中 R 和 SiMe<sub>2</sub>Ph 画成缩写），加上一张干净的伊马替尼 ChemDraw 图，交给六个引擎识别。读出的连接关系与核对过的结构相同就算对，R 和 X 按通配符处理；立体化学不计分。

<table>
  <tr>
    <td align="center" valign="bottom"><img src="../assets/readme/engines/ocsr/imatinib.png" height="110" alt="在 ChemDraw 中画的伊马替尼"><br><sub>伊马替尼</sub></td>
    <td align="center" valign="bottom"><img src="../assets/readme/engines/ocsr/13a.png" height="110" alt="从已发表反应式裁出的化合物 13a"><br><sub>13a</sub></td>
    <td align="center" valign="bottom"><img src="../assets/readme/engines/ocsr/16.png" height="110" alt="从已发表反应式裁出的化合物 16"><br><sub>16</sub></td>
    <td align="center" valign="bottom"><img src="../assets/readme/engines/ocsr/17.png" height="110" alt="从已发表反应式裁出的化合物 17"><br><sub>17</sub></td>
  </tr>
</table>

| 图像 | MolScribe | MolNexTR | MolParser | MolVec | DECIMER（远程） | DECIMER（本地） |
| --- | --- | --- | --- | --- | --- | --- |
| 伊马替尼，干净的图 | 对 | 对 | 对 | 对 | 对 | 对 |
| 13a，含 R 和 SiMe<sub>2</sub>Ph | 错（硅基丢失，多出碎片） | 对 | 对 | 错（R 读成 P） | 错（环上出现 Hg） | 错（环上出现 Hg，多出碎片） |
| 16，含 X 缩写 | 错（X 丢失，多一个 C） | 错（X 丢失） | SMILES 无效 | 错（CH<sub>2</sub>X 读成乙基） | 错（环上甲基读成 NHMe） | 错（环上甲基读成 NHMe） |
| 17，桥环笼状结构 | SMILES 无效 | 对（带了一个 <sup>14</sup>C 标记） | SMILES 无效 | 错 | 对 | 对 |
| **正确数** | 4 个中 1 个 | 4 个中 3 个 | 4 个中 2 个 | 4 个中 1 个 | 4 个中 2 个 | 4 个中 2 个 |
| 每张图耗时 | 17 s | 19 s | 15 s | 3 s | 4 s（网络） | 57 s（CPU） |

两个独立模型结果一致是有用的线索：13a 上 MolNexTR 和 MolParser 一致且正确，17 上 MolNexTR 和 DECIMER 一致且正确。16 上六个引擎全错，也没有两个模型一致，这就说明该自己看图了。`decimer-local` 用同一套 DECIMER V2 权重在 CPU 上运行，每张图的结果都与远程服务相同。

<img src="../assets/readme/engines/pdf/contact-sheet.png" width="320" align="right" alt="对照表：从 PDF 切出的每个片段旁边是 MolScribe 和 MolVec 读出的结果">

一份两页的 PDF 先经 DECIMER Segmentation 切分，再把每张裁剪图交给 MolScribe 和 MolVec。第 1 页的 5 个结构切出 5 张图，只有 1 张被两个引擎都读对；其余的丢了缩写基团。第 2 页切出 9 张图，其中 5 张两个引擎都没读出来。对照表把每张裁剪图和各引擎读出的结果放在一起，这些错误就是这样发现的。整个过程处理 14 张图，耗时 418 s。

**安装：** `ocsr-standard`（MolScribe 和 MolVec，4.7 GB）、`ocsr-full`（再加 MolNexTR 和 MolParser，12.9 GB）、`pdf`（切分器、MolScribe、MolVec，6.8 GB）。MolParser 的权重仅限非商业使用。MolVec 需要 Java。[详情](../skill/chemdraw/references/engines.md#reading-a-structure-image)

</details>

<details>
<summary><b>逆合成路线、产物与反应条件</b></summary>
<br>

> **你这样说：**“用本地逆合成引擎找这个目标分子的前体，并把路线画出来。”, “这个反应得到什么产物，在什么条件下进行？”

实验记录本里的两步反应（[KL-CC-001 和 KL-CC-002](../toolkit/samples/KL-CC-002/scheme.png)：Pd 催化胺化，然后丁基锂烷基化）和已发表的伊马替尼酰胺键断开，都有已知答案可以对照。

| 逆合成 | AiZynthFinder | RetroChimera | ReactionT5（逆向） | SynPlanner |
| --- | --- | --- | --- | --- |
| KL-CC-001，记录为 4-溴噻吩并[2,3-d]嘧啶 + 吗啉 | 记录的组合排第 2；第 1 是 4-氯类似物 | 氯类似物排第 1，记录的组合不在前 5 | 未命中（2,4-二氯化合物，还混入一个膦） | 记录的组合在第 4 条路线；第 1 条是氯类似物 |
| 伊马替尼，酰胺 + 苯胺 | 第 2（酸）和第 3（酰氯） | 第 1（酰氯） | 未命中 | 未搜索：目标分子在它的原料库里 |
| KL-CC-002，记录的两步路线 | 未命中 | 未命中 | 未命中 | 未命中 |
| 耗时 | 18 至 34 s | 99 至 155 s | 15 至 19 s | 44 至 76 s |

没有一个引擎给出 KL-CC-002 记录的最后一步。下面三条排名第一的路线按预测原样画出，绘图工具的配平检查标出了每条路线缺少的副产物。

<table>
  <tr>
    <td width="33%" align="center" valign="top"><img src="../assets/readme/engines/retro/route-aizynthfinder.png" alt="AiZynthFinder 给出的 KL-CC-002 首选路线"><br><sub>AiZynthFinder</sub></td>
    <td width="33%" align="center" valign="top"><img src="../assets/readme/engines/retro/route-synplanner.png" alt="SynPlanner 给出的 KL-CC-002 首选路线"><br><sub>SynPlanner</sub></td>
    <td width="33%" align="center" valign="top"><img src="../assets/readme/engines/retro/route-retrochimera.png" alt="RetroChimera 给出的 KL-CC-002 首选路线"><br><sub>RetroChimera</sub></td>
  </tr>
</table>

**产物。** ReactionT5（正向）对三个反应都把记录的产物排在第 1（11 至 16 s）；排在后面的结果里有脱氢吗啉和把 S 换成 O 的呋喃。**条件。** Reacon 三个都没对：胺化给出叠氮化钠和 THF，烷基化给出氢化钠和 DMF（记录为 n-BuLi、THF），伊马替尼酰胺化首选二氯甲烷。它只返回催化剂、溶剂和试剂的组合，不给温度、时间和用量。

<img src="../assets/readme/engines/forward/products.png" alt="记录的两步反应，画上 ReactionT5 排在第 1 的预测产物以及记录的条件和收率">

**安装：** `retro`（AiZynthFinder，1.7 GB）、`products`（3.9 GB）、`conditions`（Reacon，3.6 GB）；SynPlanner 和 ReactionT5 逆向按名称安装；`retro-chimera`（8.5 GB，需要约 14 GB 可用内存）。RetroChimera 仅限科研使用；Reacon 的作者没有声明许可，所以只在你要求时才从他们的仓库下载。[详情](../skill/chemdraw/references/engines.md#predictions)

</details>

<details>
<summary><b>核磁化学位移与实测谱对比</b></summary>
<br>

> **你这样说：**“用两个核磁模型预测咖啡因的 1H 和 13C 化学位移，并与实测谱图对比。”

下图把 BMRB 的咖啡因处理谱（D<sub>2</sub>O，`bmse000206`）画成可编辑的 ChemDraw 曲线，每个预测位移画成一条线，实测峰画成刻度。

<img src="../assets/readme/engines/nmr/caffeine/comparison.png" alt="咖啡因的 1H 和 13C 谱图，标出 MagNET 和 NMRNet++ 的预测值">

两个引擎还在 `nmrshiftdb2` 的 20 个已归属分子上运行，这些分子都有成对的 <sup>1</sup>H 和 <sup>13</sup>C 谱（215 组 <sup>1</sup>H、323 组 <sup>13</sup>C；不计可交换质子）。数值是逐分子的平均绝对误差，单位 ppm。

| 子集 | 分子数 | MagNET <sup>1</sup>H | NMRNet++ <sup>1</sup>H | MagNET <sup>13</sup>C | NMRNet++ <sup>13</sup>C |
| --- | --- | --- | --- | --- | --- |
| **全部** | 20 | **0.21**（最大 1.08） | **0.11**（最大 0.84） | **2.89**（最大 15.90） | **1.14**（最大 10.37） |
| CDCl<sub>3</sub> | 13 | 0.19 | 0.10 | 3.11 | 1.10 |
| DMSO-<i>d</i><sub>6</sub> | 7 | 0.26 | 0.13 | 2.48 | 1.22 |

**两列数字要分开看。** MagNET 只用计算得到的屏蔽常数训练，所以它的误差是在实验数据上的真实检验。这 20 条记录都来自 `nmrshiftdb2`，而它是 NMRNet++ 训练语料的一部分，所以 NMRNet++ 的数字是语料内的上限。在 GPU 上每个分子约需 30 s。预测值绝不会写进实验表征文字。

**安装：** `nmr`（MagNET，5.4 GB）和 `nmr-pp`（NMRNet++，4.5 GB；权重为 CC BY 4.0，不接受溶剂参数）。[全部 20 个分子的逐分子结果](../assets/readme/engines/nmr/benchmark20.json), [咖啡因图与数据](../assets/readme/engines/nmr/caffeine/)

</details>

<details>
<summary><b>LCMS 孔板报告</b></summary>
<br>

> **你这样说：**“把这份 OpenLynx 报告和孔板布局对一下，告诉我哪些孔里有预期产物。”

不需要任何引擎。PyParse 示例数据集（Apache-2.0）里的 24 孔 Waters 报告和孔板布局用 11 s 解析完，24 个孔全部找到预期产物：21 个是 [M+H]<sup>+</sup>，两个 Boc 保护的哌嗪是 [M+H−C<sub>4</sub>H<sub>8</sub>]<sup>+</sup> 碎片，一个羧酸是 [M−H]<sup>−</sup>。

<img src="../assets/readme/engines/lcms/panel/page-001.png" alt="孔板中的四个孔，列出预期质量、找到的离子、保留时间、纯度和 PyParse 的数值">

有 23 个孔的保留时间和纯度与 PyParse 自己的输出相差不超过 0.01。剩下的 B6 孔，toolkit 取带完整 [M+H]<sup>+</sup> 的峰（92.9%），PyParse 取碎片峰（7.1%）；规则见 [match_plate.py](../assets/readme/engines/lcms/match_plate.py)。LCMS 工具还能读取 OpenLynx `.rpt`、Waters PDF 和 `.raw` 目录、Shimadzu `.daml`、Agilent `report.txt` 以及 `mzML`/`mzXML`，核对 Cl/Br 的 `M+2` 同位素峰形，并跟踪内标比值随时间的变化。

</details>

## <a id="平台支持"></a>💻 平台支持

可移植的部分（CDXML 生成与编辑、RDKit 核对、命令行和 MCP）在 Windows、macOS 和 Linux 上都能运行。原生 ChemDraw 在 Windows 上通过 COM 驱动，在 macOS 上通过 AppleScript 驱动，工具和输出相同。

| 能力 | Windows | macOS | Linux |
| --- | :---: | :---: | :---: |
| CDXML、RDKit、命令行和 MCP 工作流 | ✅ | ✅ | ✅ |
| ChemDraw 原生渲染、转换和清理 | ✅ <sub>已激活的安装</sub> | ✅ <sub>ChemDraw for macOS</sub> | — |
| ChemScript 操作（名称、分子式、清理、子结构） | ✅ <sub>兼容的 SDK</sub> | ✅ <sub>ChemDraw + OPSIN + RDKit</sub> | — |
| 直接调用 ChemScript SDK 的程序 | ✅ <sub>兼容的 SDK</sub> | ✅ <sub>模拟的核心接口</sub> | — |
| 可编辑的 Office ChemDraw 对象 | ✅ <sub>桌面版 Office</sub> | ✅ <sub>矢量预览，`cdx.py office-edit`</sub> | — |
| Office 文件的 PDF 预览 | ✅ <sub>桌面版 Office</sub> | ✅ <sub>已激活的 Microsoft 365</sub> | — |

<sub>✅ 支持，— 不支持（没有对应的接口）</sub>

ChemDraw、Microsoft Office、ChemScript 和 DECIMER 模型权重都不随本项目分发。[安装指南](guide.zh-cn.md#首次安装)说明安装选项、手动建运行时和诊断方法；macOS 上的差别（自动化权限、隐藏的 ChemDraw 实例、字体替换、矢量预览和 ChemScript 模拟）见[运行说明](../skill/chemdraw/references/operations.md#macos)。

<details>
<summary><b>各项目标需要什么</b></summary>
<br>

| 目标 | 在核心配置之外还需要 |
| --- | --- |
| 创建和编辑 CDXML | 任何能运行命令行的 Agent、64 位 Python 3.10–3.13 和内置的 toolkit 运行时（由 `scripts/install.py --runtime` 从 `toolkit/` 构建） |
| 原生 PNG、CDX 或 ChemDraw 清理 | 有许可且已激活的桌面版 ChemDraw：Windows 上用 COM 自动化，macOS 上用 ChemDraw for macOS 并授予自动化权限 |
| 分子比较或 ChemScript SDK 调用 | 相似度用 RDKit；精确核对和直接调用 SDK 的程序需要 Windows 上兼容的 ChemScript DLL（macOS 上由 ChemDraw、OPSIN 和 RDKit 代为完成） |
| 可编辑的 Word 或 PowerPoint 对象 | 用桌面版 ChemDraw 生成；PDF 预览需要桌面版 Word 或 PowerPoint（macOS 上需已激活） |
| 本地结构识别 | DECIMER 模型权重及其依赖 |
| 更多结构识别引擎和预测 | `cdx.py engines --recommend NEED`，你同意后再执行 `cdx.py install-engines --bundle NAME`；每个引擎 2 MB 到 8.5 GB，可用 `remove-engines` 卸载（[引擎](../skill/chemdraw/references/engines.md)） |
| 远程访问 ChemDraw 工作站 | 一台 Windows 主机、带认证的 HTTP 配置和加密的网络通道 |

</details>

**macOS 方面需要帮助。** macOS 路径在 ChemDraw 26.0、macOS 26.6 和 Apple 芯片上测试过。欢迎反馈这些情况：Intel Mac 和其他 ChemDraw 版本，通过 Microsoft 365 for macOS 生成 PDF 预览，以及已模拟的 `StructureData`、`ReactionData` 和 `LargestCommonSubstructure` 之外的 ChemScript SDK 成员。请提交有针对性的 issue 或 pull request，写明 macOS 版本、芯片、ChemDraw 版本号、权限提示、命令输出和一个最小复现文件；不要提交受版权保护的论文、凭据或需要许可的 ChemDraw 资源（[贡献指南](../.github/contributing.md)）。

## <a id="测试与安全"></a>🔒 测试与安全

- **持续检查。** 每个 pull request、合并和发版都会运行 `validate.yml`：分发规则，Windows（Python 3.13）和 Linux（Python 3.12）上的 toolkit 测试，Windows 上的 Skill 测试，以及对安装后 wheel 的冒烟测试。原生 ChemDraw、ChemScript 和 Office 自动化在一台有许可的 Windows 工作站和 macOS 26.6（Apple 芯片，ChemDraw 26.0）上检查，不在 CI 里。
- **不覆盖文件。** 工具写到新路径；除非你明确要求，否则遇到已有文件就拒绝。
- **联网都是明示的。** `cdx.py decimer` 只上传你选中的裁剪图。化学计量、报告和原子映射都在本地运行，`CHEMDRAW_OFFLINE=1` 会关闭名称解析对 PubChem 的回退查询。
- **引擎相互隔离。** 可选引擎装在各自的环境里离线运行，下载内容按哈希固定，每条输出都标明是预测。
- **远程 HTTP 需要认证。** 需要 bearer token、主机白名单，以及加密隧道或 HTTPS 代理（[安全策略](../.github/SECURITY.md)）。

## <a id="常见问题"></a>❓ 常见问题

<details>
<summary><b>哪些 Agent 能用？必须有 ChemDraw 或 MCP 吗？</b></summary>
<br>

任何能读 `SKILL.md` 并运行命令行的 Agent 都可以通过 `cdx.py` 使用，包括 Claude Code、Codex、Gemini CLI、GitHub Copilot、Cursor 和 OpenCode。MCP 是可选的。桌面版 ChemDraw 也是可选的：没有它仍然可以构建、编辑和核对 `.cdxml`，识别结构，运行批量计算；有了它还能做原生 PNG 渲染、`.cdx`、化学计量表和 Office 对象。见 [Agent 集成](../skill/chemdraw/references/agent-integration.md)。

</details>

<details>
<summary><b>它会编造 SMILES、反应条件或反应机理吗？</b></summary>
<br>

不会。名称通过核对过的试剂表、PubChem、OPSIN 或 ChemScript 解析，解析不出的名称会让运行停下。你没给的条件保持空白。机理只画你列出的电子转移；箭头起点没有孤对电子、电荷或自由基时会标出来。

</details>

<details>
<summary><b>这些画法风格是期刊的官方模板吗？</b></summary>
<br>

不是。28 种画法风格是从开放许可的图里量出来的惯例，叠加在 16 个 ChemDraw 预设之上，不复制原图。`cdx.py styles` 列出全部风格，每张卡片都附有依据。见[期刊与课题组画法风格](#期刊与课题组画法风格)。

</details>

<details>
<summary><b>安全提示和引擎的结果能信到什么程度？</b></summary>
<br>

`reagent_safety` 是针对 138 种常用试剂的实验台提示，外加结构警示。表里没有的化合物显示 `"not listed"`，绝不显示 `"safe"`，以供应商的 SDS 为准。[15 个可选引擎](#十五个引擎一览)给出的是候选结果：独立模型之间一致是线索，不一致就要人工核对。请遵守上游的许可（`molparser` 仅限非商业，`retrochimera` 仅限科研，`reacon` 未声明许可）。

</details>

## <a id="升级到-080"></a>⬆️ 升级到 0.8.0

- **MCP 服务默认列出 26 个工具**（`standard` 配置），不再是全部 71 个。用 `--profile full` 启动服务或设置 `CHEMDRAW_MCP_PROFILE=full` 可得到其余工具；`cdx.py call` 在两种配置下都能调用每个工具。
- **返回结果统一成一种结构。** 只有工具执行完成且检查通过时 `ok` 才为 true；失败时带有 `error`，其中有 `code`、`message` 和 `hint`；没通过化学检查的结果放在 `rejected_result` 里返回。`cdx.py` 的退出码与 `ok` 一致。
- **名称按固定顺序解析。** 只有二级缩写表认识的名称会标为低可信或未解析。每个结果都报告 `source_tier`、`components` 和未指定的立体中心。
- **去掉了一种布局。** `render_scheme` 不再接受 `numbered-parallel`。
- **安装后的 Skill 约 2 MB。** 风格图库及其依据移到了 `showcase/house-styles/`；ChemDraw 的成员列表改用 `cdx.py catalog LAYER NAME` 读取。
