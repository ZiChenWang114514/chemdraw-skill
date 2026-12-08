# 🤖 Install ChemDraw Skill (instructions for an AI agent)

You are an AI agent, and the user has asked you to install ChemDraw Skill. Follow these steps in order without asking the user anything unless a step says so. Report to the user in the language they wrote to you in.

What gets installed: a copy of the Skill in your own Skill folder, plus one shared Python runtime (about 760 MB, under the user's local application data folder). Nothing needs administrator rights, and desktop ChemDraw is optional. Running these steps again updates an existing installation in place.

## <a id="1-get-the-source"></a>📥 1. Get the source

Clone the repository into a new temporary folder. You can delete it after step 4.

```bash
git clone --depth 1 https://github.com/ZiChenWang114514/chemdraw-skill.git chemdraw-skill
cd chemdraw-skill
```

Without `git`, download and unpack `https://github.com/ZiChenWang114514/chemdraw-skill/archive/refs/heads/main.zip` instead.

## <a id="2-pick-the-python-command"></a>🐍 2. Pick the Python command

Use `python` on Windows (or `py -3` when `python` is missing) and `python3` on macOS and Linux. Any Python 3.9 or newer runs the installer; it finds a 64-bit Python 3.10 to 3.13 for the runtime by itself. If the only Python on the machine is 3.14 or newer, install 3.12 first (for example `uv python install 3.12`) and add `--python <that interpreter>` to the command in step 3.

## <a id="3-install"></a>🚀 3. Install

Replace `<you>` with your own installer name: `claude` for Claude Code, `codex` for Codex, `gemini`, `copilot`, `cursor`, `opencode`, `kimi`, `qwen`, `trae`, `windsurf`, `cline`, `kiro` and so on. `python scripts/install.py --help` lists every name. If you are not sure which one is yours, use `auto`.

```bash
python scripts/install.py --agent <you> --runtime --apply
```

This downloads several hundred MB and usually takes 3 to 10 minutes. Run it with a long timeout (at least 15 minutes) or in the background, and wait for it to finish. It prints a JSON summary: each `destination` under `installations` is a Skill folder you installed into (the companion style library `chemdraw-figures` is installed beside it).

Add `--mcp` only if the user asked for the MCP server, and `--opsin` only if they asked for offline IUPAC name parsing.

## <a id="4-check-the-machine"></a>🩺 4. Check the machine

Run the doctor from the installed Skill folder (the folder from step 3, which ends in `chemdraw`):

```bash
python <installed skill folder>/scripts/cdx.py doctor
```

It reports whether desktop ChemDraw, Office, the Python extras and the optional engines are available. Missing ChemDraw is normal on Linux and on machines without a licence: the Skill still builds, edits and checks `.cdxml` files.

## <a id="5-tell-the-user"></a>💬 5. Tell the user

Reply with three short points:

1. Where the Skill was installed, and what the doctor found (ChemDraw present or not).
2. That they may need to start a new session before the Skill shows up.
3. One request they can try, for example: "Use ChemDraw Skill to draw aspirin as editable CDXML and show me the PNG."

## <a id="if-something-fails"></a>🆘 If something fails

- **No Python 3.10 to 3.13 found.** Install Python 3.12 and rerun step 3 with `--python <path to it>`.
- **Network or proxy errors during the download.** Rerun step 3; finished parts are reused.
- **Your Skill folder is not where the installer put it.** Rerun step 3 with `--destination <your skills folder>/chemdraw` instead of `--agent`.
- **You do not discover Skills at all.** Install with `--destination <any folder>/chemdraw`, then add this line to your instruction file (`AGENTS.md`, `GEMINI.md`, a rules file or the system prompt): `For chemical structures, reactions, ChemDraw/CDXML files or chemistry figures, read <that folder>/SKILL.md first and follow it.`

Project-scoped installs, the plugin archive, MCP registration and the full list of Skill folders are in [agent integration](https://github.com/ZiChenWang114514/chemdraw-skill/blob/main/skill/chemdraw/references/agent-integration.md).
