"""Generate a progressive public-interface inventory for cdxml-toolkit."""

from __future__ import annotations

import argparse
import ast
from collections import defaultdict
import importlib.metadata
import importlib.util
from pathlib import Path
from typing import Any


# The inventory is written to toolkit/docs; this is the Skill's reference folder seen from there.
SKILL_REFERENCES = "../../skill/chemdraw/references/"
RENDER = ("render-layout", "scheme-drawing.md")
RESOLVE = ("chemistry-resolution", "molecules.md")
IMAGE = ("perception-image", "image-visual-review.md")
OFFICE = ("office-chemdraw", "office.md")

# First module name -> (inventory shard, the Skill reference that says when to use the module).
DOMAINS = {
    "scientific": ("scientific-workflows", "scientific-workflows.md"),
    "analysis": ("analysis", "lab-analysis.md"),
    "chemdraw": OFFICE,
    "deterministic_pipeline": IMAGE,
    "image": IMAGE,
    "layout": RENDER,
    "markush": ("markush", "markush.md"),
    "mcp_server": ("tools", "operations.md"),
    "naming": RESOLVE,
    "office": OFFICE,
    "perception": IMAGE,
    "render": RENDER,
    "resolve": RESOLVE,
    "cdxml_builder": RENDER,
    "cdxml_utils": RENDER,
    "coord_normalizer": RENDER,
    "rdkit_utils": RESOLVE,
    "text_formatting": RENDER,
}
# Symbols no Skill reference covers; toolkit/docs/reviewed-exclusions.md says why each group is left out.
EXCLUSIONS = ("reviewed-exclusions", "reviewed-exclusions.md")
INDEX = "public-inventory.md"


def _annotation(node: ast.expr | None) -> str:
    return ast.unparse(node) if node is not None else ""


def _function_signature(node: ast.FunctionDef | ast.AsyncFunctionDef, *, method: bool) -> str:
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(args.defaults)) + list(
        args.defaults
    )
    rendered = []
    for index, (arg, default) in enumerate(zip(positional, defaults)):
        if method and index == 0 and arg.arg in {"self", "cls"}:
            continue
        value = arg.arg
        if arg.annotation is not None:
            value += f": {_annotation(arg.annotation)}"
        if default is not None:
            value += f" = {ast.unparse(default)}"
        rendered.append(value)
        if args.posonlyargs and index + 1 == len(args.posonlyargs):
            rendered.append("/")
    if args.vararg is not None:
        value = f"*{args.vararg.arg}"
        if args.vararg.annotation is not None:
            value += f": {_annotation(args.vararg.annotation)}"
        rendered.append(value)
    elif args.kwonlyargs:
        rendered.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        value = arg.arg
        if arg.annotation is not None:
            value += f": {_annotation(arg.annotation)}"
        if default is not None:
            value += f" = {ast.unparse(default)}"
        rendered.append(value)
    if args.kwarg is not None:
        value = f"**{args.kwarg.arg}"
        if args.kwarg.annotation is not None:
            value += f": {_annotation(args.kwarg.annotation)}"
        rendered.append(value)
    result = f"{node.name}({', '.join(rendered)})"
    if node.returns is not None:
        result += f" -> {_annotation(node.returns)}"
    return result


def _summary(node: ast.AST) -> str:
    doc = ast.get_docstring(node) or "No public docstring in the audited version."
    paragraph = doc.strip().split("\n\n", 1)[0]
    return " ".join(line.strip() for line in paragraph.splitlines())


def _module_name(root: Path, path: Path) -> str:
    relative = path.relative_to(root).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) or root.name


