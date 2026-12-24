"""Coordinates for metals with four to six ligands: donors on the places of the usual drawing of their polyhedron.

A place is a site of :mod:`.metal_stereo`; the order that is drawn goes on the metal as its stereo tag, from which
the wedged and hashed bonds of an octahedron or a trigonal bipyramid follow.
Bidentate ligands take neighbouring places; each ligand keeps RDKit's own depiction and points outwards.
Distances are in RDKit's depiction unit (a bond is 1.5).
"""
from __future__ import annotations

import math
from functools import partial
from itertools import combinations, product
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, Union

from rdkit import Chem

from ..chemistry_semantics import has_metal_stereo, is_metal
from .metal_stereo import SQUARE_PLANAR, Order, Sphere, choose_order, set_tag, shape_of, tagged_order, with_hydrides
from .polydentate_layout import INSIDE, ChainView, chain_view, crossing_view, even_out, place_chains, view_rank
from .sandwich_layout import BOND, LIGAND_BOND, Point, branch_atoms, depict, hang, set_coordinates

CHARGED_BOND = 3.3  # metal to donor where the metal label carries a charge
CROWDED = 1.2  # how much longer the metal bonds of a chelate are whose donors carry two groups each
STRETCHES = (1.0, 1.25, 1.5, 1.9)  # lengths of the metal bonds to choose from
REACHES = (1.0, 1.2, 1.35, 1.7)  # and of the bonds from a chelate's donors to the groups outside its ring
SQUEEZE = 23  # degrees two ligands move towards each other, away from a crowded chelate


class View(NamedTuple):
    """A way to draw a polyhedron: the angle of each site, and the sites whose bonds lie in the plane."""
    angles: Tuple[int, ...]
    plain: Tuple[int, ...]


# The first view that has a place for every ligand is taken: a chelate needs places side by side, a double
# bond one in the plane.
VIEWS = {4: (View((45, 135, 225, 315), (0, 1, 2, 3)),),
         5: (View((90, 270, 0, 210, 150), (0, 1, 2)),),
         6: (View((90, 30, 330, 270, 210, 150), (0, 3)), View((90, 0, 315, 270, 180, 135), (0, 1, 3, 4)))}


# Five ligands with the ones at the left clear of wide groups below the metal.
RAISED_VIEW = View((90, 270, 0, 180, 135), (0, 1, 2))


def _ligands(mol: Any, metal: int) -> List[List[int]]:
    """The donor atoms of each ligand."""
    donors = [n.GetIdx() for n in mol.GetAtomWithIdx(metal).GetNeighbors()]
    out: List[List[int]] = []
    for donor in donors:
        if not any(donor in ligand for ligand in out):
            atoms = set(branch_atoms(mol, donor, metal))
            out.append([d for d in donors if d in atoms])
    return out


# A mer tridentate ligand lies in the plane, its middle donor on top; the other three places are below it.
PINCER_VIEW = View((90, 30, 225, 270, 150, 315), (0, 1, 3, 4))


def _pincer_view(mol: Any, metal: int, order: Order) -> Optional[View]:
    """The view for ``order`` when it has the donors of one tridentate ligand on the upper half of the plane."""
    ligands = sorted(_ligands(mol, metal), key=len)
    if len(order) != 6 or len(ligands[-1]) != 3 or len(ligands[-2]) > 2 or {order[k] for k in (0, 1, 4)} != set(ligands[-1]):
        return None
    middle = Chem.GetShortestPath(_free(mol, metal, ligands[-1]), order[1], order[4])
    others = [[order.index(d) for d in ligand] for ligand in ligands[:-1] if len(ligand) == 2]
    double = any(mol.GetBondBetweenAtoms(metal, order[k]).GetBondTypeAsDouble() > 1.5 for k in (2, 5))
    return PINCER_VIEW if (order[0] in middle and not double and all(3 in pair for pair in others)
                           and _free_pincer(mol, metal, order)[1]) else None


