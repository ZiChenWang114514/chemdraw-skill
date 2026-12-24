"""Output-derived chemical identity. Never infer success from drawing metadata."""
from __future__ import annotations

import re
from collections import Counter
from contextlib import nullcontext
from copy import deepcopy
from functools import reduce
from pathlib import Path
from xml.etree import ElementTree as ET
from rdkit import Chem

from . import ligand_stereo
from .constants import NONMETALS


# Leave atom maps and native SMILES bond syntax intact; omit CDXML 2D coordinates.
STEREO_CX_FIELDS = Chem.CXSmilesFields.CX_ENHANCEDSTEREO | Chem.CXSmilesFields.CX_BOND_ATROPISOMER


ATROPISOMERS = (Chem.BondStereo.STEREOATROPCW, Chem.BondStereo.STEREOATROPCCW)


def mol_from_smiles(smiles, *, hydrogens=False):
    """``Chem.MolFromSmiles`` that keeps every configuration the SMILES states.

    RDKit alone drops the @ of an allene or of a spiro centre with equal rings, the / of a cumulene and
    the configuration of a 4-alkylidenecyclohexane. ``hydrogens`` keeps those written as [H] as atoms.
    """
    params = Chem.SmilesParserParams()
    params.removeHs = not hydrogens
    mol = Chem.MolFromSmiles(smiles, params)
    if mol is None:
        return mol
    drops, wedged = _drops_stereo(mol, smiles), re.search(r'\|.*w[UD]:', smiles)
    if not drops and not wedged:
        return mol
    reading = nullcontext
    if drops:
        with ligand_stereo.dependent_stereo():
            again = Chem.MolFromSmiles(smiles, params)
        if ligand_stereo.count_stereo(again) > ligand_stereo.count_stereo(mol):
            mol, reading = again, ligand_stereo.dependent_stereo
    params.removeHs = False
    with reading():
        full = Chem.MolFromSmiles(smiles, params)  # each written neighbour, hydrogens too, has its place
    if drops:
        ligand_stereo.read_marks(full, smiles)
    if wedged:
        ligand_stereo.read_axes(full, smiles)
    _refuse_relative_marks(full, smiles)
    if hydrogens or not ligand_stereo.marked(full):
        return full if hydrogens else mol
    for atom in full.GetAtoms():
        atom.SetIntProp('_written', atom.GetIdx())
    number = {a.GetIntProp('_written'): a.GetIdx() for a in without_hydrogens(full).GetAtoms()}
    ligand_stereo.carry(full, mol, number)
    return mol


def _refuse_relative_marks(mol, smiles):
    """An AND/OR group cannot hold an allene or such a spiro atom; without it a racemate would become one enantiomer."""
    holders = {i for element, _ in ligand_stereo.marked(mol) for i in element.holders}
    for listed in re.findall(r'[|,][&o]\d+:(\d+(?:,\d+)*)', smiles.partition(' ')[2]):
        if holders & set(map(int, listed.split(','))):
            raise ValueError(f'{smiles!r} puts an allene, a cumulene, a spiro atom or a bridged axis in an AND/OR stereo '
                             'group, which cannot be drawn. For a racemate leave its @ or wedge out and write "rac" or '
                             '"(+/-)" beside the structure; for one enantiomer leave the group out.')


def _drops_stereo(mol, smiles):
    """Whether ``mol`` lacks a configuration that ``smiles`` may state."""
    raw = Chem.MolFromSmiles(smiles, sanitize=False) if any(sign in smiles for sign in '@/\\') else None
    if raw is None:
        return False
    centres = [sum(a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED for a in m.GetAtoms()) for m in (raw, mol)]
    slashes = any(b.GetBondDir() != Chem.BondDir.NONE for b in raw.GetBonds())
    return centres[0] > centres[1] or slashes and _has_plain_double_bond(mol)


def _has_plain_double_bond(mol):
    """Whether a double bond that could have a geometry states none."""
    return any(b.GetBondType() == Chem.BondType.DOUBLE and b.GetStereo() == Chem.BondStereo.STEREONONE
               and min(b.GetBeginAtom().GetDegree(), b.GetEndAtom().GetDegree()) > 1 and not b.GetIsAromatic()
               for b in mol.GetBonds())


