"""pytest plugin for scripts/ci_local.py: one pytest process, a separate record per test file.

Loaded with `-p ci_trace_pytest` while scripts/ci_trace is on PYTHONPATH. Before the first
test of each file it starts a new trace segment named after the file (see sitecustomize.py),
and at the end it writes results-<pid>.json into CI_TRACE_DIR: for each collected test file,
whether all of it passed and how long its tests took.

A long test file can run in parts, each in its own process: CI_TRACE_CHUNKS maps the file
(relative to CI_TRACE_ROOT) to [k, n], and this process then keeps the k-th of every n of
the file's collected tests and records them as `file#k/n`. The parts are taken from what is
collected, so together they always hold every test of the file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

import pytest

try:
    import sitecustomize as _trace
except ImportError:  # pragma: no cover - the tracer is beside this file
    _trace = None

_root = Path(os.environ.get('CI_TRACE_ROOT') or os.getcwd()).resolve()
_chunks: dict[str, list[int]] = json.loads(os.environ.get('CI_TRACE_CHUNKS') or '{}')
_results: dict[str, dict] = {}
_current: str | None = None
_started = 0.0


def _label(config, nodeid: str) -> str:
    path = (Path(config.rootpath) / nodeid.split('::', 1)[0]).resolve()
    try:
        label = path.relative_to(_root).as_posix()
    except ValueError:
        label = path.as_posix()
    part = _chunks.get(label)
    return f'{label}#{part[0]}/{part[1]}' if part else label


def pytest_collection_modifyitems(session, config, items):
    if not _chunks:
        return
    seen: dict[str, int] = {}
    keep, drop = [], []
    for item in items:
        label = _label(config, item.nodeid)
        file, _, part = label.partition('#')
        index = seen[file] = seen.get(file, -1) + 1
        if part and index % _chunks[file][1] != _chunks[file][0]:
            drop.append(item)
        else:
            keep.append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep


def pytest_collectreport(report):
    if report.nodeid.endswith('.py'):
        entry = _results.setdefault(_label(_config, report.nodeid), {'ok': True, 'seconds': 0.0})
        entry['ok'] = entry['ok'] and not report.failed


def pytest_configure(config):
    global _config
    _config = config


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    global _current, _started
    label = _label(item.config, item.nodeid)
    if label != _current:
        _current, _started = label, time.perf_counter()
        if _trace is not None:
            _trace.switch(label)
    yield
    if nextitem is None or _label(item.config, nextitem.nodeid) != label:
        _results.setdefault(label, {'ok': True, 'seconds': 0.0})['seconds'] += time.perf_counter() - _started
        _current = None
        if _trace is not None:
            _trace.switch('')  # what runs between files belongs to no file


def pytest_runtest_logreport(report):
    if report.failed:
        _results.setdefault(_label(_config, report.nodeid), {'ok': True, 'seconds': 0.0})['ok'] = False


def pytest_sessionfinish(session, exitstatus):
    out = os.environ.get('CI_TRACE_DIR')
    if out:
        Path(out, f'results-{os.getpid()}.json').write_text(
            json.dumps({'exitstatus': int(exitstatus), 'files': _results}), encoding='utf-8')


_config = None
