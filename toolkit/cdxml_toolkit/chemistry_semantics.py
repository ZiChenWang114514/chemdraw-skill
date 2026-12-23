"""Output-derived chemical identity. Never infer success from drawing metadata."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from functools import reduce
from pathlib import Path
from xml.etree import ElementTree as ET
from rdkit import Chem


# Leave atom maps and native SMILES bond syntax intact; omit CDXML 2D coordinates.
STEREO_CX_FIELDS = Chem.CXSmilesFields.CX_ENHANCEDSTEREO | Chem.CXSmilesFields.CX_BOND_ATROPISOMER


def stereo_smiles(mol):
    flags = STEREO_CX_FIELDS
    if any(a.GetAtomicNum() == 0 and a.HasProp('atomLabel') and a.GetProp('atomLabel') != '*'
           for a in mol.GetAtoms()):
        flags |= Chem.CXSmilesFields.CX_ATOM_LABELS
    return Chem.MolToCXSmiles(mol, Chem.SmilesWriteParams(), flags)


def has_relative_stereo(mol):
    return any(group.GetGroupType() != Chem.StereoGroupType.STEREO_ABSOLUTE
               for group in mol.GetStereoGroups())


def has_generic_atoms(mol):
    return any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms())


def mol_with_written_hydrogens(smiles):
    """The molecule of ``smiles`` keeping every hydrogen written as its own atom, in SMILES order.

    ``Chem.MolFromSmiles`` folds ``[H]C`` into the carbon, so the hydrogen a base removes could
    be neither drawn nor pointed at. A SMILES without such atoms gives the same molecule either way.
    """
    params = Chem.SmilesParserParams()
    params.removeHs = False
    return Chem.MolFromSmiles(smiles, params)


def mark_written_hydrogens(mol, smiles):
    """Mark the stereocentres of ``mol`` (parsed from ``smiles``) whose hydrogen was written as [H].

    The parser folds such a hydrogen into its atom; the mark is the property ``_written_hydrogen``.
    """
    full = mol_with_written_hydrogens(smiles)
    kept = [a for a in full.GetAtoms() if a.GetAtomicNum() != 1]
    heavy = [a for a in mol.GetAtoms() if a.GetAtomicNum() != 1]
    for atom, source in zip(heavy, kept):
        if (atom.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED and atom.GetTotalNumHs() == 1
                and any(n.GetAtomicNum() == 1 for n in source.GetNeighbors())):
            atom.SetBoolProp('_written_hydrogen', True)


def conventional_halogen_oxides(mol):
    """``mol`` with Cl(3+) and four O(-) of a perchlorate written with double bonds, as chemists draw it.

    RDKit separates the charges of every halogen oxide when it reads one, so the drawn form still
    reads back as the same molecule. The result is for drawing only. Other molecules are returned as given.
    """
    out = None
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() not in (17, 35, 53) or atom.GetFormalCharge() < 1:
            continue
        oxides = [n.GetIdx() for n in atom.GetNeighbors()
                  if n.GetAtomicNum() == 8 and n.GetFormalCharge() == -1 and n.GetDegree() == 1]
        out = out if out is not None else Chem.RWMol(mol)
        centre = out.GetAtomWithIdx(atom.GetIdx())
        for index in oxides[:atom.GetFormalCharge()]:
            out.GetBondBetweenAtoms(atom.GetIdx(), index).SetBondType(Chem.BondType.DOUBLE)
            out.GetAtomWithIdx(index).SetFormalCharge(0)
            centre.SetFormalCharge(centre.GetFormalCharge() - 1)
    return mol if out is None else out.GetMol()


def semantic_key(mol):
    copy = Chem.Mol(mol)
    for atom in copy.GetAtoms():
        atom.SetAtomMapNum(0)
    copy = Chem.RemoveHs(copy)
    # Canonicalize groups, including the equivalent explicit/implicit ABS case.
    copy = Chem.CanonicalizeStereoGroups(copy)
    flags = (
        Chem.CXSmilesFields.CX_ENHANCEDSTEREO
        | Chem.CXSmilesFields.CX_COORDINATE_BONDS
        | Chem.CXSmilesFields.CX_BOND_ATROPISOMER
    )
    return Chem.MolToCXSmiles(copy, Chem.SmilesWriteParams(), flags)


# Elements that are not metals; any other element alone and uncharged is the element itself.
_NONMETALS = {1, 2, 5, 6, 7, 8, 9, 10, 14, 15, 16, 17, 18, 33, 34, 35, 36, 52, 53, 54, 85, 86}


def _elemental_metal(atom):
    """A lone, neutral metal atom ("[Mg]" for magnesium turnings): RDKit counts its
    free valences as radical electrons, but it is drawn and read back as the element."""
    return (atom.GetDegree() == 0 and atom.GetFormalCharge() == 0 and atom.GetTotalNumHs() == 0
            and atom.GetAtomicNum() not in _NONMETALS)


def require_supported(
    mol,
    *,
    allow_radicals: bool = False,
    allow_dative: bool = True,
    allow_atropisomers: bool = True,
):
    if mol is None:
        raise ValueError("Invalid chemical structure.")
    allowed = {Chem.ChiralType.CHI_UNSPECIFIED, Chem.ChiralType.CHI_TETRAHEDRAL_CW,
               Chem.ChiralType.CHI_TETRAHEDRAL_CCW}
    if any(a.GetChiralTag() not in allowed for a in mol.GetAtoms()):
        raise ValueError('unsupported_stereochemistry: non-tetrahedral center needs a native template')
    if not allow_radicals and any(a.GetNumRadicalElectrons() and not _elemental_metal(a) for a in mol.GetAtoms()):
        raise ValueError('unsupported_radical: use a verified native template; radical export is not yet validated')
    if not allow_dative and any(
        b.GetBondType() in (
            Chem.BondType.DATIVE,
            Chem.BondType.DATIVEL,
            Chem.BondType.DATIVER,
            Chem.BondType.DATIVEONE,
        )
        for b in mol.GetBonds()
    ):
        raise ValueError('unsupported_coordination_bond: dative bond needs coordination support')
    if not allow_atropisomers and any(
        b.GetStereo() in (Chem.BondStereo.STEREOATROPCW, Chem.BondStereo.STEREOATROPCCW)
        for b in mol.GetBonds()
    ):
        raise ValueError('unsupported_stereochemistry: atropisomer needs a native template')


def unresolved_node_label(node):
    """Return the authored query label, including ChemDraw's Unspecified save-back form."""
    kind = node.get('NodeType')
    if kind not in ('GenericNickname', 'Unspecified'):
        return None
    if kind == 'GenericNickname' and node.find('fragment') is not None:
        return None
    caption = node.find('t')
    text = ''.join(caption.itertext()).strip() if caption is not None else ''
    return node.get('GenericNickname') or text or ('*' if kind == 'GenericNickname' else None)


