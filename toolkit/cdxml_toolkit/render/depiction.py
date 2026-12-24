"""Coordinates for a structure that has none: the one place every figure kind gets its layout from.

RDKit's templated layout comes first and is kept when it is clean. Otherwise it competes with RDKit's
layout without templates, CoordGen, and the layouts of :mod:`.cage_layout`; the drawing with the smallest
``penalty`` (see :mod:`..depiction_geometry`) that still reads back as the molecule wins.
"""
from __future__ import annotations

import math
from functools import partial
from typing import Any, Callable, Iterator, Optional, Sequence

import numpy as np
from rdkit import Chem
from rdkit.Chem import rdCoordGen, rdDepictor
from rdkit.Geometry import Point3D

from ..chemistry_semantics import is_metal
from ..depiction_geometry import Skeleton
from ..ligand_stereo import turn_chains
from . import cage_layout
from .cage_layout import BOND
from .declash import Candidate, choose

UNEVEN = 1.0          # a skeleton with a larger penalty is worth trying to improve
MANY_RINGS = 200      # more rings than this are the same macrocycle taken in different ways
TOUCHED = 6.0         # penalty of a group of a cage that ends at a bond of the cage, as if it were a bridge
REPEATS = 9           # times a layout of CoordGen has to come out the same
RIGHT_ANGLE = 5.0     # degrees four ligands may be off a cross that is turned upright
HYDROGEN_BOND = 1.0  # length of a bond to a hydrogen that is only shown, in bond lengths

# Skeletons that readers expect one way round: SMARTS and where its atoms go, in bond lengths.
_H = math.sqrt(3) / 2
CONVENTIONAL = (
    ("steroid", "[#6]1~[#6]~[#6]~[#6]~[#6]2~[#6]~1~[#6]1~[#6](~[#6]~[#6]~2)~[#6]2~[#6]~[#6]~[#6]~[#6]~2~[#6]~[#6]~1",
     ((0, 1), (-_H, .5), (-_H, -.5), (0, -1), (_H, -.5), (_H, .5), (2 * _H, 1), (3 * _H, .5), (3 * _H, -.5),
      (2 * _H, -1), (4 * _H, 1), (4 * _H + .95, .69), (4 * _H + 1.54, 1.5), (4 * _H + .95, 2.31), (4 * _H, 2),
      (3 * _H, 2.5), (2 * _H, 2))),
)


def positions(mol: Any) -> np.ndarray:
    return np.array(mol.GetConformer().GetPositions())[:, :2]


def place(mol: Any, xy: Any) -> None:
    """Give ``mol`` these 2D coordinates and no others."""
    conf = Chem.Conformer(mol.GetNumAtoms())
    conf.Set3D(False)
    for i, (x, y) in enumerate(np.asarray(xy, dtype=float).tolist()):
        conf.SetAtomPosition(i, Point3D(x, y, 0.0))
    mol.RemoveAllConformers()
    mol.AddConformer(conf, assignId=True)


def orient_like(mol: Any, atoms: Sequence[int], target: Any, step: float = 0.0) -> None:
    """Turn, and mirror if that fits better, so that ``atoms`` point the way ``target`` does.

    ``step`` (degrees) limits the turn to its multiples, so that straight bonds stay straight.
    """
    xy = positions(mol)
    centre = xy[list(atoms)].mean(axis=0)
    goal = np.asarray(target, dtype=float)
    goal = goal - goal.mean(axis=0)
    best = None
    for mirror in (1.0, -1.0):
        moved = (xy - centre) * (mirror, 1.0)
        x, y = moved[list(atoms)].T
        angle = math.atan2((x * goal[:, 1] - y * goal[:, 0]).sum(), (x * goal[:, 0] + y * goal[:, 1]).sum())
        if step:
            angle = math.radians(step) * round(math.degrees(angle) / step)
        cos, sin = math.cos(angle), math.sin(angle)
        moved = moved @ np.array([[cos, sin], [-sin, cos]])
        off = float(((moved[list(atoms)] - goal) ** 2).sum())
        if best is None or off < best[0] - 1e-6:
            best = (off, moved)
    place(mol, best[1])


