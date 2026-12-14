from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from cdxml_toolkit.runtime_support import native_reaction_cleanup as native


def test_unavailable_platform_fails_before_any_native_stage(tmp_path, monkeypatch):
    src = tmp_path / "chemistry.cdxml"
    src.write_text("<CDXML/>")
    monkeypatch.setattr(native.mac_automation, "is_macos", lambda: False)
    monkeypatch.setattr(native.sys, "platform", "linux")
    monkeypatch.setattr(native.native_io, "bridge_file", lambda *a, **k: pytest.fail("unavailable backend was run"))
    with pytest.raises(native.NativeCleanupError) as info:
        native.clean_reaction_native(src, tmp_path/"out.cdxml")
    assert info.value.error_code == "native_cleanup_unavailable"


def test_macos_stages_and_requires_command_acknowledgement(tmp_path, monkeypatch):
    src = tmp_path / "example.cdxml"
    src.write_text("<CDXML/>")
    monkeypatch.setattr(native.mac_automation, "is_macos", lambda: True)
    monkeypatch.setattr(native.mac_automation, "find_application", lambda: Path("/test/ChemDraw.app"))
    def run(bundle, staged, output, *, clean_reaction):
        assert staged != src and staged.read_text() == src.read_text()
        assert clean_reaction and bundle == Path("/test/ChemDraw.app")
        output.write_text("<CDXML/>")
        return "cleanReaction"
    monkeypatch.setattr(native.mac_isolated, "run_staged", run)
    dest = tmp_path/"out.cdxml"
    result = native.clean_reaction_native(src, dest)
    assert result["native_command_executed"] is True and dest.exists()
    monkeypatch.setattr(native.mac_isolated, "run_staged", lambda *a, **k: "")
    with pytest.raises(native.NativeCleanupError) as info:
        native.clean_reaction_native(src, tmp_path/"second.cdxml")
    assert info.value.error_code == "native_cleanup_failed" and not (tmp_path/"second.cdxml").exists()


def test_windows_only_executes_the_named_command_on_the_staged_document(tmp_path):
    staged = (tmp_path / "copy.cdxml").resolve()
    dest = tmp_path / "changed.cdxml"
    doc = MagicMock()
    doc.FullName = str(staged)
    cmd = MagicMock(Caption="Clean Up Reaction", CommandID=368, Enabled=True)
    other = MagicMock(Caption="Augmented Clean Up Reaction", CommandID=999, Enabled=True)
    def collection(items):
        return SimpleNamespace(Count=len(items), Item=lambda index: items[index-1])
    app = MagicMock(ActiveDocument=doc)
    app.Documents.Count = 1
    app.Documents.Open.return_value = doc
    app.MenuBars.Item.return_value.Menus = collection([SimpleNamespace(MenuItems=collection([other,cmd]))])
    native._windows_command(app, staged, dest)
    doc.Objects.Select.assert_called_once()
    cmd.Execute.assert_called_once()
    other.Execute.assert_not_called()
    doc.SaveAs.assert_called_once_with(str(dest))
    doc.Close.assert_called_once_with(False)
    cmd.reset_mock()
    app.ActiveDocument = SimpleNamespace(FullName=str(tmp_path/"unrelated.cdxml"))
    with pytest.raises(native.NativeCleanupError) as info:
        native._windows_command(app, staged, dest)
    assert info.value.error_code == "native_cleanup_failed"
    cmd.Execute.assert_not_called()


