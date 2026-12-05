from pathlib import Path
from unittest import mock
import json
import pytest
from rdkit import Chem
from cdxml_toolkit.mcp_runtime import figure_validation as fv
from cdxml_toolkit.runtime_support import native_io
from cdxml_toolkit.mcp_runtime.official_overrides import draw_molecule


@pytest.mark.parametrize('filename,field', [
    ('reconstruction.cdxml', 'cdxml_sha256'), ('native.png', 'png_sha256'),
])
def test_published_case_matches_verified_bytes(filename, field):
    import hashlib
    case = Path(__file__).resolve().parents[2] / 'assets/readme/stereo-reconstruction'
    evidence = json.loads((case / 'verification.json').read_text(encoding='utf-8'))
    assert hashlib.sha256((case / filename).read_bytes()).hexdigest() == evidence[field]


@pytest.mark.parametrize('smiles,hydrogens,radicals', [
    ('CCN', 7, 0), ('CC[NH]', 6, 1), ('CC(=O)O', 4, 0),
    ('CC(=O)[O]', 3, 1), ('[2H]O[H]', 2, 0), ('[NH4+]', 4, 0),
])
def test_inventory_exposes_hydrogen_and_radical_changes(tmp_path, smiles, hydrogens, radicals):
    source = tmp_path / 'input.cdxml'
    source.write_text('<CDXML/>')
    molecule = Chem.MolFromSmiles(smiles)
    # Isolate inventory accounting from version-dependent CDXML parsing.
    with mock.patch.object(fv, 'read_molecules', return_value=[molecule]):
        observed = fv.inspect_document(source)['molecules'][0]
    assert observed['hydrogen_count'] == hydrogens
    assert observed['radical_electrons'] == radicals


def test_native_hydrogen_loss_cannot_be_accepted(tmp_path):
    source = tmp_path / 'input.cdxml'
    source.write_text('<CDXML/>')
    with mock.patch.object(fv, 'read_molecules', return_value=[Chem.MolFromSmiles('CCN')]):
        before = fv.inspect_document(source)
    with mock.patch.object(fv, 'read_molecules', return_value=[Chem.MolFromSmiles('CC[NH]')]):
        after = fv.inspect_document(source)
    result = fv.compare_inventories(before, after)
    assert result['status'] == 'changed'
    assert not result['composition_preserved']


@pytest.mark.parametrize('bom',[b'',b'\xef\xbb\xbf'])
def test_alias_normalized_only_in_staging(tmp_path,bom):
    source=tmp_path/'input.cdxml'
    source.write_bytes(bom+b'<?xml version="1.0" encoding="utf8"?><CDXML/>')
    original=source.read_bytes()
    with native_io.ascii_inputs([source]) as paths:
        assert b'encoding="UTF-8"' in paths[0].read_bytes()
    assert source.read_bytes()==original


def test_validation_report_with_no_native(tmp_path):
    source=tmp_path/'input.cdxml'
    draw_molecule({'smiles':'CCO'},str(source))
    fv.validate_figure(str(source),str(tmp_path/'check'))
    report=json.loads((tmp_path/'check/report.json').read_text())
    assert report['basic']['molecule_count']==1
    assert report['native']['status']=='not_run'
    assert report['source_unchanged']
    with pytest.raises(ValueError):fv.validate_figure(str(source),str(tmp_path/'check'))


def test_native_implicit_ligand_zero_is_not_dangling(tmp_path):
    source=tmp_path/'implicit.cdxml'
    source.write_text('<CDXML><page id="1"><fragment id="2"><n id="3" p="0 0" BondOrdering="0 4"/><n id="4" p="20 0"/><b id="5" B="3" E="4"/></fragment></page></CDXML>')
    assert fv.inspect_document(source)['molecule_count']==1


def test_native_failure_is_not_pass(tmp_path):
    source=tmp_path/'input.cdxml'
    draw_molecule({'smiles':'CCO'},str(source))
    with mock.patch.object(fv,'_worker',return_value={'ok':False,'error':{'code':'native_missing'}}):
        fv.validate_figure(str(source),str(tmp_path/'check'),native=True,cross_reader=True)
    report=json.loads((tmp_path/'check/report.json').read_text())
    assert report['native']['status']=='failed'
    assert report['cross_reader']['status']=='not_run'


