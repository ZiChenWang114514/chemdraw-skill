"""A missing CDX backend names a command that installs it (pycdxml is not on PyPI)."""

from __future__ import annotations

import pytest

from cdxml_toolkit.chemdraw import cdx_converter


@pytest.mark.parametrize("method", ["auto", "pycdxml"])
def test_missing_pycdxml_names_an_install_command_that_works(method):
    with pytest.raises(RuntimeError) as error:
        cdx_converter._pick_backend(method, {name: None for name in ("com", "applescript", "pycdxml", "obabel")})
    assert cdx_converter.PYCDXML_INSTALL in str(error.value)
    assert "git+https://github.com/kienerj/pycdxml" in cdx_converter.PYCDXML_INSTALL
