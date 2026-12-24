from __future__ import annotations

import copy
import json
import math
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure

ASPIRIN = {
    "species": [
        {"id": "SA", "smiles": "OC(=O)c1ccccc1O", "label": "1"},
        {"id": "Ac2O", "smiles": "CC(=O)OC(C)=O"},
        {"id": "ASP", "smiles": "CC(=O)Oc1ccccc1C(=O)O", "label": "2"},
    ],
    "steps": [
        {
            "substrates": ["SA", "Ac2O"],
            "products": ["ASP"],
            "above": ["H2SO4 (cat.)"],
            "below": ["RT, 2 hrs"],
            "yield": "85%",
        }
    ],
}

ROUTE = {
    "species": [
        {"id": "A", "smiles": "c1ccccc1C(=O)O", "label": "1"},
        {"id": "B", "smiles": "c1ccccc1C(=O)OC", "label": "2"},
        {"id": "C", "smiles": "c1ccccc1C(=O)N", "label": "3"},
        {"id": "D", "smiles": "c1ccccc1C#N", "label": "4"},
        {"id": "E", "smiles": "c1ccccc1C", "label": "5"},
    ],
    "steps": [
        {"substrates": ["A"], "products": ["B"], "above": ["MeOH, H2SO4"]},
        {"substrates": ["B"], "products": ["C"], "above": ["NH3, MeOH"]},
        {"substrates": ["C"], "products": ["D"], "above": ["POCl3, 80 C"]},
        {"substrates": ["D"], "products": ["E"], "above": ["H2, Pd/C"]},
    ],
}


CONVERGENT = {
    "species": [
        {"id": "A", "smiles": "OC(=O)c1ccccc1", "label": "1"},
        {"id": "B", "smiles": "ClC(=O)c1ccccc1", "label": "2"},
        {"id": "C", "smiles": "Nc1ccccc1", "label": "3"},
        {"id": "D", "smiles": "Cc1ccc(N)cc1", "label": "4"},
        {"id": "E", "smiles": "O=C(Nc1ccc(C)cc1)c1ccccc1", "label": "5"},
    ],
    "steps": [
        {"substrates": ["A"], "products": ["B"], "above": ["SOCl2"]},
        {"substrates": ["C"], "products": ["D"], "above": ["MeBr"]},
        {"substrates": ["B", "D"], "products": ["E"], "above": ["Et3N, DCM"], "yield": "81%"},
    ],
}

DIVERGENT = {
    "species": [
        {"id": "A", "smiles": "OC(=O)c1ccccc1", "label": "1"},
        {"id": "B", "smiles": "COC(=O)c1ccccc1", "label": "2"},
        {"id": "C", "smiles": "NC(=O)c1ccccc1", "label": "3"},
    ],
    "steps": [
        {"substrates": ["A"], "products": ["B"], "above": ["MeOH, H2SO4"]},
        {"substrates": ["A"], "products": ["C"], "above": ["SOCl2; NH3"]},
    ],
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")


def _brief(source, **changes):
    brief = copy.deepcopy(source)
    brief.update(changes)
    return brief


def _cdxml(report):
    text = open(report["output_path"], encoding="utf-8").read()
    return ET.fromstring(text[text.index("<CDXML"):])


def test_a_one_step_brief_draws_a_checked_file(tmp_path):
    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "aspirin.cdxml"))

    assert report["ok"] is True
    assert (tmp_path / "aspirin.cdxml").is_file()
    assert report["lint"]["issues"] == []
    assert report["readback"]["status"] == "matched"
    assert [s["id"] for s in report["species"]] == ["SA", "Ac2O", "ASP"]
    assert {s["source"] for s in report["species"]} == {"user"}


def test_conditions_are_normalised_and_nothing_is_added(tmp_path):
    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "aspirin.cdxml"))

    text = " ".join("".join(t.itertext()) for t in _cdxml(report).iter("t"))
    assert "rt, 2 h" in text
    assert "85%" in text
    assert "hrs" not in text


def test_the_brief_may_be_json_text(tmp_path):
    report = draw_figure(json.dumps(ASPIRIN), output_path=str(tmp_path / "aspirin.cdxml"))

    assert report["ok"] is True


def test_a_known_name_is_resolved_from_the_curated_table(tmp_path):
    brief = _brief(ASPIRIN)
    brief["species"][1] = {"id": "Ac2O", "name": "Ac2O"}

    report = draw_figure(brief, output_path=str(tmp_path / "aspirin.cdxml"))

    assert report["ok"] is True
    reagent = next(s for s in report["species"] if s["id"] == "Ac2O")
    assert reagent["source"] != "user"
    assert reagent["smiles"]


def test_an_unresolved_name_stops_the_run_and_writes_nothing(tmp_path):
    brief = _brief(ASPIRIN)
    brief["species"][0] = {"id": "SA", "name": "zzz-not-a-real-compound"}

    report = draw_figure(brief, output_path=str(tmp_path / "out.cdxml"))

    assert report["ok"] is False
    assert "SA" in report["errors"][0]
    assert not (tmp_path / "out.cdxml").exists()


