"""Configurations RDKit has no tag for: allenes, longer cumulenes, spiro-type centres with equal ligands, and
biaryl axes whose rings are tied together by a short bridge.

Each is one handedness of four ligands. In CC=[C@]=CC they are the two groups at either end of the
cumulated chain, in O=C1CC[C@]2(C1)CCC(=O)C2 the four neighbours of the spiro atom, and in C/C=C=C=C/C the
two groups at either end again, whose sides (cis or trans) change with the same permutations. RDKit removes
these marks when it reads a SMILES or a drawing. Here they stay on the molecule as private atom properties:
the ligands carry their place in the list and the holder (the spiro atom, or an inner atom of the chain) its
handedness, so the mark survives copying, renumbering and the removal of hydrogens, and an edit that
replaces one ligand.

RDKit keeps the axis of BINOL but not that of its cyclic phosphate, where the bond between the rings lies in
a ring of seven atoms. Its four ligands are the ortho atoms, two at either end, as in an allene.

+1 is the @ of SMILES: seen from the first ligand the other three run counterclockwise. For a chain with an
odd number of double bonds +1 means that the first and the third ligand are cis.
"""
from __future__ import annotations

import re
import threading
from collections import Counter
from contextlib import contextmanager
from itertools import combinations, permutations, product
from typing import Any, NamedTuple, Optional

import numpy as np
from rdkit import Chem, rdBase

CENTRE, AXIS, PLANE = "centre", "axis", "plane"  # tetrahedral atom, even and odd cumulated chain
_SIGN, _PLACE = "_ligand_sign", "_ligand_place_"
_LABEL = 1000  # added to an isotope number while a canonical order is worked out
MAX_TOGETHER = 3  # elements that may depend on each other
_DOUBLE = Chem.BondType.DOUBLE
_lock = threading.RLock()


class Element(NamedTuple):
    kind: str
    holders: tuple[int, ...]            # atoms that may carry the mark
    anchors: tuple[int, int, int, int]  # the atom each ligand is bonded to
    ligands: tuple[Optional[int], ...]  # None: a hydrogen or lone pair that is not an atom of the graph

    @property
    def biaryl(self) -> bool:
        return self.kind == AXIS and self.holders[0] in self.anchors


# --- RDKit's two ways of finding stereocentres -----------------------------------------------------------

def count_stereo(mol: Any) -> int:
    """Tetrahedral centres and double bonds of ``mol`` that have a configuration."""
    return (sum(a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED for a in mol.GetAtoms())
            + sum(b.GetStereo() > Chem.BondStereo.STEREOANY for b in mol.GetBonds() if b.GetBondType() == _DOUBLE))


@contextmanager
def dependent_stereo():
    """RDKit's newer perception, which knows centres that depend on each other.

    The default one drops the configuration of 4-methylcyclohexylideneacetic acid and of a
    dispiro or 3-substituted spiro[3.3]heptane centre.
    """
    with _lock:
        before = Chem.GetUseLegacyStereoPerception()
        Chem.SetUseLegacyStereoPerception(False)
        try:
            yield
        finally:
            Chem.SetUseLegacyStereoPerception(before)


@contextmanager
def perception_for(mol: Any):
    """The perception that keeps every configuration of ``mol``."""
    cleaned = Chem.Mol(mol)
    Chem.AssignStereochemistry(cleaned, cleanIt=True, force=True)
    if count_stereo(cleaned) < count_stereo(mol):
        with dependent_stereo():
            yield
    else:
        yield


# --- elements of a molecule ----------------------------------------------------------------------------

def cumulated(atom: Any) -> bool:
    """Whether ``atom`` sits between two double bonds; it is drawn as C, because the bonds lie in one line."""
    return atom.GetDegree() == 2 and all(b.GetBondType() == _DOUBLE for b in atom.GetBonds())


def _chain(mol: Any, index: int) -> Optional[Element]:
    """The cumulated chain that atom ``index`` is an inner atom of."""
    inner, ends = [index], []
    for step in mol.GetAtomWithIdx(index).GetNeighbors():
        previous, atom, side = index, step, []
        while cumulated(atom) and atom.GetIdx() != index:
            side.append(atom.GetIdx())
            previous, atom = atom.GetIdx(), next(n for n in atom.GetNeighbors() if n.GetIdx() != previous)
        ends.append((atom.GetIdx(), previous))
        inner = inner + side if len(ends) == 2 else side[::-1] + inner
    ligands, anchors = [], []
    for end, previous in ends:
        near = [n.GetIdx() for n in mol.GetAtomWithIdx(end).GetNeighbors() if n.GetIdx() != previous]
        if not 1 <= len(near) <= 2 or end in inner:
            return None
        ligands += (near + [None])[:2]
        anchors += [end, end]
    odd = len(inner) % 2
    middle = inner[len(inner) // 2:][:1] if odd else inner[len(inner) // 2 - 1:][:2]
    return Element(AXIS if odd else PLANE, tuple(middle), tuple(anchors), tuple(ligands))


def _bridged_biaryl(mol: Any, index: int) -> Optional[Element]:
    """The axis at ``index`` between two aromatic rings that a bridge of two to four atoms ties together."""
    rings = mol.GetRingInfo()

    def flat(atom: Any) -> bool:
        return any(b.GetBondType() in (_DOUBLE, Chem.BondType.AROMATIC) for b in atom.GetBonds())

    def twisted(axis: Any) -> bool:
        """Whether the smallest ring with ``axis`` in it is not a flat one, as in phenanthrene."""
        size = rings.MinBondRingSize(axis.GetIdx())
        return size in (7, 8) or size == 6 and not any(
            axis.GetIdx() in bonds and all(flat(mol.GetAtomWithIdx(i)) for i in atoms)
            for atoms, bonds in zip(rings.AtomRings(), rings.BondRings()) if len(bonds) == 6)

    def is_end(atom: Any, axis: Any) -> bool:
        return (atom.GetDegree() == 3 and flat(atom)
                and any(len(ring) in (5, 6) and atom.GetIdx() in ring for ring in rings.AtomRings()
                        if axis.GetOtherAtomIdx(atom.GetIdx()) not in ring))

    for bond in mol.GetAtomWithIdx(index).GetBonds():
        # The ring of a phosphoramidite counts as aromatic, and so does the axis in it.
        if (bond.GetBondType() in (Chem.BondType.SINGLE, Chem.BondType.AROMATIC) and twisted(bond)
                and is_end(bond.GetBeginAtom(), bond) and is_end(bond.GetEndAtom(), bond)):
            a, b = sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))
            near = [[n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() != j] for i, j in ((a, b), (b, a))]
            return Element(AXIS, (a, b), (a, a, b, b), tuple(near[0] + near[1]))
    return None


