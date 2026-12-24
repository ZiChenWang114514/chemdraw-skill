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


def show_hydrides(mol, bound=()):
    """``mol`` with the hydrides of its metal complexes as atoms of their own, after the other atoms.

    A hydride is a ligand with a place at the metal; in the label (RuH) it would stand on another ligand.
    ``bound`` are metals that have ligands without a bond in ``mol`` (eta-n).
    """
    metals = [a.GetIdx() for a in mol.GetAtoms() if is_metal(a) and a.GetTotalNumHs()
              and (a.GetDegree() > 1 or a.GetIdx() in bound)]
    return Chem.AddHs(mol, onlyOnAtoms=metals) if metals else mol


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


def semantic_key(mol):
    copy = Chem.Mol(mol)
    for atom in copy.GetAtoms():
        atom.SetAtomMapNum(0)
    copy = Chem.RemoveHs(copy)
    if any(b.GetBondType() == Chem.BondType.DATIVE for b in copy.GetBonds()):
        # A C=N or C=C closed into a small ring by a metal has one possible geometry.
        rings = _small_rings(copy, 7)
        kept = set()
        for bond in copy.GetBonds():
            if bond.GetStereo() != Chem.BondStereo.STEREONONE:
                if _in_ring(bond, rings):
                    bond.SetStereo(Chem.BondStereo.STEREONONE)
                else:
                    kept |= {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()}
        for bond in copy.GetBonds():
            if (bond.GetBondDir() in (Chem.BondDir.ENDUPRIGHT, Chem.BondDir.ENDDOWNRIGHT)
                    and not kept & {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()}):
                bond.SetBondDir(Chem.BondDir.NONE)  # a slash of the geometry just removed
        # A ligand that bridges two metals has one plain and one donor bond; which is which means nothing.
        plain = []
        for atom in copy.GetAtoms():
            bridge = {b.GetOtherAtomIdx(atom.GetIdx()): b.GetBondType() for b in atom.GetBonds()
                      if is_metal(b.GetOtherAtom(atom)) and not is_metal(atom)}
            if set(bridge.values()) == {Chem.BondType.SINGLE, Chem.BondType.DATIVE}:
                atom.SetNoImplicit(True)
                plain += [(atom.GetIdx(), metal) for metal, kind in bridge.items() if kind == Chem.BondType.SINGLE]
        if plain:
            copy = Chem.RWMol(copy)
            for atom, metal in plain:
                copy.RemoveBond(atom, metal)
                copy.AddBond(atom, metal, Chem.BondType.DATIVE)
            copy = copy.GetMol()
    # Canonicalize groups, including the equivalent explicit/implicit ABS case.
    copy = Chem.CanonicalizeStereoGroups(copy)
    flags = (
        Chem.CXSmilesFields.CX_ENHANCEDSTEREO
        | Chem.CXSmilesFields.CX_COORDINATE_BONDS
        | Chem.CXSmilesFields.CX_BOND_ATROPISOMER
    )
    key = Chem.MolToCXSmiles(copy, Chem.SmilesWriteParams(), flags)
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
               Chem.ChiralType.CHI_TETRAHEDRAL_CCW}
    if any(a.GetChiralTag() not in allowed for a in mol.GetAtoms()):
        raise ValueError('unsupported_stereochemistry: a square-planar or octahedral stereo tag is not drawn from SMILES; in draw_figure leave the tag out and give the species a geometry (cis, trans, fac or mer)')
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


# Nodes at the centre of several atoms: a place where a bond is drawn to, not an atom.
CENTRE_NODETYPES = ('MultiAttachment', 'VariableAttachment')


def _centre_nodes(fragment):
    return {n.get('id') for n in fragment.findall('n') if n.get('NodeType') in CENTRE_NODETYPES}


def eta_charges(fragment):
    """Node id -> charge that SMILES needs, for eta-n ligands drawn with one carbon a valence short (Cp, allyl).

    The carbon becomes the anion and its metal the cation again.
    """
    found = {}
    nodes = {n.get('id'): n for n in fragment.findall('n')}
    order, metal_of = {}, {}
    for bond in fragment.findall('b'):
        ends = (bond.get('B'), bond.get('E'))
        for end, other in (ends, ends[::-1]):
            order[end] = order.get(end, 0) + int(bond.get('Order', '1') if bond.get('Order', '1').isdigit() else 0)
            if end in nodes and nodes[end].get('NodeType') == 'MultiAttachment':
                metal_of[end] = other
    for centre, metal in metal_of.items():
        for member in (nodes[centre].get('Attachments') or '').split():
            node = nodes.get(member)
            if (node is not None and metal in nodes and node.get('Element', '6') == '6' and not node.get('Charge')
                    and not node.get('Radical') and member not in found
                    and order.get(member, 0) + int(node.get('NumHydrogens') or 9) == 3):
                found[member] = -1
                found[metal] = found.get(metal, int(nodes[metal].get('Charge') or 0)) + 1
    return found


def without_centre_bonds(fragment):
    """``fragment`` without its multi-centre nodes (eta-n bonds) and their bonds, which a reader takes for carbons.

    A cyclopentadienyl or allyl ligand drawn without charges becomes the anion again, its metal the cation.
    """
    centres = _centre_nodes(fragment)
    if not centres:
        return fragment
    fragment = deepcopy(fragment)
    charges = eta_charges(fragment)
    for node in fragment.findall('n'):
        if node.get('id') in charges:
            node.set('Element', node.get('Element', '6'))
            node.set('Charge', str(charges[node.get('id')]))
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


def _metals_with_hydrides(fragment):
    """Node ids of the metals with a drawn hydrogen, which RDKit's CDXML reader loses beside donor bonds."""
    kind = {n.get('id'): int(n.get('Element') or 6) for n in fragment.findall('n')
            if n.get('NodeType') in (None, 'Element')}
    pairs = [(b.get('B'), b.get('E')) for b in fragment.findall('b')]
    return {metal for pair in pairs for metal, other in (pair, pair[::-1])
            if kind.get(metal, 6) not in NONMETALS and kind.get(other) == 1}


def read_fragment_element(fragment, *, sanitize=True, remove_hs=True):
    """Molecules RDKit reads from one ``<fragment>`` element (a list; may be empty)."""
    labels = {}
    fragment = _donor_labels_spelled_out(without_centre_bonds(fragment))
    hydrides = _metals_with_hydrides(fragment)
    if hydrides:
        fragment = deepcopy(fragment)
        for node in fragment.findall('n'):
            if node.get('id') in hydrides and node.get('NumHydrogens') is None:
                node.set('NumHydrogens', '0')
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
    molecules = list(Chem.MolsFromCDXML(block, sanitize=sanitize, removeHs=remove_hs and not hydrides))
    if hydrides and remove_hs:
        for atom in (a for mol in molecules for a in mol.GetAtoms() if is_metal(a)):
            atom.SetNoImplicit(True)  # keeps the count of the hydrogens taken off
        molecules = [Chem.RemoveHs(mol, sanitize=sanitize) for mol in molecules]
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