@pytest.mark.parametrize(
    "mutate, fragment",
    [
        (lambda b: b.pop("steps"), "steps"),
        (lambda b: b["steps"][0].update(products=["nope"]), "nope"),
        (lambda b: b["species"].append({"id": "SA", "smiles": "C"}), "duplicate"),
        (lambda b: b["species"][0].update(smiles=None), "smiles or a name"),
        (lambda b: b.update(kind="bogus"), "bogus"),
    ],
)
def test_a_bad_brief_is_returned_as_errors_and_never_guessed(tmp_path, mutate, fragment):
    brief = copy.deepcopy(ASPIRIN)
    mutate(brief)

    report = draw_figure(brief, output_path=str(tmp_path / "out.cdxml"))

    assert report["ok"] is False
    assert fragment in " ".join(report["errors"])
    assert not (tmp_path / "out.cdxml").exists()


def test_an_unbalanced_step_is_reported_but_still_drawn(tmp_path):
    brief = {
        "species": [
            {"id": "A", "smiles": "OC(=O)c1ccccc1"},
            {"id": "B", "smiles": "COC(=O)c1ccccc1"},
        ],
        "steps": [{"substrates": ["A"], "products": ["B"]}],
    }

    report = draw_figure(brief, output_path=str(tmp_path / "out.cdxml"))

    assert report["ok"] is True
    assert report["steps"][0]["balanced"] is False
    assert any("no drawn reactant supplies" in w for w in report["warnings"])


def test_a_missing_by_product_is_named_not_drawn(tmp_path):
    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"))

    # Salicylic acid + Ac2O gives aspirin and acetic acid.
    assert report["steps"][0]["balanced"] is False
    assert report["steps"][0]["missing"] == {"side": "products", "formula": "C2H4O2",
                                             "name": "acetic acid"}


def test_missing_conditions_stay_blank_with_a_note(tmp_path):
    brief = _brief(ROUTE)
    brief["steps"][1].pop("above")
    report = draw_figure(brief, output_path=str(tmp_path / "route2.cdxml"))
    assert any("step 2" in n and "no conditions" in n for n in report["notes"])


def test_a_long_route_is_wrapped_to_the_width_budget(tmp_path):
    report = draw_figure(
        _brief(ROUTE, max_width=420), output_path=str(tmp_path / "route.cdxml")
    )

    assert report["ok"] is True
    assert report["lint"]["issues"] == []
    arrows = {round(float(a.get("Tail3D").split()[1])) for a in _cdxml(report).iter("arrow")}
    assert len(arrows) > 1


def test_a_wrapped_route_draws_each_species_once_unless_repeat_is_asked(tmp_path):
    default = draw_figure(_brief(ROUTE, max_width=420), output_path=str(tmp_path / "s.cdxml"))
    repeat = draw_figure(_brief(ROUTE, max_width=420, wrap="repeat"), output_path=str(tmp_path / "r.cdxml"))
    fixed = draw_figure(_brief(ROUTE, steps_per_row=1), output_path=str(tmp_path / "f.cdxml"))

    assert default["checks_passed"] is True and default["readback"]["redrawn"] == []
    assert default["readback"]["structures_drawn"] == len(ROUTE["species"])
    # Asked-for repeats are reported but do not fail the checks.
    assert repeat["readback"]["redrawn"] and repeat["checks_passed"] is True
    assert fixed["readback"]["redrawn"] == [] and len(list(_cdxml(fixed).iter("step"))) == len(ROUTE["steps"])


@pytest.mark.parametrize("change, message", [
    ({"wrap": "zigzag"}, "wrap must be one of"),
    ({"steps_per_row": 0}, "steps_per_row must be a whole number"),
    ({"steps_per_row": True}, "steps_per_row must be a whole number"),
])
def test_a_bad_wrap_setting_is_refused(tmp_path, change, message):
    report = draw_figure(_brief(ROUTE, **change), output_path=str(tmp_path / "x.cdxml"))

    assert report["ok"] is False
    assert any(message in error for error in report["errors"])
    assert list(tmp_path.iterdir()) == []


def test_the_route_shape_is_reported(tmp_path):
    assert draw_figure(ASPIRIN, output_path=str(tmp_path / "a.cdxml"))["layout"] == "linear"
    assert draw_figure(ROUTE, output_path=str(tmp_path / "b.cdxml"))["layout"] == "sequential"


def test_two_arms_that_merge_are_drawn_as_a_convergent_route(tmp_path):
    report = draw_figure(CONVERGENT, output_path=str(tmp_path / "c.cdxml"))

    assert report["ok"] is True
    assert report["layout"] == "convergent"
    assert report["readback"]["status"] == "matched"
    assert report["checks_passed"] is True
    rows = {round(float(a.get("Tail3D").split()[1])) for a in _cdxml(report).iter("arrow")}
    assert len(rows) == 3


def test_one_starting_material_with_several_products_is_drawn_as_a_divergent_scheme(tmp_path):
    report = draw_figure(DIVERGENT, output_path=str(tmp_path / "d.cdxml"))

    assert report["ok"] is True
    assert report["layout"] == "divergent"
    assert report["readback"]["status"] == "matched"
    assert report["lint"]["issues"] == []


def test_steps_given_out_of_order_are_drawn_in_route_order(tmp_path):
    brief = _brief(ROUTE)
    brief["steps"] = list(reversed(brief["steps"]))

    report = draw_figure(brief, output_path=str(tmp_path / "r.cdxml"))

    assert report["ok"] is True
    assert report["readback"]["status"] == "matched"
    first_x = {a.get("Tail3D").split()[0] for a in _cdxml(report).iter("arrow")}
    assert first_x  # drawn
    text = [" ".join("".join(t.itertext()).split()) for t in _cdxml(report).iter("t")]
    assert text.index("MeOH, H2SO4") < text.index("H2, Pd/C")


