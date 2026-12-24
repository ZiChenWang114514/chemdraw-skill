from __future__ import annotations

import math
import copy
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cdxml_toolkit.mcp_runtime import figure_scope
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure

SCOPE = {
    "kind": "scope",
    "title": "Substrate scope",
    "conditions": "Conditions as reported by the user.",
    "footnotes": ["a Isolated yield."],
    "species": [
        {"id": "3a", "smiles": "Cc1ccccc1", "label": "3a", "values": {"yield": "85%", "ee": "92%"}},
        {"id": "3b", "smiles": "COc1ccccc1", "label": "3b", "values": {"yield": "78%", "ee": "90%"}},
        {"id": "3c", "smiles": "Clc1ccccc1", "label": "3c", "values": {"yield": "81%"}},
        {"id": "3d", "smiles": "Fc1ccccc1", "label": "3d", "values": {"yield": "74%", "ee": "88%"}},
    ],
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")


def _brief(**changes):
    brief = copy.deepcopy(SCOPE)
    brief.update(changes)
    return brief


def _pages(report):
    return [ET.parse(page["path"]).getroot() for page in report["pages"]]


def _texts(report):
    return [" ".join("".join(t.itertext()).split()) for root in _pages(report) for t in root.iter("t")]


def test_a_scope_brief_is_drawn_into_a_folder_of_editable_pages(tmp_path):
    out = tmp_path / "scope"

    report = draw_figure(SCOPE, output_path=str(out))

    assert report["ok"] is True
    assert report["kind"] == "scope"
    assert report["output_dir"] == str(out)
    assert (out / "page-001.cdxml").is_file()
    assert [Path(p["path"]).name for p in report["pages"]] == ["page-001.cdxml"]
    assert len(report["species"]) == 4
    assert {s["source"] for s in report["species"]} == {"user"}
    assert report["readback"]["status"] == "matched"
    assert report["checks_passed"] is True


def test_labels_and_values_stay_with_their_structures(tmp_path):
    report = draw_figure(SCOPE, output_path=str(tmp_path / "scope"))
    texts = _texts(report)

    for expected in ("3a", "yield: 85%", "ee: 92%", "Substrate scope", "Conditions as reported by the user."):
        assert expected in texts


def test_a_missing_value_is_shown_as_a_dash_and_named_in_the_notes(tmp_path):
    report = draw_figure(SCOPE, output_path=str(tmp_path / "scope"))

    assert "ee: —" in _texts(report)
    assert any("3c" in note and "ee" in note for note in report["notes"])


def test_the_columns_follow_the_fields_the_brief_names(tmp_path):
    brief = _brief(fields=[{"key": "ee", "label": "ee", "unit": "%"}, "yield"])
    for entry in brief["species"]:
        entry["values"] = {k: v.rstrip("%") for k, v in entry["values"].items()}

    report = draw_figure(brief, output_path=str(tmp_path / "scope"))
    texts = _texts(report)

    assert [f["key"] for f in report["fields"]] == ["ee", "yield"]
    assert "ee: 92 %" in texts
    assert "yield: 85" in texts


def test_groups_become_headings_in_first_seen_order(tmp_path):
    brief = _brief()
    for entry, group in zip(brief["species"], ("para", "ortho", "para", "ortho")):
        entry["group"] = group

    report = draw_figure(brief, output_path=str(tmp_path / "scope"))
    texts = _texts(report)

    assert texts.index("para") < texts.index("ortho")


def test_many_compounds_continue_on_further_pages(tmp_path):
    brief = _brief(width_mm=90, height_mm=90)
    brief["species"] = [
        {"id": f"c{i}", "smiles": "c1ccccc1" + "C" * (i % 5), "label": str(i), "values": {"yield": f"{50 + i}%"}}
        for i in range(1, 25)
    ]

    report = draw_figure(brief, output_path=str(tmp_path / "scope"))

    assert report["ok"] is True
    assert len(report["pages"]) > 1
    assert report["readback"]["status"] == "matched"
    assert sum(p["compounds"] for p in report["pages"]) == 24


def test_native_rendering_is_not_claimed_when_it_did_not_run(tmp_path):
    report = draw_figure(SCOPE, output_path=str(tmp_path / "scope"))

    assert report["native"]["status"] == "not_run"
    assert any("not been rendered" in n for n in report["notes"])


def test_a_native_render_lists_the_pngs(tmp_path, monkeypatch):
    def fake(stage, pages):
        (stage / "png").mkdir()
        for page in pages:
            (stage / "png" / page["file"].replace(".cdxml", ".png")).write_bytes(b"png")
        return {"status": "rendered_pending_visual_review", "formats": ["png", "svg"]}

    monkeypatch.setattr("cdxml_toolkit.mcp_runtime.publication_figure._native_previews", fake)

    report = draw_figure(SCOPE, output_path=str(tmp_path / "scope"), render=True)

    assert report["native"]["status"] == "rendered"
    assert [Path(p).name for p in report["native"]["png_paths"]] == ["page-001.png"]


def test_without_an_output_path_a_fresh_folder_is_made(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))

    first = draw_figure(SCOPE)
    second = draw_figure(SCOPE)

    assert first["output_dir"] != second["output_dir"]
    assert Path(first["output_dir"]).is_dir() and Path(second["output_dir"]).is_dir()


