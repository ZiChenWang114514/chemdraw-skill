"""Isomers of metal complexes: which there are, what they are called, and which one a drawing shows.

An isomer is an *order*: the donor atoms listed by the sites of an ideal polyhedron (``SITES``). The stereo tag
of a SMILES (``@SP``, ``@TB``, ``@OH``) and RDKit's tag on the metal atom say the same thing, and the tag is
where a molecule carries its isomer until it is drawn. Bond styles are found from the final coordinates, and a
drawing is read the other way: a plain bond lies in the plane of the paper, a wedge comes out of it and a hashed
bond goes behind it, so each donor gets a direction in space and the best fitting order is the isomer shown.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from itertools import combinations, permutations, product
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

import numpy as np
from rdkit import Chem

from ..chemistry_semantics import (
    METAL_SHAPES, is_metal, metal_labels_spelled_out, overfull_donor, read_fragment_element,
    without_centre_bonds)
from .sandwich_layout import branch_atoms

Order = Tuple[int, ...]

_C, _S = math.sqrt(0.5), math.sqrt(0.75)
# Ideal directions of the sites: x to the right, y up, z towards the reader. In OH and SP a site and the one
# half the list further on are trans.
SITES: Dict[str, Tuple[Tuple[float, float, float], ...]] = {
    "SP": ((_C, _C, 0), (-_C, _C, 0), (-_C, -_C, 0), (_C, -_C, 0)),
    "TB": ((0, 1, 0), (0, -1, 0), (1, 0, 0), (-0.5, 0, _S), (-0.5, 0, -_S)),
    "OH": ((0, 1, 0), (_C, 0, -_C), (_C, 0, _C), (0, -1, 0), (-_C, 0, _C), (-_C, 0, -_C)),
}
_SHAPE_OF = {4: "SP", 5: "TB", 6: "OH"}
# How the sites are drawn: 0 in the plane, 1 wedged, -1 hashed. Turned any way, these are the usual pictures.
_VIEWS = {"SP": ((0, 0, 0, 0),), "TB": ((0, 0, 0, 1, -1), (1, -1, 0, 0, 0)),
          "OH": ((0, -1, 1, 0, 1, -1), (1, 0, 0, -1, 0, 0))}
DEPTH = math.radians(45)  # how far a wedged or hashed bond leaves the plane when a drawing is read
FIT = 0.75    # a drawing whose bonds agree less than this with every order is not read
MARGIN = 0.04  # orders that fit nearly as well as the best are not told apart
UPRIGHT = 0.1  # what the usual way to look at a polyhedron is worth in fit
CHELATE_RING = 7  # two donors closed into a ring up to this size stand cis
# Metals whose four-coordinate complexes are usually square planar.
SQUARE_PLANAR = {28, 45, 46, 77, 78, 79}
WORDS = ("cis", "trans", "fac", "mer")
SCREWS = {"delta": "\u0394", "lambda": "\u039b"}


# Stereo tags -----------------------------------------------------------------------------------------------

def _tag_table() -> Dict[str, Dict[int, Tuple[int, ...]]]:
    """Shape -> tag number -> the site of each neighbour, in the order of the neighbours (OpenSMILES)."""
    out: Dict[str, Dict[int, Tuple[int, ...]]] = {
        "SP": {1: (0, 1, 2, 3), 2: (0, 2, 1, 3), 3: (0, 1, 3, 2)}, "TB": {}, "OH": {}}
    # The neighbours at the two ends of the axis; seen from the first, the others go round
    # anticlockwise for the first number and clockwise for the second.
    axes = (((0, 4), 1, 2), ((0, 3), 3, 4), ((0, 2), 5, 6), ((0, 1), 7, 8), ((1, 4), 9, 11), ((1, 3), 10, 12),
            ((1, 2), 13, 14), ((2, 4), 15, 20), ((2, 3), 16, 19), ((3, 4), 17, 18))
    for ends, anticlockwise, clockwise in axes:
        rest = [k for k in range(5) if k not in ends]
        for number, ring in ((anticlockwise, (2, 4, 3)), (clockwise, (2, 3, 4))):
            site = dict(zip((*ends, *rest), (0, 1, *ring)))
            out["TB"][number] = tuple(site[k] for k in range(5))
    # The axis runs from the first neighbour to another; the rest go round in the shape of a U, a Z or a 4.
    numbers = {5: ((1, 2), (4, 14), (10, 8)), 4: ((3, 16), (5, 15), (11, 9)), 3: ((6, 18), (7, 17), (13, 12)),
               2: ((19, 24), (20, 23), (22, 21)), 1: ((25, 30), (26, 29), (28, 27))}
    for far, shapes in numbers.items():
        a, b, c, d = (k for k in range(1, 6) if k != far)
        for ring, pair in zip(((a, b, c, d), (a, b, d, c), (a, d, b, c)), shapes):
            for number, places in zip(pair, ((1, 5, 4, 2), (1, 2, 4, 5))):
                site = dict(zip((0, far, *ring), (0, 3, *places)))
                out["OH"][number] = tuple(site[k] for k in range(6))
    return out


TAGS = _tag_table()


@lru_cache(maxsize=None)
def _rotations(shape: str) -> Tuple[Tuple[int, ...], ...]:
    """The rotations of the polyhedron, as permutations of its sites."""
    at = np.array(SITES[shape])
    dots, out = at @ at.T, []
    for perm in permutations(range(len(at))):
        moved = at[list(perm)]
        if np.allclose(moved @ moved.T, dots) and (
                shape == "SP" or np.linalg.det(np.linalg.pinv(at) @ moved) > 0):
            out.append(perm)
    return tuple(out)


def _canonical(shape: str, order: Sequence[int]) -> Order:
    """The same order for every way the polyhedron can be turned."""
    return min(tuple(order[k] for k in turn) for turn in _rotations(shape))


def mirrored(shape: str, order: Sequence[int]) -> Order:
    if shape == "SP":
        return tuple(order)
    k = 3 if shape == "OH" else 1  # exchange the two ends of the upright axis
    out = list(order)
    out[0], out[k] = out[k], out[0]
    return tuple(out)


def shape_of(atom: Any) -> Optional[str]:
    """The shape of the metal's stereo tag, or None."""
    return METAL_SHAPES.get(atom.GetChiralTag())


