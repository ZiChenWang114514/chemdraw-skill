"""cdxml_toolkit.acs_builder: lone-pair placement, XML escaping, no overwrite, packaged tool."""
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit import acs_builder


def _root(text):
    return ET.fromstring(text.split("?>", 1)[1].split(">", 1)[1])  # skip the XML declaration and DOCTYPE


def _lone_pair_y(side):
    fig = acs_builder.Fig()
    pts = fig.mol("CO", at=(100, 100), lone_pairs=[(1, side)])
    texts = [t for t in _root(fig.to_cdxml()).iter("t") if t.get("InterpretChemically") == "no"]
    return pts[1][1], float(texts[-1].get("p").split()[1])


def test_lone_pairs_up_sit_above_and_down_below_the_atom():
    # CDXML y grows downward: "up" has the smaller y. The pair text baseline sits below its dots,
    # so compare against the atom label's own baseline (atom y + 3.5).
    atom_y, up = _lone_pair_y("up")
    _, down = _lone_pair_y("down")
    _, right = _lone_pair_y("right")
    assert up < atom_y < down
    assert up < right < down


def test_text_and_labels_are_xml_escaped():
    fig = acs_builder.Fig()
    fig.mol("[*:1]CC(=O)O", at=(100, 80), labels={1: 'R&D<"x">'})
    fig.text(50, 50, "A & B < C")
    fig.add_interaction((10, 10), (60, 10), label="H&<b")
    root = _root(fig.to_cdxml())
    assert any(n.get("GenericNickname") == 'R&D<"x">' for n in root.iter("n"))
    assert "A & B < C" in ["".join(t.itertext()) for t in root.iter("t")]


def test_write_refuses_an_existing_file(tmp_path):
    target = tmp_path / "a.cdxml"
    target.write_text("keep", encoding="utf-8")
    fig = acs_builder.Fig()
    fig.text(10, 10, "x")
    with pytest.raises(FileExistsError):
        fig.write(target)
    assert target.read_text(encoding="utf-8") == "keep"
    spec = {"objects": [{"type": "text", "at": [10, 10], "text": "x"}], "style": "wiley"}
    with pytest.raises(FileExistsError):
        acs_builder.build_from_spec(spec, target)
    assert target.read_text(encoding="utf-8") == "keep"


def test_build_acs_figure_uses_the_packaged_module(tmp_path):
    from cdxml_toolkit.mcp_runtime import tool_registry

    assert "skill" not in acs_builder.__file__.replace("\\", "/").split("/cdxml_toolkit/")[-1]
    result = tool_registry.build_acs_figure({"objects": [{"type": "text", "at": [10, 10], "text": "a & b"}]},
                                            output_path=str(tmp_path / "f.cdxml"))
    assert result["ok"] is True


@pytest.mark.parametrize(("smiles", "options"), [
    ("[13CH3]CO", {}), ("[2H]OC", {}),
    ("C[C@H](O)F |&1:1|", {}), ("C[C@H](O)F |o1:1|", {}),
    ("FC=CF", {}), ("F/C=C/F", {}), ("F/C=C\\F", {}),
    ("C[C@H](O)F", {"coords": [[0, 0], [15, 0], [20, 10], [20, -10]]}),
    ("C[C@H](O)F", {"flip": True}),
    ("[CH2]c1ccccc1", {"radicals": [0]}), ("C[O]", {}),
])
def test_acs_build_preserves_saved_molecule(smiles, options, tmp_path):
    from rdkit import Chem
    from cdxml_toolkit.chemistry_semantics import semantic_key

    path = tmp_path / "figure.cdxml"
    acs_builder.build_from_spec({"objects": [{"type": "molecule", "smiles": smiles, **options}]}, path)
    saved, = Chem.MolsFromCDXMLFile(str(path))
    assert semantic_key(saved) == semantic_key(Chem.MolFromSmiles(smiles))


def test_acs_labels_show_enhanced_stereo_and_isotopes():
    doc = acs_builder.build_from_spec({'objects': [
        {'type': 'molecule', 'smiles': 'C[C@H](O)F |&1:1|'},
        {'type': 'molecule', 'smiles': '[13CH3]CO'},
        {'type': 'molecule', 'smiles': '[2H]OC'},
    ]})
    root = ET.fromstring(doc)
    group = root.find('.//n[@EnhancedStereoType="And"]')
    assert group.get('ShowAtomEnhancedStereo', root.get('ShowAtomEnhancedStereo')) == 'yes'
    assert root.find('.//n[@Isotope="13"]/t/s[@face="64"]').text == '13'
    assert root.find('.//n[@Isotope="2"]/t/s').text == 'D'


def test_acs_refuses_coordinates_that_invert_a_specified_alkene(tmp_path):
    path = tmp_path / 'conflict.cdxml'
    spec = {'objects': [{'type': 'molecule', 'smiles': 'F/C=C/F',
                         'coords': [[-5, 5], [0, 0], [10, 0], [15, 5]]}]}
    with pytest.raises(ValueError, match='chemical_semantics_changed'):
        acs_builder.build_from_spec(spec, path)
    assert not path.exists()


