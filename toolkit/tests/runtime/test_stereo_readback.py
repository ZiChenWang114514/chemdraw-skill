"""Chemical identity at CDXML read-back boundaries."""
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest
from rdkit import Chem
from rdkit.Chem import rdChemReactions

from cdxml_toolkit.cdxml_builder import mol_to_cdxml
from cdxml_toolkit.chemistry_semantics import semantic_key
from cdxml_toolkit.mcp_runtime.live_chemdraw import _extract_smiles_from_objects
from cdxml_toolkit.mcp_runtime.office_objects import _object_structures
from cdxml_toolkit.mcp_runtime.report_tools import export_structures, molecule_report
from cdxml_toolkit.perception.reaction_parser import SpeciesDescriptor, _build_reaction_smiles
from cdxml_toolkit.rdkit_utils import frag_to_smiles, frag_to_smiles_resolved


@pytest.mark.parametrize("group", ["o1", "&1"])
def test_readers_preserve_enhanced_stereo_and_avoid_absolute_identifiers(group, tmp_path):
    absolute = "F[C@H](Cl)Br"
    source = f"{absolute} |{group}:1|"
    xml = mol_to_cdxml(source)
    node = ET.fromstring(xml).find(".//fragment")
    path = tmp_path / "sample.cdxml"
    path.write_text(xml)
    expected = semantic_key(Chem.MolFromSmiles(source))
    detected = [
        _object_structures(xml)["structures"][0]["smiles"],
        _extract_smiles_from_objects(None, xml),
        _extract_smiles_from_objects(SimpleNamespace(SMILES=absolute), xml),
        frag_to_smiles(node),
        frag_to_smiles_resolved(node),
    ]
    assert [semantic_key(Chem.MolFromSmiles(s)) for s in detected] == [expected] * len(detected)
    export = export_structures(str(path))
    report = molecule_report([{"file": str(path)}])
    for result, row in [(export, export["structures"][0]), (report, report["results"][0])]:
        assert row["inchi"] is None and row["inchikey"] is None
        assert any("InChI" in w and "stereo" in w for w in result["warnings"])
        assert semantic_key(Chem.MolFromSmiles(row["smiles"])) == expected


def test_live_returns_native_selection_when_snapshot_describes_another_molecule():
    assert _extract_smiles_from_objects(SimpleNamespace(SMILES="N"), mol_to_cdxml("F[C@H](Cl)Br |o1:1|")) == "N"


def test_reaction_group_indices_cross_components_and_arrow():
    source = ["F[C@H](Cl)Br |o1:1|", "C[C@H](N)O |o1:1|", "O[C@H](F)Cl |&1:1|"]
    species = [SpeciesDescriptor(smiles=s, role=("product" if i == 2 else "candidate"))
               for i, s in enumerate(source)]
    result = _build_reaction_smiles(species)
    assert result.count("|") == 2
    rxn = rdChemReactions.ReactionFromSmarts(result, useSmiles=True)
    assert sorted(semantic_key(m) for m in rxn.GetReactants()) == sorted(
        semantic_key(Chem.MolFromSmiles(s)) for s in source[:2])
    assert semantic_key(rxn.GetProductTemplate(0)) == semantic_key(Chem.MolFromSmiles(source[2]))


def test_unexpanded_generic_nickname_cannot_be_exported_as_carbon(tmp_path):
    xml = """<CDXML><page id="1"><fragment id="2">
        <n id="3" p="0 0" NodeType="GenericNickname" GenericNickname="CH2C(OH)2"/>
        <n id="4" p="15 0"/><b id="5" B="3" E="4"/></fragment></page></CDXML>"""
    path = tmp_path / "generic.cdxml"
    path.write_text(xml)
    export = export_structures(str(path))
    row = export["structures"][0]
    assert "*" in row["smiles"] and "CH2C(OH)2" in row["smiles"]
    assert all(row[k] is None for k in ("inchi", "inchikey", "mw", "exact_mass", "formula"))
    assert any("generic" in w for w in export["warnings"])
    assert _object_structures(xml)["structures"][0]["formula"] is None
    assert "*" in _extract_smiles_from_objects(None, xml)
    with pytest.raises(ValueError, match="generic"):
        molecule_report([{"file": str(path)}])


