"""Run ChemDraw's own Clean Up Reaction command on a private CDXML copy."""
from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath
import re
import sys

from ..chemdraw import mac_automation, mac_isolated, progid
from . import native_io, native_renderer
from .resource_lock import native_resource_lock


class NativeCleanupError(RuntimeError):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code


def _windows_command(application, source: Path, destination: Path) -> None:
    document = application.Documents.Open(str(source))
    try:
        def check_active():
            if application.Documents.Count != 1:
                raise NativeCleanupError("native_cleanup_unavailable", "Another document is open in ChemDraw")
            active = application.ActiveDocument
            if active is None:
                raise NativeCleanupError("native_cleanup_unavailable",
                                         "ChemDraw exposed no active document in the hidden COM session")
            path = getattr(active, "FullName", "")
            if not path or os.path.normcase(os.path.abspath(path)) != os.path.normcase(str(source)):
                raise NativeCleanupError("native_cleanup_failed", "The staged reaction is no longer the active document")

        document.Activate()
        check_active()
        document.Objects.Select()
        menus = application.MenuBars.Item(1).Menus
        for menu_index in range(1, menus.Count + 1):
            items = menus.Item(menu_index).MenuItems
            for index in range(1, items.Count + 1):
                item = items.Item(index)
                # CommandID is ChemDraw's language-independent Clean Up Reaction identifier.
                if int(item.CommandID or 0) != 368:
                    continue
                if not item.Enabled:
                    raise NativeCleanupError("native_cleanup_failed", "ChemDraw disabled Clean Up Reaction for this selection")
                check_active()
                item.Execute()
                document.SaveAs(str(destination))
                return
        raise NativeCleanupError("native_cleanup_failed", "ChemDraw did not expose its Clean Up Reaction command")
    finally:
        document.Close(False)


def _windows_processes() -> dict[int, str | None]:
    """Inspect only ChemDraw processes, including instances not registered with the Running Object Table."""
    import win32com.client

    server = progid.local_server_command() or ""
    executable = re.match(r'\s*"?(.+?\.exe)(?:"|\s|$)', server, flags=re.IGNORECASE)
    if not executable:
        raise ValueError("ChemDraw's registered executable could not be identified")
    name = PureWindowsPath(executable.group(1)).name.replace("'", "\\'")
    service = win32com.client.GetObject(r"winmgmts:\\.\root\cimv2")
    rows = service.ExecQuery(
        "SELECT ProcessId, CommandLine FROM Win32_Process "
        f"WHERE Name LIKE 'ChemDraw%.exe' OR Name = '{name}'"
    )
    return {int(row.ProcessId): row.CommandLine for row in rows}


def _windows_private_cleanup(staged: Path, output: Path) -> None:
    """Run a global menu command only in a newly acquired, hidden COM automation process."""
    message = "An isolated ChemDraw automation session could not be confirmed on Windows"
    try:
        if _windows_processes():
            raise NativeCleanupError("native_cleanup_unavailable", "ChemDraw is already running on Windows")
        app, launched = native_renderer.acquire_application()
        if not launched:
            raise NativeCleanupError("native_cleanup_unavailable", message)
        # DispatchEx can attach to a multi-use server opened between the process scan and dispatch.
        # Windows appends -Embedding when starting a local COM server. A GUI launch is ineligible.
        processes = _windows_processes()
        command = next(iter(processes.values())) if len(processes) == 1 else None
        if not re.search(r'\s-Embedding\s*$', command or "", re.IGNORECASE):
            raise NativeCleanupError("native_cleanup_unavailable", message)
        if app.Visible or app.Documents.Count != 0:
            raise NativeCleanupError("native_cleanup_unavailable", message)
    except NativeCleanupError:
        raise
    except Exception as exc:
        raise NativeCleanupError("native_cleanup_unavailable", "Could not verify an isolated ChemDraw COM session") from exc

    _windows_command(app, staged, output)
    # Release our COM reference on return. Quit is application-wide and could close a document
    # opened by the user after the private-session checks, even after the staged file closed.


def clean_reaction_native(source: str | Path, destination: str | Path) -> dict:
    """Select the staged document's objects, clean once and publish a new CDXML file.

    A successful receipt acknowledges the actual native command. Chemical and
    reaction-role comparison of the candidate belongs to the drawing workflow.
    """
    source, destination = Path(source).expanduser().resolve(), Path(destination).expanduser().resolve()
    if source.suffix.lower() != ".cdxml" or destination.suffix.lower() != ".cdxml":
        raise ValueError("Clean Up Reaction requires CDXML input and output")
    if not source.is_file():
        raise FileNotFoundError(source)
    if destination.exists():
        raise FileExistsError(destination)
    on_mac = mac_automation.is_macos()
    bundle = mac_automation.find_application() if on_mac else None
    if (on_mac and bundle is None) or (not on_mac and (sys.platform != "win32" or not progid.registered_progids())):
        raise NativeCleanupError("native_cleanup_unavailable", "Native ChemDraw is unavailable on this host")
    backend = "ChemDraw for macOS" if on_mac else "ChemDraw COM"

    def run(staged: Path, output: Path):
        mac_automation.protect_captions(staged)
        if on_mac:
            mac_automation.substitute_missing_fonts(staged)
            answer = mac_isolated.run_staged(bundle, staged, output, clean_reaction=True)
            if answer != "cleanReaction":
                raise NativeCleanupError("native_cleanup_failed", "ChemDraw did not acknowledge Clean Up Reaction")
        else:
            with native_renderer._com_apartment():
                _windows_private_cleanup(staged, output)
        # Preserve ordinary captions when the published CDXML is opened again.
        # Some native writers omit a per-caption flag while retaining its text.
        mac_automation.protect_captions(output)

    try:
        with native_resource_lock("chemdraw_com", 30):
            native_io.bridge_file(source, destination, run, output_kind="cdxml")
    except (NativeCleanupError, FileExistsError):
        raise
    except Exception as exc:
        unavailable = getattr(exc, "error_code", "") in {
            "chemdraw_not_found", "chemdraw_license_unavailable", "chemdraw_automation_not_authorized",
        }
        code = "native_cleanup_unavailable" if unavailable else "native_cleanup_failed"
        raise NativeCleanupError(code, str(exc)) from exc
    return {"backend": backend, "command": "Structure > Clean Up Reaction", "native_command_executed": True,
            "output_path": str(destination)}
