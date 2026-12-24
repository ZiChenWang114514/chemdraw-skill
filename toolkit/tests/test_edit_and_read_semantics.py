"""Structure edits return the configuration asked for; the CDXML readers return the bonds and roles that are drawn."""

import itertools
import json
from pathlib import Path

import pytest
from rdkit import Chem

from cdxml_toolkit.chemistry_semantics import semantic_key, stereo_smiles
from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure
from cdxml_toolkit.mcp_runtime.figure_tools import rdkit_workbench
from cdxml_toolkit.mcp_runtime.official_overrides import parse_reaction, parse_scheme
from cdxml_toolkit.perception.reactant_heuristic import ReagentInfo, classify_reagents
from cdxml_toolkit.vision.stereo_audit import edit_structure

FERROCENE = "[Fe+2].c1cc[cH-]c1.c1cc[cH-]c1"
YLIDE = "C=P(c1ccccc1)(c1ccccc1)c1ccccc1"
PCC = "O=[Cr](=O)([O-])Cl.c1cc[nH+]cc1"
K2CO3 = "[K+].[K+].[O-]C(=O)[O-]"


def edit(smiles, operation="edit_structure", **options):
    return rdkit_workbench([{"smiles": smiles}], operation, options)["results"][0]


def same(a, b):
    return semantic_key(Chem.MolFromSmiles(a)) == semantic_key(Chem.MolFromSmiles(b))


@pytest.mark.parametrize("smiles,atom,flat", [
    ("C[C@H]1CC[C@H](O)CC1", 4, "CC1CCC(O)CC1"),
    ("C[C@H]1CC[C@@H](O)CC1", 1, "CC1CCC(O)CC1"),
    ("C[C@H]1C[C@H](O)C1", 3, "CC1CC(O)C1"),
    ("C/C=C/[C@H]1CC[C@H](O)CC1", 6, "C/C=C/C1CCC(O)CC1"),
    ("C[C@H](F)[C@@H](O)CC", 1, "CC(F)[C@@H](O)CC"),
])
def test_clearing_a_centre_never_leaves_a_mark_on_its_ring_partner(smiles, atom, flat):
    checked = edit(smiles, "set_stereo", configurations={str(atom): "unspecified"})
    assert same(checked["smiles"], flat) and same(checked["semantic_key"], flat)
    assert checked["diff"][0]["atom_index"] == atom and checked["diff"][0]["after"] == "unspecified"
    assert same(edit(smiles, set_stereo=[{"atom": atom, "label": "unspecified"}])["smiles"], flat)


@pytest.mark.parametrize("label", ["R", "S"])
@pytest.mark.parametrize("removal_first", [True, False, None])
def test_a_label_is_the_one_of_the_edited_structure(label, removal_first):
    ops = [{"op": "remove_atoms", "atoms": [0]}, {"op": "set_stereo", "atom": 2, "label": label}]
    options = ({"remove_atoms": [0], "set_stereo": [{"atom": 2, "label": label}]} if removal_first is None
               else {"ops": ops if removal_first else ops[::-1]})
    assert [a["cip"] for a in edit("BrCC(F)CO", **options)["atoms"] if a["cip"]] == [label]


@pytest.mark.parametrize("smiles,options,expected", [
    ("CC(Cl)=C(CO)CBr", {"remove_atoms": [7], "set_ez": [{"atoms": [1, 3], "geometry": "E"}]}, r"C/C(Cl)=C(/C)CO"),
    ("CCCC", {"set_bond": [{"atoms": [1, 2], "order": 2}], "set_ez": [{"atoms": [1, 2], "geometry": "E"}]}, "C/C=C/C"),
    ("CCCC", {"set_bond": [{"atoms": [1, 2], "order": 2}], "set_ez": [{"atoms": [2, 1], "geometry": "Z"}]}, r"C/C=C\C"),
    ("CC(N)CC", {"add_group": [{"atom": 1, "smiles": "[*]F"}], "set_stereo": [{"atom": 1, "label": "R"}]},
     "CC[C@](C)(N)F"),
    ("C/C=C/C=CC", {"set_ez": [{"atoms": [3, 4], "geometry": "Z"}]}, r"C/C=C/C=C\C"),
    ("CC(C)C", {"add_group": [{"atom": 0, "smiles": "[*]/C=C/F"}]}, "CC(C)C/C=C/F"),
    ("F/C(Cl)=C(/C)Br", {"remove_atoms": [0]}, r"C/C(Br)=C\Cl"),
    ("CC1CCC(O)CC1", {"set_stereo": [{"atom": 1, "label": "S"}, {"atom": 4, "label": "S"}]}, "C[C@H]1CC[C@@H](O)CC1"),
])
def test_skeleton_and_stereo_edits_combine(smiles, options, expected):
    assert same(edit(smiles, **options)["smiles"], expected)


