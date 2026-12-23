"""Symmetric cores: all equally valid atom mappings are compared, not one picked."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.cdxml_builder import mol_to_cdxml
from cdxml_toolkit.chemistry_diff import structural_diff
from cdxml_toolkit.publication.update import replacement_fragment


@pytest.mark.parametrize("before, after", [
    ("c1ccccc1O", "c1ccccc1OC"),
    ("Oc1ccc(O)cc1", "COc1ccc(O)cc1"),
    ("c1ccccc1", "Cc1ccccc1"),
    ("Oc1ccccc1", "Oc1ccccc1C"),
])
def test_mappings_that_agree_give_a_completed_diff(before, after):
    result = structural_diff(before, after)
    assert result["status"] == "completed", result
    assert result["atom_mappings_considered"] >= 1
    assert len([c for c in result["bond_changes"] if c["kind"] == "added"]) == 1


@pytest.mark.parametrize("before, after", [("CO", "COCCO"), ("CCO", "CCOCC(C)O")])
def test_mappings_that_disagree_are_reported_as_ambiguous(before, after):
    result = structural_diff(before, after)
    assert (result["status"], result["reason"]) == ("partial", "ambiguous_atom_mapping")
    assert result["atom_mapping"] is None


def _fragment(smiles):
    text = mol_to_cdxml(smiles)
    root = ET.fromstring(text[text.index("<CDXML"):])
    return root, root.find(".//fragment")


def test_publication_update_accepts_a_symmetric_core_with_one_picture(tmp_path):
    root, fragment = _fragment("Cc1ccccc1")
    replacement_fragment(fragment, "CCc1ccccc1", None, str(tmp_path), root, "c1")


def test_publication_update_refuses_a_core_with_two_pictures(tmp_path):
    root, fragment = _fragment("Oc1ccccc1")
    with pytest.raises(ValueError, match="Symmetric core mapping"):
        replacement_fragment(fragment, "Oc1ccccc1C", None, str(tmp_path), root, "c1")


def test_axes_and_groups_are_compared_by_meaning():
    plain = "Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12"
    kept = structural_diff(plain + " |wU:10.10|", "C" + plain + " |wU:11.11|")
    assert kept["status"] == "completed" and kept["stereo_changes"] == []
    lost = structural_diff(plain + " |wU:10.10|", "C" + plain)
    assert [c["kind"] for c in lost["stereo_changes"]] == ["bond_stereo_changed"]
    # The same racemate drawn as its other enantiomer, and the racemate against one enantiomer.
    racemate = "C[C@H](O)[C@@H](C)c1ccccc1 |&1:1,3|"
    assert structural_diff(racemate, "CO[C@H](C)[C@H](C)c1ccccc1 |&1:2,4|")["stereo_changes"] == []
    pure = structural_diff(racemate, "C[C@H](OC)[C@@H](C)c1ccccc1")
    assert {c["kind"] for c in pure["stereo_changes"]} == {"stereo_group_changed"}


def test_alignment_gives_way_to_a_different_double_bond():
    from rdkit import Chem
    from rdkit.Chem import rdDepictor
    from cdxml_toolkit.chemistry_diff import depict_on

    reference, mol = (Chem.MolFromSmiles(s) for s in ("C/C=C/c1ccccc1", "C/C=C\\c1ccccc1"))
    rdDepictor.Compute2DCoords(reference)
    pairs = depict_on(mol, reference, [(i, i) for i in range(9)])
    assert [i for i, _ in pairs] == [2, 3, 4, 5, 6, 7, 8]
    assert Chem.MolToSmiles(Chem.MolFromMolBlock(Chem.MolToMolBlock(mol))) == Chem.MolToSmiles(mol)
