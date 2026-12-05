"""Read the native reaction atom pairs from a saved drawing."""
import xml.etree.ElementTree as ET

import pytest

from cdxml_toolkit.mcp_runtime.figure_draw import draw_figure


def _brief(smiles):
    return {
        'species': [{'id': str(i), 'smiles': s} for i, s in enumerate(smiles)],
        'steps': [{'substrates': [str(i)], 'products': [str(i + 1)]} for i in range(len(smiles) - 1)],
    }


def _pair_indices(root, step):
    # Fragment nodes follow the input atom order for these undecorated structures.
    def node_ids(role):
        fragment_id = step.get(role)
        return [node.get('id') for node in root.find(f'.//fragment[@id="{fragment_id}"]').findall('n')]

    reactants = node_ids('ReactionStepReactants')
    products = node_ids('ReactionStepProducts')
    values = iter(step.attrib['ReactionStepAtomMap'].split())
    return {(reactants.index(a), products.index(b)) for a, b in zip(values, values, strict=True)}


def test_draw_preserves_pairs_including_shared_intermediate(tmp_path):
    # A shared intermediate with symmetry still has a known mapping from the caller.
    brief = _brief(['[CH3:3][CH2:9][OH:2]', '[CH3:9][O:2][CH3:3]', '[OH:2][CH2:3][CH3:9]'])
    path = tmp_path / 'mapped.cdxml'
    result = draw_figure(brief, str(path))
    assert result['ok'] and result['checks_passed'] and result['balanced']
    root = ET.parse(path)
    first, second = root.findall('.//step')
    assert _pair_indices(root, first) == {(0, 2), (1, 0), (2, 1)}
    assert _pair_indices(root, second) == {(0, 2), (1, 0), (2, 1)}


@pytest.mark.parametrize('smiles', [
    ['[CH3:1][OH:1]', '[CH2:1]=O'],      # duplicate on one side
    ['[CH3:1][OH:2]', '[CH2:1]=O'],      # map 2 has no partner
    ['[CH3:1][OH:2]', '[CH2:2]=[O:1]'], # changes the element
    ['[H:7][O:2]C', 'C[O:2][H:7]'],     # RDKit's drawing path removes ordinary H
])
def test_draw_refuses_unrepresentable_atom_maps(smiles, tmp_path):
    path = tmp_path / 'invalid.cdxml'
    result = draw_figure(_brief(smiles), str(path))
    assert not result['ok']
    assert 'atom map' in ' '.join(result['errors']).lower()
    assert not path.exists()


def test_partial_maps_with_scalar_species_ids(tmp_path):
    brief = {
        'species': [{'id': 'starting-material', 'smiles': 'C[OH:4]'},
                    {'id': 'product', 'smiles': '[O:4]=C'}],
        'steps': [{'substrates': 'starting-material', 'products': 'product'}],
    }
    path = tmp_path / 'partial.cdxml'
    result = draw_figure(brief, str(path))
    assert result['ok'], result
    root = ET.parse(path)
    assert _pair_indices(root, root.find('.//step')) == {(1, 0)}


def test_compact_render_scheme_writes_native_atom_ids(tmp_path):
    from cdxml_toolkit.mcp_runtime.official_overrides import render_scheme

    path = tmp_path / 'compact.cdxml'
    render_scheme(compact_text='a{C[OH:4]} --> b{[O:4]=C}', output_path=str(path))
    root = ET.parse(path)
    assert _pair_indices(root, root.find('.//step')) == {(1, 0)}


def test_renderer_writes_native_atom_ids_for_each_section():
    from cdxml_toolkit.render.parser import parse_yaml
    from cdxml_toolkit.render.renderer import render

    scheme = parse_yaml("""
layout: stacked-rows
structures:
  a: {smiles: 'C[OH:4]'}
  b: {smiles: '[O:4]=C'}
sections:
  - steps: [{substrates: [a], products: [b]}]
  - steps: [{substrates: [b], products: [a]}]
""")
    root = ET.fromstring(render(scheme))
    first, second = root.findall('.//step')
    assert _pair_indices(root, first) == {(1, 0)}
    assert _pair_indices(root, second) == {(0, 1)}