@pytest.mark.parametrize("smiles,options", [
    ("CC(N)CC", {"remove_atoms": [2], "set_stereo": [{"atom": 1, "label": "R"}]}),
    ("CC=CC", {"remove_atoms": [0], "set_ez": [{"atoms": [1, 2], "geometry": "E"}]}),
    ("CC(N)CC", {"remove_atoms": [1], "set_stereo": [{"atom": 1, "label": "R"}]}),
    ("C[C@H](O)F |o1:1|", {"set_stereo": [{"atom": 1, "label": "S"}]}),
])
def test_a_label_the_result_cannot_have_is_refused(smiles, options):
    with pytest.raises(ValueError):
        edit(smiles, **options)


@pytest.mark.parametrize("smiles,atoms,forced,refused", [
    ("O=C1C=CC(=O)O1", [2, 3], "Z", "E"),
    ("C1CCCC=CC1", [4, 5], "Z", "E"),
    ("CC1=C(C)CCCC1", [1, 2], "Z", "E"),
    ("CC1=C(Cl)CCC1", [1, 2], "E", "Z"),
])
def test_a_small_ring_takes_only_the_geometry_it_has(smiles, atoms, forced, refused):
    assert same(edit(smiles, set_ez=[{"atoms": atoms, "geometry": forced}])["smiles"], smiles)
    with pytest.raises(ValueError, match=f"allows only '{forced}'"):
        edit(smiles, set_ez=[{"atoms": atoms, "geometry": refused}])


def test_the_geometry_of_a_small_ring_combines_with_other_edits():
    options = {"set_ez": [{"atoms": [3, 4], "geometry": "Z"}], "set_stereo": [{"atom": 7, "label": "R"}]}
    assert [a["cip"] for a in edit("C1CCC=CC1CC(F)Cl", **options)["atoms"] if a["cip"]] == ["R"]
    both = {edit("C1CCCC=CCC1", set_ez=[{"atoms": [4, 5], "geometry": g}])["smiles"] for g in "EZ"}
    assert len(both) == 2


def test_cutting_and_adding_bonds_keeps_the_geometry_of_a_centre():
    for tag, groups in itertools.product(("@", "@@"), itertools.permutations(["F", "Cl", "Br", "C"])):
        def centre(names):
            return f"{names[0]}[C{tag}]({names[1]})({names[2]}){names[3]}"

        for k, atom in enumerate((0, 2, 3, 4)):
            bare, other = list(groups), list(groups)
            bare[k], other[k] = "[H]", "I"
            assert edit_structure(centre(groups), remove_atoms=[atom]) == Chem.CanonSmiles(centre(bare))
            assert edit_structure(centre(groups), remove_atoms=[atom],
                                  add_group=[{"atom": 1, "smiles": "[*]I"}],
                                  set_bond=[{"atoms": [1, atom], "order": 0}]) == Chem.CanonSmiles(centre(other))


def test_smiles_of_a_donor_bond_keeps_the_arrow():
    for smiles in ("CP(C)(C)->[Pd](Cl)Cl", "c1ccn(->[Cu+2])cc1", "C[C@H](F)P(C)(C)->[Pd] |o1:1|"):
        mol = Chem.MolFromSmiles(smiles)
        assert same(stereo_smiles(mol), smiles)


