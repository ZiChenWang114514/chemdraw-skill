"""A structure is used for a name only when it can be what the name says."""

import importlib.util
import json
from pathlib import Path

import pytest

Chem = pytest.importorskip("rdkit.Chem")
from rdkit.Chem import rdMolDescriptors  # noqa: E402

from cdxml_toolkit.mcp_runtime import figure_draw  # noqa: E402
from cdxml_toolkit.naming import mol_builder  # noqa: E402
from cdxml_toolkit.perception import reaction_parser  # noqa: E402
from cdxml_toolkit.resolve import cas_resolver, name_check, stereo_check  # noqa: E402
from cdxml_toolkit.resolve.reagent_db import get_reagent_db  # noqa: E402


@pytest.fixture
def pubchem(monkeypatch):
    """Answer PubChem name lookups from a dict and record what was asked."""
    monkeypatch.delenv("CHEMDRAW_OFFLINE", raising=False)
    monkeypatch.setattr(mol_builder, "_get_cs", lambda: None)
    monkeypatch.setattr(mol_builder, "_resolve_opsin", lambda name: None)
    asked = []

    def use(**answers):
        monkeypatch.setattr(mol_builder, "_resolve_pubchem", lambda name: asked.append(name) or answers.get(name))
        return asked

    use()
    return use


def _formula(result):
    return rdMolDescriptors.CalcMolFormula(Chem.MolFromSmiles(result["smiles"]))


def _same(a, b):
    return Chem.CanonSmiles(a) == Chem.CanonSmiles(b)


# --- formulas ------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, formula", [
    ("CO", "CO"), ("COCl2", "CCl2O"), ("CoCl2", "Cl2Co"), ("HF", "HF"), ("NO", "NO"), ("Co", "Co"), ("Zn", "Zn"),
    ("t-BuNH2", "C4H11N"), ("Fe(acac)3", "C15H21FeO6"), ("Yb(OTf)3", "C3F9O9S3Yb"),
])
def test_the_capitals_of_a_formula_decide(pubchem, name, formula):
    pubchem(CO="[Co]", COCl2="[Cl-].[Cl-].[Co+2]", HF="[Hf]", NO="[No]")
    result = mol_builder._resolve_query(name)
    assert _formula(result) == formula


def test_a_name_lookup_that_ignores_capitals_is_refused(pubchem):
    pubchem(PO="[Po]", PBS="[Pb]=S")
    for name in ("PO", "PBS"):
        answer = mol_builder.resolve_compound(name)
        assert answer["ok"] is False
        assert "not the composition" in answer["error"]


def test_every_curated_formula_agrees_with_its_structure():
    db = get_reagent_db()
    wrong = [entry["display"] for entry in db._by_name.values()
             if db.entry_smiles(entry) and name_check.formula_conflict(entry["display"], db.entry_smiles(entry))]
    assert wrong == []


def test_curated_ionic_oxidants_are_ion_pairs():
    db = get_reagent_db()
    for name in ("PCC", "PDC", "pyridinium chlorochromate", "ammonium cerium(IV) nitrate"):
        entry = db.entry_for_name(name)
        assert "+" in db.entry_smiles(entry), name


# --- records a lookup gets wrong --------------------------------------------------------------------

@pytest.mark.parametrize("name, smiles, why", [
    ("somecomplex(PPh3)2", "[Pd].c1ccccc1[PH+](c1ccccc1)c1ccccc1", "phosphine"),
    ("zirconocene thing", "Cl[Zr]Cl.C1CCCC1.C1CCCC1", "cyclopentane"),
    ("copper triflate thing", "[Cu].OS(=O)(=O)C(F)(F)F", "free acid"),
    ("borane thing", "[B]1C2CCCC1CCC2", "radical"),
    ("thing-d4", "[AlH4-].[Li+]", "deuterium"),
    ("13C-methanol", "CO", "13C"),
    ("aspirin, ibuprofen", "CC(=O)Oc1ccccc1C(=O)O.CC(C)Cc1ccc(C(C)C(=O)O)cc1", "one at a time"),
])
def test_a_record_that_contradicts_the_name_is_rejected(name, smiles, why):
    verdict = name_check.judge(name, smiles, "pubchem")
    assert verdict.status == "reject"
    assert why in verdict.reason


