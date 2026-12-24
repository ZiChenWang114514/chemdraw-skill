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
    # The range belongs to the node: ChemDraw writes it after the brackets, as [CH2]2-3, and a count
    # of our own would be the same text twice.
    drawn = write_cdxml(out['graph'])
    assert 'LinkCountLow="2" LinkCountHigh="3"' in drawn and '>2-3<' not in drawn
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


def _drawing(spec, layout=None):
    from xml.etree import ElementTree as ET
    from cdxml_toolkit.markush.cdxml_writer import write_cdxml
    return ET.fromstring(write_cdxml(compile_spec(spec)['graph'], layout))


def _point(node):
    return tuple(map(float, node.get('p').split()))


@pytest.mark.parametrize('members', [['ph:1', 'ph:2'], ['ph:2', 'ph:1']])
def test_fused_circle_takes_the_outer_arc_in_either_member_order(members):
    spec = {'version': 1, 'fragments': [{'id': 'ph', 'template': 'cyclohexane'}],
            'atoms': [{'id': 'a', 'kind': 'variable_ring', 'label': 'A', 'members': members}]}
    layout = {'coords': {'ph:1': [42, 44], 'ph:2': [42, 56]},
              'circles': {'a': {'center': [50, 50], 'radius': 10}}}
    points = list(map(float, _drawing(spec, layout).find('.//curve').get('CurvePoints').split()))
    assert max(points[2::6]) > 59


def test_bonds_between_two_circles_meet_both_perimeters():
    spec = {'version': 1, 'atoms': [{'id': a, 'label': a, 'kind': 'variable_ring'} for a in 'AB'],
            'bonds': [['A', 'B']]}
    # Clear of the page margin, so that the drawing is not moved onto the page as a whole.
    layout = {'circles': {'A': {'center': [60, 80], 'radius': 14}, 'B': {'center': [116, 80], 'radius': 18}}}
    assert {_point(n) for n in _drawing(spec, layout).findall('.//n')} == {(74, 80), (98, 80)}


@pytest.mark.parametrize('kind', ['plain', 'fragment', 'circle'])
def test_auto_group_labels_clear_the_core_and_one_another(kind):
    import math
    if kind == 'fragment':
        spec = _ring([0, 3], [f'ph:{i}' for i in range(1, 7)])
    else:
        atom = {'id': 'a', 'element': 'C'} if kind == 'plain' else {'id': 'a', 'label': 'A', 'kind': 'variable_ring'}
        spec = {'version': 1, 'atoms': [atom], 'variable_position': [{'group': 'RB', 'on': ['a']}]}
    spec['variable_position'].append({'group': 'RC', 'on': spec['variable_position'][0]['on']})
    doc = _drawing(spec)
    text = [_point(n) for n in doc.findall('.//n[@GenericNickname]')]
    assert math.dist(*text) > 15
    for n in doc.findall('.//n'):
        if not n.get('GenericNickname'):
            assert min(math.dist(_point(n), t) for t in text) > 10


def test_long_left_label_does_not_swallow_its_bond_to_a_charged_atom():
    import math
    spec = {'version': 1, 'atoms': [{'id': 'r', 'label': 'R^{12}_{q}'},
                                   {'id': 'n', 'element': 'N', 'charge': 1, 'h': 3}],
            'bonds': [['r', 'n']]}
    doc = _drawing(spec)
    assert math.dist(*map(_point, doc.findall('.//n'))) > 14


def test_source_anchor_inside_variable_circle_is_preserved():
    spec = {'version': 1, 'atoms': [{'id': 'a', 'label': 'A', 'kind': 'variable_ring'}],
            'variable_position': [{'group': 'R', 'on': ['a']}]}
    layout = {'circles': {'a': {'center': [60, 60], 'radius': 15}},
              'groups': {'R': {'anchor': [70, 60], 'label': [100, 60]}}}
    assert _point(_drawing(spec, layout).find('.//n')) == (70, 60)


