"""Every figure kind draws a molecule with the layout that shows its skeleton best."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("rdkit")

from rdkit import Chem  # noqa: E402

from cdxml_toolkit.acs_builder import Fig  # noqa: E402
from cdxml_toolkit.cdxml_utils import crossing_issues, label_issues  # noqa: E402
from cdxml_toolkit.chemistry_semantics import read_molecules, semantic_key  # noqa: E402
from cdxml_toolkit.depiction_geometry import Skeleton  # noqa: E402
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure  # noqa: E402
from cdxml_toolkit.render import depiction, renderer  # noqa: E402

TRIPTYCENE = "C1=CC=C2C3C4=CC=CC=C4C(C2=C1)C5=CC=CC=C35"
CUBANE = "C12C3C4C1C5C2C3C45"
CAMPHOR = "CC1(C2CCC1(C(=O)C2)C)C"
MORPHINE = "CN1CC[C@]23[C@@H]4[C@H]1CC5=C2C(=C(C=C5)O)O[C@H]3[C@H](C=C4)O"
OXYCODONE = "CN1CC[C@]23[C@@H]4C(=O)CC[C@]2([C@H]1CC5=C3C(=C(C=C5)OC)O4)O"
CEPHALOTAXINE = "COC1=C[C@]23CCCN2CCC4=CC5=C(C=C4[C@@H]3[C@@H]1O)OCO5"
PLEUROMUTILIN = "C[C@@H]1CC[C@@]23CCC(=O)[C@H]2[C@@]1([C@@H](C[C@@]([C@H]([C@@H]3C)O)(C)C=C)OC(=O)CO)C"
GINKGOLIDE_B = ("C[C@@H]1C(=O)O[C@@H]2[C@]1([C@@]34C(=O)O[C@H]5[C@]3([C@@H]2O)[C@@]6([C@@H](C5)C(C)(C)C)"
                "[C@H](C(=O)O[C@H]6O4)O)O")
HEXAHELICENE = "C1=CC=C2C(=C1)C=CC3=C2C4=C(C=C3)C=CC5=C4C6=CC=CC=C6C=C5"
TESTOSTERONE = "C[C@]12CC[C@H]3[C@H]([C@@H]1CC[C@@H]2O)CCC4=CC(=O)CC[C@]34C"
ALPHA_CYCLODEXTRIN_CORE = "C1CC2CCC1OC1CCC(CC1)OC1CCC(CC1)OC1CCC(CC1)OC1CCC(CC1)OC1CCC(CC1)O2"
DIFFICULT = {
    "triptycene": TRIPTYCENE, "cubane": CUBANE, "camphor": CAMPHOR, "morphine": MORPHINE, "oxycodone": OXYCODONE,
    "cephalotaxine": CEPHALOTAXINE, "pleuromutilin": PLEUROMUTILIN, "ginkgolide B": GINKGOLIDE_B,
    "hexahelicene": HEXAHELICENE, "macrocycle of six rings": ALPHA_CYCLODEXTRIN_CORE,
}


def _fragment(smiles, **options):
    atoms, bonds = renderer._smiles_to_fragment_data(smiles, **options)
    return ET.fromstring(renderer._build_fragment(atoms, bonds, renderer._IDGen(1000))[0])


def _measure(fragment):
    nodes = fragment.findall("n")
    number = {n.get("id"): i for i, n in enumerate(nodes)}
    skeleton = Skeleton(len(nodes), [(number[b.get("B")], number[b.get("E")]) for b in fragment.findall("b")])
    return skeleton.measure([tuple(map(float, n.get("p").split())) for n in nodes])


def _hydrogens(fragment):
    """(bond display, B is the carbon) for every bond to a drawn hydrogen."""
    drawn = {n.get("id") for n in fragment.findall("n") if n.get("Element") == "1"}
    return [(b.get("Display"), b.get("E") in drawn) for b in fragment.findall("b") if {b.get("B"), b.get("E")} & drawn]


@pytest.mark.parametrize("smiles", DIFFICULT.values(), ids=DIFFICULT.keys())
@pytest.mark.parametrize("straighten", [False, True], ids=["molecule or house style", "ACS scheme"])
def test_cages_and_macrocycles_get_an_even_skeleton(smiles, straighten):
    fragment = _fragment(smiles, straighten=straighten)
    found = _measure(fragment)
    assert found.faults == 0
    assert found.penalty < 6.0
    assert found.lengths.min() > 0.6 and found.lengths.max() < 1.6
    assert crossing_issues(fragment) == [] and label_issues(fragment) == []
    drawn = ET.tostring(fragment, encoding="unicode")
    assert [semantic_key(m) for m in read_molecules(drawn)] == [semantic_key(Chem.MolFromSmiles(smiles))]


def test_the_measure_tells_a_collapsed_layout_from_a_clean_one():
    from rdkit.Chem import rdDepictor

    mol = Chem.MolFromSmiles(TRIPTYCENE)
    rdDepictor.Compute2DCoords(mol)
    assert Skeleton.of(mol).measure(depiction.positions(mol)).stacked == 6
    depiction.lay_out(mol)
    assert Skeleton.of(mol).measure(depiction.positions(mol)).faults == 0


def test_an_unreadable_drawing_fails_the_figure_check(tmp_path, monkeypatch):
    monkeypatch.setattr(depiction, "improve", lambda *args, **options: None)
    monkeypatch.setattr(renderer, "_depiction_cache", {})
    report = draw_figure(brief={"kind": "molecule", "species": [{"id": "a", "smiles": TRIPTYCENE}]},
                         output_path=str(tmp_path / "a.cdxml"))
    assert "bond_overlap" in [i["kind"] for i in report["lint"]["issues"]]
    assert report["checks_passed"] is False


def test_valid_stereochemistry_no_layout_can_show_is_explained(monkeypatch):
    monkeypatch.setattr(renderer, "_depiction_cache", {})

    def changed(mol):
        raise ValueError("chemical_semantics_changed: source=A; roundtrip=B")

    monkeypatch.setattr(renderer, "_trial_fragment", changed)
    with pytest.raises(ValueError, match="structure is valid, but no flat layout"):
        renderer._smiles_to_fragment_data("C[C@H](N)C(=O)O")


@pytest.mark.parametrize("smiles, count", [
    ("[H][C@@]12CCCC[C@]1([H])CCCC2", 2),
    ("C1CC[C@@H]2CCCC[C@@H]2C1", 2),  # fusion hydrogens nobody wrote
    (TESTOSTERONE, 3),
    ("[H][C@@](O)(C)CC", 1),
    ("C[C@H](O)CC", 0),
    ("C1CCC2CCCCC2C1", 0),  # no stereochemistry given
])
def test_hydrogens_on_stereocentres_carry_the_wedge(smiles, count):
    fragment = _fragment(smiles)
    bonds = _hydrogens(fragment)
    assert len(bonds) == count
    assert all(display in ("WedgeBegin", "WedgedHashBegin") and from_carbon for display, from_carbon in bonds)
    drawn = ET.tostring(fragment, encoding="unicode")
    assert [semantic_key(m) for m in read_molecules(drawn)] == [semantic_key(Chem.MolFromSmiles(smiles))]


@pytest.mark.parametrize("straighten", [False, True])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_a_steroid_stands_the_usual_way_round_whatever_its_atom_order(straighten, seed):
    order = list(range(Chem.MolFromSmiles(TESTOSTERONE).GetNumAtoms()))
    order = order[seed * 7:] + order[:seed * 7]
    mol = Chem.RenumberAtoms(Chem.MolFromSmiles(TESTOSTERONE), order)
    fragment = _fragment(Chem.MolToSmiles(mol, canonical=False), straighten=straighten)
    oxygens = [n for n in fragment.findall("n") if n.get("Element") == "8"]
    ketone = next(n for n in oxygens if n.get("NumHydrogens") == "0")
    alcohol = next(n for n in oxygens if n.get("NumHydrogens") == "1")
    (x1, y1), (x2, y2) = (map(float, n.get("p").split()) for n in (ketone, alcohol))
    assert x1 < x2 and y1 > y2  # ring A at the lower left
    assert next(b.get("Display") for b in fragment.findall("b") if b.get("E") == alcohol.get("id")) == "WedgeBegin"


def _orders(fragment, centre):
    ident = next(n.get("id") for n in fragment.iter("n") if n.get("Element") == centre)
    return sorted(b.get("Order", "1") for b in fragment.iter("b") if ident in (b.get("B"), b.get("E")))


def test_perchlorate_is_drawn_with_double_bonds():
    fragment = _fragment("[O-]Cl(=O)(=O)=O.[Li+]")
    assert _orders(fragment, "17") == ["1", "2", "2", "2"]
    assert sorted(n.get("Charge") for n in fragment.findall("n") if n.get("Charge")) == ["-1", "1"]
    builder = Fig()
    builder.mol("[O-]Cl(=O)(=O)=O")
    assert _orders(ET.fromstring("<page>" + "".join(builder.page) + "</page>"), "17") == ["1", "2", "2", "2"]


@pytest.mark.parametrize("smiles", [
    "F[Sb-](F)(F)(F)(F)F.[Ag+]",
    "[Na+]." + "FC(F)(F)c1cc(C(F)(F)F)cc([B-](c2cc(C(F)(F)F)cc(C(F)(F)F)c2)"
               "(c2cc(C(F)(F)F)cc(C(F)(F)F)c2)c2cc(C(F)(F)F)cc(C(F)(F)F)c2)c1",
])
def test_weakly_coordinating_anions_have_clear_labels(smiles):
    fragment = _fragment(smiles)
    assert label_issues(fragment) == [] and crossing_issues(fragment) == []


def test_crowded_cf3_groups_are_written_as_labels_only_where_they_collide():
    from cdxml_toolkit.mcp_runtime.figure_draw import groups_as_labels

    brief = {"species": [{"id": "a"}, {"id": "b"}, {"id": "c", "abbreviate": []}]}
    grounded = [{"id": k, "smiles": s} for k, s in (("a", "FC(F)(F)c1ccccc1"), ("b", "FC(F)(F)CO"), ("c", "FC(F)(F)CN"))]
    fragments = [renderer._smiles_to_fragment_data(g["smiles"]) for g in grounded]
    ids = renderer._IDGen(1000)
    built = [renderer._build_fragment(*f, ids) for f in fragments]
    cdxml = "<CDXML><page>" + "".join(b[0] for b in built) + "</page></CDXML>"
    issues = [{"kind": "label_clash", "ids": [str(built[k][2])]} for k in (0, 2)]
    assert groups_as_labels(brief, grounded, issues, cdxml) == {"a": ["CF3"]}
