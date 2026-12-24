"""A process that only calls tools gets the same registry without importing the MCP SDK."""

import json
import subprocess
import sys

SCRIPT = """
import json, sys
if sys.argv[1] == "light":
    from cdxml_toolkit.mcp_server import _compat
    _compat.tools_only()
from cdxml_toolkit.mcp_runtime.tool_registry import build_registry
registry = build_registry("full")
print(json.dumps({
    "mcp_loaded": "mcp" in sys.modules,
    "tools": {name: [spec.description, spec.timeout_seconds, spec.resource_class, spec.group]
              for name, spec in sorted(registry.items())},
}))
"""


def _registry(mode):
    done = subprocess.run([sys.executable, "-c", SCRIPT, mode], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_tools_only_registry_matches_the_server_registry_and_skips_the_sdk():
    full, light = _registry("full"), _registry("light")
    assert full["mcp_loaded"] is True
    assert light["mcp_loaded"] is False
    assert light["tools"] == full["tools"]


def test_the_committed_manifest_is_current():
    from cdxml_toolkit.mcp_runtime import tool_registry

    assert tool_registry.MANIFEST_PATH.read_text(encoding="utf-8") == tool_registry.render_manifest(), (
        "run `cdx.py sync`"
    )


def test_every_tool_loads_alone_as_the_same_spec():
    from cdxml_toolkit.mcp_runtime import tool_registry

    registry = tool_registry.build_registry("full")
    assert set(tool_registry.tool_manifest()) == set(registry)
    for name, spec in registry.items():
        alone = tool_registry.load_tool(name)
        assert alone is not None, name
        assert alone.function is spec.function, name
        assert (alone.timeout_seconds, alone.resource_class, alone.group, alone.description) == (
            spec.timeout_seconds, spec.resource_class, spec.group, spec.description), name


def test_a_tool_the_manifest_does_not_place_falls_back_to_the_full_registry(monkeypatch):
    from cdxml_toolkit.mcp_runtime import tool_registry

    monkeypatch.setattr(tool_registry, "tool_manifest", lambda: {"resolve_name": {"group": "extended", "module": "ui_apps", "attribute": "UI_APP_TOOLS"}})
    assert tool_registry.load_tool("resolve_name") is None
    assert tool_registry.load_tool("no_such_tool") is None


def test_one_extended_tool_does_not_import_the_other_tool_modules():
    script = (
        "import sys\n"
        "from cdxml_toolkit.mcp_server import _compat; _compat.tools_only()\n"
        "from cdxml_toolkit.mcp_runtime.tool_registry import load_tool\n"
        "assert load_tool('get_toolkit_capabilities') is not None\n"
        "loaded = [m for m in ('figure_tools', 'report_tools', 'markush_tools') if 'cdxml_toolkit.mcp_runtime.' + m in sys.modules]\n"
        "print('LOADED', loaded)\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "LOADED []" in done.stdout


def test_the_manifest_lists_each_tool_s_parameters_and_native_lock():
    import inspect

    from cdxml_toolkit.mcp_runtime import tool_registry

    manifest = tool_registry.tool_manifest()
    for name, spec in tool_registry.build_registry("full").items():
        accepted = [p.name for p in inspect.signature(spec.function).parameters.values()
                    if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
        assert manifest[name]["parameters"] == accepted, name
        assert manifest[name].get("resource_class") == spec.resource_class, name
    assert "query" in manifest["resolve_name"]["parameters"]


def test_generated_manifest_describes_mac_only_native_locks_on_every_host(monkeypatch):
    from cdxml_toolkit.mcp_runtime import tool_registry

    record = json.loads(tool_registry.render_manifest())["tools"]["compare_molecules"]
    assert record.get("resource_class") is None
    assert record["resource_class_by_platform"] == {"darwin": "chemdraw_com"}
    for platform in ("win32", "darwin", "linux"):
        monkeypatch.setattr(sys, "platform", platform)
        entry = tool_registry.tool_manifest()["compare_molecules"]
        assert entry.get("resource_class") == tool_registry._resource_class("compare_molecules", platform)


def test_importing_the_package_does_not_load_the_resolvers():
    script = (
        "import sys, cdxml_toolkit\n"
        "early = [m for m in ('urllib.request', 'cdxml_toolkit.resolve', 'cdxml_toolkit.cdxml_utils') if m in sys.modules]\n"
        "assert not early, early\n"
        "assert callable(cdxml_toolkit.parse_cdxml) and callable(cdxml_toolkit.get_reagent_db)\n"
        "assert 'get_reagent_db' in dir(cdxml_toolkit) and cdxml_toolkit.ACS_BOND_LENGTH\n"
        "from cdxml_toolkit import write_cdxml, model\n"
        "try:\n    cdxml_toolkit.no_such_name\nexcept AttributeError:\n    pass\nelse:\n    raise SystemExit('no AttributeError')\n"
    )
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]


def test_drawing_a_scheme_loads_neither_the_pdf_nor_the_image_libraries(tmp_path):
    """PyMuPDF loads page-layout models at import, which took longer than drawing the scheme."""
    script = (
        "import sys\n"
        "from cdxml_toolkit.mcp_server import _compat; _compat.tools_only()\n"
        "from cdxml_toolkit.mcp_runtime import mcp_server\n"
        "assert not {'rdkit', 'numpy'} & set(sys.modules), 'the launcher of a worker needs no chemistry'\n"
        "from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure\n"
        "report = draw_figure({'species': [{'id': 'a', 'smiles': 'CO'}, {'id': 'b', 'smiles': 'C=O'}],\n"
        "                      'steps': [{'substrates': ['a'], 'products': ['b']}]}, sys.argv[1])\n"
        "assert report['ok'], report\n"
        "loaded = {'pymupdf', 'fitz', 'cv2', 'matplotlib', 'scipy'} & set(sys.modules)\n"
        "assert not loaded, loaded\n"
        "from cdxml_toolkit.image import structure_from_image as image\n"
        "assert not image._OptionalModule('no_such_module_here')\n"
        "assert image._OptionalModule('json').loads('1') == 1\n"
    )
    done = subprocess.run([sys.executable, "-c", script, str(tmp_path / "scheme.cdxml")],
                          capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]


def test_a_submodule_can_still_be_used_as_an_attribute_of_its_package():
    script = ("import cdxml_toolkit.perception as p, cdxml_toolkit.render as r\n"
              "assert p.scheme_reader.read_scheme is p.read_scheme and r.renderer.render is r.render\n"
              "assert not hasattr(p, 'no_such_name')\n")
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
