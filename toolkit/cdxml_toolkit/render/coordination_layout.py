"""Flat coordinates for four- and six-coordinate metals: donors on square-planar or octahedral places.

The places go round the metal at equal angles. Places across from each other are trans.
Bidentate ligands take neighbouring places; each ligand keeps RDKit's own depiction and points outwards.
Distances are in RDKit's depiction unit (a bond is 1.5).
"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import partial
from itertools import permutations
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from rdkit import Chem

from ..chemistry_semantics import is_metal
from .sandwich_layout import BOND, LIGAND_BOND, Point, branch_atoms, depict, hang, set_coordinates

GEOMETRIES = ("cis", "trans", "fac", "mer")
CHARGED_BOND = 3.3  # metal to donor where the metal label carries a charge
CROWDED = 1.2  # how much longer the metal bonds of a chelate are whose donors carry two groups each
STRETCHES = (1.0, 1.25, 1.5, 1.9)  # lengths of the metal bonds to choose from
REACHES = (1.0, 1.2, 1.35, 1.7)  # and of the bonds from a chelate's donors to the groups outside its ring
SQUEEZE = 23  # degrees two ligands move towards each other, away from a crowded chelate
PLACES = {4: (45, 135, 225, 315), 6: (90, 30, 330, 270, 210, 150)}
# Metals whose four-coordinate complexes are usually square planar.
SQUARE_PLANAR = {28, 45, 46, 77, 78, 79}


def _donor_classes(mol: Any, metal: int) -> Dict[int, int]:
    """Donor atom -> a number shared by the donors that are alike."""
    ranks = list(Chem.CanonicalRankAtoms(mol, breakTies=False, includeChirality=False))
    return {n.GetIdx(): ranks[n.GetIdx()] for n in mol.GetAtomWithIdx(metal).GetNeighbors()}


def _ligands(mol: Any, metal: int) -> List[List[int]]:
    """The donor atoms of each ligand."""
    donors = [n.GetIdx() for n in mol.GetAtomWithIdx(metal).GetNeighbors()]
    out: List[List[int]] = []
    for donor in donors:
        if not any(donor in ligand for ligand in out):
            atoms = set(branch_atoms(mol, donor, metal))
            out.append([d for d in donors if d in atoms])
    return out


def _telling_donors(classes: Dict[int, int], ligands: Sequence[Sequence[int]]) -> List[int]:
    """The donors that cis/trans (two) or fac/mer (three) speak about; empty when these words do not apply.

    Of three pairs, the words speak about the one that no chelate holds cis, when there is only one.
    """
    counts = Counter(classes.values())
    pattern = sorted(counts.values())
    if pattern == [1, 1, 4]:
        return [d for d, c in classes.items() if counts[c] == 1]
    if pattern in ([2, 2], [1, 1, 2], [2, 4], [3, 3]):
        wanted = 3 if pattern == [3, 3] else 2
        chosen = min(c for c in counts if counts[c] == wanted)
        return [d for d, c in classes.items() if c == chosen]
    if pattern == [2, 2, 2]:
        held = {classes[ligand[0]] for ligand in ligands if len(ligand) == 2 and classes[ligand[0]] == classes[ligand[1]]}
        return [d for d, c in classes.items() if c not in held] if len(held) == 2 else []
    return []


def isomer(special: Sequence[int], order: Sequence[int]) -> Optional[str]:
    """cis, trans, fac or mer for donors listed going round the metal; None when these words do not apply.

    ``special`` is :func:`_telling_donors`.
    """
    half = len(order) // 2
    across = any({order[k], order[k + half]} <= set(special) for k in range(half))
    if len(special) == 2:
        return "trans" if across else "cis"
    if len(special) == 3:
        return "mer" if across else "fac"
    return None


def _orders(donors: Sequence[int], ligands: Sequence[Sequence[int]]) -> Iterator[Tuple[int, ...]]:
    """Every way round the metal that gives the two donors of each chelate neighbouring places."""
    size = len(donors)
    pairs = [ligand for ligand in ligands if len(ligand) == 2]
    for order in permutations(donors):
        place = {d: k for k, d in enumerate(order)}
        if all((place[a] - place[b]) % size in (1, size - 1) for a, b in pairs):
            yield order


def _opposites(classes: Dict[int, int], order: Sequence[int]) -> Tuple[Tuple[int, ...], ...]:
    """The kinds of donor across from each other; isomers differ in them."""
    half = len(order) // 2
    return tuple(sorted(tuple(sorted((classes[order[k]], classes[order[k + half]]))) for k in range(half)))


def open_question(mol: Any, metal: int) -> bool:
    """Whether the complex has geometric isomers that its connectivity does not decide."""
    atom = mol.GetAtomWithIdx(metal)
    if atom.GetDegree() not in PLACES or atom.GetDegree() == 4 and atom.GetAtomicNum() not in SQUARE_PLANAR:
        return False
    classes, ligands = _donor_classes(mol, metal), _ligands(mol, metal)
    if max(map(len, ligands)) > 2:
        return False
    first = None
    for order in _orders(list(classes), ligands):
        found = _opposites(classes, order)
        first = first or found
        if found != first:
            return True
    return False


def _donor_names(mol: Any, metal: int, classes: Dict[int, int]) -> Dict[int, str]:
    """Donor class -> its element, with the ligand's formula where two kinds of donor share the element."""
    symbol = {c: mol.GetAtomWithIdx(d).GetSymbol() for d, c in classes.items()}
    shared = Counter(symbol.values())
    out = {}
    for donor, c in classes.items():
        out[c] = symbol[c]
        if shared[symbol[c]] > 1:
            atoms = [mol.GetAtomWithIdx(i) for i in branch_atoms(mol, donor, metal)]
            count = Counter(a.GetSymbol() for a in atoms)
            count["H"] += sum(a.GetTotalNumHs() for a in atoms)
            formula = "".join(f"{s}{count[s] if count[s] > 1 else ''}"
                              for s in sorted(count, key=lambda s: ((s != "C") + (s not in "CH"), s)) if count[s])
            out[c] += f" ({formula})"
    return out


