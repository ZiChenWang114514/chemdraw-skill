"""Compile a Markush spec into a labelled graph, CXSMILES and V3000.

CXSMILES is written here, not by ``Chem.MolToCXSmiles``: RDKit drops the
``m:`` (variable attachment) field when it writes, and the field indices
must follow the SMILES output order.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from rdkit import Chem

from .spec import (ELEMENTS, SpecError, _bond_parts, definition_errors, label_runs, load_spec,
                   plain_label, validate_spec)
from .templates import template_mol


@dataclass
class Graph:
    mol: Chem.RWMol
    atoms: list[dict]                 # per mol atom: ref, label, kind, fragment, locant
    bonds: list[dict]                 # per mol bond: a, b, order, display
    groups: list[dict] = field(default_factory=list)   # variable_position groups
    rings: list[dict] = field(default_factory=list)    # variable rings
    links: list[dict] = field(default_factory=list)
    index: dict[str, int] = field(default_factory=dict)


def cx_label(info: dict) -> str:
    return info.get('plain') or plain_label(info['label'])


def _definition(defs: dict, info: dict):
    """Definitions are keyed by atom id/ref or by the plain label (``G1`` for ``ar:3``)."""
    return defs.get(info['ref'], defs.get(cx_label(info)))


def _new_atom(mol, element=0):
    atom = Chem.Atom(element)
    atom.SetNoImplicit(False)
    return mol.AddAtom(atom)


def build_graph(spec) -> Graph:
    spec = load_spec(spec)
    errors = validate_spec(spec)
    if errors:
        raise SpecError(errors)
    mol = Chem.RWMol()
    atoms, index, bonds = [], {}, []

    def add(ref, element=0, **info):
        idx = _new_atom(mol, element)
        index[ref] = idx
        atoms.append({'ref': ref, **info})
        return idx

    for frag in spec.get('fragments', []):
        tpl = template_mol(frag['template'])
        replace = frag.get('replace') or {}
        local = []
        for atom in tpl.GetAtoms():
            loc = atom.GetProp('locant')
            ref = f"{frag['id']}:{loc}"
            if loc in replace:
                idx = add(ref, 0, label=replace[loc], kind='generic', fragment=frag['id'], locant=loc)
            else:
                idx = add(ref, atom.GetAtomicNum(), fragment=frag['id'], locant=loc)
                mol.GetAtomWithIdx(idx).SetNumExplicitHs(atom.GetTotalNumHs())
                mol.GetAtomWithIdx(idx).SetNoImplicit(True)
            local.append(idx)
        double = {frozenset(pair) for pair in frag.get('double') or []}
        for bond in tpl.GetBonds():
            btype = bond.GetBondType()
            if double:  # the drawing's Kekule pattern, e.g. [["C2","C3"], ...]
                pair = frozenset((bond.GetBeginAtom().GetProp('locant'), bond.GetEndAtom().GetProp('locant')))
                if btype in (Chem.BondType.SINGLE, Chem.BondType.DOUBLE):
                    btype = Chem.BondType.DOUBLE if pair in double else Chem.BondType.SINGLE
            mol.AddBond(local[bond.GetBeginAtomIdx()], local[bond.GetEndAtomIdx()], btype)
            bonds.append({'a': atoms[local[bond.GetBeginAtomIdx()]]['ref'],
                          'b': atoms[local[bond.GetEndAtomIdx()]]['ref'],
                          'order': {Chem.BondType.DOUBLE: 2, Chem.BondType.TRIPLE: 3}.get(btype, 1),
                          'display': None, 'template': True})
    rings = []
    for atom in spec.get('atoms', []):
        if 'element' in atom:
            idx = add(atom['id'], ELEMENTS[atom['element']])
            mol.GetAtomWithIdx(idx).SetFormalCharge(atom.get('charge', 0))
            if 'h' in atom:
                mol.GetAtomWithIdx(idx).SetNumExplicitHs(int(atom['h']))
                mol.GetAtomWithIdx(idx).SetNoImplicit(True)
        else:
            kind = 'ring' if atom.get('kind') == 'variable_ring' else 'generic'
            idx = add(atom['id'], 0, label=atom['label'], kind=kind)
            if kind == 'ring':
                rings.append({'ref': atom['id'], 'label': atom['label'],
                              'members': list(atom.get('members') or [])})
    order_type = {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}

    def bond(a, b, order=1, display=None):
        ia, ib = index[a], index[b]
        mol.AddBond(ia, ib, order_type[order])
        for i in (ia, ib):  # an explicit H on a template N (indole [nH]) is used up by the bond
            at = mol.GetAtomWithIdx(i)
            if at.GetAtomicNum() and at.GetNoImplicit() and at.GetNumExplicitHs() and \
                    atoms[i].get('fragment') and not atoms[i].get('h_fixed'):
                at.SetNumExplicitHs(max(0, at.GetNumExplicitHs() - order))
        bonds.append({'a': a, 'b': b, 'order': order, 'display': display})

    for item in spec.get('bonds', []):
        a, b, order, display = _bond_parts(item)
        bond(a, b, order, display)
    for ring in rings:  # a drawn-member ring closes through its pseudo atom
        if ring['members']:
            bond(ring['members'][-1], ring['ref'])
            bond(ring['ref'], ring['members'][0])
    groups = []
    for g in spec.get('variable_position', []):
        star = add(f"{g['group']}:attach", 0, kind='attach')
        lab = add(g['group'], 0, label=g.get('label') or g['group'], kind='generic', plain=g['group'])
        mol.AddBond(star, lab, Chem.BondType.SINGLE)
        groups.append({'group': g['group'], 'count': g.get('count'), 'on': list(g['on']),
                       'star': star, 'label_atom': lab, 'label': g.get('label') or g['group']})
    links = [dict(l) for l in spec.get('link_nodes', [])]
    for i, info in enumerate(atoms):
        if info.get('label'):
            mol.GetAtomWithIdx(i).SetProp('dummyLabel', cx_label(info))
    flags = Chem.SanitizeFlags.SANITIZE_ALL ^ Chem.SanitizeFlags.SANITIZE_SETAROMATICITY \
        ^ Chem.SanitizeFlags.SANITIZE_KEKULIZE
    problems = []
    for at in mol.GetAtoms():
        at.UpdatePropertyCache(strict=False)
    for problem in Chem.DetectChemistryProblems(mol, sanitizeOps=flags):
        ref = atoms[problem.GetAtomIdx()]['ref'] if hasattr(problem, 'GetAtomIdx') else 'unknown'
        problems.append(f"Atom {ref!r}: {problem.Message()}. Check bond orders, charge and H counts.")
    if problems:
        raise SpecError(problems)
    Chem.SanitizeMol(mol, flags)
    graph = Graph(mol=mol, atoms=atoms, bonds=bonds, groups=groups, rings=rings, links=links, index=index)
    for link in links:
        ref = link['atom']
        atom = mol.GetAtomWithIdx(index[ref])
        if (not atom.GetAtomicNum() or atom.GetDegree() != 2 or atom.IsInRing()
                or any(b.GetBondType() != Chem.BondType.SINGLE for b in atom.GetBonds())
                or any(ref in g['on'] for g in groups)):
            problems.append(f'link_nodes: use a fixed chain atom with two single bonds and no variable '
                            f'attachments instead of {ref!r}.')
    defs = spec.get('definitions', {})
    failed = []
    for info, degree, element, location in attachment_sites(graph):
        item = _definition(defs, info)
        if item is None:
            continue
        name = cx_label(info)
        errors = definition_errors(f'{name} at {location}', item, degree, allow_element=element)
        if errors:
            problems.extend(errors)
            failed.append(name)
    if problems:
        raise SpecError(problems, failed)
    return graph


def attachment_sites(graph):
    """Each label's attachment contract, shared with the claims workflow."""
    sites = {g['group']: ', '.join(g['on']) for g in graph.groups}
    for i, info in enumerate(graph.atoms):
        if info.get('label'):
            atom = graph.mol.GetAtomWithIdx(i)
            element = info['kind'] == 'generic' and atom.IsInRing()
            yield info, atom.GetDegree(), element, sites.get(info['ref'], info['ref'])


