"""Headless CDX round-trip gate: CDXML -> CDX -> CDXML must preserve
the drawing, not just the molecules.

The CDX conversion tests that need a live ChemDraw cannot run in CI or
on a headless Linux box, so the binary path had no geometry gate at
all: a scheme could lose its curved mechanism arrows in conversion
and nothing would notice. These tests draw real mechanism schemes
with draw_figure, convert them through the pycdxml backend (the
headless fallback in cdx_converter), convert back, and require:

- every fragment's canonical SMILES to survive (RDKit read-back),
- every <curve> to survive with its CurvePoints geometry and
  ArrowheadHead (Full vs HalfLeft) intact,
- the reaction <arrow> endpoints to survive,
- text labels (charges, compound numbers, conditions) to survive.

pycdxml is not on PyPI; install it with the [cdx] extra. Without it
these tests skip instead of failing.
"""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("pycdxml")

from rdkit import Chem

from cdxml_toolkit.chemdraw.cdx_converter import convert_file
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure

SN2 = {
    "kind": "mechanism",
    "species": [
        {"id": "hyd", "smiles": "[OH-]"},
        {"id": "mebr", "smiles": "CBr", "label": "1"},
        {"id": "meoh", "smiles": "CO", "label": "2"},
        {"id": "br", "smiles": "[Br-]"},
    ],
    "steps": [
        {
            "substrates": ["hyd", "mebr"],
            "products": ["meoh", "br"],
            "moves": [
                {"from": {"species": "hyd", "atom": 0}, "to": {"species": "mebr", "atom": 0}},
                {"from": {"species": "mebr", "bond": [0, 1]}, "to": {"species": "mebr", "atom": 1}},
            ],
        }
    ],
}

ADDITION = {
    "kind": "mechanism",
    "species": [
        {"id": "ald", "smiles": "CC=O", "label": "1"},
        {"id": "hyd", "smiles": "[OH-]"},
        {"id": "alk", "smiles": "CC([O-])O", "label": "2"},
    ],
    "steps": [
        {
            "substrates": ["ald", "hyd"],
            "products": ["alk"],
            "above": ["H2O"],
            "moves": [
                {"from": {"species": "hyd", "atom": 0}, "to": {"species": "ald", "atom": 1}},
                {"from": {"species": "ald", "bond": [1, 2]}, "to": {"species": "ald", "atom": 2}},
            ],
        }
    ],
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")


def _roundtrip(tmp_path, brief):
    """Draw a scheme, send it CDXML -> CDX -> CDXML, return both roots."""
    report = draw_figure(brief, output_path=str(tmp_path / "scheme.cdxml"))
    assert report["ok"] is True and report["checks_passed"] is True
    cdx = convert_file(report["output_path"], str(tmp_path / "scheme.cdx"), method="pycdxml")
    with open(cdx, "rb") as fh:
        assert fh.read(8) == b"VjCD0100", "output is not a binary CDX file"
    back = convert_file(cdx, str(tmp_path / "scheme_roundtrip.cdxml"), method="pycdxml")
    return ET.parse(report["output_path"]).getroot(), ET.parse(back).getroot()


def _points(text):
    return [float(v) for v in text.split()]


def _curves(root):
    return [
        (curve.get("ArrowheadHead"), _points(curve.get("CurvePoints")))
        for curve in root.iter("curve")
    ]


def _arrows(root):
    return [
        (_points(a.get("Head3D")), _points(a.get("Tail3D")))
        for a in root.iter("arrow")
    ]


def _labels(root):
    # Join <s> runs: pycdxml pretty-prints whitespace between runs,
    # which ChemDraw ignores and itertext() would keep.
    return sorted(
        "".join(s.text or "" for s in t.iter("s")).strip()
        for t in root.iter("t")
    )


def _assert_same_drawing(before, after):
    assert _fragment_smiles_from_root(before) == _fragment_smiles_from_root(after)
    # Pair by geometry, not document order: if pycdxml ever
    # reorders curves or arrows, the failure should read as a
    # geometry change, not a reordering.
    curves_before = sorted(_curves(before), key=lambda c: c[1][:2])
    curves_after = sorted(_curves(after), key=lambda c: c[1][:2])
    assert len(curves_before) == len(curves_after) > 0
    for (head_b, pts_b), (head_a, pts_a) in zip(curves_before, curves_after):
        assert head_b == head_a
        assert pts_b == pytest.approx(pts_a, abs=0.01)
    arrows_before = sorted(_arrows(before), key=lambda a: a[0][:2])
    arrows_after = sorted(_arrows(after), key=lambda a: a[0][:2])
    assert len(arrows_before) == len(arrows_after) > 0
    for (head_b, tail_b), (head_a, tail_a) in zip(arrows_before, arrows_after):
        assert head_b == pytest.approx(head_a, abs=0.01)
        assert tail_b == pytest.approx(tail_a, abs=0.01)
    assert _labels(before) == _labels(after)


def _fragment_smiles_from_root(root):
    text = ET.tostring(root, encoding="unicode")
    out = []
    for mol in Chem.MolsFromCDXML(text):
        out += sorted(Chem.MolToSmiles(f) for f in Chem.GetMolFrags(mol, asMols=True))
    return sorted(out)


def test_sn2_mechanism_survives_cdx_roundtrip(tmp_path):
    before, after = _roundtrip(tmp_path, SN2)
    _assert_same_drawing(before, after)
    assert _fragment_smiles_from_root(after) == ["CBr", "CO", "[Br-]", "[OH-]"]


def test_addition_mechanism_survives_cdx_roundtrip(tmp_path):
    before, after = _roundtrip(tmp_path, ADDITION)
    _assert_same_drawing(before, after)
    assert "H2O" in _labels(after)


def test_missing_pycdxml_backend_names_the_cdx_extra():
    from cdxml_toolkit.chemdraw import cdx_converter

    with pytest.raises(RuntimeError, match=r"\[cdx\]"):
        cdx_converter._pick_backend("pycdxml", {"pycdxml": None})


def test_one_electron_fishhook_head_survives_cdx_roundtrip(tmp_path):
    brief = copy.deepcopy(ADDITION)
    brief["steps"][0]["moves"][0]["electrons"] = 1
    before, after = _roundtrip(tmp_path, brief)
    assert [head for head, _ in _curves(before)] == ["HalfLeft", "Full"]
    _assert_same_drawing(before, after)