def _neighbours(atom: Any) -> List[int]:
    return [b.GetOtherAtomIdx(atom.GetIdx()) for b in atom.GetBonds()]


def tagged_order(atom: Any) -> Optional[Order]:
    """The isomer that the metal's stereo tag names, or None. ValueError when the tag does not fit the atom."""
    shape = shape_of(atom)
    if shape is None:
        return None
    number = atom.GetIntProp("_chiralPermutation") if atom.HasProp("_chiralPermutation") else 0
    donors = _neighbours(atom)
    if number not in TAGS[shape] or len(donors) != len(SITES[shape]):
        raise ValueError(f"the stereo tag @{shape}{number or ''} of {atom.GetSymbol()} needs a metal with "
                         f"{len(SITES[shape])} ligand atoms (this one has {len(donors)}) and a number from 1 to "
                         f"{len(TAGS[shape])}")
    order = [0] * len(donors)
    for donor, site in zip(donors, TAGS[shape][number]):
        order[site] = donor
    return tuple(order)


def set_tag(atom: Any, order: Sequence[int]) -> None:
    """Give the metal the stereo tag of ``order``."""
    shape, donors = _SHAPE_OF[len(order)], _neighbours(atom)
    wanted = _canonical(shape, order)
    for number, sites in TAGS[shape].items():
        found = [0] * len(donors)
        for donor, site in zip(donors, sites):
            found[site] = donor
        if _canonical(shape, found) == wanted:
            atom.SetChiralTag(next(tag for tag, name in METAL_SHAPES.items() if name == shape))
            atom.SetIntProp("_chiralPermutation", number)
            return
    raise ValueError("the order does not hold the donors of the metal")


def with_hydrides(mol: Any) -> Any:
    """``mol`` with the hydrogens of a six-coordinate, square-planar or tagged metal as atoms (added at the end)."""
    wanted = []
    for atom in mol.GetAtoms():
        hydrides = atom.GetTotalNumHs() if is_metal(atom) and atom.GetDegree() > 1 else 0
        size = atom.GetDegree() + hydrides
        if hydrides and (size == 6 or size == 4 and atom.GetAtomicNum() in SQUARE_PLANAR
                         or shape_of(atom) and size == len(SITES[shape_of(atom)])):
            wanted.append(atom.GetIdx())
    # RDKit counts a hydrogen written in the brackets as the last neighbour, where the new atom goes.
    return Chem.AddHs(mol, onlyOnAtoms=wanted) if wanted else mol


def _without_bond_orders(mol: Any) -> Any:
    """A copy in which the two oxygens of an acetylacetonate or a carboxylate are alike, as they are in the complex.

    Bond orders and charges are dropped, hydrogen counts and the stereocentres of the ligands stay.
    """
    out = Chem.Mol(mol)
    for atom in out.GetAtoms():
        hydrogens = atom.GetTotalNumHs()
        atom.SetAtomMapNum(0)
        atom.SetNoImplicit(True)
        atom.SetNumExplicitHs(hydrogens)
        atom.SetFormalCharge(0)
        atom.SetIsAromatic(False)
        if atom.GetChiralTag() in METAL_SHAPES:
            atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    for bond in out.GetBonds():
        bond.SetStereo(Chem.BondStereo.STEREONONE)
        bond.SetBondDir(Chem.BondDir.NONE)
        bond.SetIsAromatic(False)
        bond.SetBondType(Chem.BondType.SINGLE)
    return out


