<a id="top"></a>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./assets/readme/hero-dark.svg">
    <img src="./assets/readme/hero.svg" width="100%" alt="ChemDraw Skill. Three native drawings show a boscalid route, vitamin B12 and a bioisostere edit in different publication styles.">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/validate-dark.svg"><img src="./assets/readme/badges/validate.svg" height="26" alt="Validate workflow"></picture></a>
  <a href="https://zichenwang114514.github.io/chemdraw-skill/en/lab/"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/lab-dark.svg"><img src="./assets/readme/badges/lab.svg" height="26" alt="Molecule Lab"></picture></a>
  <a href="#requirements"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/python-dark.svg"><img src="./assets/readme/badges/python.svg" height="26" alt="Python 3.10–3.13"></picture></a>
  <a href="docs/guide.md#platform-support"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/platform-dark.svg"><img src="./assets/readme/badges/platform.svg" height="26" alt="Windows, macOS, Linux"></picture></a>
  <a href="LICENSING"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/license-dark.svg"><img src="./assets/readme/badges/license.svg" height="26" alt="AGPL-3.0-only + CC BY-SA 4.0"></picture></a>
</p>

<p align="center">
  <a href="README.zh-cn.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-zh-dark.svg"><img src="./assets/readme/badges/nav-zh.svg" height="26" alt="&#31616;&#20307;&#20013;&#25991;"></picture></a>
  <a href="#quick-start"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-start-dark.svg"><img src="./assets/readme/badges/nav-start.svg" height="26" alt="Quick start"></picture></a>
  <a href="#gallery"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-gallery-dark.svg"><img src="./assets/readme/badges/nav-gallery.svg" height="26" alt="Gallery"></picture></a>
  <a href="#what-you-can-ask-for"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-task-dark.svg"><img src="./assets/readme/badges/nav-task.svg" height="26" alt="By task"></picture></a>
  <a href="docs/guide.md"><picture><source media="(prefers-color-scheme: dark)" srcset="./assets/readme/badges/nav-guide-dark.svg"><img src="./assets/readme/badges/nav-guide.svg" height="26" alt="User guide"></picture></a>
</p>

**ChemDraw Skill** turns a reaction description, a substrate table or a published figure into **editable ChemDraw files**. Open the `.cdxml` file to change individual bonds, labels and arrows. Use the saved structure and a native preview to check the result.

## <a id="quick-start"></a>🚀 Quick start

**Install the Skill.** Send this line to Claude Code, Codex or another agent that can run shell commands.

```text
Install ChemDraw Skill by following https://zichenwang114514.github.io/chemdraw-skill/install.md
```

<!-- prerequisites -->
<details>
<summary>What you need to run the example</summary>

The installer runs on Python 3.9 or later. Use 64-bit Python 3.10–3.13 and allow about 760 MB for the shared runtime. You can create and inspect editable CDXML on Windows, macOS and Linux. Native PNG export requires activated desktop ChemDraw on Windows or macOS.

