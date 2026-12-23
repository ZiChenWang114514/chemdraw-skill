"""Heuristic atom-to-atom mapping of a reaction by repeated maximum-common-substructure search.

Heavy atoms only. Each round pairs the product fragment and the reactant fragment that share
the largest connected piece of the not-yet-mapped atoms (elements and connectivity match, bond
orders are ignored while matching); ties are explored within a small budget and the complete
mapping with the fewest unmapped product atoms and then the fewest bond changes is kept. A
single-atom swap test then reports every product atom whose source could be another reactant
atom at the same cost: such atoms are listed as ambiguous instead of being decided silently.

This is a bookkeeping heuristic, not a statement about the mechanism.
"""

from __future__ import annotations

from collections import Counter

import numpy as np
from rdkit import Chem
from rdkit.Chem import rdFMCS

from . import mapping_backends

MAX_ATOMS = 120
LEAF_BUDGET = 24
BRANCH = 3
MCS_TIMEOUT = 3
ORDER_NAMES = {1.0: 'single', 1.5: 'aromatic', 2.0: 'double', 3.0: 'triple'}
METHOD = ('Heavy atoms are paired by repeated maximum-common-substructure matching (elements and connectivity; '
          'bond orders are ignored while matching) and the pairing with the fewest bond changes is kept. '
          'Hydrogens are not mapped. This is a heuristic bookkeeping aid, not a statement about the mechanism.')


def hill(counts) -> str:
    counts = Counter(counts)
    order = (['C', 'H'] if 'C' in counts else []) + sorted(e for e in counts if e not in ('C', 'H') or 'C' not in counts)
    return ''.join(e + (str(counts[e]) if counts[e] > 1 else '') for e in order)


class _Table:
    """The atoms of a list of molecules under one numbering."""

    def __init__(self, items):
        self.labels = [label for label, _ in items]
        self.mols = [Chem.RemoveHs(mol) for _, mol in items]
        self.offset, self.owner, self.local, self.element, self.klass, self.bonds = [], [], [], [], [], []
        self.hydrogens = []
        # Per molecule: bond orders between its atoms, and their charges, hydrogens and symmetry classes.
        self.orders, self.charges, self.held, self.kinds = [], [], [], []
        total = 0
        for index, mol in enumerate(self.mols):
            self.offset.append(total)
            ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False))
            key = Chem.MolToSmiles(mol)
            for atom in mol.GetAtoms():
                self.owner.append(index)
                self.local.append(atom.GetIdx())
                self.element.append(atom.GetSymbol())
                self.hydrogens.append(atom.GetTotalNumHs())
                self.klass.append((key, ranks[atom.GetIdx()]))
            orders = np.zeros((mol.GetNumAtoms(),) * 2)
            for bond in mol.GetBonds():
                ends, order = (bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()), bond.GetBondTypeAsDouble()
                self.bonds.append((total + ends[0], total + ends[1], order))
                orders[ends] = orders[ends[::-1]] = order
            self.orders.append(orders)
            self.charges.append(np.array([atom.GetFormalCharge() for atom in mol.GetAtoms()], dtype=np.int64))
            self.held.append(np.array(self.hydrogens[total:], dtype=np.int64))
            self.kinds.append(np.array(ranks, dtype=np.int64))
            total += mol.GetNumAtoms()
        self.size = total

    def mapped_locals(self, index, gids):
        return {self.local[g] for g in gids if self.owner[g] == index}


def _remaining(mol, drop):
    rw = Chem.RWMol(mol)
    for atom in rw.GetAtoms():
        atom.SetIntProp('orig', atom.GetIdx())
    for index in sorted(drop, reverse=True):
        rw.RemoveAtom(index)
    sub = rw.GetMol()
    sub.UpdatePropertyCache(strict=False)
    Chem.FastFindRings(sub)
    return sub


def _origin(sub, match):
    return tuple(sub.GetAtomWithIdx(k).GetIntProp('orig') for k in match)


