"""Run only the checks whose inputs changed since they last passed (used by scripts/ci_local.py).

A unit is one test file or one check such as `cdx.py doctor`. Units run with scripts/ci_trace
on PYTHONPATH, so every Python process records the repository code that ran, down to the
function, the files it opened and the folders it listed. When a unit passes, these are
stored with a hash of their content: a file read as data whole, a folder by its names, and a
Python file by part, its code outside function bodies plus each function that ran (see
Hasher.parts). A later run skips the unit while every one of those hashes is unchanged and
the interpreters and their installed packages are the same. So editing a function reruns
only the units whose processes ran it, and an edit to comments or layout reruns none.

Starting a Python process with the toolkit costs seconds, so test files that share a command
run together: the files are split into at most `jobs` pytest processes, balanced by how long
each file took last time, and a file longer than SPLIT seconds runs in parts side by side.
The pytest plugin in scripts/ci_trace gives each file its own trace segment, so each file
still gets its own record. Because a file can use what an earlier file in the same process
computed and kept, such as a cached data table, every file also depends on the data files
read before it and on the functions of the modules it imports that ran before it.

A child Python started without the tracer (for example with a custom environment) is covered
by the static import closure of what it was asked to run. Anything the tracer cannot see,
such as files outside the repository, is the job of the full run: `--all` here, and every
run on GitHub. Standard library only.
"""
from __future__ import annotations

import ast
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import warnings

ROOT = Path(__file__).resolve().parents[1]
TRACER = ROOT / 'scripts' / 'ci_trace'
STATE = ROOT / '.local' / 'ci-cache' / 'state.json'
VERSION = 3
PLUGIN = ['-p', 'ci_trace_pytest']
# Never inputs: caches, build output and this cache itself.
SKIP_PARTS = {'.git', '__pycache__', '.pytest_cache', '.ruff_cache', '.mypy_cache', '.local', 'node_modules',
              'build', 'dist', '.chemdraw'}
# Import roots: a module name resolves to a file under one of these folders.
IMPORT_ROOTS = [ROOT / 'toolkit', ROOT / 'skill' / 'chemdraw' / 'scripts', ROOT / 'scripts', ROOT]
STARTUP = 3.0  # seconds a new pytest process with the toolkit costs before its first test
GUESS = 8.0  # seconds assumed for a unit that has never run
SPLIT = 30.0  # a test file that took longer runs in parts of about this length, one process each


def _norm(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(path))


ROOT_NORM = _norm(ROOT)


def _parse(source: str | bytes) -> ast.Module:
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')  # invalid escapes and the like in the code being read
        return ast.parse(source)


def repo_relative(path: str) -> str | None:
    """`path` relative to the repository with forward slashes, or None when it is not an input."""
    full = _norm(path)
    if not full.startswith(ROOT_NORM + os.sep):
        return None
    rel = Path(os.path.relpath(full, ROOT_NORM))
    if any(part in SKIP_PARTS for part in rel.parts) or rel.suffix in ('.pyc', '.pyo'):
        return None
    return rel.as_posix()


@dataclass
class Unit:
    """One check. `command` is how it runs alone and is its cache key. A test file that can
    share a pytest process with others also gives that command without the file (`batch`)
    and the file (`target`, relative to `cwd`)."""
    name: str
    command: list[str]
    cwd: str = '.'
    timeout: float = 1800.0
    batch: list[str] | None = None
    target: str | None = None
    chunk: tuple[int, int] | None = None  # (k, n): the k-th of every n tests of `target`

    def label(self) -> str:
        """The repository path of the test file, with the part it runs."""
        rel = repo_relative(os.path.join(ROOT / self.cwd, self.target or ''))
        return f'{rel}#{self.chunk[0]}/{self.chunk[1]}' if self.chunk else rel


def split(unit: Unit, seconds: float, jobs: int, before: int = 0) -> list[Unit]:
    """A long test file as parts that run side by side; see scripts/ci_trace/ci_trace_pytest.py.

    A file that ran in `before` parts keeps them while its length stays near: new parts are
    new units, which would all run again."""
    n = math.ceil(seconds / SPLIT)
    if before > 1 and seconds >= SPLIT / 2 and abs(n - before) <= 1:
        n = before
    n = min(max(1, jobs), n)
    if not unit.batch or n < 2:
        return [unit]
    return [Unit(f'{unit.name} [{k + 1}/{n}]', [*unit.command, f'#part {k}/{n}'], unit.cwd, unit.timeout,
                 unit.batch, unit.target, (k, n)) for k in range(n)]


