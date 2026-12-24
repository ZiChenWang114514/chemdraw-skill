"""Structure edits either change exactly what was asked, or say that they did not."""

import json

import pytest
from rdkit import Chem

from cdxml_toolkit.naming import mol_builder
from cdxml_toolkit.naming.mol_builder import modify_molecule


def canonical(smiles):
    return Chem.CanonSmiles(smiles)


needs_name_engine = pytest.mark.skipif(
    mol_builder._try_validate("4-chlorobenzoic acid", use_network=False) is None,
    reason="no offline name-to-structure engine on this host",
)


@needs_name_engine
def test_adding_a_substituent_keeps_the_ones_already_there():
    result = modify_molecule(
        {"smiles": "OC(=O)c1ccc(Cl)cc1", "name": "4-chlorobenzoic acid"},
        "name_surgery", add=[{"locant": "2", "prefix": "fluoro"}],
    )
    assert result["ok"], result
    assert result["output_smiles"] == canonical("OC(=O)c1ccc(Cl)cc1F")


@needs_name_engine
def test_a_name_edit_that_moves_an_existing_substituent_is_rejected(monkeypatch):
    moved = {"ok": True, "name": "3-chloro-2-fluorobenzoic acid", "valid": True,
             "smiles": "O=C(O)c1cccc(Cl)c1F"}
    monkeypatch.setattr(mol_builder, "_modify_add", lambda *a, **k: moved)
    result = modify_molecule(
        {"smiles": "OC(=O)c1ccc(Cl)cc1", "name": "4-chlorobenzoic acid"},
        "name_surgery", add=[{"locant": "2", "prefix": "fluoro"}],
    )
    assert result["ok"] is False
    assert result["error"]["postcondition"] == "structure_not_preserved"
    assert result["rejected_result"]["output_smiles"] == canonical("O=C(O)c1cccc(Cl)c1F")


def test_an_edit_that_changes_nothing_is_not_a_success():
    result = modify_molecule({"smiles": "CCO"}, "set_smiles", new_smiles="OCC")
    assert result["ok"] is False
    assert result["error"]["postcondition"] == "no_change"


def test_a_pattern_with_several_sites_reports_every_product():
    result = modify_molecule({"smiles": "Oc1ccc(O)cc1C"}, "smarts", smarts="[c:1][OH]>>[c:1]OC")
    assert result["ok"]
    assert result["product_count"] == 2
    assert len(result["alternative_products"]) == 1
    assert any("2 different products" in w for w in result["warnings"])


def test_a_pattern_with_one_site_reports_one_product():
    result = modify_molecule({"smiles": "Oc1ccccc1"}, "smarts", smarts="[c:1][OH]>>[c:1]OC")
    assert result["ok"] and result["product_count"] == 1 and "warnings" not in result


def test_operation_names_are_matched_exactly_or_refused_with_suggestions():
    pytest.importorskip("mcp")
    from cdxml_toolkit.mcp_server import server

    assert server._normalize_operation("Name Surgery", None) == ("name_surgery", None)
    assert server._normalize_operation("BOC deprotection", None) == ("reaction", "BOC_deprotection")
    for vague in ("oxidation", "reduction", "amide", "Boc", "hydrolysis"):
        with pytest.raises(server.UnknownOperation) as error:
            server._normalize_operation(vague, None)
        assert error.value.suggestions, vague

    def call(*args):
        value = server.modify_molecule(*args)
        return json.loads(value) if isinstance(value, str) else value

    refused = call({"smiles": "C=CCO"}, "oxidation")
    assert refused["ok"] is False and refused["error"]["code"] == "unknown_operation"
    assert "epoxidation" in refused["error"]["suggestions"]

    matched = call({"smiles": "CC(C)(C)OC(=O)NCc1ccccc1"}, "BOC deprotection")
    assert matched["ok"] and matched["matched_reaction"] == "BOC_deprotection"


@pytest.mark.parametrize("name", ["ethanol", "sample A", "methanol"])
def test_display_name_does_not_replace_the_structure(name):
    result = modify_molecule({"smiles": "CCO"}, "set_name", new_name=name)
    assert result["ok"] and result["output_name"] == name
    assert result["output_smiles"] == "CCO" and result["diff"]["atom_changes"] == []


@pytest.mark.parametrize("base,edited", [
    ("L-alanine", "3-hydroxy-L-alanine"),
    ("D-alanine", "3-hydroxy-D-alanine"),
    ("N-methylaniline", "3-hydroxy-N-methylaniline"),
    ("tert-butylbenzene", "3-hydroxy-tert-butylbenzene"),
    ("(R)-2-chlorobutane", "(R)-2-chloro-3-hydroxybutane"),
    ("cis-1,2-dichlorocyclohexane", "cis-1,2-dichloro-3-hydroxycyclohexane"),
])
def test_name_prefix_survives_add_and_remove(base, edited):
    assert mol_builder._modify_add(base, "hydroxy", "3", False, False)["name"] == edited
    assert mol_builder._modify_remove(edited, "hydroxy", False, False)["name"] == base


@needs_name_engine
def test_hydroxylation_keeps_the_alanine_configuration():
    result = modify_molecule({"smiles": "C[C@H](N)C(=O)O", "name": "L-alanine"},
                             "name_surgery", add=[{"locant": "3", "prefix": "hydroxy"}])
    assert result["ok"], result
    assert result["output_smiles"] == canonical("N[C@@H](CO)C(=O)O")


def test_malformed_name_edit_names_the_missing_key():
    result = modify_molecule({"smiles": "CCO", "name": "ethanol"}, "name_surgery",
                             add=[{"locant": "2", "prefx": "chloro"}])
    assert not result["ok"] and "prefix" in result["error"]


@pytest.mark.parametrize("smiles,present,absent", [
    ("CC(=O)O", "carboxylic acid", "ketone"),
    ("CC(=O)N", "amide", "ketone"),
    ("CC=O", "aldehyde", "ketone"),
    ("O=C(c1ccccc1)c1ccccc1", "ketone", "aldehyde"),
    ("n1cnccc1", "pyrimidine", "pyrazine"),
    ("n1ccncc1", "pyrazine", "pyrimidine"),
    ("CB(O)O", "boronic acid", "boronate ester"),
])
def test_analysis_distinguishes_related_groups(smiles, present, absent):
    groups = modify_molecule({"smiles": smiles}, "analyze")["functional_groups"]
    assert present in groups and absent not in groups