def element_at(mol: Any, index: int) -> Optional[Element]:
    """The element whose mark atom ``index`` would carry; None when it has no four ligands."""
    atom = mol.GetAtomWithIdx(index)
    if cumulated(atom):
        found = _chain(mol, index)
        return found if found and index in found.holders else None
    if atom.IsInRing() and (axis := _bridged_biaryl(mol, index)):
        return axis
    near = [n.GetIdx() for n in atom.GetNeighbors()]
    if (atom.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED or atom.GetIsAromatic() or not 3 <= len(near) <= 4
            or any(b.GetBondType() != Chem.BondType.SINGLE for b in atom.GetBonds())
            or len(near) == 3 and atom.GetTotalNumHs() != 1):
        return None
    return Element(CENTRE, (index,), (index,) * 4, tuple((near + [None])[:4]))


def chain_holders(bond: Any) -> set[int]:
    """The atoms that carry the mark of the cumulated chain ``bond`` belongs to; empty for any other bond."""
    for atom in (bond.GetBeginAtom(), bond.GetEndAtom()):
        if cumulated(atom):
            found = _chain(bond.GetOwningMol(), atom.GetIdx())
            return set(found.holders) if found else set()
    return set()


def open_chains(mol: Any) -> list[Element]:
    """The odd chains (butatrienes) of ``mol`` that have two geometries and state none."""
    found = {}
    for atom in mol.GetAtoms():
        element = element_at(mol, atom.GetIdx()) if cumulated(atom) else None
        if element and element.kind == PLANE and not any(mol.GetAtomWithIdx(i).HasProp(_SIGN) for i in element.holders):
            found[element.holders] = element
    return [element for element in found.values() if is_stereogenic(mol, element)]


def _parity(order) -> int:
    order = list(order)
    return -1 if sum(a > b for i, a in enumerate(order) for b in order[i + 1:]) % 2 else 1


def _places(element: Element, listed) -> tuple[int, ...]:
    """Where each of ``listed`` (ligands in another order, grouped by anchor) stands in ``element``.

    A ligand that is no atom is told apart by its anchor: ``listed`` holds pairs (anchor, ligand).
    """
    own = list(zip(element.anchors, element.ligands))
    return tuple(own.index(pair) for pair in listed)


def mark(mol: Any, element: Element, sign: int) -> None:
    """Give ``element`` the handedness ``sign`` for its ligands in the listed order."""
    clear(mol, element)
    holder = element.holders[0]
    taken = {p for a in mol.GetAtoms() for p in a.GetPropNames(True) if p.startswith(_PLACE)}
    key = next(f"{_PLACE}{n}" for n in range(len(taken) + 1) if f"{_PLACE}{n}" not in taken)
    mol.GetAtomWithIdx(holder).SetProp(_SIGN, f"{sign} {key}")
    for place, ligand in enumerate(element.ligands):
        if ligand is not None:
            mol.GetAtomWithIdx(ligand).SetIntProp(key, place)


def clear(mol: Any, element: Element) -> None:
    for holder in element.holders:
        atom = mol.GetAtomWithIdx(holder)
        if atom.HasProp(_SIGN):
            key = atom.GetProp(_SIGN).split()[1]
            atom.ClearProp(_SIGN)
            for ligand in element.ligands:
                if ligand is not None:
                    mol.GetAtomWithIdx(ligand).ClearProp(key)


def marked(mol: Any) -> list[tuple[Element, int]]:
    """The marked elements of ``mol`` as ``(element, sign)``, each with the ligands it has now."""
    found = []
    for atom in mol.GetAtoms():
        if not atom.HasProp(_SIGN):
            continue
        element = element_at(mol, atom.GetIdx())
        if element is None:
            continue
        sign, key = atom.GetProp(_SIGN).split()
        places = [None if n is None or not mol.GetAtomWithIdx(n).HasProp(key) else mol.GetAtomWithIdx(n).GetIntProp(key)
                  for n in element.ligands]
        if None in places:
            # A hydrogen that left the graph, or a ligand an edit put in the place of another.
            groups = (range(4),) if element.kind == CENTRE else (range(2), range(2, 4))
            for group in groups:
                open_ = [i for i in group if places[i] is None]
                if len(open_) != 1:
                    continue
                known = {places[i] for i in group} - {None}
                pool = set(range(4)) if element.kind == CENTRE else {p ^ 1 for p in known}
                places[open_[0]] = next(iter(pool - known), None)
        if sorted(p for p in places if p is not None) == [0, 1, 2, 3]:
            found.append((element, int(sign) * _parity(places)))
    return found


# --- which marks mean something, and their canonical form ------------------------------------------------

def _graph(mol: Any) -> tuple[Any, dict[int, int]]:
    """``mol`` without hydrogens and coordinates, and the new number of each of its atoms."""
    plain = Chem.Mol(mol)
    plain.RemoveAllConformers()
    for atom in plain.GetAtoms():
        atom.SetIntProp("_from", atom.GetIdx())
        atom.SetAtomMapNum(0)
    try:
        plain = Chem.RemoveHs(plain)
    except Exception:
        plain = Chem.RemoveHs(plain, sanitize=False)
    return plain, {a.GetIntProp("_from"): a.GetIdx() for a in plain.GetAtoms()}