def test_steps_that_share_nothing_are_drawn_apart_and_said_so(tmp_path):
    brief = _brief(ROUTE)
    brief["steps"] = [brief["steps"][0], brief["steps"][2]]  # A->B and C->D are unconnected

    report = draw_figure(brief, output_path=str(tmp_path / "x.cdxml"))

    assert report["layout"] == "branched" and report["checks_passed"]
    assert any("form 2 routes that share no species" in note for note in report["notes"])


@pytest.mark.parametrize("arrow, head", [("reversible", "HalfLeft"), ("resonance", "Full")])
def test_reversible_and_resonance_arrows_can_be_asked_for(tmp_path, arrow, head):
    brief = {
        "species": [{"id": "A", "smiles": "CC(C)=O"}, {"id": "B", "smiles": "C=C(C)O"}],
        "steps": [{"substrates": ["A"], "products": ["B"], "arrow": arrow}],
    }

    report = draw_figure(brief, output_path=str(tmp_path / "t.cdxml"))

    (drawn,) = _cdxml(report).iter("arrow")
    assert drawn.get("ArrowheadTail") == head


def test_a_wrapped_route_keeps_every_structure_verified(tmp_path):
    report = draw_figure(_brief(ROUTE, max_width=420), output_path=str(tmp_path / "route.cdxml"))

    assert report["readback"]["fragment_roundtrip"] == "preserved"
    assert report["checks_passed"] is True


def test_unverified_structures_do_not_count_as_passed(tmp_path, monkeypatch):
    real = figure_draw.renderer.render

    def unverified(scheme, *args, **kwargs):
        result = real(scheme, *args, **kwargs)
        result.chemistry_validation = {"status": "unverified", "fragments": []}
        return result

    monkeypatch.setattr(figure_draw.renderer, "render", unverified)

    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"))

    assert report["checks_passed"] is False
    assert any("unverified" in w for w in report["warnings"])


def test_a_failed_check_triggers_one_relayout_and_says_what_changed(tmp_path, monkeypatch):
    real = figure_draw.figure_lint.lint_cdxml
    calls = []

    def flaky(text, max_width=None):
        calls.append(max_width)
        if len(calls) == 1:
            return [{"kind": "overlap", "ids": ["1", "2"], "message": "fake overlap"}]
        return real(text, max_width=max_width)

    monkeypatch.setattr(figure_draw.figure_lint, "lint_cdxml", flaky)

    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"))

    assert len(calls) == 2
    assert report["lint"]["relayout"]["changed"]
    assert report["lint"]["relayout"]["first_issues"][0]["message"] == "fake overlap"
    assert report["lint"]["issues"] == []
    assert report["ok"] is True


def test_a_width_that_cannot_be_met_is_judged_against_the_requested_budget(tmp_path):
    # One reaction cannot wrap: the relayout narrows the layout budget, but the
    # report must keep measuring against what the user asked for.
    report = draw_figure(_brief(ASPIRIN, max_width=250), output_path=str(tmp_path / "out.cdxml"))

    assert report["checks_passed"] is False
    assert report["lint"]["relayout"]["changed"]
    remaining = [i for i in report["lint"]["issues"] if i["kind"] == "too_wide"]
    assert remaining and remaining[0]["budget"] == 250
    assert report["lint"]["max_width"] == 250


def test_a_long_condition_line_is_broken_at_its_commas_to_fit(tmp_path):
    line = "N2H4·H2O, KOH, diethylene glycol, 200 °C, 6 h, then aqueous workup"
    brief = _brief(ASPIRIN)
    brief["steps"][0]["above"] = [line]
    report = draw_figure(brief, output_path=str(tmp_path / "out.cdxml"))

    assert [i for i in report["lint"]["issues"] if i["kind"] == "too_wide"] == []
    assert any("line" in change for change in report["lint"]["relayout"]["changed"])
    drawn = " ".join(" ".join("".join(t.itertext()).split()) for t in _cdxml(report).iter("t"))
    # Every part of the conditions is still drawn, in order; only the line breaks changed.
    parts = [part.strip() for part in line.split(",")]
    positions = [drawn.find(part) for part in parts]
    assert -1 not in positions and positions == sorted(positions), (parts, drawn)


def test_remaining_issues_after_the_relayout_are_reported_not_hidden(tmp_path, monkeypatch):
    issue = {"kind": "overlap", "ids": ["1", "2"], "message": "still overlapping"}
    monkeypatch.setattr(figure_draw.figure_lint, "lint_cdxml", lambda text, max_width=None: [issue])

    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"))

    assert report["ok"] is True
    assert report["lint"]["issues"] == [issue]
    assert any("still overlapping" in w for w in report["warnings"])


def test_the_readback_catches_a_missing_structure(tmp_path, monkeypatch):
    real = figure_draw._drawn_inventory

    def lossy(path):
        inventory, problems = real(path)
        inventory.pop(next(iter(inventory)))
        return inventory, problems

    monkeypatch.setattr(figure_draw, "_drawn_inventory", lossy)

    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"))

    assert report["readback"]["status"] == "mismatch"
    assert report["readback"]["missing"]


