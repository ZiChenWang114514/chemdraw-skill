"""Flat coordinates for complexes whose ligands close rings through a metal, or bind it through pi bonds.

The chelate core comes first: the metal, its donors and every ring they close. The donors stand round the
metal in the order in which the chelate rings follow each other, a right angle apart, and the core is evened
out so that metal-ligand bonds have one length and the rings between them are regular. Monodentate ligands
share the angle the core leaves open, and every other group hangs outwards in RDKit's own depiction.

An eta-n ligand is held at the middle of its atoms: an alkene or allyl lies across the line from the metal,
a cyclopentadienyl or arene ring is seen at an angle, and a ring diene (cod, nbd) in the usual perspective
with both double bonds facing the metal. Distances are in RDKit's depiction unit (a bond is 1.5).
"""
from __future__ import annotations

import math
from functools import partial
from itertools import permutations
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
from rdkit import Chem
from rdkit.Chem import rdDepictor

from ..chemistry_semantics import is_metal
from ..depiction_geometry import ring_systems, small_rings
from .sandwich_layout import BOND, RING_HEIGHT, SQUASH, Point, depict, set_coordinates

Hapto = Sequence[Tuple[int, Sequence[int]]]
METAL_BOND = 2.1      # metal to a donor with a label, both of whose labels hide part of the bond
CARBON_BOND = 1.85    # metal to a bare carbon
ETA_BOND = 2.2        # metal to the middle of an alkene or allyl
BITE = 90.0           # degrees between the donors of a chelate ring of five or more atoms
SMALL_BITE = 70.0     # and of a four-membered one
GAP = 45.0            # least angle between two separate chelates
DIENE_BITE = 75.0     # between the two double bonds of a ring diene
CLOSE = 1.6           # a ligand this close to what is already drawn is mirrored if that gives it more room
RING_SHARE, SHARE = 1.6, 1.0  # room that a ring seen at an angle, or any other ligand, takes round the metal
# How strongly a donor weakens the bond across from it: two strong ones avoid each other.
TRANS_INFLUENCE = {1: 5, 6: 5, 14: 5, 5: 5, 15: 3, 33: 3, 16: 2, 7: 1, 8: 0}
STRETCHES = (1.0, 1.15, 1.3, 1.5)  # lengths of the metal bonds to choose from
LONGEST = 1.9  # and one for when none of these is clear
REACHES = (1.0, 1.3, 1.6)  # and of the bonds from a donor to its groups outside the core
APART = 1.6 * BOND  # atoms of the core that are not bonded keep this distance
LEANS = (108.0, 95.0, 70.0, 125.0)  # least angles between a donor's bond to the metal and its groups outside the core
# A ring diene, the metal at the origin and the line between its double bonds along x: the ends of the upper
# double bond, how the lower one is shifted, and how far the bridges stand off.
DIENE_NEAR, DIENE_FAR, DIENE_DROP, DIENE_BULGE = (1.95, 1.05), (2.5, 2.15), 3.2, 1.25
# The same for bridges of one atom (norbornadiene), and where the atoms of the two bridges and of a third one stand.
SHORT_NEAR, SHORT_FAR, SHORT_DROP = (2.0, 0.85), (2.5, 1.85), 2.3
SHORT_BACK, SHORT_FRONT, SHORT_THIRD = (3.9, 0.6), (3.5, -1.05), (4.7, -0.5)


def _is_centre(atom: Any) -> bool:
    return is_metal(atom) and atom.GetAtomicNum() > 20


def chelate_metals(mol: Any, hapto: Hapto = ()) -> List[int]:
    """The metals this layout is for: those in a ring of the molecule or with an eta-n ligand."""
    found = {metal for metal, _ in hapto}
    pairs = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()]
    for edges in ring_systems(pairs):  # RDKit's own rings leave donor bonds out
        found |= {i for k in edges for i in pairs[k]}
    return [a.GetIdx() for a in mol.GetAtoms() if _is_centre(a) and a.GetIdx() in found]