@dataclass
class Outcome:
    unit: Unit
    ok: bool
    seconds: float
    output: str = ''
    skipped: bool = False


@dataclass
class Hasher:
    """Content hashes with a stat cache, so unchanged files are not read again."""
    stats: dict = field(default_factory=dict)

    def file(self, rel: str) -> str | None:
        path = ROOT / rel
        try:
            st = path.stat()
        except OSError:
            return None  # an absent file is an input too: creating it reruns the unit
        if path.is_dir():
            return self.folder(rel)
        key = [st.st_mtime_ns, st.st_size]
        cached = self.stats.get(rel)
        if cached and cached[:2] == key:
            return cached[2]
        digest = hashlib.sha1(path.read_bytes()).hexdigest()
        self.stats[rel] = [*key, digest]
        return digest

    def parts(self, rel: str) -> dict[str, str]:
        """Hashes of a Python file by part: '' for everything but the bodies of its top-level
        functions and methods (imports, constants, classes, signatures, defaults, decorators and
        docstrings), and one per function or method, named as its code reports it ('C.m').
        Comments and layout do not count. A file that does not parse is one part, ''."""
        path = ROOT / rel
        try:
            st = path.stat()
        except OSError:
            return {}
        key = [st.st_mtime_ns, st.st_size]
        cached = self.stats.get(rel + '#py')
        if cached and cached[:2] == key:
            return cached[2]
        source = path.read_bytes()
        try:
            tree = _parse(source)
        except (SyntaxError, ValueError):
            found = {'': hashlib.sha1(source).hexdigest()}
        else:
            bodies: dict[str, list[str]] = {}

            def strip(node: ast.AST, prefix: str) -> None:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        bodies.setdefault(prefix + child.name, []).append(ast.unparse(child))
                        first = child.body[0] if child.body else None
                        doc = (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                               and isinstance(first.value.value, str))
                        child.body = [first] if doc else [ast.Pass()]
                    elif isinstance(child, ast.ClassDef):
                        strip(child, f'{prefix}{child.name}.')
                    else:
                        strip(child, prefix)  # functions under `if` and `try` blocks

            strip(tree, '')
            found = {'': hashlib.sha1(ast.unparse(tree).encode()).hexdigest()}
            found.update({name: hashlib.sha1('\n'.join(texts).encode()).hexdigest()
                          for name, texts in bodies.items()})
        self.stats[rel + '#py'] = [*key, found]
        return found

    def folder(self, rel: str) -> str | None:
        try:
            names = sorted(n for n in os.listdir(ROOT / rel)
                           if n not in SKIP_PARTS and not n.endswith(('.pyc', '.pyo')))
        except OSError:
            return None
        return 'dir:' + hashlib.sha1('\n'.join(names).encode()).hexdigest()


class ImportGraph:
    """Static imports between repository modules, for children the tracer did not see."""

    def __init__(self) -> None:
        self.edges: dict[str, set[str]] = {}

    @staticmethod
    def module_file(name: str) -> str | None:
        for base in IMPORT_ROOTS:
            stem = base.joinpath(*name.split('.'))
            for candidate in (stem.with_suffix('.py'), stem / '__init__.py'):
                if candidate.is_file():
                    return repo_relative(str(candidate))
        return None

    def imports(self, rel: str) -> set[str]:
        if rel in self.edges:
            return self.edges[rel]
        self.edges[rel] = found = set()
        path = ROOT / rel
        try:
            tree = _parse(path.read_text(encoding='utf-8-sig'))
        except (OSError, SyntaxError, ValueError):
            return found
        package: list[str] = []
        for root in IMPORT_ROOTS:
            if _norm(path).startswith(_norm(root) + os.sep):
                package = list(Path(os.path.relpath(path.with_suffix(''), root)).parts[:-1])
                break
        names: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names += [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = package[:len(package) - node.level + 1] if node.level else []
                head = '.'.join(prefix + ([node.module] if node.module else []))
                names += [f'{head}.{a.name}' if head else a.name for a in node.names] + ([head] if head else [])
            elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
                  and node.value.startswith('cdxml_toolkit.')):
                names.append(node.value)  # importlib.import_module('cdxml_toolkit...') and `python -m` strings
        for name in names:
            parts = name.split('.')
            for i in range(1, len(parts) + 1):  # importing a.b.c runs a and a.b too
                target = self.module_file('.'.join(parts[:i]))
                if target:
                    found.add(target)
        return found

    def closure(self, start: set[str]) -> set[str]:
        seen: set[str] = set()
        todo = list(start)
        while todo:
            rel = todo.pop()
            if rel in seen:
                continue
            seen.add(rel)
            todo += self.imports(rel)
        return seen


