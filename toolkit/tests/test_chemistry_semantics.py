import pytest
from rdkit import Chem
from rdkit.Chem import rdDepictor

from cdxml_toolkit.chemistry_semantics import require_supported, validate_fragment


@pytest.mark.parametrize("smiles", ["[Mg]", "[Li]", "[Na]", "[Zn]", "[Cu]", "[Mg].[I][I]"])
def test_an_elemental_metal_is_not_a_radical(smiles):
    # "[Mg]" is magnesium metal (Grignard turnings); RDKit counts its free valences as radicals.
    require_supported(Chem.MolFromSmiles(smiles))


@pytest.mark.parametrize("smiles", ["[CH3]", "[O]", "C[CH2]", "CC[O]"])
def test_a_real_radical_is_still_refused(smiles):
    with pytest.raises(ValueError, match="unsupported_radical"):
        require_supported(Chem.MolFromSmiles(smiles))


def test_an_elemental_metal_survives_the_cdxml_round_trip():
    from cdxml_toolkit.image.structure_from_image import _rdkit_mol_to_atom_bond_dicts
    from cdxml_toolkit.render.renderer import _IDGen, _build_fragment

    mol = Chem.MolFromSmiles("[Mg]")
    rdDepictor.Compute2DCoords(mol)
    atoms, bonds = _rdkit_mol_to_atom_bond_dicts(mol)
    xml, _, _ = _build_fragment(atoms, bonds, _IDGen())
    assert validate_fragment("[Mg]", xml)["status"] == "preserved"


OPEN = ["CC=CC", "CC(=NO)c1ccccc1", "c1ccccc1N=Nc1ccccc1", "CC(C)(C#N)N=NC(C)(C)C#N", "CC=[N+](C)C", "CC(=[O+][H])O",
        "CC([O-])=CC", "C1CC=CCCCC1", "CC1=[N](c2ccccc2)->[Pd](Cl)(Cl)<-[N](c2ccccc2)=C1C",
        "[Co]123Oc4ccccc4C=[N]->1CC[N]->2=Cc1ccccc1O3", "[Co]123Oc4ccccc4/C=[N]->1/CC/[N]->2=C/c1ccccc1O3"]


def _writers():
    from cdxml_toolkit.cdxml_builder import _build_fragment as builder
    from cdxml_toolkit.render.renderer import _build_fragment as renderer
    return [builder, renderer]


def _written(smiles, writer):
    import xml.etree.ElementTree as ET
    from cdxml_toolkit.image.structure_from_image import _rdkit_mol_to_atom_bond_dicts
    from cdxml_toolkit.render.renderer import _IDGen

    mol = Chem.MolFromSmiles(smiles)
    rdDepictor.Compute2DCoords(mol)
    Chem.Kekulize(mol, clearAromaticFlags=True)
    atoms, bonds = _rdkit_mol_to_atom_bond_dicts(mol)
    for atom in atoms:
        atom["x"], atom["y"] = atom["x"] * 9.6, -atom["y"] * 9.6
    xml = writer(atoms, bonds, _IDGen())[0]
    return xml, ET.fromstring(xml)


@pytest.mark.parametrize("writer", _writers())
@pytest.mark.parametrize("smiles", OPEN)
def test_a_double_bond_without_geometry_is_drawn_plain_and_read_back_open(smiles, writer):
    xml, root = _written(smiles, writer)
    assert validate_fragment(smiles, xml)["status"] == "preserved"
    assert not root.findall(".//b[@Display='Wavy']")


@pytest.mark.parametrize("writer", _writers())
def test_a_given_geometry_is_not_lost_or_swapped(writer):
    xml, _ = _written("C/C=C/C", writer)
    validate_fragment("C/C=C/C", xml)
    for other in ("C/C=C\\C", "CC=CC"):
        with pytest.raises(ValueError, match="chemical_semantics_changed"):
            validate_fragment(other, xml)