def _described(mol: Any, metal: int, classes: Dict[int, int], order: Sequence[int]) -> str:
    """Which donors are trans to each other, for the isomers that have no name of one word."""
    names = _donor_names(mol, metal, classes)
    return ", ".join(f"{names[a]} trans to {names[b]}" for a, b in _opposites(classes, order))


def drawn_isomers(mol: Any, stated: bool = False) -> List[Tuple[int, Optional[str]]]:
    """(metal, isomer) as drawn, for the metals whose isomer is an open question, or for all with ``stated``.

    An open isomer that cis, trans, fac and mer do not name is described by its trans donors.
    """
    out = []
    conf = mol.GetConformer()
    for atom in mol.GetAtoms():
        if is_metal(atom) and atom.GetDegree() in PLACES and (stated or open_question(mol, atom.GetIdx())):
            centre = conf.GetAtomPosition(atom.GetIdx())
            classes = _donor_classes(mol, atom.GetIdx())
            order = sorted(classes, key=lambda i: math.atan2(conf.GetAtomPosition(i).y - centre.y,
                                                             conf.GetAtomPosition(i).x - centre.x))
            name = isomer(_telling_donors(classes, _ligands(mol, atom.GetIdx())), order)
            out.append((atom.GetIdx(), name if name or stated else _described(mol, atom.GetIdx(), classes, order)))
    return out


