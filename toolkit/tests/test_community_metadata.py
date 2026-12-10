"""Community distribution metadata checks."""

from __future__ import annotations

from pathlib import Path
import re
import tomllib

import cdxml_toolkit


ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def _project_value(name: str) -> str:
    match = re.search(rf'^{re.escape(name)}\s*=\s*"([^"]+)"$', PYPROJECT, re.MULTILINE)
    assert match is not None, f"Missing project value: {name}"
    return match.group(1)


def test_distribution_uses_community_name() -> None:
    assert _project_value("name") == "cdxml-toolkit-community"


def test_runtime_and_distribution_versions_match() -> None:
    assert cdxml_toolkit.__version__ == _project_value("version")


def test_wheel_project_urls_point_to_the_active_repository_and_issue_tracker() -> None:
    urls = tomllib.loads(PYPROJECT)["project"]["urls"]
    repository = "https://github.com/ZiChenWang114514/chemdraw-skill"
    assert urls["Homepage"] == repository
    assert urls["Repository"] == repository
    assert urls["Issues"] == f"{repository}/issues"
    assert urls["Upstream"] == "https://github.com/leehiufung911/cdxml-toolkit"
    assert urls["Documentation"] == "https://zichenwang114514.github.io/chemdraw-skill/en/"


def test_index_metadata_names_the_file_format_and_every_supported_system() -> None:
    project = tomllib.loads(PYPROJECT)["project"]
    assert {"cdxml", "chemdraw", "mcp"} <= set(project["keywords"])
    # Editable CDXML work runs on Windows, macOS and Linux (README.md requirements table).
    systems = {c for c in project["classifiers"] if c.startswith("Operating System ::")}
    assert systems == {"Operating System :: Microsoft :: Windows", "Operating System :: MacOS",
                       "Operating System :: POSIX :: Linux"}


def _extras_reached(name: str, extras: dict[str, list[str]]) -> set[str]:
    """The extras an extra pulls in through `cdxml-toolkit-community[a,b]` requirements, itself included."""
    reached = {name}
    for requirement in extras[name]:
        match = re.fullmatch(r"cdxml-toolkit-community\[([a-z,]+)\]", requirement)
        for inner in match.group(1).split(",") if match else ():
            reached |= _extras_reached(inner, extras)
    return reached


def test_all_extra_reaches_every_runtime_extra_and_no_requirement_is_written_twice() -> None:
    project = tomllib.loads(PYPROJECT)["project"]
    extras = project["optional-dependencies"]
    # An extra carrying a direct URL dependency (the opt-in `cdx`
    # extra's pinned pycdxml) cannot ride in `all`: package indexes
    # reject direct URLs, so `all` must reach every other runtime
    # extra and leave URL extras to explicit opt-in.
    url_extras = {name for name, reqs in extras.items()
                  if any(" @ " in r for r in reqs)}
    assert _extras_reached("all", extras) == set(extras) - {"dev"} - url_extras
    for name in extras:
        if name == "dev":
            continue
        direct = [r for r in extras[name] if not r.startswith("cdxml-toolkit-community[")]
        inherited = [r for inner in _extras_reached(name, extras) - {name} for r in extras[inner]]
        assert not set(direct) & (set(inherited) | set(project["dependencies"])), name


def test_core_declares_what_the_package_imports_at_module_level() -> None:
    names = {re.split(r"[<>=;\[ ]", requirement, maxsplit=1)[0].lower() for requirement in
             tomllib.loads(PYPROJECT)["project"]["dependencies"]}
    assert "numpy" in names  # imported at the top of markush, scientific and vision modules
    assert "tomlkit" not in names  # nothing in the package imports it


def test_every_data_file_in_the_package_is_declared_as_package_data() -> None:
    """A page, script or table the code reads at run time is missing from the wheel unless it is listed."""
    from fnmatch import fnmatch

    declared = tomllib.loads(PYPROJECT)["tool"]["setuptools"]["package-data"]
    package_root = ROOT / "cdxml_toolkit"
    missing = []
    for path in package_root.rglob("*"):
        if not path.is_file() or path.suffix in {".py", ".pyc"} or "__pycache__" in path.parts:
            continue
        relative = path.relative_to(package_root)
        shipped = False
        for depth in range(len(relative.parts) - 1, -1, -1):  # the nearest package that lists the file
            package = ".".join(("cdxml_toolkit", *relative.parts[:depth]))
            rest = "/".join(relative.parts[depth:])
            if any(fnmatch(rest, pattern) for pattern in declared.get(package, ())):
                shipped = True
                break
        if not shipped:
            missing.append(relative.as_posix())
    assert missing == []
    # The runtime fingerprint (skill/chemdraw/scripts/check_installation.py) must see every kind of file shipped.
    checker = ROOT.parent / "skill" / "chemdraw" / "scripts" / "check_installation.py"
    if not checker.is_file():
        return  # the toolkit tested on its own, outside the Skill repository
    checker = checker.read_text(encoding="utf-8")
    hashed = set(re.search(r"TOOLKIT_FILES = \(([^)]*)\)", checker).group(1).replace("'", "").replace(" ", "").split(","))
    shipped_kinds = {path.suffix for path in package_root.rglob("*") if path.is_file() and "__pycache__" not in path.parts}
    assert shipped_kinds - {".pyc"} <= hashed
