"""Chair, boat and endo/exo transition states of a mechanism brief.

The expected products are literature outcomes written as SMILES by hand, not taken from the tool. In the
extended zigzag form of the chain, syn puts both side groups on one face and anti on opposite faces.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest
from rdkit import Chem

from cdxml_toolkit.mcp_runtime import figure_transition_state
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
from cdxml_toolkit.templates import transition_states

ALDEHYDE = "O=Cc1ccccc1"
ALDOL_RING = [["e", 1], ["e", 3], ["e", 4], ["e", 7], ["a", 1], ["a", 0]]
Z_ENOLATE, E_ENOLATE = "CB(C)O/C(CC)=C\\C", "CB(C)O/C(CC)=C/C"
SYN_ALDOL, ANTI_ALDOL = "CCC(=O)[C@H](C)[C@@H](O)c1ccccc1", "CCC(=O)[C@H](C)[C@H](O)c1ccccc1"
SYN_CROTYL, ANTI_CROTYL = "C=C[C@H](C)[C@@H](O)c1ccccc1", "C=C[C@@H](C)[C@@H](O)c1ccccc1"
CROTYL_RING = [["e", 4], ["e", 3], ["e", 2], ["e", 1], ["a", 1], ["a", 0]]
# cis-5-Norbornene-endo- and -exo-2,3-dicarboxylic anhydride, PubChem CID 2723766 and 637794.
ENDO, EXO = "C1[C@@H]2C=C[C@H]1[C@@H]3[C@H]2C(=O)OC3=O", "C1[C@@H]2C=C[C@H]1[C@H]3[C@@H]2C(=O)OC3=O"
DIENE, ANHYDRIDE = "C1C=CC=C1", "O=C1C=CC(=O)O1"
DA_RING = [["e", 1], ["e", 2], ["e", 3], ["e", 4], ["a", 2], ["a", 3]]
CHAIN = [["e", i] for i in range(1, 7)]


def _brief(product, enolate, partner=None, moves=None, **state):
    species = [{"id": "e", "smiles": enolate}, {"id": "p", "smiles": product}]
    if partner:
        species.append({"id": "a", "smiles": partner})
    step = {"substrates": ["e", "a"] if partner else ["e"], "products": ["p"], "transition_state": state}
    if moves:
        step["moves"] = [{"from": _end(a), "to": _end(b)} for a, b in moves]
    return {"kind": "mechanism", "species": species, "steps": [step]}


def _end(where):
    species, *atoms = where
    return {"species": species, "atom": atoms[0]} if len(atoms) == 1 else {"species": species, "bond": atoms}


def _draw(tmp_path, *args, **kwargs):
    path = tmp_path / "state.cdxml"
    result = draw_figure(_brief(*args, **kwargs), str(path))
    return result, ET.parse(path).getroot() if path.exists() else None


@pytest.mark.parametrize("enolate, partner, ring, shape, right, wrong, relation", [
    (Z_ENOLATE, ALDEHYDE, ALDOL_RING, "chair", SYN_ALDOL, None, "syn"),
    (E_ENOLATE, ALDEHYDE, ALDOL_RING, "chair", ANTI_ALDOL, SYN_ALDOL, "anti"),
    (Z_ENOLATE, ALDEHYDE, ALDOL_RING, "boat", ANTI_ALDOL, None, "anti"),
    ("C/C=C/CB(OC)OC", ALDEHYDE, CROTYL_RING, "chair", ANTI_CROTYL, None, "anti"),
    ("C/C=C\\CB(OC)OC", ALDEHYDE, CROTYL_RING, "chair", SYN_CROTYL, None, "syn"),
    (DIENE, ANHYDRIDE, DA_RING, "endo", ENDO, EXO, None),
    (DIENE, ANHYDRIDE, DA_RING, "exo", EXO, ENDO, None),
    # Crotyl propenyl ethers: E,E gives syn and E,Z anti in the zigzag form, through the chair.
    ("C/C=C/CO/C=C/C", None, CHAIN, "chair", "C=C[C@@H](C)[C@H](C)C=O", None, "syn"),
    ("C/C=C/CO/C=C\\C", None, CHAIN, "chair", "C=C[C@@H](C)[C@@H](C)C=O", None, "anti"),
])
def test_the_shape_gives_the_known_product(tmp_path, enolate, partner, ring, shape, right, wrong, relation):
    result, _ = _draw(tmp_path, right, enolate, partner, shape=shape, ring=ring)
    assert result["ok"] and result["checks_passed"], result["warnings"]
    entry = result["transition_states"][0]
    assert entry["product_check"] == "matches"
    assert entry.get("relation") == relation
    assert not any("axial" in text for text in result["warnings"])
    if wrong:
        (tmp_path / "state.cdxml").unlink()
        result, _ = _draw(tmp_path, wrong, enolate, partner, shape=shape, ring=ring)
        assert not result["ok"] or any("axial" in text for text in result["warnings"])


@pytest.mark.parametrize("substrate, product", [
    ("C=C[C@H](C)[C@@H](C)C=C", "C/C=C/CC/C=C/C"),     # dl gives E,E
    ("C=C[C@H](C)[C@H](C)C=C", "C/C=C\\CC/C=C/C"),     # meso gives E,Z
])
def test_a_cope_rearrangement_keeps_to_doering_and_roth(tmp_path, substrate, product):
    ring = [["e", i] for i in (0, 1, 2, 4, 6, 7)]
    result, _ = _draw(tmp_path, "CC=CCCC=CC", substrate, shape="chair", ring=ring)
    drawn = result["transition_states"][0]["product_drawn"]
    assert Chem.CanonSmiles(drawn) == Chem.CanonSmiles(product)


@pytest.mark.parametrize("enolate, ring, partner, product, relation", [
    ("[Li]O/C(C(C)(C)C)=C\\C", [["e", 0], ["e", 1], ["e", 2], ["e", 7], ["a", 1], ["a", 0]], ALDEHYDE,
     "CC(C)(C)C(=O)C(C)C(O)c1ccccc1", "syn"),
    ("Cl[Ti](Cl)(Cl)O/C(c1ccccc1)=C\\C", [["e", 1], ["e", 4], ["e", 5], ["e", 12], ["a", 1], ["a", 0]], "O=CC(C)C",
     "CC(C)C(O)C(C)C(=O)c1ccccc1", "syn"),
    ("[Li]O/C([1*])=C\\[2*]", [["e", 0], ["e", 1], ["e", 2], ["e", 4], ["a", 1], ["a", 0]], "O=C[3*]",
     "[1*]C(=O)C([2*])C(O)[3*]", "syn"),
    ("[Li]OC1=CCCCC1", [["e", i] for i in range(4)] + [["a", 1], ["a", 0]], ALDEHYDE,
     "O=C1CCCCC1C(O)c1ccccc1", "anti"),
])
def test_lithium_and_titanium_enolates_and_r_groups(tmp_path, enolate, ring, partner, product, relation):
    result, _ = _draw(tmp_path, product, enolate, partner, shape="chair", ring=ring)
    assert result["checks_passed"], result["warnings"]
    assert result["transition_states"][0]["relation"] == relation
    assert any("without configuration" in text for text in result["warnings"])


def test_the_forming_and_breaking_bonds_are_dashed_in_a_bracket(tmp_path):
    result, root = _draw(tmp_path, ANTI_ALDOL, E_ENOLATE, ALDEHYDE, shape="chair", ring=ALDOL_RING, label="TS")
    assert result["checks_passed"], result["warnings"]
    dashed = [b for b in root.iter("b") if b.get("Display") == "Dash"]
    partial = [b for b in root.iter("b") if b.get("Display2") == "Dash"]
    lines = [a for a in root.iter("arrow") if a.get("ArrowheadHead") == "None" and a.get("LineType") == "Dashed"]
    # B-O breaks, C=C and C=O become single; C-C and O-B form and O-C becomes double.
    assert (len(dashed), len(partial), len(lines)) == (1, 2, 3)
    # ChemDraw calls the side to the left of the bond, as seen on the page, "Right"; the second line is inside,
    # unless an atom lies there.
    points = {n.get("id"): tuple(map(float, n.get("p").split())) for n in root.iter("n") if n.get("p")}
    corners = [points[b.get(end)] for b in (*dashed, *partial) for end in ("B", "E")]
    middle = [sum(p[k] for p in corners) / len(corners) for k in (0, 1)]
    for bond in partial:
        (ax, ay), (bx, by) = points[bond.get("B")], points[bond.get("E")]
        inside = (bx - ax) * (middle[1] - ay) - (by - ay) * (middle[0] - ax)
        if bond.get("DoublePosition") != ("Right" if inside < 0 else "Left"):
            length, sign = math.dist((ax, ay), (bx, by)), 1 if inside > 0 else -1
            line = [(x - sign * (by - ay) / length * 2.7, y + sign * (bx - ax) / length * 2.7)
                    for x, y in ((ax + (bx - ax) * k / 8, ay + (by - ay) * k / 8) for k in range(9))]
            others = [p for i, p in points.items() if i not in (bond.get("B"), bond.get("E"))]
            assert min(math.dist(p, q) for p in line for q in others) < 0.6 * length
    assert len([g for g in root.iter("graphic") if g.get("BracketType")]) == 2
    texts = ["".join(t.itertext()).strip() for t in root.iter("t")]
    assert "TS" in texts and any("\u2021" in text for text in texts)


def test_the_moves_give_the_ring_and_run_clear(tmp_path):
    moves = [(("e", 0, 1), ("e", 1, 2)), (("e", 2, 4), ("e", 4, 6)), (("e", 6, 7), ("e", 0))]
    result, root = _draw(tmp_path, "C/C=C/CC/C=C/C", "C=C[C@H](C)[C@@H](C)C=C", moves=moves, shape="chair")
    assert result["checks_passed"], result["warnings"]
    assert result["arrows"]["count"] == 3 and len(list(root.iter("curve"))) == 3
    (tmp_path / "state.cdxml").unlink()
    result, root = _draw(tmp_path, "C/C=C/CC/C=C/C", "C=C[C@H](C)[C@@H](C)C=C", moves=moves, shape="chair", arrows=False)
    assert result["checks_passed"] and not list(root.iter("curve"))


def test_map_numbers_name_the_ring_and_a_place_can_be_asked_for(tmp_path):
    crotyl, aldehyde = "C/[CH:3]=[CH:2]/[CH2:1][B:6](OC)OC", "[O:5]=[CH:4]c1ccccc1"
    result, _ = _draw(tmp_path, ANTI_CROTYL, crotyl, aldehyde, shape="chair", ring=[6, 1, 2, 3, 4, 5])
    assert result["checks_passed"], result["warnings"]
    (tmp_path / "state.cdxml").unlink()
    result, _ = _draw(tmp_path, SYN_CROTYL, crotyl, aldehyde, shape="chair", ring=[6, 1, 2, 3, 4, 5], axial=[4])
    entry = result["transition_states"][0]
    assert entry["product_check"] == "matches"
    assert {"species": "a", "atom": 2, "position": "axial"} in entry["positions"]
    (tmp_path / "state.cdxml").unlink()
    result, _ = _draw(tmp_path, ANTI_CROTYL, crotyl, aldehyde, shape="chair", ring=[6, 1, 2, 3, 4, 5], axial=[4])
    assert not result["ok"] and "another stereoisomer" in result["errors"][0]


@pytest.mark.parametrize("state, message", [
    ({"shape": "twist", "ring": ALDOL_RING}, "shape must be one of"),
    ({"shape": "chair", "ring": ALDOL_RING[:5]}, "six atoms"),
    ({"shape": "chair", "ring": ALDOL_RING, "axis": 1}, "unknown keys"),
    ({"shape": "endo", "ring": ALDOL_RING}, "Diels-Alder"),
    ({"shape": "chair", "ring": [["e", 0], *ALDOL_RING[1:]]}, "neighbours in the ring"),
    ({"shape": "chair"}, "needs moves"),
])
def test_a_shape_that_cannot_be_drawn_is_refused(tmp_path, state, message):
    result, _ = _draw(tmp_path, SYN_ALDOL, Z_ENOLATE, ALDEHYDE, **state)
    assert not result["ok"] and message in " ".join(result["errors"])


def test_checks_fail_for_another_compound_and_for_open_double_bonds(tmp_path):
    result, _ = _draw(tmp_path, "CCCCCC=O", "C/C=C/CO/C=C/C", shape="chair", ring=CHAIN)
    assert result["transition_states"][0]["product_check"] == "other compound" and not result["checks_passed"]
    (tmp_path / "state.cdxml").unlink()
    result, _ = _draw(tmp_path, "C=CC(C)C(C)C=O", "CC=CCOC=CC", shape="chair", ring=CHAIN)
    assert not result["checks_passed"] and any("E or Z" in text for text in result["warnings"])


def test_an_aromatic_claisen_accepts_the_phenol(tmp_path):
    result, _ = _draw(tmp_path, "C=CC(C)c1ccccc1O", "c1ccccc1OC/C=C/C", shape="chair",
                      ring=[["e", i] for i in (0, 5, 6, 7, 8, 9)])
    assert result["checks_passed"], result["warnings"]


def test_the_check_reads_the_saved_positions(tmp_path):
    """Swapping two groups, or moving one substrate, in the file is noticed."""
    brief = _brief(SYN_ALDOL, Z_ENOLATE, ALDEHYDE, shape="chair", ring=ALDOL_RING)
    step = {**brief["steps"][0], "moves": []}
    state = figure_transition_state.build(step, {s["id"]: s["smiles"] for s in brief["species"]})
    ids = figure_transition_state.R._IDGen(1)
    root = ET.Element("page")
    for fragment in state.fragments.values():
        element, names = figure_transition_state.fragment_element(fragment, ids)
        root.append(element)
        state.nodes.update(zip(fragment.shape.model, names))
    assert figure_transition_state.report(state, 1, root)[2]
    by_id = {n.get("id"): n for n in root.iter("n")}
    centre = state.number["a", 1]
    phenyl, hydrogen = (next(k for k in state.model.reaction.substituents[centre] if (
        state.model.reaction.mol.GetAtomWithIdx(k).GetAtomicNum() == 1) == wanted) for wanted in (False, True))
    first, second = by_id[state.nodes[phenyl]], by_id[state.nodes[hydrogen]]
    places = first.get("p"), second.get("p")
    first.set("p", places[1]), second.set("p", places[0])
    assert not figure_transition_state.report(state, 1, root)[2]
    first.set("p", places[0]), second.set("p", places[1])
    for atom, node in state.nodes.items():
        if node in by_id and atom in {k for (species, _), k in state.number.items() if species == "a"}:
            x, y = map(float, by_id[node].get("p").split())
            by_id[node].set("p", f"{x + 20:.2f} {y:.2f}")
    assert not figure_transition_state.report(state, 1, root)[2]


def test_equal_input_gives_the_same_view_of_an_even_chair():
    mol = Chem.AddHs(Chem.MolFromSmiles("C/C=C/CO/C=C/C"), onlyOnAtoms=list(range(1, 7)))
    item = transition_states.reaction(mol, list(range(1, 7)))
    model = transition_states.model(item, "chair", {}, [])
    first, second = (transition_states.views(model)[0] for _ in range(2))
    assert first.cost == second.cost
    ring = [model.places[i] for i in item.ring]
    lengths = [math.dist(a, b) for a, b in zip(ring, ring[1:] + ring[:1])]
    assert max(lengths) < 1.5 * min(lengths)


def test_a_ring_of_arrows_that_cannot_be_drawn_flat_is_reported(tmp_path):
    brief = {"kind": "mechanism",
             "species": [{"id": "a", "smiles": "C=C/C=C/CCC=C"}, {"id": "p", "smiles": "C1=CC2CCC2CC1"}],
             "steps": [{"substrates": ["a"], "products": ["p"], "moves": [
                 {"from": {"species": "a", "bond": [0, 1]}, "to": {"species": "a", "bond": [1, 2]}},
                 {"from": {"species": "a", "bond": [2, 3]}, "to": {"species": "a", "atom": 6}},
                 {"from": {"species": "a", "bond": [6, 7]}, "to": {"species": "a", "atom": 0}}]}]}
    result = draw_figure(brief, str(tmp_path / "flat.cdxml"))
    assert any("drawn unfolded" in text for text in result["warnings"])


def _mapped(tmp_path, substrates, products, shape):
    """Draw a step whose ring atoms carry the map numbers 1 to 6."""
    species = [{"id": f"s{k}", "smiles": text} for k, text in enumerate(substrates)]
    species += [{"id": f"p{k}", "smiles": text} for k, text in enumerate(products)]
    step = {"substrates": [f"s{k}" for k in range(len(substrates))],
            "products": [f"p{k}" for k in range(len(products))],
            "transition_state": {"shape": shape, "ring": [1, 2, 3, 4, 5, 6]}}
    path = tmp_path / "mapped.cdxml"
    result = draw_figure({"kind": "mechanism", "species": species, "steps": [step]}, str(path))
    return result, ET.parse(path).getroot() if path.exists() else None


@pytest.mark.parametrize("substrates, products, shape, drawn", [
    # An N-H imine has no E/Z that has to be written.
    (["CCC/[CH:1]=[CH:2]/[CH2:3][O:4][C:5](C(Cl)(Cl)Cl)=[NH:6]"], ["C=CC(CCC)NC(=O)C(Cl)(Cl)Cl"], "chair", None),
    # A hydrogen moves: only one double bond is among the bonds that break.
    (["CC(C)O[Al:1](OC(C)C)[O:2][C:3](C)(C)[H:4]", "[O:6]=[C:5](C)c1ccccc1"],
     ["CC(C)O[Al](OC(C)C)OC(C)c1ccccc1", "CC(C)=O"], "chair", None),
    (["CS[C:5](=[S:6])[O:4][CH:3](C)[C:2](C)(C)[H:1]"], ["CC=C(C)C", "CSC(=O)S"], "chair", None),
    (["[H:1][O:2][C:3](=O)[CH2:4][C:5](C)=[O:6]"], ["O=C=O", "C=C(O)C"], "boat", None),
    # A carbonyl that is bound to boron already.
    (["C/[CH:4]=[C:3](\\CC)[O:2][B-:1](C)(C)[O+:6]=[CH:5]c1ccccc1"], ["CCC(=O)C(C)C(OB(C)C)c1ccccc1"], "chair", None),
    # cis-1,2-Divinylcyclobutane gives cis,cis-cycloocta-1,5-diene, not a strained trans ring.
    (["[CH2:1]=[CH:2][C@H:3]1CC[C@H:4]1[CH:5]=[CH2:6]"], ["C1=CCCC=CCC1"], "boat", "C1C/C=C\\CC/C=C\\1"),
    # Chirality transfer: the new bond forms on the face of the allyl unit that the oxygen leaves.
    (["C/[CH:1]=[CH:2]/[C@@H:3](C)[O:4][C:5](OCC)=[CH2:6]"], ["C/C=C/C(C)CC(=O)OCC"], "chair",
     "C/C=C/[C@H](C)CC(=O)OCC"),
    # E,E-Hexadiene and maleic anhydride, endo: all four groups on one face.
    (["C/[CH:1]=[CH:2]/[CH:3]=[CH:4]/C", "O=C1[CH:5]=[CH:6]C(=O)O1"], ["CC1C=CC(C)C2C1C(=O)OC2=O"], "endo",
     "C[C@H]1C=C[C@@H](C)[C@@H]2[C@H]1C(=O)OC2=O"),
])
def test_ordinary_reactions_pass_uncrowded(tmp_path, substrates, products, shape, drawn):
    result, _ = _mapped(tmp_path, substrates, products, shape)
    assert result["ok"], result["errors"]
    assert result["checks_passed"], result["warnings"]
    assert not any("crowded" in text for text in result["warnings"])
    found = result["transition_states"][0]["product_drawn"]
    assert ":" not in found
    if drawn:
        mirrored = drawn.replace("@@", "#").replace("@", "@@").replace("#", "@")
        assert Chem.CanonSmiles(found) in {Chem.CanonSmiles(drawn), Chem.CanonSmiles(mirrored)}


def test_a_centre_beside_the_ring_keeps_its_wedge(tmp_path):
    result, root = _mapped(tmp_path, ["C[B:1](C)[O:2]/[C:3](CC)=[CH:4]\\C", "[O:6]=[CH:5][C@@H](C)c1ccccc1"],
                           ["CCC(=O)[C@H](C)[C@@H](O)[C@@H](C)c1ccccc1"], "chair")
    assert result["checks_passed"], result["warnings"]
    state = next(f for f in root.iter("fragment") if any(b.get("Display") == "Dash" for b in f.iter("b")) is False
                 and any(b.get("Display2") == "Dash" for b in f.iter("b")))
    assert [b for b in state.iter("b") if "Wedge" in b.get("Display", "") and b.get("BoldWidth") is None]


def test_an_oxidised_product_is_another_compound(tmp_path):
    result, _ = _draw(tmp_path, "C=CC(C)C(=O)c1ccccc1", "C/C=C/CB(OC)OC", ALDEHYDE, shape="chair", ring=CROTYL_RING)
    assert result["transition_states"][0]["product_check"] == "other compound" and not result["checks_passed"]


def test_a_crowded_diels_alder_complex_is_drawn_apart(tmp_path):
    result, _ = _draw(tmp_path, "O=C1OC(=O)C2C1C1c3ccccc3C2c2ccccc21", "c1ccc2cc3ccccc3cc2c1", ANHYDRIDE, shape="endo",
                      ring=[["e", 4], ["e", 5], ["e", 10], ["e", 11], ["a", 2], ["a", 3]])
    assert result["checks_passed"], result["warnings"]
