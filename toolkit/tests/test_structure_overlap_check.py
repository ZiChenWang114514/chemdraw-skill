"""Structures whose parts run across each other or whose skeleton is out of shape are reported."""

import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("rdkit")

from cdxml_toolkit.cdxml_utils import crossing_issues  # noqa: E402
from cdxml_toolkit.mcp_runtime.figure_lint import lint_cdxml  # noqa: E402


def fragment(points, bonds, extra=""):
    nodes = "".join(f'<n id="{i}" p="{x} {y}"/>' for i, (x, y) in points.items())
    lines = "".join(f'<b id="{100 + k}" B="{a}" E="{b}" {attrs}/>' for k, (a, b, attrs) in enumerate(bonds))
    return f'<fragment id="9" BoundingBox="0 0 60 60">{nodes}{lines}{extra}</fragment>'


SQUARES = {1: (0, 0), 2: (20, 0), 3: (20, 20), 4: (0, 20), 5: (10, 10), 6: (30, 10), 7: (30, 30), 8: (10, 30)}
TWO_RINGS = [(1, 2, ""), (2, 3, ""), (3, 4, ""), (4, 1, ""), (5, 6, ""), (6, 7, ""), (7, 8, ""), (8, 5, ""), (1, 5, "")]


def test_two_separate_rings_on_top_of_each_other_are_reported():
    issues = crossing_issues(ET.fromstring(fragment(SQUARES, TWO_RINGS)), "9")
    assert [i["kind"] for i in issues] == ["bond_overlap"]
    assert issues[0]["crossings"] == 2


def test_lint_reports_it_for_a_whole_page():
    page = f'<CDXML><page id="1">{fragment(SQUARES, TWO_RINGS)}</page></CDXML>'
    assert "bond_overlap" in [i["kind"] for i in lint_cdxml(page)]


def test_a_crossing_declared_front_to_back_is_accepted():
    bonds = [list(b) for b in TWO_RINGS]
    bonds[1][2] = 'CrossingBonds="104"'
    bonds[2][2] = 'CrossingBonds="107"'
    assert crossing_issues(ET.fromstring(fragment(SQUARES, bonds)), "9") == []


def test_a_bridge_drawn_across_its_own_ring_system_is_accepted():
    points = {1: (0, 0), 2: (20, 0), 3: (30, 15), 4: (20, 30), 5: (0, 30), 6: (-10, 15), 7: (10, 12)}
    ring = [(1, 2, ""), (2, 3, ""), (3, 4, ""), (4, 5, ""), (5, 6, ""), (6, 1, "")]
    bridged = ring + [(1, 7, ""), (7, 4, ""), (2, 5, "")]
    assert crossing_issues(ET.fromstring(fragment(points, bridged)), "9") == []


def test_atoms_of_unconnected_parts_on_the_same_spot_are_reported():
    points = {1: (0, 0), 2: (20, 0), 3: (40, 0), 4: (41, 1), 5: (60, 20)}
    bonds = [(1, 2, ""), (2, 3, ""), (4, 5, ""), (1, 5, "")]
    assert [i["kind"] for i in crossing_issues(ET.fromstring(fragment(points, bonds)), "9")] == ["bond_overlap"]


BELT = {1: (0, 0), 2: (20, 0), 3: (40, 0), 4: (41, 1), 5: (21, 20), 6: (0, 20)}
BELT_BONDS = [(1, 2, ""), (2, 3, ""), (3, 5, ""), (5, 4, ""), (4, 6, ""), (6, 1, "")]


def test_atoms_of_one_ring_system_on_the_same_spot_are_reported():
    issues = crossing_issues(ET.fromstring(fragment(BELT, BELT_BONDS)), "9")
    assert [(i["kind"], i["stacked_atoms"]) for i in issues] == [("bond_overlap", 1)]


def test_a_belt_declared_as_a_perspective_drawing_is_accepted():
    # front and back atoms of one ring system share a spot in a drawing of a nanobelt
    bonds = [list(b) for b in BELT_BONDS]
    bonds[2][2] = 'CrossingBonds="104"'
    assert crossing_issues(ET.fromstring(fragment(BELT, bonds)), "9") == []


HEXAGON = {1: (0, -10), 2: (8.66, -5), 3: (8.66, 5), 4: (0, 10), 5: (-8.66, 5), 6: (-8.66, -5)}
RING = [(1, 2, ""), (2, 3, ""), (3, 4, ""), (4, 5, ""), (5, 6, ""), (6, 1, "")]


@pytest.mark.parametrize("extra, bonds, found", [
    ({7: (0, -40)}, [(1, 7, "")], "stretched_bonds"),
    ({7: (0, -12)}, [(1, 7, "")], "collapsed_bonds"),
    ({7: (18.66, 5), 8: (8.76, 0)}, [(3, 7, ""), (7, 8, "")], "atoms_on_other_bonds"),
])
def test_a_skeleton_out_of_shape_is_reported(extra, bonds, found):
    assert crossing_issues(ET.fromstring(fragment(HEXAGON, RING)), "9") == []
    issues = crossing_issues(ET.fromstring(fragment({**HEXAGON, **extra}, RING + bonds)), "9")
    assert [i["kind"] for i in issues] == ["distorted_skeleton"]
    assert issues[0][found] == 1


def test_a_flattened_ring_is_reported():
    points = {1: (0, 0), 2: (10, 0.5), 3: (20, 0.5), 4: (30, 0), 5: (20, -0.5), 6: (10, -0.5)}
    issues = crossing_issues(ET.fromstring(fragment(points, RING)), "9")
    assert "distorted_skeleton" in [i["kind"] for i in issues]


@pytest.mark.parametrize("smiles", [
    "O=C1C[C@@H]2OCC=C3CN4CC[C@]56c7ccccc7N1[C@H]5[C@H]2[C@H]3C[C@H]46",  # strychnine
    "CC1(C)C2CCC1(C)C(=O)C2",  # camphor
    "c1ccc(cc1)C(c1ccccc1)(c1ccccc1)c1ccccc1",
])
def test_ordinary_and_bridged_molecules_stay_clear(tmp_path, smiles):
    from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
    report = draw_figure(brief={"kind": "molecule", "species": [{"id": "a", "smiles": smiles}]},
                         output_path=str(tmp_path / "a.cdxml"))
    assert [i["kind"] for i in report["lint"]["issues"]] == []
