"""Six-membered transition states in perspective: chair, boat, and the endo or exo Diels-Alder boat.

A model is built in three dimensions, because the stereochemistry and the picture both follow from it.
The six reacting atoms take the ideal positions of the shape. Every way of putting their substituents
into the free positions is tried; those that keep the configuration of the substrates, give the
configuration of the products and obey the brief are left, and the least crowded one is taken. The
model is then turned until its projection is easy to read, seen from slightly above, so that the lower
side of the ring is the front. ``configuration`` works back from positions to the products, for the
model and again for the finished drawing.

Atoms of the model are numbered through all substrates. Lengths are in units of a normal bond.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from itertools import combinations, product
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
from rdkit import Chem
from rdkit.Chem import rdDepictor

from ..chemistry_semantics import is_metal
from ..publication.house_styles import ABBREVIATIONS, group_matches

SHAPES = ("chair", "boat", "endo", "exo")
POSITIONS = ("axial", "equatorial", "endo", "exo")
SIDE = 1.7                  # ring bonds are longer than the others, so that neighbouring labels stay apart
FUSED = 1.35                # the same for the rings that share a side with the reacting ring
PARTIAL = 1.45              # a bond being made or broken, relative to a ring bond
METAL = 0.35                # how far a metal in the ring is drawn out of its corner, relative to a ring bond;
                            # the other bonds to it are longer by the same share
TETRAHEDRAL = math.radians(54.75)
FLAT = math.radians(78.0)   # diene and dienophile are still nearly flat
CHAIR_VIEWS = (17.0, 22.0, 28.0, 34.0)        # degrees above the ring from which it is seen
BOAT_VIEWS = (*CHAIR_VIEWS, 40.0, 46.0)       # a boat, Diels-Alder complexes included, needs a higher view
DROPS = (1.4, 1.8, 2.2)     # how far below the diene the dienophile lies, relative to a ring bond
HYDROGEN = 0.61             # length of a bond to a drawn hydrogen
SEEN, FORESHORTENED = 0.92, 0.3   # a bond to an end atom is drawn at least this long, unless it is almost end-on
REACH = {1: 0.5, 2: 1.2, 3: 1.85, 4: 2.2, 5: 2.6}   # how far apart the ends of a bridge of n atoms may start
ELECTROPOSITIVE = {3, 4, 5, 11, 12, 13, 14, 19, 20}   # besides the metals, what an oxygen loses on work-up
LABELS = tuple(name for name, entry in ABBREVIATIONS.items() if not entry[1].startswith("<-"))


class ShapeError(ValueError):
    """The transition state asked for cannot be drawn; the message says why."""


@dataclass
class Reaction:
    """One reacting ring over all substrates."""
    mol: Any                      # the substrates in one molecule, Kekule form, ring atoms with explicit hydrogens
    ring: list[int]               # the six atoms in order
    changes: list[int]            # change of bond order of each side (ring[k] to ring[k + 1])
    made: list[int]               # sides that are not bonds yet
    products: Any = None          # ``mol`` with the changed bonds, no configuration at the ring atoms
    substituents: dict[int, list[int]] = field(default_factory=dict)
    source: Any = None            # the substrates as given, for finding the groups that become labels


@dataclass
class Model:
    reaction: Reaction
    shape: str
    places: dict[int, np.ndarray]             # ring atoms, their substituents and the rings built on them
    positions: dict[int, str]                 # position of every substituent atom of the ring
    product: Any                              # what this arrangement gives, hydrogens removed
    flat: list[tuple[int, list[int]]] = field(default_factory=list)   # (metal of the ring, atoms of its chelate ring)
    against_rule: bool = False                # fewer groups would be axial in the shape for another stereoisomer


# ---------------------------------------------------------------------------
# The reaction
# ---------------------------------------------------------------------------

def _electropositive(atom: Any) -> bool:
    return atom.GetAtomicNum() in ELECTROPOSITIVE or is_metal(atom)


def _kekule_forms(mol: Any) -> Iterable[Any]:
    plain = Chem.Mol(mol)
    Chem.Kekulize(plain, clearAromaticFlags=True)
    yield plain
    if any(a.GetIsAromatic() for a in mol.GetAtoms()):
        for form in Chem.ResonanceMolSupplier(mol, Chem.KEKULE_ALL, 64):
            form = Chem.Mol(form)
            for part in (*form.GetAtoms(), *form.GetBonds()):
                part.SetIsAromatic(False)
            yield form


def reaction(mol: Any, ring: Sequence[int]) -> Reaction:
    """The bond changes round six atoms: a side without a bond is made, and every second side gains with it."""
    ring = list(ring)
    if len(ring) != 6 or len(set(ring)) != 6:
        raise ShapeError(f"a chair, a boat and an endo or exo view need a ring of six different atoms, not {len(ring)}")
    pairs = list(zip(ring, ring[1:] + ring[:1]))
    made = [k for k, pair in enumerate(pairs) if mol.GetBondBetweenAtoms(*pair) is None]
    if not made:
        raise ShapeError("every side of the ring is a bond already; draw the step in the direction that makes a bond")
    if len({k % 2 for k in made}) != 1:
        raise ShapeError("the bonds being made are neighbours in the ring, so the electrons cannot move round it; "
                         "list the six atoms in the order in which they are joined")
    changes = [1 if (k - made[0]) % 2 == 0 else -1 for k in range(6)]
    for k, (a, b) in enumerate(pairs):
        ends = mol.GetAtomWithIdx(a), mol.GetAtomWithIdx(b)
        if changes[k] > 0 and k not in made and any(map(_electropositive, ends)):
            changes[k] = 0  # a carbonyl that is bound to the metal already
    for form in _kekule_forms(mol):
        for k, (a, b) in enumerate(pairs):
            bond = form.GetBondBetweenAtoms(a, b)
            if k not in made and not 0 <= bond.GetBondTypeAsDouble() + changes[k] <= 3:
                break
            if k not in made and changes[k] < 0 and bond.GetBondTypeAsDouble() == 1 and any(
                    form.GetAtomWithIdx(i).GetIsAromatic() for i in (a, b)):
                break
        else:
            losing = [form.GetBondBetweenAtoms(*pairs[k]).GetBondTypeAsDouble() for k in range(6) if changes[k] < 0]
            carried = any(form.GetAtomWithIdx(i).GetAtomicNum() == 1 for i in ring)
            if sum(order >= 2 for order in losing) >= (1 if carried else 2):
                break
    else:
        raise ShapeError("these six atoms do not hold the double bonds that such a ring of electrons needs, two or, "
                         "when a hydrogen moves, one; check their numbers")
    after = Chem.RWMol(form)
    kinds = {1: Chem.BondType.SINGLE, 2: Chem.BondType.DOUBLE, 3: Chem.BondType.TRIPLE}
    for k, (a, b) in enumerate(pairs):
        bond = after.GetBondBetweenAtoms(a, b)
        order = (bond.GetBondTypeAsDouble() if bond else 0) + changes[k]
        if bond is None:
            after.AddBond(a, b, Chem.BondType.SINGLE)
        elif order == 0:
            after.RemoveBond(a, b)
        else:
            bond.SetBondType(kinds[int(order)])
    for k, i in enumerate(ring):  # an oxonium becomes an ether, a borate a borane
        atom = after.GetAtomWithIdx(i)
        if atom.GetFormalCharge() and changes[k - 1] + changes[k]:
            atom.SetFormalCharge(0)
    substituents = {i: [n.GetIdx() for n in form.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() not in ring]
                    for i in ring}
    return Reaction(form, ring, changes, made, after, substituents, mol)


def _strained(product: Any) -> int:
    """Trans double bonds in rings of the ``product`` too small to hold one with ease."""
    return sum(bond.GetStereo() in (Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOTRANS)
               and any(len(ring) < 10 and bond.GetIdx() in ring for ring in product.GetRingInfo().BondRings())
               for bond in product.GetBonds())


def is_diels_alder(item: Reaction) -> bool:
    """Four atoms that give two double bonds and two that give one."""
    pairs = list(zip(item.ring, item.ring[1:] + item.ring[:1]))
    losing = [item.mol.GetBondBetweenAtoms(*pairs[k]) for k in range(6) if item.changes[k] < 0]
    return len(item.made) == 2 and all(b.GetBondTypeAsDouble() >= 2 for b in losing)


# ---------------------------------------------------------------------------
# Configuration from positions
# ---------------------------------------------------------------------------

def _tag(atom: Any, places: Mapping[int, Any]) -> Any:
    """The chiral tag of an atom from the positions of its neighbours."""
    around = [n.GetIdx() for n in atom.GetNeighbors()]
    at = places[atom.GetIdx()]
    arms = [np.subtract(places[n], at) for n in around]
    if len(arms) == 3:  # the fourth neighbour is a hydrogen that is not an atom; it points away from the others
        arms.insert(0, -sum(arm / np.linalg.norm(arm) for arm in arms))
    first, *others = (arm / max(np.linalg.norm(arm), 1e-9) for arm in arms)
    turn = float(np.dot(first, np.cross(others[1] - others[0], others[2] - others[0])))
    # From the first neighbour the other three run anticlockwise when their normal points at the viewer.
    return Chem.ChiralType.CHI_TETRAHEDRAL_CCW if turn > 0 else Chem.ChiralType.CHI_TETRAHEDRAL_CW


def _cis(a: Any, b: Any, at_a: Any, at_b: Any) -> bool:
    axis = np.subtract(b, a)
    axis = axis / np.linalg.norm(axis)
    arms = [np.subtract(p, o) for p, o in ((at_a, a), (at_b, b))]
    flat = [arm - axis * np.dot(arm, axis) for arm in arms]
    return bool(np.dot(*flat) > 0)


def _read(mol: Any) -> Any:
    """The compound read from its SMILES. The geometry of an N-H imine, which is seldom known, is left out."""
    bare = Chem.RemoveHsParameters()
    bare.removeDefiningBondStereo = True
    return Chem.RemoveHs(Chem.MolFromSmiles(Chem.MolToSmiles(mol)), bare)


def configuration(mol: Any, places: Mapping[int, Any], atoms: Iterable[int]) -> Any:
    """``mol`` with the configuration that ``places`` gives its ``atoms``; the other atoms keep theirs.

    The hydrogens are removed from the result, and what is no stereocentre loses its mark.
    """
    mol = Chem.RWMol(mol)
    atoms = set(atoms)
    Chem.GetSymmSSSR(mol)
    info = mol.GetRingInfo()
    for i in sorted(atoms):
        atom = mol.GetAtomWithIdx(i)
        atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
        single = all(b.GetBondType() == Chem.BondType.SINGLE for b in atom.GetBonds())
        if single and atom.GetAtomicNum() in (6, 14) and atom.GetDegree() == 4:
            atom.SetChiralTag(_tag(atom, places))
    for bond in mol.GetBonds():
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if not {a, b} <= atoms:
            continue
        bond.SetStereo(Chem.BondStereo.STEREONONE)
        ends = [[n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() != j]
                for i, j in ((a, b), (b, a))]
        if bond.GetBondType() != Chem.BondType.DOUBLE or not all(1 <= len(end) <= 2 for end in ends) \
                or any(a in ring and b in ring for ring in info.AtomRings() if len(ring) < 8):
            continue
        bond.SetStereoAtoms(ends[0][0], ends[1][0])
        cis = _cis(places[a], places[b], places[ends[0][0]], places[ends[1][0]])
        bond.SetStereo(Chem.BondStereo.STEREOCIS if cis else Chem.BondStereo.STEREOTRANS)
    result = mol.GetMol()
    result.UpdatePropertyCache(strict=False)
    for bond in result.GetBonds():
        bond.SetBondDir(Chem.BondDir.NONE)
    Chem.SetDoubleBondNeighborDirections(result)  # what the SMILES writer goes by
    return _read(result)


def _worked_up(mol: Any) -> list[Any]:
    """The parts of a product with every oxygen or nitrogen set free from metals, boron and silicon.

    Whether an aldolate, its borinate or the free alcohol is drawn is a choice of the figure.
    """
    mol = Chem.RWMol(mol)
    for bond in list(mol.GetBonds()):
        ends = bond.GetBeginAtom(), bond.GetEndAtom()
        for hetero, other in (ends, ends[::-1]):
            if hetero.GetAtomicNum() in (7, 8, 16) and _electropositive(other):
                mol.RemoveBond(hetero.GetIdx(), other.GetIdx())
                hetero.SetFormalCharge(0)
                hetero.SetNoImplicit(False)
                other.SetNoImplicit(True)
                break
    for atom in mol.GetAtoms():
        if atom.GetAtomicNum() in (7, 8, 16) and atom.GetFormalCharge() < 0 and not any(
                n.GetFormalCharge() > 0 for n in atom.GetNeighbors()):
            atom.SetFormalCharge(0)
            atom.SetNoImplicit(False)
        if not atom.GetAtomicNum():  # a wildcard matches anything; R1 has to stay R1
            atom.SetAtomicNum(100 + atom.GetIsotope() % 18)
            atom.SetIsotope(0)
        atom.SetAtomMapNum(0)
    return list(Chem.GetMolFrags(_read(mol), asMols=True))


def _skeleton(mol: Any) -> Any:
    """Elements, single bonds and tetrahedral centres only."""
    bare = Chem.RWMol()
    for atom in mol.GetAtoms():
        fresh = Chem.Atom(atom.GetAtomicNum())
        fresh.SetNoImplicit(True)
        fresh.SetChiralTag(atom.GetChiralTag())
        bare.AddAtom(fresh)
    for bond in mol.GetBonds():
        bare.AddBond(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx(), Chem.BondType.SINGLE)
    return bare.GetMol()


def _same(found: Any, given: Any) -> bool | None:
    """Whether ``found`` has every configuration that ``given`` states; None for another compound.

    A tautomer, such as the phenol after an aromatic Claisen rearrangement, counts as the same compound.
    """
    pair = [found, given]
    if len({Chem.MolToSmiles(m, isomericSmiles=False) for m in pair}) == 2:
        if any(b.GetStereo() > Chem.BondStereo.STEREOANY for b in given.GetBonds()):
            return None
        if len({sum(a.GetTotalNumHs() for a in m.GetAtoms()) for m in pair}) == 2:
            return None  # oxidised or reduced
        pair = [_skeleton(m) for m in pair]
        if len({Chem.MolToSmiles(m, isomericSmiles=False) for m in pair}) == 2:
            return None
    return pair[0].HasSubstructMatch(pair[1], useChirality=True)


def has_configuration(mol: Any) -> bool:
    return any(a.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED for a in mol.GetAtoms()) or any(
        b.GetStereo() > Chem.BondStereo.STEREOANY for b in mol.GetBonds())


def compare(found: Any, given: Sequence[Any]) -> str:
    """How a product read from positions agrees with the products of the brief.

    ``matches``, ``differs`` (another stereoisomer), ``open`` (the brief states no configuration) or
    ``other compound``.
    """
    parts = _worked_up(found)
    verdicts, known = [], False
    for piece in (piece for whole in given for piece in _worked_up(whole)):
        same = [_same(part, piece) for part in parts if part.GetNumHeavyAtoms() > 1]
        if has_configuration(piece):
            verdicts.append("matches" if True in same else "differs" if False in same else "other compound")
        known |= True in same
    for verdict in ("differs", "other compound", "matches"):
        if verdict in verdicts:
            return verdict
    return "open" if known else "other compound"


# ---------------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------------

def _core(item: Reaction, shape: str, mirrored: bool, drop: float) -> np.ndarray:
    """Positions of ``item.ring`` in the ideal shape; ``mirrored`` is the other face, ``drop`` one of ``DROPS``."""
    if shape in ("endo", "exo"):
        # The diene lies flat and the dienophile under its open side; +y is the side of the diene.
        first = next(k for k in item.made if (k + 2) % 6 in item.made)  # diene end to dienophile
        start = (first - 3) % 6
        flat = np.array([(-1.0, 0, 0), (-0.5, 0.86, 0), (0.5, 0.86, 0), (1.0, 0, 0), (0.5, -0.2, -drop),
                         (-0.5, -0.2, -drop)])
        flat = flat * SIDE * np.array([-1.0 if mirrored else 1.0, 1.0, 1.0])
    else:
        start = _main_side(item)
        half, stretch = SIDE / 2.0, SIDE * (PARTIAL - 1.0) / 2.0
        if shape == "chair":
            radius, height = SIDE * 0.9428, SIDE / 6.0
            angles = np.radians(60.0 * np.arange(6) - 30.0)
            flat = np.stack([radius * np.cos(angles), radius * np.sin(angles),
                             height * np.array([1, -1, 1, -1, 1, -1])], axis=1)
            # Side 0 runs along +y; pulling its ends apart lengthens it and the opposite side.
            flat[[1, 2, 3], 1] += stretch
            flat[[4, 5, 0], 1] -= stretch
        else:
            wide = half + stretch
            side, bow, rise = SIDE * 0.80, SIDE * 0.54, SIDE * 0.60
            flat = np.array([(side, -wide, 0), (side, wide, 0), (0, wide + bow, rise),
                             (-side, wide, 0), (-side, -wide, 0), (0, -wide - bow, rise)])
        if mirrored:
            flat = flat * np.array([1.0, 1.0, -1.0])
    core = np.empty((6, 3))
    for k in range(6):
        core[(start + k) % 6] = flat[k]
    if shape in ("chair", "boat"):  # bonds to a metal or boron are long, and it carries the largest labels
        middle = core.mean(axis=0) * np.array([1.0, 1.0, 0.0])
        for k, i in enumerate(item.ring):
            if _electropositive(item.mol.GetAtomWithIdx(i)):
                out = (core[k] - middle) * np.array([1.0, 1.0, 0.0])
                core[k] += METAL * SIDE * out / np.linalg.norm(out)
    return core


def _main_side(item: Reaction) -> int:
    """The new bond that names the shape: between two carbons when there is one."""
    ring = item.ring
    return min(item.made, key=lambda k: (sum(item.mol.GetAtomWithIdx(ring[(k + d) % 6]).GetAtomicNum() != 6
                                             for d in (0, 1)), k))


def _arms(at: np.ndarray, before: np.ndarray, after: np.ndarray, count: int,
          spread: float = TETRAHEDRAL) -> list[np.ndarray]:
    """Directions of ``count`` substituents of an atom between two neighbours, two of them ``spread`` off the middle."""
    a, b = ((p - at) / np.linalg.norm(p - at) for p in (before, after))
    out = -(a + b)
    out = out / max(np.linalg.norm(out), 1e-9)
    up = np.cross(a, b)
    up = up / max(np.linalg.norm(up), 1e-9)
    if up[2] < 0:
        up = -up
    angles = {1: [0.0], 2: [spread, -spread], 3: [1.2, 0.0, -1.2]}.get(count) \
        or list(np.linspace(1.35, -1.35, count))
    return [math.cos(t) * out + math.sin(t) * up for t in angles]


def _slots(item: Reaction, core: np.ndarray, shape: str) -> dict[int, list[tuple[str, np.ndarray]]]:
    """For each ring atom its free positions: (name, direction)."""
    centre = core.mean(axis=0)
    slots = {}
    for k, i in enumerate(item.ring):
        count = len(item.substituents[i])
        arms = _arms(core[k], core[k - 1], core[(k + 1) % 6], count,
                     FLAT if shape in ("endo", "exo") else TETRAHEDRAL)
        if count != 2:
            names = [""] * count
        elif shape in ("endo", "exo"):
            if core[k][2] < -0.1:  # the dienophile lies below
                names = ["endo", "exo"] if arms[0][1] > arms[1][1] else ["exo", "endo"]
            else:
                outward = [arm[0] * math.copysign(1.0, core[k][0]) for arm in arms]
                names = ["outside", "inside"] if outward[0] > outward[1] else ["inside", "outside"]
        else:
            away = core[k][:2] - centre[:2]
            outward = [float(np.dot(arm[:2], away)) for arm in arms]
            names = ["equatorial", "axial"] if outward[0] > outward[1] else ["axial", "equatorial"]
        slots[i] = list(zip(names, arms))
    return slots


def _bridges(item: Reaction) -> list[tuple[int, int, int, int, int]]:
    """Short chains that tie two substituent positions together: (ring atom, first atom, ring atom, last atom, length)."""
    mol, ring = Chem.RWMol(item.mol), set(item.ring)
    for a, b in combinations(item.ring, 2):
        if mol.GetBondBetweenAtoms(a, b) is not None:
            mol.RemoveBond(a, b)
    ends = [(i, s) for i in item.ring for s in item.substituents[i] if mol.GetAtomWithIdx(s).GetAtomicNum() != 1]
    found = []
    for (i, s), (j, t) in combinations(ends, 2):
        if i == j:
            continue
        if s == t:
            found.append((i, s, j, t, 1))
            continue
        path = Chem.GetShortestPath(mol, s, t)
        if path and not ring & set(path):
            found.append((i, s, j, t, len(path)))
    return found


def drops(item: Reaction) -> tuple[float, ...]:
    """The distances at which the dienophile of a Diels-Alder reaction may be drawn, the usual one first."""
    if not is_diels_alder(item):
        return DROPS[:1]
    lower = next({item.ring[(k + 1) % 6], item.ring[(k + 2) % 6]} for k in item.made if (k + 2) % 6 in item.made)
    tied = any((i in lower) != (j in lower) for i, _, j, _, _ in _bridges(item))
    return DROPS[:1] if tied else DROPS


def _bulk(item: Reaction, substituent: int) -> float:
    """How much a substituent minds a crowded position."""
    atom = item.mol.GetAtomWithIdx(substituent)
    if atom.GetAtomicNum() == 1:
        return 0.0
    return 1.0 + 0.5 * (atom.GetDegree() - 1)


def _acceptor(item: Reaction, substituent: int) -> int:
    """Rank of a dienophile substituent for the endo rule: unsaturated acceptors, other pi systems, the rest."""
    atom = item.mol.GetAtomWithIdx(substituent)
    if atom.GetAtomicNum() == 1:
        return 0
    multiple = [b.GetOtherAtom(atom) for b in atom.GetBonds() if b.GetBondTypeAsDouble() >= 2]
    if any(other.GetAtomicNum() != 6 for other in multiple):
        return 3
    return 2 if multiple else 1


def model(item: Reaction, shape: str, wanted: Mapping[int, str], given: Sequence[Any],
          drop: float = DROPS[0]) -> Model:
    """The arrangement that fits the substrates, the ``given`` products and the ``wanted`` positions.

    ``wanted`` names the position of substituent atoms, and ``drop`` sets a dienophile further below its
    diene, one of :func:`drops`. Raises :class:`ShapeError` when nothing fits.
    """
    diels_alder = is_diels_alder(item)
    if shape in ("endo", "exo") and not diels_alder:
        raise ShapeError(f"{shape} describes a Diels-Alder reaction, a diene and a dienophile; use chair or boat here")
    if shape in ("chair", "boat") and diels_alder:
        raise ShapeError(f"a Diels-Alder reaction has no {shape} to choose; ask for endo or exo")
    start = _read(item.mol)
    ring = item.ring
    bridges = _bridges(item)
    same = list(Chem.CanonicalRankAtoms(item.mol, breakTies=False, includeChirality=False))
    choices = []
    for i in ring:
        attached = item.substituents[i]
        free = len(attached) == 2 and (attached[0] in wanted or attached[1] in wanted
                                       or same[attached[0]] != same[attached[1]]
                                       or any({s, t} & set(attached) for _, s, _, t, _ in bridges))
        choices.append([attached, attached[::-1]] if free else [attached])
    acceptors = [(s, _acceptor(item, s)) for k in (range(6) if diels_alder else ()) for s in item.substituents[ring[k]]]
    trials = []
    for mirrored in (False, True):
        core = _core(item, shape, mirrored, drop)
        slots = _slots(item, core, shape)
        for number, arrangement in enumerate(product(*choices)):
            places, positions, ends = {i: core[k] for k, i in enumerate(ring)}, {}, {}
            for i, attached in zip(ring, arrangement):
                reach = 1.0 + METAL if _electropositive(item.mol.GetAtomWithIdx(i)) else 1.0
                for s, (name, arm) in zip(attached, slots[i]):
                    ends[i, s] = places[i] + reach * arm
                    places[s] = (places[s] + ends[i, s]) / 2.0 if s in places else ends[i, s]
                    positions[s] = name
            strain = sum(max(0.0, math.dist(ends[i, s], ends[j, t]) - REACH.get(length, 0.95 * (length - 1)))
                         for i, s, j, t, length in bridges)
            trials.append((round(strain, 3), mirrored, number, places, positions))
    least = min(trial[0] for trial in trials)
    found: list[tuple] = []
    others: list[tuple[int, float]] = []  # strain and crowding of the arrangements that give another stereoisomer
    misses = {"substrate": 0, "product": 0, "position": 0}
    for strain, mirrored, number, places, positions in trials:
        ranks = [(rank, positions[s]) for s, rank in acceptors if positions.get(s) in ("endo", "exo")]
        best = max((rank for rank, _ in ranks), default=0)
        if any(positions.get(s) != name for s, name in wanted.items()) or (
                best and all(name != shape for rank, name in ranks if rank == best)):
            misses["position"] += 1
            continue
        if strain > least + 0.3 or not _same(configuration(item.mol, places, ring), start):
            misses["substrate"] += 1
            continue
        crowded = sum(_bulk(item, s) for s, name in positions.items() if name == "axial")
        if compare(after := configuration(item.products, places, ring), given) == "differs":
            misses["product"] += 1
            others.append((_strained(after), crowded))
        else:
            found.append((_strained(after), strain, crowded, mirrored, number, places, positions, after))
    if not found:
        raise ShapeError(_nothing_fits(shape, wanted, misses))
    strained, _, crowded, _, _, places, positions, after = min(found, key=lambda entry: entry[:5])
    result = Model(item, shape, places, positions, after, against_rule=any(other < (strained, crowded) for other in others))
    _build_rings(result)
    if Chem.MolToSmiles(configuration(item.products, places, ring)) != Chem.MolToSmiles(after):
        raise ShapeError(f"the rings on the reacting atoms cannot be folded over a {shape} without changing the product")
    return result


def _nothing_fits(shape: str, wanted: Mapping[int, str], misses: Mapping[str, int]) -> str:
    if misses["product"]:
        asked = "the positions asked for" if wanted else "these substrates"
        return (f"the {shape} with {asked} gives another stereoisomer than the product drawn. Check the double-bond "
                "geometry of the substrates and the configuration of the product, or leave the product without "
                "configuration to see which one this shape gives")
    if misses["substrate"]:
        return (f"no {shape} keeps the configuration of the substrates" + (
            " with the positions asked for" if wanted else "") + "; a ring that ties two of the reacting atoms "
            "together may not reach round this shape")
    return f"no {shape} has the substituents in the positions asked for; a double bond may fix them the other way"


# ---------------------------------------------------------------------------
# Rings and chains built on the six atoms
# ---------------------------------------------------------------------------

def _build_rings(built: Model) -> None:
    """Give positions to the atoms of every ring that hangs on the reacting ring, and to what they carry."""
    item, places = built.reaction, built.places
    mol = item.mol
    Chem.GetSymmSSSR(mol)
    joined = [set(ring) for ring in mol.GetRingInfo().AtomRings()]
    for i in item.ring:  # a chelate ring on the metal is drawn flat, as a pinacol boronate usually is
        if _electropositive(mol.GetAtomWithIdx(i)) and any(set(r) & set(item.ring) == {i} for r in joined):
            loops = [r for r in joined if set(r) & set(item.ring) == {i}]
            members = sorted(set(_branch(mol, next(n for n in item.substituents[i] if n in loops[0]), i)))
            if set(item.substituents[i]) <= set(members):
                built.flat.append((i, members))
                joined = [r for r in joined if not r & set(members)]
    joined += [{i, s, j, *_path(mol, s, t, item.ring), t} for i, s, j, t, _ in _bridges(item)]
    system: set[int] = set()
    grown = True
    while grown:  # rings fused to a ring on the reacting atoms belong to it
        grown = False
        for ring in joined:
            touching = ring & (set(item.ring) if not system else set(item.ring) | system)
            if ring - set(item.ring) - system and (len(touching) >= 2 or touching & set(item.ring)):
                system |= ring - set(item.ring)
                grown = True
    linkers = sorted(system)
    if linkers:
        _relax(mol, item.ring, linkers, places, [r for r in mol.GetRingInfo().AtomRings() if system & set(r)])
    for i in linkers:
        around = [n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors()]
        held = [n for n in around if n in system or n in item.ring]
        rest = [n for n in around if n not in held]
        if not rest:
            continue
        if len(held) == 2:
            arms = _arms(places[i], places[held[0]], places[held[1]], len(rest))
        else:
            out = -sum((places[n] - places[i]) / np.linalg.norm(places[n] - places[i]) for n in held)
            if np.linalg.norm(out) < 0.2:
                out = np.cross(places[held[0]] - places[i], places[held[1]] - places[i])
            arms = [out / max(np.linalg.norm(out), 1e-9)] * len(rest)
        orders = [rest, rest[::-1]] if len(rest) == 2 else [rest]
        atom = mol.GetAtomWithIdx(i)
        for order in orders:
            for n, arm in zip(order, arms):
                places[n] = places[i] + arm
            if atom.GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED or _tag(atom, places) == atom.GetChiralTag():
                break
        else:
            raise ShapeError(f"the ring system around atom {i} cannot be folded over this shape with the "
                             "configuration given")


def _path(mol: Any, a: int, b: int, without: Sequence[int]) -> set[int]:
    small = Chem.RWMol(mol)
    for i in without:
        for n in [n.GetIdx() for n in small.GetAtomWithIdx(i).GetNeighbors()]:
            small.RemoveBond(i, n)
    return {a} if a == b else set(Chem.GetShortestPath(small, a, b))


def _relax(mol: Any, ring: Sequence[int], linkers: Sequence[int], places: dict[int, np.ndarray],
           rings: Sequence[Sequence[int]]) -> None:
    """Move the linker atoms to normal distances round the fixed reacting ring.

    Plain gradient descent from a start that depends only on the input, so every platform gets the same shape.
    """
    known = [i for i in linkers if i in places]
    centre = np.mean([places[i] for i in ring], axis=0)
    waiting = [i for i in linkers if i not in places]
    while waiting:  # start every other atom beyond the neighbours that have a place
        ready = [(i, [n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() in places]) for i in waiting]
        ready = [(i, near) for i, near in ready if near]
        if not ready:
            raise ShapeError("a ring on the reacting atoms could not be followed")
        for i, near in ready:
            base = np.mean([places[n] for n in near], axis=0)
            out = base - centre
            places[i] = base + 0.8 * out / max(np.linalg.norm(out), 1e-9) + 0.01 * np.array([i % 3, i % 5, i % 7])
            waiting.remove(i)
    atoms = [*ring, *linkers]
    row = {i: k for k, i in enumerate(atoms)}
    target: dict[tuple[int, int], tuple[float, float]] = {}
    for bond in mol.GetBonds():
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if a in row and b in row and not (a in ring and b in ring):
            # A ring that shares a side with the reacting ring is drawn to its scale.
            fused = any(a in loop and b in loop and len(set(loop) & set(ring)) > 1 for loop in rings)
            target[min(a, b), max(a, b)] = (FUSED if fused else 1.0, 1.0)
    for loop in rings:
        size = len(loop)
        flat = size <= 5 or sum(mol.GetAtomWithIdx(i).GetHybridization() == Chem.HybridizationType.SP2
                                or any(b.GetBondTypeAsDouble() == 2 for b in mol.GetAtomWithIdx(i).GetBonds())
                                for i in loop) >= size - 1
        for step in range(2, size // 2 + 1):
            if step > 2 and not flat:
                break
            scale = FUSED if len(set(loop) & set(ring)) > 1 else 1.0
            across = scale * math.sin(math.pi * step / size) / math.sin(math.pi / size)
            for k, a in enumerate(loop):
                b = loop[(k + step) % size]
                if a in row and b in row and not (a in ring and b in ring):
                    target.setdefault((min(a, b), max(a, b)), (across, 0.35))
    held = {tuple(sorted(pair)) for pair in target}
    apart = [(a, b) for a, b in combinations(atoms, 2) if (min(a, b), max(a, b)) not in held
             and not (a in ring and b in ring)]
    at = np.array([places[i] for i in atoms], dtype=float)
    free = np.array([i not in ring for i in atoms])
    start = {row[i]: places[i].copy() for i in known}
    for turn in range(1500):
        move = np.zeros_like(at)
        for (a, b), (length, weight) in target.items():
            line = at[row[b]] - at[row[a]]
            distance = max(float(np.linalg.norm(line)), 1e-6)
            pull = 0.25 * weight * (distance - length) / distance * line
            move[row[a]] += pull
            move[row[b]] -= pull
        for a, b in apart:
            line = at[row[b]] - at[row[a]]
            distance = max(float(np.linalg.norm(line)), 1e-6)
            if distance < 1.6:
                push = 0.1 * (1.6 - distance) / distance * line
                move[row[a]] -= push
                move[row[b]] += push
        for k, home in start.items():
            move[k] += 0.02 * (home - at[k])
        at[free] += move[free]
        if turn > 100 and float(np.abs(move[free]).max()) < 1e-5:
            break
    for i in linkers:
        places[i] = at[row[i]]
    bonds = [math.dist(places[a], places[b]) for (a, b), (_, weight) in target.items() if weight == 1.0]
    if max(bonds) > 1.6 * FUSED or min(bonds) < 0.55:
        raise ShapeError("a ring that ties the reacting atoms together does not reach round this shape")


# ---------------------------------------------------------------------------
# The projection
# ---------------------------------------------------------------------------

def _views(shape: str) -> list[tuple[float, float]]:
    """Directions from which a shape is looked at: turn and elevation in degrees."""
    if shape != "chair":
        return [(6.0 * k, height) for k in range(60) for height in BOAT_VIEWS]
    # Seen so, a chair has two long gentle bonds and one steep one on each side.
    return [(60.0 * k + d, height) for k in range(6) for d in (-18.0, 18.0, -12.0, 12.0, -24.0, 24.0)
            for height in CHAIR_VIEWS]


def _projected(places: Mapping[int, np.ndarray], turn: float, elevation: float) -> dict[int, np.ndarray]:
    """Page coordinates (right, up, towards the reader)."""
    a, e = math.radians(turn), math.radians(elevation)
    result = {}
    for i, (x, y, z) in places.items():
        x, y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
        result[i] = np.array([x, y * math.sin(e) + z * math.cos(e), z * math.sin(e) - y * math.cos(e)])
    return result


@dataclass
class View:
    """One projection of a model with everything that is drawn placed on the page."""
    places: dict[int, np.ndarray]
    hydrogens: set[int]                       # hydrogens of the ring atoms that are drawn
    groups: list[tuple[str, tuple[int, ...], int]]
    cost: float
    front: list[tuple[tuple[int, int], tuple[int, int]]]    # (bond in front, bond behind) where two cross


def _shown_hydrogens(built: Model) -> set[int]:
    """Hydrogens that tell where a substituent stands: those beside another substituent of the ring."""
    item, shown = built.reaction, set()
    for i, attached in item.substituents.items():
        kinds = [item.mol.GetAtomWithIdx(s).GetAtomicNum() for s in attached]
        if len(attached) == 2 and sorted(k == 1 for k in kinds) == [False, True]:
            shown.add(attached[kinds.index(1)])
    return shown


def _label_reach(text: str) -> float:
    return 0.42 * len(text)


def _branch(mol: Any, root: int, parent: int) -> list[int]:
    seen, todo = [root], [root]
    while todo:
        for n in mol.GetAtomWithIdx(todo.pop(0)).GetNeighbors():
            if n.GetIdx() != parent and n.GetIdx() not in seen:
                seen.append(n.GetIdx())
                todo.append(n.GetIdx())
    return seen


def _segments_cross(a, b, c, d) -> bool:
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < -1e-9 and side(c, d, a) * side(c, d, b) < -1e-9


def _to_segment(p, a, b) -> float:
    ax, ay, px, py = float(a[0]), float(a[1]), float(p[0]), float(p[1])
    dx, dy = float(b[0]) - ax, float(b[1]) - ay
    t = min(max(((px - ax) * dx + (py - ay) * dy) / max(dx * dx + dy * dy, 1e-9), 0.0), 1.0)
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _inside(p: Any, corners: Sequence[Any]) -> bool:
    hits = 0
    for a, b in zip(corners, [*corners[1:], corners[0]]):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            hits += 1
    return hits % 2 == 1


def views(built: Model, written: Iterable[int] = ()) -> list[View]:
    """Projections of the model, the easiest to read first. ``written`` hydrogens are drawn in any case."""
    item, mol = built.reaction, built.reaction.mol
    hydrogens = _shown_hydrogens(built) | set(written)
    solid = {i for i in built.places if mol.GetAtomWithIdx(i).GetAtomicNum() != 1 or i in hydrogens
             or not any(i in subs for subs in item.substituents.values())}
    holders = set(item.ring) | {i for i in solid if any(n.GetIdx() in built.places and n.GetIdx() not in item.ring
                                                        for n in mol.GetAtomWithIdx(i).GetNeighbors())}
    holders = {i for i in holders if i in item.ring or _is_linker(built, i)}
    groups = [found for found in group_matches(item.source, LABELS, lambda match: any(
        n.GetIdx() in holders for n in mol.GetAtomWithIdx(match[0]).GetNeighbors()) and not holders & set(match))]
    flat = Chem.Mol(mol)
    rdDepictor.Compute2DCoords(flat)
    page = flat.GetConformer().GetPositions()[:, :2] / 1.5
    found = [_view(built, seen_from, solid, hydrogens, groups, page) for seen_from in _views(built.shape)]
    order = sorted(range(len(found)), key=lambda k: (round(found[k].cost, 3), k))
    return [found[k] for k in order]


def _is_linker(built: Model, i: int) -> bool:
    """A placed atom with two placed neighbours belongs to a ring built on the reacting atoms."""
    return sum(n.GetIdx() in built.places for n in built.reaction.mol.GetAtomWithIdx(i).GetNeighbors()) >= 2


def _view(built: Model, seen_from: tuple[float, float], solid: set[int], hydrogens: set[int], groups: list,
          page: np.ndarray) -> View:
    item, mol = built.reaction, built.reaction.mol
    at = _projected(built.places, *seen_from)
    for i in list(at):
        if i not in solid:
            del at[i]
    for i in sorted(hydrogens & (set(at) - set(item.ring))):
        parent = next(n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors())
        line = at[i] - at[parent]
        seen = float(np.linalg.norm(line[:2]))
        at[i] = at[parent] + (min(1.0, max(HYDROGEN, HYDROGEN / seen)) if seen > 1e-9 else HYDROGEN) * line
    for i in sorted(set(at) - set(item.ring) - hydrogens):  # an end atom that points at the reader is still seen
        around = [n.GetIdx() for n in mol.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() in at]
        if len(around) == 1:
            line = at[i] - at[around[0]]
            seen = float(np.linalg.norm(line[:2]))
            if seen > FORESHORTENED:
                at[i] = at[around[0]] + max(1.0, SEEN / seen) * line
    in_label = {i for _, match, _ in groups for i in match[1:]}

    def lay_flat(members: Sequence[int], root: int, back: np.ndarray, goal: float, tilts: Sequence[float]) -> None:
        """Put atoms at their flat layout round ``root``; ``back`` is turned to point against ``goal``."""
        best = None
        for mirror, tilt in product((1.0, -1.0), tilts):
            flip = np.array([1.0, mirror])
            angle = goal + math.pi - math.atan2(back[1] * mirror, back[0]) + math.radians(tilt)
            c, s = math.cos(angle), math.sin(angle)
            put = {i: at[root] + np.array([x * c - y * s, x * s + y * c, 0.0])
                   for i, (x, y) in ((i, (page[i] - page[root]) * flip) for i in members)}
            cost = abs(tilt) / 100.0 + sum(max(0.0, 1.1 - math.dist(p[:2], q[:2])) for p in put.values()
                                           for j, q in at.items() if j != root)
            if best is None or cost < best[0] - 1e-6:
                best = (cost, put)
        at.update(best[1])

    for centre, members in built.flat:
        ends = [i for i in item.substituents[centre] if i in members]
        away = sum((built.places[i] - built.places[centre] for i in ends), np.zeros(3))
        away = _projected({0: away}, *seen_from)[0]
        for i in ends:
            at.pop(i, None)
        lay_flat(members, centre, 2 * page[centre] - sum(page[i] for i in ends) if len(ends) == 2
                 else page[centre] - page[ends[0]], math.atan2(away[1], away[0]), (0.0, 25.0, -25.0, 50.0, -50.0))
    # Chains that go on from a substituent are flat in the page, turned to where there is room.
    for root in sorted(i for i in at if i not in item.ring):
        around = [n.GetIdx() for n in mol.GetAtomWithIdx(root).GetNeighbors()]
        parents = [n for n in around if n in at]
        if len(parents) != 1 or len(around) == 1 or any(root in match for _, match, _ in groups):
            continue
        parent = parents[0]
        members = [i for i in _branch(mol, root, parent) if i != root and i not in at]
        away = at[root][:2] - at[parent][:2]
        if np.linalg.norm(away) < 0.3:
            away = at[root][:2] - np.mean([at[i][:2] for i in item.ring], axis=0)
        goal = math.atan2(away[1], away[0])
        lay_flat(members, root, page[parent] - page[root], goal, (0.0, 25.0, -25.0, 50.0, -50.0))
    for _, match, _ in groups:
        for i in match[1:]:
            at[i] = at[match[0]]
    bonds = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()
             if b.GetBeginAtomIdx() in at and b.GetEndAtomIdx() in at
             and not {b.GetBeginAtomIdx(), b.GetEndAtomIdx()} & in_label]
    sides = [(item.ring[k], item.ring[(k + 1) % 6]) for k in item.made]
    cost, front = _legibility(built, at, bonds, sides, groups, in_label)
    if built.shape == "chair":  # seen from high above, a chair looks like a flat ring
        cost += 0.2 * max(0.0, seen_from[1] - 22.0)
    return View(at, hydrogens, groups, cost, front)


def _legibility(built: Model, at: dict, bonds: list, sides: list, groups: list, in_label: set) -> tuple[float, list]:
    item, mol = built.reaction, built.reaction.mol
    named = {match[0]: ABBREVIATIONS[name][2] for name, match, _ in groups}
    atoms = [i for i in at if i not in in_label]
    spots = {i: [at[i][:2]] for i in atoms}
    lettered = {i for i in atoms if i in named or mol.GetAtomWithIdx(i).GetAtomicNum() != 6}
    for i, text in named.items():
        outside = next(o for _, match, o in groups if match[0] == i)
        way = 1.0 if at[i][0] >= at[outside][0] else -1.0
        reach = _label_reach(text) - 0.42
        spots[i] += [at[i][:2] + np.array([way * step, 0.0]) for step in np.arange(0.4, reach + 0.2, 0.4)]
    cost, front = 0.0, []
    lines = [*bonds, *sides]
    for i, j in combinations(atoms, 2):
        if (i, j) in lines or (j, i) in lines:
            length = math.dist(at[i][:2], at[j][:2])
            ends = {mol.GetAtomWithIdx(k).GetAtomicNum() for k in {i, j} & lettered}
            shortest = 0.62 if not ends else 0.5 if ends == {1} else 0.9  # what a label leaves of its bond
            if {i, j} <= lettered & set(item.ring):
                shortest = 1.25
            cost += (30.0 if ends else 6.0) * max(0.0, shortest - length)
            continue
        need = 0.95 if i in lettered and j in lettered else 0.6 if {i, j} & lettered else 0.42
        close = min(math.dist(p, q) for p in spots[i] for q in spots[j])
        cost += 8.0 * max(0.0, need - close)
    for i in atoms:
        need = 0.55 if i in lettered else 0.22
        for a, b in lines:
            if i not in (a, b):
                close = min(_to_segment(p, at[a], at[b]) for p in spots[i])
                cost += (20.0 if i in lettered else 10.0) * max(0.0, need - close)
    for first, second in combinations(lines, 2):
        if set(first) & set(second):
            shared = (set(first) & set(second)).pop()
            u, v = (at[next(i for i in line if i != shared)][:2] - at[shared][:2] for line in (first, second))
            angle = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v)) / max(
                float(np.linalg.norm(u) * np.linalg.norm(v)), 1e-9)))))
            cost += max(0.0, 24.0 - angle) / 6.0
            if {*first, *second} <= set(item.ring):  # a corner this sharp hides one side of the ring
                cost += max(0.0, 36.0 - angle) / 6.0
            continue
        a, b, c, d = (at[i] for i in (*first, *second))
        if _segments_cross(a, b, c, d):
            cost += 0.8 if first in bonds and second in bonds else 1.6
            if first in bonds and second in bonds:
                front.append((first, second) if _depth(a, b, c, d) > 0 else (second, first))
    # An equatorial bond that stands upright on the page looks axial.
    for i in item.ring:
        for s in item.substituents[i]:
            if built.positions.get(s) == "equatorial" and mol.GetAtomWithIdx(s).GetAtomicNum() != 1:
                run, rise = np.abs(at[s][:2] - at[i][:2])
                cost += 3.0 * max(0.0, float(rise / max(math.hypot(run, rise), 1e-9)) - 0.75)
            if s in at and mol.GetAtomWithIdx(s).GetAtomicNum() != 1 and _inside(at[s], [at[r] for r in item.ring]):
                cost += 3.0
    # Two substituents on one side of a double bond leave its geometry to the reader's guess.
    for bond in mol.GetBonds():
        a, b = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if bond.GetBondType() != Chem.BondType.DOUBLE or not {a, b} <= set(item.ring):
            continue
        axis = at[b][:2] - at[a][:2]
        for i, j in ((a, b), (b, a)):
            arms = [at[n.GetIdx()][:2] - at[i][:2] for n in mol.GetAtomWithIdx(i).GetNeighbors()
                    if n.GetIdx() != j and n.GetIdx() in at]
            sides_of = [float(axis[0] * arm[1] - axis[1] * arm[0]) for arm in arms]
            if len(sides_of) == 2 and sides_of[0] * sides_of[1] > 0:
                cost += 4.0
    # Convention, for views that read equally well: a metal at the left or right end, the new C-C bond on the right.
    metal = [at[i][0] for i in item.ring if _electropositive(mol.GetAtomWithIdx(i))]
    span = max(at[i][0] for i in item.ring)
    if metal:
        cost += 0.5 * (span + metal[0]) / span
    main = _main_side(item)
    cost -= 0.1 * (at[item.ring[main]][0] + at[item.ring[(main + 1) % 6]][0]) / span
    return cost, front


def _depth(a, b, c, d) -> float:
    """How much nearer the reader line a-b is than c-d where they cross."""
    r, s = b[:2] - a[:2], d[:2] - c[:2]
    cross = float(r[0] * s[1] - r[1] * s[0])
    w = c[:2] - a[:2]
    t, u = (float(w[0] * s[1] - w[1] * s[0]) / cross, float(w[0] * r[1] - w[1] * r[0]) / cross)
    return float((a[2] + t * (b[2] - a[2])) - (c[2] + u * (d[2] - c[2])))


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

def _side_is_free(atom: Any) -> bool:
    """A carbonyl oxygen on a metal, or the nitrogen of an N-H imine: its two sides are not two compounds."""
    if atom.GetAtomicNum() == 8:
        return any(map(_electropositive, atom.GetNeighbors()))
    return atom.GetAtomicNum() == 7 and atom.GetTotalNumHs(includeNeighbors=True) > 0


def open_geometry(item: Reaction) -> list[tuple[int, int]]:
    """Double bonds of the reacting ring that could be E or Z, for which the substrate does not say which."""
    unsaid = [item.source.GetBondWithIdx(info.centeredOn) for info in Chem.FindPotentialStereo(item.source)
              if info.type == Chem.StereoType.Bond_Double and info.specified != Chem.StereoSpecified.Specified]
    ends = [(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()) for bond in unsaid
            if not any(_side_is_free(atom) for atom in (bond.GetBeginAtom(), bond.GetEndAtom()))]
    return [pair for pair in ends if {*pair} <= {*item.ring}]


def relation(item: Reaction, places: Mapping[int, Any]) -> str | None:
    """``syn`` or ``anti`` for the two centres that the new carbon-carbon bond joins, the chain drawn as a zigzag.

    The chain runs through the ring atom next to each centre, unless that is O, N or S; then the
    substituent carries it on and the heteroatom is the side group, as in an aldol.
    """
    if is_diels_alder(item):
        return None
    mol, ring = item.mol, item.ring
    k = _main_side(item)
    ends = (k, (k - 1) % 6), ((k + 1) % 6, (k + 2) % 6)
    signs = []
    axis = np.subtract(places[ring[(k + 1) % 6]], places[ring[k]])
    for here, beyond in ends:
        centre, inner = ring[here], ring[beyond]
        others = [s for s in item.substituents[centre] if mol.GetAtomWithIdx(s).GetAtomicNum() != 1]
        if mol.GetAtomWithIdx(centre).GetAtomicNum() != 6 or len(item.substituents[centre]) != 2 or len(others) != 1:
            return None
        chain, side = (inner, others[0])
        if mol.GetAtomWithIdx(inner).GetAtomicNum() in (7, 8, 16):
            chain, side = side, chain
        arms = [np.subtract(places[i], places[centre]) for i in (chain, side)]
        signs.append(float(np.dot(axis, np.cross(*arms))) > 0)
    return "anti" if signs[0] == signs[1] else "syn"


__all__ = ["POSITIONS", "SHAPES", "Model", "Reaction", "ShapeError", "View", "compare", "configuration",
           "is_diels_alder", "model", "reaction", "relation", "views"]
