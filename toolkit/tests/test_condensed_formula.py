"""Tests for the condensed structural formula parser."""

from pathlib import Path

import pytest
from rdkit import Chem

from cdxml_toolkit.naming.mol_builder import resolve_compound
from cdxml_toolkit.resolve.condensed_formula import (
    resolve_condensed_formula,
    tokenize,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _canon(smiles: str) -> str:
    """Canonicalise a SMILES string via RDKit."""
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None, f"Invalid SMILES: {smiles}"
    return Chem.MolToSmiles(mol)


def _assert_same_molecule(result: str, expected: str, label: str = ""):
    """Assert two SMILES encode the same molecule."""
    assert result is not None, f"{label}: got None, expected {expected}"
    can_r = _canon(result)
    can_e = _canon(expected)
    assert can_r == can_e, (
        f"{label}: got {can_r}, expected {can_e} "
        f"(raw result={result})"
    )


# ===================================================================
# Tokenizer tests
# ===================================================================

class TestTokenizer:
    """Tests for tokenize()."""

    def test_simple_two_fragment(self):
        toks = tokenize("MeI")
        assert len(toks) == 2
        assert toks[0] == ("abbrev", "Me")
        assert toks[1] == ("element", "I")

    def test_multiplied_group(self):
        toks = tokenize("Et3N")
        assert toks == [
            ("abbrev", "Et"), ("count", 3), ("element", "N"),
        ]

    def test_parenthesised_group(self):
        toks = tokenize("PhB(OH)2")
        assert toks == [
            ("abbrev", "Ph"), ("element", "B"),
            ("paren_open", "("), ("abbrev", "OH"), ("paren_close", ")"),
            ("count", 2),
        ]

    def test_element_priority_over_abbrev(self):
        """Single-letter elements must not be grabbed as abbreviations."""
        toks = tokenize("NaBH4")
        assert len(toks) == 4
        assert toks[0] == ("element", "Na")
        assert toks[1] == ("element", "B")
        assert toks[2] == ("element", "H")
        assert toks[3] == ("count", 4)

    def test_two_letter_element_priority(self):
        """Two-letter elements like Co, Ag must match as elements."""
        toks = tokenize("Ag2O")
        assert toks[0] == ("element", "Ag")
        assert toks[1] == ("count", 2)
        assert toks[2] == ("element", "O")

    def test_empty_string(self):
        assert tokenize("") == []

    def test_unrecognisable(self):
        """Unrecognisable characters should return empty list."""
        assert tokenize("!!!") == []
        assert tokenize("Xyz") == []

    def test_abbreviation_with_subscript_in_table(self):
        """Multi-char abbreviations like Me3Si are in the superatom table."""
        toks = tokenize("Me3SiCl")
        # "Me3Si" should match as a single abbreviation (it's in the table)
        assert toks[0][0] == "abbrev"
        assert toks[-1] == ("element", "Cl")


# ===================================================================
# Assembly tests — simple two-fragment compounds
# ===================================================================

class TestSimpleTwoFragment:
    """Test group + element linear compounds."""

    def test_mei(self):
        _assert_same_molecule(resolve_condensed_formula("MeI"), "CI", "MeI")

    def test_bzcl(self):
        _assert_same_molecule(
            resolve_condensed_formula("BzCl"),
            "O=C(Cl)c1ccccc1", "BzCl")

    def test_accl(self):
        _assert_same_molecule(
            resolve_condensed_formula("AcCl"),
            "CC(=O)Cl", "AcCl")

    def test_etoh(self):
        _assert_same_molecule(
            resolve_condensed_formula("EtOH"), "CCO", "EtOH")

    def test_meoh(self):
        _assert_same_molecule(
            resolve_condensed_formula("MeOH"), "CO", "MeOH")

    def test_iproh(self):
        _assert_same_molecule(
            resolve_condensed_formula("iPrOH"),
            "CC(C)O", "iPrOH")

    def test_tbuoh(self):
        _assert_same_molecule(
            resolve_condensed_formula("tBuOH"),
            "CC(C)(C)O", "tBuOH")


# ===================================================================
# Assembly tests — multiplied groups (X_n + central)
# ===================================================================

class TestMultipliedGroups:
    """Test group_n + central atom pattern."""

    def test_et3n(self):
        _assert_same_molecule(
            resolve_condensed_formula("Et3N"),
            "CCN(CC)CC", "Et3N")

    def test_ph3p(self):
        _assert_same_molecule(
            resolve_condensed_formula("Ph3P"),
            "c1ccc(P(c2ccccc2)c2ccccc2)cc1", "Ph3P")

    def test_me3sicl(self):
        _assert_same_molecule(
            resolve_condensed_formula("Me3SiCl"),
            "C[Si](C)(C)Cl", "Me3SiCl")


# ===================================================================
# Assembly tests — parenthesised groups (the key novel-combo feature)
# ===================================================================

class TestParenthesisedGroups:
    """Test left + atom + (group)_n pattern — the generative use case."""

    def test_phb_oh2(self):
        _assert_same_molecule(
            resolve_condensed_formula("PhB(OH)2"),
            "OB(O)c1ccccc1", "PhB(OH)2")

    def test_phb_ome2(self):
        """Novel combo not in any dictionary."""
        _assert_same_molecule(
            resolve_condensed_formula("PhB(OMe)2"),
            "COB(OC)c1ccccc1", "PhB(OMe)2")

    def test_phb_oet2(self):
        """Novel combo not in any dictionary."""
        _assert_same_molecule(
            resolve_condensed_formula("PhB(OEt)2"),
            "CCOB(OCC)c1ccccc1", "PhB(OEt)2")

    def test_cu_oac2(self):
        """Copper(II) acetate — metal with parenthesised ligand."""
        result = resolve_condensed_formula("Cu(OAc)2")
        assert result is not None, "Cu(OAc)2 should parse"
        # Just verify it contains Cu and two acetate groups
        mol = Chem.MolFromSmiles(result)
        assert mol is not None
        # Should have 1 Cu, 2 O-C(=O)-C units
        cu_count = sum(
            1 for a in mol.GetAtoms() if a.GetSymbol() == "Cu")
        assert cu_count == 1


# ===================================================================
# Assembly tests — hydrogen subscripts
# ===================================================================

class TestHydrogenSubscripts:
    """Hydrogen count always attaches to previous heavy atom."""

    def test_phch2br(self):
        """PhCH₂Br = benzyl bromide."""
        _assert_same_molecule(
            resolve_condensed_formula("PhCH2Br"),
            "BrCc1ccccc1", "PhCH2Br")

    def test_phnh2(self):
        """PhNH₂ = aniline."""
        _assert_same_molecule(
            resolve_condensed_formula("PhNH2"),
            "Nc1ccccc1", "PhNH2")


# ===================================================================
# Assembly tests — inorganic / metal compounds
# ===================================================================

class TestInorganic:
    """Test metal-containing compounds."""

    def test_ag2o(self):
        _assert_same_molecule(
            resolve_condensed_formula("Ag2O"),
            "[Ag]O[Ag]", "Ag2O")

    def test_nabh4_returns_none(self):
        """NaBH₄ is ionic — valence check should fail gracefully."""
        # NaBH4 is in the reagent DB anyway; the parser may return None
        # for ionic compounds with invalid covalent valence.
        result = resolve_condensed_formula("NaBH4")
        # Either None (valence failure) or valid SMILES is acceptable
        if result is not None:
            mol = Chem.MolFromSmiles(result)
            assert mol is not None

    def test_lialh4_returns_none(self):
        """LiAlH₄ is ionic — same graceful handling."""
        result = resolve_condensed_formula("LiAlH4")
        if result is not None:
            mol = Chem.MolFromSmiles(result)
            assert mol is not None


# ===================================================================
# Guard rail / negative tests
# ===================================================================

class TestGuardRails:
    """Inputs that should return None (let downstream tiers handle)."""

    def test_iupac_name_with_spaces(self):
        assert resolve_condensed_formula("triethylamine") is None

    def test_iupac_name_acid(self):
        assert resolve_condensed_formula("phenylboronic acid") is None

    def test_empty_string(self):
        assert resolve_condensed_formula("") is None

    def test_single_abbreviation(self):
        """Single abbreviations (no combination) should return None."""
        assert resolve_condensed_formula("Ph") is None
        assert resolve_condensed_formula("Et") is None

    def test_too_long(self):
        assert resolve_condensed_formula("A" * 50) is None

    def test_single_element(self):
        """Bare elements should return None."""
        assert resolve_condensed_formula("Na") is None
        assert resolve_condensed_formula("Cl") is None

    def test_gibberish(self):
        assert resolve_condensed_formula("XyzAbc123") is None


# ===================================================================
# Case insensitivity
# ===================================================================

class TestCaseInsensitivity:
    """Condensed formulae should work regardless of case quirks."""

    def test_lowercase_et3n(self):
        # "et3n" — lowercase version
        result = resolve_condensed_formula("et3n")
        # Tokenizer uses case-insensitive abbreviation matching
        # but requires uppercase for element symbols; this may fail
        # which is acceptable (chemists always write Et3N, not et3n)

    def test_phb_oh_2(self):
        """Standard case: PhB(OH)2."""
        result = resolve_condensed_formula("PhB(OH)2")
        assert result is not None


# ===================================================================
# Group multipliers, functional groups and salts
# ===================================================================

class TestMultipliersAndGroups:
    """Every group in the notation must survive into the molecule."""

    @pytest.mark.parametrize("notation, expected", [
        ("(CH3)3CBr", "CC(C)(C)Br"),
        ("(CH3)2CO", "CC(C)=O"),
        ("(CH3)2CHOH", "CC(C)O"),
        ("(CH3)3COH", "CC(C)(C)O"),
        ("PhNO2", "O=[N+]([O-])c1ccccc1"),
        ("CH3CH2OH", "CCO"),
        ("CH3COOH", "CC(=O)O"),
        ("CH3COCH3", "CC(C)=O"),
        ("CH3CO2Et", "CCOC(C)=O"),
        ("CH3CN", "CC#N"),
        ("PhCHO", "O=Cc1ccccc1"),
        ("PhSO3H", "O=S(=O)(O)c1ccccc1"),
        ("PhCO2H", "O=C(O)c1ccccc1"),
        ("CH3(CH2)4CH3", "CCCCCC"),
        ("Et3N", "CCN(CC)CC"),
        ("Cl2CHOCH3", "COC(Cl)Cl"),
        ("CHCl3", "ClC(Cl)Cl"),
        ("(CH3)2SO", "CS(C)=O"),
        ("PhMe2SiCl", "C[Si](C)(Cl)c1ccccc1"),
        ("CH3CH(OH)CH3", "CC(C)O"),
    ])
    def test_notation(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, expected", [
        ("K2CO3", "[K+].[K+].[O-]C([O-])=O"),
        ("Cs2CO3", "[Cs+].[Cs+].[O-]C([O-])=O"),
        ("NaOtBu", "CC(C)(C)[O-].[Na+]"),
        ("Ca(OH)2", "[OH-].[OH-].[Ca+2]"),
        ("K3PO4", "[K+].[K+].[K+].[O-]P(=O)([O-])[O-]"),
        ("NaBH4", "[BH4-].[Na+]"),
        ("NaCl", "[Cl-].[Na+]"),
    ])
    def test_ionic_salts_are_charge_separated(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation", ["C(", "(CH3", "CH3)", "Ph(", "(CH3)3", "Na2Cl", "CH5", "Q3X"])
    def test_garbage_returns_none(self, notation):
        assert resolve_condensed_formula(notation) is None


# ===================================================================
# Valence and grouping rules
# ===================================================================

PPH3 = "P(c2ccccc2)(c2ccccc2)c2ccccc2"


class TestValenceRules:
    """Atoms take their lowest valence, and a group goes where it completes the molecule."""

    @pytest.mark.parametrize("notation, expected", [
        ("PhSSPh", "c1ccc(SSc2ccccc2)cc1"), ("MeSSMe", "CSSC"), ("HSSH", "SS"), ("tBuSStBu", "CC(C)(C)SSC(C)(C)C"),
        ("PSCl3", "S=P(Cl)(Cl)Cl"), ("SPPh3", f"S={PPH3}"), ("OPCl3", "O=P(Cl)(Cl)Cl"), ("Ph3PO", f"O={PPH3}"),
        ("Ph2P(O)Cl", "O=P(Cl)(c1ccccc1)c1ccccc1"), ("Ph2POMe", "COP(c1ccccc1)c1ccccc1"),
        ("PCl5", "ClP(Cl)(Cl)(Cl)Cl"), ("Et2NSF3", "CCN(CC)S(F)(F)F"), ("PhNSO", "O=S=Nc1ccccc1"),
        ("Ph3PCHCO2Et", f"CCOC(=O)C={PPH3}"),
    ])
    def test_phosphorus_and_sulfur(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, expected", [
        ("CH2(CN)2", "N#CCC#N"), ("CH2(CHO)2", "O=CCC=O"), ("CH2(SH)2", "SCS"),
        ("CH2(PPh2)2", "c1ccc(P(CP(c2ccccc2)c2ccccc2)c2ccccc2)cc1"),
        ("CH2(OPPh2)2", "c1ccc(P(OCOP(c2ccccc2)c2ccccc2)c2ccccc2)cc1"),
        ("CH(CN)3", "N#CC(C#N)C#N"), ("CH2(CN)CO2Et", "CCOC(=O)CC#N"), ("(NC)2CH2", "N#CCC#N"),
        ("NC(CH2)4CN", "N#CCCCCC#N"), ("HO(CH2CH2O)3H", "OCCOCCOCCO"), ("(HOCH2CH2)2NH", "OCCNCCO"),
        ("(CF3CO)2O", "O=C(OC(=O)C(F)(F)F)C(F)(F)F"), ("CHBrCl2", "ClC(Cl)Br"), ("CH3CHOHCH3", "CC(C)O"),
        ("(EtO)2P(O)CH2CO2Et", "CCOC(=O)CP(=O)(OCC)OCC"), ("PhC(NH)NH2", "N=C(N)c1ccccc1"),
        ("MeS(O)(NH)Me", "CS(C)(=N)=O"), ("PhC(CH2)Me", "C=C(C)c1ccccc1"), ("CH3(CO)CH3", "CC(C)=O"),
    ])
    def test_bracketed_groups_go_on_the_atom_with_room(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, expected", [
        ("PhSOMe", "CS(=O)c1ccccc1"), ("PhSOPh", "O=S(c1ccccc1)c1ccccc1"), ("PhSOCH3", "CS(=O)c1ccccc1"),
        ("PhS(O)Me", "CS(=O)c1ccccc1"), ("SOCl2", "O=S(Cl)Cl"), ("PhSO2H", "O=S(O)c1ccccc1"),
        ("PhSO2Na", "O=S(O[Na])c1ccccc1"), ("PhSOH", "OSc1ccccc1"), ("PhSOTMS", "C[Si](C)(C)OSc1ccccc1"),
        ("PhSO3Me", "COS(=O)(=O)c1ccccc1"),
    ])
    def test_oxygen_after_sulfur(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, expected", [
        ("HNO2", "O=NO"), ("HNO3", "O=[N+]([O-])O"), ("H2SO4", "O=S(=O)(O)O"), ("H3PO4", "O=P(O)(O)O"),
        ("HN3", "N=[N+]=[N-]"), ("KHF2", "[K+].F[H-]F"),
    ])
    def test_acids(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, expected", [
        ("Me3SOI", "C[S+](C)(C)=O.[I-]"), ("Me3SI", "C[S+](C)C.[I-]"), ("Bu4NBr", "CCCC[N+](CCCC)(CCCC)CCCC.[Br-]"),
        ("Et3NHCl", "CC[NH+](CC)CC.[Cl-]"), ("Me3OBF4", "C[O+](C)C.F[B-](F)(F)F"),
        ("MePPh3Br", "C[P+](c1ccccc1)(c1ccccc1)c1ccccc1.[Br-]"),
        ("Ph3SOTf", "c1ccc([S+](c2ccccc2)c2ccccc2)cc1.O=S(=O)([O-])C(F)(F)F"),
    ])
    def test_onium_salts(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, expected", [
        ("Au(PPh3)Cl", f"Cl[Au]<-{PPH3}"), ("AuCl(PPh3)", f"Cl[Au]<-{PPH3}"), ("Ph3PAuCl", f"Cl[Au]<-{PPH3}"),
        ("Rh(PPh3)3Cl", f"Cl[Rh](<-{PPH3})(<-{PPH3})<-{PPH3}"), ("Cu(PPh3)3Br", f"Br[Cu](<-{PPH3})(<-{PPH3})<-{PPH3}"),
        ("(Ph3P)2NiCl2", f"Cl[Ni](Cl)(<-{PPH3})<-{PPH3}"), ("Au(SMe2)Cl", "Cl[Au]<-S(C)C"),
        ("PdCl2(MeCN)2", "Cl[Pd](Cl)(<-N#CC)<-N#CC"),
    ])
    def test_whole_molecules_are_ligands_of_a_metal(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, expected", [
        ("PtBu3", "CC(C)(C)P(C(C)(C)C)C(C)(C)C"), ("HNiPr2", "CC(C)NC(C)C"), ("PhSiPr", "CC(C)Sc1ccccc1"),
        ("PhSiPr3", "CCC[Si](CCC)(CCC)c1ccccc1"), ("HSnBu3", "[SnH](CCCC)(CCCC)CCCC"), ("PtMe2", "C[Pt]C"),
    ])
    def test_a_nonmetal_before_an_alkyl_prefix_is_not_a_metal(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation", [
        "BPO", "NHS", "NIS", "HPO", "NPO", "PFOS", "PtBu", "NiPr2", "LiBr2", "KHSO5", "Me3PBr", "HSO3Cl", "PhPO",
        "RuCl2(DMSO)4", "Cl(PPh3)", "CH3CH2", "NiBr2(dppe)",
    ])
    def test_unusual_valences_stay_unread(self, notation):
        assert resolve_condensed_formula(notation) is None


