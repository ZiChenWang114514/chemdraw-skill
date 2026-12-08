# 🛠️ Maintenance Guide

Maintain the bundled chemistry runtime in `toolkit/`. Follow [upstream synchronization](#upstream-synchronization) when importing changes, [re-pin the runtime](#re-pinning-the-runtime) after a package change and use the [release procedure](#release-procedure) to prepare distributions.

## <a id="repository-model"></a>🛠️ Repository model

- The toolkit lives in the `toolkit/` folder of `ZiChenWang114514/chemdraw-skill`.
  It was imported with `git subtree`, so its complete history is part of this
  repository. The former `cdxml-toolkit-community` repository is no longer the
  source of truth.
- Upstream is `leehiufung911/cdxml-toolkit`.
- `main` contains reviewed changes; feature and repair work uses short-lived branches.
- The compatible import package remains `cdxml_toolkit` and the distribution name
  remains `cdxml-toolkit-community`.

The project starts from the complete upstream Git history. Upstream version
`0.5.17` was introduced by commit
`0ae1a94275f2c91e2c45a832c33744c22447d24b`; the PyPI source distribution must
still be compared before that commit is declared an exact release snapshot.

## <a id="upstream-synchronization"></a>🛠️ Upstream synchronization

Review upstream commits, then merge them into `toolkit/` on a dedicated branch:

```powershell
git fetch https://github.com/leehiufung911/cdxml-toolkit.git main
git log --oneline FETCH_HEAD
git switch -c sync/upstream-YYYYMMDD
git subtree pull --prefix=toolkit https://github.com/leehiufung911/cdxml-toolkit.git main
```

Resolve changes deliberately, run the complete portable suite, and add native
checks when affected modules use ChemDraw, ChemScript, or Office. Merge the
sync branch through a pull request with a merge commit, not a squash, so the
pinned commit in `skill/chemdraw/runtime.json` stays reachable. Do not force-push `main`.

## <a id="re-pinning-the-runtime"></a>🛠️ Re-pinning the runtime

An installed Skill copy outside a checkout builds its runtime from the `commit`
recorded in `skill/chemdraw/runtime.json`, and the checkout detects a stale runtime
through `toolkit_fingerprint` in the same file. After any change under
`toolkit/cdxml_toolkit`:

1. If a tool was added, removed or moved, or its parameters, timeout or lock changed,
   regenerate the tool manifest from `toolkit/`:
   `python -m cdxml_toolkit.mcp_runtime.generate_reference --tool-manifest`
   (`tests/runtime/test_tools_only_registry.py` fails while it is stale). It is toolkit
   source, so it belongs to the same commit. Then commit the toolkit change.
2. Run `python skill/chemdraw/scripts/cdx.py sync` and commit what it wrote. It
   refreshes every generated file, writes the new `toolkit_fingerprint`, and sets
   `commit` to the last commit that changed `toolkit/cdxml_toolkit` or
   `toolkit/pyproject.toml`.

Run before step 1, `sync` cannot know the commit yet: it says so and keeps the old
one. `cdx.py sync --check` and `tests/test_runtime_baseline.py` fail when anything is
stale or when the pinned commit's toolkit differs from `toolkit/`; both need full
history, so CI checks out with `fetch-depth: 0`. Merge such pull requests with a
merge commit. After a squash merge the pinned commit is not on `main`: run `sync`
again on `main`.

## <a id="supported-environments"></a>🛠️ Supported environments

| Capability | Maintained environment |
| --- | --- |
| Portable CDXML and RDKit behavior | Windows, Python 3.10-3.13 |
| MCP server | MCP Python SDK 1.x and 2.x; core and community profiles |
| ChemDraw COM and ChemScript | Licensed Windows workstation |
| Editable Office objects | Desktop Word and PowerPoint on Windows |
| DECIMER recognition | Optional `decimer` dependency group and local weights |

Hosted CI validates portable behavior. `validate.yml` runs a small set on every
pull request, merge and release.
Native software checks must run on a
licensed local or self-hosted Windows machine and must identify skipped
applications explicitly.

### Live check on macOS

The test suite never starts ChemDraw on macOS, so the AppleScript path
(`open -a ChemDraw`, `osascript`) is checked by hand on a Mac with ChemDraw
activated. Run from the repository root, in a scratch folder, and report each
step as passed, failed or skipped:

```bash
python scripts/install.py --runtime-only --apply
python skill/chemdraw/scripts/cdx.py doctor --native          # opens ChemDraw, renders a probe
python skill/chemdraw/scripts/cdx.py call render_scheme --json '{"yaml_text": "layout: sequential\nstructures:\n  A: {smiles: \"CC(=O)Cl\", label: \"1\"}\n  B: {smiles: \"CCN\", label: \"2\"}\n  P: {smiles: \"CC(=O)NCC\", label: \"3\"}\nsteps:\n  - substrates: [A, B]\n    products: [P]\n", "output_path": "/tmp/amide.cdxml"}'
python skill/chemdraw/scripts/cdx.py calc /tmp/amide.cdxml --output /tmp/amide_grid.cdxml --no-open   # shows a ChemDraw window briefly
python skill/chemdraw/scripts/cdx.py call render_cdxml_files --json '{"input_paths": ["/tmp/amide_grid.cdxml"], "output_dir": "/tmp/render"}'
python skill/chemdraw/scripts/cdx.py install-mappers --status
python skill/chemdraw/scripts/cdx.py py skill/chemdraw/scripts/smoke_all_tools.py --output-dir /tmp/smoke   # every tool once
```

Open `/tmp/render/amide_amounts.png` and check that the amounts sit below the
compound numbers without touching them.

## <a id="compatibility-policy"></a>🛠️ Compatibility policy

- Patch releases repair compatible behavior.
- Minor releases may add APIs and deprecate old behavior.
- Breaking changes require a major release or a clearly marked prerelease.
- MCP tool names and result fields remain compatible throughout a minor series.
- Deprecated public members remain available for at least one minor release.

## <a id="release-procedure"></a>🛠️ Release procedure

1. Update the version in `pyproject.toml`, `cdxml_toolkit/__init__.py` and
   `skill/chemdraw/runtime.json` (`toolkit_version`), then pin `commit` there.
2. Run `python -m pytest -m "not network" -q` on Python 3.10-3.13.
3. Run applicable native ChemDraw, ChemScript, and Office checks.
4. Confirm wheels and source archives do not contain a bundled JRE.
5. Push an annotated `vX.Y.Z` tag on `main`. The Release workflow
   (`.github/workflows/release.yml`) checks that the tag matches the toolkit version,
   builds and inspects the distributions with the shared `build.yml`, and publishes a
   GitHub Release with the wheel, the source archive and a zip of `skill/chemdraw/`.
   Tags with `a`, `b` or `rc` become prereleases. Add compatibility notes to the
   generated release text.
6. Publish to TestPyPI before any production package index.

Validate calls the same `build.yml` on every change, so a release never runs build
steps that pull requests have not. PyPI publishing remains disabled until the
community distribution name is reserved and Trusted Publishing is configured with an
approved GitHub environment.

## <a id="maintenance-priorities"></a>🛠️ Maintenance priorities

1. Verify the PyPI `0.5.17` source archive against upstream history.
2. Reserve the community distribution on PyPI and configure Trusted Publishing.
3. Keep the 15 core tool names compatible and review result changes during prereleases.
4. Run the manually triggered native workflow on an activated, self-hosted Windows runner.
5. Regenerate MCP Markdown and JSON references whenever the registry changes.

## <a id="mcp-runtime-maintenance"></a>🛠️ MCP runtime maintenance

- `cdxml_toolkit.mcp_server` retains the 15 compatible core tools.
- `cdxml_toolkit.mcp_runtime` owns worker isolation, native resource coordination,
  artifact validation, HTTP security, metrics, and the complete tool registry.
- A server lists the `standard` profile by default; the `full` profile holds the whole registry, and `codex` is a compatibility alias for it.
  Profile sizes are listed in the README table, and `toolkit/tests/runtime/test_capabilities.py` and the Skill's
  `test_doc_consistency.py` check them against the registry.
- The runtime is client-neutral: no agent-specific configuration writers or
  defaults. The ChemDraw COM mutex keeps its historical name so that older and
  newer runtimes still exclude each other.
- `docs/mcp-tools.md` and `docs/mcp-schema.json` are generated files. CI rejects drift.
  After a registry change also run `cdx.py sync` for the Skill.
- The native workflow requires a self-hosted runner carrying the `chemdraw` label,
  a current GitHub Actions runner, an activated desktop ChemDraw installation,
  and desktop Word and PowerPoint.