def test_an_existing_folder_is_never_overwritten(tmp_path):
    out = tmp_path / "scope"
    out.mkdir()
    (out / "keep.txt").write_text("mine", encoding="utf-8")

    report = draw_figure(SCOPE, output_path=str(out))

    assert report["ok"] is False
    assert (out / "keep.txt").read_text(encoding="utf-8") == "mine"
    assert not (out / "page-001.cdxml").exists()


def test_a_name_that_cannot_be_resolved_stops_the_run(tmp_path):
    brief = _brief()
    brief["species"][0] = {"id": "3a", "name": "no-such-compound-zzz", "values": {"yield": "85%"}}

    report = draw_figure(brief, output_path=str(tmp_path / "scope"))

    assert report["ok"] is False
    assert "no-such-compound-zzz" in " ".join(report["errors"])
    assert not (tmp_path / "scope").exists()


@pytest.mark.parametrize(
    "change, message",
    [
        ({"steps": [{}]}, "steps"),
        ({"surprise": 1}, "Unknown brief keys for kind 'scope'"),
        ({"fields": [{"label": "x"}]}, "key"),
        ({"fields": ["yield", "yield"]}, "duplicate"),
        ({"footnotes": "a single string"}, "footnotes"),
        ({"width_mm": 5}, "width_mm"),
    ],
)
def test_a_malformed_scope_brief_is_refused_with_a_reason(tmp_path, change, message):
    report = draw_figure(_brief(**change), output_path=str(tmp_path / "scope"))

    assert report["ok"] is False
    assert message in " ".join(report["errors"])


def test_a_value_for_an_unlisted_field_is_refused(tmp_path):
    brief = _brief(fields=["yield"])

    report = draw_figure(brief, output_path=str(tmp_path / "scope"))

    assert report["ok"] is False
    assert "ee" in " ".join(report["errors"])


def test_duplicate_ids_are_refused(tmp_path):
    brief = _brief()
    brief["species"][1]["id"] = "3a"

    report = draw_figure(brief, output_path=str(tmp_path / "scope"))

    assert report["ok"] is False
    assert "duplicate" in " ".join(report["errors"])


def test_the_scope_checks_are_the_publication_checks(tmp_path):
    report = draw_figure(SCOPE, output_path=str(tmp_path / "scope"))

    assert report["checks"]["data_binding"]["status"] == "passed"
    assert report["lint"]["issues"] == []


def test_the_brief_validator_names_the_scope_keys():
    assert {"fields", "conditions", "footnotes", "width_mm", "height_mm"} <= figure_scope.SCOPE_KEYS


def _page_root(report):
    import xml.etree.ElementTree as ET

    page = report["pages"][0]
    return ET.parse(page["cdxml"] if isinstance(page, dict) and "cdxml" in page else page["path"]).getroot()


def test_a_short_scope_page_is_as_tall_as_its_content(tmp_path):
    report = draw_figure(_brief(), output_path=str(tmp_path / "scope"))
    assert report["ok"] is True
    height = float(_page_root(report).get("BoundingBox").split()[3])
    assert height < 400, height  # one row of compounds, not a 680 pt sheet

    fixed = draw_figure(_brief(height_mm=240), output_path=str(tmp_path / "fixed"))
    assert float(_page_root(fixed).get("BoundingBox").split()[3]) == pytest.approx(240 * 72 / 25.4)


def test_scope_compound_numbers_are_bold_and_conditions_have_subscripts(tmp_path):
    brief = _brief()
    brief["conditions"] = "K2CO3 (2 equiv), CH2Cl2, 80 C"
    root = _page_root(draw_figure(brief, output_path=str(tmp_path / "scope")))
    runs = [(s.text, int(s.get("face") or 0)) for s in root.iter("s")]
    labels = {str(entry["label"]) for entry in brief["species"] if entry.get("label")}
    assert labels and all(face & 1 for text, face in runs if text in labels)
    assert ("2", 32) in runs and ("3", 32) in runs
    assert "".join(text for text, _ in runs if text).count("K2CO3 (2 equiv), CH2Cl2, 80 °C") == 1


