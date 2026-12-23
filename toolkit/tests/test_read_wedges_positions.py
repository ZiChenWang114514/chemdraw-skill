"""read_wedges takes atom positions as they arrive from JSON (string keys)."""

import json
import random

import pytest

pytest.importorskip("rdkit")

from PIL import Image, ImageDraw
from rdkit import Chem
from rdkit.Chem import rdDepictor

from cdxml_toolkit.mcp_runtime.figure_tools import compose_chemical_figure, rdkit_workbench
from cdxml_toolkit.vision.stereo_audit import check_transcription, read_wedges, visual_checkpoints

SMILES = "CC(N)C(=O)O"
# Atom 1 is the centre; 0 = CH3, 2 = N, 3 = C(=O)O.  Image y grows downward.
POSITIONS = {0: (-1.0, 0.0), 1: (0.0, 0.0), 2: (0.0, -1.0), 3: (1.0, 0.5)}
WEDGES = [{"atom": 1, "neighbor": 2, "kind": "wedge"}]


def test_string_keys_from_json_match_int_keys():
    as_json = json.loads(json.dumps(POSITIONS))
    assert set(as_json) == {"0", "1", "2", "3"}
    expected = read_wedges(SMILES, WEDGES, POSITIONS)["smiles"]
    assert read_wedges(SMILES, WEDGES, as_json)["smiles"] == expected
    assert read_wedges(SMILES, WEDGES, [as_json])["smiles"] == expected


@pytest.mark.parametrize("positions", [{}, [], [{}]])
def test_no_coordinates_is_a_failure(positions):
    with pytest.raises(ValueError, match="coordinates"):
        read_wedges(SMILES, WEDGES, positions)


def test_no_wedges_is_a_failure():
    with pytest.raises(ValueError, match="wedge"):
        read_wedges(SMILES, [], POSITIONS)


@pytest.mark.parametrize("positions, missing", [
    (None, "0, 1, 2, 3"),
    ({0: (-1.0, 0.0), 1: (0.0, 0.0), 2: (0.0, -1.0)}, r"atom\(s\) 3"),
])
def test_missing_positions_are_refused_by_name(positions, missing):
    with pytest.raises(ValueError, match=missing):
        read_wedges(SMILES, WEDGES, positions)


def _drawn(smiles):
    """A depicted molecule with its wedges as a reader would list them (pixels, y down)."""
    mol = Chem.MolFromSmiles(smiles)
    rdDepictor.Compute2DCoords(mol)
    Chem.WedgeMolBonds(mol, mol.GetConformer())
    kinds = {Chem.BondDir.BEGINWEDGE: "wedge", Chem.BondDir.BEGINDASH: "hash"}
    wedges = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx(), kinds[b.GetBondDir()])
              for b in mol.GetBonds() if b.GetBondDir() in kinds]
    xy = mol.GetConformer().GetPositions()
    return mol, wedges, [(300 + 30 * x, 300 - 30 * y) for x, y, _ in xy]


@pytest.mark.parametrize("smiles", [
    "C[C@@H]1CC[C@H]([C@@H](C1)O)C(C)C",
    "CC1([C@@H](N2[C@H](S1)[C@@H](C2=O)NC(=O)Cc3ccccc3)C(=O)O)C",
    "OC[C@H]1O[C@@H](OC)[C@H](O)[C@@H](O)[C@@H]1O",
])
def test_any_atom_order_gives_the_drawn_isomer(smiles):
    mol, wedges, xy = _drawn(smiles)
    for seed in range(8):
        order = list(range(mol.GetNumAtoms()))
        random.Random(seed).shuffle(order)
        flat = Chem.RenumberAtoms(mol, order)
        Chem.RemoveStereochemistry(flat)
        new = {old: i for i, old in enumerate(order)}
        result = read_wedges(
            flat, [{"atom": new[a], "neighbor": new[b], "kind": k} for a, b, k in wedges],
            {new[i]: p for i, p in enumerate(xy)})
        assert result["smiles"] == Chem.CanonSmiles(smiles)
        returned = Chem.MolFromSmiles(result["smiles"])
        for i, j in result["atom_map"].items():
            assert flat.GetAtomWithIdx(i).GetSymbol() == returned.GetAtomWithIdx(j).GetSymbol()
        assert Chem.MolToSmiles(Chem.MolFromMolBlock(result["molblock"])) == result["smiles"]


