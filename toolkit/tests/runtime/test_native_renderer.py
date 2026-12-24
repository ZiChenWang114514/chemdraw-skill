from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PIL import Image

from cdxml_toolkit.chemdraw import mac_automation
from cdxml_toolkit.runtime_support import chemdraw_instances, native_renderer


class _Preferences:
    TransparentPNGs = True
    PNGResolution = 72


class _Document:
    def __init__(self, *, create_on_attempt: int = 1, invalid=False):
        self.create_on_attempt = create_on_attempt
        self.invalid = invalid
        self.save_attempts = 0
        self.closed = False

    def SaveAs(self, output):
        self.save_attempts += 1
        if self.save_attempts >= self.create_on_attempt:
            if self.invalid:
                Path(output).write_bytes(b"invalid image")
            else:
                Image.new("RGB", (8, 6), "white").save(output)

    def Close(self, _save):
        self.closed = True


class _Documents:
    def __init__(self, document):
        self.document = document
        self.opened = []
        self.Count = 0  # the double closes what it opens

    def Open(self, source):
        self.opened.append(source)
        return self.document


class _Application:
    def __init__(self, document):
        self.Visible = True
        self.Preferences = _Preferences()
        self.Documents = _Documents(document)
        self.quit_calls = 0

    def Quit(self):
        self.quit_calls += 1


class _ComError(RuntimeError):
    def __init__(self, hresult, message):
        super().__init__(message)
        self.hresult = hresult


