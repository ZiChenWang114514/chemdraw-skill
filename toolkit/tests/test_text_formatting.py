"""Unit tests for text_formatting.py — chemical text formatting for CDXML."""

import pytest

from cdxml_toolkit.text_formatting import (
    ITALIC_PREFIXES,
    SUBSCRIPT_RE,
    build_formatted_s_xml,
    needs_subscript,
    split_italic_prefix,
)


# =========================================================================
# needs_subscript
# =========================================================================

class TestNeedsSubscript:
    def test_ch3oh_needs_subscript(self):
        assert needs_subscript("CH3OH") is True

    def test_et3n_needs_subscript(self):
        assert needs_subscript("Et3N") is True

    def test_cs2co3_needs_subscript(self):
        assert needs_subscript("Cs2CO3") is True

    def test_pd2dba3_needs_subscript(self):
        assert needs_subscript("Pd2(dba)3") is True

    def test_dmf_no_subscript(self):
        assert needs_subscript("DMF") is False

    def test_rt_no_subscript(self):
        assert needs_subscript("rt") is False

    def test_temperature_no_subscript(self):
        assert needs_subscript("80 °C") is False

    def test_duration_no_subscript(self):
        assert needs_subscript("2 h") is False

    def test_percentage_no_subscript(self):
        assert needs_subscript("95%") is False

    def test_plain_text_no_subscript(self):
        assert needs_subscript("reflux") is False


# =========================================================================
# split_italic_prefix
# =========================================================================

class TestSplitItalicPrefix:
    def test_n_buli(self):
        assert split_italic_prefix("n-BuLi") == ("n-", "BuLi")

    def test_tert_butanol(self):
        assert split_italic_prefix("tert-butanol") == ("tert-", "butanol")

    def test_tert_buoh(self):
        assert split_italic_prefix("tert-BuOH") == ("tert-", "BuOH")

    def test_n_boc(self):
        assert split_italic_prefix("N-Boc") == ("N-", "Boc")

    def test_sec_buli(self):
        assert split_italic_prefix("sec-BuLi") == ("sec-", "BuLi")

    def test_no_prefix(self):
        assert split_italic_prefix("Cs2CO3") == ("", "Cs2CO3")

    def test_no_prefix_plain(self):
        assert split_italic_prefix("DMF") == ("", "DMF")


# =========================================================================
# build_formatted_s_xml
# =========================================================================

class TestBuildFormattedSXml:
    def test_et3n_has_subscript(self):
        xml = build_formatted_s_xml("Et3N")
        assert "<s " in xml
        # face="32" is subscript
        assert 'face="32"' in xml

    def test_et3n_has_formula_face(self):
        xml = build_formatted_s_xml("Et3N")
        assert 'face="96"' in xml

    def test_dmf_no_subscript(self):
        xml = build_formatted_s_xml("DMF")
        assert 'face="32"' not in xml

    def test_dmf_has_formula_face(self):
        xml = build_formatted_s_xml("DMF")
        assert 'face="96"' in xml

    def test_n_buli_has_italic(self):
        xml = build_formatted_s_xml("n-BuLi")
        # face="2" is italic
        assert 'face="2"' in xml
        assert "n-</s>" in xml

    def test_xml_escape(self):
        # Ampersand in text should be escaped
        xml = build_formatted_s_xml("A&B")
        assert "&amp;" in xml
        assert "A&B" not in xml  # raw & should not appear

    def test_custom_font_params(self):
        xml = build_formatted_s_xml("CH3", font="5", size="12", color="2")
        assert 'font="5"' in xml
        assert 'size="12"' in xml
        assert 'color="2"' in xml

    def test_returns_string(self):
        result = build_formatted_s_xml("Et3N")
        assert isinstance(result, str)

    def test_empty_string(self):
        result = build_formatted_s_xml("")
        assert isinstance(result, str)


# =========================================================================
# Module-level constants sanity
# =========================================================================

class TestModuleConstants:
    def test_subscript_re_matches_formula_digits(self):
        m = SUBSCRIPT_RE.search("CH3OH")
        assert m is not None
        assert m.group(2) == "3"

    def test_italic_prefixes_is_list(self):
        assert isinstance(ITALIC_PREFIXES, list)
        assert len(ITALIC_PREFIXES) >= 10

    def test_italic_prefixes_all_end_with_dash(self):
        for prefix in ITALIC_PREFIXES:
            assert prefix.endswith("-"), f"prefix {prefix!r} missing trailing dash"


class TestMixedConditionLines:
    """Formulas keep their subscripts when a line also carries amounts."""

    @staticmethod
    def subscripts(text):
        import re
        return re.findall(r'face="32">([^<]*)<', build_formatted_s_xml(text))

    def test_catalyst_with_mol_percent(self):
        assert self.subscripts("Pd(PPh3)4 (5 mol%)") == ["3", "4"]

    def test_base_with_equivalents(self):
        assert self.subscripts("K2CO3 (2.0 equiv)") == ["2", "3"]

    def test_conditions_stay_plain(self):
        assert self.subscripts("90 °C, 12 h") == []
        assert self.subscripts("rt, 16h, 95%") == []