def _free_pincer(mol: Any, metal: int, order: Order) -> Tuple[Dict[int, Point], Optional[Point]]:
    """The tridentate ligand on its own, folded round a metal, and the place at the same distance from its donors.

    There is no such place when the donors lie on one line, as those of an open chain do.
    """
    middle, *ends = (order[k] for k in (0, 1, 4))
    at = _folded(_free(mol, metal, (middle, *ends)), branch_atoms(mol, middle, metal), middle, ends)
    (x, y), (ax, ay), (bx, by) = at[middle], at[ends[0]], at[ends[1]]
    ax, ay, bx, by = ax - x, ay - y, bx - x, by - y
    area = 2 * (ax * by - ay * bx)
    if abs(area) < 1e-3:
        return at, None
    a, b = ax * ax + ay * ay, bx * bx + by * by
    centre = x + (by * a - ay * b) / area, y + (ax * b - bx * a) / area
    free = _free(mol, metal, (middle, *ends))
    for end in ends:  # the group on a donor of an open chain (N-aryl) goes to the side away from the metal
        inner = Chem.GetShortestPath(free, end, middle)[1]
        for group in [n.GetIdx() for n in free.GetAtomWithIdx(end).GetNeighbors() if n.GetIdx() != inner]:
            if free.GetAtomWithIdx(end).GetDegree() == 2 and not free.GetBondBetweenAtoms(end, inner).IsInRing():
                turned = dict(at)
                _mirror(turned, at[inner], at[end], branch_atoms(free, group, end))
                at = max(at, turned, key=lambda trial: round(math.dist(trial[group], centre), 3))
    return at, centre


def _free(mol: Any, metal: int, donors: Sequence[int]) -> Any:
    """``mol`` with the bonds from the metal to ``donors`` taken away."""
    free = Chem.RWMol(mol)
    for donor in donors:
        free.RemoveBond(metal, donor)
    Chem.FastFindRings(free)
    return free


def _place_pincer(mol: Any, metal: int, order: Order, xy: Dict[int, Point], reach_out: float) -> None:
    """Put the tridentate ligand of :data:`PINCER_VIEW` round the metal, its middle donor on top.

    The ligand keeps the shape it has alone, folded over its single bonds until its donors come closest;
    the metal stands at the same distance from all three.
    """
    middle, *ends = (order[k] for k in (0, 1, 4))
    at, (mx, my) = _free_pincer(mol, metal, order)
    (x, y), (ax, ay), (bx, by) = at[middle], at[ends[0]], at[ends[1]]
    turn = math.pi / 2 - math.atan2(y - my, x - mx)
    cos, sin = math.cos(turn), math.sin(turn)
    flip = 1 if ((ax - bx) * cos - (ay - by) * sin) > 0 else -1  # the first end goes to the right
    for i, (px, py) in at.items():
        dx, dy = px - mx, py - my
        xy[i] = (flip * (dx * cos - dy * sin), dx * sin + dy * cos)
    for donor, outside in _outside_chelate(mol, metal, (middle, *ends)):
        _fan_out(mol, metal, donor, outside, xy, reach_out)


def _folded(free: Any, atoms: Sequence[int], middle: int, ends: Sequence[int]) -> Dict[int, Point]:
    """RDKit's depiction of a free ligand, mirrored over single bonds so that both ends come close to the middle."""
    at = depict(free, atoms)
    for end in ends:
        path = Chem.GetShortestPath(free, middle, end)
        turns = [(a, b, branch_atoms(free, b, a)) for a, b in zip(path, path[1:-1])
                 if not free.GetBondBetweenAtoms(a, b).IsInRing()]
        best = None
        for chosen in product((False, True), repeat=min(len(turns), 6)):
            trial = dict(at)
            for wanted, (a, b, branch) in zip(chosen, turns):
                if wanted:
                    _mirror(trial, trial[a], trial[b], branch)
            far = round(sum(math.dist(trial[end], trial[other]) for other in (middle, *ends)), 3)
            if best is None or far < best[0]:
                best = (far, trial)
        at = best[1]
    return at


