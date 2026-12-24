"""Drawn templates for common metal complexes.

A reagent table stores a complex such as Pd(PPh3)4 as a lone metal atom beside its
ligands, because SMILES has no bond for a phosphine donor or an eta-5 ring. Drawn
that way the metal floats next to loose ligands. Each template here keeps the same
atoms and adds what the drawing needs:

* donor bonds (``P->[Pd]``) written in the template SMILES, so the complex is one
  connected structure, and
* eta-n attachments (``hapto``): a ChemDraw multi-attachment node at the centre of
  the ring or double bond, bonded to the metal, for ligands such as cyclopentadienyl, an alkene or allyl.

A species is matched to a template by name or by structure (with or without its donor
bonds). Any other complex of a d-block metal with cyclopentadienyl, arene, alkene or allyl
ligands gets the same eta-n drawing without a template of its own, and a donor written with a plain
bond (``[Pd]P(...)...``) is read as the donor bond it is. The template structures were assembled from the toolkit's
reagent table entries by adding those bonds; no atom was invented.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache

from rdkit import Chem

from ..cdxml_utils import eta_attachment
from ..chemistry_semantics import has_metal_stereo, overfull_donor, read_fragment_element, semantic_key
from ..postconditions import free_ligand, is_carbon_monoxide, is_transition_metal
from ..render import renderer

_PPH3 = "P(c1ccccc1)(c1ccccc1)c1ccccc1"
_PCY3 = "P(C4CCCCC4)(C4CCCCC4)C4CCCCC4"  # ring digit 4: it is spliced inside open rings 1-3
_PPH2 = "P(c2ccccc2)(c2ccccc2)"  # opens a chelate on ring bond 1
_PPH2_LAST = "P->1(c1ccccc1)c1ccccc1"


@dataclass(frozen=True)
class MetalTemplate:
    id: str
    names: tuple[str, ...]
    smiles: str  # donor bonds written as dative bonds; eta-n ligands left unbonded
    hapto: tuple[tuple[int, tuple[int, ...]], ...] = field(default=())  # (metal atom, ligand atoms)
    geometry: str | None = None  # the isomer the name stands for


TEMPLATES: tuple[MetalTemplate, ...] = (
    MetalTemplate(
        "pd_pph3_4", ("Pd(PPh3)4", "tetrakis(triphenylphosphine)palladium",
                      "tetrakis(triphenylphosphine)palladium(0)"),
        f"[Pd](<-{_PPH3})(<-{_PPH3})(<-{_PPH3})<-{_PPH3}",
    ),
    MetalTemplate(
        "wilkinson", ("Wilkinson's catalyst", "RhCl(PPh3)3", "Rh(PPh3)3Cl",
                      "chlorotris(triphenylphosphine)rhodium", "chlorotris(triphenylphosphine)rhodium(I)"),
        f"Cl[Rh](<-{_PPH3})(<-{_PPH3})<-{_PPH3}",
    ),
    MetalTemplate(
        "grubbs_ii", ("Grubbs II", "Grubbs 2nd generation catalyst", "Grubbs second generation catalyst",
                      "Grubbs catalyst 2nd generation"),
        "Cc1cc(C)c(N2CCN(c3c(C)cc(C)cc3C)[C]2=[Ru](Cl)(Cl)(=[CH]c2ccccc2)<-" + _PCY3 + ")c(C)c1",
    ),
    MetalTemplate(
        "ferrocene", ("ferrocene", "Cp2Fe", "FeCp2", "bis(cyclopentadienyl)iron"),
        "[cH-]1cccc1.[Fe+2].[cH-]1cccc1",
        hapto=((5, (0, 1, 2, 3, 4)), (5, (6, 7, 8, 9, 10))),
    ),
    MetalTemplate(
        "pd_dppf_cl2", ("Pd(dppf)Cl2", "PdCl2(dppf)",
                        "[1,1'-bis(diphenylphosphino)ferrocene]dichloropalladium(II)"),
        "[cH-]1cccc1P(c1ccccc1)(c1ccccc1)->[Pd](Cl)(Cl)<-P(c1ccccc1)(c1ccccc1)c1ccc[cH-]1.[Fe+2]",
        hapto=((39, (0, 1, 2, 3, 4)), (39, (34, 35, 36, 37, 38))),
    ),
    MetalTemplate(
        "pd_pph3_2_cl2", ("PdCl2(PPh3)2", "Pd(PPh3)2Cl2", "bis(triphenylphosphine)palladium(II) dichloride",
                          "dichlorobis(triphenylphosphine)palladium(II)"),
        f"Cl[Pd](Cl)(<-{_PPH3})<-{_PPH3}", geometry="trans",
    ),
    MetalTemplate(
        "vaska", ("Vaska's complex", "IrCl(CO)(PPh3)2"),
        f"Cl[Ir](<-[C-]#[O+])(<-{_PPH3})<-{_PPH3}", geometry="trans",
    ),
    MetalTemplate("pd_dppe_cl2", ("PdCl2(dppe)", "Pd(dppe)Cl2"), f"Cl[Pd]1(Cl)<-{_PPH2}CC{_PPH2_LAST}"),
    MetalTemplate("pd_dppp_cl2", ("PdCl2(dppp)", "Pd(dppp)Cl2"), f"Cl[Pd]1(Cl)<-{_PPH2}CCC{_PPH2_LAST}"),
    MetalTemplate("ni_dppe_cl2", ("NiCl2(dppe)", "Ni(dppe)Cl2"), f"Cl[Ni]1(Cl)<-{_PPH2}CC{_PPH2_LAST}"),
    MetalTemplate("ni_dppp_cl2", ("NiCl2(dppp)", "Ni(dppp)Cl2"), f"Cl[Ni]1(Cl)<-{_PPH2}CCC{_PPH2_LAST}"),
    MetalTemplate(
        "peppsi_ipr", ("PEPPSI-IPr", "Pd-PEPPSI-IPr"),
        "CC(C)c1cccc(C(C)C)c1-n1ccn(-c2c(C(C)C)cccc2C(C)C)[c]1=[Pd](Cl)(Cl)<-n1cccc(Cl)c1", geometry="trans",
    ),
    MetalTemplate(
        "hoveyda_grubbs_ii", ("Hoveyda-Grubbs II", "Hoveyda-Grubbs 2nd generation catalyst",
                              "Hoveyda-Grubbs second generation catalyst", "Hoveyda-Grubbs catalyst 2nd generation"),
        "Cc1cc(C)c(N2CCN(c3c(C)cc(C)cc3C)[C]2=[Ru]2(Cl)(Cl)=[CH]c3ccccc3O->2C(C)C)c(C)c1",
    ),
    MetalTemplate(
        "cisplatin", ("cisplatin", "cis-diamminedichloroplatinum(II)", "cis-Pt(NH3)2Cl2"),
        "Cl[Pt](Cl)(<-N)<-N", geometry="cis",
    ),
    MetalTemplate("carboplatin", ("carboplatin",), "O=C1O[Pt](<-N)(<-N)OC(=O)C12CCC2"),
    MetalTemplate("oxaliplatin", ("oxaliplatin",), "O=C1O[Pt]2(OC1=O)<-N[C@@H]1CCCC[C@H]1N->2"),
    MetalTemplate(
        "ir_ppy_3", ("Ir(ppy)3", "fac-Ir(ppy)3", "tris(2-phenylpyridine)iridium", "tris[2-phenylpyridinato-C2,N]iridium(III)"),
        "c1ccc2-c3ccccn3->[Ir]34(-c2c1)(-c1ccccc1-c1ccccn->31)-c1ccccc1-c1ccccn->41", geometry="fac",
    ),
    MetalTemplate(
        "ru_bpy_3_cl2", ("Ru(bpy)3Cl2", "[Ru(bpy)3]Cl2", "tris(bipyridine)ruthenium(II) chloride",
                         "tris(2,2'-bipyridyl)ruthenium(II) chloride"),
        "[Ru+2]123(<-n4ccccc4-c4ccccn->14)(<-n1ccccc1-c1ccccn->21)<-n1ccccc1-c1ccccn->31.[Cl-].[Cl-]",
    ),
)


def _without_dative(mol: Chem.Mol) -> Chem.Mol:
    rw = Chem.RWMol(mol)
    for bond in reversed(list(rw.GetBonds())):
        if bond.GetBondType() == Chem.BondType.DATIVE:
            rw.RemoveBond(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())
    out = rw.GetMol()
    Chem.SanitizeMol(out)
    return out


@lru_cache(maxsize=None)
def _keys() -> dict[str, MetalTemplate]:
    """Structure keys (connected and loose form) of every template."""
    keys: dict[str, MetalTemplate] = {}
    for template in TEMPLATES:
        mol = Chem.MolFromSmiles(template.smiles)
        keys[semantic_key(mol)] = template
        keys[semantic_key(_without_dative(mol))] = template
    return keys


def _with_bonds(mol: Chem.Mol, changed: dict[int, tuple[int, int, Chem.BondType]]) -> Chem.RWMol:
    """A copy of ``mol`` with some bonds retyped or turned round (bond index -> begin, end, type).

    Every bond keeps its place in the order: a chiral tag refers to that order, so a bond taken
    out and added again at the end can invert a stereocentre.
    """
    out = Chem.RWMol()
    for atom in mol.GetAtoms():
        out.AddAtom(atom)
    for bond in mol.GetBonds():
        begin, end, kind = changed.get(bond.GetIdx(), (bond.GetBeginAtomIdx(), bond.GetEndAtomIdx(), bond.GetBondType()))
        new = out.GetBondWithIdx(out.AddBond(begin, end, kind) - 1)
        new.SetIsAromatic(bond.GetIsAromatic())
    for bond in mol.GetBonds():
        if bond.GetStereo() not in (Chem.BondStereo.STEREONONE, Chem.BondStereo.STEREOANY):
            new = out.GetBondWithIdx(bond.GetIdx())
            new.SetStereoAtoms(*bond.GetStereoAtoms())
            new.SetStereo(bond.GetStereo())
    return out


def donor_bonds(smiles: str) -> str:
    """``smiles`` with plain metal-ligand bonds that overfill a neutral donor written as donor bonds.

    ``[Pd]P(Ph)(Ph)Ph`` is how such a complex is often typed, but SMILES rules read it as a
    five-valent phosphorus carrying a hydrogen. A terminal carbonyl typed ``M=C=O`` becomes
    ``M<-[C-]#[O+]`` for the same reason. Returned unchanged when nothing applies.
    """
    mol = Chem.MolFromSmiles(smiles, sanitize=False)
    if mol is None:
        return smiles
    mol.UpdatePropertyCache(strict=False)
    Chem.FastFindRings(mol)
    # E/Z as atoms, not as "/" marks: a mark may sit on the very bond that is rewritten.
    Chem.SetBondStereoFromDirections(mol)
    changed: dict[int, tuple[int, int, Chem.BondType]] = {}
    charges: dict[int, int] = {}
    for atom in mol.GetAtoms():
        metals = [b for b in atom.GetBonds() if is_transition_metal(b.GetOtherAtom(atom))]
        if len(metals) != 1:
            continue
        bond, metal = metals[0], metals[0].GetOtherAtomIdx(atom.GetIdx())
        oxygen = _carbonyl_oxygen(atom, bond)
        if oxygen is not None:
            changed[bond.GetIdx()] = (atom.GetIdx(), metal, Chem.BondType.DATIVE)
            changed[mol.GetBondBetweenAtoms(atom.GetIdx(), oxygen).GetIdx()] = (atom.GetIdx(), oxygen, Chem.BondType.TRIPLE)
            charges.update({atom.GetIdx(): -1, oxygen: 1})
            continue
        # A pyridine nitrogen has no valence left for a plain bond; pyrrole's (five-ring) may have one.
        pyridine = atom.GetAtomicNum() == 7 and atom.GetIsAromatic() and atom.IsInRingSize(6) and atom.GetDegree() == 3
        overfull = overfull_donor(atom.GetAtomicNum(), 0, atom.GetValence(Chem.ValenceType.EXPLICIT))
        if not atom.GetFormalCharge() and (pyridine or overfull) and bond.GetBondType() == Chem.BondType.SINGLE:
            changed[bond.GetIdx()] = (atom.GetIdx(), metal, Chem.BondType.DATIVE)
    if not changed:
        return smiles
    try:
        out = _with_bonds(mol, changed).GetMol()
        for index, charge in charges.items():
            atom = out.GetAtomWithIdx(index)
            atom.SetFormalCharge(charge)
            atom.SetNoImplicit(True)
        Chem.SanitizeMol(out)
        Chem.SetDoubleBondNeighborDirections(out)
        return Chem.MolToSmiles(out, canonical=False)  # atom numbers in a brief follow the written order
    except Exception:
        return smiles


def _carbonyl_oxygen(carbon: Chem.Atom, to_metal: Chem.Bond) -> int | None:
    """The oxygen of a terminal carbonyl whose metal bond is typed ``M=C=O`` or ``M[C-]#[O+]``."""
    if carbon.GetAtomicNum() != 6 or carbon.GetDegree() != 2:
        return None
    other = next(b for b in carbon.GetBonds() if b.GetIdx() != to_metal.GetIdx())
    oxygen = other.GetOtherAtom(carbon)
    typed = (to_metal.GetBondType(), other.GetBondType(), carbon.GetFormalCharge(), oxygen.GetFormalCharge())
    kinds = Chem.BondType
    if (oxygen.GetAtomicNum() == 8 and oxygen.GetDegree() == 1
            and typed in ((kinds.DOUBLE, kinds.DOUBLE, 0, 0), (kinds.SINGLE, kinds.TRIPLE, -1, 1))):
        return oxygen.GetIdx()
    return None


