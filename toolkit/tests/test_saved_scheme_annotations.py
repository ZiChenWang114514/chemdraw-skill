"""Audit the actual saved step references independently of the order in the brief."""
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw


def _brief(style="acs1996"):
    return {
        "style": style,
        "species": [{"id": "a", "smiles": "CCO"}, {"id": "b", "smiles": "CC=O"},
                    {"id": "c", "smiles": "CC(=O)O"}],
        "steps": [
            {"substrates": ["b"], "products": ["c"], "above": ["buffer"], "yield": "72%"},
            {"substrates": ["a"], "products": ["b"], "above": [[{"text": "Na"}, {"text": "Cl"}]],
             "below": ["RT, 2 hrs"]},
        ],
    }


@pytest.mark.parametrize("style,yield_status", [("acs1996", "unverified"), ("wiley", "verified")])
def test_saved_step_conditions_and_yields_follow_the_correct_reaction(tmp_path, style, yield_status):
    report = figure_draw.draw_figure(_brief(style), str(tmp_path / "route.cdxml"))
    saved = report["readback"]["scheme"]
    first, second = saved["steps"]
    assert first["step"] == 1 and first["above"] == ["buffer"]
    assert second["supplied_conditions"]["below"] == ["RT, 2 hrs"]
    assert second["step"] == 2 and second["above"] == ["NaCl"] and second["below"] == ["rt, 2 h"]
    assert first["arrow_id"] != second["arrow_id"]
    assert first["conditions_status"] == second["conditions_status"] == "verified"
    assert first["yield"] == {"supplied": "72%", "status": yield_status}
    assert second["yield"] == {"supplied": None, "status": "not_supplied"}
    geometry = saved["geometry"]
    assert geometry["document_defaults"]["bond_length_pt"] == (14.4 if style == "acs1996" else 17)
    assert geometry["document_defaults"]["chain_angle_deg"] == 120
    assert geometry["bond_lengths_pt"]["count"] > 0
    assert geometry["bond_lengths_pt"]["median"] > 0
    if yield_status == "unverified":
        assert any("steps [1]" in note for note in report["notes"])


def test_unlinked_matching_text_and_changed_geometry_are_not_verified(tmp_path, monkeypatch):
    render = figure_draw._draw
    def tamper(*args, **kwargs):
        cdxml, issues, record = render(*args, **kwargs)
        root = ET.fromstring(str(cdxml))
        step = next(s for s in root.iter("step") if s.get("ReactionStepObjectsBelowArrow"))
        step.attrib.pop("ReactionStepObjectsAboveArrow")
        root.set("LineWidth", "1.49")
        altered = type(cdxml)(ET.tostring(root, encoding="unicode"))
        altered.chemistry_validation = cdxml.chemistry_validation
        return altered, issues, record
    monkeypatch.setattr(figure_draw, "_draw", tamper)
    report = figure_draw.draw_figure(_brief(), str(tmp_path / "damaged.cdxml"))
    saved = report["readback"]["scheme"]
    assert saved["steps"][1]["conditions_status"] == "mismatch"
    assert saved["steps"][1]["above"] == []
    assert saved["geometry"]["document_defaults"]["line_width_pt"] == 1.49
    assert report["checks_passed"] is False


def test_identical_reactions_with_different_condition_labels_stay_unverified(tmp_path):
    brief = {"species": [{"id": "a", "smiles": "CCO"}, {"id": "b", "smiles": "CC=O"},
                         {"id": "c", "smiles": "CC=O"}],
             "steps": [{"substrates": ["a"], "products": ["b"], "above": ["conditions A"]},
                       {"substrates": ["a"], "products": ["c"], "above": ["conditions B"]}]}
    report = figure_draw.draw_figure(brief, str(tmp_path / "parallel.cdxml"))
    rows = report["readback"]["scheme"]["steps"]
    assert all(row["conditions_status"] == "unverified" and row["arrow_id"] is None for row in rows)


def test_wrong_yield_on_linked_arrow_is_reported_separately(tmp_path, monkeypatch):
    render = figure_draw._draw

    def change_yield(*args, **kwargs):
        cdxml, issues, record = render(*args, **kwargs)
        modified = type(cdxml)(str(cdxml).replace("72%", "27%"))
        modified.chemistry_validation = cdxml.chemistry_validation
        return modified, issues, record

    monkeypatch.setattr(figure_draw, "_draw", change_yield)
    report = figure_draw.draw_figure(_brief("wiley"), str(tmp_path / "wrong-yield.cdxml"))
    row = report["readback"]["scheme"]["steps"][0]
    assert row["yield"]["status"] == "mismatch"
    assert row["conditions_status"] == "verified"
    assert row["below"] == ["27%"]
    assert report["checks_passed"] is False


def test_saved_numeric_style_checks_identify_a_changed_stroke(tmp_path, monkeypatch):
    draw = figure_draw._draw

    def change_stroke(*args, **kwargs):
        cdxml, issues, record = draw(*args, **kwargs)
        root = ET.fromstring(str(cdxml))
        root.set("BoldWidth", "3")
        return figure_draw.figure_house._wrap(root, cdxml), issues, record

    monkeypatch.setattr(figure_draw, "_draw", change_stroke)
    report = figure_draw.draw_figure(_brief(), str(tmp_path / "stroke.cdxml"))
    comparison = report["readback"]["scheme"]["geometry"]["preset_comparison"]
    assert comparison["preset"] == "acs1996"
    assert comparison["differences"]["bold_width_pt"] == {"expected": 2.0, "actual": 3.0}
    assert comparison["status"] == "mismatch" and not report["checks_passed"]
    assert "line_width_pt" not in comparison["differences"]