def _centres(report):
    """Per compound: (page y of the number, x of the number, x of the structure)."""
    rows = []
    for group in _page_root(report).iter("group"):
        label = group.find("t")
        xs = [float(n.get("p").split()[0]) for n in group.find("fragment").findall("n")]
        assert all(t.get("Justification") == "Center" for t in group.findall("t"))
        x, y = map(float, label.get("p").split())
        rows.append((y, x, (min(xs) + max(xs)) / 2))
    return rows


def test_compounds_stand_on_a_grid_with_centred_numbers(tmp_path):
    brief = _brief()
    tails = ["", "OC", "C(F)(F)F", "c2ccccc2", "C#N", "C(=O)OC", "OCC"]
    brief["species"] = [{"id": f"3{c}", "smiles": f"CC(=O)c1ccc({t})cc1" if t else "CC(=O)c1ccccc1", "label": f"3{c}",
                         "values": {"yield": "80%"}} for c, t in zip("abcdefg", tails)]
    report = draw_figure(brief, output_path=str(tmp_path / "scope"))
    assert report["checks_passed"], report["warnings"]
    cells = _centres(report)
    assert all(abs(label - structure) < 0.1 for _, label, structure in cells)
    rows = sorted({round(y, 1) for y, _, _ in cells})
    columns = sorted({round(x, 1) for _, x, _ in cells})
    assert len(rows) * len(columns) >= 7 > (len(rows) - 1) * len(columns)


def test_a_compound_wider_than_a_column_takes_two():
    from cdxml_toolkit.publication.layout import grid_rows

    items = [{"width": w} for w in (100, 100, 100, 100, 200, 100)]
    _, (rows,) = grid_rows([items], 478)
    assert [[(column, span) for _, column, span in row] for row in rows] == [
        [(0, 1), (1, 1), (2, 1), (3, 1)], [(0, 2), (2, 1)]]


REACTION = {
    "species": [{"id": "s", "smiles": "[*:1]c1ccc(Br)cc1", "label": "1"}, {"id": "p", "smiles": "[*:1]c1ccccc1", "label": "2"}],
    "steps": [{"substrates": ["s"], "products": ["p"], "above": ["Pd(OAc)2"], "below": ["H2, MeOH"]}],
}


def test_a_general_reaction_heads_the_first_page_only(tmp_path):
    brief = _brief(reaction=REACTION, height_mm=100)
    brief["species"] = [dict(e, id=f"{e['id']}{n}", label=f"{e['label']}{n}") for n in range(4) for e in brief["species"]]
    report = draw_figure(brief, output_path=str(tmp_path / "scope"))
    assert report["checks_passed"], report["warnings"]
    assert report["readback"]["structures_drawn"] == 18
    pages = _pages(report)
    assert len(pages) > 1
    assert [len(list(p.iter("arrow"))) for p in pages] == [1] + [0] * (len(pages) - 1)
    first = pages[0]
    ids = [n.get("id") for n in first.iter() if n.get("id")]
    assert len(ids) == len(set(ids))
    step = next(first.iter("step"))
    assert set(step.get("ReactionStepReactants").split() + step.get("ReactionStepArrows").split()) <= set(ids)
    lowest = max(float(n.get("p").split()[1]) for f in first.find("page").findall("fragment") for n in f.findall("n"))
    assert lowest < min(float(n.get("p").split()[1]) for g in first.iter("group") for n in g.iter("n"))


def test_a_general_reaction_that_cannot_be_drawn_stops_the_run(tmp_path):
    reaction = copy.deepcopy(REACTION)
    reaction["steps"][0]["products"] = ["nowhere"]
    report = draw_figure(_brief(reaction=reaction), output_path=str(tmp_path / "scope"))
    assert report["ok"] is False and "nowhere" in report["errors"][0]
    assert not (tmp_path / "scope").exists()


@pytest.mark.parametrize("smiles", ["CC(=O)c1ccc(C(=O)OC)cc1", "CC(=O)c1ccc(N(C)C)cc1"])
def test_the_first_structure_of_a_group_is_drawn_straight(smiles):
    import math

    from rdkit import Chem
    from cdxml_toolkit.publication.layout import molecule_coordinates

    mol, xy, _ = molecule_coordinates(Chem.MolFromSmiles(smiles), 14.4)
    for bond in mol.GetBonds():
        (x1, y1), (x2, y2) = xy[bond.GetBeginAtomIdx()], xy[bond.GetEndAtomIdx()]
        angle = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 30
        assert min(angle, 30 - angle) < 1.0


