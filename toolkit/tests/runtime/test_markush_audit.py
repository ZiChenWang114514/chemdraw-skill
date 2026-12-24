"""Cross-format checks for small patent claim graphs."""
from __future__ import annotations

import pytest
from rdkit import Chem

from cdxml_toolkit.markush.compile import capacity_warnings, compile_spec, enumerate_members


def _values(*choices, **kwargs):
    return {'values': list(choices), **kwargs}


@pytest.mark.parametrize('reverse,expected', [(False, 'FCOCNCl'), (True, 'FCONCCl')])
def test_adjacent_linkers_follow_declared_bonds_even_after_neighbour_expansion(reverse, expected):
    bonds = [['f', 'L1'], ['L1', 'L2'], ['L2', 'cl']]
    if reverse:
        bonds.reverse()
        bonds[1], bonds[2] = bonds[2], bonds[1]
    spec = {'version': 1, 'atoms': [{'id': 'f', 'element': 'F'}, {'id': 'L1', 'label': 'L^{1}'},
                                   {'id': 'L2', 'label': 'L^{2}'}, {'id': 'cl', 'element': 'Cl'}],
            'bonds': bonds, 'definitions': {'L1': _values('[*:1]CO[*:2]'), 'L2': _values('[*:1]CN[*:2]')}}
    assert enumerate_members(spec, 1)['members'] == [Chem.CanonSmiles(expected)]


def _ring(count, sites):
    return {'version': 1, 'fragments': [{'id': 'ph', 'template': 'benzene'}],
            'atoms': [{'id': 'cl', 'element': 'Cl'}], 'bonds': [['ph:1', 'cl']],
            'variable_position': [{'group': 'RB', 'label': '(R^{B})_{q}', 'count': 'q', 'on': sites}],
            'definitions': {'RB': _values('[*:1]F', count_range=count)}}


@pytest.mark.parametrize('count,sites', [([2, 3], ['ph:2']), ([2, 2], ['ph:1', 'ph:2', 'ph:4'])])
def test_capacity_counts_distinct_open_sites(count, sites):
    spec = _ring(count, sites)
    if len(sites) > 1:
        spec['variable_position'].append({'group': 'X', 'on': ['ph:2', 'ph:4']})
        spec['definitions']['X'] = _values('[*:1]O')
    warning, = capacity_warnings(spec)
    assert 'ph:2' in warning and 'RB' in warning and 'count_range' in warning
    result = enumerate_members(spec, 1)
    assert not result['members'] and 'ph:2' in result['failures'][0]
    assert result['failed_groups'] == sorted(spec['definitions'])


def test_feasible_substitutions_use_only_available_sites():
    spec = _ring([1, 2], ['ph:1', 'ph:2', 'ph:3'])
    spec['variable_position'].append({'group': 'X', 'on': ['ph:2']})
    spec['definitions']['X'] = _values('[*:1]O')
    spec['definitions']['RB']['count_range'] = [1, 1]
    result = enumerate_members(spec, 3)
    assert result['members'] and not result['failures']


def test_class_only_is_drawable_but_not_a_concrete_member():
    spec = _ring([1, 1], ['ph:2'])
    spec['definitions']['RB'] = {'text': 'C1-6 alkyl', 'values': []}
    assert not compile_spec(spec)['checks']
    result = enumerate_members(spec, 1)
    assert not result['members'] and result['undefined'] == ['RB']
    assert 'ph:2' in result['failures'][0] and 'values' in result['failures'][0]


def test_valence_failure_after_expansion_keeps_atom_and_label():
    spec = {'version': 1, 'atoms': [{'id': 'site', 'label': 'X'}, {'id': 'o', 'element': 'O'}],
            'bonds': [['site', 'o', 2]], 'definitions': {'X': _values('[*:1]F')}}
    result = enumerate_members(spec, 1)
    assert not result['members'] and result['failed_groups'] == ['X']
    assert 'site' in result['failures'][0] and 'X' in result['failures'][0]


@pytest.mark.parametrize('change,needle', [
    ({'atoms': []}, 'atom'),
    ({'atoms': [{'id': 'x', 'label': ''}]}, 'label'),
    ({'atoms': [{'id': 'x', 'label': 'R^{1'}]}, 'label'),
    ({'atoms': [{'id': 'x', 'element': 'N', 'h': -1}]}, 'h'),
    ({'atoms': [{'id': 'x', 'element': 'C', 'kind': 'variable_ring'}]}, 'label'),
    ({'atoms': [{'id': 'x', 'element': 'C', 'label': 'X'}]}, 'exactly one'),
    ({'atoms': None}, 'atoms'),
    ({'variable_position': [{'group': 'c', 'on': ['c']}]}, 'unique'),
    ({'variable_position': [{'group': 'R', 'on': ['c', 'c']}]}, 'distinct'),
    ({'variable_position': [{'group': 'R', 'on': ['ph:8']}],
      'fragments': [{'id': 'ph', 'template': 'benzene'}]}, 'locants'),
    ({'bonds': [['ph:1', 'ph:2']], 'fragments': [{'id': 'ph', 'template': 'benzene'}]}, 'twice'),
    ({'atoms': [{'id': 'c', 'element': 'C'}, {'id': 'a', 'label': 'A', 'kind': 'variable_ring',
                                               'members': ['c', 'c']}]}, 'distinct'),
    ({'definitions': {'Z': {'count_range': [2, 1]}}}, 'count_range'),
    ({'definitions': {'Z': {'values': 'C'}}}, 'values'),
])
def test_invalid_specs_get_the_same_repair_from_validate_and_compile(change, needle, tmp_path):
    import json
    from cdxml_toolkit.mcp_runtime.markush_tools import markush_compile, markush_validate

    path = tmp_path / 'input.json'
    path.write_text(json.dumps({'version': 1, 'atoms': [{'id': 'c', 'element': 'C'}], **change}))
    checked = markush_validate(str(path))
    assert not checked['ok'] and needle in ' '.join(checked['errors'])
    assert markush_compile(str(path), str(tmp_path / 'out'), render=False)['errors'] == checked['errors']
    assert not (tmp_path / 'out').exists()


