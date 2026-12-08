# 🤖 Repository Instructions

`skill/chemdraw/` is the deployable agent Skill and the source of truth for its behaviour; `skill/chemdraw/scripts/cdx.py` is its only entry point (`--help` is the command reference). `toolkit/` is the `cdxml_toolkit` package it runs, imported with `git subtree` (`toolkit/docs/maintenance.md`).

Rules that a program can check are tests, not prose here: `python scripts/ci_local.py` runs the checks a pull request runs, skipping those whose inputs have not changed since they last passed (`--all` runs every one; `portable` needs no runtime). When you find a new rule that can be checked, add the check. This file keeps only what the checks cannot see.

## <a id="changes"></a>🏷️ Changes

- Write a failing test before changing behaviour.
- After changing `toolkit/`: commit, rebuild the runtime (`python scripts/install.py --runtime-only --apply`), run `python skill/chemdraw/scripts/cdx.py sync`, and commit the regenerated files and the `runtime.json` pin.
- Keep chemistry grounded in fixtures and examples too: structures come from a resolver, parser or reviewed OCSR result, never from memory; ambiguous OCSR is reported, not resolved silently.
- Optional engines are offered only when the default path cannot do the task, installed only after the user agrees, and never in offline work. A prediction is never presented as measured or literature data. Reacon, whose authors state no licence, is the one exception to the licence rule: the user installs it from the authors' pinned commit, it is never redistributed, and it is named as unlicensed wherever it is recommended.

## <a id="verification"></a>✅ Verification

- The local runtime has ChemDraw, engines and extras that a CI runner lacks; a test that passes only because of them still fails in CI.
- `CDXML_LIVE_CHEMDRAW=1` restarts the user's ChemDraw repeatedly for over an hour: use it only with `-k`, after telling the user.
- Native and Office changes need a licensed ChemDraw: render natively and open the DOCX/PPTX outputs. Never report a skipped gate as passed.

## <a id="public-text"></a>📝 Public text

Write for readers without conversation history: no internal experiment identifiers, stage names, handoff notes, session references or work logs. Chinese pages are real translations kept in step with their English pages. Markdown pages follow [docs/markdown-style.md](docs/markdown-style.md): one palette emoji on each H1 and H2, an anchor on each H2, a language on each code fence.