def test_most_structures_fit_in_one_column():
    from cdxml_toolkit.publication.layout import grid_rows

    items = [{"width": width} for width in (90, 90, 150, 150, 150, 90)]
    _, (rows,) = grid_rows([items], 478)
    assert sum(span > 1 for row in rows for _, _, span in row) * 4 <= len(items)


def test_scope_takes_both_isomers_salts_and_open_geometry(tmp_path):
    smiles = ["C/C=C/c1ccccc1", "C/C=C\\c1ccccc1", "Cl.NCc1ccccc1", "ON=Cc1ccccc1", "CC1(C)CCCC(C)(C)N1[O]"]
    report = draw_figure({"kind": "scope", "species": [
        {"id": f"s{i}", "smiles": s, "label": f"3{i}"} for i, s in enumerate(smiles)]}, output_path=str(tmp_path / "scope"))
    assert report["ok"], report
    assert report["checks_passed"], report["warnings"]
    assert sum("is not specified" in line for line in report["notes"] + report["warnings"]) == 1
def _species(*smiles):
    return [{"id": f"s{i}", "smiles": s, "label": f"3{chr(97 + i)}"} for i, s in enumerate(smiles)]


def _marked(node):
    """Text of a <t> with its raised and lowered runs shown."""
    shown = {32: "_{%s}", 64: "^{%s}"}
    return "".join(shown.get(int(s.get("face") or 0) & 96, "%s") % (s.text or "") for s in node.iter("s"))


def test_all_scope_text_follows_the_condition_text_rules(tmp_path):
    report = draw_figure({
        "kind": "scope", "title": "Scope with K2CO3", "conditions": "SO42-, 80 C, 13C NMR",
        "footnotes": ["^a K2CO3 in CH2Cl2, 25 C."], "fields": [{"key": "y", "label": None}],
        "species": [{"id": "a", "smiles": "Cc1ccccc1", "label": "3a", "group": "R1 = 4-MeC6H4",
                     "values": {"y": "88% (K2CO3)^a"}}]}, output_path=str(tmp_path / "scope"))

    assert report["checks_passed"], report["warnings"]
    texts = {_marked(t) for root in _pages(report) for t in root.iter("t")}
    assert {"Scope with K_{2}CO_{3}", "SO_{4}^{2-}, 80 \u00b0C, ^{13}C NMR", "R^{1} = 4-MeC_{6}H_{4}",
            "88% (K_{2}CO_{3})^{a}", "^{a} K_{2}CO_{3} in CH_{2}Cl_{2}, 25 \u00b0C."} <= texts


def test_long_scope_text_wraps_between_words(tmp_path):
    words = "isolated yields after chromatography are the average of two independent experiments " * 3
    report = draw_figure(_brief(footnotes=[words.strip()]), output_path=str(tmp_path / "scope"))

    note = next(t for t in _pages(report)[0].iter("t") if "chromatography" in "".join(t.itertext()))
    lines = "".join(note.itertext()).split("\n")
    assert len(lines) > 1
    assert " ".join(lines).split() == words.split()


@pytest.mark.parametrize("salt", [
    "CN1CCNCC1.Cl", "C[N+](C)(C)Cc1ccccc1.[Br-]", "CCCC[N+](CCCC)(CCCC)CCCC.F[B-](F)(F)F", "CC(=O)[O-].[Na+]"])
def test_a_salt_is_one_compound_of_the_scope(salt, tmp_path):
    report = draw_figure({"kind": "scope", "species": _species("Cc1ccccc1", salt)}, output_path=str(tmp_path / "scope"))

    assert report["ok"], report.get("errors")
    assert report["checks_passed"], report["warnings"]
    assert report["readback"]["status"] == "matched"


@pytest.mark.parametrize("smiles", [
    ("COC(=O)C(Cc1ccccc1)NC(C)=O", "COC(=O)C(Cc1ccccc1C(C)(C)C)(c1ccccc1)N(C)C(C)=O"),
    ("OC(c1ccccc1)c1ccccc1", "OC(c1ccccc1)(c1ccccc1)c1ccccc1"),
])
def test_core_alignment_does_not_stack_atoms(smiles, tmp_path):
    from cdxml_toolkit.cdxml_utils import crossing_issues, label_issues

    report = draw_figure({"kind": "scope", "species": _species(*smiles)}, output_path=str(tmp_path / "scope"))

    assert report["checks_passed"], report["warnings"]
    for fragment in _pages(report)[0].iter("fragment"):
        assert not [*crossing_issues(fragment), *label_issues(fragment)]
        points = [tuple(map(float, n.get("p").split())) for n in fragment.findall("n")]
        assert min(((a - c) ** 2 + (b - d) ** 2) ** .5
                   for i, (a, b) in enumerate(points) for c, d in points[:i]) > 7