def _donor_labels_spelled_out(fragment):
    """``fragment`` with each label that starts a donor bond (Ph3P->Pd) replaced by the atoms it stands for.

    RDKit turns such a bond round when it expands the label itself.
    """
    labels = {n.get('id'): n for n in fragment.findall('n') if n.find('fragment') is not None}
    starts = {b.get('B') for b in fragment.findall('b') if b.get('Order') == 'dative'} & set(labels)
    if not starts:
        return fragment
    fragment = deepcopy(fragment)
    for label in [n for n in fragment.findall('n') if n.get('id') in starts]:
        inner = label.find('fragment')
        ports = {n.get('id') for n in inner.findall('n') if n.get('NodeType') == 'ExternalConnectionPoint'}
        joins = [b for b in inner.findall('b') if {b.get('B'), b.get('E')} & ports]
        if len(ports) != 1 or len(joins) != 1:
            continue
        head = joins[0].get('E') if joins[0].get('B') in ports else joins[0].get('B')
        fragment.remove(label)
        fragment.extend(n for n in inner.findall('n') if n.get('id') not in ports)
        fragment.extend(b for b in inner.findall('b') if b is not joins[0])
        for bond in fragment.findall('b'):
            for end in ('B', 'E'):
                if bond.get(end) == label.get('id'):
                    bond.set(end, head)
    return fragment


def read_fragment_element(fragment, *, sanitize=True, remove_hs=True):
    """Molecules RDKit reads from one ``<fragment>`` element (a list; may be empty)."""
    labels = {}
    fragment = _donor_labels_spelled_out(fragment)
    if any(unresolved_node_label(n) is not None for n in fragment.iter('n')):
        fragment = deepcopy(fragment)
        for node in fragment.iter('n'):
            name = unresolved_node_label(node)
            if name is None:
                continue
            if node.get('NodeType') == 'Unspecified':
                # Native save-back can insert a guessed subgraph under a label it could not resolve.
                for attempt in node.findall('fragment'):
                    node.remove(attempt)
                node.set('NodeType', 'GenericNickname')
                node.set('GenericNickname', name)
            # Native query tokens have specific query semantics (including numbered R groups).
            # A custom nickname otherwise falls back to carbon. Use a wildcard on the
            # reader copy and restore its label on the parsed atom, even inside a fragment.
            if name and name not in ('*', 'A', 'a', 'AH', 'Q', 'QH', 'X', 'XH', 'M', 'MH', 'R') \
                    and not (name.startswith('R') and name[1:].isdigit()):
                marker = f'R_cdxml_{len(labels)}'
                labels[marker] = name
                node.set('GenericNickname', marker)
                for caption in node.findall('t'):
                    node.remove(caption)
            node.set('Element', '0')
    block = '<CDXML><page id="90000000">' + ET.tostring(fragment, encoding='unicode') + '</page></CDXML>'
    molecules = list(Chem.MolsFromCDXML(block, sanitize=sanitize, removeHs=remove_hs))
    for mol in molecules:
        for atom in mol.GetAtoms():
            if atom.GetAtomicNum() or not atom.HasProp('atomLabel'):
                continue
            name = atom.GetProp('atomLabel')
            if name in labels:
                atom.SetProp('atomLabel', labels[name])
            elif name.startswith('R') and name[1:].isdigit():
                atom.SetIsotope(int(name[1:]))  # R1 is [1*], so R1 and R2 stay different groups
    return molecules


