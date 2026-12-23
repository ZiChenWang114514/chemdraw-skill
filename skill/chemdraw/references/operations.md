# 🛠️ Operations

## <a id="when-to-load"></a>📌 When to load

Start with the [health check](#health-check) for a runtime failure, worker timeout, missing ChemScript or DECIMER, or a path problem. For setup, check the [requirements by capability](#requirements-by-capability) and follow [install or upgrade](#install-or-upgrade). Platform-specific details cover ChemDraw COM, [macOS](#macos) and [hosts without ChemDraw](#no-chemdraw-on-this-host).

Use the [tool comparison](#which-tool-when-two-overlap) when two commands overlap. [Agent integration](agent-integration.md) covers host setup and the command line.

## <a id="health-check"></a>🩺 Health check

<!-- example: commands -->
```bash
cdx.py doctor                 # Skill/toolkit/Python versions, missing extras, signature drift, installation manifest, capability matrix
cdx.py doctor --text          # human-readable health summary (add --log latest or --log ERROR_ID to read worker logs)
cdx.py doctor --paths         # also worker-log folder, native lock (mutex on Windows, lock file elsewhere), native temp root, ChemScript path
cdx.py doctor --native        # + ChemScript ping and a temporary CDXML -> PNG render through ChemDraw (COM or macOS)
cdx.py doctor --office        # + PPTX and DOCX ChemDraw-OLE embedding probes (packages built and validated; Office is not opened)
cdx.py doctor --full          # include the complete runtime diagnosis
```

The report is read-only. A skipped probe is not a verified capability. ChemScript is capped at 30 s, native rendering at 75 s and each Office stage at 60 s; timeout cleanup touches only automation processes started by the probe. Exit code 1 means signature drift, a stale interface catalog (`catalog_current` false), a runtime built from another toolkit revision (`runtime_matches_skill` false) or a mismatch against `manifest.json`. `--native` already includes the ChemScript ping; `--chemscript` runs that probe alone.

`skill_version` is the release this Skill copy belongs to (compare it with the repository's Releases page); `toolkit` is the installed runtime package and `runtime_source` the release tag or commit an installed copy builds its runtime from. To upgrade, update the repository checkout (or download the newer release) and re-run `scripts/install.py` with the same `--agent` and `--runtime` options; it replaces the copies in place and moves the old ones to the backup folder.

`cdx.py py <skill>/scripts/smoke_test.py --output-dir NEW_DIR` runs an end-to-end check: name resolution, editable aspirin CDXML, native PNG and raster validation.

`cdx.py py <skill>/scripts/style_gallery.py --output-dir NEW_DIR` draws one Suzuki coupling once per measurement preset and once per house style into NEW_DIR and writes `index.md` listing the files and the conventions applied; it does not render, so render or open the files to compare the styles.

`cdx.py py <skill>/scripts/smoke_all_tools.py --output-dir NEW_DIR` calls every tool once, the way `cdx.py call` does, with the bundled assets and the files earlier calls write. It works offline unless `--network` is given (then name lookups and the DECIMER upload run too); a tool that needs ChemDraw, ChemScript or an optional engine that this computer lacks is skipped with the reason, and the LCMS tools run only with `--lcms-pdf REPORT.pdf ...`. `--only tool1,tool2` runs a subset. `NEW_DIR/report.json` lists each call as pass, fail or skipped, and the exit code is 1 when any call failed. With ChemDraw installed it starts ChemDraw automation many times, so close unsaved ChemDraw and Office work first.

On Windows before any runtime exists, `pwsh <skill>/scripts/check_prerequisites.ps1 -Capabilities core,native` prints a read-only host report (Python, ChemDraw, ChemScript, Office); add `-Json` for machine-readable output.

## <a id="requirements-by-capability"></a>🧰 Requirements by capability

- Portable CDXML and RDKit work: 64-bit Python 3.10–3.13 with the bundled `cdxml_toolkit` runtime (3.14 and newer are not supported by the toolkit yet; the installer picks an older interpreter or takes `--python`). The pinned source is `runtime.json` (`repository`, `commit`, `toolkit_version`).
- Native rendering, CDX conversion and ChemDraw cleanup: licensed desktop ChemDraw. Windows: .NET Framework 4.8 and a working ChemDraw COM registration — either `ChemDraw_x64.Application` (64-bit ChemDraw 23 and later register only that one) or the legacy `ChemDraw.Application`; the toolkit tries both. macOS: ChemDraw for macOS in `/Applications` and the Automation permission ([macOS](#macos)). Confirm activation manually once.
- Molecular comparison and ChemScript: Windows uses the managed and native ChemScript DLLs (`pythonnet`); keep the main runtime 64-bit, and a legacy 32-bit ChemScript needs a separate helper Python (`CHEMSCRIPT_PYTHON`). macOS has no ChemScript; the same commands run on ChemDraw for macOS, OPSIN and RDKit. The raw ChemScript SDK tools (`inspect_chemscript_sdk`, `execute_chemscript_sdk`) reflect the installed SDK on Windows; on macOS they answer an emulated subset of the core classes (structure and reaction data, substructure and common-substructure search, cleanup) and refuse everything else; Linux has none.
- Editable DOCX/PPTX objects: building, inspecting, replacing and extracting them needs only ChemDraw; PDF previews need desktop Word/PowerPoint (activated Microsoft 365 on macOS).
- Recognition: the remote DECIMER API needs no local weights. Local OCSR needs DECIMER weights (below).

Optional dependency groups (`pip` extras) and what fails without them:

| Extra | Packages | Needed for |
| --- | --- | --- |
| `publication` | openpyxl | XLSX tables in data-driven figures |
| `scientific` | numpy, scipy, matplotlib, nmrglue | NMR, plots, `assets/scientific` examples |
| `office` | python-docx, python-pptx, olefile (+ pywin32 on Windows) | Office extraction, embedding, replacement |
| `analysis` | pdfplumber, pymupdf | LCMS PDF/.rpt/.daml/Agilent `report.txt` and NMR PDF reports |
| `image` | opencv-python, pytesseract | image segmentation helpers |
| `chemscript` | pythonnet (Windows); py2opsin (macOS) | ChemScript bridge |
| `decimer` | tensorflow, decimer | local OCSR only |

## <a id="install-or-upgrade"></a>⬆️ Install or upgrade

From a repository checkout, on any OS (preview first, then `--apply`):

<!-- example: commands -->
```bash
python scripts/install.py --agent <name> --runtime              # proposal
python scripts/install.py --agent <name> --runtime --apply      # install; add --python <3.10-3.13> if none is found
python scripts/install.py --destination <other skills folder>/chemdraw --apply
python scripts/install.py --runtime --opsin --apply             # also download the OPSIN JAR (SHA-256 verified)
python scripts/install.py --runtime-only --apply                # only the runtime; installed Skill copies stay as they are
python scripts/install.py --runtime-only --rebuild-runtime --apply   # recreate a venv that no longer starts
python scripts/install.py --runtime --mapping --apply           # also RXNMapper and LocalMapper for map_reaction_atoms (cdx.py install-mappers does the same later)
```

The installer stages and verifies each copy, moves a previous installation to the shared backup folder, restores it on failure, then (with `--runtime`) creates or reuses the shared venv and installs the pinned toolkit with every extra that applies to the OS. It writes `manifest.json` last. Agent presets, folders and the runtime search order are in [agent integration](agent-integration.md).

A manual runtime works too; point `CHEMDRAW_MCP_PYTHON` at it if it is not in a searched location:

```bash
python3 -m venv <venv>
<venv>/bin/python <skill>/scripts/install_runtime.py --extras publication scientific office analysis chemscript
```

On Windows the interpreter is `<venv>\Scripts\python.exe` (create the venv with `py -3.12 -m venv <venv>`). Without a checkout, this route installs the toolkit from the repository and commit pinned in `runtime.json`, so it needs Git and network access once.

`install_runtime.py` builds from the repository's `toolkit/` folder when the Skill sits in a checkout, otherwise from the exact commit in `runtime.json`; `--toolkit-path` selects another toolkit source folder and `--print-requirement` only prints the requirement. Never upgrade the runtime unasked. After a toolkit change:

<!-- example: commands -->
```bash
cdx.py sync --check            # maintainer command, not in `--help`: report stale generated files (without --check, rewrite them and runtime.json)
cdx.py py -m pip install pytest
cdx.py py -m pytest <skill>/tests -q
```

## <a id="installed-skill-consistency"></a>🔁 Installed skill consistency

`manifest.json` (written by the installer) lists a SHA-256 per file; text files are hashed after CRLF→LF normalization, so Git `autocrlf` checkouts do not show false modifications. `cdx.py doctor` reports drift; for details:

<!-- example: commands -->
```bash
cdx.py py <skill>/scripts/check_installation.py                        # installed copy vs its manifest
cdx.py py <skill>/scripts/check_installation.py --source <repo>/skill/chemdraw   # installed copy vs a checkout
cdx.py py <skill>/scripts/check_installation.py --write-manifest       # accept intended local edits
```

## <a id="environment-variables"></a>⚙️ Environment variables

Runtime selection and workers:

- `CHEMDRAW_MCP_PYTHON` — runtime interpreter for `cdx.py` (otherwise the search order in [agent integration](agent-integration.md#runtime))
- `CHEMDRAW_EXE` — explicit ChemDraw executable (on macOS the binary inside the `.app` or the bundle; otherwise `/Applications/ChemDraw*.app` is found)
- `OPSIN_JAR`, `CDXML_TOOLKIT_OPSIN_JAR` — explicit OPSIN JAR (otherwise the one `install.py --opsin` placed beside the shared venv)
- `CHEMDRAW_ENGINE_HOME` — folder with one environment per optional prediction engine (default: `chemdraw-skill/engines` in the user data folder); `cdx.py engines` shows what is there ([engines](engines.md))
- `CHEMDRAW_ENGINE_DEVICE` — `cpu` keeps every engine on the CPU, at install and at run time
- `CHEMDRAW_ACCEL` — `auto` (default), `on` or `off`: whether engine predictions reuse a resident worker (what `--accel` sets); `CHEMDRAW_ACCEL_IDLE` — idle seconds before a resident worker exits (default 180, 5 to 3600); `cdx.py stop-daemons` ends them now ([engines](engines.md#gpu-memory-and-disk))
- `CHEMDRAW_ENGINE_PROCESSES` — number of rule processes a RetroChimera run starts (default: one per 4 GB of free memory beyond the model's 14 GB, up to 4); setting it also skips the free-memory check
- `CHEMDRAW_MAPPER_HOME` — folder with one environment per learned atom-mapping backend (default: `chemdraw-skill/mappers` in the user data folder, beside the shared venv); `cdx.py install-mappers --status` shows what is there
- `CHEMDRAW_NATIVE_TEMP` — writable ASCII-only root for native staging
- `CHEMDRAW_MCP_WORKER_TIMEOUT_SECONDS`, `CHEMDRAW_MCP_WORKER_INPUT_BYTES`, `CHEMDRAW_MCP_WORKER_OUTPUT_BYTES`
- `CHEMSCRIPT_PYTHON` — path to a Windows Python executable with `pythonnet` matching the ChemScript DLL bitness. A helper in a virtual environment is supported.
- `CHEMSCRIPT_CONFIG_PATH` — optional path to the ChemScript JSON configuration. `CHEMSCRIPT_PYTHON` overrides its `python32` entry for the current run.

Confidential or offline work:

- `CHEMDRAW_OFFLINE=1` (also `true`, `yes`, `on`) — nothing leaves the machine: PubChem lookups return no result, the Java runtime for OPSIN is not downloaded, engines, atom mappers and model weights are not installed, DECIMER uploads are refused (the no-upload preflight still works), and the `view_molecule_3d` page uses its built-in renderer instead of loading Mol* from a CDN. Set it in the shell that starts the agent or `cdx.py`; workers inherit it. Local tools (RDKit, OPSIN with an installed Java, ChemDraw, ChemScript, local DECIMER weights) keep working.

Reading structure images ([image reconstruction](image-visual-review.md)):

- `CHEMDRAW_VISION` — `native` (default when unset): the agent transcribes structure images itself, the four recognition tools refuse to run and nothing is uploaded. `assisted` lets the agent use OCSR engines, for a model whose own vision is not reliable for structures; remote engines still need approval and `--confirm-upload`. An unrecognised value falls back to `native` and `vision-route` reports it. `cdx.py vision-route` shows the value in force. Set it in the shell or MCP server entry for that model.

DECIMER (see [decimer-api.md](decimer-api.md)):

- `DECIMER_API_URL` — custom endpoint; requires a matching `approved_origin`
- `DECIMER_API_MAX_IMAGE_BYTES` — default 25 MiB
- `DECIMER_API_MAX_IMAGE_PIXELS` — default 40,000,000
- `DECIMER_API_MAX_RESPONSE_BYTES` — default 2 MiB

Workers also keep `CHEMSCRIPT_*`, `CONDA_PREFIX` and `JAVA_HOME`. Credentials and unrelated shell variables are not forwarded. (`CHEMDRAW_MCP_*` names are the toolkit's own identifiers and apply equally to `cdx.py`.)

## <a id="decimer-weights"></a>🏋️ DECIMER weights

Local recognition runs in the isolated `decimer-local` engine (`cdx.py install-engines decimer-local`, Python 3.10/3.11 + TensorFlow 2.15), which fetches and SHA-256-verifies both official [standard](https://zenodo.org/records/8300489) and [hand-drawn](https://zenodo.org/records/10781330) weight archives (`cdx.py py -m cdxml_toolkit.mcp_runtime.install_decimer_models` remains available for standalone `~/.data/DECIMER-V2` installs). Missing weights are a warning only.

HTTP 502/503/504 from the remote API indicates a gateway or service failure, not a local ChemDraw or model problem. Follow [DECIMER failure diagnosis](decimer-api.md#diagnosing-failed-requests).

## <a id="failure-modes"></a>🆘 Failure modes

`cdx.py` exit codes: `0` the command did what was asked; `1` it failed or was refused (the JSON has `"ok": false`, or one line on stderr says why); `2` the command line is wrong (an unknown flag, command or choice, answered before any runtime starts); `3` there is no toolkit runtime.

- `<tool> takes no argument 'x'` from `cdx.py call`: the key is misspelled or belongs to another tool. The message lists the keys the tool takes; nothing ran.
- `cdx.py: no working cdxml-toolkit runtime found` (`cdx.py doctor` reports `"runtime": "missing"`): the message lists the searched locations and the install commands, and states the 64-bit Python 3.10 to 3.13 rule and the running version. Install a runtime only when the user asked for installation; otherwise report the commands. A venv is skipped when its interpreter no longer starts (base Python removed or blocked); re-run the installer to rebuild it. `cdx.py sig` and `cdx.py --help` work without a runtime.
- `runtime_matches_skill: false` in `cdx.py doctor`, or `unknown tool` from `cdx.py call`: the runtime was built from another toolkit revision than this Skill, so tool names and signatures may differ. Rebuild it as `runtime_hint` says; `cdx.py sync` refuses to run until they match.
- Tool timeout: raise `CHEMDRAW_MCP_WORKER_TIMEOUT_SECONDS` only after confirming the operation is legitimately long-running. `modify_molecule` is limited to 90 s because ChemScript naming and decomposition can be expensive for fused systems; trusted SMILES can be drawn directly when no modification is needed. `cdx.py tools` prints each tool's limit (`timeout=default` uses the worker default).
- `resource_busy` (worker exit code 3): another call holds ChemDraw. All ChemDraw operations share one per-user lock (`cdx.py doctor --paths` shows its name), and on macOS the ChemScript tools take it too, because they drive ChemDraw there. Wait for the other render, conversion or Office call to return, then retry once. In parallel work, run native calls one at a time; parsing, RDKit and CDXML-only calls stay concurrent. Do not raise timeouts, kill ChemDraw or start a second ChemDraw session to get past it.
- `chemdraw_in_use`, or a timeout that ends with “still running: ChemDraw …”: on Windows the toolkit works in a ChemDraw process it starts itself and records in `%LOCALAPPDATA%\chemdraw-skill\launched`. It quits only such a process, and only when no other document is open in it; if a worker is stopped, the next native call closes the recorded process it left, unless that one shows a window. Every other ChemDraw is only named, with its process ID and start time. Save your work and close it, or end it in Task Manager when it has no window; `cdx.py doctor` and `diagnose_runtime` run the same check.
- `worker_launch_failed` with `Permission denied`: on Windows with Python 3.12 or newer, a sandbox that runs commands under a restricted token can create temp folders but not write inside them. The runtime detects this at start-up and creates temp folders with the parent's inherited permissions instead; if a tool still reports it, run `cdx.py py -c "import tempfile; print(tempfile.gettempdir())"` and make that folder writable for the sandbox.
- `invalid_input`: the message says what to fix (a bad argument, a missing file, a missing confirmation such as `confirm_pubchem=True`). Correct the call; the `error_id` log has the traceback.
- `tool_execution_failed` with an `error_id`: read `worker-<id>.log` in the folder printed by `cdx.py doctor --paths`. Detailed exceptions are deliberately kept out of results.
- COM failure: run `cdx.py doctor --native`. Rendering uses a dedicated automation instance (an open interactive ChemDraw is not reused), waits for a stable file and retries one silent `SaveAs`.
- Native path failure: inputs are copied into an ASCII-only workspace before COM calls and published transactionally. `native_ascii_workspace_unavailable`, `native_saveas_silent_failure`, `native_output_missing` and `native_output_invalid` identify failures before publication. Set `CHEMDRAW_NATIVE_TEMP` if the default temp path is unusable.
- `chemdraw_license_unavailable` (HRESULT `-2147221230`): stop native validation and check the product license, Python bitness and COM registration. Showing a hidden window is not an activation fix.
- ChemScript failure: `cdx.py doctor --chemscript`; for one file `cdx.py chemscript-info FILE`. Do not call the private bridge server protocol.
- macOS failures (`chemdraw_automation_not_authorized`, `chemdraw_in_use`, `office_not_ready`, ...): see [macOS](#macos).
- Rendered PNG unchanged after an edit: an old PNG with the same name blocked the write. `cdx.py render` replaces a PNG only when it wrote that exact PNG before (it keeps a render log beside the shared runtime folder); any other existing PNG is refused with its path, and only an explicit `--replace` overrides that. Use `--out-dir NEW_DIR` to keep earlier images. Other routes must write a new name.

- Other worker failures: `tool_cancelled` (the request was cancelled and its processes ended), `worker_output_limit` (output over `CHEMDRAW_MCP_WORKER_OUTPUT_BYTES`; read the log rather than raising the limit), `worker_out_of_memory` (retry once memory is free, same input), `worker_crashed` and `worker_protocol_error` (a runtime defect, not a chemistry result; run `cdx.py doctor`). A native render failure leaves the CDXML for diagnosis, never a validated result. Several OCSR candidates are all reported; the first is not assumed correct.

## <a id="which-tool-when-two-overlap"></a>🔀 Which tool when two overlap

- **Structure image.** Run `cdx.py vision-route` first. Follow the [image review workflow](image-visual-review.md) for native reading. On the assisted route, use `cdx.py ocsr` for a crop, `extract_structures_from_image` for a whole image or `extract_structures_from_document` for a PDF. Check permission before sending anything remotely.
- Render: `cdx.py render` (one ChemDraw session for many files) over `render_to_png`.
- Figure: `draw_figure` from a brief; `publication_figure` for a scope or SAR project kept in a folder; `compose_chemical_figure` only for coordinates you supply; `render_scheme` for compact text.
- Compare: `compare_molecules` for a pair, `batch_compare_molecules` for many.
- Office: `embed_cdxml_in_office` for one new file with one object, `batch_embed_cdxml_in_office` for more.
- Console scripts (`cdxml-*`) skip the worker's timeout and overwrite refusal; use the tool through `cdx.py call`.

## <a id="macos"></a>🍎 macOS

ChemDraw for macOS is driven through AppleScript (`osascript`) instead of COM. The tools, arguments and outputs are the same as on Windows; the differences below are what an agent may see.

- **Permission.** The first native call asks macOS to let the terminal or agent app control ChemDraw (and Word/PowerPoint for PDF previews). If it was denied, the call fails with `chemdraw_automation_not_authorized` (`office_automation_not_authorized`); allow the app under System Settings > Privacy & Security > Automation. Do not loop retries.
- **Hidden instance.** The toolkit launches ChemDraw in the background without a window (`open -g -j`) and quits it afterwards. It records the instances it starts in `~/Library/Caches/chemdraw-skill/launched` and terminates those, and only those, when their owning process died or a quit was blocked by a dialog. Before it does so it asks ChemDraw for its documents: an instance with any document other than the toolkit’s temporary copies, or one that is on screen and does not answer, is shown and left to the user. A ChemDraw the user opened is never quit or killed. A window may flash briefly while ChemDraw opens a document.
- **Fonts.** ChemDraw for macOS stops on a "font is not available" alert when a document names a missing Windows font. Staged copies of CDXML and binary CDX files (including CDX objects extracted from Office documents) replace missing fonts with installed equivalents (SimSun and its Chinese name → Songti SC, SimHei → Heiti SC, Microsoft YaHei → PingFang SC, Calibri → Helvetica Neue, ...); the source file is not changed.
- **ChemScript.** There is no ChemScript for macOS; the toolkit substitutes other engines, so naming style can differ from Windows results.
  - Names → structures: OPSIN first, ChemDraw's Name to Structure as fallback. A name neither recognizes costs about 6 s (ChemDraw's alert is cleared by restarting the hidden instance); the rejection is cached for the session, so repeats fail at once.
  - Structure → name, cleanup and conversion: ChemDraw. Formula, mass, substructure, MCS and overlay: RDKit.
  - `execute_chemscript_sdk` and `inspect_chemscript_sdk` run on an emulation of the members the toolkit uses, and take the same ChemDraw lock as other native calls. Programs written against these members run unchanged; `inspect_chemscript_sdk` lists exactly them, and any other type or member is refused:
    - `StructureData`: `LoadData`, `LoadFile`, `ReadFile`, `MimeTypes`, `Formula`, `Weight`, `ExactMass`, `ElementalAnalysis`, `Inchi`, `TotalCharge`, `ChemicalName`, `WriteData`, `WriteFile`, `CleanupStructure`, `Overlay`, `ContainsSubstructure`, `AtomByAtomSearch`, `Atoms`, `Bonds`
    - `ReactionData`: `LoadData`, `LoadFile`, `Reactants`, `Products`, `Formula`, `WriteData`, `WriteFile`
    - `LargestCommonSubstructure`: `Compute`, `CommonSubstructure`, `AtomMapM1`, `AtomMapM2`
    - The recipes marked `mac` in [recipes-chemdraw.md](recipes-chemdraw.md) pass on ChemDraw for macOS; `PartitionCoefficient` and `Refractivity` (ClogP) have no macOS counterpart.
- **High-resolution PNG on macOS.** For PNG above 300 dpi, the renderer exports ChemDraw SVG and rasterizes it with the system image tool at the requested pixel size. It uses the native PNG dimensions to preserve print size. Bonds and text scale as vectors. Any embedded bitmap retains its original detail. To keep the exported figure scalable, choose SVG.
- **Formats.** ChemDraw for macOS saves CDX, CDXML, PNG (300 dpi), SVG, PDF, TIFF, GIF, JPEG, BMP, EPS, molfile, SDfile, RXN, CML, SKC and TGF. It cannot write EMF; the toolkit converts ChemDraw's SVG export into a vector EMF (paths and text), so OLE previews in DOCX/PPTX and `.emf` outputs stay vector. Drawings whose SVG uses features the converter does not reproduce (arcs, partial transparency, rotated text) fall back to a bitmap EMF wrapping the 300 dpi PNG. PPTX objects also carry the picture in the `mc:Choice` branch so Quick Look and PowerPoint without an OLE server show it.
- **Office.** Building, inspecting, replacing and extracting ChemDraw objects need only ChemDraw. PDF previews of the result run Word/PowerPoint for macOS on a copy in the Office group container; Office must have been started once, signed in and activated. Otherwise the call fails with `office_not_ready` after its timeout: activate Office, or pass `render_pdf_preview=False` where the tool offers it. Office for macOS cannot open embedded ChemDraw objects by double-click. Edit one with `cdx.py office-edit DOCUMENT [--object N]`: it extracts the drawing to `<document>_chemdraw_edit/object_NNN.cdxml` and opens it in ChemDraw; after saving there, `cdx.py office-edit DOCUMENT --finish [--output NEW]` writes a new document with the object replaced, its preview regenerated and its frame resized to the new drawing (`replace_chemdraw_objects_in_office(resize_frames=True)`). The input document is not changed.
- **Captions.** ChemDraw for macOS turns a free caption that reads like a formula (`MeOH`, `Et3N`) into a structure fragment during Clean Up and other menu commands. The toolkit marks captions as plain text in the staged copy for the duration of the command and removes the mark from the output, so reaction roles and caption text are unchanged.
- **ELN cleanup.** The legacy module `cdxml_toolkit/deterministic_pipeline/legacy/eln_cdx_cleanup.py` (its `cleanup_eln_cdx` function is not a registered tool or `cdx.py` command) applies the ACS Document 1996 settings through CDXML (bond length, Arial 10 pt bold captions) before ChemDraw's Clean Up Structure/Reaction, because ChemDraw for macOS cannot apply style sheets from AppleScript. A custom `.cds` `style_path` is read directly (bond length, angles, line widths, label and caption fonts) and applied the same way. ChemDraw opens `.cds`/`.cts` files as untitled stationery, so the toolkit never opens them in ChemDraw (`native_format_unsupported`).
- **Lock and logs.** The ChemDraw lock is the file `~/Library/Caches/chemdraw-skill/native.lock` instead of a Windows mutex, and worker failure logs (`worker-<id>.log`) go to `~/Library/Logs/chemdraw-skill`. `cdx.py doctor --paths` prints both.
- **Errors.** `chemdraw_not_found` (install ChemDraw in `/Applications` or set `CHEMDRAW_EXE`), `chemdraw_in_use` (name conversion only runs in a ChemDraw the toolkit started; close the user's ChemDraw or retry later), `native_timeout` (a dialog is open in ChemDraw), `chemdraw_not_running`, `native_format_unsupported`, `chemdraw_license_unavailable`.

## <a id="remote-http-only-when-asked"></a>🌐 Remote HTTP (only when asked)

`cdx.py py -m cdxml_toolkit.mcp_runtime --transport streamable-http` serves the tools over HTTP, default `127.0.0.1:8029`. Non-loopback listening requires `CHEMDRAW_MCP_HTTP_API_KEY` (at least 32 bytes, bearer header); wildcard hosts additionally need `--allowed-host`. `/health` is public and content-free; `/metrics` (Prometheus) needs the token when authentication is on and never records arguments, molecules, filenames or outputs. The server schedules one ChemDraw COM worker at a time; different ports do not bypass the mutex. Related variables: `CHEMDRAW_MCP_TRANSPORT`, `CHEMDRAW_MCP_HTTP_HOST`, `CHEMDRAW_MCP_HTTP_PORT`, `CHEMDRAW_MCP_HTTP_API_KEY`.

## <a id="no-chemdraw-on-this-host"></a>🆓 No ChemDraw on this host

When `cdx.py doctor` reports native ChemDraw unavailable (Linux, an unlicensed machine, a server), CDXML building (`build`, `draw_molecule`, `render_scheme`), parsing, RDKit, comparison and DECIMER recognition still work; rendering, CDX conversion, cleanup and Office previews do not. Say so at the start, deliver the CDXML marked as an unrendered draft, and ask the user to open it in ChemDraw. An RDKit picture may help your own check, but label it as such and never present it as the native render.

## <a id="do-not-use-directly"></a>⛔ Do not use directly

Do not launch private ChemScript server commands, call ChemDraw COM outside the worker, or bypass the tool registry.