def test_stacked_atoms_fail_the_layout_check(tmp_path, monkeypatch):
    from cdxml_toolkit.publication import layout

    monkeypatch.setattr(layout, "_clashes", lambda mol: 0)  # keep the forced alignment
    report = draw_figure({"kind": "scope", "species": _species(
        "COC(=O)C(Cc1ccccc1)NC(C)=O", "COC(=O)C(Cc1ccccc1C(C)(C)C)(c1ccccc1)N(C)C(C)=O")},
        output_path=str(tmp_path / "scope"))

    assert report["checks_passed"] is False
    assert {i["compound_id"] for i in report["lint"]["issues"]} == {"s1"}


WIDE = {"species": [{"id": "a", "smiles": "Brc1ccccc1"}, {"id": "b", "smiles": "OB(O)c1ccccc1"},
                    {"id": "c", "smiles": "c1ccc(cc1)-c1ccccc1"}],
        "steps": [{"substrates": ["a", "b"], "products": ["c"], "above": ["Pd(PPh3)4"]}]}


def test_a_wide_general_reaction_is_scaled_to_the_page(tmp_path):
    report = draw_figure({"kind": "scope", "width_mm": 85, "reaction": WIDE, "species": _species("Cc1ccccc1")},
                         output_path=str(tmp_path / "scope"))

    assert report["ok"], report.get("errors")
    assert report["checks_passed"], report["warnings"]
    assert any("scaled to" in w for w in report["warnings"])


def test_a_general_reaction_that_would_be_illegible_names_the_width_it_needs(tmp_path):
    import re
    brief = {"kind": "scope", "width_mm": 60, "reaction": WIDE, "species": _species("Cc1ccccc1")}
    refused = draw_figure(brief, output_path=str(tmp_path / "narrow"))

    assert refused["ok"] is False
    needed = int(re.search(r"set width_mm to (\d+)", refused["errors"][0]).group(1))
    assert draw_figure({**brief, "width_mm": needed}, output_path=str(tmp_path / "wide"))["ok"]


@pytest.mark.parametrize("style", ["nature_portfolio", "science_aaas", "beilstein_joc", "list_group",
                                   "sarpong_group", "studer_group"])
def test_small_text_of_a_style_passes_the_size_check(style, tmp_path):
    reaction = {"species": [{"id": "a", "smiles": "[*:1]c1ccc(Br)cc1", "label": "1"},
                            {"id": "p", "smiles": "[*:1]c1ccccc1", "label": "3"}],
                "steps": [{"substrates": ["a"], "products": ["p"], "above": ["Pd(PPh3)4 (5 mol%)"]}]}
    report = draw_figure({"kind": "scope", "style": style, "reaction": reaction,
                          "species": _species("COc1ccc(-c2ccccc2)cc1")}, output_path=str(tmp_path / "scope"))

    assert not [i for i in report["lint"]["issues"] if i["issue"] == "text_below_7pt"]


def _acyl_side(fragment):
    """Which way the C=O of an aryl ketone or ester points from its ring: 1 right, -1 left."""
    points = {n.get("id"): float(n.get("p").split()[0]) for n in fragment.findall("n")}
    oxygen = next(n.get("id") for n in fragment.findall("n") if n.get("Element") == "8"
                  and any(b.get("Order") == "2" and n.get("id") in (b.get("B"), b.get("E")) for b in fragment.findall("b")))
    return 1 if points[oxygen] > sum(points.values()) / len(points) else -1


def test_one_skeleton_faces_one_way_in_every_group(tmp_path):
    species = [{**s, "group": g} for s, g in zip(_species("CC(=O)c1ccccc1", "CC(=O)c1ccc(OC)cc1", "CC(=O)c1ccc(SC)cc1",
                                                          "CC(=O)c1ccc(N(C)C)cc1"), "AABB")]
    report = draw_figure({"kind": "scope", "species": species}, output_path=str(tmp_path / "scope"))

    assert report["checks_passed"], report["warnings"]
    assert len({_acyl_side(f) for f in _pages(report)[0].iter("fragment")}) == 1


def test_a_label_does_not_hide_the_ring_the_compounds_share(tmp_path):
    report = draw_figure({"kind": "scope", "style": "lipshutz_group", "species": _species(
        "CC(=O)c1ccccc1", "CC(=O)c1ccc(Cl)cc1", "CC(=O)c1ccc(-c2ccccc2)cc1")}, output_path=str(tmp_path / "scope"))

    assert report["checks_passed"], report["warnings"]
    assert _texts(report).count("Ph") == 1  # the outer ring of the biphenyl, not the ring of acetophenone