def test_an_existing_output_is_never_overwritten(tmp_path):
    target = tmp_path / "out.cdxml"
    target.write_text("keep me", encoding="utf-8")

    report = draw_figure(ASPIRIN, output_path=str(target))

    assert report["ok"] is False
    assert target.read_text(encoding="utf-8") == "keep me"


def test_without_a_path_a_fresh_file_is_made_in_the_temp_directory(tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))

    first = draw_figure(ASPIRIN)
    second = draw_figure(ASPIRIN)

    assert first["ok"] and second["ok"]
    assert first["output_path"].endswith(".cdxml")
    assert first["output_path"] != second["output_path"]


def test_native_rendering_is_reported_as_not_run_unless_it_happened(tmp_path):
    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"))

    assert report["native"]["status"] == "not_run"
    assert "png_path" not in report["native"]


def test_native_rendering_failure_is_not_a_pass(tmp_path, monkeypatch):
    def unavailable(cdxml_path, png_path):
        raise RuntimeError("ChemDraw is not installed")

    monkeypatch.setattr(figure_draw, "_render_png", unavailable)

    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"), render=True)

    assert report["ok"] is True
    assert report["native"]["status"] == "not_run"
    assert "not installed" in report["native"]["reason"]


def test_native_rendering_success_returns_the_png_path(tmp_path, monkeypatch):
    def fake(cdxml_path, png_path):
        with open(png_path, "wb") as handle:
            handle.write(b"\x89PNG")
        return png_path

    monkeypatch.setattr(figure_draw, "_render_png", fake)

    report = draw_figure(ASPIRIN, output_path=str(tmp_path / "out.cdxml"), render=True)

    assert report["native"]["status"] == "rendered"
    assert report["native"]["png_path"].endswith(".png")


def test_the_tool_is_registered():
    from cdxml_toolkit.mcp_runtime.tool_registry import build_registry

    assert "draw_figure" in build_registry()


def test_kind_molecule_draws_and_reads_back_a_single_molecule(tmp_path):
    brief = {
        "kind": "molecule",
        "title": "Aspirin",
        "species": [
            {
                "name": "aspirin",
                "label": "1",
                "caption": "analgesic",
                "box": {"rounded": True},
            }
        ],
    }

    report = draw_figure(brief, output_path=str(tmp_path / "aspirin.cdxml"))

    assert report["ok"] is True
    assert report["kind"] == "molecule"
    assert report["layout"] == "molecule"
    assert report["checks_passed"] is True
    assert report["readback"]["status"] == "matched"
    assert report["readback"]["fragment_roundtrip"] == "preserved"
    assert report["species"][0]["id"] == "s1"
    root = _cdxml(report)
    text = " ".join("".join(t.itertext()) for t in root.iter("t"))
    assert "Aspirin" in text and "analgesic" in text and "1" in text


def test_kind_molecule_packs_a_grid_with_columns_and_house_style(tmp_path):
    brief = {
        "kind": "molecule",
        "columns": 2,
        "style": "nature",
        "species": [
            {"id": "m1", "smiles": "COc1ccccc1", "label": "1a", "abbreviate": ["OMe"]},
            {"id": "m2", "smiles": "c1ccccc1C(F)(F)F", "label": "1b"},
            {"id": "m3", "smiles": "CC(=O)Oc1ccccc1C(=O)O", "label": "1c"},
        ],
    }

    report = draw_figure(brief, output_path=str(tmp_path / "panel.cdxml"))

    assert report["ok"] is True
    assert report["layout"] == "grid"
    assert report["checks_passed"] is True
    assert report["style"]["preset"] == "nature"
    assert len(report["species"]) == 3
    root = _cdxml(report)
    assert root.get("BondLength") == "10.8"


@pytest.mark.parametrize(
    "bad_brief, fragment",
    [
        ({"kind": "molecule", "species": []}, "species"),
        ({"kind": "molecule", "columns": 0, "species": [{"smiles": "C"}]}, "columns"),
        ({"kind": "molecule", "numbering": "bogus", "species": [{"smiles": "C"}]}, "numbering"),
        ({"kind": "molecule", "properties": ["bogus"], "species": [{"smiles": "C"}]}, "properties"),
        ({"kind": "molecule", "species": [{"id": " ", "smiles": "C"}]}, "id"),
    ],
)
def test_kind_molecule_rejects_invalid_briefs(tmp_path, bad_brief, fragment):
    report = draw_figure(bad_brief, output_path=str(tmp_path / "bad.cdxml"))

    assert report["ok"] is False
    assert fragment in " ".join(report["errors"])
    assert not (tmp_path / "bad.cdxml").exists()


def test_kind_molecule_numbering_and_properties(tmp_path):
    brief = {
        "kind": "molecule",
        "columns": 2,
        "numbering": "roman",
        "properties": True,
        "species": [
            {"smiles": "CCO"},
            {"smiles": "c1ccccc1", "caption": "solvent"},
            {"smiles": "CC(=O)O", "label": "AcOH"},
        ],
    }

    report = draw_figure(brief, output_path=str(tmp_path / "numbered.cdxml"))

    assert report["ok"] is True
    assert report["checks_passed"] is True
    assert [sp["label"] for sp in report["species"]] == ["I", "II", "AcOH"]
    assert "numbering=roman" in report["style"]["applied"]
    assert "properties=formula,mw" in report["style"]["applied"]
    text = " ".join("".join(t.itertext()) for t in _cdxml(report).iter("t"))
    assert "C2H6O, MW 46.07" in text
    assert "solvent" in text and "C6H6" not in text
    assert "C2H4O2, MW 60.05" in text