@pytest.mark.parametrize('value', ['F', '[*:2]F', '[*:1]C[*:2]', '[*:1]', 'C[*:1]C', '[*:1]C.O', 'bad'])
def test_group_values_require_one_numbered_terminal_attachment(value):
    from cdxml_toolkit.markush.compile import SpecError

    spec = _ring([1, 1], ['ph:2'])
    spec['definitions']['RB']['values'] = [value]
    with pytest.raises(SpecError, match=r'RB.*ph:2.*\[\*:1\]'):
        compile_spec(spec)


def test_linker_needs_two_different_maps():
    from cdxml_toolkit.markush.compile import SpecError

    spec = {'version': 1, 'atoms': [{'id': 'x', 'label': 'L^1'}, {'id': 'a', 'element': 'C'},
                                   {'id': 'b', 'element': 'O'}], 'bonds': [['a', 'x'], ['x', 'b']],
            'definitions': {'L1': _values('[*:1]CC[*:1]')}}
    with pytest.raises(SpecError, match=r'L1.*x.*\[\*:2\]'):
        compile_spec(spec)


def _chain():
    return {'version': 1, 'atoms': [{'id': k, 'element': v} for k, v in zip('fabz', ['F', 'C', 'O', 'Cl'])],
            'bonds': [['f', 'a'], ['a', 'b'], ['b', 'z']],
            'link_nodes': [{'atom': 'a', 'min': 2, 'max': 3}, {'atom': 'b', 'min': 2, 'max': 2}]}


@pytest.mark.parametrize('link', [{'atom': 'f', 'min': 1, 'max': 2}, {'atom': 'a', 'min': 1, 'max': 2},
                                  {'atom': 'b', 'min': 1, 'max': 2, 'link_nodes': [{'atom': 'a'}]}])
def test_invalid_and_nested_link_nodes_are_not_silently_dropped(link):
    from cdxml_toolkit.markush.compile import SpecError
    spec = _chain()
    spec['link_nodes'][1] = link
    with pytest.raises(SpecError, match='link_nodes'):
        compile_spec(spec)


def test_chain_repeats_survive_export_and_sampling():
    from cdxml_toolkit.markush.cdxml_writer import write_cdxml
    from cdxml_toolkit.markush.compile import check_cxsmiles

    spec = _chain()
    out = compile_spec(spec)
    cx = out['cxsmiles']
    assert not out['checks'] and out['molblock'].count('LINKNODE') == 2
    assert check_cxsmiles(out['graph'], cx.replace('2.3.', '1.3.'))
    assert '2-3' in write_cdxml(out['graph'])
    assert set(enumerate_members(spec, 3)['members']) == {Chem.CanonSmiles(s) for s in ('FCCOOCl', 'FCCCOOCl')}


def test_readback_compares_site_identity_and_label_order():
    from cdxml_toolkit.markush.compile import check_cxsmiles

    spec = _ring([1, 2], ['ph:2', 'ph:4'])
    spec['atoms'].append({'id': 'x', 'label': 'X'})
    spec['bonds'].append(['ph:6', 'x'])
    out = compile_spec(spec)
    graph, cx = out['graph'], out['cxsmiles']
    assert check_cxsmiles(graph, cx.replace('RB', 'TEMP').replace('X', 'RB').replace('TEMP', 'X'))
    assert check_cxsmiles(graph, cx.rsplit(':', 1)[0] + ':0.1|')
    mol = Chem.MolFromMolBlock(out['molblock'], sanitize=False, removeHs=False)
    bond, = [b for b in mol.GetBonds() if b.HasProp('_MolFileBondEndPts')]
    assert bond.GetProp('_MolFileBondEndPts') == '(2 ' + ' '.join(
        str(int(n) + 1) for n in cx.rsplit(':', 1)[1].strip('|').split('.')) + ')'


def test_charges_survive_chemistry_and_label_export():
    from cdxml_toolkit.markush.cdxml_writer import write_cdxml
    from cdxml_toolkit.markush.draft_spec import classify

    spec = {'version': 1, 'atoms': [{'id': 'n', 'element': 'N', 'h': 3, 'charge': 1},
                                   {'id': 'r', 'label': 'R^{+}'}], 'bonds': [['n', 'r']]}
    out = compile_spec(spec)
    assert 'R+' in out['cxsmiles'] and 'CHG=1' in out['molblock']
    assert 'Charge="1"' in write_cdxml(out['graph'])
    assert classify('NH_{3}^{+}') == ('element', 'N', 3, 1)
    assert classify('O^-') == ('element', 'O', 0, -1)