def _upright_cross(mol: Any) -> None:
    """Turn a metal with four ligands at right angles so that they stand upright, or on the diagonals when none
    of them is a ring, by the smaller turn."""
    xy = positions(mol)
    for atom in mol.GetAtoms():
        if not is_metal(atom) or atom.GetDegree() != 4:
            continue
        centre, donors = xy[atom.GetIdx()], atom.GetNeighbors()
        ways = sorted(math.degrees(math.atan2(*(xy[d.GetIdx()] - centre)[::-1])) % 360 for d in donors)
        if any(abs((b - a) % 360 - 90) > RIGHT_ANGLE for a, b in zip(ways, ways[1:] + ways[:1])):
            continue
        rest = 0.0 if any(d.IsInRing() for d in donors) else 45.0
        turn = math.radians((rest - ways[0] + 45) % 90 - 45)
        cos, sin = math.cos(turn), math.sin(turn)
        place(mol, (xy - centre) @ np.array(((cos, sin), (-sin, cos))) + centre)
        return


def conventional(mol: Any) -> None:
    """Turn a skeleton of ``CONVENTIONAL`` or a square-planar metal the usual way round; leave any other
    molecule as it is."""
    for _, smarts, target in CONVENTIONAL:
        match = mol.GetSubstructMatch(Chem.MolFromSmarts(smarts))
        if match:
            rdDepictor.StraightenDepiction(mol)
            orient_like(mol, match, np.array(target) * BOND, step=30.0)
            return
    _upright_cross(mol)


def _rdkit(mol: Any, templates: bool) -> None:
    """RDKit's layout, or CoordGen's where RDKit would take minutes.

    A macrocycle through n para-phenylenes counts as 2^n equal rings, on either side of each. Only a smallest
    set of rings is kept of these.
    """
    if mol.GetRingInfo().NumRings() > MANY_RINGS:
        Chem.GetSSSR(mol)
        mol.SetBoolProp("_many_rings", True)
    if mol.HasProp("_many_rings"):
        _coordgen(mol)
        place(mol, cage_layout.arranged(mol, Skeleton.of(mol), [positions(mol) / BOND], -1.0, False)[0][1] * BOND)
    else:
        rdDepictor.Compute2DCoords(mol, useRingTemplates=templates)


def compute_coords(mol: Any, straighten: bool = False) -> None:
    """RDKit's layout with ring templates; ``straighten`` as in ``LayoutRules``."""
    _rdkit(mol, True)
    if straighten:
        rdDepictor.StraightenDepiction(mol)
    turn_chains(mol)
    conventional(mol)