def test_small_compounds_share_rows_in_a_single_column_figure(tmp_path):
    species = [{**s, "values": {"y": 80}} for s in _species("COc1ccccc1", "Cc1ccccc1", "Clc1ccccc1", "Fc1ccccc1")]
    report = draw_figure({"kind": "scope", "width_mm": 85, "species": species}, output_path=str(tmp_path / "scope"))

    assert report["checks_passed"], report["warnings"]
    labels = [t for t in _pages(report)[0].iter("t") if "".join(t.itertext()).split()[0] in {"3a", "3b", "3c", "3d"}]
    assert len({t.get("p").split()[1] for t in labels}) == 2


@pytest.mark.parametrize("brief", [{"style": "baran_group"}, {"color": "#0072B2"}])
def test_a_styled_panel_can_be_checked_and_updated(brief, tmp_path):
    import json
    from cdxml_toolkit.mcp_runtime.publication_figure import publication_figure

    species = {"id": "a", "smiles": "COc1ccc(-c2ccccc2)cc1", "label": "3a", "values": {"yield": "80%"},
               **({"color": brief["color"]} if "color" in brief else {})}
    style = {k: v for k, v in brief.items() if k == "style"}
    report = draw_figure({"kind": "scope", "species": [species], **style}, output_path=str(tmp_path / "scope"))
    assert report["checks_passed"], report["warnings"]
    project = str(Path(report["output_dir"]) / "project.json")
    table = tmp_path / "new.csv"
    table.write_text("compound_id,smiles,label,group,v1\na,COc1ccc(-c2ccccc2)cc1,3a,,85% (K2CO3)^a\n", encoding="utf-8")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"project_path": project, "native_render": False}), encoding="utf-8")
    assert publication_figure("check", str(spec), str(tmp_path / "check"))["ok"]

    spec.write_text(json.dumps({"project_path": project, "table": str(table), "native_render": False}), encoding="utf-8")
    result = publication_figure("update", str(spec), str(tmp_path / "update"))

    assert result["ok"], result
    page = ET.parse(tmp_path / "update" / "page-001.cdxml").getroot()
    assert any(_marked(t).endswith("85% (K_{2}CO_{3})^{a}") for t in page.iter("t"))


CISPLATIN = "Cl[Pt](Cl)(<-N)<-N"
ACYL_FERROCENE = "[Fe+2].c1cc[cH-]c1.O=C(OC)c1cc[cH-]c1"


@pytest.mark.parametrize("species", [
    {"name": "cisplatin"}, {"smiles": "Cl[Pt@SP1](Cl)(<-N)<-N"}, {"smiles": "Cl[Pt@SP2](Cl)(<-N)<-N"},
    {"name": "PdCl2(PPh3)2"}, {"name": "NiCl2(dppp)"}, {"name": "Pd(dppf)Cl2"}, {"name": "ferrocene"},
    {"smiles": ACYL_FERROCENE}, {"smiles": "O=C=[Cr](=C=O)(=C=O)(=C=O)(=C=O)=C1N(C)C=CN1C"}])
def test_a_complex_is_drawn_in_a_scope_as_in_a_molecule_panel(species, tmp_path):
    entry = {"id": "a", "label": "1", **species}
    scope = draw_figure({"kind": "scope", "species": [entry]}, output_path=str(tmp_path / "scope"))
    grid = draw_figure({"kind": "molecule", "species": [entry]}, output_path=str(tmp_path / "grid.cdxml"))

    assert scope["checks_passed"] and grid["checks_passed"], scope["warnings"]

    def shape(root):
        fragment = next(root.iter("fragment"))
        points = [tuple(map(float, n.get("p").split())) for n in fragment.findall("n")]
        return [round(x - points[0][0], 0) for x, _ in points], sorted(n.get("NodeType", "") for n in fragment.findall("n"))

    drawn, expected = shape(_pages(scope)[0]), shape(ET.parse(grid["output_path"]).getroot())
    assert drawn[1] == expected[1]
    assert drawn[0] == pytest.approx(expected[0], abs=1.1)


def test_phosphines_on_a_metal_are_labels(tmp_path):
    report = draw_figure({"kind": "scope", "species": [
        {"id": "a", "name": "Pd(PPh3)4"}, {"id": "b", "smiles": "Cc1ccccc1"}]}, output_path=str(tmp_path / "scope"))

    assert report["checks_passed"], report["warnings"]
    assert _texts(report).count("PPh3") == 4


