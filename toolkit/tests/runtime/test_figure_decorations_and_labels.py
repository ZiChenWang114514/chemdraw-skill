"""Regression tests for draw_figure decorations and condition-label subscripts."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw
from cdxml_toolkit.text_formatting import build_formatted_s_xml, needs_subscript

# Methanol drawn with an explicit H node first and O before C: CDXML node order
# (H, O, C) differs from the species SMILES "CO" order (C, O).
_SWAPPED = """<?xml version="1.0" encoding="UTF-8" ?>
<CDXML><colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/></colortable>
<page id="1">
<fragment id="10">
<n id="11" p="100 100" Element="1"/>
<n id="12" p="114.4 100" Element="8"/>
<n id="13" p="128.8 100"/>
<b id="14" B="11" E="12"/><b id="15" B="12" E="13"/>
</fragment>
<fragment id="20">
<n id="21" p="200 100" Element="1"/>
<n id="22" p="214.4 100" Element="8"/>
<n id="23" p="228.8 100"/>
<b id="24" B="21" E="22"/><b id="25" B="22" E="23"/>
</fragment>
</page></CDXML>"""


def _halo_centers(cdxml: str) -> list[str]:
    page = ET.fromstring(str(cdxml).split("?>", 1)[-1]).find("page")
    return [g.get("Center3D") for g in page.findall('graphic[@OvalType="Circle Filled"]')]


def test_atom_halo_maps_smiles_index_through_substructure_match():
    brief = {"species": [{"id": "M", "smiles": "CO", "atom_halos": [{"atoms": [0]}]}]}
    grounded = [{"id": "M", "smiles": "CO"}]
    centers = _halo_centers(figure_draw._apply_decorations(_SWAPPED, brief, grounded))
    # Atom 0 of "CO" is the carbon, drawn at x=128.8 (third node), in both fragments.
    assert centers[0].startswith("128.80 100.00")


def test_species_sharing_a_structure_each_get_their_own_decorations():
    brief = {"species": [
        {"id": "M1", "smiles": "CO", "atom_halos": [{"atoms": [0]}]},
        {"id": "M2", "smiles": "OC", "atom_halos": [{"atoms": [0]}]},
    ]}
    grounded = [{"id": "M1", "smiles": "CO"}, {"id": "M2", "smiles": "OC"}]
    centers = _halo_centers(figure_draw._apply_decorations(_SWAPPED, brief, grounded))
    # M1 atom 0 = C of the first fragment; M2 atom 0 = O of the second fragment.
    assert sorted(c.split()[0] for c in centers) == ["128.80", "214.40"]


def test_unmatched_fragment_fails_loudly(monkeypatch):
    brief = {"species": [{"id": "M", "smiles": "CO", "atom_halos": [{"atoms": [0]}]}]}
    grounded = [{"id": "M", "smiles": "CO"}]
    monkeypatch.setattr(figure_draw.figure_house, "semantic_key", lambda mol: "same")
    from rdkit import Chem
    monkeypatch.setattr(figure_draw.figure_house, "read_fragments",
                        lambda c: [("10", _with_coords("CCl"))])
    with pytest.raises(ValueError, match="does not match"):
        figure_draw._apply_decorations(_SWAPPED, brief, grounded)


def test_species_ts_bracket_uses_fresh_ids_and_atom_ids():
    brief = {"species": [{"id": "M", "smiles": "CO", "ts_bracket": True}]}
    out = str(figure_draw._apply_decorations(_SWAPPED, brief, [{"id": "M", "smiles": "CO"}]))
    page = ET.fromstring(out.split("?>", 1)[-1]).find("page")
    group = page.findall("bracketedgroup")
    assert len(group) == 2  # both drawings of the species
    assert group[0].get("BracketedObjectIDs") == "11 12 13"
    new_ids = [int(el.get("id")) for el in page.iter() if el.tag in ("graphic", "bracketedgroup", "t")]
    assert min(new_ids) == 26


def test_step_ts_bracket_true_is_rejected():
    brief = {"species": [{"id": "M", "smiles": "CO"}], "steps": [{"products": ["M"], "ts_bracket": True}]}
    with pytest.raises(ValueError, match="species id"):
        figure_draw._apply_decorations(_SWAPPED, brief, [{"id": "M", "smiles": "CO"}])
    brief["steps"][0]["ts_bracket"] = "M"
    out = str(figure_draw._apply_decorations(_SWAPPED, brief, [{"id": "M", "smiles": "CO"}]))
    assert "bracketedgroup" in out


@pytest.mark.parametrize("label", ["L1 (15 mol%)", "L2", "P1, CuI", "cat. 3"])
def test_ligand_labels_are_not_subscripted(label):
    xml = build_formatted_s_xml(label)
    assert 'face="32"' not in xml
    # The formula face (96) would make ChemDraw subscript the digit itself.
    assert 'face="96"' not in xml


@pytest.mark.parametrize("formula,digits", [
    ("H2O", "2"), ("Et3N", "3"), ("NiBr2", "2"), ("CO2Me", "2"), ("K2CO3", "2"), ("H2, Pd/C", "2"),
])
def test_formula_digits_stay_subscripted(formula, digits):
    assert needs_subscript(formula)
    assert f'face="32">{digits}</s>' in build_formatted_s_xml(formula)


def test_draw_figure_condition_with_ligand_label(monkeypatch, tmp_path):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")
    brief = {
        "species": [{"id": "A", "smiles": "Brc1ccccc1"}, {"id": "B", "smiles": "c1ccccc1"}],
        "steps": [{"substrates": ["A"], "products": ["B"], "above": ["NiBr2, L1 (15 mol%)"]}],
    }
    out = tmp_path / "s.cdxml"
    figure_draw.draw_figure(brief, output_path=str(out))
    runs = [(s.get("face"), s.text) for s in ET.parse(out).getroot().iter("s")]
    assert ("32", "2") in runs
    assert any(face == "0" and "L1" in (text or "") for face, text in runs)


def _with_coords(smiles):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.MolFromSmiles(smiles)
    AllChem.Compute2DCoords(mol)
    return mol


def test_species_ts_bracket_is_upright_around_the_drawn_labels(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")
    brief = {"species": [{"id": "a", "smiles": "CC(=O)Cl"}, {"id": "t", "smiles": "CC(O)(Cl)OC", "ts_bracket": True},
                         {"id": "b", "smiles": "COC(C)=O"}],
             "steps": [{"substrates": ["a"], "products": ["t"]}, {"substrates": ["t"], "products": ["b"]}]}
    result = figure_draw.draw_figure(brief, output_path=str(tmp_path / "ts.cdxml"))
    assert result["ok"] and result["lint"]["issues"] == []
    page = ET.parse(tmp_path / "ts.cdxml").getroot().find("page")
    left, right = ([float(v) for v in g.get("BoundingBox").split()] for g in page.findall("graphic[@GraphicType='Bracket']"))
    assert left[0] == left[2] and left[1] > left[3]  # drawn upwards, so the lips point right
    assert right[0] == right[2] and right[1] < right[3]


def test_unknown_ts_bracket_option_is_refused(tmp_path):
    brief = {"species": [{"id": "M", "smiles": "CO", "ts_bracket": {"sup": "n"}}]}
    with pytest.raises(ValueError, match="superscript"):
        figure_draw._apply_decorations(_SWAPPED, brief, [{"id": "M", "smiles": "CO"}])


@pytest.mark.parametrize("species", [
    {"smiles": "*CC(*)c1ccccc1 |$star_e;;;star_e;;;;;;$,Sg:n:1,2,4,5,6,7,8,9:n:ht|"},
    {"smiles": "*CC(*)(C)C(=O)OC", "repeat_unit": {"label": "m"}},
])
def test_draw_figure_brackets_a_polymer_repeat_unit(species, tmp_path, monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")
    out = tmp_path / "polymer.cdxml"
    result = figure_draw.draw_figure({"kind": "molecule", "species": [{"id": "a", **species}]}, output_path=str(out))
    assert result["ok"] and result["lint"]["issues"] == []
    page = ET.parse(out).getroot().find("page")
    assert len(page.findall("graphic[@GraphicType='Bracket']")) == 2
    assert len(list(page.iter("crossingbond"))) == 2
    assert ["".join(n.find("t").itertext()).strip() for n in page.iter("n") if n.get("GenericNickname")] == ["*", "*"]


def test_a_repeat_unit_that_is_not_drawn_is_reported(tmp_path):
    from cdxml_toolkit.mcp_runtime import figure_tools, official_overrides

    smiles = "*CC* |Sg:n:1,2:n:ht|"
    drawn = official_overrides.draw_molecule({"smiles": smiles}, str(tmp_path / "a.cdxml"))
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"objects": [{"type": "molecule", "smiles": smiles}]}), encoding="utf-8")
    composed = figure_tools.compose_chemical_figure(str(manifest), str(tmp_path / "b.cdxml"))
    for result in (drawn, composed):
        assert any("repeat unit" in warning for warning in result["warnings"])


_ALCOHOL = "COC(=O)c1ccccc1[C@H](C)O"
_SAME = {i: {"id": i, "smiles": _ALCOHOL, "label": f"2{i}", "caption": f"caption {i}"} for i in ("x", "y", "z")}
_SAME["x"].update(box=True, color="#FF0000", ts_bracket=True)
_KETONE = {"id": "k", "smiles": "COC(=O)c1ccccc1C(C)=O", "label": "1"}


@pytest.mark.parametrize("steps, extra", [
    ([(["k"], ["y"]), (["y"], ["x"])], {}),
    ([(["y"], ["x"]), (["k"], ["y"])], {}),
    ([(["k"], ["y"]), (["k"], ["x"])], {}),
    ([(["k"], ["z", "y"]), (["y"], ["x"])], {}),
    ([(["k"], ["z", "y"]), (["y"], ["x"])], {"steps_per_row": 1}),
    ([(["k"], ["z", "y"]), (["y"], ["x"])], {"steps_per_row": 1, "wrap": "repeat"}),
    ([(["k"], ["z"]), (["z"], ["x", "y"]), (["y"], ["k2"])], {"steps_per_row": 1}),
])
@pytest.mark.parametrize("style", [None, "acs_jacs"])
def test_species_of_one_structure_keep_what_the_brief_gives_them(steps, extra, style, tmp_path):
    used = {i for step in steps for side in step for i in side}
    species = [s for s in (*_SAME.values(), _KETONE, {**_KETONE, "id": "k2", "label": "3"}) if s["id"] in used]
    out = tmp_path / "same.cdxml"
    report = figure_draw.draw_figure(
        {"species": species, "cleanup_reaction": False, **extra, **({"style": style} if style else {}),
         "steps": [{"substrates": a, "products": b} for a, b in steps]}, str(out), render=False)
    assert report["checks_passed"], report["warnings"]
    page = ET.parse(out).getroot().find("page")
    house = figure_draw.figure_house
    captioned = {}
    for frag in page.findall("fragment"):
        texts = [house._text_of(t) for t in house._lines_under(page, frag)]
        for caption in (t for t in texts if t.startswith("caption")):
            captioned[caption[-1]] = frag
            assert texts[0] == f"2{caption[-1]}"
    assert set(captioned) == used & set(_SAME)
    colors = {i: frag.find("n").get("color") for i, frag in captioned.items()}
    assert colors["x"] and list(colors.values()).count(colors["x"]) == 1
    left, top, right, bottom = house._frag_box(captioned["x"])
    frame = next(g for g in page.findall("graphic") if g.get("GraphicType") == "Rectangle")
    x1, y1, x2, y2 = (float(v) for v in frame.get("BoundingBox").split())
    assert x1 < left and y1 < top and x2 > right and y2 > bottom
    atoms = {n.get("id") for n in captioned["x"].findall("n")}
    bracketed = [set(g.get("BracketedObjectIDs").split()) for g in page.findall("bracketedgroup")]
    assert bracketed and all(ids <= atoms for ids in bracketed)


def test_a_number_under_the_wrong_one_of_two_equal_structures_is_found(tmp_path):
    species = [_SAME["y"], _SAME["z"]]
    brief = {"species": species, "steps": [{"substrates": ["z"], "products": ["y"]}], "cleanup_reaction": False}
    out = tmp_path / "same.cdxml"
    assert figure_draw.draw_figure(brief, str(out), render=False)["readback"]["labels_missing"] == []
    grounded = figure_draw.with_uses(brief, species, None)
    swapped = out.read_text(encoding="utf-8").replace("2y", "2?").replace("2z", "2y").replace("2?", "2z")
    assert sorted(figure_draw.figure_house.unlabelled_species(swapped, grounded)) == ["y", "z"]
