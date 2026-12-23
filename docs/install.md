# 🤖 Install ChemDraw Skill for your agent

Install the Skill in your own agent's Skill folder, then run its diagnostic command and report the result in the user's language. Follow the five steps in order. Ask the user before installing Python or other software, before choosing a folder they did not name, and after step 3 fails twice with the same error.

The installer writes two adjacent Skill folders, `chemdraw` and the data-only `chemdraw-figures`, plus one shared Python runtime of about 760 MB in the user's local application data folder. It runs with ordinary user permissions. Desktop ChemDraw is optional. Running the installer again upgrades an existing installation.

## <a id="1-get-the-source"></a>📥 1. Get the source

From a new temporary folder, run the following commands. Keep the checkout until step 4 is complete.

```bash
git clone --depth 1 https://github.com/ZiChenWang114514/chemdraw-skill.git chemdraw-skill
cd chemdraw-skill
```

If Git is unavailable, download the [source ZIP](https://github.com/ZiChenWang114514/chemdraw-skill/archive/refs/heads/main.zip), unpack it and enter the extracted repository directory.

## <a id="2-pick-the-python-command"></a>🐍 2. Pick the Python command

| Host | Command to use in the following steps |
| --- | --- |
| Windows | `python`, or `py -3` if `python` is missing |
| macOS / Linux | `python3` |

Python 3.9 or newer can launch the installer. It looks for a **64-bit Python 3.10–3.13** for the shared runtime. If the machine has only Python 3.14 or newer, install 3.12 first (for example with `uv python install 3.12`) and pass its interpreter path to step 3 with `--python`.

The commands below are written with `python`. Replace it with the command from this table, for example `python3` on macOS and Linux.

## <a id="3-install"></a>🚀 3. Install

Replace `<you>` with your installer name. Options include `claude` for Claude Code, `codex` for Codex, `gemini`, `copilot`, `cursor`, `opencode`, `kimi`, `qwen`, `trae`, `windsurf`, `cline` and `kiro`. Run `python scripts/install.py --help` for the full list. Use `auto` if you cannot identify your installer name.

Preview first by running the command without `--apply`, and show the user the destinations. With `auto` the installer writes a copy into every agent folder it finds, so name the agent when you know it.

```bash
python scripts/install.py --agent <you> --runtime
```

That preview writes nothing. Show the user the destinations listed under `installations` in its JSON, then run the apply command.

```bash
python scripts/install.py --agent <you> --runtime --apply
```

- **Download.** The runtime is about 760 MB and usually takes 3 to 10 minutes. Allow up to 15 minutes; if your shell times out sooner, run the command in the background and wait for it to finish.
- **Result.** Read each `destination` under `installations` in the JSON summary. Use the installed directory ending in `chemdraw` in step 4.
- **Requested options.** Add `--mcp` only if the user requested the MCP (Model Context Protocol) server (it needs the runtime and writes the user-level configuration of the named agent, so it does nothing with `--project` or `--destination`), and `--opsin` only if they requested offline IUPAC name parsing.

## <a id="4-check-the-machine"></a>🩺 4. Check the machine

Replace `<skill>` below with the installed directory ending in `chemdraw`, keeping the quotes around the path.

```bash
python "<skill>/scripts/cdx.py" doctor
```

Read `capabilities.chemdraw` in the `cdx.py doctor` report. Use the full report for the handoff because `--text` lists only unavailable capabilities.

| Status | What to tell the user |
| --- | --- |
| `available` | The diagnostic found desktop ChemDraw. Report native rendering separately if you tested it. |
| `missing` | The user can still create, edit and check CDXML locally. |
| `unverified` | This probe did not run. Name the capability that remains unchecked. |

For Office or ChemScript, use `cdx.py doctor --office` or `cdx.py doctor --chemscript` when that capability matters.

The report ends with `healthy` false and exit code 1 when any check fails, such as `signatures_current`; the `Checks` line of the text form names the failing check. Warning lines that start with `Another Skill copy` name copies of a different revision in other agent folders; either one may be the newer. They do not change `healthy`. Tell the user about them, and update every copy with this checkout after the user agrees.

## <a id="5-tell-the-user"></a>💬 5. Tell the user

Reply with three short points.

1. Give the installed Skill path and whether the diagnostic found desktop ChemDraw.
2. Mention that the agent may need a fresh session to discover the Skill.
3. Give one request the user can try, such as “Draw aspirin from salicylic acid and acetic anhydride. Put ‘H₂SO₄ (cat.)’ above the arrow and ‘rt, 2 h’ below it. Label the yield 85%, save the scheme as editable CDXML, and export a PNG if native ChemDraw is available.”

## <a id="if-something-fails"></a>🆘 If something fails

| What happened | How to continue |
| --- | --- |
| The installer found no compatible Python | Ask the user, then install Python 3.12 and repeat step 3 with `--python <path to it>`. Find that path with `uv python find 3.12`, or the equivalent on the user's system; the interpreter must be 64-bit. |
| A network or proxy error interrupted the download | Repeat step 3. The installer reuses completed downloads. |
| The report says `failed` for a folder because another program has a file open | Nothing was changed there. Ask the user to close that program (often the agent itself), then repeat step 3. |
| The agent reads Skills from a different directory | Replace `--agent` with `--destination "<your skills folder>/chemdraw"`. |
| The agent has no Skill discovery | Install with `--destination "<any folder>/chemdraw"` and add the instruction below to the agent's instructions. |

For the last case, put this line in `AGENTS.md`, `GEMINI.md`, a rules file or the system prompt, replacing the path with the installed directory.

```text
For chemical structures, reactions, ChemDraw/CDXML files or chemistry figures, read <that folder>/SKILL.md first and follow it.
```

[Project installs and MCP registration](https://github.com/ZiChenWang114514/chemdraw-skill/blob/main/skill/chemdraw/references/agent-integration.md#install-for-an-agent) and [the Claude Code plugin archive](https://github.com/ZiChenWang114514/chemdraw-skill/blob/main/skill/chemdraw/references/agent-integration.md#claude-code-plugin)
