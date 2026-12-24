"""Install the toolkit runtime into the current Python environment.

Source, in order: --toolkit-path; the `toolkit/` folder of the repository checkout this
Skill lives in; otherwise the exact commit pinned in runtime.json (this repository's
`toolkit` subdirectory, fetched by pip).
"""
from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

SKILL_ROOT = Path(__file__).resolve().parents[1]
BASELINE = SKILL_ROOT / 'runtime.json'
DISTRIBUTION = 'cdxml-toolkit-community'


def _is_toolkit(path: Path) -> bool:
    return (path / 'pyproject.toml').is_file() and (path / 'cdxml_toolkit').is_dir()


def local_toolkit() -> Path | None:
    """`<repo>/toolkit` when this Skill is the `skill/chemdraw` folder of a checkout."""
    candidate = SKILL_ROOT.parent.parent / 'toolkit'
    return candidate.resolve() if SKILL_ROOT.parent.name == 'skill' and _is_toolkit(candidate) else None


def drop_stale_build(source: Path) -> None:
    """Remove setuptools' build/ cache in a local toolkit folder.

    pip builds a local folder in place, and setuptools reuses build/lib: a module deleted from
    the source would come back into the runtime from that cache.
    """
    build = source / 'build'
    if build.is_dir() and not build.is_symlink():
        shutil.rmtree(build)


def requirement(extras: list[str], toolkit_path: str | None = None) -> str:
    if any(not re.fullmatch(r'[a-z][a-z0-9_-]*', extra) for extra in extras):
        raise ValueError('Extras must be package extra names')
    suffix = '[' + ','.join(sorted(set(extras))) + ']' if extras else ''
    if toolkit_path:
        path = Path(toolkit_path).expanduser().resolve()
        if not _is_toolkit(path):
            raise ValueError('Expected a toolkit source folder (pyproject.toml and cdxml_toolkit/)')
        return str(path) + suffix
    local = local_toolkit()
    if local:
        return str(local) + suffix
    baseline = json.loads(BASELINE.read_text(encoding='utf-8'))
    if not re.fullmatch(r'[0-9a-f]{40}', baseline['commit']):
        raise ValueError('Runtime baseline must use a full commit SHA')
    subdirectory = baseline.get('subdirectory')
    fragment = f'#subdirectory={subdirectory}' if subdirectory else ''
    return f"{DISTRIBUTION}{suffix} @ git+{baseline['repository']}@{baseline['commit']}{fragment}"


def expected_fingerprint(source: Path | None) -> str | None:
    if source is None:
        return json.loads(BASELINE.read_text(encoding='utf-8')).get('toolkit_fingerprint')
    return _toolkit_fingerprint(source / 'cdxml_toolkit')


def installed_fingerprint() -> str | None:
    """Fingerprint of the toolkit in this environment's site-packages; None when there is none."""
    try:
        package = Path(importlib.metadata.distribution(DISTRIBUTION).locate_file('cdxml_toolkit'))
    except importlib.metadata.PackageNotFoundError:
        return None
    return _toolkit_fingerprint(package) if package.is_dir() else None


def _toolkit_fingerprint(package: Path) -> str:
    spec = importlib.util.spec_from_file_location('check_installation', Path(__file__).with_name('check_installation.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.toolkit_fingerprint(package)


def install(selected: str, source: Path | None) -> int:
    """Install the requirement and check that the environment now holds this very toolkit.

    pip keeps an installed distribution of the same version when the requirement is a Git commit,
    so a runtime built from another commit has to be replaced explicitly.
    """
    pip = [sys.executable, '-m', 'pip', 'install']
    code = subprocess.run([*pip, selected]).returncode
    expected = expected_fingerprint(source)
    if code or not expected or installed_fingerprint() == expected:
        return code
    if source is None:
        code = subprocess.run([*pip, '--force-reinstall', '--no-deps', selected]).returncode
        if code or installed_fingerprint() == expected:
            return code
    print(f'The installed toolkit does not match {source or BASELINE}. Close every program that uses '
          f'{sys.executable} and run this again, or build the runtime in a new venv.', file=sys.stderr)
    return 0 if source else 1  # a source folder may hold files that a package does not ship


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--extras', nargs='*', default=[])
    parser.add_argument('--toolkit-path', help='toolkit source folder to install instead (development)')
    parser.add_argument('--print-requirement', action='store_true', help='Print without installing')
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # paths may hold characters the output encoding lacks
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    try:
        selected = requirement(args.extras, args.toolkit_path)
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(selected, flush=True)
    if args.print_requirement:
        return 0
    source = Path(args.toolkit_path).expanduser().resolve() if args.toolkit_path else local_toolkit()
    if source:
        drop_stale_build(source)
    return install(selected, source)


if __name__ == '__main__':
    raise SystemExit(main())
