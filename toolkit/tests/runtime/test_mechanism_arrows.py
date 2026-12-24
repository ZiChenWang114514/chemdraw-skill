"""Mechanism arrows: where they start and end, what they may cross, and what the electron count says."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.chemistry_semantics import mol_with_written_hydrogens
from cdxml_toolkit.mcp_runtime import figure_electrons, figure_lint, figure_mechanism, figure_pericyclic
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")


def _end(text):
    species, place = text.split(":")
    numbers = [int(n) for n in place.split("-")]
    return {"species": species, "bond": numbers} if len(numbers) == 2 else {"species": species, "atom": numbers[0]}


def _moves(*moves):
    """'a:1 b:0-1' is an arrow from atom 1 of a to bond 0-1 of b."""
    return [dict(zip(("from", "to"), map(_end, move.split()))) for move in moves]


def _brief(species, substrates, products, *moves):
    return {"kind": "mechanism", "species": [{"id": k, "smiles": v} for k, v in species.items()],
            "steps": [{"substrates": substrates.split(), "products": products.split(), "moves": _moves(*moves)}]}


S_CIS = 2.5 * 14.4  # the ends of an s-trans diene are 2.65 bond lengths apart

CLAISEN = _brief({"t": "CCOC(C)([O-])CC(=O)OCC", "k": "CC(=O)CC(=O)OCC", "eto": "CC[O-]"}, "t", "k eto",
                 "t:5 t:3-5", "t:2-3 t:2")
AMIDE = _brief({"t": "CC([O-])(O)N(C)C", "a": "CC(=O)O", "n": "C[N-]C"}, "t", "a n", "t:2 t:1-2", "t:1-4 t:4")
GRIGNARD = _brief({"g": "C[Mg]Br", "k": "CC(C)=O", "alk": "CC(C)(C)O[Mg]Br"}, "g k", "alk",
                  "g:0-1 k:1", "k:1-3 k:3")
DIELS_ALDER = _brief({"d": "C=CC=C", "e": "C=CC=O", "p": "O=CC1CC=CCC1"}, "d e", "p",
                     "d:0-1 d:1-2", "d:2-3 e:0", "e:0-1 d:0")
CLAISEN_33 = _brief({"a": "C=CCOC=C", "p": "C=CCCC=O"}, "a", "p", "a:0-1 a:5", "a:4-5 a:3-4", "a:2-3 a:1-2")


def _page(report):
    return ET.parse(report["output_path"]).getroot().find("page")


def _paths(page):
    return [figure_lint._curve_path(curve) for curve in page.findall("curve")]


def _points(fragment):
    return [tuple(map(float, n.get("p").split()[:2])) for n in fragment.findall("n")]


def _side(point, a, b):
    return (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])


def _near_segment(point, a, b):
    return figure_lint._segment_distance(point, point, a, b)


@pytest.mark.parametrize("brief", [CLAISEN, AMIDE, GRIGNARD, DIELS_ALDER, CLAISEN_33])
def test_no_arrow_touches_a_bond_or_label(tmp_path, brief):
    report = draw_figure(brief, str(tmp_path / "m.cdxml"))
    assert report["checks_passed"], report["warnings"]
    page = _page(report)
    for fragment in page.findall("fragment"):
        segments, boxes = figure_lint._ink(fragment, glyph=True)
        for path in _paths(page):
            for a, b in zip(path, path[1:]):
                assert not any(figure_lint._segment_hits_box(a, b, box) for box in boxes)
                assert all(figure_lint._segment_distance(a, b, c, d) > 1.0 for c, d in segments)


def test_a_lone_pair_arrow_leaves_the_oxygen_and_lands_beside_its_own_bond(tmp_path):
    page = _page(draw_figure(AMIDE, str(tmp_path / "m.cdxml")))
    atoms, path = _points(page.find("fragment")), _paths(page)[0]
    assert math.dist(path[0], atoms[2]) < 9.0
    # ChemDraw draws the head past the end of the path, so the path stops that much before the bond.
    assert _near_segment(path[-1], atoms[1], atoms[2]) - figure_mechanism.HEAD_REACH < 3.0
    assert math.dist(path[-1], atoms[2]) > 5.0


def test_an_arrow_from_a_bond_starts_on_its_visible_part(tmp_path):
    page = _page(draw_figure(GRIGNARD, str(tmp_path / "m.cdxml")))
    fragment, start = page.find("fragment"), _paths(page)[0][0]
    methyl, metal = _points(fragment)[:2]
    assert math.dist(start, methyl) < math.dist(start, metal)


def test_a_bond_between_two_wide_labels_is_lengthened_until_it_shows(tmp_path):
    page = _page(draw_figure(GRIGNARD, str(tmp_path / "m.cdxml")))
    _, metal, bromine = _points(page.find("fragment"))
    assert math.dist(metal, bromine) > 16.0


def test_an_arrow_with_no_free_side_fails_with_advice_for_one_structure(tmp_path, monkeypatch):
    monkeypatch.setattr(figure_mechanism, "_crossings", lambda curves: [
        {"step": 1, "move": 1, "with": "t bond 0-1", "within_one_structure": True}])
    report = draw_figure(AMIDE, str(tmp_path / "m.cdxml"))
    assert not report["checks_passed"]
    assert any("no free side" in w for w in report["warnings"])
    assert not any("reorder" in w for w in report["warnings"])


def test_arrows_that_have_to_cross_something_are_reported():
    wall = figure_mechanism._obstacle("a wall", 1.0, box=(5, -500, 6, 500))
    assert figure_mechanism._hits([(0, 0), (10, 0)], [wall]) == [wall]
    assert figure_mechanism._hits([(0, 0), (3, 0)], [wall]) == []


def test_a_move_on_a_species_listed_twice_is_refused_and_says_how_to_address_a_copy(tmp_path):
    brief = _brief({"t": "C[C](C)C", "p": "CC(C)(C)C(C)(C)C"}, "t t", "p", "t:1 t:0-1")
    report = draw_figure(brief, str(tmp_path / "m.cdxml"))
    assert not report["ok"]
    assert "own id" in report["errors"][0]


def test_a_species_listed_twice_may_stand_by(tmp_path):
    brief = _brief({"ald": "CC=O", "hyd": "[OH-]", "w": "O", "alk": "CC([O-])O"}, "ald hyd w w", "alk w",
                   "hyd:0 ald:1", "ald:1-2 ald:2")
    assert draw_figure(brief, str(tmp_path / "m.cdxml"))["ok"]


def _mols(brief):
    return {s["id"]: mol_with_written_hydrogens(s["smiles"]) for s in brief["species"]}


ENOLATE = {"e": "C=C[O-]", "p": "[CH2-]C=O"}


@pytest.mark.parametrize("moves, flagged", [(("e:2 e:1-2",), {1}), (("e:2 e:1-2", "e:0-1 e:0"), set())])
def test_a_forgotten_arrow_leaves_an_overfull_carbon(tmp_path, moves, flagged):
    report = draw_figure(_brief(ENOLATE, "e", "p", *moves), str(tmp_path / "m.cdxml"))
    assert {m["move"] for m in report["moves"] if m["checks"]} == flagged
    assert any("10 electrons" in w for w in report["warnings"]) is bool(flagged)


def _elsewhere(brief):
    step = brief["steps"][0]
    return figure_electrons.leads_elsewhere(step["moves"], _mols(brief), step["substrates"], step["products"])


def test_arrows_that_lead_to_another_product_are_reported(tmp_path):
    species = {"n": "[C-]#N", "a": "CC(=O)C", "p": "CC(C)([O-])C#N"}
    wrong = _brief(species, "n a", "p", "n:1 a:2", "a:1-2 a:1")
    right = _brief(species, "n a", "p", "n:0 a:1", "a:1-2 a:2")
    assert _elsewhere(wrong) and not _elsewhere(right)
    report = draw_figure(wrong, str(tmp_path / "m.cdxml"))
    assert any("do not lead to the products" in w for w in report["warnings"])


@pytest.mark.parametrize("brief", [CLAISEN, AMIDE, GRIGNARD, DIELS_ALDER, CLAISEN_33, _brief(
    {"b": "c1ccccc1", "n": "O=[N+]=O", "s": "O=[N+]([O-])C1C=CC=C[CH+]1"}, "b n", "s", "b:0-1 n:1", "n:1-2 n:2")])
def test_right_arrows_are_not_questioned(brief):
    assert not _elsewhere(brief)
    assert not figure_electrons.overfull_atoms(brief["steps"][0]["moves"], _mols(brief))


def test_a_diene_is_drawn_s_cis_facing_the_dienophile(tmp_path):
    page = _page(draw_figure(DIELS_ALDER, str(tmp_path / "m.cdxml")))
    diene, dienophile = (_points(f) for f in page.findall("fragment")[:2])
    ends = math.dist(diene[0], diene[3])
    assert ends < S_CIS
    assert max(math.dist(diene[3], dienophile[0]), math.dist(diene[0], dienophile[1])) < 2.0 * 14.4
    assert not [t for t in page.findall("t") if "".join(t.itertext()).strip() == "+"]


def test_a_sigmatropic_system_is_folded(tmp_path):
    page = _page(draw_figure(CLAISEN_33, str(tmp_path / "m.cdxml")))
    atoms = _points(page.find("fragment"))
    assert math.dist(atoms[0], atoms[5]) < 2.0 * 14.4


def test_a_ring_system_keeps_its_shape_and_the_alkene_its_geometry(tmp_path):
    brief = _brief({"d": "C1C=CC=C1", "e": "COC(=O)/C=C\\C(=O)OC", "p": "COC(=O)C1C2C=CC(C2)C1C(=O)OC"}, "d e", "p",
                   "d:1-2 d:2-3", "d:3-4 e:4", "e:4-5 d:1")
    report = draw_figure(brief, str(tmp_path / "m.cdxml"))
    assert report["checks_passed"], report["warnings"]
    ring = _points(_page(report).find("fragment"))
    sides = [math.dist(a, b) for a, b in zip(ring, ring[1:] + ring[:1])]
    assert max(sides) - min(sides) < 0.5


@pytest.mark.parametrize("brief", [CLAISEN, AMIDE, GRIGNARD])
def test_open_arrow_sequences_are_not_taken_for_a_ring(brief):
    assert figure_pericyclic.ring_of_moves(brief["steps"][0]["moves"], _mols(brief)) is None


@pytest.mark.parametrize("dienophile", ["COC(=O)/C=C\\C(=O)OC", "COC(=O)/C=C/C(=O)OC"])
@pytest.mark.parametrize("diene", ["C=C/C=C\\C", "C=C/C=C/C"])
def test_substituents_of_the_partners_stay_apart_and_keep_their_geometry(tmp_path, diene, dienophile):
    brief = _brief({"d": diene, "e": dienophile, "p": "CC1C=CCC(C(=O)OC)C1C(=O)OC"}, "d e", "p",
                   "d:0-1 d:1-2", "d:2-3 e:4", "e:4-5 d:0")
    report = draw_figure(brief, str(tmp_path / "m.cdxml"))
    assert report["checks_passed"], report["warnings"]
    first, second = (_points(f) for f in _page(report).findall("fragment")[:2])
    assert _side(first[0], first[1], first[2]) * _side(first[3], first[1], first[2]) > 0  # s-cis
    assert min(math.dist(a, b) for a in first for b in second) > 14.0


def test_a_dipole_and_its_partner_form_the_ring_through_the_untouched_bond():
    brief = _brief({"a": "CN=[N+]=[N-]", "y": "C#Cc1ccccc1", "p": "Cn1cc(-c2ccccc2)nn1"}, "a y", "p",
                   "a:3 y:1", "y:0-1 a:1", "a:1-2 a:2")
    ring, made = figure_pericyclic.ring_of_moves(brief["steps"][0]["moves"], _mols(brief))
    assert len(ring) == 5 and len(made) == 2


def test_a_compound_number_clears_hydrogens_stacked_under_an_atom(tmp_path):
    brief = _brief({"t": "CC([O-])(Cl)[NH2+]C", "a": "CC(=O)[NH2+]C", "c": "[Cl-]"}, "t", "a c",
                   "t:2 t:1-2", "t:1-3 t:3")
    for species in brief["species"]:
        species["label"] = species["id"]
    page = _page(draw_figure(brief, str(tmp_path / "m.cdxml")))
    amide = page.findall("fragment")[1]
    lowest = max(box[3] for box in figure_lint._ink(amide, glyph=True)[1])
    number = next(t for t in page.findall("t") if "".join(t.itertext()).strip() == "a")
    assert float(number.get("p").split()[1]) - 8.0 >= lowest


@pytest.mark.parametrize("diene", ["C=CC=C", "C=C/C=C/", "C=C/C=C\\"])
@pytest.mark.parametrize("tether", ["C", "CC", "CCC", "CCCC", "COCC", "CN(C)CCC", "CCCCCCCC"])
def test_a_tethered_diene_is_drawn_readably(tmp_path, diene, tether):
    from rdkit import Chem

    smiles = f"{diene}{tether}C=C"
    x = Chem.MolFromSmiles(smiles).GetNumAtoms() - 2
    brief = _brief({"a": smiles, "p": f"C1=CC2{tether}C2CC1"}, "a", "p",
                   "a:0-1 a:1-2", f"a:2-3 a:{x}", f"a:{x}-{x + 1} a:0")
    report = draw_figure(brief, str(tmp_path / "m.cdxml"))
    assert report["checks_passed"], report["warnings"]
    fragment = _page(report).find("fragment")
    at = {n.get("id"): tuple(map(float, n.get("p").split()[:2])) for n in fragment.findall("n")}
    assert max(math.dist(at[b.get("B")], at[b.get("E")]) for b in fragment.findall("b")) < 1.7 * 14.4