class _Mapper:
    def __init__(self, left, right):
        self.left, self.right = _Table(left), _Table(right)
        self.cache, self.timed_out, self.truncated = {}, False, False

    # --- scoring -------------------------------------------------------------

    def changes(self, p2l, skip_left=(), skip_right=(), limit=None):
        """Bond changes of a mapping as tuples (kind, left atoms, right atoms, order before, order after)."""
        left, right = self.left, self.right
        l2p = {l: p for p, l in p2l.items()}
        out, before = [], {}
        for a, b, order in left.bonds:
            if a in skip_left or b in skip_left:
                continue
            pa, pb = l2p.get(a), l2p.get(b)
            if pa is None and pb is None:
                continue
            if pa is None or pb is None:
                out.append(('broken', (a, b), None, order, None))
                if limit is not None and len(out) > limit:
                    return out
            else:
                before[(min(pa, pb), max(pa, pb))] = (order, a, b)
        seen = set()
        for a, b, order in right.bonds:
            if a in skip_right or b in skip_right:
                continue
            la, lb = p2l.get(a), p2l.get(b)
            if la is None or lb is None:
                continue
            key = (min(a, b), max(a, b))
            seen.add(key)
            old = before.get(key)
            if old is None:
                out.append(('formed', (la, lb), (a, b), None, order))
            elif old[0] != order:
                out.append(('order_changed', (la, lb), (a, b), old[0], order))
            if limit is not None and len(out) > limit:
                return out
        for key, (order, a, b) in before.items():
            if key not in seen:
                out.append(('broken', (a, b), key, order, None))
        return out

    def score(self, p2l, limit=None):
        """(unmapped product atoms, bond changes, hydrogen-count differences of paired atoms); lower is better."""
        changed = len(self.changes(p2l, limit=limit))
        hydrogens = sum(abs(self.right.hydrogens[p] - self.left.hydrogens[l]) for p, l in p2l.items())
        return (self.right.size - len(p2l), changed, hydrogens)

    # --- one round of matching -----------------------------------------------

    def _alignments(self, i, j, p2l, strict):
        right, left = self.right, self.left
        rdrop = right.mapped_locals(i, p2l)
        ldrop = left.mapped_locals(j, p2l.values())
        key = (i, j, strict, frozenset(rdrop), frozenset(ldrop))
        if key in self.cache:
            return self.cache[key]
        rmol, lmol = right.mols[i], left.mols[j]
        found = (0, [])
        if len(rdrop) < rmol.GetNumAtoms() and len(ldrop) < lmol.GetNumAtoms():
            a, b = _remaining(rmol, rdrop), _remaining(lmol, ldrop)
            if {x.GetSymbol() for x in a.GetAtoms()} & {x.GetSymbol() for x in b.GetAtoms()}:
                found = self._match(i, j, a, b, strict)
        self.cache[key] = found
        return found

    def _match(self, i, j, a, b, strict):
        params = rdFMCS.MCSParameters()
        params.AtomTyper = rdFMCS.AtomCompare.CompareElements
        params.BondTyper = rdFMCS.BondCompare.CompareAny
        params.MaximizeBonds = False
        params.Timeout = MCS_TIMEOUT
        if strict:  # ring atoms pair with ring atoms and rings match whole
            params.AtomCompareParameters.RingMatchesRingOnly = True
            params.BondCompareParameters.RingMatchesRingOnly = True
            params.BondCompareParameters.CompleteRingsOnly = True
        result = rdFMCS.FindMCS([a, b], params)
        if result.canceled:
            self.timed_out = True
        if result.numAtoms == 0:
            return 0, []
        query = Chem.MolFromSmarts(result.smartsString)
        matches = [np.array([_origin(sub, m) for m in sub.GetSubstructMatches(query, uniquify=False, maxMatches=300)])
                   for sub in (a, b)]
        if not all(map(len, matches)):
            return result.numAtoms, []
        qbonds = [(x.GetBeginAtomIdx(), x.GetEndAtomIdx()) for x in query.GetBonds()]
        return result.numAtoms, self._cheapest(i, j, *matches, qbonds)

    def _cheapest(self, i, j, pms, lms, qbonds):
        """The ``BRANCH`` pairings of a match in product ``i`` with one in reactant ``j`` that change least.

        Every row of ``pms`` and ``lms`` holds the atoms that the query's atoms fall on. The changes counted
        are bond orders, then charges, then hydrogens; of pairings that symmetry makes alike the first is kept.
        """
        right, left = self.right, self.left
        cost = np.zeros((len(pms), len(lms)), dtype=np.int64)

        def add(values_right, values_left, weight, amount=np.not_equal):
            for x, y in zip(values_right.T, values_left.T):
                cost[:] += weight * amount(x[:, None], y[None, :])

        if qbonds:
            begin, end = np.array(qbonds).T
            add(right.orders[i][pms[:, begin], pms[:, end]], left.orders[j][lms[:, begin], lms[:, end]], 10 ** 8)
        add(right.charges[i][pms], left.charges[j][lms], 10 ** 4)
        add(right.held[i][pms], left.held[j][lms], 1, lambda x, y: np.abs(x - y))
        row, column = (cost == cost.min()).nonzero()

        # Pairings are alike when they join the same kinds of atoms and use the same atoms on each side.
        pairs = np.stack([pms[row], lms[column]], axis=2)  # pairing, query atom, side
        kinds = right.kinds[i][pairs[..., 0]] * (left.kinds[j].max() + 1) + left.kinds[j][pairs[..., 1]]
        used = [np.unique(np.sort(m, axis=1), axis=0, return_inverse=True)[1].reshape(-1) for m in (pms, lms)]
        _, group = np.unique(np.column_stack([used[0][row], used[1][column], np.sort(kinds, axis=1)]),
                             axis=0, return_inverse=True)
        group = group.reshape(-1)
        order = np.lexsort((*pairs.reshape(len(pairs), -1).T[::-1], group))
        first = order[np.concatenate(([True], group[order][1:] != group[order][:-1]))]
        chosen = sorted(tuple(map(tuple, pairing)) for pairing in pairs[first].tolist())[:BRANCH]
        return [tuple((right.offset[i] + p, left.offset[j] + l) for p, l in pairing) for pairing in chosen]

    def _options(self, p2l):
        for strict in (True, False):  # rings stay rings unless nothing else is left to pair
            sized = []
            for i in range(len(self.right.mols)):
                for j in range(len(self.left.mols)):
                    size, alignments = self._alignments(i, j, p2l, strict)
                    if size:
                        sized.append((size, i, j, alignments))
            if sized:
                break
        if not sized:
            return []
        top = max(entry[0] for entry in sized)
        options = []
        for size, i, j, alignments in [entry for entry in sized if entry[0] == top][:BRANCH]:
            options += alignments
        return options

    def solve(self):
        leaves, visited = {}, set()

        def go(p2l):
            if len(leaves) >= LEAF_BUDGET:
                self.truncated = True
                return
            state = frozenset(p2l.items())
            if state in visited:
                return
            visited.add(state)
            options = self._options(p2l)
            if not options:
                leaves[state] = p2l
                return
            for pairs in options:
                go({**p2l, **dict(pairs)})

        go({})
        if not leaves:
            return {}
        return min(leaves.values(), key=lambda m: (*self.score(m), sorted(m.items())))

    # --- ambiguity -----------------------------------------------------------

    def ambiguity(self, p2l):
        """{product atom: [other reactant atoms it could come from at the same cost]}."""
        left, right = self.left, self.right
        base = self.score(p2l)
        owner = {l: p for p, l in p2l.items()}
        found = {}
        for p, l in sorted(p2l.items()):
            seen = {left.klass[l]}
            for l2 in range(left.size):
                if left.element[l2] != right.element[p] or left.klass[l2] in seen:
                    continue
                seen.add(left.klass[l2])
                move = dict(p2l)
                q = owner.get(l2)
                if q is not None:
                    # exchanging two symmetry-equivalent product atoms only renames them
                    if right.element[q] != left.element[l] or right.klass[q] == right.klass[p]:
                        continue
                    move[q] = l
                move[p] = l2
                if self.score(move, limit=base[1]) == base:  # an early exit leaves a larger change count
                    found.setdefault(p, []).append(l2)
        return found