def _write_smiles(mol, flags, params=None):
    """Canonical CXSMILES with every configuration of ``mol``; plain SMILES when ``flags`` is None."""
    with ligand_stereo.perception_for(mol):
        return ligand_stereo.write(mol, flags, params)


def stereo_smiles(mol):
    flags = STEREO_CX_FIELDS
    donors = any(b.GetBondType() == Chem.BondType.DATIVE for b in mol.GetBonds())
    if any(a.GetAtomicNum() == 0 and a.HasProp('atomLabel') and a.GetProp('atomLabel') != '*'
           for a in mol.GetAtoms()):
        flags |= Chem.CXSmilesFields.CX_ATOM_LABELS
    text = _write_smiles(mol, flags)
    if not donors:
        return text
    # CXSMILES writes a donor bond as a plain one and lists it in the extension; plain SMILES has the arrow.
    if ' |' not in text:
        return _write_smiles(mol, None)
    return _write_smiles(mol, flags | Chem.CXSmilesFields.CX_COORDINATE_BONDS)


def smiles_atom_order(mol):
    """The atom indices of ``mol`` in the order :func:`stereo_smiles` writes them."""
    flags = STEREO_CX_FIELDS | Chem.CXSmilesFields.CX_ATOM_PROPS
    return ligand_stereo.written_order(mol, lambda copy: _write_smiles(copy, flags))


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


def wedge_marks(mol, narrow_ends=None):
    """``{bond: (atom at the narrow end, 1 wedge or -1 hash)}`` that show the configuration of ``mol``.

    The bonds are chosen for its 2D coordinates; RDKit's marks are set on the bonds as well. Pass
    ``narrow_ends``, ``{bond: atom}``, for bonds whose mark has already been moved to a clearer bond:
    the marks are then read as they stand, and that atom is the narrow end.
    """
    if narrow_ends is None:
        Chem.WedgeMolBonds(mol, mol.GetConformer())
        narrow_ends = {}
    marks = {b.GetIdx(): (narrow_ends.get(b.GetIdx(), b.GetBeginAtomIdx()),
                          1 if b.GetBondDir() == Chem.BondDir.BEGINWEDGE else -1)
             for b in mol.GetBonds() if b.GetBondDir() in (Chem.BondDir.BEGINWEDGE, Chem.BondDir.BEGINDASH)}
    return {**marks, **ligand_stereo.wedges_for(mol, marks)}


def mol_for_picture(mol):
    """``mol`` prepared for an RDKit picture, with the wedges of allenes, spiro atoms and bridged axes too.

    Draw it with ``prepareMolsBeforeDrawing`` off, which would remove them.
    """
    from rdkit.Chem.Draw import rdMolDraw2D

    ready = Chem.RWMol(rdMolDraw2D.PrepareMolForDrawing(mol))
    if not ligand_stereo.marked(mol):
        return ready.GetMol()
    for index, (narrow, height) in wedge_marks(Chem.Mol(mol)).items():
        bond = mol.GetBondWithIdx(index)
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        ready.RemoveBond(a, b)
        ready.AddBond(narrow, b if narrow == a else a, Chem.BondType.SINGLE)  # a wedge starts at the first atom
        ready.GetBondBetweenAtoms(a, b).SetBondDir(Chem.BondDir.BEGINWEDGE if height > 0 else Chem.BondDir.BEGINDASH)
    Chem.FastFindRings(ready)
    return ready.GetMol()


def has_stereo_axis(mol):
    return any(bond.GetStereo() in ATROPISOMERS for bond in mol.GetBonds())


def inchi_gap(mol):
    """What the standard InChI of ``mol`` would leave out, so that it is not reported; None when nothing."""
    if has_relative_stereo(mol):
        return 'enhanced AND/OR stereo'
    return 'the configuration of its stereo axis' if has_stereo_axis(mol) or ligand_stereo.marked(mol) else None


MATCH_SECONDS = 5   # spent on the common part of two structures before their configurations are only counted
MATCH_WAYS = 500     # ways the common part may sit in the other structure