By default the installer adds all six groups on Windows and macOS (publication, scientific, office, analysis, image, chemscript); on Linux it leaves out office and chemscript. For a smaller install, `--extras` alone selects only the core, and `--extras publication office` selects two groups. Offline IUPAC resolution uses `--opsin` and Java. OCR uses Tesseract. See [installation options](docs/guide.md#first-time-setup).

</details>

**Then ask for a reaction scheme.** If the agent cannot find the Skill, start a new session. The conditions and yield below are example inputs.

> Draw aspirin from salicylic acid and acetic anhydride. Put “H₂SO₄ (cat.)” above the arrow and “rt, 2 h” below it. Label the yield 85%, save the scheme as editable CDXML, and export a PNG if native ChemDraw is available.

[![ChemDraw displays the two reactants, the annotated reaction arrow and aspirin as product 2.](assets/readme/draw/scheme.png)](toolkit/tests/runtime/data/aspirin-step.cdxml)

[Editable example](toolkit/tests/runtime/data/aspirin-step.cdxml) &nbsp;/&nbsp; [JSON brief and drawing command](docs/guide.md#one-command-figures)

**Check the saved example.** The drawing shows two reactants and one product. The balance check reports `balanced: false` because acetic acid is missing from the product side.

<details>
<summary>Run the structure and balance checks locally</summary>

With the runtime installed, run these commands from the repository root. The first reads the saved structures. The second checks the reaction balance.

```bash
python skill/chemdraw/scripts/cdx.py inspect toolkit/tests/runtime/data/aspirin-step.cdxml
python skill/chemdraw/scripts/cdx.py report --balance toolkit/tests/runtime/data/aspirin-step.cdxml
```

</details>

## <a id="gallery"></a>🖼️ Gallery

### Rebuild a paper scheme

[![ChemDraw reconstruction of a multistep paper scheme with compound labels 13a through 17a/17b.](assets/readme/gallery/paper-scheme-chemdraw.png)](assets/readme/paper-replica/replica.cdxml)

All five structures read back from this CDXML match the reviewed reference structures. The original and the native render still differ in lettering, arrowheads and line geometry.

[Source image](assets/readme/paper-replica/original.png) &nbsp;/&nbsp; [Editable CDXML](assets/readme/paper-replica/replica.cdxml) &nbsp;/&nbsp; [Verification and limits](assets/readme/paper-replica/provenance.json)

### Draw in a journal or group style

[![Published radical-probe reaction redrawn with the Studer group's red highlight on the newly formed bond.](assets/readme/gallery/house-style-chemdraw.png)](docs/guide.md#journal-and-group-house-styles)

Compare **28 house styles** measured from **179 openly licensed figures**. The gallery pairs reference images with native drawings and indexes **47 literature replicas**. Each style card records the source of its conventions.

[Browse the style gallery](showcase/house-styles/gallery/README.md) &nbsp;/&nbsp; [Studer group style card](showcase/house-styles/studer_group/README.md)

### More editable examples

| Figure | Open the files |
| --- | --- |
| Patent Markush structure with variable rings | [Source and rebuild side by side](assets/readme/markush/comparison.png) / [CDXML](assets/readme/markush/markush.cdxml) / [Known differences](assets/readme/markush/provenance.json) |
| Reaction mechanism with electron arrows and counterions | [Native render](assets/readme/mechanism/native.png) / [CDXML](assets/readme/mechanism/mechanism.cdxml) / [Readback record](assets/readme/mechanism/provenance.json) |
| ACS Document 1996 lecture drawing | [Drawing spec](skill/chemdraw/assets/acs1996/example.json) / [CDXML](skill/chemdraw/assets/acs1996/example.cdxml) / [Native render](skill/chemdraw/assets/acs1996/example.png) |
| TLC plate and reflux apparatus | [Native drawings and example inputs](docs/guide.md#scientific-drawings-demo) |

## <a id="what-you-can-ask-for"></a>🧪 What you can ask for

| Starting material | Workflow |
| --- | --- |
| Compound name, SMILES or reaction brief | [Draw or edit a molecule](skill/chemdraw/references/molecules.md) / [Build a reaction scheme](skill/chemdraw/references/scheme-drawing.md) |
| CSV or Excel substrate table | [Prepare a scope or SAR figure](skill/chemdraw/references/data-driven-figures.md) |
| Paper crop or patent claim | [Reproduce a paper figure](docs/guide.md#reproduce-a-paper-figure) / [Draw a Markush structure](skill/chemdraw/references/markush.md) |
| Reaction or analytical data | [Calculate stoichiometry, HRMS and SI tables](docs/guide.md#reaction-calculator-and-chemistry-reports) |
| Structures for prediction | [Explore 15 opt-in engines for OCSR (reading structures from images), retrosynthesis and NMR](docs/guide.md#prediction-and-analysis-engines) |
| Word or PowerPoint file | [Inspect, embed or replace editable ChemDraw objects](skill/chemdraw/references/office.md) |

For structure-sensitive work, the Skill traces each molecule to the input, a resolver or a reviewed image. Readback checks the saved chemistry. A native render lets you inspect label placement, crossings and arrow direction. [How saved files are checked](skill/chemdraw/references/figure-validation.md)

## <a id="requirements"></a>🧰 Requirements

| Output | Software |
| --- | --- |
| Editable CDXML, structure checks and batch reports | 64-bit Python 3.10–3.13 on Windows, macOS or Linux |
| Native PNG or binary CDX | Activated ChemDraw on Windows or macOS |
| Interactive stoichiometry and editable Office objects | Host requirements vary by operation. [Platform support](docs/guide.md#platform-support) |

<details>
<summary>Manual installation, supported agents and optional components</summary>

The installer runs with Python 3.9+ and locates a supported runtime interpreter. Run from a terminal. Omit `--apply` to preview the destination folders. On macOS and Linux, use `python3` in place of `python`.

```bash
git clone https://github.com/ZiChenWang114514/chemdraw-skill.git
cd chemdraw-skill
python scripts/install.py --agent claude agents --runtime --apply
python skill/chemdraw/scripts/cdx.py doctor --text
```

- **Agent folders.** `claude` selects Claude Code. `agents` selects the shared Agent Skills folder used by Codex, Gemini CLI, GitHub Copilot, Cursor and OpenCode. Individual targets include `gemini`, `copilot`, `cursor`, `opencode`, `kimi` and `pi`.
- **Companion folder.** The installer also writes `chemdraw-figures` beside `chemdraw`: a data-only library of 97 editable figures from 50 papers, used as style references.
- **Other clients.** `codex`, `zcode`, `dsh`, `qoder`, `codebuddy`, `lingma`, `comate`, `bailian`, `qwen`, `trae`, `windsurf`, `cline`, `roo`, `goose`, `kiro`, `aider`, `amp`, `continue`, `zed`, `openhands`, `antigravity`, `codegeex`.
- **Project installs and MCP.** `--project <repo>` installs in a project. `--destination <folder>` selects another location. With `--agent` and the runtime, `--mcp` also registers the server in the agent's user-level configuration. [Agent integration](skill/chemdraw/references/agent-integration.md)
- **Shared runtime.** Choose an interpreter with `--python` or update the existing runtime with `python scripts/install.py --runtime-only --apply`. The latter also installs the runtime for the [Claude Code plugin archive](skill/chemdraw/references/agent-integration.md#claude-code-plugin). [Setup and upgrades](docs/guide.md#first-time-setup)
- **Optional tools.** `--mapping` installs atom mappers in separate environments. Engines are installed individually on request. [Engine requirements](skill/chemdraw/references/engines.md) / [Editor extension](vscode/README.md)

</details>

## <a id="documentation"></a>📚 Documentation

- **Using the Skill** — [Setup and troubleshooting](docs/guide.md) / [Command cheat sheet](docs/guide.md#cdxpy-command-cheat-sheet) / [Chinese quick start](docs/zh-cn.md)
- **Integrating it** — [Skill entry point](skill/chemdraw/SKILL.md) / [Python toolkit](toolkit/README.md) / [MCP tool reference](toolkit/docs/mcp-tools.md)
- **Contributing** — [Contribution guide](.github/contributing.md) / [Security policy](.github/SECURITY.md) / [Website development](docs/website.md) / [CI status](https://github.com/ZiChenWang114514/chemdraw-skill/actions/workflows/validate.yml)

## <a id="license"></a>⚖️ License

| Part | License |
| --- | --- |
| Code and scripts written for this repository by ZiChenWang114514 | **GNU AGPL-3.0-only** ([LICENSE](LICENSE)) |
| Prompts, house-style cards, documentation and website content | **CC BY-SA 4.0** ([LICENSE-CC-BY-SA-4.0.txt](LICENSE-CC-BY-SA-4.0.txt)) |
| Original upstream `cdxml-toolkit` code in [`toolkit/`](toolkit) by Hiu Fung Kevin Lee | [MIT License](toolkit/LICENSE); community additions there are [AGPL-3.0-only](toolkit/LICENSE-AGPL-3.0.txt) |

[LICENSING](LICENSING) lists which files fall under which license, and the [third-party notices](toolkit/NOTICE.md) cover the work the toolkit builds on. ChemDraw, Microsoft Office, agent clients, the MCP Python SDK, RDKit, DECIMER and their dependencies retain their respective licenses and usage terms.

This is an independent community project. It is not affiliated with or endorsed by Revvity, Anthropic, OpenAI, Google, GitHub, Microsoft, Anysphere, the OpenCode maintainers, or the maintainers of the upstream `cdxml-toolkit`, the MCP Python SDK, RDKit or DECIMER.

<p align="right"><a href="#top">⬆️ Back to top</a></p>