def test_kind_molecule_applies_structure_panel_house_conventions(tmp_path):
    brief = {
        "kind": "structure_panel",
        "style": "sarpong_group",
        "columns": 3,
        "species": [
            {"smiles": "c1ccccc1O"},
            {"smiles": "COc1ccccc1"},
            {"smiles": "CC(=O)Oc1ccccc1C(=O)O"},
        ],
    }

    report = draw_figure(brief, output_path=str(tmp_path / "sarpong.cdxml"))

    assert report["ok"] is True
    assert report["checks_passed"] is True
    assert [sp["label"] for sp in report["species"]] == ["1", "2", "3"]
    applied = report["style"]["applied"]
    assert "structure_panel.intermediate_label_style=bold_number" in applied
    assert "structure_panel.highlight_fill=#CCCCCC" in applied
    assert "structure_panel.variation_color=#800000" in applied


def test_kind_molecule_avoids_spurious_structure_panel_skipped_note_for_scheme_cards(tmp_path):
    report = draw_figure(
        {"kind": "molecule", "style": "acs_jacs", "species": [{"smiles": "c1ccccc1"}]},
        output_path=str(tmp_path / "mol.cdxml"),
    )

    assert report["ok"] is True
    assert all("describes no structure_panel figures" not in item for item in report["style"]["skipped"])


def test_an_unknown_key_names_the_kind_and_the_accepted_keys(tmp_path):
    report = draw_figure(_brief(ASPIRIN, row_align="center"), output_path=str(tmp_path / "f"))

    assert report["ok"] is False
    message = " ".join(report["errors"])
    assert "Unknown brief keys for kind 'scheme': ['row_align']" in message
    assert "accepted keys:" in message and "'species'" in message


@pytest.mark.parametrize("extra, fragments", [
    ({"conditions": "rt"}, ["unknown keys ['conditions']", "'above' or 'below'", "'ts_bracket'"]),
    ({"yeild": "85%"}, ["'yeild' as 'yield'"]),
    ({"yields": "85%"}, ["'yields' as 'yield'"]),
    ({"ts_bracket": "zzz"}, ["ts_bracket names 'zzz'"]),
    ({"ts_bracket": True}, ["species id"]),
])
def test_a_step_key_that_is_not_drawn_is_refused(tmp_path, extra, fragments):
    brief = _brief(ASPIRIN)
    brief["steps"][0].update(extra)
    report = draw_figure(brief, output_path=str(tmp_path / "f.cdxml"))
    assert report["ok"] is False
    assert all(text in " ".join(report["errors"]) for text in fragments), report["errors"]


def test_a_layout_name_is_checked_and_a_misfit_is_noted(tmp_path):
    report = draw_figure(_brief(ASPIRIN, layout="foo"), output_path=str(tmp_path / "f.cdxml"))
    assert report["ok"] is False and "'convergent'" in report["errors"][0]
    report = draw_figure(_brief(ASPIRIN, layout="divergent", cleanup_reaction=False),
                         output_path=str(tmp_path / "g.cdxml"))
    assert report["ok"] and any("'divergent' does not fit" in note for note in report["notes"])


@pytest.mark.parametrize("decoration, message", [
    ({"ring_fills": [{"ring_index": 7}]}, "rings 0 to 0"),
    ({"ring_fills": [{"atoms": [0, 1]}]}, "three or more"),
    ({"atom_halos": [{"atoms": [66]}]}, "numbered 0 to 9"),
    ({"atom_halos": [{"atom": 1, "colour": "#FFFFFF"}]}, "'colour' as 'color'"),
    ({"atom_halos": [{"atoms": [1], "color": "teal"}]}, "pastel_blue"),
    ({"ts_bracket": {"sign": 1}}, "superscript"),
])
@pytest.mark.parametrize("kind", ["scheme", "molecule"])
def test_a_decoration_that_cannot_be_placed_is_refused(tmp_path, decoration, message, kind):
    brief = _brief(ASPIRIN)
    if kind == "molecule":
        brief = {"kind": "molecule", "species": brief["species"]}
    brief["species"][0].update(decoration)
    report = draw_figure(brief, output_path=str(tmp_path / "f.cdxml"))
    assert report["ok"] is False and message in " ".join(report["errors"]), report


@pytest.mark.parametrize("line, flagged", [
    ("[Na+], [BH4-], CO", True), ("O=C(Cl)c1ccccc1, Et3N", True), ("CC(=O)[O-]", True),
    ("NaBH4, MeOH, 0 C to rt", False), ("[Ir(cod)Cl]2, [BMIM][PF6]", False), ("CH2=CH2, H+, n = 2", False),
])
def test_smiles_printed_as_a_condition_fail_the_checks(tmp_path, line, flagged):
    brief = _brief(ASPIRIN, cleanup_reaction=False)
    brief["steps"][0]["above"] = [line]
    report = draw_figure(brief, output_path=str(tmp_path / "f.cdxml"))
    assert report["ok"]
    assert any("print SMILES as text" in w for w in report["warnings"]) is flagged
    assert report["checks_passed"] is not flagged