# Isomers of one metal ----------------------------------------------------------------------------------------

class Sphere:
    """The donors of one metal, and which of their orders are the same isomer."""

    def __init__(self, mol: Any, metal: int):
        self.mol, self.metal = mol, metal
        atom = mol.GetAtomWithIdx(metal)
        self.donors = [n.GetIdx() for n in atom.GetNeighbors()]
        self.shape = shape_of(atom) or _SHAPE_OF[len(self.donors)]
        self.symbol = atom.GetSymbol()
        self._bare = _without_bond_orders(mol)
        ranks = list(Chem.CanonicalRankAtoms(self._bare, breakTies=False, includeChirality=False))
        self.classes = {d: ranks[d] for d in self.donors}
        self.ligands: List[List[int]] = []
        for donor in self.donors:
            if not any(donor in ligand for ligand in self.ligands):
                atoms = set(branch_atoms(mol, donor, metal))
                self.ligands.append([d for d in self.donors if d in atoms])
        self.chelated = {frozenset(pair) for ligand in self.ligands for pair in combinations(ligand, 2)
                         if self._ring_size(*pair) <= CHELATE_RING or len(ligand) == 2}
        self.spanning = {frozenset(pair) for ligand in self.ligands for pair in self._flat_ends(ligand)}
        self._forms = [self._form(ligand) for ligand in self.ligands]
        self._keys: Dict[Order, tuple] = {}

    @property
    def square_planar(self) -> bool:
        return self.shape == "SP" and self.mol.GetAtomWithIdx(self.metal).GetAtomicNum() in SQUARE_PLANAR

    def _ring_size(self, a: int, b: int) -> int:
        """Atoms in the ring that the metal closes over two donors of one ligand."""
        seen, edge, steps = {a, self.metal}, [a], 1
        while b not in edge:
            edge = [n.GetIdx() for i in edge for n in self.mol.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() not in seen]
            seen.update(edge)
            steps += 1
        return steps + 1

    def _flat_ends(self, ligand: List[int]) -> List[Tuple[int, int]]:
        """The outer donors of a flat tridentate ligand (terpyridine), which can only stand trans."""
        for middle in ligand if len(ligand) == 3 else ():
            atom, ends = self.mol.GetAtomWithIdx(middle), [d for d in ligand if d != middle]
            if (all(frozenset((middle, end)) in self.chelated for end in ends) and frozenset(ends) not in self.chelated
                    and (atom.GetIsAromatic() or any(b.GetBondTypeAsDouble() == 2 for b in atom.GetBonds()))):
                return [tuple(ends)]
        return []

    def _form(self, ligand: List[int]) -> Tuple[str, List[Tuple[int, ...]]]:
        """A SMILES of the ligand with its donors numbered, and every numbering that gives this SMILES."""
        copy = Chem.Mol(self._bare)
        atoms = [self.metal, *branch_atoms(copy, ligand[0], self.metal)]
        ranks = list(Chem.CanonicalRankAtoms(copy, breakTies=False, includeChirality=True))
        lowest = sorted(ranks[d] for d in ligand)
        found: Dict[str, List[Tuple[int, ...]]] = {}
        for numbering in permutations(ligand):
            if [ranks[d] for d in numbering] != lowest:
                continue
            for k, donor in enumerate(numbering, 1):
                copy.GetAtomWithIdx(donor).SetIsotope(1000 * k + self.mol.GetAtomWithIdx(donor).GetIsotope())
            found.setdefault(Chem.MolFragmentToSmiles(copy, atoms), []).append(numbering)
        smiles = min(found)
        return smiles, found[smiles]

    def key(self, order: Sequence[int]) -> tuple:
        """Equal for two orders, also of two molecules, exactly when they are the same isomer."""
        order = _canonical(self.shape, order)
        if order not in self._keys:
            best = None
            for turn in _rotations(self.shape):
                site = {order[k]: place for place, k in enumerate(turn)}
                key = tuple(sorted((smiles, min(tuple(site[d] for d in numbering) for numbering in numberings))
                                   for smiles, numberings in self._forms))
                best = key if best is None or key < best else best
            self._keys[order] = best
        return self._keys[order]

    def shape_key(self, order: Sequence[int]) -> tuple:
        """:meth:`key` without the difference between two mirror images."""
        return min(self.key(order), self.key(mirrored(self.shape, order)))

    def trans(self, order: Sequence[int], a: int, b: int) -> bool:
        at = SITES[self.shape]
        return sum(p * q for p, q in zip(at[order.index(a)], at[order.index(b)])) < -0.9

    def orders(self) -> Iterator[Order]:
        """Every order that the chelates allow."""
        close, apart = ([tuple(sorted(pair)) for pair in pairs] for pairs in (self.chelated, self.spanning))
        for order in permutations(self.donors):
            if not any(self.trans(order, *pair) for pair in close) and all(self.trans(order, *pair) for pair in apart):
                yield order

    # Names ---------------------------------------------------------------------------------------------------

    def _telling(self) -> List[List[int]]:
        """The three donors that fac and mer speak about and the two that cis and trans do, as far as there are any.

        The three are like donors, or else those of a tridentate ligand (of the first of two alike ones).
        """
        counts = Counter(self.classes.values())
        alike = {n: [[d for d, c in self.classes.items() if c == kind] for kind in sorted(counts) if counts[kind] == n]
                 for n in (1, 2, 3, 4)}
        if self.shape == "TB":
            return []
        three = [ligand for ligand in self.ligands if len(ligand) == 3]
        same = len({smiles for ligand, (smiles, _) in zip(self.ligands, self._forms) if len(ligand) == 3}) == 1
        found = (alike[3][:1] or (three[:1] if same else [])) if self.shape == "OH" else []
        if self.shape == "SP" or alike[4]:
            pairs = alike[2] or ([sum(alike[1], [])] if len(alike[1]) == 2 else [])
        else:  # the words are clear only for a single pair on two ligands, or the two beside a tetradentate one
            pairs = [list(pair) for pair in self._free_pairs()]
            pairs = pairs if len(pairs) == 1 else [
                [d for d in self.donors if d not in ligand] for ligand in self.ligands if len(ligand) == 4]
        return found + pairs[:1]

    def _free_pairs(self) -> List[Tuple[int, int]]:
        """The pairs of like donors on two ligands."""
        counts = Counter(self.classes.values())
        return [(a, b) for a, b in combinations(self.donors, 2) if self.classes[a] == self.classes[b]
                and counts[self.classes[a]] == 2 and not any({a, b} <= set(ligand) for ligand in self.ligands)]

    def words(self, order: Sequence[int]) -> Tuple[str, ...]:
        """What fac or mer and cis or trans say of this order; empty when these words do not apply."""
        return tuple({2: ("cis", "trans"), 3: ("fac", "mer")}[len(donors)][
            any(self.trans(order, a, b) for a, b in combinations(donors, 2))] for donors in self._telling())

    def element(self, donor: int) -> str:
        return self.mol.GetAtomWithIdx(donor).GetSymbol()

    def screw(self, order: Sequence[int]) -> Optional[str]:
        """delta or lambda of a complex with chelate rings, or None.

        Two rings that share no donor are two skew lines (from donor to donor), and the sense of their screw is
        the descriptor. Where a ligand has more than two donors the pairs of rings may differ; most of them decide.
        """
        if self.shape != "OH":
            return None
        at = {d: np.array(SITES["OH"][k]) for k, d in enumerate(order)}
        balance = 0
        for (a, b), (c, d) in combinations([tuple(sorted(pair)) for pair in self.chelated], 2):
            if {a, b} & {c, d}:
                continue
            first, second = at[b] - at[a], at[d] - at[c]
            if first @ second < 0:
                second = -second
            sense = float(((at[c] + at[d]) - (at[a] + at[b])) @ np.cross(first, second))
            balance += (sense > 1e-6) - (sense < -1e-6)
        return None if not balance else "lambda" if balance > 0 else "delta"

    def _kinds(self) -> Dict[int, str]:
        """Donor class -> its element, with the ligand's formula where two kinds of donor share the element."""
        symbol = {c: self.element(d) for d, c in self.classes.items()}
        shared = Counter(symbol.values())
        out = {}
        for donor, c in self.classes.items():
            out[c] = symbol[c]
            if shared[symbol[c]] > 1:
                atoms = [self.mol.GetAtomWithIdx(i) for i in branch_atoms(self.mol, donor, self.metal)]
                count = Counter(a.GetSymbol() for a in atoms)
                count["H"] += sum(a.GetTotalNumHs() for a in atoms)
                formula = "".join(f"{s}{count[s] if count[s] > 1 else ''}"
                                  for s in sorted(count, key=lambda s: ((s != "C") + (s not in "CH"), s)) if count[s])
                out[c] += f" ({formula})"
        return out

    def trans_kinds(self, order: Sequence[int]) -> Tuple[Tuple[int, int], ...]:
        """The kinds of donor that stand trans to each other."""
        return tuple(sorted(tuple(sorted((self.classes[a], self.classes[b])))
                            for a, b in combinations(self.donors, 2) if self.trans(order, a, b)))

    def described(self, order: Sequence[int]) -> str:
        """Which donors are trans to each other, for the isomers that have no short name."""
        names = self._kinds()
        return ", ".join(f"{names[a]} trans to {names[b]}" for a, b in self.trans_kinds(order))

    def name(self, order: Sequence[int]) -> Optional[str]:
        """The shortest ``geometry`` that asks for this isomer, mirror images set aside; None when there is none."""
        said = [self.words(o) for o in self.orders()]
        # A word that every isomer has says nothing.
        terms = [word for k, word in enumerate(self.words(order)) if len({words[k] for words in said}) > 1]
        pairs = sorted({"{}-{e},{e}".format("trans" if self.trans(order, *pair) else "cis", e=self.element(pair[0]))
                        for pair in self._free_pairs()}, key=lambda text: (text[0] != "t", text))
        for k in range(len(pairs) + 1):
            text = " ".join(terms + pairs[:k])
            if text and len({self.shape_key(o) for o in self.orders() if Request.of(text).fits(self, o)}) == 1:
                return text
        return None


