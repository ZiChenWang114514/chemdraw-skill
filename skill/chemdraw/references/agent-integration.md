# 🔌 Agent integration

Setup, including the inline 2D studio and 3D viewer for coding agents. Drawing tasks do not need the other sections. From a repository checkout, [install the Skill for an agent](#install-for-an-agent) that can read files and run shell commands. The open Agent Skills layout contains `SKILL.md`, `references/`, `scripts/` and `assets/`. The [runtime](#runtime) supplies the toolkit, and [command permissions](#command-permissions) describe what the host needs to allow.

Image reconstruction needs vision or a human reviewer. Native output needs licensed desktop ChemDraw with COM on Windows or AppleScript on macOS. On the first macOS call, grant the requested [Automation permission](operations.md#macos).

## <a id="install-for-an-agent"></a>🚀 Install for an agent

From a repository checkout, `scripts/install.py` copies the Skill into each agent's Skill folder and can build the shared toolkit runtime. It prints a JSON proposal first; add `--apply` to install.

```bash
python scripts/install.py --agent claude agents --runtime          # proposal
python scripts/install.py --agent claude agents --runtime --apply  # install
python scripts/install.py --agent copilot --project <repo> --apply # project-scoped copy
python scripts/install.py --destination <any skills folder>/chemdraw --apply
```

| `--agent` | User folder | Project folder (`--project DIR`) | Typical readers |
| --- | --- | --- | --- |
| `claude` | `~/.claude/skills/` | `.claude/skills/` | Claude Code; also read by GitHub Copilot and OpenCode |
| `agents` | `~/.agents/skills/` | `.agents/skills/` | The shared folder of the Agent Skills convention: Codex, Gemini CLI, GitHub Copilot, Cursor, OpenCode and others |
| `codex` | `~/.agents/skills/` | `.agents/skills/` | Alias for `agents` (Codex CLI and app) |
| `gemini` | `~/.gemini/skills/` | `.gemini/skills/` | Gemini CLI |
| `antigravity` | `~/.gemini/antigravity/skills/` | `.agent/skills/` | Antigravity |
| `copilot` | `~/.copilot/skills/` | `.github/skills/` | GitHub Copilot (VS Code and CLI) |
| `cursor` | `~/.cursor/skills/` | `.cursor/skills/` | Cursor |
| `windsurf` | `~/.codeium/windsurf/skills/` | `.windsurf/skills/` | Windsurf |
| `opencode` | `~/.config/opencode/skills/` | `.opencode/skills/` | OpenCode |
| `kimi` | `~/.kimi-code/skills/` | `.kimi-code/skills/` | Kimi Code CLI & Desktop app (`--mcp` writes `~/.kimi-code/mcp.json` & `~/.kimi/mcp.json`) |
| `zcode` | `~/.zcode/skills/` | `.zcode/skills/` | ZCode CLI & ZCode GUI (`--mcp` updates `mcp.servers` in `~/.zcode/cli/config.json`) |
| `dsh` | `~/.dsh/skills/` | `.dsh/skills/` | DeepSeek Harness CLI & Web UI (`--mcp` updates `~/.dsh/cordis.patch.yml`) |
| `qoder` | `~/.qoder/skills/` | `.qoder/skills/` | Qoder & Qoder CN IDE (`~/.qoder-cn/skills/`, `--mcp` writes `mcp.json`) |
| `codebuddy` | `~/.codebuddy/skills/` | `.codebuddy/skills/` | CodeBuddy & WorkBuddy (`--mcp` writes `~/.codebuddy/mcp.json`) |
| `lingma` | `~/.lingma/skills/` | `.lingma/skills/` | Tongyi Lingma |
| `comate` | `~/.comate/skills/` | `.comate/skills/` | Baidu Comate |
| `bailian` | `~/.bailian/skills/` | `.bailian/skills/` | Bailian CLI |
| `codegeex` | `~/.codegeex/skills/` | `.codegeex/skills/` | CodeGeeX |
| `pi` | `~/.pi/agent/skills/` | `.pi/skills/` | pi; also reads `~/.agents/skills/`; runs shell commands without asking |
| `cline` | `~/.cline/skills/` | `.cline/skills/` | Cline CLI & VS Code extension |
| `roo` | `~/.roo/skills/` | `.roo/skills/` | Roo Code VS Code extension |
| `goose` | `~/.config/goose/skills/` | `.goose/skills/` | Goose CLI & Desktop |
| `trae` | `~/.trae/skills/` | `.trae/skills/` | Trae, Trae CN & Trae Solo |
| `kiro` | `~/.kiro/skills/` | `.kiro/skills/` | Kiro IDE & CLI |
| `aider` | `~/.aider/skills/` | `.aider/skills/` | Aider (`--mcp` adds `SKILL.md` to `~/.aider.conf.yml`) |
| `amp` | `~/.config/agents/skills/` | `.agents/skills/` | Sourcegraph Amp CLI |
| `qwen` | `~/.qwen/skills/` | `.qwen/skills/` | Qwen Code CLI |
| `continue` | `~/.continue/skills/` | `.continue/skills/` | Continue CLI (`cn`) & IDE |
| `zed` | `~/.zed/skills/` | `.zed/skills/` | Zed Editor |
| `openhands` | `~/.openhands/skills/` | `.openhands/skills/` | OpenHands |

Pass `--mcp` with `--apply` (for example `python scripts/install.py --agent codex cursor windsurf goose cline --runtime --mcp --apply`) to automatically register or update the `cdxml-toolkit` MCP server configuration in each harness's native TOML, YAML or JSON config file. This is user-level configuration: `--mcp` does nothing together with `--project` or `--destination`, and it registers a server only when the runtime exists and holds the toolkit (`skipped` in the report otherwise). Only the `cdxml-toolkit` entry changes and the previous file is kept under `backups/configs`. An existing entry gets the new interpreter and keeps your other settings (arguments such as `--profile full`, environment variables, timeouts, disabled state). A file with comments in JSON, or with the entry in a form the installer cannot edit safely (it starts the server through a launcher or URL, or uses a YAML anchor), is left as it is; the report then says `manual` and gives the entry to add.

Discovery folders change between agent releases; check your agent's documentation when a copy is not picked up, and use `--destination` for any folder not listed. An agent that reads several of these folders may list the Skill once per copy; keep only the copies it needs.

**Agents without Skill discovery.** Copy the Skill anywhere (`--destination`) and add one line to the agent's instruction file (`AGENTS.md`, `GEMINI.md`, `.cursor/rules/*.mdc`, `.github/copilot-instructions.md`, a system prompt):

```text
For chemical structures, reactions, ChemDraw/CDXML files or chemistry figures, read <skill>/SKILL.md first and follow it.
```

## <a id="claude-code-plugin"></a>🧩 Claude Code plugin

Each [release](https://github.com/ZiChenWang114514/chemdraw-skill/releases) carries `chemdraw-skill-plugin-<tag>.zip`, the same Skill packaged as a Claude Code plugin. Use it instead of the copy in `~/.claude/skills/`, not beside it.

1. Unpack the zip into a folder that stays. `<plugin>` below is its `chemdraw-skill` folder, which holds `.claude-plugin/`, `skills/` and `MANIFEST.json`.
2. Start Claude Code with `claude --plugin-dir "<plugin>"`. The option applies to that session, so give it at each start.
3. Build the runtime once. This needs a 64-bit Python 3.10-3.13, Git and network access, and no repository checkout: create the shared venv with `python -m venv "<venv>"` at the location named under [Runtime](#runtime), then run `"<venv python>" "<plugin>/skills/chemdraw/scripts/install_runtime.py" --extras publication scientific office analysis image chemscript`. Leave out `office` and `chemscript` on Linux.
4. Check it with `python "<plugin>/skills/chemdraw/scripts/cdx.py" doctor`.

To upgrade, replace `<plugin>` with the folder from the newer zip and run `install_runtime.py` from it again with the same interpreter. It replaces a toolkit built from another commit and ends with an error when the installed toolkit still differs from the one the Skill needs.

## <a id="runtime"></a>🐍 Runtime

All copies share one toolkit venv: `%LOCALAPPDATA%\chemdraw-skill\venv` on Windows, `$XDG_DATA_HOME/chemdraw-skill/venv` (default `~/.local/share/...`) elsewhere. `--runtime-dir` puts it somewhere else. Whenever the search below would not pick the venv the installer just built (a custom `--runtime-dir`, or an older `chemdraw-venv` beside the Skill folder that would win), the installer writes `runtime.local.json` into each copy, and into the repository checkout it was run from, so the Skill uses the new venv; when the search already picks it, a leftover `runtime.local.json` is removed instead. A set `CHEMDRAW_MCP_PYTHON` still comes first, and the installer's report says so. Replaced installations are moved to `chemdraw-skill/backups/` in the same data folder, outside every Skill folder, with a `BACKUP_ORIGIN.txt` naming where they came from.

`cdx.py` looks for the runtime in this order and re-launches itself there when started from any other Python 3.9+ (a candidate whose interpreter no longer starts, for example a venv whose base Python was removed, is skipped):

1. `CHEMDRAW_MCP_PYTHON`
2. `runtime.local.json` in the Skill folder
3. a `chemdraw-venv` folder beside the Skill folder (older layout; still honored and reused by the installer)
4. the shared venv above
5. a conda environment named `cdxml` (from `~/.conda/environments.txt`)

## <a id="command-permissions"></a>🔐 Command permissions

Every Skill action is one command prefix, so a single allowlist entry stops repeated approval prompts. Allow `python <skill>/scripts/cdx.py` in your agent's command allowlist (use the interpreter name you actually run: `python3`, `python` or `py`). For example, in Claude Code `settings.json`:

<!-- example: fragment -->
```json
{"permissions": {"allow": ["Bash(python ~/.claude/skills/chemdraw/scripts/cdx.py:*)"]}}
```

This entry also allows `cdx.py py`, which runs any Python script or `-c` code in the runtime, so it grants as much as allowing that Python interpreter. Where that is too broad, allow the specific subcommands instead, each as its own entry in the same form as the line above: `Bash(python ~/.claude/skills/chemdraw/scripts/cdx.py call:*)`, `Bash(python ~/.claude/skills/chemdraw/scripts/cdx.py render:*)` and `Bash(python ~/.claude/skills/chemdraw/scripts/cdx.py doctor:*)`, and approve `cdx.py py` calls one at a time.

## <a id="why-the-command-line-instead-of-mcp"></a>⌨️ Why the command line instead of MCP

- `cdx.py call` runs every registered tool through the same isolated worker an MCP server would use: worker timeout, native ChemDraw lock, input/output limits and the JSON result envelope are unchanged.
- Large results go to a file and only a summary is printed, so tool output does not flood the conversation.
- No resident server, no client registration to keep in sync, nothing to restart after an upgrade, and it works in every agent that has a shell.

An MCP server remains available for clients that want typed tool calls. Register the runtime interpreter (the `"runtime"` value printed by `cdx.py doctor`) with no profile flag for the `standard` set (the core tools plus `draw_figure`, `rdkit_workbench`, the checking and diagnosis tools and the two interactive apps), or add `"--profile", "full"` to the arguments to list every tool. `cdx.py call` reaches every tool either way. Most clients accept the common `mcpServers` JSON shape:

<!-- example: fragment -->
```json
{"mcpServers": {"cdxml-toolkit": {"command": "<runtime-python>", "args": ["-m", "cdxml_toolkit.mcp_runtime"]}}}
```

TOML-configured clients use the same command and arguments:

```toml
[mcp_servers.cdxml-toolkit]
command = "<runtime-python>"
args = ["-m", "cdxml_toolkit.mcp_runtime"]
```

Command-line registration, for example `claude mcp add --scope user cdxml-toolkit -- <runtime-python> -m cdxml_toolkit.mcp_runtime`. For a remote Windows host, see the HTTP section of [operations](operations.md).

## <a id="shell-quoting"></a>💲 Shell quoting

On PowerShell or `cmd.exe`, prefer `cdx.py resolve`, `cdx.py inspect`, `cdx.py report`, `cdx.py draw --reaction`, or `-a KEY=VALUE` on `cdx.py call` to avoid JSON quoting; for complex nested dicts, put them in a file and pass `--args`. `cdx.py COMMAND --help` lists every flag.

## <a id="subagents"></a>👥 Subagents

Subagents load the same Skill. Give them the `cdx.py` command form, never a guessed interpreter path. Native work is serialized by the ChemDraw lock however many agents run.

## <a id="inline-2d-studio-across-coding-agents"></a>🖌️ Inline 2D studio across coding agents

Every coding agent renders interactive tools through one of five host surfaces; `open_drawing_studio` and `cdx.py studio` emit the artifacts for all five from one shared HTML fragment core:

1. **MCP Apps & Apps SDK hosts (`Cursor`, `VS Code` / `GitHub Copilot`, `Goose`, `Windsurf`, `Codex` MCP Apps)**: calling the MCP tool `open_drawing_studio` returns `CallToolResult.structuredContent` alongside `_meta.ui.resourceUri` (`ui://cdxml-toolkit/drawing-studio.html`, `text/html;profile=mcp-app`) and `_meta["openai/outputTemplate"]`, mounting the interactive 2D board inline inside the tool card.
2. **Inline `visualize` fragment hosts (`Codex` Desktop & `ZCode` GUI)**: write a pure HTML fragment (no `<html>`/`<head>`/`<body>` tags) into a writable session directory via `cdx.py studio blank --no-browser --fragment <workdir>/chemdraw-studio.html`, then emit the host's single-line `visualize` reference (`path` set to the absolute fragment path, `"mode":"wide"` — `::visualize{...}` in ZCode GUI) so the 2D board mounts directly inside the answer bubble with `widgetState` persistence and follow-up prompt dispatch (`window.zcode` / host bridge).
3. **Artifact-embed & VSIX IDE hosts (`Antigravity`, `VS Code`, `Cursor`, `Windsurf`, `Qoder`, `Trae`, `Kiro`, `Cline`, `Roo Code`, `Kimi Code` IDE)**: in Antigravity emit `<agent-embed src="file:///<artifact_dir>/chemdraw-studio.html"></agent-embed>`; in any VS Code-family IDE run `python vscode/scripts/build_vsix.py --install-all`, which builds `vscode/dist/chemdraw-studio-0.7.0.vsix` and installs it to open `.cdxml`/`.mol` directly as 2D canvases or dock the 2D Studio beside any AI chat sidebar (`Ctrl+Alt+M`).
4. **Terminal CLI agents (`Gemini CLI`, `OpenCode` TUI, `Aider`, `Kimi`, `Qwen`, `Amp`, `Continue`)**: run `cdx.py studio TEMPLATE --serve --sync-dir <workdir>`; clicking **Send to Agent** in the browser writes `studio-live.cdxml` and `studio-live.json` straight back to `<workdir>` and copies a ready-to-paste prompt to the clipboard.
5. **Claude Code desktop (Code tab)**: an MCP Apps host for `view_molecule_3d` only. Register the server with `claude mcp add -s user cdxml-toolkit -- <runtime python> -m cdxml_toolkit.mcp_runtime`; the Mol* viewer then mounts inline in the tool card and sizes itself to the host container. The host does not mount the `open_drawing_studio` card, so for 2D use the category 4 path: run `cdx.py studio --smiles <SMILES> --serve --port 0 --no-browser --sync-dir <workdir>` in the background and open the printed loopback URL in the built-in browser pane (`preview_start` with that `url`). **Transfer to Agent** writes `studio-live.cdxml` and `studio-live.json` to `<workdir>` for the agent to read.

When you open an existing CDXML in the 2D Studio or paste it into **Import**, its original document is the master for **CDXML** downloads and transfers. The canvas shows its structures, arrows and captions. Other ChemDraw objects stay in the document. Moving atoms patches their original coordinates and attached labels. The editor can also change atoms and bonds in simple structures. When a change cannot preserve a scheme, query, abbreviation or stereochemical drawing, the editor identifies the conflict at export. Undo that change or apply it in ChemDraw. A live session prints its actual sync path and allocates a fresh directory if its usual filenames are already in use.

Mol* resolves its named examples offline. For ferrocene, provide an SDF, MOL, PDB or XYZ file with the metal and ring coordinates. The disconnected components in its PubChem SMILES do not define the sandwich geometry.

## <a id="agent-notes"></a>📝 Agent notes

Codex's Windows sandbox needs Python 3.12's temp-folder workaround that the runtime applies itself (see [operations](operations.md#failure-modes)); pi needs `--approve` to load a project-level Skill.

