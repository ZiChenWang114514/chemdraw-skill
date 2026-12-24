"""Package names that are imported on first use, so importing a package does not load all of it."""

from __future__ import annotations

from importlib import import_module
import sys


def lazy_exports(package: str, names: dict[str, str]):
    """The ``__getattr__`` and ``__dir__`` of ``package`` for ``names``, each mapped to its submodule."""

    def __getattr__(name):
        module = names.get(name)
        if module is None:
            raise AttributeError(f"module {package!r} has no attribute {name!r}")
        value = getattr(import_module(module, package), name)
        setattr(sys.modules[package], name, value)
        return value

    def __dir__():
        return sorted({*vars(sys.modules[package]), *names})

    return __getattr__, __dir__
