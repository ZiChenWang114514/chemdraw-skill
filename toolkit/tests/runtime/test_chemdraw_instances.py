"""Only a ChemDraw process this toolkit provably started is ever quit or closed.

Process lists, windows and COM are stand-ins: nothing here starts or stops ChemDraw.
"""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from cdxml_toolkit.mcp_runtime import mcp_server, process_control
from cdxml_toolkit.runtime_support import chemdraw_instances as instances
from cdxml_toolkit.runtime_support import native_renderer

OLD = instances.Process(74084, "2026-12-22 22:08:14.000000")
NEW = instances.Process(500, "2026-12-24 10:00:00.000000")
OTHER = instances.Process(501, "2026-12-24 10:00:01.000000")
WINDOW = instances.Process(502, "2026-12-24 10:00:01.000000")  # opened by the user
OWNER = instances.Process(900, "2026-12-24 09:59:00.000000")


@pytest.fixture(autouse=True)
def command_lines(monkeypatch):
    monkeypatch.setattr(instances, "started_by_com", lambda process: process.pid != WINDOW.pid)
    monkeypatch.setattr(instances, "_local_time", lambda created: created[:16])


def listing(*processes):
    return {process.pid: process for process in processes}


@pytest.fixture
def windows(monkeypatch, tmp_path):
    """A Windows host with a scripted process list, window state and registry."""
    host = SimpleNamespace(chemdraw=listing(OLD), alive={OWNER.pid: OWNER.created}, visible=set(), closed=[],
                           registry=tmp_path / "launched")
    monkeypatch.setattr(instances, "LAUNCH_REGISTRY", host.registry)
    monkeypatch.setattr(instances, "running", lambda: dict(host.chemdraw))
    monkeypatch.setattr(instances, "_created", lambda pid: host.alive.get(pid))
    monkeypatch.setattr(instances, "has_visible_window", lambda pid: pid in host.visible)
    monkeypatch.setattr(instances, "_terminate", lambda process: host.closed.append(process.pid))
    monkeypatch.setattr(instances.sys, "platform", "win32")
    monkeypatch.setattr(instances.os, "getpid", lambda: OWNER.pid)
    monkeypatch.delenv("CHEMDRAW_EXE", raising=False)
    return host


def application(*, visible=False, documents=0):
    app = MagicMock(Visible=visible)
    app.Documents.Count = documents
    return app


def acquire(host, monkeypatch, app, *started):
    def dispatch():
        host.chemdraw.update(listing(*started))
        return app
    monkeypatch.setattr(native_renderer.progid, "dispatch_ex", dispatch)
    return native_renderer.acquire_application()


def test_a_new_process_beside_an_older_one_is_ours_and_is_recorded(windows, monkeypatch):
    app = application()
    assert acquire(windows, monkeypatch, app, NEW) == (app, True)
    assert instances.launched()[NEW.pid]["owner_pid"] == OWNER.pid


@pytest.mark.parametrize("app, started", [
    (application(), ()),                     # attached to an instance that was already there
    (application(), (NEW, OTHER)),           # two appeared: which one answered is unknown
    (application(), (WINDOW,)),              # opened by the user meanwhile
    (application(visible=True), (NEW,)),
    (application(documents=1), (NEW,)),
])
def test_an_uncertain_instance_is_never_ours(windows, monkeypatch, app, started):
    _, owned = acquire(windows, monkeypatch, app, *started)
    native_renderer.release_application(app, owned)
    assert owned is False and instances.launched() == {}
    app.Quit.assert_not_called()


@pytest.mark.parametrize("server, expected", [
    (NEW.pid, NEW), (OTHER.pid, OTHER), (OLD.pid, None), (WINDOW.pid, None), (0xFFFF, None), (None, None)])
def test_the_process_that_answers_decides_when_several_appear(server, expected):
    after = listing(OLD, NEW, OTHER, WINDOW)
    assert instances.started_between(listing(OLD), after, server) == expected


def test_a_pid_above_16_bits_is_matched_among_the_large_ones():
    large = instances.Process(86280, "2026-12-24 10:00:02.000000")
    assert instances.started_between({}, listing(NEW, large), 0xFFFF) == large


