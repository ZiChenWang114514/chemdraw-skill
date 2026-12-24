"""Layering checks, read from source with ast (nothing is imported).

KNOWN_UPWARD_IMPORTS lists the imports from lower packages into
mcp_runtime that still exist. The list may only shrink: a new upward
import fails the test, and a fixed one must be deleted from the list.
"""

import ast
import importlib.util
from pathlib import Path
import re

PKG = Path(__file__).resolve().parents[1] / "cdxml_toolkit"
KNOWN_UPWARD_IMPORTS = {
    ("cdxml_toolkit.catalog.chemscript", "chemscript_sdk"),
    ("cdxml_toolkit.catalog.chemscript", "chemscript_sdk_runtime"),
    ("cdxml_toolkit.catalog.classify", "com_call"),
    ("cdxml_toolkit.catalog.recipes", "chemscript_sdk"),
    ("cdxml_toolkit.catalog.recipes", "com_call"),
    ("cdxml_toolkit.chemdraw.stoichiometry_grid", "official_overrides"),
    ("cdxml_toolkit.doctor", "runtime_diagnostics"),
    ("cdxml_toolkit.engines.ocsr", "decimer_api"),
    ("cdxml_toolkit.engines.reactions", "report_tools"),
    ("cdxml_toolkit.publication.layout", "figure_tools"),
    ("cdxml_toolkit.publication.update", "figure_tools"),
    ("cdxml_toolkit.scientific.__main__", "figure_tools"),
    ("cdxml_toolkit.scientific.mechanism", "figure_tools"),
}

# Tried only when the file runs as a script instead of as part of the package.
SCRIPT_IMPORTS = {"mass_resolver"}


def _edges(path):
    """Yield the mcp_runtime modules that one file imports."""
    parts = list(path.relative_to(PKG.parent).with_suffix("").parts)
    package = parts[:-1]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for n in (a.name.split(".") for a in node.names):
                if n[:2] == ["cdxml_toolkit", "mcp_runtime"]:
                    yield n[2] if len(n) > 2 else "(package)"
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            target = base + (node.module.split(".") if node.module else [])
            if target[:2] != ["cdxml_toolkit", "mcp_runtime"]:
                continue
            if len(target) > 2:
                yield target[2]
            else:
                for alias in node.names:
                    yield alias.name


def _edge_set(top_packages, exclude=()):
    found = set()
    for path in PKG.rglob("*.py"):
        top = path.relative_to(PKG).parts[0]
        if top in exclude or (top_packages and top not in top_packages):
            continue
        found.update((".".join(path.relative_to(PKG.parent).with_suffix("").parts), m) for m in _edges(path))
    return found


def _own_imports(path):
    """(line, module, names) of each import of another file of the package."""
    package = path.relative_to(PKG.parent).with_suffix("").parts[:-1]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name, []) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = list(package[: len(package) - node.level + 1]) if node.level else []
            yield (node.lineno, ".".join(base + ([node.module] if node.module else [])),
                   [alias.name for alias in node.names])


def test_imports_inside_functions_name_things_that_exist():
    """An import in a function under try/except fails silently, and the feature behind it is lost."""
    siblings = {path.stem for path in PKG.rglob("*.py")}
    names, problems = {}, []

    def source(module):
        base = PKG.parent.joinpath(*module.split("."))
        return next((p for p in (base.with_suffix(".py"), base / "__init__.py") if p.is_file()), None)

    for path in sorted(PKG.rglob("*.py")):
        where = path.relative_to(PKG).as_posix()
        for line, module, wanted in _own_imports(path):
            if not module.startswith("cdxml_toolkit"):
                # `import cdxml_utils` works only in a script started from that folder.
                if module in siblings and module not in SCRIPT_IMPORTS and importlib.util.find_spec(module) is None:
                    problems.append(f"{where}:{line} {module}")
                continue
            file = source(module)
            if file is None:
                if not PKG.parent.joinpath(*module.split(".")).is_dir():
                    problems.append(f"{where}:{line} {module}")
                continue
            if file not in names:
                names[file] = set(re.findall(r"\w+", file.read_text(encoding="utf-8")))
            problems += [f"{where}:{line} {module}.{name}" for name in wanted
                         if name != "*" and name not in names[file] and source(f"{module}.{name}") is None]
    assert problems == []


def test_runtime_support_imports_nothing_from_mcp_runtime():
    assert _edge_set({"runtime_support"}) == set()


def test_upward_imports_match_the_ratchet():
    assert _edge_set(None, exclude={"mcp_runtime"}) == KNOWN_UPWARD_IMPORTS


def test_the_legacy_pipeline_is_reached_from_one_place():
    """New code does not import deterministic_pipeline.legacy; the one tool that runs it stays the only door."""
    package = Path(__file__).resolve().parents[1] / "cdxml_toolkit"
    legacy = package / "deterministic_pipeline" / "legacy"
    users = sorted(
        path.relative_to(package).as_posix() for path in package.rglob("*.py")
        if legacy not in path.parents and "deterministic_pipeline.legacy" in path.read_text(encoding="utf-8"))
    assert users == ["mcp_runtime/extended_tools.py"]