@pytest.mark.parametrize(('smiles', 'coords', 'formula', 'element', 'isotope', 'charge'), [
    ('OC', [(0, 0), (20, 0)], 'OH', 8, 0, 0),
    ('CO', [(0, 0), (20, 0)], 'OH', 8, 0, 0),
    ('NC', [(0, 0), (20, 0)], 'NH2', 7, 0, 0),
    ('CNC', [(-15, 10), (0, 0), (15, 10)], 'NH', 7, 0, 0),
    ('CNC', [(-15, -10), (0, 0), (15, -10)], 'NH', 7, 0, 0),
    ('C[15NH3+]', [(0, 0), (20, 0)], '15NH3+', 7, 15, 1),
    ('[15NH3+]C', [(0, 0), (20, 0)], 'H315N+', 7, 15, 1),
    ('[13CH3]C', [(0, 0), (20, 0)], '13CH3', 6, 13, 0),
    ('O', [(0, 0)], 'OH2', 8, 0, 0),
])
def test_chemical_atom_labels_use_connection_order_and_automatic_alignment(
        smiles, coords, formula, element, isotope, charge):
    from cdxml_toolkit.cdxml_builder import build_molecule_cdxml
    from cdxml_toolkit.image.reaction_from_image import _build_fragment as reaction_fragment
    from cdxml_toolkit.image.structure_from_image import smiles_to_coords
    from cdxml_toolkit.render import renderer

    fig = acs_builder.Fig()
    fig.mol(smiles, at=(100, 100), coords=coords)
    data = smiles_to_coords(smiles)
    for atom, (x, y) in zip(data['atoms'], coords, strict=True):
        atom.update(x=x, y=y)
    docs = [fig.to_cdxml(), build_molecule_cdxml(data['atoms'], data['bonds']),
            renderer._build_fragment(data['atoms'], data['bonds'], renderer._IDGen())[0],
            reaction_fragment(data['atoms'], data['bonds'], renderer._IDGen())[0]]
    for doc in docs:
        node = ET.fromstring(doc).find(f'.//n[@Element="{element}"]')
        assert node is not None and int(node.get('Isotope', 0)) == isotope
        assert int(node.get('Charge', 0)) == charge
        text = node.find('t')
        assert ''.join(s.text for s in text.findall('s')) == formula
        # A charge stays behind the letter: such a label is stored as it reads, the others are turned by ChemDraw.
        reading_order = 'Right' if formula == 'H315N+' else None
        assert text.get('LabelJustification') == (reading_order or 'Auto')
        assert text.get('LabelAlignment') is None and node.get('LabelDisplay') == reading_order
        assert any(run.get('face') == '96' for run in text.findall('s'))


@pytest.mark.parametrize('name', ['C12-linker', 'C2H4(OH)2', 'ABC', 'R1', 'C10H21'])
@pytest.mark.parametrize('bond_x', [-20, 20])
def test_generic_names_retain_all_authored_groups(name, bond_x):
    fig = acs_builder.Fig()
    fig.mol('[*:1]C', at=(100, 100), coords=[(0, 0), (bond_x, 0)], labels={1: name})
    node = ET.fromstring(fig.to_cdxml()).find('.//n[@NodeType="GenericNickname"]')
    assert node.get('GenericNickname') == name
    assert node.get('LabelDisplay') == ('Right' if bond_x > 0 else 'Left')
    actual = ''.join(s.text or '' for s in node.findall('t/s'))
    assert actual == ('H21C10' if name == 'C10H21' and bond_x > 0 else name)
    if name == 'C12-linker':
        assert node.find('t/s').text == name


@pytest.mark.parametrize("smiles, radicals", [("[CH2]c1ccccc1", []), ("[CH2]c1ccccc1", [0]), ("[OH]", []), ("CC(C)O", [1])])
def test_one_dot_per_unpaired_electron(smiles, radicals):
    fig = acs_builder.Fig()
    fig.mol(smiles, at=(100, 100), radicals=radicals)
    root = _root(fig.to_cdxml())
    assert [g.get("SymbolType") for g in root.iter("graphic")] == ["Electron"]
    assert not any("\u2022" in "".join(t.itertext()) for t in root.iter("t"))
    if radicals == [1]:  # the atom gave up its hydrogen
        node, = [n for n in root.iter("n") if n.get("Radical")]
        assert "".join(node.find("t").itertext()) == "C" and node.get("NumHydrogens") in (None, "0")


def test_a_radical_needs_a_hydrogen_to_give_up():
    with pytest.raises(ValueError, match="no hydrogen to give up"):
        acs_builder.Fig().mol("CC(C)(C)O", at=(0, 0), radicals=[1])
@pytest.mark.parametrize("label, markup", [
    ("CO2-", "CO{sub:2}{sup:\u2212}"), ("NMe3+", "NMe{sub:3}{sup:+}"), ("R1", "R{sup:1}"), ("C10H21", "C{sub:10}H{sub:21}"),
    ("C12-linker", "C12-linker"),
])
def test_labels_get_their_sub_and_superscripts(label, markup):
    from cdxml_toolkit.acs_builder import formula_markup

    assert formula_markup(label) == markup
