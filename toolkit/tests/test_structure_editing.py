"""Structure edits either change exactly what was asked, or say that they did not."""

import json

import pytest
from rdkit import Chem

from cdxml_toolkit.mcp_runtime.figure_tools import rdkit_workbench
from cdxml_toolkit.vision.stereo_audit import edit_structure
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


@pytest.mark.parametrize("options,key", [
    ({"set_atom": [{"atom": 1, "elem": "N"}]}, "element"),
    ({"set_bond": [{"atom": [0, 1]}]}, "atoms"),
    ({"set_bond": [{"atoms": [0, 1], "order": 1.5}]}, "order"),
    ({"set_bond": [{"atoms": [0, 1], "oder": 2}]}, "order"),
    ({"add_group": [{"atom": 1, "smi": "*C"}]}, "smiles"),
    ({"remove_atoms": [{"index": 1}]}, "atom"),
    ({"set_ez": [{"atoms": [1, 2], "geom": "Z"}]}, "geometry"),
    ({"set_stereo": [{"stereo": "invert"}]}, "atom"),
    ({"set_stereo": [{"atom": 1, "stero": "clear"}]}, "stereo"),
    ({"ops": [{"op": "set_rs", "atom": 1}]}, "label"),
    ({"ops": [{"op": "invert"}]}, "atom"),
    ({"ops": [{"op": "clear_stereo", "atmo": 1}]}, "atom"),
    ({"ops": [{"op": "remove_atoms"}]}, "atoms"),
    ({"ops": [{"op": "set_bond", "atoms": [0]}]}, "atoms"),
    ({"ops": [{"op": "set_atom", "element": "N", "atom": -0.5}]}, "atom"),
    ({"set_atom": [{"atom": 1, "element": "C", "h": -1}]}, "h"),
])
def test_invalid_edit_identifies_the_argument(options, key):
    with pytest.raises(ValueError, match=key):
        edit_structure("C/C=C/C", **options)


def test_removing_the_last_atom_is_refused():
    with pytest.raises(ValueError, match="no atoms"):
        edit_structure("CCO", remove_atoms=[0, 1, 2])


@pytest.mark.parametrize("options", [
    {"set_stereo": [{"atom": "all", "stereo": "invert"}]},
    {"set_stereo": {"all": "invert"}},
    {"ops": [{"op": "invert", "atom": "all"}]},
])
def test_invert_all_preserves_double_bonds_and_open_centres(options):
    smi = "C/C=C/[C@H](F)[C@@H](O)C(Br)Cl"
    assert edit_structure(smi, **options) == canonical("C/C=C/[C@@H](F)[C@H](O)C(Br)Cl")
    with pytest.raises(ValueError, match="set_rs"):
        edit_structure("CCO", **options)


@pytest.mark.parametrize("source,options,expected", [
    ("CCO", {"set_atom": [{"atom": 1, "element": "C", "isotope": 13}]}, "C[13CH2]O"),
    ("[13CH3]C", {"set_atom": [{"atom": 0, "element": "N"}]}, "CN"),
    ("C[NH3+].[Cl-]", {"set_atom": [{"atom": 1, "element": "N", "charge": 0, "h": 2}],
                       "remove_atoms": [2]}, "CN"),
    ("CC", {"set_atom": [{"atom": 1, "element": "N", "h": 1}],
            "add_group": [{"atom": 1, "smiles": "*C"}]}, "CNC"),
    ("CCCC", {"set_bond": [{"atoms": [0, 3]}]}, "C1CCC1"),
    ("C1CCC1", {"set_bond": [{"atoms": [0, 3], "order": 0}]}, "CCCC"),
    ("c1ccccc1", {"set_atom": [{"atom": 1, "element": "N"}]}, "c1ccncc1"),
])
def test_atom_properties_and_ring_edits(source, options, expected):
    assert edit_structure(source, **options) == canonical(expected)


