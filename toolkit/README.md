# 🧰 Bundled toolkit (`cdxml_toolkit`)

`cdxml_toolkit` is the chemistry runtime behind the [ChemDraw Skill](../README.md). It draws and reads editable structures, runs native ChemDraw and Office operations through isolated workers, and exposes them to agents through the command line and MCP.

[Set up the Skill](../docs/guide.md) / [Find a command](#command-line) / [Browse MCP tool profiles](#tool-profiles)

From the repository root, build the shared runtime and check it through the Skill’s entry point.

```bash
python scripts/install.py --runtime --apply
python skill/chemdraw/scripts/cdx.py doctor --text
```

![Single-step Buchwald coupling with a reagent drawn above the reaction arrow](experiments/scheme_dsl/showcase/01_buchwald_linear.png)

[Edit this reaction in ChemDraw](experiments/scheme_dsl/showcase/01_buchwald_linear.cdxml) / [Read its YAML source](experiments/scheme_dsl/showcase/01_buchwald_linear.yaml) / [Compare other layouts](experiments/scheme_dsl/showcase/INDEX.md)

## <a id="what-it-provides"></a>✨ What it provides

| Area | Practical result |
| --- | --- |
| Chemistry grounding | Resolve names, abbreviations, CAS numbers, formulas and recognized image candidates through databases, ChemScript, OPSIN or DECIMER. |
| Controlled structure work | Compare molecules, apply named transformations, preserve stereochemistry and inspect MCS-based structural differences. |
| ChemDraw output | Draw molecules, clean or merge schemes, convert CDX/CDXML and render native PNG or SVG files. |
| Laboratory figures | Native TLC objects and Rf measurement; editable apparatus assembled from installed ChemDraw templates. |
| Scientific data | Peak picking and selected-region integration for processed 1D NMR; editable numerical plots. No automatic atom assignment or complete FID pipeline. |
| Office workflows | Extract, inspect, replace and batch-embed editable ChemDraw OLE objects in PowerPoint and Word, and fill templates. |
| Experiment workflows | Parse ELN exports, SciFinder RDF, LCMS (Waters PDF, OpenLynx .rpt, Shimadzu .daml, Agilent report.txt) or NMR reports and assemble structured lab-book material. |
| Agent service | Run through stdio locally or authenticated Streamable HTTP for a trusted remote computer. |

## <a id="how-the-runtime-works"></a>⚙️ How the runtime works

- Tool calls run in subprocess workers with hard timeouts and structured errors. Unexpected exceptions are logged to `%LOCALAPPDATA%\chemdraw-skill\logs` (or the temp folder) and returned as an `error_id`, never as raw tracebacks.
- ChemDraw, Word and PowerPoint automation share one serialized native-resource mutex.
- Output-producing tools validate artifacts and refuse to replace existing files unintentionally.
- Metrics record counts, durations, timeouts and failures without tool arguments or molecular content.
- `get_toolkit_capabilities` reports the available local features before an agent chooses a workflow.

## <a id="tool-profiles"></a>🗂️ Tool profiles

| Profile | Tools | Focus |
| --- | ---: | --- |
| `standard` (default) | 27 | Core tools, figure drawing, RDKit workbench, remote DECIMER recognition, checks, diagnosis and the two interactive apps |
| `full` | 71 | Complete local and remote collection |
| `core` | 16 | The 15 compatible core tools plus `get_toolkit_capabilities` |
| `office` | 21 | Office inspection, replacement, templates and batch embedding |
| `analysis` | 21 | Experiment discovery, LCMS series, lab books, SciFinder RDF and scientific workflows |
| `chemscript` | 22 | Molecule comparison, controlled ChemScript SDK access and ChemDraw chemical properties |

`codex` is accepted as an alias of `full`, so existing client configurations keep working. The generated [MCP tool reference](docs/mcp-tools.md) and [JSON schema](docs/mcp-schema.json) contain the exact live signatures; CI rejects drift.

## <a id="command-line"></a>⌨️ Command line

| Command | Purpose |
| --- | --- |
| `cdxml-mcp` | MCP runtime (`standard` profile by default; `--profile full` lists every tool) |
| `cdxml-mcp-core` | Compatible 15-tool core server |
| `cdxml-doctor` | Read-only diagnostics, explicit ChemScript setup (`--configure-chemscript`) and, with `--tests`, the test suite |
| `cdxml-render` | Render JSON, YAML or compact text to CDXML |
| `cdxml-image` | Render CDXML to PNG or SVG |
| `cdxml-merge` / `cdxml-layout` | Merge schemes or clean reaction layout |
| `cdxml-ole` | Embed editable ChemDraw objects in PPTX or DOCX |
| `cdxml-lcms` / `cdxml-nmr` | Parse instrument reports |
| `cdxml-mcp-docs` | Regenerate the Markdown and JSON tool references |

Inside the Skill, `cdx.py call TOOL` and `cdx.py py -m MODULE` both select the runtime interpreter.

- **Draw a scheme.** Start with the [rendered examples](experiments/scheme_dsl/showcase/INDEX.md). The renderer accepts YAML, reaction JSON and compact text.
- **Read a scheme.** Find the structures and steps returned by `read_scheme` in the [scheme reader reference](docs/scheme_reader_assets.md).
- **Work with measurements.** The [scientific drawing guide](docs/scientific-workflows.md) runs the TLC, apparatus, NMR, plot and mechanism examples from `docs/examples/scientific`.
- **Find an interface.** Browse the [tool signatures](docs/mcp-tools.md), [Python inventory](docs/public-inventory.md) or [reviewed exclusions](docs/reviewed-exclusions.md) for symbols without a public tool.

## <a id="streamable-http"></a>🌐 Streamable HTTP

Stdio is the local default. An activated Windows workstation can serve a trusted remote computer:

```powershell
$env:CHEMDRAW_MCP_HTTP_API_KEY = "generate-a-long-random-value"
cdxml-mcp --transport streamable-http --host 0.0.0.0 --port 8029 `
  --allowed-host chemdraw-host.example:8029 `
  --allowed-origin https://trusted-client.example
```

Remote binding requires a bearer key and an explicit host list. `/health` contains no molecule data; `/metrics` requires authentication when the server is remotely reachable. The built-in listener has no TLS; use an encrypted tunnel or HTTPS reverse proxy. See the [security policy](../.github/SECURITY.md).

## <a id="development"></a>🛠️ Development

Requires 64-bit Python 3.10–3.13. From this folder:

```powershell
python -m pip install -e ".[dev,windows,office,publication,analysis,image,scientific]"
python -m pytest -m "not network" -q
python -m cdxml_toolkit.mcp_runtime.generate_reference --markdown docs/mcp-tools.md --json docs/mcp-schema.json
python -m build
python -m twine check dist/*
```

Hosted CI runs Windows with Python 3.13 and Ubuntu with Python 3.12 on MCP SDK 2.x. Native ChemDraw, ChemScript, Word and PowerPoint checks run by hand on a licensed Windows workstation with `cdx.py doctor --native --office --chemscript`. See the [contribution guide](../.github/contributing.md), the [security policy](../.github/SECURITY.md) and the [maintenance guide](docs/maintenance.md).

## <a id="provenance-and-license"></a>⚖️ Provenance and license

The package started as Hiu Fung Kevin Lee's [`cdxml-toolkit`](https://github.com/leehiufung911/cdxml-toolkit), was continued as the community project `cdxml-toolkit-community`, and is now maintained inside this repository. Its complete Git history was imported with `git subtree`. The original commits stored files at their old repository root, so a path-filtered `git log -- toolkit` does not list them; `git log --oneline "$(git log --format=%H -1 --grep=git-subtree-dir)^2"` does. The distribution name `cdxml-toolkit-community` and the import package `cdxml_toolkit` are unchanged for compatibility.

- Original author: Hiu Fung Kevin Lee ([@leehiufung911](https://github.com/leehiufung911))
- Maintainer: [ZiChenWang114514](https://github.com/ZiChenWang114514)
- License: upstream code under [MIT](LICENSE); community additions by ZiChenWang114514 under [AGPL-3.0-only](LICENSE-AGPL-3.0.txt); third-party data notices in [NOTICE.md](NOTICE.md)

The original project was directed by Hiu Fung Kevin Lee, a PhD organic chemist, and documented as built and tested with Claude Code (Opus 4.6).
