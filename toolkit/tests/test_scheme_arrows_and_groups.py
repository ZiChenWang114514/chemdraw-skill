"""parse_scheme and parse_reaction read the same arrows, sides and labels."""

import json
import urllib.request
import xml.etree.ElementTree as ET

import pytest

pytest.importorskip("rdkit")

from cdxml_toolkit.cdxml_utils import arrow_style, page_objects  # noqa: E402
from cdxml_toolkit.mcp_runtime import official_overrides  # noqa: E402
from cdxml_toolkit.perception.reaction_parser import (  # noqa: E402
    MultiStepSchemeError, parse_reaction)
from cdxml_toolkit.perception.scheme_reader import read_scheme  # noqa: E402
from cdxml_toolkit.render.parser import parse_yaml  # noqa: E402
from cdxml_toolkit.render.renderer import _build_arrow, _IDGen, render  # noqa: E402
from cdxml_toolkit.render.schema import VALID_ARROW_STYLES  # noqa: E402

def _molecule(first_id, x, y, order=1, bond=""):
    """C-C-O with the last bond of the given order."""
    a, b, c = first_id + 1, first_id + 2, first_id + 3
    return (f'<fragment id="{first_id}" BoundingBox="{x} {y} {x + 25} {y + 8}">'
            f'<n id="{a}" p="{x} {y + 8}"/><n id="{b}" p="{x + 12} {y}"/>'
            f'<n id="{c}" p="{x + 25} {y + 8}" Element="8"/>'
            f'<b id="{c + 1}" B="{a}" E="{b}" {bond}/>'
            f'<b id="{c + 2}" B="{b}" E="{c}" Order="{order}"/></fragment>')


def _text(eid, x, y, text):
    return (f'<t id="{eid}" p="{x} {y}" BoundingBox="{x} {y - 8} {x + 6 * len(text)} {y + 2}">'
            f'<s size="10">{text}</s></t>')


def _arrow(eid, tail, head, extra=""):
    return (f'<arrow id="{eid}" ArrowheadHead="Full" ArrowheadType="Solid" {extra} '
            f'Tail3D="{tail[0]} {tail[1]} 0" Head3D="{head[0]} {head[1]} 0"/>')


def _file(tmp_path, *objects, grouped=False):
    body = "".join(objects)
    if grouped:
        body = f'<group id="900">{body}</group>'
    path = tmp_path / "scheme.cdxml"
    path.write_text(f'<CDXML><page id="1">{body}</page></CDXML>', encoding="utf-8")
    return str(path)


def _oxidation(tmp_path, above="PCC", leftwards=False, grouped=False):
    start, end = (200, 20) if leftwards else (20, 200)
    return _file(
        tmp_path, _molecule(100, start, 100), _molecule(200, end, 100, 2),
        _arrow(300, (180, 104) if leftwards else (70, 104),
               (70, 104) if leftwards else (180, 104)),
        _text(400, 100, 98, above), grouped=grouped)


@pytest.mark.parametrize("style", sorted(VALID_ARROW_STYLES))
def test_every_drawn_arrow_style_is_read_back(style):
    kind = style if style in ("reversible", "resonance", "retrosynthetic") else None
    xml, _ = _build_arrow(0, 0, 50, 0, _IDGen(), dashed=style == "dashed",
                          nogo=style == "failed", kind=kind)
    assert arrow_style(ET.fromstring(xml)) == style


@pytest.mark.parametrize("attrs, style", [
    ('ArrowType="RetroSynthetic"', "retrosynthetic"), ('ArrowType="Equilibrium"', "reversible"),
    ('ArrowType="Resonance"', "resonance"), ('ArrowType="FullHead"', "solid"),
    ('LineType="Dashed"', "dashed"),
])
def test_old_graphic_arrows(attrs, style):
    assert arrow_style(ET.fromstring(f'<graphic GraphicType="Line" {attrs}/>')) == style


@pytest.mark.parametrize("leftwards", [False, True])
@pytest.mark.parametrize("grouped", [False, True])
def test_sides_follow_the_arrow_in_both_readers(tmp_path, leftwards, grouped):
    path = _oxidation(tmp_path, leftwards=leftwards, grouped=grouped)
    scheme = read_scheme(path)
    [step] = scheme.steps
    sides = [scheme.species[ids[0]].smiles for ids in (step.reactant_ids, step.product_ids)]
    assert sides == ["CCO", "CC=O"]
    left, right = parse_reaction(cdxml=path).reaction_smiles.split(">>")
    assert "CCO" in left.split(".") and right == "CC=O"


def test_nested_groups_are_opened_and_molecules_are_not():
    page = ET.fromstring('<page><group><group><fragment id="1"><n><fragment id="2"/></n>'
                         '</fragment></group><t id="3"/></group></page>')
    assert [el.get("id") for el in page_objects(page)] == ["1", "3"]


def test_step_that_names_a_group(tmp_path):
    path = _file(
        tmp_path, f'<group id="901">{_molecule(100, 20, 100)}{_text(110, 30, 125, "1a")}</group>',
        _molecule(200, 200, 100, 2), _arrow(300, (70, 104), (180, 104)),
        '<scheme id="500"><step id="501" ReactionStepReactants="901" '
        'ReactionStepProducts="200" ReactionStepArrows="300"/></scheme>')
    scheme = read_scheme(path)
    assert [scheme.species[i].smiles for i in scheme.steps[0].reactant_ids] == ["CCO"]


@pytest.mark.parametrize("label", ["1a", "B", "C", "I", "+", "85%", "rt", "2 h"])
def test_labels_yields_and_conditions_are_not_compounds(tmp_path, label):
    reaction = parse_reaction(cdxml=_oxidation(tmp_path, above=label))
    assert [s.smiles for s in reaction.species] == ["CCO", "CC=O"]