def _where(table, gid):
    return {'species': table.labels[table.owner[gid]], 'element': table.element[gid], 'atom_index': table.local[gid]}


def _unmapped(table, gids):
    by_species = {}
    for g in gids:
        by_species.setdefault(table.owner[g], []).append(table.element[g])
    return [{'species': table.labels[i], 'atoms': atoms, 'formula': hill(atoms)} for i, atoms in sorted(by_species.items())]


def _numbered(table, numbers):
    """Copies of the molecules with atom map numbers from {gid: number}."""
    out = []
    for index, mol in enumerate(table.mols):
        copy = Chem.Mol(mol)
        for atom in copy.GetAtoms():
            atom.SetAtomMapNum(numbers.get(table.offset[index] + atom.GetIdx(), 0))
        out.append(copy)
    return out


METHODS = ('auto', 'mcs', 'rxnmapper', 'localmapper')
LEARNED = ('localmapper', 'rxnmapper')  # preference order of `auto`
RXNMAPPER_CONFIDENT = 0.8
DESCRIPTIONS = {
    'mcs': METHOD,
    'rxnmapper': ('RXNMapper (IBM, Schwaller et al. 2021): a transformer trained without labels whose attention '
                  'weights are read as an atom-to-atom mapping. Runs locally; the confidence is the model\'s own '
                  'score for the whole reaction. Hydrogens are not mapped.'),
    'localmapper': ('LocalMapper (Chen et al. 2024): a graph network trained on human-corrected reaction-centre '
                    'labels that maps by local templates. Runs locally; `confident` is false when it could not '
                    'place every atom with certainty. Hydrogens are not mapped.'),
}
TITLES = {'mcs': 'the built-in substructure method', 'rxnmapper': 'RXNMapper', 'localmapper': 'LocalMapper'}


