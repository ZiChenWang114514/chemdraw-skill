"""Macrocycles are drawn with their symmetry, cages in perspective with the rear bonds interrupted."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("rdkit")

import numpy as np  # noqa: E402
from rdkit import Chem  # noqa: E402

from cdxml_toolkit.acs_builder import Fig  # noqa: E402
from cdxml_toolkit.cdxml_utils import crossing_issues, label_issues  # noqa: E402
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
    "cucurbit[5]uril": ("C1N2C3C4N(C2=O)CN5C6C7N(C5=O)CN8C9C2N(C8=O)CN5C8C%10N(C5=O)CN5C%11C(N1C5=O)N1CN3C(=O)N4CN6C(=O)N"
        "7CN9C(=O)N2CN8C(=O)N%10CN%11C1=O"),
    "PCBM": ("COC(=O)CCCC1(C23C14C5=C6C7=C8C5=C9C1=C5C%10=C%11C%12=C%13C%10=C%10C1=C8C1=C%10C8=C%10C%14=C%15C%"
        "16=C%17C(=C%12C%12=C%17C%17=C%18C%16=C%16C%15=C%15C%10=C1C7=C%15C1=C%16C(=C%18C7=C2C2=C%10C(=C5C"
        "9=C42)C%11=C%12C%10=C%177)C3=C16)C%14=C%138)C1=CC=CC=C1"),
    "tetrapropoxycalix[4]arene": ("CCCOc1c2cc(C(C)(C)C)cc1Cc1cc(C(C)(C)C)cc(c1OCCC)Cc1cc(C(C)(C)C)cc(c1OCCC)Cc1cc(C(C)(C)C)cc(c1OCC"
        "C)C2"),
    "calicheamicin": ("CCN[C@H]1CO[C@H](C[C@@H]1OC)O[C@@H]2[C@H]([C@@H]([C@H](O[C@H]2O[C@H]3C#C/C=C\\C#C[C@@]\\4(CC(=O)C("
        "=C3/C4=C\\CSSSC)NC(=O)OC)O)C)NO[C@H]5C[C@@H]([C@@H]([C@H](O5)C)SC(=O)C6=C(C(=C(C(=C6OC)OC)O[C@H]7"
        "[C@@H]([C@@H]([C@H]([C@@H](O7)C)O)OC)O)I)C)O)O"),
    "dynemicin A": ("C[C@H]1C(=C([C@H]2C#C/C=C\\C#C[C@H]3[C@]14[C@]2(O4)C5=CC(=C6C(=C5N3)C(=O)C7=C(C=CC(=C7C6=O)O)O)O)"
        "OC)C(=O)O"),
    "porphine": "C1=CC2=CC3=CC=C(N3)C=C4C=CC(=N4)C=C5C=CC(=N5)C=C1N2",
}


@pytest.mark.parametrize("smiles", CASES.values(), ids=CASES.keys())
def test_cages_and_macrocycles_pass_their_own_layout_check(smiles, tmp_path):
    out = tmp_path / "molecule.cdxml"
    result = draw_figure(brief={"kind": "molecule", "species": [{"id": "a", "smiles": smiles}]}, output_path=str(out))
    assert result["ok"], result.get("errors")
    assert not result["lint"]["issues"], result["lint"]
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


def test_the_acs_builder_keeps_the_labels_of_a_cyclodextrin_apart():
    fig = Fig()
    fig.mol(CASES["beta-cyclodextrin"], (200, 200))
    fragment = ET.fromstring(fig.to_cdxml()).find(".//fragment")
    assert not label_issues(fragment) and not crossing_issues(fragment)


def _drawn(smiles):
    mol = Chem.MolFromSmiles(smiles)
    depiction.lay_out(mol, lambda trial: renderer._trial_fragment(trial))
    return mol, Skeleton.of(mol).measure(depiction.positions(mol))


@pytest.mark.parametrize("smiles", [
    "CN1CC[C@]23[C@@H]4[C@H]1CC5=C2C(=C(C=C5)OC)O[C@H]3[C@H](C=C4)O",
    "CN1[C@H]2CC[C@@H]1C[C@@H](C2)OC(=O)C(CO)C3=CC=CC=C3",
    "OC(C1CC2CCN1CC2C=C)C1=CC=NC2=CC=C(OC)C=C12",
], ids=["codeine", "atropine", "quinine"])
def test_a_simple_layout_without_clashes_needs_no_view_of_a_model(smiles, monkeypatch):
    monkeypatch.setattr(cage_layout, "arranged", lambda *a: pytest.fail("a costly layout was asked for"))
    _, found = _drawn(smiles)
    assert found.faults == 0 and found.bridge_crossings <= 1


def test_a_ring_of_para_phenylenes_is_round_and_is_not_counted_2_to_the_n_times():
    units = 9
    mol, found = _drawn("C1=CC2=CC=C1" + "C1=CC=C(C=C1)" * (units - 2) + "C1=CC=C2C=C1")
    assert found.penalty < 1.0
    assert mol.GetRingInfo().NumRings() == units + 1
    xy = depiction.positions(mol)
    centres = np.array([xy[list(ring)].mean(axis=0) for ring in mol.GetRingInfo().AtomRings() if len(ring) == 6])
    radii = np.linalg.norm(centres - centres.mean(axis=0), axis=1)
    assert len(radii) == units and radii.std() < 0.02 * radii.mean()


def test_the_second_line_of_a_ring_double_bond_lies_inside_a_ring():
    from cdxml_toolkit.cdxml_builder import ring_double_bond_side

    def side(points):
        mol = Chem.MolFromSmiles("C1=CCCCC1")
        depiction.place(mol, points)
        return ring_double_bond_side(mol, mol.GetBondBetweenAtoms(0, 1))

    regular = [(np.cos(a), np.sin(a)) for a in np.radians(range(0, 360, 60))]
    assert side(regular) != side([(x, -y) for x, y in regular])
    # Seen in perspective, the neighbour of the first atom may stand on the other side of the bond than the ring.
    assert side([(0, 0), (1, 0), (1.6, 1), (1.2, 1.8), (0.2, 1.8), (-0.6, -0.2)]) == side(
        [(0, 0), (1, 0), (1.6, 1), (1.2, 1.8), (0.2, 1.8), (-0.6, 0.8)])


def test_a_layout_that_differs_from_run_to_run_is_not_used(monkeypatch):
    shifts = iter(range(100))

    def unsteady(mol):
        depiction.compute_coords(mol)
        xy = depiction.positions(mol)
        xy[0] += next(shifts)
        depiction.place(mol, xy)

    monkeypatch.setattr(depiction, "_coordgen", unsteady)
    with pytest.raises(ValueError):
        depiction._steady_coordgen(Chem.MolFromSmiles("C1CC2CCC1C2"))


def test_a_poor_start_is_left_out_of_the_second_search(monkeypatch):
    """A calixarene of which CoordGen gives another layout every time was drawn with crossed chains from most."""
    mol = Chem.MolFromSmiles("C1CC2CCC1C2")
    depiction.compute_coords(mol)
    given = depiction.positions(mol) / depiction.BOND
    searched = []

    def arranged(mol, skeleton, starts, uneven, look_again, seed):
        searched.append([np.abs(xy - given).max() < 1e-6 for xy in starts])
        return []

    def other(mol):
        depiction.place(mol, given[::-1].copy() * depiction.BOND)

    monkeypatch.setattr(depiction, "LAYOUTS", (("other", other),))
    monkeypatch.setattr(depiction.cage_layout, "arranged", arranged)
    skeleton = depiction.Skeleton.of(mol)
    list(depiction._candidates(mol, skeleton, lambda trial: 0.0, lambda trial: None, (), None)(False))
    assert searched == [[True, False], [True], [False]]


def test_a_methyl_hidden_under_its_oxygen_is_a_fault():
    """The bond of a methoxy in a cage was drawn a third of its length, so that the methyl was not seen."""
    mol = Chem.MolFromSmiles("COC1CCCCC1")
    depiction.compute_coords(mol)
    xy, skeleton = depiction.positions(mol) / depiction.BOND, Skeleton.of(mol)
    assert skeleton.measure(xy).squeezed == 0
    short = xy.copy()
    short[0] = xy[1] + 0.37 * (xy[0] - xy[1])
    assert skeleton.measure(short).squeezed == 1
    foreshortened = xy.copy()
    foreshortened[4] = xy[3] + 0.4 * (xy[4] - xy[3])  # a ring bond of a cage may be this short
    assert skeleton.measure(foreshortened).squeezed == 0


def test_a_group_that_ends_at_a_bond_of_its_cage_is_rated_worse(monkeypatch):
    mol = Chem.MolFromSmiles("C1CC2CCC1C2")
    depiction.compute_coords(mol)
    xy, skeleton = depiction.positions(mol) / depiction.BOND, Skeleton.of(mol)
    monkeypatch.setattr(depiction.cage_layout, "arranged", lambda *args: [(0.0, xy)])

    def penalty(touching):
        monkeypatch.setattr(Skeleton, "touching", lambda self, points: touching)
        found = list(depiction._candidates(mol, skeleton, lambda trial: 0.0, lambda trial: None, (), None)(False))
        return next(c.penalty for batch in found for c in batch if c.name == "rearranged")

    assert penalty(2) - penalty(0) == pytest.approx(2 * depiction.TOUCHED)


def test_the_model_of_a_ring_system_leaves_the_rest_of_a_large_molecule_out():
    mol = Chem.MolFromSmiles("C1C2CC3CC1CC(C2)(C3)" + "CC(=O)N" * 30 + "C")
    inside = mol.GetRingInfo().AtomRings()
    inside = sorted({atom for ring in inside for atom in ring})
    points, wrong = cage_layout.model_of(mol, inside)
    known = ~np.isnan(points[:, 0])
    assert known.sum() == len(inside) + 1 and known[inside].all() and not wrong