def test_isomers_are_checked_per_compound_on_every_page(tmp_path):
    def entry(ident, group, **more):
        return {"id": ident, "smiles": CISPLATIN, "label": ident, "group": group, **more}

    report = draw_figure({"kind": "scope", "height_mm": 60, "species": [
        entry("c", "A", geometry="cis"), entry("t", "B", geometry="trans"), entry("u", "A", geometry="trans"),
        entry("open", "C")]}, output_path=str(tmp_path / "scope"))

    assert len(report["pages"]) > 1
    assert report["checks_passed"], report["warnings"]
    [warning] = [w for w in report["warnings"] if w.startswith("Metal complex")]
    assert warning.startswith("Metal complex: open is drawn as the")


def test_the_wrong_isomer_on_a_later_page_fails(tmp_path, monkeypatch):
    from cdxml_toolkit.publication import layout

    # The places themselves carry the mistake: one amine takes the site across from the other, which stands the
    # two of them trans. A page whose coordinates do not show the isomer asked for is not written at all.
    real = layout.complex_coordinates

    def swapped(mol, record, bond):
        points = real(mol, record, bond)
        amine = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "N"]
        chloride = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "Cl"]
        if len(amine) == 2 and len(chloride) == 2:
            across = max(chloride, key=lambda i: math.dist(points[i], points[amine[1]]))
            points[amine[0]], points[across] = points[across], points[amine[0]]
        return points

    monkeypatch.setattr(layout, "complex_coordinates", swapped)
    report = draw_figure({"kind": "scope", "height_mm": 60, "species": [
        {"id": "x", "smiles": "Cc1ccccc1", "group": "A"}, {"id": "c", "smiles": CISPLATIN, "geometry": "cis", "group": "B"}]},
        output_path=str(tmp_path / "scope"))

    assert report["ok"] is False
    assert any("isomer asked for at Pt" in e for e in report["errors"]), report["errors"]


def test_a_saved_page_that_shows_another_isomer_is_read_back(tmp_path):
    """The second guard, for a page that was written before its isomer was looked at."""
    from cdxml_toolkit.mcp_runtime import figure_draw

    saved = tmp_path / "trans.cdxml"
    trans = draw_figure({"kind": "molecule", "species": [
        {"id": "c", "smiles": CISPLATIN, "geometry": "trans"}]}, output_path=str(saved))
    assert trans["ok"], trans.get("errors")
    fragment = next(f for f in ET.parse(str(saved)).getroot().iter("fragment")
                    if any(n.get("Element") == "78" for n in f.findall("n")))

    report = {"warnings": [], "checks_passed": True}
    grounded = [{"id": "c", "smiles": CISPLATIN, "geometry": "cis", "uses": True, "open_geometry": []}]
    figure_draw._check_isomers(report, grounded, [saved], [("c", fragment)])

    assert report["checks_passed"] is False
    assert any("c is not drawn as the cis isomer that was asked for" in w for w in report["warnings"]), report["warnings"]


def test_a_geometry_that_does_not_fit_is_refused(tmp_path):
    for geometry in ("sideways", "cis"):
        report = draw_figure({"kind": "scope", "species": [{"id": "a", "smiles": "CCO", "geometry": geometry}]},
                             output_path=str(tmp_path / "scope"))
        assert report["ok"] is False and "geometry" in report["errors"][0]


def test_loose_ligands_still_fail_in_a_scope(tmp_path):
    report = draw_figure({"kind": "scope", "species": [{"id": "a", "smiles": "[Fe+3].CC(=O)[CH-]C(C)=O"}]},
                         output_path=str(tmp_path / "scope"))
    assert report["checks_passed"] is False
    assert any(w.startswith("Metal complex:") for w in report["warnings"])


def test_a_complex_is_no_core_for_the_other_compounds(tmp_path):
    ketone = "CC(=O)c1ccc(-c2ccccc2)cc1"
    alone = draw_figure({"kind": "scope", "species": [{"id": "k", "smiles": ketone}]}, output_path=str(tmp_path / "one"))
    after = draw_figure({"kind": "scope", "species": [{"id": "f", "smiles": ACYL_FERROCENE}, {"id": "k", "smiles": ketone}]},
                        output_path=str(tmp_path / "two"))

    def shape(fragment):
        points = [tuple(map(float, n.get("p").split())) for n in fragment.findall("n")]
        return [v - w for point in points for v, w in zip(point, points[0])]

    assert after["checks_passed"], after["warnings"]
    assert shape(list(_pages(after)[0].iter("fragment"))[1]) == pytest.approx(
        shape(next(_pages(alone)[0].iter("fragment"))), abs=0.05)