def _mirror(at: Dict[int, Point], a: Point, b: Point, atoms: Sequence[int]) -> None:
    """Mirror ``atoms`` over the line through ``a`` and ``b``."""
    ux, uy = b[0] - a[0], b[1] - a[1]
    for i in atoms:
        px, py = at[i][0] - a[0], at[i][1] - a[1]
        k = 2 * (px * ux + py * uy) / (ux * ux + uy * uy)
        at[i] = (a[0] + k * ux - px, a[1] + k * uy - py)


def _side_by_side(view: View, a: int, b: int) -> bool:
    round_ = sorted(range(len(view.angles)), key=lambda site: view.angles[site])
    return abs(round_.index(a) - round_.index(b)) in (1, len(round_) - 1)


def _arrangement(mol: Any, metal: int, geometry: Optional[str]) -> Tuple[Union[View, ChainView, None], Order]:
    """The view that shows the complex best, and the donors in the order of its sites.

    There is no view for a ligand whose chelate rings cannot all lie side by side.
    """
    sphere = Sphere(mol, metal)
    size, half = len(sphere.donors), len(sphere.donors) // 2
    if max(map(len, sphere.ligands)) > 2:
        def chain_cost(order: Order) -> tuple:
            """Unasked, a ligand with four or more donors lies in one plane as far as it can."""
            flat = sum(sphere.trans(order, *pair) for ligand in sphere.ligands if len(ligand) > 3 for pair in combinations(ligand, 2))
            return _pincer_view(mol, metal, order) is None, chain_view(sphere, order) is None, -flat, view_rank(sphere, order)

        order = choose_order(sphere, geometry, chain_cost)
        return _pincer_view(mol, metal, order) or chain_view(sphere, order), order
    bulk = {d: len(branch_atoms(mol, d, metal)) for d in sphere.donors}
    carbon = {d for d in sphere.donors if mol.GetAtomWithIdx(d).GetAtomicNum() == 6}
    double = {d for d in sphere.donors if mol.GetBondBetweenAtoms(metal, d).GetBondTypeAsDouble() > 1.5}
    pairs = [frozenset(ligand) for ligand in sphere.ligands if len(ligand) == 2]
    phosphines = set(_like_phosphines(mol, metal))
    three_pairs = size == 6 and all(list(sphere.classes.values()).count(c) == 2 for c in sphere.classes.values())

    def cost(order: Order) -> tuple:
        """Unasked, the usual isomer: two phosphines trans (cis beside two carbon donors), strong carbon donors not trans to each other, several
        chelates cis or fac, and of three pairs like donors trans; then chelates at the sides, if there is room, and bulky ligands apart."""
        site = {d: k for k, d in enumerate(order)}
        across = [(order[k], order[k + half]) for k in range(half)] if size != 5 else [order[:2]]
        return (bool(phosphines) and any({a, b} == phosphines for a, b in across) == (len(carbon) == 2),
                size == 6 and sum({a, b} <= carbon for a, b in across),
                -sum(sphere.classes[a] == sphere.classes[b] for a, b in across) if three_pairs
                else bool({"trans", "mer"} & set(sphere.words(order))),
                size == 6 and any({site[d] for d in pair} & {0, half} for pair in pairs),
                sum(min(bulk[order[k]], bulk[order[k - 1]]) for k in range(size)
                    if {order[k], order[k - 1]} not in pairs),
                sum(-bulk[order[k]] for k in (0, half)))

    problem: Optional[ValueError] = None
    for view in VIEWS[size]:
        def allowed(order: Order) -> bool:
            return (all(order.index(d) in view.plain for d in double)
                    and all(_side_by_side(view, *map(order.index, pair)) for pair in pairs))
        try:
            return view, choose_order(sphere, geometry, cost, allowed)
        except ValueError as exc:
            problem = problem or exc
    raise problem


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
    for donor in ends:
        substituents = [n.GetIdx() for n in mol.GetAtomWithIdx(donor).GetNeighbors() if n.GetIdx() != metal]
        outside = [i for i in substituents if not set(ends) & set(branch_atoms(mol, i, donor)[1:] + [i])]
        out += [(donor, outside)] if len(outside) == 2 and len(substituents) == 3 else []
    return out


