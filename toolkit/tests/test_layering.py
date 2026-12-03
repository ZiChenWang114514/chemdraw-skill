"""Layering checks, read from source with ast (nothing is imported).

KNOWN_UPWARD_IMPORTS lists the imports from lower packages into
mcp_runtime that still exist. The list may only shrink: a new upward
import fails the test, and a fixed one must be deleted from the list.
"""

import ast
from pathlib import Path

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

