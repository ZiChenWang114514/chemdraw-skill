"""Electron bookkeeping for the arrows of one mechanism step.

Counts what the listed moves do to each atom's shell, and follows the bonds they make
and break to see whether the drawn products can come out. Both only report; an arrow
whose meaning is open (one that ends on a bond its electrons do not touch) is not judged.
"""
from __future__ import annotations

from collections import Counter
from itertools import product
from typing import Any

from rdkit import Chem

from ..chemistry_semantics import unpaired_electrons

SHELL = {1: 2, 6: 8, 7: 8, 8: 8, 9: 8}  # electrons an atom can hold; other elements are not judged
NONMETALS = {5, 6, 7, 8, 9, 14, 15, 16, 17, 32, 33, 34, 35, 52, 53}
_ADVICE_H = (" To show a proton being taken, write that hydrogen as [H] in the SMILES, point the arrow at it "
             "and move the electrons of its bond.")


def lone_pairs(atom) -> int:
    outer = Chem.GetPeriodicTable().GetNOuterElecs(atom.GetAtomicNum())
    nonbonding = outer - atom.GetFormalCharge() - atom.GetTotalValence() - unpaired_electrons(atom)
    return max(nonbonding // 2, 0)


def _atoms(end: dict) -> list[tuple[str, int]]:
    """The atoms an arrow end belongs to: one, or the two of a bond."""
    return [(end["species"], i) for i in ([end["atom"]] if end.get("atom") is not None else end["bond"])]


def _gain_and_loss(move: dict) -> tuple[list, list] | None:
    """Atoms whose shell one arrow fills and those it takes from; None when the arrow does not say."""
    source, target = _atoms(move["from"]), _atoms(move["to"])
    shared = [atom for atom in source if atom in target]
    if len(target) == 2 and len(shared) != 1:
        return None
    gains = [atom for atom in target if atom not in source]
    # The pair of a bond leaves the end it does not stay with; when that is open, either may have lost it.
    losses = [atom for atom in source if atom not in shared] if len(source) == 2 else []
    return gains, losses


def overfull_atoms(moves: list[dict], mols: dict[str, Any]) -> dict[int, list[tuple[str, int, str]]]:
    """For each move (from 1) the atoms it leaves with more than a full shell: (species, atom, what is wrong)."""
    change: Counter = Counter()
    filled_by: dict[tuple[str, int], int] = {}
    open_ended: set[tuple[str, int]] = set()
    for index, move in enumerate(moves, 1):
        effect = _gain_and_loss(move)
        if effect is None or move.get("electrons", 2) != 2:
            open_ended.update(_atoms(move["from"]) + _atoms(move["to"]))
            continue
        for atom in effect[0]:
            change[atom] += 2
            filled_by[atom] = index
        for atom in effect[1]:
            change[atom] -= 2
    found: dict[int, list[tuple[str, int, str]]] = {}
    for (species, number), index in filled_by.items():
        atom = mols[species].GetAtomWithIdx(number)
        room = SHELL.get(atom.GetAtomicNum())
        held = 2 * lone_pairs(atom) + 2 * atom.GetTotalValence() + unpaired_electrons(atom)
        if (species, number) in open_ended or room is None or held + change[species, number] <= room:
            continue
        onto_atom = moves[index - 1]["to"].get("atom") is not None
        text = (f"already has a full shell and would end with {held + change[species, number]} electrons: no arrow "
                f"in this step takes a bond away from it.")
        found.setdefault(index, []).append(
            (species, number, text + (_ADVICE_H if onto_atom and atom.GetTotalNumHs() else "")))
    return found


def _bond_changes(move: dict) -> list[list[tuple[tuple, int]]] | None:
    """The readings of one arrow, each a list of (bond, change in order); None when it cannot be followed."""
    source, target = _atoms(move["from"]), _atoms(move["to"])
    broken = [(frozenset(source), -1)] if len(source) == 2 else []
    if len(target) == 2:
        return [broken + [(frozenset(target), 1)]] if set(source) & set(target) else None
    if len(source) == 2 and target[0] in source:
        return [broken]
    return [broken + [(frozenset((atom, target[0])), 1)] for atom in source]


def _skeleton(elements: dict, bonds) -> Counter:
    """The molecules as heavy-atom graphs without bond orders, charges or hydrogens.

    Bonds to a metal are left out: whether RO- and MgBr+ are drawn joined is a choice of the drawing.
    """
    mol = Chem.RWMol()
    place = {}
    for key, element in elements.items():
        if element > 1:
            atom = Chem.Atom(element)
            atom.SetNoImplicit(True)
            place[key] = mol.AddAtom(atom)
    for bond in bonds:
        a, b = tuple(bond)
        if a in place and b in place and elements[a] in NONMETALS and elements[b] in NONMETALS:
            mol.AddBond(place[a], place[b], Chem.BondType.SINGLE)
    return Counter(Chem.MolToSmiles(mol).split("."))


def _graph(species: list[str], mols: dict[str, Any]) -> tuple[dict, dict]:
    """Elements and bond orders of a list of species; a repeated one counts once per copy."""
    elements, orders = {}, {}
    seen: Counter = Counter()
    for ident in species:
        mol = mols[ident]  # an aromatic bond counts 1.5, so losing one pair does not break it
        # The first copy keeps the key the moves use.
        name = ident if not seen[ident] else (ident, seen[ident])
        seen[ident] += 1
        elements.update({(name, a.GetIdx()): a.GetAtomicNum() for a in mol.GetAtoms()})
        orders.update({frozenset(((name, b.GetBeginAtomIdx()), (name, b.GetEndAtomIdx()))): b.GetBondTypeAsDouble()
                       for b in mol.GetBonds()})
    return elements, orders


def leads_elsewhere(moves: list[dict], mols: dict[str, Any], substrates: list[str], products: list[str]) -> bool:
    """Whether no reading of the arrows joins the heavy atoms as the products do.

    False when it cannot be told: one-electron arrows, open arrows, or sides that differ in heavy atoms.
    """
    readings = [_bond_changes(move) if move.get("electrons", 2) == 2 else None for move in moves]
    if None in readings:
        return False
    elements, orders = _graph(substrates, mols)
    wanted_elements, wanted_orders = _graph(products, mols)
    if Counter(e for e in elements.values() if e > 1) != Counter(e for e in wanted_elements.values() if e > 1):
        return False
    wanted = _skeleton(wanted_elements, wanted_orders)
    for reading in product(*readings):
        after = Counter(orders)
        for bond, change in (item for changes in reading for item in changes):
            after[bond] += change
        if _skeleton(elements, [bond for bond, order in after.items() if order > 0]) == wanted:
            return False
    return True


__all__ = ["leads_elsewhere", "lone_pairs", "overfull_atoms"]