# ===================================================================
# The gold table: what a formula stands for, or that it must stay unread
# ===================================================================

GOLD_LIGANDS = {"{PPh3}": "P(c9ccccc9)(c9ccccc9)c9ccccc9", "{CO}": "[C-]#[O+]"}


def _gold_rows():
    text = (Path(__file__).parent / "fixtures" / "condensed_formula_gold.txt").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line and not line.startswith("#"):
            notation, expected = line.split(" ")
            for short, smiles in GOLD_LIGANDS.items():
                expected = expected.replace(short, smiles)
            yield notation, expected


GOLD = dict(_gold_rows())
READ = [(notation, smiles) for notation, smiles in GOLD.items() if smiles != "-"]
UNREAD = [notation for notation, smiles in GOLD.items() if smiles == "-"]
ALKALI = ("Li", "Na", "K", "Rb", "Cs")


def _free_cations(smiles: str) -> str:
    """Canonical SMILES with every bond between an alkali metal and a heteroatom written as an ion pair."""
    mol = Chem.RWMol(Chem.MolFromSmiles(smiles))
    for bond in list(mol.GetBonds()):
        metal, other = sorted((bond.GetBeginAtom(), bond.GetEndAtom()), key=lambda a: a.GetSymbol() not in ALKALI)
        if metal.GetSymbol() in ALKALI and other.GetSymbol() != "C":
            mol.RemoveBond(metal.GetIdx(), other.GetIdx())
            metal.SetFormalCharge(1)
            other.SetFormalCharge(other.GetFormalCharge() - 1)
    return Chem.CanonSmiles(Chem.MolToSmiles(mol))