@unittest.skipUnless(os.name == "nt", "ChemDraw COM rendering is Windows-only")
class NativeRendererTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source.cdxml"
        self.source.write_text("<CDXML><page/></CDXML>", encoding="utf-8")
        # These cases cover the Windows COM path; macOS is covered by test_mac_automation.
        platform = mock.patch.object(mac_automation, "is_macos", return_value=False)
        platform.start()
        self.addCleanup(platform.stop)

    def tearDown(self):
        self.temp.cleanup()

    def test_retries_silent_save_once_while_document_remains_open(self):
        output = self.root / "output.png"
        document = _Document(create_on_attempt=2)
        application = _Application(document)

        with mock.patch(
            "cdxml_toolkit.runtime_support.native_renderer._acquire_application",
            return_value=(application, True),
        ):
            result = native_renderer.render_cdxml(self.source, output, timeout_seconds=2)

        self.assertEqual(result, str(output.resolve()))
        self.assertEqual(document.save_attempts, 2)
        self.assertTrue(document.closed)
        self.assertEqual(application.quit_calls, 1)

    def test_reports_unavailable_license_with_stable_error_code(self):
        output = self.root / "output.png"
        error = _ComError(-2147221230, "Class is not licensed for use")

        with mock.patch("cdxml_toolkit.runtime_support.native_renderer._acquire_application", side_effect=error):
            with self.assertRaises(native_renderer.NativeRenderError) as raised:
                native_renderer.render_cdxml(self.source, output, timeout_seconds=1)

        self.assertEqual(raised.exception.error_code, "chemdraw_license_unavailable")
        self.assertFalse(output.exists())

    def test_application_acquisition_uses_a_dedicated_instance(self):
        application = _Application(_Document())
        application.Visible = False
        started = chemdraw_instances.Process(77, "2026-12-24 10:00:00")

        environment = {key: value for key, value in os.environ.items() if key != "CHEMDRAW_EXE"}
        with mock.patch.dict(os.environ, environment, clear=True), mock.patch(
            "win32com.client.DispatchEx", return_value=application
        ) as dispatch_ex, mock.patch(
            "win32com.client.Dispatch"
        ) as dispatch, mock.patch.object(
            chemdraw_instances, "running", side_effect=[{}, {77: started}]
        ), mock.patch.object(chemdraw_instances, "register"), mock.patch.object(
            chemdraw_instances, "started_by_com", return_value=True
        ):
            acquired, launched = native_renderer._acquire_application()

        self.assertIs(acquired, application)
        self.assertTrue(launched)
        dispatch_ex.assert_called_once_with("ChemDraw_x64.Application")
        dispatch.assert_not_called()

    def test_a_running_chemdraw_is_reported_as_not_launched(self):
        # DispatchEx attaches to the user's multi-use ChemDraw server when one runs, so the
        # instance must not be reported as launched (and therefore never quit).
        application = _Application(_Document())
        environment = {key: value for key, value in os.environ.items() if key != "CHEMDRAW_EXE"}
        with mock.patch.dict(os.environ, environment, clear=True), mock.patch(
            "win32com.client.DispatchEx", return_value=application
        ), mock.patch.object(chemdraw_instances, "running", return_value={}):
            acquired, launched = native_renderer._acquire_application()
        self.assertIs(acquired, application)
        self.assertFalse(launched)

    def test_attached_session_restores_settings_and_never_quits(self):
        application = _Application(_Document())
        environment = {key: value for key, value in os.environ.items() if key != "CHEMDRAW_EXE"}
        with mock.patch.dict(os.environ, environment, clear=True), mock.patch(
            "win32com.client.DispatchEx", return_value=application
        ), mock.patch.object(chemdraw_instances, "running", return_value={}):
            with native_renderer.NativeRenderSession(timeout_seconds=2) as session:
                session.render(self.source, self.root / "attached.png", dpi=600)
                self.assertFalse(session.launched)
        self.assertEqual(application.quit_calls, 0)
        self.assertTrue(application.Visible)
        self.assertTrue(application.Preferences.TransparentPNGs)
        self.assertEqual(application.Preferences.PNGResolution, 72)

    def test_launched_session_restores_preferences_before_quitting(self):
        application = _Application(_Document())
        with mock.patch(
            "cdxml_toolkit.runtime_support.native_renderer._acquire_application",
            return_value=(application, True),
        ):
            native_renderer.render_cdxml(self.source, self.root / "own.png", dpi=600, timeout_seconds=2)
        self.assertEqual(application.quit_calls, 1)
        self.assertTrue(application.Preferences.TransparentPNGs)
        self.assertEqual(application.Preferences.PNGResolution, 72)

    def test_reports_invalid_native_output_with_stable_error_code(self):
        output = self.root / "output.png"
        application = _Application(_Document(invalid=True))

        with mock.patch(
            "cdxml_toolkit.runtime_support.native_renderer._acquire_application",
            return_value=(application, True),
        ):
            with self.assertRaises(native_renderer.NativeRenderError) as raised:
                native_renderer.render_cdxml(self.source, output, timeout_seconds=1)

        self.assertEqual(raised.exception.error_code, "native_output_invalid")

    def test_reused_application_is_not_quit_and_visibility_is_restored(self):
        output = self.root / "output.png"
        document = _Document()
        application = _Application(document)
        application.Visible = True

        with mock.patch(
            "cdxml_toolkit.runtime_support.native_renderer._acquire_application",
            return_value=(application, False),
        ):
            native_renderer.render_cdxml(self.source, output, timeout_seconds=2)

        self.assertEqual(application.quit_calls, 0)
        self.assertTrue(application.Visible)
        self.assertTrue(application.Preferences.TransparentPNGs)
        self.assertEqual(application.Preferences.PNGResolution, 72)

    def test_batch_session_reuses_one_application(self):
        first = self.root / "first.png"
        second = self.root / "second.png"
        document = _Document()
        application = _Application(document)

        with mock.patch(
            "cdxml_toolkit.runtime_support.native_renderer._acquire_application",
            return_value=(application, True),
        ) as acquire:
            with native_renderer.NativeRenderSession(timeout_seconds=2) as session:
                session.render(self.source, first)
                session.render(self.source, second)

        acquire.assert_called_once()
        self.assertEqual(application.quit_calls, 1)
        self.assertTrue(first.is_file())
        self.assertTrue(second.is_file())


class CleanupFailureTests(unittest.TestCase):
    """A ChemDraw that refuses cleanup is reported in the log, never raised over the real result."""

    def test_a_failed_quit_is_logged(self):
        class Application:
            Documents = mock.Mock(Count=0)

            def Quit(self):
                raise RuntimeError("the RPC server is unavailable")

        session = native_renderer.NativeRenderSession()
        session.application, session.launched = Application(), True
        with self.assertLogs(native_renderer.__name__, "WARNING") as logs:
            session._release_application()
        self.assertIsNone(session.application)
        self.assertIn("RuntimeError", logs.output[0])
        self.assertNotIn("RPC server", logs.output[0])  # exception text may carry file content

    def test_failed_restores_on_the_users_chemdraw_are_logged(self):
        class Application:
            @property
            def Preferences(self):
                raise OSError("preferences locked")

            def __setattr__(self, name, value):
                raise OSError("window gone")

        session = native_renderer.NativeRenderSession()
        session.application, session.launched, session.was_visible = Application(), False, True
        session.original_transparent_pngs, session.original_png_resolution = True, 72
        with self.assertLogs(native_renderer.__name__, "WARNING") as logs:
            session._release_application()
        self.assertIsNone(session.application)
        self.assertEqual(len(logs.output), 2)


if __name__ == "__main__":
    unittest.main()
