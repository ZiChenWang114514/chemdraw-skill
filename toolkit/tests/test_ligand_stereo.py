"""Allenes, cumulenes, spiro atoms and biaryl axes: drawn with wedges, read back, compared, named and edited."""

import random
import re
import xml.etree.ElementTree as ET

import pytest

Chem = pytest.importorskip("rdkit.Chem")

import numpy as np  # noqa: E402
from rdkit.Chem import rdCIPLabeler  # noqa: E402

from cdxml_toolkit import ligand_stereo  # noqa: E402
from cdxml_toolkit.cdxml_builder import mol_to_cdxml  # noqa: E402
from cdxml_toolkit.chemistry_diff import structural_diff  # noqa: E402
from cdxml_toolkit.chemistry_semantics import (  # noqa: E402
    full_cxsmiles, mol_for_picture, mol_from_smiles, read_molecules, semantic_key,
)
from cdxml_toolkit.mcp_runtime import figure_draw  # noqa: E402
from cdxml_toolkit.mcp_runtime.chemistry_compare import compare_molecules  # noqa: E402
from cdxml_toolkit.naming import mol_builder  # noqa: E402
from cdxml_toolkit.render.depiction import compute_coords  # noqa: E402
from cdxml_toolkit.resolve.stereo_check import with_named_axes  # noqa: E402
from cdxml_toolkit.vision.stereo_audit import apply_stereo_ops  # noqa: E402

PHOSPHATE = "O=P1(O)Oc2ccc3ccccc3c2-c2c(ccc3ccccc23)O1"
AMIDITE = "CN(C)P1Oc2ccc3ccccc3c2-c2c(ccc3ccccc23)O1"
BINOL = "Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12"

PAIRS = [
    ("CC=[C@]=CC", "CC=[C@@]=CC"),
    ("NC(Br)=[C@]=C(O)C", "NC(Br)=[C@@]=C(O)C"),
    ("CCCCCCCCCCCC=[C@]=CCCCC(=O)O", "CCCCCCCCCCCC=[C@@]=CCCCC(=O)O"),
    ("C1CCCC=[C@]=CCC1", "C1CCCC=[C@@]=CCC1"),
    ("CC=C=[C@]=C=CC", "CC=C=[C@@]=C=CC"),
    ("O=C1CC[C@]2(C1)CCC(=O)C2", "O=C1CC[C@@]2(C1)CCC(=O)C2"),
    ("Oc1cccc2CC[C@]3(CCc4cccc(O)c34)c12", "Oc1cccc2CC[C@@]3(CCc4cccc(O)c34)c12"),
    ("C/C=C=C=C/C", "C/C=C=C=C\\C"),
    ("C/C=C1/CC[C@H](C)CC1", "C/C=C1/CC[C@@H](C)CC1"),
    ("C[C@H]1CC[C@]2(CC1)CC[C@@H](C)CC2", "C[C@H]1CC[C@@]2(CC1)CC[C@@H](C)CC2"),
    ("CCOC(=O)C(C)=[C@]=CC(C)(C)C", "CCOC(=O)C(C)=[C@@]=CC(C)(C)C"),
    ("CC=[C@]=C1CC[C@H](C)CC1", "CC=[C@@]=C1CC[C@H](C)CC1"),
    ("CC=[C@]=C1CCC(=[C@]=CC)CC1", "CC=[C@]=C1CCC(=[C@@]=CC)CC1"),
    ("C[C@H]1CCC(=[C@]=C2CC[C@H](C)CC2)CC1", "C[C@H]1CCC(=[C@@]=C2CC[C@H](C)CC2)CC1"),
    (f"{BINOL} |wU:10.10|", f"{BINOL} |wU:10.11|"),
    (f"{PHOSPHATE} |wU:13.13|", f"{PHOSPHATE} |wD:13.13|"),
    (f"{AMIDITE} |wU:14.14|", f"{AMIDITE} |wD:14.14|"),
    ("C1Cc2ccc(C)c(C)c2-c2c1ccc(C)c2C |wU:9.9|", "C1Cc2ccc(C)c(C)c2-c2c1ccc(C)c2C |wD:9.9|"),
]