@dataclass
class Inputs:
    """What one unit depended on and what it wrote, as repository paths: whole files, folders,
    and Python files by part (see Hasher.parts): for each, the parts whose code it ran."""
    files: set[str] = field(default_factory=set)
    folders: set[str] = field(default_factory=set)
    written: set[str] = field(default_factory=set)
    code: dict[str, set[str]] = field(default_factory=dict)

    def add(self, segment: dict, cwd: Path, code: bool = True) -> None:
        """Add a segment. With `code` the source files that ran count, with the functions that
        ran in them; without it only the functions that ran in files already counted, since
        what ran before may have left results behind (a cache) for what runs now."""
        ran: dict[str, set[str]] = {}
        for entry in segment.get('funcs', []):
            path, _, name = entry.partition('\0')
            rel = repo_relative(path)
            if rel:
                ran.setdefault(rel, set()).add('' if name == '<module>' else name)
        if code:
            for path in segment['ran']:
                rel = repo_relative(path)
                if rel and rel.endswith('.py'):
                    self.code.setdefault(rel, {''}).update(ran.get(rel, ()))
                elif rel:
                    self.files.add(rel)
            for command in segment['started']:  # scripts handed to other programs, such as pwsh -File x.ps1
                for part in command:
                    rel = repo_relative(os.path.join(cwd, part)) if part and not part.startswith('-') else None
                    if rel and (ROOT / rel).is_file():
                        self.files.add(rel)
        else:
            for rel, names in ran.items():
                if rel in self.code:
                    self.code[rel] |= names
        # Reads of source files by imports are not recorded, but pytest reads test files itself
        # while it collects them all, so an earlier segment's source reads are not data reads.
        self.files |= {rel for path in segment['opened'] for rel in [repo_relative(path)]
                       if rel and (code or not rel.endswith('.py'))}
        self.folders |= {rel for path in segment['listed'] for rel in [repo_relative(path)] if rel}
        self.written |= {rel for path in segment['written'] for rel in [repo_relative(path)] if rel}

    def result(self) -> tuple[set[str], set[str], dict[str, set[str]]]:
        files = self.files - self.written  # what the unit wrote is its output, not an input
        return files, self.folders, {rel: names for rel, names in self.code.items()
                                     if rel not in files and rel not in self.written}


def _untraced_children(records: list[dict]) -> list[tuple[str, list[str]]]:
    """(label, command) for each Python command a traced process started that left no record."""
    traced = {tuple(r['argv'][1:]) for r in records}
    missing = []
    for record in records:
        for label, segment in record['segments'].items():
            for command in segment['started']:
                exe = Path(command[0]).name.lower() if command else ''
                if exe.startswith(('python', 'py.exe', 'pythonw')) and tuple(command[1:]) not in traced:
                    missing.append((label, command))
    return missing


def _static_inputs(command: list[str], cwd: Path, graph: ImportGraph) -> set[str]:
    start = set()
    if '-m' in command[1:-1]:
        target = graph.module_file(command[command.index('-m', 1) + 1])
        if target:
            start.add(target)
    start |= {rel for part in command[1:] if part.endswith('.py') for rel in [repo_relative(os.path.join(cwd, part))]
              if rel}
    return graph.closure(start)


def inputs_of(records: list[dict], cwd: Path, graph: ImportGraph) -> tuple:
    """What a unit that ran alone depended on, from the trace records of its processes."""
    found = Inputs()
    for record in records:
        for segment in record['segments'].values():
            found.add(segment, cwd)
    for _, command in _untraced_children(records):
        found.files |= _static_inputs(command, cwd, graph)
    return found.result()