def _coordgen(mol: Any) -> None:
    """CoordGen's coordinates, at RDKit's bond length instead of its own."""
    rdCoordGen.AddCoords(mol)
    xy = positions(mol)
    lengths = sorted(math.dist(xy[b.GetBeginAtomIdx()], xy[b.GetEndAtomIdx()]) for b in mol.GetBonds())
    if lengths:
        place(mol, xy * BOND / lengths[len(lengths) // 2])


def _steady_coordgen(mol: Any) -> None:
    """CoordGen's coordinates; ValueError when they differ from run to run, as they do for some strained rings.

    They follow the order of its atoms in memory. The copies are kept, so that no call gets the memory of the
    one before and with it the same layout.
    """
    _coordgen(mol)
    first, kept = positions(mol), []
    for _ in range(REPEATS):
        again = Chem.Mol(mol)
        kept.append((again, Chem.Mol(again)))
        _coordgen(again)
        if np.abs(positions(again) - first).max() > 0.01:
            raise ValueError("CoordGen gives this molecule another layout every time")


Layouts = Sequence[tuple[str, Callable[[Any], Any]]]
LAYOUTS: Layouts = (
    ("templates", partial(_rdkit, templates=True)),
    ("no templates", partial(_rdkit, templates=False)),
    ("coordgen", _steady_coordgen))


def _candidates(mol: Any, skeleton: Skeleton, rate: Callable[[Any], float], orient: Callable[[Any], None], extra: Layouts,
                layouts: Optional[Layouts]) -> Callable[[bool], Iterator[list[Candidate]]]:
    """``more(uneven)`` yields other layouts of ``mol``: those of the programs, then, a batch per 3D model of a
    cage, those of :mod:`.cage_layout`."""

    def rated(name: str, trial: Any, handicap: float) -> Candidate:
        return Candidate(name, trial, rate(trial) + handicap, cage_layout.ring_penalty(positions(trial) / BOND, skeleton))

    def more(uneven: bool) -> Iterator[list[Candidate]]:
        found, start = [], [positions(mol) / BOND]
        for name, layout in (*extra, *LAYOUTS) if layouts is None else layouts:
            trial = Chem.Mol(mol)
            try:
                layout(trial)
            except Exception:
                continue
            turn_chains(trial)
            if all(np.abs(positions(trial) / BOND - xy).max() > 0.05 for xy in start):
                start.append(positions(trial) / BOND)
            turned = Chem.Mol(trial)
            orient(turned)
            found.append(rated(name, turned, 0.2))
        if uneven and layouts is None:
            even = [skeleton.relaxed(xy) for xy in start]
            for xy in even:
                trial = Chem.Mol(mol)
                place(trial, xy * BOND)
                turn_chains(trial)
                rdDepictor.StraightenDepiction(trial)
                orient(trial)
                found.append(rated("evened out", trial, 0.5))
        yield found
        if layouts is None:
            # Another 3D model of a cage is asked for only while its drawings all leave two labels together or bonds
            # crossed. One poor start can lead the whole search astray, so the next model gets the given drawing
            # alone and the last one the others.
            pairs = list(zip(start, even)) if uneven else [(xy,) for xy in start]
            for seed, part in zip(cage_layout.MODELS, (pairs, pairs[:1], pairs[1:] or pairs)):
                found, starts = [], [xy for pair in part for xy in pair]
                for penalty, xy in cage_layout.arranged(mol, skeleton, starts, UNEVEN, uneven, seed):
                    trial = Chem.Mol(mol)
                    place(trial, xy * BOND)
                    orient(trial)
                    # The crowding of the groups, which is not counted in the other layouts, only half.
                    found.append(Candidate("rearranged", trial, (penalty + rate(trial)) / 2 + 0.3
                                           + TOUCHED * skeleton.touching(xy)))
                yield found

    return more


def improve(mol: Any, draw: Optional[Callable[[Any], str]] = None,
            orient: Callable[[Any], None] = conventional, tolerance: float = UNEVEN,
            extra: Layouts = (), layouts: Optional[Layouts] = None) -> Optional[str]:
    """Replace the coordinates of ``mol`` when its skeleton is uneven or its labels clash.

    ``draw`` turns the molecule into fragment XML and raises when it no longer reads back as the same
    molecule; without it only the skeleton is judged. ``orient`` turns a new layout the way it should
    stand. ``extra`` names more layouts to try, ``layouts`` the only ones allowed: functions that give a
    molecule coordinates. Returns what was changed, or None. ValueError when no layout shows the molecule.
    """
    if mol.GetNumAtoms() < 2 or not mol.GetNumConformers():
        return None
    skeleton = Skeleton.of(mol)

    def rate(trial: Any) -> float:
        return cage_layout.penalty(trial, positions(trial) / BOND, skeleton)

    return choose(mol, draw or (lambda m: None), rate, _candidates(mol, skeleton, rate, orient, extra, layouts), tolerance)


def declare_crossings(mol: Any) -> None:
    """Name every crossing of a finished drawing on its two bonds, as ``_over`` and ``_under``.

    A name holds on when the atoms and bonds are numbered anew.
    """
    marks: dict[tuple[int, str], list[str]] = {}
    for front, back in cage_layout.bonds_in_front(mol, positions(mol) / BOND, Skeleton.of(mol)):
        marks.setdefault((front, "_over"), []).append(f"{front}/{back}")
        marks.setdefault((back, "_under"), []).append(f"{front}/{back}")
    for (bond, side), names in marks.items():
        mol.GetBondWithIdx(bond).SetProp(side, " ".join(names))


def lay_out(mol: Any, draw: Optional[Callable[[Any], str]] = None, straighten: bool = False) -> Optional[str]:
    """Give ``mol`` its final 2D coordinates; see :func:`improve`."""
    compute_coords(mol, straighten)
    change = improve(mol, draw)
    declare_crossings(mol)
    return change


def display_hydrogens(mol: Any, written: Sequence[int] = (), fusion: bool = True) -> Any:
    """A copy of a molecule with 2D coordinates that shows the hydrogens a chemist would draw.

    ``written`` are atoms whose hydrogen the author spelled out as [H]. With ``fusion`` a stereocentre with
    bonds in small rings only gets its hydrogen as well where there is room, so the wedge falls on that bond and
    not on the skeleton. The new atoms follow the others, whose numbers do not change.
    """
    skeleton = Skeleton.of(mol)
    if not skeleton.rings and not written:
        return Chem.Mol(mol)
    xy = positions(mol)
    unit = float(np.median(np.linalg.norm(xy[skeleton.pairs[:, 0]] - xy[skeleton.pairs[:, 1]], axis=1)))
    wanted: list[int] = []
    in_ring = {frozenset(edge) for ring in skeleton.rings for edge in zip(ring, ring[1:] + ring[:1])}
    for atom in mol.GetAtoms():
        index = atom.GetIdx()
        inner = (fusion and atom.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED and atom.GetDegree() == 3
                 and all(frozenset((index, n.GetIdx())) in in_ring for n in atom.GetNeighbors()))
        if atom.GetTotalNumHs() == 1 and (inner or index in written):
            wanted.append(index)
    placed: dict[int, np.ndarray] = {}
    spots = {index: _free_spots(skeleton, xy, index, unit) for index in wanted}
    while spots:
        # The atom with the fewest clear spots chooses first, so that none takes the only one another has.
        index = min(spots, key=lambda i: (sum(clear for clear, _ in spots[i]), i))
        clear, spot = spots.pop(index)[0]
        if not clear and index not in written:
            continue
        placed[index] = spot
        xy = np.vstack([xy, spot])
        skeleton = Skeleton(len(xy), [*map(tuple, skeleton.pairs.tolist()), (index, len(xy) - 1)])
        for other in spots:
            if np.linalg.norm(xy[other] - spot) < 3 * unit:
                spots[other] = _free_spots(skeleton, xy, other, unit)
    if not placed:
        return Chem.Mol(mol)
    shown = Chem.AddHs(mol, onlyOnAtoms=sorted(placed))
    place(shown, np.vstack([positions(mol), *(placed[index] for index in sorted(placed))]))  # AddHs appends in atom order
    return shown


def _free_spots(skeleton: Skeleton, xy: np.ndarray, index: int, unit: float) -> list[tuple[bool, np.ndarray]]:
    """Where a hydrogen of atom ``index`` can stand, the best place first, and whether that place is clear."""
    own = (skeleton.pairs == index).any(axis=1)
    near = [b if a == index else a for a, b in skeleton.pairs[own].tolist()]
    angles = [math.atan2(*(xy[n] - xy[index])[::-1]) for n in near] or [0.0]
    others = np.array([i for i in range(len(xy)) if i != index])
    begins, ends = (xy[skeleton.pairs[~own, side]] for side in (0, 1))
    found = []
    for start in angles:
        gap = min(((other - start) % (2 * math.pi) for other in angles if other != start), default=2 * math.pi)
        way = start + gap / 2
        spot = xy[index] + HYDROGEN_BOND * unit * np.array([math.cos(way), math.sin(way)])
        room = min(float(np.linalg.norm(xy[others] - spot, axis=1).min()) / unit if len(others) else 9.0,
                   float(_distances(spot, begins, ends).min()) / unit if len(begins) else 9.0)
        inside = [len(ring) for ring in skeleton.rings if _encloses(xy[list(ring)], (spot + xy[index]) / 2)]
        crosses = bool(_meet(xy[index], spot, begins, ends).any())
        clear = room >= 0.6 and gap >= math.radians(75) and min(inside, default=6) >= 6 and not crosses
        # Rounded: among equal places the first bond of the atom decides, not the last digits.
        found.append(((not clear, crosses, len(inside), -round(min(room, 1.0), 2), -round(gap, 2)), clear, spot))
    return [(clear, spot) for _, clear, spot in sorted(found, key=lambda f: f[0])]


def _distances(p: np.ndarray, begins: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """From ``p`` to each of the segments between ``begins`` and ``ends``."""
    along = ends - begins
    t = np.clip(((p - begins) * along).sum(axis=1) / np.maximum((along * along).sum(axis=1), 1e-9), 0.0, 1.0)
    return np.linalg.norm(p - begins - t[:, None] * along, axis=1)


def _encloses(corners: np.ndarray, p: np.ndarray) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(corners, np.roll(corners, -1, axis=0)):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _meet(a: np.ndarray, b: np.ndarray, begins: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """Which of the segments between ``begins`` and ``ends`` the segment from ``a`` to ``b`` crosses."""
    def side(o, p, q):
        return ((p[..., 0] - o[..., 0]) * (q[..., 1] - o[..., 1]) - (p[..., 1] - o[..., 1]) * (q[..., 0] - o[..., 0]))

    return ((side(a, b, begins) * side(a, b, ends) < 0)
            & (side(begins, ends, a) * side(begins, ends, b) < 0))


__all__ = ["compute_coords", "conventional", "declare_crossings", "display_hydrogens", "improve", "lay_out", "orient_like"]
