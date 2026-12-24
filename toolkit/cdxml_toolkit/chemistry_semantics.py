"""Output-derived chemical identity. Never infer success from drawing metadata."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from functools import reduce
from pathlib import Path
from xml.etree import ElementTree as ET
from rdkit import Chem

from .constants import NONMETALS


# Leave atom maps and native SMILES bond syntax intact; omit CDXML 2D coordinates.
STEREO_CX_FIELDS = Chem.CXSmilesFields.CX_ENHANCEDSTEREO | Chem.CXSmilesFields.CX_BOND_ATROPISOMER


ATROPISOMERS = (Chem.BondStereo.STEREOATROPCW, Chem.BondStereo.STEREOATROPCCW)


def stereo_smiles(mol):
    flags = STEREO_CX_FIELDS
    donors = any(b.GetBondType() == Chem.BondType.DATIVE for b in mol.GetBonds())
    if any(a.GetAtomicNum() == 0 and a.HasProp('atomLabel') and a.GetProp('atomLabel') != '*'
           for a in mol.GetAtoms()):
        flags |= Chem.CXSmilesFields.CX_ATOM_LABELS
    text = Chem.MolToCXSmiles(mol, Chem.SmilesWriteParams(), flags)
    if not donors:
        return text
    # CXSMILES writes a donor bond as a plain one and lists it in the extension; plain SMILES has the arrow.
    if ' |' not in text:
        return Chem.MolToSmiles(mol)
    return Chem.MolToCXSmiles(mol, Chem.SmilesWriteParams(), flags | Chem.CXSmilesFields.CX_COORDINATE_BONDS)


def settle_stereo(mol):
    """Drop, in place, the configurations that ``mol`` no longer has after an edit.

    A ring centre whose cis/trans partner was cleared or cut away is not a centre any more, but RDKit
    keeps the pair on the atoms and would write its mark relative to a partner that has none.
    """
    for atom in mol.GetAtoms():
        atom.ClearProp('_ringStereoAtoms')
    Chem.FindPotentialStereo(mol, cleanIt=True, flagPossible=False)
    # Without this mark (sanitizing removes it) the SMILES writer drops E/Z that has no bond directions.
    mol.SetIntProp('_StereochemDone', 1)


def has_relative_stereo(mol):
    return any(group.GetGroupType() != Chem.StereoGroupType.STEREO_ABSOLUTE
               for group in mol.GetStereoGroups())


def has_stereo_axis(mol):
    return any(bond.GetStereo() in ATROPISOMERS for bond in mol.GetBonds())


def inchi_gap(mol):
    """What the standard InChI of ``mol`` would leave out, so that it is not reported; None when nothing."""
    if has_relative_stereo(mol):
        return 'enhanced AND/OR stereo'
    return 'the configuration of its stereo axis' if has_stereo_axis(mol) else None


def lost_stereo(before, after):
    """A warning when an edit of ``before`` left ``after`` with fewer AND/OR centres or stereo axes, or None."""
    def grouped(mol):
        return sum(len(g.GetAtoms()) for g in mol.GetStereoGroups()
                   if g.GetGroupType() != Chem.StereoGroupType.STEREO_ABSOLUTE)

    lost = [text for text, fewer in (('AND/OR stereo group membership', grouped(after) < grouped(before)),
                                     ('the configuration of a stereo axis', has_stereo_axis(before) and not has_stereo_axis(after)))
            if fewer]
    return f"The edit did not keep {' or '.join(lost)} of the input." if lost else None


def _lowest_neighbour(bond, end):
    """The neighbour an atropisomer label is counted from at one end of its bond."""
    other = bond.GetOtherAtomIdx(end)
    return min((n.GetIdx() for n in bond.GetOwningMol().GetAtomWithIdx(end).GetNeighbors()
                if n.GetIdx() != other), default=None)


def carried_axis(bond, kept, new):
    """The atropisomer label that ``bond`` has on ``kept``, the same bond in another molecule.

    ``new`` maps atom indices to that molecule. A label counts from the lowest-numbered neighbour at
    each end, so it changes with the numbering. None when one of those neighbours is not mapped.
    """
    ends = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
    lowest = [(new.get(_lowest_neighbour(bond, i)), _lowest_neighbour(kept, new[i])) for i in ends]
    if any(old is None for old, _ in lowest):
        return None
    return ATROPISOMERS[ATROPISOMERS.index(bond.GetStereo()) ^ (sum(old != now for old, now in lowest) % 2)]


def carry_stereo(source, product):
    """``product`` of a one-reactant reaction on ``source`` with its AND/OR groups and stereo axes restored.

    RDKit's reaction runner copies tetrahedral tags and E/Z only. The atoms
    are followed by the source index the runner leaves on each one.
    """
    new = {a.GetIntProp('react_atom_idx'): a.GetIdx() for a in product.GetAtoms() if a.HasProp('react_atom_idx')}
    out = Chem.RWMol(product)
    for bond in source.GetBonds():
        ends = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if bond.GetStereo() not in ATROPISOMERS or not all(i in new for i in ends):
            continue
        kept = out.GetBondBetweenAtoms(*(new[i] for i in ends))
        if kept is None or kept.GetBondType() != Chem.BondType.SINGLE:
            continue
        label = carried_axis(bond, kept, new)
        if label is not None:
            kept.SetStereo(label)
    groups = []
    for group in source.GetStereoGroups():
        atoms = [new[a.GetIdx()] for a in group.GetAtoms() if a.GetIdx() in new
                 and out.GetAtomWithIdx(new[a.GetIdx()]).GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED]
        if atoms and group.GetGroupType() != Chem.StereoGroupType.STEREO_ABSOLUTE:
            groups.append(Chem.CreateStereoGroup(group.GetGroupType(), out, atoms))
    if groups:
        out.SetStereoGroups(groups)
    return out.GetMol()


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


def drawing_smiles(mol):
    """CXSMILES that keeps what a new layout must still draw: enhanced and axial stereo and wavy bonds."""
    return Chem.MolToCXSmiles(mol, Chem.SmilesWriteParams(), STEREO_CX_FIELDS
                              | Chem.CXSmilesFields.CX_COORDINATE_BONDS | Chem.CXSmilesFields.CX_BOND_CFG)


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
    if out is None:
        return mol
    out.UpdatePropertyCache(strict=False)
    return out.GetMol()


def clear_ring_geometry(mol):
    """Drop, in place, E/Z of a C=N or C=C that a metal closes into a small ring: it has one possible geometry."""
    if not any(b.GetBondType() == Chem.BondType.DATIVE for b in mol.GetBonds()):
        return
    rings = _small_rings(mol, 7)
    for bond in mol.GetBonds():
        if bond.GetStereo() != Chem.BondStereo.STEREONONE and _in_ring(bond, rings):
            bond.SetStereo(Chem.BondStereo.STEREONONE)
        if bond.GetBondDir() in (Chem.BondDir.ENDUPRIGHT, Chem.BondDir.ENDDOWNRIGHT):
            bond.SetBondDir(Chem.BondDir.NONE)  # the slashes of the geometry just removed; kept ones are rewritten


# The stereo tags that name the isomer of a metal complex, and the shape each is for.
METAL_SHAPES = {Chem.ChiralType.CHI_SQUAREPLANAR: 'SP', Chem.ChiralType.CHI_TRIGONALBIPYRAMIDAL: 'TB',
                Chem.ChiralType.CHI_OCTAHEDRAL: 'OH'}


def has_metal_stereo(mol):
    return any(a.GetChiralTag() in METAL_SHAPES for a in mol.GetAtoms())


def wedge_bonds(mol):
    """Wedge ``mol`` as RDKit does, with the rings that a metal closes counted as rings.

    A stereocentre in a chelate ring then has its wedge on the group outside the ring, not on the bond to the donor.
    """
    chelated = any(b.GetBondType() == Chem.BondType.DATIVE for b in mol.GetBonds())
    if chelated:
        Chem.GetSSSR(mol, includeDativeBonds=True)
    Chem.WedgeMolBonds(mol, mol.GetConformer())
    if chelated:
        Chem.GetSSSR(mol)


def _with_bridges_settled(mol):
    """``mol`` with its atoms in an order that depends on which bond of a bridging donor (M-Cl->M) is the donor bond.

    RDKit does not look at the direction of a donor bond when it orders atoms, so equal dimers could get two keys.
    """
    donors = [b for b in mol.GetBonds() if b.GetBondType() == Chem.BondType.DATIVE]
    if not any(is_metal(n) and n.GetIdx() != b.GetEndAtomIdx() for b in donors for n in b.GetBeginAtom().GetNeighbors()):
        return None
    marked = Chem.RWMol(mol)
    for bond in donors:
        middle = marked.AddAtom(Chem.Atom(0))
        marked.RemoveBond(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
        marked.AddBond(bond.GetBeginAtomIdx(), middle, Chem.BondType.SINGLE)
        marked.AddBond(middle, bond.GetEndAtomIdx(), Chem.BondType.DOUBLE)
    marked.UpdatePropertyCache(strict=False)
    ranks = list(Chem.CanonicalRankAtoms(marked, breakTies=True))[:mol.GetNumAtoms()]
    return Chem.RenumberAtoms(mol, sorted(range(mol.GetNumAtoms()), key=ranks.__getitem__))


def semantic_key(mol):
    """A canonical SMILES that is equal for equal molecules.

    The isomer of a metal complex is not part of it: ``render.metal_stereo`` compares those.
    """
    copy = Chem.Mol(mol)
    for atom in copy.GetAtoms():
        atom.SetAtomMapNum(0)
        if atom.GetChiralTag() in METAL_SHAPES:
            atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    copy = Chem.RemoveHs(copy)
    clear_ring_geometry(copy)
    # Canonicalize groups, including the equivalent explicit/implicit ABS case.
    copy = Chem.CanonicalizeStereoGroups(copy)
    flags = (
        Chem.CXSmilesFields.CX_ENHANCEDSTEREO
        | Chem.CXSmilesFields.CX_COORDINATE_BONDS
        | Chem.CXSmilesFields.CX_BOND_ATROPISOMER
    )
    bridged = _with_bridges_settled(copy)
    params = Chem.SmilesWriteParams()
    if bridged is not None:
        copy, params.canonical = bridged, False
    key = Chem.MolToCXSmiles(copy, params, flags)
    if has_stereo_axis(copy):
        # The mark of an axis can stand on any of its four ring bonds; which one is settled by the SMILES order.
        again = Chem.MolFromSmiles(key)
        if again is not None:
            key = Chem.MolToCXSmiles(again, Chem.SmilesWriteParams(), flags)
    return key


def is_metal(atom):
    return atom.GetAtomicNum() != 0 and atom.GetAtomicNum() not in NONMETALS


def _elemental_metal(atom):
    """A lone, neutral metal atom ("[Mg]" for magnesium turnings): RDKit counts its
    free valences as radical electrons, but it is drawn and read back as the element."""
    return (atom.GetDegree() == 0 and atom.GetFormalCharge() == 0 and atom.GetTotalNumHs() == 0
            and atom.GetAtomicNum() not in NONMETALS)


def radical_state(atom):
    """"Doublet", "Singlet" or "Triplet" for an atom drawn with unshared single electrons, else None.

    The value is CDXML's ``Radical``. A two-coordinate carbon or silicon with two electrons left is a
    carbene or silylene: they are its lone pair. A metal's d electrons are not drawn, and neither
    are the free valences of a lone neutral element ([Mg], [C]).
    """
    count = atom.GetNumRadicalElectrons()
    number = atom.GetAtomicNum()
    if not count or (count > 2 and not (atom.GetDegree() or atom.GetFormalCharge() or atom.GetTotalNumHs())):
        return None
    if number in (32, 50, 82):  # R3Ge, R3Sn and R3Pb radicals, not the pair of SnCl2
        return "Doublet" if count == 1 and atom.GetDegree() else None
    if number not in NONMETALS:
        return None
    if count == 1:
        return "Doublet"
    return "Singlet" if number in (6, 14) and count == 2 else "Triplet"


def unpaired_electrons(atom):
    state = radical_state(atom)
    return 0 if state in (None, "Singlet") else atom.GetNumRadicalElectrons()


def _small_rings(mol, largest):
    """Atom sets of the rings up to ``largest`` atoms, metal-donor bonds counted as ring bonds."""
    return [set(ring) for ring in Chem.GetSymmSSSR(Chem.Mol(mol), includeDativeBonds=True) if len(ring) <= largest]


def _in_ring(bond, rings):
    return any({bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()} <= ring for ring in rings)


def open_double_bonds(mol):
    """Indices of the double bonds whose geometry ``mol`` leaves open.

    They are written with ``BS="U"``: the bond is drawn plain, and the reader
    does not take E or Z from its coordinates.
    """
    rings = None
    found = set()
    for bond in mol.GetBonds():
        if (bond.GetBondType() != Chem.BondType.DOUBLE or bond.GetIsAromatic()
                or bond.GetStereo() != Chem.BondStereo.STEREONONE
                or min(bond.GetBeginAtom().GetDegree(), bond.GetEndAtom().GetDegree()) < 2):
            continue
        rings = _small_rings(mol, 7) if rings is None else rings
        if not _in_ring(bond, rings):
            found.add(bond.GetIdx())
    return found


def _lost_marks(smiles):
    """Allene and spiro centres whose written @ RDKit removes although the centre is chiral."""
    raw = Chem.MolFromSmiles(smiles, sanitize=False) if isinstance(smiles, str) else None
    mol = mol_with_written_hydrogens(smiles) if raw is not None else None
    if mol is None or mol.GetNumAtoms() != raw.GetNumAtoms():
        return []
    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False))
    rings = [set(ring) for ring in mol.GetRingInfo().AtomRings()]

    def differ(pair):
        return len(pair) == 1 or len(pair) == 2 and ranks[pair[0]] != ranks[pair[1]]

    lost = []
    for before, atom in zip(raw.GetAtoms(), mol.GetAtoms()):
        if not before.GetChiralTag() or atom.GetChiralTag():
            continue
        i = atom.GetIdx()
        near = [n.GetIdx() for n in atom.GetNeighbors()]
        if len(near) == 2 and all(b.GetBondType() == Chem.BondType.DOUBLE for b in atom.GetBonds()):
            pairs = [[n.GetIdx() for n in mol.GetAtomWithIdx(end).GetNeighbors() if n.GetIdx() != i] for end in near]
            kind = "allene"
        else:
            own = [ring for ring in rings if i in ring]
            if len(near) != 4 or len(own) != 2 or len(own[0] & own[1]) != 1:
                continue
            pairs = [[n for n in near if n in ring] for ring in own]
            kind = "spiro centre"
        if all(map(differ, pairs)):
            lost.append((i, atom.GetSymbol(), kind))
    return lost


def stereo_remarks(smiles):
    """``(notes, warnings)`` on what a drawing of ``smiles`` cannot show of its stereochemistry.

    A double bond without E/Z is a note; a written configuration that the drawing leaves out is a warning.
    """
    mol = mol_with_written_hydrogens(smiles)
    if mol is None:
        return [], []
    rings = _small_rings(mol, 8 if any(b.GetBondType() == Chem.BondType.DATIVE for b in mol.GetBonds()) else 7)
    open_ = [mol.GetBondWithIdx(item.centeredOn) for item in Chem.FindPotentialStereo(mol)
             if item.type == Chem.StereoType.Bond_Double and item.specified != Chem.StereoSpecified.Specified]
    # The sides of an allene are not E or Z, and an O-H proton moves freely.
    names = [f"{b.GetBeginAtom().GetSymbol()}{b.GetBeginAtomIdx()}={b.GetEndAtom().GetSymbol()}{b.GetEndAtomIdx()}"
             for b in open_ if not _in_ring(b, rings)
             and not any(a.GetAtomicNum() == 8 or sum(n.GetBondType() == Chem.BondType.DOUBLE for n in a.GetBonds()) > 1
                         for a in (b.GetBeginAtom(), b.GetEndAtom()))]
    notes = [f"The geometry of the double bond{'s' * (len(names) > 1)} {', '.join(names)} (atoms counted from 0) is not specified: "
             "the side its groups are drawn on means nothing. Write / and \\ in the SMILES (C/C=C/C is E, "
             "C/C=C\\C is Z) to fix it."] if names else []
    warnings = [f"The configuration written at atom {i} ({symbol}, {kind}) is not shown: the drawing stands for "
                "both mirror images. Add the wedges in ChemDraw or name the enantiomer beside the structure."
                for i, symbol, kind in _lost_marks(smiles)]
    return notes, warnings


def smiles_error(smiles):
    """Why ``smiles`` cannot be drawn, or None."""
    raw = Chem.MolFromSmiles(smiles, sanitize=False)
    for bond in raw.GetBonds() if raw is not None else ():
        if bond.GetBondType() == Chem.BondType.DATIVE and bond.GetEndAtom().GetAtomicNum() in NONMETALS:
            return (f'{smiles!r} has a donor bond (->) to {bond.GetEndAtom().GetSymbol()}. Donor bonds are drawn to '
                    'metals; write an adduct of a main-group acid with charges, e.g. [NH3+][BH3-] or C1CC[O+](C1)[B-](F)(F)F.')
    return None if raw is not None and Chem.MolFromSmiles(smiles) is not None else f'{smiles!r} is not a valid SMILES.'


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
               Chem.ChiralType.CHI_TETRAHEDRAL_CCW, *METAL_SHAPES}
    if any(a.GetChiralTag() not in allowed for a in mol.GetAtoms()):
        raise ValueError('unsupported_stereochemistry: @AL stereo tags are not drawn')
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
        b.GetStereo() in ATROPISOMERS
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


def _metal_nodes(fragment):
    return {n.get('id') for n in fragment.findall('n')
            if n.get('Element', '').isdigit() and int(n.get('Element')) and int(n.get('Element')) not in NONMETALS}


def _has_hydrides(fragment):
    metals = _metal_nodes(fragment)
    hydrogens = {n.get('id') for n in fragment.findall('n') if n.get('Element') == '1'}
    return any({b.get('B'), b.get('E')} & metals and {b.get('B'), b.get('E')} & hydrogens
               for b in fragment.findall('b')) if metals and hydrogens else False


_ROOM = {6: 4, 7: 3, 15: 3, 33: 3, 8: 2, 16: 2, 34: 2, 9: 1, 17: 1, 35: 1, 53: 1}  # valence of the neutral atom


def overfull_donor(number, charge, valence):
    """Whether an atom with a plain bond to a metal has one bond too many, so that the bond is a donor bond.

    ``valence`` counts that bond. A sulfoxide or sulfone may also give a pair from its sulfur.
    """
    if number not in _ROOM or charge not in (0, -1) or number == 6 and not charge:
        return False
    room = _ROOM[number] + charge + 1
    return valence == room or number in (16, 34) and not charge and valence == room + 2


def _donor_bonds_marked(fragment):
    """``fragment`` with the plain bonds from a metal to an overfull donor (R3P-Pd, wedged or not) as donor bonds.

    ChemDraw draws a donor bond as an arrow without a wedge, so figures of octahedra use plain bonds.
    """
    metals = _metal_nodes(fragment)
    around = {}
    for bond in fragment.findall('b') if metals else ():
        for end in (bond.get('B'), bond.get('E')):
            around.setdefault(end, []).append(bond)
    found = {}
    for node in fragment.findall('n'):
        ident = node.get('id')
        to_metal = [b for b in around.get(ident, ()) if {b.get('B'), b.get('E')} & metals]
        if ident in metals or len(to_metal) != 1 or to_metal[0].get('Order', '1') != '1':
            continue
        try:
            valence = sum(float(b.get('Order', '1')) for b in around[ident]) + int(node.get('NumHydrogens') or 0)
        except ValueError:  # another kind of bond
            continue
        if overfull_donor(int(node.get('Element') or 6), int(node.get('Charge') or 0), valence):
            found[to_metal[0].get('id')] = ident
    if not found:
        return fragment
    fragment = deepcopy(fragment)
    for bond in fragment.findall('b'):
        donor = found.get(bond.get('id'))
        if donor is not None:
            metal = bond.get('E') if bond.get('B') == donor else bond.get('B')
            bond.attrib.pop('Display', None)  # RDKit reads a wedged donor bond as a plain one
            bond.attrib.update(B=donor, E=metal, Order='dative')
    return fragment


def metal_labels_spelled_out(fragment):
    """``fragment`` with each label at a metal (Ph3P->Pd) replaced by the atoms it stands for.

    RDKit turns a donor bond round when it expands the label itself.
    """
    labels = {n.get('id'): n for n in fragment.findall('n') if n.find('fragment') is not None}
    metals = _metal_nodes(fragment) if labels else set()
    starts = {end for b in fragment.findall('b') for end, other in ((b.get('B'), b.get('E')), (b.get('E'), b.get('B')))
              if other in metals or b.get('Order') == 'dative' and end == b.get('B')} & set(labels)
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
        next(n for n in inner.findall('n') if n.get('id') == head).set('p', label.get('p', '0 0'))
        fragment.extend(n for n in inner.findall('n') if n.get('id') not in ports)
        fragment.extend(b for b in inner.findall('b') if b is not joins[0])
        for bond in fragment.findall('b'):
            for end in ('B', 'E'):
                if bond.get(end) == label.get('id'):
                    bond.set(end, head)
    return fragment


# Nodes at the centre of several atoms: a place where a bond is drawn to, not an atom.
CENTRE_NODETYPES = ('MultiAttachment', 'VariableAttachment')


def _centre_nodes(fragment):
    return {n.get('id') for n in fragment.findall('n') if n.get('NodeType') in CENTRE_NODETYPES}


def without_centre_bonds(fragment):
    """``fragment`` without its multi-centre nodes (eta-n bonds) and their bonds, which a reader takes for carbons."""
    centres = _centre_nodes(fragment)
    if not centres:
        return fragment
    fragment = deepcopy(fragment)
    for node in fragment.findall('n'):
        if node.get('id') in centres:
            fragment.remove(node)
    for bond in fragment.findall('b'):
        if {bond.get('B'), bond.get('E')} & centres:
            fragment.remove(bond)
    return fragment


def centre_bond_warning(fragment):
    """What the SMILES of ``fragment`` leaves out because a bond ends at the centre of several atoms, or None."""
    if not _centre_nodes(fragment):
        return None
    return (f"Fragment {fragment.get('id', '?')} has a bond to the centre of several atoms (an eta-n or "
            "variable-position bond). SMILES cannot express it, so the bonded parts are given as separate components.")


def read_fragment_element(fragment, *, sanitize=True, remove_hs=True):
    """Molecules RDKit reads from one ``<fragment>`` element (a list; may be empty)."""
    labels = {}
    fragment = _donor_bonds_marked(metal_labels_spelled_out(without_centre_bonds(fragment)))
    if any(b.get('BS') == 'U' for b in fragment.iter('b')):
        fragment = deepcopy(fragment)
        for bond in fragment.iter('b'):
            if bond.get('BS') == 'U' and bond.get('Order') == '2':
                bond.set('Display', 'Wavy')  # RDKit leaves a crossed double bond without E/Z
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
    hydrides = remove_hs and sanitize and _has_hydrides(fragment)
    molecules = list(Chem.MolsFromCDXML(block, sanitize=sanitize, removeHs=remove_hs and not hydrides))
    if hydrides:
        for mol in molecules:
            for atom in mol.GetAtoms():
                if is_metal(atom):
                    atom.SetNoImplicit(True)  # so that the hydrogens folded into it are counted
        molecules = [Chem.RemoveHs(mol) for mol in molecules]
    mapped = any(n.get('AtomMap') for n in fragment.iter('n'))
    for mol in molecules:
        for atom in mol.GetAtoms():
            if atom.GetAtomicNum() or not atom.HasProp('atomLabel'):
                continue
            name = atom.GetProp('atomLabel')
            if name in labels:
                atom.SetProp('atomLabel', labels[name])
            elif name.startswith('R') and name[1:].isdigit():
                atom.SetIsotope(int(name[1:]))  # R1 is [1*], so R1 and R2 stay different groups
                if not mapped:
                    atom.SetAtomMapNum(0)  # RDKit numbers R1 when it expands a label beside it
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
            elif rad_attr in ('Singlet', 'Triplet', 'Diradical'):
                atom.SetNumRadicalElectrons(2)
            Chem.SanitizeMol(mol)
            if rad_attr == 'Doublet':
                mol.GetAtomWithIdx(0).SetNumRadicalElectrons(1)
            elif rad_attr in ('Singlet', 'Triplet', 'Diradical'):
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
        raise ValueError(f'chemical_semantics_changed: source={expected}; roundtrip={observed} '
                         '(the coordinates or wedges drawn do not show the structure that was given)')
    if has_metal_stereo(source):
        from .render.metal_stereo import read_drawing, shows_tags
        fragments = ET.fromstring('<page>' + xml + '</page>').findall('fragment')
        if not shows_tags(source, [found for fragment in fragments for found in read_drawing(fragment)]):
            raise ValueError('chemical_semantics_changed: the drawing does not show the isomer of the metal that '
                             'the stereo tag names')
    return {'status': 'preserved', 'source_cxsmiles': expected,
            'roundtrip_cxsmiles': observed, 'method': 'final_cdxml_roundtrip',
            'stereo_groups': len(source.GetStereoGroups())}


def component_inventory(mols):
    """Count of each connected component, so a salt is the same whether it is one fragment or two."""
    return Counter(semantic_key(part) for mol in mols for part in Chem.GetMolFrags(mol, asMols=True))


def document_inventory(path):
    return component_inventory(read_molecules(Path(path)))


def validate_document_preserved(source, output):
    before, after = document_inventory(source), document_inventory(output)
    if before != after:
        raise ValueError('chemical_semantics_changed: layout operation changed the molecule inventory')
    return {'status': 'preserved', 'method': 'final_cdxml_roundtrip', 'molecules': sum(after.values())}