def _joint_signs(graph: Any, wanted: list[tuple[Element, int]]) -> Optional[list[int]]:
    """The signs of ``wanted`` relative to an order of their ligands that depends on the structure alone.

    None when the sign of one of them does not matter: exchanging two of its ligands gives the same molecule.
    Several elements are taken together because one can depend on the other: neither the allene nor C4 of
    CC=[C@]=C1CC[C@H](C)CC1 is a stereogenic unit without the other.
    """
    work = Chem.RWMol(graph)
    ligands = []
    for element, _ in wanted:
        ligands.append(list(element.ligands))
        for i, anchor in enumerate(element.anchors):
            if element.ligands[i] is None:  # a placeholder that can be labelled like the others
                ligands[-1][i] = work.AddAtom(Chem.Atom(0))
                work.AddBond(anchor, ligands[-1][i], Chem.BondType.SINGLE)
    work.UpdatePropertyCache(strict=False)
    Chem.FastFindRings(work)
    work.SetIntProp("_StereochemDone", 1)
    ranks = list(Chem.CanonicalRankAtoms(work, breakTies=False, includeAtomMaps=False))
    orders = [[order for order in permutations(range(4))
               if [ranks[own[i]] for i in order] == sorted(ranks[i] for i in own)] for own in ligands]
    isotopes = {i: work.GetAtomWithIdx(i).GetIsotope() for own in ligands for i in own}
    best: dict[str, list] = {}
    for turn in permutations(range(len(wanted))):  # which element is called the first
        for choice in product(*orders):
            labels = dict.fromkeys(isotopes, 0)
            for place, k in enumerate(turn):
                for label, i in enumerate(choice[k], 1):
                    labels[ligands[k][i]] += 10 * _LABEL * label * 5 ** place
            for i, label in labels.items():
                work.GetAtomWithIdx(i).SetIsotope(isotopes[i] + label)
            best.setdefault(Chem.MolToSmiles(work), []).append((turn, tuple(map(_parity, choice))))
    alike = set(best[min(best)])

    def canonical(signs) -> tuple[list[int], list[int]]:
        return max(([signs[k] * parities[k] for k in turn], [s * p for s, p in zip(signs, parities)])
                   for turn, parities in alike)

    signs = [sign for _, sign in wanted]
    own = canonical(signs)
    for k in range(len(signs)):
        if canonical([-s if i == k else s for i, s in enumerate(signs)])[0] == own[0]:
            return None
    return own[1]


def canonical_signs(mol: Any) -> dict[int, int]:
    """The handedness of each marked element of ``mol`` that is a stereogenic unit, whatever the atom order.

    Keys are holder atoms (both inner atoms of a chain that has two in the middle).
    """
    wanted = marked(mol)
    if not wanted:
        return {}
    graph, new = _graph(mol)
    flat = Chem.Mol(graph)
    Chem.RemoveStereochemistry(flat)
    signs: dict[int, int] = {}

    def settle(stage: Any, size: int = 1) -> bool:
        """Work out the marks that ``size`` elements of ``stage`` have together, and write them into ``graph``."""
        open_ = [(element, sign) for element, sign in wanted if element.holders[0] not in signs]
        groups = []
        for group in combinations(open_, size):
            own = _joint_signs(stage, [(_renumbered(element, new), sign) for element, sign in group])
            if own:
                groups.append({element.holders: sign for (element, _), sign in zip(group, own)})
        shared = Counter(holders for group in groups for holders in group)
        # Of groups that overlap none comes first; they are settled as one larger group.
        found = {i: sign for group in groups if max(map(shared.get, group)) == 1
                 for holders, sign in group.items() for i in holders}
        for i, sign in found.items():
            _label(graph.GetAtomWithIdx(new[i]), sign)
        signs.update(found)
        return bool(found)

    settle(flat)  # by the constitution alone
    # Then by the configuration of the ligands, and last those that have a meaning only together.
    while len(signs) < sum(len(element.holders) for element, _ in wanted):
        if not any(settle(graph, size) for size in range(1, min(len(wanted), MAX_TOGETHER) + 1)):
            break
    return signs


def _renumbered(element: Element, new: dict[int, int]) -> Element:
    return Element(element.kind, tuple(new[i] for i in element.holders), tuple(new[i] for i in element.anchors),
                   tuple(new.get(i) for i in element.ligands))


def _number(sign: int) -> int:
    return 1 if sign > 0 else 2


def _label(atom: Any, sign: int) -> None:
    atom.SetIsotope(atom.GetIsotope() + _LABEL * _number(sign))


def drop_meaningless(mol: Any) -> None:
    """Remove the marks of ``mol`` that do not tell two molecules apart."""
    signs = canonical_signs(mol)
    for element, _ in marked(mol):
        if element.holders[0] not in signs:
            clear(mol, element)


def is_stereogenic(mol: Any, element: Element) -> bool:
    """Whether exchanging two ligands of ``element`` gives another molecule."""
    trial = Chem.Mol(mol)
    mark(trial, element, 1)
    return element.holders[0] in canonical_signs(trial)


# --- SMILES -----------------------------------------------------------------------------------------------

_TOKEN = re.compile(r"(?P<atom>\[[^\]]*\]|Br|Cl|[BCNOPSFIbcnops*])|(?P<bond><-|->|[-=#$:/\\~])"
                    r"|(?P<ring>%\(\d+\)|%\d\d|\d)|(?P<open>\()|(?P<close>\))|(?P<dot>\.)")