def _smiles_order(graph):
    mol = Chem.Mol(graph.mol)
    smiles = Chem.MolToSmiles(mol, kekuleSmiles=True, canonical=True)
    order = list(mol.GetPropsAsDict(True, True)['_smilesAtomOutputOrder'])
    pos = {old: new for new, old in enumerate(order)}
    return smiles, order, pos


def _link_records(graph, pos):
    for link in graph.links:
        idx = graph.index[link['atom']]
        a, b = (pos[n.GetIdx()] for n in graph.mol.GetAtomWithIdx(idx).GetNeighbors())
        yield pos[idx], link['min'], link['max'], a, b


def to_cxsmiles(graph: Graph) -> str:
    smiles, order, pos = _smiles_order(graph)
    labels = []
    for old in order:
        info = graph.atoms[old]
        labels.append(cx_label(info) if info.get('label') else '')
    fields = ['$' + ';'.join(labels) + '$']
    if graph.groups:
        parts = [f"{pos[g['star']]}:" + '.'.join(str(pos[graph.index[r]]) for r in g['on'])
                 for g in graph.groups]
        fields.append('m:' + ','.join(parts))
    if graph.links:
        fields.append('LN:' + ','.join(f'{i}:{lo}.{hi}.{a}.{b}'
                                       for i, lo, hi, a, b in _link_records(graph, pos)))
    return f"{smiles} |{','.join(fields)}|"


