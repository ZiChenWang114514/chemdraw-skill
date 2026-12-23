"""Unit tests for text_formatting.py — chemical text formatting for CDXML."""

import pytest

from cdxml_toolkit.text_formatting import (
    ITALIC_PREFIXES,
    ambiguous_charge_warnings,
    build_formatted_s_xml,
    drawn_text,
    needs_subscript,
    split_italic_prefix,
    styled_runs,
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

    def test_dmf_no_subscript(self):
        xml = build_formatted_s_xml("DMF")
        assert 'face="32"' not in xml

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
    assert re.search(r'face="0">K</s><s [^>]*face="32">2</s>', xml)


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

    @pytest.mark.parametrize("text", [
        "0 °C\uff0c1 \u5c0f\u65f6", "\u7b2c2\u6b65\uff0c3\u5f53\u91cf", "\u52a0\u70ed12\u5c0f\u65f6",
        ">20:1 dr, <5% bis, ~3 g scale", "\u00b15 °C, #3, $2/g", ">20 bar",
    ])
    def test_numbers_that_are_no_counts_are_plain(self, text):
        # ChemDraw's formula face (96) would lower these digits by itself.
        assert styled_runs(text) == [(text, "0")]

    @pytest.mark.parametrize("text,italic", [
        ("E/Z > 20:1", ["E", "Z"]), ("(E)-selective", ["E"]), ("(2R,3S)-diol", ["R", "S"]), ("DMF, Zn", []),
    ])
    def test_stereodescriptors_are_italic(self, text, italic):
        assert self.faces(text, 2) == italic

    def test_a_price_is_not_a_subscript(self):
        assert styled_runs("commercially available, $2/g") == [("commercially available, $2/g", "0")]

def marked(text):
    """The text with _{subscript}, ^{superscript} and <italic> shown."""
    shown = {"0": "%s", "2": "<%s>", "32": "_{%s}", "64": "^{%s}"}
    return "".join(shown[face] % chunk for chunk, face in styled_runs(text))


@pytest.mark.parametrize("text", [
    "[13C]MeI", "13C{1H} NMR", "13C labelled", "13C=O", "13C\u2013H coupling", "13C, 125 MHz", "13C/12C",
    "6 C atoms", "2 C\u2013C bonds", "0.2C", "0.5C/1C", "0.1 C passed", "1 C rate", "!{80 C}",
])
def test_isotopes_and_carbon_counts_are_not_temperatures(text):
    assert normalize_condition_text(text) == text


@pytest.mark.parametrize("text, expected", [
    ("80 C under N2", "80 °C under N2"), ("80 C overnight", "80 °C overnight"), ("100 C in DMF", "100 °C in DMF"),
    ("-78 C\u2013rt", "-78 °C\u2013rt"), ("25 C\u2013RT", "25 °C\u2013rt"), ("10-14C", "10-14 °C"),
    ("at 12C, 2 h", "at 12 °C, 2 h"),
])
def test_bare_temperatures_are_still_converted(text, expected):
    assert normalize_condition_text(text) == expected
    assert normalize_condition_text(expected) == expected


@pytest.mark.parametrize("text, expected", [
    # isotopes
    ("[13C]MeI", "[^{13}C]MeI"), ("13C{1H} NMR", "^{13}C{^{1}H} NMR"), ("[18F]KF", "[^{18}F]KF"),
    ("[13C6]glucose", "[^{13}C_{6}]glucose"), ("14CO2", "^{14}CO_{2}"), ("1H-13C HSQC", "^{1}H-^{13}C HSQC"),
    # charges
    ("PtCl62-", "PtCl_{6}^{2-}"), ("SiF62-", "SiF_{6}^{2-}"), ("ZnCl42-", "ZnCl_{4}^{2-}"),
    ("S2O82-", "S_{2}O_{8}^{2-}"), ("IrCl63-", "IrCl_{6}^{3-}"), ("Hg22+", "Hg_{2}^{2+}"), ("O22-", "O_{2}^{2-}"),
    ("C60-", "C_{60}^{-}"), ("C6H13+", "C_{6}H_{13}^{+}"), ("n-Bu4N+", "<n->Bu_{4}N^{+}"),
    ("[18F]F-", "[^{18}F]F^{-}"), ("Cl-, Br-, I-", "Cl^{-}, Br^{-}, I^{-}"),
    # units, powers of ten, hybrid orbitals
    ("C(sp3)\u2013H", "C(sp^{3})\u2013H"), ("5 mA/cm2", "5 mA/cm^{2}"), ("5 mA cm-2", "5 mA cm^{-2}"),
    ("CH3COO-", "CH_{3}COO^{-}"), ("e-", "e^{-}"), ("C9H11BrN+", "C_{9}H_{11}BrN^{+}"),
    ("RhCl3\u00b7nH2O", "RhCl_{3}\u00b7nH_{2}O"), ("IR (KBr, cm-1)", "IR (KBr, cm^{-1})"),
    ("1H, 13C and 19F NMR", "^{1}H, ^{13}C and ^{19}F NMR"), ("7Li NMR", "^{7}Li NMR"),
    ("N,N-\u4e8c\u7532\u57fa\u7532\u9170\u80fa", "<N,N->\u4e8c\u7532\u57fa\u7532\u9170\u80fa"), ("cis-\u70ef\u70c3", "<cis->\u70ef\u70c3"),
    ("1200 h-1", "1200 h^{-1}"), ("10-3 M", "10^{-3} M"), ("10-3 h", "10-3 h"), ("1 h-2 h", "1 h-2 h"),
    ("V2O5", "V_{2}O_{5}"), ("10 L mol-1 s-1", "10 L mol^{-1} s^{-1}"),
    # names are not formulas, but these subscripts are conventional
    ("SN2, t1/2 = 3 h", "S_{N}2, t_{1/2} = 3 h"), ("IC50", "IC_{50}"), ("DMSO-d6", "DMSO-d_{6}"),
    # formulas
    ("ArB(OH)2", "ArB(OH)_{2}"), ("PdL2", "PdL_{2}"), ("R2NH", "R_{2}NH"), ("NR1R2", "NR^{1}R^{2}"),
    ("R1 = Me", "R^{1} = Me"), ("[Ir(cod)Cl]2", "[Ir(cod)Cl]_{2}"), ("Cp*2ZrCl2", "Cp*_{2}ZrCl_{2}"),
    ("La0.6Sr0.4CoO3", "La_{0.6}Sr_{0.4}CoO_{3}"), ("CuSO4.5H2O", "CuSO_{4}.5H_{2}O"),
    ("H2, O2, S8, P4, C60", "H_{2}, O_{2}, S_{8}, P_{4}, C_{60}"),
    # italic prefixes at the start of any word
    ("n-BuLi, THF, n-BuLi", "<n->BuLi, THF, <n->BuLi"), ("NaOt-Bu", "NaO<t->Bu"),
    ("[RuCl2(p-cymene)]2", "[RuCl_{2}(<p->cymene)]_{2}"), ("N,N-dimethylaniline", "<N,N->dimethylaniline"),
    # explicit markup
    ("C(sp^3), cm^2", "C(sp^{3}), cm^{2}"), ("H2^18O", "H_{2}^{18}O"), ("x_{max}^{a}", "x_{max}^{a}"),
    ("!{K2CO3}", "K2CO3"), ("88% (75%)^a", "88% (75%)^{a}"), ("10^-3 M", "10^{-3} M"),
])
def test_typography(text, expected):
    assert marked(text) == expected


@pytest.mark.parametrize("text", [
    "B3LYP", "P450", "PM6", "PBE0", "CYP3A4", "C18 silica", "HEK293", "MCF7", "BL21", "SBA15", "F254", "pH7",
    "\u03c9B97X-D", "def2-TZVP", "L-proline, D-glucose", "C-H activation", "D-A cyclopropane", "N-H", "p-type",
    "Pd- and Ni-catalyzed", "Pd-/Cu-catalyzed", "Co- or Rh-cat.", "H-/D-exchange", "Pd-, Ni- and Cu-catalyzed",
])
def test_names_bonds_and_suspended_hyphens_stay_as_typed(text):
    assert styled_runs(text) == [(text, "0")]


def test_an_ambiguous_charge_is_reported():
    assert "B12H122-" in ambiguous_charge_warnings(["B12H122-"])[0]
    assert "33-" in ambiguous_charge_warnings(["Fe(C2O4)33-\u6eb6\u6db2"])[0]
    assert ambiguous_charge_warnings(["SO42-, PtCl62-, B12H12^2-, C60-"]) == []


def test_markup_is_not_part_of_the_drawn_text():
    assert drawn_text("SO4^2-, x_{max}, !{P450}") == "SO42-, xmax, P450"


@pytest.mark.parametrize("text, expected", [
    ("H3O+", "H_{3}O^{+}"), ("aq. H3O+", "aq. H_{3}O^{+}"), ("H3O+/H2O", "H_{3}O^{+}/H_{2}O"), ("[H3O]+", "[H_{3}O]^{+}"),
])
def test_hydronium_keeps_its_count(text, expected):
    assert marked(text) == expected


CATALYSIS, ION, PRESENT, ATTACK = "\u50ac\u5316", "\u79bb\u5b50", "\u5b58\u5728\u4e0b", "\u8fdb\u653b"
WATER, SUBSTITUTED, SUPPORTED = "\u6c34", "\u53d6\u4ee3", "\u8d1f\u8f7d"


@pytest.mark.parametrize("text, expected", [
    ("Fe3+" + CATALYSIS, "Fe^{3+}" + CATALYSIS), ("SO42-" + ION, "SO_{4}^{2-}" + ION),
    ("Cu2+" + PRESENT, "Cu^{2+}" + PRESENT), ("OH-" + ATTACK, "OH^{-}" + ATTACK), ("OH-" + CATALYSIS, "OH-" + CATALYSIS),
    ("H3O+" + ION, "H_{3}O^{+}" + ION), ("NH4+" + ION, "NH_{4}^{+}" + ION), ("NO3-" + ION, "NO_{3}^{-}" + ION),
    ("n-Bu4N+" + ION, "<n->Bu_{4}N^{+}" + ION), ("Br-" + ION, "Br^{-}" + ION),
    ("Na+" + ION, "Na^{+}" + ION), ("[Fe(CN)6]3-" + ION, "[Fe(CN)_{6}]^{3-}" + ION), ("[PF6]-" + ION, "[PF_{6}]^{-}" + ION),
    ("Fe(CN)63-" + ION, "Fe(CN)_{6}^{3-}" + ION), ("SO4^2-" + ION, "SO_{4}^{2-}" + ION),
    ("\u52a0Fe3+\uff0cSO42-\u3002", "\u52a0Fe^{3+}\uff0cSO_{4}^{2-}\u3002"), ("Fe3+\ub97c", "Fe^{3+}\ub97c"),
    ("\u52a0\u5165n-BuLi", "\u52a0\u5165<n->BuLi"), ("5 mA/cm2\u4e0b", "5 mA/cm^{2}\u4e0b"),
    ("\u542b13C{1H}", "\u542b^{13}C{^{1}H}"),
])
def test_text_without_spaces_after_a_formula_does_not_change_it(text, expected):
    assert marked(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("K2CO3-" + CATALYSIS, "K_{2}CO_{3}-" + CATALYSIS), ("Pd(PPh3)4-" + CATALYSIS, "Pd(PPh_{3})_{4}-" + CATALYSIS),
    ("SiO2-" + SUPPORTED, "SiO_{2}-" + SUPPORTED), ("NaBH4+" + WATER, "NaBH_{4}+" + WATER),
    ("[Ir(cod)Cl]2-" + CATALYSIS, "[Ir(cod)Cl]_{2}-" + CATALYSIS), ("[Cu]-" + CATALYSIS, "[Cu]-" + CATALYSIS),
    ("Br-" + SUBSTITUTED, "Br-" + SUBSTITUTED), ("D-\u8461\u8404\u7cd6", "D-\u8461\u8404\u7cd6"), ("H-\u952e", "H-\u952e"),
    ("Pd-" + CATALYSIS, "Pd-" + CATALYSIS), ("C18-\u7845\u80f6", "C18-\u7845\u80f6"), ("C6H12+" + WATER, "C_{6}H_{12}+" + WATER),
])
def test_a_hyphen_or_plus_before_chinese_text_is_not_always_a_charge(text, expected):
    assert marked(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("80 \u00b0C\u52a0\u70ed", "80 \u00b0C\u52a0\u70ed"), ("12 hours\u540e", "12 h\u540e"),
    ("\u52a0\u70ed\u81f380 C, 2 h", "\u52a0\u70ed\u81f380 \u00b0C, 2 h"), ("\u53cd\u5e9412 hrs", "\u53cd\u5e9412 h"),
    ("30 mins\u540e", "30 min\u540e"), ("\u5728RT\u4e0b", "\u5728rt\u4e0b"),
    ("6 C\u539f\u5b50", "6 C\u539f\u5b50"), ("0.5C\u653e\u7535", "0.5C\u653e\u7535"), ("1 C\u5145\u7535", "1 C\u5145\u7535"),
    ("13C\u6807\u8bb0", "13C\u6807\u8bb0"),
])
def test_conditions_next_to_chinese_text(text, expected):
    assert normalize_condition_text(text) == expected
    assert normalize_condition_text(expected) == expected