@pytest.mark.parametrize("name, smiles", [
    ("TEMPO", "CC1(C)CCCC(C)(C)N1[O]"),
    ("P2O5", "O=P12OP3(=O)OP(=O)(O1)OP(=O)(O2)O3"),
    ("methanol-13C", "[13CH3]O"),
    ("CD3I", "[2H]C([2H])([2H])I"),
    ("thieno[3,2-d]pyrimidine", "c1ncc2sccc2n1"),
    ("tetrabutylammonium fluoride hydrate", "CCCC[N+](CCCC)(CCCC)CCCC.[F-].O"),
])
def test_a_valid_record_is_kept(name, smiles):
    assert name_check.judge(name, smiles, "chemscript").status != "reject"


def test_an_abbreviation_known_to_one_source_is_a_low_confidence_candidate(pubchem):
    pubchem(QXZ="ClC(Cl)(Cl)C(c1ccccc1)c1ccccc1")
    result = mol_builder.resolve_compound("QXZ")
    assert result["confidence"] == "low"
    assert result["warnings"]


def test_a_shared_abbreviation_lists_its_meanings_but_the_full_name_does_not(pubchem):
    short = mol_builder.resolve_compound("CSA")
    assert short["confidence"] == "low"
    assert any("cyclosporin" in item["name"] for item in short["alternatives"])
    assert mol_builder.resolve_compound("camphorsulfonic acid")["confidence"] == "normal"


def test_a_substituent_is_not_a_whole_compound(pubchem):
    result = mol_builder.resolve_compound("Boc")
    assert result["confidence"] == "low"
    assert "substituent" in result["warnings"][0]
    assert mol_builder.resolve_compound("CF3")["prefix_form"] == "trifluoromethyl"


def test_an_acronym_is_not_taken_apart_into_groups(pubchem):
    assert _formula(mol_builder._resolve_query("DPPH")) == "C18H12N5O6"


@pytest.mark.parametrize("name", ["polystyrene", "PEG", "poly(methyl methacrylate)", "Josiphos"])
def test_polymers_and_families_are_refused_before_a_lookup(pubchem, name):
    asked = pubchem(**{name: "C=Cc1ccccc1"})
    assert mol_builder.resolve_compound(name)["ok"] is False
    assert asked == []


# --- adducts, spelling, messages ----------------------------------------------------------------------

@pytest.mark.parametrize("name, formula", [
    ("CeCl3\u00b77H2O", "H14CeCl3O7"), ("NiCl2\u00b7glyme", "C4H10Cl2NiO2"), ("TBAF trihydrate", "C16H42FNO3"),
])
def test_an_adduct_is_resolved_part_by_part(pubchem, name, formula):
    assert _formula(mol_builder._resolve_query(name)) == formula


def test_two_spellings_of_one_complex_share_an_entry(pubchem):
    first, second = (mol_builder._resolve_query(name)["smiles"] for name in ("PdCl2(PPh3)2", "Pd(PPh3)2Cl2"))
    assert first == second


def test_a_failed_lookup_says_what_to_try(pubchem):
    chinese = mol_builder.resolve_compound("\u963f\u53f8\u5339\u6797")
    assert "must be in English" in chinese["error"]
    misspelt = mol_builder.resolve_compound("triethylamin")
    assert misspelt["suggestions"]
    assert "CAS number" in misspelt["error"]


def test_a_locally_resolved_name_makes_no_request(monkeypatch):
    monkeypatch.delenv("CHEMDRAW_OFFLINE", raising=False)
    monkeypatch.setattr(mol_builder, "_get_cs", lambda: None)
    monkeypatch.setattr(mol_builder, "_resolve_opsin", lambda name: None)
    monkeypatch.setattr(mol_builder, "_resolve_chemscript",
                        lambda name, notes=None: "N#Cc1ccc(-c2ncc(Br)cc2F)cc1C1COC1" if name.startswith("4-") else None)
    monkeypatch.setattr(cas_resolver.urllib.request, "urlopen", lambda *a, **k: pytest.fail("a request was made"))
    assert mol_builder.resolve_compound("4-(5-bromo-3-fluoropyridin-2-yl)-2-(oxetan-3-yl)benzonitrile")["ok"] is True


def test_a_smiles_is_never_sent_to_a_name_lookup(pubchem):
    asked = pubchem()
    answer = mol_builder.resolve_compound("N#Cc1ccc(-c2ncc(Br)cc2F)cc1C1COC1")
    assert answer["ok"] is False and "SMILES" in answer["error"]
    assert asked == []


# --- stereochemistry of names ----------------------------------------------------------------------------

L_ALANINE, D_ALANINE = "C[C@H](N)C(=O)O", "C[C@@H](N)C(=O)O"


