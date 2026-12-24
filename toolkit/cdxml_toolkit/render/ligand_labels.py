"""Ligands drawn as labels (PPh3, PCy3, CO): where they are and how the rest of the complex is laid out.

A complex with several triarylphosphines rarely has a flat drawing in which no rings cross, and
chemists write the ligand as a label. A carbonyl is always one: drawn out, its C-O bond is as short
as the two labels on it. The rest of the complex is then laid out as if each ligand
were the size of its label; ``figure_house`` replaces the ligand's atoms by the label afterwards.
"""
from __future__ import annotations

import json
import math
from typing import Any, Callable, Iterable

from rdkit import Chem

from ..chemistry_semantics import METAL_SHAPES, is_metal, mol_from_smiles
from ..publication.house_styles import ABBREVIATIONS, group_matches

LIGAND_LABELS = tuple(name for name, entry in ABBREVIATIONS.items() if entry[1].startswith("<-"))
ALKYL_LABELS = ("tBu", "Cy", "iPr")  # groups of a ligand; tBu and Cy only on its donor atoms
ALWAYS_LABELS = ("CO",)  # written as a label unless the brief says otherwise
BOND = 1.5  # Angstrom, RDKit's depiction bond length
EXTRA = 0.6 * BOND  # what metal-ligand bonds are longer than a normal bond


def ligand_groups(smiles: str) -> list[str]:
    """The ligand labels that apply to a structure, in table order."""
    mol = mol_from_smiles(smiles)
    return [name for name in LIGAND_LABELS if mol is not None and group_matches(mol, [name])]


def crowding_groups(smiles: str) -> list[str]:
    """The groups to write as labels in a complex that has no clear drawing and none of the ligand labels."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None or not any(is_metal(a) and a.GetDegree() > 1 for a in mol.GetAtoms()):
        return []
    found = {name for name, _, _ in _label_matches(mol, [*LIGAND_LABELS, *ALKYL_LABELS])}
    return [name for name in ALKYL_LABELS if name in found]


def _label_matches(mol: Any, groups: Iterable[str]) -> list[tuple[str, tuple[int, ...], int]]:
    """The ligands that ``groups`` write as labels, and the alkyl groups they name."""
    return [(name, match, outside)
            for name, match, outside in group_matches(mol, [g for g in groups if g in (*LIGAND_LABELS, *ALKYL_LABELS)])
            if name not in ("tBu", "Cy") or any(is_metal(n) for n in mol.GetAtomWithIdx(outside).GetNeighbors())]


def has_bulky_donor(smiles: str) -> bool:
    """Whether a donor atom of a complex carries two tert-butyl groups, which are usually written as tBu."""
    mol = Chem.MolFromSmiles(smiles)
    donors = [outside for name, _, outside in _label_matches(mol, ["PtBu3", "tBu"]) if name == "tBu"]
    return any(donors.count(donor) == 2 for donor in donors)


def lengthen_metal_bonds(mol: Any) -> None:
    """Move what hangs from the metal outwards: labels at both ends hide most of a normal bond."""
    conf = mol.GetConformer()
    for bond in mol.GetBonds():
        ends = [a for a in (bond.GetBeginAtom(), bond.GetEndAtom())
                if is_metal(a) and a.GetAtomicNum() > 20]
        if bond.IsInRing() or len(ends) != 1:
            continue
        metal, other = ends[0].GetIdx(), bond.GetOtherAtomIdx(ends[0].GetIdx())
        side, todo = {other}, [other]
        while todo:
            for n in mol.GetAtomWithIdx(todo.pop()).GetNeighbors():
                if n.GetIdx() != metal and n.GetIdx() not in side:
                    side.add(n.GetIdx())
                    todo.append(n.GetIdx())
        a, b = conf.GetAtomPosition(metal), conf.GetAtomPosition(other)
        step = EXTRA / max(math.hypot(b.x - a.x, b.y - a.y), 1e-6)
        for i in side:
            p = conf.GetAtomPosition(i)
            conf.SetAtomPosition(i, (p.x + (b.x - a.x) * step, p.y + (b.y - a.y) * step, 0.0))


def compute_contracted(mol: Any, groups: Iterable[str], compute: Callable[[Any, Any], Any]) -> bool:
    """Lay ``mol`` out with its ligands reduced to their donor atoms; False when it has none of them.

    ``compute(reduced, adjust)`` gives the reduced molecule clear coordinates, passing every depiction
    it tries through ``adjust``. A normal bond is ``BOND`` long in the result.
    """
    found = _label_matches(mol, groups)
    matches = [match for _, match, _ in found]
    if not matches:
        return False
    small = Chem.RWMol(mol)
    gone = sorted({i for match in matches for i in match[1:]}, reverse=True)
    for name, match, _ in found:
        first = small.GetAtomWithIdx(match[0])
        if name in ALKYL_LABELS:
            first.SetAtomicNum(7)  # its label (NH2) takes the room that tBu will
        first.SetNumExplicitHs(2 if name in ALKYL_LABELS else 3)
        first.SetNoImplicit(True)
    for i in gone:
        small.RemoveAtom(i)
    reduced = small.GetMol()
    Chem.SanitizeMol(reduced)
    kept = [i for i in range(mol.GetNumAtoms()) if i not in set(gone)]
    reduced.SetProp("_reduced_from", json.dumps(kept))
    compute(reduced, lengthen_metal_bonds)
    for new, old in enumerate(kept):
        atom = reduced.GetAtomWithIdx(new)
        if atom.GetChiralTag() in METAL_SHAPES:  # the isomer that was laid out
            mol.GetAtomWithIdx(old).SetChiralTag(atom.GetChiralTag())
            mol.GetAtomWithIdx(old).SetIntProp("_chiralPermutation", atom.GetIntProp("_chiralPermutation"))
    source, target = reduced.GetConformer(), Chem.Conformer(mol.GetNumAtoms())
    target.Set3D(False)
    for new, old in enumerate(kept):
        target.SetAtomPosition(old, source.GetAtomPosition(new))
    for _, match, outside in found:
        at = target.GetAtomPosition(match[0])
        way = 1.0 if target.GetAtomPosition(outside).x <= at.x else -1.0
        for k, i in enumerate(match[1:], 1):
            # Placeholders reserve the label's room, each at a spot of its own: atoms are later found by place.
            target.SetAtomPosition(i, (at.x + way * BOND, at.y + 0.005 * k, 0.0))
    mol.RemoveAllConformers()
    mol.AddConformer(target, assignId=True)
    return True


__all__ = ["ALKYL_LABELS", "ALWAYS_LABELS", "LIGAND_LABELS", "compute_contracted", "crowding_groups",
           "has_bulky_donor", "lengthen_metal_bonds", "ligand_groups"]
