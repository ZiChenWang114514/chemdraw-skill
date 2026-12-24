"""Macrocycles are drawn with their symmetry, cages in perspective with the rear bonds interrupted."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("rdkit")

import numpy as np  # noqa: E402
from rdkit import Chem  # noqa: E402

from cdxml_toolkit.acs_builder import Fig  # noqa: E402
from cdxml_toolkit.cdxml_utils import crossing_issues  # noqa: E402
from cdxml_toolkit.chemistry_semantics import read_molecules, semantic_key  # noqa: E402
from cdxml_toolkit.depiction_geometry import Skeleton  # noqa: E402
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure  # noqa: E402
from cdxml_toolkit.render import cage_layout, depiction, renderer  # noqa: E402

CASES = {
    "beta-cyclodextrin": ("C([C@@H]1[C@@H]2[C@@H]([C@H]([C@H](O1)O[C@@H]3[C@H](O[C@@H]([C@@H]([C@H]3O)O)O[C@@H]4[C@H](O[C@@H]"
        "([C@@H]([C@H]4O)O)O[C@@H]5[C@H](O[C@@H]([C@@H]([C@H]5O)O)O[C@@H]6[C@H](O[C@@H]([C@@H]([C@H]6O)O)O["
        "C@@H]7[C@H](O[C@@H]([C@@H]([C@H]7O)O)O[C@@H]8[C@H](O[C@H](O2)[C@@H]([C@H]8O)O)CO)CO)CO)CO)CO)CO)O)"
        "O)O"),
    "cucurbit[6]uril": ("C1N2C3C4N(C2=O)CN5C6C7N(C5=O)CN8C9C2N(C8=O)CN5C8C%10N(C5=O)CN5C%11C%12N(C5=O)CN5C%13C(N1C5=O)N1CN3"
        "C(=O)N4CN6C(=O)N7CN9C(=O)N2CN8C(=O)N%10CN%11C(=O)N%12CN%13C1=O"),
    "C60": ("C12=C3C4=C5C6=C1C7=C8C9=C1C%10=C%11C(=C29)C3=C2C3=C4C4=C5C5=C9C6=C7C6=C7C8=C1C1=C8C%10=C%10C%11=C2"
        "C2=C3C3=C4C4=C5C5=C%11C%12=C(C6=C95)C7=C1C1=C%12C5=C%11C4=C3C3=C5C(=C81)C%10=C23"),
    "ryanodine": ("C[C@H]1CC[C@@]2([C@@]3(C[C@]4([C@@]5([C@]([C@H]([C@@]3([C@]5([C@]2([C@@H]1O)O4)O)O)OC(=O)C6=CC=CN6"
        ")(C(C)C)O)C)O)C)O"),
    "ginkgolide C": ("C[C@@H]1C(=O)O[C@@H]2[C@]1([C@@]34C(=O)O[C@H]5[C@]3([C@H]2O)[C@@]6([C@@H]([C@H]5O)C(C)(C)C)[C@H](C"
        "(=O)O[C@H]6O4)O)O"),
    "aconitine": ("CCN1C[C@@]2([C@@H](C[C@@H]([C@@]34[C@@H]2[C@H]([C@@H](C31)[C@@]5([C@@H]6[C@H]4C[C@@]([C@@H]6OC(=O)"
        "C7=CC=CC=C7)([C@H]([C@@H]5O)OC)O)OC(=O)C)OC)OC)O)COC"),
    "delphinine": ("CC(=O)O[C@]12C[C@@H]([C@]3(C[C@H]([C@@H]1[C@H]3OC(=O)C4=CC=CC=C4)[C@]56[C@H](CC[C@@]7([C@H]5[C@H]("
        "[C@H]2[C@@H]6N(C7)C)OC)COC)OC)O)OC"),
    "methyllycaconitine": ("CCN1C[C@@]2(CC[C@@H]([C@]34[C@@H]2[C@@H]([C@@]([C@H]31)([C@]5(C[C@@H]([C@H]6C[C@@H]4[C@@H]5[C@H]6O"
        "C)OC)O)O)OC)OC)COC(=O)C7=CC=CC=C7N8C(=O)C[C@@H](C8=O)C"),
    "koumine": "CN1C[C@]2([C@@H]3C[C@H]4C5=NC6=CC=CC=C6[C@@]52C[C@H]1[C@H]3CO4)C=C",
    "dimethoxy[6]helicene": "COc1ccc2ccc3ccc4ccc5ccc6ccc(OC)cc6c5c4c3c2c1",
    "vinblastine": ("CC[C@@]1(C[C@H]2C[C@@](C3=C(CCN(C2)C1)C4=CC=CC=C4N3)(C5=C(C=C6C(=C5)[C@]78CCN9[C@H]7[C@@](C=CC9)(["
        "C@H]([C@@]([C@@H]8N6C)(C(=O)OC)O)OC(=O)C)CC)OC)C(=O)OC)O"),
    "porphine": "C1=CC2=CC3=CC=C(N3)C=C4C=CC(=N4)C=C5C=CC(=N5)C=C1N2",
}

@pytest.mark.parametrize("smiles", CASES.values(), ids=CASES.keys())
def test_cages_and_macrocycles_pass_their_own_layout_check(smiles, tmp_path):
    out = tmp_path / "molecule.cdxml"
    result = draw_figure(brief={"kind": "molecule", "species": [{"id": "a", "smiles": smiles}]}, output_path=str(out))
    assert result["ok"] and not result["lint"]["issues"], result["lint"]
    drawn = read_molecules(out.read_text(encoding="utf-8"))
    assert [semantic_key(m) for m in drawn] == [semantic_key(Chem.MolFromSmiles(smiles))]


def _fragment(smiles):
    atoms, bonds = renderer._smiles_to_fragment_data(smiles)
    return ET.fromstring(renderer._build_fragment(atoms, bonds, renderer._IDGen(1000))[0])


def test_a_cyclodextrin_is_a_ring_of_equal_sugars_with_the_wedges_outside_them():
    fragment = _fragment(CASES["beta-cyclodextrin"])
    where = {n.get("id"): np.array(list(map(float, n.get("p").split()))) for n in fragment.findall("n")}
    pairs = [(b.get("B"), b.get("E")) for b in fragment.findall("b")]
    near = {i: [q for p in pairs if i in p for q in p if q != i] for i in where}
    element = {n.get("id"): n.get("Element", "6") for n in fragment.findall("n")}
    # The oxygens between the sugars: each on two carbons that carry an oxygen or a ring, in no small ring.
    number = {i: k for k, i in enumerate(where)}
    skeleton = Skeleton(len(where), [(number[a], number[b]) for a, b in pairs])
    small = {atom for ring in skeleton.rings for atom in ring}
    links = np.array([where[i] for i in where if element[i] == "8" and len(near[i]) == 2 and number[i] not in small])
    assert len(links) == 7
    radii = np.linalg.norm(links - links.mean(axis=0), axis=1)
    assert radii.std() < 0.05 * radii.mean()
    inside = {frozenset((ring[k - 1], ring[k])) for ring in skeleton.rings for k in range(len(ring))}
    wedged = [b for b in fragment.findall("b") if b.get("Display")]
    assert len(wedged) == 35
    assert not [b for b in wedged if frozenset((number[b.get("B")], number[b.get("E")])) in inside]


def test_the_rear_bond_of_a_cage_is_declared_and_drawn_first():
    bonds = _fragment(CASES["C60"]).findall("b")
    crossed = {b.get("id"): b.get("CrossingBonds", "").split() for b in bonds}
    assert sum(map(bool, crossed.values())) > 10
    assert all(one in crossed[other] for one, others in crossed.items() for other in others)
    height = [int(b.get("Z")) for b in bonds]
    assert height == sorted(height)


def test_a_symmetric_ring_keeps_its_symmetry_and_a_plain_one_has_none_to_keep():
    ring = Chem.MolFromSmiles("C1CC2CCC1OC1CCC(CC1)OC1CCC(CC1)OC1CCC(CC1)OC1CCC(CC1)OC1CCC(CC1)O2")
    shapes = cage_layout.symmetric_shapes(Skeleton.of(ring), [a.GetAtomicNum() for a in ring.GetAtoms()])
    assert shapes and min(Skeleton.of(ring).measure(xy).penalty for xy in shapes) < 1.0
    plain = Chem.MolFromSmiles("C1CC2CCC1CO2")
    assert cage_layout.symmetric_shapes(Skeleton.of(plain), [a.GetAtomicNum() for a in plain.GetAtoms()]) == []


@pytest.mark.parametrize("noise", [1e-15, 1e-6, 1e-4])
@pytest.mark.parametrize("smiles, count", [
    ("C[C@]12CC[C@H]3[C@H]([C@@H]1CC[C@@H]2O)CCC4=CC(=O)CC[C@]34C", 3),
    ("CN1CC[C@]23[C@@H]4[C@H]1CC5=C2C(=C(C=C5)O)O[C@H]3[C@H](C=C4)O", 3),
], ids=["testosterone", "morphine"])
def test_the_hydrogens_shown_do_not_depend_on_rounding_or_atom_order(smiles, count, noise):
    mol = Chem.MolFromSmiles(smiles)
    for seed in range(4):
        random = np.random.default_rng(seed)
        trial = Chem.RenumberAtoms(mol, random.permutation(mol.GetNumAtoms()).tolist())
        depiction.compute_coords(trial)
        depiction.place(trial, depiction.positions(trial) + random.normal(scale=noise, size=(mol.GetNumAtoms(), 2)))
        assert depiction.display_hydrogens(trial).GetNumAtoms() == mol.GetNumAtoms() + count


def test_two_hydrogens_do_not_take_the_same_spot():
    """The atom with one clear spot gets it even when another atom that comes first likes the same spot best."""
    mol = Chem.MolFromSmiles("C[C@]12CC[C@H]3[C@H]([C@@H]1CC[C@@H]2O)CCC4=CC(=O)CC[C@]34C")
    depiction.compute_coords(mol)
    xy = depiction.positions(depiction.display_hydrogens(mol))
    apart = np.linalg.norm(xy[:, None] - xy[None], axis=-1)[np.triu_indices(len(xy), 1)]
    assert apart.min() > 0.6 * depiction.BOND


def test_a_porphyrin_is_the_same_molecule_wherever_its_double_bonds_were():
    first = Chem.MolFromSmiles("C1=CC2=CC3=CC=C(N3)C=C4C=CC(=N4)C=C5C=CC(=N5)C=C1N2")
    drawn = read_molecules(ET.tostring(_fragment(Chem.MolToSmiles(first)), encoding="unicode"))
    assert semantic_key(drawn[0]) == semantic_key(first)


def test_the_acs_builder_declares_the_rear_bonds_as_well():
    fig = Fig()
    fig.mol(CASES["C60"], (200, 200))
    fragment = ET.fromstring(fig.to_cdxml()).find(".//fragment")
    assert any(b.get("CrossingBonds") for b in fragment.findall("b"))
    assert not crossing_issues(fragment)
