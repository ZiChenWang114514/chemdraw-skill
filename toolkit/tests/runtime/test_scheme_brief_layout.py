"""Layouts of schemes from a brief: carried intermediates, arrow reagents, captions, frames and group labels."""
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cdxml_toolkit.cdxml_utils import drawn_fragment_bbox
from cdxml_toolkit.chemistry_semantics import read_fragments
from cdxml_toolkit.mcp_runtime import figure_house, figure_lint
from cdxml_toolkit.mcp_runtime.figure_draw import _expected_drawings, _step_descriptors, draw_figure
from cdxml_toolkit.publication.house_styles import group_matches
from cdxml_toolkit.render.compact_parser import ParseError, parse_compact
from cdxml_toolkit.render.renderer import render
from rdkit import Chem


def _sp(ident, smiles, label=None, **more):
    return {"id": ident, "smiles": smiles, **({"label": label} if label else {}), **more}


def _draw(tmp_path, species, steps, **more):
    brief = {"cleanup_reaction": False, "species": species, "steps": steps, **more}
    report = draw_figure(brief, str(tmp_path / "figure.cdxml"))
    assert report["ok"], report
    return report, ET.parse(report["output_path"]).getroot().find("page")


def _text(t):
    return "".join(s.text or "" for s in t.iter("s"))


def _texts(page):
    return [_text(t) for t in page.findall("t")]


def _group_labels(page):
    return [_text(n.find("t")) for n in page.iter("n") if n.get("NodeType") == "Fragment"]


def _find(page, smiles):
    key = Chem.CanonSmiles(smiles)
    root = ET.Element("CDXML")
    root.append(page)
    ids = [str(i) for i, m in read_fragments(ET.tostring(root, encoding="unicode")) if Chem.MolToSmiles(m) == key]
    return [f for f in page.iter("fragment") if f.get("id") in ids]


CHALCONE = "O=C(/C=C/c1ccccc1)c1ccccc1"
ROUTE = [_sp("a", "CC(=O)c1ccccc1", "1"), _sp("b", "O=Cc1ccccc1", "2"), _sp("c", CHALCONE, "3"), _sp("w", "O"),
         _sp("n", "NNc1ccccc1", "4"), _sp("p", "C1C(c2ccccc2)N(c2ccccc2)N=C1c1ccccc1", "5"),
         _sp("q", "c1ccc(-c2cc(-c3ccccc3)n(-c3ccccc3)n2)cc1", "6")]


@pytest.mark.parametrize("products", [["c", "w"], ["w", "c"]])
@pytest.mark.parametrize("wrap", ["serpentine", "repeat"])
def test_the_next_step_starts_from_the_product_it_uses(tmp_path, products, wrap):
    report, page = _draw(tmp_path, ROUTE, [
        {"substrates": ["a", "b"], "products": products, "above": ["NaOH"], "yield": "90%"},
        {"substrates": ["c", "n"], "products": ["p"], "above": ["AcOH"]},
        {"substrates": ["p"], "products": ["q"], "above": ["DDQ"]}], max_width=380, wrap=wrap)
    assert report["checks_passed"], report["warnings"]
    copies = _find(page, CHALCONE)
    assert len(copies) == 1 or wrap == "repeat"
    x1, _, x2, bottom = drawn_fragment_bbox(copies[0])
    yields = [t for t in page.findall("t") if _text(t) == "90%"]
    assert len(yields) == 1 and x1 < float(yields[0].get("p").split()[0]) < x2
    if wrap == "serpentine":
        down = next(a for a in page.iter("arrow") if a.get("Tail3D").split()[0] == a.get("Head3D").split()[0])
        assert x1 < float(down.get("Tail3D").split()[0]) < x2
        assert "4" in _texts(page)  # the reactant beside the turn keeps its number


def test_expected_drawings_count_a_carried_intermediate_once_and_a_repeated_reagent_twice():
    brief = {"species": [_sp(i, "C") for i in "abrw"] + [_sp("c", "CC")], "steps": [
        {"substrates": ["a", "r"], "products": ["b", "w"]}, {"substrates": ["r", "b"], "products": ["c", "w"]}]}
    drawn = _expected_drawings(_step_descriptors(brief), "sequential")
    assert drawn == {"a": 1, "r": 2, "b": 1, "w": 2, "c": 1}


