"""Record which repository files this Python process runs, reads and lists (for scripts/ci_local.py).

Python imports this module at startup when its folder is on PYTHONPATH. It does nothing
unless CI_TRACE_DIR is set; then, at exit, it writes one JSON record into that folder:
the source files whose code ran and, for each, which of its top-level functions and methods
ran ('funcs', as `file<NUL>name`), the files opened for reading and for writing (not the
source reads of imports: the code that ran says more), the folders listed and the commands
started. Child processes inherit the variables, so a
test's subprocesses are traced too.

The record is split into segments. A process starts in the segment named by CI_TRACE_LABEL
(empty for a top-level command); `switch(label)` starts a new one, which the pytest plugin
next to this file does for each test file, so one pytest process can run many test files
and each still gets its own record. A child inherits the label of the segment that started it.
Standard library only; needs Python 3.12 (sys.monitoring).
"""
from __future__ import annotations

import os
import sys

_segments: dict[str, dict] = {}
_current: dict | None = None
_tool: int | None = None


def _segment(label: str) -> dict:
    return _segments.setdefault(label, {'ran': set(), 'funcs': set(), 'opened': set(), 'written': set(),
                                        'listed': set(), 'started': []})


def switch(label: str) -> None:
    """Record what follows under `label`; children started from now on inherit it."""
    global _current
    if _current is None:
        return
    _current = _segment(label)
    os.environ['CI_TRACE_LABEL'] = label
    if _tool is not None:
        sys.monitoring.restart_events()  # code that already ran once is reported again for this segment


def _start(out: str) -> None:
    import atexit
    import json

    global _current, _tool
    _current = _segment(os.environ.get('CI_TRACE_LABEL', ''))
    _tool = next((t for t in (4, 3) if sys.monitoring.get_tool(t) is None), None)
    # Only paths under CI_TRACE_ROOT (the repository) are inputs; the rest is left out.
    root = os.path.normcase(os.path.abspath(os.environ.get('CI_TRACE_ROOT') or os.sep)).rstrip(os.sep) + os.sep

    def inside(path: str) -> bool:
        return os.path.normcase(path).startswith(root)

    if _tool is not None:
        def on_start(code, _offset):
            if not inside(os.path.abspath(code.co_filename)):
                return sys.monitoring.DISABLE
            _current['ran'].add(code.co_filename)
            # A nested function, lambda or class belongs to the function it is written in.
            _current['funcs'].add(f"{code.co_filename}\0{code.co_qualname.split('.<locals>.', 1)[0]}")
            return sys.monitoring.DISABLE  # once per code object and segment is enough

        sys.monitoring.use_tool_id(_tool, 'ci_trace')
        sys.monitoring.register_callback(_tool, sys.monitoring.events.PY_START, on_start)
        sys.monitoring.set_events(_tool, sys.monitoring.events.PY_START)

    def text(path) -> str | None:
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        elif hasattr(path, '__fspath__'):
            path = os.fspath(path)
        return path if isinstance(path, str) else None

    def _importing() -> bool:
        try:  # the caller of open(): importlib reading a module's source
            return sys._getframe(2).f_code.co_filename.startswith('<frozen importlib')
        except ValueError:  # no Python caller
            return False

    def on_event(event: str, args) -> None:
        if event == 'open':
            path = text(args[0])
            if path and not _importing():
                mode, flags = args[1], args[2] or 0
                writes = (any(c in mode for c in 'wax+') if isinstance(mode, str)
                          else bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT)))
                path = os.path.abspath(path)
                if inside(path):
                    _current['written' if writes else 'opened'].add(path)
        elif event in ('os.listdir', 'os.scandir'):
            path = text(args[0]) if args and args[0] is not None else '.'
            if path and inside(os.path.abspath(path)):
                _current['listed'].add(os.path.abspath(path))
        elif event == 'subprocess.Popen':
            command = args[1]
            command = [command] if isinstance(command, (str, bytes)) else list(command or [])
            _current['started'].append([text(part) or '' for part in command])

    sys.addaudithook(on_event)

    def write() -> None:
        record = {'argv': list(sys.orig_argv), 'segments': {
            label: {key: value if key == 'started' else sorted(value) for key, value in seg.items()}
            for label, seg in _segments.items()}}
        path = os.path.join(out, f'{os.getpid()}-{id(record):x}.json')
        try:  # under another name first: a process killed while writing leaves no half record
            with open(path + '.part', 'w', encoding='utf-8') as handle:
                json.dump(record, handle)
            os.replace(path + '.part', path)
        except OSError:
            pass

    atexit.register(write)


if os.environ.get('CI_TRACE_DIR') and sys.version_info >= (3, 12):
    _start(os.environ['CI_TRACE_DIR'])
