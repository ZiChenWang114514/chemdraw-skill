"""An existing Windows ChemDraw must never receive the default application-wide menu command."""
from contextlib import nullcontext
import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from cdxml_toolkit.runtime_support import chemdraw_instances as instances
from cdxml_toolkit.runtime_support import native_reaction_cleanup as native


@pytest.fixture
def windows(tmp_path, monkeypatch):
    src, dst = tmp_path / 'source.cdxml', tmp_path / 'output.cdxml'
    src.write_text('<CDXML/>', encoding='utf-8')
    app = MagicMock(Visible=False)
    app.Documents.Count = 0
    acquire = MagicMock(return_value=(app, True))
    older = instances.Process(301, '2026-12-22 22:08:14.000000')
    monkeypatch.setattr(instances, 'running', lambda: {301: older})
    monkeypatch.setattr(instances, '_local_time', lambda created: created[:16])
    monkeypatch.setattr(instances, 'has_visible_window', lambda pid: True)
    monkeypatch.setattr(native.mac_automation, 'is_macos', lambda: False)
    monkeypatch.setattr(native.sys, 'platform', 'win32')
    monkeypatch.setattr(native.progid, 'registered_progids', lambda: ['ChemDraw_x64.Application'])
    monkeypatch.setattr(native.native_renderer, '_com_apartment', nullcontext)
    monkeypatch.setattr(native.native_renderer, 'acquire_application', acquire)
    monkeypatch.setattr(native, 'native_resource_lock', lambda *args: nullcontext())
    monkeypatch.setattr(native.native_renderer, 'NativeRenderSession', lambda: pytest.fail('used shared renderer session'))
    def bridge(source, dest, callback, **kwargs):
        staged = tmp_path / 'staged.cdxml'
        staged.write_bytes(source.read_bytes())
        callback(staged, dest)
    monkeypatch.setattr(native.native_io, 'bridge_file', bridge)
    cleanup = MagicMock(side_effect=lambda app, staged, out: out.write_bytes(staged.read_bytes()))
    monkeypatch.setattr(native, '_windows_command', cleanup)
    return src, dst, acquire, app, cleanup


def test_an_instance_that_may_be_the_users_is_left_untouched_and_named(windows):
    src, dst, acquire, app, command = windows
    acquire.return_value = app, False
    with pytest.raises(native.NativeCleanupError) as info:
        native.clean_reaction_native(src, dst)
    assert info.value.error_code == 'chemdraw_in_use'
    assert 'PID 301, running since 2026-12-22 22:08' in str(info.value)
    assert 'Task Manager' in str(info.value) and 'cleanup_reaction' in str(info.value)
    command.assert_not_called()
    app.Documents.Open.assert_not_called()
    app.Quit.assert_not_called()
    assert not dst.exists()


def test_hidden_automation_session_cleans_once_without_application_quit(windows):
    src, dst, _, app, command = windows
    assert native.clean_reaction_native(src, dst)['native_command_executed']
    command.assert_called_once()
    assert app.Visible is False and dst.read_bytes() == src.read_bytes()
    app.Quit.assert_not_called()


def test_active_stage_is_not_enough_if_a_second_document_was_opened(tmp_path):
    stage = (tmp_path / 'staged.cdxml').resolve()
    doc = MagicMock(FullName=str(stage))
    app = MagicMock(ActiveDocument=doc)
    app.Documents.Open.return_value = doc
    app.Documents.Count = 2
    with pytest.raises(native.NativeCleanupError, match='Another document') as error:
        native._windows_command(app, stage, tmp_path / 'out.cdxml')
    assert error.value.error_code == 'native_cleanup_unavailable'
    doc.Objects.Select.assert_not_called()
    app.MenuBars.Item.assert_not_called()
    doc.SaveAs.assert_not_called()
    doc.Close.assert_called_once_with(False)


def test_the_process_scan_includes_the_registered_server_and_processes_of_other_users(monkeypatch):
    sessions = ModuleType('win32ts')
    sessions.WTS_CURRENT_SERVER_HANDLE = 0
    names = {1: 'DrawingServer.exe', 2: 'ChemDraw.exe', 3: 'ChemDrawNotes.txt', 4: 'python.exe', 5: 'ChemDraw.exe'}
    sessions.WTSEnumerateProcesses = lambda _server: [(1, pid, name, None) for pid, name in names.items()]
    monkeypatch.setitem(sys.modules, 'win32ts', sessions)
    server = '"C:\\Program Files\\ChemDraw\\DrawingServer.exe" /Automation'
    monkeypatch.setattr(instances.progid, 'local_server_command', lambda: server)

    def created(pid):
        if pid == 2:
            raise OSError('Access denied')
        return None if pid == 5 else 'started'

    monkeypatch.setattr(instances, '_created', created)
    assert instances.running() == {1: instances.Process(1, 'started'), 2: instances.Process(2, '')}
    assert instances.started_between({}, {2: instances.Process(2, '')}, 2) is None