def test_render_scheme_subscripts_reagents_above_the_arrow():
    import re
    from cdxml_toolkit.render.parser import parse_yaml
    from cdxml_toolkit.render.renderer import render

    scheme = parse_yaml(
        "structures:\n"
        "  A: {smiles: 'c1ccccc1Br'}\n"
        "  B: {smiles: 'c1ccccc1'}\n"
        "steps:\n"
        "  - substrates: [A]\n"
        "    products: [B]\n"
        "    above_arrow: {text: ['K2CO3']}\n"
    )
    xml = render(scheme)
    assert re.search(r'face="96">K</s><s [^>]*face="32">2</s>', xml)


# =========================================================================
# Condition lines: temperatures versus isotope labels, mixed lines
# =========================================================================

import re  # noqa: E402

from cdxml_toolkit.text_formatting import normalize_condition_text, styled_runs  # noqa: E402


@pytest.mark.parametrize("text, normalized, subscripted", [
    ("13C NMR", "13C NMR", False),
    ("80 °C", "80 °C", False),
    ("80 C", "80 °C", False),
    ("K2CO3, DMF, 80 °C, 12 h", "K2CO3, DMF, 80 °C, 12 h", True),
    ("H2O", "H2O", True),
    ("Pd(PPh3)4", "Pd(PPh3)4", True),
])
def test_condition_lines(text, normalized, subscripted):
    assert normalize_condition_text(text) == normalized
    assert needs_subscript(normalized) is subscripted


def test_a_mixed_line_lowers_only_its_formula_digits():
    xml = build_formatted_s_xml("K2CO3, DMF, 80 °C, 12 h")
    lowered = re.findall(r'face="32">([^<]*)</s>', xml)
    assert lowered == ["2", "3"]


class TestChargesIsotopesAndDescriptors:
    """Each run is (text, face): 32 subscript, 64 superscript, 2 italic."""

    @staticmethod
    def faces(text, face):
        import re
        return re.findall(rf'face="{face}">([^<]*)<', build_formatted_s_xml(text))

    @pytest.mark.parametrize("text,sub,sup", [
        ("Fe3+, H2O", ["2"], ["3+"]),
        ("Cu2+ (10 mol%)", [], ["2+"]),
        ("SO42-", ["4"], ["2-"]),
        ("SO4^2-", ["4"], ["2-"]),
        ("PO43−", ["4"], ["3−"]),
        ("Cr2O72-", ["2", "7"], ["2-"]),
        ("NH4+", ["4"], ["+"]),
        ("NO3-", ["3"], ["-"]),
        ("PF6-", ["6"], ["-"]),
        ("I3-", ["3"], ["-"]),
        ("[Fe(CN)6]3-", ["6"], ["3-"]),
        ("OH-", [], ["-"]),
        ("OH−", [], ["−"]),
        ("Na+/K+", [], ["+", "+"]),
        ("13C NMR", [], ["13"]),
        ("1H NMR", [], ["1"]),
    ])
    def test_charges_and_isotopes(self, text, sub, sup):
        assert self.faces(text, 32) == sub
        assert self.faces(text, 64) == sup

    @pytest.mark.parametrize("text", [
        "K2CO3-mediated", "C18-silica", "18-crown-6", "n-BuLi", "D-glucose", "Br2 + NaOH", "A + B",
        "1H-indole", "co-solvent", "0 °C - rt", "PPh3-Pd", "10% Pd/C", "4 Å MS", "MeCN/H2O 1:1", "C10H21Br",
    ])
    def test_hyphens_and_plus_signs_that_are_not_charges(self, text):
        assert self.faces(text, 64) == []

    def test_the_caret_is_markup_and_is_not_drawn(self):
        assert "^" not in build_formatted_s_xml("SO4^2-")

    @pytest.mark.parametrize("text,plain", [("0 °C\uff0c1 \u5c0f\u65f6", ["1"]), ("\u7b2c2\u6b65\uff0c3\u5f53\u91cf", ["2", "3"]), ("\u52a0\u70ed12\u5c0f\u65f6", ["12"])])
    def test_numbers_beside_chinese_text_leave_the_formula_face(self, text, plain):
        # ChemDraw subscripts digits itself inside a formula-face run that follows a CJK character
        assert self.faces(text, 0) == plain
        assert self.faces(text, 32) == []

    @pytest.mark.parametrize("text,italic", [
        ("E/Z > 20:1", ["E", "Z"]), ("(E)-selective", ["E"]), ("(2R,3S)-diol", ["R", "S"]), ("DMF, Zn", []),
    ])
    def test_stereodescriptors_are_italic(self, text, italic):
        assert self.faces(text, 2) == italic

    def test_a_price_is_not_a_subscript(self):
        assert ("2", "0") in styled_runs("commercially available, $2/g")