def _fused_backbone(mol: Any, metal: int, ends: Sequence[int]) -> bool:
    """Whether fused rings alone join the two donors, so that the ligand cannot bend round the metal."""
    free = _free(mol, metal, ends)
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


def _like_phosphines(mol: Any, metal: int) -> Tuple[int, ...]:
    """The two like phosphines of a square-planar complex with four separate ligands, or nothing.

    They stand trans unless something says otherwise, and cis when the other two ligands are carbon donors: two
    aryl groups are never trans for long, and only cis can they leave together. A complex of phosphines and CO alone is tetrahedral.
    """
    atom = mol.GetAtomWithIdx(metal)
    if atom.GetAtomicNum() not in SQUARE_PLANAR or atom.GetDegree() != 4 or max(map(len, _ligands(mol, metal))) > 1:
        return ()
    others = [n for n in atom.GetNeighbors() if n.GetAtomicNum() != 15]
    phosphines = tuple(n.GetIdx() for n in atom.GetNeighbors() if n.GetAtomicNum() == 15)
    if len(others) != 2 or all(n.GetDegree() == 2 and any(o.GetAtomicNum() == 8 and o.GetDegree() == 1
                                                          for o in n.GetNeighbors()) for n in others):
        return ()
    classes = Sphere(mol, metal).classes
    return phosphines if classes[phosphines[0]] == classes[phosphines[1]] else ()


def _needs_places(mol: Any, metal: int) -> bool:
    """An octahedron or a stated isomer needs its places, and so do a chelate whose donors carry two groups each
    and a pair of like phosphines."""
    atom = mol.GetAtomWithIdx(metal)
    if max(map(len, _ligands(mol, metal))) > 2:
        return shape_of(atom) is not None or atom.GetDegree() == 6
    return (atom.GetDegree() == 6 or shape_of(atom) is not None or bool(_like_phosphines(mol, metal))
            or any(_outside_chelate(mol, metal, ligand) for ligand in _ligands(mol, metal) if len(ligand) == 2))


def coordination_metal(mol: Any, geometry: Optional[str] = None) -> Optional[int]:
    """The metal this layout is for: the one ``geometry`` is about, or one with chelates RDKit tangles."""
    metals = [a.GetIdx() for a in mol.GetAtoms() if is_metal(a) and (a.GetDegree() in (4, 6) or shape_of(a))]
    if geometry is None:
        metals = [m for m in metals if _needs_places(mol, m)]
    elif len(metals) != 1:
        raise ValueError(f"geometry {geometry!r} needs exactly one metal with four or six ligand atoms bonded to it; "
                         f"this structure has {len(metals)}")
    return metals[0] if len(metals) == 1 else None


def settle_isomer(mol: Any, geometry: Optional[str] = None) -> Optional[int]:
    """Give the metal that ``geometry`` is about its stereo tag; returns the metal when this layout has a view for it.

    ValueError, saying what fits, when ``geometry`` cannot be.
    """
    for atom in mol.GetAtoms():
        tagged_order(atom)  # a tag that does not fit its metal is refused
    metal = coordination_metal(mol, geometry)
    if metal is None:
        return None
    view, order = _arrangement(mol, metal, geometry)
    if view or geometry or shape_of(mol.GetAtomWithIdx(metal)):
        set_tag(mol.GetAtomWithIdx(metal), order)
    return metal if view else None