@pytest.mark.parametrize("source,product,kind", [
    ("C[C@H](N)C(=O)O", "CC(N)C(=O)O", "tetrahedral"),
    ("C/C=C/C", "CC=CC", "E/Z"),
    ("C[C@H](F)C(O)Cl", "CC(F)[C@H](O)Cl", "tetrahedral"),
])
def test_replacing_smiles_warns_about_lost_assignments(source, product, kind):
    result = modify_molecule({"smiles": source}, "set_smiles", new_smiles=product)
    assert result["ok"] and any(kind in w for w in result["warnings"])


@pytest.mark.parametrize("options,warning", [
    ({"set_stereo": {"1": "clear"}}, False),
    ({"ops": [{"op": "clear_stereo"}]}, False),
    ({"ops": [{"op": "set_atom", "atom": 3, "element": "O"}]}, True),
    ({"remove_atoms": [3]}, True),
    ({"set_stereo": {"1": "invert"}}, False),
    ({"set_atom": [{"atom": 3, "element": "Cl"}]}, False),
])
def test_only_unrequested_stereo_loss_warns(options, warning):
    result = rdkit_workbench(["C[C@H](O)F"], "edit_structure", options)
    assert any("tetrahedral" in w for w in result["warnings"]) == warning


def test_clearing_one_configuration_does_not_mask_the_loss_of_another():
    result = rdkit_workbench(["C[C@H](O)C=CC"], "edit_structure",
                             {"set_stereo": {"1": "clear"}, "set_ez": [{"atoms": [3, 4], "geometry": "E"}]})
    assert not result["warnings"]
    result = rdkit_workbench(["C[C@H](O)/C=C/C"], "edit_structure",
                             {"set_stereo": {"1": "clear"}, "set_bond": [{"atoms": [3, 4], "order": 1}]})
    assert "E/Z" in str(result["warnings"]) and "tetrahedral" not in str(result["warnings"])


def test_workbench_inverts_all_with_a_cip_diff():
    result = rdkit_workbench(["C[C@H](O)F"], "set_stereo", {"configurations": {"all": "invert"}})
    item = result["results"][0]
    assert item["connectivity_preserved"] and item["smiles"] == canonical("C[C@@H](O)F")
    assert item["diff"] == [{"atom_index": 1, "before": "R", "after": "S"}]


@pytest.mark.parametrize("operation", ["set_stereo", "edit_structure"])
def test_no_edit_arguments_are_refused(operation):
    with pytest.raises(ValueError, match="requires"):
        rdkit_workbench(["CCO"], operation)


@pytest.mark.parametrize("wedges,message", [
    ([{"atom": 1, "neighbor": 12, "kind": "hash"}], "neighbor"),
    ([{"atom": 1, "neighbor": 2, "kind": k} for k in ("wedge", "hash")], "conflict"),
    ([None], "atom"),
])
def test_bad_wedges_are_refused(wedges, message):
    with pytest.raises(ValueError, match=message):
        rdkit_workbench(["CC(N)C(=O)O"], "read_wedges", {
            "wedges": wedges, "positions": {0: (-1, 0), 1: (0, 0), 2: (0, -1), 3: (1, 0.5)}})


@pytest.mark.parametrize("operation", ["depict_like", "read_wedges"])
def test_drawing_tools_keep_relative_groups(operation):
    from PIL import Image
    options = ({"reference_image": Image.new("RGB", (200, 200), "white")} if operation == "depict_like" else
               {"wedges": [{"atom": 1, "neighbor": 2, "kind": "wedge"}],
                "positions": {0: (-1, 0), 1: (0, 0), 2: (0, -1), 3: (1, 0.5)}})
    result = rdkit_workbench(["C[C@H](O)F |o1:1|"], operation, options)
    assert "|o1:" in result["results"][0]["smiles"]