def draw(tmp_path, substrates, product, above=(), below=()):
    species = [{"id": f"s{i}", "smiles": s} for i, s in enumerate(substrates)] + [{"id": "p", "smiles": product}]
    path = tmp_path / "scheme.cdxml"
    draw_figure({"species": species, "steps": [{"substrates": [s["id"] for s in species[:-1]], "products": ["p"],
                                                "above": list(above), "below": list(below)}]}, str(path), render=False)
    out = tmp_path / "reaction.json"
    parse_reaction(cdxml=str(path), output_path=str(out))
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.mark.parametrize("smiles,formula,warned", [
    (FERROCENE, "C10H10Fe", True),
    ("CC(C)(C)P(C(C)(C)C)(C(C)(C)C)->[Pd]", "C12H27PPd", False),
    ("CP(C)(C)->[Pd](Cl)Cl", "C3H9Cl2PPd", False),
])
def test_parse_scheme_reads_metal_bonds_as_drawn(tmp_path, smiles, formula, warned):
    drawn = draw_figure({"kind": "molecule", "species": [{"id": "a", "smiles": smiles}]},
                        str(tmp_path / "a.cdxml"), render=False)
    assert drawn["checks_passed"] is True
    parse_scheme(str(tmp_path / "a.cdxml"), str(tmp_path / "a.json"))
    data = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    (species,) = data["species"].values()
    assert same(species["smiles"], smiles) and species["formula"] == formula
    assert any("centre of several atoms" in w for w in data["warnings"]) is warned


def test_parse_reaction_reads_metal_bonds_as_drawn(tmp_path):
    data = draw(tmp_path, [FERROCENE], "CC(=O)[c-]1cccc1.[Fe+2].c1cc[cH-]c1")
    assert [s["formula"] for s in data["species"]] == ["C10H10Fe", "C12H12FeO"]
    assert "CH3]" not in data["reaction_smiles"]
    assert sum("centre of several atoms" in w for w in data["warnings"]) == 2


def test_the_centre_of_an_arene_is_no_atom_of_the_kept_geometry(tmp_path):
    data = draw(tmp_path, ["c1ccccc1.[Cr].[C-]#[O+].[C-]#[O+].[C-]#[O+]"], "Clc1ccccc1")
    (complex_,) = [s for s in data["species"] if s["role"] != "product"]
    assert complex_["formula"] == "C9H6CrO3" and "original_geometry" not in complex_


def test_parse_reaction_smiles_keeps_the_donor_arrow(tmp_path):
    data = draw(tmp_path, ["CP(C)(C1CCCC1)->[Pd]Cl"], "CP(C)C1CCCC1")
    left, right = data["reaction_smiles"].split(">>")
    assert same(left, "CP(C)(C1CCCC1)->[Pd]Cl") and same(right, "CP(C)C1CCCC1")


@pytest.mark.parametrize("substrate,product", [("CCO", "CC=O"), ("CO", "C=O"), ("CC#N", "CC(N)=O")])
def test_parse_reaction_takes_the_drawn_reactant_for_the_substrate(tmp_path, substrate, product):
    data = draw(tmp_path, [substrate], product, above=["PCC"], below=["CH2Cl2"])
    roles = {s["position"]: s["role"] for s in data["species"] if s["role"] != "product"}
    assert roles == {"reactant": "atom_contributing", "above_arrow": "non_contributing",
                     "below_arrow": "non_contributing"}
    assert [s["position"] for s in data["species"] if s["is_sm"]] == ["reactant"]


@pytest.mark.parametrize("listed,at_arrow,products,contributing", [
    (["CCO"], [PCC], "CC=O", ["CCO"]),
    (["O=Cc1ccccc1", YLIDE], ["C1CCOC1"], "C=Cc1ccccc1", ["O=Cc1ccccc1", YLIDE]),
    (["Brc1ccccc1", "C1COCCN1", K2CO3], ["C1COCCO1"], "c1ccc(N2CCOCC2)cc1", ["Brc1ccccc1", "C1COCCN1"]),
    (["Brc1ccccc1"], ["C1COCCN1", K2CO3], "c1ccc(N2CCOCC2)cc1", ["Brc1ccccc1", "C1COCCN1"]),
    (["Oc1ccccc1", "CI", K2CO3], ["CN(C)C=O"], "COc1ccccc1", ["Oc1ccccc1", "CI"]),
    (["O=C(O)c1ccccc1", "CO"], ["OS(=O)(=O)O"], "COC(=O)c1ccccc1", ["O=C(O)c1ccccc1", "CO"]),
    (["C=CCCCC", "Br"], [], "CC(Br)CCCC", ["C=CCCCC", "Br"]),
    (["CC(=O)c1ccccc1"], ["[Na+].[BH4-]", "CO"], "CC(O)c1ccccc1", ["CC(=O)c1ccccc1"]),
])
def test_roles_rest_on_the_drawn_reactants_and_on_atom_balance(listed, at_arrow, products, contributing):
    reagents = ([ReagentInfo(smiles=s, position="reactant") for s in listed]
                + [ReagentInfo(smiles=s, position="above_arrow") for s in at_arrow])
    classify_reagents(reagents, products)
    assert [r.smiles for r in reagents if r.classification == "atom_contributing"] == contributing