class _Text:
    """Atoms of a SMILES with their neighbours in written order and the / and \\ between them."""

    def __init__(self, smiles: str):
        self.atoms: list[tuple[int, int]] = []         # span of each atom
        self.near: list[list[Optional[int]]] = []      # neighbours in written order; None where a hydrogen counts
        self.slashes: dict[tuple[int, int], str] = {}  # (from, to): the mark read in that direction
        self.gaps: dict[tuple[int, int], int] = {}     # (from, to): where the mark of that bond stands
        self.bonds: list[frozenset[int]] = []          # in the order in which a CXSMILES numbers them
        last, branches, rings, bond = None, [], {}, ""
        for token in _TOKEN.finditer(smiles):
            kind, text = token.lastgroup, token.group()
            if kind == "atom":
                here = len(self.atoms)
                self.atoms.append(token.span())
                self.near.append([None] if last is None else [last, None])
                if last is not None:
                    self.near[last].append(here)
                    self._join(last, here, bond, token.start() - len(bond))
                last, bond = here, ""
            elif kind == "bond":
                bond = text
            elif kind == "ring":
                number = text.strip("%()")
                if number in rings:
                    other, place, sign, start = rings.pop(number)
                    self.near[other][place] = last
                    self.near[last].append(other)
                    if bond in ("/", "\\") and not sign:
                        self._join(last, other, bond, token.start() - len(bond))
                    else:
                        self._join(other, last, sign, start)
                else:
                    rings[number] = (last, len(self.near[last]), bond, token.start() - len(bond))
                    self.near[last].append(None)
                bond = ""
            elif kind == "open":
                branches.append(last)
            elif kind == "close":
                last = branches.pop()
            else:
                last, bond = None, ""

    def _join(self, begin: int, end: int, bond: str, start: int) -> None:
        self.gaps[begin, end] = start
        self.bonds.append(frozenset((begin, end)))
        if bond in ("/", "\\"):
            self.slashes[begin, end] = bond

    def side(self, end: int, ligand: int) -> int:
        """+1 when ``ligand`` is written above ``end``, -1 below, 0 when the bond has no mark."""
        for pair, sign in (((end, ligand), 1), ((ligand, end), -1)):
            if pair in self.slashes:
                return sign if self.slashes[pair] == "/" else -sign
        return 0

    def set_side(self, end: int, ligand: int, side: int) -> None:
        pair, sign = ((end, ligand), 1) if (end, ligand) in self.gaps else ((ligand, end), -1)
        self.slashes[pair] = "/" if side == sign else "\\"

    def listed(self, mol: Any, element: Element, number: dict[int, int]) -> list[tuple[int, Optional[int]]]:
        """``(anchor, ligand)`` pairs of ``element`` in written order; ``number`` maps written atoms to ``mol``."""
        place = {atom: written for written, atom in number.items()}
        holder = next(i for i in element.holders if i in place)
        if element.kind == CENTRE:
            ends = [(holder, -1)]
        else:
            ends = []
            for step in self.near[place[holder]]:
                if step is None:
                    continue
                previous, here = holder, number[step]
                while here not in element.anchors:
                    previous, here = here, next(n.GetIdx() for n in mol.GetAtomWithIdx(here).GetNeighbors()
                                                if n.GetIdx() != previous)
                ends.append((here, previous))
        pairs = []
        for end, chain in ends:
            near = [None if n is None else number.get(n) for n in self.near[place[end]]]
            own = [n for anchor, n in zip(element.anchors, element.ligands) if anchor == end]
            pairs += [(end, n) for n in near if n != chain and (n is not None or None in own)]
        return pairs


def read_marks(mol: Any, smiles: str) -> None:
    """Mark in ``mol`` what ``smiles`` states about these elements; its atoms are those written, in that order."""
    text = _Text(smiles.split()[0])
    number = {i: i for i in range(mol.GetNumAtoms())}
    for index, (start, stop) in enumerate(text.atoms):
        tag = re.search(r"@+", smiles[start:stop])
        if not tag and not cumulated(mol.GetAtomWithIdx(index)):
            continue
        element = element_at(mol, index)
        if element is None or index != element.holders[0]:
            continue
        if element.kind == PLANE:
            sides = [0 if n is None else text.side(end, n) * (-1) ** (place % 2)
                     for place, (end, n) in enumerate(zip(element.anchors, element.ligands))]
            sign = (sides[0] or sides[1]) * (sides[2] or sides[3])
        else:
            listed = text.listed(mol, element, number) if tag else ()
            if len(listed) != 4:
                continue
            sign = (1 if tag.group() == "@" else -1) * _parity(_places(element, listed))
        if sign:
            mark(mol, element, sign)
    drop_meaningless(mol)


def read_axes(mol: Any, smiles: str) -> None:
    """Mark the bridged biaryl axes whose wedges the extension of ``smiles`` gives; atoms as in ``read_marks``."""
    core, _, extension = smiles.partition(" ")
    bonds = _Text(core).bonds
    wedges = {}
    for way, listed in re.findall(r"w([UD]):((?:\d+\.\d+,?)+)", extension):
        for narrow, bond in re.findall(r"(\d+)\.(\d+)", listed):
            ends = bonds[int(bond)] if int(bond) < len(bonds) else ()
            if int(narrow) in ends:
                begin, other = int(narrow), next(iter(ends - {int(narrow)}))
                wedges[begin, other] = 1 if way == "U" else -1
    wedges = {pair: height for pair, height in wedges.items()
              if (axis := element_at(mol, pair[0])) and axis.biaryl and pair in zip(axis.anchors, axis.ligands)}
    if mol.GetNumConformers():
        read_drawn(mol, wedges)
        return
    place = {i: i for i in range(mol.GetNumAtoms())}
    for (narrow, ligand), height in wedges.items():
        axis = element_at(mol, narrow)
        if is_stereogenic(mol, axis):
            mark(mol, axis, height * _wedge_sign(axis, narrow, ligand, place))