class _Layout:
    """One drawing of a complex. Numbers from ``GetNumAtoms()`` up stand for the middles of eta-n ligands."""

    def __init__(self, mol: Any, hapto: Hapto, stretch: float, lean: float, reach: float):
        self.mol, self.stretch, self.lean, self.reach = mol, stretch, lean, reach
        self.size = mol.GetNumAtoms()
        self.near: Dict[int, List[int]] = {a.GetIdx(): [n.GetIdx() for n in a.GetNeighbors()] for a in mol.GetAtoms()}
        self.metals = {a.GetIdx() for a in mol.GetAtoms() if _is_centre(a)}
        self.members: Dict[int, List[int]] = {}
        self.faces: Set[int] = set()    # middles of rings seen at an angle
        self.dienes: Dict[int, List[int]] = {}  # middle -> the ring that holds both double bonds
        self.xy: Dict[int, Point] = {}
        for metal, atoms in hapto:
            middle = self.size + len(self.members)
            self.members[middle] = list(atoms)
            self.near[middle] = [metal]
            self.near[metal].append(middle)
        rings = [list(r) for r in mol.GetRingInfo().AtomRings()]
        for middle, atoms in self.members.items():
            ring = next((r for r in rings if set(r) == set(atoms)), None)
            if ring:
                self.members[middle] = ring
                self.faces.add(middle)
                continue
            for atom in atoms:
                self.near[middle].append(atom)
                self.near[atom].append(middle)
        self._find_dienes()
        self._find_cores()

    # The parts -----------------------------------------------------------------------------------------

    def _find_dienes(self) -> None:
        open_middles = [m for m in self.members if m not in self.faces and len(self.members[m]) == 2]
        for first in open_middles:
            for second in open_middles:
                if first < second and self.near[first][0] == self.near[second][0] and first not in self.dienes:
                    ring = self._diene_ring(self.members[first], self.members[second])
                    if ring:
                        self.dienes[first] = self.dienes[second] = ring

    def _diene_ring(self, first: Sequence[int], second: Sequence[int]) -> Optional[List[int]]:
        """The shortest ring of up to eight atoms through two double bonds, starting and ending in the first."""
        found = []
        for ends in (tuple(second), tuple(second)[::-1]):
            shut = {*first, *second, *self.metals, *self.members}
            back = self._path(first[1], ends[0], shut)
            front = back and self._path(ends[1], first[0], shut | set(back))
            if front and len(back) + len(front) <= 8:
                found.append([*back, *front])
        return min(found, key=len, default=None)

    def _path(self, start: int, end: int, shut: Set[int]) -> Optional[List[int]]:
        """The shortest way between two atoms over at least one other atom, none of them in ``shut``."""
        paths, seen = [[start]], set(shut)
        while paths:
            longer = []
            for path in paths:
                for n in self.near[path[-1]]:
                    if n == end and len(path) > 1:
                        return [*path, end]
                    if n not in seen:
                        seen.add(n)
                        longer.append([*path, n])
            paths = longer
        return None

    def _find_cores(self) -> None:
        """Ring systems through a metal, the perspective ligands set aside."""
        aside = {a for m in self.faces for a in self.members[m]} | {a for r in self.dienes.values() for a in r}
        aside |= set(self.dienes)
        pairs = sorted({tuple(sorted((a, b))) for a in self.near for b in self.near[a]
                        if a not in aside and b not in aside})
        self.cores: List[List[int]] = []
        for edges in ring_systems(pairs):
            nodes = {n for k in edges for n in pairs[k]}
            if nodes & self.metals:
                for core in [c for c in self.cores if set(c) & nodes]:  # several chelates on one metal
                    self.cores.remove(core)
                    nodes |= set(core)
                self.cores.append(sorted(nodes))
        for core in self.cores:
            for metal in self.metals & set(core):
                if any(d in aside for d in core if d in self.near[metal]):
                    raise ValueError("a perspective ligand closes a chelate ring")

    def _length(self, metal: int, other: int) -> float:
        if other in self.members:
            return ETA_BOND * self.stretch
        atom = self.mol.GetAtomWithIdx(other)
        bare = atom.GetAtomicNum() == 6 and atom.GetDegree() > 1 and not atom.GetFormalCharge()
        return (CARBON_BOND if bare else METAL_BOND) * self.stretch

    def _bond(self, a: int, b: int) -> float:
        if a in self.metals or b in self.metals:
            metal, other = (a, b) if a in self.metals else (b, a)
            return self._length(metal, other)
        if a in self.members or b in self.members:
            middle, atom = (a, b) if a in self.members else (b, a)
            return math.hypot(*self._eta_shape(middle)[atom])
        return BOND

    def _eta_shape(self, middle: int) -> Dict[int, Point]:
        """Where the atoms of an alkene, allyl or diene stand about their middle; the metal is far along -x."""
        chain = self._chain(self.members[middle])
        n = len(chain)
        if n < 4:
            points = [(-0.75 * (n == 3 and k != 1), (k - (n - 1) / 2) * (BOND if n == 2 else 1.3)) for k in range(n)]
        else:  # a diene embraces the metal
            points = [(-0.75 * (k in (0, n - 1)), (k - (n - 1) / 2) * 1.35) for k in range(n)]
        cx = sum(p[0] for p in points) / n
        return {atom: (x - cx, y) for atom, (x, y) in zip(chain, points)}

    def _chain(self, atoms: Sequence[int]) -> List[int]:
        """The atoms in the order in which they are bonded."""
        inside = set(atoms)
        ends = [a for a in atoms if len(inside & set(self.near[a])) == 1]
        if len(ends) != 2:
            raise ValueError("the atoms of an eta-n ligand are no chain and no ring")
        chain = [min(ends)]
        while len(chain) < len(atoms):
            chain.append(next(a for a in self.near[chain[-1]] if a in inside and a not in chain))
        return chain

    # The core ------------------------------------------------------------------------------------------

    def _core_shape(self, core: List[int]) -> Dict[int, Point]:
        """The core by itself: bonds at their lengths, rings regular, donors a right angle apart."""
        number = {node: k for k, node in enumerate(core)}
        inside = set(core)
        pairs = sorted({tuple(sorted((number[a], number[b]))) for a in core for b in self.near[a] if b in inside})
        rings = sorted(small_rings(len(core), pairs), key=lambda r: (len(r), sorted(r)))
        metal = [node in self.metals for node in core]
        goal: Dict[Tuple[int, int], Tuple[float, float]] = {}

        def want(a: int, b: int, distance: float, weight: float) -> None:
            goal.setdefault((min(a, b), max(a, b)), (distance, weight))

        length = {pair: self._bond(core[pair[0]], core[pair[1]]) for pair in pairs}
        for pair in pairs:
            want(*pair, length[pair], 4.0)

        def angle(a: int, i: int, b: int, degrees: float, weight: float) -> None:
            p, q = length[min(a, i), max(a, i)], length[min(b, i), max(b, i)]
            want(a, b, math.sqrt(p * p + q * q - 2 * p * q * math.cos(math.radians(degrees))), weight)

        for middle in self.members:
            if middle in inside:  # an alkene lies square across its bond to the metal
                shape = self._eta_shape(middle)
                centre = self.near[middle][0]
                for atom, (x, y) in shape.items():
                    want(number[atom], number[centre], math.hypot(ETA_BOND * self.stretch + x, y), 1.0)
        for ring in rings:
            n = len(ring)
            if not any(metal[i] for i in ring):
                for k in range(n):
                    for m in range(k + 2, n):
                        want(ring[k], ring[m], BOND * math.sin(math.pi * (m - k) / n) / math.sin(math.pi / n), 2.0)
        between: Dict[int, List[Tuple[int, int, float]]] = {}
        bites = {k: BITE if len(r) > 4 or sum(metal[i] for i in r) > 1 else SMALL_BITE for k, r in enumerate(rings)}
        for k, ring in enumerate(rings):
            n = len(ring)
            at_metal = [i for i in ring if metal[i]]
            if not at_metal:
                continue
            bite = min(self._bite(i, k, rings, bites) for i in at_metal)
            rest = ((n - 2) * 180.0 - bite * len(at_metal)) / (n - len(at_metal))
            for k, i in enumerate(ring):
                a, b = ring[k - 1], ring[(k + 1) % n]
                if metal[i]:
                    between.setdefault(i, []).append((a, b, bite))
                angle(a, i, b, bite if metal[i] else rest, 1.0)
        for i, arcs in between.items():  # donors two chelate rings apart are trans
            for x, (a, b, first) in enumerate(arcs):
                for c, d, second in arcs[x + 1:]:
                    shared = {a, b} & {c, d}
                    if len(shared) == 1:
                        ends = ({a, b} | {c, d}) - shared
                        if len(ends) == 2:
                            angle(*sorted(ends)[:1], i, *sorted(ends)[1:], first + second, 0.5)
        best = None
        for start in [*_starts(len(core), pairs, metal), *self._side_by_side(core, number)]:
            wanted = dict(goal)
            for i, arcs in between.items():
                self._spread_chelates(core, i, arcs, start, angle)
            points = _evened_out(start, goal, len(core))
            strain = _strain(points, goal, len(core))
            if best is None or strain < best[0] - 1e-3:
                best = (strain, points)
            goal.clear()
            goal.update(wanted)
        return {node: tuple(best[1][k]) for node, k in number.items()}

    def _side_by_side(self, core: List[int], number: Dict[int, int]) -> List[np.ndarray]:
        """The core with its separate ligands, each shaped by itself, set round their metal in turn.

        Several metals come first, with the ligands that bridge them.
        """
        centres = [n for n in core if n in self.metals]
        left, ligands = set(core) - self.metals, []
        while left:
            ligand, todo = set(), [min(left)]
            while todo:
                node = todo.pop()
                if node in left and node not in ligand:
                    ligand.add(node)
                    todo += self.near[node]
            ligands.append(ligand)
            left -= ligand
        held = {m: [ligand for ligand in ligands if [c for c in centres if ligand & set(self.near[c])] == [m]]
                for m in centres}
        count = sum(map(len, held.values()))
        if not count or len(ligands) < 2:
            return []
        at: Dict[int, Point] = {centres[0]: (0.0, 0.0)}
        if len(centres) > 1:
            at = self._core_shape(sorted(set(core) - {n for own in held.values() for ligand in own for n in ligand}))
        cx, cy = (sum(p[k] for p in at.values()) / len(at) for k in (0, 1))
        for metal, own in held.items():
            x, y = at[metal]
            room, middle = (270.0, math.atan2(y - cy, x - cx)) if len(centres) > 1 else (360.0, 0.0)
            for k, ligand in enumerate(own):
                shape = self._core_shape(sorted([*ligand, metal]))
                nodes = sorted(ligand)
                points = np.array([shape[n] for n in nodes]) - shape[metal]
                u, v = points.mean(axis=0)
                turn = middle + math.radians(room) * (k - (len(own) - 1) / 2) / len(own) - math.atan2(v, u)
                cos, sin = math.cos(turn), math.sin(turn)
                moved = points @ np.array([[cos, sin], [-sin, cos]]) + (x, y)
                at.update({n: tuple(p) for n, p in zip(nodes, moved.tolist())})
        return [np.array([at[n] for n in core])]

    @staticmethod
    def _bite(i: int, k: int, rings, bites: Dict[int, float]) -> float:
        """The angle of chelate ring ``k`` at metal ``i``, smaller where several chelates leave no room between them."""
        held = [j for j, ring in enumerate(rings) if i in ring]
        chains: List[Set[int]] = []
        for j in held:
            touched = [c for c in chains if c & (set(rings[j]) - {i})]
            chains = [c for c in chains if c not in touched] + [(set(rings[j]) - {i}).union(*touched)]
        total, room = sum(bites[j] for j in held), 360.0 - GAP * len(chains)
        return bites[k] * min(1.0, room / total) if len(chains) > 1 else bites[k]

    def _spread_chelates(self, core: List[int], i: int, arcs, start: np.ndarray, angle) -> None:
        """Ask for equal gaps between the separate chelates of metal ``i``, one with room for its other ligands."""
        chains: List[List[int]] = []
        for a, b, _ in arcs:
            held = [c for c in chains if {a, b} & set(c)]
            chains = [c for c in chains if c not in held] + [sorted({a, b}.union(*held))]
        if len(chains) < 2:
            return

        def way(n: int) -> float:
            return math.atan2(*(start[n] - start[i])[::-1])

        order = sorted((n for c in chains for n in c), key=way)
        owner = {n: k for k, c in enumerate(chains) for n in c}
        while owner[order[0]] == owner[order[-1]]:
            order = order[1:] + order[:1]
        single = len([n for n in self.near[core[i]] if n not in core])
        shared = single % len(chains) == 0  # as many other ligands between each two chelates
        gap = max(GAP, (360.0 - sum(bite for _, _, bite in arcs)) / (len(chains) + (0 if shared else single)))
        seams = [(a, b) for a, b in zip(order, order[1:] + order[:1]) if owner[a] != owner[b]]
        for a, b in seams if shared else seams[1:]:
            angle(a, i, b, gap, 1.0)

    # Round the metal -----------------------------------------------------------------------------------

    def _place_round(self, metal: int) -> None:
        """Place what is bonded to a metal whose core, if it has one, already has its place."""
        x, y = self.xy[metal]
        fixed = sorted((math.degrees(math.atan2(self.xy[n][1] - y, self.xy[n][0] - x)) % 360, n)
                       for n in self.near[metal] if n in self.xy)
        items: List[Tuple[int, ...]] = []  # one ligand each; a ring diene brings two middles
        for n in self.near[metal]:
            if n not in self.xy and not any(n in item for item in items):
                items.append(tuple(m for m in self.near[metal] if self.dienes.get(m) == self.dienes[n])
                             if n in self.dienes else (n,))
        if not items:
            return
        gaps = [(start, (fixed[(k + 1) % len(fixed)][0] - start) % 360 or 360.0) for k, (start, _) in enumerate(fixed)] \
            or [(90.0, 360.0)]
        shares: List[int] = [0] * len(gaps)
        for _ in items:  # each to the widest place; one inside a chelate ring only when nothing else is left
            k = max(range(len(gaps)), key=lambda g: (gaps[g][1] / (shares[g] + 1) - (30 if gaps[g][1] < 100 else 0), -g))
            shares[k] += 1
        spots: List[Tuple[int, int]] = [(k, m) for k, count in enumerate(shares) for m in range(count)]
        best = None
        for order in permutations(range(len(items))) if len(items) < 6 else [tuple(range(len(items)))]:
            at = self._directions(gaps, shares, spots, [items[i] for i in order], bool(fixed))
            cost = self._cost(metal, fixed, [(items[i], a) for i, a in zip(order, at)])
            if best is None or cost < best[0]:
                best = (cost, [(items[i], a) for i, a in zip(order, at)])
        for item, direction in best[1]:
            if item[0] in self.dienes:
                self._place_diene(metal, item, math.radians(direction))
            elif item[0] in self.faces:
                self._place_face(metal, item[0], math.radians(direction))
            else:
                self._hang(metal, item[0], math.radians(direction))

    def _share(self, item: Optional[Tuple[int, ...]]) -> float:
        return RING_SHARE if item and item[0] in self.faces else SHARE

    def _directions(self, gaps, shares, spots, items, closed: bool) -> List[float]:
        """The angle of every item, the room in each gap split by what stands there."""
        out = []
        for k, (start, width) in enumerate(gaps):
            held = [item for (gap, _), item in zip(spots, items) if gap == k]
            if not held:
                continue
            taken = sum(DIENE_BITE for item in held if len(item) == 2)
            edge = [None] if closed else []
            row = [*edge, *held, *edge] if closed else [*held, held[0]]
            parts = [self._share(a) + self._share(b) for a, b in zip(row, row[1:])]
            unit = (width - taken) / sum(parts)
            at = start - (0 if closed else parts[-1] * unit + (DIENE_BITE / 2 if len(held[0]) == 2 else 0))
            for part, item in zip(parts, held):
                half = DIENE_BITE / 2 if len(item) == 2 else 0.0
                at += part * unit + half
                out.append(at % 360)
                at += half
        return out

    def _cost(self, metal: int, fixed, placed) -> Tuple[float, float]:
        """Strong donors across from each other, then big ligands beside something else."""
        donors = [(a, n) for a, n in fixed]
        for item, at in placed:
            donors += [(at + (DIENE_BITE * (k - (len(item) - 1) / 2)), n) for k, n in enumerate(item)]
        influence = {n: 4 if n in self.members else TRANS_INFLUENCE.get(self.mol.GetAtomWithIdx(n).GetAtomicNum(), 1)
                     for _, n in donors}
        across = close = 0.0
        for k, (a, n) in enumerate(donors):
            for b, m in donors[k + 1:]:
                apart = abs((a - b + 180) % 360 - 180)
                if len(donors) == 4 and apart > 140:
                    across += influence[n] * influence[m]
                if not (n in self.xy and m in self.xy):
                    close += (self._bulk(metal, n) * self._bulk(metal, m)) / max(apart, 1.0)
        return round(across, 6), round(close, 6)

    def _bulk(self, metal: int, node: int) -> float:
        return math.sqrt(1 + len(self._branch(node, metal)))

    def _place_diene(self, metal: int, item: Tuple[int, ...], direction: float) -> None:
        """Both double bonds of a ring diene face the metal; one bridge passes in front of the other."""
        ring = self.dienes[item[0]]
        first, second = (self.members[m] for m in item)
        start = next(k for k, a in enumerate(ring) if a in first and ring[k - 1] in first)
        ring = ring[start:] + ring[:start]            # first[1], bridge, second, bridge, first[0]
        left = next(k for k, a in enumerate(ring) if a in second)
        back, front = ring[1:left], ring[left + 2:-1]
        short = len(back) == len(front) == 1
        near, far, drop = (SHORT_NEAR, SHORT_FAR, SHORT_DROP) if short else (DIENE_NEAR, DIENE_FAR, DIENE_DROP)
        at = {ring[0]: far, ring[-1]: near, ring[left]: (far[0], far[1] - drop),
              ring[left + 1]: (near[0], near[1] - drop)}
        if short:
            at.update({back[0]: SHORT_BACK, front[0]: SHORT_FRONT})
            at.update({n: SHORT_THIRD for n in self.near[back[0]] if n not in at and n in self.near[front[0]]})
        else:
            for bridge, (x, y) in ((back, far), (front[::-1], near)):
                step = min(BOND, drop / len(bridge))
                for k, atom in enumerate(bridge):
                    at[atom] = (x + DIENE_BULGE, y - drop / 2 - (k - (len(bridge) - 1) / 2) * step)
        middle = (sum(at[a][1] for a in (*first, *second)) / 4)
        scale = self.stretch ** 0.5
        cos, sin = math.cos(direction), math.sin(direction)
        x, y = self.xy[metal]
        for atom, (u, v) in at.items():
            u, v = u + 2.2 * (scale - 1), v - middle
            self.xy[atom] = (x + u * cos - v * sin, y + u * sin + v * cos)
        for m in item:
            self.xy[m] = self._mean(self.members[m])
        self._finish(*ring)

    def _mean(self, atoms: Iterable[int]) -> Point:
        points = [self.xy[a] for a in atoms]
        return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)

    def _place_face(self, metal: int, middle: int, direction: float) -> None:
        """A ring seen at an angle, square to its bond to the metal, groups on it pointing away from its middle."""
        ring = self.members[middle]
        n = len(ring)
        radius = BOND / (2 * math.sin(math.pi / n))
        cos, sin = math.cos(direction), math.sin(direction)
        mx, my = self.xy[metal]
        height = RING_HEIGHT * max(1.0, self.stretch ** 0.5)
        cx, cy = mx + height * cos, my + height * sin
        self.xy[middle] = (cx, cy)
        heavy = [i for i in ring if any(o not in ring for o in self.near[i])]
        first = 90.0 if n % 2 else 0.0  # the lone corner of a five-ring away from the metal
        best = None
        for turn in range(n):
            corner = {atom: math.radians(first + 360.0 * (k + turn) / n) for k, atom in enumerate(ring)}
            # The biggest group at the side, a charge at the corner away from the metal.
            cost = sum(-abs(math.cos(corner[a])) * self._bulk(a, next(o for o in self.near[a] if o not in ring))
                       for a in heavy)
            cost -= 0.2 * sum(math.sin(corner[a]) for a in ring if self.mol.GetAtomWithIdx(a).GetFormalCharge())
            if best is None or cost < best[0] - 1e-6:
                best = (cost, corner)
        for atom, turn in best[1].items():
            u, v = radius * math.sin(turn) * SQUASH, radius * math.cos(turn)
            self.xy[atom] = (cx + u * cos - v * sin, cy + u * sin + v * cos)
        for atom in heavy:
            turn = best[1][atom]
            u, v = math.sin(turn) * SQUASH + 0.25, math.cos(turn)
            way = math.atan2(u * sin + v * cos, u * cos - v * sin)
            for other in self.near[atom]:
                if other not in self.xy:
                    self._hang(atom, other, way)

    # Everything else -----------------------------------------------------------------------------------

    def _branch(self, start: int, stop: int) -> Set[int]:
        found, todo = {start}, [start]
        while todo:
            for n in [*self.near[todo[-1]], *self.members.get(todo.pop(), ())]:
                if n != stop and n not in found:
                    found.add(n)
                    todo.append(n)
        return found

    def _hang(self, parent: int, node: int, direction: float) -> None:
        """Place the branch that starts at ``node``, its bond from ``parent`` pointing along ``direction``."""
        if node in self.xy:
            return
        branch = self._branch(node, parent)
        if parent in branch or branch & set(self.xy):
            raise ValueError("a ligand closes a ring outside the chelate core")
        if parent in self.metals or node in self.metals or node in self.members or parent in self.members:
            length = self._bond(parent, node)
        else:
            length = BOND * (self.reach if self._crowded_donor(parent) else 1.0)
        x, y = self.xy[parent]
        spot = (x + length * math.cos(direction), y + length * math.sin(direction))
        if node in self.members and self._ring_block(node) != set(self.members[node]):
            self._place_block(node, spot, direction)
        elif node in self.members:
            self.xy[node] = spot
            cos, sin = math.cos(direction), math.sin(direction)
            for atom, (u, v) in self._eta_shape(node).items():
                self.xy[atom] = (spot[0] + u * cos - v * sin, spot[1] + u * sin + v * cos)
            for atom in self.members[node]:
                self._finish(atom)
        elif not branch & (self.metals | set(self.members)):
            self._attach(parent, depict(self.mol, sorted([*branch, parent])) if parent < self.size
                         else depict(self.mol, sorted(branch)), node, spot, direction)
        else:
            self._place_block(node, spot, direction)

    def _crowded_donor(self, node: int) -> bool:
        """Whether a donor atom carries several groups, one of which branches."""
        groups = [n for n in self.near[node] if n not in self.metals]
        return len(groups) < len(self.near[node]) and len(groups) > 1 and any(len(self.near[n]) > 2 for n in groups)

    def _attach(self, parent: Optional[int], at: Dict[int, Point], node: int, spot: Point, direction: float) -> None:
        """Turn a drawn piece so that ``node`` stands on ``spot`` and faces back along ``direction``."""
        nx, ny = at[node]
        if parent in at:
            px, py = at[parent]
        else:
            cx = sum(p[0] for p in at.values()) / len(at)
            cy = sum(p[1] for p in at.values()) / len(at)
            px, py = (2 * nx - cx, 2 * ny - cy) if len(at) > 1 else (nx - 1.0, ny)
        turn = direction - math.atan2(ny - py, nx - px)
        cos, sin = math.cos(turn), math.sin(turn)
        axis = np.array([math.cos(direction), math.sin(direction)])
        atoms = [atom for atom in at if atom != parent]
        piece = np.array([((at[a][0] - nx) * cos - (at[a][1] - ny) * sin, (at[a][0] - nx) * sin + (at[a][1] - ny) * cos)
                          for a in atoms])
        others = np.array([p for a, p in self.xy.items() if a not in at]).reshape(-1, 2) - spot

        def room(points: np.ndarray) -> float:
            return float(np.linalg.norm(points[:, None] - others[None], axis=2).min()) if len(others) else math.inf

        if len(atoms) > 2:
            mirrored = 2 * np.outer(piece @ axis, axis) - piece
            if room(piece) < CLOSE and room(mirrored) > room(piece) + 0.1:
                piece = mirrored
        self.xy.update({a: (spot[0] + x, spot[1] + y) for a, (x, y) in zip(atoms, piece.tolist())})

    def _ring_block(self, node: int) -> Set[int]:
        """The atoms of the fused rings that an atom is in, or that hold an open eta-n ligand; itself at least."""
        block = set(self.members.get(node, [node]))
        rings = [set(r) for r in self.mol.GetRingInfo().AtomRings() if not set(r) & self.metals]
        block |= next((r for r in rings if block <= r), set())
        while True:
            more = next((r for r in rings if len(r & block) > 1 and not r <= block), None)
            if more is None:
                return block
            block |= more

    def _place_block(self, node: int, spot: Point, direction: float) -> None:
        """Place the core or ring system of ``node``, or ``node`` alone, then what hangs from it."""
        core = next((c for c in self.cores if node in c), None)
        if core:
            at = self._core_shape(core)
        else:
            middle = node if node in self.members else next((m for m in self.near[node] if m in self.members), None)
            ring = self._ring_block(node if middle is None else middle)
            if middle is not None and ring == set(self.members[middle]):
                at = {middle: (0.0, 0.0), **self._eta_shape(middle)}
            else:
                at = depict(self.mol, sorted(ring)) if len(ring) > 1 else {node: (0.0, 0.0)}
                if middle is not None:
                    held = [at[a] for a in self.members[middle]]
                    at[middle] = (sum(p[0] for p in held) / len(held), sum(p[1] for p in held) / len(held))
        self._attach(None, at, node, spot, direction)
        self._finish(*sorted(at, key=lambda n: (n not in self.metals, n)))

    def _finish(self, *nodes: int) -> None:
        """Hang what is still missing round each of these placed nodes."""
        for node in nodes:
            if node in self.metals:
                self._place_round(node)
                continue
            todo = [n for n in self.near[node] if n not in self.xy]
            if not todo:
                continue
            if node in self.members:
                self._hang(node, todo[0], self._open_face(node))
                continue
            placed = [n for n in self.near[node] if n in self.xy and n not in self.members]
            if len(placed) == 1 and len(todo) < 3 and len(placed) < len(self.near[node]) - len(todo):
                self._hang_from_eta(node, placed[0], todo)
                continue
            x, y = self.xy[node]
            taken = sorted(math.atan2(self.xy[n][1] - y, self.xy[n][0] - x) for n in self.near[node] if n in self.xy)
            gaps = [((taken[(k + 1) % len(taken)] - t) % (2 * math.pi) or 2 * math.pi, t) for k, t in enumerate(taken)]
            width, start = max(gaps)
            atom = self.mol.GetAtomWithIdx(node) if node < self.size else None
            bent = len(todo) == 1 and len(taken) == 1 and not (
                atom is not None and atom.GetHybridization() == Chem.HybridizationType.SP)
            directions = [start + math.radians(120)] if bent else self._shared(node, taken, start, width, len(todo))
            for n, direction in sorted(zip(todo, directions), key=lambda pair: len(self._branch(pair[0], node))):
                self._hang(node, n, direction)

    def _hang_from_eta(self, node: int, partner: int, todo: List[int]) -> None:
        """Hang groups on an end of an eta-n ligand at 120 degrees, a single one away from the metal.

        A double bond to ``partner`` that has a stated geometry decides the side.
        """
        x, y = self.xy[node]
        along = math.atan2(self.xy[partner][1] - y, self.xy[partner][0] - x)
        middle = next(m for m in self.near[node] if m in self.members)
        metal = self.xy.get(self.near[middle][0], self._mean(self.xy))
        ways = [along + math.radians(120), along - math.radians(120)]
        ways.sort(key=lambda way: -math.dist(metal, (x + math.cos(way), y + math.sin(way))))
        bond = self.mol.GetBondBetweenAtoms(node, partner)
        across = [n for n in self.near[partner] if n in self.xy and n != node and n not in self.members]
        stated = {Chem.BondStereo.STEREOZ: True, Chem.BondStereo.STEREOCIS: True,
                  Chem.BondStereo.STEREOE: False, Chem.BondStereo.STEREOTRANS: False}
        if across and bond is not None and bond.GetStereo() in stated:
            ends = set(bond.GetStereoAtoms())
            same = stated[bond.GetStereo()] ^ (todo[0] not in ends) ^ (across[0] not in ends)
            px, py = self.xy[partner]
            side = math.sin(math.atan2(self.xy[across[0]][1] - py, self.xy[across[0]][0] - px) - along)
            ways.sort(key=lambda way: (math.sin(way - along) * side > 0) != same)
        for n, way in zip(todo, ways):
            self._hang(node, n, way)

    def _open_face(self, middle: int) -> float:
        """Which way the metal of an alkene or allyl stands: square to it, away from what is already drawn."""
        chain = self._chain(self.members[middle])
        (ax, ay), (bx, by) = self.xy[chain[0]], self.xy[chain[-1]]
        x, y = self.xy[middle]
        cx, cy = self._mean(self.xy)
        if len(chain) > 2:  # the ends of an allyl lean towards the metal
            cx, cy = 2 * x - (ax + bx) / 2, 2 * y - (ay + by) / 2
        across = math.atan2(bx - ax, ay - by)
        away = (x - cx) * math.cos(across) + (y - cy) * math.sin(across)
        return across if away >= 0 else across + math.pi

    def _shared(self, node: int, taken: List[float], start: float, width: float, count: int) -> List[float]:
        """Directions for ``count`` groups in the open angle of a node; those of a donor lean away from the metal."""
        step = width / (count + 1)
        metal = next((n for n in self.near[node] if n in self.metals and n in self.xy), None)
        lean = math.radians(self.lean)
        if metal is None or len(taken) < 2 or count < 2 or step >= lean:
            return [start + step * (k + 1) for k in range(count)]
        x, y = self.xy[node]
        way = math.atan2(self.xy[metal][1] - y, self.xy[metal][0] - x)
        step = (width - lean) / count
        first = abs((way - start + math.pi) % (2 * math.pi) - math.pi) < 1e-6
        return [start + (lean + step * k if first else step * (k + 1)) for k in range(count)]

    def _turn_groups(self) -> None:
        """Turn all but the biggest group of each donor outside the cores to where they are farthest from the rest."""
        fixed = {n for core in self.cores for n in core} | self.metals | set(self.members)
        bonds = [{b.GetBeginAtomIdx(), b.GetEndAtomIdx()} for b in self.mol.GetBonds()]
        for donor in [n for n in sorted(self.near) if n not in fixed and self._crowded_donor(n)]:
            branches = sorted((sorted(self._branch(n, donor)) for n in self.near[donor] if n not in self.metals),
                              key=lambda branch: (len(branch), branch))
            if any(donor in branch or fixed & set(branch) for branch in branches):
                continue
            x, y = self.xy[donor]
            for branch in branches[:-1] * 2:
                own = set(branch)
                first = next(n for n in self.near[donor] if n in own)
                points = np.array([self.xy[a] for a in branch]) - (x, y)
                others = np.array([p for i, p in self.xy.items() if i not in own and i != donor]
                                  + [self._mean(bond) for bond in bonds if not bond & own]) - (x, y)
                start = math.atan2(self.xy[first][1] - y, self.xy[first][0] - x)
                taken = [math.atan2(self.xy[n][1] - y, self.xy[n][0] - x) for n in self.near[donor] if n != first]
                best = None
                for turn in (math.radians(step) for step in range(0, 360, 10)):
                    if max(math.cos(start + turn - way) for way in taken) > math.cos(math.radians(45)):
                        continue
                    cos, sin = math.cos(turn), math.sin(turn)
                    moved = points @ np.array([[cos, sin], [-sin, cos]])
                    room = float(np.linalg.norm(moved[:, None] - others[None], axis=2).min())
                    if best is None or room > best[0] + 1e-6:
                        best = (room, moved)
                if best is not None:
                    self.xy.update({a: (x + u, y + v) for a, (u, v) in zip(branch, best[1].tolist())})

    def draw(self, turned: bool = False) -> None:
        """Give the molecule its coordinates."""
        start = max((m for m in self.metals if any(m in core for core in self.cores) or
                     any(n in self.members for n in self.near[m])),
                    key=lambda m: (max((len(c) for c in self.cores if m in c), default=0), len(self.near[m]), -m))
        core = next((c for c in self.cores if start in c), None)
        if core:
            shape = self._core_shape(core)
            self.xy.update(shape)
            self._finish(start)
            self._finish(*sorted(shape, key=lambda n: (n not in self.metals, n)))
        else:
            self.xy[start] = (0.0, 0.0)
            self._finish(start)
        if turned:
            self._turn_groups()
        self._stand_up(start, core)
        set_coordinates(self.mol, {i: p for i, p in self.xy.items() if i < self.size})

    def _closed(self, core: List[int], metal: int) -> bool:
        """Whether the ligand goes all the way round the metal."""
        number = {n: k for k, n in enumerate(n for n in core if n != metal)}
        pairs = [(number[a], number[b]) for a in number for b in self.near[a] if a < b and b in number]
        donors = {number[n] for n in self.near[metal] if n in number}
        return any(donors <= {i for k in edges for i in pairs[k]} for edges in ring_systems(pairs))

    def _stand_up(self, metal: int, core: Optional[List[int]]) -> None:
        """Turn the drawing the usual way: a flat ring on top, else the chelate above the other ligands."""
        x, y = self.xy[metal]
        face = next((n for n in self.near[metal] if n in self.faces), None)
        bridge = [n for n in core or () if n in self.metals and n != metal]
        if face is not None and not bridge:
            way, target = (self.xy[face][0] - x, self.xy[face][1] - y), 90.0
        elif bridge:
            way, target = (self.xy[bridge[0]][0] - x, self.xy[bridge[0]][1] - y), 0.0
        elif core:
            donors = [n for n in self.near[metal] if n in core]
            angles = sorted(math.atan2(self.xy[n][1] - y, self.xy[n][0] - x) for n in donors)
            width, first = max(((angles[(k + 1) % len(angles)] - a) % (2 * math.pi), a) for k, a in enumerate(angles))
            way, target = (math.cos(first + width / 2), math.sin(first + width / 2)), -90.0
            if len(donors) > 2 and width < math.radians(BITE + 5) and self._closed(core, metal):
                donor = min(donors)  # a macrocycle has no top; its first donor goes there
                way = (x - self.xy[donor][0], y - self.xy[donor][1])
        else:
            first = next(n for n in self.near[metal] if n in self.members)
            pair = [n for n in self.dienes if first in self.dienes and self.dienes[n] == self.dienes[first]] or [first]
            cx, cy = self._mean(pair)
            way, target = (cx - x, cy - y), 0.0
        turn = math.radians(target) - math.atan2(way[1], way[0])
        cos, sin = math.cos(turn), math.sin(turn)
        for n, (u, v) in self.xy.items():
            self.xy[n] = ((u - x) * cos - (v - y) * sin, (u - x) * sin + (v - y) * cos)


