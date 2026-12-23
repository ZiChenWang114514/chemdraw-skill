"""Shared process containment and attributed automation cleanup.

COM and launchd start ChemDraw as a child of the system, not of the stage that asked
for it, so the toolkit's launch registries (``runtime_support.chemdraw_instances`` on
Windows, ``mac_automation.LAUNCH_REGISTRY`` on macOS) name the owner. An application
without a record is attributed by parent process.
"""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any


_AUTOMATION_NAMES = {"chemdraw.exe", "winword.exe", "powerpnt.exe"}
# Executable names of ChemDraw, Word and PowerPoint for macOS.
_MAC_AUTOMATION_NAMES = {"ChemDraw", "Microsoft Word", "Microsoft PowerPoint"}


def _system_executable(relative: str) -> Path | None:
    root = os.environ.get("SystemRoot") or os.environ.get("WINDIR")
    if not root:
        return None
    candidate = Path(root) / relative
    return candidate if candidate.is_file() else None


def _assign_kill_job(process: subprocess.Popen) -> tuple[Any, Any, Any] | None:
    if os.name != "nt" or not isinstance(getattr(process, "_handle", None), int):
        return None
    try:
        import win32api
        import win32job

        job = win32job.CreateJobObject(None, "")
        information = win32job.QueryInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation
        )
        information["BasicLimitInformation"]["LimitFlags"] |= (
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        win32job.SetInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation, information
        )
        win32job.AssignProcessToJobObject(job, int(process._handle))
        return job, win32api, win32job
    except Exception:
        try:
            if "job" in locals():
                win32api.CloseHandle(job)
        except Exception:
            pass
        return None