def available_methods() -> list:
    """Methods that can run now: the built-in one plus every installed learned backend."""
    found = mapping_backends.available()
    return ['mcs'] + [name for name in LEARNED if found.get(name)]


def _smiles(items):
    return '.'.join(Chem.MolToSmiles(Chem.RemoveHs(mol)) for _, mol in items)


def _fragments(table):
    """Connected pieces of each species as (owner, canonical SMILES without stereo, fragment, global ids)."""
    out = []
    for owner, mol in enumerate(table.mols):
        for atoms in Chem.GetMolFrags(mol):
            piece = Chem.RWMol()
            index = {}
            for k in atoms:
                index[k] = piece.AddAtom(Chem.Atom(mol.GetAtomWithIdx(k).GetAtomicNum()))
            for bond in mol.GetBonds():
                if bond.GetBeginAtomIdx() in index and bond.GetEndAtomIdx() in index:
                    piece.AddBond(index[bond.GetBeginAtomIdx()], index[bond.GetEndAtomIdx()], bond.GetBondType())
            for k in atoms:
                atom = piece.GetAtomWithIdx(index[k])
                source = mol.GetAtomWithIdx(k)
                atom.SetFormalCharge(source.GetFormalCharge())
                atom.SetIsotope(source.GetIsotope())  # a labelled atom only matches its label
                atom.SetIsAromatic(source.GetIsAromatic())
                atom.SetNumExplicitHs(source.GetTotalNumHs())
                atom.SetNoImplicit(True)
            for bond in piece.GetBonds():
                bond.SetIsAromatic(mol.GetBondBetweenAtoms(atoms[bond.GetBeginAtomIdx()], atoms[bond.GetEndAtomIdx()]).GetIsAromatic())
            fragment = piece.GetMol()
            Chem.SanitizeMol(fragment)
            out.append((owner, Chem.MolToSmiles(fragment, isomericSmiles=False), fragment,
                        [table.offset[owner] + k for k in atoms]))
    return out


def _numbers_on(side, table, what):
    """{map number: global atom id} read from one side of a mapped reaction SMILES."""
    pieces = _fragments(table)
    used, numbers = set(), {}
    for text in side.split('.'):
        parsed = Chem.MolFromSmiles(text)
        if parsed is None:
            raise ValueError(f'the mapper returned an unreadable {what} "{text}"')
        # Remove hydrogens first: it renumbers atoms, so map numbers are read afterwards.
        parsed = Chem.RemoveHs(parsed)
        marks = {atom.GetIdx(): atom.GetAtomMapNum() for atom in parsed.GetAtoms()}
        for atom in parsed.GetAtoms():
            atom.SetAtomMapNum(0)
        key = Chem.MolToSmiles(parsed, isomericSmiles=False)
        for n, (_, other, fragment, gids) in enumerate(pieces):
            if n in used or other != key:
                continue
            match = fragment.GetSubstructMatch(parsed)
            if len(match) != parsed.GetNumAtoms():
                continue
            used.add(n)
            for query, mark in marks.items():
                if mark:
                    if mark in numbers:
                        raise ValueError(f'the mapper used map number {mark} twice on the {what} side')
                    numbers[mark] = gids[match[query]]
            break
        else:
            raise ValueError(f'the mapper returned a {what} "{key}" that is not in the reaction')
    if len(used) != len(pieces):
        raise ValueError(f'the mapper dropped a {what} of the reaction')
    return numbers


