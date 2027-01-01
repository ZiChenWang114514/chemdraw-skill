"""Tests for the generic result post-conditions."""

import pytest

from cdxml_toolkit import postconditions as pc



class TestChanged:
    def test_real_edit_passes(self):
        assert pc.check_changed("CCO", "CCN").ok

    def test_noop_fails_even_with_different_spelling(self):
        result = pc.check_changed("OCC", "C(O)C")
        assert not result.ok and result.code == "no_change"


class TestConnectedMetal:
    def test_lone_palladium_with_four_phosphines_fails(self):
        ligand = "P(c1ccccc1)(c1ccccc1)c1ccccc1"
        result = pc.check_connected_metal("[Pd]." + ".".join([ligand] * 4))
        assert not result.ok and result.code == "disconnected_organometallic"

    def test_salt_and_bonded_complex_pass(self):
        assert pc.check_connected_metal("[K+].[K+].[O-]C([O-])=O").ok
        assert pc.check_connected_metal("CC(=O)O[Cu]OC(C)=O").ok
        assert pc.check_connected_metal("[Mg].BrCC").ok


class TestFormula:
    def test_formula_parser(self):
        assert pc.formula_counts("Ca(OH)2") == {"Ca": 1, "O": 2, "H": 2}
        assert pc.hill_formula(pc.formula_counts("BrC4H9")) == "C4H9Br"
        with pytest.raises(ValueError):
            pc.formula_counts("C4H9Br!")

    def test_match(self):
        assert pc.check_formula("C4H9Br", "CC(C)(C)Br").ok
        assert pc.check_formula({"C": 2, "H": 6, "O": 1}, "CCO").ok

    def test_mismatch(self):
        result = pc.check_formula("C4H9Br", "CCBr")
        assert not result.ok and result.details == {"expected": "C4H9Br", "actual": "C2H5Br"}


class TestPayload:
    def test_failure_payload(self):
        failed = pc.check_changed("CCO", "CCO")
        payload = pc.failure_payload(failed, {"smiles": "CCO"}, hint="Name a different atom.")
        assert payload["ok"] is False
        assert payload["error"]["code"] == "postcondition_failed"
        assert payload["error"]["postcondition"] == "no_change"
        assert payload["error"]["hint"] == "Name a different atom."
        assert payload["rejected_result"] == {"smiles": "CCO"}

    def test_payload_rejects_passed_result_and_first_failure(self):
        with pytest.raises(ValueError):
            pc.failure_payload(pc.check_changed("CCO", "CCN"))
        assert pc.first_failure(pc.check_changed("C", "N")) is None
        assert pc.first_failure(pc.check_changed("C", "N"), pc.check_changed("C", "C")).code == "no_change"