def test_molblock_keeps_atom_order_and_drawn_places():
    mol, wedges, xy = _drawn("C[C@H](N)C(=O)O")
    result = read_wedges(SMILES, [{"atom": a, "neighbor": b, "kind": k} for a, b, k in wedges], xy)
    back = Chem.MolFromMolBlock(result["molblock"])
    assert [a.GetSymbol() for a in back.GetAtoms()] == list("CCNCOO")
    drawn, original = back.GetConformer().GetPositions(), mol.GetConformer().GetPositions()
    assert abs((drawn - drawn[0]) - (original - original[0])).max() < 0.01


def test_wedge_away_from_a_stereocentre_is_a_warning():
    result = read_wedges("CC(C)CC", [{"atom": 1, "neighbor": 2, "kind": "wedge"}],
                         [(0, 10), (10, 5), (10, -5), (20, 10), (30, 5)])
    assert any("atom 1 sets no stereocentre" in w for w in result["warnings"])


def test_open_centres_and_double_bonds_are_reported_with_the_drawn_geometry():
    result = read_wedges("CC(O)C=CC", [{"atom": 1, "neighbor": 2, "kind": "wedge"}],
                         {0: (0, 10), 1: (10, 5), 2: (10, -5), 3: (20, 10), 4: (30, 5), 5: (40, 10)})
    assert any("3=4" in w and "show E" in w for w in result["warnings"])
    assert "/" not in result["smiles"]
    result = read_wedges("CC1CCC(C(C)C)C(O)C1", [{"atom": 1, "neighbor": 0, "kind": "wedge"}],
                         {0: (0, -1), 1: (0, 0), 2: (-1, 0.5), 10: (1, 0.5)})
    assert any("undefined: atom 4, 8" in w for w in result["warnings"])


def test_misread_narrow_end_names_the_atom_that_was_given():
    with pytest.raises(ValueError, match="center 2: .*narrow"):
        read_wedges("CC(O)CC", [{"atom": 2, "neighbor": 1, "kind": "wedge"}],
                    [(0, 10), (10, 5), (10, -5), (20, 10), (30, 5)])


@pytest.mark.parametrize("silyl, name", [
    ("[Si](C)(C)C", "3 carbons [TMS]"), ("[Si](CC)(CC)CC", "6 carbons [TES]"),
    ("[Si](C)(C)C(C)(C)C", "6 carbons [TBS]"), ("[Si](C(C)C)(C(C)C)C(C)C", "9 carbons [TIPS]"),
    ("[Si](CCC)(CCC)CCC", "9 carbons (other, other, other)"),
    ("[Si](c1ccccc1)(c1ccccc1)C(C)(C)C", "16 carbons [TBDPS]"),
    ("[Si](c1ccccc1)(c1ccccc1)c1ccccc1", "18 carbons [TPS]"),
    ("[Si](C)(C)c1ccccc1", "8 carbons (Me, Me, Ph)"),
])
def test_silyl_groups_are_named_by_their_substituents(silyl, name):
    assert name in " ".join(visual_checkpoints("CO" + silyl))


def test_checkpoints_list_rings_charges_isotopes_and_radicals():
    assert "6-membered" in " ".join(visual_checkpoints("C1CCCCC1C1CCCC1"))
    assert "7-membered" in " ".join(visual_checkpoints("C1CCCCCC1"))
    assert "1 N charge +" in " ".join(visual_checkpoints("C[N+](C)(C)CC(=O)[O-]"))
    assert "2H" in " ".join(visual_checkpoints("[2H]C"))
    assert "unpaired" in " ".join(visual_checkpoints("C[CH2]"))


@pytest.mark.parametrize("operation, options", [
    ("inspect", {}), ("edit_structure", {"set_atom": [{"atom": 6, "element": "O"}]}),
    ("read_wedges", {"wedges": [{"atom": 5, "neighbor": 6, "kind": "wedge"}],
                     "positions": {"4": [0, 0], "5": [1, 0.5], "6": [1, 1.5], "7": [2, 0]}})])