# --- the ACS Document 1996 layout (issue 97) ----------------------------------

ACS_BOND = 14.4


def _acs_case(above=(), below=(), **changes):
    brief = _brief(ASPIRIN, **changes)
    brief["steps"][0].update(above=list(above), below=list(below))
    return brief


def _page_text(root):
    """Text of the page (not atom labels) -> (x, baseline), one entry per <t>."""
    out = {}
    for t in root.find("page").findall("t"):
        text = "".join(s.text or "" for s in t.iter("s"))
        out[text] = tuple(float(v) for v in t.get("p").split()[:2])
    return out


def _arrow_ends(root):
    return [tuple(float(a.get(end).split()[0]) for end in ("Tail3D", "Head3D")) for a in root.iter("arrow")]


def _ring_tilts(root):
    """For each fragment with a benzene ring: degrees its ring bonds are off a multiple of 60 + 30."""
    tilts = []
    for fragment in root.find("page").findall("fragment"):
        nodes = {n.get("id"): tuple(float(v) for v in n.get("p").split()) for n in fragment.findall("n")}
        bonds = [(b.get("B"), b.get("E")) for b in fragment.findall("b")]
        neighbours = {}
        for a, b in bonds:
            neighbours.setdefault(a, set()).add(b)
            neighbours.setdefault(b, set()).add(a)
        for a, b in bonds:
            # A ring bond: its ends stay connected without it.
            seen, todo = {a}, [a]
            while todo:
                here = todo.pop()
                for there in neighbours[here] - seen:
                    if {here, there} != {a, b}:
                        seen.add(there)
                        todo.append(there)
            if b not in seen:
                continue
            (x1, y1), (x2, y2) = nodes[a], nodes[b]
            angle = math.degrees(math.atan2(y2 - y1, x2 - x1)) % 60.0
            tilts.append(abs(angle - 30.0))
    return tilts


@pytest.mark.parametrize("above", [[], ["rt"]])
def test_acs_arrow_with_little_text_is_two_and_a_half_bonds(tmp_path, above):
    root = _cdxml(draw_figure(_acs_case(above), str(tmp_path / "f.cdxml")))
    ((tail, head),) = _arrow_ends(root)
    assert head - tail == pytest.approx(2.5 * ACS_BOND, abs=0.05)


def test_acs_arrow_leaves_a_bond_length_at_each_end_of_its_centred_widest_line(tmp_path):
    from cdxml_toolkit.cdxml_utils import text_line_widths

    root = _cdxml(draw_figure(_acs_case(["H2SO4 (cat.)"], ["rt, 2 h"]), str(tmp_path / "f.cdxml")))
    ((tail, head),) = _arrow_ends(root)
    conditions = [t for t in root.find("page").findall("t")
                  if "".join(s.text or "" for s in t.iter("s")) in ("H2SO4 (cat.)", "rt, 2 h")]
    assert len(conditions) == 2
    widest = max(w for t in conditions for w in text_line_widths(t))
    assert head - tail == pytest.approx(widest + 2 * ACS_BOND, abs=0.05)
    assert head - tail > 5.0 * ACS_BOND  # longer than the fixed arrow it replaces
    for t in conditions:
        assert float(t.get("p").split()[0]) == pytest.approx((tail + head) / 2, abs=0.05)


def test_acs_arrow_allows_for_wide_capitals(tmp_path):
    """Both lines have 11 characters, but capitals are wider than the old per-character average."""
    lengths = []
    for name, line in (("wide", "MeOH, HMDSO"), ("narrow", "tiglic film")):
        root = _cdxml(draw_figure(_acs_case([line]), str(tmp_path / f"{name}.cdxml")))
        ((tail, head),) = _arrow_ends(root)
        lengths.append(head - tail)
    assert lengths[0] > lengths[1] + ACS_BOND


def test_acs_structures_are_straight_on_both_sides(tmp_path):
    root = _cdxml(draw_figure(_acs_case(["rt"]), str(tmp_path / "f.cdxml")))
    tilts = _ring_tilts(root)
    assert len(tilts) == 12  # salicylic acid and aspirin
    assert max(tilts) < 1.0


@pytest.mark.parametrize("label", ["2", None])
def test_acs_yield_is_under_the_product_and_reads_back(tmp_path, label):
    from cdxml_toolkit.perception.scheme_reader import read_scheme

    brief = _acs_case(["H2SO4 (cat.)"], ["rt, 2 h"])
    brief["species"][2]["label"] = label
    report = draw_figure(brief, str(tmp_path / "f.cdxml"))
    root = _cdxml(report)
    text = _page_text(root)
    product = root.find("page").findall("fragment")[-1]
    xs, ys = zip(*(tuple(float(v) for v in n.get("p").split()) for n in product.findall("n")))
    x, y = text["85%"]
    assert min(xs) < x < max(xs) and y > max(ys)
    if label:
        assert text[label][0] == pytest.approx(x)
        assert 10 < y - text[label][1] < 14
    assert "rt, 2 h" in text  # the yield is no longer a line of the conditions
    assert not report["lint"]["issues"]
    (step,) = read_scheme(report["output_path"], use_network=False).steps
    assert step.yield_text == "85%"
    assert step.condition_text_raw == ["rt, 2 h"]


