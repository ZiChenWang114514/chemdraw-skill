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