def _arrangement(mol: Any, metal: int, geometry: Optional[str]) -> List[int]:
    """The donors in the order of ``PLACES``."""
    ligands = _ligands(mol, metal)
    if max(map(len, ligands)) > 2:
        raise ValueError("a ligand with more than two donor atoms has no place in this layout")
    classes = _donor_classes(mol, metal)
    special = _telling_donors(classes, ligands)
    donors = list(classes)
    size, half = len(donors), len(donors) // 2
    bulk = {d: len(branch_atoms(mol, d, metal)) for d in donors}
    pairs = [ligand for ligand in ligands if len(ligand) == 2]
    three_pairs = len(donors) == 6 and set(Counter(classes.values()).values()) == {2}
    best = None
    for order in _orders(donors, ligands):
        name = isomer(special, order)
        if geometry is not None and name != geometry:
            continue
        # Unasked, the usual isomer of a complex with several chelates (trans for the third of
        # three pairs, as the bulk decides); then bulky ligands apart.
        cost = (name in ("trans", "mer") and not three_pairs, sum(min(bulk[order[k]], bulk[order[k - 1]]) for k in range(size)
                                   if [order[k], order[k - 1]] not in pairs and [order[k - 1], order[k]] not in pairs),
                sum(-bulk[order[k]] for k in (0, half)))
        if best is None or cost < best[0]:
            best = (cost, order)
    if best is None:
        symbol = mol.GetAtomWithIdx(metal).GetSymbol()
        if not special and open_question(mol, metal):
            raise ValueError(f"geometry {geometry!r} does not say which isomer of {symbol} is meant: more than one "
                             "set of its ligands can be cis or trans. Leave geometry out; the report then says "
                             "which donors are drawn trans to each other")
        raise ValueError(f"geometry {geometry!r} does not fit the ligands of {symbol}: cis and trans need two "
                         "donors that are alike (or the only two that differ), fac and mer three and three, "
                         "and a chelate takes neighbouring places")
    return list(best[1])


def _place_chelate(mol: Any, metal: int, ends: Tuple[int, int], angles: Tuple[float, float],
                   xy: Dict[int, Point], length: float, reach_out: float, rigid: bool) -> None:
    """Put a bidentate ligand with its donors towards two neighbouring places, the rest of it outside them.

    The options are those of :func:`coordination_coordinates`.
    """
    rigid = rigid and _fused_backbone(mol, metal, ends)
    atoms = branch_atoms(mol, ends[0], metal)
    at = depict(mol, atoms if rigid else [metal, *atoms])
    (ax, ay), (bx, by) = at[ends[0]], at[ends[1]]
    if rigid:  # the metal goes on the side of the donors that the ligand leaves free
        mx, my = (at[ends[0]][k] + at[ends[1]][k] - sum(at[i][k] for i in atoms) / len(atoms) for k in (0, 1))
    else:
        mx, my = at[metal]
    bite = math.hypot(bx - ax, by - ay)
    half = math.radians(((angles[1] - angles[0] + 180) % 360 - 180) / 2)
    reach = max(length * (CROWDED if _outside_chelate(mol, metal, ends) else 1), bite / 2 / abs(math.sin(half)))
    middle = math.radians(angles[0]) + half
    across, out = (bx - ax) / bite, (by - ay) / bite
    centre = ((ax + bx) / 2, (ay + by) / 2)
    outward = -1 if (mx - centre[0]) * -out + (my - centre[1]) * across > 0 else 1
    distance = math.sqrt(reach ** 2 - (bite / 2) ** 2)
    turn = 1 if half > 0 else -1  # from the first donor to the second, anticlockwise or clockwise
    for i in atoms:
        dx, dy = at[i][0] - centre[0], at[i][1] - centre[1]
        along, away = (dx * across + dy * out) * turn, (-dx * out + dy * across) * outward + distance
        xy[i] = (away * math.cos(middle) - along * math.sin(middle), away * math.sin(middle) + along * math.cos(middle))
    for donor, outside in _outside_chelate(mol, metal, ends):
        _fan_out(mol, metal, donor, outside, xy, reach_out)


def _outside_chelate(mol: Any, metal: int, ends: Sequence[int]) -> List[Tuple[int, List[int]]]:
    """(donor, its two substituents outside the chelate ring) for the donors that have two."""
    out = []
    for donor, other in (ends, ends[::-1]):
        substituents = [n.GetIdx() for n in mol.GetAtomWithIdx(donor).GetNeighbors() if n.GetIdx() != metal]
        outside = [i for i in substituents if not {donor, other} & set(branch_atoms(mol, i, donor)[1:] + [i])]
        out += [(donor, outside)] if len(outside) == 2 and len(substituents) == 3 else []
    return out


