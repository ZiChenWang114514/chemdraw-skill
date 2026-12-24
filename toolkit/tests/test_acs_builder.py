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
def _spec(*objects):
    return acs_builder.build_from_spec({"objects": list(objects)})


@pytest.mark.parametrize("displays", [{"0": "Bold"}, {"1": "WedgeBegin"}, {"3": "Dash"}, {"4": "Bold"}])
@pytest.mark.parametrize("labels", [None, {"1": "Ph"}])
def test_displays_change_only_the_named_bonds(displays, labels):
    from rdkit import Chem

    smiles = ("[*:1]" if labels else "C") + "[C@H](O)[C@@H](F)Cl"
    plain, styled = (Chem.MolsFromCDXML(_spec({"type": "molecule", "smiles": smiles, **extra}))
                     for extra in ({"labels": labels or {}}, {"labels": labels or {}, "displays": displays}))
    assert [Chem.MolToSmiles(m) for m in styled] == [Chem.MolToSmiles(m) for m in plain]
    assert Chem.MolToSmiles(plain[0]).count("@") >= 2


@pytest.mark.parametrize("molecule", [
    {"smiles": "[*:1][C@H](O)[C@@H](F)Cl", "labels": {"1": "Ph"}},
    {"smiles": "C[C@H](O)[C@@H](F)Cl"},
])
def test_a_display_that_inverts_a_centre_is_refused(molecule):
    from rdkit import Chem

    root = ET.fromstring(_spec({"type": "molecule", **molecule}))
    first = next(n for n in root.iter("fragment"))
    bond = next(k for k, b in enumerate(first.findall("b")) if "Wedge" in b.get("Display", ""))
    drawn = first.findall("b")[bond].get("Display")
    other = "WedgedHashBegin" if drawn == "WedgeBegin" else "WedgeBegin"
    # The bond list keeps the order of the SMILES; the centre may be either end of the bond.
    source = Chem.MolFromSmiles(molecule["smiles"]).GetBondWithIdx(bond)
    if source.GetBeginAtom().GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED:
        other = other.replace("Begin", "End")
    with pytest.raises(ValueError, match="chemical_semantics_changed"):
        _spec({"type": "molecule", **molecule, "displays": {str(bond): other}})


@pytest.mark.parametrize(("item", "message"), [
    ({"type": "molecule", "smiles": "CO", "lonepairs": [[1, "up"]]}, "lone_pairs"),
    ({"type": "molecule", "smiles": "CO", "displays": {"5": "Bold"}}, "below 1"),
    ({"type": "molecule", "smiles": "CO", "displays": {"0": "Thick"}}, "WedgeBegin"),
    ({"type": "molecule", "smiles": "[*:1]C", "labels": {"2": "Ph"}}, "dummy"),
    ({"type": "molecule", "smiles": "c1ccccc1", "ring_fills": [{"ring_index": 3}]}, "ring_index"),
    ({"type": "arrow", "from": [0, 0], "to": [50, 0], "kind": "curly"}, "equilibrium"),
    ({"type": "arrow", "from": [0, 0]}, "'to'"),
    ({"type": "orbital", "at": [0, 0], "orbital_type": "nonsense"}, "dz2"),
    ({"type": "orbital", "at": [0, 0], "kind": "p", "shaded": "striped"}, "unfilled"),
    ({"type": "ts_bracket", "box": [0, 0, 9, 9], "bracket_type": "Angle"}, "Square"),
    ({"type": "textbox", "at": [0, 0]}, "label_box"),
])
def test_unknown_input_is_refused_with_what_is_accepted(item, message):
    with pytest.raises(ValueError, match=message):
        _spec(item)


def test_top_level_typos_are_refused_and_comments_are_not():
    with pytest.raises(ValueError, match="objects"):
        acs_builder.build_from_spec({"objects": [], "widht": 3})
    acs_builder.build_from_spec({"objects": [], "_note": "a comment"})