# What a brief asks for ---------------------------------------------------------------------------------------

_PAIR = re.compile(r"(?:(cis|trans)-([A-Z][a-z]?),([A-Z][a-z]?)|([A-Z][a-z]?),([A-Z][a-z]?)-(cis|trans))$")
GEOMETRY_HELP = ("one or more of cis, trans, fac, mer, delta, lambda, rac, and trans-N,N or cis-C,C for the donors of "
                 "these elements, separated by spaces")


class Request(NamedTuple):
    """A ``geometry`` read into its terms."""
    text: str
    words: Tuple[str, ...]
    pairs: Tuple[Tuple[str, str, str], ...]  # cis or trans, and two elements
    screw: Optional[str]
    racemic: bool

    @classmethod
    def of(cls, text: Any) -> "Request":
        """ValueError when ``text`` is not a geometry."""
        words, pairs, screws, racemic = [], [], [], False
        plain = str(text)
        for name, sign in SCREWS.items():
            plain = plain.replace(sign, name)
        for screw in SCREWS:  # fac-delta is two terms, as fac delta
            plain = re.sub(rf"(?i)-?\b{screw}\b-?", f" {screw} ", plain)
        for term in plain.split():
            pair = _PAIR.match(term)
            if term.lower() in WORDS:
                words.append(term.lower())
            elif term.lower() in SCREWS:
                screws.append(term.lower())
            elif term.lower() == "rac":
                racemic = True
            elif pair:
                word = pair.group(1) or pair.group(6)
                pairs.append((word, *sorted((pair.group(2) or pair.group(4), pair.group(3) or pair.group(5)))))
            else:
                raise ValueError(f"geometry must be {GEOMETRY_HELP}; {term!r} is none of them")
        if not isinstance(text, str) or not (words or pairs or screws or racemic):
            raise ValueError(f"geometry must be {GEOMETRY_HELP}")
        if {"cis", "trans"} <= set(words) or {"fac", "mer"} <= set(words) or len(set(screws)) > 1 or racemic and screws:
            raise ValueError(f"geometry {text!r} contradicts itself")
        return cls(str(text), tuple(words), tuple(pairs), screws[0] if screws else None, racemic)

    def fits(self, sphere: Sphere, order: Sequence[int]) -> bool:
        return (set(self.words) <= set(sphere.words(order))
                and all(self._pair_fits(sphere, order, *pair) for pair in self.pairs)
                and self.screw in (None, sphere.screw(order)))

    @staticmethod
    def _pair_fits(sphere: Sphere, order: Sequence[int], word: str, first: str, second: str) -> bool:
        """trans: two donors of these elements are trans. cis: none are.

        For one element these are like donors, where the complex has such a pair.
        """
        pairs = [(a, b) for a, b in combinations(sphere.donors, 2)
                 if sorted((sphere.element(a), sphere.element(b))) == [first, second]]
        like = [pair for pair in pairs if pair in sphere._free_pairs()]
        found = [sphere.trans(order, a, b) for a, b in like or pairs]
        return bool(found) and any(found) == (word == "trans")