def test_divergent_branches_draw_their_other_substrate(tmp_path):
    report, page = _draw(tmp_path, [
        _sp("am", "Nc1ccc(Br)cc1", "2"), _sp("bo", "OB(O)c1ccccc1", "A"), _sp("bi", "Nc1ccc(-c2ccccc2)cc1", "3"),
        _sp("k", "CCO", "B"), _sp("cn", "Nc1ccc(OCC)cc1", "4")],
        [{"substrates": ["am", "bo"], "products": ["bi"], "above": ["Pd"]},
         {"substrates": ["am", "k"], "products": ["cn"], "above": ["Cu"]}])
    assert report["layout"] == "divergent" and report["checks_passed"], report["warnings"]
    assert {"A", "B", "2", "3", "4"} <= set(_texts(page))
    assert len(_find(page, "Nc1ccc(Br)cc1")) == 1


AMIDE = [_sp("an", "Nc1ccc(Br)cc1", "1"), _sp("bz", "O=C(Cl)c1ccccc1", "A"),
         _sp("am", "O=C(Nc1ccc(Br)cc1)c1ccccc1", "2")]


@pytest.mark.parametrize("entry", ["bz", {"structure": "bz"}])
@pytest.mark.parametrize("side", ["above", "below"])
def test_a_species_named_at_the_arrow_is_drawn_there(tmp_path, entry, side):
    report, page = _draw(tmp_path, AMIDE, [{"substrates": ["an"], "products": ["am"], side: [entry, "Et3N"]}])
    assert report["checks_passed"], report["warnings"]
    assert "bz" not in _texts(page) and "A" in _texts(page)
    (reagent,) = _find(page, "O=C(Cl)c1ccccc1")
    arrow_y = float(page.find("arrow").get("Tail3D").split()[1])
    _, top, _, bottom = drawn_fragment_bbox(reagent)
    assert bottom < arrow_y if side == "above" else top > arrow_y
    assert not any("not used" in note for note in report["notes"])


def test_an_id_that_is_also_a_substrate_stays_text_and_is_named(tmp_path):
    steps = [{"substrates": ["an", "bz"], "products": ["am"], "above": ["bz"]}]
    report, page = _draw(tmp_path, AMIDE, steps)
    assert "bz" in _texts(page) and any("structure" in note and "bz" in note for note in report["notes"])


@pytest.mark.parametrize("entry, message", [({"structure": "nope"}, "not in species"),
                                            ({"structure": "bz", "colour": "red"}, "accepted keys: ['structure']")])
def test_a_bad_arrow_structure_is_refused(tmp_path, entry, message):
    report = draw_figure({"species": AMIDE, "steps": [
        {"substrates": ["an"], "products": ["am"], "above": [entry]}]}, str(tmp_path / "x.cdxml"))
    assert not report["ok"] and message in " ".join(report["errors"])


def test_captions_and_frames_get_their_own_room(tmp_path):
    species = [{**AMIDE[0], "box": True, "caption": "commercially available, $2/g"},
               {**AMIDE[2], "box": {"color": "#dc3220"}, "caption": "key intermediate for the late-stage diversification"}]
    report, page = _draw(tmp_path, species, [
        {"substrates": ["an"], "products": ["am"], "above": ["BzCl"], "below": ["THF"], "yield": "72%"}])
    assert report["checks_passed"], report["lint"]
    frames = [[float(v) for v in g.get("BoundingBox").split()] for g in page.iter("graphic")]
    arrow = page.find("arrow")
    assert frames[0][2] < float(arrow.get("Tail3D").split()[0]) < float(arrow.get("Head3D").split()[0]) < frames[1][0]


