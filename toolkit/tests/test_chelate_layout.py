"""Chelates, pincers, macrocycles and eta-n ligands: laid out from the metal outwards, and read back as given."""
import math
import xml.etree.ElementTree as ET

import pytest
from rdkit import Chem

from cdxml_toolkit.chemistry_semantics import read_fragments, semantic_key
from cdxml_toolkit.mcp_runtime import metal_templates
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
from cdxml_toolkit.rdkit_utils import frag_to_mol
from cdxml_toolkit.render.chelate_layout import chelate_coordinates, chelate_metals

TBU = "C(C)(C)C"
PCP = f"Cl[Pd]12<-P({TBU})({TBU})Cc3cccc(c31)CP->2({TBU}){TBU}"
SALEN = "[Mn]123(Cl)<-N(=Cc4ccccc4O1)CCN->2=Cc1ccccc1O3"
JACOBSEN = (f"Cl[Mn]123<-N(=Cc4cc({TBU})cc({TBU})c4O1)[C@@H]1CCCC[C@H]1N->2=Cc1cc({TBU})cc({TBU})c1O3")
TERPY = "Cl[Pt+]12<-n3ccccc3-c3cccc(n->13)-c1ccccn->21"
PORPHINE = "[Fe]123n4c5ccc4C=C4C=CC(=N->14)C=c1ccc(n12)=CC1=N->3C(=C5)C=C1"
MILSTEIN = f"[RuH]12(Cl)(<-[C-]#[O+])<-P({TBU})({TBU})Cc3cccc(n->13)CP->2({TBU}){TBU}"
COD = "C1CC=CCCC=C1"


def draw(tmp_path, smiles, **species):
    path = tmp_path / "a.cdxml"
    report = draw_figure({"kind": "molecule", "species": [{"id": "a", "smiles": smiles, **species}]}, str(path),
                         render=False)
    return report, ET.parse(str(path)).getroot()


def laid_out(smiles):
    mol = Chem.MolFromSmiles(smiles)
    chelate_coordinates(mol)
    return mol, mol.GetConformer().GetPositions()[:, :2]


def angles(mol, xy):
    """Angles between neighbouring donors round the one metal."""
    metal = mol.GetAtomWithIdx(chelate_metals(mol)[0])
    x, y = xy[metal.GetIdx()]
    ways = sorted(math.degrees(math.atan2(xy[n.GetIdx()][1] - y, xy[n.GetIdx()][0] - x)) for n in metal.GetNeighbors())
    return [(b - a) % 360 for a, b in zip(ways, ways[1:] + ways[:1])]


@pytest.mark.parametrize("smiles", [
    PCP, SALEN, JACOBSEN, TERPY, PORPHINE, MILSTEIN,
    "[RuH]12(Cl)(<-[C-]#[O+])<-P(c3ccccc3)(c3ccccc3)CC[NH]->1CCP->2(c1ccccc1)c1ccccc1",
    "[Ru+2]1234(<-n5ccccc5-c5cccc(n->15)-c1ccccn->21)<-n1ccccc1-c1cccc(n->31)-c1ccccn->41",
    "CS(=O)(=O)O[Pd]1(<-Nc2ccccc2-c2ccccc12)<-P(C1CCCCC1)(C1CCCCC1)c1ccccc1-c1c(C(C)C)cc(C(C)C)cc1C(C)C",
])
def test_a_chelate_has_a_clear_drawing(tmp_path, smiles):
    report, root = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]


@pytest.mark.parametrize("smiles", [SALEN.replace("(Cl)", ""), TERPY, PORPHINE, "CC1=CC(C)=O->[Cu]2(O1)OC(C)=CC(C)=O->2"])
def test_four_donors_stand_square_round_the_metal(smiles):
    assert all(70 < angle < 110 for angle in angles(*laid_out(smiles)))