def test_sessions_hold_the_native_lock_until_they_close(windows, monkeypatch):
    events = []

    @contextmanager
    def lock(name, _seconds):
        events.append(name)
        yield
        events.append("released")

    app = application()
    app.Quit.side_effect = lambda: events.append("quit")
    monkeypatch.setattr(native_renderer, "native_resource_lock", lock)
    monkeypatch.setattr(native_renderer, "_com_apartment", nullcontext)
    monkeypatch.setattr(native_renderer.mac_automation, "is_macos", lambda: False)
    monkeypatch.setattr(native_renderer, "_acquire_application", lambda: (app, True))
    session = native_renderer.NativeRenderSession()
    session.com_application()
    session.close()
    session.close()
    assert events == ["chemdraw_com", "quit", "released"]


def test_an_unreadable_process_list_means_not_ours(windows, monkeypatch):
    monkeypatch.setattr(instances, "running", MagicMock(side_effect=OSError("denied")))
    assert acquire(windows, monkeypatch, application(), NEW)[1] is False


def test_an_instance_the_user_opened_a_file_in_stays_open(windows, monkeypatch):
    app = application()
    acquire(windows, monkeypatch, app, NEW)
    app.Documents.Count = 1
    native_renderer.release_application(app, True)
    app.Quit.assert_not_called()
    assert app.Visible is False


def record(host, process=NEW):
    host.chemdraw.update(listing(process))
    instances.register(process)


def test_an_instance_of_a_dead_owner_is_closed_and_unrecorded_ones_stay(windows):
    record(windows)
    assert instances.close_orphans() == [] and windows.closed == []  # the owner still runs
    windows.alive.clear()
    assert instances.close_orphans() == []
    assert windows.closed == [NEW.pid]


def test_a_reused_pid_is_not_mistaken_for_the_recorded_instance(windows):
    record(windows)
    windows.alive.clear()
    windows.chemdraw[NEW.pid] = instances.Process(NEW.pid, "2026-12-24 12:00:00.000000")
    instances.close_orphans()
    assert windows.closed == [] and not list(windows.registry.glob("*.json"))


def test_a_left_behind_instance_with_a_window_is_reported_not_closed(windows):
    record(windows)
    windows.alive.clear()
    windows.visible.add(NEW.pid)
    assert instances.close_orphans() == [
        "ChemDraw with an open window, PID 500, running since 2026-12-24 10:00"]
    assert windows.closed == []


def test_an_unanswered_check_leaves_the_instance_alone(windows, monkeypatch):
    record(windows)
    windows.alive.clear()
    monkeypatch.setattr(instances, "has_visible_window", MagicMock(side_effect=OSError("access denied")))
    assert "PID 500" in instances.close_orphans()[0]
    assert windows.closed == []


def test_a_stage_is_charged_with_the_chemdraw_it_recorded(windows, monkeypatch):
    # COM starts ChemDraw as a child of the system launcher (2152), never of the stage.
    record(windows)
    row = {"pid": NEW.pid, "parent_pid": 2152, "name": "ChemDraw.exe", "thread_count": 9, "virtual_size": 9}
    monkeypatch.setattr(process_control.os, "name", "nt")
    monkeypatch.setattr(process_control, "_system_executable", lambda _name: "powershell.exe")
    monkeypatch.setattr(process_control, "pid_is_running", lambda _pid: True)
    monkeypatch.setattr(process_control.subprocess, "run", lambda *_a, **_k: SimpleNamespace(
        returncode=0, stdout=process_control.json.dumps([row, {**row, "pid": OLD.pid}])))
    snapshot = process_control.snapshot_automation_processes()
    cleanup = process_control.cleanup_automation_processes({}, snapshot, stage_pid=OWNER.pid, terminate=False)
    assert cleanup["lingering_pids"] == [NEW.pid] and cleanup["unknown_pids"] == [OLD.pid]


def test_a_timeout_closes_the_workers_chemdraw_and_names_the_rest(windows):
    record(windows)
    windows.alive.clear()
    outcome = mcp_server._interpret_worker_result(
        "render_to_png", mcp_server._TIMEOUT_RETURN_CODE, b"", b"", timeout=5, duration=5, output_limit=99,
        uses_chemdraw=True)
    assert windows.closed == [NEW.pid]
    assert "PID 74084, running since 2026-12-22 22:08" in outcome["error"]["message"]


def test_no_module_quits_chemdraw_on_its_own():
    package = Path(native_renderer.__file__).parents[1]
    callers = {path.name for path in package.rglob("*.py") if ".Quit" in path.read_text(encoding="utf-8")}
    assert callers == {"native_renderer.py", "office_objects.py"}  # the latter drives Word and PowerPoint