TEREPHTHALOYL, TEREPHTHALIC = "O=C(Cl)c1ccc(C(=O)Cl)cc1", "O=C(O)c1ccc(C(=O)O)cc1"
BENZYLAMINE, BISAMIDE = "NCc1ccccc1", "O=C(NCc1ccccc1)c1ccc(C(=O)NCc2ccccc2)cc1"
ET3N, DMAP, NMM = "CCN(CC)CC", "CN(C)c1ccncc1", "CN1CCOCC1"
MORPHOLINE, DCC = "C1COCCN1", "C(=NC1CCCCC1)=NC1CCCCC1"
TBTU = "CN(C)C(=[N+](C)C)On1nnc2ccccc21.F[B-](F)(F)F"


@pytest.mark.parametrize("reactants,helpers,product", [
    ([TEREPHTHALOYL, BENZYLAMINE], [ET3N], BISAMIDE),
    ([TEREPHTHALOYL, BENZYLAMINE], [DMAP, ET3N], BISAMIDE),
    ([TEREPHTHALOYL, BENZYLAMINE], ["Cc1cc(C)nc(C)c1"], BISAMIDE),
    ([TEREPHTHALIC, BENZYLAMINE], [DCC], BISAMIDE),
    ([TEREPHTHALIC, BENZYLAMINE], ["O=C(n1ccnc1)n1ccnc1"], BISAMIDE),
    (["O=C(O)CCc1ccccc1", MORPHOLINE], [TBTU, NMM], "O=C(CCc1ccccc1)N1CCOCC1"),
    (["Brc1ccc(Br)cc1", "OB(O)c1ccncc1"], [ET3N], "c1cc(-c2ccc(-c3ccncc3)cc2)ccn1"),
    (["Brc1ccccn1"], [ET3N], "c1ccc(-c2ccccn2)nc1"),
    (["Clc1nc(Cl)nc(Cl)n1", MORPHOLINE], [ET3N], "Clc1nc(N2CCOCC2)nc(N2CCOCC2)n1"),
    (["O=Cc1ccccc1", "CNC"], ["[Na+].CC(=O)O[BH-](OC(C)=O)OC(C)=O", ET3N], "CN(C)Cc1ccccc1"),
    (["O=C(O)c1ccccc1", "C1CCNCC1"], ["CN(C)C(=[N+](C)C)On1nnc2cccnc21.F[P-](F)(F)(F)(F)F"],
     "O=C(c1ccccc1)N1CCCCC1"),
    (["BrCc1ccccc1", "CN"], ["CCN(C(C)C)C(C)C"], "CN(Cc1ccccc1)Cc1ccccc1"),
    (["CC(=O)CCC(C)=O", "Nc1ccccc1"], [], "Cc1ccc(C)n1-c1ccccc1"),
    (["CC(=O)CC(C)=O", "NNc1ccccc1"], [], "Cc1cc(C)n(-c2ccccc2)n1"),
    (["CCCC=O", "NCc1ccccc1"], [ET3N], "CCCCN(CCCC)Cc1ccccc1"),
    (["CCCCC=O", "CCC[P+](c1ccccc1)(c1ccccc1)c1ccccc1.[Br-]"], [], "CCCCC=CCC"),
    (["O=Cc1ccccc1", "CCOC(=O)CC(C)=O", "NC(N)=O"], ["Cl"], "CCOC(=O)C1=C(C)NC(=O)NC1c1ccccc1"),
    (["O=Cc1ccc(C=O)cc1", YLIDE], [], "C=Cc1ccc(C=C)cc1"),
    (["BrCc1ccccc1", "c1ccncc1"], [], "c1ccc(C[n+]2ccccc2)cc1.[Br-]"),
    (["O=Cc1ccccc1", "[Li]CCCC"], [], "CCCCC(O)c1ccccc1"),
    (["CCCCCCOS(C)(=O)=O", "CCCC[N+](CCCC)(CCCC)CCCC.[F-]"], [], "CCCCCCF"),
    (["C=CC(C)=O", "CC(=O)CC(C)=O"], [ET3N], "CC(=O)CCC(C(C)=O)C(C)=O"),
    (["Nc1ccccc1", "CC(=O)OC(C)=O"], ["CC(=O)O"], "CC(=O)Nc1ccccc1"),
    (["O=Cc1ccccc1", "CC[P+](c1ccccc1)(c1ccccc1)c1ccccc1.[Br-]"], ["[Li]N([Si](C)(C)C)[Si](C)(C)C"], "CC=Cc1ccccc1"),
    (["C1=CCCCC1"], ["C[N+]1([O-])CCOCC1"], "OC1CCCCC1O"),
    (["CCOC(C)=O"], ["CC[O-].[Na+]"], "CCOC(=O)CC(C)=O"),
    (["CCOC(=O)CP(=O)(OCC)OCC", "O=Cc1ccccc1"], ["C1CCOC1"], "CCOC(=O)C=Cc1ccccc1"),
    (["CC#N", "CC(C)(C)O"], ["OS(=O)(=O)O"], "CC(=O)NC(C)(C)C"),
])
@pytest.mark.parametrize("position", ["reactant", "above_arrow"])
def test_a_helper_is_no_reactant_wherever_it_is_drawn(reactants, helpers, product, position):
    reagents = ([ReagentInfo(smiles=s, position="reactant") for s in reactants]
                + [ReagentInfo(smiles=s, position=position) for s in helpers])
    classify_reagents(reagents, product)
    assert [r.smiles for r in reagents if r.classification == "atom_contributing"] == reactants