def test_an_unlabelled_dummy_atom_is_reported():
    notes = []
    acs_builder.build_from_spec({"objects": [{"type": "molecule", "smiles": "[*:1]CC[*:2]", "labels": {"1": "Ph"}}]},
                                warnings=notes)
    assert len(notes) == 1 and "drawn as R" in notes[0]


def test_ts_bracket_is_upright_and_carries_charge_and_label():
    for box in ({"bbox": [10, 20, 80, 70]}, {"from": [10, 20], "to": [80, 70]}):
        page = ET.fromstring(_spec({"type": "ts_bracket", **box, "charge": "-", "label": "TS1"})).find("page")
        assert [g.get("BoundingBox") for g in page.findall("graphic")] == [
            "10.00 70.00 10.00 20.00", "80.00 20.00 80.00 70.00"]
        assert ["".join(t.itertext()) for t in page.findall("t")] == ["\u2021\u2212", "TS1"]


def test_documented_orbital_fields_reach_the_drawing():
    def orbital(**fields):
        page = ET.fromstring(_spec({"type": "orbital", "at": [60, 60], **fields})).find("page")
        return [(g.get("OrbitalType"), g.get("MajorAxisEnd3D")) for g in page.iter("graphic")]

    assert orbital(kind="p", angle=0, size=30) == [("p", "75.00 60.00 0")]
    assert orbital(kind="s", shaded="unfilled")[0][0] == "s"
    assert len(orbital(kind="p", shaded="unfilled")) == 2
    drawn = [tuple(orbital(kind=kind)) for kind in ("s", "p", "sp3", "dz2", "lobe", "dxy")]
    assert len(set(drawn)) == 6


def test_equilibrium_arrow_is_two_half_arrows():
    page = ET.fromstring(_spec({"type": "arrow", "from": [0, 0], "to": [50, 0], "kind": "equilibrium"})).find("page")
    heads = [(a.get("ArrowheadHead"), a.get("Head3D").split()[0]) for a in page.findall("arrow")]
    assert heads == [("HalfLeft", "50.00"), ("HalfLeft", "0.00")]


def test_every_object_of_a_figure_with_newman_projections_has_its_own_z():
    newman = {"type": "conformer", "kind": "newman", "at": [60, 60]}
    root = ET.fromstring(_spec(newman, {**newman, "at": [160, 60]}, {"type": "molecule", "smiles": "CCO", "at": [240, 60]}))
    stacked = [int(e.get("Z")) for e in root.iter() if e.get("Z")]
    assert len(stacked) == len(set(stacked))
    for projection in root.findall("page/fragment")[:2]:
        x, y = projection.find("n").get("p").split()[:2]
        disk = next(int(g.get("Z")) for g in root.iter("graphic")
                    if g.get("OvalType") == "Circle Filled" and g.get("Center3D").startswith(f"{x} {y}"))
        centre = projection.find("n").get("id")
        front = [int(b.get("Z")) for b in projection.findall("b") if b.get("B") == centre]
        rear = [int(b.get("Z")) for b in projection.findall("b") if b.get("B") != centre]
        assert sum(z > disk for z in front) == 3 and all(z < disk for z in rear)


def test_hapto_bond_is_a_plain_line_unless_a_dative_arrow_is_asked_for():
    chromium = {"type": "molecule", "smiles": "c1ccccc1.[Cr]([C-]#[O+])([C-]#[O+])[C-]#[O+]"}

    def bond(**fields):
        attachment = {"metal_atom": 6, "ligand_atoms": [0, 1, 2, 3, 4, 5], **fields}
        fragment = ET.fromstring(_spec({**chromium, "multi_attachments": [attachment]})).find("page/fragment")
        centre = fragment.find("n[@NodeType='MultiAttachment']").get("id")
        return centre, next(b for b in fragment.findall("b") if centre in (b.get("B"), b.get("E")))

    assert bond()[1].get("Order") is None and bond()[1].get("Display") is None
    centre, arrow = bond(bond_order="dative")
    assert arrow.get("B") == centre
    with pytest.raises(ValueError, match="bond_order"):
        bond(bond_order="dative", bond_display="Dash")