@dataclass(frozen=True)
class _PiLigand:
    """A loose ligand that can bind a metal through its pi electrons."""
    piece: tuple[int, ...]               # every atom of the ligand
    groups: tuple[tuple[int, ...], ...]  # the atoms that bind the metal, one tuple for each place they take
    electrons: int                       # that each group gives, an anion's pair included
    anionic: bool = False
    full_shell: bool = False             # it may be a substrate or solvent: bound only where the metal reaches 18


_ARENE_ATOMS = (1, 5, 6, 7, 8, 9, 14, 17, 35, 53)


def _cp_rings(mol: Chem.Mol) -> list[tuple[int, ...]]:
    """Cyclopentadienyl rings: five carbons sharing one negative charge, not bonded to a metal."""
    rings = []
    for ring in mol.GetRingInfo().AtomRings():
        atoms = [mol.GetAtomWithIdx(i) for i in ring]
        if (len(ring) == 5 and all(a.GetAtomicNum() == 6 and a.GetIsAromatic() for a in atoms)
                and sum(a.GetFormalCharge() for a in atoms) == -1
                and not any(is_transition_metal(n) for a in atoms for n in a.GetNeighbors())):
            rings.append(tuple(ring))
    return rings


def _arenes(mol: Chem.Mol) -> list[_PiLigand]:
    """The separate benzenes that are free to bind a metal: one ring, and no donor that would bind instead."""
    found = []
    for piece in Chem.GetMolFrags(mol):
        own = [ring for ring in mol.GetRingInfo().AtomRings() if ring[0] in piece]
        atoms = [mol.GetAtomWithIdx(i) for i in piece]
        if (len(own) == 1 and len(own[0]) == 6 and all(a.GetAtomicNum() in _ARENE_ATOMS and not a.GetFormalCharge()
                                                       and not a.GetNumRadicalElectrons() for a in atoms)
                and all(mol.GetAtomWithIdx(i).GetIsAromatic() and mol.GetAtomWithIdx(i).GetAtomicNum() == 6
                        for i in own[0])):
            found.append(_PiLigand(tuple(piece), (tuple(own[0]),), 6,
                                   full_shell=any(a.GetAtomicNum() != 6 for a in atoms)))
    return found


