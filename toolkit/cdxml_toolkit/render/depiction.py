"""Coordinates for a structure that has none: the one place every figure kind gets its layout from.

RDKit's templated layout comes first and is kept when it is clean. Otherwise it competes with RDKit's
layout without templates, CoordGen, each of these evened out, and a view of a 3D model; the drawing
with the smallest ``penalty`` (see :mod:`..depiction_geometry`) that still reads back as the molecule wins.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Optional, Sequence

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem, rdCoordGen, rdDepictor
from rdkit.Geometry import Point3D

from ..depiction_geometry import Skeleton
from ..chemistry_semantics import ATROPISOMERS
from ..ligand_stereo import turn_chains
from .declash import Candidate, choose

BOND = 1.5            # Angstrom, RDKit's depiction bond length
UNEVEN = 1.0          # a skeleton with a larger penalty is worth trying to improve
UNREADABLE = 2.5      # above this, views of a 3D model are tried as well
VIEWS = 300           # directions from which the 3D model is looked at
BEST_VIEWS = 4        # of these, how many are evened out
HYDROGEN_BOND = 1.0  # length of a bond to a hydrogen that is only shown, in bond lengths
LARGEST_MODEL = 80    # heavy atoms; embedding a larger molecule takes too long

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


def conventional(mol: Any) -> None:
    """Turn a skeleton of ``CONVENTIONAL`` the usual way round; leave any other molecule as it is."""
    for _, smarts, target in CONVENTIONAL:
        match = mol.GetSubstructMatch(Chem.MolFromSmarts(smarts))
        if match:
            rdDepictor.StraightenDepiction(mol)
            orient_like(mol, match, np.array(target) * BOND, step=30.0)
            return


def compute_coords(mol: Any, straighten: bool = False) -> None:
    """RDKit's layout with ring templates; ``straighten`` as in ``LayoutRules``."""
    rdDepictor.Compute2DCoords(mol, useRingTemplates=True)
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


Layouts = Sequence[tuple[str, Callable[[Any], Any]]]
LAYOUTS: Layouts = (
    ("templates", lambda m: rdDepictor.Compute2DCoords(m, useRingTemplates=True)),
    ("no templates", rdDepictor.Compute2DCoords),
    ("coordgen", _coordgen))


def _candidates(mol: Any, skeleton: Skeleton, orient: Callable[[Any], None], extra: Layouts,
                layouts: Optional[Layouts]) -> Callable[[bool], list[Candidate]]:
    """``more(uneven)`` lists other layouts of ``mol``; the costly ones only when its skeleton is uneven."""

    def rated(name: str, trial: Any, handicap: float) -> Candidate:
        return Candidate(name, trial, skeleton.measure(positions(trial)).penalty + handicap)

    def more(uneven: bool) -> list[Candidate]:
        found, start = [], [mol]
        for name, layout in (*extra, *LAYOUTS) if layouts is None else layouts:
            trial = Chem.Mol(mol)
            try:
                layout(trial)
            except Exception:
                continue
            turn_chains(trial)
            start.append(trial)
            turned = Chem.Mol(trial)
            orient(turned)
            found.append(rated(name, turned, 0.2))
        if not uneven or layouts is not None:
            return found

        def evened(name: str, xy: np.ndarray) -> None:
            trial = Chem.Mol(mol)
            place(trial, skeleton.relaxed(xy) * BOND)
            turn_chains(trial)
            rdDepictor.StraightenDepiction(trial)
            orient(trial)
            found.append(rated(name, trial, 0.5))

        for trial in start:
            evened("evened out", positions(trial))
        if min(c.penalty for c in found) > UNREADABLE:
            for view in _views_of_model(mol, skeleton):
                trial = Chem.Mol(mol)
                place(trial, view * BOND)
                turn_chains(trial)
                orient(trial)
                found.append(rated("3D view", trial, 0.5))
                evened("3D view evened out", view)
        return found

    return more


