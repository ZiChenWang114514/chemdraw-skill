<a id="top"></a>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <img src="./assets/readme/hero.svg" width="100%" alt="ChemDraw Skill 把自然语言描述、数据表格或文献截图变成原生可编辑的 ChemDraw CDXML 与 CDX 文件，支持 28 种期刊与课题组画法风格，并由 RDKit 与 ChemScript 读回核对。">
  </picture>
</p>

## <a id="快速开始"></a>🚀 快速开始

👉 **把这一行贴给你的 Agent。** 几分钟内它会装好 Skill 和运行时，自检本机，再把结果告诉你。

```text
按 https://zichenwang114514.github.io/chemdraw-skill/install.md 安装 ChemDraw Skill
```

<!-- prerequisites -->
<details>
<summary>📋 <b>前提与可选参数</b>（64 位 Python 3.10 至 3.13，约 760 MB 磁盘，桌面版 ChemDraw 可选）</summary>
<br>

| 项目 | 说明 |
| --- | --- |
| **桌面版 ChemDraw**（可选） | Windows 或 macOS 上已激活的 ChemDraw 提供原生 300 dpi PNG 渲染、`.cdx` 转换、可交互的化学计量表和 Word/PowerPoint 对象。没有它，Skill 仍可在 Windows、macOS 和 Linux 上构建、编辑、识别和核对 `.cdxml` 文件，并运行批量计算（[没有 ChemDraw 时的差别](skill/chemdraw/references/operations.md#no-chemdraw-on-this-host)）。 |
| **运行时与磁盘** | 一个共享虚拟环境，约 760 MB，使用 64 位 Python 3.10 至 3.13。只写 `--extras` 安装最小核心；`--extras publication office` 安装指定的功能组。 |
| **可选参数** | `--opsin` 增加离线的 IUPAC 名称转结构（Windows 首次使用时自动获取 Java；macOS 和 Linux 需自行安装 Java）。`--mapping` 把 RXNMapper 和 LocalMapper 装进各自独立的环境。`image` 功能组的文字识别使用 Tesseract。 |
| **离线冒烟测试** | `cdx.py py $HOME/.claude/skills/chemdraw/scripts/smoke_all_tools.py --output-dir NEW_DIR` 在本机把每个工具调用一次（加 `--network` 连同联网接口一起测）。 |

</details>

💬 **然后让它画图。** 把下面任意一段贴给你的 Agent。

```text
用 ChemDraw Skill 画水杨酸 + Ac2O -> 阿司匹林（H2SO4 催化，室温，2 h，85%），用 acs_jacs 风格，输出可编辑的 CDXML 并渲染 300 dpi PNG。
```

```text
用 ChemDraw Skill 把 ./scheme.png 复刻成可编辑的 CDXML，保持原图朝向，逐个结构并排核对，并渲染原生预览图。
```

```text
用 ChemDraw Skill 对 "OCc1ccccc1.CC(=O)Cl>CCN(CC)CC.ClCCl>CC(=O)OCc1ccccc1" 运行 ChemDraw 的化学计量表，并把用量读回为 JSON。
```

⌨️ 手边没有 Agent？同一个入口也能在终端里直接用：

```bash
python $HOME/.claude/skills/chemdraw/scripts/cdx.py resolve aspirin Cs2CO3 --offline   # 不需要 ChemDraw
python $HOME/.claude/skills/chemdraw/scripts/cdx.py draw --name aspirin aspirin.cdxml --style acs_jacs --render
python $HOME/.claude/skills/chemdraw/scripts/cdx.py inspect aspirin.cdxml
python $HOME/.claude/skills/chemdraw/scripts/cdx.py report "OCc1ccccc1.CC(=O)Cl>>CC(=O)OCc1ccccc1" --balance
python $HOME/.claude/skills/chemdraw/scripts/cdx.py calc "OCc1ccccc1.CC(=O)Cl>>CC(=O)OCc1ccccc1"
```

<details>
<summary>🛠️ <b>手动安装、其他 Agent、项目级安装、插件包与 MCP</b></summary>
<br>

**手动安装。** 步骤与 [Agent 安装指南](docs/install.md) 相同。安装脚本可用 Python 3.9+ 运行，会自己找到 64 位 Python 3.10 至 3.13 来建运行时。

```bash
git clone https://github.com/ZiChenWang114514/chemdraw-skill.git
cd chemdraw-skill
python scripts/install.py --agent claude agents --runtime --apply
```

去掉 `--apply` 可先预览安装位置。如果机器上只有 Python 3.14+，请安装 3.12（例如 `uv python install 3.12`），或用 `--python <解释器>` 指定。

doctor 会报告桌面版 ChemDraw、Office、Python 功能组和已安装的引擎。

```bash
python $HOME/.claude/skills/chemdraw/scripts/cdx.py doctor
```

| `--agent` | Skill 目录 | 由谁读取 |
| --- | --- | --- |
| `claude` | `~/.claude/skills/` | Claude Code（GitHub Copilot 和 OpenCode 也会读取） |
| `agents` | `~/.agents/skills/` | 通用的 Agent Skills 目录：Codex、Gemini CLI、GitHub Copilot、Cursor、OpenCode 等 |
| `gemini`、`copilot`、`cursor`、`opencode`、`kimi`、`pi` | 各 Agent 自己的目录 | 希望每个客户端各装一份时使用 |
| `codex`、`zcode`、`dsh`、`qoder`、`codebuddy`、`lingma`、`comate`、`bailian`、`qwen`、`trae`、`windsurf`、`cline`、`roo`、`goose`、`kiro`、`aider`、`amp`、`continue`、`zed`、`openhands`、`antigravity` | 各客户端自己的目录 | 更多客户端（加 `--mcp` 同时注册 `cdxml-toolkit` 服务） |

- **项目级或自定义位置。** `--project <repo>` 安装到项目内（`.claude/skills/`、`.agents/skills/`、`.github/skills/` 等）；`--destination <目录>` 安装到任意位置。
- **所有副本共用一个运行时。** `python scripts/install.py --runtime-only --apply` 原地升级，升级失败会自动回滚。
- **Claude Code 插件。** 每个发行版都附带 Skill 的插件包和 `SHA256SUMS`（由 `scripts/build_plugin.py` 生成）。插件只含 Skill，所以还要用 `--runtime-only --apply` 运行一次安装脚本来装运行时。
- **编辑器。** `python vscode/scripts/build_vsix.py --install-all` 为 VS Code、Cursor、Windsurf、Qoder、Trae、Kiro、Cline 和 Roo Code 安装配套扩展：`.cdxml` 与 `.mol` 的可视化编辑器、二维结构与子结构检索面板、三维 Mol* 查看器。
- **不会自动发现 `SKILL.md` 的 Agent** 需要在它的指令文件里加一行指向 `SKILL.md`。MCP 配置见 [Agent 集成](skill/chemdraw/references/agent-integration.md)。

</details>

<p align="center">
  <a href="https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml"><img src="https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml/badge.svg?style=flat" height="20" alt="Validate 工作流状态"></a>
  <a href="https://zichenwang114514.github.io/chemdraw-skill/"><img src="https://img.shields.io/badge/website-Showcase%20%26%20Molecule%20Lab-007c83?style=flat" height="20" alt="官网与分子实验室"></a>
  <img src="https://img.shields.io/badge/python-3.10--3.13-3776AB?style=flat&amp;logo=python&amp;logoColor=white" height="20" alt="Python 3.10 至 3.13">
  <img src="https://img.shields.io/badge/runtime-Windows%20%7C%20macOS%20%7C%20Linux-007c83?style=flat" height="20" alt="可移植运行时支持 Windows、macOS 与 Linux">
  <a href="LICENSING"><img src="https://img.shields.io/badge/license-AGPL--3.0%20%2B%20CC%20BY--SA%204.0-C83E37?style=flat" height="20" alt="许可：AGPL-3.0-only + CC BY-SA 4.0"></a>
</p>

<p align="center">
  <a href="README.md">English</a> &nbsp;/&nbsp; <b>简体中文</b>
  <br>
  <a href="#快速开始"><b>快速开始</b></a> &nbsp;/&nbsp; <a href="#作品展示">作品展示</a> &nbsp;/&nbsp; <a href="#可以让它做什么">支持的工作</a> &nbsp;/&nbsp; <a href="#运行要求">运行要求</a> &nbsp;/&nbsp; <a href="docs/guide.zh-cn.md">指南</a> &nbsp;/&nbsp; <a href="https://zichenwang114514.github.io/chemdraw-skill/"><b>官网</b></a>
</p>

**ChemDraw Skill** 让 AI 编程 Agent 直接产出原生可编辑的 ChemDraw 文档（`.cdxml` 与 `.cdx`）和 Word、PowerPoint 里可继续编辑的对象，不给无法修改的图片，也不凭记忆写 SMILES。它适用于 **Claude Code**、**Codex**、**Gemini CLI**、**GitHub Copilot**、**Cursor**、**OpenCode**，以及任何能运行命令行或支持 MCP 的 Agent。

| | |
| --- | --- |
| 📥&nbsp;**你给它** | 一句反应描述、一份 JSON 简报、一张 CSV 或 Excel 底物表、一张文献反应式截图，或一段专利马库什（Markush）权利要求 |
| 🎁&nbsp;**你得到** | 按 **28 种实测的期刊与课题组画法风格**（*JACS*、*Angew. Chem.*、*Nature*、*Science*、*ACS Document 1996*、Baran、MacMillan、Studer 等）画好的原生 ChemDraw 图，或 Word、PowerPoint 里可编辑的对象 |
| ➕&nbsp;**还能做** | ChemDraw 自带的**化学计量表**、**ACS 格式的表征文字**，以及 **15 个按需安装的本地引擎**，用于结构识别（OCSR）、逆合成和核磁预测 |
| 🔍&nbsp;**怎么核对** | 每个结构都来自名称解析、文件解析或你给的文件，保存后的文档再用 RDKit 和 ChemScript 读回核对 |

> [!NOTE]
> **桌面版 ChemDraw 可选。** 需要 64 位 Python 3.10 至 3.13。没有 ChemDraw 仍可得到可编辑的 CDXML、结构核对和报告；原生 PNG 渲染、`.cdx` 文件和 Office 对象需要它。

> [!TIP]
> **为什么不让大模型直接写 SMILES，再用 RDKit 画图？** 凭记忆写出的 SMILES 常常是另一个化合物（少了抗衡离子、丢了手性中心），RDKit 画出的图片也无法在 ChemDraw 或 Word 里继续编辑。

## <a id="作品展示"></a>🖼️ 作品展示

每张卡片都是本仓库里某个可编辑 `.cdxml` 文件的 ChemDraw 原生渲染。点击卡片可在[指南](docs/guide.zh-cn.md#作品展示)里查看它的流程、源数据和核对记录。

<table>
  <tr>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.zh-cn.md#期刊与课题组画法风格"><img src="assets/readme/gallery/house-style-chemdraw.png" alt="按 Studer 课题组画法风格重画的一张已发表自由基探针反应式，新生成的键为红色"></a>
      <br>🎨 <b>28 种画法风格</b><br><sub>量自 179 张开放许可插图；47 个文献复刻案例</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.zh-cn.md#paper-scheme-demo"><img src="assets/readme/gallery/paper-scheme-chemdraw.png" alt="已发表的反应路线重建为可编辑的 ChemDraw 文档"></a>
      <br>📄 <b>论文反应路线到 ChemDraw</b><br><sub>从图片重建结构、反应条件、收率和化合物编号</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.zh-cn.md#markush-demo"><img src="assets/readme/markush/comparison.png" alt="专利 Markush 附图与可编辑的 ChemDraw 重建并排"></a>
      <br>📜 <b>专利 Markush 通式</b><br><sub>专利附图（左）与原生重建（右）</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.zh-cn.md#mechanism-demo"><img src="assets/readme/gallery/mechanism.png" alt="sceptrin 反应机理的 ChemDraw 原生重建"></a>
      <br>⚗️ <b>反应机理</b><br><sub>电子箭头、电荷和抗衡离子</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.zh-cn.md#acs1996-drawings"><img src="assets/readme/gallery/acs1996.png" alt="由 JSON 规格生成的 ACS Document 1996 氢化反应图"></a>
      <br>🎓 <b>试卷与讲义插图</b><br><sub>用紧凑的 JSON 规格画 ACS Document 1996 格式</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.zh-cn.md#scientific-drawings-demo"><img src="assets/readme/gallery/tlc-apparatus.png" alt="原生 TLC 板与回流装置"></a>
      <br>🧫 <b>TLC 与装置图</b><br><sub>原生薄层板、Rf 值和 ChemDraw 模板</sub>
    </td>
  </tr>
</table>

## <a id="可以让它做什么"></a>🧪 可以让它做什么

每个请求都走同样的四步：接收请求或数据；让每个结构都有来源（名称解析、文件解析或你给的文件）；生成原生 CDXML；再用 RDKit 和 ChemScript 把保存的文件读回核对。

| 你想要 | 命令或工具 | 详情 |
| --- | --- | --- |
| ✏️ 一句话或 JSON 简报生成新图，套用 28 种画法风格之一 | `cdx.py draw`、`cdx.py styles` | [绘制与排版新图](docs/guide.zh-cn.md#绘制与排版新图) |
| 🎓 ACS Document 1996 格式的试卷与讲义插图 | `cdx.py build` | [ACS 1996 绘图](docs/guide.zh-cn.md#acs1996-drawings) |
| 📊 从 CSV 或 Excel 生成底物拓展图和 SAR 图 | `cdx.py draw`，配底物拓展简报 | [绘制与排版新图](docs/guide.zh-cn.md#绘制与排版新图) |
| 📄 把论文图或专利 Markush 权利要求复刻成可编辑的 CDXML | `cdx.py decimer`、`cdx.py markush` | [复刻论文反应图](docs/guide.zh-cn.md#复刻论文反应图) |
| 🧮 化学计量、SI 表格、HRMS 与表征文字、原子映射 | `cdx.py calc`、`cdx.py report` | [反应计算器与化学报告](docs/guide.zh-cn.md#反应计算器与化学报告) |
| 🔮 从图片或 PDF 读结构、逆合成、产物和核磁位移 | `cdx.py ocsr`、`cdx.py engines` | [15 个按需安装的引擎](docs/guide.zh-cn.md#预测与分析引擎) |
| 📝 Word 和 PowerPoint 里可编辑的 ChemDraw 对象 | `cdx.py office-edit` | [全部能力](docs/guide.zh-cn.md#支持的工作) |
| 🧫 TLC 板、装置图、核磁谱图、LCMS 孔板报告 | `cdx.py call` 或直接向 Agent 提出请求 | [原生科研绘图](docs/guide.zh-cn.md#scientific-drawings-demo) |

## <a id="运行要求"></a>🧰 运行要求

- 🐍 **Python。** 共享运行时需要 64 位 Python 3.10 至 3.13（约 760 MB）。安装脚本本身可用 Python 3.9+ 运行。
- 🆓 **没有 ChemDraw。** 仍可得到可编辑的 CDXML、结构核对、识别、报告和批量计算，Windows、macOS 和 Linux 都可以。
- 🖥️ **有桌面版 ChemDraw（Windows 或 macOS）。** 增加原生 300 dpi PNG 渲染、`.cdx` 文件、可交互的化学计量表和 Word 或 PowerPoint 对象。Linux 没有 ChemDraw 的对接。
- 📦 **引擎按需安装。** 你同意之前不会下载任何东西；每个引擎 2 MB 到 8.5 GB。

[平台表、各项目标的要求和 macOS 说明](docs/guide.zh-cn.md#平台支持)在指南里。

## <a id="文档"></a>📚 文档

- 📖 [安装、排错与运行说明](docs/guide.zh-cn.md)，含作品展示、各类工作流、引擎结果、常见问题和升级说明
- 🌏 [中文快速开始](docs/zh-cn.md)和[英文安装指南](docs/guide.md)
- 🧭 [Skill 入口与按意图路由](skill/chemdraw/SKILL.md)（Skill 本体在 [`skill/chemdraw`](skill/chemdraw)）
- 🔌 [Agent 集成](skill/chemdraw/references/agent-integration.md)，以及[命令速查](docs/guide.zh-cn.md#cdxpy-命令速查)
- 🧰 [Toolkit 说明](toolkit/README.md)（`cdxml_toolkit` Python 包）和自动生成的[工具参考](toolkit/docs/mcp-tools.md)
- 🤝 [贡献指南](.github/contributing.md)、[安全策略](.github/SECURITY.md)、[网站源码](docs/website.md)

## <a id="许可证"></a>⚖️ 许可证

| 内容 | 许可 |
| --- | --- |
| 本仓库中由 ZiChenWang114514 编写的代码和脚本 | **GNU AGPL-3.0-only**（[LICENSE](LICENSE)） |
| 提示词、画法风格卡片、文档和网站内容 | **CC BY-SA 4.0**（[LICENSE-CC-BY-SA-4.0.txt](LICENSE-CC-BY-SA-4.0.txt)） |
| [`toolkit/`](toolkit) 中 Hiu Fung Kevin Lee 编写的上游 `cdxml-toolkit` 原始代码 | [MIT 许可](toolkit/LICENSE)；其中社区新增部分采用 [AGPL-3.0-only](toolkit/LICENSE-AGPL-3.0.txt) |

各文件适用哪种许可见 [LICENSING](LICENSING)，工具包所依托的第三方作品见[第三方声明](toolkit/NOTICE.md)。两种仓库许可都是著佐权许可：修改后的版本，包括以网络服务形式提供的版本，必须以相同条款公开。ChemDraw、Microsoft Office、各 Agent 客户端、MCP Python SDK、RDKit、DECIMER 及其依赖各自保留原有的许可和使用条款。

这是一个独立的社区项目，与 Revvity、Anthropic、OpenAI、Google、GitHub、Microsoft、Anysphere、OpenCode 维护者，以及上游 `cdxml-toolkit`、MCP Python SDK、RDKit 和 DECIMER 的维护者均无隶属或背书关系。

<p align="right"><a href="#top">⬆️ 回到顶部</a></p>