def _wedge_sign(axis: Element, narrow: int, ligand: int, place: dict[int, int]) -> int:
    """The handedness of a biaryl ``axis`` that a wedge from ``narrow`` to ``ligand`` states in a CXSMILES without coordinates.

    RDKit takes the ligands of the other end in the order of their numbers and looks from the end written first.
    """
    far = [i for i, a in enumerate(axis.anchors) if a != narrow]
    far.sort(key=lambda i: place[axis.ligands[i]])
    near = axis.ligands.index(ligand)
    other = next(a for a in axis.anchors if a != narrow)
    return _parity((near, near ^ 1, *far)) * (-1 if place[narrow] < place[other] else 1)


def _tie_breaks(mol: Any) -> list[dict[int, int]]:
    """Labels ``{atom: number}`` that each tell apart the equal neighbours that a configuration is written with.

    The / before the ring of 4-methylcyclohexylideneacetic acid is written relative to one of two equal
    ring atoms, so RDKit has two spellings for one molecule. The @ of CC=[C@]=C1CC[C@H](C)CC1 are alike.
    """
    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=False, includeAtomMaps=False))
    pairs = []
    for bond in mol.GetBonds():
        if bond.GetBondType() != _DOUBLE or bond.GetStereo() <= Chem.BondStereo.STEREOANY:
            continue
        for end in (bond.GetBeginAtom(), bond.GetEndAtom()):
            near = [n.GetIdx() for n in end.GetNeighbors() if n.GetIdx() != bond.GetOtherAtomIdx(end.GetIdx())]
            if len(near) == 2 and ranks[near[0]] == ranks[near[1]]:
                pairs.append(near)
    for element, _ in marked(mol):
        for (a, one), (b, other) in combinations(zip(element.anchors, element.ligands), 2):
            if a == b and None not in (one, other) and ranks[one] == ranks[other]:
                pairs.append([one, other])
    return [{atom: 3 + k for k, atom in enumerate(choice)} for choice in product(*pairs[:6])]


def _without_labels(smiles: str) -> str:
    """``smiles`` without the numbers of ``_label`` and ``_tie_breaks`` that no @ has to replace."""
    def plain(token: Any) -> str:
        isotope, symbol, rest = int(token[1]) % _LABEL or "", token[2], token[3]
        if symbol in "Cc" and not isotope and re.fullmatch(r"(H\d*)?", rest):
            return symbol
        return f"[{isotope}{symbol}{rest}]"

    return re.sub(r"\[(\d{4,})([A-Za-z][a-z]?)([^\]]*)\]", plain, smiles)


def write(mol: Any, flags: Optional[int], params: Any = None) -> str:
    """CXSMILES of ``mol`` with these ``CXSmilesFields``, or plain SMILES when None, with its marks added.

    ``params`` are the writer's own parameters, for a caller that has settled the atom order itself.
    """
    signs = canonical_signs(mol)
    if flags is None:  # plain SMILES has no way to write the axis of a biaryl
        signs = {i: sign for i, sign in signs.items() if not element_at(mol, i).biaryl}
    ties = _tie_breaks(mol)
    if not signs and ties == [{}]:
        return _plain(mol, flags, params)
    # The canonical atom order depends on the configuration. Atom properties hold atom numbers, which do not count.
    return min((_spelled(mol, flags, signs, choice, params) for choice in ties),
               key=lambda text: (re.sub(r"atomProp:[^,|]*", "", text), text))


def _plain(mol: Any, flags: Optional[int], params: Any = None) -> str:
    params = Chem.SmilesWriteParams() if params is None else params
    return Chem.MolToSmiles(mol, params) if flags is None else Chem.MolToCXSmiles(mol, params, flags)


def _spelled(mol: Any, flags: Optional[int], signs: dict[int, int], choice: dict[int, int],
             params: Any = None) -> str:
    """The text of ``write`` with one choice between equal neighbours."""
    labelled = Chem.Mol(mol)
    for i, number in {**{i: _number(sign) for i, sign in signs.items()}, **choice}.items():
        atom = labelled.GetAtomWithIdx(i)
        atom.SetIsotope(atom.GetIsotope() + _LABEL * number)
    whole = _plain(labelled, flags, params)
    if not signs:
        return _without_labels(whole)
    smiles, space, extension = whole.partition(" ")
    if flags is None:
        number = dict(enumerate(labelled.GetPropsAsDict(True, True)["_smilesAtomOutputOrder"]))
    else:
        number = dict(enumerate(written_order(
            labelled, lambda m: _plain(m, flags | Chem.CXSmilesFields.CX_ATOM_PROPS, params))))
    place = {atom: written for written, atom in number.items()}
    text = _Text(smiles)
    changes = []
    axes = []
    for element, sign in marked(mol):
        if element.holders[0] not in signs:
            continue
        if element.kind == PLANE:
            _write_sides(text, mol, element, sign, place)
        if element.biaryl:
            narrow = min(element.holders, key=place.get)
            ligand = min((n for a, n in zip(element.anchors, element.ligands) if a == narrow), key=place.get)
            axes.append((place[narrow], text.bonds.index(frozenset((place[narrow], place[ligand]))),
                         sign * _wedge_sign(element, narrow, ligand, place)))
            continue  # its labels go with those of the tied atoms
        for i in element.holders:
            start, stop = text.atoms[place[i]]
            isotope, symbol, rest = re.fullmatch(r"\[(\d+)([A-Z][a-z]?)(.*)\]", smiles[start:stop]).groups()
            isotope = int(isotope) % _LABEL or ""
            if element.kind == PLANE:
                token = symbol if symbol == "C" and not isotope and not rest else f"[{isotope}{symbol}{rest}]"
            else:
                own = sign * _parity(_places(element, text.listed(mol, element, number)))
                token = f"[{isotope}{symbol}{'@' if own > 0 else '@@'}{rest}]"
            changes.append((start, stop, token))
    for pair, slash in text.slashes.items():
        start = text.gaps[pair]
        changes.append((start, start + (smiles[start] in "/\\"), slash))
    for start, stop, token in sorted(changes, reverse=True):
        smiles = smiles[:start] + token + smiles[stop:]
    for way, height in (("wU", 1), ("wD", -1)):
        listed = ",".join(f"{atom}.{bond}" for atom, bond, own in sorted(axes) if own == height)
        if listed:
            extension = f"|{extension.strip('|')}{',' if extension else ''}{way}:{listed}|"
    return _without_labels(f"{smiles} {extension}" if extension else smiles)