def _starts(count: int, pairs: Sequence[Tuple[int, int]], metal: Sequence[bool]) -> List[np.ndarray]:
    """First guesses for :func:`_evened_out`: the bare graph, and the ligand alone with the metal amid its donors."""
    starts = [_start(count, pairs)]
    if sum(metal) == 1:
        centre = list(metal).index(True)
        alone = _start(count, [pair for pair in pairs if centre not in pair])
        donors = [a if b == centre else b for a, b in pairs if centre in (a, b)]
        alone[centre] = alone[donors].mean(axis=0) + (0.01, 0.0)
        starts.append(alone)
    return starts


def _strain(xy: np.ndarray, goal: Dict[Tuple[int, int], Tuple[float, float]], count: int) -> float:
    """How far the distances are from the wanted ones, atoms that come close to each other included."""
    gap = np.linalg.norm(xy[:, None] - xy[None], axis=2)
    total = sum(weight * (gap[pair] - distance) ** 2 for pair, (distance, weight) in goal.items())
    free = [(a, b) for a in range(count) for b in range(a) if (b, a) not in goal and gap[a, b] < APART]
    return float(total + sum(0.3 * (APART - gap[pair]) ** 2 for pair in free))


def _start(count: int, pairs: Sequence[Tuple[int, int]]) -> np.ndarray:
    """RDKit's depiction of the bare graph, a first guess for :func:`_evened_out`."""
    graph = Chem.RWMol()
    for _ in range(count):
        graph.AddAtom(Chem.Atom(0))
    for a, b in pairs:
        graph.AddBond(a, b, Chem.BondType.SINGLE)
    graph.UpdatePropertyCache(strict=False)
    Chem.FastFindRings(graph)
    rdDepictor.Compute2DCoords(graph)
    return np.array(graph.GetConformer().GetPositions())[:, :2]