def _common_mappings(before, after):
    """Every way the largest common part of the two structures maps their atoms, the atoms outside it left out.

    Empty when there is no such part, when it sits in either structure in too many ways, or when the search
    runs out of time: the configurations are then only counted, which misses one that moved to another atom.
    """
    from rdkit.Chem import rdFMCS

    try:
        # An edit that changes a bond order can still leave every atom in the common part.
        found = rdFMCS.FindMCS([before, after], timeout=MATCH_SECONDS, bondCompare=rdFMCS.BondCompare.CompareAny)
        if found.canceled or not found.numAtoms:
            return []
        part = Chem.MolFromSmarts(found.smartsString)
        # One match for each place in ``before``: its symmetry is already in the matches of ``after``.
        here = before.GetSubstructMatches(part, uniquify=True, maxMatches=MATCH_WAYS + 1)
        there = after.GetSubstructMatches(part, uniquify=False, maxMatches=MATCH_WAYS + 1)
    except Exception:  # a structure the matcher does not take
        return []
    if not here or not there or len(here) * len(there) > MATCH_WAYS:
        return []
    return [dict(zip(mine, yours)) for mine in here for yours in there]


def lost_stereo(before, after, *, mapping=None, cleared=()):
    """Report lost assignments, ignoring explicit clears in output numbering.

    ``mapping`` says which atom of ``after`` each atom of ``before`` became. Without it the atoms are
    matched by their largest common part, so that a configuration which moved to another atom is reported
    and not hidden by a second one taking its place. A site outside that part is only counted: nothing says
    which atom it became.
    """
    def sites(mol):
        tetra = (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW)
        geometry = (Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOZ,
                    Chem.BondStereo.STEREOCIS, Chem.BondStereo.STEREOTRANS)
        yield "tetrahedral configuration", {a.GetIdx() for a in mol.GetAtoms() if a.GetChiralTag() in tetra}
        yield "AND/OR stereo group membership", {a.GetIdx() for g in mol.GetStereoGroups()
                                                 if g.GetGroupType() != Chem.StereoGroupType.STEREO_ABSOLUTE
                                                 for a in g.GetAtoms()}
        for name, types in (("E/Z geometry", geometry), ("the configuration of a stereo axis", ATROPISOMERS)):
            yield name, {frozenset((b.GetBeginAtomIdx(), b.GetEndAtomIdx())) for b in mol.GetBonds()
                         if b.GetStereo() in types}
        # An allene, a spiro atom or a bridged axis: RDKit holds no configuration of its own for these.
        yield "the configuration of an allene, spiro atom or bridged axis", set(ligand_stereo.canonical_signs(mol))

    ways = [mapping] if mapping is not None else _common_mappings(before, after)
    lost = []
    for (name, old), (_, new) in zip(sites(before), sites(after)):
        if not old:
            continue
        if not ways:
            if len(old) > len(new):
                lost.append(name)
            continue
        unmatched, taken = 0, set()
        for site in sorted(old, key=lambda s: sorted(s) if isinstance(s, frozenset) else [s]):
            if isinstance(site, int):
                targets = [way.get(site) for way in ways]
                location = f"atom {site}"
            else:
                targets = [frozenset(way.get(i) for i in site) for way in ways]
                location = "bond " + "-".join(map(str, sorted(site)))
            # Where the common part sits in more than one way, the site counts as kept if any way keeps it.
            kept = {target for target in targets if target in new or target in cleared}
            taken |= kept
            if kept:
                continue
            if mapping is None and any(t is None or isinstance(t, frozenset) and None in t for t in targets):
                unmatched += 1
            else:
                lost.append(f"{name} at {location}")
        if unmatched > len(new - taken):
            lost.append(name)
    return f"The edit did not keep {', '.join(lost)} of the input." if lost else None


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
    ligand_stereo.carry(source, out, new)
    return out.GetMol()


def has_generic_atoms(mol):
    return any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms())


def mol_with_written_hydrogens(smiles):
    """The molecule of ``smiles`` keeping every hydrogen written as its own atom, in SMILES order.

    ``Chem.MolFromSmiles`` folds ``[H]C`` into the carbon, so the hydrogen a base removes could
    be neither drawn nor pointed at. A SMILES without such atoms gives the same molecule either way.
    """
    return mol_from_smiles(smiles, hydrogens=True)


def drawing_smiles(mol):
    """CXSMILES that keeps what a new layout must still draw: enhanced and axial stereo and wavy bonds."""
    return _write_smiles(mol, STEREO_CX_FIELDS | Chem.CXSmilesFields.CX_COORDINATE_BONDS
                         | Chem.CXSmilesFields.CX_BOND_CFG)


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


