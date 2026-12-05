"""Check the styled figure against the atom maps in the caller's original brief."""
from ..render import atom_maps


def preserve_input_maps(cdxml, brief):
    from .figure_draw import _as_list

    smiles_by_id = {entry['id']: entry.get('smiles') for entry in brief['species']}
    step_sides = ((_as_list(step['substrates']), _as_list(step['products'])) for step in brief['steps'])
    expected = atom_maps.expected_input_maps(smiles_by_id, step_sides)
    return atom_maps.preserve_input_maps(cdxml, expected)