def test_public_bridge_file_read_and_smi_export_retain_the_group(tmp_path, monkeypatch):
    from cdxml_toolkit.chemdraw.chemscript_bridge import ChemScriptBridge

    base = "F[C@H](Cl)Br"
    expected = base + " |o1:1|"
    source, target = tmp_path / "either.cdxml", tmp_path / "either.smi"
    source.write_text(mol_to_cdxml(expected))
    # Native SMILES and InChI readers report the drawn enantiomer alone.
    bridge = object.__new__(ChemScriptBridge)
    def native(command, **args):
        if command == "convert":
            target.write_text(base + "\n")
        return {"ok": True, "smiles": base, "formula": "CHBrClF", "inchi": "same", "data": base,
                "name": "representative", "type": "structure"}
    monkeypatch.setattr(bridge, "_call", native)
    bridge.convert_file(str(source), str(target))
    assert target.read_text().strip() == expected
    assert bridge.write_data(str(source), "smiles") == expected
    info = bridge.get_info(str(source))
    assert info["smiles"] == expected and info["inchi"] is None
    with pytest.raises(ValueError, match="InChI"):
        bridge.write_data(str(source), "inchi")


def test_file_comparison_reports_actual_groups_even_if_native_reader_projects_them(tmp_path):
    from cdxml_toolkit.mcp_runtime.chemistry_compare import _compare_infos

    expected = ["F[C@H](Cl)Br |o1:1|", "F[C@H](Cl)Br |&1:1|"]
    paths = [tmp_path / f"{i}.cdxml" for i in range(2)]
    for path, smiles in zip(paths, expected):
        path.write_text(mol_to_cdxml(smiles))
    base = {"type": "structure", "smiles": "F[C@H](Cl)Br", "inchi": "absolute"}
    result, _ = _compare_infos(base, base, fingerprint="morgan", radius=2, n_bits=256,
                               raw=tuple(map(str, paths)))
    assert not result["exact_match"]
    for side, smiles in zip(("molecule_a", "molecule_b"), expected):
        assert result[side]["canonical_smiles"] == smiles
        assert result[side]["inchi"] is None


def test_sdf_export_corrects_flattened_identity_tags(tmp_path):
    mol = Chem.MolFromSmiles("F[C@H](Cl)Br |&1:1|")
    for tag in ("InChI", "InChIKey", "SMILES"):
        mol.SetProp(tag, "stale absolute representation")
    mol.SetProp("Sample", "retain")
    source, target = tmp_path / "in.sdf", tmp_path / "out.sdf"
    with Chem.SDWriter(str(source)) as writer:
        writer.write(mol)
    export_structures(str(source), output_path=str(target))
    exported = Chem.SDMolSupplier(str(target))[0]
    assert not exported.HasProp("InChI") and not exported.HasProp("InChIKey")
    assert exported.GetProp("Sample") == "retain"
    assert semantic_key(Chem.MolFromSmiles(exported.GetProp("SMILES"))) == semantic_key(mol)


def test_named_fragment_uses_actual_graph_and_keeps_the_attached_stereocenter(tmp_path):
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml, mol_to_atom_bond_dicts

    atoms, bonds = mol_to_atom_bond_dicts("F[C@H](Cl)Br")
    # Replace terminal bromide by a custom-named, physically expanded methoxy group.
    atoms[-1].update(is_abbreviation=True, abbrev_label="custom", abbrev_smiles="OC")
    atoms[0]["_source_cxsmiles"] = "F[C@H](Cl)OC"
    xml = build_molecule_cdxml(atoms, bonds)
    path = tmp_path / "expanded.cdxml"
    path.write_text(xml)
    expected = semantic_key(Chem.MolFromSmiles("F[C@H](Cl)OC"))
    assert semantic_key(Chem.MolFromSmiles(frag_to_smiles_resolved(ET.fromstring(xml).find(".//fragment")))) == expected
    row = export_structures(str(path))["structures"][0]
    assert semantic_key(Chem.MolFromSmiles(row["smiles"])) == expected
    assert row["formula"] == "C2H4ClFO" and row["inchikey"]


