"""Labels come from files that anyone may have made: a long one is read in little time or left out with a warning."""

import time

import pytest

pytest.importorskip("rdkit")

from cdxml_toolkit.mcp_runtime import figure_house  # noqa: E402
from cdxml_toolkit.perception import reaction_parser, scheme_reader  # noqa: E402
from cdxml_toolkit.resolve import name_check  # noqa: E402

LIMIT = 5.0  # seconds; each case takes well under one, and took from ten seconds to hours before


def _file(path, *labels):
    """Ethanol to acetaldehyde with ``labels`` over the arrow."""
    texts = "".join(f'<t id="{100 + i}" p="150 90" BoundingBox="140 80 200 92"><s font="3" size="10" face="0">{label}</s></t>'
                    for i, label in enumerate(labels))
    path.write_text(f'''<?xml version="1.0" encoding="UTF-8"?>
<CDXML BondLength="14.4"><page id="1" BoundingBox="0 0 540 720">
<fragment id="10" BoundingBox="60 92 86 108"><n id="11" p="60 100"/><n id="12" p="72 107"/>
<n id="13" p="84 100" Element="8" NumHydrogens="1"/><b id="14" B="11" E="12"/><b id="15" B="12" E="13"/></fragment>
<arrow id="20" BoundingBox="120 98 220 102" FillType="None" ArrowheadHead="Full" ArrowheadType="Solid"
 Head3D="220 100 0" Tail3D="120 100 0"/>
<fragment id="30" BoundingBox="240 92 266 108"><n id="31" p="240 100"/><n id="32" p="252 107"/>
<n id="33" p="264 100" Element="8"/><b id="34" B="31" E="32"/><b id="35" B="32" E="33" Order="2"/></fragment>
{texts}<scheme id="50"><step id="51" ReactionStepReactants="10" ReactionStepProducts="30" ReactionStepArrows="20"
 ReactionStepObjectsAboveArrow="{" ".join(str(100 + i) for i in range(len(labels)))}"/></scheme>
</page></CDXML>''', encoding="utf-8")
    return str(path)


def _seconds(work):
    start = time.perf_counter()
    work()
    return time.perf_counter() - start


@pytest.mark.parametrize("label", ["Pd" + " (1 mol%)" * 6000, "1" * 60000 + "!", "1," * 30000, "a" + " " * 60000 + "b"],
                         ids=["loadings", "digits", "locants", "spaces"])
def test_a_label_no_chemist_would_write_is_left_out_with_a_warning(tmp_path, label):
    path = _file(tmp_path / "long.cdxml", label, "Pd/C (10 wt %)", "80 °C")
    found = {}
    assert _seconds(lambda: found.update(reaction=reaction_parser.parse_reaction(cdxml=path, use_network=False))) < LIMIT
    assert _seconds(lambda: found.update(scheme=scheme_reader.read_scheme(path))) < LIMIT
    for read in found.values():
        assert any("too long for a label" in warning for warning in read.warnings)
    # The other labels are read as before.
    assert "80 °C" in found["reaction"].conditions
    assert any(species.name == "Pd/C" for species in found["reaction"].species)
    assert "80 °C" in found["scheme"].steps[0].conditions


@pytest.mark.parametrize("unit", [" (1 mol%)", "1", "1,", " ", "(1,", "x"])
def test_labels_below_the_limit_are_read_in_little_time(tmp_path, unit):
    label = "Pd" + unit * (1900 // len(unit)) + "!"
    path = _file(tmp_path / "many.cdxml", *[label] * 20)
    assert _seconds(lambda: reaction_parser.parse_reaction(cdxml=path, use_network=False)) < LIMIT
    assert _seconds(lambda: scheme_reader.read_scheme(path)) < LIMIT


@pytest.mark.parametrize("work", [
    lambda: reaction_parser.strip_loading("Pd" + " (1 mol%)" * 20000),
    lambda: reaction_parser.strip_loading("Pd" + " " * 100000 + "(1 mol% x)"),
    lambda: [reaction_parser.strip_loading(text) for text in ("Pd (1 M in " + " " * 100000 + "! )", "1" * 100000 + " M", "1 M " + "aq. " * 30000,
                                                              "Pd (" + "1:" * 50000 + ")", "Pd (cat. " + "aq. " * 30000 + "!)")],
    lambda: [name_check.is_condition(text) for text in ("1" * 100000 + "!", "1" + " " * 100000 + "!")],
    lambda: figure_house._YIELD_VALUE.fullmatch("(" + " " * 100000 + "!"),
], ids=["loadings", "spaces", "amounts", "condition", "yield"])
def test_the_time_grows_no_faster_than_the_text(work):
    assert _seconds(work) < LIMIT


@pytest.mark.parametrize("text, reagent", [
    ("Pd(OAc)2 (5 mol %) (cat.)", "Pd(OAc)2"), ("K2CO3 (2 equiv) ", "K2CO3"), ("(1 mol%)", "(1 mol%)"),
    ("(cat.) (1 mol%)", "(cat.)"), ("NaH(60%)", "NaH"), ("HCl  ( aq. )", "HCl"), (")", ")"), ("", ""),
    ("Pd(OAc)2 (5 mol %) in THF", "Pd(OAc)2 (5 mol %) in THF"),
])
def test_what_is_an_amount(text, reagent):
    assert reaction_parser.strip_loading(text) == reagent


@pytest.mark.parametrize("text, expected", [
    ("16 h", True), ("2-4 h", True), ("1.5 to 2.5 h", True), ("2. h", True), ("80 °C", True), ("-78 °C to rt", True),
    ("5 mol%", True), ("1.2 equiv", True), ("50 psi", True), ("0.5 mL", True), ("1.2.3 h", False), ("1,4-dioxane", False),
])
def test_what_is_a_condition_has_not_changed(text, expected):
    assert name_check.is_condition(text) is expected


def test_locants_stay_with_the_name_and_a_list_of_numbers_does_not():
    assert reaction_parser._separated("1,4-dioxane, 2,2'-bipyridine, N,N-DMF") == ["1,4-dioxane", "2,2'-bipyridine", "N,N-DMF"]
    assert reaction_parser._separated("1,2,3 x") == ["1", "2", "3 x"]
