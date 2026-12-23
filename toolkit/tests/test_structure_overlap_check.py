"""Bonds of one structure that run across each other are reported, except inside a bridged ring system."""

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


def test_a_belt_drawn_in_perspective_over_itself_is_accepted():
    # front and back atoms of one ring system share a spot in a drawing of a nanobelt
    points = {1: (0, 0), 2: (20, 0), 3: (40, 0), 4: (41, 1), 5: (21, 20), 6: (0, 20)}
    bonds = [(1, 2, ""), (2, 3, ""), (3, 5, ""), (5, 4, ""), (4, 6, ""), (6, 1, "")]
    assert crossing_issues(ET.fromstring(fragment(points, bonds)), "9") == []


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