def _drawing(cdxml):
    """Positions, atomic numbers and bonds (narrow end, other end, order, height) of the only structure."""
    root = ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", cdxml).encode())
    xy = {n.get("id"): np.array([float(v) for v in n.get("p").split()]) * (1, -1) for n in root.iter("n")}
    element = {n.get("id"): int(n.get("Element", "6")) for n in root.iter("n")}
    bonds = []
    for b in root.iter("b"):
        ends, display = (b.get("B"), b.get("E")), b.get("Display", "")
        ends = ends[::-1] if display.endswith("End") else ends
        height = 1 if display.startswith("Wedge") and "Hash" not in display else -1 if "Hash" in display else 0
        bonds.append((*ends, b.get("Order", "1"), height))
    return xy, element, bonds


@pytest.mark.parametrize("smiles, sign", [("NC(Br)=[C@]=C(O)C", 1), ("NC(Br)=[C@@]=C(O)C", -1)])
def test_the_drawn_allene_has_the_handedness_of_the_smiles(smiles, sign):
    # OpenSMILES reads NC(Br)=[C@]=C(O)C as N[C@](Br)(O)C: from N, the atoms Br, O, C run counterclockwise.
    xy, element, bonds = _drawing(mol_to_cdxml(mol_from_smiles(smiles)))
    heights = {wide: height for _, wide, _, height in bonds if height}
    drawn = {element[a]: a for a in xy if element[a] != 6}
    degree = {a: sum(a in bond[:2] for bond in bonds) for a in xy}
    methyl = next(a for a, b, order, _ in bonds + [(b, a, o, h) for a, b, o, h in bonds]
                  if order == "1" and degree[a] == 1 and element[a] == element[b] == 6)
    points = [np.append(xy[a] / 14.4, heights.get(a, 0)) for a in (drawn[7], drawn[35], drawn[8], methyl)]
    assert sorted(heights.values()) == [-1, 1]
    # Seen from the first point the others run counterclockwise when this triple product is negative.
    volume = np.linalg.det(np.array(points[1:]) - points[0])
    assert np.sign(-volume) == sign


@pytest.mark.parametrize("pair", PAIRS, ids=lambda pair: pair[0])
def test_both_configurations_are_drawn_read_back_and_told_apart(pair):
    keys = [semantic_key(mol_from_smiles(smiles)) for smiles in pair]
    assert keys[0] != keys[1]
    for smiles, key in zip(pair, keys):
        mol = mol_from_smiles(smiles)
        assert [semantic_key(found) for found in read_molecules(mol_to_cdxml(mol))] == [key]
        assert semantic_key(mol_from_smiles(full_cxsmiles(mol))) == key
        for seed in range(4):
            order = list(range(mol.GetNumAtoms()))
            random.Random(seed).shuffle(order)
            assert semantic_key(Chem.RenumberAtoms(mol, order)) == key


@pytest.mark.parametrize("smiles", ["CC=[C@]=CC", "O=C1CC[C@]2(C1)CCC(=O)C2", "C/C=C=C=C\\C", f"{PHOSPHATE} |wD:13.13|"])
def test_a_figure_shows_the_configuration_and_passes(tmp_path, smiles):
    path = tmp_path / "f.cdxml"
    result = figure_draw.draw_figure({"kind": "molecule", "species": [{"id": "a", "smiles": smiles}]}, str(path))
    assert result["ok"] and result["checks_passed"] and not result["warnings"]
    text = path.read_text(encoding="utf-8")
    assert ("Wedge" in text) == ("@" in smiles or "|" in smiles)
    assert [semantic_key(mol) for mol in read_molecules(text)] == [semantic_key(mol_from_smiles(smiles))]


def test_the_sides_of_a_butatriene_are_those_of_the_smiles():
    for smiles, opposite in (("C/C=C=C=C/C", True), ("C/C=C=C=C\\C", False)):
        xy, _, bonds = _drawing(mol_to_cdxml(mol_from_smiles(smiles)))
        joined = {a: [b for bond in bonds for a_, b in (bond[:2], bond[1::-1]) if a_ == a] for a in xy}
        first, last = (a for a in xy if len(joined[a]) == 1)
        begin, end = joined[first][0], joined[last][0]
        along = xy[end] - xy[begin]

        def side(point, base):
            way = point - base
            return along[0] * way[1] - along[1] * way[0]

        assert (side(xy[first], xy[begin]) * side(xy[last], xy[end]) < 0) == opposite


