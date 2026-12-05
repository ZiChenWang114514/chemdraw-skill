"""An existing Windows ChemDraw must never receive the default application-wide menu command."""
from contextlib import nullcontext
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from cdxml_toolkit.runtime_support import native_reaction_cleanup as native


@pytest.fixture
def windows(tmp_path, monkeypatch):
    src, dst = tmp_path / 'source.cdxml', tmp_path / 'output.cdxml'
    src.write_text('<CDXML/>', encoding='utf-8')
    app = MagicMock(Visible=False)
    app.Documents.Count = 0
    acquire = MagicMock(return_value=(app, True))
    process_list = MagicMock(side_effect=[{}, {104: '"C:\\ChemDraw.exe" -Embedding'}])
    monkeypatch.setattr(native, '_windows_processes', process_list, raising=False)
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
    return src, dst, process_list, acquire, app, cleanup


@pytest.mark.parametrize('preexisting', [{301: None}, {301: 'ChemDraw.exe sample.cdxml'}, OSError('process query failed')])
def test_existing_or_unknown_process_state_skips_before_com_dispatch(windows, preexisting):
    src, dst, processes, acquire, app, command = windows
    processes.side_effect = [preexisting]
    with pytest.raises(native.NativeCleanupError) as info:
        native.clean_reaction_native(src, dst)
    assert info.value.error_code == 'native_cleanup_unavailable'
    acquire.assert_not_called()
    command.assert_not_called()
    app.Documents.Open.assert_not_called()
    app.Quit.assert_not_called()
    assert not dst.exists()


@pytest.mark.parametrize('owned, visible, docs, after', [
    (False, False, 0, {401: 'ChemDraw.exe -Embedding'}),
    (True, True, 0, {401: 'ChemDraw.exe -Embedding'}),
    (True, False, 0, {401: 'ChemDraw.exe'}),
    (True, False, 0, {401: None}),
    (True, False, 1, {401: 'ChemDraw.exe -Embedding'}),
    (True, False, 0, {401: 'ChemDraw.exe -Embedding', 402: 'ChemDraw.exe'}),
    (True, False, 0, OSError('process query failed')),
])
def test_application_opened_while_dispatching_is_left_untouched(windows, owned, visible, docs, after):
    src, dst, processes, acquire, app, command = windows
    processes.side_effect = [{}, after]
    acquire.return_value = app, owned
    app.Visible = visible
    app.Documents.Count = docs
    with pytest.raises(native.NativeCleanupError) as info:
        native.clean_reaction_native(src, dst)
    assert info.value.error_code == 'native_cleanup_unavailable'
    command.assert_not_called()
    app.Documents.Open.assert_not_called()
    app.Quit.assert_not_called()
    assert not dst.exists()


def test_hidden_automation_session_cleans_once_without_application_quit(windows):
    src, dst, _, _, app, command = windows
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


def test_wmi_scan_includes_the_registered_server_and_reports_inaccessible_commandlines(monkeypatch):
    client = ModuleType('win32com.client')
    client.GetObject = MagicMock()
    package = ModuleType('win32com')
    package.client = client
    monkeypatch.setitem(sys.modules, 'win32com', package)
    monkeypatch.setitem(sys.modules, 'win32com.client', client)
    server = '"C:\\Program Files\\ChemDraw\\DrawingServer.exe" /Automation'
    monkeypatch.setattr(native.progid, 'local_server_command', lambda: server)
    query = client.GetObject.return_value.ExecQuery
    query.return_value = [SimpleNamespace(ProcessId=709, CommandLine=None)]
    assert native._windows_processes() == {709: None}
    assert "Name LIKE 'ChemDraw%.exe'" in query.call_args.args[0]
    assert "Name = 'DrawingServer.exe'" in query.call_args.args[0]
    query.side_effect = OSError('Access denied')
    with pytest.raises(OSError):
        native._windows_processes()
