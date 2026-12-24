"""Routes that fork: every intermediate once, the same steps from every input and on reading back."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter

import pytest
from rdkit.Chem import CanonSmiles

from cdxml_toolkit.mcp_runtime import figure_lint
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
from cdxml_toolkit.perception.scheme_reader import read_scheme
from cdxml_toolkit.render import renderer
from cdxml_toolkit.render.compact_parser import parse_compact
from cdxml_toolkit.render.parser import parse_yaml

SMILES = {
    "a": "Brc1ccc(cc1)C(=O)OC", "b": "O=C(OC)c1ccc(cc1)-c1ccccc1", "c": "O=C(O)c1ccc(cc1)-c1ccccc1",
    "d": "OCc1ccc(cc1)-c1ccccc1", "e": "O=Cc1ccc(cc1)-c1ccccc1", "f": "BrCc1ccc(cc1)-c1ccccc1",
    "g": "NCc1ccc(cc1)-c1ccccc1", "h": "N#Cc1ccc(cc1)-c1ccccc1", "i": "O=C(NCc1ccccc1)c1ccc(cc1)-c1ccccc1",
    "j": "NC(=O)c1ccc(cc1)-c1ccccc1",
}
ROUTES = {
    "one step then two branches": ["a>b", "b>c", "b>d"],
    "three branches": ["a>b", "b>c", "b>d", "b>g"],
    "branches carried on": ["a>b", "b>c", "c>j", "b>d", "d>e"],
    "fork on a later row": ["a>b", "b>c", "c>j", "j>h", "h>g", "h>e"],
    "fork inside a fork": ["a>b", "b>c", "b>d", "d>e", "d>f"],
    "merge then fork": ["b>c", "h>g", "c+g>i", "i>j", "i>d"],
    "fork then merge": ["a>b", "b>c", "b>g", "c+g>i"],
    "both products carried on": ["i>c+g", "c>b", "g>h"],
    "retrosynthetic tree": ["i=>c+g", "c=>b", "g=>h"],
    "retrosynthetic tree, one side": ["i=>c+g", "g=>h"],
    "separate reactions": ["a>b", "h>g"],
    "two ways to one intermediate": ["d>e", "h>e", "e>c", "e>g"],
    "two branches to one intermediate": ["b>c", "b>d", "d>e", "c>e", "e>g"],
}


def _steps(route):
    for text in ROUTES[route]:
        retro = "=>" in text
        left, right = text.split("=>" if retro else ">")
        yield left.split("+"), right.split("+"), "retrosynthetic" if retro else "solid"


def _edges(steps, smiles):
    return Counter((tuple(sorted(CanonSmiles(smiles(s)) for s in left)),
                    tuple(sorted(CanonSmiles(smiles(s)) for s in right)), arrow) for left, right, arrow in steps)


def _read(cdxml, tmp_path):
    path = tmp_path / "read.cdxml"
    path.write_text(str(cdxml), encoding="utf-8")
    description = read_scheme(str(path))
    steps = [(s.reactant_ids, s.product_ids, s.arrow_style) for s in description.steps]
    return _edges(steps, lambda i: description.species[i].smiles), description


def _brief(route, **extra):
    used = dict.fromkeys(s for left, right, _ in _steps(route) for s in left + right)
    return {"species": [{"id": s, "smiles": SMILES[s], "label": str(n)} for n, s in enumerate(used, 1)],
            "steps": [{"substrates": left, "products": right, "arrow": arrow, "above": [] if "=>" in route else ["LiOH, THF"]}
                      for left, right, arrow in _steps(route)], **extra}


@pytest.mark.parametrize("route", ROUTES)
def test_the_drawing_reads_back_as_the_steps_and_passes_its_checks(route, tmp_path):
    report = draw_figure(_brief(route), output_path=str(tmp_path / "x.cdxml"))

    assert report["ok"] and report["checks_passed"], (report.get("errors"), report.get("warnings"))
    assert report["layout"] == "branched"
    found, _ = _read((tmp_path / "x.cdxml").read_text(encoding="utf-8"), tmp_path)
    assert found == _edges(_steps(route), SMILES.get)


@pytest.mark.parametrize("route", ROUTES)
def test_yaml_and_compact_text_give_the_same_steps(route, tmp_path):
    steps = list(_steps(route))
    used = dict.fromkeys(s for left, right, _ in steps for s in left + right)
    yaml_text = "structures:\n" + "".join(f'  {s}: {{smiles: "{SMILES[s]}"}}\n' for s in used) + "steps:\n" + "".join(
        f"  - {{substrates: [{', '.join(left)}], products: [{', '.join(right)}], arrow_style: {arrow}}}\n"
        for left, right, arrow in steps)
    compact = "".join(f"{s}: {{{SMILES[s]}}}\n" for s in used) + "".join(
        f"{' + '.join(left)} {'-->' if arrow == 'solid' else '=>'} {' + '.join(right)}\n" for left, right, arrow in steps)

    for scheme in (parse_yaml(yaml_text), parse_compact(compact)):
        scheme.max_row_width = 480
        cdxml = renderer.render(scheme)
        found, description = _read(cdxml, tmp_path)
        assert scheme.layout == "branched"
        assert found == _edges(steps, SMILES.get)
        assert figure_lint.lint_cdxml(str(cdxml), max_width=490) == []
        again, _ = _read(renderer.render(description.to_scheme_descriptor()), tmp_path)
        assert again == found


@pytest.mark.parametrize("route, copies", [("fork on a later row", 0), ("fork inside a fork", 0), ("merge then fork", 2),
                                           ("two ways to one intermediate", 1), ("two branches to one intermediate", 1)])
def test_an_intermediate_is_drawn_once_unless_two_arms_meet(route, copies, tmp_path):
    draw_figure(_brief(route), output_path=str(tmp_path / "x.cdxml"))

    root = ET.parse(tmp_path / "x.cdxml").getroot()
    used = {s for left, right, _ in _steps(route) for s in left + right}
    assert len(root.findall("page/fragment")) == len(used) + copies


@pytest.mark.parametrize("extra", [{"max_width": 300}, {"max_width": 900}, {"steps_per_row": 1}, {"wrap": "repeat"}])
@pytest.mark.parametrize("route", ["branches carried on", "retrosynthetic tree", "merge then fork"])
def test_every_width_and_wrap_keeps_the_steps(route, extra, tmp_path):
    report = draw_figure(_brief(route, **extra), output_path=str(tmp_path / "x.cdxml"))

    assert report["ok"] and report["checks_passed"], (report.get("errors"), report.get("warnings"))
    found, _ = _read((tmp_path / "x.cdxml").read_text(encoding="utf-8"), tmp_path)
    assert found == _edges(_steps(route), SMILES.get)


@pytest.mark.parametrize("route, topology", [
    ("three branches", "divergent"), ("merge then fork", "mixed"), ("retrosynthetic tree", "divergent"),
    ("separate reactions", "parallel")])
def test_the_reader_names_the_shape(route, topology, tmp_path):
    draw_figure(_brief(route), output_path=str(tmp_path / "x.cdxml"))

    assert read_scheme(str(tmp_path / "x.cdxml")).topology == topology


def test_run_arrows_stand_once_under_their_own_step():
    chain = "".join(f"{s}: {{{SMILES[s]}}}\n" for s in "abcj") + "@steps_per_row 1\na --> b\nb --> c\nc --> j\n"

    cdxml = str(renderer.render(parse_compact(chain + '  run[2]: "2.15 g" -> "1.60 g"\n')))

    assert cdxml.count("2.15 g") == cdxml.count("1.60 g") == 1


def test_a_plus_far_from_the_products_of_its_step_passes_and_a_loose_one_does_not():
    def page(step):
        benzene = "".join(f'<n id="{{0}}{k}" p="{{1}} {y}"/>' for k, y in enumerate((90, 110)))
        return ('<CDXML><page id="1" BoundingBox="0 0 500 200">'
                + "".join(f'<fragment id="{i}" BoundingBox="{x} 90 {x + 20} 110">{benzene.format(i, x)}'
                          f'<b id="{i}9" B="{i}0" E="{i}1"/></fragment>' for i, x in ((10, 50), (20, 350)))
                + '<t id="30" p="200 103" BoundingBox="197 96 203 103"><s size="10">+</s></t>' + step + "</page></CDXML>")

    kinds = lambda text: [issue["kind"] for issue in figure_lint.lint_cdxml(text)]
    assert "stray_plus" in kinds(page(""))
    assert "stray_plus" not in kinds(page('<scheme id="40"><step id="41" ReactionStepProducts="10 20"/></scheme>'))


def test_a_step_is_read_from_the_drawing_its_arrow_starts_at(tmp_path):
    draw_figure(_brief("two branches to one intermediate"), output_path=str(tmp_path / "x.cdxml"))

    description = read_scheme(str(tmp_path / "x.cdxml"))
    made = {i for step in description.steps for i in step.product_ids}
    drawn = {i for step in ET.parse(tmp_path / "x.cdxml").getroot().iter("step")
             for i in step.get("ReactionStepReactants").split()}
    last = next(step for step in description.steps if CanonSmiles(description.species[step.product_ids[0]].smiles)
                == CanonSmiles(SMILES["g"]))
    assert set(last.reactant_ids) <= made
    assert {description.species[i].cdxml_element_id for i in last.reactant_ids} <= drawn


def test_a_plain_route_runs_downwards_when_no_step_fits_across(tmp_path):
    brief = {"species": [{"id": s, "smiles": SMILES[s], "label": s} for s in "abcj"], "max_width": 240,
             "steps": [{"substrates": [x], "products": [y], "above": ["Pd(PPh3)4, K2CO3, 1,4-dioxane, H2O"]}
                       for x, y in ("ab", "bc", "cj")]}
    report = draw_figure(brief, output_path=str(tmp_path / "x.cdxml"))

    assert report["checks_passed"], report["warnings"]
    found, _ = _read((tmp_path / "x.cdxml").read_text(encoding="utf-8"), tmp_path)
    assert found == _edges([([x], [y], "solid") for x, y in ("ab", "bc", "cj")], SMILES.get)


def test_a_long_condition_without_commas_breaks_between_words_but_not_before_a_unit(tmp_path):
    brief = _brief("one step then two branches", max_width=240)
    brief["steps"][1]["above"] = ["flash chromatography on silica gel after stirring at 25 degrees overnight"]
    report = draw_figure(brief, output_path=str(tmp_path / "x.cdxml"))

    assert report["checks_passed"], report["warnings"]
    lines = next("".join(t.itertext()) for t in ET.parse(tmp_path / "x.cdxml").getroot().iter("t")
                 if "flash" in "".join(t.itertext())).split("\n")
    assert len(lines) > 2 and any("25 degrees" in line for line in lines)


def test_precursors_read_from_left_to_right(tmp_path):
    draw_figure(_brief("retrosynthetic tree"), output_path=str(tmp_path / "x.cdxml"))

    root = ET.parse(tmp_path / "x.cdxml").getroot()
    box = {f.get("id"): [float(v) for v in f.get("BoundingBox").split()] for f in root.iter("fragment")}
    first, second = next(s.get("ReactionStepProducts") for s in root.iter("step")).split()
    assert box[first][0] < box[second][0] or box[first][1] < box[second][1]


def test_an_equilibrium_arrow_of_a_fork_keeps_clear_of_the_line_it_leaves(tmp_path):
    brief = _brief("one step then two branches")
    brief["steps"][2]["arrow"] = "reversible"
    report = draw_figure(brief, output_path=str(tmp_path / "x.cdxml"))

    assert report["checks_passed"], report["warnings"]
    root = ET.parse(tmp_path / "x.cdxml").getroot()
    lines = [[float(v) for v in g.get("BoundingBox").split()] for g in root.iter("graphic")
             if g.get("GraphicType") == "Line"]
    stem = next(line[0] for line in lines if line[0] == line[2])
    tails = [float(a.get("Tail3D").split()[0]) for a in root.iter("arrow") if a.get("ArrowheadTail") not in (None, "None")]
    assert tails and all(abs(tail - stem) > 10 for tail in tails)