def _views_of_model(mol: Any, skeleton: Skeleton) -> list[np.ndarray]:
    """The clearest flat views of a 3D model, in bond lengths; none when no model can be made."""
    if mol.GetNumAtoms() > LARGEST_MODEL:
        return []
    try:
        model = Chem.AddHs(mol)
        # Either way round an axis gives the same views, and the wedge is chosen for the view. The embedding of
        # a given axis often fails.
        for bond in model.GetBonds():
            if bond.GetStereo() in ATROPISOMERS:
                bond.SetStereo(Chem.BondStereo.STEREONONE)
                for end in (bond.GetBeginAtom(), bond.GetEndAtom()):
                    for near in end.GetBonds():
                        near.SetBondDir(Chem.BondDir.NONE)
        settings = AllChem.ETKDGv3()
        settings.randomSeed, settings.maxIterations = 7, 20
        if AllChem.EmbedMolecule(model, settings) != 0:
            return []
        if AllChem.MMFFHasAllMoleculeParams(model):
            AllChem.MMFFOptimizeMolecule(model)
    except Exception:  # an element or valence the 3D methods do not know
        return []
    points = np.array(model.GetConformer().GetPositions())[:mol.GetNumAtoms()]
    points = (points - points.mean(axis=0)) / BOND
    random = np.random.default_rng(1)  # fixed, so a structure is always drawn the same
    views = [(points @ np.linalg.qr(random.normal(size=(3, 3)))[0].T)[:, :2] for _ in range(VIEWS)]
    return sorted(views, key=lambda view: skeleton.measure(view).penalty)[:BEST_VIEWS]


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
    return choose(mol, draw or (lambda m: None), lambda m: skeleton.measure(positions(m)).penalty,
                  _candidates(mol, skeleton, orient, extra, layouts), tolerance)


def lay_out(mol: Any, draw: Optional[Callable[[Any], str]] = None, straighten: bool = False) -> Optional[str]:
    """Give ``mol`` its final 2D coordinates; see :func:`improve`."""
    compute_coords(mol, straighten)
    return improve(mol, draw)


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
    spots: dict[int, np.ndarray] = {}
    in_ring = {frozenset(edge) for ring in skeleton.rings for edge in zip(ring, ring[1:] + ring[:1])}
    for atom in mol.GetAtoms():
        index = atom.GetIdx()
        inner = (fusion and atom.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED and atom.GetDegree() == 3
                 and all(frozenset((index, n.GetIdx())) in in_ring for n in atom.GetNeighbors()))
        if atom.GetTotalNumHs() != 1 or not (inner or index in written):
            continue
        spot, clear = _free_spot(skeleton, xy, index, unit)
        if clear or index in written:
            spots[index] = spot
            xy = np.vstack([xy, spot])
            skeleton = Skeleton(len(xy), [*map(tuple, skeleton.pairs.tolist()), (index, len(xy) - 1)])
    if not spots:
        return Chem.Mol(mol)
    shown = Chem.AddHs(mol, onlyOnAtoms=list(spots))
    place(shown, xy)
    # AddHs appends in atom order, as the spots were found.
    return shown


def _free_spot(skeleton: Skeleton, xy: np.ndarray, index: int, unit: float) -> tuple[np.ndarray, bool]:
    """Where a hydrogen of atom ``index`` stands best, and whether that spot is clear."""
    near = [b if a == index else a for a, b in skeleton.pairs.tolist() if index in (a, b)]
    angles = sorted(math.atan2(*(xy[n] - xy[index])[::-1]) for n in near) or [0.0]
    others = np.array([i for i in range(len(xy)) if i != index])
    bonds = [p for p in skeleton.pairs.tolist() if index not in p]
    best = None
    for k, start in enumerate(angles):
        gap = (angles[(k + 1) % len(angles)] - start) % (2 * math.pi) or 2 * math.pi
        way = start + gap / 2
        spot = xy[index] + HYDROGEN_BOND * unit * np.array([math.cos(way), math.sin(way)])
        room = min(float(np.linalg.norm(xy[others] - spot, axis=1).min()) / unit if len(others) else 9.0,
                   min((_distance(spot, xy[a], xy[b]) for a, b in bonds), default=9.0 * unit) / unit)
        inside = [len(ring) for ring in skeleton.rings if _encloses(xy[list(ring)], (spot + xy[index]) / 2)]
        crosses = any(_meet(xy[index], spot, xy[a], xy[b]) for a, b in bonds)
        clear = room >= 0.6 and gap >= math.radians(75) and min(inside, default=6) >= 6 and not crosses
        score = (clear, -crosses, -len(inside), min(room, 1.0), gap)
        if best is None or score > best[0]:
            best = (score, spot)
    return best[1], best[0][0]


def _distance(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    along = b - a
    t = min(1.0, max(0.0, float((p - a) @ along) / max(float(along @ along), 1e-9)))
    return float(np.linalg.norm(p - a - t * along))


def _encloses(corners: np.ndarray, p: np.ndarray) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(corners, np.roll(corners, -1, axis=0)):
        if (y1 > p[1]) != (y2 > p[1]) and p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _meet(a, b, c, d) -> bool:
    def side(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


__all__ = ["compute_coords", "conventional", "display_hydrogens", "improve", "lay_out", "orient_like"]