def read_fragments(value):
    """Top-level CDXML fragments as ``(fragment_id, mol)`` pairs, in document order."""
    root = ET.parse(str(value)).getroot() if isinstance(value, Path) else ET.fromstring(value)
    # Reaction text IDs are not molecules. Parse each top-level fragment separately.
    parents = {child: parent for parent in root.iter() for child in parent}
    results = []
    for fragment in root.iter('fragment'):
        parent = parents.get(fragment)
        nested = False
        while parent is not None:
            if parent.tag == 'fragment':
                nested = True
                break
            parent = parents.get(parent)
        if nested:
            continue
        parsed = read_fragment_element(fragment)
        if not parsed:
            raise ValueError(f"unreadable_chemical_fragment: fragment id {fragment.get('id', '?')} has no atoms "
                             "a chemistry reader can parse; put text, shapes and graphics outside <fragment>, "
                             "and give every <n> an element or a recognised label")
        nodes = fragment.findall('n')
        if len(parsed) == 1 and len(nodes) == 1 and parsed[0].GetNumAtoms() == 1 \
                and nodes[0].get('NumHydrogens', '').isdigit():
            # RDKit's reader fills a lone atom's valence with H and ignores NumHydrogens:
            # magnesium metal would come back as MgH2.
            mol = Chem.RWMol(parsed[0])
            atom = mol.GetAtomWithIdx(0)
            atom.SetNumExplicitHs(int(nodes[0].get('NumHydrogens')))
            atom.SetNoImplicit(True)
            rad_attr = nodes[0].get('Radical', '')
            if rad_attr == 'Doublet':
                atom.SetNumRadicalElectrons(1)
            elif rad_attr in ('Triplet', 'Diradical'):
                atom.SetNumRadicalElectrons(2)
            Chem.SanitizeMol(mol)
            if rad_attr == 'Doublet':
                mol.GetAtomWithIdx(0).SetNumRadicalElectrons(1)
            elif rad_attr in ('Triplet', 'Diradical'):
                mol.GetAtomWithIdx(0).SetNumRadicalElectrons(2)
            parsed = [mol.GetMol()]
        results.extend((fragment.get('id'), mol) for mol in parsed)
    if not results:
        raise ValueError('no_chemical_fragments')
    return results


def read_molecules(value):
    return [mol for _, mol in read_fragments(value)]


def identity_sensitive_drawing(source):
    """Return a drawing's molecular graph when native SMILES could lose groups or queries."""
    if isinstance(source, str) and '<CDXML' in source:
        text = source
    elif str(source).lower().endswith('.cdxml') and Path(source).is_file():
        text = Path(source).read_text(encoding='utf-8-sig')
    else:
        return None
    if not any(marker in text for marker in ('EnhancedStereoType', 'GenericNickname', 'Unspecified')):
        return None
    root = ET.fromstring(text)
    if not any(unresolved_node_label(n) is not None or
               n.get('EnhancedStereoType', '').lower() in ('or', 'and') for n in root.iter('n')):
        return None
    if root.find('.//step') is not None or root.find('.//arrow') is not None:
        raise ValueError('Drawing has reaction geometry and enhanced stereo or generic atoms. '
                         'Use parse_reaction for species and roles, or export_structures for individual fragments.')
    return reduce(Chem.CombineMols, read_molecules(text))


def validate_fragment(smiles, xml, *, allow_radicals: bool = True):
    source = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) else Chem.Mol(smiles)
    if source is None:
        raise ValueError('invalid_source_smiles')
    require_supported(source, allow_radicals=allow_radicals)
    actual = read_molecules('<CDXML><page id="90000000">' + xml + '</page></CDXML>')
    combined = actual[0]
    for mol in actual[1:]:
        combined = Chem.CombineMols(combined, mol)
    expected, observed = semantic_key(source), semantic_key(combined)
    if expected != observed:
        raise ValueError(f'chemical_semantics_changed: source={expected}; roundtrip={observed}')
    return {'status': 'preserved', 'source_cxsmiles': expected,
            'roundtrip_cxsmiles': observed, 'method': 'final_cdxml_roundtrip',
            'stereo_groups': len(source.GetStereoGroups())}


def document_inventory(path):
    return Counter(semantic_key(m) for m in read_molecules(Path(path)))


def validate_document_preserved(source, output):
    before, after = document_inventory(source), document_inventory(output)
    if before != after:
        raise ValueError('chemical_semantics_changed: layout operation changed the molecule inventory')
    return {'status': 'preserved', 'method': 'final_cdxml_roundtrip', 'molecules': sum(after.values())}