def test_added_stereo_assignment_is_reported(tmp_path):
    a=tmp_path/'a.cdxml';b=tmp_path/'b.cdxml'
    draw_molecule({'smiles':'FC(Cl)Br'},str(a))
    draw_molecule({'smiles':'F[C@H](Cl)Br'},str(b))
    diff=fv.compare_inventories(fv.inspect_document(a),fv.inspect_document(b))
    assert diff['connectivity_preserved']
    assert not diff['semantic_inventory_preserved']
    assert diff['molecules'][0]['comparison']['stereo_changes'][0]['kind']=='added_assignment'


def test_cross_reader_compares_canonical_structures_not_smiles_text(tmp_path):
    source=tmp_path/'input.cdxml';draw_molecule({'smiles':'CCO'},str(source))
    with mock.patch.object(fv,'_worker',return_value={'ok':True,'result':{'outputs':{'molecule_a':{'canonical_smiles':'OCC'}}}}):
        result=fv._cross_reader(source,tmp_path)
    assert result['status']=='consistent'


def test_native_invalid_saved_xml_retains_failed_report(tmp_path):
    source=tmp_path/'input.cdxml';draw_molecule({'smiles':'CCO'},str(source))
    def broken(name,args):
        Path(args['output_path']).write_text('<broken')
        return {'ok':True}
    with mock.patch.object(fv,'_worker',side_effect=broken):
        fv.validate_figure(str(source),str(tmp_path/'check'),native=True)
    report=json.loads((tmp_path/'check/report.json').read_text())
    assert report['native']['status']=='failed'


def test_stereo_display_change_cannot_pass_as_layout(tmp_path):
    import xml.etree.ElementTree as ET
    from cdxml_toolkit.mcp_runtime.figure_tools import compose_chemical_figure
    source=tmp_path/'input.cdxml';draw_molecule({'smiles':'F[C@H](Cl)Br'},str(source))
    b=next(b for b in ET.parse(source).iter('b') if 'Wedge' in b.get('Display',''))
    manifest=tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'template_path':str(source),'edits':[{'id':b.get('id'),'display':'None'}]}))
    with pytest.raises(ValueError):compose_chemical_figure(str(manifest),str(tmp_path/'changed.cdxml'))
    assert not (tmp_path/'changed.cdxml').exists()


@pytest.mark.parametrize('attr', ['ReactionStepProducts', 'ReactionStepArrows', 'ReactionStepObjectsBelowArrow',
                                  'ReactionStepAtomMapManual'])
def test_basic_inspection_rejects_dangling_step_references(tmp_path, attr):
    source = tmp_path / 'step.cdxml'
    draw_molecule({'smiles': 'CCO'}, str(source))
    import xml.etree.ElementTree as ET
    tree = ET.parse(source)
    scheme = ET.SubElement(tree.getroot().find('page'), 'scheme')
    ET.SubElement(scheme, 'step', {attr: '917'})
    tree.write(source, encoding='utf-8')
    with pytest.raises(ValueError, match=attr):
        fv.inspect_document(source)


@pytest.mark.parametrize('render_ok', [True, False])
def test_preview_render_and_visual_review_are_separate(tmp_path, render_ok):
    from PIL import Image
    source = tmp_path / 'drawing.cdxml'
    draw_molecule({'smiles': 'CCO'}, str(source))
    target = tmp_path / 'report'

    def render(source, output):
        if not render_ok:
            raise RuntimeError('unavailable')
        Image.new('RGB', (10, 10), 'white').save(output)
        return str(output)

    fv.validate_figure(str(source), str(target), render_png=True, session=mock.Mock(render=render))
    report = json.loads((target / 'report.json').read_text())
    assert report['render']['status'] == ('rendered' if render_ok else 'failed')
    assert report['visual_review'] == ('pending' if render_ok else 'not_run')
    if render_ok:
        assert Path(report['render']['png_path']).is_file()


@pytest.mark.parametrize('references', ['1', '1 9'])
def test_step_atom_maps_require_atom_pairs(tmp_path, references):
    source = tmp_path / 'step.cdxml'
    source.write_text('<CDXML><page><fragment id="9"><n id="1" p="0 0"/></fragment>'
                      f'<scheme><step ReactionStepAtomMap="{references}"/></scheme></page></CDXML>')
    with pytest.raises(ValueError, match='ReactionStepAtomMap'):
        fv.inspect_document(source)