def test_auto_multibond_label_centres_the_whole_run_but_keeps_source_anchors():
    spec = _chain()
    del spec['link_nodes']
    spec['atoms'][1] = {'id': 'a', 'label': 'R^{12}_{q}'}
    offsets = []
    for layout in (None, {'coords': {'a': [60, 40]}}):
        node = _drawing(spec, layout).find('.//n[@GenericNickname]')
        offsets.append(_point(node)[0] - _point(node.find('t'))[0])
    assert offsets[0] > 9 and offsets[1] == pytest.approx(3.74)


def test_arc_outside_circle_cannot_erase_a_bond():
    spec = {'version': 1, 'atoms': [{'id': a, 'element': 'C'} for a in 'ab'],
            'bonds': [{'a': 'a', 'b': 'b', 'display': 'arc'}]}
    assert _drawing(spec).find('.//b') is not None


def test_required_substitution_on_an_unspecified_ring_is_never_dropped():
    spec = {'version': 1, 'atoms': [{'id': 'ring', 'kind': 'variable_ring', 'label': 'A'}],
            'variable_position': [{'group': 'R', 'on': ['ring']}],
            'definitions': {'A': _values('C1CCCCC1'), 'R': _values('[*:1]F')}}
    out = enumerate_members(spec, 1)
    assert not out['members'] and out['failed_groups'] == ['R']
    assert 'ring' in out['failures'][0] and 'R' in out['failures'][0]


@pytest.mark.parametrize('bad', ['R_{a\x01}', 'R^{}', 'R^{1})'])
def test_label_markup_cannot_break_the_drawing(bad):
    from cdxml_toolkit.markush.compile import SpecError

    with pytest.raises(SpecError, match='label'):
        _drawing({'version': 1, 'atoms': [{'id': 'x', 'label': bad}]})


def test_bad_valence_reports_claim_id():
    from cdxml_toolkit.markush.compile import SpecError

    with pytest.raises(SpecError, match='centre'):
        compile_spec({'version': 1, 'atoms': [{'id': 'centre', 'element': 'C', 'h': 5}]})


def test_overlapping_count_ranges_warn_about_unattainable_upper_counts():
    spec = _ring([1, 3], ['ph:1', 'ph:2'])
    warning, = capacity_warnings(spec)
    assert 'RB' in warning and '3' in warning and 'ph:2' in warning
    assert enumerate_members(spec, 1)['members']


def test_a_drawing_stands_clear_of_the_page_margin():
    """ChemDraw breaks a caption that begins inside the margin, which splits a label such as (R^A)_m
    over two lines, so the whole drawing is moved onto the page."""
    from xml.etree import ElementTree as ET
    from cdxml_toolkit.layout.reaction_cleanup import PAGE_MARGIN
    from cdxml_toolkit.markush.cdxml_writer import write_cdxml
    from cdxml_toolkit.render.renderer import content_bounds

    spec = {'version': 1, 'fragments': [{'id': 'bz', 'template': 'benzene'}],
            'atoms': [{'id': 'r', 'label': 'R^{1}'}], 'bonds': [['bz:4', 'r']],
            'variable_position': [{'group': 'RA', 'label': '(R^{A})_{m}', 'count': 'm', 'on': ['bz:1', 'bz:3']}]}
    page = ET.fromstring(write_cdxml(compile_spec(spec)['graph'])).find('page')
    left, top, _, _ = content_bounds(''.join(ET.tostring(el, encoding='unicode') for el in page))
    assert left >= PAGE_MARGIN - 0.01 and top >= PAGE_MARGIN - 0.01
    # A drawing that already stands clear keeps the coordinates it was given.
    far = {'coords': {f'bz:{i}': [100 + 10 * i, 100] for i in range(1, 7)}}
    kept = ET.fromstring(write_cdxml(compile_spec(spec)['graph'], far)).find('page')
    assert _point(kept.find('.//n')) == (110, 100)