def _from_mapped_smiles(mapper, mapped):
    """{product gid: reactant gid} from a mapped reaction SMILES of a learned mapper."""
    parts = mapped.split('>')
    if len(parts) < 3:
        raise ValueError('the mapper did not return a reaction SMILES')
    on_left = _numbers_on(parts[0], mapper.left, 'reactant')
    on_right = _numbers_on(parts[-1], mapper.right, 'product')
    p2l, skipped = {}, 0
    for number, p in on_right.items():
        l = on_left.get(number)
        if l is None:
            continue
        if mapper.left.element[l] != mapper.right.element[p]:
            skipped += 1
            continue
        p2l[p] = l
    return p2l, skipped


def _describe(mapper, final, alternatives, resolve_ambiguity, name, extra_warnings=()):
    """The result dict for a finished pairing ``final`` ({product gid: reactant gid})."""
    L, R = mapper.left, mapper.right
    ambiguous, resolved = [], []
    for p, others in sorted(alternatives.items()):
        entry = {'product_atom': R.element[p], 'product_species': R.labels[R.owner[p]], 'atom_index': R.local[p],
                 'candidates': [_where(L, final[p])] + [_where(L, l) for l in others]}
        (resolved if resolve_ambiguity else ambiguous).append(entry)
    classes = {p: L.klass[l] for p, l in final.items()}
    skip_left = {l for p, others in alternatives.items() for l in [final[p]] + others} if not resolve_ambiguity else set()
    final = dict(final)
    if not resolve_ambiguity:
        for p in alternatives:
            del final[p]
    numbers_right, numbers_left = {}, {}
    for number, p in enumerate(sorted(final), 1):
        numbers_right[p], numbers_left[final[p]] = number, number
    skip_right = set(alternatives) if not resolve_ambiguity else set()
    label = lambda g, table, numbers: (f'{table.element[g]}:{numbers[g]}' if g in numbers else table.element[g])
    l2p = {l: p for p, l in final.items()}
    bond_changes = []
    for kind, lefts, rights, before, after in mapper.changes(final, skip_left, skip_right):
        a, b = lefts
        pair = sorted([L.element[a], L.element[b]])
        names = [label(a, L, numbers_left), label(b, L, numbers_left)]
        bond_changes.append({'type': kind, 'elements': '-'.join(pair), 'atoms': names,
                             **({'from': ORDER_NAMES.get(before, str(before))} if before is not None else {}),
                             **({'to': ORDER_NAMES.get(after, str(after))} if after is not None else {})})
    bond_changes.sort(key=lambda c: (c['type'], c['elements'], c['atoms']))
    no_source = [g for g in range(R.size) if g not in final and g not in alternatives]
    unmapped_left = [g for g in range(L.size) if g not in l2p]
    coverage = [{'species': R.labels[i], 'mapped': sum(1 for g in final if R.owner[g] == i),
                 'atoms': R.mols[i].GetNumAtoms()} for i in range(len(R.mols))]
    warnings = list(extra_warnings)
    if no_source:
        warnings.append(f"{len(no_source)} product atom(s) have no source atom in the reactants "
                        f"({', '.join(sorted({R.element[g] for g in no_source}))}): the mapping is incomplete; "
                        'a reagent the reaction needs may be missing (try include_agents) or the reaction is not balanced.')
    if ambiguous:
        warnings.append(f'{len(ambiguous)} product atom(s) could come from more than one reactant atom at the same '
                        'cost and were left unmapped; pass resolve_ambiguity to accept the first choice, '
                        'or use a learned mapper (cdx.py install-mappers).')
    if resolved:
        warnings.append(f'resolve_ambiguity: {len(resolved)} product atom(s) were assigned by a fixed tie-break among '
                        'equally good sources; treat them as a guess.')
    if mapper.timed_out:
        warnings.append(f'A substructure search stopped after {MCS_TIMEOUT} s; the mapping may be smaller than possible.')
    if mapper.truncated:
        warnings.append('The search for alternative mappings stopped at its limit; the result is the best one found.')
    status = 'incomplete' if no_source else 'ambiguous' if ambiguous else 'complete'
    return {'status': status, 'method': name, 'method_description': DESCRIPTIONS[name],
            'left_mapped': _numbered(L, numbers_left), 'right_mapped': _numbered(R, numbers_right), 'map': [
                {'map': numbers_right[p], 'element': R.element[p], 'reactant': _where(L, final[p]), 'product': _where(R, p)}
                for p in sorted(final)],
            'ambiguous': ambiguous, 'resolved_ambiguity': resolved, 'bond_changes': bond_changes,
            'unmapped_reactant_atoms': _unmapped(L, unmapped_left),
            'unmapped_product_atoms': _unmapped(R, no_source), 'product_coverage': coverage,
            'warnings': warnings, 'search': {'alternatives_explored': len(mapper.cache), 'truncated': mapper.truncated},
            '_classes': {p: classes[p] for p in final}}