def test_wedge_end_and_begin_have_the_same_cip_when_endpoints_are_exchanged(tmp_path):
    from rdkit.Chem import rdCIPLabeler

    source = "[2H][C@H](F)Cl"
    xml = ET.fromstring(mol_to_cdxml(source))
    wedge = next(b for b in xml.iter("b") if b.get("Display", "").endswith("Begin"))
    b, e = wedge.get("B"), wedge.get("E")
    wedge.set("B", e)
    wedge.set("E", b)
    wedge.set("Display", wedge.get("Display").replace("Begin", "End"))
    path = tmp_path / "wedge-end.cdxml"
    path.write_text(ET.tostring(xml, encoding="unicode"))
    row = export_structures(str(path))["structures"][0]
    actual, expected = Chem.MolFromSmiles(row["smiles"]), Chem.MolFromSmiles(source)
    assert semantic_key(actual) == semantic_key(expected)
    for mol in (actual, expected):
        rdCIPLabeler.AssignCIPLabels(mol)
    assert sorted(a.GetProp("_CIPCode") for a in actual.GetAtoms() if a.HasProp("_CIPCode")) == [
        a.GetProp("_CIPCode") for a in expected.GetAtoms() if a.HasProp("_CIPCode")]


def test_native_unspecified_label_with_failed_expansion_stays_a_named_query(tmp_path, monkeypatch):
    from cdxml_toolkit.chemdraw.chemscript_bridge import ChemScriptBridge
    from cdxml_toolkit.perception.reaction_parser import _extract_from_cdxml

    # ChemDraw may change GenericNickname to Unspecified and insert its failed interpretation.
    # The visible caption belongs to the outer node, not to any atoms in the nested fragment.
    xml = """<CDXML><page id="1"><fragment id="2">
      <n id="3" p="0 0" NodeType="Unspecified" Warning="An atom in this label has an invalid valence.">
        <fragment id="6"><n id="7" p="0 0" Element="8"><t><s>OH</s></t></n></fragment>
        <t><s>CH2</s><s>C(OH)2</s></t>
      </n><n id="4" p="15 0"/><b id="5" B="3" E="4"/>
    </fragment></page></CDXML>"""
    path = tmp_path / "native.cdxml"
    path.write_text(xml)
    export = export_structures(str(path))
    row = export["structures"][0]
    assert all(row[k] is None for k in ("formula", "mw", "exact_mass", "inchi", "inchikey"))
    assert any("generic" in warning for warning in export["warnings"])
    smi = row["smiles"]
    assert "*" in smi and "CH2C(OH)2" in smi and "OHCH2" not in smi
    assert _object_structures(xml)["structures"] == [{"smiles": smi, "formula": None}]
    fragment = ET.fromstring(xml).find(".//fragment")
    assert frag_to_smiles_resolved(fragment) == smi
    bridge = object.__new__(ChemScriptBridge)
    monkeypatch.setattr(bridge, "_call", lambda *args, **kwargs: pytest.fail("native identity guess"))
    assert bridge.get_info(str(path))["smiles"] == bridge.write_data(str(path), "smiles") == smi
    reaction = tmp_path / "scheme.cdxml"
    reaction.write_text(xml.replace("</page>", '<arrow id="9" Tail3D="30 0 0" Head3D="60 0 0"/></page>'))
    species, warnings, _, _ = _extract_from_cdxml(str(reaction), use_network=False)
    assert species[0].smiles == smi
    assert any("generic" in warning for warning in warnings)


@pytest.mark.parametrize("label", [
    'NodeType="GenericNickname" GenericNickname="R1" Charge="1"/>',
    'NodeType="Unspecified" Charge="1"><fragment id="10"/><t><s>R1</s></t></n>',
])
def test_named_query_keeps_explicit_charge_in_fragment_reader(label):
    xml = f'<fragment id="1"><n id="2" p="0 0" {label}<n id="3" p="15 0"/><b id="4" B="2" E="3"/></fragment>'
    molecule = Chem.MolFromSmiles(frag_to_smiles(ET.fromstring(xml)))
    query = next(a for a in molecule.GetAtoms() if a.GetAtomicNum() == 0)
    assert query.GetFormalCharge() == 1 and query.GetProp("atomLabel") == "R1"