def settled_smiles(smiles: str, geometry: Optional[str] = None) -> str:
    """``smiles`` with the stereo tag of the isomer that is drawn; unchanged when no layout here is for it."""
    mol = with_hydrides(Chem.MolFromSmiles(smiles))
    settle_isomer(mol, geometry)
    return Chem.MolToSmiles(mol, canonical=False) if has_metal_stereo(mol) else smiles


def stated_isomer(smiles: str, geometry: Optional[str] = None) -> Optional[tuple]:
    """What tells the isomer of a complex from its others, when its stereo tag or ``geometry`` states one."""
    mol = with_hydrides(Chem.MolFromSmiles(smiles))
    if geometry is None and not has_metal_stereo(mol):
        return None
    settle_isomer(mol, geometry)
    return tuple(sorted(Sphere(mol, a.GetIdx()).key(tagged_order(a)) for a in mol.GetAtoms() if shape_of(a)))


def crossing_layouts(mol: Any, geometry: Optional[str] = None) -> List[Tuple[str, Callable[[Any], None]]]:
    """Layouts for a six-coordinate metal whose chelate rings cannot all lie side by side: a few cross."""
    metals = [a.GetIdx() for a in mol.GetAtoms() if is_metal(a) and a.GetDegree() == 6]
    if len(metals) != 1 or max(map(len, _ligands(mol, metals[0]))) < 3:
        return []
    return [(f"crossing chelate rings, metal bonds x{stretch}",
             partial(_with_crossings, metal=metals[0], geometry=geometry, stretch=stretch)) for stretch in STRETCHES]


def five_ligand_layouts(mol: Any) -> List[Tuple[str, Callable[[Any], None]]]:
    """Layouts for a metal with five separate ligands and no stated isomer, such as Grubbs' catalysts.

    The alkylidene stands at the right, the two halides (or the smallest ligands) at the left and the other two,
    as a rule neutral donors, above and below. The bonds stay plain.
    """
    metals = [a.GetIdx() for a in mol.GetAtoms() if is_metal(a) and a.GetDegree() == 5 and not shape_of(a)]
    if len(metals) != 1 or len(_ligands(mol, metals[0])) != 5:
        return []
    metal = metals[0]
    bonds = {n.GetIdx(): mol.GetBondBetweenAtoms(metal, n.GetIdx()) for n in mol.GetAtomWithIdx(metal).GetNeighbors()}
    bulk = {donor: len(branch_atoms(mol, donor, metal)) for donor in bonds}
    rest = sorted(bonds, key=lambda d: (bonds[d].GetBondType() != Chem.BondType.SINGLE, bulk[d], d))
    double = [d for d in rest if bonds[d].GetBondTypeAsDouble() > 1.5]
    right = min(double, key=bulk.get) if double else rest[2]
    rest.remove(right)
    left, across = rest[:2], rest[2:]
    return [(f"five ligands, metal bonds x{stretch}{', upside down' * (ends != across)}{', left ones raised' * raised}",
             partial(_place, metal=metal, order=(*ends, right, *left), view=view, stretch=stretch))
            for stretch in STRETCHES for raised, view in enumerate((VIEWS[5][0], RAISED_VIEW)) for ends in (across, across[::-1])]


def _with_crossings(mol: Any, metal: int, geometry: Optional[str], stretch: float) -> None:
    sphere = Sphere(mol, metal)
    order = choose_order(sphere, geometry, lambda order: crossing_view(sphere, order)[0])
    _place(mol, metal, order, crossing_view(sphere, order)[1], stretch)