@pytest.mark.parametrize("name", ["rac-alanine", "racemic alanine", "DL-alanine", "(R,S)-alanine", "(\u00b1)-alanine"])
def test_a_racemate_is_not_drawn_as_one_enantiomer(pubchem, monkeypatch, name):
    monkeypatch.setattr(mol_builder, "_resolve_chemscript", lambda name, notes=None: L_ALANINE)
    pubchem(**{name: L_ALANINE})
    result = mol_builder._resolve_query(name)
    assert "@" not in result["smiles"]


@pytest.mark.parametrize("name, smiles, follows", [
    ("L-alanine", L_ALANINE, True), ("L-alanine", D_ALANINE, False), ("D-alanine", D_ALANINE, True),
    ("L-cysteine", "N[C@@H](CS)C(=O)O", True), ("L-cysteine", "N[C@H](CS)C(=O)O", False),
    ("trans-stilbene", r"c1ccccc1/C=C\c1ccccc1", False), ("trans-stilbene", "c1ccccc1/C=C/c1ccccc1", True),
    ("(R)-carvone", "C=C(C)[C@@H]1CC=C(C)C(=O)C1", True), ("menthol", "CC(C)C1CCC(C)CC1O", None),
])
def test_a_configuration_read_by_rule(name, smiles, follows):
    assert stereo_check.follows_name(name, smiles) is follows


@pytest.mark.parametrize("name, smiles, status", [
    ("(R)-3-quinuclidinol", "O[C@H]1CN2CCC1CC2", None),
    ("(S)-1-(adamantan-1-yl)ethanamine", "C[C@H](N)C12CC3CC(CC(C3)C1)C2", None),
    ("(E)-4-phenylbut-3-en-2-ol", "CC(O)/C=C/c1ccccc1", None),
    ("(E)-4-phenylbut-3-en-2-ol", "C[C@@H](O)C=Cc1ccccc1", "missing"),
    ("L-Selectride", "CCC(C)[BH-](C(C)CC)C(C)CC.[Li+]", None),
    ("(-)-menthol", "CC(C)C1CCC(C)CC1O", "missing"),
])
def test_descriptors_are_counted_by_kind(name, smiles, status):
    finding = stereo_check.missing_stereo(name, smiles)
    assert (finding and finding["status"]) == status


@pytest.mark.parametrize("name, ours, theirs, status", [
    ("metformin", "CN(C)C(=N)NC(=N)N", "CN(C)C(=N)N=C(N)N", "confirmed"),
    ("D-ribose", "OC[C@@H](O)[C@@H](O)[C@@H](O)C=O", "OC1OC[C@@H](O)[C@@H](O)[C@H]1O", "unverified"),
    ("zinc triflate", "[O-]S(=O)(=O)C(F)(F)F.[O-]S(=O)(=O)C(F)(F)F.[Zn+2]", "OS(=O)(=O)C(F)(F)F.[Zn]", None),
])
def test_two_ways_to_write_one_compound_are_no_conflict(name, ours, theirs, status):
    _, finding = stereo_check.check(name, ours, lambda _: theirs)
    assert (finding and finding["status"]) == status


# --- figures ------------------------------------------------------------------------------------------------

def _draw(tmp_path, *species, **brief):
    kind = {"kind": "molecule"} if len(species) == 1 else {"kind": "scheme"}
    return figure_draw.draw_figure({**kind, "species": list(species), **brief}, str(tmp_path / "out.cdxml"))


MENTHOL, OPPOSITE = "CC(C)[C@@H]1CC[C@@H](C)C[C@H]1O", "CC(C)[C@H]1CC[C@H](C)C[C@@H]1O"


def test_the_opposite_stereoisomer_does_not_pass(pubchem, monkeypatch, tmp_path):
    monkeypatch.setattr(mol_builder, "_resolve_chemscript", lambda name, notes=None: "CC(C)C1CCC(C)CC1O")
    pubchem(**{"(-)-menthol": MENTHOL})
    assert _draw(tmp_path, {"id": "m", "name": "(-)-menthol", "smiles": OPPOSITE})["ok"] is False
    monkeypatch.setenv("CHEMDRAW_OFFLINE", "1")
    report = _draw(tmp_path, {"id": "m", "name": "(-)-menthol", "smiles": OPPOSITE})
    assert any("not checked against the name" in w for w in report["warnings"])