def _run_mcs(left, right, resolve_ambiguity):
    mapper = _Mapper(left, right)
    full = mapper.solve()
    alternatives = mapper.ambiguity(full)
    return _describe(mapper, full, alternatives, resolve_ambiguity, 'mcs')


def _fetch(name, pairs):
    """One backend call for every ``(left, right)`` pair: a list with a backend answer or a ValueError for each."""
    try:
        items = mapping_backends.run(name, [f'{_smiles(left)}>>{_smiles(right)}' for left, right in pairs])
    except mapping_backends.BackendError as exc:
        return [ValueError(str(exc))] * len(pairs)
    if len(items) != len(pairs):
        return [ValueError(f'{TITLES[name]} answered {len(items)} of {len(pairs)} reactions')] * len(pairs)
    return items


def _run_learned(name, left, right, resolve_ambiguity, item):
    if isinstance(item, ValueError):
        raise item
    if item.get('error') or not item.get('mapped_rxn'):
        raise ValueError(f'{TITLES[name]} could not map this reaction: {item.get("error") or "empty answer"}')
    mapper = _Mapper(left, right)
    try:
        final, skipped = _from_mapped_smiles(mapper, item['mapped_rxn'])
    except ValueError as exc:
        raise ValueError(f'{TITLES[name]}: {exc}') from None
    notes = []
    if skipped:
        notes.append(f'{skipped} atom pair(s) of different elements in the mapper output were dropped.')
    result = _describe(mapper, final, {}, resolve_ambiguity, name, notes)
    if 'confidence' in item:
        result['confidence'] = round(float(item['confidence']), 3)
        if result['confidence'] < RXNMAPPER_CONFIDENT:
            result['warnings'].append(f'RXNMapper reports a confidence of {result["confidence"]} (below '
                                      f'{RXNMAPPER_CONFIDENT}): check the map or compare it with another method.')
    if 'confident' in item:
        result['confident'] = bool(item['confident'])
        if not result['confident']:
            result['warnings'].append('LocalMapper marked this mapping as not confident: check it or compare it '
                                      'with another method.')
    return result


def _attempt(name, left, right, resolve_ambiguity, item=None):
    return _run_mcs(left, right, resolve_ambiguity) if name == 'mcs' else _run_learned(name, left, right, resolve_ambiguity, item)


def _compare(results, errors, left, right):
    """Where the methods disagree: product atoms whose source atom is a different kind of atom (or unmapped)."""
    table = _Table(right)
    sources = {name: r['_classes'] for name, r in results.items()}
    out = []
    mapped_where = {name: {} for name in results}
    for name, r in results.items():
        for entry in r['map']:
            mapped_where[name][(entry['product']['species'], entry['product']['atom_index'])] = entry['reactant']
    by_class = {}
    for p in range(table.size):
        by_class.setdefault(table.klass[p], []).append(p)
    for atoms in by_class.values():
        # symmetry-equivalent product atoms may swap sources without any real difference, so a
        # class disagrees only when the methods give it different multisets of source atom kinds
        if len({tuple(sorted(map(repr, (sources[name].get(p) for p in atoms)))) for name in results}) < 2:
            continue
        for p in atoms:
            key = (table.labels[table.owner[p]], table.local[p])
            out.append({'product_atom': table.element[p], 'product_species': key[0], 'atom_index': key[1],
                        'source': {name: mapped_where[name].get(key) for name in results}})
    return {'methods': {name: {'status': r['status'], 'mapped_product_atoms': len(r['map']),
                               **({'confidence': r['confidence']} if 'confidence' in r else {}),
                               **({'confident': r['confident']} if 'confident' in r else {})}
                        for name, r in results.items()},
            'failed': errors, 'disagreements': out,
            'agree': not out and len(results) > 1}