@pytest.mark.parametrize("position", ["reactant", "above_arrow"])
def test_the_reactants_of_everyday_reactions_are_found(position):
    wrong = []
    for line in (Path(__file__).parent / "fixtures" / "reaction_roles.txt").read_text(encoding="utf-8").splitlines()[1:]:
        reactants, others, product = (part.split() for part in line.split("|"))
        reagents = ([ReagentInfo(smiles=s, position="reactant") for s in reactants]
                    + [ReagentInfo(smiles=s, position=position) for s in others])
        classify_reagents(reagents, product[0])
        found = [r.smiles for r in reagents if r.classification == "atom_contributing"]
        if found != reactants or any(r.classification == "unclassified" for r in reagents):
            wrong.append((line, found))
    assert wrong == []


@pytest.mark.parametrize("acid,partner,product", [
    ("CC(=O)O", "CCO", "CCOC(C)=O"),
    ("CC(=O)O", "OCc1ccccc1", "CC(=O)OCc1ccccc1"),
    ("O=CO", "CCO", "CCOC=O"),
    ("CC(=O)O", "Nc1ccccc1", "CC(=O)Nc1ccccc1"),
    ("O=CO", "Nc1ccccc1N", "c1ccc2[nH]cnc2c1"),
])
@pytest.mark.parametrize("at_arrow", [{"smiles": "OS(=O)(=O)O"}, {"name": "H 2 SO 4 (cat.)"}, {"name": "reflux, 2 h"}])
def test_an_acid_that_is_also_a_solvent_is_the_reactant_of_its_ester_or_amide(acid, partner, product, at_arrow):
    reagents = [ReagentInfo(smiles=acid, position="reactant"), ReagentInfo(smiles=partner, position="reactant"),
                ReagentInfo(position="above_arrow", **at_arrow)]
    classify_reagents(reagents, product)
    assert [r.smiles for r in reagents if r.classification == "atom_contributing"] == [acid, partner]


def test_no_helper_stands_in_for_a_reagent_known_only_by_name():
    reagents = [ReagentInfo(smiles="Cc1ccccc1", position="reactant"),
                ReagentInfo(smiles="Cl[Al](Cl)Cl", position="reactant"),
                ReagentInfo(name="SO2Cl2", position="above_arrow")]
    classify_reagents(reagents, "Cc1ccccc1Cl")
    assert [r.classification for r in reagents] == ["atom_contributing", "non_contributing", "unclassified"]


def test_the_coupling_reagent_is_not_the_starting_material(tmp_path):
    data = draw(tmp_path, [TEREPHTHALIC, BENZYLAMINE, DCC], BISAMIDE, below=["CH2Cl2"])
    assert [s["role"] for s in data["species"] if s.get("position") == "reactant"] == [
        "atom_contributing", "atom_contributing", "non_contributing"]
    assert [Chem.CanonSmiles(s["smiles"]) for s in data["species"] if s["is_sm"]] == [Chem.CanonSmiles(TEREPHTHALIC)]