def check_cxsmiles(graph: Graph, cxsmiles: str) -> list[str]:
    """Parse the written CXSMILES back and compare labels and attachment sets."""
    params = Chem.SmilesParserParams()
    params.sanitize = False
    mol = Chem.MolFromSmiles(cxsmiles, params)
    if mol is None:
        return ['CXSMILES does not parse']
    problems = []
    if mol.GetNumAtoms() != graph.mol.GetNumAtoms():
        problems.append('atom count changed in CXSMILES')
    _, _, pos = _smiles_order(graph)
    want = {pos[i]: cx_label(a) for i, a in enumerate(graph.atoms) if a.get('label')}
    got = {a.GetIdx(): a.GetProp('atomLabel') for a in mol.GetAtoms() if a.HasProp('atomLabel')}
    if want != got:
        problems.append(f'labels differ: {want} vs {got}')
    endpoints = {}
    for bond in mol.GetBonds():
        if bond.HasProp('_MolFileBondEndPts'):
            ids = bond.GetProp('_MolFileBondEndPts').strip('()').split()[1:]
            endpoints[frozenset((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))] = sorted(int(i) - 1 for i in ids)
    expected = {frozenset((pos[g['star']], pos[g['label_atom']])): sorted(pos[graph.index[r]] for r in g['on'])
                for g in graph.groups}
    if endpoints != expected:
        problems.append('variable attachment sets differ after readback')
    links = [f'{lo} {hi} 2 {i+1} {a+1} {i+1} {b+1}' for i, lo, hi, a, b in _link_records(graph, pos)]
    if (mol.GetProp('_molLinkNodes') if mol.HasProp('_molLinkNodes') else '') != '|'.join(links):
        problems.append('link node ranges or neighbours differ after readback')
    return problems


def to_molblock(cxsmiles: str, coords: dict[int, tuple[float, float]] | None = None) -> str:
    params = Chem.SmilesParserParams()
    params.sanitize = False
    mol = Chem.MolFromSmiles(cxsmiles, params)
    if mol is None:
        raise SpecError(['Cannot read CXSMILES; check labels, variable positions and link_nodes.'])
    mol.UpdatePropertyCache(strict=False)
    from rdkit.Chem import rdDepictor
    rdDepictor.Compute2DCoords(mol)
    return Chem.MolToV3KMolBlock(mol)


def _count_range(defs, name):
    return (defs.get(name) or {}).get('count_range') or [1, 1]