@pytest.mark.parametrize("molecule", [
    {"smiles": "*CC(*)c1ccccc1 |Sg:n:1,2,4,5,6,7,8,9:n:ht|"},
    {"smiles": "*CC(*)c1ccccc1", "repeat_unit": True},
    {"smiles": "*CC(*)c1ccccc1", "repeat_unit": {"atoms": [1, 2, 4, 5, 6, 7, 8, 9], "label": "n"}},
])
def test_polymer_repeat_unit_has_brackets_across_the_two_chain_bonds(molecule):
    page = ET.fromstring(_spec({"type": "molecule", **molecule})).find("page")
    assert len(page.findall("graphic[@BracketType='Square']")) == 2
    crossed = [c.get("BondID") for c in page.iter("crossingbond")]
    stars = {n.get("id") for n in page.iter("n") if "".join(n.itertext()).strip() == "*"}
    ends = {b.get("id") for b in page.iter("b") if stars & {b.get("B"), b.get("E")}}
    assert len(stars) == 2 and set(crossed) == ends
    assert ["".join(t.itertext()) for t in page.findall("t")] == ["n"]


def test_a_repeat_unit_needs_two_chain_bonds():
    with pytest.raises(ValueError, match="two bonds"):
        _spec({"type": "molecule", "smiles": "*CC", "repeat_unit": True})


def test_build_acs_figure_reports_labels_that_run_into_each_other(tmp_path):
    from cdxml_toolkit.mcp_runtime import tool_registry

    crowded = {"type": "chair", "at": [60, 60], "substituents": {"6": {"ax": "Br"}, "1": {"eq": "OH"},
                                                                 "3": {"eq": "CH2OAc"}, "2": {"ax": "CH2OAc"}}}
    result = tool_registry.build_acs_figure({"objects": [crowded]}, output_path=str(tmp_path / "f.cdxml"))
    assert any("Layout check" in warning for warning in result["warnings"])


def test_a_wedge_on_an_open_centre_is_drawn_and_reported():
    notes = []
    xml = acs_builder.build_from_spec({"objects": [
        {"type": "molecule", "smiles": "[*:1]C(O)[C@@H](F)Cl", "labels": {"1": "Ph"}, "displays": {"0": "WedgeEnd"}}]},
        warnings=notes)
    assert "WedgeEnd" in xml and len(notes) == 1 and "leaves open" in notes[0]


@pytest.mark.parametrize("smiles", [
    "CP(C)(C)->[Pd](Cl)Cl",
    "Cl[Pd](Cl)<-P(C)(C)C",
    "c1ccccc1P(c1ccccc1)(c1ccccc1)->[Pd]<-P(c1ccccc1)(c1ccccc1)c1ccccc1",
    "CC[P@](C)(c1ccccc1)->[Pd]Cl",
])
def test_donor_bond_is_drawn_from_the_donor_to_the_metal(smiles):
    figure = acs_builder.Fig()
    figure.mol(smiles)
    fragment = _root(figure.to_cdxml()).find(".//fragment")
    element = {n.get("id"): n.get("Element") for n in fragment.findall("n")}
    donors = [b for b in fragment.findall("b") if b.get("Order") == "dative"]
    assert len(donors) == smiles.count("->") + smiles.count("<-")
    assert all((element[b.get("B")], element[b.get("E")]) == ("15", "46") for b in donors)


def test_donor_bond_to_a_main_group_acid_is_refused_with_advice():
    with pytest.raises(ValueError, match="write an adduct of a main-group acid with charges"):
        acs_builder.Fig().mol("[NH3]->B(F)(F)F")