def other_layouts(mol: Any, metal: int, geometry: Optional[str] = None) -> List[Tuple[str, Callable[[Any], None]]]:
    """More layouts to choose from when the first one is not clear, each a function that gives coordinates."""
    chelates = [ligand for ligand in _ligands(mol, metal) if len(ligand) in (2, 3)]
    grouped = any(_outside_chelate(mol, metal, ligand) for ligand in chelates)
    fused = any(_fused_backbone(mol, metal, ligand) for ligand in chelates if len(ligand) == 2)
    evened = [(f"metal bonds x{stretch}, ligands evened out",
               partial(coordination_coordinates, metal=metal, geometry=geometry, stretch=stretch, even=True))
              for stretch in STRETCHES] if chelates and mol.GetAtomWithIdx(metal).GetDegree() == 6 else []
    return [(f"metal bonds x{stretch}, groups on the donors x{reach_out}{', rigid ligand' * rigid}",
             partial(coordination_coordinates, metal=metal, geometry=geometry, stretch=stretch, reach_out=reach_out,
                     rigid=rigid))
            for rigid in ((False, True) if fused else (False,)) for reach_out in (REACHES if grouped else (1.0,))
            for stretch in STRETCHES if (rigid, reach_out, stretch) != (False, 1.0, 1.0)] + evened


def coordination_coordinates(mol: Any, metal: int, geometry: Optional[str] = None, stretch: float = 1.0,
                             reach_out: float = 1.0, rigid: bool = False, even: bool = False) -> None:
    """Give ``mol`` 2D coordinates with ``metal`` in the middle, its bonds ``stretch`` times their usual length.

    The groups on the donors of a chelate stand off by ``reach_out`` times a usual bond, clear of its backbone.
    ``rigid`` draws a chelate whose donors are joined by fused rings in the shape of the free ligand.
    ``even`` lets springs move the parts of all chelates out of each other's way.
    """
    view, order = _arrangement(mol, metal, geometry)
    set_tag(mol.GetAtomWithIdx(metal), order)
    _place(mol, metal, order, view, stretch, reach_out, rigid, even)


def _place(mol: Any, metal: int, order: Order, view: Union[View, ChainView], stretch: float, reach_out: float = 1.0,
           rigid: bool = False, even: bool = False) -> None:
    """Give ``mol`` the coordinates of ``order`` in ``view``; the options are those of :func:`coordination_coordinates`."""
    places, length = view.angles, LIGAND_BOND
    if mol.GetAtomWithIdx(metal).GetFormalCharge():  # the charge fills the metal's upper right corner
        places, length = tuple(angle + 45 * (len(order) == 4) for angle in places), CHARGED_BOND
    elif isinstance(view, ChainView):  # the labels of its amine donors would hide the wedges
        length = CHARGED_BOND
    xy: Dict[int, Point] = {metal: (0.0, 0.0)}
    ligands = _ligands(mol, metal)
    length *= stretch
    crowded = next((ligand for ligand in ligands if len(ligand) == 2 and _outside_chelate(mol, metal, ligand)), None)
    if len(order) == 4 and crowded and len(ligands) == 3:  # the other two ligands make room for the chelate's groups
        first = next(k for k in range(4) if {order[k], order[k - 3]} == set(crowded))
        places = tuple(places[k] + {2: SQUEEZE, 3: -SQUEEZE}.get((k - first) % 4, 0) for k in range(4))
    if view is PINCER_VIEW:
        _place_pincer(mol, metal, order, xy, reach_out)
    for donor, angle in zip(order, places):
        ligand = next(ligand for ligand in ligands if donor in ligand)
        if donor in xy or len(ligand) > 2:
            continue
        if len(ligand) == 1:
            inside = isinstance(view, ChainView) and order.index(donor) in view.inside
            hang(mol, metal, donor, math.radians(angle), xy, length * (INSIDE if inside else 1))
        else:
            other = next(d for d in ligand if d != donor)
            _place_chelate(mol, metal, (donor, other), (angle, places[order.index(other)]), xy, length,
                           reach_out, rigid)
    if isinstance(view, ChainView):
        place_chains(mol, metal, order, view, xy, length)
    if even:
        even_out(mol, metal, xy)
    set_coordinates(mol, xy)


__all__ = ["coordination_coordinates", "coordination_metal", "crossing_layouts", "five_ligand_layouts", "other_layouts", "settle_isomer",
           "settled_smiles", "stated_isomer"]