@pytest.mark.parametrize("smiles", [SALEN, TERPY, PORPHINE])
def test_the_rings_of_the_ligand_stay_regular(smiles):
    mol, xy = laid_out(smiles)
    for ring in mol.GetRingInfo().AtomRings():
        size, middle = len(ring), xy[list(ring)].mean(axis=0)
        if size > 6 or any(i in chelate_metals(mol) for i in ring):
            continue
        reach = [math.dist(xy[i], middle) for i in ring]
        assert max(reach) < 1.15 * min(reach)


def test_two_tert_butyl_groups_on_a_donor_are_labels_unless_the_brief_keeps_them(tmp_path):
    _, root = draw(tmp_path, PCP)
    assert sum("".join(n.itertext()).strip() == "tBu" for n in root.iter("n")) >= 4
    (tmp_path / "a.cdxml").unlink()
    report, root = draw(tmp_path, PCP, abbreviate=[])
    assert report["checks_passed"] is True, report["warnings"]
    assert not any("tBu" in "".join(n.itertext()) for n in root.iter("n"))


@pytest.mark.parametrize("smiles, members", [
    ("Cl[Pt-](Cl)(Cl)<-C=C.[K+]", [2]),
    ("C1C=C->[Pd]1(Cl)<-P(c1ccccc1)(c1ccccc1)c1ccccc1", [3]),
    (f"{COD}.{COD}.Cl1->[Rh]Cl->[Rh]1", [2, 2, 2, 2]),
    (f"{COD}.{COD}.[Ni]", [2, 2, 2, 2]),
    (f"{COD}.[Ir+](<-n1ccccc1)<-P(C1CCCCC1)(C1CCCCC1)C1CCCCC1.F[P-](F)(F)(F)(F)F", [2, 2]),
    ("CC(C)c1ccc(C)cc1.Cl[Ru]1<-N[C@@H](c2ccccc2)[C@H](c2ccccc2)N1S(=O)(=O)c1ccc(C)cc1", [6]),
    ("[Zr+4].[cH-]1cccc1.[cH-]1cccc1.[Cl-].[H-]", [5, 5]),
])
def test_an_eta_ligand_is_bonded_at_its_middle(tmp_path, smiles, members):
    report, root = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]
    centres = [n for n in root.iter("n") if n.get("NodeType") == "MultiAttachment"]
    assert sorted(len(n.get("Attachments").split()) for n in centres) == sorted(members)
    ends = [end for b in root.iter("b") for end in (b.get("B"), b.get("E"))]
    assert all(ends.count(n.get("id")) == 1 for n in centres)


def test_a_cyclopentadienyl_ligand_is_drawn_without_charges_and_read_with_them(tmp_path):
    smiles = "[Ti+4].[cH-]1cccc1.[cH-]1cccc1.[Cl-].[Cl-]"
    _, root = draw(tmp_path, smiles)
    assert not any(n.get("Charge") for n in root.iter("n"))
    wanted = semantic_key(Chem.MolFromSmiles("Cl[Ti+2]Cl.[cH-]1cccc1.[cH-]1cccc1"))
    fragments = [f for f in root.iter("fragment") if f.find("n") is not None]
    both = [Chem.MolFromSmiles(Chem.MolToSmiles(frag_to_mol(f)[0])) for f in fragments]
    assert [semantic_key(mol) for mol in both] == [wanted]


@pytest.mark.parametrize("smiles", ["Cl[Ir]([H])(<-P(C)(C)C)<-P(C)(C)C", MILSTEIN])
def test_a_hydride_is_drawn_and_read_as_a_ligand(tmp_path, smiles):
    report, root = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]
    ids = {n.get("id") for n in root.iter("n") if n.get("Element") == "1"}
    assert len(ids) == 1
    read = read_fragments((tmp_path / "a.cdxml").read_text(encoding="utf-8"))
    metal = next(a for _, mol in read for a in mol.GetAtoms()
                 if a.GetSymbol() in ("Ir", "Ru"))
    assert metal.GetTotalNumHs(includeNeighbors=True) == 1


@pytest.mark.parametrize("smiles", [f"[Pd+2].{COD}", "[Na+].[Cl-].C=C", "Cl[Zn]Cl.C=CC", "Cl[Pd]Cl.C=C"])
def test_an_alkene_the_metal_would_not_bind_stays_free(smiles):
    assert metal_templates.find_template(smiles=smiles) is None


