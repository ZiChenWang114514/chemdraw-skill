"""Bounded structural comparison with explicit incomplete/ambiguous states."""
import json

from rdkit import Chem
from rdkit.Chem import rdDepictor, rdFMCS

from . import ligand_stereo
from .chemistry_semantics import ATROPISOMERS, carried_axis, mol_from_smiles, stereo_smiles

# At most this many core mappings (pairs of matches in the two molecules) are
# compared; more than that and the comparison is reported as incomplete.
MAX_CORE_MAPPINGS = 256


def core_mappings(a, b, query, limit: int = MAX_CORE_MAPPINGS):
    """Every mapping of *query* matches in *a* onto those in *b*, or None past *limit*.

    Mappings that pair each atom of *a* with the same symmetry class of *b*
    give the same result and are kept once.
    """
    ma = a.GetSubstructMatches(query, uniquify=False, maxMatches=limit + 1)
    mb = b.GetSubstructMatches(query, uniquify=False, maxMatches=limit + 1)
    if not ma or not mb or len(ma) * len(mb) > limit:
        return None if ma and mb else []
    rank_b = list(Chem.CanonicalRankAtoms(b, breakTies=False))
    seen, mappings = set(), []
    for x in ma:
        for y in mb:
            key = frozenset((i, rank_b[j]) for i, j in zip(x, y))
            if key not in seen:
                seen.add(key)
                mappings.append(dict(zip(x, y)))
    return mappings


def _group_types(mol):
    """Atom index -> 'AND' or 'OR' for the atoms of the enhanced stereo groups."""
    names = {Chem.StereoGroupType.STEREO_AND: 'AND', Chem.StereoGroupType.STEREO_OR: 'OR'}
    return {atom.GetIdx(): names[group.GetGroupType()] for group in mol.GetStereoGroups()
            if group.GetGroupType() in names for atom in group.GetAtoms()}


def _mirrored_groups(a, mapping, ca, cb, ga, gb):
    """Atoms of the AND/OR groups drawn as the other enantiomer: the same mixture, so no change."""
    flipped = set()
    for group in a.GetStereoGroups():
        atoms = [atom.GetIdx() for atom in group.GetAtoms() if atom.GetIdx() in mapping]
        if atoms and all(ga.get(i) and ga.get(i) == gb.get(mapping[i])
                         and {ca.get(i), cb.get(mapping[i])} == {'R', 'S'} for i in atoms):
            flipped.update(atoms)
    return flipped


