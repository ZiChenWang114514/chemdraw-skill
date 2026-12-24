#!/usr/bin/env python3
"""Install the ChemDraw Skill for one or more coding agents, and optionally its runtime.

Without --apply this prints the proposal only (JSON on stdout). With --apply each
Skill copy is staged, verified and swapped into place; an existing installation
is moved to a backup outside every Skill discovery directory and restored on
failure.

--runtime creates (or reuses) one toolkit venv shared by all installed copies
and installs the bundled toolkit from this checkout's toolkit/ folder. scripts/cdx.py
finds that venv on its own, so any Python can launch the Skill's CLI. When the
venv lives somewhere cdx.py would not look, runtime.local.json is written into
every installed copy and into this repository checkout (ignored by Git).

--opsin downloads the OPSIN command-line JAR (pinned version, SHA-256 verified) into
the shared data folder beside the venv, where the runtime diagnostics find it.

--mapping adds the optional machine-learning atom-mapping backends (RXNMapper, LocalMapper;
PyTorch based). Each gets its own environment beside the runtime so their pinned numeric
stacks cannot disturb it. Nothing needs them: map_reaction_atoms falls back to its built-in
substructure method. `scripts/cdx.py install-mappers` does the same for an existing runtime.

Examples:
    python3 scripts/install.py                                   # proposal for --agent claude
    python3 scripts/install.py --agent claude agents --runtime --apply
    python3 scripts/install.py --runtime --opsin --apply           # also fetch OPSIN
    python3 scripts/install.py --runtime-only --apply              # runtime for this checkout only
    python3 scripts/install.py --runtime --mapping --apply         # also RXNMapper + LocalMapper
    python3 scripts/install.py --agent copilot --project ~/src/app --apply
    python3 scripts/install.py --destination /opt/skills/chemdraw --apply
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'skill' / 'chemdraw'
TOOLKIT = ROOT / 'toolkit'  # the bundled cdxml-toolkit source the runtime is built from
SKILL_NAME = 'chemdraw'
# Data-only companion Skills installed beside `chemdraw` as sibling folders (no scripts, no runtime).
COMPANIONS = ((ROOT / 'skill' / 'chemdraw-figures', 'chemdraw-figures'),)

EXTRA_AGENT_DIRS = {
    'codex': ('.codex',),
    'kimi': ('.kimi', '.kimi-code'),
    'windsurf': ('.windsurf', '.Windsurf'),
    'pi': ('.pi',),
    'opencode': ('.config/opencode', '.opencode'),
    'amp': ('.config/amp', '.amp'),
    'zed': ('.config/zed',),
    'zcode': ('.zcode',),
    'dsh': ('.dsh',),
    'qoder': ('.qoder', '.qoder-cn', '.qoder-cli'),
    'codebuddy': ('.codebuddy', '.workbuddy'),
    'trae': ('.trae', '.trae-cn'),
    'lingma': ('.lingma',),
    'comate': ('.comate',),
    'bailian': ('.bailian',),
    'codegeex': ('.codegeex',),
}
# Never copied into an installation; runtime.local.json is written per installation.
IGNORED = ('__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache', '*.pyc', '*.pyo',
           'manifest.json', 'runtime.local.json', 'tests')
# Extras that drive a local ChemDraw (COM/.NET on Windows, AppleScript on macOS).
CHEMDRAW_EXTRAS = ('office', 'chemscript')
ALL_EXTRAS = ('publication', 'scientific', 'office', 'analysis', 'image', 'chemscript')
# OPSIN command-line JAR for --opsin; the digest is the one GitHub publishes for the release asset.
OPSIN_VERSION = '2.9.0'
OPSIN_JAR_NAME = f'opsin-cli-{OPSIN_VERSION}-jar-with-dependencies.jar'
OPSIN_URL = f'https://github.com/dan2097/opsin/releases/download/{OPSIN_VERSION}/{OPSIN_JAR_NAME}'
OPSIN_SHA256 = 'c2e29326c281f87b59a05d934d8589adac6e9d17b95b984931b3e739111b360f'


def default_extras(platform=sys.platform):
    chemdraw = platform in ('win32', 'darwin')
    return [e for e in ALL_EXTRAS if chemdraw or e not in CHEMDRAW_EXTRAS]


def mapping_backends(ns):
    """Backends named by --mapping: [] when absent, both when given without names or with `all`."""
    if ns.mapping is None:
        return []
    return list(dict.fromkeys(ns.mapping)) if ns.mapping and 'all' not in ns.mapping else ['rxnmapper', 'localmapper']


def _child_env():
    """Environment for the Skill's own scripts: they print paths, which may hold any character."""
    return {**os.environ, 'PYTHONIOENCODING': 'utf-8'}


def install_mappers(python, backends):
    """Install the optional atom-mapping backends, each in its own environment, via the Skill's cdx.py."""
    command = [str(python), str(SOURCE / 'scripts' / 'cdx.py'), 'install-mappers', *backends]
    return subprocess.run(command, stdout=sys.stderr, env=_child_env()).returncode


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The Skill's own modules are the single source for hashing and runtime locations.
check_installation = _load('chemdraw_check_installation', SOURCE / 'scripts' / 'check_installation.py')
cdx = _load('chemdraw_cdx', SOURCE / 'scripts' / 'cdx.py')
agent_folders = _load('chemdraw_agent_folders', SOURCE / 'scripts' / 'agent_folders.py')
AGENTS, ALL_AGENTS, LEGACY_SKILL_DIRS = (
    agent_folders.AGENTS, agent_folders.ALL_AGENTS, agent_folders.LEGACY_SKILL_DIRS)


def log(message):
    print(message, file=sys.stderr, flush=True)


def _not_fingerprinted(rel):
    return rel == 'runtime.local.json' or rel.startswith('tests/')


def fingerprint(root):
    # Excluded files are never read: on Windows each open is scanned, and tests/ is half the Skill.
    hashes = check_installation.file_hashes(root, skip=_not_fingerprinted)
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode('utf-8')).hexdigest()


def data_dir():
    return cdx.default_runtime_dir().parent


def opsin_plan(ns):
    if not ns.opsin:
        return {'action': 'skip'}
    jar = data_dir() / 'opsin' / OPSIN_JAR_NAME
    return {'action': 'present' if jar.is_file() else 'download', 'path': str(jar),
            'url': OPSIN_URL, 'sha256': OPSIN_SHA256}