@pytest.mark.parametrize(('smiles', 'absolute', 'kind'), [
    ('N[C@@H](C)C(=O)O', 'S', 'absolute'),
    ('N[C@H](C)C(=O)O', 'R', 'absolute'),
    ('N[C@@H](C)C(=O)O |&1:1|', None, 'AND'),
    ('N[C@@H](C)C(=O)O |o1:1|', None, 'OR'),
    ('NC(C)C(=O)O', None, 'unspecified'),
    ('F[C@H]([2H])Cl', 'S', 'absolute'),
])
def test_saved_drawing_reports_each_center_configuration(tmp_path, smiles, absolute, kind):
    path = tmp_path / 'drawing.cdxml'
    draw_molecule({'smiles': smiles}, str(path))
    record, = fv.inspect_document(path)['molecules']
    center, = record['tetrahedral_centers']
    assert (center['cip'], center['scope']) == (absolute, kind)
    assert center['representative_cip'] == ('S' if kind in ('AND', 'OR') else None)
    assert record['smiles_roundtrip'] == 'preserved'
    assert fv.semantic_key(Chem.MolFromSmiles(record['smiles'])) == record['semantic_key']


def test_plain_smiles_cannot_confirm_an_enhanced_stereo_group(tmp_path):
    path = tmp_path / 'or.cdxml'
    draw_molecule({'smiles': 'N[C@@H](C)C(=O)O |o1:1|'}, str(path))
    raw = Chem.MolToSmiles(Chem.MolFromSmiles('N[C@@H](C)C(=O)O'))
    with mock.patch.object(fv, '_worker', return_value={
        'ok': True, 'result': {'outputs': {'molecule_a': {'canonical_smiles': raw}}}
    }):
        fragment, = fv._cross_reader(path, tmp_path)['fragments']
    assert fragment['status'] == 'unresolved'
    assert fragment['reason'] == 'reader_omitted_enhanced_stereo'


def test_unknown_substituent_cannot_establish_absolute_priority():
    mol = Chem.MolFromSmiles('F[C@](Cl)(Br)*')
    center, = fv._tetrahedral_centers(mol)
    assert center['specified'] and center['scope'] == 'unresolved_substituent'
    assert center['cip'] is None


@pytest.mark.parametrize('smiles,descriptor,inchikey', [
    ('C[C@@H](C(=O)O)N', 'S', 'QNAYBMKLOCPYGJ-REOHCLBHSA-N'),  # PubChem 5950
    ('C[C@H](C(=O)O)N', 'R', 'QNAYBMKLOCPYGJ-UWTATZPHSA-N'),   # PubChem 71080
    ('C([C@@H](C(=O)O)N)S', 'R', 'XUJNEKJLAYXESH-REOHCLBHSA-N'),  # PubChem 5862
])
def test_drawn_amino_acid_exports_match_pubchem(tmp_path, smiles, descriptor, inchikey):
    from cdxml_toolkit.mcp_runtime.report_tools import export_structures

    drawing = tmp_path / 'amino-acid.cdxml'
    output = tmp_path / 'amino-acid.smi'
    draw_molecule({'smiles': smiles}, str(drawing))
    export_structures(str(drawing), output_path=str(output))
    exported = Chem.MolFromSmiles(output.read_text().split()[0])
    assert Chem.MolToInchiKey(exported) == inchikey
    record, = fv.inspect_document(drawing)['molecules']
    assert record['smiles_roundtrip'] == 'preserved'
    center, = record['tetrahedral_centers']
    assert (center['cip'], center['scope']) == (descriptor, 'absolute')


@pytest.mark.parametrize('central_tag,expected', [('@@', 's'), ('@', 'r')])
def test_pseudoasymmetric_ring_reports_lowercase_cip(tmp_path, central_tag, expected):
    file = tmp_path / 'trimethylcyclohexane.cdxml'
    draw_molecule({'smiles': f'C[C{central_tag}H]1[C@H](C)CCC[C@@H]1C'}, str(file))
    mol, = fv.inspect_document(file)['molecules']
    assert sorted(site['cip'] for site in mol['tetrahedral_centers']) == ['R', 'S', expected]
    assert mol['smiles_roundtrip'] == 'preserved'