def _group(metal: Chem.Atom) -> int:
    return metal.GetAtomicNum() - next(first for first in (71, 57, 39, 21) if metal.GetAtomicNum() >= first) + 3


def _binds_alkenes(metal: Chem.Atom) -> bool:
    """Whether the metal has d electrons to give back to an alkene: not Ti4+, nor Zn2+ and its closed shell."""
    used = sum(b.GetBondTypeAsDouble() for b in metal.GetBonds() if b.GetBondType() != Chem.BondType.DATIVE)
    return _group(metal) < 12 and _group(metal) - metal.GetFormalCharge() - used - metal.GetTotalNumHs() >= 2


def _valence_electrons(metal: Chem.Atom, given: int) -> float:
    """The metal's electron count when its eta-n ligands give it ``given`` electrons."""
    shared = sum(2 if b.GetBondType() == Chem.BondType.DATIVE else b.GetBondTypeAsDouble() for b in metal.GetBonds())
    return _group(metal) - metal.GetFormalCharge() + shared + metal.GetTotalNumHs() + given


def _bound_ligands(mol: Chem.Mol, metal: Chem.Atom, loose: list[_PiLigand]) -> Chem.Mol | None:
    """``mol`` with the loose halides, hydrides, alkyls and CO of the complex bonded to its metal, or None.

    A loose anion is a ligand when the metal has the charge and the room for it in its
    18-electron shell (Ti4+ of Cp2TiCl2), and a counter-ion otherwise (Co3+ of cobaltocenium chloride).
    ``loose`` are the eta-n ligands of the metal; their charges and electrons count first.
    """
    anionic = sum(ligand.anionic for ligand in loose)
    given = sum(ligand.electrons * len(ligand.groups) for ligand in loose)
    held = {i for ligand in loose for i in ligand.piece}
    anions, carbonyls = [], []
    for piece in Chem.GetMolFrags(mol):
        if held & set(piece):
            continue
        atoms = [mol.GetAtomWithIdx(i) for i in piece]
        charged = [a for a in atoms if a.GetFormalCharge()]
        if len(piece) == 2 and any(is_carbon_monoxide(a) for a in atoms):
            carbonyls.append(next(a.GetIdx() for a in atoms if is_carbon_monoxide(a)))
        elif (len(charged) == 1 and charged[0].GetFormalCharge() == -1 and not charged[0].GetIsAromatic()
              and (len(piece) == 1 or charged[0].GetAtomicNum() == 6)):
            anions.append(charged[0].GetIdx())
    room = 18 - _valence_electrons(metal, given)
    if len(anions) > metal.GetFormalCharge() - anionic or 2 * (len(anions) + len(carbonyls)) > room:
        anions = []
    if not anions and (not carbonyls or 2 * len(carbonyls) > room):
        return None
    out = Chem.RWMol(mol)
    centre = out.GetAtomWithIdx(metal.GetIdx())
    centre.SetNoImplicit(True)
    hydrides = []
    for i in anions:
        atom = out.GetAtomWithIdx(i)
        centre.SetFormalCharge(centre.GetFormalCharge() - 1)
        if atom.GetAtomicNum() == 1:
            centre.SetNumExplicitHs(centre.GetNumExplicitHs() + 1)
            hydrides.append(i)
        else:
            atom.SetFormalCharge(0)
            out.AddBond(metal.GetIdx(), i, Chem.BondType.SINGLE)
    for i in carbonyls:
        out.GetAtomWithIdx(i).SetFormalCharge(-1)
        out.GetAtomWithIdx(i).GetNeighbors()[0].SetFormalCharge(1)
        out.GetAtomWithIdx(i).GetBonds()[0].SetBondType(Chem.BondType.TRIPLE)
        out.AddBond(i, metal.GetIdx(), Chem.BondType.DATIVE)
    for i in sorted(hydrides, reverse=True):
        out.RemoveAtom(i)
    Chem.SanitizeMol(out)
    return out.GetMol()