def choose_order(sphere: Sphere, geometry: Optional[str], cost: Callable[[Order], Any],
                 allowed: Optional[Callable[[Order], bool]] = None) -> Order:
    """The order of lowest ``cost`` that is the isomer of the metal's stereo tag and of ``geometry``.

    ``allowed`` leaves out orders a layout has no picture for.
    """
    tagged = tagged_order(sphere.mol.GetAtomWithIdx(sphere.metal))
    request = Request.of(geometry) if geometry else None
    wanted = sphere.key(tagged) if tagged else None
    if tagged and request and not request.fits(sphere, tagged):
        raise ValueError(f"geometry {geometry!r} is not the isomer that the stereo tag in the SMILES names")
    best = None
    for order in (sphere.orders() if wanted is None else permutations(sphere.donors)):
        if (allowed and not allowed(order) or wanted is not None and sphere.key(order) != wanted
                or request and not request.fits(sphere, order)):
            continue
        rated = cost(order)
        if best is None or rated < best[0]:
            best = (rated, order)
    if best is not None:
        return best[1]
    if wanted is not None:
        raise ValueError(f"the stereo tag of {sphere.symbol} asks for an isomer that this layout has no place for: "
                         "a chelate takes neighbouring places")
    if request and request.words and not sphere.words(next(sphere.orders(), tuple(sphere.donors))) \
            and len({sphere.shape_key(o) for o in sphere.orders()}) > 1:
        names = sorted({name for name in map(sphere.name, _one_of_each(sphere)) if name})
        raise ValueError(f"geometry {geometry!r} does not say which isomer of {sphere.symbol} is meant: more than one "
                         "set of its ligands can be cis or trans. " + (
                             f"Name the donors by element: {', '.join(names)}" if names else
                             "Write the stereo tag (@OH1 to @OH30) in the SMILES, or leave geometry out; the report "
                             "then says which donors are drawn trans to each other"))
    raise ValueError(f"geometry {geometry!r} does not fit the ligands of {sphere.symbol}: cis and trans need two "
                     "donors that are alike (or the only two that differ), fac and mer three and three, delta and "
                     "lambda two or three chelates that are not all in one plane, and a chelate takes neighbouring "
                     "places")