@pytest.mark.parametrize("key", ["name", "label"])
def test_a_flat_smiles_of_an_axially_chiral_name_does_not_pass(pubchem, tmp_path, key):
    binol = "Oc1ccc2ccccc2c1-c1c(O)ccc2ccccc12"
    report = _draw(tmp_path, {"id": "b", key: "(R)-BINOL", "smiles": binol})
    if key == "name":  # the name settles the axis, so the flat SMILES contradicts it
        assert report["ok"] is False and "|wU:10.11|" in str(report)
    else:
        assert report["checks_passed"] is False
        assert any("CXSMILES" in w for w in report["warnings"])


def test_an_unchanged_structure_is_pointed_out(pubchem, tmp_path):
    report = _draw(tmp_path, {"id": "a", "smiles": "C=Cc1ccccc1"}, {"id": "b", "smiles": "C=Cc1ccccc1"},
                   steps=[{"substrates": ["a"], "products": ["b"]}])
    assert any("same structure" in w for w in report["warnings"])


# --- reaction text ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, reagent", [
    ("NaH (1.2 equiv)", "NaH"), ("Pd(OAc)2 (5 mol %)", "Pd(OAc)2"), ("DMAP (cat.)", "DMAP"), ("HCl (aq.)", "HCl"),
    ("CO (1 atm)", "CO"), ("Pd/C (10 wt %)", "Pd/C"), ("K2CO3 (2 eq., aq.)", "K2CO3"), ("Pd(OAc)2", "Pd(OAc)2"),
])
def test_amounts_and_qualifiers_are_not_part_of_the_name(text, reagent):
    assert reaction_parser.strip_loading(text) == reagent
    assert reaction_parser.split_condition_text(text) == [reagent]


@pytest.mark.parametrize("text, smiles", [
    ("CO", "[C-]#[O+]"), ("t-BuNH2", "CC(C)(C)N"), ("dba", "O=C(/C=C/c1ccccc1)/C=C/c1ccccc1"), ("Boc", None),
])
def test_condition_text_gives_the_compound_it_names(text, smiles):
    found = reaction_parser._resolve_text_label(text, use_network=False)
    assert found is None if smiles is None else _same(found, smiles)


def test_a_structure_is_not_named_after_a_substituent():
    species = [reaction_parser.SpeciesDescriptor(id="sp_0", smiles="O=Cc1ccccc1", name="benzaldehyde")]
    reaction_parser._apply_display_names(species)
    assert species[0].name == "benzaldehyde"


# --- command line -------------------------------------------------------------------------------------------------

def test_the_command_line_passes_the_resolver_warning_on(monkeypatch, capsys):
    path = Path(__file__).resolve().parents[2] / "skill" / "chemdraw" / "scripts" / "cdx.py"
    spec = importlib.util.spec_from_file_location("cdx_under_test", path)
    cdx = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cdx)
    found = {"ok": True, "smiles": "C", "confidence": "low", "warnings": ["shared abbreviation"]}
    assert cdx._summary("resolve_name", found)["confidence"] == "low"
    monkeypatch.setattr(cdx, "_worker", lambda tool, kwargs, args=(): dict(found) if tool == "resolve_name"
                        else {"ok": True, "results": [{"label": "X", "formula": "CH4"}]})
    ns = cdx.argparse.Namespace(targets=None, name=["X"], smiles=None, offline=True, out=None, output=None)
    cdx.cmd_report(ns)
    assert "shared abbreviation" in json.loads(capsys.readouterr().out)["warnings"][0]


# --- formulas and abbreviations ----------------------------------------------------------------------------------

@pytest.mark.parametrize("name, smiles", [
    ("tBuOH", "CC(C)(C)O"), ("iPr2NEt", "CCN(C(C)C)C(C)C"), ("i-Pr2NH", "CC(C)NC(C)C"), ("tBuOOH", "CC(C)(C)OO"),
    ("sBuLi", "[Li]C(C)CC"), ("tBuONO", "CC(C)(C)ON=O"), ("PtBu3", "CC(C)(C)P(C(C)(C)C)C(C)(C)C"), ("MeSSMe", "CSSC"),
    ("BPO", "O=C(OOC(=O)c1ccccc1)c1ccccc1"), ("NHS", "O=C1CCC(=O)N1O"), ("OCS", "O=C=S"),
])
def test_a_formula_or_reviewed_abbreviation_is_certain(pubchem, name, smiles):
    result = mol_builder._resolve_query(name)
    assert _same(result["smiles"], smiles)
    assert result["confidence"] == "normal"