def _changes(a, b, mapping):
    """``(atom_changes, bond_changes, stereo_changes)`` of *a* -> *b* under *mapping*."""
    changes = []
    for bond in a.GetBonds():
        i, j = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        other = b.GetBondBetweenAtoms(mapping[i], mapping[j]) if i in mapping and j in mapping else None
        if other is None:
            changes.append({'kind':'removed', 'before_atoms':[i,j]})
        elif bond.GetBondType() != other.GetBondType():
            changes.append({'kind':'order', 'before_atoms':[i,j],
                            'after_atoms':[mapping[i],mapping[j]],
                            'before':str(bond.GetBondType()), 'after':str(other.GetBondType())})
    reverse = {j:i for i,j in mapping.items()}
    atoms = [{'kind':'removed','before_atom':i} for i in range(a.GetNumAtoms()) if i not in mapping]
    atoms += [{'kind':'added','after_atom':j} for j in range(b.GetNumAtoms()) if j not in reverse]
    for i,j in mapping.items():
        x,y=a.GetAtomWithIdx(i),b.GetAtomWithIdx(j)
        for property_name, getter in [('formal_charge','GetFormalCharge'),('isotope','GetIsotope')]:
            old,new=getattr(x,getter)(),getattr(y,getter)()
            if old!=new:
                atoms.append({'kind':property_name,'before_atom':i,'after_atom':j,'before':old,'after':new})
    for bond in b.GetBonds():
        i,j = bond.GetBeginAtomIdx(),bond.GetEndAtomIdx()
        if i not in reverse or j not in reverse or a.GetBondBetweenAtoms(reverse[i],reverse[j]) is None:
            changes.append({'kind':'added', 'after_atoms':[i,j]})
    ca = dict(Chem.FindMolChiralCenters(a, includeUnassigned=True, useLegacyImplementation=False))
    cb = dict(Chem.FindMolChiralCenters(b, includeUnassigned=True, useLegacyImplementation=False))
    stereo = []
    ga, gb = _group_types(a), _group_types(b)
    mirrored = _mirrored_groups(a, mapping, ca, cb, ga, gb)
    for i,j in mapping.items():
        x,y = ca.get(i,'?'),cb.get(j,'?')
        if x != y and i not in mirrored:
            stereo.append({'before_atom':i,'after_atom':j,'before_cip':x,'after_cip':y,
                'kind':'added_assignment' if x=='?' else 'lost_assignment' if y=='?' else 'cip_changed'})
    for i,j in mapping.items():
        if ga.get(i) != gb.get(j):
            stereo.append({'kind':'stereo_group_changed','before_atom':i,'after_atom':j,
                           'before':ga.get(i),'after':gb.get(j)})
    for bond in a.GetBonds():
        i,j=bond.GetBeginAtomIdx(),bond.GetEndAtomIdx()
        other=b.GetBondBetweenAtoms(mapping[i],mapping[j]) if i in mapping and j in mapping else None
        if other is None:
            continue
        before = bond.GetStereo()
        if before in ATROPISOMERS and other.GetStereo() in ATROPISOMERS:
            before = carried_axis(bond, other, mapping) or before
        if before!=other.GetStereo():
            stereo.append({'kind':'bond_stereo_changed','before_atoms':[i,j],
                'after_atoms':[mapping[i],mapping[j]],'before':str(before),'after':str(other.GetStereo())})
    shown = Chem.Mol(b)
    for element, _ in ligand_stereo.marked(b):
        ligand_stereo.clear(shown, element)
    ligand_stereo.carry(a, shown, mapping)
    old, new = (dict(ligand_stereo.marked(mol)) for mol in (shown, b))
    old_names, new_names = (dict(ligand_stereo.descriptors(mol)) for mol in (shown, b))
    for element in sorted({*old, *new}):
        if old.get(element) != new.get(element):
            stereo.append({'kind': 'ligand_stereo_changed',
                           'before_atoms': [reverse[i] for i in element.holders if i in reverse],
                           'after_atoms': list(element.holders),
                           'before': old_names.get(element), 'after': new_names.get(element)})
    return atoms, changes, stereo


def _signature(a, b, outcome):
    """The changes with atom indices replaced by symmetry classes, so symmetric mappings agree."""
    rank_a = list(Chem.CanonicalRankAtoms(a, breakTies=False))
    rank_b = list(Chem.CanonicalRankAtoms(b, breakTies=False))

    def classes(entry):
        out = {}
        for key, value in entry.items():
            if key.startswith('before_atom'):
                value = sorted(rank_a[i] for i in value) if isinstance(value, list) else rank_a[value]
            elif key.startswith('after_atom'):
                value = sorted(rank_b[i] for i in value) if isinstance(value, list) else rank_b[value]
            out[key] = value
        return json.dumps(out, sort_keys=True)

    return tuple(tuple(sorted(classes(e) for e in group)) for group in outcome)


def _include_unchanged_fragments(a, b, mapping):
    """An MCS is connected. Pair matching disconnected components once each."""
    if len(Chem.GetMolFrags(a)) == 1 or len(Chem.GetMolFrags(b)) == 1:
        return
    def leftovers(mol, used):
        indices = []
        fragments = Chem.GetMolFrags(mol, asMols=True, fragsMolAtomMapping=indices)
        for frag, atoms in zip(fragments, indices):
            if used.isdisjoint(atoms):
                yield Chem.MolToCXSmiles(frag), frag, atoms

    available = {}
    for key, frag, atoms in leftovers(b, set(mapping.values())):
        available.setdefault(key, []).append((frag, atoms))
    for key, frag, atoms in leftovers(a, set(mapping)):
        if available.get(key):
            other, indices = available[key].pop()
            match = other.GetSubstructMatch(frag, useChirality=True)
            mapping.update(zip(atoms, (indices[i] for i in match)))