def batch_inputs(records: list[dict], cwd: Path, graph: ImportGraph, labels: list[str]) -> dict[str, tuple]:
    """Inputs of each test file that shared one pytest process.

    A file depends on itself and the conftest files, on what its own segment (and the
    children it started) ran and read, and on the modules it imports: their code outside
    function bodies ran when they were imported, maybe for an earlier file. Something it uses
    may also have been computed and kept by then, so it depends too on the functions of
    those modules that ran in the process before it, and on the data files and folders read
    before it."""
    worker = next((r for r in records if PLUGIN[1] in r['argv']), None)
    if worker is None:
        return {}
    order = list(worker['segments'])
    untraced = _untraced_children(records)
    whole = {rel for seg in worker['segments'].values() for path in seg['ran']
             for rel in [repo_relative(path)] if rel and (rel.endswith('conftest.py') or rel.startswith('scripts/ci_trace/'))}
    out = {}
    for label in labels:
        file = label.split('#', 1)[0]
        found = Inputs(files=whole | {file})
        for rel in graph.closure({file}):
            found.code.setdefault(rel, {''})
        if label in worker['segments']:
            found.add(worker['segments'][label], cwd)
        for record in records:
            if record is not worker and label in record['segments']:
                found.add(record['segments'][label], cwd)
        for owner, command in untraced:
            if owner == label:
                found.files |= _static_inputs(command, cwd, graph)
        position = order.index(label) if label in order else len(order)
        for earlier in order[:position] + ['']:
            if earlier in worker['segments'] and earlier != label:
                found.add(worker['segments'][earlier], cwd, code=False)
        out[label] = found.result()
    return out


def changed_during(files: set[str], started_at: float, before: dict[str, str] | None = None) -> list[str]:
    """Inputs edited while the unit ran: its result may not describe their current content.

    `before` holds content hashes from before the run; a file rewritten with the same content
    (some checks regenerate files) is not a change."""
    late = []
    for rel in files:
        path = ROOT / rel
        try:
            if path.stat().st_mtime <= started_at:
                continue
            if before and rel in before and path.is_file() and hashlib.sha1(path.read_bytes()).hexdigest() == before[rel]:
                continue
        except OSError:
            continue
        late.append(rel)
    return late


def fingerprint(interpreters: list[str], env: dict[str, str]) -> str:
    """Interpreter versions, their installed distributions and the toolkit settings in the environment.

    A distribution counts with the time and size of its RECORD, which every install rewrites:
    the toolkit runtime is a copy, so reinstalling the same version from changed code must count."""
    probe = ('import sys, os, site, hashlib; h = hashlib.sha1()\n'
             'for p in site.getsitepackages() + [site.getusersitepackages()]:\n'
             '    try: names = sorted(os.listdir(p))\n'
             '    except OSError: continue\n'
             '    for n in names:\n'
             '        if n.endswith((".dist-info", ".egg-link", ".pth")):\n'
             '            try: st = os.stat(os.path.join(p, n, "RECORD")); h.update(f"{n}:{st.st_mtime_ns}:{st.st_size}".encode())\n'
             '            except OSError: h.update(n.encode())\n'
             'print(sys.version, h.hexdigest())')
    parts = []
    for exe in sorted(set(interpreters)):
        done = subprocess.run([exe, '-I', '-X', 'utf8', '-c', probe], capture_output=True, encoding='utf-8')
        parts.append(f'{exe}={done.stdout.strip()}')
    parts += sorted(f'{k}={v}' for k, v in env.items() if k.startswith(('CHEM', 'CDX', 'CDXML')))
    return hashlib.sha1('\n'.join(parts).encode()).hexdigest()


def load_state() -> dict:
    try:
        state = json.loads(STATE.read_text(encoding='utf-8'))
        if state.get('version') == VERSION:
            return state
    except (OSError, ValueError):
        pass
    return {'version': VERSION, 'fingerprint': '', 'units': {}, 'stats': {}}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, separators=(',', ':')), encoding='utf-8')
    os.replace(tmp, STATE)


def unchanged(entry: dict | None, hasher: Hasher) -> bool:
    if not entry:
        return False
    return (all(hasher.file(rel) == digest for rel, digest in entry['files'].items())
            and all(hasher.folder(rel) == digest for rel, digest in entry['folders'].items())
            and all(hasher.parts(rel).get(name) == digest
                    for rel, names in entry['code'].items() for name, digest in names.items()))