def written_order(mol: Any, write_numbered: Any) -> list[int]:
    """Atom indices of ``mol`` in the order of a CXSMILES; ``write_numbered`` writes it with atom properties."""
    copy = Chem.Mol(mol)
    for atom in copy.GetAtoms():
        atom.SetProp("place", str(atom.GetIdx()))
    found = re.findall(r"(\d+)\.place\.(\d+)", write_numbered(copy))
    return [atom for _, atom in sorted((int(a), int(b)) for a, b in found)]


def _write_sides(text: _Text, mol: Any, element: Element, sign: int, place: dict[int, int]) -> None:
    """Set the / and \\ at both ends of an odd chain."""
    chosen = []
    for first in (0, 2):
        end = place[element.anchors[first]]
        options = [(end, place[n], (-1) ** k) for k, n in enumerate(element.ligands[first:first + 2]) if n is not None]
        # A mark that already belongs to a neighbouring double bond is used; else the bond written first gets one.
        chosen.append(min(options, key=lambda o: (not text.side(*o[:2]), min(o[:2]), max(o[:2]))))
    chosen.sort(key=lambda o: (min(o[:2]), max(o[:2])))
    (end_a, near_a, way_a), (end_b, near_b, way_b) = chosen
    if not text.side(end_a, near_a) and not text.side(end_b, near_b):
        text.set_side(end_a, near_a, 1 if (end_a, near_a) in text.gaps else -1)
    side_a, side_b = text.side(end_a, near_a), text.side(end_b, near_b)
    if not side_a:
        text.set_side(end_a, near_a, sign * way_a * way_b * side_b)
    elif not side_b:
        text.set_side(end_b, near_b, sign * way_a * way_b * side_a)
    elif side_a * way_a * side_b * way_b != sign:
        # Both belong to neighbouring double bonds: turn all marks of one of the two conjugated parts.
        atom = {written: i for i, written in place.items()}
        seen, queue = {end_b}, [end_b]
        while queue:
            here = queue.pop()
            joined = [b.GetOtherAtomIdx(atom[here]) for b in mol.GetAtomWithIdx(atom[here]).GetBonds()
                      if b.GetStereo() != Chem.BondStereo.STEREONONE and b.GetBondType() == _DOUBLE]
            joined = [place[i] for i in joined]
            joined += [b if a == here else a for a, b in text.slashes if here in (a, b)]
            queue += [i for i in joined if i not in seen]
            seen.update(joined)
        for a, b in text.slashes:
            if a in seen and b in seen:
                text.slashes[a, b] = "\\" if text.slashes[a, b] == "/" else "/"


# --- drawings ----------------------------------------------------------------------------------------------

def _points(mol: Any, element: Element, heights: dict[int, float]) -> np.ndarray:
    """The four ligands in space, in bond lengths: the drawn plane and ``heights`` above it (by ligand)."""
    xy = np.array(mol.GetConformer().GetPositions())[:, :2]
    lengths = [np.linalg.norm(xy[a] - xy[n]) for a, n in zip(element.anchors, element.ligands) if n is not None]
    xy = xy / max(float(np.median(lengths)), 1e-9)
    points = []
    for anchor, ligand in zip(element.anchors, element.ligands):
        others = [n for n, a in zip(element.ligands, element.anchors) if n is not None and a == anchor and n != ligand]
        ways = [xy[n.GetIdx()] - xy[anchor] for n in mol.GetAtomWithIdx(anchor).GetNeighbors()]
        ways = [w / max(float(np.linalg.norm(w)), 1e-9) for w in ways]
        way = -np.sum(ways, axis=0) if ligand is None else xy[ligand] - xy[anchor]
        way = way / max(float(np.linalg.norm(way)), 1e-9)
        height = heights.get(ligand, 0.0)
        if not height:  # opposite to its partner at the same end of a chain
            above = sum(heights.get(n, 0.0) for n in others)
            height = -above if element.kind == AXIS or ligand is None else 0.0
        points.append((*(xy[anchor] + way), height))
    return np.array(points)


def drawn_sign(mol: Any, element: Element, heights: dict[int, float]) -> int:
    """The handedness that the coordinates of ``mol`` show, with ``heights`` +1 on a wedge and -1 on a hash; 0 for none."""
    points = _points(mol, element, heights)
    if element.kind == PLANE:
        xy = np.array(mol.GetConformer().GetPositions())[:, :2]
        a, b = xy[element.anchors[0]], xy[element.anchors[2]]
        along = (b - a) / max(float(np.linalg.norm(b - a)), 1e-9)

        def side(i: int, base: np.ndarray) -> float:
            way = points[i][:2] - base / _scale(xy, element)
            return along[0] * way[1] - along[1] * way[0]

        value = side(0, a) * side(2, b)
        return 0 if abs(value) < 0.02 else int(np.sign(value))
    value = float(np.linalg.det(points[1:] - points[0]))
    return 0 if abs(value) < 0.05 else int(-np.sign(value))


def _scale(xy: np.ndarray, element: Element) -> float:
    lengths = [np.linalg.norm(xy[a] - xy[n]) for a, n in zip(element.anchors, element.ligands) if n is not None]
    return max(float(np.median(lengths)), 1e-9)