def structural_diff(before: str, after: str, timeout: int = 5) -> dict:
    if type(timeout) is not int or not 1 <= timeout <= 30:
        raise ValueError('timeout must be an integer in 1..30')
    result = dict(status='not_completed', method='rdkit_mcs', reason=None,
                  atom_mapping=None, atom_changes=None, bond_changes=None, stereo_changes=None,
                  mcs_smarts=None)
    a, b = mol_from_smiles(before), mol_from_smiles(after)
    if a is None or b is None:
        result['reason'] = 'invalid_structure'
        return result
    if stereo_smiles(a) == stereo_smiles(b):
        result.update(status='completed', method='canonical_identity',
                      atom_changes=[], bond_changes=[], stereo_changes=[])
        return result
    try:
        # An opened ring or changed bond order can still map every atom.
        mcs = rdFMCS.FindMCS([a, b], timeout=timeout, bondCompare=rdFMCS.BondCompare.CompareAny)
        if mcs.canceled:
            result['reason'] = 'mcs_timeout'
            return result
        if not mcs.numAtoms:
            result['reason'] = 'no_common_substructure'
            return result
        result['mcs_smarts'] = mcs.smartsString
        query = Chem.MolFromSmarts(mcs.smartsString)
        mappings = core_mappings(a, b, query)
        if mappings is None:
            result.update(status='partial', reason='too_many_atom_mappings')
            return result
        for mapping in mappings:
            _include_unchanged_fragments(a, b, mapping)
        outcomes = [_changes(a, b, mapping) for mapping in mappings]
        if len(outcomes) > 1:
            # Among topology matches prefer those preserving the most bond orders.
            costs = [sum(c['kind'] == 'order' for c in bonds) for _, bonds, _ in outcomes]
            best = min(costs)
            mappings = [m for m, cost in zip(mappings, costs) if cost == best]
            outcomes = [o for o, cost in zip(outcomes, costs) if cost == best]
        signatures = {_signature(a, b, outcome) for outcome in outcomes}
        result['atom_mappings_considered'] = len(mappings)
        if len(signatures) != 1:
            # Equally valid mappings of the common core describe different
            # changes: report that instead of picking one.
            result.update(status='partial', reason='ambiguous_atom_mapping')
            return result
        mapping = mappings[0]
        atoms, changes, stereo = outcomes[0]
        result['atom_mapping'] = [[i, j] for i, j in mapping.items()]
        result.update(status='completed', atom_changes=atoms, bond_changes=changes, stereo_changes=stereo,
                      stereo_scope='mapped tetrahedral CIP, AND/OR groups, bond, axis, allene, cumulene and spiro stereo; not proof of spatial inversion')
        if not atoms and not changes and not stereo:
            result.update(status='partial', reason='unclassified_semantic_difference')
    except Exception as exc:
        result.update(status='not_completed', reason='comparison_exception', error_type=type(exc).__name__)
    return result


def _contradicted_double_bonds(mol):
    """Double bonds with a given geometry that the 2D coordinates show the other way round, or not at all."""
    conf = mol.GetConformer()

    def side(a, b, c):
        a, b, c = (conf.GetAtomPosition(i) for i in (a, b, c))
        return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)

    cis = (Chem.BondStereo.STEREOZ, Chem.BondStereo.STEREOCIS)
    trans = (Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOTRANS)
    wrong = []
    for bond in mol.GetBonds():
        if bond.GetStereo() not in cis + trans:
            continue
        begin, end = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        left, right = (side(begin, end, i) for i in bond.GetStereoAtoms())
        if left * right * (1 if bond.GetStereo() in cis else -1) < 1e-3:
            wrong.append(bond)
    return wrong


def depict_on(mol, reference, pairs, params=None):
    """Lay ``mol`` out on the ``(reference, mol)`` atom pairs of a shared core, keeping its own E/Z.

    A core found by element and bond order also covers a double bond whose geometry
    differs between the two. The atoms on its smaller side are then released and
    drawn afresh. Returns the pairs used, or None (coordinates undefined) when
    fewer than three are left.
    """
    pairs = list(pairs)
    while len(pairs) >= 3:
        if params is None:
            rdDepictor.GenerateDepictionMatching2DStructure(mol, reference, atomMap=pairs)
        else:
            rdDepictor.GenerateDepictionMatching2DStructure(mol, reference, atomMap=pairs, params=params)
        wrong = _contradicted_double_bonds(mol)
        if not wrong:
            ligand_stereo.turn_chains(mol)
            return pairs
        bond = wrong[0]
        if bond.IsInRing():
            return None
        ends = [bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()]
        cut = Chem.FragmentOnBonds(mol, [bond.GetIdx()], addDummies=False)
        sides = [part for part in Chem.GetMolFrags(cut) if set(ends) & set(part)]
        mapped = [[pair for pair in pairs if pair[1] in side] for side in sides]
        released = min((group for group in mapped if group), key=len, default=None)
        if released is None:
            return None
        pairs = [pair for pair in pairs if pair not in released]
    return None


