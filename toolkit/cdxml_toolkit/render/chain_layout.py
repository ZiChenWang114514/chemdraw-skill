"""Flat coordinates for a polymer chain: the backbone runs from left to right."""
from __future__ import annotations

import math
from typing import Any

from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Geometry import Point2D

BOND = 1.5


def chain_coordinates(mol: Any, start: int, end: int) -> None:
    """Lay ``mol`` out with the path from atom ``start`` to ``end`` horizontal, substituents hanging off it.

    A backbone without rings is one zigzag; with rings RDKit's own depiction is turned instead.
    """
    path = Chem.GetShortestPath(mol, start, end)
    zigzag = {}
    if not any(mol.GetAtomWithIdx(i).IsInRing() for i in path):
        dx, dy = BOND * math.cos(math.radians(30)), BOND * math.sin(math.radians(30))
        zigzag = {atom: Point2D(k * dx, (k % 2) * dy) for k, atom in enumerate(path)}
    rdDepictor.Compute2DCoords(mol, canonOrient=False, coordMap=zigzag)
    conf = mol.GetConformer()
    a, b = conf.GetAtomPosition(start), conf.GetAtomPosition(end)
    if zigzag:
        return
    length = math.hypot(b.x - a.x, b.y - a.y) or 1.0
    cos, sin = (b.x - a.x) / length, (b.y - a.y) / length
    for i in range(mol.GetNumAtoms()):
        p = conf.GetAtomPosition(i)
        conf.SetAtomPosition(i, (cos * p.x + sin * p.y, cos * p.y - sin * p.x, 0.0))
