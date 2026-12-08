"""Validate the repository without importing proprietary/runtime dependencies."""

from __future__ import annotations

import ast
from pathlib import Path
import re
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skill" / "chemdraw"
# Folders that hold caches, local state or build output, not source.
NOT_SOURCE = {"__pycache__", ".git", ".local", ".pytest_cache", ".ruff_cache", "node_modules", "build", "dist"}


def validate_python_syntax() -> list[str]:
    errors: list[str] = []
    for path in ROOT.rglob("*.py"):
        if NOT_SOURCE.intersection(path.relative_to(ROOT).parts):
            continue
        try:
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        except (SyntaxError, UnicodeError) as exc:
            errors.append(f"{path.relative_to(ROOT).as_posix()}: {exc}")
    return errors


def validate_skill_metadata() -> list[str]:
    errors: list[str] = []
    skill_text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = re.match(r"\A---\n(.*?)\n---\n", skill_text, flags=re.DOTALL)
    if not frontmatter:
        errors.append("skill/chemdraw/SKILL.md: missing YAML frontmatter")
    else:
        keys = [
            line.split(":", 1)[0].strip()
            for line in frontmatter.group(1).splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if keys != ["name", "description"]:
            errors.append(f"skill/chemdraw/SKILL.md: expected name/description keys, got {keys}")
        if not re.search(r"^name:\s*chemdraw\s*$", frontmatter.group(1), flags=re.MULTILINE):
            errors.append("skill/chemdraw/SKILL.md: name must be chemdraw")

    if "scripts/cdx.py" not in skill_text:
        errors.append("skill/chemdraw/SKILL.md: missing scripts/cdx.py")
    for anchor in ("core-rules", "route-by-intent"):  # a section is found by its anchor (docs/markdown-style.md)
        if not re.search(rf'^## <a id="{anchor}"></a>', skill_text, flags=re.MULTILINE):
            errors.append(f"skill/chemdraw/SKILL.md: missing section #{anchor}")
    return errors


def run_distribution_tests() -> bool:
    sys.dont_write_bytecode = True
    suite = unittest.defaultTestLoader.discover(
        str(ROOT / "tests"), pattern="test_*.py", top_level_dir=str(ROOT)
    )
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


def main(argv: list[str] | None = None) -> int:
    # --checks-only: syntax and metadata; scripts/ci_local.py runs each test file on its own.
    checks_only = "--checks-only" in (sys.argv[1:] if argv is None else argv)
    errors = [*validate_python_syntax(), *validate_skill_metadata()]
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    tests_ok = checks_only or run_distribution_tests()
    if errors or not tests_ok:
        return 1
    print("Distribution validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