def _placements(graph, defs, mol, rng=None):
    """Match each requested occurrence to a distinct site within its group.

    A site can carry different groups up to its hydrogen count. Reroute
    earlier assignments along augmenting paths when the last choice is full.
    With no RNG, test just the mandatory counts for validation.
    """
    sites, capacity, assigned = {}, {}, {}
    for g in graph.groups:
        name = g['group']
        if graph.atoms[graph.index[g['on'][0]]].get('kind') == 'ring':
            if rng and _count_range(defs, name)[0]:
                raise MemberError(f"{name} is required on variable ring {g['on'][0]!r}. "
                                  'Specify its ring atoms and list the available sites in "on".', [name])
            continue
        sites[name] = list(g['on'])
        if rng:
            rng.shuffle(sites[name])
        for ref in sites[name]:
            atom = mol.GetAtomWithIdx(graph.index[ref])
            capacity[ref] = atom.GetTotalNumHs() if atom.GetAtomicNum() else len(graph.groups)
            assigned.setdefault(ref, set())

    def place(name, visited):
        if name in visited:
            return False
        visited.add(name)
        for ref in sites[name]:
            taken = assigned[ref]
            if name in taken:
                continue
            if len(taken) == capacity[ref]:
                displaced = next((old for old in sorted(taken) if place(old, visited)), None)
                if displaced is None:
                    continue
                taken.remove(displaced)
            taken.add(name)
            return True
        return False

    for name, refs in sites.items():
        lo, hi = _count_range(defs, name)
        available = sum(capacity[ref] > 0 for ref in refs)
        count = rng.randint(lo, max(lo, min(hi, available))) if rng else lo
        for _ in range(count):
            visited = set()
            if not place(name, visited):
                blocked = sorted({ref for key in visited for ref in sites[key]})
                raise MemberError(
                    f"Not enough open positions at {', '.join(map(repr, blocked))} for "
                    f"{', '.join(sorted(visited))} ({name} needs {count} distinct sites). "
                    'Add open sites to "on" or lower "count_range" if the claim permits.', visited)
    return assigned


def capacity_warnings(spec) -> list[str]:
    """An overfull claim still draws, but its mandatory groups cannot all fit."""
    spec = load_spec(spec)
    graph = build_graph(spec)
    try:
        _placements(graph, spec.get('definitions') or {}, graph.mol)
    except MemberError as exc:
        return [str(exc)]
    warnings = []
    for group in graph.groups:
        name, refs = group['group'], group['on']
        atoms = [graph.mol.GetAtomWithIdx(graph.index[r]) for r in refs]
        if any(not atom.GetAtomicNum() for atom in atoms):
            continue
        high = _count_range(spec.get('definitions', {}), name)[1]
        available = sum(atom.GetTotalNumHs() > 0 for atom in atoms)
        if high > available:
            warnings.append(f"{name} allows {high} substitutions but only {available} distinct sites are open "
                            f"among {', '.join(refs)}. Check the upper count_range or add sites.")
    return warnings


class MemberError(ValueError):
    """One sampled member could not be built; ``groups`` are the spec groups involved."""

    def __init__(self, message: str, groups=()):
        super().__init__(message)
        self.groups = sorted(set(groups))


def enumerate_members(spec, n: int = 5, seed: int = 0) -> dict:
    """Sample concrete molecules using definition ``values`` (``[*:1]`` fragments).

    ``failures`` holds the distinct reasons a sampled member could not be built,
    ``failed_attempts`` how many samples failed and ``failed_groups`` the groups
    involved.  When no member at all was built, those groups are also listed in
    ``not_enumerated``.
    """
    spec = load_spec(spec)
    try:
        graph = build_graph(spec)
    except SpecError as exc:
        if not exc.groups:
            raise
        return {'members': [], 'undefined': [], 'failures': exc.errors, 'failed_groups': exc.groups,
                'not_enumerated': exc.groups, 'failed_attempts': 0}
    defs = spec.get('definitions') or {}
    rng = random.Random(seed)
    missing = sorted({cx_label(a) for a in graph.atoms
                      if a.get('kind') in ('generic', 'ring') and not (_definition(defs, a) or {}).get('values')})
    results, failures, failed_groups, failed_attempts = [], [], set(), 0
    for k in range(n * 4):
        if len(results) >= n:
            break
        try:
            smi = _one_member(graph, defs, rng)
        except Exception as exc:  # noqa: BLE001 - report and keep sampling
            failed_attempts += 1
            failed_groups.update(getattr(exc, 'groups', ()))
            if str(exc) not in failures:
                failures.append(str(exc))
            continue
        if smi and smi not in results:
            results.append(smi)
    skipped = [g['group'] for g in graph.groups
               if all(graph.atoms[graph.index[r]].get('kind') == 'ring' for r in g['on'])]
    if not results:
        skipped = sorted(set(skipped) | failed_groups)
    return {'members': results, 'undefined': missing, 'failures': failures[:5],
            'failed_attempts': failed_attempts, 'failed_groups': sorted(failed_groups),
            'not_enumerated': skipped,
            'note': '[*:1], [*:2] follow the order in which the bonds of that atom are listed in the spec'}