Result = tuple[Outcome, 'tuple[set[str], set[str]] | None']


def _execute(command: list[str], cwd: str, env: dict[str, str], timeout: float) -> tuple[bool, str, list, dict, float]:
    """Run one traced command; returns (exit ok, output, trace records, pytest results, start time)."""
    trace = tempfile.mkdtemp(prefix='ci-trace-')
    run_env = dict(env, CI_TRACE_DIR=trace, CI_TRACE_ROOT=str(ROOT), CI_TRACE_LABEL='',
                   PYTHONPATH=os.pathsep.join(filter(None, [str(TRACER), env.get('PYTHONPATH', '')])))
    started_at = time.time()
    try:
        done = subprocess.run(command, cwd=ROOT / cwd, env=run_env, capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=timeout)
        code, output = done.returncode, done.stdout + done.stderr
    except subprocess.TimeoutExpired as exc:
        code, output = -1, f'timed out after {timeout:.0f} s\n{exc.stdout or ""}{exc.stderr or ""}'
    records, results = [], {}
    for name in os.listdir(trace):
        try:
            data = json.loads(Path(trace, name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue  # a process killed before it wrote its record counts as untraced (_untraced_children)
        if name.startswith('results-'):
            results = data
        else:
            records.append(data)
    shutil.rmtree(trace, ignore_errors=True)
    return code, output, records, results, started_at


def run_alone(unit: Unit, env: dict[str, str], graph: ImportGraph, before: dict[str, str]) -> list[Result]:
    code, output, records, _, started_at = _execute(unit.command, unit.cwd, env, unit.timeout)
    outcome = Outcome(unit, code == 0, time.time() - started_at, output)
    inputs = None
    if outcome.ok and records:
        inputs = inputs_of(records, ROOT / unit.cwd, graph)
        if changed_during(inputs[0] | set(inputs[2]), started_at, before):
            inputs = None  # passed, but against files that have changed since: do not remember it
    return [(outcome, inputs)]


def run_batch(units: list[Unit], env: dict[str, str], graph: ImportGraph, before: dict[str, str]) -> list[Result]:
    """Run test files that share a command in one pytest process; each gets its own outcome."""
    first = units[0]
    command = [*first.batch, *PLUGIN, *[u.target for u in units]]
    chunks = {u.label().split('#')[0]: list(u.chunk) for u in units if u.chunk}
    env = dict(env, CI_TRACE_CHUNKS=json.dumps(chunks))  # never the parts of an enclosing run
    code, output, records, results, started_at = _execute(command, first.cwd, env, sum(u.timeout for u in units))
    files = results.get('files', {})
    label = {u.name: u.label() for u in units}
    # Exit 0 is a pass and 1 is failed tests, 5 means nothing was collected; anything else
    # (an interrupted or broken session) fails every file, as does 1 when no file failed.
    sound = code in (0, 5) or (code == 1 and any(not f['ok'] for f in files.values()))
    deps = batch_inputs(records, ROOT / first.cwd, graph, [label[u.name] for u in units]) if sound else {}
    out = []
    for unit in units:
        result = files.get(label[unit.name])
        ok = sound and result is not None and result['ok']
        seconds = result['seconds'] if result else 0.0
        inputs = deps.get(label[unit.name]) if ok else None
        if inputs and changed_during(inputs[0] | set(inputs[2]), started_at, before):
            inputs = None
        out.append((Outcome(unit, ok, seconds, output), inputs))
    return out


def plan(todo: list[Unit], seconds: dict[str, float], jobs: int) -> list[list[Unit]]:
    """Tasks for the pool, longest first: lone units, and test files that share a command
    split into pytest processes of about equal length."""
    def cost(unit: Unit) -> float:
        return seconds.get(unit.name, GUESS)

    groups: dict[tuple, list[Unit]] = {}
    tasks: list[list[Unit]] = []
    for unit in todo:
        if unit.batch and not unit.chunk:  # the parts of a file each get a process of their own
            groups.setdefault((unit.name.split(': ', 1)[0], unit.cwd, *unit.batch), []).append(unit)  # per stage
        else:
            tasks.append([unit])
    total = sum(cost(u) for u in todo) + STARTUP * len(groups)
    share = max(total / max(1, jobs), max((cost(u) for u in todo), default=0.0))
    for members in groups.values():
        length = sum(cost(u) for u in members)
        count = min(len(members), max(1, math.ceil(length / share)), max(1, jobs))
        buckets: list[list[Unit]] = [[] for _ in range(count)]
        loads = [0.0] * count
        for unit in sorted(members, key=cost, reverse=True):  # longest file to the least loaded process
            i = loads.index(min(loads))
            buckets[i].append(unit)
            loads[i] += cost(unit)
        tasks += buckets
    return sorted(tasks, key=lambda task: -sum(cost(u) for u in task))


def run(units: list[Unit], env: dict[str, str], interpreters: list[str], *, everything: bool = False,
        jobs: int = 4, report=print) -> list[Outcome]:
    """Run the units whose inputs changed (all of them with `everything`), at most `jobs` processes at a time."""
    state = load_state()
    current = fingerprint(interpreters, env)
    if state['fingerprint'] != current:
        state = {'version': VERSION, 'fingerprint': current, 'units': {}, 'stats': state.get('stats', {}),
                 'seconds': state.get('seconds', {})}
    hasher = Hasher(state['stats'])
    known = state['units']
    seconds: dict[str, float] = state.setdefault('seconds', {})  # how long each unit took last time it ran
    parts_of = {unit.name: split(unit, seconds.get(unit.name, 0.0), jobs,
                                 sum(name.startswith(unit.name + ' [') for name in seconds)) for unit in units}
    units = [part for parts in parts_of.values() for part in parts]
    todo, outcomes = [], []
    for unit in units:
        entry = known.get(unit.name)
        if not everything and entry and entry.get('command') == unit.command and unchanged(entry, hasher):
            outcomes.append(Outcome(unit, True, 0.0, skipped=True))
        else:
            todo.append(unit)
    # Content at the start of every file hashed before (mostly a stat each): a file that a
    # check regenerates with the same content has not changed.
    before = {rel: digest for rel in list(hasher.stats) if not rel.endswith('#py')
              for digest in [hasher.file(rel)] if digest}
    tasks = plan(todo, seconds, jobs)
    report(f'ci_local: {len(todo)} of {len(units)} checks to run in {len(tasks)} processes; '
           f'{len(units) - len(todo)} have not changed since they passed')
    graph = ImportGraph()

    def execute(task: list[Unit]) -> list[Result]:
        return (run_batch(task, env, graph, before) if task[0].batch
                else run_alone(task[0], env, graph, before))

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for results in pool.map(execute, tasks):
            shown = False
            for outcome, inputs in results:
                outcomes.append(outcome)
                report(f'  {"ok  " if outcome.ok else "FAIL"} {outcome.seconds:6.1f}s  {outcome.unit.name}')
                seconds[outcome.unit.name] = round(outcome.seconds, 2)
                if outcome.ok and inputs is not None:
                    files, folders, code = inputs
                    known[outcome.unit.name] = {
                        'command': outcome.unit.command, 'seconds': round(outcome.seconds, 2),
                        'files': {rel: hasher.file(rel) for rel in sorted(files)},
                        'folders': {rel: hasher.folder(rel) for rel in sorted(folders)},
                        # A name that is no function of the file (a class body, a lambda at
                        # the top) is in its '' part, which always counts.
                        'code': {rel: {name: parts[name] for name in sorted(code[rel]) if name in parts}
                                 for rel in sorted(code) for parts in [hasher.parts(rel)]}}
                else:
                    known.pop(outcome.unit.name, None)
                if not outcome.ok and not shown:
                    report(outcome.output.rstrip()[-6000:])
                    shown = True  # the files of one process share its output
            save_state(state)  # keep what passed even if the run is interrupted
    for name, parts in parts_of.items():  # a file in parts took as long as its parts together
        if len(parts) > 1 and all(part.name in seconds for part in parts):
            seconds[name] = round(sum(seconds[part.name] for part in parts), 2)
    # Forget units that no longer exist (a deleted test file), but only in the stages that ran.
    names = {u.name for u in units} | set(parts_of)
    stages = {u.name.split(': ', 1)[0] for u in units}
    for table in (known, seconds):
        for name in [n for n in table if n not in names and n.split(': ', 1)[0] in stages]:
            del table[name]
    save_state(state)
    return outcomes


if __name__ == '__main__':  # pragma: no cover
    sys.exit('use scripts/ci_local.py')