# Eta-n ligands ---------------------------------------------------------------------------------------

def _typed_eta(mol: Chem.Mol) -> tuple[Chem.Mol, list[tuple[int, tuple[int, ...]]]]:
    """``mol`` without the bonds that spell out eta-n ligands atom by atom, and those ligands as (metal, atoms).

    Read are donor bonds from the carbons of a double bond or an arene (``C=C->[Pt]``, one is enough), an allyl
    with one plain and one donor bond (``C1C=C->[Pd]1``), and a five- or six-membered ring with a plain bond
    from every atom. An allyl or cyclopentadienyl ligand becomes the anion, its metal the cation.
    """
    out = Chem.RWMol(mol)
    kinds = Chem.BondType
    hapto: list[tuple[int, tuple[int, ...]]] = []
    for metal in [a for a in mol.GetAtoms() if is_transition_metal(a)]:
        m = metal.GetIdx()
        bonds = {b.GetOtherAtomIdx(m): b.GetBondType() for b in metal.GetBonds()
                 if b.GetOtherAtom(metal).GetAtomicNum() == 6}

        def doubled(i: int) -> list[int]:
            return [b.GetOtherAtomIdx(i) for b in mol.GetAtomWithIdx(i).GetBonds()
                    if b.GetBondType() in (kinds.DOUBLE, kinds.AROMATIC)
                    and b.GetOtherAtom(mol.GetAtomWithIdx(i)).GetAtomicNum() == 6]

        held = {i for i, kind in bonds.items() if kind == kinds.DATIVE and doubled(i)
                and not mol.GetAtomWithIdx(i).GetFormalCharge()}
        held |= {j for i in held for j in doubled(i) if not mol.GetAtomWithIdx(i).GetIsAromatic()}
        anions: dict[int, None] = {}
        for i, kind in bonds.items():
            if kind == kinds.SINGLE and i not in held and not mol.GetAtomWithIdx(i).IsInRingSize(3) and any(
                    n.GetIdx() in held for n in mol.GetAtomWithIdx(i).GetNeighbors()):
                anions[i] = None
        for ring in Chem.GetSymmSSSR(mol):
            if len(ring) in (5, 6) and all(bonds.get(i) == kinds.SINGLE for i in ring):
                held |= {*ring}
                if len(ring) == 5:
                    anions[min(ring)] = None
                for a, b in zip(ring, [*ring[1:], ring[0]]):
                    out.GetBondBetweenAtoms(a, b).SetBondType(kinds.AROMATIC)
                    for k in (a, b):
                        out.GetAtomWithIdx(k).SetIsAromatic(True)
        held |= {*anions}
        for i in held & {*bonds}:
            out.RemoveBond(i, m)
        for i in anions:
            out.GetAtomWithIdx(i).SetFormalCharge(-1)
            out.GetAtomWithIdx(m).SetFormalCharge(out.GetAtomWithIdx(m).GetFormalCharge() + 1)
        hapto += [(m, group) for group in _joined(mol, held)]
    if hapto:
        for metal, _ in hapto:
            out.GetAtomWithIdx(metal).SetNoImplicit(True)
        Chem.SanitizeMol(out)
    return out.GetMol(), hapto