@pytest.mark.parametrize("text", [
    "MeO-\u82ef", "Br-\u5421\u5576", "MeO-\u53d6\u4ee3\u82ef", "Br-\u548cCl-\u53d6\u4ee3",
    "Br-\u3001Cl-\u53d6\u4ee3\u82ef", "Br-\u548c\u7532\u57fa\u53d6\u4ee3", "Li+\u50ac\u5316\u91cf\u8418", "HO-\u7aef\u57fa", "1,2-Br-\u8fc1\u79fb", "H-\u8f6c\u79fb", "Na+\u6db2\u6c28",
    "Li+\u6c2f\u82ef", "Cu+\u6d53\u786b\u9178", "Cu+\u50ac\u5316\u5242", "Na+\u76d0\u9178",
    "Na+\u79bb\u5b50\u6db2\u4f53", "NaH+\u4eb2\u6838\u8bd5\u5242", "[2]-\u8f6e\u70f7", "[2+2]-\u73af\u52a0\u6210",
    "[Cu]+\u6c27\u5316\u5242", "Na-\u79bb\u5b50\u7535\u6c60",
])
def test_prefixes_and_added_metals_before_chinese_text_are_not_ions(text):
    assert styled_runs(text) == [(text, "0")]


@pytest.mark.parametrize("text, expected", [
    ("N3-\u7aef\u57fa", "N_{3}-\u7aef\u57fa"), ("Au24-\u56e2\u7c07", "Au_{24}-\u56e2\u7c07"),
    ("Au38(SR)24-\u56e2\u7c07", "Au_{38}(SR)_{24}-\u56e2\u7c07"),
    ("Li4Ti5O12-\u8d1f\u6781", "Li_{4}Ti_{5}O_{12}-\u8d1f\u6781"),
    ("Ca12Al14O33-\u9676\u74f7", "Ca_{12}Al_{14}O_{33}-\u9676\u74f7"), ("C60+\u9502", "C_{60}+\u9502"),
    ("[Ir(cod)Cl]2+\u8054\u5421\u5576", "[Ir(cod)Cl]_{2}+\u8054\u5421\u5576"),
    ("PtAu24-\u56e2\u7c07", "PtAu_{24}-\u56e2\u7c07"), ("BH4-\u4f9d\u8d56", "BH_{4}-\u4f9d\u8d56"),
    ("[CpFe(CO)2]2+\u7898", "[CpFe(CO)_{2}]_{2}+\u7898"), ("[CuH(PPh3)]6-\u8fd8\u539f", "[CuH(PPh_{3})]_{6}-\u8fd8\u539f"),
])
def test_counts_before_chinese_text_are_not_charges(text, expected):
    assert marked(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("MeO-\u8fdb\u653b", "MeO^{-}\u8fdb\u653b"), ("N3-\u79bb\u5b50", "N_{3}^{-}\u79bb\u5b50"),
    ("H-\u8fdb\u653b", "H^{-}\u8fdb\u653b"), ("H+\u50ac\u5316", "H^{+}\u50ac\u5316"),
    ("CO32-\u6eb6\u6db2", "CO_{3}^{2-}\u6eb6\u6db2"), ("NH4+\u6d53\u5ea6", "NH_{4}^{+}\u6d53\u5ea6"),
    ("[PtCl4]2-\u524d\u9a71\u4f53", "[PtCl_{4}]^{2-}\u524d\u9a71\u4f53"),
    ("[Fe(CN)6]4-\u50ac\u5316", "[Fe(CN)_{6}]^{4-}\u50ac\u5316"),
    ("[Ru(bpy)3]2+\u6fc0\u53d1\u6001", "[Ru(bpy)_{3}]^{2+}\u6fc0\u53d1\u6001"), ("[M+H]+\u5cf0", "[M+H]^{+}\u5cf0"),
    ("Al(OH)4-\u79bb\u5b50", "Al(OH)_{4}^{-}\u79bb\u5b50"),
    ("Cl-\u3001Br-\u3001I-", "Cl^{-}\u3001Br^{-}\u3001I^{-}"),
    ("K+\u3001Ca2+\u3001SO42-", "K^{+}\u3001Ca^{2+}\u3001SO_{4}^{2-}"),
    ("NO3-\u548cSO42-", "NO_{3}^{-}\u548cSO_{4}^{2-}"),
    ("Cl-\u3001Br-\u79bb\u5b50", "Cl^{-}\u3001Br^{-}\u79bb\u5b50"),
    ("[Co(NH3)5Cl]2+\u6c34\u89e3", "[Co(NH_{3})_{5}Cl]^{2+}\u6c34\u89e3"),
    ("[Cu(en)2]2+\u6eb6\u6db2", "[Cu(en)_{2}]^{2+}\u6eb6\u6db2"),
    ("[Fe(SCN)]2+\u663e\u7ea2\u8272", "[Fe(SCN)]^{2+}\u663e\u7ea2\u8272"),
    ("[Ag(NH3)2]+\u6eb6\u6db2", "[Ag(NH_{3})_{2}]^{+}\u6eb6\u6db2"),
    ("MnO4-\u88ab\u8fd8\u539f", "MnO_{4}^{-}\u88ab\u8fd8\u539f"),
])
def test_ions_before_chinese_text_are_charged(text, expected):
    assert marked(text) == expected


def test_a_dimer_that_could_be_an_ion_is_named_in_a_warning():
    assert ambiguous_charge_warnings(["[Ir(cod)Cl]2+\u8054\u5421\u5576"])
    assert not ambiguous_charge_warnings(["[Co(NH3)5Cl]2+\u6c34\u89e3", "[Ir(cod)Cl]2, dtbbpy"])


@pytest.mark.parametrize("text", [
    "5 C\u73af", "3 C\u7247\u6bb5", "0.5 C\u5faa\u73af", "2 C\u5408\u6210\u5b50", "18 C\u8102\u80aa\u9178",
    "1 C\u4e0b\u5faa\u73af", "\u57285 C\u4e0b\u957f\u5faa\u73af", "60 C\u4e0b\u5faa\u73af",
    "2 C\u5bb9\u91cf\u4fdd\u6301\u7387", "10 C\u5feb\u5145", "3 C\u539f\u6599", "1C/1C", "100 C\u65f6\u505c\u6b62", "5 C\u4fdd\u6301\u7387", "25 C\u4e0b\u6405\u62cc",
])
def test_a_bare_c_before_chinese_text_stays_as_typed(text):
    assert normalize_condition_text(text) == text
