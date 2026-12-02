"""Run the checks a pull request runs, stage by stage. CI calls this script too.

    python scripts/ci_local.py                  # portable, skill and toolkit stages
    python scripts/ci_local.py skill            # one stage
    python scripts/ci_local.py toolkit --setup  # CI: install the stage's requirements first

Without --setup the skill and toolkit stages use the toolkit runtime `cdx.py` selects.
With --setup they install into, and use, the interpreter running this script, so use it
only in a throwaway environment. Standard library only.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CDX = 'skill/chemdraw/scripts/cdx.py'
MCP_VERSION = '2.0.0'
RUNTIME_EXTRAS = ['office', 'publication', 'scientific', 'dev']
TOOLKIT_EXTRAS = 'dev,windows,office,analysis,image,scientific'
VERSION_CHECK = ("import cdxml_toolkit, importlib.metadata as m; "
                 "assert m.version('cdxml-toolkit-community') == cdxml_toolkit.__version__")


def setup(stage: str, host: str) -> list[tuple[list[str], str]]:
    """Commands that prepare a clean interpreter for a stage, with their working folder."""
    if stage == 'skill':
        return [([host, '-m', 'pip', 'install', f'mcp=={MCP_VERSION}'], '.'),
                ([host, 'skill/chemdraw/scripts/install_runtime.py', '--extras', *RUNTIME_EXTRAS], '.')]
    if stage == 'toolkit':
        return [([host, '-m', 'pip', 'install', '--upgrade', 'pip'], 'toolkit'),
                ([host, '-m', 'pip', 'install', '-e', f'.[{TOOLKIT_EXTRAS}]'], 'toolkit')]
    return []


def checks(stage: str, host: str, runtime: str, scratch: Path) -> list[tuple[list[str], str]]:
    """Commands of one stage. `host` runs the standard-library scripts, `runtime` holds the toolkit."""
    if stage == 'portable':
        steps = [([host, 'scripts/validate_distribution.py'], '.')]
        powershell = shutil.which('pwsh') if os.name == 'nt' else None
        if powershell:
            steps.append(([powershell, '-NoProfile', '-File', 'scripts/check_prerequisites.ps1', '-Python', runtime,
                           '-Capabilities', 'core', '-Json', '-SkipPythonPackages'], '.'))
        steps += [([host, 'scripts/install.py'], '.'),
                  ([host, 'scripts/install.py', '--agent', 'claude', 'agents', 'gemini', 'copilot', 'cursor',
                    'opencode', '--runtime'], '.')]
        return steps
    if stage == 'skill':
        return [([runtime, '-m', 'pytest', 'skill/chemdraw/tests', '-q'], '.'),
                ([host, CDX, 'doctor'], '.'),
                ([runtime, '-m', 'pytest', 'tests/test_public_numbers.py', 'tests/test_evals.py', '-q'], '.'),
                ([host, CDX, 'sync', '--check'], '.'),
                ([host, CDX, 'tools', '--detail', 'summary'], '.'),
                ([host, CDX, 'build', 'skill/chemdraw/assets/acs1996/example.json',
                  str(scratch / 'example.cdxml')], '.')]
    if stage == 'toolkit':
        return [([runtime, '-c', VERSION_CHECK], 'toolkit'),
                ([runtime, '-m', 'pytest', '-m', 'not network', '-q'], 'toolkit')]
    raise ValueError(stage)


STAGES = ('portable', 'skill', 'toolkit')


def selected_runtime(host: str) -> str | None:
    """The interpreter `cdx.py` runs the toolkit in, or None when there is no runtime."""
    done = subprocess.run([host, CDX, 'py', '-c', 'import sys; print(sys.executable)'], cwd=ROOT,
                          capture_output=True, text=True)
    lines = done.stdout.strip().splitlines()
    return lines[-1] if done.returncode == 0 and lines else None


def run(command: list[str], folder: str, env: dict[str, str]) -> bool:
    print(f'\n$ {subprocess.list2cmdline(command)}' + ('' if folder == '.' else f'   (in {folder}/)'), flush=True)
    return subprocess.run(command, cwd=ROOT / folder, env=env).returncode == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('stages', nargs='*', metavar='STAGE', help=f'any of {", ".join(STAGES)} (default: all)')
    parser.add_argument('--setup', action='store_true',
                        help="install each stage's requirements into this interpreter first (CI)")
    ns = parser.parse_args(argv)
    stages = ns.stages or list(STAGES)
    unknown = [stage for stage in stages if stage not in STAGES]
    if unknown:
        parser.error(f'unknown stage: {" ".join(unknown)}')
    host = sys.executable
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    failed: list[str] = []

    runtime = host
    if ns.setup:
        env['CHEMDRAW_MCP_PYTHON'] = host  # cdx.py must use what was just installed
        for stage in stages:
            for command, folder in setup(stage, host):
                if not run(command, folder, env):
                    print(f'\nci_local: setup failed for {stage}', file=sys.stderr)
                    return 1
    else:
        runtime = selected_runtime(host)
        if runtime is None and set(stages) - {'portable'}:
            print('ci_local: no toolkit runtime; build one with '
                  '`python scripts/install.py --runtime-only --apply`', file=sys.stderr)
            return 1
        runtime = runtime or host  # the portable stage only reports this interpreter's version

    with tempfile.TemporaryDirectory(prefix='ci-local-') as scratch:
        for stage in stages:
            for command, folder in checks(stage, host, runtime, Path(scratch)):
                if not run(command, folder, env):
                    failed.append(f'{stage}: {subprocess.list2cmdline(command)}')
    print('\nci_local: ' + ('all checks passed' if not failed else 'FAILED\n  ' + '\n  '.join(failed)))
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
