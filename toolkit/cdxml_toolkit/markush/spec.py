"""Markush spec (``markush.json``) validation and label markup.

The spec is the source of truth for a generic structure.  Atoms are named by
id (``co1``, ``Z``) or ``fragment:locant`` (``ind:C5``); indices never appear.
Error messages say what to change so a small model can repair its answer.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from rdkit import Chem

from .templates import TEMPLATES, locants, template_mol

ELEMENTS = {'C': 6, 'N': 7, 'O': 8, 'S': 16, 'P': 15, 'F': 9, 'Cl': 17, 'Br': 35, 'I': 53, 'B': 5, 'Si': 14}
ID_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
_MARKUP_RE = re.compile(r'([\^_])(\{[^{}]+\}|[^{}^_])')


def label_runs(label: str) -> list[tuple[str, str]]:
    """``R^{A}`` -> [('R','normal'), ('A','sup')]; ``(R^{B})_{q}`` keeps parentheses."""
    runs, pos = [], 0
    for match in _MARKUP_RE.finditer(label):
        if match.start() > pos:
            runs.append((label[pos:match.start()], 'normal'))
        text = match.group(2)
        text = text[1:-1] if text.startswith('{') else text
        runs.append((text, 'sup' if match.group(1) == '^' else 'sub'))
        pos = match.end()
    if pos < len(label):
        runs.append((label[pos:], 'normal'))
    return [r for r in runs if r[0]]


def plain_label(label: str) -> str:
    """Label text safe for CXSMILES ``$...$`` fields."""
    text = ''.join(t for t, _ in label_runs(label))
    return re.sub(r'[^A-Za-z0-9_+-]', '', text) or 'R'


class SpecError(ValueError):
    def __init__(self, errors, groups=()):
        super().__init__('Markush spec is invalid:\n- ' + '\n- '.join(errors))
        self.errors = list(errors)
        self.groups = sorted(set(groups))


def load_spec(spec) -> dict:
    if isinstance(spec, dict):
        return spec
    try:
        data = json.loads(Path(spec).expanduser().read_text(encoding='utf-8-sig'))
        if not isinstance(data, dict):
            raise ValueError('expected an object')
        return data
    except (ValueError, OSError, TypeError) as exc:
        raise SpecError([f'Provide a readable JSON spec object: {exc}.']) from exc


def _bond_parts(bond):
    if isinstance(bond, dict):
        return bond.get('a'), bond.get('b'), bond.get('order', 1), bond.get('display')
    if isinstance(bond, (list, tuple)) and len(bond) in (2, 3):
        return bond[0], bond[1], (bond[2] if len(bond) == 3 else 1), None
    return None, None, None, None


def references(spec: dict) -> dict[str, str]:
    """Every addressable atom reference -> kind ('template', 'atom', 'ring')."""
    refs = {}
    for frag in spec.get('fragments', []):
        if frag.get('template') in TEMPLATES:
            for loc in locants(frag['template']):
                refs[f"{frag.get('id')}:{loc}"] = 'template'
    for atom in spec.get('atoms', []):
        refs[atom.get('id')] = 'ring' if atom.get('kind') == 'variable_ring' else 'atom'
    return refs


def valid_label(text):
    if not isinstance(text, str) or not text.strip() or not label_runs(text):
        return False
    rest = _MARKUP_RE.sub('', text)
    if re.search(r'[{}^_]', rest) or re.search(r'[\x00-\x1f\ud800-\udfff\ufffe\uffff]', text):
        return False
    depth = 0
    for char in text:
        depth += (char == '(') - (char == ')')
        if depth < 0:
            return False
    return depth == 0


def definition_errors(name, item, need=None, *, allow_element=False):
    """Validate both claim answers and hand-written definitions."""
    if not isinstance(item, dict):
        return [f'{name}: give an object with "text" and/or "values".']
    errors = []
    if not isinstance(item.get('text', ''), str):
        errors.append(f'{name}: give claim text as a string.')
    counts = item.get('count_range', [])
    if counts != [] and not (isinstance(counts, list) and len(counts) == 2
                             and all(type(x) is int for x in counts) and 0 <= counts[0] <= counts[1]):
        errors.append(f'{name}: give count_range as integers [min, max] with 0 <= min <= max.')
    values = item.get('values', [])
    if not isinstance(values, list):
        return errors + [f'{name}: give values as a list of SMILES strings or [] for a class.']
    if need is None:
        return errors  # check SMILES once the graph supplies the attachment count
    params = Chem.SmilesParserParams()
    params.parseName = False
    for text in values:
        if isinstance(text, str) and text in ELEMENTS and allow_element:
            continue
        mol = Chem.MolFromSmiles(text, params) if isinstance(text, str) and text.strip() else None
        stars = [a for a in mol.GetAtoms() if not a.GetAtomicNum()] if mol else []
        if (not mol or len(Chem.GetMolFrags(mol)) != 1
                or sorted(a.GetAtomMapNum() for a in stars) != list(range(1, need + 1))
                or any(a.GetDegree() != 1 or not a.GetNeighbors()[0].GetAtomicNum() for a in stars)):
            points = ', '.join(f'[*:{i + 1}]' for i in range(need)) or 'no attachment points'
            errors.append(f'{name}: replace {text!r} with one connected SMILES with {points} '
                          'as terminal attachments, or leave values empty for a class.')
    return errors


def validate_spec(spec) -> list[str]:
    """Return a list of actionable problems; empty means the spec compiles."""
    try:
        spec = load_spec(spec)
    except SpecError as exc:
        return exc.errors
    errors: list[str] = []
    for key in ('fragments', 'atoms', 'bonds', 'variable_position', 'link_nodes'):
        items = spec.get(key, [])
        if not isinstance(items, list) or (key != 'bonds' and not all(isinstance(x, dict) for x in items)):
            errors.append(f'{key}: supply a list of { "bonds" if key == "bonds" else "objects" }.')
    if not isinstance(spec.get('definitions', {}), dict):
        errors.append('Give definitions as an object keyed by label or id.')
    if errors:
        return errors
    if not spec.get('atoms') and not spec.get('fragments'):
        errors.append('Supply at least one atom or fragment.')
    if type(spec.get('version')) is not int or spec['version'] != 1:
        errors.append('Set "version": 1.')
    seen = set()
    pairs = set()
    templates = {}
    for frag in spec.get('fragments', []):
        if not isinstance(frag.get('replace', {}), dict) or not isinstance(frag.get('double', []), list):
            return ['Give fragment replace as a locant-to-label object and double as a list of locant pairs.']
        if not isinstance(frag.get('template'), str) or not isinstance(frag.get('id'), str):
            return ['Give each fragment a string id and template name.']
    if any(not isinstance(atom.get('id'), str) for atom in spec.get('atoms', [])):
        return ['Give each atom a string id starting with a letter.']
    for i, frag in enumerate(spec.get('fragments', [])):
        fid, tpl = frag.get('id'), frag.get('template')
        if not fid or not ID_RE.match(str(fid)):
            errors.append(f'fragments[{i}]: "id" must be letters/digits/underscore and start with a letter.')
        elif fid in seen:
            errors.append(f'fragments[{i}]: id {fid!r} is used twice; give each fragment its own id.')
        seen.add(fid)
        if tpl not in TEMPLATES:
            errors.append(f'fragments[{i}] ({fid}): unknown template {tpl!r}. Allowed: {", ".join(sorted(TEMPLATES))}.')
            continue
        valid = locants(tpl)
        templates[fid] = tpl
        tmol = template_mol(tpl)
        pairs.update(frozenset(f"{fid}:{a.GetProp('locant')}" for a in (b.GetBeginAtom(), b.GetEndAtom()))
                     for b in tmol.GetBonds())
        for pair in frag.get('double') or []:
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2 and all(p in valid for p in pair)):
                errors.append(f'fragments[{i}] ({fid}): "double" entries are locant pairs from {", ".join(valid)}; got {pair!r}.')
                continue
            idx = {a.GetProp('locant'): a.GetIdx() for a in tmol.GetAtoms()}
            if tmol.GetBondBetweenAtoms(idx[pair[0]], idx[pair[1]]) is None:
                errors.append(f'fragments[{i}] ({fid}): {pair[0]} and {pair[1]} are not bonded in {tpl}.')
        for loc, label in (frag.get('replace') or {}).items():
            if loc not in valid:
                errors.append(f'fragments[{i}] ({fid}): replace uses locant {loc!r}, but {tpl} has {", ".join(valid)}.')
            if not valid_label(label):
                errors.append(f'fragments[{i}] ({fid}): replace[{loc!r}] must be a label string such as "G^{{1}}".')
    for i, atom in enumerate(spec.get('atoms', [])):
        aid = atom.get('id')
        if not aid or not ID_RE.match(str(aid)):
            errors.append(f'atoms[{i}]: "id" must be letters/digits/underscore and start with a letter (got {aid!r}).')
            continue
        if aid in seen:
            errors.append(f'atoms[{i}]: id {aid!r} is already used; ids must be unique.')
        seen.add(aid)
        has_el, has_label = 'element' in atom, 'label' in atom
        if has_el == has_label:
            errors.append(f'atoms[{i}] ({aid}): give exactly one of "element" (C, N, O, ...) or "label" (R^{{1}}, L, Z, ...).')
        if has_el and (not isinstance(atom['element'], str) or atom['element'] not in ELEMENTS):
            errors.append(f'atoms[{i}] ({aid}): element {atom["element"]!r} is not one of {", ".join(ELEMENTS)}.')
        if has_label and not valid_label(atom['label']):
            errors.append(f'atoms[{i}] ({aid}): supply a non-empty label with balanced markup such as R^{{1}}.')
        if 'charge' in atom and (not has_el or type(atom['charge']) is not int or not -128 <= atom['charge'] <= 127):
            errors.append(f'atoms[{i}] ({aid}): give an integer formal charge on an element.')
        if 'h' in atom and (not has_el or type(atom['h']) is not int or not 0 <= atom['h'] <= 255):
            errors.append(f'atoms[{i}] ({aid}): h must be a nonnegative hydrogen count on an element.')
        if atom.get('kind') == 'variable_ring' and not has_label:
            errors.append(f'atoms[{i}] ({aid}): give a variable_ring a label instead of an element.')
        if atom.get('kind') not in (None, 'variable_ring'):
            errors.append(f'atoms[{i}] ({aid}): "kind" may only be "variable_ring".')
    refs = references(spec)

    def check_ref(ref, where):
        if isinstance(ref, str) and ref in refs:
            return
        fid = str(ref).split(':')[0]
        tpl = templates.get(fid)
        hint = f'{fid} is {tpl} with locants {", ".join(locants(tpl))}' if tpl else 'use a declared atom id'
        errors.append(f'{where}: unknown atom {ref!r}; {hint}.')

    for i, bond in enumerate(spec.get('bonds', [])):
        a, b, order, display = _bond_parts(bond)
        if not isinstance(a, str) or not isinstance(b, str):
            errors.append(f'bonds[{i}]: write a bond as ["a", "b"] or ["a", "b", 2].')
            continue
        for ref in (a, b):
            check_ref(ref, f'bonds[{i}]')
        if type(order) is not int or order not in (1, 2, 3):
            errors.append(f'bonds[{i}]: order must be 1, 2 or 3.')
        if display not in (None, 'arc'):
            errors.append(f'bonds[{i}]: "display" may only be "arc".')
        key = frozenset((a, b))
        if a == b:
            errors.append(f'bonds[{i}]: an atom cannot bond to itself ({a}).')
        elif key in pairs:
            errors.append(f'bonds[{i}]: {a}-{b} is listed twice.')
        pairs.add(key)
    for atom in spec.get('atoms', []):
        members = atom.get('members', [])
        ref = atom['id']
        if not isinstance(members, list) or not all(isinstance(m, str) for m in members):
            errors.append(f'{ref}: give members as a list of atom ids.')
            continue
        if not members:
            continue
        for m in members:
            check_ref(m, f'{ref} members')
        if (refs.get(ref) != 'ring' or len(set(members)) != len(members) or len(members) < 2
                or any(refs.get(m) == 'ring' for m in members)):
            errors.append(f'{ref}: use at least two distinct ordinary members on a variable ring.')
        elif any(frozenset((m, ref)) in pairs for m in (members[0], members[-1])):
            errors.append(f'{ref}: remove explicit closure bonds to its first and last members.')
    for i, group in enumerate(spec.get('variable_position', [])):
        name = group.get('group')
        if not isinstance(name, str) or not ID_RE.fullmatch(name) or name in seen:
            errors.append(f'variable_position[{i}]: give "group" a unique plain name like "RB".')
        else:
            seen.add(name)
        if 'label' in group and not valid_label(group['label']):
            errors.append(f'variable_position[{i}]: supply a non-empty label with balanced markup.')
        on = group.get('on')
        if not isinstance(on, list) or not on or not all(isinstance(r, str) for r in on):
            errors.append(f'variable_position[{i}]: "on" must list the atoms the group may attach to.')
            continue
        for ref in on:
            check_ref(ref, f'variable_position[{i}]')
        if len(set(on)) != len(on):
            errors.append(f'variable_position[{i}]: list distinct sites in "on".')
        if len({r.split(':')[0] for r in on if ':' in r}) > 1 or (
                len(on) > 1 and any(refs.get(r) == 'ring' for r in on)):
            errors.append(f'variable_position[{i}]: use sites in one ring or a single variable ring.')
    linked = set()
    for i, link in enumerate(spec.get('link_nodes', [])):
        ref = link.get('atom')
        if isinstance(ref, str):
            if ref in linked or set(link) - {'atom', 'min', 'max'}:
                errors.append(f'link_nodes[{i}]: use one flat atom/min/max entry per atom; nested repeats '
                              'cannot be represented by LN. Expand the inner repeat explicitly.')
            linked.add(ref)
        check_ref(link.get('atom'), f'link_nodes[{i}]')
        lo, hi = link.get('min'), link.get('max')
        if not (type(lo) is int and type(hi) is int and 1 <= lo <= hi <= 2147483647):
            errors.append(f'link_nodes[{i}]: need integers 1 <= min <= max <= 2147483647.')
    for name, item in (spec.get('definitions') or {}).items():
        errors.extend(definition_errors(f'definitions[{name!r}]', item))
    return errors