def _close_job(
    job: tuple[Any, Any, Any] | None,
    *,
    terminate: bool = False,
) -> bool:
    if not job:
        return True
    handle, win32api, win32job = job
    if not terminate:
        try:
            information = win32job.QueryInformationJobObject(
                handle, win32job.JobObjectExtendedLimitInformation
            )
            information["BasicLimitInformation"]["LimitFlags"] &= ~(
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(
                handle, win32job.JobObjectExtendedLimitInformation, information
            )
        except Exception:
            # Leaking a diagnostic-only handle is safer than killing a COM server
            # that may still be completing normal shutdown.
            return False
    try:
        win32api.CloseHandle(handle)
        return True
    except Exception:
        return False


def terminate_pid(pid: int, timeout_seconds: float = 10) -> bool:
    if sys.platform == "darwin":
        from ..chemdraw import mac_automation

        mac_automation.terminate_process(pid, grace_seconds=max(0.0, min(5.0, timeout_seconds)))
        mac_automation.unregister_launch(pid)
        return not pid_is_running(pid)
    taskkill = _system_executable(r"System32\taskkill.exe")
    if taskkill is None:
        return False
    if timeout_seconds <= 0:
        return not pid_is_running(pid)
    try:
        result = subprocess.run(
            [str(taskkill), "/PID", str(pid), "/T", "/F"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        return result.returncode == 0 or not pid_is_running(pid)
    except Exception:
        return not pid_is_running(pid)


def pid_is_running(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.OpenProcess(0x00100000, False, int(pid))
        if not handle:
            return kernel32.GetLastError() != 87
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x00000102
        finally:
            kernel32.CloseHandle(handle)
    except (AttributeError, OSError, ValueError):
        return True


def _terminate_process_tree(
    process: subprocess.Popen,
    job: tuple[Any, Any, Any] | None = None,
    *,
    deadline: float | None = None,
) -> None:
    _close_job(job, terminate=True)
    if process.poll() is not None:
        return
    remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
    pid = getattr(process, "pid", None)
    if os.name == "nt" and isinstance(pid, int) and (remaining is None or remaining > 0):
        terminate_pid(pid, timeout_seconds=min(10.0, remaining or 10.0))
    elif os.name != "nt" and isinstance(pid, int):
        # Workers start in their own session; signal the group so grandchildren go too.
        try:
            if os.getpgid(pid) == pid:
                os.killpg(pid, signal.SIGKILL)
        except (OSError, AttributeError):
            pass
    try:
        process.kill()
    except Exception:
        pass
    remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
    if remaining is None or remaining > 0:
        try:
            process.wait(timeout=min(5.0, remaining or 5.0))
        except Exception:
            pass


def _snapshot_macos(timeout_seconds: float) -> dict[int, dict[str, Any]]:
    from ..chemdraw import mac_automation

    result = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,comm="],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Automation process snapshot failed")
    owners = {
        pid: record["owner_pid"] for pid, record in mac_automation.launched_instances().items()
    }
    snapshot: dict[int, dict[str, Any]] = {}
    for line in result.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3:
            continue
        try:
            pid, parent_pid = int(fields[0]), int(fields[1])
        except ValueError:
            continue
        name = Path(fields[2].strip()).name
        if name not in _MAC_AUTOMATION_NAMES:
            continue
        snapshot[pid] = {
            "pid": pid,
            "parent_pid": owners.get(pid, parent_pid),
            "name": name,
            "command_line": fields[2].strip(),
        }
    return snapshot


def _windows_owners() -> dict[int, int]:
    from ..runtime_support import chemdraw_instances

    try:
        return {pid: record["owner_pid"] for pid, record in chemdraw_instances.launched().items()}
    except Exception:  # noqa: BLE001 - an unreadable registry leaves the process unattributed
        return {}


def close_abandoned_chemdraw() -> list[str]:
    """Close what a stopped worker left behind; describe each ChemDraw that stays without a window."""
    from ..runtime_support import chemdraw_instances

    try:
        chemdraw_instances.close_orphans()
        return chemdraw_instances.leftovers()
    except Exception:  # noqa: BLE001 - reporting must not hide why the worker was stopped
        return []


def snapshot_automation_processes(timeout_seconds: float = 5) -> dict[int, dict[str, Any]]:
    if sys.platform == "darwin":
        return _snapshot_macos(timeout_seconds)
    if os.name != "nt":
        return {}
    powershell = _system_executable(
        r"System32\WindowsPowerShell\v1.0\powershell.exe"
    )
    if powershell is None:
        raise RuntimeError("Windows PowerShell is unavailable for process attribution")
    script = (
        "$items=@(Get-CimInstance -ClassName Win32_Process -Filter "
        "\"Name='ChemDraw.exe' OR Name='WINWORD.EXE' OR Name='POWERPNT.EXE'\" | "
        "ForEach-Object {[pscustomobject]@{pid=[int]$_.ProcessId;"
        "parent_pid=[int]$_.ParentProcessId;name=[string]$_.Name;"
        "command_line=[string]$_.CommandLine;created=[string]$_.CreationDate;"
        "thread_count=[int]$_.ThreadCount;virtual_size=[uint64]$_.VirtualSize;"
        "handle_count=[int]$_.HandleCount}});"
        "ConvertTo-Json -InputObject $items -Compress"
    )
    result = subprocess.run(
        [
            str(powershell),
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Automation process snapshot failed")
    try:
        decoded = json.loads(result.stdout or "[]")
    except json.JSONDecodeError as exc:
        raise RuntimeError("Automation process snapshot returned invalid JSON") from exc
    if isinstance(decoded, dict):
        decoded = [decoded]
    owners = _windows_owners() if decoded else {}
    snapshot: dict[int, dict[str, Any]] = {}
    for item in decoded if isinstance(decoded, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            pid = int(item.get("pid"))
            parent_pid = int(item.get("parent_pid"))
        except (TypeError, ValueError):
            continue
        name = str(item.get("name") or "")
        if name.lower() not in _AUTOMATION_NAMES:
            continue
        try:
            thread_count = int(item.get("thread_count") or 0)
            virtual_size = int(item.get("virtual_size") or 0)
        except (TypeError, ValueError):
            continue
        if thread_count <= 0 or virtual_size <= 0:
            continue
        if not pid_is_running(pid):
            continue
        snapshot[pid] = {
            "pid": pid,
            "parent_pid": owners.get(pid, parent_pid),
            "name": name,
            "command_line": str(item.get("command_line") or ""),
            "created": str(item.get("created") or ""),
            "thread_count": thread_count,
            "virtual_size": virtual_size,
            "handle_count": int(item.get("handle_count") or 0),
        }
    return snapshot


def cleanup_automation_processes(
    before: dict[int, dict[str, Any]],
    after: dict[int, dict[str, Any]],
    *,
    stage_pid: int,
    terminate: bool = True,
    deadline: float | None = None,
) -> dict[str, Any]:
    terminated: list[int] = []
    lingering: list[int] = []
    unknown: list[int] = []
    failed: list[int] = []
    for pid in sorted(set(after) - set(before)):
        item = after[pid]
        name = str(item.get("name") or "")
        if name.lower() not in _AUTOMATION_NAMES and name not in _MAC_AUTOMATION_NAMES:
            continue
        parent_pid = item.get("parent_pid")
        attributed = parent_pid == stage_pid
        if not attributed:
            unknown.append(pid)
            continue
        if not terminate:
            lingering.append(pid)
            continue
        remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
        if remaining is not None and remaining <= 0:
            failed.append(pid)
        elif terminate_pid(pid, timeout_seconds=min(10.0, remaining or 10.0)):
            terminated.append(pid)
        else:
            failed.append(pid)
    confirmed = not lingering and not unknown and not failed
    return {
        "status": "confirmed" if confirmed else "unconfirmed",
        "terminated_pids": terminated,
        "lingering_pids": lingering,
        "unknown_pids": unknown,
        "failed_pids": failed,
    }
