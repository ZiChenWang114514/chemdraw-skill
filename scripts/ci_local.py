"""Run the checks a pull request runs, stage by stage. CI calls this script too.

    python scripts/ci_local.py                  # what changed since it last passed, all stages
    python scripts/ci_local.py skill            # one stage
    python scripts/ci_local.py --all            # every check, whatever changed
    python scripts/ci_local.py toolkit --setup  # CI: install the stage's requirements, run everything

Locally each test file and each check is a unit, run in at most CI_LOCAL_JOBS (default 4)
processes at a time. A unit is skipped while nothing it used has changed since it passed:
the files its processes read or listed and the code that ran, by function (see scripts/ci_cache.py);
--all runs them all. With --setup the stages run in full, the way GitHub runs them, and
install into the interpreter running this script, so use it only in a throwaway environment.
Without --setup the skill and toolkit stages use the toolkit runtime `cdx.py` selects.
Standard library only.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_cache  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CDX = 'skill/chemdraw/scripts/cdx.py'
MCP_VERSION = '2.0.0'
RUNTIME_EXTRAS = ['office', 'publication', 'scientific', 'dev']
TOOLKIT_EXTRAS = 'dev,windows,office,publication,analysis,image,scientific'
VERSION_CHECK = ("import cdxml_toolkit, importlib.metadata as m; "
                 "assert m.version('cdxml-toolkit-community') == cdxml_toolkit.__version__")
# The example drawing is written here; a fixed path keeps the command, and so the cache key, the same.
EXAMPLE_OUT = Path(tempfile.gettempdir()) / 'chemdraw-ci-local' / 'example.cdxml'
PYTEST = ['-m', 'pytest', '-q', '-p', 'no:cacheprovider']
XDIST = 'pytest-xdist>=3.5,<4'  # with --setup the toolkit tests use up to 4 cores


def setup(stage: str, host: str) -> list[tuple[list[str], str]]:
    """Commands that prepare a clean interpreter for a stage, with their working folder."""
    if stage == 'skill':
        return [([host, '-m', 'pip', 'install', f'mcp=={MCP_VERSION}'], '.'),
                ([host, 'skill/chemdraw/scripts/install_runtime.py', '--extras', *RUNTIME_EXTRAS], '.')]
    if stage == 'toolkit':
        return [([host, '-m', 'pip', 'install', '--upgrade', 'pip'], 'toolkit'),
                ([host, '-m', 'pip', 'install', '-e', f'.[{TOOLKIT_EXTRAS}]', XDIST], 'toolkit')]
    return []


def _portable_commands(host: str, runtime: str) -> list[tuple[str, list[str], str]]:
    steps = []
    powershell = shutil.which('pwsh') if os.name == 'nt' else None
    if powershell:
        steps.append(('prerequisites', [powershell, '-NoProfile', '-File', 'scripts/check_prerequisites.ps1', '-Python',
                                        runtime, '-Capabilities', 'core', '-Json', '-SkipPythonPackages'], '.'))
    steps += [('install plan', [host, 'scripts/install.py'], '.'),
              ('install plan for named agents', [host, 'scripts/install.py', '--agent', 'claude', 'agents', 'gemini',
                                                 'copilot', 'cursor', 'opencode', '--runtime'], '.')]
    return steps


def _skill_commands(host: str, scratch: Path) -> list[tuple[str, list[str], str]]:
    return [('doctor', [host, CDX, 'doctor'], '.'),
            ('generated files are current', [host, CDX, 'sync', '--check'], '.'),
            ('tool summary', [host, CDX, 'tools', '--detail', 'summary'], '.'),
            ('example builds', [host, CDX, 'build', 'skill/chemdraw/assets/acs1996/example.json',
                                str(scratch / 'example.cdxml')], '.')]


def checks(stage: str, host: str, runtime: str, scratch: Path, *,
           root_tests: bool = True) -> list[tuple[list[str], str]]:
    """The full commands of one stage, as GitHub runs them after `setup`. `host` runs the
    standard-library scripts, `runtime` holds the toolkit. `root_tests=False` leaves out the
    runtime half of tests/, for a run whose portable stage already ran tests/ in the runtime."""
    if stage == 'portable':
        return [([host, 'scripts/validate_distribution.py'], '.')] + \
            [(command, folder) for _, command, folder in _portable_commands(host, runtime)]
    if stage == 'skill':
        # tests/test_public_numbers.py and tests/test_evals.py need the runtime; without one, portable skips them.
        root = [([runtime, *PYTEST, 'tests/test_public_numbers.py', 'tests/test_evals.py'], '.')] if root_tests else []
        return [([runtime, *PYTEST, 'skill/chemdraw/tests'], '.')] + root + \
            [(command, folder) for _, command, folder in _skill_commands(host, scratch)]
    if stage == 'toolkit':
        return [([runtime, '-c', VERSION_CHECK], 'toolkit'),
                ([runtime, *PYTEST, '-m', 'not network', '-n', 'auto', '--maxprocesses', '4'], 'toolkit')]
    raise ValueError(stage)


def units(stage: str, host: str, runtime: str | None) -> list[ci_cache.Unit]:
    """The checks of one stage as separately cached units: one per test file and one per command."""
    Unit = ci_cache.Unit

    def test_file(rel: str, folder: str = '.', options: tuple[str, ...] = ()) -> ci_cache.Unit:
        # Test files with the same command share pytest processes; the command with the file is the cache key.
        batch = [runtime, *PYTEST, *options]
        return Unit(f'{stage}: {rel}', [*batch, rel], folder, batch=batch, target=rel)

    if stage == 'portable':
        out = [Unit('portable: repository checks', [host, 'scripts/validate_distribution.py', '--checks-only'])]
        for path in sorted((ROOT / 'tests').glob('test_*.py')):
            rel = path.relative_to(ROOT).as_posix()
            # With a runtime every test runs, including those the portable job skips; without one, as GitHub runs them.
            out.append(test_file(rel) if runtime else
                       Unit(f'portable: {rel}', [host, '-m', 'unittest', rel[:-3].replace('/', '.')]))
        out += [Unit(f'portable: {name}', command, folder)
                for name, command, folder in _portable_commands(host, runtime or host)]
        return out
    if stage == 'skill':
        tests = [p.relative_to(ROOT).as_posix() for p in (ROOT / 'skill' / 'chemdraw' / 'tests').glob('test_*.py')]
        return [test_file(rel) for rel in sorted(tests)] + \
            [Unit(f'skill: {name}', command, folder) for name, command, folder in _skill_commands(host, EXAMPLE_OUT.parent)]
    if stage == 'toolkit':
        tests = ROOT / 'toolkit'
        return [Unit('toolkit: version', [runtime, '-c', VERSION_CHECK], 'toolkit')] + \
            [test_file(path.relative_to(tests).as_posix(), 'toolkit', ('-m', 'not network'))
             for path in sorted((tests / 'tests').rglob('test_*.py'))]
    raise ValueError(stage)


STAGES = ('portable', 'skill', 'toolkit')


def selected_runtime(host: str) -> str | None:
    """The interpreter `cdx.py` runs the toolkit in, or None when there is no runtime."""
    done = subprocess.run([host, '-X', 'utf8', CDX, 'py', '-X', 'utf8', '-c', 'import sys; print(sys.executable)'], cwd=ROOT,
                          capture_output=True, encoding='utf-8')
    lines = done.stdout.strip().splitlines()
    return lines[-1] if done.returncode == 0 and lines else None


def run(command: list[str], folder: str, env: dict[str, str]) -> bool:
    print(f'\n$ {subprocess.list2cmdline(command)}' + ('' if folder == '.' else f'   (in {folder}/)'), flush=True)
    return subprocess.run(command, cwd=ROOT / folder, env=env).returncode == 0


def incremental(stages: list[str], host: str, runtime: str | None, env: dict[str, str], everything: bool) -> int:
    """Run the units of `stages` whose inputs changed (all of them with `everything`)."""
    started = time.time()
    EXAMPLE_OUT.parent.mkdir(parents=True, exist_ok=True)
    EXAMPLE_OUT.unlink(missing_ok=True)  # our own scratch output from the last run; `build` will not overwrite it
    jobs = int(os.environ.get('CI_LOCAL_JOBS') or 4)
    todo = [unit for stage in stages for unit in units(stage, host, runtime)]
    outcomes = ci_cache.run(todo, env, [host] + ([runtime] if runtime else []), everything=everything, jobs=jobs,
                            report=lambda line: print(line, flush=True))
    failed = [o.unit.name for o in outcomes if not o.ok]
    ran = sum(1 for o in outcomes if not o.skipped)
    print(f'\nci_local: ran {ran} of {len(outcomes)} checks in {time.time() - started:.1f} s; '
          + ('all checks passed' if not failed else 'FAILED\n  ' + '\n  '.join(failed)))
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('stages', nargs='*', metavar='STAGE', help=f'any of {", ".join(STAGES)} (default: all)')
    parser.add_argument('--all', dest='everything', action='store_true',
                        help='run every check, also those whose inputs have not changed since they passed')
    parser.add_argument('--setup', action='store_true',
                        help="install each stage's requirements into this interpreter first and run it in full (CI)")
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
        return incremental(stages, host, runtime, env, ns.everything)

    with tempfile.TemporaryDirectory(prefix='ci-local-') as scratch:
        for stage in stages:
            # Setup ran first, so the portable stage already ran all of tests/ in the runtime.
            for command, folder in checks(stage, host, runtime, Path(scratch), root_tests='portable' not in stages):
                if not run(command, folder, env):
                    failed.append(f'{stage}: {subprocess.list2cmdline(command)}')
    print('\nci_local: ' + ('all checks passed' if not failed else 'FAILED\n  ' + '\n  '.join(failed)))
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
