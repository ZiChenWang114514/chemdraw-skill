"""Reliable native ChemDraw rendering with stable public errors.

ChemDraw for Windows is driven through COM; ChemDraw for macOS through
AppleScript (see ``cdxml_toolkit.chemdraw.mac_automation``).
"""

from __future__ import annotations

from contextlib import contextmanager
import gc
import logging
import os
from pathlib import Path
import time
from typing import Iterator

from . import chemdraw_instances, native_io
from ..chemdraw import mac_automation
from ..chemdraw import progid
from .resource_lock import native_resource_lock

logger = logging.getLogger(__name__)


def _cleanup_failed(step: str, exc: BaseException) -> None:
    # Only the exception type: COM messages can quote paths or document content.
    logger.warning("ChemDraw cleanup step %s failed (%s)", step, type(exc).__name__)


# How long a session waits for another one that is using ChemDraw.
LOCK_SECONDS = 300

# Names recorded as ``metadata.renderer`` in native render receipts.
NATIVE_RENDERERS = ("ChemDraw COM", "ChemDraw for macOS")


def renderer_name() -> str:
    """The native renderer on this platform, as written in render receipts."""
    return NATIVE_RENDERERS[1] if mac_automation.is_macos() else NATIVE_RENDERERS[0]


class NativeRenderError(RuntimeError):
    """ChemDraw rendering failure with a stable public error code."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.public_message = message


def _hresult(exc: BaseException) -> int | None:
    value = getattr(exc, "hresult", None)
    if isinstance(value, int):
        return value
    if exc.args and isinstance(exc.args[0], int):
        return exc.args[0]
    return None


def _classified_error(exc: BaseException) -> NativeRenderError:
    message = str(exc)
    lowered = message.lower()
    if _hresult(exc) == -2147221230 or "not licensed" in lowered or "\u672a\u6388\u6743" in message:
        return NativeRenderError(
            "chemdraw_license_unavailable",
            "ChemDraw COM reports that the installed product license is unavailable",
        )
    return NativeRenderError("native_render_failed", f"ChemDraw rendering failed: {message}")


def _acquire_application():
    # COM would start whichever ChemDraw is registered, whatever CHEMDRAW_EXE says; a path that points
    # nowhere means "no ChemDraw here", so stop before any automation instance starts.
    configured = os.environ.get("CHEMDRAW_EXE")
    if configured and not Path(configured).is_file():
        raise NativeRenderError("chemdraw_not_found", f"CHEMDRAW_EXE points to a missing file: {configured}")
    # ChemDraw registers as a multi-use COM server, so DispatchEx can still hand back the
    # user's instance. The instance is ours only if the process that answers appeared during
    # the call and is still hidden and empty.
    before = _chemdraw_processes()
    if before is not None:
        try:
            chemdraw_instances.close_orphans()
        except Exception as exc:  # noqa: BLE001 - never a reason to refuse the drawing
            _cleanup_failed("close a left-behind instance", exc)
    application = progid.dispatch_ex()
    after = _chemdraw_processes()
    if before is None or after is None:
        return application, False
    started = chemdraw_instances.started_between(before, after, chemdraw_instances.server_pid(application))
    if started is None or application.Visible or application.Documents.Count != 0:
        return application, False
    chemdraw_instances.register(started)
    return application, True


def acquire_application():
    """``(application, owned)`` from the one shared acquisition path (a private instance).

    For callers that cannot use :class:`NativeRenderSession`; ``owned`` is True only when
    this call provably started the instance. Hand both to :func:`release_application`.
    """
    return _acquire_application()


def release_application(application, owned: bool) -> None:
    """Quit an instance this process started, unless somebody opened a document in it.

    Callers close their own documents and drop them first, so any document that is left is foreign.
    ChemDraw then stays as long as that document needs it: a hidden automation server
    ends with its last client. An instance that is not ours is only let go.
    """
    if not owned:
        return
    gc.collect()  # ChemDraw counts a closed document as open while a reference to it is left
    try:
        if application.Documents.Count == 0:
            application.Quit()
            return
        logger.warning("ChemDraw was not quit because another document is open in it")
    except Exception as exc:
        _cleanup_failed("quit", exc)


def _chemdraw_processes():
    """The running ChemDraw processes, or None when Windows does not list them."""
    try:
        return chemdraw_instances.running()
    except Exception as exc:  # noqa: BLE001 - without the list no instance counts as ours
        _cleanup_failed("list processes", exc)
        return None


@contextmanager
def _com_apartment() -> Iterator[None]:
    import pythoncom

    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def _wait_until_readable(path: Path, deadline: float) -> bool:
    previous_size = -1
    stable_checks = 0
    while time.monotonic() < deadline:
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        if size > 0 and size == previous_size:
            stable_checks += 1
            if stable_checks >= 2:
                return True
        else:
            stable_checks = 0
        previous_size = size
        time.sleep(0.05)
    return False


class NativeRenderSession:
    """Lazily acquire and reuse one ChemDraw application for native exports."""

    def __init__(self, *, timeout_seconds: int = 30):
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.timeout_seconds = timeout_seconds
        self.application = None
        self.launched = False
        self.was_visible = None
        self.original_transparent_pngs = None
        self.original_png_resolution = None
        self._apartment = None
        self._lock = None
        self._mac_session = None

    def __enter__(self):
        return self

    def _start(self) -> None:
        if self.application is not None:
            return
        if mac_automation.is_macos():
            self.application = mac_automation.MacChemDrawSession(
                timeout_seconds=self.timeout_seconds
            )
            self._mac_session = self.application
            return
        # Held until close(): two sessions must neither share an instance nor mistake each other's for theirs.
        lock = native_resource_lock("chemdraw_com", LOCK_SECONDS)
        lock.__enter__()
        self._lock = lock
        try:
            self._apartment = _com_apartment()
            self._apartment.__enter__()
            self.application, self.launched = _acquire_application()
            self.was_visible = bool(self.application.Visible)
            if self.launched:
                self.application.Visible = False
            preferences = self.application.Preferences
            self.original_transparent_pngs = preferences.TransparentPNGs
            self.original_png_resolution = preferences.PNGResolution
            preferences.TransparentPNGs = False
        except Exception as exc:
            self.close()
            raise _classified_error(exc) from exc

    def com_application(self):
        """The session's private, hidden ChemDraw COM application (Windows only).

        Callers that drive ChemDraw beyond :meth:`render` use this handle instead of
        dispatching their own, so every caller shares one acquisition path: settings the
        session changed are restored and ChemDraw is quit only if this session launched it.
        Callers must close only the documents they open themselves.
        """
        if mac_automation.is_macos():
            raise NativeRenderError("chemdraw_unavailable", "ChemDraw COM is not available on macOS")
        self._start()
        return self.application

    def _finish_apartment(self) -> None:
        if self._apartment is not None:
            apartment, self._apartment = self._apartment, None
            apartment.__exit__(None, None, None)
        if self._lock is not None:
            lock, self._lock = self._lock, None
            lock.__exit__(None, None, None)

    def _release_application(self) -> None:
        if self.application is None:
            return
        if self._mac_session is not None:
            session, self._mac_session = self._mac_session, None
            self.application = None
            session.close()
            return
        # Preferences can outlive the instance (ChemDraw stores them for the user), so they
        # are restored whether or not this process launched ChemDraw.
        if self.original_transparent_pngs is not None or self.original_png_resolution is not None:
            try:
                preferences = self.application.Preferences
                preferences.TransparentPNGs = self.original_transparent_pngs
                preferences.PNGResolution = self.original_png_resolution
            except Exception as exc:
                _cleanup_failed("restore PNG preferences", exc)
        if self.launched:
            release_application(self.application, self.launched)
        elif self.was_visible is not None:
            try:
                self.application.Visible = self.was_visible
            except Exception as exc:
                _cleanup_failed("restore visibility", exc)
        self.application = None

    def render(self, source: str | Path, destination: str | Path, dpi: int = 300) -> str:
        source_path = Path(source).expanduser().resolve()
        destination_path = Path(destination).expanduser().resolve()
        if not source_path.is_file():
            raise FileNotFoundError(f"CDXML file not found: {source_path}")
        if destination_path.exists():
            raise FileExistsError(f"Refusing to overwrite native render: {destination_path}")
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        self._start()
        if self._mac_session is not None:
            return self._render_macos(source_path, destination_path, dpi)
        deadline = time.monotonic() + self.timeout_seconds
        document = None
        try:
            self.application.Preferences.PNGResolution = dpi
            document = self.application.Documents.Open(str(source_path))
            for attempt in range(2):
                document.SaveAs(str(destination_path))
                remaining = max(0.0, deadline - time.monotonic())
                wait_deadline = time.monotonic() + (
                    remaining if attempt else min(3.0, remaining / 2.0)
                )
                if _wait_until_readable(destination_path, wait_deadline):
                    native_io.validate_native_output(destination_path)
                    return str(destination_path)
            raise NativeRenderError(
                "native_saveas_silent_failure",
                "ChemDraw returned from SaveAs twice without creating a valid output",
            )
        except NativeRenderError:
            raise
        except native_io.NativeIOError as exc:
            raise NativeRenderError(exc.error_code, exc.public_message) from exc
        except Exception as exc:
            raise _classified_error(exc) from exc
        finally:
            if document is not None:
                try:
                    document.Close(False)
                except Exception:
                    pass

    def _render_macos(self, source_path: Path, destination_path: Path, dpi: int) -> str:
        deadline = time.monotonic() + self.timeout_seconds
        try:
            png = destination_path.suffix.lower() == ".png"
            if png and dpi > mac_automation.NATIVE_PNG_DPI:
                mac_automation.export_high_dpi_png(self._mac_session, source_path, destination_path, dpi)
            else:
                self._mac_session.export(source_path, destination_path)
                if not _wait_until_readable(destination_path, deadline):
                    raise NativeRenderError(
                        "native_saveas_silent_failure",
                        "ChemDraw returned from save without creating a valid output",
                    )
                if png:
                    mac_automation.flatten_png(destination_path, dpi=dpi)
            native_io.validate_native_output(destination_path)
            return str(destination_path)
        except NativeRenderError:
            raise
        except mac_automation.MacAutomationError as exc:
            raise NativeRenderError(exc.error_code, exc.public_message) from exc
        except native_io.NativeIOError as exc:
            raise NativeRenderError(exc.error_code, exc.public_message) from exc
        except Exception as exc:
            raise _classified_error(exc) from exc

    def close(self) -> None:
        """Restore what the session changed and let its ChemDraw go; it can be used again."""
        try:
            self._release_application()
        finally:
            self._finish_apartment()

    def __exit__(self, exc_type, exc, traceback):
        self.close()


def render_cdxml(
    source: str | Path,
    destination: str | Path,
    *,
    dpi: int = 300,
    timeout_seconds: int = 30,
) -> str:
    with NativeRenderSession(timeout_seconds=timeout_seconds) as session:
        return session.render(source, destination, dpi=dpi)