def test_checkpoints_and_atoms_share_their_numbers(operation, options, tmp_path):
    result = rdkit_workbench([{"smiles": "OCC(=O)C[C@H](N)C"}], operation, options, str(tmp_path / "r.json"))
    [entry] = result["results"]
    listed = next(c for c in result["checkpoints"] if c.startswith("heteroatoms")).split("?): ")[1].split(", ")
    assert listed == [f"{a['index']} {a['element']}" for a in entry["atoms"] if a["element"] != "C"]
    if operation == "edit_structure":
        assert result["index_convention"] == "zero_based_order_of_returned_smiles"
        returned = Chem.MolFromSmiles(result["smiles"])
        assert [a["element"] for a in entry["atoms"]] == [a.GetSymbol() for a in returned.GetAtoms()]
    else:
        assert listed[0] == "0 O"


def _picture(path, mol, xy):
    """Lines and letters of a structure on white, as a source image would show them."""
    image = Image.new("RGB", (640, 640), "white")
    pen = ImageDraw.Draw(image)
    for b in mol.GetBonds():
        i, j = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        pen.line([xy[i], xy[j]], fill="black", width=2)
    for a in mol.GetAtoms():
        if a.GetSymbol() != "C":
            x, y = xy[a.GetIdx()]
            pen.rectangle([x - 7, y - 7, x + 18, y + 7], fill="white")
            pen.text((x - 4, y - 6), a.GetSymbol() + ("H" if a.GetTotalNumHs() else ""), fill="black")
    image.save(path)


def test_check_transcription_finds_a_missed_methyl_and_a_bond_without_a_line(tmp_path):
    mol, _, xy = _drawn("CC1([C@@H](N2[C@H](S1)[C@@H](C2=O)NC(=O)Cc3ccccc3)C(=O)O)C")
    source = tmp_path / "source.png"
    _picture(source, mol, xy)
    whole = check_transcription(mol, xy, source)
    assert whole["bonds_without_ink"] == [] and whole["unexplained_ink"] == []

    missed = Chem.RWMol(mol)
    missed.RemoveAtom(0)
    Chem.SanitizeMol(missed)
    [box] = check_transcription(missed, xy[1:], source)["unexplained_ink"]
    assert box[0] - 5 <= xy[0][0] <= box[2] + 5 and box[1] - 5 <= xy[0][1] <= box[3] + 5

    longer = Chem.MolFromSmiles("CCO")
    points = [xy[1], xy[0], (xy[0][0] * 2 - xy[1][0], xy[0][1] * 2 - xy[1][1])]
    assert [r["atoms"] for r in check_transcription(longer, points, source)["bonds_without_ink"]] == [[1, 2]]


def test_check_transcription_operation_writes_an_overlay_and_gives_no_verdict(tmp_path):
    mol, _, xy = _drawn("CCO")
    _picture(tmp_path / "source.png", mol, xy)
    result = rdkit_workbench(
        [{"smiles": "CCO"}], "check_transcription",
        {"reference_image": str(tmp_path / "source.png"), "positions": {str(i): p for i, p in enumerate(xy)},
         "image_output_path": str(tmp_path / "overlay.png")}, str(tmp_path / "check.json"))
    assert (tmp_path / "overlay.png").is_file()
    assert result["results"][0]["visual_review"] == "pending_agent_inspection"
    with pytest.raises(ValueError, match="positions"):
        rdkit_workbench([{"smiles": "CCO"}], "check_transcription",
                        {"reference_image": str(tmp_path / "source.png")})


def test_coordinates_in_another_atom_order_are_a_warning(tmp_path):
    mol, _, xy = _drawn("CC1CCC(C(C)C)C(O)C1")
    for name, points in (("same", xy), ("other", xy[::2] + xy[1::2])):
        manifest = tmp_path / f"{name}.json"
        manifest.write_text(json.dumps({"version": 1, "objects": [
            {"type": "molecule", "id": "menthol", "smiles": Chem.MolToSmiles(mol, canonical=False),
             "coordinates": [[x / 2, y / 2] for x, y in points]}]}), encoding="utf-8")
        warnings = compose_chemical_figure(str(manifest), str(tmp_path / f"{name}.cdxml"))["warnings"]
        assert any("menthol: the coordinates draw bond" in w for w in warnings) == (name == "other")