def read_drawn(mol: Any, wedges: dict[tuple[int, int], int], undefined: Any = ()) -> None:
    """Mark the elements that a drawing shows.

    ``wedges`` maps (atom at the narrow end, other atom) to +1 or -1; ``undefined`` holds the bonds of
    ``mol`` drawn as of either geometry.
    """
    seen: set[int] = set()
    narrow = {begin for begin, _ in wedges}
    for atom in mol.GetAtoms():
        if not (cumulated(atom) or atom.GetIdx() in narrow) or atom.GetIdx() in seen:
            continue
        element = element_at(mol, atom.GetIdx())
        if element is None:
            continue
        seen.update(element.holders)
        heights = {n: wedges[a, n] for a, n in zip(element.anchors, element.ligands) if (a, n) in wedges}
        if element.kind == PLANE:
            chain = {i for i in range(mol.GetNumAtoms()) if cumulated(mol.GetAtomWithIdx(i))}
            if any({b.GetBeginAtomIdx(), b.GetEndAtomIdx()} & chain and b.GetIdx() in undefined for b in mol.GetBonds()):
                continue
        elif not heights:
            continue
        sign = drawn_sign(mol, element, heights)
        if sign:
            mark(mol, element, sign)
    drop_meaningless(mol)


def model_sign(mol: Any, element: Element) -> int:
    """The handedness of ``element`` in the 3D coordinates of ``mol``; 0 when they do not show it."""
    xyz = np.array(mol.GetConformer().GetPositions())
    points = []
    for anchor, ligand in zip(element.anchors, element.ligands):
        ways = [xyz[n.GetIdx()] - xyz[anchor] for n in mol.GetAtomWithIdx(anchor).GetNeighbors()]
        points.append(xyz[anchor] - np.sum(ways, axis=0) if ligand is None else xyz[ligand])
    points = np.array(points)
    if element.kind == PLANE:
        first, last = xyz[element.anchors[0]], xyz[element.anchors[2]]
        along = (last - first) / max(float(np.linalg.norm(last - first)), 1e-9)
        a, b = points[0] - first, points[2] - last
        value = float((a - (a @ along) * along) @ (b - (b @ along) * along))
    else:
        value = -float(np.linalg.det(points[1:] - points[0]))
    return 0 if abs(value) < 0.2 else int(np.sign(value))


def shown_by_model(mol: Any) -> bool:
    """Whether the 3D coordinates of ``mol`` have the configuration of each of its marked elements."""
    return all(model_sign(mol, element) == sign for element, sign in marked(mol))


def read_model(mol: Any) -> None:
    """Mark the cumulated chains and spiro atoms of ``mol`` as its 3D coordinates show them."""
    for atom in mol.GetAtoms():
        spiro = atom.GetDegree() == 4 and all(b.IsInRing() for b in atom.GetBonds())
        element = element_at(mol, atom.GetIdx()) if spiro or cumulated(atom) else None
        if element is None or element.holders[0] != atom.GetIdx():
            continue
        sign = model_sign(mol, element)
        if sign:
            mark(mol, element, sign)
    drop_meaningless(mol)


def turn_chains(mol: Any) -> None:
    """Mirror the groups at one end of each odd chain that its 2D coordinates show with the other geometry."""
    from rdkit.Geometry import Point3D

    for element, sign in marked(mol):
        if element.kind != PLANE or drawn_sign(mol, element, {}) == sign:
            continue
        conf = mol.GetConformer()
        for end, other, first in ((element.anchors[2], element.anchors[0], 2), (element.anchors[0], element.anchors[2], 0)):
            group = {i for i in element.ligands[first:first + 2] if i is not None}
            queue = list(group)
            while queue:
                near = {n.GetIdx() for n in mol.GetAtomWithIdx(queue.pop()).GetNeighbors()} - group - {end}
                group |= near
                queue += near
            if other in group:
                break  # the chain is part of a ring
            if first == 2 and len(group) > mol.GetNumAtoms() / 2:
                continue
            a, b = (np.array(conf.GetAtomPosition(i))[:2] for i in (other, end))
            along = (b - a) / max(float(np.linalg.norm(b - a)), 1e-9)
            for i in group:
                way = np.array(conf.GetAtomPosition(i))[:2] - b
                x, y = b + 2 * float(way @ along) * along - way
                conf.SetAtomPosition(i, Point3D(float(x), float(y), 0.0))
            break


def _kekule(mol: Any) -> Any:
    copy = Chem.Mol(mol)
    Chem.KekulizeIfPossible(copy)
    return copy


def wedges_for(mol: Any, taken: Any = ()) -> dict[int, tuple[int, int]]:
    """``{bond: (atom at the narrow end, +1 wedge or -1 hash)}`` that show the marked elements of ``mol``.

    An axis gets both bonds at one end, a spiro atom both bonds of one ring. ``taken`` are bonds
    that already are wedges of another centre.
    """
    found: dict[int, tuple[int, int]] = {}
    single = {b.GetIdx() for b in _kekule(mol).GetBonds() if b.GetBondType() == Chem.BondType.SINGLE}
    rings = [set(ring) for ring in mol.GetRingInfo().AtomRings()]
    for element, sign in marked(mol):
        if element.kind == PLANE:
            continue
        real = [i for i, n in enumerate(element.ligands) if n is not None]
        options = []
        for pair in permutations(real, 2):
            first, second = (element.ligands[i] for i in pair)
            anchor = element.anchors[pair[0]]
            if anchor != element.anchors[pair[1]]:
                continue
            shared = [len(ring) for ring in rings if {anchor, first, second} <= ring]
            options.append(((0, min(shared, default=99)) if element.kind == CENTRE else (0, 0), {first: 1.0, second: -1.0}))
        for i in real:
            partner = [n for n, a in zip(element.ligands, element.anchors) if a == element.anchors[i]]
            if None in partner or element.biaryl:
                options += [((0 if element.kind == CENTRE else 1, 0), {element.ligands[i]: h}) for h in (1.0, -1.0)]
        best = None
        for number, (rank, heights) in enumerate(options):
            anchor = {n: a for a, n in zip(element.anchors, element.ligands)}
            bonds = {mol.GetBondBetweenAtoms(anchor[n], n): (anchor[n], int(h), n) for n, h in heights.items()}
            if any(b.GetIdx() not in single or b.GetIdx() in taken or b.GetIdx() in found for b in bonds):
                continue
            if drawn_sign(mol, element, heights) != sign:
                continue
            shared = sum(mol.GetAtomWithIdx(n).GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED for n in heights)
            size = sum(b.IsInRing() for b in bonds) if element.kind == AXIS or None in element.ligands else 0
            score = (rank[0], shared, size, rank[1], number)
            if best is None or score < best[0]:
                best = (score, {b.GetIdx(): (a, h) for b, (a, h, _) in bonds.items()})
        if best is not None:
            found.update(best[1])
    return found


