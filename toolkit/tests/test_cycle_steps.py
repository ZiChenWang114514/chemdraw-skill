"""Catalytic cycles: which steps form the ring, what hangs off it, and what the scheme text may say."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw, figure_lint
from cdxml_toolkit.perception.scheme_reader import read_scheme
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
    tmp_path.mkdir(exist_ok=True)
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


def test_a_step_that_shares_nothing_with_the_cycle_is_refused():
    with pytest.raises(ValueError, match="Step 4 does not touch"):
        catalytic_cycle(_descriptors("A > B", "B > C", "C > A", "X > Y"))


def _arrows(report):
    return ET.parse(report["output_path"]).getroot().find("page").findall("arrow")


def _centres(report):
    return {a.get("Center3D") for a in _arrows(report) if a.get("AngularSize")}


@pytest.mark.parametrize("extra", [
    ["P1 > P2", "P2 > A"],                  # activation in two steps
    ["P1 > P2", "P2 > P3", "P3 > A"],       # and in three
    ["B > P1", "P1 > P2"],                  # deactivation
    ["P1 > P2", "P2 > A", "B > P3", "P3 > P4"],
    ["B > P1", "P1 > P2", "P1 > P3"],       # a chain that forks
])
def test_chains_outside_the_cycle_are_drawn(tmp_path, extra):
    outside = {"P1": "Cl[Pd]Cl", "P2": "CO[Pd]Cl", "P3": "CO[Pd]OC", "P4": "C[Pd]OC"}
    report = _draw(tmp_path, {**PD, **outside}, "A > B", "B > C", "C > A", *extra)
    assert report["checks_passed"], report.get("errors") or report["warnings"]
    assert sum(not a.get("AngularSize") for a in _arrows(report)) == len(extra)


def test_a_chain_may_lead_to_a_species_that_enters(tmp_path):
    report = _draw(tmp_path, {**PD, "x": "CC(=O)Cl", "x0": "CC(=O)O"}, "A + x > B", "B > C", "C > A", "x0 > x")
    assert report["checks_passed"], report.get("errors") or report["warnings"]
    assert report["readback"]["structures_drawn"] == 5  # the acid chloride once


def test_chains_beside_the_cycle_follow_each_other(tmp_path):
    """One leads on from a species that leaves, the next from what leaves in that chain."""
    species = {**PD, "x": "CC(=O)Cl", "y": "CC(=O)O", "z": "CC(=O)OC", "h": "CCO", "k": "CC=O", "m": "CC#N"}
    report = _draw(tmp_path, species, "A > B + x", "B > C", "C > A", "x > y", "y > z + h", "h > k", "k > m")
    assert report["checks_passed"], report.get("errors") or report["warnings"]
    assert report["readback"]["structures_drawn"] == 9


def test_rows_turn_down_before_they_make_the_drawing_too_wide(tmp_path):
    chain = {f"P{k}": "[Pd]" + "C" * (k + 3) for k in range(1, 6)}
    report = _draw(tmp_path, {**PD, **chain}, "A > B", "B > C", "C > A", "B > P1",
                   *(f"P{k} > P{k + 1}" for k in range(1, 5)), max_width=330)
    assert report["checks_passed"], report["warnings"]
    assert _size(report)[0] <= 330


@pytest.mark.parametrize("extra", [["B > D"], ["B > A"], ["D > B"], ["B > X", "X > A"], ["A > X", "X > C"]])
def test_steps_between_two_species_of_the_cycle_are_drawn(tmp_path, extra):
    report = _draw(tmp_path, {**PD, "X": "CC(C)[Pd]"}, "A > B", "B > C", "C > D", "D > A", *extra)
    assert report["checks_passed"], report.get("errors") or report["warnings"]
    assert len(_arrows(report)) == 4 + len(extra)


CU = {"M": "[Cu]Cl", "N": "Cl[Cu]Cl", "x": "CCO", "y": "CC=O"}


def test_a_shared_reaction_joins_two_cycles_back_to_back(tmp_path):
    report = _draw(tmp_path, {**PD, **CU}, "A > B", "B > C", "C + N > A + M", "M + x > N + y")
    assert report["checks_passed"], report.get("errors") or report["warnings"]
    assert report["readback"]["structures_drawn"] == 7 and len(_centres(report)) == 2
    root = ET.parse(report["output_path"]).getroot()
    (shared,) = [s for s in root.iter("step") if len(s.get("ReactionStepArrows").split()) == 2]
    arcs = [a for a in _arrows(report) if a.get("id") in shared.get("ReactionStepArrows").split()]
    assert float(arcs[0].get("AngularSize")) * float(arcs[1].get("AngularSize")) < 0  # like two gears
    centres = [[float(v) for v in a.get("Center3D").split()[:2]] for a in arcs]
    radii = [math.dist(c, [float(v) for v in a.get("Tail3D").split()[:2]]) for c, a in zip(centres, arcs)]
    assert math.dist(*centres) == pytest.approx(sum(radii), abs=0.1)
    assert len(read_scheme(report["output_path"]).steps) == 4  # two arcs, one reaction


def test_a_radical_handed_over_does_not_make_one_ring_of_two_catalysts():
    cycle = catalytic_cycle(_descriptors("Ni0 + ArBr > NiII", "NiII + R > NiIII", "NiIII > NiI + P",
                                         "NiI + IrII > Ni0 + IrIII", "IrIII > IrX", "IrX + RB > IrII + R"))
    assert [{name for _, name in ring} for ring in cycle.rings] == [
        {"Ni0", "NiII", "NiIII", "NiI"}, {"IrII", "IrIII", "IrX"}]
    assert not cycle.branches


def test_a_mediator_between_two_cycles_turns_over_on_a_circle_of_its_own():
    cycle = catalytic_cycle(_descriptors("Pd2 + d > al", "al > Pd0 + p", "Pd0 + BQ > Pd2 + HQ", "HQ + Mox > BQ + M",
                                         "M + O2 > Mox + W"))
    assert [{name for _, name in ring} for ring in cycle.rings] == [{"Pd2", "al", "Pd0"}, {"BQ", "HQ"}, {"Mox", "M"}]


def test_two_cycles_meet_at_a_species_drawn_once(tmp_path):
    report = _draw(tmp_path, {**PD, "E": "CC(C)[Pd]"}, "A > B", "B > C", "C > A", "A > D", "D > E", "E > A")
    assert report["checks_passed"], report.get("errors") or report["warnings"]
    assert report["readback"]["structures_drawn"] == 5 and len(_centres(report)) == 2


def test_what_one_cycle_hands_to_another_is_drawn_once_between_them(tmp_path):
    report = _draw(tmp_path, {**PD, **CU, "K": "CC[Cu]"}, "A > B", "B > C", "C > A + x", "M + x > N", "N > K", "K > M + y")
    assert report["checks_passed"], report.get("errors") or report["warnings"]
    assert report["readback"]["structures_drawn"] == 8 and len(_centres(report)) == 2


def test_the_enamine_cycle_of_the_proline_aldol_is_drawn(tmp_path):
    species = {"pro": "OC(=O)[C@@H]1CCCN1", "im": "CC(C)=[N+]1CCC[C@H]1C(=O)[O-]", "en": "C=C(C)N1CCC[C@H]1C(=O)O",
               "ad": "CC(C)[C@@H](O)CC(C)=[N+]1CCC[C@H]1C(=O)[O-]", "acetone": "CC(C)=O", "ald": "CC(C)C=O", "w": "O",
               "p": "CC(=O)C[C@H](O)C(C)C"}
    report = _draw(tmp_path, species, "pro + acetone > im + w", "im > en", "en + ald > ad", "ad + w > pro + p")
    assert report["checks_passed"], report.get("errors") or report["warnings"]


LARGE = {"A": "O=C1c2ccccc2C(=O)N1Cc1ccccc1", "B": "COc1ccc(-c2ccccc2)cc1CC(=O)O", "C": "CC(C)(C)OC(=O)N1CCC(c2ccccc2)CC1",
         "D": "O=C(NCc1ccccc1)c1ccc2ccccc2c1", "E": "COc1ccc(CNC(=O)c2ccccc2)cc1", "F": "CC(=O)Nc1ccc(OCc2ccccc2)cc1"}
LARGE_STEPS = ["A > B", "B > C", "C > D", "D > E", "E > F", "F > A"]


def _size(report):
    box = [float(v) for v in ET.parse(report["output_path"]).getroot().get("BoundingBox").split()]
    return box[2] - box[0], box[3] - box[1]


def test_a_wide_cycle_is_stretched_upright(tmp_path):
    report = _draw(tmp_path, LARGE, *LARGE_STEPS, max_width=320)
    assert report["checks_passed"] and report["lint"]["relayout"] is None, report["warnings"]
    width, height = _size(report)
    assert width <= 320 and height > 1.2 * width


def test_groups_become_labels_when_stretching_is_not_enough(tmp_path):
    report = _draw(tmp_path, LARGE, *LARGE_STEPS, max_width=270)
    assert report["checks_passed"], report["warnings"]
    assert any("Boc" in change for change in report["lint"]["relayout"]["changed"])


def test_an_arrow_at_the_wrong_species_fails_the_checks(tmp_path, monkeypatch):
    """The step records stay right; only the page is wrong."""
    real = renderer.render

    def turned(*args, **kwargs):
        text = real(*args, **kwargs)
        root = ET.fromstring(text)
        arrow = next(a for a in root.iter("arrow") if not a.get("AngularSize"))
        tail, head = arrow.get("Tail3D"), arrow.get("Head3D")
        arrow.set("Tail3D", head)
        arrow.set("Head3D", tail)
        out = renderer._ValidatedCDXML(ET.tostring(root, encoding="unicode"))
        out.chemistry_validation = text.chemistry_validation
        return out

    monkeypatch.setattr(renderer, "render", turned)
    report = _draw(tmp_path, {**PD, "Off": "Cl[Pd]Cl"}, "A > B", "B > C", "C > A", "B > Off")
    rows = report["readback"]["scheme"]["steps"]
    assert [row["saved_step"] for row in rows] == ["matched"] * 4
    assert [row["drawn_step"] for row in rows] == ["matched"] * 3 + ["missing"]
    assert not report["checks_passed"] and any("no step of the brief connects" in w for w in report["warnings"])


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
    needed = next(int(w.split("max_width to at least ")[1].split(",")[0]) for w in report["warnings"]
                  if "max_width to at least" in w)
    again = _draw(tmp_path / "again", RH, "A > B", "B > C", "C > A", max_width=needed)
    assert again["checks_passed"], again["warnings"]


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


MONSANTO = {"A": "I[Rh-](I)(C=O)C=O", "B": "C[Rh-](I)(I)(I)(C=O)C=O", "C": "CC(=O)[Rh-](I)(I)(I)C=O",
            "D": "CC(=O)[Rh-](I)(I)(I)(C=O)C=O", "MeI": "CI", "AcI": "CC(=O)I", "CO": "[C-]#[O+]", "MeOH": "CO",
            "W": "O", "HI": "I", "AcOH": "CC(=O)O"}
MONSANTO_STEPS = ("A + MeI > B", "B > C", "C + CO > D", "D > A + AcI", "HI + MeOH > MeI + W", "AcI + W > AcOH + HI")


def test_a_circle_follows_the_metal_and_not_a_reagent_it_passes_on(tmp_path):
    metals = {name: frozenset({"Rh"} if name in "ABCD" else ()) for name in MONSANTO}
    cycle = catalytic_cycle(_descriptors(*MONSANTO_STEPS), metals)
    assert [{name for _, name in ring} for ring in cycle.rings] == [{*"ABCD"}, {"HI", "W"}]
    report = _draw(tmp_path, MONSANTO, *MONSANTO_STEPS, layout="catalytic-cycle")
    assert report["checks_passed"], report["warnings"]


def test_two_cycles_at_one_species_with_an_arrow_between_them(tmp_path):
    lines = ("A > B", "B > C", "C > A", "A > X", "X > Y", "Y > A", "B > X")
    rings = catalytic_cycle(_descriptors(*lines)).rings
    assert [{name for _, name in ring} for ring in rings] == [{*"ABC"}, {*"AXY"}]
    species = {"A": "[Rh]", "B": "C[Rh]", "C": "CC[Rh]", "X": "CCC[Rh]", "Y": "CCCC[Rh]"}
    report = _draw(tmp_path, species, *lines, layout="catalytic-cycle")
    assert report["checks_passed"], report["warnings"]


def test_two_shortcuts_that_would_cross_run_inside_and_outside(tmp_path):
    report = _draw(tmp_path, PD, "A > B", "B > C", "C > D", "D > A", "A > C", "B > D", layout="catalytic-cycle")
    assert report["checks_passed"], report["warnings"]


def test_circles_move_apart_for_a_species_between_them_instead_of_growing(tmp_path):
    species = {f"{ring}{k}": "C" * k + metal for ring, metal in (("a", "[Pd]"), ("b", "[Cu]")) for k in range(1, 6)}
    lines = [f"{ring}{k} > {ring}{k % 5 + 1}" for ring in "ab" for k in range(1, 6)]
    lines[2] = "a3 + w > a4 + m + h"
    lines[5] = "b1 + m + h > b2 + w"
    report = _draw(tmp_path, {**species, "m": "CC(C)[Zn]", "w": "O", "h": "Cl"}, *lines, layout="catalytic-cycle")
    assert report["checks_passed"], report["warnings"]


@pytest.mark.parametrize("lines", [
    ("a > b", "b + b > c"),
    ("a + e > b", "b + x + x > a + y + y", "y + y + e > x + x")])
def test_a_step_that_takes_two_molecules_of_a_species_shows_both(tmp_path, lines):
    species = {"a": "[Pd]", "b": "CC[Pd]", "c": "CCC[Pd]", "e": "C=C", "x": "Cl[Cu]Cl", "y": "[Cu]Cl"}
    used = {name for line in lines for name in line.replace(">", "+").replace(" ", "").split("+")}
    report = _draw(tmp_path, {k: v for k, v in species.items() if k in used}, *lines,
                   layout="linear" if "c" in used else "catalytic-cycle")
    assert report["checks_passed"], report["warnings"]


def test_the_bond_to_a_terminal_metal_shows_between_its_labels(tmp_path):
    report = _draw(tmp_path, {"a": "CP(C)C", "b": "CP(C)(C)->[Cu]"}, "a > b")
    assert report["checks_passed"], report["warnings"]


@pytest.mark.parametrize("smiles, longer", [("[C-]#[O+]", True), ("[O-]Cl", True), ("C[O-]", False), ("CO", False)])
def test_a_charge_does_not_hide_the_bond_of_a_two_atom_species(smiles, longer):
    a, b = renderer._smiles_to_fragment_data(smiles)[0]
    assert (math.dist((a["x"], a["y"]), (b["x"], b["y"])) > 1.3 * renderer.ACS_BOND_LENGTH) is longer


def test_nothing_stands_where_an_arrow_points(tmp_path):
    """A small by-product next to an arrowhead would read as the species the arrow leads to."""
    species = {**{f"a{k}": "C" * (k + 1) + "[Pd]" for k in range(3)}, **{f"b{k}": "C" * (k + 1) + "[Cu]" for k in range(3)},
               "q": "CC(C)[Fe]", "m": "CC(C)[Zn]", "h": "Cl", "w": "O", "e": "C=C", "o": "CC=O"}
    report = _draw(tmp_path, species, "b0 + m > b1", "b1 > b2 + o", "b2 + e > b0 + h", "a1 + h > a2 + m", "a2 > a0 + h",
                   "a0 + h > a1 + w", "q > a1", layout="catalytic-cycle")
    assert report["checks_passed"], report["warnings"]
    assert all(row["drawn_step"] == "matched" for row in report["readback"]["scheme"]["steps"])