def clear_ring_geometry(mol):
    """``mol`` with what a metal settles taken out of its geometry; the molecule itself when there is no metal bond.

    E/Z of a C=N or C=C that a metal closes into a small ring has one possible value, so it is dropped, and with
    it the slashes that no remaining geometry needs. A ligand that bridges two metals has one plain and one donor
    bond to them; which is which means nothing, so both are written as donor bonds.
    """
    if not any(b.GetBondType() == Chem.BondType.DATIVE for b in mol.GetBonds()):
        return mol
    rings = _small_rings(mol, 7)
    kept = set()
    for bond in mol.GetBonds():
        if bond.GetStereo() != Chem.BondStereo.STEREONONE:
            if _in_ring(bond, rings):
                bond.SetStereo(Chem.BondStereo.STEREONONE)
            else:
                kept |= {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()}
    for bond in mol.GetBonds():
        if (bond.GetBondDir() in (Chem.BondDir.ENDUPRIGHT, Chem.BondDir.ENDDOWNRIGHT)
                and not kept & {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()}):
            bond.SetBondDir(Chem.BondDir.NONE)  # a slash of the geometry just removed
    plain = []
    for atom in mol.GetAtoms():
        bridge = {b.GetOtherAtomIdx(atom.GetIdx()): b.GetBondType() for b in atom.GetBonds()
                  if is_metal(b.GetOtherAtom(atom)) and not is_metal(atom)}
        if set(bridge.values()) == {Chem.BondType.SINGLE, Chem.BondType.DATIVE}:
            atom.SetNoImplicit(True)
            plain += [(atom.GetIdx(), metal) for metal, kind in bridge.items() if kind == Chem.BondType.SINGLE]
    if plain:
        rw = Chem.RWMol(mol)
        for atom, metal in plain:
            rw.RemoveBond(atom, metal)
            rw.AddBond(atom, metal, Chem.BondType.DATIVE)
        mol = rw.GetMol()
        mol.UpdatePropertyCache(strict=False)  # the bonds changed, and the hydrogen count is read again below
    return mol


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
    with ligand_stereo.perception_for(copy):
        copy = Chem.RemoveHs(copy)
    copy = clear_ring_geometry(copy)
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
    key = _write_smiles(copy, flags, params)
    aromatic = {b.GetIdx() for b in copy.GetBonds() if b.GetIsAromatic()}
    porphyrin = any(len(ring) > 8 and aromatic.issuperset(ring) for ring in copy.GetRingInfo().BondRings())
    if porphyrin or has_stereo_axis(copy):
        # The mark of an axis can stand on any of its four ring bonds; which one is settled by the SMILES order.
        # The SMILES of a porphyrin likewise starts at one ring or another, depending on where its double bonds were.
        again = mol_from_smiles(key)
        if again is not None:
            key = _write_smiles(again, flags)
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
    fixed = {i for element, _ in ligand_stereo.marked(mol) for i in element.holders}
    for bond in mol.GetBonds():
        if (bond.GetBondType() != Chem.BondType.DOUBLE or bond.GetIsAromatic()
                or bond.GetStereo() != Chem.BondStereo.STEREONONE
                or min(bond.GetBeginAtom().GetDegree(), bond.GetEndAtom().GetDegree()) < 2
                or fixed and fixed & ligand_stereo.chain_holders(bond)):
            continue
        rings = _small_rings(mol, 7) if rings is None else rings
        if not _in_ring(bond, rings):
            found.add(bond.GetIdx())
    return found