@pytest.mark.parametrize("name,substrate,partner,main,other", [
    ("suzuki_coupling", "Clc1ccc(Br)cc1", "OB(O)c1ccccc1", "Clc1ccc(-c2ccccc2)cc1", "Brc1ccc(-c2ccccc2)cc1"),
    ("suzuki", "Clc1ccc(Br)cc1", "OB(O)c1ccccc1", "Clc1ccc(-c2ccccc2)cc1", "Brc1ccc(-c2ccccc2)cc1"),
    ("suzuki_coupling", "Brc1ccc(I)cc1", "OB(O)c1ccccc1", "Brc1ccc(-c2ccccc2)cc1", "Ic1ccc(-c2ccccc2)cc1"),
    ("buchwald_amination", "Clc1ccc(Br)cc1", "CN", "CNc1ccc(Cl)cc1", "CNc1ccc(Br)cc1"),
    ("snar", "Clc1ccnc(F)c1", "CN", "CNc1cc(Cl)ccn1", "CNc1ccnc(F)c1"),
])
def test_named_site_preference_and_alternatives(name, substrate, partner, main, other):
    result = modify_molecule({"smiles": substrate}, "reaction", reaction_name=name, reagent={"smiles": partner})
    assert result["ok"], result
    assert result["output_smiles"] == canonical(main)
    assert [p["smiles"] for p in result["alternative_products"]] == [canonical(other)]
    assert result["product_count"] == 2 and "alternative_products" in str(result["warnings"])


@pytest.mark.parametrize("operation", ["smarts", "edit_smarts", "edit_structure"])
@pytest.mark.parametrize("source,smarts,main,others,fragments", [
    ("Cc1cc(F)ccc1F", "[c:1][F]>>[c:1][Cl]", "Cc1cc(Cl)ccc1F", ["Cc1cc(F)ccc1Cl"], []),
    ("CC(=O)OCC", "[C:1](=[O:2])[O:3][C:4]>>[C:1](=[O:2])[OH].[OH:3][C:4]", "CC(=O)O", [], ["CCO"]),
    ("COC", "[C:1][O:2][C:3]>>[C:1][OH:2].[C:3]O", "CO", [], ["CO"]),
    ("Fc1ccc(F)cc1", "[c:1][F]>>[c:1][Cl]", "Fc1ccc(Cl)cc1", [], []),
    ("FC[O-].[Na+]", "[C:1]F>>[C:1]Cl", "ClC[O-].[Na+]", [], []),
])
def test_smarts_outcomes_keep_fragments_together(operation, source, smarts, main, others, fragments):
    if operation == "smarts":
        result = modify_molecule({"smiles": source}, operation, smarts=smarts)
    else:
        result = rdkit_workbench([source], operation, {"smarts": smarts})
    assert result["ok"], result
    assert result.get("output_smiles", result.get("smiles")) == canonical(main)
    assert result["product_count"] == 1 + len(others)
    assert [p["smiles"] for p in result.get("alternative_products", [])] == list(map(canonical, others))
    assert result.get("coproducts", []) == fragments
    warnings = str(result.get("warnings", []))
    assert ("several sites" in warnings) == bool(others)
    assert ("coproducts" in warnings) == bool(fragments)


def test_named_smarts_uses_the_reagent_and_the_same_site_preference():
    result = modify_molecule({"smiles": "Clc1ccc(Br)cc1"}, "smarts", reaction_name="suzuki",
                             reagent={"smiles": "OB(O)c1ccccc1"})
    assert result["ok"] and result["output_smiles"] == canonical("Clc1ccc(-c2ccccc2)cc1")


def test_binary_reaction_preserves_relative_stereo_of_both_partners():
    result = modify_molecule({"smiles": "C[C@H](F)C(=O)O |o1:1|"}, "reaction",
                             reaction_name="amide_coupling", reagent={"smiles": "NC[C@H](O)C |&1:2|"})
    assert result["ok"] and len(Chem.MolFromSmiles(result["output_smiles"]).GetStereoGroups()) == 2


@pytest.mark.parametrize("reverse", [False, True])
def test_named_coupling_retains_the_counterion(reverse):
    pair = ["[Na+].[O-]C(=O)c1ccc(Br)cc1", "OB(O)c1ccccc1"]
    substrate, reagent = pair[::-1] if reverse else pair
    result = modify_molecule({"smiles": substrate}, "reaction", reaction_name="suzuki_coupling",
                             reagent={"smiles": reagent})
    assert result["output_smiles"] == canonical("[Na+].[O-]C(=O)c1ccc(-c2ccccc2)cc1")


