"""Which ChemDraw processes on Windows this toolkit started.

COM starts ChemDraw through a system launcher, so a ChemDraw process is never a child
of the worker that asked for it. An instance counts as the toolkit's own only when it
appeared while the toolkit was acquiring one; it is then recorded on disk with its
creation time and its owner, so that a later call can close it if the owner died.
ChemDraw for macOS has the same registry in ``chemdraw.mac_automation``.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path, PureWindowsPath
import re
import struct
import sys
from typing import Iterator, Optional

from ..chemdraw import progid

logger = logging.getLogger(__name__)

_NO_SUCH_PROCESS = 87  # ERROR_INVALID_PARAMETER, what OpenProcess answers for a free PID
LAUNCH_REGISTRY = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "chemdraw-skill" / "launched"


@dataclass(frozen=True)
class Process:
    pid: int
    created: str  # "2026-12-24 10:00:00.123456", tells a reused PID apart; empty when Windows does not say


def _created(pid: int) -> Optional[str]:
    """When a process started (UTC), or None when it no longer runs."""
    import pywintypes
    import win32api
    import win32con
    import win32event
    import win32process

    try:
        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_LIMITED_INFORMATION | win32con.SYNCHRONIZE, False, pid)
    except pywintypes.error as exc:
        if exc.winerror == _NO_SUCH_PROCESS:
            return None
        raise
    try:
        if win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_OBJECT_0:
            return None  # finished, but somebody still holds a handle
        started = win32process.GetProcessTimes(handle)["CreationTime"]
        return f"{started:%Y-%m-%d %H:%M:%S.%f}"
    finally:
        win32api.CloseHandle(handle)


def _process_list():
    import pywintypes
    import win32ts

    try:
        return win32ts.WTSEnumerateProcesses(win32ts.WTS_CURRENT_SERVER_HANDLE)
    except pywintypes.error:  # now and then the call fails while processes come and go
        return win32ts.WTSEnumerateProcesses(win32ts.WTS_CURRENT_SERVER_HANDLE)


def running() -> dict[int, Process]:
    """Every ChemDraw process, including one that COM does not list as active."""

    server = progid.local_server_command() or ""
    executable = re.match(r'\s*"?(.+?\.exe)(?:"|\s|$)', server, flags=re.IGNORECASE)
    if not executable:
        raise ValueError("ChemDraw's registered executable could not be identified")
    registered = PureWindowsPath(executable.group(1)).name.lower()
    found = {}
    for _session, pid, name, _owner in _process_list():
        name = str(name).lower()
        if name != registered and not (name.startswith("chemdraw") and name.endswith(".exe")):
            continue
        try:
            created = _created(pid)
        except Exception:  # noqa: BLE001 - another user's process: listed, never ours
            created = ""
        if created is not None:
            found[pid] = Process(pid, created)
    return found


def started_by_com(process: Process) -> bool:
    """Windows appends -Embedding when COM starts a server; a program the user opened has none."""
    # pywin32 does not count nested initialisations, so asking on the caller's thread would
    # disconnect the ChemDraw the caller holds.
    with ThreadPoolExecutor(1) as other_thread:
        command = other_thread.submit(_command_line, process.pid).result()
    return bool(re.search(r"\s-Embedding\s*$", command, re.IGNORECASE))


def _command_line(pid: int) -> str:
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        service = win32com.client.GetObject(r"winmgmts:\\.\root\cimv2")
        rows = service.ExecQuery(f"SELECT CommandLine FROM Win32_Process WHERE ProcessId = {pid}")
        commands = [row.CommandLine or "" for row in rows]
        rows = service = None
        return commands[0] if commands else ""
    finally:
        pythoncom.CoUninitialize()


def has_visible_window(pid: int) -> bool:
    import win32gui
    import win32process

    found: list[int] = []

    def visit(window, _):
        if win32gui.IsWindowVisible(window) and win32process.GetWindowThreadProcessId(window)[1] == pid:
            found.append(window)
        return True

    win32gui.EnumWindows(visit, None)
    return bool(found)


def _local_time(created: str) -> str:
    try:
        started = datetime.fromisoformat(created).replace(tzinfo=timezone.utc)
    except ValueError:
        return "an unknown time"
    return f"{started.astimezone():%Y-%m-%d %H:%M}"


def describe(process: Process) -> str:
    """One phrase that lets the user find the process in Task Manager."""
    try:
        window = "with an open window" if has_visible_window(process.pid) else "without a window"
    except Exception:  # noqa: BLE001 - the description stays useful without this detail
        window = "(window state unknown)"
    return f"ChemDraw {window}, PID {process.pid}, running since {_local_time(process.created)}"


_PID_TOO_LARGE = 0xFFFF


def server_pid(application) -> Optional[int]:
    """The process COM connected ``application`` to, read from its object reference.

    COM keeps 16 bits for it; ``_PID_TOO_LARGE`` stands for any larger PID, and None
    means that the reference could not be read.
    """
    try:
        import pythoncom

        stream = pythoncom.CreateStreamOnHGlobal()
        pythoncom.CoMarshalInterface(stream, pythoncom.IID_IDispatch, application._oleobj_,
                                     pythoncom.MSHCTX_LOCAL, pythoncom.MSHLFLAGS_NORMAL)
        stream.Seek(0, 0)
        reference = stream.Read(64)
        stream.Seek(0, 0)
        pythoncom.CoReleaseMarshalData(stream)
    except Exception:  # noqa: BLE001 - the process lists still answer
        return None
    # Standard OBJREF: signature, flags and IID (24 bytes), then flags, references, OXID, OID, IPID.
    signature, _, _, pid = struct.unpack("<4s44sIH", reference[:54])
    return pid if signature == b"MEOW" and pid else None


def started_between(
    before: dict[int, Process], after: dict[int, Process], server: Optional[int],
) -> Optional[Process]:
    """The automation process that appeared and answers, or None when that is not certain."""
    new = [process for pid, process in after.items() if process.created and before.get(pid) != process]
    if server == _PID_TOO_LARGE:
        new = [process for process in new if process.pid >= _PID_TOO_LARGE]
    elif server is not None:
        new = [process for process in new if process.pid == server]
    return new[0] if len(new) == 1 and started_by_com(new[0]) else None


def register(process: Process) -> None:
    """Record a process this toolkit started, with the process that owns it."""
    owner = os.getpid()
    try:
        record = {"pid": process.pid, "created": process.created, "owner_pid": owner,
                  "owner_created": _created(owner)}
        LAUNCH_REGISTRY.mkdir(parents=True, exist_ok=True)
        (LAUNCH_REGISTRY / f"{process.pid}.json").write_text(json.dumps(record), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001 - an unrecorded instance is only ever left running
        logger.warning("A started ChemDraw could not be recorded (%s)", type(exc).__name__)


def _records() -> Iterator[tuple[Path, dict]]:
    for path in sorted(LAUNCH_REGISTRY.glob("*.json")) if LAUNCH_REGISTRY.is_dir() else []:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            record = {"pid": int(record["pid"]), "created": str(record["created"]),
                      "owner_pid": int(record["owner_pid"]), "owner_created": str(record["owner_created"])}
        except (OSError, ValueError, KeyError, TypeError):
            path.unlink(missing_ok=True)
            continue
        yield path, record


def launched(processes: Optional[dict[int, Process]] = None) -> dict[int, dict]:
    """Recorded instances that still run, by PID; records of finished ones are dropped."""
    records = list(_records())
    if not records:
        return {}
    processes = running() if processes is None else processes
    alive = {}
    for path, record in records:
        process = processes.get(record["pid"])
        if process is None or process.created != record["created"]:
            path.unlink(missing_ok=True)
        else:
            alive[record["pid"]] = record
    return alive


def _owner_alive(record: dict) -> bool:
    return _created(record["owner_pid"]) == record["owner_created"]


def _terminate(process: Process) -> None:
    import win32api
    import win32con

    handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, process.pid)
    try:
        # The open handle keeps the PID from being reused between this check and the call.
        if running().get(process.pid) == process:
            win32api.TerminateProcess(handle, 1)
    finally:
        win32api.CloseHandle(handle)


def close_orphans() -> list[str]:
    """Close recorded instances whose owner died; describe the ones that have to stay.

    An instance with a visible window may hold the user's work and is left alone, as is
    every instance whose state cannot be read and every ChemDraw that is not recorded.
    """
    if sys.platform != "win32" or not any(True for _ in _records()):
        return []
    left = []
    processes = running()
    for pid, record in launched(processes).items():
        try:
            if _owner_alive(record):
                continue
            if not has_visible_window(pid):
                _terminate(processes[pid])
                (LAUNCH_REGISTRY / f"{pid}.json").unlink(missing_ok=True)
                continue
        except Exception as exc:  # noqa: BLE001 - an unanswered check means "leave it"
            logger.warning("A left-behind ChemDraw could not be checked (%s)", type(exc).__name__)
        left.append(describe(processes[pid]))
    return left


def leftovers() -> list[str]:
    """ChemDraw processes without a window that no running toolkit process owns."""
    if sys.platform != "win32":
        return []
    processes = running()
    owned = {pid for pid, record in launched(processes).items() if _owner_alive(record)}
    return [describe(process) for pid, process in processes.items()
            if pid not in owned and not has_visible_window(pid) and started_by_com(process)]
