# 📘 ChemDraw Skill 快速上手

第一次使用，可以从阿司匹林开始。把名称交给 Agent，拿到可在 ChemDraw 中继续编辑的 CDXML，再核对从文件读回的结构。安装了桌面版 ChemDraw 的电脑还可以生成原生 PNG 预览。

[中文首页](../README.zh-cn.md) / [完整中文指南](guide.zh-cn.md) / [English guide](guide.md)

## <a id="安装"></a>🚀 安装

**让 Agent 安装。** 把下面这句话发给能读取本地文件并执行命令的 Agent。安装结束后，它会告诉你 Skill 的位置和本机可用的功能。

```text
按 https://zichenwang114514.github.io/chemdraw-skill/install.md 安装 ChemDraw Skill
```

**画第一张图。** 如果当前会话还没发现 Skill，先新建一个会话，然后发送下面的请求。

```text
使用 ChemDraw Skill 解析阿司匹林，保存为可编辑的 aspirin.cdxml。请从保存的文件读回结构，报告核对结果和文件路径。如果本机有桌面版 ChemDraw，再生成并查看 PNG。
```

**拿到文件后，分两步核对。** 先确认从 `aspirin.cdxml` 读回的结构与目标一致，再放大原生 PNG，检查羟基的氧是否朝向连接键。没有桌面版 ChemDraw 时，可先完成结构核对，并注明原生预览尚未检查。

<details>
<summary>手动安装、检查环境和试用反应计算器</summary>

在 Windows 使用 `python`；若没有 `python` 命令，改用 `py -3`。在 macOS 和 Linux 上，须把下列命令中的 `python` 换成 `python3`。示例安装到 Claude 与共享 Agent 目录。第一条安装命令预览目录，第二条执行安装。

```bash
git clone https://github.com/ZiChenWang114514/chemdraw-skill.git
cd chemdraw-skill
python scripts/install.py --agent claude agents --runtime
python scripts/install.py --agent claude agents --runtime --apply
```

把下列路径替换为安装器输出 JSON 的 `installations` 中以 `chemdraw` 结尾的 `destination`，保留引号。

```bash
python "<安装目录>/scripts/cdx.py" doctor --text
```

本机有桌面版 ChemDraw 时，还可以打开原生反应计算器工作流。

```bash
python "<安装目录>/scripts/cdx.py" calc "OCc1ccccc1.CC(=O)Cl>>CC(=O)OCc1ccccc1"
```

更多安装目标、运行时选项和故障排查见[首次安装](guide.zh-cn.md#首次安装)与 [Agent 集成说明](../skill/chemdraw/references/agent-integration.md)。

</details>

<a id="开始之前"></a>

## <a id="环境与可选组件说明"></a>🧰 环境与可选组件说明

| 要完成的任务 | 所需环境 |
| --- | --- |
| 生成、编辑或核对 CDXML | 安装器支持 Python 3.9+。共享运行时需要 64 位 Python 3.10–3.13，默认约占 760 MB。只有 3.14+ 时，可先运行 `uv python install 3.12`，安装时用 `--python` 指定解释器。 |
| 渲染原生 300 dpi PNG、转换 CDX、制作交互式化学计量表 | 需要 Windows 或 macOS 上已授权的桌面版 ChemDraw。Office 对象还需要对应的桌面 Office 环境。[各平台能力](guide.zh-cn.md#平台支持) |
| 复刻文献图或专利截图 | Agent 需要支持看图，也可以由人工将原图与重建图并排核对。[复核方法](../skill/chemdraw/references/image-visual-review.md) |

<details>
<summary>按需安装离线命名、原子映射或预测引擎</summary>

- **依赖组。** `--extras` 不带名称时只安装核心依赖，`--extras publication office` 只加装指定组。`image` 的文字识别功能需要 Tesseract。
- **名称与映射。** `--opsin` 启用离线英文命名解析，Windows 首次使用自动下载 Java，macOS 和 Linux 需自行安装 Java。`--mapping` 会在独立环境安装 RXNMapper 和 LocalMapper。
- **识别与预测。** 默认安装不下载可选引擎。`cdx.py engines --recommend 需求` 显示适用引擎及占用空间。单个引擎约 2 MB 至 8.5 GB，RetroChimera 还需要约 14 GB 空闲内存。确认后用 `cdx.py install-engines --bundle 名称` 安装。需要放在另一块磁盘时，安装前设置 `CHEMDRAW_ENGINE_HOME` 并长期保留该变量。[引擎说明](../skill/chemdraw/references/engines.md)

</details>

## <a id="常用工作流导航"></a>🧭 常用工作流导航

| 手头的材料 | 下一步 |
| --- | --- |
| 化合物名称、SMILES、反应或底物清单 | [绘制反应、路线与底物拓展图](../skill/chemdraw/references/scheme-drawing.md)。用 `cdx.py styles` 查看期刊与课题组风格。 |
| 带缩写、代号或中文批注的试题 | [按 ACS 1996 格式绘制讲义和试卷插图](../skill/chemdraw/references/acs1996-drawings.md)。 |
| 论文截图和化合物标号 | [按原图复刻并核对结构](../skill/chemdraw/references/image-visual-review.md)。可对照[已完成的案例](../skill/chemdraw/assets/paper-replica/example/CASE.md)，或下载[记录模板](../skill/chemdraw/assets/paper-replica/task-template.json)。 |
| 一维 NMR 或 LCMS 仪器数据 | 在[仪器数据说明](guide.zh-cn.md#无需预测引擎的仪器数据)核对输入格式，包括 Bruker、JCAMP-DX、JEOL、Varian、Waters、Shimadzu、Agilent 和 mzML/mzXML。 |
