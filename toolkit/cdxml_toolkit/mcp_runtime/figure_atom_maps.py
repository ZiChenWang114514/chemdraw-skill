"""Carry user-supplied reaction atom pairs into the final native CDXML steps."""
from collections import Counter
from xml.etree import ElementTree as ET

from rdkit import Chem

from . import figure_house


def _input_maps(brief):
    """Per-step labelled atoms, including explicit H which a depiction may remove."""
    from .figure_draw import _as_list

    params = Chem.SmilesParserParams()
    params.removeHs = False
    species = {}
    for entry in brief['species']:
        smiles = entry.get('smiles') or ''
        if ':' not in smiles:
            continue
        mol = Chem.MolFromSmiles(smiles, params)
        if mol is None:
            raise ValueError(f"Cannot read input atom maps for species {entry['id']}")
        species[str(entry['id'])] = [
            (a.GetAtomMapNum(), a.GetAtomicNum(), a.GetIsotope())
            for a in mol.GetAtoms() if a.GetAtomMapNum()
        ]
    steps = Counter()
    if any(species.values()):
        for step in brief['steps']:
            sides = []
            for role in ('substrates', 'products'):
                atoms = []
                for ident in _as_list(step[role]):
                    atoms.extend(species.get(str(ident), ()))
                sides.append(tuple(sorted(atoms)))
            if any(sides):
                steps[tuple(sides)] += 1
    return steps


def _side_nodes(step, role, mapped_fragments, fragments):
    result = {}
    for fragment_id in step.get(role, '').split():
        mappings = mapped_fragments.get(fragment_id, ())
        if not mappings:
            continue
        # Abbreviating a structure can replace a mapped node with a group or
        # remove it entirely. Use the actual writer's atom IDs, never guess
        # among equivalent substructure matches.
        fragment = fragments.get(fragment_id)
        if fragment is None:
            raise ValueError(f'Atom map refers to missing fragment {fragment_id}')
        nodes = {n.get('id'): n for n in fragment.findall('n')}
        for number, node_id, element, isotope in mappings:
            if number in result:
                raise ValueError(f'Duplicate atom map {number} in {role} of step {step.get("id")}')
            node_id = str(node_id)
            node = nodes.get(node_id)
            if (node is None or node.get('NodeType', 'Element') != 'Element'
                    or int(node.get('Element', 6)) != element or int(node.get('Isotope', 0)) != isotope):
                raise ValueError(f'Cannot preserve atom map {number} in the styled fragment; use an expanded structure')
            result[number] = (node_id, element, isotope)
    return result


def preserve_input_maps(cdxml, brief):
    expected = _input_maps(brief)
    if not expected:
        return cdxml
    root = ET.fromstring(str(cdxml))
    fragments = {f.get('id'): f for f in root.iter('fragment')}
    mapped_fragments = {
        str(r['fragment_id']): r['mapped_nodes']
        for r in (getattr(cdxml, 'chemistry_validation', None) or {}).get('fragments', ())
        if r.get('mapped_nodes')
    }
    observed = Counter()
    for step in root.iter('step'):
        reactants, products = (_side_nodes(step, role, mapped_fragments, fragments)
                               for role in ('ReactionStepReactants', 'ReactionStepProducts'))
        if not reactants and not products:
            continue
        if reactants.keys() != products.keys():
            missing = sorted(reactants.keys() ^ products.keys())
            raise ValueError(f'Atom maps {missing} have no matching atom on the other side of step {step.get("id")}')
        pairs = []
        for number in sorted(reactants):
            before, after = reactants[number], products[number]
            if before[1:] != after[1:]:
                raise ValueError(f'Atom map {number} changes element or isotope in step {step.get("id")}')
            pairs.extend((before[0], after[0]))
        step.set('ReactionStepAtomMap', ' '.join(pairs))
        signature = tuple(tuple(sorted((number, el, isotope) for number, (_, el, isotope) in side.items()))
                          for side in (reactants, products))
        observed[signature] += 1
    if expected != observed:
        raise ValueError('Could not preserve every input atom map in the saved reaction steps '
                         '(for example a hydrogen removed during drawing)')
    return figure_house._wrap(root, cdxml)
