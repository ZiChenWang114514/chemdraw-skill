"""Exercise native cleanup at the public drawing entry point without a desktop."""
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime import figure_draw, reaction_cleanup


def brief():
    return {"species": [{"id": "a", "smiles": "CCO"}, {"id": "b", "smiles": "CC=O"}],
            "steps": [{"substrates": ["a"], "products": ["b"], "above": ["EtOH"],
                       "below": ["25 \u00b0C"], "yield": "80%"}]}


def test_initial_drawing_records_conditions_as_plain_text_on_reopen(tmp_path):
    target = tmp_path / "scheme.cdxml"
    figure_draw.draw_figure(dict(brief(), cleanup_reaction=False), str(target))
    root = ET.parse(target)
    step = root.find(".//step")
    solvent = root.find(f".//t[@id='{step.get('ReactionStepObjectsAboveArrow')}']")
    assert solvent.get("InterpretChemically") == "no"
    assert all(t.get("InterpretChemically") is None for t in root.findall(".//n/t"))


def test_default_publishes_only_the_verified_native_candidate(tmp_path, monkeypatch):
    inputs = []
    def clean(source, destination):
        assert source.is_file() and not destination.exists()
        inputs.append(source)
        root = ET.parse(source)
        root.getroot().set("Name", "Native test output")
        root.write(destination, encoding="utf-8")
        return {"backend": "test_native", "native_command_executed": True}

    monkeypatch.setattr(reaction_cleanup, "clean_reaction_native", clean)
    target = tmp_path / "scheme.cdxml"
    report = figure_draw.draw_figure(brief(), str(target))
    assert report["reaction_cleanup"]["status"] == "applied"
    assert ET.parse(target).getroot().get("Name") == "Native test output"
    assert report["readback"]["scheme"]["steps"][0]["conditions_status"] == "verified"
    assert len(inputs) == 1 and not inputs[0].exists()
    assert report["reaction_cleanup"]["validation"]["ok"]


def test_rejects_candidate_with_unverified_brief_yield(tmp_path, monkeypatch):
    original_readback = figure_draw._readback
    staged = []

    def clean(source, destination):
        staged.append(source.read_bytes())
        root = ET.parse(source)
        root.getroot().set("Name", "Candidate")
        root.write(destination, encoding="utf-8")
        return {"backend": "test_native", "native_command_executed": True}

    def readback(path, *args, **kwargs):
        report = original_readback(path, *args, **kwargs)
        if ET.parse(path).getroot().get("Name") == "Candidate":
            report["scheme"]["steps"][0]["yield"]["status"] = "unverified"
        return report

    monkeypatch.setattr(figure_draw, "_readback", readback)
    monkeypatch.setattr(reaction_cleanup, "clean_reaction_native", clean)
    target = tmp_path / "scheme.cdxml"
    report = figure_draw.draw_figure(brief(), str(target))
    assert report["reaction_cleanup"]["status"] == "rejected"
    assert target.read_bytes() == staged[0]
    assert report["readback"]["scheme"]["steps"][0]["yield"]["status"] == "verified"


@pytest.mark.parametrize("command_failed", [False, True])
def test_mac_reaction_preview_uses_private_chemdraw_even_after_fallback(tmp_path, monkeypatch, command_failed):
    from cdxml_toolkit.chemdraw import mac_automation

    def clean(source, destination):
        if command_failed:
            raise RuntimeError("isolated command failed")
        destination.write_bytes(source.read_bytes())
        return {"backend": "ChemDraw for macOS", "native_command_executed": True}

    def export(source, destination):
        assert source == tmp_path / "scheme.cdxml"
        destination.write_bytes(b"test preview")

    monkeypatch.setattr(reaction_cleanup, "clean_reaction_native", clean)
    monkeypatch.setattr(mac_automation, "is_macos", lambda: True)
    monkeypatch.setattr(mac_automation, "find_application", lambda: tmp_path / "ChemDraw.app")
    monkeypatch.setattr(mac_automation, "export_isolated", export, raising=False)
    monkeypatch.setattr(figure_draw, "_render_png", lambda *args: pytest.fail("opened the shared renderer"))
    report = figure_draw.draw_figure(brief(), str(tmp_path / "scheme.cdxml"), render=True)
    assert report["native"]["status"] == "rendered"
    assert (tmp_path / "scheme.png").read_bytes() == b"test preview"


@pytest.mark.parametrize("native_result,expected", [("corrupt", "rejected"), ("different_stereo", "rejected"),
                                                   ("exception", "failed")])
def test_failure_delivers_the_original_bytes(tmp_path, monkeypatch, native_result, expected):
    received = []
    def clean(source, destination):
        received.append(source.read_bytes())
        if native_result == "exception":
            # A failing automation must not be able to damage the original staged drawing.
            source.write_bytes(b"partial")
            raise RuntimeError("menu command failed")
        if native_result == "corrupt":
            destination.write_bytes(b"partial")
        else:
            root = ET.parse(source)
            wedge = next(b for b in root.iter("b") if "Wedge" in b.get("Display", ""))
            wedge.set("Display", "WedgeBegin" if "Hash" in wedge.get("Display") else "WedgedHashBegin")
            root.write(destination, encoding="utf-8")
        return {"backend": "test_native", "native_command_executed": True}
    monkeypatch.setattr(reaction_cleanup, "clean_reaction_native", clean)
    spec = brief()
    spec["species"][0]["smiles"] = "C[C@H](O)F"
    target = tmp_path / "scheme.cdxml"
    report = figure_draw.draw_figure(spec, str(target))
    assert report["ok"]
    assert report["reaction_cleanup"]["status"] == expected
    assert report["reaction_cleanup"]["reason"]
    assert target.read_bytes() == received[0]
    assert [p.name for p in tmp_path.iterdir()] == [target.name]


@pytest.mark.parametrize("case", ["disabled", "two_steps", "reversible", "specified_orientation", "atom_pairs"])
def test_layouts_that_must_be_preserved_do_not_start_chemdraw(tmp_path, monkeypatch, case):
    monkeypatch.setattr(reaction_cleanup, "clean_reaction_native", lambda *args: pytest.fail("unexpected cleanup"))
    spec = brief()
    if case == "disabled":
        spec["cleanup_reaction"] = False
    elif case == "two_steps":
        spec["species"].append({"id": "c", "smiles": "CC(=O)O"})
        spec["steps"].append({"substrates": ["b"], "products": ["c"]})
    elif case == "reversible":
        spec["steps"][0]["arrow"] = "reversible"
    elif case == "atom_pairs":
        spec["species"][0]["smiles"] = "[CH3:3][CH2:9][OH:2]"
        spec["species"][1]["smiles"] = "[CH3:9][O:2][CH3:3]"
    else:
        spec["species"][0]["orientation"] = "rotate_180"
    report = figure_draw.draw_figure(spec, str(tmp_path / "scheme.cdxml"))
    assert report["reaction_cleanup"]["status"] == "skipped"
    assert report["ok"]
    if case == "atom_pairs":
        step = ET.parse(report["output_path"]).find(".//step")
        assert len(step.get("ReactionStepAtomMap").split()) == 6