@pytest.mark.parametrize("writer", _writers())
def test_a_requested_wavy_bond_is_drawn(writer):
    for smiles in ("CC(O)CC |w:1.0|", "CC=CC |w:1.0|"):
        assert len(_written(smiles, writer)[1].findall(".//b[@Display='Wavy']")) == 1


@pytest.mark.parametrize("writer", _writers())
@pytest.mark.parametrize("smiles, kinds, state", [
    ("[CH2]c1ccccc1", ["Electron"], "Doublet"), ("C[C](C)C", ["Electron"], "Doublet"), ("[Br]", ["Electron"], "Doublet"),
    ("CC1(C)CCCC(C)(C)N1[O]", ["Electron"], "Doublet"), ("Cl[C]Cl", ["LonePair"], "Singlet"),
    ("CN1C=CN(C)[C]1", ["LonePair"], "Singlet"), ("[O]", ["Electron"] * 2, "Triplet"),
    ("[Cu+2]", [], None), ("Cl[Sn]Cl", [], None), ("[Mg]", [], None),
])
def test_unpaired_electrons_are_drawn_beside_the_atom(smiles, kinds, state, writer):
    from cdxml_toolkit.cdxml_utils import unmarked_radicals

    xml, root = _written(smiles, writer)
    assert [g.get("SymbolType") for g in root.iter("graphic")] == kinds
    nodes = [n for n in root.iter("n") if n.get("Radical")]
    assert [n.get("Radical") for n in nodes] == ([state] if state else [])
    assert all(n.find("t") is not None for n in nodes)  # a radical carbon shows its letter
    assert {r.get("object") for r in root.iter("represent")} == {n.get("id") for n in nodes}
    assert not unmarked_radicals(root)
    validate_fragment(smiles, xml)


def test_remarks_name_open_bonds_and_lost_marks():
    from cdxml_toolkit.chemistry_semantics import stereo_remarks

    notes, warnings = stereo_remarks("OC(=O)C=Cc1ccccc1")
    assert "C3=C4" in notes[0] and not warnings
    for quiet in ("C/C=C/C", "CC(C)=NN", "CC(=[O+][H])O", "CC=C=CC", "C1CCCCC1", "N[C@@H](C)C(=O)O"):
        assert stereo_remarks(quiet) == ([], []), quiet
    for lost, atom in (("OC(=O)C=[C@@]=CCl", 4), ("O=C1CC[C@]2(C1)CCC(=O)C2", 4), ("Oc1cccc2CC[C@]3(CCc4cccc(O)c34)c12", 8)):
        assert f"at atom {atom} " in stereo_remarks(lost)[1][0]


def test_a_donor_bond_to_boron_is_refused_with_the_accepted_form():
    from cdxml_toolkit.chemistry_semantics import smiles_error

    assert "[NH3+][BH3-]" in smiles_error("[NH3]->[BH3]")
    assert smiles_error("[NH3+][BH3-]") is None and smiles_error("[NH3]->[Pt](Cl)Cl") is None
    assert "not a valid SMILES" in smiles_error("C1CC")


def test_an_edit_carries_groups_and_axes_to_the_product():
    from rdkit.Chem import AllChem
    from cdxml_toolkit.chemistry_semantics import carry_stereo, semantic_key

    cases = [("C[C@H](O)[C@@H](C)c1ccccc1 |&1:1,3|", "[C:1][OH:2]>>[C:1][O:2]C", "C[C@H](OC)[C@@H](C)c1ccccc1 |&1:1,4|")]
    cases += [(f"Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12 |w{w}:10.10|", "[c:1][OH:2]>>[c:1][O:2]C",
               f"COc1ccc2ccccc2c1-c1c(O)ccc2ccccc12 |w{w}:11.11|") for w in "UD"]
    for smiles, smarts, wanted in cases:
        mol = Chem.MolFromSmiles(smiles)
        for (product,) in AllChem.ReactionFromSmarts(smarts).RunReactants((mol,)):
            Chem.SanitizeMol(product)
            assert semantic_key(carry_stereo(mol, product)) == semantic_key(Chem.MolFromSmiles(wanted))