def install_opsin(folder, *, url=OPSIN_URL, sha256=OPSIN_SHA256, opener=urllib.request.urlopen):
    """Download the OPSIN JAR into `folder`, keeping it only when its SHA-256 matches."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    jar = folder / OPSIN_JAR_NAME
    partial = folder / f'.{OPSIN_JAR_NAME}.{uuid.uuid4().hex}.part'
    digest = hashlib.sha256()
    try:
        with opener(url, timeout=120) as response, partial.open('wb') as out:
            for block in iter(lambda: response.read(1 << 20), b''):
                digest.update(block)
                out.write(block)
        if digest.hexdigest() != sha256:
            raise OSError(f'OPSIN download failed its SHA-256 check: {digest.hexdigest()} != {sha256}')
        os.replace(partial, jar)
    finally:
        partial.unlink(missing_ok=True)
    return jar


def detect_agents(base, scope=0):
    """Detect existing agent parent folders under `base`, falling back to ['claude', 'agents']."""
    base = Path(base)
    found = []
    for agent, folders in ALL_AGENTS.items():
        candidates = [base / Path(folders[scope]).parent]
        candidates.extend(base / rel for rel in EXTRA_AGENT_DIRS.get(agent, ()))
        if any(p.is_dir() for p in candidates):
            found.append(agent)
    return found or ['claude', 'agents']


def resolve_agents(agents, base, scope=0):
    out = []
    for agent in agents:
        expanded = detect_agents(base, scope) if agent == 'auto' else [agent]
        for item in expanded:
            if item not in out:
                out.append(item)
    return out


def _is_link_to_source(target, source_resolved=None, source=None):
    """True when `target` is a distinct path (symlink/junction) that resolves to `source` (default `SOURCE`)."""
    source_resolved = source_resolved or (source or SOURCE).resolve()
    lexical = Path(os.path.abspath(target))
    try:
        return lexical != source_resolved and target.exists() and target.resolve() == source_resolved
    except OSError:
        return False


def destinations(ns):
    if ns.destination:
        return [Path(os.path.abspath(Path(d).expanduser())) for d in ns.destination]
    base = (Path(ns.project).expanduser() if ns.project else Path.home()).resolve()
    scope = 1 if ns.project else 0
    seen, out = set(), []
    for agent in resolve_agents(ns.agent, base, scope):
        rels = [ALL_AGENTS[agent][scope]]
        if scope == 0 and agent in agent_folders.VARIANT_SKILL_DIRS:
            parent, folder = agent_folders.VARIANT_SKILL_DIRS[agent]
            if (base / parent).is_dir():
                rels.append(folder)
        for rel in rels:
            target = Path(os.path.abspath(base / rel / SKILL_NAME))
            if target not in seen:
                seen.add(target)
                out.append(target)
    return out


def companion_targets(targets):
    """(source, folder) for every companion Skill beside each chemdraw target."""
    return [(source, Path(os.path.abspath(target.parent / name))) for target in targets for source, name in COMPANIONS]


def legacy_shadow_warnings(base, targets, source_print):
    """Warn when an older legacy user-scope Skill copy (e.g. ~/.codex/skills/chemdraw) may shadow targets."""
    base = Path(base)
    target_set = {Path(os.path.abspath(t)) for t in targets}
    source_resolved = SOURCE.resolve()
    warnings = []
    for rel in LEGACY_SKILL_DIRS:
        folder = Path(os.path.abspath(base / rel / SKILL_NAME))
        if folder in target_set or not (folder / 'SKILL.md').is_file():
            continue
        try:
            if folder.resolve() == source_resolved:
                continue
            other_print = fingerprint(folder)
        except OSError:
            other_print = 'unreadable'
        if other_print != source_print:
            warnings.append(
                f'Legacy Skill copy at {folder} differs from current source and may shadow newer '
                f'agent Skill folders; update it with '
                f'`python scripts/install.py --destination "{folder}" --apply` or remove it.'
            )
        for companion, name in COMPANIONS:
            folder = Path(os.path.abspath(base / rel / name))
            if folder in target_set or not (folder / 'SKILL.md').is_file():
                continue
            try:
                if folder.resolve() == companion.resolve() or fingerprint(folder) == fingerprint(companion):
                    continue
            except OSError:
                pass
            warnings.append(
                f'Legacy Skill copy at {folder} differs from the current companion Skill source and may '
                f'shadow newer agent Skill folders; remove it.'
            )
    return warnings


def venv_python(venv):
    return venv / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def probe_python(command):
    """(major, minor, bits) for a runnable interpreter command, else None."""
    code = 'import struct,sys;print(sys.version_info[0],sys.version_info[1],struct.calcsize("P")*8)'
    try:
        out = subprocess.run([*command, '-c', code], capture_output=True, encoding='utf-8', errors='replace', timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    parts = out.stdout.split()
    if out.returncode != 0 or len(parts) != 3:
        return None
    return tuple(int(x) for x in parts)


def supported(info):
    return bool(info) and info[2] == 64 and (3, 10) <= info[:2] <= (3, 13)


def uv_pythons():
    """Interpreters uv manages (`uv python find`), newest supported first; empty without uv."""
    uv = shutil.which('uv')
    found = []
    for version in ('3.12', '3.13', '3.11', '3.10') if uv else ():
        try:
            out = subprocess.run([uv, 'python', 'find', version], capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            break
        path = out.stdout.strip().splitlines()[-1].strip() if out.returncode == 0 and out.stdout.strip() else ''
        if path and Path(path).is_file() and path not in found:
            found.append(path)
    return found


def probe_candidates(requested):
    """Return (first supported 64-bit Python 3.10-3.13 command, rejected [(command, info), ...])."""
    if requested:
        found = shutil.which(requested) or (requested if Path(requested).is_file() else None)
        if not found:
            raise SystemExit(f'Python not found: {requested}')
        commands = [[found, f'-{v}'] for v in ('3.12', '3.13', '3.11', '3.10')] \
            if Path(found).stem.lower() == 'py' else [[found]]
    else:
        commands = [[sys.executable]]
        launcher = shutil.which('py') if os.name == 'nt' else None
        if launcher:
            commands += [[launcher, f'-{v}'] for v in ('3.12', '3.13', '3.11', '3.10')]
        for name in ('python3.12', 'python3.13', 'python3.11', 'python3.10', 'python3', 'python'):
            if shutil.which(name):
                commands.append([shutil.which(name)])
        commands += [[path] for path in uv_pythons()]
    rejected = []
    seen = set()
    for command in commands:
        info = probe_python(command)
        if supported(info):
            return command, rejected
        if info is not None:
            key = (command[0], info)
            if key not in seen:
                seen.add(key)
                rejected.append((command, info))
    return None, rejected


def base_python(requested):
    """First command that runs a 64-bit Python 3.10-3.13 (the toolkit's supported range)."""
    return probe_candidates(requested)[0]


def _git(folder, *args):
    """Output of a read-only git command in ``folder``; None when git or the repository is missing."""
    try:
        out = subprocess.run(['git', *args], cwd=folder, capture_output=True, text=True,
                             encoding='utf-8', errors='replace', timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def toolkit_source(path):
    """Which toolkit the runtime is built from: commit, branch, local edits, distance behind the remote.

    ``behind`` counts the commits that change this folder on the remote default branch and are
    missing here, as of the last fetch. Nothing is fetched, so the installer stays offline.
    """
    path = Path(path)
    commit = _git(path, 'rev-parse', 'HEAD') if path.is_dir() else None
    state = {'path': str(path), 'commit': commit, 'branch': None, 'modified': False,
             'behind': None, 'compared_with': None}
    if not commit:
        return state
    state['branch'] = _git(path, 'rev-parse', '--abbrev-ref', 'HEAD')
    state['modified'] = bool(_git(path, 'status', '--porcelain', '--', '.'))
    remote = _git(path, 'rev-parse', '--abbrev-ref', 'origin/HEAD') or 'origin/main'
    behind = _git(path, 'rev-list', '--count', f'HEAD..{remote}', '--', '.')
    if behind is not None:
        state.update(behind=int(behind), compared_with=remote)
    return state


def stale_toolkit_warning(state):
    """A sentence for the user when the toolkit source is older than the remote default branch."""
    if not state.get('behind'):
        return None
    count = state['behind']
    return (f"The runtime will be built from toolkit commit {state['commit'][:7]} (branch {state['branch']}), "
            f"which is {count} commit{'s' if count != 1 else ''} behind {state['compared_with']} as of the last "
            'fetch. Newer brief keys and tools will be missing. Update this checkout, or pass --toolkit-path '
            'with a current toolkit folder.')


def runtime_plan(ns, targets):
    if not ns.runtime:
        return {'action': 'skip'}
    venv = Path(ns.runtime_dir).expanduser().resolve() if ns.runtime_dir else None
    if venv is None:
        # Reuse a venv that an older installation placed beside the Skill.
        legacy = [t.parent / 'chemdraw-venv' for t in targets if venv_python(t.parent / 'chemdraw-venv').is_file()]
        venv = legacy[0] if legacy else cdx.default_runtime_dir()
    action = 'reuse' if venv_python(venv).is_file() else 'create'
    if action == 'reuse' and ns.rebuild_runtime:
        action = 'rebuild'
    base = None
    if action != 'reuse':
        base, rejected = probe_candidates(ns.python)
        if base is None:
            detail = ', '.join(
                f'Python {maj}.{mn} ({bits}-bit) at {" ".join(cmd)}'
                for cmd, (maj, mn, bits) in rejected[:3]
            )
            found_clause = f'Found unsupported {detail}; ' if detail else ''
            raise SystemExit(
                'The runtime needs a 64-bit Python 3.10-3.13 and none was found. '
                f'{found_clause}Python 3.14 and newer are not supported by the toolkit yet. '
                'Install Python 3.12 — e.g. `uv python install 3.12` (then `--python "<interpreter>"`) '
                'or the python.org 64-bit 3.12 installer (Windows: `py -3.12`) — and re-run.'
            )
    extras = ns.extras if ns.extras is not None else default_extras()
    toolkit = Path(ns.toolkit_path).expanduser().resolve() if ns.toolkit_path else TOOLKIT
    # base_python stays a command list: interpreter paths may contain spaces ("Program Files").
    return {'action': action, 'venv': str(venv), 'python': str(venv_python(venv)),
            'base_python': list(base) if base else None, 'extras': extras,
            # Always build from this checkout's toolkit/ so the runtime matches the Skill exactly.
            'toolkit_path': str(toolkit), 'toolkit_source': toolkit_source(toolkit)}


def backup_root(ns):
    return Path(ns.backup_root).expanduser().resolve() if ns.backup_root else data_dir() / 'backups'


def _file_in_use(folder):
    """The first file below `folder` that another program holds open, or None (Windows only)."""
    for path in sorted(folder.rglob('*')) if os.name == 'nt' else ():
        try:
            if path.is_file():
                os.rename(path, path)  # changes nothing; refused while the file is open elsewhere
        except OSError:
            return path
    return None


def _move_folder(source, target):
    """Move a folder. The source is removed only after every file has arrived."""
    try:
        os.rename(source, target)
    except OSError:  # another volume
        shutil.copytree(source, target, symlinks=True)
        shutil.rmtree(source, ignore_errors=True)


def install_one(target, source_print, backups, source=None):
    """Stage, verify and swap one Skill copy (`source` defaults to `SOURCE`). Returns the backup folder (or None).

    The old copy is set aside by one rename, which either happens completely or not at all, and
    is renamed back when a later step fails.
    """
    source = source or SOURCE
    target.parent.mkdir(parents=True, exist_ok=True)
    unique = uuid.uuid4().hex
    staging = target.parent / f'.chemdraw-install-{unique}'
    previous = target.parent / f'.chemdraw-previous-{unique}'
    backup, published = None, False
    try:
        shutil.copytree(source, staging, ignore=shutil.ignore_patterns(*IGNORED))
        if fingerprint(staging) != source_print:
            raise RuntimeError('staged Skill does not match the repository source')
        if target.exists():
            try:
                os.rename(target, previous)
            except OSError as exc:
                busy = _file_in_use(target)
                raise OSError(f'{target} was left unchanged because it cannot be moved: '
                              + (f'another program has {busy} open' if busy else str(exc))
                              + '. Close the program that uses this folder and run the installer again.') from exc
        os.replace(staging, target)
        published = True
        if fingerprint(target) != source_print:
            raise RuntimeError('installed Skill does not match the repository source')
        if previous.exists():
            backups.mkdir(parents=True, exist_ok=True)
            backup = backups / f'{time.strftime("%Y%m%d-%H%M%S")}-{unique[:8]}'
            _move_folder(previous, backup)
            (backup / 'BACKUP_ORIGIN.txt').write_text(f'{target}\n', encoding='utf-8')
    except BaseException:
        if previous.exists():
            if published:
                os.rename(target, staging)  # removed below
            os.rename(previous, target)
        elif published and not backup:
            shutil.rmtree(target, ignore_errors=True)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return backup


def install_runtime(plan, skill):
    """Create or reuse the venv and install the pinned toolkit; progress goes to stderr."""
    venv, python = Path(plan['venv']), Path(plan['python'])
    if plan['action'] in ('create', 'rebuild'):
        venv.parent.mkdir(parents=True, exist_ok=True)
        clear = ['--clear'] if plan['action'] == 'rebuild' else []
        # Creating a venv takes seconds; past this limit the step is stuck, not slow.
        subprocess.run([*plan['base_python'], '-m', 'venv', *clear, str(venv)], check=True,
                       stdout=sys.stderr, timeout=600)
    elif probe_python([str(python)]) is None:
        # Typical cause: the interpreter the venv was created from has been removed.
        raise OSError(f'The runtime venv at {venv} cannot start its Python. '
                      'Re-run with --rebuild-runtime to recreate it.')
    command = [str(python), str(skill / 'scripts' / 'install_runtime.py'), '--extras', *plan['extras']]
    if plan['toolkit_path']:
        command += ['--toolkit-path', plan['toolkit_path']]
    subprocess.run(command, check=True, stdout=sys.stderr, env=_child_env())


def needs_local_config(skill, python):
    """True when cdx.py's default search (a `chemdraw-venv` beside the Skill, then the shared venv) would not
    reach `python` first."""
    def own(path):  # a venv's python is a link to its base interpreter: do not follow it
        return os.path.normcase(os.path.abspath(str(path)))

    beside = venv_python(skill.parent / 'chemdraw-venv')
    if own(python) == own(beside):
        return False
    return own(python) != own(venv_python(cdx.default_runtime_dir())) or beside.is_file()


def record_runtime(skills, python):
    """Point every Skill folder at `python`: write runtime.local.json where cdx.py would not find it by default,
    and remove a runtime.local.json that would otherwise keep cdx.py on an older interpreter.

    The repository checkout (SOURCE) is included so `cdx.py` works from the checkout too; the
    file is ignored by Git and never copied into installations."""
    written, removed = [], []
    for skill in skills:
        config = skill / 'runtime.local.json'
        if needs_local_config(skill, python):
            config.write_text(json.dumps({'runtime_python': str(python)}, indent=2) + '\n', encoding='utf-8')
            written.append(config)
        elif config.is_file():
            config.unlink()
            removed.append(config)
    return {'written': written, 'removed': removed}


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog='Agents:\n' + '\n'.join(f'  {k} (~/{u}, <project>/{q})'
                                                              for k, (u, q) in sorted(ALL_AGENTS.items())))
    p.add_argument('--agent', nargs='+', metavar='AGENT', choices=sorted([*ALL_AGENTS, 'auto']), default=['claude'],
                   help='agent Skill folder(s) to install into, or auto to detect existing agent folders (default: claude)')
    p.add_argument('--project', help='install into this project instead of the home folder')
    p.add_argument('--destination', nargs='+', help='explicit Skill folder(s); overrides --agent/--project')
    p.add_argument('--runtime', action='store_true', help='create or reuse the shared toolkit venv')
    p.add_argument('--runtime-only', action='store_true',
                   help='only build the runtime for this checkout; installed Skill copies are left alone')
    p.add_argument('--runtime-dir', help=f'venv location (default: {cdx.default_runtime_dir()})')
    p.add_argument('--python', help='base interpreter for a new venv (64-bit Python 3.10-3.13)')
    p.add_argument('--extras', nargs='*', help='toolkit extras (default: all that apply to this OS)')
    p.add_argument('--mapping', nargs='*', choices=['rxnmapper', 'localmapper', 'all'], metavar='BACKEND',
                   help='also install the optional machine-learning atom-mapping backends, each in its own '
                        'environment (rxnmapper, localmapper, or all; no name means all; several hundred MB '
                        'with PyTorch). Without them map_reaction_atoms uses its built-in substructure method')
    p.add_argument('--opsin', action='store_true',
                   help=f'download the OPSIN {OPSIN_VERSION} JAR (SHA-256 verified) next to the shared venv')
    p.add_argument('--mcp', action='store_true',
                   help='register the cdxml-toolkit MCP server in the user-level configuration of the targeted '
                        'agents (not with --project or --destination; needs the runtime)')
    p.add_argument('--rebuild-runtime', action='store_true',
                   help='recreate the runtime venv from scratch (use when it no longer starts)')
    p.add_argument('--toolkit-path', help='toolkit source folder to build the runtime from (default: toolkit/ of this checkout)')
    p.add_argument('--backup-root', help=f'where replaced installations go (default: {data_dir() / "backups"})')
    p.add_argument('--apply', action='store_true', help='install; without it only the proposal is printed')
    ns = p.parse_args(argv)
    for extra in ns.extras or ():
        if not re.fullmatch(r'[a-z][a-z0-9_-]*', extra):
            p.error(f'invalid extra: {extra}')
    return ns


def _strip_jsonc(text):
    out = []
    i = 0
    in_str = False
    escape = False
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == '/' and i + 1 < n and text[i + 1] == '/':
            while i < n and text[i] not in '\r\n':
                i += 1
        elif ch == '/' and i + 1 < n and text[i + 1] == '*':
            i += 2
            while i + 1 < n and not (text[i] == '*' and text[i + 1] == '/'):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    return _drop_trailing_commas(''.join(out))


def _drop_trailing_commas(text):
    """Remove a comma that is followed only by whitespace and a closing bracket, outside strings."""
    out = []
    in_str = escape = False
    for i, ch in enumerate(text):
        if in_str:
            out.append(ch)
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == ',' and text[i + 1:].lstrip()[:1] in ('}', ']'):
            continue
        out.append(ch)
    return ''.join(out)


class ManualConfig(Exception):
    """The file cannot be rewritten without losing something; the user gets the snippet instead."""

    def __init__(self, reason, snippet):
        super().__init__(reason)
        self.snippet = snippet


_CONFIG_BACKUPS = None  # folder for copies of configuration files, set while apply_mcp_configs runs
_LAST_CONFIG_BACKUP = None


def _read_config(path):
    """Text of a configuration file with \\n line ends, without a byte order mark; '' when absent."""
    return path.read_text(encoding='utf-8-sig') if path.is_file() else ''


def _write_config(path, text):
    """Write a configuration file, keeping its line ends and a copy of what was there."""
    global _LAST_CONFIG_BACKUP
    path = Path(path)
    newline = os.linesep
    if path.is_file():
        if _read_config(path) == text:
            return
        newline = '\r\n' if b'\r\n' in path.read_bytes() else '\n'
        if _CONFIG_BACKUPS is not None:
            folder = Path(_CONFIG_BACKUPS) / 'configs' / f'{time.strftime("%Y%m%d-%H%M%S")}-{uuid.uuid4().hex[:8]}'
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, folder / path.name)
            (folder / 'BACKUP_ORIGIN.txt').write_text(f'{path}\n', encoding='utf-8')
            _LAST_CONFIG_BACKUP = folder / path.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', newline).encode('utf-8'))


