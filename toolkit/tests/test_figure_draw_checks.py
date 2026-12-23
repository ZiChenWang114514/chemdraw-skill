"""draw_figure: name/SMILES cross-check, arrow-reagent balance and metal-complex templates."""
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit import postconditions
from cdxml_toolkit.mcp_runtime import figure_draw, metal_templates


def _step(substrates, products, above=("rt",)):
    return {"substrates": substrates, "products": products, "above": list(above)}


def test_a_name_that_resolves_to_another_structure_stops_the_run(tmp_path):
    brief = {"species": [{"id": "a", "name": "benzene", "smiles": "Cc1ccccc1"},
                         {"id": "b", "smiles": "OCc1ccccc1"}],
             "steps": [_step(["a"], ["b"])]}
    report = figure_draw.draw_figure(brief, str(tmp_path / "x.cdxml"))
    assert report["ok"] is False
    assert "benzene" in report["errors"][0] and "c1ccccc1" in report["errors"][0]
    assert "Cc1ccccc1" in report["errors"][0]


def test_a_matching_name_an_unknown_name_and_a_free_text_label_pass(tmp_path):
    brief = {"species": [{"id": "a", "name": "toluene", "smiles": "Cc1ccccc1", "label": "benzene"},
                         {"id": "b", "name": "my alcohol 7", "smiles": "OCc1ccccc1"}],
             "steps": [_step(["a"], ["b"])]}
    report = figure_draw.draw_figure(brief, str(tmp_path / "x.cdxml"))
    assert report["ok"] is True, report.get("errors")


def test_above_arrow_reagents_with_structures_count_toward_the_balance(tmp_path):
    # Br2 above the arrow supplies the missing atoms: C6H6 + Br2 -> C6H5Br + HBr.
    brief = {"species": [{"id": "s", "smiles": "c1ccccc1"}, {"id": "p", "smiles": "Brc1ccccc1"},
                         {"id": "hbr", "smiles": "Br"}, {"id": "br2", "smiles": "BrBr"}],
             "steps": [_step(["s"], ["p", "hbr"], above=["br2, FeBr3 (cat.)", "rt, 2 h"])]}
    report = figure_draw.draw_figure(brief, str(tmp_path / "x.cdxml"))
    step = report["steps"][0]
    assert step["balanced"] is True
    assert step["arrow_reagents_counted"] == ["br2"]


def test_an_unbalanced_step_is_reported_apart_from_the_drawing_checks(tmp_path):
    # A scheme that leaves out a by-product is drawn correctly: checks_passed is about the file.
    brief = {"species": [{"id": "s", "smiles": "CC(=O)Cl"}, {"id": "p", "smiles": "CC(N)=O"}],
             "steps": [_step(["s"], ["p"], above=["heat"])]}
    report = figure_draw.draw_figure(brief, str(tmp_path / "x.cdxml"))
    assert report["steps"][0]["balanced"] is False
    assert report["balanced"] is False
    assert report["checks_passed"] is True
    assert any("written only as text is normal" in w for w in report["warnings"])


def test_the_balance_is_one_line_for_the_whole_route(tmp_path):
    species = [{"id": f"s{n}", "smiles": "C" * n + "(=O)OCC"} for n in (2, 3, 4)]
    species += [{"id": f"p{n}", "smiles": "C" * n + "(=O)O"} for n in (2, 3, 4)]
    brief = {"species": species, "steps": [_step([f"s{n}"], [f"p{n}"]) for n in (2, 3, 4)]}
    reports, warnings, notes = figure_draw._check_balance(brief, {s["id"]: s["smiles"] for s in species})
    assert [r["balanced"] for r in reports] == [False] * 3
    # Ethanol's carbons are lost to a by-product: a note, and no warning for each step.
    assert warnings == []
    assert len(notes) == 1 and all(f"step {n}" in notes[0] for n in (1, 2, 3))