def test_a_frame_across_an_arrow_or_another_frame_is_an_issue():
    page = ('<CDXML><page><arrow id="9" Tail3D="40 20 0" Head3D="90 20 0" ArrowheadHead="Full"/>'
            '<graphic id="1" GraphicType="Rectangle" BoundingBox="0 0 60 40"/>'
            '<graphic id="2" GraphicType="Rectangle" BoundingBox="{}"/></page></CDXML>')
    crossing = figure_lint.frame_issues(page.format("50 10 120 60"))  # the arrow runs out of one and into the other
    assert {tuple(i["ids"]) for i in crossing} == {("1", "9"), ("2", "9"), ("1", "2")}
    nested = figure_lint.frame_issues(page.format("-10 -10 150 60"))
    assert {tuple(i["ids"]) for i in nested} == {("1", "9")}


def test_a_number_far_from_its_structure_is_found(tmp_path):
    report, _ = _draw(tmp_path, AMIDE, [{"substrates": ["an"], "products": ["am"], "above": ["bz"]}])
    root = ET.parse(report["output_path"]).getroot()
    grounded = [{"id": s["id"], "smiles": s["smiles"], "label": s["label"]} for s in AMIDE]
    assert figure_house.unlabelled_species(ET.tostring(root, encoding="unicode"), grounded) == []
    number = next(t for t in root.find("page").findall("t") if _text(t) == "2")
    x, y = number.get("p").split()
    number.set("p", f"{x} {float(y) + 15}")
    assert figure_house.unlabelled_species(ET.tostring(root, encoding="unicode"), grounded) == ["am"]


# --- group labels --------------------------------------------------------------

def _groups(smiles, names):
    return sorted(name for name, _, _ in group_matches(Chem.MolFromSmiles(smiles), names))


def test_boc_and_cbz_are_for_heteroatoms_and_esters_for_carbon():
    assert _groups("CC(C)(C)OC(=O)c1ccccc1", ["Boc"]) == ["CO2tBu"]
    assert _groups("CC(C)(C)OC(=O)N1CCCC1", ["Boc"]) == ["Boc"]
    assert _groups("O=C(CCNC(=O)OCc1ccccc1)OCc1ccccc1", ["Cbz"]) == ["CO2Bn", "Cbz"]
    assert _groups("CC(C)(C)OC(=O)N1CCCC1", ["CO2tBu"]) == ["Boc"]


def _baran(tmp_path, species, **more):
    ids = [s["id"] for s in species]
    return _draw(tmp_path, species, [{"substrates": ids[:-1], "products": ids[-1:], "above": ["cat."], "yield": "85%"}],
                 style="baran_group", **more)


TYROSINE = [
    _sp("8", "COC(=O)[C@H](Cc1ccc(OCc2ccccc2)cc1)NC(=O)OCc1ccccc1", "8"),
    _sp("9", "O=C1c2ccccc2C(=O)N1CCBr", "9"),
    _sp("10", "COC(=O)[C@H](Cc1ccc(OCc2ccccc2)cc1)N(CCN1C(=O)c2ccccc2C1=O)C(=O)OCc1ccccc1", "10")]


def test_the_layout_uses_the_size_of_the_labels(tmp_path):
    report, page = _baran(tmp_path, TYROSINE)
    assert report["checks_passed"], report["warnings"]
    assert report["readback"]["labels_missing"] == []
    for frag in page.findall("fragment"):
        saved = [float(v) for v in frag.get("BoundingBox").split()]
        assert saved == pytest.approx(drawn_fragment_bbox(frag), abs=1.0)


def test_a_label_turns_away_from_a_neighbouring_ring(tmp_path):
    _, page = _baran(tmp_path, TYROSINE)
    turned = [n for n in page.iter("n") if n.get("LabelDisplay") in ("Left", "Right") and n.get("NodeType") == "Fragment"]
    assert [_text(n.find("t")) for n in turned] == ["CO2Me", "CO2Me"]
    assert all(n.find("t").get("LabelJustification") == n.get("LabelDisplay") for n in turned)


ETHER = [_sp("a", "Oc1ccc(Br)cc1", "1"), _sp("b", "CI", "2"), _sp("p", "COc1ccc(Br)cc1", "3")]


