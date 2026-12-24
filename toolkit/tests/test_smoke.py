"""Smoke tests — run each CLI tool with real test data, verify basic output.

Focus: structural correctness (exit code, output exists, valid XML/text).
Chemical correctness is validated separately by the chemist.

Tools requiring ChemDraw COM are skipped:
  scheme_polisher.py, cdx_converter.py, cdxml_to_image.py,
  eln_cdx_cleanup.py, ole_embedder.py, chemscript_bridge.py

Pipeline-specific tools (lcms_analyzer, multi_lcms_analyzer, procedure_writer,
etc.) are tested in the private chem-pipeline repo.
"""

import glob
import json
import os
import shutil
import xml.etree.ElementTree as ET

import pytest

from cli_runner import run_module

# Paths -------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEME = os.path.join(PROJECT_ROOT, "samples", "KL-CC-001", "KL-CC-001.cdxml")


def _assert_valid_cdxml(path):
    """Assert file exists, is non-empty, and parses as valid XML with a CDXML root."""
    assert os.path.isfile(path), f"output file missing: {path}"
    assert os.path.getsize(path) > 0, f"output file is empty: {path}"
    tree = ET.parse(path)
    root = tree.getroot()
    assert root.tag == "CDXML", f"unexpected root tag: {root.tag}"


# =========================================================================
# reaction_cleanup.py — pure-Python reaction layout
# =========================================================================

class TestReactionCleanup:
    """Smoke tests for reaction_cleanup.py."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path):
        self.tmp = tmp_path
        self.cdxml = os.path.join(self.tmp, "reaction.cdxml")
        shutil.copy2(SCHEME, self.cdxml)

    def test_default_approach_runs(self):
        out = os.path.join(self.tmp, "cleaned.cdxml")
        r = run_module("cdxml_toolkit.layout.reaction_cleanup", self.cdxml, "--output", out)
        assert r.returncode == 0, f"stderr: {r.stderr}"
        _assert_valid_cdxml(out)

    def test_all_approaches_run(self):
        r = run_module("cdxml_toolkit.layout.reaction_cleanup", self.cdxml, "--all")
        assert r.returncode == 0, f"stderr: {r.stderr}"
        # --all produces one file per approach next to the input
        outputs = glob.glob(os.path.join(self.tmp, "*cleanup*.cdxml"))
        assert len(outputs) >= 1

    def test_json_output(self):
        r = run_module("cdxml_toolkit.layout.reaction_cleanup", self.cdxml, "--json")
        assert r.returncode == 0, f"stderr: {r.stderr}"
        data = json.loads(r.stdout)
        assert isinstance(data, dict)


# =========================================================================
# coord_normalizer.py — coordinate normalization
# =========================================================================

class TestCoordNormalizer:
    """Smoke tests for coord_normalizer.py."""

    def test_normalizes_json_input(self, tmp_path):
        # Create a minimal molecule JSON (two-atom ethane fragment)
        mol = {
            "atoms": [
                {"index": 0, "symbol": "C", "x": 0.0, "y": 0.0},
                {"index": 1, "symbol": "C", "x": 1.54, "y": 0.0},
            ],
            "bonds": [
                {"index": 0, "order": 1, "atom1": 0, "atom2": 1},
            ],
        }
        inp = os.path.join(tmp_path, "mol_in.json")
        out = os.path.join(tmp_path, "mol_out.json")
        with open(inp, "w", encoding="utf-8") as f:
            json.dump(mol, f)

        r = run_module("cdxml_toolkit.coord_normalizer", inp, "--output", out)
        assert r.returncode == 0, f"stderr: {r.stderr}"
        assert os.path.isfile(out)

        with open(out, encoding="utf-8") as f:
            result = json.load(f)
        assert "atoms" in result
        assert len(result["atoms"]) == 2


# =========================================================================
# rdf_parser.py — SciFinder RDF parsing
# =========================================================================

RDF = """$RDFILE 1
$DATM 01/01/26 00:00:00
$RFMT $RIREG 1
$RXN


  1  1
$MOL
Methanol
  CH4O
67-56-1 Copyright (C) 2026
  0  0  0     0  0            999 V3000
M  V30 BEGIN CTAB
M  V30 COUNTS 2 1 0 0 0
M  V30 BEGIN ATOM
M  V30 1 C 0 0 0 0
M  V30 2 O 1.299 0.75 0 0
M  V30 END ATOM
M  V30 BEGIN BOND
M  V30 1 1 1 2
M  V30 END BOND
M  V30 END CTAB
M  END
$MOL
Formaldehyde
  CH2O
50-00-0 Copyright (C) 2026
  0  0  0     0  0            999 V3000