def test_a_retrosynthetic_step_is_drawn_open_and_balanced_backwards(tmp_path):
    brief = {"species": [{"id": "t", "smiles": "c1ccc(-c2ccccc2)cc1"}, {"id": "a", "smiles": "Brc1ccccc1"},
                         {"id": "b", "smiles": "OB(O)c1ccccc1"}],
             "steps": [{**_step(["t"], ["a", "b"]), "arrow": "retrosynthetic"}]}
    out = tmp_path / "retro.cdxml"
    report = figure_draw.draw_figure(brief, str(out))
    assert report["checks_passed"], report["warnings"]
    # The precursors hold BrB(OH)2 more than the target, which is a by-product, not a missing reactant.
    assert report["steps"][0]["missing"]["side"] == "products" and not report["warnings"]
    (arrow,) = ET.parse(str(out)).getroot().iter("arrow")
    assert (arrow.get("ArrowheadType"), arrow.get("LineType")) == ("Angle", "Double")


def test_numbered_r_groups_are_drawn_and_told_apart(tmp_path):
    brief = {"kind": "molecule", "species": [{"id": "a", "smiles": "[*:1]c1ccc(C(=O)[*:2])cc1", "label": "1"}]}
    out = tmp_path / "r.cdxml"
    report = figure_draw.draw_figure(brief, str(out))
    assert report["checks_passed"], report["warnings"]
    names = [n.get("GenericNickname") for n in ET.parse(str(out)).getroot().iter("n") if n.get("GenericNickname")]
    assert names == ["R1", "R2"]
    from cdxml_toolkit.chemistry_semantics import read_molecules, semantic_key
    from rdkit import Chem

    drawn = semantic_key(read_molecules(out)[0])
    assert drawn == semantic_key(Chem.MolFromSmiles("[1*]c1ccc(C(=O)[2*])cc1"))
    assert drawn != semantic_key(Chem.MolFromSmiles("[2*]c1ccc(C(=O)[1*])cc1"))


@pytest.mark.parametrize("lines, pitch", [
    (["DMF", "80 C"], 11.5), (["K2CO3", "DMF"], 13.12), (["DMF", "Fe3+"], 14.12),
])
def test_condition_lines_are_placed_at_the_pitch_chemdraw_sets(lines, pitch):
    from cdxml_toolkit.render import renderer

    lines = lines * 6
    assert renderer._lines_depth(lines) == pytest.approx(11 * pitch, abs=0.1)
    text, _ = renderer._build_text_element(lines, 100.0, renderer.above_arrow_baseline(300.0, lines), renderer._IDGen(1))
    bottom = float(ET.fromstring(text).get("BoundingBox").split()[3])
    assert bottom < 300.0


def test_the_balance_verdict_is_false_before_unknown_before_true():
    verdict = figure_draw.balance_verdict
    assert verdict([{"balanced": True}, {"balanced": True}]) is True
    assert verdict([{"balanced": True}, {"balanced": None}]) is None
    assert verdict([{"balanced": None}, {"balanced": False}]) is False
    assert verdict([]) is True


def _fragments(path):
    return [f for f in ET.parse(str(path)).getroot().iter("fragment")]


@pytest.mark.parametrize("name", ["Pd(PPh3)4", "Pd(dppf)Cl2", "ferrocene", "Grubbs II", "Wilkinson's catalyst"])
def test_metal_complexes_are_drawn_connected(tmp_path, name):
    brief = {"species": [{"id": "s", "smiles": "Brc1ccccc1"}, {"id": "cat", "name": name},
                         {"id": "p", "smiles": "c1ccccc1"}],
             "steps": [_step(["s", "cat"], ["p"])]}
    out = tmp_path / "x.cdxml"
    report = figure_draw.draw_figure(brief, str(out))
    assert report["ok"] is True, report.get("errors")
    assert report["readback"]["status"] == "matched"
    assert report["readback"]["metal_connectivity"] == []
    for fragment in _fragments(out):
        assert postconditions.check_connected_metal(metal_templates.fragment_graph(fragment)).ok
    template = metal_templates.find_template(name=name)
    if template.hapto:
        assert any(n.get("NodeType") == "MultiAttachment" for f in _fragments(out) for n in f.findall("n"))