def _one_of_each(sphere: Sphere, request: Optional[Request] = None) -> List[Order]:
    """One order of every isomer (that ``request`` allows), mirror images set aside."""
    found: Dict[tuple, Order] = {}
    for order in sphere.orders():
        if request is None or request.fits(sphere, order):
            found.setdefault(sphere.shape_key(order), order)
    return list(found.values())


def shown_name(geometry: str) -> str:
    """``geometry`` as it is written in text: trans-N,N \u0394 for trans-N,N delta."""
    return " ".join(SCREWS.get(term, term) for term in geometry.split())


# Drawing -----------------------------------------------------------------------------------------------------

def _directions(points: Sequence[Sequence[float]], styles: Sequence[int]) -> np.ndarray:
    """Directions in space of bonds drawn from the origin to ``points`` (y up).

    Four of six bonds in the plane fill it, so the other two stand upright on it.
    """
    flat = np.asarray(points, dtype=float)
    flat = flat / np.maximum(np.linalg.norm(flat, axis=1, keepdims=True), 1e-9)
    out_of_plane = np.asarray(styles, dtype=float)[:, None]
    depth = math.pi / 2 if sorted(styles) == [-1, 0, 0, 0, 0, 1] else DEPTH
    return np.hstack([flat * np.where(out_of_plane == 0, 1.0, math.cos(depth)), out_of_plane * math.sin(depth)])


@lru_cache(maxsize=None)
def _all_orders(shape: str) -> Tuple[Order, ...]:
    """Every arrangement of numbered donors, turned ones left out."""
    return tuple(sorted({_canonical(shape, order) for order in permutations(range(len(SITES[shape])))}))


@lru_cache(maxsize=None)
def _targets(shape: str) -> np.ndarray:
    """For every one of :func:`_all_orders` the site of each donor."""
    at = np.array(SITES[shape])
    return np.array([[at[order.index(k)] for k in range(len(at))] for order in _all_orders(shape)])


def _fits(shape: str, directions: np.ndarray) -> np.ndarray:
    """How well each arrangement, turned as it fits best, agrees with the directions (1 is perfect)."""
    spread = np.einsum("ki,nkj->nij", directions, _targets(shape))
    values = np.linalg.svd(spread, compute_uv=False)
    signs = np.where(np.linalg.det(spread) < 0, -1.0, 1.0)
    return (values[:, 0] + values[:, 1] + signs * values[:, 2]) / len(directions)


def read_order(shape: str, donors: Sequence[int], points: Sequence[Sequence[float]],
               styles: Sequence[int]) -> List[Order]:
    """The orders that a drawing shows: one, or both mirror images when it is flat, or none when it is unclear.

    ``points`` are the donors relative to the metal with y upwards, ``styles`` as in ``_VIEWS``.
    """
    fits = _fits(shape, _directions(points, styles))
    best = float(fits.max())
    found = [tuple(donors[k] for k in order) for order, fit in zip(_all_orders(shape), fits) if fit > best - MARGIN]
    if best < FIT or len({min(_canonical(shape, o), _canonical(shape, mirrored(shape, o))) for o in found}) > 1:
        return []
    return found