def open_geometry_notes(smiles):
    """A note on the double bonds of ``smiles`` that have two geometries and state none, as a list."""
    mol = mol_with_written_hydrogens(smiles)
    if mol is None:
        return []
    rings = _small_rings(mol, 8 if any(b.GetBondType() == Chem.BondType.DATIVE for b in mol.GetBonds()) else 7)
    open_ = [mol.GetBondWithIdx(item.centeredOn) for item in Chem.FindPotentialStereo(mol)
             if item.type == Chem.StereoType.Bond_Double and item.specified != Chem.StereoSpecified.Specified]
    # The sides of an allene are not E or Z, and an O-H proton moves freely.
    names = [f"{b.GetBeginAtom().GetSymbol()}{b.GetBeginAtomIdx()}={b.GetEndAtom().GetSymbol()}{b.GetEndAtomIdx()}"
             for b in open_ if not _in_ring(b, rings)
             and not any(a.GetAtomicNum() == 8 or sum(n.GetBondType() == Chem.BondType.DOUBLE for n in a.GetBonds()) > 1
                         for a in (b.GetBeginAtom(), b.GetEndAtom()))]
    names += [f"C{chain.anchors[0]}=C=C=C{chain.anchors[2]}" for chain in ligand_stereo.open_chains(mol)]
    return [f"The geometry of the double bond{'s' * (len(names) > 1)} {', '.join(names)} (atoms counted from 0) is not specified: "
            "the side its groups are drawn on means nothing. Write / and \\ in the SMILES (C/C=C/C is E, "
            "C/C=C\\C is Z) to fix it."] if names else []


def smiles_error(smiles):
    """Why ``smiles`` cannot be drawn, or None."""
    raw = Chem.MolFromSmiles(smiles, sanitize=False)
    for bond in raw.GetBonds() if raw is not None else ():
        if bond.GetBondType() == Chem.BondType.DATIVE and bond.GetEndAtom().GetAtomicNum() in NONMETALS:
            return (f'{smiles!r} has a donor bond (->) to {bond.GetEndAtom().GetSymbol()}. Donor bonds are drawn to '
                    'metals; write an adduct of a main-group acid with charges, e.g. [NH3+][BH3-] or C1CC[O+](C1)[B-](F)(F)F.')
    try:
        return None if raw is not None and mol_from_smiles(smiles) is not None else f'{smiles!r} is not a valid SMILES.'
    except ValueError as exc:
        return str(exc)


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
    molecules = _molecules_of(block, sanitize, remove_hs, fragment)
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


def _molecules_of(block, sanitize, remove_hs, fragment=None):
    """``Chem.MolsFromCDXML`` with the configurations that RDKit reads only on request or not at all.

    A hydride on a metal is read as a hydrogen of its own, so that it is counted and not dropped.
    """
    hydrides = remove_hs and sanitize and fragment is not None and _has_hydrides(fragment)

    def read(hydrogens):
        mols = list(Chem.MolsFromCDXML(block, sanitize=sanitize, removeHs=not hydrogens and not hydrides))
        if hydrogens or not hydrides:
            return mols
        for mol in mols:
            for atom in mol.GetAtoms():
                if is_metal(atom):
                    atom.SetNoImplicit(True)  # so that the hydrogens folded into it are counted
        return [Chem.RemoveHs(mol) for mol in mols]

    molecules = read(not remove_hs)
    if any(_unread_stereo(mol) for mol in molecules):
        with ligand_stereo.dependent_stereo():
            fuller = read(not remove_hs)
        if sum(map(ligand_stereo.count_stereo, fuller)) > sum(map(ligand_stereo.count_stereo, molecules)):
            molecules = fuller
        for mol, full in zip(molecules, read(True)):
            _read_ligand_stereo(mol, full)
    return molecules


def _drawn_wedges(mol):
    """``{(atom at the narrow end, other atom): 1 or -1}`` of a molecule read from a drawing."""
    return {(b.GetBeginAtomIdx(), b.GetEndAtomIdx()): 1 if b.GetIntProp('_MolFileBondCfg') == 1 else -1
            for b in mol.GetBonds() if b.HasProp('_MolFileBondCfg') and b.GetIntProp('_MolFileBondCfg') in (1, 3)}


def _unread_stereo(mol):
    """Whether the drawing of ``mol`` shows something that RDKit may not have taken as a configuration."""
    centres = {begin for begin, _ in _drawn_wedges(mol)}
    if any(mol.GetAtomWithIdx(i).GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED for i in centres):
        return True
    return _has_plain_double_bond(mol)


def _with_drawn_stereo(mol, read):
    """``mol``, or ``read()`` again when RDKit's other perception finds more in the same coordinates, marked from them."""
    if mol is None or not mol.GetNumConformers():
        return mol
    if mol.GetConformer().Is3D():
        ligand_stereo.read_model(mol)
    elif _unread_stereo(mol):
        with ligand_stereo.dependent_stereo():
            fuller = read()
        if ligand_stereo.count_stereo(fuller) > ligand_stereo.count_stereo(mol):
            mol = fuller
        _read_ligand_stereo(mol, mol)
    return mol