@pytest.mark.parametrize("template", metal_templates.TEMPLATES, ids=lambda t: t.id)
def test_each_template_has_the_reagent_table_atoms(template):
    from rdkit import Chem
    from cdxml_toolkit.chemistry_semantics import semantic_key

    mol = Chem.MolFromSmiles(template.smiles)
    assert mol is not None
    # The primary name, where the reagent table has it, has the same atoms as the template.
    table = figure_draw.offline_structure(template.names[0])
    if table:
        loose = [semantic_key(metal_templates._without_dative(m)) for m in (mol, Chem.MolFromSmiles(table))]
        assert loose[0] == loose[1]


def test_a_loose_reagent_table_smiles_is_upgraded_to_the_template(tmp_path):
    loose = "[Pd]." + ".".join(["P(c1ccccc1)(c1ccccc1)c1ccccc1"] * 4)
    assert not postconditions.check_connected_metal(loose).ok
    brief = {"species": [{"id": "s", "smiles": "Brc1ccccc1"}, {"id": "cat", "smiles": loose, "name": "Pd(PPh3)4"},
                         {"id": "p", "smiles": "c1ccccc1"}],
             "steps": [_step(["s", "cat"], ["p"])]}
    report = figure_draw.draw_figure(brief, str(tmp_path / "x.cdxml"))
    assert report["ok"] is True, report.get("errors")
    assert report["species"][1]["template"] == "pd_pph3_4"
    assert postconditions.check_connected_metal(report["species"][1]["smiles"]).ok


@pytest.mark.parametrize("style", [None, "acs1996", "wiley", "rsc", "nature"])
def test_compound_numbers_are_bold_under_journal_presets(tmp_path, style):
    brief = {"species": [{"id": "a", "smiles": "Cc1ccccc1", "label": "1"},
                         {"id": "b", "smiles": "OCc1ccccc1", "label": "2a"}],
             "steps": [_step(["a"], ["b"])]}
    if style:
        brief["style"] = style
    out = tmp_path / "x.cdxml"
    report = figure_draw.draw_figure(brief, str(out))
    assert report["ok"] is True
    runs = [s for s in ET.parse(str(out)).getroot().iter("s") if s.text in ("1", "2a")]
    assert len(runs) == 2
    assert all(int(s.get("face")) & 1 for s in runs)


def test_plain_captions_fit_their_widest_line():
    from cdxml_toolkit.cdxml_utils import text_line_widths
    from cdxml_toolkit.render import renderer
    for caption in ("99%", "100%", "WWW", "M2"):
        xml, _ = renderer._build_text_element([caption], 0, 0, renderer._IDGen(1), use_formatting=False)
        text = ET.fromstring(xml)
        left, _, right, _ = map(float, text.get("BoundingBox").split())
        assert right - left >= max(text_line_widths(text))


def test_move_wide_scheme_inside_printable_area_preserves_arrow_and_label():
    xml = ('<CDXML PrintMargins="36 36 36 36"><page><arrow Tail3D="100 30 0" Head3D="560 30 0" '
           'BoundingBox="100 25 560 35"/><t p="580 60" BoundingBox="568 50 592 62">'
           '<s>100%</s></t></page></CDXML>')
    root = ET.fromstring(figure_draw.fit_print_width(xml))
    x = float(root.find(".//t").get("p").split()[0])
    tip = float(root.find(".//arrow").get("Head3D").split()[0])
    assert x - tip == 20
    assert float(root.get("BoundingBox").split()[2]) <= 540
    assert float(root.find(".//t").get("BoundingBox").split()[2]) <= 540


PPH3 = "P(c1ccccc1)(c1ccccc1)c1ccccc1"


@pytest.mark.parametrize("template", metal_templates.TEMPLATES, ids=lambda t: t.id)
def test_every_donor_bond_of_a_template_starts_at_a_donor_atom(template):
    from rdkit import Chem

    donors = [b.GetBeginAtom() for b in Chem.MolFromSmiles(template.smiles).GetBonds()
              if b.GetBondType() == Chem.BondType.DATIVE]
    assert {a.GetSymbol() for a in donors if a.GetFormalCharge() == 0} <= {"P", "N", "O", "S"}
    assert {a.GetSymbol() for a in donors if a.GetFormalCharge()} <= {"C"}  # carbon monoxide


