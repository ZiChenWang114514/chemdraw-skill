"""Repository rules that used to be prose in AGENTS.md, checked instead (standard library only)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
STDLIB_CLAIM = re.compile(r"standard[- ]library only|only the standard library", re.I)
# Scripts that must start on a bare Python before any runtime exists, whatever their docstring says.
ALWAYS_STDLIB = {"skill/chemdraw/scripts/cdx.py", "scripts/install.py", "scripts/validate_distribution.py"}


def tracked(pattern: str) -> list[str]:
    done = subprocess.run(["git", "ls-files", pattern], cwd=ROOT, capture_output=True, text=True)
    if done.returncode == 0 and done.stdout.strip():
        return done.stdout.split()
    return [p.relative_to(ROOT).as_posix() for p in ROOT.rglob(pattern) if ".git" not in p.parts]


def module_level_imports(tree: ast.Module) -> list[str]:
    """Absolute imports that run when the module loads (not those inside functions or classes)."""
    names: list[str] = []
    stack: list[ast.AST] = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Import):
            names += [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names.append(node.module.split(".")[0])
        elif isinstance(node, (ast.If, ast.Try, ast.With)):
            for field in ("body", "orelse", "finalbody", "handlers"):
                stack += getattr(node, field, [])
        elif isinstance(node, ast.ExceptHandler):
            stack += node.body
    return names


def without_encoding(tree: ast.Module) -> list[int]:
    """Lines that read or write text in the encoding of the computer (cp949, gbk, ...)."""
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
        given = {keyword.arg for keyword in node.keywords}
        if {"encoding", "errors", None} & given:
            continue
        if name == "open" and isinstance(node.func, ast.Name):
            mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
            text = len(node.args) < 4 and "'b" not in (dump := ast.dump(mode) if mode else "") and "b'" not in dump
        else:
            text = name == "read_text" and not node.args or name == "write_text" and len(node.args) < 2 \
                or name in ("run", "Popen", "check_output") and bool({"text", "universal_newlines"} & given)
        if text:
            lines.append(node.lineno)
    return lines


class TextEncoding(unittest.TestCase):
    def test_no_file_or_program_output_is_read_in_the_encoding_of_the_computer(self) -> None:
        problems = [
            f"{rel}:{line}" for rel in tracked("*.py") if "/tests/" not in f"/{rel}" and "/dev/" not in rel
            for line in without_encoding(ast.parse((ROOT / rel).read_text(encoding="utf-8-sig"), filename=rel))]
        self.assertEqual(problems, [], "say encoding='utf-8', or errors='replace' for a program that decides itself")

    def test_the_rule_sees_each_form(self) -> None:
        source = ("open(p)\nopen(p, 'w')\nopen(p, 'rb')\nopen(p, encoding='utf-8')\np.read_text()\n"
                  "p.write_text(s)\np.write_text(s, 'utf-8')\nsubprocess.run(c, text=True)\nsubprocess.run(c)\n")
        self.assertEqual(sorted(without_encoding(ast.parse(source))), [1, 2, 5, 6, 8])


class StandardLibraryOnly(unittest.TestCase):
    @unittest.skipUnless(hasattr(sys, "stdlib_module_names"), "needs Python 3.10+")
    def test_scripts_that_promise_the_standard_library_import_nothing_else(self) -> None:
        allowed = set(sys.stdlib_module_names) | {"__future__"}
        checked, problems = set(), []
        for rel in tracked("*.py"):
            tree = ast.parse((ROOT / rel).read_text(encoding="utf-8-sig"), filename=rel)
            if rel not in ALWAYS_STDLIB and not STDLIB_CLAIM.search(ast.get_docstring(tree) or ""):
                continue
            checked.add(rel)
            siblings = {p.stem for p in (ROOT / rel).parent.glob("*.py")}  # checked by this same test
            extra = sorted(set(module_level_imports(tree)) - allowed - siblings)
            if extra:
                problems.append(f"{rel}: {', '.join(extra)}")
        self.assertTrue(ALWAYS_STDLIB <= checked)
        self.assertEqual(problems, [], "move these imports into the functions that need the runtime")

    def test_the_import_scan_ignores_imports_inside_functions(self) -> None:
        tree = ast.parse("import os\ntry:\n    import json\nexcept ImportError:\n    pass\n"
                         "def f():\n    import rdkit\n")
        self.assertEqual(sorted(module_level_imports(tree)), ["json", "os"])


class Versions(unittest.TestCase):
    def test_package_init_and_runtime_pin_name_one_version(self) -> None:
        pyproject = (ROOT / "toolkit" / "pyproject.toml").read_text(encoding="utf-8")
        init = (ROOT / "toolkit" / "cdxml_toolkit" / "__init__.py").read_text(encoding="utf-8")
        runtime = json.loads((ROOT / "skill" / "chemdraw" / "runtime.json").read_text(encoding="utf-8"))
        versions = {
            "toolkit/pyproject.toml": re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M).group(1),
            "cdxml_toolkit/__init__.py": re.search(r'^__version__\s*=\s*"([^"]+)"', init, re.M).group(1),
            "skill/chemdraw/runtime.json": runtime["toolkit_version"],
        }
        self.assertEqual(len(set(versions.values())), 1, versions)


class PublicNames(unittest.TestCase):
    snapshot = json.loads((ROOT / "tests" / "public_names.json").read_text(encoding="utf-8"))

    def test_no_public_mcp_tool_disappears(self) -> None:
        schema = json.loads((ROOT / "toolkit" / "docs" / "mcp-schema.json").read_text(encoding="utf-8"))
        current = {tool["name"] for tool in schema["tools"]}
        self.assertEqual(sorted(set(self.snapshot["mcp_tools"]) - current), [])
        self.assertEqual(schema["distribution"], self.snapshot["distribution"])

    def test_no_cdx_command_disappears(self) -> None:
        source = (ROOT / "skill" / "chemdraw" / "scripts" / "cdx.py").read_text(encoding="utf-8")
        current = set(re.findall(r"sub\.add_parser\(\s*'([a-z0-9-]+)'", source))
        self.assertEqual(sorted(set(self.snapshot["cdx_commands"]) - current), [])

    def test_package_distribution_and_com_mutex_names_are_kept(self) -> None:
        pyproject = (ROOT / "toolkit" / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, rf'(?m)^name\s*=\s*"{re.escape(self.snapshot["distribution"])}"')
        self.assertTrue((ROOT / "toolkit" / self.snapshot["import_package"] / "__init__.py").is_file())
        lock = (ROOT / "toolkit" / "cdxml_toolkit" / "runtime_support" / "resource_lock.py").read_text(encoding="utf-8")
        self.assertIn(f'CHEMDRAW_COM_MUTEX = r"{self.snapshot["com_mutex"]}"', lock)


class DocumentedNames(unittest.TestCase):
    ENV = re.compile(r"\b((?:CHEMDRAW|DECIMER|CHEMSCRIPT|CDXML)_[A-Z0-9_]*[A-Z0-9])\b")

    def test_every_documented_environment_variable_exists_in_code(self) -> None:
        code = "\n".join((ROOT / rel).read_text(encoding="utf-8", errors="replace")
                         for pattern in ("*.py", "*.ps1", "*.js", "*.yml")
                         for rel in tracked(pattern) if not rel.startswith("tests/"))
        known = set(self.ENV.findall(code))
        stale = sorted({f"{rel}: {name}" for rel in tracked("*.md") if not rel.startswith("showcase/")
                        for name in self.ENV.findall((ROOT / rel).read_text(encoding="utf-8"))
                        if name not in known})
        self.assertEqual(stale, [], "documented variables that no code reads")


class InstallTargets(unittest.TestCase):
    def test_agent_integration_table_matches_the_installer(self) -> None:
        tree = ast.parse((ROOT / "skill" / "chemdraw" / "scripts" / "agent_folders.py").read_text(encoding="utf-8"))
        folders: dict[str, tuple[str, str]] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in {"AGENTS", "AGENT_ALIASES"}
                                                    for t in node.targets):
                folders.update(ast.literal_eval(node.value))
        page = (ROOT / "skill" / "chemdraw" / "references" / "agent-integration.md").read_text(encoding="utf-8")
        table = {name: (user.rstrip("/"), project.rstrip("/")) for name, user, project in
                 re.findall(r"^\| `([a-z0-9-]+)` \| `~/([^`]+)` \| `([^`]+)` \|", page, re.M)}
        self.assertEqual(sorted(table), sorted(folders), "every --agent value has one row, and only those")
        wrong = {name: (table[name], want) for name, want in folders.items() if table.get(name) != want}
        self.assertEqual(wrong, {})


if __name__ == "__main__":
    unittest.main()
