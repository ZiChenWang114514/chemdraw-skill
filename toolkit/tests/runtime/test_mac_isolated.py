from pathlib import Path
import plistlib
import subprocess
from unittest.mock import MagicMock

import pytest

from cdxml_toolkit.chemdraw import mac_automation as mac
from cdxml_toolkit.chemdraw import mac_isolated as isolated


@pytest.mark.parametrize("timeout", [False, True])
def test_private_automation_addresses_and_reaps_only_its_own_subprocess(tmp_path, monkeypatch, timeout):
    bundle = tmp_path / "ChemDraw.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleExecutable": "ChemDraw", "CFBundleIdentifier": "com.revvity.ChemDraw",
    }))
    worker = MagicMock(pid=345, **{"poll.return_value": None})
    popen = MagicMock()
    popen.return_value.__enter__.return_value = worker
    monkeypatch.setattr(isolated.subprocess, "Popen", popen)
    def dispatch(argv, **kwargs):
        assert argv[4:6] == ["345", "com.revvity.ChemDraw"] and argv[-1] == "cleanReaction"
        if timeout:
            raise subprocess.TimeoutExpired("osascript", 30)
        return subprocess.CompletedProcess(argv, 0, "cleanReaction", "")
    monkeypatch.setattr(isolated.subprocess, "run", dispatch)
    if timeout:
        with pytest.raises(mac.MacAutomationError) as info:
            isolated.run_staged(bundle, tmp_path / "input.cdxml", tmp_path / "output.cdxml", clean_reaction=True)
        assert info.value.error_code == "native_timeout"
    else:
        assert isolated.run_staged(bundle, tmp_path / "input.cdxml", tmp_path / "output.cdxml", clean_reaction=True) == "cleanReaction"
    assert popen.call_args.args[0][0] == str(bundle / "Contents/MacOS/ChemDraw")
    worker.terminate.assert_called_once()
    worker.wait.assert_called_once_with(timeout=2)


def test_macos_switch_during_enabled_read_never_dispatches_cleanup():
    # Evaluate the same JXA command branch without launching ChemDraw.
    import shutil

    node = shutil.which("node")
    if node is None:
        pytest.skip("This test exercises the native JXA logic with Node")
    branch = isolated._PID_SCRIPT.split('if (operation === "cleanReaction") {', 1)[1].split('\n    }', 1)[0]
    probe = """
        let active = "stage", dispatched = [];
        const Descriptor = {descriptorWithString: value => value};
        function object(kind, form, name) { return name; }
        function requireStage() { if (active !== "stage") throw Error("focus changed"); }
        function property(command, key) { active = "other"; return {booleanValue: true}; }
        function send(cls, id, params) { dispatched.push(params["----"]); }
        let error = "";
        try { BRANCH } catch (e) { error = e.message; }
        if (error !== "focus changed" || JSON.stringify(dispatched) !== '["selectAll"]')
            process.exit(1);
    """.replace("BRANCH", branch)
    subprocess.run([node, "-e", probe], check=True)