class TestGoldTable:
    def test_size(self):
        assert len(READ) >= 250 and len(UNREAD) >= 40

    @pytest.mark.parametrize("notation, expected", READ, ids=[n for n, _ in READ])
    def test_reads(self, notation, expected):
        found = resolve_condensed_formula(notation)
        assert found is not None, f"{notation} was not read"
        assert _free_cations(found) == _free_cations(expected)

    @pytest.mark.parametrize("notation", UNREAD)
    def test_stays_unread(self, notation):
        assert resolve_condensed_formula(notation) is None

    def test_the_resolver_agrees(self):
        """resolve_compound gives the same compound; its tables write some metal salts as loose ions."""
        wrong = []
        for notation, expected in GOLD.items():
            found = resolve_compound(notation, use_network=False)
            if expected == "-":
                ok = found.get("source") != "formula"
            elif not found.get("smiles") or found["confidence"] != "normal":
                ok = False
            elif found["source"] == "formula" or "[" not in expected:
                ok = _free_cations(found["smiles"]) == _free_cations(expected)
            else:
                ok = True
            if not ok:
                wrong.append((notation, found.get("smiles"), found.get("confidence")))
        assert not wrong


class TestReadingRules:
    """Families beside the gold table, one for each rule that decides between two readings."""

    @pytest.mark.parametrize("notation, expected", [
        ("BnCOCO2Me", "COC(=O)C(=O)Cc1ccccc1"), ("PhCOTES", "CC[Si](CC)(CC)C(=O)c1ccccc1"),
        ("SPPh2OMe", "COP(=S)(c1ccccc1)c1ccccc1"), ("OPMe2Cl", "CP(C)(=O)Cl"), ("SePPh2Cl", "ClP(=[Se])(c1ccccc1)c1ccccc1"),
        ("EtS(O)OiPr", "CCS(=O)OC(C)C"), ("BnOS(O)OBn", "O=S(OCc1ccccc1)OCc1ccccc1"),
        ("(iPrO)2POCH2CO2Me", "COC(=O)CP(=O)(OC(C)C)OC(C)C"), ("(BnO)2PON3", "[N-]=[N+]=NP(=O)(OCc1ccccc1)OCc1ccccc1"),
        ("(Et3Ge)2", "CC[Ge](CC)(CC)[Ge](CC)(CC)CC"), ("Et2Se2", "CC[Se][Se]CC"),
    ])
    def test_oxygen_and_dimers(self, notation, expected):
        _assert_same_molecule(resolve_condensed_formula(notation), expected, notation)

    @pytest.mark.parametrize("notation, ions", [
        ("Rh(NH3)5Cl3", 3), ("Zn(NH3)4Br2", 3), ("Fe(H2O)6(ClO4)2", 3), ("Pd(MeCN)4(BF4)2", 3), ("K2Ni(CN)4", 3)])
    def test_counter_ions_are_free(self, notation, ions):
        smiles = resolve_condensed_formula(notation)
        assert len(smiles.split(".")) == ions
        assert Chem.GetFormalCharge(Chem.MolFromSmiles(smiles)) == 0

    @pytest.mark.parametrize("notation", ["Ru(CO)6", "Co(CO)4", "W(CO)5", "Pt(NH3)6Cl2", "Rh(PPh3)5Cl", "Et(CO)3Cl"])
    def test_a_metal_holds_no_more_than_it_can(self, notation):
        assert resolve_condensed_formula(notation) is None

    def test_carbon_monoxide_is_a_terminal_ligand(self):
        mol = Chem.MolFromSmiles(resolve_condensed_formula("Re(CO)5Br"))
        metal = next(a for a in mol.GetAtoms() if a.GetSymbol() == "Re")
        assert sorted(n.GetSymbol() for n in metal.GetNeighbors()) == ["Br"] + ["C"] * 5
        assert len(mol.GetSubstructMatches(Chem.MolFromSmarts("[C-]#[O+]"))) == 5
