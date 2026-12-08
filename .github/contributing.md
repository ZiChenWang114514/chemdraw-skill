# 🤝 Contributing

Contributions should keep the Skill focused, portable, and verifiable on a real Windows/ChemDraw installation.

## <a id="development-setup"></a>🛠️ Development Setup

1. Fork and clone the repository.
2. Install a runtime: `python scripts/install.py --runtime-only --apply` (or create one by hand with `install_runtime.py`, see the guide).
3. Run the baseline validation before making changes.

```powershell
python scripts/validate_distribution.py
python skill/chemdraw/scripts/cdx.py py -m pytest skill/chemdraw/tests -q
python skill/chemdraw/scripts/cdx.py doctor
```

See the [project guide](../docs/guide.md#development-validation) for native ChemDraw, Office, and network-gated checks.

## <a id="change-rules"></a>📏 Change Rules

`AGENTS.md` lists the rules for every change; the rest are tests, and `python scripts/ci_local.py` runs those whose inputs changed before you push (`--all` runs every one). In short: add a failing test before a fix or a new behaviour, keep public tool names, `cdx.py` commands and response contracts unless the pull request documents a breaking change, and do not commit credentials, proprietary binaries, ChemDraw installers, Office files with private data, model weights or engine environments.

## <a id="toolkit-toolkit"></a>🧰 Toolkit (`toolkit/`)

`toolkit/` holds the `cdxml_toolkit` package that the Skill runs on. It keeps its own `pyproject.toml`, tests and generated MCP reference.

```powershell
cd toolkit
python -m pip install -e ".[dev,windows,office,analysis,image,scientific]"
python -m pytest -m "not network" -q
```

Preserve stereochemistry, isotopes, formal charges, atom mapping and CDXML document validity. Mark tests that need the network with `@pytest.mark.network`, and keep native tests separate from portable ones. After changing the tool registry, public interfaces or the interface catalogs, run `python skill/chemdraw/scripts/cdx.py sync` (after updating the runtime); `sync --check` fails on any drift.

## <a id="issues-and-pull-requests"></a>💬 Issues and Pull Requests

Use the repository issue forms for reproducible bugs and focused feature proposals. Include the operating system, Python version, ChemDraw version, exact command, and sanitized error output when relevant.

Pull requests should be small enough to review, explain user-visible behavior changes, and list the validation actually run. Native automation claims require evidence from a licensed ChemDraw installation; network-dependent tests must remain opt-in.

Be respectful and keep technical discussion focused on the work. Harassment, discriminatory language, threats, and disclosure of another person's private information are not acceptable.

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md), not in a public issue.