def _joined(mol: Chem.Mol, atoms: set[int]) -> list[tuple[int, ...]]:
    """``atoms`` split into the sets that are bonded together."""
    groups, left = [], sorted(atoms)
    while left:
        group, todo = {left[0]}, [left[0]]
        while todo:
            for n in mol.GetAtomWithIdx(todo.pop()).GetNeighbors():
                if n.GetIdx() in atoms and n.GetIdx() not in group:
                    group.add(n.GetIdx())
                    todo.append(n.GetIdx())
        groups.append(tuple(sorted(group)))
        left = [i for i in left if i not in group]
    return groups


def _alkenes(mol: Chem.Mol) -> list[_PiLigand]:
    """The separate alkenes, dienes and allyl anions that are free to bind a metal through their double bonds."""
    found = []
    for piece in Chem.GetMolFrags(mol):
        atoms = [mol.GetAtomWithIdx(i) for i in piece]
        charged = [a for a in atoms if a.GetFormalCharge()]
        if len(charged) > 1 or any(a.GetAtomicNum() not in (1, 6, 8, 9, 14) or a.GetNumRadicalElectrons()
                                   for a in atoms):
            continue
        held = {i for b in mol.GetBonds() if b.GetBeginAtomIdx() in piece and b.GetBondType() == Chem.BondType.DOUBLE
                and b.GetBeginAtom().GetAtomicNum() == b.GetEndAtom().GetAtomicNum() == 6
                for i in (b.GetBeginAtomIdx(), b.GetEndAtomIdx())}
        anionic = bool(charged)
        if anionic:
            if charged[0].GetFormalCharge() != -1 or charged[0].GetAtomicNum() != 6 or charged[0].GetIsAromatic():
                continue
            held.add(charged[0].GetIdx())
        groups = _joined(mol, held)
        sizes = {len(g) for g in groups}
        if len(sizes) != 1 or sizes - ({3} if anionic else {2, 4}) or not _one_metal_reaches(mol, groups):
            continue
        found.append(_PiLigand(tuple(piece), tuple(groups), 4 if anionic else max(sizes), anionic))
    return found