def test_a_formula_reading_does_not_outrank_a_table_entry_it_contradicts(pubchem, monkeypatch):
    table = mol_builder._resolve_table
    monkeypatch.setattr(mol_builder, "_resolve_table", lambda db, name, tier: (
        mol_builder._tier_result("CCS(C)=O", "reagent_db", tier) if (name, tier) == ("EtSOMe", "secondary")
        else mol_builder._tier_result("CCOSC", "reagent_db", tier) if (name, tier) == ("PrSOH", "secondary")
        else table(db, name, tier)))
    assert mol_builder._resolve_query("EtSOMe")["confidence"] == "normal"
    disputed = mol_builder._resolve_query("PrSOH")
    assert disputed["confidence"] == "low"
    assert [item["smiles"] for item in disputed["alternatives"]] == ["CCOSC"]


@pytest.mark.parametrize("name", ["PhSSPh", "CH2(CN)2", "HNO2", "Au(PPh3)Cl", "Me3SOI", "KHF2", "PhSOMe", "tBuOH"])
def test_a_formula_is_drawn_without_a_warning(pubchem, tmp_path, name):
    report = figure_draw.draw_figure({"kind": "molecule", "species": [{"id": "a", "name": name}]},
                                     str(tmp_path / "a.cdxml"), render=False)
    assert report["checks_passed"] is True, report["warnings"]


@pytest.mark.parametrize("text", ["80 \u00b0C", "-78 \u00b0C to rt", "105 C", "16 h", "2 hours", "reflux", "10 mol %", "2.0 equiv"])
def test_a_reaction_condition_is_not_sent_to_a_name_converter(text, monkeypatch):
    def asked(*_args):
        pytest.fail("a converter was asked")

    for converter in ("_resolve_chemscript", "_resolve_opsin", "_resolve_pubchem"):
        monkeypatch.setattr(mol_builder, converter, asked)
    found = mol_builder.resolve_compound(text)
    assert not found["ok"] and "reaction condition" in found["error"]


@pytest.mark.parametrize("name", ["4-chlorophenol", "4 -Chlorophenol", "2,4-D", "1 M CsF", "OAc", "C60", "12-crown-4"])
def test_a_name_that_starts_like_a_condition_stays_a_name(name):
    assert not name_check.is_condition(name)


@pytest.mark.parametrize("name", ["Pd(PPh3)4 (5 mol%)", "K2CO3 (2 equiv)", "NaOH (2 M)", "37% formaldehyde"])
def test_no_name_converter_is_started_for_a_name_with_an_amount(name, monkeypatch):
    for converter in ("_resolve_chemscript", "_resolve_opsin"):
        monkeypatch.setattr(mol_builder, converter, lambda *a, **k: pytest.fail("a converter was asked"))
    assert not mol_builder.resolve_compound(name, use_network=False)["ok"]


@pytest.mark.parametrize("name", ["(1M)-1,1'-binaphthyl-2,2'-diol", "2-(4-methylphenyl)ethan-1-ol"])
def test_a_systematic_name_states_no_amount(name):
    assert not name_check.states_an_amount(name)


def test_nitrogen_written_at_an_arrow_still_has_a_structure():
    assert mol_builder.resolve_compound("N2", use_network=False)["smiles"] == "N#N"


@pytest.mark.parametrize("text", [
    "\u221278 \u00b0C", "80 \u2103", "room temperature", "2-4 h", "2\u20134 h", "30 mins", "1 atm", "50 psi", "0.1 MPa", "10 wt %"])
def test_conditions_as_they_are_typeset_are_recognised(text):
    assert name_check.is_condition(text)


def test_a_structure_is_found_without_asking_for_names(monkeypatch):
    """Drawing PCC on an arrow needs its structure; a name for it would start ChemScript or OPSIN."""
    from cdxml_toolkit.mcp_runtime.figure_draw import offline_structure

    full = mol_builder.resolve_compound("CF3", use_network=False)
    for converter in ("_name_to_smiles_cs", "_smiles_to_name_cs", "_try_validate"):
        monkeypatch.setattr(mol_builder, converter, lambda *a, **k: pytest.fail("a name converter was asked"))
    assert offline_structure("PCC") and mol_builder.resolve_to_smiles("PCC", use_network=False)["ok"]
    short = mol_builder.resolve_compound("CF3", use_network=False, names=False)
    left_out = dict.fromkeys(("iupac_name", "prefix_form", "display_text"))
    assert full["prefix_form"] == "trifluoromethyl" and short == {**full, **left_out}