def test_windows_focus_switch_while_reading_enabled_aborts(tmp_path):
    staged = (tmp_path / "staged.cdxml").resolve()
    document = MagicMock(FullName=str(staged))
    app = MagicMock(ActiveDocument=document)
    app.Documents.Count = 1
    app.Documents.Open.return_value = document

    class SwitchingCommand:
        CommandID = 368
        Execute = MagicMock()

        @property
        def Enabled(self):
            app.ActiveDocument = SimpleNamespace(FullName=str(tmp_path / "other.cdxml"))
            return True

    cmd = SwitchingCommand()
    menu = SimpleNamespace(MenuItems=SimpleNamespace(Count=1, Item=lambda i: cmd))
    app.MenuBars.Item.return_value.Menus = SimpleNamespace(Count=1, Item=lambda i: menu)
    with pytest.raises(native.NativeCleanupError, match="no longer the active"):
        native._windows_command(app, staged, tmp_path / "out.cdxml")
    cmd.Execute.assert_not_called()
    document.SaveAs.assert_not_called()
    document.Close.assert_called_once_with(False)


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_missing_installation_fails_before_staging(tmp_path, monkeypatch, platform):
    source = tmp_path / "input.cdxml"
    source.write_text("<CDXML/>")
    monkeypatch.setattr(native.mac_automation, "is_macos", lambda: platform == "darwin")
    monkeypatch.setattr(native.mac_automation, "find_application", lambda: None)
    monkeypatch.setattr(native.sys, "platform", platform)
    monkeypatch.setattr(native.progid, "registered_progids", lambda: [])
    monkeypatch.setattr(native.native_io, "bridge_file", lambda *a, **kw: pytest.fail("staged unavailable input"))
    with pytest.raises(native.NativeCleanupError) as info:
        native.clean_reaction_native(source, tmp_path / "candidate.cdxml")
    assert info.value.error_code == "native_cleanup_unavailable"


def test_macos_rechecks_exact_staged_path_immediately_before_both_application_commands():
    lines = [line.strip() for line in native.mac_isolated._PID_SCRIPT.splitlines()]
    for command in ("select", "clean"):
        index = lines.index('send("misc", "menu", {"----": ' + command + '});')
        assert lines[index - 1] == "requireStage();"
    assert index > next(i for i, line in enumerate(lines) if 'property(clean, "enbl")' in line)
    assert 'Descriptor.descriptorWithProcessIdentifier(pid)' in native.mac_isolated._PID_SCRIPT
    assert 'descriptorWithBundleIdentifier' not in native.mac_isolated._PID_SCRIPT


def test_published_cleanup_keeps_condition_and_yield_as_text_on_next_open(tmp_path, monkeypatch):
    from xml.etree import ElementTree as ET

    source = tmp_path / "initial.cdxml"
    source.write_text('<CDXML><page><fragment><n id="1"><t id="2"><s>OH</s></t></n></fragment>'
                      '<t id="3"><s>EtOH</s></t><t id="4"><s>80%</s></t></page></CDXML>')
    monkeypatch.setattr(native.mac_automation, "is_macos", lambda: True)
    monkeypatch.setattr(native.mac_automation, "find_application", lambda: Path("/test/ChemDraw.app"))

    def native_save(bundle, staged, output, *, clean_reaction):
        contents = staged.read_text()
        assert contents.count('InterpretChemically="no"') == 2
        # Simulate a writer that omits one mark and persists the other.
        output.write_text(contents.replace(' InterpretChemically="no"', '', 1))
        return "cleanReaction"

    monkeypatch.setattr(native.mac_isolated, "run_staged", native_save)
    output = tmp_path / "cleaned.cdxml"
    native.clean_reaction_native(source, output)
    saved = ET.parse(output)
    assert [t.get("InterpretChemically") for t in saved.findall(".//page/t")] == ["no", "no"]
    assert saved.find(".//n/t").get("InterpretChemically") is None

def test_hidden_session_without_active_document_is_unavailable(tmp_path):
    app = MagicMock(ActiveDocument=None)
    app.Documents.Count = 1
    with pytest.raises(native.NativeCleanupError) as error:
        native._windows_command(app, tmp_path / "copy.cdxml", tmp_path / "out.cdxml")
    assert error.value.error_code == "native_cleanup_unavailable"
    app.Documents.Open.return_value.Objects.Select.assert_not_called()
    app.MenuBars.Item.assert_not_called()