def _unique_pairs(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError('a key appears twice')
    return dict(pairs)


_SERVER_ARGS = ['-m', 'cdxml_toolkit.mcp_runtime']


def _server_args(command, args):
    """Arguments an existing entry keeps once its interpreter is replaced.

    ValueError when the entry starts the server in another way (a launcher, a URL, another
    module): a new interpreter in front of those arguments would not work.
    """
    if not command or not isinstance(command, str):
        raise ValueError('the existing cdxml-toolkit entry has no plain command')
    if not args and _SERVER_ARGS[1] not in command:
        return _SERVER_ARGS
    if not isinstance(args, list) or args[:2] != _SERVER_ARGS:
        raise ValueError('the existing cdxml-toolkit entry has arguments of its own')
    return args


def _merged_server(old, new):
    """`new` with everything the user set in `old`; only the interpreter is replaced."""
    if old is None or old == {}:
        return new
    if not isinstance(old, dict):
        raise ValueError('the existing cdxml-toolkit entry is not an object')
    command = old.get('command')
    if isinstance(new['command'], list):  # the interpreter and its arguments in one list
        if not isinstance(command, list) or not command:
            raise ValueError('the existing cdxml-toolkit entry has no command list')
        ours = {'command': [new['command'][0], *_server_args(command[0], command[1:])]}
    else:
        ours = {'command': new['command'], 'args': _server_args(command, old.get('args'))}
    return {**old, **ours, **{key: item for key, item in new.items() if key not in old and key not in ours}}


def _merge_json_config(path, keys, value, *, ensure_ascii=True, prepare=None):
    """Merge the server entry ``value`` into ``data[keys[0]][keys[1]]...`` of a JSON configuration file.

    A file with comments is left alone: writing it back as JSON would delete them. So is one whose
    sections are not objects, because the entry would replace the user's value.
    """
    fragment = value
    for key in reversed(keys):
        fragment = {key: fragment}
    snippet = json.dumps(fragment, indent=2, ensure_ascii=ensure_ascii)
    raw = _read_config(path)
    stripped = _strip_jsonc(raw)
    if stripped != _drop_trailing_commas(raw):
        raise ManualConfig('the file has comments', snippet)
    try:
        data = json.loads(stripped, object_pairs_hook=_unique_pairs) if stripped.strip() else {}
    except ValueError as exc:
        raise ManualConfig(f'the file is not valid JSON ({exc})', snippet) from exc
    before = json.dumps(data)
    if prepare:
        prepare(data)
    section = data
    for depth, key in enumerate(keys):
        if not isinstance(section, dict):
            raise ManualConfig(f'{".".join(keys[:depth]) or "the file"} is not a JSON object', snippet)
        if depth < len(keys) - 1:
            if section.get(key) is None:
                section[key] = {}
            section = section[key]
    try:
        section[keys[-1]] = _merged_server(section.get(keys[-1]), value)
    except ValueError as exc:
        raise ManualConfig(str(exc), snippet) from exc
    if json.dumps(data) != before:
        _write_config(path, json.dumps(data, indent=2, ensure_ascii=ensure_ascii) + '\n')


def _appdata_base(home):
    home = Path(home).resolve()
    real_home = Path(os.environ.get('USERPROFILE') or os.environ.get('HOME') or Path.home()).resolve()
    if os.name == 'nt':
        if home == real_home and os.environ.get('APPDATA'):
            return Path(os.environ['APPDATA']).resolve()
        return (home / 'AppData' / 'Roaming').resolve()
    if sys.platform == 'darwin':
        return (home / 'Library' / 'Application Support').resolve()
    if home == real_home and os.environ.get('XDG_CONFIG_HOME'):
        return Path(os.environ['XDG_CONFIG_HOME']).resolve()
    return (home / '.config').resolve()


def _mcp_specs(agents, home, python_cmd):
    """Build native MCP / Skill configuration descriptors for selected harnesses."""
    home = Path(home)
    appdata = _appdata_base(home)
    specs = []
    seen_paths = set()

    def add(agent, path, fmt, **extra):
        resolved = Path(os.path.abspath(path))
        if resolved in seen_paths:
            return
        seen_paths.add(resolved)
        specs.append({'agent': agent, 'path': str(resolved), 'format': fmt, **extra})

    for agent in agents:
        if agent == 'codex':
            add(agent, home / '.codex' / 'config.toml', 'codex_toml')
        elif agent == 'claude':
            add(agent, home / '.claude.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'cursor':
            add(agent, home / '.cursor' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'windsurf':
            add(agent, home / '.codeium' / 'windsurf' / 'mcp_config.json', 'json_key', root_key='mcpServers',
                entry_key='cdxml-toolkit', value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'gemini':
            add(agent, home / '.gemini' / 'settings.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'copilot':
            add(agent, home / '.copilot' / 'mcp-config.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'type': 'local', 'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime'], 'tools': ['*']})
            vsc_mcp = appdata / 'Code' / 'User' / 'mcp.json'
            if vsc_mcp.parent.is_dir():
                add(agent, vsc_mcp, 'json_key', root_key='servers', entry_key='cdxml-toolkit',
                    value={'type': 'stdio', 'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'opencode':
            oc_dir = home / '.config' / 'opencode'
            target = oc_dir / 'opencode.jsonc' if (oc_dir / 'opencode.jsonc').is_file() else oc_dir / 'opencode.json'
            add(agent, target, 'opencode_json')
        elif agent == 'antigravity':
            add(agent, home / '.gemini' / 'antigravity' / 'mcp_config.json', 'json_key', root_key='mcpServers',
                entry_key='cdxml-toolkit', value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'kimi':
            add(agent, home / '.kimi-code' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
            add(agent, home / '.kimi' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'zcode':
            add(agent, home / '.zcode' / 'cli' / 'config.json', 'zcode_json')
        elif agent == 'dsh':
            add(agent, home / '.dsh' / 'cordis.patch.yml', 'dsh_cordis_yaml')
        elif agent == 'qoder':
            add(agent, home / '.qoder' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
            if (home / '.qoder-cn').is_dir():
                add(agent, home / '.qoder-cn' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                    value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'codebuddy':
            add(agent, home / '.codebuddy' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
            if (home / '.workbuddy').is_dir():
                add(agent, home / '.workbuddy' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                    value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'lingma':
            add(agent, home / '.lingma' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'comate':
            add(agent, home / '.comate' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'codegeex':
            add(agent, home / '.codegeex' / 'mcp.json', 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'cline':
            add(agent, home / '.cline' / 'data' / 'settings' / 'cline_mcp_settings.json', 'json_key',
                root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime'], 'disabled': False})
            vsc = appdata / 'Code' / 'User' / 'globalStorage' / 'saoudrizwan.claude-dev' / 'settings' / 'cline_mcp_settings.json'
            if vsc.parent.parent.is_dir():
                add(agent, vsc, 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                    value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime'], 'disabled': False})
        elif agent == 'roo':
            vsc = appdata / 'Code' / 'User' / 'globalStorage' / 'rooveterinaryinc.roo-cline' / 'settings' / 'mcp_settings.json'
            target = vsc if vsc.parent.parent.is_dir() else (home / '.roo' / 'mcp.json')
            add(agent, target, 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime'], 'disabled': False})
        elif agent == 'goose':
            folder = appdata / 'Block' / 'goose' / 'config' if os.name == 'nt' else home / '.config' / 'goose'
            add(agent, folder / 'config.yaml', 'goose_yaml')
        elif agent == 'trae':
            add(agent, appdata / 'Trae' / 'User' / 'mcp.json', 'json_key', root_key='mcpServers',
                entry_key='cdxml-toolkit', value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
            for cn_variant in ('TRAE SOLO', 'Trae CN'):
                cn_mcp = appdata / cn_variant / 'User' / 'mcp.json'
                if cn_mcp.parent.parent.is_dir():
                    add(agent, cn_mcp, 'json_key', root_key='mcpServers', entry_key='cdxml-toolkit',
                        value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'kiro':
            add(agent, home / '.kiro' / 'settings' / 'mcp.json', 'json_key', root_key='mcpServers',
                entry_key='cdxml-toolkit', value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'qwen':
            add(agent, home / '.qwen' / 'settings.json', 'json_key', root_key='mcpServers',
                entry_key='cdxml-toolkit', value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'amp':
            add(agent, home / '.config' / 'amp' / 'settings.json', 'json_key', root_key='amp.mcpServers',
                entry_key='cdxml-toolkit', value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'continue':
            add(agent, home / '.continue' / 'mcpServers' / 'cdxml-toolkit.yaml', 'continue_yaml')
        elif agent == 'zed':
            zed_dir = appdata / 'Zed' if os.name == 'nt' else home / '.config' / 'zed'
            add(agent, zed_dir / 'settings.json', 'json_key', root_key='context_servers',
                entry_key='cdxml-toolkit', value={'command': python_cmd, 'args': ['-m', 'cdxml_toolkit.mcp_runtime']})
        elif agent == 'aider':
            add(agent, home / '.aider.conf.yml', 'aider_yaml')
    return specs


def _load_toml(text):
    """Parsed TOML, or None on a Python without tomllib (3.10 and older)."""
    try:
        import tomllib
    except ImportError:
        return None
    return tomllib.loads(text)


_TOML_STRING = r'"(?:[^"\\\n]|\\.)*"' r"|'[^'\n]*'"


def _toml_server_body(body, python_cmd):
    """The lines of an existing server table with a new interpreter; everything else stays."""
    if not any(line.split('#')[0].strip() for line in body.splitlines()):
        return f'command = {json.dumps(python_cmd, ensure_ascii=False)}\nargs = {json.dumps(_SERVER_ARGS)}\n' + body

    def find(key, value):
        return re.search(rf"""(?m)^[ \t]*(["']?){key}\1[ \t]*=[ \t]*({value})[ \t]*(?:#.*)?$""", body)

    def text(token):
        return json.loads(token) if token[0] == '"' else token[1:-1]

    command, args = find('command', _TOML_STRING), find('args', rf"""\[(?:[^\]"'#]|{_TOML_STRING})*\]""")
    if not command or (not args and re.search(r"""(?m)^[ \t]*["']?args\b""", body)):
        raise ValueError('the existing cdxml-toolkit entry has a command or arguments in an unexpected form')
    old = [text(token) for token in re.findall(_TOML_STRING, args.group(2))] if args else []
    new = _server_args(text(command.group(2)), old)
    edits = [(*command.span(2), json.dumps(python_cmd, ensure_ascii=False))]
    if args and new != old:
        edits.append((*args.span(2), json.dumps(new)))
    elif not args:
        edits.append((command.start(), command.start(), f'args = {json.dumps(new)}\n'))
    for start, end, value in sorted(edits, reverse=True):
        body = body[:start] + value + body[end:]
    return body


def _upsert_codex_toml(path, python_cmd):
    header_line = '[mcp_servers.cdxml-toolkit]\n'
    block = header_line + _toml_server_body('', python_cmd)
    existing = _read_config(path)
    lines = existing.splitlines(keepends=True)
    table = r"""\s*\[\s*(["']?)mcp_servers\1\s*\.\s*(["']?)cdxml-toolkit\2\s*"""
    header, subtable = re.compile(table + r'\]\s*(#.*)?$'), re.compile(table + r'\.')
    found = [i for i, line in enumerate(lines) if header.match(line)]
    # Without a parser, any other spelling of our entry or of an inline mcp_servers table is left to the user.
    unread = any(re.search(r"""^[^#]*cdxml-toolkit["']?\s*[.=]|^\s*["']?mcp_servers["']?\s*=""", line)
                 for line in lines if not header.match(line) and not (found and subtable.match(line)))
    try:
        before = _load_toml(existing)
        if before is None:
            if len(found) > 1 or unread:
                raise ValueError('the file spells the entry in a way this installer cannot update')
        else:
            servers = before.setdefault('mcp_servers', {})
            servers['cdxml-toolkit'] = _merged_server(servers.get('cdxml-toolkit'),
                                                      {'command': python_cmd, 'args': _SERVER_ARGS})
        if found:
            start = found[0] + 1
            end = next((i for i in range(start, len(lines)) if re.match(r'\s*\[', lines[i])), len(lines))
            head = ''.join(lines[:start])
            updated = (head if head.endswith('\n') else head + '\n') + _toml_server_body(
                ''.join(lines[start:end]), python_cmd) + ''.join(lines[end:])
        else:
            sep = '' if not existing or existing.endswith('\n') else '\n'
            updated = existing + (sep + '\n' if existing else '') + block
        if before is not None and _load_toml(updated) != before:
            raise ValueError('the file spells the entry in a way this installer cannot update')
    except (ValueError, KeyError, AttributeError, TypeError) as exc:
        raise ManualConfig(str(exc), block) from exc
    _write_config(path, updated)


def _indent(line):
    return len(line) - len(line.lstrip(' '))


_YAML_QUOTED = r'"(?:[^"\\]|\\.)*"' r"|'(?:[^']|'')*'"
_YAML_COMMENT = r'(?<=\s)#[^\n]*'
# A quoted text, or words of plain text, inside a bracket list.
_YAML_ITEM = rf"""{_YAML_QUOTED}|(?!["'#])[^\s,\[\]{{}}]+(?:[ \t]+(?!\#)[^\s,\[\]{{}}]+)*"""
_YAML_GAP = rf'(?:\s|{_YAML_COMMENT}\n)*'
# What follows `key:` when it is a bracket list of scalars, over any number of lines and at any indent.
_YAML_LIST = re.compile(rf'[ \t]+\[({_YAML_GAP}(?:(?:{_YAML_ITEM}){_YAML_GAP},{_YAML_GAP})*'
                        rf'(?:(?:{_YAML_ITEM}){_YAML_GAP})?)\][ \t]*(?:{_YAML_COMMENT})?\n')


def _yaml_section(lines, key, indent, first, last):
    """(start, end, value) of `key:` at `indent` within lines[first:last]; None when it is absent.

    `value` is what follows the colon on the same line. Comments and blank
    lines after the section are not part of it.
    """
    pattern = re.compile(rf"""{' ' * indent}(["']?){re.escape(key)}\1\s*:(\s.*)?$""")
    found = [i for i in range(first, last) if pattern.match(lines[i].rstrip('\n'))]
    if not found:
        return None
    if len(found) > 1:
        raise ValueError(f'{key} appears twice')
    start = found[0]
    end = start + 1
    for i in range(start + 1, last):
        text = lines[i].strip()
        if not text or text.startswith('#'):
            continue
        # A list may stand at the indent of the key that owns it.
        if _indent(lines[i]) < indent or (_indent(lines[i]) == indent and not re.match(r'-(\s|$)', text)):
            break
        end = i + 1
    value = pattern.match(lines[start].rstrip('\n')).group(2) or ''
    brackets = _yaml_bracket_list(lines[start:last]) if value.lstrip().startswith('[') else None
    if brackets:
        end = start + brackets.group().count('\n')
    if _yaml_open_brackets(''.join(lines[start:end])):
        raise ValueError(f'{key} holds a bracket that closes outside it')
    return start, end, _yaml_without_comment(value.strip())


def _yaml_open_brackets(text):
    """How many more brackets the text opens than it closes, quoted texts and comments aside."""
    bare = re.sub(rf'(?<![^\s\[\]{{}},:])(?:{_YAML_QUOTED})|(?<!\S)#[^\n]*', '', text)
    return len(re.findall(r'[\[{]', bare)) - len(re.findall(r'[\]}]', bare))


def _yaml_bracket_list(lines):
    """Match of the bracket list of scalars that the `key:` on the first line holds, or None."""
    return _YAML_LIST.match(''.join(lines).partition(':')[2])


def _yaml_without_comment(value):
    if value[:1] in ('"', "'"):  # a quoted value may contain #
        quoted = re.match(rf'({_YAML_QUOTED})\s+#', value)
        return quoted.group(1) if quoted else value
    return re.sub(r'(^|\s)#.*$', '', value).strip()


def _yaml_scalar(value):
    """Text of a one-line scalar, None for null; ValueError for an anchor, alias, tag, block or collection."""
    if value in ('', 'null', '~'):
        return None
    if value[0] in ('"', "'"):
        if not re.fullmatch(_YAML_QUOTED, value):
            raise ValueError('a quoted value has an unexpected form')
        return json.loads(value) if value[0] == '"' else value[1:-1].replace("''", "'")
    if re.match(r'[\[\]{}&*!|>%@`,#]|[-?:](\s|$)', value) or re.search(r':(\s|$)', value):
        raise ValueError('a value is not plain text')
    return value


def _yaml_items(lines, section):
    """Values of a list of scalars, written as a block or in brackets."""
    start, end, value = section
    rows = [line.strip() for line in lines[start + 1:end] if line.strip() and not line.lstrip().startswith('#')]
    if value[:1] == '[':
        brackets = _yaml_bracket_list(lines[start:end])
        if not brackets:
            raise ValueError('a list has an unexpected form')
        found = re.finditer(rf'{_YAML_COMMENT}|({_YAML_ITEM})', brackets.group(1))
        return [_yaml_scalar(item.group(1)) for item in found if item.group(1)]
    if value not in ('', 'null', '~') or not all(re.match(r'-(\s|$)', row) for row in rows):
        raise ValueError('a list has an unexpected form')
    return [_yaml_scalar(_yaml_without_comment(row[1:].strip())) for row in rows]


def _yaml_set_value(line, old, new):
    """`key: old  # comment` with another value and the same comment."""
    key, _, tail = line.partition(':')
    return f'{key}:{tail.replace(old, new, 1)}'.rstrip() + '\n'


def _yaml_merge_server(lines, first, last, key, indent, python_cmd):
    """Replace the interpreter of the server whose `key:` (command) stands at `indent`; the rest stays."""
    if _yaml_section(lines, '<<', indent, first, last):
        raise ValueError('the existing cdxml-toolkit entry takes values from another one')
    command = _yaml_section(lines, key, indent, first, last)
    if command is None or command[1] > command[0] + 1:
        raise ValueError('the existing cdxml-toolkit entry has no plain command')
    at, _, value = command
    old, args = _yaml_scalar(value), _yaml_section(lines, 'args', indent, first, last)
    items = _yaml_items(lines, args) if args else []
    new = _server_args(old, items)
    if old != python_cmd:
        lines[at] = _yaml_set_value(lines[at], value, json.dumps(python_cmd))
    if new != items:
        if args and args[1] > args[0] + 1:
            raise ValueError('an empty list has an unexpected form')
        pad = ' ' * indent
        rows = [f'{pad}  - {json.dumps(item)}\n' for item in new]
        if args:
            lines[args[0]] = _yaml_set_value(lines[args[0]], args[2], '')
            lines[args[0] + 1:args[0] + 1] = rows
        else:
            lines[at + 1:at + 1] = [f'{pad}args:\n', *rows]


def _yaml_command_indent(lines, first, last):
    """Indent of the only `command:` key within lines[first:last]."""
    found = [line for line in lines[first:last] if re.match(r"""\s*(["']?)command\1\s*:""", line)]
    if len(found) != 1:
        raise ValueError('the existing cdxml-toolkit entry has no single command')
    return _indent(found[0])


def _yaml_child_indent(lines, form):
    """Indent of the first entry of a section, 2 when it is empty; its text must match `form`."""
    for line in lines:
        if line.strip() and not line.lstrip().startswith('#'):
            if not re.match(form, line.lstrip()):
                raise ValueError('the section has an unexpected layout')
            return _indent(line)
    return 2


def _yaml_content(lines):
    """The lines that are neither blank, a comment nor a leading `---`; ValueError for a second document or a tab."""
    content = [line for line in lines if line.strip() and not line.lstrip().startswith('#')]
    if content and content[0].rstrip() == '---':
        content = content[1:]
    if any(re.match(r'(---|\.\.\.)(\s|$)|[\t%]', line) for line in content):
        raise ValueError('the file is not one plain YAML document')
    return content


def _yaml_split(existing):
    lines = existing.splitlines(keepends=True)
    if lines and not lines[-1].endswith('\n'):
        lines[-1] += '\n'
    return lines


def _yaml_lines(existing):
    """Lines of a block-style YAML mapping; ValueError for any layout this installer cannot edit."""
    lines = _yaml_split(existing)
    content = _yaml_content(lines)
    if content and re.match(r'[\s{\[-]', content[0]):
        raise ValueError('the file is not one block-style YAML mapping')
    return lines


def _write_yaml(path, lines):
    """Write the lines; ValueError when PyYAML is at hand and cannot read them."""
    text = ''.join(lines)
    try:
        import yaml
    except ImportError:
        yaml = None
    if yaml:
        try:
            yaml.compose(text)
        except yaml.YAMLError as exc:
            raise ValueError('the file would not be valid YAML') from exc
    _write_config(path, text)


def _upsert_goose_yaml(path, python_cmd):
    fields = {'enabled': 'true', 'type': 'stdio', 'name': 'cdxml-toolkit', 'cmd': json.dumps(python_cmd),
              'args': None, 'timeout': '600',
              'description': 'ChemDraw CDXML and 3D Mol* / 2D Studio chemistry toolkit'}

    def body(indent):
        pad = ' ' * indent
        rows = []
        for key, value in fields.items():
            rows += [f'{pad}{key}: {value}\n'] if value else [f'{pad}args:\n', *(f'{pad}- {a}\n' for a in _SERVER_ARGS)]
        return rows

    def entry(indent):
        return [f'{" " * indent}cdxml-toolkit:\n', *body(indent + 2)]

    try:
        lines = _yaml_lines(_read_config(path))
        section = _yaml_section(lines, 'extensions', 0, 0, len(lines))
        if section is None:
            lines += ['extensions:\n', *entry(2)]
        else:
            start, end, value = section
            if value in ('{}', 'null', '~'):
                lines[start] = _yaml_set_value(lines[start], value, '')
            elif value:
                raise ValueError('extensions is not a block-style mapping')
            indent = _yaml_child_indent(lines[start + 1:end], r'["\']?\w')
            own = _yaml_section(lines, 'cdxml-toolkit', indent, start + 1, end)
            if own is None:
                lines[start + 1:start + 1] = entry(indent)
            else:
                first, last, value = own
                if value not in ('', '{}', 'null', '~'):
                    raise ValueError('the existing cdxml-toolkit entry is not a plain block-style mapping')
                if value:
                    lines[first] = _yaml_set_value(lines[first], value, '')
                if last == first + 1:
                    lines[last:last] = body(indent + 2)
                else:
                    child = _yaml_child_indent(lines[first + 1:last], r'["\']?\w')
                    _yaml_merge_server(lines, first + 1, last, 'cmd', child, python_cmd)
                    last = _yaml_section(lines, 'cdxml-toolkit', indent, start + 1, len(lines))[1]
                    lines[last:last] = [f'{" " * child}{key}: {value}\n' for key, value in fields.items()
                                        if value and not _yaml_section(lines, key, child, first + 1, last)]
        _write_yaml(path, lines)
    except ValueError as exc:
        raise ManualConfig(str(exc), 'extensions:\n' + ''.join(entry(2))) from exc


def _upsert_aider_yaml(path, skill_md_path):
    item = json.dumps(str(skill_md_path))

    def reads_skill(section):
        """True when the list or the single value of `read` names SKILL.md."""
        start, end, value = section
        if value and value[0] != '[':
            entries = [value]
        elif value:
            entries = [json.dumps(entry) for entry in _yaml_items(lines, section)]
        else:
            indent = _yaml_child_indent(lines[start + 1:end], r'-\s')
            entries = [_yaml_without_comment(line.strip()[1:].strip()) for line in lines[start + 1:end]
                       if re.match(rf'{" " * indent}-\s', line)]
        for entry in entries:
            try:
                name = _yaml_scalar(entry)
            except ValueError:  # an entry of another form is not ours
                continue
            if name and os.path.normcase(os.path.normpath(name)) == os.path.normcase(os.path.normpath(skill_md_path)):
                return True
        return False

    try:
        lines = _yaml_lines(_read_config(path))
        section = _yaml_section(lines, 'read', 0, 0, len(lines))
        if section is None:
            lines += ['read:\n', f'  - {item}\n']
        else:
            if reads_skill(section):
                return
            start, end, value = section
            if value == '[]':
                lines[start], value = _yaml_set_value(lines[start], value, ''), ''
            if value and (value[0] in '[{&*!|>' or end > start + 1):
                raise ValueError('read is not a block-style list')
            indent = _yaml_child_indent(lines[start + 1:end], r'-\s')
            kept = [f'  - {value}\n'] if value and value not in ('null', '~') else []
            if value:
                lines[start] = _yaml_set_value(lines[start], value, '')
            lines[start + 1:start + 1] = [f'{" " * indent}- {item}\n', *kept]
        _write_yaml(path, lines)
    except ValueError as exc:
        raise ManualConfig(str(exc), f'read:\n  - {item}\n') from exc


def _upsert_dsh_cordis_yaml(path, python_cmd):
    begin, finish, server_id = '# BEGIN chemdraw-skill mcp', '# END chemdraw-skill mcp', 'mcp-cdxml-toolkit'

    def block(indent):
        pad = ' ' * indent
        rows = ('- insert:', f'    - id: {server_id}', '      name: "@deepseek-ai/dsh-mcp-client"', '      config:',
                '        transport: stdio', '        serverName: cdxml_toolkit',
                f'        command: {json.dumps(python_cmd)}', '        args:',
                *(f'          - {json.dumps(arg)}' for arg in _SERVER_ARGS))
        return [f'{begin}\n', *(f'{pad}{row}\n' for row in rows), f'{finish}\n']

    try:
        lines = _yaml_split(_read_config(path))
        content = _yaml_content(lines)
        first = next((i for i, line in enumerate(lines) if line.rstrip() == begin), None)
        last = next((i for i in range(first, len(lines)) if lines[i].rstrip() == finish), None) if first is not None else None
        outside = lines if last is None else lines[:first] + lines[last:]
        if any(server_id in line.split('#')[0] for line in outside):
            raise ValueError(f'the file has a {server_id} entry of its own')
        if last is not None:
            _yaml_merge_server(lines, first, last, 'command', _yaml_command_indent(lines, first, last), python_cmd)
        elif [line.strip() for line in content] == ['[]']:
            at = lines.index(content[0])
            lines[at:at + 1] = block(0)
        elif content and not re.match(r'\s*-(\s|$)', content[0]):
            raise ValueError('the file is not a block-style YAML list')
        else:
            lines += block(_indent(content[0]) if content else 0)
        _write_yaml(path, lines)
    except ValueError as exc:
        raise ManualConfig(str(exc), ''.join(block(0))) from exc


def _yaml_merge_list_server(lines, name, python_cmd):
    """Replace the interpreter of the `mcpServers` list entry called `name`."""
    section = _yaml_section(lines, 'mcpServers', 0, 0, len(lines))
    start, end, _ = section or (0, 0, '')
    dash = _yaml_child_indent(lines[start + 1:end], r'-\s')
    starts = [i for i in range(start + 1, end) if re.match(rf'{" " * dash}-\s', lines[i])]
    own = []
    for first, last in zip(starts, [*starts[1:], end]):
        entry = [_yaml_swap(lines[first], dash, ' '), *lines[first + 1:last]]  # the entry as a plain mapping
        indent = _yaml_child_indent(entry, r'["\']?\w')
        named = _yaml_section(entry, 'name', indent, 0, len(entry))
        if named and named[1] == named[0] + 1 and named[2].strip('"\'') == name:
            own.append((first, last, entry, indent))
    if len(own) != 1:
        raise ValueError(f'the file has no single {name} server')
    first, last, entry, indent = own[0]
    _yaml_merge_server(entry, 0, len(entry), 'command', indent, python_cmd)
    lines[first:last] = [_yaml_swap(entry[0], dash, '-'), *entry[1:]]


def _yaml_swap(line, at, char):
    return line[:at] + char + line[at + 1:]


def _upsert_continue_yaml(path, python_cmd):
    content = (
        'name: ChemDraw Toolkit MCP\n'
        'version: 1.0.0\n'
        'schema: v1\n'
        'mcpServers:\n'
        '  - name: cdxml-toolkit\n'
        f'    command: {json.dumps(python_cmd)}\n'
        '    args:\n'
        '      - -m\n'
        '      - cdxml_toolkit.mcp_runtime\n'
    )
    try:
        lines = _yaml_lines(_read_config(path))
        if not _yaml_content(lines):
            lines += [content]
        else:
            _yaml_merge_list_server(lines, 'cdxml-toolkit', python_cmd)
        _write_yaml(path, lines)
    except ValueError as exc:
        raise ManualConfig(str(exc), content) from exc


def _drop_removed_opencode_server(data):
    """Remove a `chemdraw` entry that starts scripts/mcp_server.py, a file the Skill no longer has."""
    servers = data.get('mcp')
    legacy = servers.get('chemdraw') if isinstance(servers, dict) else None
    if isinstance(legacy, dict) and any('mcp_server.py' in str(c) for c in (legacy.get('command') or [])):
        del servers['chemdraw']


def has_toolkit(python):
    """True when this interpreter starts and can import the toolkit."""
    code = 'import importlib.util, sys; sys.exit(importlib.util.find_spec("cdxml_toolkit") is None)'
    try:
        return subprocess.run([str(python), '-I', '-c', code], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def skip_mcp_without_runtime(specs, python):
    """Mark every entry that would start a server from an interpreter without the toolkit."""
    reason = (f'{python} is not a runtime with the toolkit; build it with '
              '`python scripts/install.py --runtime --mcp --apply`')
    return [spec if spec['format'] == 'aider_yaml' else {**spec, 'status': 'skipped', 'reason': reason}
            for spec in specs]


def apply_mcp_configs(specs, python_cmd, skill_md_path, backups=None):
    """Write the MCP server entry into each client's configuration, keeping a copy of every file changed."""
    global _CONFIG_BACKUPS, _LAST_CONFIG_BACKUP
    _CONFIG_BACKUPS = backups
    results = []
    for spec in specs:
        if spec.get('status') == 'skipped':
            results.append(spec)
            continue
        path = Path(spec['path'])
        fmt = spec['format']
        _LAST_CONFIG_BACKUP = None
        try:
            if fmt == 'codex_toml':
                _upsert_codex_toml(path, python_cmd)
            elif fmt == 'goose_yaml':
                _upsert_goose_yaml(path, python_cmd)
            elif fmt == 'dsh_cordis_yaml':
                _upsert_dsh_cordis_yaml(path, python_cmd)
            elif fmt == 'zcode_json':
                _merge_json_config(path, ('mcp', 'servers', 'cdxml-toolkit'),
                                   {'command': python_cmd, 'args': _SERVER_ARGS},
                                   ensure_ascii=False)
            elif fmt == 'continue_yaml':
                _upsert_continue_yaml(path, python_cmd)
            elif fmt == 'aider_yaml':
                _upsert_aider_yaml(path, skill_md_path)
            elif fmt == 'opencode_json':
                _merge_json_config(path, ('mcp', 'cdxml-toolkit'),
                                   {'type': 'local', 'command': [python_cmd, *_SERVER_ARGS],
                                    'enabled': True}, prepare=_drop_removed_opencode_server)
            elif fmt == 'json_key':
                _merge_json_config(path, (spec['root_key'], spec['entry_key']), spec['value'])
            results.append({**spec, 'status': 'configured',
                            'backup': str(_LAST_CONFIG_BACKUP) if _LAST_CONFIG_BACKUP else None})
        except ManualConfig as manual:
            results.append({**spec, 'status': 'manual', 'reason': f'{manual}; put this entry into {path} by hand',
                            'snippet': manual.snippet})
        except Exception as exc:
            results.append({**spec, 'status': 'failed', 'error': str(exc)})
    return results


def main(argv=None):
    ns = parse(argv)
    if not (SOURCE / 'SKILL.md').is_file():
        raise SystemExit(f'Deployable Skill not found: {SOURCE}')
    if ns.runtime_only or ns.mapping is not None:
        ns.runtime = True
    targets = [] if ns.runtime_only else destinations(ns)
    backups = backup_root(ns)
    source_resolved = SOURCE.resolve()
    for target in targets:
        resolved_target = target.resolve() if target.exists() else None
        if target == source_resolved or source_resolved in target.parents or (
            resolved_target is not None and source_resolved in resolved_target.parents
        ):
            raise SystemExit(f'Destination must lie outside the repository Skill source: {target}')
        if target in backups.parents or backups == target:
            raise SystemExit('The backup folder must not be inside an installed Skill.')
    source_print = fingerprint(SOURCE)
    companions = companion_targets(targets)
    for source, target in companions:
        if not (source / 'SKILL.md').is_file():
            raise SystemExit(f'Companion Skill not found: {source}')
        if target in backups.parents or backups == target:
            raise SystemExit('The backup folder must not be inside an installed Skill.')
        if source.resolve() in target.parents or target == source.resolve():
            raise SystemExit(f'Destination must lie outside the repository Skill source: {target}')
    companion_prints = {source: fingerprint(source) for source, _ in COMPANIONS}
    installations = [
        {
            'destination': str(t),
            'existing': t.exists(),
            **({'linked_to_source': True} if _is_link_to_source(t, source_resolved) else {}),
        }
        for t in targets
    ]
    companion_installations = [
        {
            'destination': str(t),
            'existing': t.exists(),
            **({'linked_to_source': True} if _is_link_to_source(t, source=src) else {}),
            'source': str(src),
        }
        for src, t in companions
    ]
    warnings = [] if (ns.project or ns.destination or ns.runtime_only) else legacy_shadow_warnings(
        Path.home().resolve(), targets, source_print
    )
    runtime_proposal = runtime_plan(ns, targets)
    stale = stale_toolkit_warning(runtime_proposal.get('toolkit_source') or {})
    if stale:
        warnings = [*warnings, stale]
        log(f'Warning: {stale}')
    record = {
        'apply': ns.apply, 'source': str(SOURCE), 'source_fingerprint': source_print,
        'backup_root': str(backups),
        'installations': installations,
        'companion_installations': companion_installations,
        'runtime': runtime_proposal,
        'opsin': opsin_plan(ns),
        'mapping': {'backends': mapping_backends(ns)},
        **({'warnings': warnings} if warnings else {}),
        'status': 'proposal',
    }
    home_dir = Path.home().resolve()
    mcp_python = (
        record['runtime'].get('python')
        if record['runtime'].get('action') in ('create', 'reuse', 'rebuild')
        else str(venv_python(Path(ns.runtime_dir).expanduser().resolve() if ns.runtime_dir else cdx.default_runtime_dir()))
    )
    resolved_agents = [] if (ns.project or ns.destination or ns.runtime_only) else resolve_agents(
        ns.agent, home_dir, 0
    )
    mcp_specs = _mcp_specs(resolved_agents, home_dir, mcp_python) if ns.mcp else []
    if ns.mcp:
        if not mcp_specs:
            reason = ('--mcp registered nothing: it writes user-level agent configuration, so it needs --agent '
                      'without --project, --destination or --runtime-only, and an agent with an MCP '
                      'configuration. See references/agent-integration.md for a manual entry.')
            record.setdefault('warnings', []).append(reason)
            log(f'Warning: {reason}')
        if runtime_proposal['action'] == 'skip' and not has_toolkit(mcp_python):
            mcp_specs = skip_mcp_without_runtime(mcp_specs, mcp_python)
        record['mcp'] = mcp_specs
    if not ns.apply:
        base_root = Path(ns.project).expanduser().resolve() if ns.project else Path.home()
        detected = detect_agents(base_root, 1 if ns.project else 0)
        record['detected_agents'] = detected
        if not ns.runtime_only and not ns.destination and ns.agent == ['claude'] and not ns.runtime:
            hint = ('Dry-run proposal only (nothing written). Add --apply to install, '
                    'or run: python scripts/install.py --agent auto --runtime --apply')
        else:
            hint = 'Dry-run proposal only (nothing written). Re-run with --apply to perform this installation.'
        record['apply_hint'] = hint
        log(hint)
        print(json.dumps(record, indent=2))
        return 0

    # install_one raises unless the swapped-in copy matches, so its print is the source's.
    code, installed = 0, []
    copies = [(item, SOURCE, target) for item, target in zip(record['installations'], targets)]
    copies += [(item, source, target)
               for item, (source, target) in zip(record['companion_installations'], companions)]
    for item, source, target in copies:
        wanted = source_print if source == SOURCE else companion_prints[source]
        try:
            backup = None if _is_link_to_source(target, source=source) else install_one(target, wanted, backups, source)
        except (OSError, RuntimeError) as exc:
            item.update(status='failed', error=str(exc))
            log(f'Not installed: {exc}')
            code = 1
            continue
        item.update(backup=str(backup) if backup else None, installed_fingerprint=wanted)
        if source == SOURCE:
            installed.append(target)
    record['status'] = 'installed' if code == 0 else 'installed_with_failures'

    # A failed runtime install leaves usable Skill copies (docs, diagnostics) and is reported.
    runtime = record['runtime']
    if ns.runtime:
        try:
            install_runtime(runtime, SOURCE)
            runtime['status'] = 'installed'
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            runtime.update(status='failed', error=str(exc))
            record['status'] = 'installed_runtime_failed' if code == 0 else 'installed_with_failures'
            code = 1
    if ns.runtime and runtime.get('status') == 'installed':
        non_linked = [t for t in installed if not _is_link_to_source(t, source_resolved)]
        recorded = record_runtime([*non_linked, SOURCE], runtime['python'])
        runtime['local_config'] = [str(p) for p in recorded['written']]
        runtime['local_config_removed'] = [str(p) for p in recorded['removed']]
        explicit = os.environ.get('CHEMDRAW_MCP_PYTHON')
        if explicit and Path(explicit).resolve() != Path(runtime['python']).resolve():
            runtime['overridden_by'] = f'CHEMDRAW_MCP_PYTHON={explicit} (cdx.py uses it before this runtime)'
    mapping = record['mapping']
    if mapping['backends']:
        if runtime.get('status') == 'installed':
            mapping['status'] = 'installed' if install_mappers(runtime['python'], mapping['backends']) == 0 else 'failed'
        else:
            mapping['status'] = 'skipped: the runtime was not installed'
        if mapping['status'] != 'installed':
            code = 1
    opsin = record['opsin']
    if opsin['action'] == 'download':
        try:
            install_opsin(Path(opsin['path']).parent)
            opsin['status'] = 'installed'
        except OSError as exc:
            opsin.update(status='failed', error=str(exc))
            code = 1
    for target in installed:
        if _is_link_to_source(target, source_resolved):
            continue
        # Record the installed state so check_installation.py / cdx.py doctor detect later drift.
        check_installation.write_manifest(target)
    if ns.mcp and mcp_specs:
        skill_ref = (installed[0] if installed else SOURCE) / 'SKILL.md'
        if runtime.get('status') == 'failed':
            mcp_specs = skip_mcp_without_runtime(mcp_specs, mcp_python)
        record['mcp'] = apply_mcp_configs(mcp_specs, mcp_python, skill_ref, backups=backups)
        if any(item.get('status') in ('failed', 'skipped') for item in record['mcp']):
            code = 1
    print(json.dumps(record, indent=2))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
