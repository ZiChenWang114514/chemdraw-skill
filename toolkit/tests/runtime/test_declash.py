"""Fresh depictions whose atom labels collide are turned or flipped until they are clear."""
from __future__ import annotations

import hashlib
import math
import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("rdkit")

from rdkit import Chem  # noqa: E402

from cdxml_toolkit.cdxml_utils import label_issues  # noqa: E402
from cdxml_toolkit.chemistry_semantics import read_molecules, semantic_key  # noqa: E402
from cdxml_toolkit.render import renderer  # noqa: E402
from cdxml_toolkit.render.declash import declash  # noqa: E402

SITAGLIPTIN = "N[C@@H](CC(=O)N1CCn2c(nnc2C(F)(F)F)C1)Cc1cc(F)c(F)cc1F"
BOC_OSELTAMIVIR = "CCOC(=O)C1=C[C@@H](OC(CC)CC)[C@H](NC(C)=O)[C@@H](NC(=O)OC(C)(C)C)C1"


def _fragment(smiles, straighten=False):
    atoms, bonds = renderer._smiles_to_fragment_data(smiles, straighten=straighten)[:2]
    return ET.fromstring(renderer._build_fragment(atoms, bonds, renderer._IDGen(1000))[0])


def _plain_fragment(mol):
    return ET.fromstring(renderer._build_fragment(*renderer._mol_fragment_data(mol, 0.0, 0.0),
                                                  renderer._IDGen(1000))[0])


def _depiction(smiles, straighten=False):
    mol = Chem.MolFromSmiles(smiles)
    renderer._compute_coords(mol, straighten)
    return mol


@pytest.mark.parametrize("smiles, straighten", [(SITAGLIPTIN, False), (BOC_OSELTAMIVIR, True)])
def test_crowded_drugs_come_out_with_clear_labels(smiles, straighten):
    assert label_issues(_plain_fragment(_depiction(smiles, straighten)))  # the plain depiction clashes
    fragment = _fragment(smiles, straighten)
    assert label_issues(fragment) == []
    drawn = ET.tostring(fragment, encoding="unicode")
    assert [semantic_key(m) for m in read_molecules(drawn)] == [semantic_key(Chem.MolFromSmiles(smiles))]


def test_a_clear_depiction_is_left_alone():
    mol = _depiction("CC(=O)Nc1ccc(O)cc1")
    before = mol.GetConformer().GetPositions().tolist()
    assert declash(mol, lambda m: ET.tostring(_plain_fragment(m), encoding="unicode")) is None
    assert mol.GetConformer().GetPositions().tolist() == before


def test_a_turn_that_would_change_the_molecule_is_never_chosen():
    # Every candidate other than the original fails to draw, as one that lost its E/Z would.
    mol = _depiction(SITAGLIPTIN)
    original = mol.GetConformer().GetPositions().tolist()
    first = []

    def draw(trial):
        if first and trial.GetConformer().GetPositions().tolist() != original:
            raise ValueError("does not read back as the molecule")
        first.append(1)
        return ET.tostring(_plain_fragment(trial), encoding="unicode")

    assert declash(mol, draw) is None
    assert mol.GetConformer().GetPositions().tolist() == original


def test_double_bond_geometry_survives_the_cleanup():
    smiles = r"C/C(=C\C(=O)OC(C)(C)C)/C(F)(F)F"  # (E)-crotonate-like, crowded tert-butyl and CF3
    fragment = _fragment(smiles)
    drawn = ET.tostring(fragment, encoding="unicode")
    assert [semantic_key(m) for m in read_molecules(drawn)] == [semantic_key(Chem.MolFromSmiles(smiles))]


def _points(path):
    return [tuple(map(float, n.get("p").split()[:2])) for n in ET.parse(path).getroot().iter("n") if n.get("p")]


def test_layout_from_keeps_the_earlier_orientation(tmp_path):
    from cdxml_toolkit.mcp_server.server import _layout_following
    from cdxml_toolkit.naming.mol_builder import draw_molecule

    first = tmp_path / "paracetamol.cdxml"
    cdxml = draw_molecule({"smiles": "CC(=O)Nc1ccc(O)cc1"})["cdxml"]
    # Mirror the drawing, as a chemist might have, so a fresh layout would not match it.
    root = ET.fromstring(cdxml)
    for n in root.iter("n"):
        x, y = map(float, n.get("p").split()[:2])
        n.set("p", f"{400 - x:.2f} {y:.2f}")
    first.write_text(ET.tostring(root, encoding="unicode"), encoding="utf-8")
    digest = hashlib.sha256(first.read_bytes()).hexdigest()

    layout = _layout_following(str(first), "CC(=O)Nc1ccc(OC)cc1", None)
    second = tmp_path / "methoxy.cdxml"
    second.write_text(draw_molecule({"smiles": "CC(=O)Nc1ccc(OC)cc1"}, layout_mol=layout)["cdxml"], encoding="utf-8")

    old = _points(first)
    new = _points(second)
    shared = [new[i] for i in list(range(9)) + [10, 11]]  # the new methyl is atom 9
    shift = [sum(p[k] for p in old) / len(old) - sum(p[k] for p in shared) / len(shared) for k in (0, 1)]
    moved = max(math.dist(p, (q[0] + shift[0], q[1] + shift[1])) for p, q in zip(old, shared))
    assert moved < 0.5 * 14.4
    assert hashlib.sha256(first.read_bytes()).hexdigest() == digest


def test_layout_from_needs_one_structure(tmp_path):
    from cdxml_toolkit.mcp_server.server import _layout_following

    empty = tmp_path / "empty.cdxml"
    empty.write_text('<CDXML><page id="1"/></CDXML>', encoding="utf-8")
    with pytest.raises(ValueError, match="one drawn structure"):
        _layout_following(str(empty), "CCO", None)
