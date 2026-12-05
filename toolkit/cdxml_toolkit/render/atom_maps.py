"""Carry user-supplied reaction atom pairs into the final native CDXML steps."""
from collections import Counter
from xml.etree import ElementTree as ET


def expected_input_maps(smiles_by_id, step_sides):
    """Count the labelled atoms expected on each side, including explicit hydrogen."""
    candidates = {key: smiles for key, smiles in smiles_by_id.items() if smiles and ':' in smiles}
    if not candidates:
        return Counter()
    from rdkit import Chem

    params = Chem.SmilesParserParams()
    params.removeHs = False
    species = {}
    for ident, smiles in candidates.items():
        mol = Chem.MolFromSmiles(smiles, params)
        if mol is None:
            raise ValueError(f"Cannot read input atom maps for species {ident}")
        species[str(ident)] = [
            (a.GetAtomMapNum(), a.GetAtomicNum(), a.GetIsotope())
            for a in mol.GetAtoms() if a.GetAtomMapNum()
        ]
    steps = Counter()
    if any(species.values()):
        for step in step_sides:
            sides = []
            for members in step:
                atoms = []
                for ident in members:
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


def preserve_input_maps(cdxml, expected, *, root=None):
    """Write native ID pairs after checking the input labels against the final nodes."""
    if not expected:
        return cdxml
    if root is None:
        root = ET.fromstring(cdxml)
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
    # Keep the original XML prolog and native document type declaration.
    prolog = cdxml[:cdxml.index('<CDXML')]
    result = type(cdxml)(prolog + ET.tostring(root, encoding='unicode'))
    result.chemistry_validation = cdxml.chemistry_validation
    return result