@pytest.mark.parametrize("one, other, same", [
    ("[H]C(C)=[C@]=C([H])CO", "CC=[C@@]=CCO", True),  # the hydrogen is written first, the methyl group second
    ("CC=[C@]=C1CC[C@H](C)CC1", "CC=[C@@]=C1CC[C@@H](C)CC1", True),  # two marks that depend on each other
    ("CC=[C@]=C1CC[C@H](C)CC1", "CC=[C@@]=C1CC[C@H](C)CC1", False),
    ("CC=[C@]=C1CCC(C)CC1", "CC=C=C1CCC(C)CC1", True),  # one of them alone means nothing
    ("CC=[C@]=C1CCCCC1", "CC=C=C1CCCCC1", True),
])
def test_marks_that_say_the_same(one, other, same):
    assert (semantic_key(mol_from_smiles(one)) == semantic_key(mol_from_smiles(other))) == same


@pytest.mark.parametrize("smiles, label", [
    ("CC=[C@]=C1CC[C@H](C)CC1", None),  # C4 has two equal ring arms, so neither R nor S
    ("C1CCO[C@]2(C1)CCCCO2", "S"),
])
def test_descriptors_do_not_depend_on_the_atom_order(smiles, label):
    mol = mol_from_smiles(smiles)
    for seed in range(4):
        order = list(range(mol.GetNumAtoms()))
        random.Random(seed).shuffle(order)
        found = ligand_stereo.descriptors(Chem.RenumberAtoms(mol, order))
        assert {own for _, own in found} == {label}


@pytest.mark.parametrize("smiles", ["CC=[C@]=CCO |&1:2|", "O=C1CC[C@]2(C1)CCC(=O)C2 |o1:4|"])
def test_an_and_or_group_that_cannot_be_drawn_is_refused(tmp_path, smiles):
    result = figure_draw.draw_figure({"kind": "molecule", "species": [{"id": "a", "smiles": smiles}]},
                                     str(tmp_path / "f.cdxml"))
    assert not result["ok"] and "AND/OR" in str(result["errors"])


def test_pictures_show_the_wedge_of_an_allene():
    mol = mol_from_smiles("CC=[C@]=CCO")
    compute_coords(mol)
    ways = [bond.GetBondDir() for bond in mol_for_picture(mol).GetBonds()]
    assert sum(way in (Chem.BondDir.BEGINWEDGE, Chem.BondDir.BEGINDASH) for way in ways) == 1


def test_the_inner_carbons_of_a_chain_are_written():
    assert mol_to_cdxml(mol_from_smiles("CC=C=CC")).count(">C<") == 1
    assert mol_to_cdxml(mol_from_smiles("CC=CC")).count(">C<") == 0


@pytest.mark.parametrize("smiles", ["Oc1ccc2ccccc2c1-c1c(N)ccc2ccccc12", "COc1cccc(F)c1-c1c(Cl)cccc1Br"])
def test_a_wedge_in_the_extension_means_the_same_for_a_bridged_axis(smiles):
    """The rule for the axes RDKit does not read, held against the CIP labels of those it does read."""
    mol = Chem.MolFromSmiles(smiles)
    for seed in range(4):
        order = list(range(mol.GetNumAtoms()))
        random.Random(seed).shuffle(order)
        text = Chem.MolToSmiles(Chem.RenumberAtoms(mol, order), canonical=False)
        read = Chem.MolFromSmiles(text)
        a, b = read.GetSubstructMatch(Chem.MolFromSmarts("c-!@c"))
        near = [[n.GetIdx() for n in read.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() != j] for i, j in ((a, b), (b, a))]
        axis = ligand_stereo.Element(ligand_stereo.AXIS, (a, b), (a, a, b, b), tuple(near[0] + near[1]))
        numbers = ligand_stereo._Text(text).bonds
        rows = []
        for narrow, ligand in zip(axis.anchors, axis.ligands):
            wedged = Chem.MolFromSmiles(f"{text} |wU:{narrow}.{numbers.index(frozenset((narrow, ligand)))}|")
            rdCIPLabeler.AssignCIPLabels(wedged)
            sign = ligand_stereo._wedge_sign(axis, narrow, ligand, {i: i for i in range(read.GetNumAtoms())})
            rows.append((sign, wedged.GetBondBetweenAtoms(a, b).GetProp("_CIPCode")))
        assert len(set(rows)) == 2 and len({sign for sign, _ in rows}) == 2


def _chemscript_available():
    try:
        from cdxml_toolkit.chemdraw.chemscript_bridge import ChemScriptBridge
        ChemScriptBridge()
        return True
    except Exception:
        return False


needs_chemscript = pytest.mark.skipif(not _chemscript_available(),
                                      reason="compare_molecules reads the identities from ChemScript")


def test_the_diff_sees_the_enantiomers():
    for one, other in (PAIRS[0], PAIRS[5], PAIRS[11]):
        assert structural_diff(one, other)["stereo_changes"]
        assert not structural_diff(one, one)["stereo_changes"]