def _fused_backbone(mol: Any, metal: int, ends: Sequence[int]) -> bool:
    """Whether fused rings alone join the two donors, so that the ligand cannot bend round the metal."""
    free = Chem.RWMol(mol)
    for donor in ends:
        free.RemoveBond(metal, donor)
    Chem.FastFindRings(free)
    path = Chem.GetShortestPath(free, *ends)[1:-1]
    return len(path) > 1 and all(free.GetBondBetweenAtoms(a, b).IsInRing() for a, b in zip(path, path[1:]))


def _fan_out(mol: Any, metal: int, donor: int, outside: List[int], xy: Dict[int, Point],
             reach_out: float) -> None:
    """Share the room outside the chelate ring evenly between the donor's two other substituents.

    Their bonds are ``reach_out`` times the usual length.
    """
    x, y = xy[donor]
    ring = next(n.GetIdx() for n in mol.GetAtomWithIdx(donor).GetNeighbors() if n.GetIdx() not in (metal, *outside))
    start, end = (math.atan2(xy[i][1] - y, xy[i][0] - x) for i in (metal, ring))
    inside = (end - start + math.pi) % (2 * math.pi) - math.pi
    step = (inside - math.copysign(2 * math.pi, inside)) / 3
    outside = sorted(outside, key=lambda i: (math.atan2(xy[i][1] - y, xy[i][0] - x) - start) / step % (2 * math.pi / abs(step)))
    for i in outside:
        for atom in branch_atoms(mol, i, donor):
            del xy[atom]
    for k, i in enumerate(outside, 1):
        hang(mol, donor, i, start + k * step, xy, BOND * reach_out)


def _needs_places(mol: Any, metal: int) -> bool:
    """RDKit tangles several chelates round one metal, and a chelate whose donors carry two groups each."""
    ligands = _ligands(mol, metal)
    chelates = [ligand for ligand in ligands if len(ligand) == 2]
    if len(chelates) < 1 or max(map(len, ligands)) > 2:
        return False
    return (mol.GetAtomWithIdx(metal).GetDegree() == 6 and len(chelates) > 1
            or any(_outside_chelate(mol, metal, ligand) for ligand in chelates))


def coordination_metal(mol: Any, geometry: Optional[str] = None) -> Optional[int]:
    """The metal this layout is for: the one ``geometry`` is about, or one with chelates RDKit tangles."""
    metals = [a.GetIdx() for a in mol.GetAtoms() if is_metal(a) and a.GetDegree() in PLACES]
    if geometry is None:
        metals = [m for m in metals if _needs_places(mol, m)]
    elif len(metals) != 1:
        raise ValueError(f"geometry {geometry!r} needs exactly one metal with four or six ligand atoms bonded to it; "
                         f"this structure has {len(metals)}")
    return metals[0] if len(metals) == 1 else None


def other_layouts(mol: Any, metal: int, geometry: Optional[str] = None) -> List[Tuple[str, Callable[[Any], None]]]:
    """More layouts to choose from when the first one is not clear, each a function that gives coordinates."""
    chelates = [ligand for ligand in _ligands(mol, metal) if len(ligand) == 2]
    grouped = any(_outside_chelate(mol, metal, ligand) for ligand in chelates)
    fused = any(_fused_backbone(mol, metal, ligand) for ligand in chelates)
    return [(f"metal bonds x{stretch}, groups on the donors x{reach_out}{', rigid ligand' * rigid}",
             partial(coordination_coordinates, metal=metal, geometry=geometry, stretch=stretch, reach_out=reach_out,
                     rigid=rigid))
            for rigid in ((False, True) if fused else (False,)) for reach_out in (REACHES if grouped else (1.0,))
            for stretch in STRETCHES if (rigid, reach_out, stretch) != (False, 1.0, 1.0)]


def check_geometry(mol: Any, geometry: str) -> None:
    """Raise ValueError, saying what fits, when ``geometry`` cannot be drawn for the complex."""
    _arrangement(mol, coordination_metal(mol, geometry), geometry)