M  V30 BEGIN CTAB
M  V30 COUNTS 2 1 0 0 0
M  V30 BEGIN ATOM
M  V30 1 C 0 0 0 0
M  V30 2 O 1.299 0.75 0 0
M  V30 END ATOM
M  V30 BEGIN BOND
M  V30 1 2 1 2
M  V30 END BOND
M  V30 END CTAB
M  END
$DTYPE RXN:VAR(1):PRO(1):YIELD
$DATUM 85
$DTYPE RXN:VAR(1):CAT(1):CAS_RN
$DATUM 7440-22-4
$DTYPE RXN:VAR(1):REFERENCE(1):TITLE
$DATUM A title that
runs over two lines
"""


class TestRdfParser:
    """Smoke tests for rdf_parser.py."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path):
        self.rdf = str(tmp_path / "reaction.rdf")
        with open(self.rdf, "w", encoding="utf-8", newline="\n") as f:
            f.write(RDF)

    def test_parses_rdf_to_json(self, tmp_path):
        out = os.path.join(tmp_path, "parsed.json")
        r = run_module("cdxml_toolkit.perception.rdf_parser", self.rdf, "--output", out, "--pretty")
        assert r.returncode == 0, f"stderr: {r.stderr}"
        assert os.path.isfile(out)

        with open(out, encoding="utf-8") as f:
            data = json.load(f)
        reaction = data["reactions"][0] if "reactions" in data else data
        assert [m["cas"] for m in reaction["reactants"]] == ["67-56-1"]
        assert [m["cas"] for m in reaction["products"]] == ["50-00-0"]
        assert reaction["products"][0]["bonds"][0]["order"] == 2
        assert reaction["variations"][0]["yield_pct"] == 85
        assert reaction["variations"][0]["references"][0]["title"] == "A title that runs over two lines"

    def test_stdout_output(self):
        r = run_module("cdxml_toolkit.perception.rdf_parser", self.rdf)
        assert r.returncode == 0, f"stderr: {r.stderr}"
        data = json.loads(r.stdout)
        reaction = data["reactions"][0] if "reactions" in data else data
        assert [m["cas"] for m in reaction["reactants"]] == ["67-56-1"]


# =========================================================================
# cdxml_builder.py — CDXML from JSON
# =========================================================================

class TestCdxmlBuilder:
    """Smoke tests for cdxml_builder.py."""

    def test_builds_molecule_from_json(self, tmp_path):
        # Minimal benzene-like input (just two atoms + bond for smoke test)
        mol = {
            "atoms": [
                {"index": 0, "symbol": "C", "x": 200.0, "y": 300.0},
                {"index": 1, "symbol": "C", "x": 214.4, "y": 300.0},
            ],
            "bonds": [
                {"index": 0, "order": 1, "atom1": 0, "atom2": 1},
            ],
        }
        inp = os.path.join(tmp_path, "mol.json")
        out = os.path.join(tmp_path, "mol.cdxml")
        with open(inp, "w", encoding="utf-8") as f:
            json.dump(mol, f)

        r = run_module("cdxml_toolkit.cdxml_builder", "--input", inp, "--output", out, "--mode", "molecule")
        assert r.returncode == 0, f"stderr: {r.stderr}"
        _assert_valid_cdxml(out)

    def test_builds_reaction_from_json(self, tmp_path):
        rxn = {
            "reactants": [
                {
                    "atoms": [
                        {"index": 0, "symbol": "C", "x": 100.0, "y": 300.0},
                        {"index": 1, "symbol": "C", "x": 114.4, "y": 300.0},
                    ],
                    "bonds": [
                        {"index": 0, "order": 1, "atom1": 0, "atom2": 1},
                    ],
                }
            ],
            "products": [
                {
                    "atoms": [
                        {"index": 0, "symbol": "C", "x": 300.0, "y": 300.0},
                        {"index": 1, "symbol": "O", "x": 314.4, "y": 300.0},
                    ],
                    "bonds": [
                        {"index": 0, "order": 1, "atom1": 0, "atom2": 1},
                    ],
                }
            ],
            "conditions": {
                "above": ["Pd(OAc)2"],
                "below": ["DMF, 80 °C"],
            },
        }
        inp = os.path.join(tmp_path, "rxn.json")
        out = os.path.join(tmp_path, "rxn.cdxml")
        with open(inp, "w", encoding="utf-8") as f:
            json.dump(rxn, f)

        r = run_module("cdxml_toolkit.cdxml_builder", "--input", inp, "--output", out, "--mode", "reaction")
        assert r.returncode == 0, f"stderr: {r.stderr}"
        _assert_valid_cdxml(out)

        # Verify reaction elements exist in the CDXML
        tree = ET.parse(out)
        root = tree.getroot()
        arrows = root.findall(".//arrow")
        assert len(arrows) >= 1, "reaction CDXML should contain an arrow"


# =========================================================================
# reagent_db.py — import and basic load test
# =========================================================================

class TestReagentDbSmoke:
    """Smoke test: reagent_db loads without error."""

    def test_import_and_load(self):
        from cdxml_toolkit.resolve.reagent_db import get_reagent_db

        db = get_reagent_db()
        assert db is not None
        # Verify it has data
        result = db.display_for_name("cs2co3")
        assert result is not None