def _takes_wedge(bond: Any, metal: Any) -> bool:
    """Whether a wedge can be drawn: not on a double bond, nor on a donor bond that has to stay an arrow."""
    if bond.GetBondType() == Chem.BondType.DATIVE:
        return drawn_plain(bond, metal)
    return bond.GetBondType() == Chem.BondType.SINGLE


def drawn_plain(bond: Any, metal: Any) -> bool:
    """Whether a donor bond drawn as a plain one still reads as a donor bond."""
    donor = bond.GetOtherAtom(metal)
    return overfull_donor(donor.GetAtomicNum(), donor.GetFormalCharge(),
                          donor.GetValence(Chem.ValenceType.EXPLICIT) + donor.GetValence(Chem.ValenceType.IMPLICIT) + 1)


class DrawnBond(NamedTuple):
    """How the bond of a metal is drawn: from the metal to the donor, with this ``Display`` or none."""
    metal: int
    donor: int
    display: Optional[str]
    arrow: bool


def drawn_bonds(mol: Any) -> Dict[int, DrawnBond]:
    """Bond index -> how it is drawn, for the bonds of the metals with a stereo tag.

    A square is drawn flat, its donor bonds as arrows, so its bonds are checked but not listed.
    The styles are those that make the 2D coordinates of ``mol`` show the isomer of the tag. ValueError when
    none do.
    """
    out: Dict[int, DrawnBond] = {}
    if not mol.GetNumConformers():
        return out
    at = mol.GetConformer().GetPositions()[:, :2]
    for atom in mol.GetAtoms():
        order = tagged_order(atom)
        if order is None:
            continue
        shape, points = shape_of(atom), at[list(order)] - at[atom.GetIdx()]
        bonds = [mol.GetBondBetweenAtoms(atom.GetIdx(), d) for d in order]
        heights = (points[:, 1] / np.maximum(np.linalg.norm(points, axis=1), 1e-9)).tolist()
        flat = [not _takes_wedge(b, atom) for b in bonds]
        own = _all_orders(shape).index(_canonical(shape, range(len(order))))
        best = None
        sphere = Sphere(mol, atom.GetIdx())
        # A ligand that reaches across the metal is drawn in the plane, where it can be.
        across = any(sphere.trans(order, *pair) for ligand in sphere.ligands for pair in combinations(ligand, 2))
        for view in _VIEWS[shape][::-1] if across and shape == "OH" else _VIEWS[shape]:
            for styles in sorted({tuple(view[k] for k in turn) for turn in _rotations(shape)}):
                if any(style and wide for style, wide in zip(styles, flat)):
                    continue
                fits = _fits(shape, _directions(points, styles))
                others = np.delete(fits, own)
                shown = min(fits[own] - FIT, fits[own] - others.max() - MARGIN)
                # As usual the axis in the plane stands upright and what comes forward points down.
                upright = [y if style else -abs(y) for style, y in zip(styles, heights)]
                score = round(float(fits[own]) - UPRIGHT * sum(
                    (style or 1) * y for style, y in zip(styles, upright)) / len(order), 3)
                if shown > 0 and (best is None or score > best[0]):
                    best = (score, styles)
            if best is not None:
                break
        if best is None:
            raise ValueError(f"no wedges on these coordinates show the isomer asked for at {atom.GetSymbol()}")
        if shape != "SP":
            for donor, bond, style in zip(order, bonds, best[1]):
                # ChemDraw gives a donor arrow no wedge; without arrows all bonds of the metal look alike.
                arrow = bond.GetBondType() == Chem.BondType.DATIVE and not drawn_plain(bond, atom)
                display = {1: "WedgeBegin", -1: "WedgedHashBegin"}.get(style)
                out[bond.GetIdx()] = DrawnBond(atom.GetIdx(), donor, display, arrow)
    return out


# Reading -----------------------------------------------------------------------------------------------------

class Reading(NamedTuple):
    """One metal of a drawing and the orders it shows (see :func:`read_order`)."""
    sphere: Sphere
    orders: List[Order]


_STYLES = {"WedgeBegin": (1, "B"), "WedgeEnd": (1, "E"), "WedgedHashBegin": (-1, "B"), "WedgedHashEnd": (-1, "E")}