def _one_metal_reaches(mol: Chem.Mol, groups: list[tuple[int, ...]]) -> bool:
    """Whether the double bonds stand as far apart as one metal needs, in a ring or on a chain of three atoms."""
    for k, first in enumerate(groups):
        for second in groups[k + 1:]:
            between = min(len(Chem.GetShortestPath(mol, a, b)) - 2 for a in first for b in second)
            ring = any({*first, *second} <= {*r} for r in mol.GetRingInfo().AtomRings())
            if between < (1 if ring else 3):
                return False
    return True


def _shared_out(ligands: list[_PiLigand], metals: list[int]) -> list[tuple[int, tuple[int, ...]]] | None:
    """Every place of the ligands given to a metal, equally many to each; a ligand is split only when it must be."""
    total = sum(len(ligand.groups) for ligand in ligands)
    if not total or total % len(metals):
        return None
    room = {m: total // len(metals) for m in metals}
    hapto = []
    for ligand in sorted(ligands, key=lambda one: -len(one.groups)):
        whole = [m for m in metals if room[m] >= len(ligand.groups)]
        for group in ligand.groups:
            metal = max(whole or metals, key=lambda m: (room[m], -m))
            if whole:
                whole = [metal]
            room[metal] -= 1
            hapto.append((metal, group))
    return hapto


@lru_cache(maxsize=256)
def _eta_complex(smiles: str) -> MetalTemplate | None:
    """An eta-n drawing of a complex with cyclopentadienyl, arene, alkene or allyl ligands, else None.

    Ligands written beside the metal count as bound when that gives each metal 16 or 18 electrons; a
    cyclopentadienyl anion beside a cation that has the charge for it always does.
    """
    mol = Chem.MolFromSmiles(smiles)
    if not any(is_transition_metal(a) for a in mol.GetAtoms()):
        return None
    try:
        mol, hapto = _typed_eta(mol)
        typed = {i for _, atoms in hapto for i in atoms}
        cp, arenes, alkenes = ([one for one in found if not typed & {i for g in one.groups for i in g}]
                               for found in ([_PiLigand(ring, (ring,), 6, True) for ring in _cp_rings(mol)],
                                             _arenes(mol), _alkenes(mol)))
        if cp or arenes or alkenes:
            bound = None
            for first, second in ((arenes, alkenes), (alkenes, arenes)):  # styrene binds by its ring or its C=C
                taken = {one.piece for one in first}
                bound = bound or _with_loose_ligands(
                    mol, hapto, [*cp, *first, *(one for one in second if one.piece not in taken)], len(cp))
            if bound is None and not hapto:
                return None
            if isinstance(bound, Chem.Mol):  # halides and carbonyls first
                return _eta_complex(Chem.MolToSmiles(bound, canonical=False))
            hapto += bound or []
        if not hapto:
            return None
        text = Chem.MolToSmiles(mol, canonical=False)
        order = {old: new for new, old in enumerate(json.loads(mol.GetProp("_smilesAtomOutputOrder")))}
        template = MetalTemplate("eta", (), text,
                                 tuple((order[m], tuple(order[i] for i in atoms)) for m, atoms in hapto))
        if renderer._smiles_to_fragment_data(text, hapto=template.hapto) is None:
            return None
    except (ValueError, Chem.AtomValenceException, Chem.KekulizeException):
        return None  # bridged some other way: drawn from its SMILES as before
    return template


def _with_loose_ligands(mol: Chem.Mol, hapto: list, loose: list[_PiLigand], cp: int):
    """The (metal, atoms) pairs that bind the ``loose`` ligands; ``mol`` with more bonds when its halides,
    hydrides and carbonyls have to be bound first; None when the ligands do not belong to the metal."""
    metals = [a for a in mol.GetAtoms() if is_transition_metal(a)]
    if cp:
        ions = [a for a in metals if a.GetFormalCharge() >= cp]
        if len(ions) != 1 or len(loose) > cp and len(metals) > 1:
            return None
        metals = ions
    if len(metals) == 1 and not hapto:
        bound = _bound_ligands(mol, metals[0], loose)
        if bound is not None:
            return bound
    shared = _shared_out(loose, [a.GetIdx() for a in metals])
    if shared is None:
        return None
    electrons = {atoms: ligand.electrons for ligand in loose for atoms in ligand.groups}
    anionic = {atoms for ligand in loose if ligand.anionic for atoms in ligand.groups}
    allowed = (18,) if any(ligand.full_shell for ligand in loose) else (16, 18)
    for metal in metals:
        own = [atoms for m, atoms in shared if m == metal.GetIdx()]
        given = sum(electrons[atoms] for atoms in own)
        typed = sum(6 if len(atoms) > 4 else 2 * (len(atoms) // 2 + len(atoms) % 2)
                    for m, atoms in hapto if m == metal.GetIdx())
        if metal.GetFormalCharge() < sum(atoms in anionic for atoms in own) and anionic:
            return None
        if len(loose) > cp and _valence_electrons(metal, given + typed) not in allowed:
            return None  # an arene or alkene beside a metal it would not bind to
        if any(atoms not in anionic for atoms in own) and not _binds_alkenes(metal):
            return None
    held = {i for ligand in loose for i in ligand.piece} | {i for _, atoms in hapto for i in atoms}
    if any(not held & set(piece) and free_ligand(part) for piece, part in
           zip(Chem.GetMolFrags(mol), Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=False))):
        return None  # other ligands of the metal are still loose
    return shared


def _norm(name: str) -> str:
    return "".join(str(name).lower().replace("’", "'").split())


_ISOMER = re.compile(r"\s*\(?(cis|trans|fac|mer|delta|lambda|rac|\u0394|\u039b)\)?[-\s]+(?=\S)", re.IGNORECASE)


def isomer_in_name(name: str | None) -> tuple[str, str]:
    """The isomer that a complex's name starts with, as a ``geometry``, and the rest (fac-Ir(ppy)3: fac, Ir(ppy)3)."""
    terms, rest = [], str(name or "")
    while found := _ISOMER.match(rest):
        terms.append(found[1])
        rest = rest[found.end():]
    return " ".join(terms), rest


def find_template(name: str | None = None, smiles: str | None = None) -> MetalTemplate | None:
    """The template a species name or SMILES describes, else None."""
    for wanted in dict.fromkeys((_norm(name), _norm(isomer_in_name(name)[1]))) if name else ():
        for template in TEMPLATES:
            if wanted in {_norm(n) for n in template.names}:
                return template
    if smiles:
        mol = Chem.MolFromSmiles(smiles)
        if mol is not None:
            return _keys().get(semantic_key(mol)) or _eta_complex(smiles)
    return None


def template_to_draw(smiles: str) -> MetalTemplate | None:
    """The template to draw instead of ``smiles``; None when it states an isomer that a template would lose."""
    template = find_template(smiles=smiles)
    tagged = template is not None and not template.hapto and has_metal_stereo(Chem.MolFromSmiles(smiles))
    return None if tagged else template


_BOND_ORDERS = {"2": Chem.BondType.DOUBLE, "3": Chem.BondType.TRIPLE, "dative": Chem.BondType.DATIVE}


def fragment_graph(fragment: ET.Element) -> Chem.Mol:
    """The drawn connectivity of a fragment, eta-n attachments counted as bonds to every ring atom.

    Element, charge and bond order come from the file; an eta-n attachment is drawn as single bonds.
    """
    rw = Chem.RWMol()
    index: dict[str, int] = {}
    attach: dict[str, list[str]] = {}
    for node in fragment.findall("n"):
        if node.get("NodeType") == "MultiAttachment":
            attach[node.get("id", "")] = (node.get("Attachments") or "").split()
            continue
        atom = Chem.Atom(int(node.get("Element") or 6))
        atom.SetFormalCharge(int(node.get("Charge") or 0))
        if node.get("NumHydrogens") is not None:
            atom.SetNumExplicitHs(int(node.get("NumHydrogens")))
        atom.SetNoImplicit(node.get("NumHydrogens") is not None)
        index[node.get("id", "")] = rw.AddAtom(atom)
    for bond in fragment.findall("b"):
        begin, end = bond.get("B", ""), bond.get("E", "")
        ends = [[begin], [end]]
        for k, ref in enumerate((begin, end)):
            if ref in attach:
                ends[k] = attach[ref]
        for a in ends[0]:
            for b in ends[1]:
                if a in index and b in index and rw.GetBondBetweenAtoms(index[a], index[b]) is None:
                    rw.AddBond(index[a], index[b], _BOND_ORDERS.get(bond.get("Order", "1"), Chem.BondType.SINGLE)
                               if len(ends[0]) == len(ends[1]) == 1 else Chem.BondType.SINGLE)
    rw.UpdatePropertyCache(strict=False)
    return rw.GetMol()
