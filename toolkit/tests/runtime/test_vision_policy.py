from unittest.mock import patch

import pytest

from cdxml_toolkit.mcp_runtime import mcp_server, figure_draw


@pytest.mark.parametrize("origin,released,expected", [
    ("CN", "2026-12-01", "ocsr_assisted"), ("CN", "", "ocsr_assisted"),
    ("US", "2026-08-31", "ocsr_assisted"), ("", "2026-08-31", "ocsr_assisted"),
    ("US", "2026-09-01", "native"), ("FR", "2026-12-01", "native"),
    ("", "", "native"), ("US", "2026-02-31", "native"),
])
def test_model_route(monkeypatch, origin, released, expected):
    from cdxml_toolkit.mcp_runtime.vision_policy import route
    monkeypatch.setenv("CHEMDRAW_MODEL_ORIGIN", origin)
    monkeypatch.setenv("CHEMDRAW_MODEL_RELEASE", released)
    assert route()["route"] == expected


@pytest.mark.parametrize("name", ["recognize_structure", "extract_structures_from_document",
                                  "extract_structures_from_image", "extract_structures_via_decimer_api"])
def test_native_never_starts_recognizers(monkeypatch, name):
    monkeypatch.setenv("CHEMDRAW_MODEL_ORIGIN", "US")
    monkeypatch.setenv("CHEMDRAW_MODEL_RELEASE", "2026-09-01")
    with patch.object(mcp_server, "_execute_worker_process", side_effect=AssertionError("engine started")):
        assert mcp_server._run_worker(name, [], {"confirm_upload": True})["error"]["code"] == "native_vision"
        assert mcp_server._run_worker_each(name, [{}])[0]["error"]["code"] == "native_vision"


def test_label_swap_is_not_a_pass(tmp_path, monkeypatch):
    original = figure_draw._readback

    def swap(path, *args, **kwargs):
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace(">Alpha<", ">X<").replace(">Beta<", ">Alpha<").replace(">X<", ">Beta<"),
                        encoding="utf-8")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(figure_draw, "_readback", swap)
    result = figure_draw.draw_figure({"kind": "molecule", "species": [
        {"id": "a", "smiles": "CCO", "label": "Alpha"}, {"id": "b", "smiles": "CC", "label": "Beta"}]},
        str(tmp_path / "pair.cdxml"))
    assert result["checks_passed"] is False
    assert result["readback"]["label_mismatches"] == ["a", "b"]


def test_delivery_separates_render_balance_and_drawing():
    report = {"checks_passed": True, "species": [], "balanced": False,
              "native": {"status": "rendered"}, "reaction_cleanup": {"status": "failed"}}
    result = figure_draw.finish_figure(report, [], [])
    assert result["review_required"] == ["balance", "reaction_cleanup", "visual_review"]