def _evened_out(xy: np.ndarray, goal: Dict[Tuple[int, int], Tuple[float, float]], count: int,
                rounds: int = 400) -> np.ndarray:
    """Coordinates that keep the wanted distances best (stress majorization), other nodes kept apart."""
    target, weight = np.zeros((count, count)), np.zeros((count, count))
    for (a, b), (distance, strength) in goal.items():
        target[a, b] = target[b, a] = distance
        weight[a, b] = weight[b, a] = strength
    free = (weight == 0) & ~np.eye(count, dtype=bool)
    inverse, active = None, None
    for _ in range(rounds):
        gap = np.linalg.norm(xy[:, None] - xy[None], axis=2)
        close = free & (gap < APART)
        if active is None or (close != active).any():
            active = close
            w = np.where(close, 0.3, weight)
            d = np.where(close, APART, target)
            laplacian = np.diag(w.sum(axis=1)) - w
            inverse = np.linalg.inv(laplacian + 1.0 / count)
        pull = np.where(gap > 1e-9, w * d / np.maximum(gap, 1e-9), 0.0)
        moved = inverse @ ((np.diag(pull.sum(axis=1)) - pull) @ xy)
        if float(np.abs(moved - (xy - xy.mean(axis=0))).max()) < 1e-6:
            xy = moved
            break
        xy = moved
    return xy