def test_a_sandwich_heads_the_panel_and_stands_in_it(tmp_path):
    reaction = {"species": [{"id": "a", "name": "ferrocene"}, {"id": "b", "smiles": ACYL_FERROCENE}],
                "steps": [{"substrates": ["a"], "products": ["b"]}]}
    report = draw_figure({"kind": "scope", "reaction": reaction, "species": [
        {"id": "p", "smiles": ACYL_FERROCENE, "color": "#ff0000"}]}, output_path=str(tmp_path / "scope"))
    assert report["ok"], report
    assert report["readback"]["status"] == "matched"
    assert report["checks_passed"], report["warnings"]


@pytest.mark.parametrize("style", ["sarpong_group", "rsc_1col", "nature", "chemdraw_default"])
@pytest.mark.parametrize("smiles", ["F[P-](F)(F)(F)(F)F.C[n+]1ccn(-c2c(C)cc(C)cc2C)c1", "CCN(CC)CC.Cl",
                                    "O=[13C](O)c1ccc(OC(F)(F)F)cc1"])
def test_small_groups_pass_in_a_scope_as_in_a_molecule_panel(style, smiles, tmp_path):
    reports = [draw_figure({"kind": kind, "style": style, "species": [{"id": "f", "smiles": smiles, "label": "3f"}]},
                           output_path=str(tmp_path / name)) for kind, name in (("scope", "scope"), ("molecule", "m.cdxml"))]
    assert [r["checks_passed"] for r in reports] == [True, True], reports[0]["warnings"]


def test_atom_colours_follow_the_atom_numbers_of_the_given_smiles(tmp_path):
    report = draw_figure({"kind": "scope", "species": [
        {"id": "a", "smiles": "OC(=O)c1ccc(Br)cc1N", "atom_colors": [{"atoms": [7], "color": "#ff0000"}]}]},
        output_path=str(tmp_path / "scope"))
    assert [n.get("Element") for n in _pages(report)[0].iter("n") if n.get("color")] == ["35"]


def test_replacing_a_compound_by_a_sandwich_asks_for_a_new_layout(tmp_path):
    import json
    from cdxml_toolkit.mcp_runtime.publication_figure import publication_figure

    report = draw_figure({"kind": "scope", "species": [{"id": "a", "smiles": "Cc1ccccc1"}, {"id": "f", "name": "ferrocene"}]},
                         output_path=str(tmp_path / "scope"))
    table, spec = tmp_path / "new.csv", tmp_path / "spec.json"
    spec.write_text(json.dumps({"project_path": str(tmp_path / "scope" / "project.json"), "native_render": False,
                                "table": str(table)}), encoding="utf-8")
    ferrocene = report["species"][1]["smiles"]
    table.write_text(f"compound_id,smiles,label,group\na,Cc1ccccc1,1,\nf,{ferrocene},2,\n", encoding="utf-8")
    assert publication_figure("update", str(spec), str(tmp_path / "same"))["ok"]
    table.write_text(f"compound_id,smiles,label,group\na,{ferrocene},1,\nf,{ferrocene},2,\n", encoding="utf-8")
    changed = publication_figure("update", str(spec), str(tmp_path / "changed"))
    assert changed["ok"] is False
    assert "sandwich_complex" in (tmp_path / "changed" / "conflicts.json").read_text(encoding="utf-8")


def test_a_contracted_group_takes_only_the_room_of_its_label(tmp_path):
    species = [{"id": f"s{i}", "smiles": f"CC(C)(C)[Si](C)(C)OCc1ccc({r})cc1", "label": f"3{r[0].lower()}",
                "values": {"yield": "80%"}} for i, r in enumerate(("F", "C", "Br", "OC"))]
    drawn = draw_figure(_brief(species=species), output_path=str(tmp_path / "drawn"))
    short = draw_figure(_brief(species=[{**s, "abbreviate": ["OTBS"]} for s in species]), output_path=str(tmp_path / "short"))

    assert short["checks_passed"] is True
    groups = [g for root in _pages(short) for g in root.iter("group")]
    assert len(groups) == len(species)
    for group in groups:
        left, _, right, bottom = (float(v) for v in group.find("fragment").get("BoundingBox").split())
        x, baseline = (float(v) for v in group.find("t").get("p").split())
        assert abs((left + right) / 2 - x) < 6  # the number is centred below what is drawn
        assert baseline - bottom < 30

    def height(report):
        return sum(float(root.find("page").get("BoundingBox").split()[3]) for root in _pages(report))
    assert height(short) < height(drawn)