@needs_chemscript
def test_the_comparison_sees_the_enantiomers():
    for one, other in (PAIRS[0], PAIRS[5], PAIRS[11]):
        assert compare_molecules(one, other)["ok"]


@pytest.mark.parametrize("name, flat, expected", [
    ("(R)-BINOL", BINOL, f"{BINOL} |wU:10.11|"),
    ("(S)-BINOL", BINOL, f"{BINOL} |wU:10.10|"),
    ("(M)-BINOL", BINOL, f"{BINOL} |wU:10.11|"),
    ("(R)-penta-2,3-diene", "CC=C=CC", "CC=[C@]=CC"),
    ("(S)-SPINOL", "Oc1cccc2CCC3(CCc4cccc(O)c34)c12", "Oc1cccc2CC[C@]3(CCc4cccc(O)c34)c12"),
    ("(E)-hexa-2,3,4-triene", "CC=C=C=CC", "C/C=C=C=C/C"),
    ("(R)-1,1'-binaphthyl-2,2'-diyl hydrogen phosphate", PHOSPHATE, f"{PHOSPHATE} |wD:13.13|"),
])
def test_a_name_sets_its_axis(name, flat, expected):
    found = with_named_axes(name, flat)
    assert semantic_key(mol_from_smiles(found)) == semantic_key(mol_from_smiles(expected))


@pytest.mark.parametrize("base", ["BINAP", "BINOL", "SEGPHOS", "H8-BINOL", "SPINOL", "MonoPhos", "TRIP", "SIPHOS"])
def test_named_ligands_have_the_axis_of_their_descriptor(monkeypatch, base):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")
    monkeypatch.setattr(mol_builder, "_get_cs", lambda: None)
    found = [mol_builder.resolve_compound(f"({letter})-{base}") for letter in "RS"]
    assert all(result["ok"] for result in found)
    assert semantic_key(mol_from_smiles(found[0]["smiles"])) != semantic_key(mol_from_smiles(found[1]["smiles"]))
    for result, letter in zip(found, "RS"):
        mol = mol_from_smiles(result["smiles"])
        rdCIPLabeler.AssignCIPLabels(mol)
        axis = [{"M": "R", "P": "S"}[b.GetProp("_CIPCode")] for b in mol.GetBonds() if b.HasProp("_CIPCode")]
        assert axis + [label for _, label in ligand_stereo.descriptors(mol)] == [letter]


@pytest.mark.parametrize("smiles, op, expected", [
    ("CC=C=CC", {"op": "set_rs", "atom": 2, "label": "R"}, "CC=[C@]=CC"),
    ("CC=[C@]=CC", {"op": "invert", "atom": 2}, "CC=[C@@]=CC"),
    ("CC=[C@]=CC", {"op": "clear_stereo", "atom": 2}, "CC=C=CC"),
    ("CC=C=C=CC", {"op": "set_ez", "atoms": [2, 3], "label": "Z"}, "C/C=C=C=C\\C"),
    (PHOSPHATE, {"op": "set_rs", "atom": 14, "label": "R"}, f"{PHOSPHATE} |wD:13.13|"),
])
def test_edits_reach_these_elements(smiles, op, expected):
    work = Chem.RWMol(mol_from_smiles(smiles))
    apply_stereo_ops(work, [op])
    assert semantic_key(work) == semantic_key(mol_from_smiles(expected))


@pytest.mark.parametrize("name", ["(R)-DTBM-SEGPHOS", "(S)-Tol-BINAP"])
def test_crowded_diphosphines_are_laid_out_without_crossings(tmp_path, monkeypatch, name):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")
    monkeypatch.setattr(mol_builder, "_get_cs", lambda: None)
    result = figure_draw.draw_figure({"kind": "molecule", "species": [{"id": "a", "name": name}]}, str(tmp_path / "f.cdxml"))
    assert result["checks_passed"], result["warnings"]


def test_both_enantiomers_of_binap_are_laid_out_without_crossings(tmp_path):
    binap = "c1ccc(P(c2ccccc2)c2ccc3ccccc3c2-c2c(P(c3ccccc3)c3ccccc3)ccc3ccccc23)cc1"
    for wedge in ("wU:20.21", "wU:20.22"):
        result = figure_draw.draw_figure({"kind": "molecule", "species": [
            {"id": "a", "smiles": f"{binap} |{wedge}|"}]}, str(tmp_path / f"{wedge[-2:]}.cdxml"))
        assert result["checks_passed"], result["warnings"]
