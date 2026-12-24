<a id="top"></a>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <img src="./assets/readme/hero.svg" width="100%" alt="ChemDraw Skill。三张 ChemDraw 原生作品分别展示啶酰菌胺的合成路线、维生素 B12 和一组生物电子等排体。">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/validate-dark.svg"><img src="./assets/readme/badges/validate.svg" height="26" alt="Validate 工作流"></picture></a>
  <a href="https://zichenwang114514.github.io/chemdraw-skill/lab/"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/lab-dark.svg"><img src="./assets/readme/badges/lab.svg" height="26" alt="分子实验室"></picture></a>
  <a href="#运行要求"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/python-dark.svg"><img src="./assets/readme/badges/python.svg" height="26" alt="Python 3.10–3.13"></picture></a>
  <a href="docs/guide.zh-cn.md#平台支持"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/platform-dark.svg"><img src="./assets/readme/badges/platform.svg" height="26" alt="Windows, macOS, Linux"></picture></a>
  <a href="LICENSING"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/license-dark.svg"><img src="./assets/readme/badges/license.svg" height="26" alt="AGPL-3.0-only + CC BY-SA 4.0"></picture></a>
</p>

<p align="center">
  <a href="README.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-en-dark.svg"><img src="./assets/readme/badges/nav-en.svg" height="26" alt="English"></picture></a>
  <a href="#快速开始"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-start-zh-dark.svg"><img src="./assets/readme/badges/nav-start-zh.svg" height="26" alt="快速开始"></picture></a>
  <a href="#作品展示"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-gallery-zh-dark.svg"><img src="./assets/readme/badges/nav-gallery-zh.svg" height="26" alt="作品展示"></picture></a>
  <a href="#可以让它做什么"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-task-zh-dark.svg"><img src="./assets/readme/badges/nav-task-zh.svg" height="26" alt="按任务查找"></picture></a>
  <a href="docs/guide.zh-cn.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-guide-zh-dark.svg"><img src="./assets/readme/badges/nav-guide-zh.svg" height="26" alt="使用指南"></picture></a>
</p>

**ChemDraw Skill** 可以把反应描述、底物表或论文插图转成 **可编辑的 ChemDraw 文件**。在 ChemDraw 中打开 `.cdxml`，就能逐个调整化学键、标注和箭头。保存后，读回结构核对化学信息，再看原生预览检查排版。

## <a id="快速开始"></a>🚀 快速开始

**安装 Skill。** 把下面这行发给 Claude Code、Codex 或其他能执行命令的 Agent。

```text
按 https://zichenwang114514.github.io/chemdraw-skill/install.md 安装 ChemDraw Skill
```

<!-- prerequisites -->
<details>
<summary>运行示例需要什么？</summary>

安装脚本支持 Python 3.9 及以上版本。共享运行时需要 64 位 Python 3.10–3.13 和约 760 MB 磁盘空间。Windows、macOS 和 Linux 都能生成、读取可编辑的 CDXML。导出原生 PNG 需要在 Windows 或 macOS 上安装并激活桌面版 ChemDraw。