def test_compound_number_is_kept_as_the_label(tmp_path):
    path = _file(tmp_path, _molecule(100, 20, 100), _text(110, 28, 122, "1a"),
                 _molecule(200, 200, 100, 2), _arrow(300, (70, 104), (180, 104)))
    assert parse_reaction(cdxml=path).species[0].label == "1a"


def test_amount_stays_with_its_own_reagent(tmp_path):
    path = _oxidation(tmp_path, above="PCC (1.5 equiv), CH2Cl2")
    amounts = {s.name: s.csv_equiv for s in parse_reaction(cdxml=path).species}
    assert amounts["PCC"] == "1.5" and amounts["CH2Cl2"] is None


def test_scheme_of_two_steps_is_refused_by_parse_reaction(tmp_path):
    path = _file(tmp_path, _molecule(100, 20, 100), _arrow(300, (70, 104), (180, 104)),
                 _molecule(200, 200, 100, 2), _arrow(310, (250, 104), (360, 104)),
                 _molecule(210, 380, 100))
    with pytest.raises(MultiStepSchemeError, match="2 reaction steps.*parse_scheme"):
        parse_reaction(cdxml=path)


def test_structure_away_from_the_arrow_is_reported(tmp_path):
    path = _file(tmp_path, _molecule(100, 20, 100), _arrow(300, (70, 104), (180, 104)),
                 _molecule(200, 200, 100, 2),
                 '<scheme id="500"><step id="501" ReactionStepReactants="100" '
                 'ReactionStepProducts="200" ReactionStepArrows="300"/></scheme>',
                 _molecule(700, 20, 400))
    reaction = parse_reaction(cdxml=path)
    assert any("1 structure(s)" in w for w in reaction.warnings)
    assert reaction.reaction_smiles == "CCO>>CC=O"


def _drawn(tmp_path, style):
    scheme = parse_yaml(json.dumps({
        "structures": {"T": {"smiles": "CCO"}, "A": {"smiles": "CC=O"}},
        "steps": [{"substrates": ["T"], "products": ["A"], "arrow_style": style}]}))
    path = tmp_path / "drawn.cdxml"
    path.write_text(render(scheme), encoding="utf-8")
    return str(path)


def test_retrosynthesis_makes_the_target_the_product(tmp_path):
    path = _drawn(tmp_path, "retrosynthetic")
    scheme = read_scheme(path)
    assert scheme.steps[0].arrow_style == "retrosynthetic"
    assert "=>" in scheme.narrative and any("target" in w for w in scheme.warnings)
    reaction = parse_reaction(cdxml=path)
    assert reaction.reaction_smiles == "CC=O>>CCO"
    assert any("retrosynthetic" in w for w in reaction.warnings)


def test_resonance_forms_are_not_a_reaction(tmp_path):
    reaction = parse_reaction(cdxml=_drawn(tmp_path, "resonance"))
    assert not reaction.reaction_smiles
    assert any("resonance" in w for w in reaction.warnings)


def test_two_half_arrows_are_one_equilibrium(tmp_path):
    half = 'ArrowheadTail="None"'
    pair = [_arrow(300, (70, 102), (180, 102), half), _arrow(301, (180, 106), (70, 106), half)]
    path = _file(tmp_path, _molecule(100, 20, 100), _molecule(200, 200, 100, 2),
                 *(a.replace('ArrowheadHead="Full"', 'ArrowheadHead="HalfLeft"') for a in pair))
    [step] = read_scheme(path).steps
    assert step.arrow_style == "reversible"


@pytest.mark.parametrize("bond", ['Order="1.5"', 'Order="dative"', 'Display="WedgeBegin"'])
def test_bonds_the_redraw_form_cannot_hold(tmp_path, bond):
    path = _file(tmp_path, _molecule(100, 20, 100, bond=bond), _molecule(200, 200, 100, 2),
                 _arrow(300, (70, 104), (180, 104)))
    first, last = parse_reaction(cdxml=path).species
    assert first.original_geometry is None and first.smiles
    assert last.original_geometry


def test_any_element_keeps_its_symbol(tmp_path):
    path = _file(tmp_path, _molecule(100, 20, 100).replace('Element="8"', 'Element="50"'),
                 _molecule(200, 200, 100, 2), _arrow(300, (70, 104), (180, 104)))
    geometry = parse_reaction(cdxml=path).species[0].original_geometry
    assert [a["symbol"] for a in geometry["atoms"]] == ["C", "C", "Sn"]


@pytest.fixture
def pubchem(monkeypatch):
    calls = []

    def answer(request, *args, **kwargs):
        calls.append(getattr(request, "full_url", request))
        raise OSError("no network in tests")

    monkeypatch.setattr(urllib.request, "urlopen", answer)
    monkeypatch.delenv("CHEMDRAW_OFFLINE", raising=False)
    return calls


@pytest.mark.parametrize("tool, argument", [
    ("parse_scheme", "cdxml_path"), ("parse_reaction", "cdxml")])
def test_labels_go_to_pubchem_only_on_confirmation(tmp_path, pubchem, tool, argument):
    path = _oxidation(tmp_path, above="PROJECT-X-77")
    call = getattr(official_overrides, tool)
    result = call(**{argument: path}, output_path=str(tmp_path / "local.json"))
    assert result["ok"] and pubchem == []
    assert result["metadata"]["network_used"] is False
    assert result["metadata"]["unresolved_labels"] == ["PROJECT-X-77"]
    result = call(**{argument: path}, output_path=str(tmp_path / "asked.json"), confirm_pubchem=True)
    assert pubchem and result["metadata"]["pubchem_lookups"] == ["PROJECT-X-77"]
    json.dumps(result)