@pytest.mark.parametrize("source, width, arrows", [(ROUTE, 300, 4), (CONVERGENT, 504, 3), (DIVERGENT, 504, 2)])
def test_acs_yields_in_every_route_layout(tmp_path, source, width, arrows):
    from cdxml_toolkit.perception.scheme_reader import read_scheme

    brief = _brief(source, max_width=width)
    for number, step in enumerate(brief["steps"], 1):
        step["yield"] = f"{80 + number}%"
    report = draw_figure(brief, str(tmp_path / "f.cdxml"))
    assert report["lint"]["issues"] == [] and report["lint"]["relayout"] is None
    assert report["readback"]["status"] == "matched"
    text = _page_text(_cdxml(report))
    labels = {sp["id"]: sp["label"] for sp in brief["species"]}
    for step in brief["steps"]:
        assert step["yield"] in text
    steps = read_scheme(report["output_path"], use_network=False).steps
    assert len(steps) == arrows
    assert sorted(s.yield_text for s in steps) == sorted(s["yield"] for s in brief["steps"])
    assert set(labels.values()) <= set(text)


def test_a_wide_acs_yield_keeps_clear_of_the_next_arrow(tmp_path):
    brief = {
        "species": [{"id": "A", "smiles": "CCO"}, {"id": "B", "smiles": "CC=O"}, {"id": "C", "smiles": "CC(=O)O"}],
        "steps": [
            {"substrates": ["A"], "products": ["B"], "above": ["PCC"], "below": ["CH2Cl2, rt", "then filter"],
             "yield": "92% (two steps, gram scale)"},
            {"substrates": ["B"], "products": ["C"], "above": ["NaClO2"], "below": ["tBuOH/H2O", "0 °C to rt"]},
        ],
    }
    report = draw_figure(brief, str(tmp_path / "f.cdxml"))
    assert report["lint"]["issues"] == [] and report["lint"]["relayout"] is None


def test_a_species_frame_holds_the_yield_and_caption(tmp_path):
    brief = _acs_case(["rt"])
    brief["species"][2].update(box=True, caption="white solid")
    root = _cdxml(draw_figure(brief, str(tmp_path / "f.cdxml")))
    (frame,) = [g for g in root.iter("graphic") if g.get("GraphicType") == "Rectangle"]
    x1, y1, x2, y2 = (float(v) for v in frame.get("BoundingBox").split())
    under = [t for t in root.find("page").findall("t")
             if "".join(s.text or "" for s in t.iter("s")) in ("2", "85%", "white solid")]
    assert len(under) == 3
    for t in under:
        a1, b1, a2, b2 = (float(v) for v in t.get("BoundingBox").split())
        assert x1 < a1 and y1 < b1 and a2 < x2 and b2 < y2


@pytest.mark.parametrize("style", ["acs1996", "wiley"])
def test_wedges_and_hashes_survive_the_layout(tmp_path, style):
    """Opposite enantiomers on a ring system whose template and straightening move every atom."""
    from rdkit import Chem

    species = [
        {"id": "K", "smiles": "O=C1C[C@@H]2CC[C@H]1C2", "label": "1"},
        {"id": "L", "smiles": "O[C@H]1C[C@@H]2CC[C@H]1C2", "label": "2"},
        {"id": "M", "smiles": "CC(=O)O[C@H]1C[C@@H]2CC[C@H]1C2", "label": "3"},
        {"id": "N", "smiles": "C[C@H](N)C(=O)O", "label": "4"},
        {"id": "P", "smiles": "C[C@H](NC(C)=O)C(=O)O", "label": "5"},
    ]
    for name, steps in (
        ("ring", [{"substrates": ["K"], "products": ["L"]}, {"substrates": ["L"], "products": ["M"]}]),
        ("chain", [{"substrates": ["N"], "products": ["P"], "above": ["Ac2O"]}]),
    ):
        used = {i for step in steps for side in ("substrates", "products") for i in step[side]}
        brief = {"species": [sp for sp in species if sp["id"] in used], "steps": steps, "style": style}
        report = draw_figure(brief, str(tmp_path / f"{name}.cdxml"))
        assert report["ok"], report
        assert report["readback"]["status"] == "matched"
        assert report["readback"]["fragment_roundtrip"] == "preserved"
        displays = [b.get("Display") for b in _cdxml(report).iter("b") if b.get("Display")]
        assert displays and all("Wedge" in d for d in displays)
        drawn = {Chem.MolToSmiles(m) for m in Chem.MolsFromCDXMLFile(report["output_path"])}
        assert {Chem.CanonSmiles(sp["smiles"]) for sp in brief["species"]} <= drawn


def test_other_presets_keep_their_layout(tmp_path):
    """Arrow, orientation and yield place belong to the ACS layout only."""
    report = draw_figure(_acs_case(["rt"], style="wiley"), str(tmp_path / "f.cdxml"))
    root = _cdxml(report)
    ((tail, head),) = _arrow_ends(root)
    assert head - tail == pytest.approx(5.0 * report["style"]["bond_length"], rel=0.01)
    assert max(_ring_tilts(root)) > 5.0
    assert tail < _page_text(root)["85%"][0] < head