_SPEC_REF = '_spec_ref'


def _one_member(graph, defs, rng):
    mol = Chem.RWMol(graph.mol)
    for i, info in enumerate(graph.atoms):
        mol.GetAtomWithIdx(i).SetProp(_SPEC_REF, str(info['ref']))
    placed: dict[str, list[str]] = {}  # spec atom id -> the groups attached to it in this sample
    # Retain each original bond's rank when replacing either end of it.
    for bond in mol.GetBonds():
        bond.SetIntProp('_spec_order', bond.GetIdx())
    removal = {i for g in graph.groups for i in (g['star'], g['label_atom'])}
    for i, info in enumerate(graph.atoms):
        if i in removal or not info.get('label'):
            continue
        ref, name = info['ref'], cx_label(info)
        item = _definition(defs, info)
        if not item or not item.get('values'):
            raise MemberError(f"Atom {ref!r} ({name}): supply concrete definition values.", [name])
        text = rng.choice(item['values'])
        placed[ref] = [name]
        target = mol.GetAtomWithIdx(i)
        if text in ELEMENTS:
            target.SetAtomicNum(ELEMENTS[text])
            target.SetNoImplicit(False)
            target.UpdatePropertyCache(strict=False)
        else:
            target.SetProp('_replace', text)
    for ref, names in _placements(graph, defs, mol, rng).items():
        for name in sorted(names):
            item = defs.get(name)
            if not item or not item.get('values'):
                raise MemberError(f"Atom {ref!r}: supply concrete values for {name}.", [name])
            _attach(mol, graph.index[ref], rng.choice(item['values']))
            placed.setdefault(ref, []).append(name)
    for idx in sorted(removal, reverse=True):
        mol.RemoveAtom(idx)
    mol = _expand_pseudo(mol, placed)
    for link in graph.links:
        target = next(a for a in mol.GetAtoms() if a.HasProp(_SPEC_REF) and a.GetProp(_SPEC_REF) == link['atom'])
        repeat = rng.randint(link['min'], link['max'])
        if repeat == 1:
            continue
        if repeat - 1 + mol.GetNumAtoms() > 10000:
            raise MemberError(f"Atom {link['atom']!r}: sample a shorter chain (up to 10000 atoms).", [link['atom']])
        start = target.GetIdx()
        end = target.GetNeighbors()[0].GetIdx()
        mol.RemoveBond(start, end)
        for _ in range(repeat - 1):
            nxt = mol.AddAtom(Chem.Atom(target))
            mol.AddBond(start, nxt, Chem.BondType.SINGLE)
            start = nxt
        mol.AddBond(start, end, Chem.BondType.SINGLE)
    problems = Chem.DetectChemistryProblems(mol)
    if problems:
        raise _member_error(mol, problems, placed)
    Chem.SanitizeMol(mol)
    return Chem.MolToSmiles(mol)


