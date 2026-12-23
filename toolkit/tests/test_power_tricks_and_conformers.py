"""Comprehensive tests for conformer/projection templates, acs_builder power-user tricks,
and draw_figure ring_fills / atom_halos / ts_bracket decorations.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw
from cdxml_toolkit.templates import (
    bicyclic_cage,
    build_conformer_cdxml,
    chair_cyclohexane,
    fischer_projection,
    haworth_pyranose,
    newman_projection,
)

from cdxml_toolkit import acs_builder


# ---------------------------------------------------------------------------
# 1. Conformer & Perspective Templates (conformers.py)
# ---------------------------------------------------------------------------

def test_chair_cyclohexane_chair1_and_chair2_geometry():
    c1 = chair_cyclohexane(
        flip=False,
        substituents={1: {"ax": "OH", "eq": "Me"}, 4: {"eq": "tBu"}},
        cx=180.0,
        cy=160.0,
        bond_length=14.4,
    )
    c2 = chair_cyclohexane(
        flip=True,
        substituents={1: {"ax": "OH", "eq": "Me"}, 4: {"ax": "tBu"}},
        cx=180.0,
        cy=160.0,
        bond_length=14.4,
    )

    assert c1["conformation"] == "chair1" and c2["conformation"] == "chair2"
    for chair in (c1, c2):
        pts = chair["ring_coords"]
        assert len(pts) == 6
        # Opposite ring bonds (0-1 vs 3-4, 1-2 vs 4-5, 2-3 vs 5-0) are strictly parallel
        for k in range(3):
            v1 = (pts[(k + 1) % 6][0] - pts[k][0], pts[(k + 1) % 6][1] - pts[k][1])
            v2 = (pts[(k + 4) % 6][0] - pts[k + 3][0], pts[(k + 4) % 6][1] - pts[k + 3][1])
            assert math.isclose(math.hypot(*v1), 1.3 * 14.4, abs_tol=1e-6)
            assert math.isclose(math.hypot(*v2), 1.3 * 14.4, abs_tol=1e-6)
            cross = v1[0] * v2[1] - v1[1] * v2[0]
            assert abs(cross) < 1e-6

        # Equatorial vectors are parallel to the (i +/- 2) ring bonds and point outward
        for pos in range(1, 7):
            eq_x, eq_y = chair["equatorial_vectors"][pos]
            assert math.isclose(math.hypot(eq_x, eq_y), 14.4, abs_tol=1e-6)
            ref_a = pts[pos % 6]
            ref_b = pts[(pos + 1) % 6]
            rv_x, rv_y = ref_b[0] - ref_a[0], ref_b[1] - ref_a[1]
            assert abs(eq_x * rv_y - eq_y * rv_x) < 1e-6
            outward = (pts[pos - 1][0] - 180.0) * eq_x + (pts[pos - 1][1] - 160.0) * eq_y
            assert outward > 0.0

    # Axial vectors are strictly vertical and invert on ring flip
    for pos in (1, 3, 5):
        assert c1["axial_vectors"][pos] == (0.0, 14.4)
        assert c2["axial_vectors"][pos] == (0.0, -14.4)
    for pos in (2, 4, 6):
        assert c1["axial_vectors"][pos] == (0.0, -14.4)
        assert c2["axial_vectors"][pos] == (0.0, 14.4)

    root = ET.fromstring(c1["cdxml"])
    labels = ["".join(t.itertext()) for t in root.findall("./page/fragment/n/t")]
    assert "OH" in labels and "Me" in labels and "tBu" in labels


def test_newman_projection_staggered_and_eclipsed():
    stag = newman_projection(
        conformation="staggered",
        front=("Me", "H", "H"),
        rear=("Br", "H", "Me"),
        cx=180.0,
        cy=160.0,
        bond_length=24.0,
    )
    eclip = newman_projection(
        conformation="eclipsed",
        front=("Me", "H", "H"),
        rear=("Br", "H", "Me"),
        cx=180.0,
        cy=160.0,
        bond_length=24.0,
    )

    assert stag["front_angles"] == (-90.0, 30.0, 150.0)
    assert stag["rear_angles"] == (-30.0, 90.0, 210.0)
    assert eclip["rear_angles"] == (-76.0, 44.0, 164.0)

    expected_r = 0.48 * 24.0
    assert math.isclose(stag["circle_radius"], expected_r, abs_tol=1e-6)
    for sx, sy in stag["rear_spoke_starts"]:
        assert math.isclose(math.hypot(sx - 180.0, sy - 160.0), expected_r, abs_tol=1e-5)

    root = ET.fromstring(stag["cdxml"])
    oval = root.find('.//page/graphic[@GraphicType="Oval"]')
    assert oval is not None
    assert oval.get("OvalType") == "Circle Filled"
    assert oval.get("color") == "2"


def test_haworth_fischer_and_bicyclic_cages(tmp_path):
    haw = haworth_pyranose(anomer="beta", bond_length=18.0)
    h_root = ET.fromstring(haw["cdxml"])
    displays = [b.get("Display") for b in h_root.findall(".//fragment/b") if b.get("Display")]
    assert "Bold" in displays
    assert displays.count("WedgeBegin") == 3
    assert displays.count("WedgedHashBegin") == 2

    fisch = fischer_projection(
        centers=[{"left": "H", "right": "OH"}, {"left": "OH", "right": "H"}],
        top="CHO",
        bottom="CH2OH",
        bond_length=18.0,
    )
    f_root = ET.fromstring(fisch["cdxml"])
    f_texts = ["".join(t.itertext()) for t in f_root.findall("./page/fragment/n/t")]
    assert "CHO" in f_texts and "CH2OH" in f_texts and f_texts.count("OH") == 2

    for scaf in ("norbornane", "bicyclo_222", "adamantane"):
        cage = bicyclic_cage(scaffold=scaf, substituents={1: "Br"}, bond_length=16.0)
        c_root = ET.fromstring(cage["cdxml"])
        crossing = [b for b in c_root.findall(".//fragment/b") if b.get("CrossingBonds")]
        assert len(crossing) >= 1, f"{scaf} missing CrossingBonds"

    out_file = tmp_path / "chair_out.cdxml"
    cdxml_str = build_conformer_cdxml({"template": "chair", "flip": True}, output_path=out_file)
    assert out_file.is_file() and "<CDXML" in cdxml_str


# ---------------------------------------------------------------------------
# 2. acs_builder.py Power-User Tricks
# ---------------------------------------------------------------------------

def test_acs_builder_ring_fills_atom_halos_and_z_ordering(tmp_path):
    spec = {
        "objects": [
            {
                "type": "molecule",
                "smiles": "c1ccccc1O",
                "at": [150, 120],
                "ring_fills": [{"ring_index": 0, "color": "pastel_blue", "style": "polygon", "inset": 1.0}],
                "atom_halos": [{"atoms": [0, 6], "color": "pastel_yellow", "radius": 8.0}],
            }
        ]
    }
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    out_path = acs_builder.build_from_spec(spec_path, tmp_path / "out.cdxml")
    root = ET.parse(out_path).getroot()
    page = root.find("page")
    assert page is not None

    children_tags = [el.tag for el in list(page)]
    frag_idx = children_tags.index("fragment")
    # Background curve and oval graphics must precede <fragment> in <page>
    assert "curve" in children_tags[:frag_idx]
    assert "graphic" in children_tags[:frag_idx]

    curve = page.find("curve")
    assert curve is not None
    assert curve.get("Closed") == "yes"
    assert curve.get("FillType") == "Solid"
    assert curve.get("LineType") == "None"
    assert curve.get("Z") == "1"

    halos = [g for g in page.findall("graphic") if g.get("OvalType") == "Circle Filled"]
    assert len(halos) == 2


def test_acs_builder_ferrocene_multi_attachment_ts_bracket_orbital_and_interaction():
    doc = acs_builder.Doc()
    # Ferrocene: Fe (atom 0) + two Cp rings (atoms 1..5 and 6..10)
    doc.add_smiles(
        "[Fe].c1cc[cH-]c1.c1cc[cH-]c1",
        at=(180, 140),
        multi_attachments=[
            {"metal_atom": 0, "ligand_atoms": [1, 2, 3, 4, 5], "bond_display": "Dash"},
            {"metal_atom": 0, "ligand_atoms": [6, 7, 8, 9, 10], "bond_order": "dative"},
        ],
    )
    doc.add_ts_bracket((120, 90, 240, 190), superscript="\u2021")
    doc.add_orbital(180, 140, orbital_type="p", angle_deg=-90.0, color="jacs_blue")
    doc.add_interaction((140, 140), (220, 140), style="dashed", color="jacs_red", label="2.05 A", clip_margin=3.5)
    doc.add_conformer({"template": "norbornane", "at": [320, 140]})

    cdxml = doc.to_cdxml()
    root = ET.fromstring(cdxml)

    ma_nodes = root.findall('.//fragment/n[@NodeType="MultiAttachment"]')
    assert len(ma_nodes) == 2
    assert all(len(n.get("Attachments", "").split()) == 5 for n in ma_nodes)

    dative_bonds = [b for b in root.findall(".//fragment/b") if b.get("Order") == "dative"]
    centres = {n.get("id") for n in ma_nodes}
    assert len(dative_bonds) == 1 and dative_bonds[0].get("B") in centres  # the arrow points at the metal
    dashed, = [b for b in root.findall(".//fragment/b") if b.get("Display") == "Dash"]
    assert dashed.get("Order") is None and centres & {dashed.get("B"), dashed.get("E")}

    brackets = root.findall('.//page/graphic[@GraphicType="Bracket"]')
    assert len(brackets) == 2
    assert root.find(".//page/bracketedgroup") is not None
    all_text = " ".join("".join(t.itertext()) for t in root.findall(".//page/t"))
    assert "\u2021" in all_text
    assert "2.05 A" in all_text

    orbital = root.find('.//page/graphic[@GraphicType="Orbital"]')
    assert orbital is not None and orbital.get("OrbitalType") == "p"

    dashed_lines = [
        g for g in root.findall('.//page/graphic[@GraphicType="Line"]') if g.get("LineType") == "Dashed"
    ]
    assert len(dashed_lines) == 1


# ---------------------------------------------------------------------------
# 3. draw_figure with ring_fills, atom_halos, and ts_bracket
# ---------------------------------------------------------------------------

def test_draw_figure_with_ring_fills_atom_halos_and_ts_bracket(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")
    brief = {
        "species": [
            {
                "id": "SM",
                "smiles": "c1ccccc1Br",
                "label": "1",
                "ring_fills": [{"ring_index": 0, "color": "pastel_blue", "style": "polygon", "inset": 1.0}],
                "atom_halos": [{"atoms": [6], "color": "pastel_yellow", "radius": 7.5}],
            },
            {
                "id": "TS",
                "smiles": "c1ccccc1O",
                "label": "TS-1",
                "ts_bracket": True,
            },
        ],
        "steps": [
            {
                "substrates": ["SM"],
                "products": ["TS"],
                "above": ["Pd(PPh3)4, KOH"],
                "below": ["80 C, 4 h"],
            }
        ],
    }
    out_path = tmp_path / "decorated_scheme.cdxml"
    report = figure_draw.draw_figure(brief, output_path=str(out_path))
    assert report["ok"] is True
    assert report["lint"]["issues"] == []
    assert report["readback"]["status"] == "matched"
    # PhBr + KOH -> PhOH leaves KBr undrawn: the balance fails, the drawing checks do not.
    assert report["steps"][0]["balanced"] is False
    assert report["steps"][0]["arrow_reagents_counted"] == ["KOH"]
    assert report["balanced"] is False and report["checks_passed"] is True

    root = ET.parse(out_path).getroot()
    page = root.find("page")
    assert page is not None
    tags = [el.tag for el in list(page)]
    first_frag = tags.index("fragment")
    # Ring fill <curve> and atom halo <graphic> are placed before <fragment>
    assert "curve" in tags[:first_frag]
    assert "graphic" in tags[:first_frag]

    # Transition-state brackets and double dagger (\u2021) are present
    brackets = page.findall('graphic[@GraphicType="Bracket"]')
    assert len(brackets) == 2
    assert page.find("bracketedgroup") is not None
    page_texts = ["".join(t.itertext()) for t in page.findall("t")]
    assert "\u2021" in page_texts


def test_newman_projection_is_one_connected_substituted_ethane():
    from rdkit import Chem
    from cdxml_toolkit.chemistry_semantics import read_fragments

    res = newman_projection(front=("Me", "H", "H"), rear=("Br", "H", "Me"))
    mols = [m for _, m in read_fragments(res["cdxml"])]
    assert len(mols) == 1
    assert len(Chem.GetMolFrags(mols[0])) == 1
    assert Chem.MolToSmiles(mols[0]) == Chem.CanonSmiles("CC[C@@H](C)Br")
    root = ET.fromstring(res["cdxml"])
    assert root.find('.//page/graphic[@OvalType="Circle Filled"]') is not None
    assert len(root.findall(".//fragment/b")) == 7  # 6 spokes + the front-rear C-C bond


def test_conformer_labels_are_real_chemistry():
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors
    from cdxml_toolkit.chemistry_semantics import read_fragments

    haw = [m for _, m in read_fragments(haworth_pyranose()["cdxml"])]
    assert len(haw) == 1 and rdMolDescriptors.CalcMolFormula(haw[0]) == "C6H12O6"
    fis = [m for _, m in read_fragments(fischer_projection(centers=[{"left": "H", "right": "OH"}])["cdxml"])]
    assert len(fis) == 1 and len(Chem.GetMolFrags(fis[0])) == 1
    assert Chem.MolToSmiles(fis[0], isomericSmiles=False) == Chem.CanonSmiles("O=CC(O)CO")


def _layout_issues(cdxml):
    from cdxml_toolkit.mcp_runtime.figure_lint import lint_cdxml
    return [issue["kind"] for issue in lint_cdxml(cdxml)]


@pytest.mark.parametrize("spec", [
    {"anomer": "alpha"}, {"anomer": "beta"},
    {"substituents": {"1": {"down": "OMe"}, "2": {"up": "NHAc"}, "3": {"up": "OAc"}, "4": {"up": "OH"}}},
])
def test_haworth_substituents_are_vertical_and_clear_of_each_other(spec):
    haw = haworth_pyranose(**spec)
    ring = haw["ring_coords"]
    for atom in haw["atoms"]:
        if "direction" in atom:
            x, y = ring[atom["ring_position"]]
            assert atom["x"] == x
            assert (atom["y"] < y) == (atom["direction"] == "up")
    assert _layout_issues(haw["cdxml"]) == []


def test_haworth_anomer_sets_c1_when_the_substituents_leave_it_out():
    haw = haworth_pyranose(anomer="alpha", substituents={5: {"up": "CH2OH"}})
    assert [(a["symbol"], a["direction"]) for a in haw["atoms"] if a.get("direction") and a["ring_position"] == 1] \
        == [("OH", "down")]


@pytest.mark.parametrize("position", range(1, 7))
@pytest.mark.parametrize("flip", [False, True])
def test_neighbouring_equatorial_chair_labels_do_not_overlap(position, flip):
    pair = {position: {"eq": "OMe"}, position % 6 + 1: {"eq": "NH2"}}
    assert _layout_issues(chair_cyclohexane(flip=flip, substituents=pair)["cdxml"]) == []


def test_all_axial_chair_labels_clear_the_ring_bonds_they_pass():
    chair = chair_cyclohexane(substituents={k: {"ax": "OH"} for k in range(1, 7)})
    assert _layout_issues(chair["cdxml"]) == []


@pytest.mark.parametrize("angle", [14, 60, 100, 180])
def test_newman_labels_are_clear_and_the_hidden_carbon_is_not_reported(angle):
    drawing = newman_projection(front=("Me", "H", "H"), rear=("Me", "H", "H"), dihedral_offset=angle)
    assert _layout_issues(drawing["cdxml"]) == []


def test_labels_beside_vertical_bonds_state_their_reading_direction():
    root = ET.fromstring(fischer_projection(top="COOH", bottom="COOH")["cdxml"])
    acids = [n for n in root.findall("./page/fragment/n") if n.find("t") is not None and "".join(n.find("t").itertext()) == "COOH"]
    assert [n.get("LabelDisplay") for n in acids] == ["Left", "Left"]


@pytest.mark.parametrize("spec", [
    {"template": "chair", "substituents": {"7": {"eq": "OH"}}},
    {"template": "chair", "substituents": {"1": {"equatoral": "OH"}}},
    {"template": "chair", "substitutents": {"1": {"eq": "OH"}}},
    {"template": "haworth", "substituents": {"1": {"ax": "OH"}}},
    {"template": "newman", "front": "HHH"},
    {"template": "fischer", "centers": [{"Left": "OH"}]},
    {"template": "norbornane", "substituents": {"9": "Br"}},
    {"template": "boat"},
])
def test_unknown_template_input_is_refused(spec):
    with pytest.raises(ValueError):
        build_conformer_cdxml(spec)


@pytest.mark.parametrize(("reverse", "canonical"), [
    ("HO", "OH"), ("H2N", "NH2"), ("HS", "SH"), ("H3C", "CH3"),
    ("HOCH2", "CH2OH"), ("OHC", "CHO"), ("HOOC", "COOH"), ("MeO2C", "CO2Me"),
    ("MeO", "OMe"), ("AcO", "OAc"), ("AcHN", "NHAc"), ("NC", "CN"), ("BnO", "OBn"),
])
def test_fischer_stores_known_aliases_from_the_attachment_atom_outward(reverse, canonical):
    def projection(label):
        return fischer_projection(centers=[{"left": label, "right": label}])

    drawing = projection(reverse)
    assert drawing["cdxml"] == projection(canonical)["cdxml"]
    assert [a["symbol"] for a in drawing["atoms"] if a.get("role") in ("left", "right")] == [reverse] * 2


@pytest.mark.parametrize(("label", "smiles"), [
    ("MeO", "O=CC(OC)CO"), ("AcO", "O=CC(OC(C)=O)CO"),
    ("AcHN", "O=CC(NC(C)=O)CO"), ("BnO", "O=CC(OCc1ccccc1)CO"),
])
def test_fischer_condensed_substituents_account_for_the_external_bond(label, smiles):
    from rdkit import Chem
    from cdxml_toolkit.chemistry_semantics import read_fragments

    drawing = fischer_projection(centers=[{"left": label, "right": "H"}])
    (_, molecule), = read_fragments(drawing["cdxml"])
    assert Chem.MolToSmiles(molecule, isomericSmiles=False) == Chem.CanonSmiles(smiles)


def test_template_preserves_custom_nicknames_and_explicit_methyl_abbreviation():
    drawing = fischer_projection(centers=[{"left": "His249", "right": "Me"}])
    nodes = ET.fromstring(drawing["cdxml"]).findall("./page/fragment/n")
    nickname, = [n for n in nodes if n.get("NodeType") == "GenericNickname"]
    assert nickname.get("GenericNickname") == "".join(nickname.find("t").itertext()) == "His249"
    assert any(n.get("Element") == "6" and "".join(n.find("t").itertext()) == "Me"
               for n in nodes if n.find("t") is not None)


@pytest.mark.parametrize(("expansion", "expected"), [
    ("OC", "COC"), ("NC(C)=O", "CNC(C)=O"), ("O[C@H](F)Cl", "CO[C@H](F)Cl"),
    ("[15NH2+](C)C", "C[15NH+](C)C"), ("[13CH3]O[*:1]", "CO[13CH3]"),
])
def test_cdxml_builder_expands_single_attachment_with_its_hydrogens_and_stereo(expansion, expected):
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml
    from cdxml_toolkit.chemistry_semantics import read_fragments
    from rdkit import Chem

    doc = build_molecule_cdxml([
        {"index": 1, "symbol": "C", "x": 0, "y": 0},
        {"index": 2, "x": 14.4, "y": 0, "is_abbreviation": True, "abbrev_label": "G", "abbrev_smiles": expansion},
    ], [{"index": 1, "atom1": 1, "atom2": 2, "order": 1}])
    (_, molecule), = read_fragments(doc)
    assert Chem.MolToSmiles(molecule) == Chem.CanonSmiles(expected)


@pytest.mark.parametrize(('left', 'right', 'expected'), [('H', 'OH', 'R'), ('OH', 'H', 'S')])
def test_fischer_preserves_the_configured_glyceraldehyde_enantiomer(left, right, expected):
    from rdkit import Chem
    template = fischer_projection(centers=[{'left': left, 'right': right}])
    molecule, = Chem.MolsFromCDXML(template['cdxml'])
    assert [cip for _, cip in Chem.FindMolChiralCenters(molecule, includeUnassigned=True)] == [expected]


@pytest.mark.parametrize(('anomer', 'reference'), [
    ('alpha', 'OC[C@H]1O[C@H](O)[C@H](O)[C@@H](O)[C@@H]1O'),   # PDB CCD GLC
    ('beta', 'OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O'),   # PDB CCD BGC
])
def test_haworth_glucopyranose_encodes_all_five_centers(anomer, reference):
    from rdkit import Chem
    mol, = Chem.MolsFromCDXML(haworth_pyranose(anomer=anomer)['cdxml'])
    assert Chem.MolToSmiles(mol) == Chem.MolToSmiles(Chem.MolFromSmiles(reference))


@pytest.mark.parametrize(("neighbors", "expected"), [
    ([(19, -2)], "Right"), ([(-8, 4)], "Left"),
    ([(-8, 4), (70, -5)], "Center"), ([(0, 20)], "Center"),
])
def test_literal_nickname_uses_incident_bonds_without_reordering(neighbors, expected):
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml
    label = 'CH2C(OH)2"α"'
    atoms = [{"index": 1, "x": 0, "y": 0, "is_generic": True, "generic_label": label}]
    bonds = []
    for idx, (x, y) in enumerate(neighbors, start=2):
        atoms.append({"index": idx, "x": x, "y": y, "symbol": "C"})
        bonds.append({"index": idx, "atom1": 1, "atom2": idx})
    node = ET.fromstring(build_molecule_cdxml(atoms, bonds)).find('.//n[@NodeType="GenericNickname"]')
    assert node.get("GenericNickname") == "".join(s.text or "" for s in node.findall("t/s")) == label
    assert node.get("LabelDisplay") == node.find("t").get("LabelAlignment") == expected


def test_generic_label_orientation_in_projection_and_multibond_acs():
    projection = fischer_projection(centers=[{"left": "CH2C(OH)2", "right": "H"}])
    node = ET.fromstring(projection["cdxml"]).find('.//n[@NodeType="GenericNickname"]')
    assert node.get("LabelDisplay") == "Right"
    fig = acs_builder.Fig()
    fig.mol("C[*:1]C", at=(50, 50), labels={1: "Linker"}, coords=[(15, 50), (50, 50), (65, 50)])
    node = ET.fromstring(fig.to_cdxml()).find('.//n[@NodeType="GenericNickname"]')
    assert node.get("LabelDisplay") == "Center"


def test_invalid_multiple_attachment_abbreviation_never_drops_the_entire_molecule():
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml
    atoms = [{"index": 1, "x": 0, "y": 0}, {"index": 2, "x": 15, "y": 0,
              "is_abbreviation": True, "abbrev_label": "OC", "abbrev_smiles": "OC"},
             {"index": 3, "x": 30, "y": 0}]
    bonds = [{"atom1": 1, "atom2": 2}, {"atom1": 2, "atom2": 3}]
    with pytest.raises(ValueError, match="attachment"):
        build_molecule_cdxml(atoms, bonds)


@pytest.mark.parametrize(("ports", "smiles"), [([1, 3], "FCOCl"), ([3, 1], "FOCCl")])
def test_bridging_abbreviation_honors_numbered_ports_and_bond_order(ports, smiles):
    from rdkit import Chem
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml
    atoms = [{"index": 1, "x": 0, "y": 0, "symbol": "F"}, {"index": 2, "x": 15, "y": 0,
              "is_abbreviation": True, "abbrev_label": "CO", "abbrev_smiles": "[*:2]OC[*:1]",
              "abbrev_attachments": ports}, {"index": 3, "x": 30, "y": 0, "symbol": "Cl"}]
    bonds = [{"atom1": 2, "atom2": 3}, {"atom1": 1, "atom2": 2}]
    xml = build_molecule_cdxml(atoms, bonds)
    node = ET.fromstring(xml).find('.//n[@NodeType="Fragment"]')
    assert len(node.get("BondOrdering").split()) == 2
    assert node.find("fragment").get("ConnectionOrder").split() == [
        n.get("id") for n in node.findall('./fragment/n[@NodeType="ExternalConnectionPoint"]')]
    mol, = Chem.MolsFromCDXML(xml)
    assert Chem.MolToSmiles(mol) == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.mark.parametrize("end", [(20, 0), (0, -20), (-15, 15)])
def test_abbreviation_expands_along_its_actual_attachment(end):
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml
    atoms = [{"index": 1, "x": 0, "y": 0, "is_abbreviation": True,
              "abbrev_label": "OMe", "abbrev_smiles": "OC"},
             {"index": 2, "x": end[0], "y": end[1]}]
    xml = build_molecule_cdxml(atoms, [{"atom1": 2, "atom2": 1}])
    inner = ET.fromstring(xml).find('.//n[@NodeType="Fragment"]/fragment')
    point = inner.find('n[@NodeType="ExternalConnectionPoint"]')
    x, y = map(float, point.get("p").split())
    assert abs(x * end[1] - y * end[0]) < 0.16
    assert x * end[0] + y * end[1] > 0


def test_outer_abbreviation_bond_order_must_match_the_expansion_port():
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml
    atoms = [{"index": 1, "x": 0, "y": 0, "is_abbreviation": True,
              "abbrev_label": "X", "abbrev_smiles": "*OC"}, {"index": 2, "x": 20, "y": 0}]
    with pytest.raises(ValueError, match="bond orders"):
        build_molecule_cdxml(atoms, [{"atom1": 1, "atom2": 2, "order": 2}])


@pytest.mark.parametrize(("first", "second", "expected"), [
    ("ax", "eq", "Cl[C@@H]1CCCC[C@@H]1Cl"),
    ("ax", "ax", "Cl[C@@H]1CCCC[C@H]1Cl"),
    ("eq", "eq", "Cl[C@H]1CCCC[C@@H]1Cl"),
])
def test_chair_cis_trans_identity_survives_ring_flip(first, second, expected):
    from rdkit import Chem
    for flipped in (False, True):
        swap = {"ax": "eq", "eq": "ax"} if flipped else {"ax": "ax", "eq": "eq"}
        chair = chair_cyclohexane(flip=flipped, substituents={1: {swap[first]: "Cl"}, 2: {swap[second]: "Cl"}})
        mol, = Chem.MolsFromCDXML(chair["cdxml"])
        assert Chem.MolToSmiles(mol) == Chem.MolToSmiles(Chem.MolFromSmiles(expected))


def test_chair_attachment_aliases_refer_to_one_site():
    chair = chair_cyclohexane(substituents={1: {"ax": "Cl", "axial": "Cl"}})
    assert len([b for b in chair["bonds"] if b.get("attachment")]) == 1
    with pytest.raises(ValueError, match="axial"):
        chair_cyclohexane(substituents={1: {"ax": "F", "axial": "Cl"}})


@pytest.mark.parametrize(("front", "rear", "expected"), [
    (("F", "Cl", "Br"), ("H", "Me", "OH"), "C[C@@H](O)[C@](F)(Cl)Br"),
    (("Cl", "F", "Br"), ("H", "Me", "OH"), "C[C@@H](O)[C@@](F)(Cl)Br"),
    (("F", "Cl", "Br"), ("Me", "H", "OH"), "C[C@H](O)[C@](F)(Cl)Br"),
    (("F", "F", "Br"), ("H", "H", "OH"), "OCC(F)(F)Br"),
])
@pytest.mark.parametrize("angle", [0, 14, 60, 150, 271])
def test_newman_retains_each_center_across_rotations(front, rear, expected, angle):
    from rdkit import Chem
    xml = newman_projection(front=front, rear=rear, dihedral_offset=angle)["cdxml"]
    mol, = Chem.MolsFromCDXML(xml)
    assert Chem.MolToSmiles(mol) == Chem.MolToSmiles(Chem.MolFromSmiles(expected))


def test_documented_newman_spec_uses_back_and_dihedral_and_composes_with_other_structures():
    from rdkit import Chem
    spec = {"type": "conformer", "kind": "newman", "at": [35, 40], "front": ["F", "Cl", "Br"],
            "back": ["H", "Me", "OH"], "dihedral_deg": 15}
    xml = acs_builder.build_from_spec({"objects": [spec, {"type": "haworth", "at": [160, 40]},
                                                  {"type": "norbornane", "at": [240, 40]},
                                                  {"type": "molecule", "smiles": "CCO", "at": [305, 40]}]})
    page = ET.fromstring(xml).find("page")
    ids = [node.get("id") for node in page.iter() if node.get("id")]
    assert len(ids) == len(set(ids))
    assert page.find('graphic[@OvalType="Circle"]') is not None
    cage = page.findall("fragment")[2]
    cage_bonds = {b.get("id") for b in cage.findall("b")}
    crossings = [i for b in cage.findall("b") for i in b.get("CrossingBonds", "").split()]
    assert crossings and set(crossings) <= cage_bonds
    actual = [Chem.MolToSmiles(m) for m in Chem.MolsFromCDXML(xml)]
    assert len(actual) == 4 and actual[0] == "C[C@@H](O)[C@](F)(Cl)Br"
    template = ET.fromstring(build_conformer_cdxml(spec)).find("page/fragment")
    rear = [n for n in template.findall("n") if n.get("Element") == "1"][0]
    x, y = map(float, rear.get("p").split())
    assert math.degrees(math.atan2(y - 40, x - 35)) == pytest.approx(-75, abs=0.05)


def _read_smiles(cdxml):
    from rdkit import Chem
    from cdxml_toolkit.chemistry_semantics import read_molecules

    molecule, = read_molecules(cdxml)
    return Chem.CanonSmiles(Chem.MolToSmiles(molecule))


def _planar_ring_smiles(faces, clockwise, oxygen=None):
    """SMILES from 3D coordinates of a six-membered ring seen from above; ``faces``: {position: {"up"/"down": label}}."""
    from rdkit import Chem

    numbers = {"H": 1, "CH3": 6, "OH": 8, "Br": 35}
    mol, xyz = Chem.RWMol(), []
    for k in range(6):
        mol.AddAtom(Chem.Atom(8 if k + 1 == oxygen else 6))
        angle = math.radians(-60.0 * k if clockwise else 60.0 * k)
        xyz.append((1.4 * math.cos(angle), 1.4 * math.sin(angle), 0.0))
    for k in range(6):
        mol.AddBond(k, (k + 1) % 6, Chem.BondType.SINGLE)
    for position, labels in faces.items():
        for face, z in (("up", 1.0), ("down", -1.0)):
            mol.AddBond(position - 1, mol.AddAtom(Chem.Atom(numbers[labels.get(face, "H")])), Chem.BondType.SINGLE)
            x, y, _ = xyz[position - 1]
            xyz.append((1.4 * x, 1.4 * y, z))
    mol = mol.GetMol()
    Chem.SanitizeMol(mol)
    conformer = Chem.Conformer(mol.GetNumAtoms())
    conformer.Set3D(True)
    for i, point in enumerate(xyz):
        conformer.SetAtomPosition(i, point)
    mol.AddConformer(conformer)
    Chem.AssignStereochemistryFrom3D(mol)
    return Chem.CanonSmiles(Chem.MolToSmiles(Chem.RemoveHs(mol)))


@pytest.mark.parametrize("flip", [False, True])
def test_chair_stores_the_configuration_its_faces_show(flip):
    for first in range(1, 7):
        for second in range(first + 1, 7):
            for a, b in (({"ax": "OH"}, {"eq": "Br"}), ({"eq": "OH"}, {"eq": "Br"}),
                         ({"ax": "CH3", "eq": "OH"}, {"ax": "Br", "eq": "H"})):
                chair = chair_cyclohexane(flip=flip, substituents={first: a, second: b})
                ring = chair["ring_coords"]
                turn = sum(ring[k - 1][0] * ring[k][1] - ring[k][0] * ring[k - 1][1] for k in range(6))
                faces = {
                    position: {"up" if (chair["axial_vectors"][position][1] < 0) == (key == "ax") else "down": label
                               for key, label in labels.items()}
                    for position, labels in ((first, a), (second, b))
                }
                assert _read_smiles(chair["cdxml"]) == _planar_ring_smiles(faces, clockwise=turn > 0), (first, second, a, b)


def test_axial_chair_labels_of_the_flipped_ring_clear_the_bonds_they_pass():
    chair = chair_cyclohexane(flip=True, substituents={k: {"ax": "OH"} for k in range(1, 7)})
    assert _layout_issues(chair["cdxml"]) == []


@pytest.mark.parametrize("other", ["H", "CH3"])
def test_haworth_keeps_every_centre_with_two_substituents(other):
    for first in range(1, 6):
        for second in range(first + 1, 6):
            for a, b in (("up", "down"), ("down", "down"), ("up", "up"), ("down", "up")):
                faces = {p: {face: "OH", "down" if face == "up" else "up": other} for p, face in ((first, a), (second, b))}
                assert _read_smiles(haworth_pyranose(substituents=faces)["cdxml"]) \
                    == _planar_ring_smiles(faces, clockwise=True, oxygen=6), faces


@pytest.mark.parametrize(("spec", "smiles"), [
    ({"template": "haworth", "anomer": "beta"}, "OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O"),
    ({"template": "haworth", "anomer": "alpha"}, "OC[C@H]1O[C@H](O)[C@H](O)[C@@H](O)[C@@H]1O"),
    ({"template": "haworth", "substituents": {
        1: {"up": "OH", "down": "H"}, 2: {"up": "H", "down": "OH"}, 3: {"up": "OH", "down": "H"},
        4: {"up": "H", "down": "OH"}, 5: {"up": "CH2OH", "down": "H"}}},
     "OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O"),
    ({"template": "fischer"}, "O=C[C@H](O)CO"),
    ({"template": "fischer", "centers": [{"right": "OH"}, {"left": "OH"}, {"right": "OH"}, {"right": "OH"}]},
     "O=C[C@H](O)[C@@H](O)[C@H](O)[C@H](O)CO"),
    ({"template": "fischer", "centers": [{"left": "OH"}]}, "O=C[C@@H](O)CO"),
    ({"template": "fischer", "centers": [{"left": "NH2", "right": ""}], "top": "COOH", "bottom": "CH3"}, "C[C@H](N)C(=O)O"),
    ({"template": "norbornane"}, "C1CC2CCC1C2"),
    ({"template": "bicyclo_222"}, "C1CC2CCC1CC2"),
    ({"template": "adamantane"}, "C1C2CC3CC1CC(C2)C3"),
    ({"template": "adamantane", "substituents": {1: "OH"}}, "OC12CC3CC(CC(C3)C1)C2"),
    ({"template": "adamantane", "substituents": {2: "OH"}}, "OC1C2CC3CC(C2)CC1C3"),
    ({"template": "norbornane", "substituents": {2: "OH", 5: "Br"}}, "OC1CC2CC1CC2Br"),
    ({"template": "bicyclo_222", "substituents": {2: "OH", 5: "Br"}}, "OC1CC2CCC1CC2Br"),
])
def test_template_reads_back_as_the_compound_it_names(spec, smiles):
    from rdkit import Chem

    assert _read_smiles(build_conformer_cdxml(spec)) == Chem.CanonSmiles(smiles)


@pytest.mark.parametrize(("scaffold", "count"), [("norbornane", 7), ("bicyclo_222", 8), ("adamantane", 10)])
def test_cage_substituents_are_clear_of_the_cage(scaffold, count):
    for position in range(1, count + 1):
        cage = bicyclic_cage(scaffold=scaffold, substituents={position: "Br"})
        assert _layout_issues(cage["cdxml"]) == [], position


@pytest.mark.parametrize("center", [{}, {"left": "", "right": None}, "OH"])
def test_fischer_center_without_a_substituent_is_refused(center):
    with pytest.raises(ValueError, match="Fischer center"):
        fischer_projection(centers=[center])