def carry(source: Any, product: Any, new: dict[int, int]) -> None:
    """Mark ``product`` like ``source``; ``new`` maps the atoms they share.

    A ligand that was replaced hands its place to the one that took it.
    """
    for element, sign in marked(source):
        if not all(i in new for i in (*element.holders, *element.anchors)):
            continue
        target = element_at(product, new[element.holders[0]])
        if target is None or target.kind != element.kind:
            continue
        old = {(new[a], new.get(n)): place for place, (a, n) in enumerate(zip(element.anchors, element.ligands))
               if n is None or n in new}
        places = [old.get((a, n)) for a, n in zip(target.anchors, target.ligands)]
        groups = (range(4),) if element.kind == CENTRE else (range(2), range(2, 4))
        for group in groups:
            open_ = [i for i in group if places[i] is None]
            own = [p for p, a in enumerate(element.anchors) if new[a] == target.anchors[group[0]]]
            left = [p for p in own if p not in places]
            if len(open_) == len(left) == 1:
                places[open_[0]] = left[0]
        if None not in places:
            mark(product, target, sign * _parity(places))


# --- descriptors ---------------------------------------------------------------------------------------------

def _cip_first(mol: Any, anchor: int, first: int, second: int) -> Optional[int]:
    """Which of two ligands of ``anchor`` ranks higher by the CIP rules; None when they do not differ."""
    from rdkit.Chem import rdCIPLabeler

    work = Chem.RWMol(mol)
    for neighbour in [n.GetIdx() for n in work.GetAtomWithIdx(anchor).GetNeighbors()]:
        if neighbour not in (first, second):
            work.RemoveBond(anchor, neighbour)
    # Between a highest ligand (At) and a lowest one (no atom) the label says which of the two comes first.
    top, low = work.AddAtom(Chem.Atom(85)), work.AddAtom(Chem.Atom(0))
    centre = work.GetAtomWithIdx(anchor)
    centre.SetNoImplicit(True)
    centre.SetNumExplicitHs(0)
    for n in (top, low):
        work.AddBond(anchor, n, Chem.BondType.SINGLE)
    work.UpdatePropertyCache(strict=False)
    order = [b.GetOtherAtomIdx(anchor) for b in centre.GetBonds()]
    centre.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CCW)  # @ for the order of its bonds
    with rdBase.BlockLogs():  # an aromatic ring that was cut has no Kekule form, which is of no concern here
        rdCIPLabeler.AssignCIPLabels(work, [anchor], [])
    if not centre.HasProp("_CIPCode"):
        return None
    # R: top, high, second, low run clockwise, which is @@ for that order.
    clockwise = _parity([order.index(n) for n in (top, first, second, low)]) < 0
    return first if clockwise == (centre.GetProp("_CIPCode") in "Rr") else second


def descriptors(mol: Any) -> list[tuple[Element, Optional[str]]]:
    """The marked elements of ``mol`` and their descriptors: R or S, and E or Z for an odd chain.

    An axis is seen along its length, and of a spiro atom with equal rings the ring that is looked at first
    does not matter: the higher ligand of each pair is what counts (IUPAC 2013, P-92.1.2.1 and P-93.5.3).
    """
    found = []
    whole = Chem.AddHs(mol)
    for element, sign in marked(mol):
        if element.kind == CENTRE:
            found.append((element, _centre_descriptor(whole, element, sign)))
            continue
        order = []
        for first in (0, 2):
            a, b = element.ligands[first:first + 2]
            high = b if a is None else a if b is None else _cip_first(whole, element.anchors[first], a, b)
            if high is None:
                break
            order += [first, first + 1] if high == a else [first + 1, first]
        if len(order) < 4:
            found.append((element, None))
            continue
        found.append((element, ("ZE" if element.kind == PLANE else "SR")[sign * _parity(order) < 0]))
    return found


def _centre_descriptor(mol: Any, element: Element, sign: int) -> Optional[str]:
    """R or S of a tetrahedral atom whose ligands are equal in pairs.

    One ligand is made heavier, which only decides between equal ones. Naming either ring of a spiro atom first
    gives the same letter; where the choice matters, as at C4 of CC=[C@]=C1CC[C@H](C)CC1, there is no descriptor.
    """
    from rdkit.Chem import rdCIPLabeler

    found = set()
    for i in element.ligands:
        if i is None:
            continue
        work = Chem.Mol(mol)
        centre, ligand = work.GetAtomWithIdx(element.holders[0]), work.GetAtomWithIdx(i)
        ligand.SetIsotope((ligand.GetIsotope() or round(ligand.GetMass())) + 1)
        centre.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CCW if sign > 0 else Chem.ChiralType.CHI_TETRAHEDRAL_CW)
        rdCIPLabeler.AssignCIPLabels(work, [centre.GetIdx()], [])
        found.add(centre.GetProp("_CIPCode") if centre.HasProp("_CIPCode") else None)
    return found.pop() if len(found) == 1 else None
