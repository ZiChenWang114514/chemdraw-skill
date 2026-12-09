# 🤝 Contributing to ChemDraw Skill

For a change to the Skill, start with the installed runtime and the distribution checks below. Toolkit development has a separate test suite. For documentation, follow the [Markdown style guide](../docs/markdown-style.md). For a vulnerability, use the [private reporting instructions](SECURITY.md#reporting).

## <a id="development-setup"></a>🛠️ Development setup

1. Fork and clone the repository, then open its root directory.
2. Install a runtime for this checkout with `python scripts/install.py --runtime-only --apply`. For manual setup, see the [installation guide](../docs/guide.md#first-time-setup).
3. Run the distribution check, Skill tests and environment report before editing.

```bash
python scripts/validate_distribution.py
python skill/chemdraw/scripts/cdx.py py -m pytest skill/chemdraw/tests -q
python skill/chemdraw/scripts/cdx.py doctor
```

Native ChemDraw and Office checks need a licensed desktop install and run outside CI, with `python skill/chemdraw/scripts/cdx.py doctor --native --office --chemscript`. Check structure readback separately from visual comparison.

## <a id="change-rules"></a>🛠️ Change rules

- **Behaviour.** Start a fix or new behaviour with a failing test. Preserve public tool names, commands and response contracts, or document the breaking change in the pull request.
- **Checks.** Run `python scripts/ci_local.py` for checks whose inputs changed since they last passed. Name a stage (`portable`, `skill` or `toolkit`) to run only that one, or add `--all` for the full run.
- **Files.** Use shareable fixtures. Keep private chemistry, source files and credentials out of logs. Keep credentials, licensed installers and binaries, private Office documents, model weights and engine environments out of the repository.

[Repository instructions](../AGENTS.md)

## <a id="toolkit-toolkit"></a>🧰 Toolkit (`toolkit/`)

The Skill uses the `cdxml_toolkit` package in this directory. It has its own project configuration, tests and generated MCP reference.

```bash
cd toolkit
python -m pip install -e ".[dev,windows,office,analysis,image,scientific]"
python -m pytest -m "not network" -q
```

Check stereochemistry, isotopes, formal charges, atom mapping and CDXML validity. Mark network-dependent tests with `@pytest.mark.network` and keep native tests separate from portable ones.

After a change under `toolkit/`, rebuild the runtime from the repository root with `python scripts/install.py --runtime-only --apply`, run `python skill/chemdraw/scripts/cdx.py sync` to regenerate the reference files, and commit the regenerated files together with the `skill/chemdraw/runtime.json` pin. Use `sync --check` to detect drift. [Toolkit maintenance](../toolkit/docs/maintenance.md)

## <a id="issues-and-pull-requests"></a>💬 Issues and pull requests

- **Bug report.** Use the issue form. Include the operating system, agent client, Python, ChemDraw and Office versions and bitness, the failing command, the output of `python skill/chemdraw/scripts/cdx.py doctor --text` with private paths removed, and sanitized output that another contributor can reproduce.
- **Feature request.** Describe one task and the output the user needs.
- **Pull request.** Explain the user-visible change. List the checks run and any skipped checks. A native automation claim needs evidence from licensed ChemDraw. Keep network-dependent tests opt-in.

Keep technical discussion respectful and focused on the change. Harassment, discriminatory language, threats and disclosure of anyone's private information are unacceptable.
