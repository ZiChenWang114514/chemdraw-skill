"""How a drawing looks where any correct file would pass: bond lengths, label places, orientation, weight."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest
from rdkit import Chem

from cdxml_toolkit.chemistry_semantics import read_molecules
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
from cdxml_toolkit.mcp_runtime.publication_figure import _without_the_core
from cdxml_toolkit.publication.layout import prepare
from cdxml_toolkit.render.visible_bonds import MIN_VISIBLE_BOND, ink

PPH3 = "P(c1ccccc1)(c1ccccc1)c1ccccc1"
FERROCENE = "[Fe+2].c1cc[cH-]c1.c1cc[cH-]c1"
GRUBBS_II = "Cl[Ru](Cl)(=Cc1ccccc1)(=C1N(c2c(C)cc(C)cc2C)CCN1c1c(C)cc(C)cc1C)<-P(C1CCCCC1)(C1CCCCC1)C1CCCCC1"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")


def _draw(tmp_path, brief):
    report = draw_figure(brief, str(tmp_path / "f.cdxml"), render=False)
    assert report["checks_passed"], report["warnings"]
    return ET.parse(tmp_path / "f.cdxml").getroot().find("page")


def _molecule(tmp_path, smiles, **species):
    return _draw(tmp_path, {"kind": "molecule", "species": [{"id": "a", "smiles": smiles, **species}]}).find("fragment")


def _text(node):
    return "".join(node.itertext()).strip()


def _points(fragment):
    return {n.get("id"): tuple(map(float, n.get("p").split())) for n in fragment.findall("n")}


def _donor_angles(fragment, metal):
    points = _points(fragment)
    centre = next(n.get("id") for n in fragment.findall("n") if n.get("Element") == str(metal))
    ends = [b.get("E") if b.get("B") == centre else b.get("B") for b in fragment.findall("b")
            if centre in (b.get("B"), b.get("E"))]
    x, y = points[centre]
    return [math.degrees(math.atan2(points[e][1] - y, points[e][0] - x)) % 90 for e in ends]


def test_the_rings_of_ferrocene_are_plain_pentagons_with_their_hydrogens(tmp_path):
    fragment = _molecule(tmp_path, FERROCENE)
    assert not [n for n in fragment.findall("n") if n.get("Element", "6") == "6" and n.find("t") is not None
                and _text(n.find("t"))]
    from rdkit.Chem.rdMolDescriptors import CalcMolFormula
    [mol] = read_molecules(ET.tostring(fragment, encoding="unicode").join(("<CDXML><page>", "</page></CDXML>")))
    assert CalcMolFormula(mol).startswith("C10H10Fe")


@pytest.mark.parametrize("smiles, bond", [("c1ccccc1[Pd]Br", ("46", "35")), ("C[Pd]I", ("46", "53"))])
def test_a_metal_halide_bond_shows_between_its_labels(tmp_path, smiles, bond):
    fragment = _molecule(tmp_path, smiles)
    points = {n.get("Element"): tuple(map(float, n.get("p").split())) for n in fragment.findall("n")}
    lengths = [math.dist(*(_points(fragment)[b.get(e)] for e in "BE")) for b in fragment.findall("b")]
    assert math.dist(points[bond[0]], points[bond[1]]) > 1.15 * min(lengths)


@pytest.mark.parametrize("smiles, metal, turned", [
    ("Cl[Pd](Cl)(<-n1ccccc1)<-n1ccccc1", 46, 0), (f"[Pd](<-{PPH3})(<-{PPH3})(<-{PPH3})<-{PPH3}", 46, 45)])
def test_four_ligands_stand_upright_or_on_the_diagonals(tmp_path, smiles, metal, turned):
    angles = _donor_angles(_molecule(tmp_path, smiles), metal)
    assert len(angles) == 4
    assert all(min(abs(a - turned), abs(a - turned - 90)) < 3 for a in angles)


def test_grubbs_ii_has_its_carbene_to_the_right_and_its_phosphine_above(tmp_path):
    fragment = _molecule(tmp_path, GRUBBS_II)
    points = _points(fragment)
    ruthenium = next(n.get("id") for n in fragment.findall("n") if n.get("Element") == "44")
    label = next(n.get("id") for n in fragment.findall("n") if n.get("NodeType") == "Fragment")
    chlorines = [points[n.get("id")] for n in fragment.findall("n") if n.get("Element") == "17"]
    x, y = points[ruthenium]
    assert abs(points[label][0] - x) < 2 and points[label][1] < y
    assert all(cx < x for cx, _ in chlorines)


@pytest.mark.parametrize("smiles", ["O=C(O)c1ccccc1O", "OB(O)c1ccc(C)cc1", "CCCC"])
def test_a_number_stands_clear_below_the_lowest_label(tmp_path, smiles):
    page = _draw(tmp_path, {"kind": "molecule", "species": [{"id": "a", "smiles": smiles, "label": "1"}]})
    number = next(t for t in page.iter("t") if _text(t) == "1")
    top = float(number.get("p").split()[1]) - 7.2  # cap height of the 10 pt number
    fragment = page.find("fragment")
    lowest = max(y + (3.6 if n.find("t") is not None else 0) for n in fragment.findall("n")
                 for y in [float(n.get("p").split()[1])])
    assert 1.0 < top - lowest < 14.0


def test_the_yield_line_follows_the_rules_of_the_condition_text(tmp_path):
    page = _draw(tmp_path, {"cleanup_reaction": False, "species": [
        {"id": "a", "smiles": "O=Cc1ccccc1", "label": "1"}, {"id": "b", "smiles": "CCOC(=O)/C=C/c1ccccc1", "label": "2"}],
        "steps": [{"substrates": ["a"], "products": ["b"], "yield": "85%, E/Z > 20:1"}]})
    line = next(t for t in page.iter("t") if _text(t).startswith("85%"))
    assert [_text(s) for s in line.findall("s") if s.get("face") == "2"] == ["E", "Z"]


SN2 = {"kind": "mechanism", "species": [
    {"id": "n", "smiles": "[N-]=[N+]=[N-]"}, {"id": "b", "smiles": "BrCc1ccccc1", "label": "1"},
    {"id": "p", "smiles": "[N-]=[N+]=NCc1ccccc1", "label": "2"}, {"id": "br", "smiles": "[Br-]"}],
    "steps": [{"substrates": ["n", "b"], "products": ["p", "br"], "moves": [
        {"from": {"species": "n", "atom": 0}, "to": {"species": "b", "atom": 1}},
        {"from": {"species": "b", "bond": [0, 1]}, "to": {"species": "b", "atom": 0}}]}]}


def test_the_leaving_group_points_away_from_the_nucleophile(tmp_path):
    page = _draw(tmp_path, SN2)
    bromide = next(f for f in page.findall("fragment") if len(f.findall("n")) == 8
                   and any(n.get("Element") == "35" for n in f.findall("n")))
    at = _points(bromide)
    bromine = next(n.get("id") for n in bromide.findall("n") if n.get("Element") == "35")
    carbon = next(b.get("E") if b.get("B") == bromine else b.get("B") for b in bromide.findall("b")
                  if bromine in (b.get("B"), b.get("E")))
    assert at[bromine][0] > at[carbon][0]  # the azide stands on the left


def test_the_numbers_of_a_mechanism_are_bold(tmp_path):
    page = _draw(tmp_path, SN2)
    numbers = [t for t in page.findall("t") if _text(t) in ("1", "2")]
    assert len(numbers) == 2 and all(s.get("face") == "1" for t in numbers for s in t.findall("s"))


def test_a_name_in_a_cycle_is_broken_and_stands_near_its_arrow(tmp_path):
    species = [{"id": k, "smiles": s} for k, s in {"a": "[Pd]", "b": "c1ccccc1[Pd]Br", "c": "c1ccccc1[Pd]C",
                                                 "x": "Brc1ccccc1", "p": "Cc1ccccc1"}.items()]
    page = _draw(tmp_path, {"layout": "catalytic-cycle", "species": species, "steps": [
        {"substrates": ["a", "x"], "products": ["b"], "above": ["oxidative addition"]},
        {"substrates": ["b"], "products": ["c"], "above": ["transmetalation"]},
        {"substrates": ["c"], "products": ["a", "p"], "above": ["reductive elimination"]}]})
    name = next(t for t in page.findall("t") if _text(t).split() == ["oxidative", "addition"])
    assert "\n" in "".join(name.itertext()).strip()


def test_only_the_bonds_beside_a_repeated_unit_grow():
    from cdxml_toolkit.markush.cdxml_writer import write_cdxml
    from cdxml_toolkit.markush.compile import compile_spec

    chain = {"version": 1, "atoms": [{"id": "a", "element": "O"}, {"id": "b", "element": "C"},
                                     {"id": "l", "element": "C"}, {"id": "c", "element": "C"},
                                     {"id": "d", "element": "C"}, {"id": "e", "element": "O"}],
             "bonds": [["a", "b"], ["b", "l"], ["l", "c"], ["c", "d"], ["d", "e"]],
             "link_nodes": [{"atom": "l", "min": 2, "max": 4}]}
    fragment = ET.fromstring(write_cdxml(compile_spec(chain)["graph"], None)).find(".//fragment")
    at = _points(fragment)
    unit = next(n.get("id") for n in fragment.findall("n") if n.get("NodeType") == "LinkNode")
    lengths = {unit in (b.get("B"), b.get("E")): [] for b in fragment.findall("b")}
    for b in fragment.findall("b"):
        lengths[unit in (b.get("B"), b.get("E"))].append(math.dist(at[b.get("B")], at[b.get("E")]))
    assert max(lengths[False]) == pytest.approx(min(lengths[False]), rel=0.05)
    assert max(lengths[True]) > 1.2 * max(lengths[False])


@pytest.mark.parametrize("smiles, label, on_the_atom", [
    ("[Pd]", "Pd(0)", True), ("[Pd]", "Pd", True), ("[Pd+2]", "Pd2+", True), ("[Br-]", "Br-", True), ("N", "NH3", True),
    ("[I]", "I", False), ("[I]", "IV", False), ("[V]", "V", False), ("[O]", "O2", False), ("[Pd]", "Pd 1", False)])
def test_only_a_state_or_a_charge_joins_the_symbol_of_a_lone_atom(tmp_path, smiles, label, on_the_atom):
    page = _draw(tmp_path, {"kind": "molecule", "species": [{"id": "a", "smiles": smiles, "label": label}]})
    numbers = [_text(t) for t in page.findall("t")]
    assert numbers == ([] if on_the_atom else [label])
    assert (_text(page.find("fragment")) == label) is (on_the_atom or label == smiles.strip("[]"))


def test_a_scheme_keeps_room_for_the_state_of_a_lone_metal(tmp_path):
    _draw(tmp_path, {"species": [{"id": "a", "smiles": "[Pd]", "label": "Pd(0)"},
                                 {"id": "x", "smiles": "Brc1ccccc1", "label": "5"},
                                 {"id": "b", "smiles": "c1ccccc1[Pd]Br", "label": "6"}],
                     "steps": [{"substrates": ["a", "x"], "products": ["b"]}]})


@pytest.mark.parametrize("smiles, unasked, other", [
    (f"CC(=O)[Pd](Cl)(<-{PPH3})<-{PPH3}", 180, "cis"), (f"Br[Pd](c1ccccc1)(<-{PPH3})<-{PPH3}", 180, "cis"),
    (f"Cl[Ir]([C]=O)(<-{PPH3})<-{PPH3}", 180, "cis"),
    # Two aryl groups have to be cis to leave together.
    (f"Cc1ccc(cc1)[Pd](c1ccccc1)(<-{PPH3})<-{PPH3}", 90, "trans")])
def test_two_like_phosphines_take_the_usual_places_unless_asked(tmp_path, smiles, unasked, other):
    page = _draw(tmp_path, {"kind": "molecule", "species": [{"id": "a", "smiles": smiles},
                                                            {"id": "b", "smiles": smiles, "geometry": other}]})
    for fragment, angle in zip(page.findall("fragment"), (unasked, 270 - unasked)):
        at = _points(fragment)
        metal = at[next(n.get("id") for n in fragment.findall("n") if n.get("Element") in ("46", "77"))]
        first, second = (math.degrees(math.atan2(at[n.get("id")][1] - metal[1], at[n.get("id")][0] - metal[0]))
                         for n in fragment.findall("n") if _text(n) in ("PPh3", "Ph3P"))
        assert abs(abs((first - second + 180) % 360 - 180) - angle) < 20


@pytest.mark.parametrize("smiles", ["Cl[Pt-2](Cl)(Cl)Cl", "CC(=O)O[Rh][Rh]OC(C)=O"])
def test_every_bond_of_a_metal_shows_between_its_labels(tmp_path, smiles):
    fragment = _molecule(tmp_path, smiles)
    atoms = [dict(zip("xy", map(float, n.get("p").split()))) for n in fragment.findall("n")]
    ids = [n.get("id") for n in fragment.findall("n")]
    metals = {i for i, n in enumerate(fragment.findall("n")) if n.get("Element") in ("45", "78")}
    shown = [visible for ends, (_, _, visible) in ink(atoms, fragment, ids).bonds.items() if metals & set(ends)]
    assert shown and min(shown) > MIN_VISIBLE_BOND - 0.5


def test_a_yield_after_the_number_is_formatted_as_well(tmp_path):
    page = _draw(tmp_path, {"style": "science_aaas", "species": [{"id": "a", "smiles": "CCO", "label": "1"},
                                                                 {"id": "b", "smiles": "CC=O", "label": "3"}],
                            "steps": [{"substrates": ["a"], "products": ["b"], "yield": "85% (^{1}H NMR), E/Z > 20:1"}]})
    runs = [(s.get("face"), s.text) for t in page.findall("t") if _text(t).startswith("3") for s in t.findall("s")]
    assert ("64", "1") in runs and ("2", "E") in runs and not any("^" in text for _, text in runs)


def test_the_properties_of_a_short_structure_stand_below_its_number(tmp_path):
    _draw(tmp_path, {"kind": "molecule", "columns": 2, "numbering": "roman", "properties": True,
                     "species": [{"smiles": "CCO"}, {"smiles": "c1ccccc1"}]})


def test_a_later_group_is_aligned_on_its_own_skeleton():
    smiles = ["Cc1ccccc1", "Clc1ccccc1", *(f"CC(C)(C)OC(=O)N1CCN(CC1)c1ccc({r})cc1" for r in ("C", "OC", "Cl")),
              "CC(C)(C)OC(=O)N1CCN(CC1)c1ccccn1"]
    records = [{"compound_id": f"c{i}", "label": str(i), "smiles": s, "group": "A" if i < 2 else "B"}
               for i, s in enumerate(smiles)]
    prepared, warnings = prepare(records, {})
    assert not warnings
    ways = []
    for item in prepared[2:]:
        mol = Chem.MolFromSmiles(item["input"]["smiles"])
        carbonyl, ring = mol.GetSubstructMatch(Chem.MolFromSmarts("C(=O)N1CCN(c)CC1"))[::len("CONCCNc") - 1][:2]
        ways.append(item["coords"][ring][0] > item["coords"][carbonyl][0])
    assert len(set(ways)) == 1


def test_a_protecting_group_of_every_compound_keeps_its_label():
    species = [{"id": str(i), "smiles": f"Cc1ccc(cc1)S(=O)(=O)NC({r})C=C"} for i, r in enumerate(("C", "c1ccccc1"))]
    plan = {s["id"]: ([("Ts", Chem.MolFromSmiles(s["smiles"]).GetSubstructMatch(Chem.MolFromSmarts("Cc1ccc(cc1)S(=O)=O")))],
                      ()) for s in species}
    assert set(_without_the_core(plan, species, {})) == {"0", "1"}