def test_the_preset_and_acs_figures_do_not_share_cached_coordinates(tmp_path):
    tilts = []
    for n, style in enumerate(("acs1996", "wiley", "acs1996")):
        tilts.append(max(_ring_tilts(_cdxml(
            draw_figure(_acs_case(["rt"], style=style), str(tmp_path / f"{n}.cdxml"))))))
    assert tilts[0] < 1.0 < 5.0 < tilts[1] and tilts[2] == pytest.approx(tilts[0])


def test_a_catalytic_cycle_keeps_its_yield_by_the_arrow(tmp_path):
    brief = {
        "species": [{"id": "A", "smiles": "CCO"}, {"id": "B", "smiles": "CC=O"}, {"id": "C", "smiles": "CC(=O)O"}],
        "steps": [
            {"substrates": ["A"], "products": ["B"], "above": ["[O]"], "yield": "90%"},
            {"substrates": ["B"], "products": ["C"]},
            {"substrates": ["C"], "products": ["A"]},
        ],
    }
    report = draw_figure(brief, str(tmp_path / "f.cdxml"))
    assert report["layout"] == "catalytic-cycle"
    assert "(90%)" in _page_text(_cdxml(report))


@pytest.mark.parametrize('kind', ['molecule', 'scheme'])
def test_secondary_name_match_is_visible_in_the_saved_figure_report(tmp_path, monkeypatch, kind):
    from cdxml_toolkit.naming import mol_builder
    monkeypatch.setattr(mol_builder, 'resolve_compound', lambda *args, **kwargs: {
        'ok': True, 'smiles': 'CC(O)F', 'source': 'reagent_db',
        'source_tier': 'secondary', 'confidence': 'low', 'unspecified_stereocentres': 1,
    })
    brief = {'kind': kind, 'species': [{'id': 'A', 'name': 'candidate from secondary table'}]}
    if kind == 'scheme':
        brief['species'].append({'id': 'B', 'smiles': 'CCO'})
        brief['steps'] = [{'substrates': ['A'], 'products': ['B']}]
    report = figure_draw.draw_figure(brief, str(tmp_path / 'drawing.cdxml'))
    assert report['ok'] and not report['checks_passed']
    assert report['species'][0]['resolution']['confidence'] == 'low'
    assert report['species'][0]['resolution']['unspecified_stereocentres'] == 1
    assert any('candidate from secondary table' in w and 'verify' in w.lower() for w in report['warnings'])


@pytest.mark.parametrize("kind", ["molecule", "scheme"])
def test_open_geometry_is_drawn_and_noted(tmp_path, kind):
    brief = {"kind": kind, "species": [{"id": "a", "smiles": "O=CC=Cc1ccccc1"}, {"id": "b", "smiles": "OC/C=C/c1ccccc1"}]}
    if kind == "scheme":
        brief["steps"] = [{"substrates": ["a"], "products": ["b"], "above": ["NaBH4"]}]
    report = draw_figure(brief, output_path=str(tmp_path / "out.cdxml"))
    assert report["ok"] and report["checks_passed"], report
    assert [n[:10] for n in report["notes"] if "is not specified" in n] == ["Species a:"]


@pytest.mark.parametrize("before, after", [("C/C=C/CO", "C/C=C\\CO"), ("COC(=O)/C=C\\C(=O)OC", "COC(=O)/C=C/C(=O)OC"),
                                           ("c1ccccc1/C=C/c1ccccc1", "c1ccccc1/C=C\\c1ccccc1")])
def test_isomers_of_a_double_bond_can_stand_side_by_side(tmp_path, before, after):
    report = draw_figure({"species": [{"id": "a", "smiles": before}, {"id": "b", "smiles": after}],
                          "steps": [{"substrates": ["a"], "products": ["b"], "above": ["hv"]}]},
                         output_path=str(tmp_path / "out.cdxml"))
    assert report["ok"] and report["checks_passed"], report


def test_an_allene_drawn_without_its_wedge_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr("cdxml_toolkit.ligand_stereo.wedges_for", lambda *args, **kwargs: {})
    report = draw_figure({"kind": "molecule", "species": [{"id": "a", "smiles": "OC(=O)C=[C@@]=CCl"}]},
                         output_path=str(tmp_path / "out.cdxml"))
    assert not report["ok"]
    assert "stereochemistry" in report["errors"][0]


@pytest.mark.parametrize("above, counted", [
    (["Boc2O (1.1 equiv), 1,4-dioxane, rt"], ["Boc2O"]),
    (["Boc2O, Et3N (2 equiv)", "CH2Cl2, 0 \u00b0C, 2-4 h"], ["Boc2O"]),
    (["1,4-dioxane, 80 \u00b0C"], []),  # C4H8O2 is only a part of the Boc group
])
def test_a_reagent_with_its_amount_counts_in_the_balance(tmp_path, above, counted):
    report = figure_draw.draw_figure(
        {"species": [{"id": "a", "smiles": "NCc1ccccc1"}, {"id": "b", "smiles": "CC(C)(C)OC(=O)NCc1ccccc1"}],
         "steps": [{"substrates": ["a"], "products": ["b"], "above": above}]}, str(tmp_path / "boc.cdxml"))
    assert report["steps"][0]["arrow_reagents_counted"] == counted
    assert any("no drawn reactant supplies" in w for w in report["warnings"]) == (not counted)