@pytest.mark.parametrize("typed, meant", [
    (f"Cl[Pd](Cl)({PPH3})P(c1ccccc1)(c1ccccc1)c1ccccc1", f"Cl[Pd](Cl)(<-{PPH3})<-{PPH3}"),
    ("Cl[Pd](Cl)(n1ccccc1)n1ccccc1", "Cl[Pd](Cl)(<-n1ccccc1)<-n1ccccc1"),
])
def test_plain_bonds_to_a_metal_are_read_as_donor_bonds(typed, meant):
    from rdkit import Chem
    from cdxml_toolkit.chemistry_semantics import semantic_key

    assert semantic_key(Chem.MolFromSmiles(metal_templates.donor_bonds(typed))) == semantic_key(Chem.MolFromSmiles(meant))


@pytest.mark.parametrize("smiles", ["c1ccccc1[Pd]Br", "CC(=O)O[Pd]OC(C)=O", "[Pd]n1cccc1", "C[P](C)(C)=O", "not a smiles"])
def test_other_bonds_are_left_as_written(smiles):
    assert metal_templates.donor_bonds(smiles) == smiles


def test_phosphines_drawn_across_each_other_become_labels(tmp_path):
    ru = f"Cl[Ru](Cl)(<-{PPH3})(<-{PPH3})<-{PPH3}"
    brief = {"kind": "molecule", "species": [{"id": "ru", "smiles": ru, "label": "1"}]}
    out = tmp_path / "ru.cdxml"
    report = figure_draw.draw_figure(brief, str(out))
    assert report["checks_passed"], report["warnings"]
    assert "PPh3 as a label" in report["lint"]["relayout"]["changed"][0]
    page = ET.parse(str(out)).getroot().find("page")
    labels = ["".join(n.find("t").itertext()) for n in page.iter("n") if n.get("NodeType") == "Fragment"]
    assert labels == ["PPh3", "PPh3", "PPh3"]

    brief["species"][0]["abbreviate"] = []
    kept = figure_draw.draw_figure(brief, str(tmp_path / "kept.cdxml"))
    assert not any(n.get("NodeType") == "Fragment" for n in ET.parse(kept["output_path"]).iter("n"))


@pytest.mark.parametrize("species", [
    {"name": "Pd(dppf)Cl2"}, {"name": "ferrocene"},
    {"smiles": "[Fe+2].c1cc[cH-]c1.CN(C)Cc1ccc[cH-]1"},
    {"smiles": "[Fe+2].c1ccc(cc1)P(c1ccccc1)c1ccc[cH-]1.c1ccc(cc1)P(c1ccccc1)c1ccc[cH-]1"},
], ids=["dppf-pd", "ferrocene", "aminomethyl", "dppf"])
def test_sandwich_complexes_are_joined_clear_and_labelled(tmp_path, species):
    out = tmp_path / "x.cdxml"
    report = figure_draw.draw_figure({"kind": "molecule", "species": [{"id": "a", "label": "1", **species}]}, str(out))
    assert report["checks_passed"], report["warnings"]
    fragment = _fragments(out)[0]
    rings = {n.get("id") for n in fragment.findall("n") if n.get("NodeType") == "MultiAttachment"}
    assert len(rings) == 2
    # A plain line runs from each ring centre to the metal.
    joined = [b for b in fragment.findall("b") if {b.get("B"), b.get("E")} & rings]
    assert len(joined) == 2 and not any(b.get("Order") for b in joined)


def test_ions_that_are_not_a_sandwich_keep_their_drawing():
    assert metal_templates.find_template(smiles="[Na+].c1cc[cH-]c1") is None
    assert metal_templates.find_template(smiles="[Fe+].c1cc[cH-]c1.c1cc[cH-]c1") is None
