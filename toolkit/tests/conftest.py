"""Shared pytest fixtures for chem-tools test suite."""

import os
import site
import socket
import sys
import tempfile

import pytest

# ---------------------------------------------------------------------------
# The user's own folders hold the PubChem cache, the logs of failed tool calls and
# the list of ChemDraw processes the installed toolkit started. Tests, and the
# workers they start, use an empty folder instead: a cached answer must not decide
# a test, and a test must not leave files there. Set before the toolkit is imported.
# ---------------------------------------------------------------------------
_private_data = tempfile.TemporaryDirectory(prefix="chemdraw-skill-tests-", ignore_cleanup_errors=True)
os.environ.update(dict.fromkeys(("LOCALAPPDATA", "XDG_DATA_HOME"), _private_data.name))
if os.name == "posix" and os.environ.get("CDXML_LIVE_CHEMDRAW") != "1":
    # On a Mac the logs, the lock and the list of processes are under ~/Library.
    os.environ["PYTHONUSERBASE"] = site.getuserbase()  # packages of a --user installation stay importable
    os.environ["HOME"] = _private_data.name

# Tests that fake a download or a PubChem answer need the network policy a fresh installation has.
# The real network stays closed to every test without the ``network`` mark (see below).
USER_IS_OFFLINE = os.environ.pop("CHEMDRAW_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------------------
# On macOS the ChemScript-compatible backend drives the user's real ChemDraw,
# restarting it for every name it rejects, and ChemScript-marked suites ran
# for over an hour. Tests see a Mac without ChemDraw unless the run opts in
# with CDXML_LIVE_CHEMDRAW=1: ChemDraw is not found and the toolkit cannot run
# `open` or `osascript`. Tests that fake ChemDraw patch those calls themselves.
# ---------------------------------------------------------------------------
if sys.platform == "darwin" and os.environ.get("CDXML_LIVE_CHEMDRAW") != "1":
    import subprocess as _subprocess
    import types as _types

    from cdxml_toolkit.chemdraw import mac_automation as _mac

    def _no_live_applications(args, *pargs, **kwargs):
        if args and args[0] in ("open", "osascript"):
            raise FileNotFoundError("live ChemDraw is disabled in tests; set CDXML_LIVE_CHEMDRAW=1")
        return _subprocess.run(args, *pargs, **kwargs)

    # A private copy of subprocess, so tests that patch mac_automation.subprocess.run
    # still replace the guarded run and the rest of the process keeps the real one.
    _guarded = _types.ModuleType("subprocess")
    _guarded.__dict__.update(vars(_subprocess))
    _guarded.run = _no_live_applications
    _mac.subprocess = _guarded
    # Tests of the lookup itself call the real one; its subprocess calls stay guarded.
    _mac.unguarded_find_application = _mac.find_application
    _mac.find_application = lambda *_args, **_kwargs: None


# ---------------------------------------------------------------------------
# On Windows every COM entry point goes through chemdraw.progid, and a test that
# reaches it starts a windowless ChemDraw.exe that outlives the run. Tests see a
# host whose ChemDraw does not answer unless the run opts in with
# CDXML_LIVE_CHEMDRAW=1. Tests that fake ChemDraw patch progid themselves.
# ---------------------------------------------------------------------------
if sys.platform == "win32" and os.environ.get("CDXML_LIVE_CHEMDRAW") != "1":
    import types as _types
    from unittest import mock as _mock

    from cdxml_toolkit.chemdraw import progid as _progid

    def _no_live_chemdraw(*_args, **_kwargs):
        raise OSError("live ChemDraw is disabled in tests; set CDXML_LIVE_CHEMDRAW=1")

    def _faked_client_only():
        """The COM client with only the calls a test replaced; the real ones do not answer."""
        client = _progid.unguarded_client()
        if getattr(client, "__name__", "") != "win32com.client":
            return client  # a stand-in module a test installed
        return _types.SimpleNamespace(**{
            name: getattr(client, name) if isinstance(getattr(client, name), _mock.Mock) else _no_live_chemdraw
            for name in ("Dispatch", "DispatchEx", "GetActiveObject")})

    _progid.unguarded_client = _progid._client
    _progid._client = _faked_client_only


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    """A test may talk to this computer only; one marked ``network`` runs unless the user works offline."""
    if request.node.get_closest_marker("network"):
        if USER_IS_OFFLINE:
            pytest.skip("CHEMDRAW_OFFLINE is set")
        return
    look_up = socket.getaddrinfo

    def local_only(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name in (None, "", "localhost", "::1") or name.startswith("127."):
            return look_up(host, *args, **kwargs)
        raise socket.gaierror(f"{name}: tests have no network; mark the test with pytest.mark.network")

    monkeypatch.setattr(socket, "getaddrinfo", local_only)


@pytest.fixture(autouse=True)
def _no_installed_mappers(monkeypatch, tmp_path_factory):
    """Atom mapping stays on the built-in method unless a test points at a mapper home.

    A machine that installed LocalMapper or RXNMapper would otherwise change what the
    default ``auto`` method returns.
    """
    monkeypatch.setenv("CHEMDRAW_MAPPER_HOME", str(tmp_path_factory.getbasetemp() / "no-mappers"))


@pytest.fixture(autouse=True)
def _no_installed_engines(request, monkeypatch, tmp_path_factory):
    """OCSR, retrosynthesis and NMR engines are absent unless a test builds one in an empty home."""
    if request.node.get_closest_marker("engine_live"):
        return  # live tests use the engines the user installed
    monkeypatch.setenv("CHEMDRAW_ENGINE_HOME", str(tmp_path_factory.getbasetemp() / "no-engines"))


@pytest.fixture(autouse=True)
def _no_resident_engine_daemons(monkeypatch):
    """Engine calls stay one-shot unless a test turns ``CHEMDRAW_ACCEL`` on itself."""
    monkeypatch.setenv("CHEMDRAW_ACCEL", "off")
