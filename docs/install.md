# 🤖 Install ChemDraw Skill for your agent

Install the Skill in your own agent's Skill folder, then run its diagnostic command and report the result in the user's language. Follow the five steps in order. Ask the user only when a step calls for their input.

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

## <a id="3-install"></a>🚀 3. Install

Replace `<you>` with your installer name. Options include `claude` for Claude Code, `codex` for Codex, `gemini`, `copilot`, `cursor`, `opencode`, `kimi`, `qwen`, `trae`, `windsurf`, `cline` and `kiro`. Run `python scripts/install.py --help` for the full list. Use `auto` if you cannot identify your installer name.

```bash
python scripts/install.py --agent <you> --runtime --apply
```

- **Download.** Allow at least 15 minutes, or run the command in the background and wait for completion. The download is several hundred MB and usually takes 3–10 minutes.
- **Result.** Read each `destination` under `installations` in the JSON summary. Use the installed directory ending in `chemdraw` in step 4.
- **Requested options.** Add `--mcp` only if the user requested the MCP server, and `--opsin` only if they requested offline IUPAC name parsing.

## <a id="4-check-the-machine"></a>🩺 4. Check the machine

Replace the placeholder below with the installed Skill directory, keeping the quotes around the path.

```bash
python "<installed skill folder>/scripts/cdx.py" doctor
```

The `cdx.py doctor` report covers desktop ChemDraw, Office, Python extras and optional engines. On Linux or a computer without a ChemDraw licence, the Skill can still create, edit and check CDXML files. Mention the available capabilities in the handoff.

## <a id="5-tell-the-user"></a>💬 5. Tell the user

Reply with three short points.

1. Give the installed Skill path and whether the diagnostic found desktop ChemDraw.
2. Mention that the agent may need a fresh session to discover the Skill.
3. Give one request the user can try, such as “Use ChemDraw Skill to draw aspirin as editable CDXML. If desktop ChemDraw is available, show me its PNG.”

## <a id="if-something-fails"></a>🆘 If something fails

| What happened | How to continue |
| --- | --- |
| The installer found no compatible Python | Install Python 3.12 and repeat step 3 with `--python <path to it>`. |
| A network or proxy error interrupted the download | Repeat step 3. The installer reuses completed downloads. |
| The agent reads Skills from a different directory | Replace `--agent` with `--destination "<your skills folder>/chemdraw"`. |
| The agent has no Skill discovery | Install with `--destination "<any folder>/chemdraw"` and add the instruction below to the agent's instructions. |

For the last case, put this line in `AGENTS.md`, `GEMINI.md`, a rules file or the system prompt, replacing the path with the installed directory.

```text
For chemical structures, reactions, ChemDraw/CDXML files or chemistry figures, read <that folder>/SKILL.md first and follow it.
```

[Project installs, plugin archives and MCP registration](https://github.com/ZiChenWang114514/chemdraw-skill/blob/main/skill/chemdraw/references/agent-integration.md)
