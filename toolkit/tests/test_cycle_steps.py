"""Catalytic cycles: which steps form the ring, what hangs off it, and what the scheme text may say."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw, figure_lint
from cdxml_toolkit.render import renderer
from cdxml_toolkit.render.compact_parser import ParseError, parse_compact
from cdxml_toolkit.render.route_graph import catalytic_cycle, classify_route, cycle_order
from cdxml_toolkit.render.schema import StepDescriptor


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")


def _steps(*lines):
    """'A + X > B' -> a step."""
    return [dict(zip(("substrates", "products"), ([s.strip() for s in side.split("+")] for side in line.split(">"))))
            for line in lines]


def _descriptors(*lines):
    return [StepDescriptor(**step) for step in _steps(*lines)]


def _draw(tmp_path, species, *lines, **extra):
    brief = {"species": [{"id": k, "smiles": v} for k, v in species.items()], "steps": _steps(*lines), **extra}
    return figure_draw.draw_figure(brief, str(tmp_path / "cycle.cdxml"))


PD = {"A": "[Pd]", "B": "C[Pd]", "C": "CC[Pd]", "D": "CCC[Pd]"}
RH = {"A": "C[Rh]", "B": "CC[Rh]", "C": "CCC[Rh]"}


def test_steps_that_do_not_close_are_refused_and_the_break_is_named(tmp_path):
    report = _draw(tmp_path, PD, "A > B", "B > C", "C > D", layout="catalytic-cycle")
    assert not report["ok"]
    assert "step 3 (D)" in report["errors"][0] and "step 1 (A)" in report["errors"][0]


def test_a_by_product_that_comes_back_does_not_change_the_order():
    assert cycle_order(_descriptors("A > B + w", "C + w > D", "B > C", "D > A")) == [0, 2, 1, 3]


def test_every_saved_step_is_the_step_of_the_brief(tmp_path):
    report = _draw(tmp_path, {**PD, "w": "O"}, "A > B + w", "C + w > D", "B > C", "D > A")
    assert report["checks_passed"], report["warnings"]
    assert [row["saved_step"] for row in report["readback"]["scheme"]["steps"]] == ["matched"] * 4


def test_a_saved_step_that_differs_from_the_brief_fails_the_checks(tmp_path, monkeypatch):
    real = figure_draw._scheme

    def wrong(*args, **kwargs):
        scheme = real(*args, **kwargs)
        scheme.steps[0].products, scheme.steps[1].products = scheme.steps[1].products, scheme.steps[0].products
        scheme.steps[1].substrates, scheme.steps[2].substrates = scheme.steps[2].substrates, scheme.steps[1].substrates
        return scheme

    monkeypatch.setattr(figure_draw, "_scheme", wrong)
    report = _draw(tmp_path, PD, "A > B", "B > C", "C > A")
    assert report["ok"] and not report["checks_passed"]
    assert any("different reaction" in w for w in report["warnings"])


def test_a_proton_may_leave_in_several_steps():
    steps = _descriptors("cat + ald + H > im + W", "im > en + H", "en + ns + H > im2", "im2 + W > cat + pr + H")
    assert classify_route(steps) == ("catalytic-cycle", [0, 1, 2, 3])
    assert [name for _, name in catalytic_cycle(steps).ring] == ["cat", "im", "en", "im2"]


@pytest.mark.parametrize("line, outgoing", [("Pre > A", False), ("B > Off", True)])
def test_a_step_beside_the_cycle_is_a_straight_arrow_outside_it(tmp_path, line, outgoing):
    report = _draw(tmp_path, {**PD, "Pre": "Cl[Pd]Cl", "Off": "C[Pd]Cl"}, "A > B", "B > C", "C > A", line)
    assert report["layout"] == "catalytic-cycle"
    assert report["checks_passed"], report["warnings"]
    page = ET.parse(report["output_path"]).getroot().find("page")
    arcs = [a for a in page.findall("arrow") if a.get("AngularSize")]
    (straight,) = [a for a in page.findall("arrow") if not a.get("AngularSize")]
    centre = [float(v) for v in arcs[0].get("Center3D").split()[:2]]
    tail, head = (math.dist(centre, [float(v) for v in straight.get(k).split()[:2]]) for k in ("Tail3D", "Head3D"))
    assert (head > tail) is outgoing


@pytest.mark.parametrize("line, message", [("X > Y", "Step 4 does not touch"), ("A > C", "more than one species")])
def test_a_step_that_cannot_be_attached_is_refused(line, message):
    with pytest.raises(ValueError, match=message):
        catalytic_cycle(_descriptors("A > B", "B > C", "C > A", line))


@pytest.mark.parametrize("position", [0, 1, 2])
def test_room_for_two_in_and_two_out_does_not_depend_on_the_side_of_the_circle(tmp_path, position):
    lines = ["A > B", "B > C", "C > A"]
    left, right = lines[position].split(" > ")
    lines[position] = f"{left} + i0 + i1 > {right} + o0 + o1"
    report = _draw(tmp_path, {**RH, "i0": "CCO", "i1": "O", "o0": "CC=O", "o1": "Cl"}, *lines)
    assert report["ok"] and report["checks_passed"], report.get("errors") or report["warnings"]


def test_joining_lines_stop_short_of_small_labels(tmp_path):
    report = _draw(tmp_path, {**RH, "i0": "O", "o0": "O=C=O", "o1": "CC=O", "o2": "Cl"},
                   "A > B", "B + i0 > C + o0 + o1 + o2", "C > A")
    assert report["checks_passed"], report["warnings"]
    page = ET.parse(report["output_path"]).getroot().find("page")
    boxes = [figure_lint.drawn_fragment_bbox(f) for f in page.findall("fragment")]
    for curve in page.findall("curve"):
        for a, b in zip(figure_lint._curve_path(curve), figure_lint._curve_path(curve)[1:]):
            assert not any(figure_lint._segment_hits_box(a, b, box) for box in boxes)


def test_an_eight_step_cycle_fits_the_default_width(tmp_path):
    species = {f"s{i}": "C" * (i % 4 + 1) + "[Rh]" + "C" * (i // 4) for i in range(8)}
    report = _draw(tmp_path, species, *[f"s{i} > s{(i + 1) % 8}" for i in range(8)])
    assert report["checks_passed"], report["warnings"]


def test_a_cycle_that_is_too_wide_gets_advice_that_applies_to_cycles(tmp_path):
    report = _draw(tmp_path, RH, "A > B", "B > C", "C > A", max_width=100)
    assert not report["checks_passed"]
    assert report["lint"]["relayout"] is None
    assert any("no rows to wrap" in w for w in report["warnings"])


STRUCTURES = """@layout catalytic-cycle
A: {[Pd]}
B: {Br[Pd]c1ccccc1}
C: {C[Pd]c1ccccc1}
X: {Brc1ccccc1}
Y: {CB(O)O}
Z: {OB(O)Br}
P: {Cc1ccccc1}
"""


def _sides(text):
    root = ET.fromstring(renderer.render(parse_compact(STRUCTURES + text)).split("?>", 1)[-1])
    return [tuple(len(step.get(k).split()) for k in ("ReactionStepReactants", "ReactionStepProducts"))
            for step in root.iter("step")]


def test_structures_above_and_below_an_arc_enter_and_leave():
    assert _sides("A --> B --> C --> A\nstep 1:\n  above: X\nstep 2:\n  above: Y\n  below: Z\n"
                  "step 3:\n  below: P\n") == [(2, 1), (2, 2), (1, 2)]


def test_a_layout_that_leaves_out_a_structure_is_refused(monkeypatch):
    monkeypatch.setitem(renderer.LAYOUT_RENDERERS, "catalytic-cycle",
                        lambda scheme, ids, **_: ("<fragment/>", 0.0))
    with pytest.raises(ValueError, match="drew 1 of the 4 structures"):
        renderer.render(parse_compact(STRUCTURES + "A --> B --> C --> A\nstep 1:\n  above: X\n"))


def test_one_reaction_line_per_step_with_its_own_conditions():
    text = 'A + X --> B\n  above: "fast"\nB + Y --> C + Z\n  below: "K2CO3"\nC --> A + P\n'
    assert _sides(text) == [(2, 1), (2, 2), (1, 2)]
    steps = parse_compact(STRUCTURES + text).steps
    assert steps[0].above_arrow.text == ["fast"] and steps[1].below_arrow.text == ["K2CO3"]


def test_an_ambiguous_species_between_two_arrows_of_a_cycle_is_refused():
    with pytest.raises(ParseError, match="one reaction line per step"):
        parse_compact(STRUCTURES + "A + X --> B + Y --> C --> A + P")


def test_separate_reaction_lines_give_the_route_they_form():
    scheme = parse_compact("B{CC=O} --> C{CC(=O)O}\n  above: \"[O]\"\nA{CCO} --> B\n")
    assert scheme.layout == "sequential"
    assert [s.substrates for s in scheme.steps] == [["A"], ["B"]]
    assert scheme.steps[1].above_arrow.text == ["[O]"]


@pytest.mark.parametrize("line", ['  above: "heat"', 'step 3:\n  above: "heat"'])
def test_conditions_that_belong_to_no_arrow_are_refused(line):
    with pytest.raises(ParseError, match="belongs to no arrow"):
        parse_compact("A{CCO} --> B{CC=O} --> C{CC(=O)O}\n" + line)


@pytest.mark.parametrize("text, line", [
    ("A{CCO} --> B{CC=O}\nA{c1ccccc1} --> C{Oc1ccccc1}", 2),
    ("A{CCO} --> B{CC=O} --> A{c1ccccc1}", 1),
    ("A{CCO} --> B{CC=O}\n  above: A{CO}", 2),
    ("A: {CCO}\nA{CO} --> B{C=O}", 2),
    ("A{CCO} --> B{CC=O}\nA: {CO}", 1),
    ("A{C[C@H](O)F} --> B{CC(=O)F}\nA{C[C@@H](O)F} --> C{CC(O)F}", 2),
])
def test_one_id_is_one_structure(text, line):
    with pytest.raises(ParseError, match=rf"Line {line}: 'A' is given two different structures"):
        parse_compact(text)


def test_the_same_structure_may_be_written_twice():
    scheme = parse_compact("A{CCO} --> B{CC=O}\nA{OCC} --> C{CC(=O)O}\n  above: A{C(O)C}")
    assert scheme.structures["A"].smiles == "CCO"
    assert [step.substrates for step in scheme.steps] == [["A"], ["A"]]