def chelate_coordinates(mol: Any, hapto: Hapto = (), stretch: float = 1.0, lean: float = LEANS[0],
                        reach: float = 1.0, turned: bool = False) -> None:
    """Give ``mol`` 2D coordinates, the core of its complex first; metal bonds ``stretch`` times their usual length.

    ``lean`` is the least angle in degrees between a donor's bond to the metal and its groups outside the core,
    whose bonds are ``reach`` times the usual length where they are crowded.
    With ``turned`` the smaller groups of a donor that closes no ring stand where they have most room.
    ``hapto`` lists (metal, atoms of an eta-n ligand). ValueError when the complex has no such drawing.
    """
    if not chelate_metals(mol, hapto):
        raise ValueError("no metal has a chelate or an eta-n ligand")
    _Layout(mol, hapto, stretch, lean, reach).draw(turned)


def chelate_layouts(hapto: Hapto = (), longest: bool = False) -> List[Tuple[str, Callable[[Any], None]]]:
    """The layouts to choose from, the usual one first, each a function that gives a molecule coordinates.

    ``longest`` gives those with metal bonds longer than chemists like to draw them.
    """
    stretches = (LONGEST,) if longest else STRETCHES
    return [(f"metal bonds x{stretch}, groups on the donors x{reach} and {lean:g} degrees from them",
             partial(chelate_coordinates, hapto=hapto, stretch=stretch, lean=lean, reach=reach))
            for reach in REACHES for stretch in stretches for lean in LEANS] + [
        (f"metal bonds x{stretch}, small groups on the donors turned to where there is room",
         partial(chelate_coordinates, hapto=hapto, stretch=stretch, turned=True)) for stretch in stretches]


__all__ = ["chelate_layouts", "chelate_coordinates", "chelate_metals"]