def test_a_donor_bond_does_not_hide_the_geometry_of_another_double_bond():
    keys = {semantic_key(Chem.MolFromSmiles(alkene + ".N->[Pt]")) for alkene in ("C/C=C/C", "C/C=C\\C", "CC=CC")}
    assert len(keys) == 3


@pytest.mark.parametrize("smiles, members", [
    ("OCc1ccccc1.[O+]#[C-]->[Cr](<-[C-]#[O+])<-[C-]#[O+]", [6]),
    ("C1=CCCC=C1.[O+]#[C-]->[Fe](<-[C-]#[O+])<-[C-]#[O+]", [4]),
    ("C1=CCCCCCC1.C1=CCCCCCC1.C1=CCCCCCC1.C1=CCCCCCC1.Cl1->[Rh]Cl->[Rh]1", [2, 2, 2, 2]),
    (f"{COD}.CC1=C(C)C(=O)C(C)=C(C)C1=O.[Ni]", [2, 2, 2, 2]),
])
def test_a_ligand_with_other_rings_or_groups_is_bonded_at_its_middle(tmp_path, smiles, members):
    report, root = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]
    centres = [n for n in root.iter("n") if n.get("NodeType") == "MultiAttachment"]
    assert sorted(len(n.get("Attachments").split()) for n in centres) == members


@pytest.mark.parametrize("smiles", ["Cl[Zn]Cl.Ic1ccccc1", "[Pd].Brc1ccccc1"])
def test_a_substrate_beside_a_metal_stays_free(smiles):
    assert metal_templates.find_template(smiles=smiles) is None


@pytest.mark.parametrize("alkene", ["C(=C/c1ccccc1)\\c1ccccc1", "C(=C\\c1ccccc1)\\c1ccccc1"])
def test_a_bound_alkene_keeps_its_geometry(tmp_path, alkene):
    report, root = draw(tmp_path, f"{alkene}.CP(C)(C)->[Pt]<-P(C)(C)C")
    assert report["checks_passed"] is True, report["warnings"]
    fragments = [f for f in root.iter("fragment") if f.find("n") is not None]
    read = Chem.MolToSmiles(frag_to_mol(fragments[0])[0]).split(".")
    assert Chem.CanonSmiles(alkene) in read


def test_a_ligand_left_beside_a_complex_is_reported(tmp_path):
    report, _ = draw(tmp_path, "c1ccc2ccccc2c1.[O+]#[C-]->[Cr](<-[C-]#[O+])<-[C-]#[O+]")
    assert report["checks_passed"] is False
    assert any(text.startswith("Metal complex:") for text in report["warnings"])


def test_alkyl_groups_of_a_crowded_complex_become_labels(tmp_path):
    report, root = draw(tmp_path, f"CS(=O)(=O)O[Pd]1(<-Nc2ccccc2-c2ccccc12)<-P({TBU})({TBU})"
                                  "c1ccccc1-c1c(C(C)C)cc(C(C)C)cc1C(C)C")
    assert report["checks_passed"] is True, report["warnings"]
    labels = ["".join(n.itertext()).strip() for n in root.iter("n")]
    assert {"tBu", "iPr"} <= set(labels)


def test_the_bridging_atom_may_have_its_donor_bond_on_either_side():
    first, second = "Cl1->[Rh](Br)Cl->[Rh]1", "Cl1[Rh](Br)<-Cl[Rh]<-1"
    assert semantic_key(Chem.MolFromSmiles(first)) == semantic_key(Chem.MolFromSmiles(second))


def test_chelates_on_two_bridged_metals_do_not_meet(tmp_path):
    smiles = ("[Ir]123(<-n4ccccc4-c4ccccc14)(<-n1ccccc1-c1ccccc12)Cl->[Ir]12(<-n4ccccc4-c4ccccc14)"
              "(<-n1ccccc1-c1ccccc12)Cl->3")
    report, _ = draw(tmp_path, smiles)
    assert report["checks_passed"] is True, report["warnings"]