def scan_package(package_root: Path) -> list[dict[str, Any]]:
    """Return every top-level public function/class and public class method."""
    package_root = Path(package_root).resolve()
    symbols: list[dict[str, Any]] = []
    for path in sorted(package_root.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise RuntimeError(f"Could not audit Python module {path}: {exc}") from exc
        module = _module_name(package_root, path)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("_") or node.name == "main":
                    continue
                symbols.append(
                    {
                        "module": module,
                        "qualified_name": node.name,
                        "kind": "async function" if isinstance(node, ast.AsyncFunctionDef) else "function",
                        "signature": _function_signature(node, method=False),
                        "summary": _summary(node),
                        "line": node.lineno,
                    }
                )
            elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                symbols.append(
                    {
                        "module": module,
                        "qualified_name": node.name,
                        "kind": "class",
                        "signature": node.name,
                        "summary": _summary(node),
                        "line": node.lineno,
                    }
                )
                for child in node.body:
                    if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    if child.name.startswith("_") or child.name == "main":
                        continue
                    is_property = any(
                        isinstance(decorator, ast.Name) and decorator.id == "property"
                        for decorator in child.decorator_list
                    )
                    symbols.append(
                        {
                            "module": module,
                            "qualified_name": f"{node.name}.{child.name}",
                            "kind": "property" if is_property else "method",
                            "signature": (
                                f"{node.name}.{child.name}"
                                if is_property
                                else f"{node.name}.{_function_signature(child, method=True)}"
                            ),
                            "summary": _summary(child),
                            "line": child.lineno,
                        }
                    )
    return sorted(symbols, key=lambda item: (item["module"], item["qualified_name"].lower()))


def _domain(module: str) -> tuple[str, str]:
    return DOMAINS.get(module.split(".", 1)[0], EXCLUSIONS)


def _reference_for_module(module: str) -> str:
    return _domain(module)[1]


def _guide_link(reference: str, depth: int) -> str:
    """A link to a curated guide from the index (depth 0) or from a shard (depth 1)."""
    target = reference if reference == EXCLUSIONS[1] else SKILL_REFERENCES + reference
    return f"[{reference}]({'../' * depth}{target})"


def render_inventory(version: str, symbols: list[dict[str, Any]]) -> str:
    """Render a generated Markdown inventory grouped by module."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for symbol in symbols:
        grouped[symbol["module"]].append(symbol)
    function_count = sum(item["kind"] in {"function", "async function"} for item in symbols)
    class_count = sum(item["kind"] == "class" for item in symbols)
    method_count = sum(item["kind"] == "method" for item in symbols)
    lines = [
        f"# cdxml-toolkit {version} Public Symbol Inventory",
        "",
        "> Generated by `skill/chemdraw/scripts/audit_toolkit_interfaces.py`. Do not hand-edit.",
        "> This is a discovery index, not a recommendation to call every symbol directly.",
        "",
        "## Scope",
        "",
        f"- Top-level public functions: {function_count}",
        f"- Public classes: {class_count}",
        f"- Public class methods: {method_count}",
        f"- Total listed symbols: {len(symbols)}",
        "- Private underscore-prefixed symbols and CLI `main` functions are omitted.",
        "",
        "Curated guidance names a page of the Skill's `references/` folder. Use this file only to look a symbol up.",
        "",
    ]
    for module in sorted(grouped):
        lines.extend([f"## `{module}`", "", f"Curated guidance: `{_reference_for_module(module)}`", ""])
        for symbol in grouped[module]:
            summary = symbol["summary"] or "No public docstring in the audited version."
            lines.append(
                f"- **{symbol['kind']}**, line {symbol['line']}: "
                f"`{symbol['signature']}` - {summary}"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_inventory_shards(
    version: str, symbols: list[dict[str, Any]]
) -> tuple[str, dict[str, str]]:
    """Render a compact index plus one shard per domain."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for symbol in symbols:
        grouped[_domain(symbol["module"])].append(symbol)
    shards: dict[str, str] = {}
    index_lines = [
        f"# cdxml-toolkit {version} Public Inventory Index",
        "",
        "> Generated by `skill/chemdraw/scripts/audit_toolkit_interfaces.py` (`cdx.py sync`). Do not hand-edit.",
        "> For maintainers: open one shard or search by symbol. The Skill does not ship these pages.",
        "",
        f"Total audited public symbols: **{len(symbols)}**.",
        "",
        "| Domain shard | Symbols | Curated guidance |",
        "| --- | ---: | --- |",
    ]
    for slug, reference in sorted(grouped):
        shard_name = f"{slug}.md"
        domain_symbols = grouped[slug, reference]
        index_lines.append(
            f"| [inventory/{shard_name}](inventory/{shard_name}) | "
            f"{len(domain_symbols)} | {_guide_link(reference, 0)} |"
        )
        by_module: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for symbol in domain_symbols:
            by_module[symbol["module"]].append(symbol)
        lines = [
            f"# {slug.replace('-', ' ').title()} Public Symbols",
            "",
            f"> Generated from cdxml-toolkit {version}. Curated guidance: {_guide_link(reference, 1)}.",
            "",
        ]
        for module in sorted(by_module):
            lines.extend([f"## `{module}`", ""])
            for symbol in by_module[module]:
                lines.append(
                    f"- **{symbol['kind']}**, line {symbol['line']}: "
                    f"`{symbol['signature']}` - {symbol['summary']}"
                )
            lines.append("")
        shards[shard_name] = "\n".join(lines).rstrip() + "\n"
    return "\n".join(index_lines).rstrip() + "\n", shards


def _default_package_root() -> Path:
    spec = importlib.util.find_spec("cdxml_toolkit")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("cdxml_toolkit is not installed")
    return Path(next(iter(spec.submodule_search_locations)))


def targets(output_dir: Path, index: str, shards: dict[str, str]) -> dict[Path, str]:
    """Every file this script owns under the output folder (toolkit/docs): the index and its shards."""
    return {output_dir / INDEX: index,
            **{output_dir / "inventory" / name: text for name, text in shards.items()}}


def stale_shards(output_dir: Path, shards: dict[str, str]) -> list[Path]:
    """Shards left in the inventory folder that the toolkit no longer produces."""
    return sorted(path for path in (output_dir / "inventory").glob("*.md") if path.name not in shards)


def drift(output_dir: Path, index: str, shards: dict[str, str]) -> list[Path]:
    """Generated pages that are missing or differ from the toolkit, and shards that are left over."""
    changed = [path for path, text in targets(output_dir, index, shards).items()
               if not path.is_file() or path.read_bytes().decode("utf-8").replace("\r\n", "\n") != text]
    return changed + stale_shards(output_dir, shards)


def write(output_dir: Path, index: str, shards: dict[str, str]) -> list[Path]:
    for path in stale_shards(output_dir, shards):
        path.unlink()
    files = targets(output_dir, index, shards)
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return list(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None, help="write the whole inventory as one file")
    parser.add_argument("--output-dir", type=Path, default=None,
                        help=f"write {INDEX} and inventory/*.md here (toolkit/docs in the repository)")
    parser.add_argument("--version", default=None)
    parser.add_argument("--check", action="store_true",
                        help="with --output-dir: report generated pages that differ, write nothing, exit 1 on drift")
    args = parser.parse_args()
    package_root = args.package_root or _default_package_root()
    if args.version:
        version = args.version
    else:
        from cdxml_toolkit import __version__ as version
    if not args.output and not args.output_dir:
        parser.error("one of --output or --output-dir is required")
    if args.check and not args.output_dir:
        parser.error("--check needs --output-dir")
    symbols = scan_package(package_root)
    if args.output_dir:
        output_dir = args.output_dir.resolve()
        index, shards = render_inventory_shards(version, symbols)
        if args.check:
            changed = drift(output_dir, index, shards)
            for path in changed:
                print(f"out of date: {path.relative_to(output_dir).as_posix()}")
            if changed:
                print("Regenerate with: python skill/chemdraw/scripts/cdx.py sync")
            return 1 if changed else 0
        print(f"Wrote {len(write(output_dir, index, shards))} inventory files ({len(shards)} domain shards)")
    if args.output:
        inventory = render_inventory(version, symbols)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(inventory, encoding="utf-8", newline="\n")
        print(f"Wrote {args.output} ({len(inventory)} characters)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