def map_atoms_many(reactions, *, resolve_ambiguity: bool = False, method: str = 'auto', compare: bool = False) -> list[dict]:
    """Map many reactions at once; ``reactions`` is a list of ``(left, right)`` as in :func:`map_atoms`.

    A learned mapper loads its model on every call, so each installed method receives all the
    reactions that still need it in a single call. The answer holds one entry per reaction, in
    order: the result of :func:`map_atoms`, or ``{"error": text}`` for a reaction that could not
    be mapped (too large, or the requested method failed on it) while the others carry on.
    """
    if method not in METHODS:
        raise ValueError(f'Unknown method {method!r}; use one of {", ".join(METHODS)}')
    present = available_methods()
    if method not in ('auto', 'mcs') and method not in present:
        raise ValueError(f'{TITLES[method]} is not installed: run `cdx.py install-mappers {method}` '
                         'or use method "mcs"')
    order = [method] if method != 'auto' else [n for n in LEARNED if n in present] + ['mcs']
    slots = [{'results': {}, 'errors': {}, 'warnings': [], 'chosen': None, 'failed': None} for _ in reactions]
    for slot, (left, right) in zip(slots, reactions):
        if sum(m.GetNumAtoms() for _, m in left) > MAX_ATOMS or sum(m.GetNumAtoms() for _, m in right) > MAX_ATOMS:
            slot['failed'] = f'Atom mapping handles at most {MAX_ATOMS} heavy atoms per side'
    for name in dict.fromkeys(order + (present if compare else [])):
        live = [i for i, slot in enumerate(slots) if slot['failed'] is None and (compare or slot['chosen'] is None)]
        if not live:
            break
        items = [None] * len(live) if name == 'mcs' else _fetch(name, [reactions[i] for i in live])
        for i, item in zip(live, items):
            slot, (left, right) = slots[i], reactions[i]
            try:
                slot['results'][name] = _attempt(name, left, right, resolve_ambiguity, item)
            except ValueError as exc:
                if method != 'auto' and name == method:
                    slot['failed'] = str(exc)
                    continue
                slot['errors'][name] = str(exc)
                if name in order and slot['chosen'] is None:
                    slot['warnings'].append(f'{TITLES[name]} failed ({exc}); trying the next method.')
                continue
            if slot['chosen'] is None and name in order:
                slot['chosen'] = name
    out = []
    for slot, (left, right) in zip(slots, reactions):
        if slot['failed'] is not None or slot['chosen'] is None:
            out.append({'error': slot['failed'] or '; '.join(slot['errors'].values()) or 'no method could map this reaction'})
            continue
        result = slot['results'][slot['chosen']]
        result['warnings'] = slot['warnings'] + result['warnings']
        result['available_methods'] = present
        if compare:
            result['comparison'] = _compare(slot['results'], slot['errors'], left, right)
        for r in slot['results'].values():
            r.pop('_classes', None)
        out.append(result)
    return out


def map_atoms(left, right, *, resolve_ambiguity: bool = False, method: str = 'auto', compare: bool = False) -> dict:
    """Map the heavy atoms of products ``right`` onto reactants ``left`` (lists of (label, mol)).

    ``method``: ``mcs`` (built in), ``rxnmapper`` or ``localmapper`` (optional, installed with
    ``cdx.py install-mappers``), or ``auto`` (the best installed learned mapper, else ``mcs``; a
    learned mapper that fails falls back with a warning). ``compare`` also runs every installed
    method and reports where they disagree.
    """
    result = map_atoms_many([(left, right)], resolve_ambiguity=resolve_ambiguity, method=method, compare=compare)[0]
    if 'error' in result:
        raise ValueError(result['error'])
    return result