def mol_from_molblock(block):
    """``Chem.MolFromMolBlock`` with its hydrogens and every configuration its coordinates and wedges show."""
    def read():
        return Chem.MolFromMolBlock(block, removeHs=False)

    return _with_drawn_stereo(read(), read)


def mols_from_sdf(path):
    """The records of an SD file as :func:`mol_from_molblock` reads them, None for an unreadable one."""
    supplier = Chem.SDMolSupplier(str(path), removeHs=False)
    for i in range(len(supplier)):
        yield _with_drawn_stereo(supplier[i], lambda i=i: supplier[i])


def full_cxsmiles(mol):
    """CXSMILES with every field RDKit has, coordinates included, and every configuration."""
    return _write_smiles(mol, Chem.CXSmilesFields.CX_ALL)


def _read_ligand_stereo(mol, full):
    """Mark ``mol`` from the wedges and coordinates of ``full``, the same drawing with its hydrogens as atoms."""
    undefined = {b.GetIdx() for b in full.GetBonds() if b.GetBondType() == Chem.BondType.DOUBLE
                 and (b.GetStereo() == Chem.BondStereo.STEREOANY or b.GetBondDir() == Chem.BondDir.EITHERDOUBLE
                      or b.HasProp('_MolFileBondCfg') and b.GetIntProp('_MolFileBondCfg') == 2)}
    ligand_stereo.read_drawn(full, _drawn_wedges(full), undefined)
    if ligand_stereo.marked(full):
        heavy = [a.GetIdx() for a in full.GetAtoms() if a.GetAtomicNum() != 1]
        kept = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() != 1]
        numbers = dict(enumerate(range(mol.GetNumAtoms()))) if full.GetNumAtoms() == mol.GetNumAtoms() else dict(
            zip(heavy, kept))
        ligand_stereo.carry(full, mol, numbers)
        _drop_false_axes(mol)


def _drop_false_axes(mol):
    """Remove the axis RDKit sees beside an allene: in CCOC(=O)C(C)=[C@]=CC the wedge stands for the allene alone."""
    narrow = {begin for begin, _ in _drawn_wedges(mol)}
    ends = {i for element, _ in ligand_stereo.marked(mol) if not element.biaryl for i in element.anchors}
    for bond in mol.GetBonds():
        if bond.GetStereo() in ATROPISOMERS and narrow & {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()} <= ends:
            bond.SetStereo(Chem.BondStereo.STEREONONE)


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
    root = ET.fromstring(text.lstrip())
    if not any(unresolved_node_label(n) is not None or
               n.get('EnhancedStereoType', '').lower() in ('or', 'and') for n in root.iter('n')):
        try:
            if not any(map(ligand_stereo.marked, read_molecules(text))):
                return None
        except ValueError:  # nothing chemical in it, which the caller reports
            return None
    if root.find('.//step') is not None or root.find('.//arrow') is not None:
        raise ValueError('Drawing has reaction geometry and enhanced stereo or generic atoms. '
                         'Use parse_reaction for species and roles, or export_structures for individual fragments.')
    return reduce(Chem.CombineMols, read_molecules(text))


def validate_fragment(smiles, xml, *, allow_radicals: bool = True):
    source = mol_from_smiles(smiles) if isinstance(smiles, str) else Chem.Mol(smiles)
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
    return Counter(semantic_key(part) for mol in mols for part in components(mol))


def without_hydrogens(mol):
    """``Chem.RemoveHs`` that keeps the whole configuration."""
    with ligand_stereo.perception_for(mol):
        return Chem.RemoveHs(mol)


def components(mol):
    """The connected components of ``mol`` as molecules, each with its whole configuration."""
    with ligand_stereo.perception_for(mol):
        return Chem.GetMolFrags(mol, asMols=True)


def document_inventory(path):
    return component_inventory(read_molecules(Path(path)))


def validate_document_preserved(source, output):
    before, after = document_inventory(source), document_inventory(output)
    if before != after:
        raise ValueError('chemical_semantics_changed: layout operation changed the molecule inventory')
    return {'status': 'preserved', 'method': 'final_cdxml_roundtrip', 'molecules': sum(after.values())}