def read_drawing(fragment: Any) -> List[Reading]:
    """What a CDXML ``<fragment>`` shows of its metals with four to six donors, from places and bond styles alone.

    A wedge counts when its narrow end is at the metal.
    """
    fragment = deepcopy(metal_labels_spelled_out(without_centre_bonds(fragment)))
    nodes = {n.get("id"): n for n in fragment.findall("n")}
    isotopes: Dict[int, int] = {}
    seen: List[Tuple[int, List[Tuple[int, Tuple[float, float], int]]]] = []
    marks: Dict[str, int] = {}

    def mark(ident: str) -> int:
        """A number that finds the node's atom again in the molecule."""
        if ident not in marks:
            marks[ident] = 300 + len(marks)
            isotopes[marks[ident]] = int(nodes[ident].get("Isotope") or 0)
            nodes[ident].set("Isotope", str(marks[ident]))
        return marks[ident]

    def point(ident: str) -> Tuple[float, float]:
        x, y = map(float, nodes[ident].get("p").split()[:2])
        return x, -y

    for ident, node in nodes.items():
        if node.get("Element") is None or not is_metal(Chem.Atom(int(node.get("Element")))):
            continue
        bonds = [(b, "E" if b.get("B") == ident else "B") for b in fragment.findall("b") if ident in (b.get("B"), b.get("E"))]
        ends = [bond.get(far) for bond, far in bonds]
        if len(ends) not in _SHAPE_OF or any(end not in nodes or not nodes[end].get("p") for end in ends):
            continue
        around = []
        for (bond, far), end in zip(bonds, ends):
            style, narrow = _STYLES.get(bond.get("Display", ""), (0, "B"))
            x, y = (p - q for p, q in zip(point(end), point(ident)))
            around.append((mark(end), (x, y), style if narrow != far else 0))
        seen.append((mark(ident), around))
    if not seen:
        return []
    out = []
    for mol in read_fragment_element(fragment, remove_hs=False):
        index = {a.GetIsotope(): a.GetIdx() for a in mol.GetAtoms() if a.GetIsotope() in isotopes}
        for number, atom in index.items():
            mol.GetAtomWithIdx(atom).SetIsotope(isotopes[number])
        for metal, around in seen:
            if metal in index and all(donor in index for donor, _, _ in around):
                sphere = Sphere(mol, index[metal])
                out.append(Reading(sphere, read_order(sphere.shape, [index[d] for d, _, _ in around],
                                                      [p for _, p, _ in around], [s for _, _, s in around])))
    return out


def shows_tags(mol: Any, readings: Sequence[Reading]) -> bool:
    """Whether a drawing shows the isomer of every stereo tag on the metals of ``mol``."""
    mol = with_hydrides(mol)
    drawn = [{r.sphere.key(o) for o in r.orders} for r in readings]
    for atom in mol.GetAtoms():
        order = tagged_order(atom)
        if order is not None:
            wanted = {Sphere(mol, atom.GetIdx()).key(order)}
            if wanted not in drawn:
                return False
            drawn.remove(wanted)
    return True


def findings(source: Any, geometry: Optional[str], readings: Sequence[Reading]) -> Tuple[bool, List[Tuple[str, str]]]:
    """(the drawing is the isomer asked for, what the drawing shows that was not asked for).

    The second part lists ("name", geometry) or ("trans", which donors are trans) for every metal whose isomer
    the tag or the ``geometry`` leaves open, "mirror" when only the hand is open and has no name, and "unclear"
    when the drawing does not show which isomer it is.
    """
    request = Request.of(geometry) if geometry else None
    tagged = any(shape_of(a) for a in source.GetAtoms())
    right = not tagged or shows_tags(source, readings)
    if request:
        right = right and len(readings) == 1 and bool(readings[0].orders) and all(
            request.fits(readings[0].sphere, order) for order in readings[0].orders)
    open_: List[Tuple[str, str]] = []
    for sphere, orders in () if tagged else readings:
        if sphere.shape == "TB" or sphere.shape == "SP" and not sphere.square_planar:
            continue
        several = len(_one_of_each(sphere, request)) > 1
        if not orders:
            open_ += [("unclear", sphere.symbol)] * several
            continue
        order = orders[0]
        name = sphere.name(order) if several else ""
        handed = len(orders) == 1 and sphere.key(order) != sphere.key(mirrored(sphere.shape, order))
        screw = None
        if handed and not (request and (request.racemic or request.screw)):
            screw = sphere.screw(order)
            if screw is None:
                open_.append(("mirror", sphere.symbol))
        if name is None:
            open_.append(("trans", sphere.described(order)))
        elif name or screw:
            open_.append(("name", " ".join(filter(None, (name, screw)))))
    return right, open_


__all__ = ["GEOMETRY_HELP", "Request", "Sphere", "choose_order", "drawn_bonds", "findings", "read_drawing",
           "read_order", "set_tag", "shown_name", "shape_of", "shows_tags", "tagged_order", "with_hydrides"]
