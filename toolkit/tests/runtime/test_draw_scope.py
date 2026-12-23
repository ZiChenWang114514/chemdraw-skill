from __future__ import annotations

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