_TAG = re.compile(r"@(SP|TB|OH)(\d+)")
# Neighbour positions across from each other for @SP1, @SP2 and @SP3.
_ACROSS = {1: (0, 2, 1, 3), 2: (0, 1, 2, 3), 3: (0, 3, 1, 2)}


def read_geometry_tag(smiles: str) -> Tuple[str, Optional[str]]:
    """``smiles`` without its square-planar tag, and the isomer the tag states."""
    tags = _TAG.findall(smiles)
    if not tags:
        return smiles, None
    mol = Chem.MolFromSmiles(smiles, sanitize=False)
    if mol is None:
        return smiles, None
    if len(tags) > 1 or tags[0][0] != "SP":
        raise ValueError(f"the stereo tag @{''.join(tags[0])} is not read. Leave it out and give the species a "
                         f"geometry, one of {', '.join(GEOMETRIES)}; @SP1 to @SP3 on one metal are read")
    Chem.FastFindRings(mol)
    mol.UpdatePropertyCache(strict=False)
    metal = next(a for a in mol.GetAtoms() if a.GetChiralTag() == Chem.ChiralType.CHI_SQUAREPLANAR)
    donors = [b.GetOtherAtomIdx(metal.GetIdx()) for b in metal.GetBonds()]
    across = _ACROSS.get(int(tags[0][1]))
    if len(donors) != 4 or across is None:
        raise ValueError(f"the stereo tag @SP{tags[0][1]} needs a metal with four ligand atoms and a number from 1 to 3")
    classes = _donor_classes(mol, metal.GetIdx())
    a, b, c, d = (donors[k] for k in across)
    geometry = isomer(_telling_donors(classes, _ligands(mol, metal.GetIdx())), [a, c, b, d])
    if geometry is None and len(set(classes.values())) == 4:
        raise ValueError("the stereo tag @SP names an isomer of four different ligands, which has no cis or trans "
                         "name; such an isomer cannot be asked for, so leave the tag out and check the drawing")
    return _TAG.sub("", smiles), geometry


def coordination_coordinates(mol: Any, metal: int, geometry: Optional[str] = None, stretch: float = 1.0,
                             reach_out: float = 1.0, rigid: bool = False) -> None:
    """Give ``mol`` 2D coordinates with ``metal`` in the middle, its bonds ``stretch`` times their usual length.

    The groups on the donors of a chelate stand off by ``reach_out`` times a usual bond, clear of its backbone.
    ``rigid`` draws a chelate whose donors are joined by fused rings in the shape of the free ligand.
    """
    order = _arrangement(mol, metal, geometry)
    places, length = PLACES[len(order)], LIGAND_BOND
    if mol.GetAtomWithIdx(metal).GetFormalCharge():  # the charge fills the metal's upper right corner
        places, length = tuple(angle + 180 // len(order) for angle in places), CHARGED_BOND
    xy: Dict[int, Point] = {metal: (0.0, 0.0)}
    ligands = _ligands(mol, metal)
    length *= stretch
    crowded = next((ligand for ligand in ligands if len(ligand) == 2 and _outside_chelate(mol, metal, ligand)), None)
    if len(order) == 4 and crowded and len(ligands) == 3:  # the other two ligands make room for the chelate's groups
        first = next(k for k in range(4) if {order[k], order[k - 3]} == set(crowded))
        places = tuple(places[k] + {2: SQUEEZE, 3: -SQUEEZE}.get((k - first) % 4, 0) for k in range(4))
    for donor, angle in zip(order, places):
        if donor in xy:
            continue
        ligand = next(ligand for ligand in ligands if donor in ligand)
        if len(ligand) == 1:
            hang(mol, metal, donor, math.radians(angle), xy, length)
        else:
            other = next(d for d in ligand if d != donor)
            _place_chelate(mol, metal, (donor, other), (angle, places[order.index(other)]), xy, length,
                           reach_out, rigid)
    set_coordinates(mol, xy)


__all__ = ["GEOMETRIES", "check_geometry", "coordination_coordinates", "coordination_metal", "drawn_isomers",
           "other_layouts", "read_geometry_tag"]