def _member_error(mol, problems, placed) -> MemberError:
    """Describe chemistry problems by spec atom id and by the groups placed there."""
    parts, groups = [], []
    for problem in problems:
        indices = ([problem.GetAtomIdx()] if hasattr(problem, 'GetAtomIdx')
                   else list(problem.GetAtomIndices()) if hasattr(problem, 'GetAtomIndices') else [])
        refs = [mol.GetAtomWithIdx(i).GetProp(_SPEC_REF) for i in indices
                if mol.GetAtomWithIdx(i).HasProp(_SPEC_REF)]
        here = [group for ref in refs for group in placed.get(ref, [])]
        groups += here
        if problem.GetType() == 'AtomValenceException' and refs:
            atom = mol.GetAtomWithIdx(indices[0])
            valence = sum(b.GetBondTypeAsDouble() for b in atom.GetBonds()) + atom.GetNumExplicitHs()
            text = f"atom {refs[0]!r} ({atom.GetSymbol()}) would have valence {valence:g}"
            if here:
                text += f" with {', '.join(sorted(set(here)))} attached; it cannot carry all of them"
        elif refs:
            text = f"{problem.GetType()} at atom {', '.join(repr(r) for r in refs)}"
        else:
            text = problem.Message()
        parts.append(text)
    return MemberError('; '.join(dict.fromkeys(parts)), groups)


def _attach(mol, idx, value):
    frag = Chem.MolFromSmiles(value)
    if frag is None:
        raise ValueError(f'bad value SMILES {value!r}')
    combo = Chem.RWMol(Chem.CombineMols(mol, frag))
    offset = mol.GetNumAtoms()
    star = next(a.GetIdx() + offset for a in frag.GetAtoms() if a.GetAtomicNum() == 0)
    nbr = combo.GetAtomWithIdx(star).GetNeighbors()[0].GetIdx()
    combo.AddBond(idx, nbr, Chem.BondType.SINGLE)
    at = combo.GetAtomWithIdx(idx)
    if at.GetNumExplicitHs():
        at.SetNumExplicitHs(at.GetNumExplicitHs() - 1)
    combo.RemoveAtom(star)
    mol.__init__(combo)


def _expand_pseudo(mol, placed):
    while True:
        target = next((a for a in mol.GetAtoms() if a.HasProp('_replace')), None)
        if target is None:
            return mol
        text = target.GetProp('_replace')
        target.ClearProp('_replace')
        ref = target.GetProp(_SPEC_REF)
        value = Chem.MolFromSmiles(text)
        if value is None:
            raise ValueError(f'bad value SMILES {text!r}')
        stars = sorted((a for a in value.GetAtoms() if a.GetAtomicNum() == 0),
                       key=lambda a: a.GetAtomMapNum())
        nbrs = sorted((b.GetIntProp('_spec_order'), b.GetOtherAtomIdx(target.GetIdx()), b.GetBondType())
                      for b in target.GetBonds() if b.HasProp('_spec_order'))
        if len(stars) != len(nbrs) or len(nbrs) != target.GetDegree():
            raise MemberError(f"Atom {ref!r}: choose a value with {target.GetDegree()} attachment points "
                              f"instead of {text!r}.", placed[ref])
        for atom in value.GetAtoms():
            atom.SetProp(_SPEC_REF, ref)
        combo = Chem.RWMol(Chem.CombineMols(mol, value))
        offset = mol.GetNumAtoms()
        for (rank, nbr, btype), star in zip(nbrs, stars):
            inner = star.GetNeighbors()[0].GetIdx() + offset
            combo.AddBond(nbr, inner, btype)
            combo.GetBondBetweenAtoms(nbr, inner).SetIntProp('_spec_order', rank)
        for idx in sorted([s.GetIdx() + offset for s in stars] + [target.GetIdx()], reverse=True):
            combo.RemoveAtom(idx)
        mol = combo


def compile_spec(spec) -> dict:
    """Spec -> {'cxsmiles', 'molblock', 'labels', 'checks'} plus the graph for writers."""
    graph = build_graph(spec)
    cx = to_cxsmiles(graph)
    return {'graph': graph, 'cxsmiles': cx, 'molblock': to_molblock(cx),
            'checks': check_cxsmiles(graph, cx)}


__all__ = ['Graph', 'SpecError', 'build_graph', 'to_cxsmiles', 'check_cxsmiles', 'to_molblock',
           'enumerate_members', 'compile_spec', 'label_runs']
