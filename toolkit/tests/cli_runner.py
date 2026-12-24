"""Run ``python -m MODULE ...`` inside the test process, which saves importing RDKit once per call."""

import contextlib
import io
import os
import runpy
import subprocess
import sys
import traceback
import warnings
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_module(module, *args):
    """What the command prints and its exit code, as subprocess.run reports them."""
    out, err = io.StringIO(), io.StringIO()
    code, folder = 0, os.getcwd()
    os.chdir(PROJECT_ROOT)
    try:
        with mock.patch.object(sys, "argv", [module, *map(str, args)]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*found in sys.modules.*", category=RuntimeWarning)
            try:
                runpy.run_module(module, run_name="__main__")
            except SystemExit as stop:
                if isinstance(stop.code, str):
                    print(stop.code, file=sys.stderr)
                code = stop.code if isinstance(stop.code, int) else int(stop.code is not None)
            except Exception:
                traceback.print_exc()
                code = 1
    finally:
        os.chdir(folder)
    return subprocess.CompletedProcess([module, *args], code, out.getvalue(), err.getvalue())