def test_a_formed_bond_keeps_its_group_drawn_out(tmp_path):
    report, page = _baran(tmp_path, ETHER)
    assert "OMe" not in _group_labels(page) and "new_bond_color" in report["style"]["applied"]
    assert len([b for b in page.iter("b") if b.get("color")]) == 1


def test_an_abbreviate_list_that_hides_a_colour_is_reported(tmp_path):
    hidden = {**ETHER[2], "abbreviate": ["OMe"], "bond_colors": [{"bonds": [[0, 1]], "color": "#D55E00"}]}
    report, page = _baran(tmp_path, [*ETHER[:2], hidden])
    assert _group_labels(page) == ["OMe"]
    assert any("OMe" in w and "hides" in w for w in report["warnings"])
    assert not any(a.startswith(("new_bond_color", "species colours")) for a in report["style"]["applied"])


def test_a_measured_arrow_is_shortened_before_condition_lines_are_broken(tmp_path):
    report, page = _draw(tmp_path, [
        _sp("a", "COC(=O)c1ccc(Br)cc1OC", "1a"), _sp("b", "OB(O)c1ccc(C(F)(F)F)cc1", "2a"),
        _sp("p", "COC(=O)c1ccc(-c2ccc(C(F)(F)F)cc2)cc1OC", "3aa")],
        [{"substrates": ["a", "b"], "products": ["p"], "above": ["Pd(PPh3)4 (5 mol%)", "K2CO3"],
          "below": ["dioxane/H2O, 80 \u00b0C"], "yield": "85%"}], style="acs_jacs")
    assert report["checks_passed"], report["warnings"]
    assert "dioxane/H2O, 80 \u00b0C" in _texts(page)
    assert any(s.startswith("measured.arrow_length") for s in report["style"]["skipped"])
    assert not any(a.startswith("measured.arrow_length") for a in report["style"]["applied"])


def test_a_yield_with_an_ee_is_not_nested_in_parentheses(tmp_path):
    report, page = _draw(tmp_path, [_sp("a", "CC(=O)c1ccccc1", "1"), _sp("p", "C[C@H](O)c1ccccc1", "2")],
                         [{"substrates": ["a"], "products": ["p"], "above": ["cat."], "yield": "85% (94% ee)"}],
                         style="rsc_journals")
    assert "2 (85%, 94% ee)" in _texts(page)
    assert report["readback"]["scheme"]["steps"][0]["yield"]["status"] == "verified"


# --- compact text --------------------------------------------------------------

LETTERS = '''@title Two steps
A{CCO} -->|a| B{CC=O} -->|b| C{CC(=O)O}
step 1:
  above: "ice bath"
@conditions
(a) "PCC, CH2Cl2"
(b) "NaClO2"
'''


def test_letters_stand_on_the_arrows_and_their_text_only_in_the_key():
    page = ET.fromstring(render(parse_compact(LETTERS)).split("?>", 1)[-1].split(".dtd\" >", 1)[-1]).find("page")
    texts = _texts(page)
    assert {"a", "b", "ice bath", "Two steps"} <= set(texts)
    assert sum("PCC" in t for t in texts) == 1
    tops = {_text(t): float(t.get("p").split()[1]) for t in page.findall("t")}
    assert tops["Two steps"] == min(tops.values()) and tops["ice bath"] < tops["a"]
    assert page.find("room") is None


@pytest.mark.parametrize("text, message", [
    ("@tilte x\nA{CCO} --> B{CC=O}", "Accepted: @layout"),
    ("A{CCO} -->|a| B{CC=O}", "no such entry"),
    ('A{CCO} --> B{CC=O}\n  [3] above: "x"', "step 3"),
    ("A{CCO} --(a)--> B{CC=O}", "Unexpected text"),
    ("@layout divergent\nA{CCO} --> B{CC=O} --> C{CC(=O)O}", "one reaction chain"),
])
def test_compact_text_that_would_be_ignored_is_refused(text, message):
    with pytest.raises(ParseError, match=message):
        parse_compact(text)