Windows 和 macOS 默认安装全部六个功能组（publication、scientific、office、analysis、image、chemscript），Linux 默认不含 office 和 chemscript。只写 `--extras` 可安装最小核心，`--extras publication office` 可选择两个功能组。离线解析 IUPAC 名称需要 `--opsin` 和 Java，文字识别使用 Tesseract。[安装选项](docs/guide.zh-cn.md#首次安装)

</details>

**然后画一张反应式。** 如果 Agent 找不到 Skill，请新建会话。下面的反应条件和产率均为绘图示例中的给定值。

> 请画出水杨酸与乙酸酐生成阿司匹林的反应。箭头上方标“H₂SO₄ (cat.)”，下方标“rt, 2 h”，产率标为 85%。保存为可编辑的 CDXML。如果本机有桌面版 ChemDraw，再导出一张 PNG。

[![ChemDraw 画出的两种反应物、带反应条件的箭头，以及编号为 2 的产物阿司匹林。](assets/readme/draw/scheme.png)](toolkit/tests/runtime/data/aspirin-step.cdxml)

[打开可编辑示例](toolkit/tests/runtime/data/aspirin-step.cdxml) &nbsp;/&nbsp; [查看 JSON 输入和绘图命令](docs/guide.zh-cn.md#one-command-figures)

**核对示例文件。** 图中有两种反应物和一种产物。产物侧省略了副产物乙酸，因此配平检查返回 `balanced: false`。

<details>
<summary>在本地读回结构并检查配平</summary>

安装运行时后，在仓库根目录执行以下命令。第一条读回已保存的结构，第二条检查反应是否配平。

```bash
python skill/chemdraw/scripts/cdx.py inspect toolkit/tests/runtime/data/aspirin-step.cdxml
python skill/chemdraw/scripts/cdx.py report --balance toolkit/tests/runtime/data/aspirin-step.cdxml
```

</details>

## <a id="作品展示"></a>🖼️ 作品展示

### 把论文反应图还原成可编辑文件

[![重画的多步反应图，包含 13a 至 17a/17b 的化合物编号。](assets/readme/gallery/paper-scheme-chemdraw.png)](assets/readme/paper-replica/replica.cdxml)

从这份 CDXML 读回的五个结构都与人工核对的参考结构一致。对照原图，仍能看到字体、箭头尖端和线条位置的差异。

[原始图片](assets/readme/paper-replica/original.png) &nbsp;/&nbsp; [可编辑 CDXML](assets/readme/paper-replica/replica.cdxml) &nbsp;/&nbsp; [核对记录与已知差异](assets/readme/paper-replica/provenance.json)

### 套用期刊或课题组的绘图风格

[![按 Studer 课题组的习惯重画自由基探针反应，红色标出了新形成的键。](assets/readme/gallery/house-style-chemdraw.png)](docs/guide.zh-cn.md#期刊与课题组画法风格)

风格库从 **179 张开放许可插图** 中整理出 **28 种绘图风格**，并收录了 **47 个文献复刻案例**。可以在图库里对照原图和原生渲染图，也可以打开风格卡查看每条约定的出处。

[浏览风格图库](showcase/house-styles/gallery/README.md) &nbsp;/&nbsp; [查看 Studer 课题组风格卡](showcase/house-styles/studer_group/README.md)

### 更多可编辑示例

| 图例 | 文件 |
| --- | --- |
| 含可变环的专利 Markush 通式 | [原图与复刻对照](assets/readme/markush/comparison.png) / [CDXML](assets/readme/markush/markush.cdxml) / [已知差异](assets/readme/markush/provenance.json) |
| 带电子转移箭头与抗衡离子的反应机理 | [原生渲染](assets/readme/mechanism/native.png) / [CDXML](assets/readme/mechanism/mechanism.cdxml) / [读回记录](assets/readme/mechanism/provenance.json) |
| ACS Document 1996 格式的讲义插图 | [绘图规格](skill/chemdraw/assets/acs1996/example.json) / [CDXML](skill/chemdraw/assets/acs1996/example.cdxml) / [原生渲染](skill/chemdraw/assets/acs1996/example.png) |
| 薄层色谱板和回流装置 | [原生绘图与示例输入](docs/guide.zh-cn.md#scientific-drawings-demo) |

## <a id="可以让它做什么"></a>🧪 可以让它做什么

| 手头的材料 | 对应的操作 |
| --- | --- |
| 化合物名称、SMILES 或反应描述 | [绘制或修改分子](skill/chemdraw/references/molecules.md) / [绘制新的反应式](skill/chemdraw/references/scheme-drawing.md) |
| CSV 或 Excel 底物表 | [绘制底物拓展图或构效关系图](skill/chemdraw/references/data-driven-figures.md) |
| 论文截图或专利权利要求 | [核对图像识别结果](docs/guide.zh-cn.md#复刻论文反应图) / [绘制 Markush 通式](skill/chemdraw/references/markush.md) |
| 反应数据或表征数据 | [计算化学计量、HRMS，整理支持信息表格](docs/guide.zh-cn.md#反应计算器与化学报告) |
| 需要做预测的结构 | [选择光学结构识别（OCSR）、逆合成和核磁预测所用的 15 个可选引擎](docs/guide.zh-cn.md#预测与分析引擎) |
| Word 或 PowerPoint 文件 | [检查、嵌入或替换可编辑的 ChemDraw 对象](skill/chemdraw/references/office.md) |

核对结构时，先确定每个分子来自输入文件、名称解析结果，还是经人工复核的图像。保存后读回文件，可以检查结构是否保留。再看原生渲染图，可以检查标注位置、交叉键和箭头方向。[保存后的文件如何核对](skill/chemdraw/references/figure-validation.md)

## <a id="运行要求"></a>🧰 运行要求

| 需要的输出 | 所需软件 |
| --- | --- |
| 可编辑 CDXML、结构核对和批量报告 | Windows、macOS 或 Linux 上的 64 位 Python 3.10–3.13 |
| 原生 PNG 或二进制 CDX | Windows 或 macOS 上已激活的 ChemDraw |
| 交互式化学计量表、可编辑的 Office 对象 | 具体要求取决于操作。[查看各平台支持情况](docs/guide.zh-cn.md#平台支持) |

<details>
<summary>手动安装、受支持的 Agent 和可选组件</summary>

安装脚本支持 Python 3.9 及以上版本，会自动寻找适用的运行时解释器。在终端执行以下命令。去掉 `--apply` 可先查看安装位置。macOS 和 Linux 上请把 `python` 换成 `python3`。

```bash
git clone https://github.com/ZiChenWang114514/chemdraw-skill.git
cd chemdraw-skill
python scripts/install.py --agent claude agents --runtime --apply
python skill/chemdraw/scripts/cdx.py doctor --text
```

- **Agent 目录。** `claude` 安装到 Claude Code 目录。`agents` 安装到 Codex、Gemini CLI、GitHub Copilot、Cursor 和 OpenCode 等客户端共享的 Agent Skills 目录。单独安装可选 `gemini`、`copilot`、`cursor`、`opencode`、`kimi` 和 `pi`。
- **伴随目录。** 安装程序还会在 `chemdraw` 旁边写入只含数据的 `chemdraw-figures`，收录 50 篇论文的 97 幅可编辑图，用作画法参考。
- **其他客户端。** `codex`、`zcode`、`dsh`、`qoder`、`codebuddy`、`lingma`、`comate`、`bailian`、`qwen`、`trae`、`windsurf`、`cline`、`roo`、`goose`、`kiro`、`aider`、`amp`、`continue`、`zed`、`openhands`、`antigravity`、`codegeex`。
- **项目安装与 MCP。** `--project <repo>` 安装到项目，`--destination <folder>` 指定其他目录，配合 `--agent` 和运行时使用 `--mcp`，可在该 Agent 的用户级配置中注册服务。[Agent 集成](skill/chemdraw/references/agent-integration.md)
- **共享运行时。** 用 `--python` 指定解释器，用 `python scripts/install.py --runtime-only --apply` 更新已装的运行时。后一条命令也会为 [Claude Code 插件包](skill/chemdraw/references/agent-integration.md#claude-code-plugin)安装运行时。[安装与升级](docs/guide.zh-cn.md#首次安装)
- **可选工具。** `--mapping` 会在独立环境里安装原子映射工具。预测引擎按需逐个安装。[引擎要求](skill/chemdraw/references/engines.md) / [编辑器扩展](vscode/README.md)

</details>

## <a id="文档"></a>📚 文档

- **使用 Skill** — [安装与排错](docs/guide.zh-cn.md) / [命令速查](docs/guide.zh-cn.md#cdxpy-命令速查) / [中文快速入门](docs/zh-cn.md)
- **集成到其他工具** — [Skill 入口](skill/chemdraw/SKILL.md) / [Python 工具包](toolkit/README.md) / [MCP 工具参考](toolkit/docs/mcp-tools.md)
- **参与开发** — [贡献指南](.github/contributing.md) / [安全策略](.github/SECURITY.md) / [网站开发](docs/website.md) / [CI 状态](https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml)

## <a id="许可证"></a>⚖️ 许可证

| 内容 | 许可 |
| --- | --- |
| 本仓库中由 ZiChenWang114514 编写的代码和脚本 | **GNU AGPL-3.0-only**（[LICENSE](LICENSE)） |
| 提示词、画法风格卡片、文档和网站内容 | **CC BY-SA 4.0**（[LICENSE-CC-BY-SA-4.0.txt](LICENSE-CC-BY-SA-4.0.txt)） |
| [`toolkit/`](toolkit) 中 Hiu Fung Kevin Lee 编写的上游 `cdxml-toolkit` 原始代码 | [MIT 许可](toolkit/LICENSE)；其中社区新增部分采用 [AGPL-3.0-only](toolkit/LICENSE-AGPL-3.0.txt) |

各文件适用哪种许可见 [LICENSING](LICENSING)，工具包所依托的第三方作品见[第三方声明](toolkit/NOTICE.md)。ChemDraw、Microsoft Office、各 Agent 客户端、MCP Python SDK、RDKit、DECIMER 及其依赖各自保留原有的许可和使用条款。

这是一个独立的社区项目，与 Revvity、Anthropic、OpenAI、Google、GitHub、Microsoft、Anysphere、OpenCode 维护者，以及上游 `cdxml-toolkit`、MCP Python SDK、RDKit 和 DECIMER 的维护者均无隶属或背书关系。

<p align="right"><a href="#top">⬆️ 回到顶部</a></p>