def matched_depiction(old_fragment, new_smiles, atom_map=None):
    """Lay ``new_smiles`` out so the core it shares with a drawn ``<fragment>`` keeps its place.

    ``atom_map`` lists (old, new) zero-based atom pairs; without it the core
    must map one way only. Returns ``(old, new, pairs, bond_scale)``: both
    molecules have 2D coordinates in RDKit units (1.5 per bond, y up), and
    ``bond_scale`` points per unit turns them back into the file's points.
    """
    import math
    import statistics
    from xml.etree import ElementTree as ET
    from .chemistry_semantics import read_molecules

    molecules = read_molecules('<CDXML><page>' + ET.tostring(old_fragment, encoding='unicode') + '</page></CDXML>')
    if not molecules:
        raise ValueError('The old drawing has no structure to follow')
    old = molecules[0]
    for other in molecules[1:]:
        old = Chem.CombineMols(old, other)
    new = mol_from_smiles(new_smiles)
    if new is None:
        raise ValueError('invalid_source_smiles')
    mcs = rdFMCS.FindMCS([old, new], timeout=5, ringMatchesRingOnly=True, completeRingsOnly=True)
    if mcs.canceled or mcs.numAtoms < 3:
        raise ValueError('No usable core; supply a new layout explicitly')
    query = Chem.MolFromSmarts(mcs.smartsString)
    if atom_map is None:
        # Mappings that send each old atom to the same symmetry class of the
        # new structure draw the same picture; only distinct ones are a choice.
        mappings = core_mappings(old, new, query)
        if not mappings or len(mappings) != 1:
            raise ValueError('Symmetric core mapping; supply the atom map as old/new zero-based pairs')
        pairs = list(mappings[0].items())
    else:
        pairs = [tuple(map(int, p)) for p in atom_map]
        if len(pairs) < 3 or len({a for a, b in pairs}) != len(pairs) or len({b for a, b in pairs}) != len(pairs):
            raise ValueError('atom_map must contain at least three unique pairs')
        for a, b in pairs:
            if (a < 0 or a >= old.GetNumAtoms() or b < 0 or b >= new.GetNumAtoms()
                    or old.GetAtomWithIdx(a).GetAtomicNum() != new.GetAtomWithIdx(b).GetAtomicNum()):
                raise ValueError('atom_map has invalid indices or element mismatch')
        for a, b in pairs:
            for c, d in pairs:
                left, right = old.GetBondBetweenAtoms(a, c), new.GetBondBetweenAtoms(b, d)
                if (left is None) != (right is None) or (left and left.GetBondType() != right.GetBondType()):
                    raise ValueError('atom_map does not preserve core bonds')
    # RDKit's CDXML reader can expose fixed-point rather than point units.
    # Recover a uniform transform and validate EVERY coordinate against the file.
    native = [list(map(float, n.get('p').split()))[:2] for n in old_fragment.iter('n') if n.get('p')]
    conf = old.GetConformer()
    parsed = [(conf.GetAtomPosition(i).x, -conf.GetAtomPosition(i).y) for i in range(old.GetNumAtoms())]
    spans = [max(p[i] for p in parsed) - min(p[i] for p in parsed) for i in (0, 1)]
    axis = spans.index(max(spans))
    if spans[axis] < 1e-8:
        raise ValueError('Degenerate core coordinates')
    scale = (max(p[axis] for p in native) - min(p[axis] for p in native)) / spans[axis]
    offset = [min(p[i] for p in native) - scale * min(p[i] for p in parsed) for i in (0, 1)]
    points = [[scale * p[i] + offset[i] for i in (0, 1)] for p in parsed]
    if any(not any(math.dist(p, n) < .03 for n in native) for p in points):
        raise ValueError('Cannot verify CDXML coordinate transform for this structure')
    lengths = [math.dist(points[b.GetBeginAtomIdx()], points[b.GetEndAtomIdx()]) for b in old.GetBonds()]
    bond_scale = statistics.median(lengths) / 1.5
    if bond_scale < 1e-6:
        raise ValueError('Degenerate bond lengths')
    for i, (x, y) in enumerate(points):
        conf.SetAtomPosition(i, (x / bond_scale, -y / bond_scale, 0))
    pairs = depict_on(new, old, pairs)
    if not pairs:
        raise ValueError('The two structures differ in E/Z inside the shared core; draw the new one without '
                         'layout_from, or pair only the atoms on one side of that double bond in the atom map')
    return old, new, pairs, bond_scale
