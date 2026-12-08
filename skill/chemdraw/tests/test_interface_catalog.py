"""Consistency tests for the chemdraw skill's progressive interface catalog."""

from __future__ import annotations

import re
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


SKILL_ROOT = Path(__file__).resolve().parent.parent
REFERENCES = SKILL_ROOT / "references"
TOOL_HEADING = re.compile(r"^### `([a-z][a-z0-9_]*)\(", re.MULTILINE)


class InterfaceCatalogTests(unittest.TestCase):
    def test_every_mcp_tool_is_documented(self):
        from cdxml_toolkit.mcp_runtime import mcp_server

        # mcp-signatures.md documents every tool, so compare against the full profile, not CHEMDRAW_MCP_PROFILE
        live_tools = set(mcp_server.build_server(profile="full")._tool_manager._tools)
        documented = set(
            TOOL_HEADING.findall(
                (REFERENCES / "mcp-signatures.md").read_text(encoding="utf-8")
            )
        )
        self.assertGreaterEqual(len(live_tools), 30)
        self.assertEqual(live_tools, documented)

    def test_generated_mcp_signatures_are_current(self):
        import cdx

        # Distribution/profile lines and docstring indentation (Python 3.13
        # dedents docstrings) are not part of the signature contract.
        self.assertTrue(cdx._signatures_current(), "run `cdx.py sync`")

    def test_signature_generator_writes_lf_on_windows(self):
        import cdx

        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "mcp-signatures.md"
            with mock.patch.object(cdx, "SIGNATURES", output):
                cdx.write_signatures()
            data = output.read_bytes()
            self.assertNotIn(b"\r\n", data)
            self.assertIn(b"Profile: `full (default)`", data)

    def test_generated_interface_pages_are_current(self):
        import cdx

        self.assertEqual(cdx.catalog_stale(), [], "run `cdx.py sync`")

    def test_catalog_generator_writes_lf(self):
        import cdx

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with mock.patch.object(cdx, "REFERENCES", root):
                self.assertTrue(cdx.catalog_stale())
                written = cdx.write_catalog()
                self.assertEqual(cdx.catalog_stale(), [])
            self.assertIn("interface-com.md", written)
            self.assertNotIn(b"\r\n", (root / "interface-menu.md").read_bytes())

    def test_sync_refuses_a_runtime_from_another_toolkit_revision(self):
        import cdx

        with mock.patch.object(cdx, "runtime_fingerprint", lambda: "f" * 64), \
                mock.patch.object(cdx, "write_catalog") as write, self.assertRaises(SystemExit):
            cdx.main(["sync"])
        write.assert_not_called()

    def test_routing_documents_point_at_the_four_chemdraw_interface_layers(self):
        catalog = (REFERENCES / "interface-catalog.md").read_text(encoding="utf-8")
        for page in ("interface-chemscript.md", "interface-com.md", "interface-cdxml-model.md",
                     "interface-menu.md", "recipes-chemdraw.md"):
            self.assertIn(page, catalog)
            self.assertTrue((REFERENCES / page).is_file(), page)
        skill = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("interface-catalog.md", skill)
        self.assertLessEqual(len(skill.splitlines()), 85)

    def test_decimer_guide_defers_exact_signature_to_generated_reference(self):
        guide = (REFERENCES / "decimer-api.md").read_text(encoding="utf-8")
        self.assertIn("mcp-signatures.md", guide)
        self.assertNotRegex(guide, r"extract_structures_via_decimer_api\s*\(")

    def test_operations_guide_states_the_macos_chemscript_sdk_subset(self):
        text = (REFERENCES / "operations.md").read_text(encoding="utf-8")
        self.assertNotIn("SDK tools are Windows-only", text)
        self.assertIn("emulated subset", text)

    def test_the_inventory_is_in_the_toolkit_docs_and_its_guidance_links_resolve(self):
        docs = SKILL_ROOT.parent.parent / "toolkit" / "docs"
        self.assertFalse((REFERENCES / "inventory").exists(), "the Skill does not ship the symbol inventory")
        index = (docs / "public-inventory.md").read_text(encoding="utf-8")
        shards = re.findall(r"\| \[inventory/([^\]]+\.md)\]", index)
        self.assertGreaterEqual(len(shards), 5)
        self.assertEqual([name for name in shards if not (docs / "inventory" / name).is_file()], [])
        guides = re.findall(r"\| \[[^\]]+\]\(([^)#]+\.md)(#[^)]+)?\) \|$", index, re.M)
        self.assertEqual(len(guides), len(shards))
        for target, anchor in guides:
            page = docs / target
            self.assertTrue(page.is_file(), target)
            if anchor:  # a section of a Skill page: the heading must exist
                headings = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-")
                            for h in re.findall(r"^#+ (.+)$", page.read_text(encoding="utf-8"), re.M)}
                self.assertIn(anchor[1:], headings, target)


if __name__ == "__main__":
    unittest.main()
