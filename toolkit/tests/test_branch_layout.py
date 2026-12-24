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


@pytest.mark.parametrize("route, copies", [("fork on a later row", 0), ("fork inside a fork", 0), ("merge then fork", 2)])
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
