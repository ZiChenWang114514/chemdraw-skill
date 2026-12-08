<a id="top"></a>

## <a id="quick-start"></a>🚀 Quick start

👉 **Paste this line into your agent.** It installs the Skill and its runtime, checks the machine and reports back in a few minutes.

```text
Install ChemDraw Skill by following https://zichenwang114514.github.io/chemdraw-skill/install.md
```

<!-- prerequisites -->
<details>
<summary>📋 <b>Prerequisites and optional flags</b> (64-bit Python 3.10 to 3.13, about 760 MB of disk, desktop ChemDraw optional)</summary>
<br>

| Item | What to know |
| --- | --- |
| **Desktop ChemDraw** *(optional)* | An activated ChemDraw on Windows or macOS adds native 300 dpi PNG rendering, `.cdx` conversion, the interactive stoichiometry grid and Word/PowerPoint objects. Without it the Skill still builds, edits, recognises and checks `.cdxml` files and runs the batch calculators on Windows, macOS and Linux ([what changes without ChemDraw](skill/chemdraw/references/operations.md#no-chemdraw-on-this-host)). |
| **Runtime and disk** | One shared virtual environment of about 760 MB on 64-bit Python 3.10 to 3.13. `--extras` alone installs the minimal core; `--extras publication office` installs selected groups. |
| **Optional flags** | `--opsin` adds offline IUPAC name-to-structure (it fetches Java on first use on Windows; install Java yourself on macOS and Linux). `--mapping` installs RXNMapper and LocalMapper in their own environments. OCR in the `image` group uses Tesseract. |
| **Offline smoke test** | `cdx.py py $HOME/.claude/skills/chemdraw/scripts/smoke_all_tools.py --output-dir NEW_DIR` calls every tool once on this machine (add `--network` to include the online endpoints). |

</details>

💬 **Then ask for a figure.** Paste one of these into your agent.

```text
Use the ChemDraw Skill to draw salicylic acid + Ac2O -> aspirin (H2SO4 cat., rt, 2 h, 85%) in acs_jacs style as editable CDXML and render a 300 dpi PNG.
```

```text
Use the ChemDraw Skill to reproduce ./scheme.png as editable CDXML, match the original orientation, verify structures side by side, and render a native preview.
```

```text
Use the ChemDraw Skill to run ChemDraw's stoichiometry grid on "OCc1ccccc1.CC(=O)Cl>CCN(CC)CC.ClCCl>CC(=O)OCc1ccccc1" and read back the amounts as JSON.
```

⌨️ No agent at hand? The same entry point works from a terminal:

```bash
python $HOME/.claude/skills/chemdraw/scripts/cdx.py resolve aspirin Cs2CO3 --offline   # needs no ChemDraw
python $HOME/.claude/skills/chemdraw/scripts/cdx.py draw --name aspirin aspirin.cdxml --style acs_jacs --render
python $HOME/.claude/skills/chemdraw/scripts/cdx.py inspect aspirin.cdxml
python $HOME/.claude/skills/chemdraw/scripts/cdx.py report "OCc1ccccc1.CC(=O)Cl>>CC(=O)OCc1ccccc1" --balance
python $HOME/.claude/skills/chemdraw/scripts/cdx.py calc "OCc1ccccc1.CC(=O)Cl>>CC(=O)OCc1ccccc1"
```

<details>
<summary>🛠️ <b>Install by hand, other agents, project installs, the plugin archive and MCP</b></summary>
<br>

**Install by hand.** These are the steps in the [agent install guide](docs/install.md). The installer runs on Python 3.9+ and finds a 64-bit Python 3.10 to 3.13 for the runtime by itself.

```bash
git clone https://github.com/ZiChenWang114514/chemdraw-skill.git
cd chemdraw-skill
python scripts/install.py --agent claude agents --runtime --apply
```

Leave out `--apply` to preview the target folders first. If Python 3.14+ is your only interpreter, install 3.12 (for example `uv python install 3.12`) or pass `--python <interpreter>`.

The doctor reports desktop ChemDraw, Office, the Python extras and the installed engines.

```bash
python $HOME/.claude/skills/chemdraw/scripts/cdx.py doctor
```

| `--agent` | Skill folder | Discovered by |
| --- | --- | --- |
| `claude` | `~/.claude/skills/` | Claude Code (also read by GitHub Copilot and OpenCode) |
| `agents` | `~/.agents/skills/` | The shared Agent Skills root: Codex, Gemini CLI, GitHub Copilot, Cursor, OpenCode and others |
| `gemini`, `copilot`, `cursor`, `opencode`, `kimi`, `pi` | Agent-specific folder | Use when you want each client kept apart |
| `codex`, `zcode`, `dsh`, `qoder`, `codebuddy`, `lingma`, `comate`, `bailian`, `qwen`, `trae`, `windsurf`, `cline`, `roo`, `goose`, `kiro`, `aider`, `amp`, `continue`, `zed`, `openhands`, `antigravity` | Client-specific folder | More clients (add `--mcp` to register the `cdxml-toolkit` server as well) |

- **Project or custom location.** `--project <repo>` installs project-scoped copies (`.claude/skills/`, `.agents/skills/`, `.github/skills/`, ...); `--destination <folder>` installs anywhere.
- **One runtime for every copy.** `python scripts/install.py --runtime-only --apply` upgrades it in place and rolls back if the upgrade fails.
- **Claude Code plugin.** Each release carries the Skill as a plugin archive with `SHA256SUMS` (built by `scripts/build_plugin.py`). The plugin holds the Skill only, so run the installer once with `--runtime-only --apply` for the runtime.
- **Editors.** `python vscode/scripts/build_vsix.py --install-all` installs the companion extension for VS Code, Cursor, Windsurf, Qoder, Trae, Kiro, Cline and Roo Code: visual editors for `.cdxml` and `.mol`, a 2D structure and substructure query pad, and a 3D Mol* viewer.
- **Agents that do not discover `SKILL.md`** need one line in their instruction file that points to it. MCP setup is in [agent integration](skill/chemdraw/references/agent-integration.md).

</details>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <img src="./assets/readme/hero.svg" width="100%" alt="ChemDraw Skill turns plain chemistry briefs, spreadsheets or paper crops into editable native ChemDraw CDXML and CDX files across 28 journal and research-group house styles, verified by RDKit and ChemScript.">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml"><img src="https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml/badge.svg?style=flat" height="20" alt="Validate workflow status"></a>
  <a href="https://zichenwang114514.github.io/chemdraw-skill/en/"><img src="https://img.shields.io/badge/website-Showcase%20%26%20Molecule%20Lab-007c83?style=flat" height="20" alt="Interactive website and Molecule Lab"></a>
  <img src="https://img.shields.io/badge/python-3.10--3.13-3776AB?style=flat&amp;logo=python&amp;logoColor=white" height="20" alt="Python 3.10 through 3.13">
  <img src="https://img.shields.io/badge/runtime-Windows%20%7C%20macOS%20%7C%20Linux-007c83?style=flat" height="20" alt="Portable runtime on Windows, macOS and Linux">
  <a href="LICENSING"><img src="https://img.shields.io/badge/license-AGPL--3.0%20%2B%20CC%20BY--SA%204.0-C83E37?style=flat" height="20" alt="License: AGPL-3.0-only + CC BY-SA 4.0"></a>
</p>

<p align="center">
  <b>English</b> &nbsp;/&nbsp; <a href="README.zh-cn.md">&#31616;&#20307;&#20013;&#25991;</a>
  <br>
  <a href="#quick-start"><b>Quick start</b></a> &nbsp;/&nbsp; <a href="#gallery">Gallery</a> &nbsp;/&nbsp; <a href="#what-you-can-ask-for">Capabilities</a> &nbsp;/&nbsp; <a href="#requirements">Requirements</a> &nbsp;/&nbsp; <a href="docs/guide.md">Guide</a> &nbsp;/&nbsp; <a href="https://zichenwang114514.github.io/chemdraw-skill/en/"><b>Website</b></a>
</p>

**ChemDraw Skill** lets an AI coding agent produce editable native ChemDraw documents (`.cdxml` and `.cdx`) and live Word or PowerPoint objects, not static images or SMILES recalled from memory. It works with **Claude Code**, **Codex**, **Gemini CLI**, **GitHub Copilot**, **Cursor**, **OpenCode** and any other agent that runs shell commands or speaks MCP.

| | |
| --- | --- |
| 📥&nbsp;**You&nbsp;give** | A reaction in plain words, a JSON brief, a CSV or Excel substrate table, a crop of a published scheme, or a patent Markush claim |
| 🎁&nbsp;**You&nbsp;get** | A native ChemDraw figure in one of **28 measured journal and research-group house styles** (*JACS*, *Angew. Chem.*, *Nature*, *Science*, *ACS Document 1996*, Baran, MacMillan, Studer and more), or a live Word or PowerPoint object |
| ➕&nbsp;**Also** | ChemDraw's **stoichiometry calculator**, **ACS characterization text**, and **15 opt-in local engines** for structure recognition (OCSR), retrosynthesis and NMR prediction |
| 🔍&nbsp;**Checked&nbsp;by** | Every structure comes from a resolver, a parser or your file, and the saved document is read back with RDKit and ChemScript |

> [!NOTE]
> **Desktop ChemDraw is optional.** You need 64-bit Python 3.10 to 3.13. Without ChemDraw you still get editable CDXML, structure checks and reports; native PNG rendering, `.cdx` files and Office objects need it.

> [!TIP]
> **Why not let the model write SMILES and draw them with RDKit?** A SMILES recalled from memory is often a different compound (a missing counter-ion, a lost stereocentre), and an RDKit picture cannot be edited in ChemDraw or Word.

## <a id="gallery"></a>🖼️ Gallery

Every card is a native ChemDraw render of an editable `.cdxml` file in this repository. Click a card for its workflow, source data and verification record in the [guide](docs/guide.md#gallery).

<table>
  <tr>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.md#journal-and-group-house-styles"><img src="assets/readme/gallery/house-style-chemdraw.png" alt="A published radical-probe scheme redrawn in the Studer group house style, new bonds in red"></a>
      <br>🎨 <b>28 house styles</b><br><sub>Measured from 179 openly licensed figures; 47 literature replicas</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.md#paper-scheme-demo"><img src="assets/readme/gallery/paper-scheme-chemdraw.png" alt="A published reaction scheme rebuilt as an editable ChemDraw document"></a>
      <br>📄 <b>Paper scheme to ChemDraw</b><br><sub>Structures, conditions, yields and labels rebuilt from the image</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.md#markush-demo"><img src="assets/readme/markush/comparison.png" alt="Patent Markush figure next to its editable ChemDraw rebuild"></a>
      <br>📜 <b>Patent Markush structure</b><br><sub>Patent figure (left) and native rebuild (right)</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.md#mechanism-demo"><img src="assets/readme/gallery/mechanism.png" alt="Native ChemDraw reconstruction of the sceptrin mechanism"></a>
      <br>⚗️ <b>Reaction mechanism</b><br><sub>Electron arrows, charges and counterions</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.md#exam-and-lecture-drawings-in-acs-document-1996-style"><img src="assets/readme/gallery/acs1996.png" alt="ACS Document 1996 hydrogenation drawing built from a JSON spec"></a>
      <br>🎓 <b>Exam and lecture figures</b><br><sub>ACS Document 1996 style from a compact JSON spec</sub>
    </td>
    <td width="33%" align="center" valign="top">
      <a href="docs/guide.md#scientific-drawings-demo"><img src="assets/readme/gallery/tlc-apparatus.png" alt="Native TLC plate and reflux apparatus"></a>
      <br>🧫 <b>TLC and apparatus</b><br><sub>Native plates, Rf values and ChemDraw templates</sub>
    </td>
  </tr>
</table>

## <a id="what-you-can-ask-for"></a>🧪 What you can ask for

Every request goes through the same four stages: take the request or data, ground each structure in a resolver, parser or file, build native CDXML, then read the saved file back with RDKit and ChemScript.

| You want | Command or tool | Details |
| --- | --- | --- |
| ✏️ A new figure from one sentence or a JSON brief, in one of 28 house styles | `cdx.py draw`, `cdx.py styles` | [Draw and style new figures](docs/guide.md#draw-and-style-new-figures) |
| 🎓 Exam and lecture drawings in ACS Document 1996 style | `cdx.py build` | [ACS 1996 drawings](docs/guide.md#exam-and-lecture-drawings-in-acs-document-1996-style) |
| 📊 Substrate-scope or SAR figures from CSV or Excel | `cdx.py draw` with a scope brief | [Data-driven figures](docs/guide.md#draw-and-style-new-figures) |
| 📄 A paper figure or a patent Markush claim rebuilt as editable CDXML | `cdx.py decimer`, `cdx.py markush` | [Reproduce a paper figure](docs/guide.md#reproduce-a-paper-figure) |
| 🧮 Stoichiometry, SI tables, HRMS and characterization text, atom maps | `cdx.py calc`, `cdx.py report` | [Reaction calculator and reports](docs/guide.md#reaction-calculator-and-chemistry-reports) |
| 🔮 Structures read from images or PDFs, retrosynthesis, products, NMR shifts | `cdx.py ocsr`, `cdx.py engines` | [15 opt-in engines](docs/guide.md#prediction-and-analysis-engines) |
| 📝 Live ChemDraw objects in Word and PowerPoint | `cdx.py office-edit` | [Full capability list](docs/guide.md#what-it-handles) |
| 🧫 TLC plates, apparatus, NMR spectra, LCMS plate reports | `cdx.py call` or an agent request | [Native scientific drawings](docs/guide.md#scientific-drawings-demo) |

## <a id="requirements"></a>🧰 Requirements

- 🐍 **Python.** A 64-bit Python 3.10 to 3.13 for the shared runtime (about 760 MB). The installer itself runs on Python 3.9+.
- 🆓 **Without ChemDraw.** You still get editable CDXML, structure checks, recognition, reports and the batch calculators, on Windows, macOS and Linux.
- 🖥️ **With desktop ChemDraw (Windows or macOS).** You add native 300 dpi PNG rendering, `.cdx` files, the interactive stoichiometry grid and Word or PowerPoint objects. Linux has no ChemDraw bridge.
- 📦 **Engines are opt-in.** Nothing downloads until you agree; each engine takes 2 MB to 8.5 GB.

The [platform table, per-goal requirements and macOS notes](docs/guide.md#platform-support) are in the guide.

## <a id="documentation"></a>📚 Documentation

- 📖 [Installation, troubleshooting and operations](docs/guide.md), with the gallery, workflows, engine results, FAQ and upgrade notes
- 🌏 [Quick start in Chinese](docs/zh-cn.md) and the [Chinese guide](docs/guide.zh-cn.md)
- 🧭 [Skill entry point and routing by intent](skill/chemdraw/SKILL.md) (the Skill itself lives in [`skill/chemdraw`](skill/chemdraw))
- 🔌 [Agent integration](skill/chemdraw/references/agent-integration.md), and the [command cheat sheet](docs/guide.md#cdxpy-command-cheat-sheet)
- 🧰 [Toolkit README](toolkit/README.md) for the `cdxml_toolkit` Python package, and the generated [tool reference](toolkit/docs/mcp-tools.md)
- 🤝 [Contributing guide](.github/contributing.md), [security policy](.github/SECURITY.md), [website source](docs/website.md)

## <a id="license"></a>⚖️ License

| Part | License |
| --- | --- |
| Code and scripts written for this repository by ZiChenWang114514 | **GNU AGPL-3.0-only** ([LICENSE](LICENSE)) |
| Prompts, house-style cards, documentation and website content | **CC BY-SA 4.0** ([LICENSE-CC-BY-SA-4.0.txt](LICENSE-CC-BY-SA-4.0.txt)) |
| Original upstream `cdxml-toolkit` code in [`toolkit/`](toolkit) by Hiu Fung Kevin Lee | [MIT License](toolkit/LICENSE); community additions there are [AGPL-3.0-only](toolkit/LICENSE-AGPL-3.0.txt) |

[LICENSING](LICENSING) lists which files fall under which license, and the [third-party notices](toolkit/NOTICE.md) cover the work the toolkit builds on. Both repository licenses are copyleft: modified versions, including ones offered as a network service, must be released under the same terms. ChemDraw, Microsoft Office, agent clients, the MCP Python SDK, RDKit, DECIMER and their dependencies retain their respective licenses and usage terms.

This is an independent community project. It is not affiliated with or endorsed by Revvity, Anthropic, OpenAI, Google, GitHub, Microsoft, Anysphere, the OpenCode maintainers, or the maintainers of the upstream `cdxml-toolkit`, the MCP Python SDK, RDKit or DECIMER.

<p align="right"><a href="#top">⬆️ Back to top</a></p>
