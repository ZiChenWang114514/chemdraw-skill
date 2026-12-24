"""Package names that are imported on first use, so importing a package does not load all of it."""

from __future__ import annotations

from importlib import import_module
import sys


def lazy_exports(package: str, names: dict[str, str]):
    """The ``__getattr__`` and ``__dir__`` of ``package`` for ``names``, each mapped to its submodule."""

    def __getattr__(name):
        if f".{name}" in names.values():  # a submodule used as an attribute: package.submodule.function
            return import_module(f".{name}", package)
        if name not in names:
            raise AttributeError(f"module {package!r} has no attribute {name!r}")
        value = getattr(import_module(names[name], package), name)
        setattr(sys.modules[package], name, value)
        return value

    def __dir__():
        return sorted({*vars(sys.modules[package]), *names})

    return __getattr__, __dir__