def test_smarts_rejects_an_unchanged_product_in_the_workbench():
    with pytest.raises(ValueError, match="unchanged"):
        rdkit_workbench(["CCO"], "edit_smarts", {"smarts": "[C:1]>>[C:1]"})


def test_smarts_rejects_an_invalid_coproduct_instead_of_silently_discarding_it():
    result = modify_molecule({"smiles": "CO"}, "smarts", smarts="[C:1][O:2]>>[C:1].[OH5:2]")
    assert not result["ok"] and "valence" in result["error"]


@pytest.mark.parametrize("source,product,added,removed,delta,bonds", [
    ("CC", "CCO", ["hydroxy"], [], "+O", ["added"]),
    ("CCO", "CC", [], ["hydroxy"], "-O", ["removed"]),
    ("CCO", "CC=O", [], [], "-H2", ["order"]),
    ("C1CCCCC1", "CCCCCC", [], [], "+H2", ["removed"]),
    ("CCCC", "C1CCC1", [], [], "-H2", ["added"]),
    ("CC(=O)[O-].[Na+]", "CCC(=O)[O-].[Na+]", ["methyl"], [], "+CH2", ["added"]),
    ("CCO", "CCO.[Na+]", ["[Na+]"], [], "+Na", []),
    ("CCO", "[13CH3]CO", [], [], "+[13C], -C", []),
    ("CCO", "[2H]OCC", ["[2H]"], [], "+D, -H", ["added"]),
])
def test_mapped_edits_and_formula_agree(source, product, added, removed, delta, bonds):
    result = modify_molecule({"smiles": source}, "set_smiles", new_smiles=product)
    diff = result["diff"]
    assert diff["status"] == "completed", diff
    assert diff["atoms_added"] == added and diff["atoms_removed"] == removed
    assert diff["delta_formula"] == delta
    assert [change["kind"] for change in diff["bond_changes"]] == bonds
    query = Chem.MolFromSmarts(diff["mcs_smarts"])
    for side in ("input_smiles", "output_smiles"):
        assert Chem.MolFromSmiles(result[side]).HasSubstructMatch(query)
    if "[Na+]" in source:
        assert len(diff["atom_changes"]) == 1


def test_ambiguous_diff_warns_instead_of_guessing_a_fragment():
    result = modify_molecule({"smiles": "CO"}, "set_smiles", new_smiles="COCCO")
    assert result["diff"]["status"] == "partial"
    assert "ambiguous_atom_mapping" in str(result["warnings"])


def test_adding_a_group_and_reducing_a_bond_does_not_replace_oxygen():
    diff = modify_molecule({"smiles": "CC=O"}, "set_smiles", new_smiles="CC(O)C")["diff"]
    assert diff["atoms_added"] == ["methyl"] and diff["atoms_removed"] == []
    assert {c["kind"] for c in diff["bond_changes"]} == {"order", "added"}


@pytest.mark.parametrize("source,site,leaving", [
    ("C[C@H](F)Cl", 1, 2),
    ("C[C@](F)(I)Cl", 1, 2),
    ("F/C=C/Cl", 1, 0),
    ("F/C(Cl)=C(/C)I", 1, 0),
])
@pytest.mark.parametrize("cut_first", [False, True])
def test_ligand_replacement_keeps_its_spatial_position(source, site, leaving, cut_first):
    expected = edit_structure(source, set_atom=[{"atom": leaving, "element": "Br"}])
    cuts = [{"atoms": [site, leaving], "order": 0}] if cut_first else []
    edited = edit_structure(source, set_bond=cuts, remove_atoms=[leaving],
                            add_group=[{"atom": site, "smiles": "*Br"}])
    assert edited == expected and not edited["warnings"]


def test_an_absent_bond_cannot_be_cut():
    with pytest.raises(ValueError, match="not bonded"):
        edit_structure("CCO", set_bond=[{"atoms": [0, 2], "order": 0}])
