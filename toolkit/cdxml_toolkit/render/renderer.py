"""
renderer.py — Render a SchemeDescriptor to a CDXML document.

Supports:
  - linear: single step (substrates → products)
  - sequential: multi-step in a single row
  - wrap: repeat — multi-row L→R with repeated structures
  - wrap: serpentine — zigzag layout (L→R, R→L, L→R, ...) with vertical arrows

Uses RDKit for SMILES → 2D coords (no ChemDraw COM dependency).
Uses cdxml_builder infrastructure for fragment/arrow/text XML generation.
Uses reaction_cleanup-style layout logic for positioning.
"""

from __future__ import annotations

import json
import math
import os
import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from functools import partial
from dataclasses import dataclass, field, replace as dataclass_replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

from ..constants import (
    ACS_BOND_LENGTH,
    ACS_BOND_LENGTH_STR,
    ACS_BOND_SPACING,
    ACS_BOLD_WIDTH,
    ACS_CAPTION_FACE,
    ACS_CAPTION_SIZE,
    ACS_CHAIN_ANGLE_STR,
    ACS_HASH_SPACING,
    ACS_LABEL_FACE,
    ACS_LABEL_FONT,
    ACS_LABEL_SIZE,
    ACS_LINE_WIDTH,
    ACS_MARGIN_WIDTH,
    CDXML_FOOTER,
    CDXML_HEADER,
    LAYOUT_ABOVE_GAP,
    LAYOUT_BELOW_GAP,
    LAYOUT_FRAG_GAP_BONDS,
    LAYOUT_INTER_GAP_BONDS,
    LAYOUT_PLUS_GAP,
    LAYOUT_ROW_GAP,
)
from ..cdxml_utils import ELECTRON_CLEARANCE, LABEL_H_WIDTH, arc_points, atom_label, back_to_front, crossing_issues, declare_crossing_bonds, drawn_fragment_bbox, electron_marks, electron_symbols
from ..cdxml_utils import eta_attachment, hydrogens_lead, incident_vectors, label_issues, line_pitch, plain_line_width, text_line_widths
from ..depiction_geometry import Skeleton
from ..text_formatting import build_formatted_s_xml, drawn_text, normalize_condition_text

from . import atom_maps
from .group_labels import collapse_groups
from .route_graph import convergent_sections, linked_steps
from .schema import (
    ArrowContent,
    LayoutRules,
    RunArrowEntry,
    SchemeDescriptor,
    SectionDescriptor,
    StepDescriptor,
    StepRunArrows,
    StructureRef,
)


# ---------------------------------------------------------------------------
# Text metrics for Arial 10pt Bold in ChemDraw
# (measured via bbox investigation: 135 fragments, 237 texts, 83 arrows)
# ---------------------------------------------------------------------------

_CHAR_WIDTH = 4.7       # average character width (proportional Arial)
RUN_LABEL_GAP = 6.0     # white space between run-arrow labels on one line
_LINE_ADVANCE = 11.5    # line-to-line distance of plain text; see _lines_depth for a block
_CAP_HEIGHT = 9.1       # baseline to top of uppercase letters
_DESCENT = 2.0          # baseline to bottom of descenders

# Fragment bbox padding beyond atom center positions (half of measured excess)
_FRAG_PAD_W = 3.3       # ±3.3 pt per side (6.6 pt total width excess)
_FRAG_PAD_H = 1.45      # ±1.45 pt per side (2.9 pt total height excess)
_LABEL_CHAR_W = 6.0     # Arial 10 pt label character beyond the first
_LABEL_DIGIT_W = 4.0    # subscript count or charge sign


# ---------------------------------------------------------------------------
# Multi-row constants
# ---------------------------------------------------------------------------

# Vertical gap between bottom of row N (including run arrows) and top of row N+1.
# ~55 pts matches real Report-scheme-extr-2 inter-row spacing.
ROW_GAP = 55.0


# ---------------------------------------------------------------------------
# Source JSON loader (reaction_parser output)
# ---------------------------------------------------------------------------

def _load_source_json(path: str) -> Dict[str, Dict]:
    """
    Load reaction_parser JSON, build species lookup by ID and by role.

    Returns a dict mapping keys to species dicts. Keys include:
      - species ID ("sp_0", "sp_1", ...)
      - "SM" / "DP" shortcuts
      - lowercase species name
    """
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    lookup: Dict[str, Dict] = {}
    for sp in data.get("species", []):
        sp_id = sp.get("id", "")
        if sp_id:
            lookup[sp_id] = sp
        if sp.get("is_sm"):
            lookup["SM"] = sp
        if sp.get("is_dp"):
            lookup["DP"] = sp
        # Register by lowercase name for flexible matching
        name = sp.get("name", "")
        if name:
            lookup[name.lower()] = sp
        # Register by CSV name too
        csv_name = sp.get("csv_name", "")
        if csv_name:
            lookup[csv_name.lower()] = sp
    return lookup


# ---------------------------------------------------------------------------
# ID generator (same pattern as cdxml_builder)
# ---------------------------------------------------------------------------

from ..cdxml_builder import _IDGen, drawn_radical, mol_to_atom_bond_dicts  # noqa: E402


# ---------------------------------------------------------------------------
# Resolved structure: SMILES → atoms/bonds in CDXML points
# ---------------------------------------------------------------------------

@dataclass
class ResolvedFragment:
    """A structure that has been resolved to atom/bond data + XML."""
    ref: StructureRef
    atoms: List[Dict]
    bonds: List[Dict]
    xml: str = ""                # <fragment> XML string
    frag_id: int = 0             # XML element ID
    # Bounding box (CDXML points): min_x, min_y, max_x, max_y
    bbox: Tuple[float, float, float, float] = (0, 0, 0, 0)
    # Current center position
    cx: float = 0
    cy: float = 0


@dataclass
class ResolvedStep:
    """A step with all structures resolved and laid out."""
    descriptor: StepDescriptor
    substrates: List[ResolvedFragment]
    products: List[ResolvedFragment]
    above_structures: List[ResolvedFragment]
    above_text: List[str]
    below_text: List[str]
    below_structures: List[ResolvedFragment]
    letters: str = ""  # condition-key letters on the arrow
    # Arrow geometry (set during layout)
    arrow_tail_x: float = 0
    arrow_tail_y: float = 0
    arrow_head_x: float = 0
    arrow_head_y: float = 0


# ---------------------------------------------------------------------------
# SMILES → atom/bond dicts (using structure_from_image + normalize)
# ---------------------------------------------------------------------------

_DEPICTION_CACHE_MAX = 512
_depiction_cache: Dict[Tuple[Any, ...], Tuple[List[Dict], List[Dict]]] = {}


def _cache_get(key: Tuple[Any, ...]) -> Optional[Tuple[List[Dict], List[Dict]]]:
    cached = _depiction_cache.get(key)
    if cached is None:
        return None
    return deepcopy(cached[0]), deepcopy(cached[1])


def _cache_put(key: Tuple[Any, ...], atoms: List[Dict], bonds: List[Dict]) -> None:
    if len(_depiction_cache) >= _DEPICTION_CACHE_MAX:
        _depiction_cache.clear()
    _depiction_cache[key] = (deepcopy(atoms), deepcopy(bonds))


_BOND_UNIT = 1.5  # Angstrom, the bond length of RDKit's depictions


def _depiction_unit(mol: Any) -> Optional[float]:
    """The bond length a fresh depiction is scaled by: None (its average) unless metal bonds, which are longer, distort it."""
    from ..chemistry_semantics import is_metal

    return _BOND_UNIT if any(is_metal(a) and a.GetDegree() for a in mol.GetAtoms()) else None


def _mol_fragment_data(mol: Any, center_x: float, center_y: float,
                       unit: Optional[float] = None, part_ions: bool = True) -> Tuple[List[Dict], List[Dict]]:
    """Atom/bond dicts in CDXML points for a molecule that has 2D coordinates (``unit`` as in normalize_for_cdxml).

    ``part_ions`` moves separate parts out of each other's labels.
    """
    from ..image.structure_from_image import normalize_for_cdxml

    atoms, bonds = normalize_for_cdxml(*_kekulized_dicts(mol), center_x, center_y, unit)
    _make_room(atoms, bonds, part_ions)
    return atoms, bonds


def placed_atoms(mol: Any) -> Tuple[List[Dict], List[Dict]]:
    """Atom/bond dicts in CDXML points for a molecule that has 2D coordinates, its origin kept in place."""
    atoms, bonds = _kekulized_dicts(mol)
    scale = ACS_BOND_LENGTH / _BOND_UNIT
    for a in atoms:
        a["x"], a["y"] = a["x"] * scale, -a["y"] * scale
    _make_room(atoms, bonds)
    return atoms, bonds


def _make_room(atoms: List[Dict], bonds: List[Dict], part_ions: bool = True) -> None:
    """Move atoms whose labels would hide a bond or run into another part."""
    _open_out(atoms, bonds)
    if part_ions:
        _separate_components(atoms, bonds)


def _kekulized_dicts(mol: Any) -> Tuple[List[Dict], List[Dict]]:
    from rdkit import Chem

    source_mol = Chem.Mol(mol)
    # Kekulize a copy for explicit single/double bonds: clearAromaticFlags=True
    # corrupts the mol on failure. Without it, AROMATIC falls back to order 2.
    mol_kek = Chem.RWMol(mol)
    try:
        Chem.Kekulize(mol_kek, clearAromaticFlags=True)
        mol = mol_kek
    except Exception:
        pass
    return _extract_mol_atom_bond_dicts(mol, source_mol=source_mol)


_CROWDED_CENTRE_BOND = 1.4 * ACS_BOND_LENGTH  # shortest bond that _open_out leaves (pt)


def _open_out(atoms: List[Dict], bonds: List[Dict]) -> None:
    """Lengthen the bonds to the end atoms around a centre with five or more neighbours (SbF6-).

    Their directions are too close together for a normal bond to come out from under the labels.
    """
    at = {a["index"]: a for a in atoms}
    near: Dict[int, List[int]] = {}
    for b in bonds:
        near.setdefault(b["atom1"], []).append(b["atom2"])
        near.setdefault(b["atom2"], []).append(b["atom1"])
    for centre, around in near.items():
        for end in around:
            if len(around) >= 5 and len(near[end]) == 1:
                length = math.dist(*((at[i]["x"], at[i]["y"]) for i in (centre, end)))
                longer = max(1.0, _CROWDED_CENTRE_BOND / max(length, 1e-6))
                for axis in ("x", "y"):
                    at[end][axis] = at[centre][axis] + longer * (at[end][axis] - at[centre][axis])


def _trial_fragment(mol: Any) -> str:
    """Fragment XML of a candidate layout; raises when it does not read back as the molecule."""
    return _trial_xml(*_mol_fragment_data(mol, 0.0, 0.0, _depiction_unit(mol)))


def _trial_xml(atoms: List[Dict], bonds: List[Dict]) -> str:
    token = _fragment_receipts.set(None)  # trial drawings are not part of the drawing
    try:
        return _build_fragment(atoms, bonds, _IDGen(1000))[0]
    finally:
        _fragment_receipts.reset(token)


def _improve(mol: Any, **options: Any) -> Any:
    """The best layout for ``mol``, which has 2D coordinates (see :mod:`.depiction`), as a molecule to draw.

    The result shows the hydrogens of ring-fusion stereocentres and those the SMILES spelled out on a
    stereocentre; its other atoms keep their numbers.
    """
    from . import depiction
    from ..chemistry_semantics import is_metal

    written = [a.GetIdx() for a in mol.GetAtoms() if a.HasProp("_written_hydrogen")]
    # Every hydrogen is already an atom, those on a metal set aside.
    plain = any(a.GetAtomicNum() == 1 and not any(map(is_metal, a.GetNeighbors())) for a in mol.GetAtoms())

    def shown(trial: Any, fusion: bool = True) -> Any:
        return trial if plain else depiction.display_hydrogens(trial, written, fusion)

    try:
        depiction.improve(mol, lambda trial: _trial_fragment(shown(trial)), **options)
    except ValueError as exc:
        if "chemical_semantics_changed" not in str(exc):
            raise
        raise ValueError("The structure is valid, but no flat layout could show its stereochemistry. Draw it in "
                         f"ChemDraw, or give a molfile or CDXML with coordinates. ({exc})") from exc
    depiction.declare_crossings(mol)
    full = shown(mol)
    if full.GetNumAtoms() > mol.GetNumAtoms() + len(written):
        # Hydrogens nobody asked for must not crowd the drawing.
        lean = shown(mol, False)
        if len(label_issues(ET.fromstring(_trial_fragment(full)))) > len(
                label_issues(ET.fromstring(_trial_fragment(lean)))):
            return lean
    return full


def _lay_out(mol: Any, adjust: Optional[Callable[[Any], None]] = None, *, straighten: bool = False,
             geometry: Optional[str] = None) -> Any:
    """Give ``mol`` its 2D coordinates, every layout passed through ``adjust``; returns the molecule to draw."""
    from rdkit import Chem

    from .chelate_layout import chelate_layouts, chelate_metals
    from .coordination_layout import (
        coordination_coordinates, coordination_metal, crossing_layouts, other_layouts, settle_isomer)
    from .depiction import compute_coords, conventional, place, positions
    from ..chemistry_semantics import has_metal_stereo

    metal = settle_isomer(mol, geometry)  # without a view of its own, any layout that can show the isomer will do
    if metal is not None:
        if geometry is None and mol.GetAtomWithIdx(metal).GetDegree() == 4 and chelate_metals(mol):
            trial = Chem.Mol(mol)
            if _first_clear(trial, chelate_layouts(), _trial_fragment, apart=True):
                place(mol, positions(trial))
                return _improve(mol, layouts=[], orient=lambda trial: None, tolerance=math.inf)
        coordination_coordinates(mol, metal, geometry)
        flat = Chem.Mol(mol)
        drawn = _improve(mol, layouts=other_layouts(mol, metal, geometry), orient=lambda trial: None)
        if (geometry is None and chelate_metals(flat) and not _is_clear(drawn, _trial_fragment)
                and _first_clear(flat, chelate_layouts(), _trial_fragment)):
            return _improve(flat, layouts=[], orient=lambda trial: None, tolerance=math.inf)
        return drawn
    crossing = [] if adjust else crossing_layouts(mol, geometry)
    if crossing and has_metal_stereo(mol):  # the other layouts leave its wedges no room
        try:
            crossing[0][1](mol)
            return _improve(mol, layouts=crossing[1:], orient=lambda trial: None)
        except ValueError:
            pass
    if chelate_metals(mol):
        layouts = chelate_layouts()
        try:
            clear = (_first_clear(mol, layouts, _trial_fragment)
                     or _first_clear(mol, chelate_layouts(longest=True), _trial_fragment))
        except ValueError:  # some other kind of ring through a metal
            pass
        else:
            tolerance = {"tolerance": math.inf} if clear else {}  # a clear one stands as it is
            return _improve(mol, layouts=layouts[1:], orient=lambda trial: None, **tolerance)
    compute_coords(mol, straighten)
    if adjust is None:
        return _improve(mol, extra=[*crossing, *_long_metal_bonds(mol, straighten)])
    adjust(mol)

    def orient(trial: Any) -> None:
        conventional(trial)
        adjust(trial)

    return _improve(mol, orient=orient)


def _eta_fragment_data(mol: Any, hapto: Sequence, center_x: float, center_y: float) -> Tuple[List[Dict], List[Dict]]:
    """Atom/bond dicts of a complex with eta-n ligands; ``hapto`` lists (metal, ligand atoms).

    A cyclopentadienyl or allyl ligand and its metal are drawn without the charges that SMILES needs.
    """
    # A metal has no bond to its eta-n ligands here, but it stands where it belongs.
    atoms, bonds = _mol_fragment_data(mol, center_x, center_y, _BOND_UNIT, part_ions=False)
    at = {a["index"]: a for a in atoms}
    atoms[0]["_hapto"] = [(metal + 1, [i + 1 for i in ligand]) for metal, ligand in hapto]
    for metal, ligand in atoms[0]["_hapto"]:
        anions = [i for i in ligand if at[i].get("charge") == -1 and at[i].get("num_hydrogens") is not None]
        if len(anions) == 1 and (at[metal].get("charge") or 0) > 0:
            at[anions[0]].update(charge=0, eta_anion=True)
            at[metal]["charge"] -= 1
    return atoms, bonds


def _lay_out_eta(mol: Any, adjust: Optional[Callable[[Any], None]] = None, *, hapto: Sequence) -> None:
    """Coordinates for a complex with eta-n ligands. ``mol`` may lack the atoms of contracted ligands."""
    from rdkit import Chem

    from . import depiction
    from .chelate_layout import chelate_layouts, chelate_metals
    from .sandwich_layout import sandwich_coordinates

    if mol.HasProp("_reduced_from"):
        number = {old: new for new, old in enumerate(json.loads(mol.GetProp("_reduced_from")))}
        hapto = [(number[metal], [number[i] for i in ligand]) for metal, ligand in hapto]
    metal = hapto[0][0]
    if (len({m for m, _ in hapto}) == 1 and len(hapto) < 3 and metal not in chelate_metals(mol)
            and all(len(ligand) > 4 for _, ligand in hapto)):
        sandwich_coordinates(mol, hapto)
        return

    def draw(trial: Any) -> str:
        return _trial_xml(*_eta_fragment_data(trial, hapto, 0.0, 0.0))

    def moved(trial: Any, layout: Optional[Callable[[Any], None]] = None) -> Any:
        """The molecule itself with the coordinates of ``trial``, or those that ``layout`` gives it."""
        shown = Chem.Mol(mol)
        depiction.place(shown, depiction.positions(trial))
        if layout is not None:
            layout(shown)
        return shown

    def on_linked(trial: Any, layout: Callable[[Any], None]) -> None:
        depiction.place(trial, depiction.positions(moved(trial, layout)))

    layouts = chelate_layouts(hapto)
    if _first_clear(mol, layouts, draw) or _first_clear(mol, chelate_layouts(hapto, longest=True), draw):
        return
    linked = Chem.RWMol(mol)  # groups are moved about bonds, so each ligand needs one to its metal
    for metal, ligand in hapto:
        linked.AddBond(int(metal), int(ligand[0]), Chem.BondType.ZERO)
    depiction.improve(linked, lambda trial: draw(moved(trial)), orient=lambda trial: None,
                      layouts=[(name, partial(on_linked, layout=layout)) for name, layout in layouts[1:]])
    depiction.place(mol, depiction.positions(linked))


def _is_clear(mol: Any, draw: Callable[[Any], str]) -> bool:
    """Whether the drawing of ``mol`` reads back as the molecule and has no findings."""
    try:
        fragment = ET.fromstring(draw(mol))
    except ValueError:
        return False
    return not label_issues(fragment) and not crossing_issues(fragment)


def _first_clear(mol: Any, layouts: Sequence, draw: Callable[[Any], str], apart: bool = False) -> bool:
    """Give ``mol`` the first of the ``layouts`` that has no findings, else the first one; say whether it is clear.

    One in which no part comes close to another goes first; with ``apart`` only such a one counts as clear.
    The order of the layouts is their rank and none is turned: they all stand the usual way round.
    """
    from rdkit import Chem

    skeleton, close = Skeleton.of(mol), None
    for _, layout in layouts:
        trial = Chem.Mol(mol)
        layout(trial)
        if _is_clear(trial, draw):
            if not skeleton.touching(trial.GetConformer().GetPositions()):
                layout(mol)
                return True
            close = close or (None if apart else layout)
    (close or layouts[0][1])(mol)
    return close is not None


def _long_metal_bonds(mol: Any, straighten: bool) -> List[Tuple[str, Callable[[Any], None]]]:
    """More layouts for :func:`_improve`: the metal bonds longer, where the labels at their ends hide them."""
    from ..chemistry_semantics import is_metal
    from ..publication.house_styles import group_matches
    from .depiction import compute_coords
    from .ligand_labels import LIGAND_LABELS, lengthen_metal_bonds

    if not any(is_metal(a) and a.GetDegree() > 1 for a in mol.GetAtoms()) or group_matches(
            mol, LIGAND_LABELS):  # a bulky phosphine is written as a label instead
        return []

    def with_long_bonds(trial: Any, times: int) -> None:
        compute_coords(trial, straighten)
        for _ in range(times):
            lengthen_metal_bonds(trial)

    return [("longer metal bonds", partial(with_long_bonds, times=1)),
            ("longest metal bonds", partial(with_long_bonds, times=2))]


def _smiles_to_fragment_data(
    smiles: str,
    center_x: float = 200.0,
    center_y: float = 300.0,
    straighten: bool = False,
    written_hydrogens: bool = False,
    ligand_labels: Tuple[str, ...] = (),
    hapto: Tuple[Tuple[int, Tuple[int, ...]], ...] = (),
    geometry: Optional[str] = None,
    chain: Tuple[int, ...] = (),
) -> Optional[Tuple[List[Dict], List[Dict]]]:
    """
    Convert SMILES to atom/bond dicts in CDXML point coordinates.

    Returns (atoms, bonds) or None on failure.
    """
    cache_key = ("smiles", smiles, round(center_x, 4), round(center_y, 4), straighten, written_hydrogens,
                 tuple(ligand_labels), tuple(hapto), geometry, tuple(chain))
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        from rdkit import Chem
    except ImportError:
        raise RuntimeError("RDKit is required for SMILES→structure conversion")

    from ..chemistry_semantics import (
        mark_written_hydrogens, mol_from_smiles, mol_with_written_hydrogens, show_hydrides)
    from .metal_stereo import with_hydrides

    mol = mol_from_smiles(smiles, hydrogens=written_hydrogens)
    if mol is None:
        return None
    mol = with_hydrides(mol)

    from .ligand_labels import compute_contracted

    if hapto:
        mol = show_hydrides(mol, {metal for metal, _ in hapto})
        lay_out = partial(_lay_out_eta, hapto=hapto)
        if not (ligand_labels and compute_contracted(mol, ligand_labels, lay_out)):
            lay_out(mol)
        atoms, bonds = _eta_fragment_data(mol, hapto, center_x, center_y)
        _cache_put(cache_key, atoms, bonds)
        return atoms, bonds
    if chain:
        from .chain_layout import chain_coordinates

        chain_coordinates(mol, *chain)
        atoms, bonds = _mol_fragment_data(mol, center_x, center_y, _BOND_UNIT)
        _cache_put(cache_key, atoms, bonds)
        return atoms, bonds

    if not written_hydrogens:
        mark_written_hydrogens(mol, smiles)
        mol = show_hydrides(mol)
    lay_out = partial(_lay_out, straighten=straighten, geometry=geometry)
    if not (ligand_labels and compute_contracted(mol, ligand_labels, lay_out)):
        mol = lay_out(mol)
    atoms, bonds = _mol_fragment_data(mol, center_x, center_y, _depiction_unit(mol))
    _cache_put(cache_key, atoms, bonds)
    return atoms, bonds


def _extract_mol_atom_bond_dicts(mol: Any, source_mol: Optional[Any] = None) -> Tuple[List[Dict], List[Dict]]:
    """Extract atom/bond dicts from *mol*, preserving dative bonds, radicals, and pre-Kekulize semantic_key."""
    from ..chemistry_semantics import semantic_key

    atoms, bonds = mol_to_atom_bond_dicts(mol, normalize=False)
    if atoms:
        atoms[0]["_source_cxsmiles"] = semantic_key(source_mol if source_mol is not None else mol)
    for data, atom in zip(atoms, mol.GetAtoms()):
        if atom.GetAtomMapNum():
            data["atom_map"] = atom.GetAtomMapNum()
    return atoms, bonds


_ION_GAP = 4.5  # white space between the labels of two ions of a salt (pt)


def _separate_components(atoms: List[Dict], bonds: List[Dict]) -> None:
    """Move the parts of a salt apart where their labels would run together.

    RDKit places disconnected parts one bond apart whatever their labels, so
    Na+ and OH- printed as "OHNa+". Parts that already clear each other keep
    RDKit's placement; the drawing stays centred where it was.
    """
    owner = {a["index"]: a["index"] for a in atoms}

    def root(i):
        while owner[i] != i:
            i = owner[i]
        return i

    for b in bonds:
        owner[root(b["atom1"])] = root(b["atom2"])
    parts: Dict[int, List[Dict]] = {}
    for a in atoms:
        parts.setdefault(root(a["index"]), []).append(a)
    if len(parts) < 2:
        return
    before = _fragment_bbox(atoms)
    def extent(part):
        # A label is about 10 pt tall, taller than a bare carbon's box.
        x1, _, x2, _ = _fragment_bbox(part)
        reach = [5.0 if _label_overhang(a) or a.get("symbol", "C") != "C" else _FRAG_PAD_H for a in part]
        return (x1, min(a["y"] - r for a, r in zip(part, reach)),
                x2, max(a["y"] + r for a, r in zip(part, reach)))

    placed: List[List[Dict]] = []
    for part in sorted(parts.values(), key=lambda p: _fragment_bbox(p)[0]):
        for other in placed:
            box, other_box = extent(part), extent(other)
            level = box[1] < other_box[3] and other_box[1] < box[3]
            if level and box[0] < other_box[2] + _ION_GAP:
                _shift_atoms(part, other_box[2] + _ION_GAP - box[0], 0.0)
        placed.append(part)
    after = _fragment_bbox(atoms)
    _shift_atoms(atoms, (before[0] + before[2] - after[0] - after[2]) / 2.0, 0.0)


def _align_mol_to_reference(
    target_mol,
    ref_mol,
    center_x: float = 200.0,
    center_y: float = 300.0,
    straighten: bool = False,
) -> Optional[Tuple[List[Dict], List[Dict]]]:
    """
    Align target_mol's 2D layout to ref_mol using MCS, then extract
    atom/bond dicts in CDXML coordinates.

    Uses RDKit's GenerateDepictionMatching2DStructure to orient the target
    so its shared scaffold matches the reference orientation.

    Returns (atoms, bonds) or None if alignment fails or MCS is too small.
    """
    try:
        from rdkit import Chem
        from rdkit.Chem import rdFMCS
        from ..chemistry_diff import depict_on
        from ..chemistry_semantics import full_cxsmiles
        from .chelate_layout import chelate_metals
        from .coordination_layout import coordination_metal
    except ImportError:
        return None

    if target_mol is None or ref_mol is None:
        return None
    if coordination_metal(target_mol) is not None or chelate_metals(target_mol):
        return None  # its donors have fixed places round the metal

    cache_key: Optional[Tuple[Any, ...]] = None
    try:
        cache_key = (
            "align",
            full_cxsmiles(target_mol),
            full_cxsmiles(ref_mol),
            tuple(a.GetIdx() for a in target_mol.GetAtoms() if a.HasProp("_written_hydrogen")),
            round(center_x, 4),
            round(center_y, 4),
            straighten,
        )
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached
    except Exception:
        cache_key = None

    # Find MCS between target and reference
    try:
        mcs_result = rdFMCS.FindMCS(
            [target_mol, ref_mol],
            timeout=5,
            ringMatchesRingOnly=True,
            completeRingsOnly=True,
        )
    except Exception:
        return None

    if mcs_result.numAtoms < 3:
        return None  # MCS too small for meaningful alignment

    # Build the MCS query mol
    mcs_mol = Chem.MolFromSmarts(mcs_result.smartsString)
    if mcs_mol is None:
        return None

    # Get substructure matches
    ref_match = ref_mol.GetSubstructMatch(mcs_mol)
    target_match = target_mol.GetSubstructMatch(mcs_mol)

    if not ref_match or not target_match:
        return None

    # Build atom map: (ref_idx, target_idx) for MCS atoms
    atom_map = list(zip(ref_match, target_match))

    from .depiction import UNEVEN, compute_coords, orient_like, positions

    # Ensure reference has 2D coordinates
    if ref_mol.GetNumConformers() == 0:
        compute_coords(ref_mol, straighten)

    # Generate aligned 2D coordinates for target
    try:
        compute_coords(target_mol, straighten)
        if not depict_on(target_mol, ref_mol, atom_map):
            compute_coords(target_mol, straighten)
    except Exception:
        # Alignment failed — fall back to standard coords
        compute_coords(target_mol, straighten)
    # Clear labels and an even skeleton matter more than matching the reference atom by atom, but the
    # reference was the best layout of its own skeleton, so a small gain is no reason to leave it.
    shared = positions(ref_mol)[list(ref_match)]
    target_mol = _improve(target_mol, tolerance=UNEVEN + Skeleton.of(ref_mol).measure(positions(ref_mol)).penalty,
                          orient=lambda trial: orient_like(trial, target_match, shared),
                          extra=_long_metal_bonds(target_mol, straighten))
    atoms, bonds = _mol_fragment_data(target_mol, center_x, center_y, _depiction_unit(target_mol))

    if cache_key is not None:
        _cache_put(cache_key, atoms, bonds)

    return atoms, bonds


# ---------------------------------------------------------------------------
# Fragment XML builder (adapted from cdxml_builder._build_fragment)
# ---------------------------------------------------------------------------

# Element number lookup
ELEMENT_NUMBERS = {
    "H":  1,  "He": 2,  "Li": 3,  "Be": 4,  "B":  5,  "C":  6,  "N":  7,
    "O":  8,  "F":  9,  "Ne": 10, "Na": 11, "Mg": 12, "Al": 13, "Si": 14,
    "P":  15, "S":  16, "Cl": 17, "Ar": 18, "K":  19, "Ca": 20, "Ti": 22,
    "V":  23, "Cr": 24, "Mn": 25, "Fe": 26, "Co": 27, "Ni": 28, "Cu": 29,
    "Zn": 30, "Ga": 31, "Ge": 32, "As": 33, "Se": 34, "Br": 35, "Kr": 36,
    "Rb": 37, "Sr": 38, "Zr": 40, "Mo": 42, "Ru": 44, "Rh": 45, "Pd": 46,
    "Ag": 47, "Cd": 48, "In": 49, "Sn": 50, "Sb": 51, "Te": 52, "I":  53,
    "Xe": 54, "Cs": 55, "Ba": 56, "La": 57, "Ce": 58, "Pr": 59, "Nd": 60,
    "W":  74, "Re": 75, "Os": 76, "Ir": 77, "Pt": 78, "Au": 79, "Hg": 80,
    "Tl": 81, "Pb": 82, "Bi": 83,
}

# Bond stereo
BOND_STEREO_ATTR = {
    1: "WedgeBegin",
    4: "Wavy",
    6: "WedgedHashBegin",
}


from contextvars import ContextVar

_fragment_receipts = ContextVar('fragment_receipts', default=None)


def _build_fragment(
    atoms: List[Dict],
    bonds: List[Dict],
    ids: _IDGen,
) -> Tuple[str, Dict[int, int], int]:
    """
    Build a <fragment> XML string from atom/bond dicts.

    Returns (xml_string, atom_id_map, fragment_xml_id).
    """
    atom_id_map: Dict[int, int] = {}
    frag_id = ids.next()

    xs = [a["x"] for a in atoms]
    ys = [a["y"] for a in atoms]
    bb_x1, bb_y1 = min(xs), min(ys)
    bb_x2, bb_y2 = max(xs), max(ys)

    vectors = incident_vectors(atoms, bonds)
    symbols: List[str] = []
    lines: List[str] = []
    lines.append(
        f'<fragment id="{frag_id}" '
        f'BoundingBox="{bb_x1:.2f} {bb_y1:.2f} {bb_x2:.2f} {bb_y2:.2f}" '
        f'Z="{ids.next()}">'
    )

    for a in atoms:
        atom_xml_id = ids.next()
        atom_id_map[a["index"]] = atom_xml_id
        ax, ay = a["x"], a["y"]
        z = ids.next()

        sym = a.get("symbol", "C")
        elem_num = a.get('atomic_number', ELEMENT_NUMBERS.get(sym, 6))
        nh = a.get("num_hydrogens")
        charge = a.get("charge", 0)
        isotope = a.get("isotope")
        rad_attr_val, unpaired = drawn_radical(a)

        attrs = [
            f'id="{atom_xml_id}"',
            f'p="{ax:.2f} {ay:.2f}"',
            f'Z="{z}"',
        ]

        is_carbon = (sym == "C" and not charge and not isotope and not a.get("show_symbol"))
        is_variable = elem_num == 0
        if is_variable:
            # Element=0 is accepted by some parsers but cannot be opened by
            # ChemDraw. Use its native generic substituent node instead.
            # An isotope on a wildcard is its R-group number, as in SMILES from an R-group table: [1*] is R1.
            if charge:
                raise ValueError('Charged variable atoms are unsupported')
            attrs.extend(['NodeType="GenericNickname"', f'GenericNickname="R{isotope or ""}"'])
        elif not is_carbon:
            attrs.append(f'Element="{elem_num}"')
            if nh is not None:
                attrs.append(f'NumHydrogens="{nh}"')
            if isotope:
                attrs.append(f'Isotope="{isotope}"')
            attrs.append('NeedsClean="yes"')
            if charge:
                attrs.append(f'Charge="{charge}"')
        elif (rad_attr_val or a.get("eta_anion")) and nh is not None:
            attrs.append(f'NumHydrogens="{nh}"')

        if rad_attr_val:
            attrs.append(f'Radical="{rad_attr_val}"')
            symbols += electron_symbols(atom_xml_id, electron_marks(
                ax, ay, vectors[a["index"]], rad_attr_val, unpaired, sym, nh or 0, charge), ids.next)

        if a.get('enhanced_stereo_type'):
            attrs.append(f'EnhancedStereoType="{a["enhanced_stereo_type"]}"')
            attrs.append(f'EnhancedStereoGroupNum="{a["enhanced_stereo_group"]}"')

        if is_carbon and not rad_attr_val:
            lines.append(f'<n {" ".join(attrs)}/>')
        else:
            # A heteroatom needs a text label. So does a radical carbon: whether ChemDraw
            # writes one of its own accord depends on the document, and it brings its own dot.
            label, display = ("", "Auto") if is_variable else atom_label(
                sym, nh or 0, isotope or 0, charge, vectors[a["index"]])
            if display != "Auto":
                attrs.append(f'LabelDisplay="{display}"')
            lines.append(f'<n {" ".join(attrs)}>')
            lx = ax - 3.25
            ly = ay + 3.52
            # The first letter is centred on the atom and the rest ("r" of Br) follows it.
            label_w = max(len(sym) * 5.5, 6.0)
            lbx1 = ax - 3.0
            lby1 = ay - 7.52
            lbx2 = lbx1 + label_w
            lby2 = ay
            tid = ids.next()
            lines.append(
                f'<t id="{tid}" p="{lx:.2f} {ly:.2f}" '
                f'BoundingBox="{lbx1:.2f} {lby1:.2f} {lbx2:.2f} {lby2:.2f}" '
                f'LabelJustification="{display}">'
            )
            if is_variable:
                lines.append(f'<s font="{ACS_LABEL_FONT}" size="{ACS_LABEL_SIZE}" '
                             f'color="0" face="{ACS_LABEL_FACE}">R</s>')
                if isotope:
                    lines.append(f'<s font="{ACS_LABEL_FONT}" size="{ACS_LABEL_SIZE}" '
                                 f'color="0" face="64">{isotope}</s>')
            else:
                lines.append(label)
            lines.append('</t>')
            lines.append('</n>')

    # Bonds
    written: Dict[Any, Tuple[int, int]] = {}
    for i in back_to_front(bonds):
        b = bonds[i]
        bid = ids.next()
        z = ids.next()
        a1 = atom_id_map.get(b["atom1"], 0)
        a2 = atom_id_map.get(b["atom2"], 0)
        order = b.get("order", 1)
        order_str_upper = str(order).upper()
        if order_str_upper.endswith("DATIVEL"):
            a1, a2 = a2, a1

        attrs = [
            f'id="{bid}"',
            f'Z="{z}"',
            f'B="{a1}"',
            f'E="{a2}"',
        ]
        if order == 2 or order == "2":
            attrs.append('Order="2"')
        elif order == 3 or order == "3":
            attrs.append('Order="3"')
        elif b.get("dative") or order in ("dative", 9) or "DATIVE" in order_str_upper:
            attrs.append('Order="dative"')

        cfg = b.get("cfg", 0)
        if cfg in BOND_STEREO_ATTR:
            attrs.append(f'Display="{BOND_STEREO_ATTR[cfg]}"')

        dp = b.get("double_pos")
        if dp:
            attrs.append(f'DoublePosition="{dp}"')
        if b.get("open_geometry"):
            attrs.append('BS="U"')

        written[b.get("index", -i - 1)] = (len(lines), bid)
        lines.append(f'<b {" ".join(attrs)}/>')

    declare_crossing_bonds(lines, bonds, written)
    lines += symbols
    place = {a["index"]: (a["x"], a["y"]) for a in atoms}
    for metal, ligand in (atoms[0].get("_hapto") or ()) if atoms else ():
        lines += [ET.tostring(element, encoding="unicode") for element in eta_attachment(
            ids.next(), ids.next(), [(atom_id_map[k], *place[k]) for k in ligand], atom_id_map[metal])]
    lines.append('</fragment>')
    fragment_xml = "\n".join(lines)
    source_cx = atoms[0].get('_source_cxsmiles') if atoms else None
    if source_cx:
        from ..chemistry_semantics import validate_fragment
        receipt = validate_fragment(source_cx, fragment_xml)
        collector = _fragment_receipts.get()
        if collector is not None:
            mapped = [(a['atom_map'], atom_id_map[a['index']], a['atomic_number'], a.get('isotope', 0))
                      for a in atoms if a.get('atom_map')]
            if mapped:
                receipt['mapped_nodes'] = mapped
            collector.append({'fragment_id': frag_id, **receipt})
    return fragment_xml, atom_id_map, frag_id


# ---------------------------------------------------------------------------
# Text builder
# ---------------------------------------------------------------------------

def _lines_depth(lines: List[str], size: float = 10.0, formatted: bool = True) -> float:
    """From the first baseline of a text block to its last."""
    if len(lines) < 2:
        return 0.0
    runs = "".join(build_formatted_s_xml(line) for line in lines) if formatted else ""
    return (len(lines) - 1) * line_pitch(re.findall(r'face="(\d+)"', runs), size)


def _build_text_element(
    text_lines: List[str],
    x: float,
    y: float,
    ids: _IDGen,
    justification: str = "Center",
    use_formatting: bool = True,
    font_size: Optional[float] = None,
) -> Tuple[str, int]:
    """
    Build a standalone <t> element for condition text.

    Parameters
    ----------
    font_size : float, optional
        Override font size (default: ACS_CAPTION_SIZE, typically 10pt).

    Returns (xml_string, text_xml_id).
    """
    size = float(font_size if font_size is not None else ACS_CAPTION_SIZE)
    scale = size / float(ACS_CAPTION_SIZE)
    char_w = _CHAR_WIDTH * scale
    cap_h = _CAP_HEIGHT * scale
    descent = _DESCENT * scale

    tid = ids.next()
    z = ids.next()

    max_chars = max((len(drawn_text(ln) if use_formatting else ln) for ln in text_lines), default=1)
    w = max_chars * char_w
    if not use_formatting and text_lines:
        # Short labels with wide glyphs (especially %) otherwise wrap in ChemDraw.
        w = max(w, max(plain_line_width(line, size) for line in text_lines) + scale)

    if justification == "Left":
        bx1, bx2 = x, x + w
    elif justification == "Right":
        bx1, bx2 = x - w, x
    else:
        bx1, bx2 = x - w / 2.0, x + w / 2.0
    by1 = y - cap_h
    by2 = y + _lines_depth(text_lines, size, use_formatting) + descent

    parts = [
        f'<t id="{tid}" p="{x:.2f} {y:.2f}" '
        f'BoundingBox="{bx1:.2f} {by1:.2f} {bx2:.2f} {by2:.2f}" '
        f'Z="{z}" '
        f'CaptionJustification="{justification}" '
        f'Justification="{justification}" '
        f'LineHeight="auto">'
    ]

    if use_formatting:
        # Use chemistry-aware text formatting for each line.
        # ChemDraw requires \n INSIDE <s> text content for line breaks —
        # newlines between XML elements are treated as whitespace.
        formatted_runs = []
        for i, line in enumerate(text_lines):
            run = build_formatted_s_xml(
                line,
                font=ACS_LABEL_FONT,
                size=size,
                color="0",
            )
            if i < len(text_lines) - 1:
                # Inject \n before the closing </s> of this line's last run
                # so ChemDraw renders a line break
                last_close = run.rfind("</s>")
                if last_close >= 0:
                    run = run[:last_close] + "\n" + run[last_close:]
            formatted_runs.append(run)
        parts.append("".join(formatted_runs))
    else:
        text = "\n".join(xml_escape(ln) for ln in text_lines)
        parts.append(
            f'<s font="{ACS_LABEL_FONT}" size="{size}" '
            f'color="0" face="{ACS_CAPTION_FACE}">{text}</s>'
        )

    parts.append("</t>")
    return "\n".join(parts), tid


def above_arrow_baseline(arrow_y: float, lines: List[str]) -> float:
    """First-line baseline of an above-arrow text block whose lines stack upward.

    The block's visual bottom sits LAYOUT_BELOW_GAP above the arrow shaft, so
    extra lines push the first line up instead of running into the arrow.
    """
    return arrow_y - LAYOUT_BELOW_GAP - (_lines_depth(lines) + _DESCENT)


def below_arrow_baseline(arrow_y: float) -> float:
    """First-line baseline of a below-arrow text block (its top LAYOUT_BELOW_GAP under the shaft)."""
    return arrow_y + LAYOUT_BELOW_GAP + _CAP_HEIGHT


def _build_label_element(
    label: str,
    x: float,
    y: float,
    ids: _IDGen,
) -> Tuple[str, int]:
    """Build a compound number label (e.g. "1", "2") centered below a structure."""
    return _build_text_element(
        [label], x, y, ids, justification="Center", use_formatting=False,
    )


# ---------------------------------------------------------------------------
# Arrow builder
# ---------------------------------------------------------------------------

def _arrow_kind(style: Optional[str]) -> Optional[str]:
    """The ``kind`` for _build_arrow: the styles that change the shape."""
    return style if style in ("reversible", "resonance", "retrosynthetic") else None


def _build_arrow(
    tail_x: float,
    tail_y: float,
    head_x: float,
    head_y: float,
    ids: _IDGen,
    dashed: bool = False,
    nogo: bool = False,
    kind: Optional[str] = None,
    arc: Optional[Tuple[float, float, float, float]] = None,
) -> Tuple[str, int]:
    """Build an <arrow> element. Returns (xml_string, arrow_xml_id).

    Parameters
    ----------
    nogo : bool
        If True, adds ``NoGo="Cross"`` — ChemDraw's native failed-arrow
        rendering (bold X through the arrow shaft).
    kind : "reversible" | "resonance" | "retrosynthetic" | None
        ``reversible`` is ChemDraw's equilibrium arrow (two half-headed
        shafts); ``resonance`` is one shaft with a full head at both ends;
        ``retrosynthetic`` is the open double-shafted arrow to the precursors.
    arc : (centre x, centre y, radius, degrees), optional
        Bend the arrow along this circle, clockwise from tail to head.
    """
    aid = ids.next()
    z = ids.next()

    bx1 = min(tail_x, head_x)
    by1 = min(tail_y, head_y) - 4.0
    bx2 = max(tail_x, head_x)
    by2 = max(tail_y, head_y) + 4.0

    if arc is not None:
        points = arc_points(arc, (tail_x, tail_y))
        bx1, by1 = min(x for x, _ in points) - 2.0, min(y for _, y in points) - 2.0
        bx2, by2 = max(x for x, _ in points) + 2.0, max(y for _, y in points) + 2.0

    attrs = [
        f'id="{aid}"',
        f'BoundingBox="{bx1:.2f} {by1:.2f} {bx2:.2f} {by2:.2f}"',
        f'Z="{z}"',
        f'FillType="None"',
        f'ArrowheadHead="Full"',
        f'ArrowheadType="Solid"',
        f'HeadSize="1000"',
        f'ArrowheadCenterSize="875"',
        f'ArrowheadWidth="250"',
        f'Head3D="{head_x:.2f} {head_y:.2f} 0"',
        f'Tail3D="{tail_x:.2f} {tail_y:.2f} 0"',
        f'LineWidth="{ACS_LINE_WIDTH}"',
    ]

    if kind == "reversible":
        attrs = [a for a in attrs if not a.startswith('ArrowheadHead=')]
        attrs += ['ArrowheadHead="HalfLeft"', 'ArrowheadTail="HalfLeft"',
                  'ArrowShaftSpacing="300"']
    elif kind == "resonance":
        attrs.append('ArrowheadTail="Full"')
    elif kind == "retrosynthetic":
        attrs = [a for a in attrs if not a.startswith('ArrowheadType=')]
        attrs += ['ArrowheadType="Angle"', 'ArrowShaftSpacing="300"', 'LineType="Double"']
    if dashed:
        attrs.append('LineType="Dashed"')
    if nogo:
        attrs.append('NoGo="Cross"')
    if arc is not None:
        x, y, r, degrees = arc
        # ChemDraw counts AngularSize anticlockwise, so an arc drawn clockwise is negative.
        attrs += [f'AngularSize="{-degrees:.2f}"', f'Center3D="{x:.2f} {y:.2f} 0"',
                  f'MajorAxisEnd3D="{x + r:.2f} {y:.2f} 0"', f'MinorAxisEnd3D="{x:.2f} {y + r:.2f} 0"']

    xml = f'<arrow {" ".join(attrs)}/>'
    return xml, aid


def _build_failed_x(
    cx: float,
    cy: float,
    ids: _IDGen,
) -> str:
    """Build a bold 'X' text element centered on an arrow midpoint.

    .. deprecated::
        Use ``NoGo="Cross"`` on the ``<arrow>`` element instead.
        This function is kept for backwards compatibility.
    """
    tid = ids.next()
    z = ids.next()
    # Position slightly above arrow line so X sits centered on it
    py = cy + 3.5  # baseline offset — text anchor is at baseline
    return (
        f'<t id="{tid}" p="{cx:.2f} {py:.2f}" Z="{z}" '
        f'Justification="Center" InterpretChemically="no" '
        f'CaptionJustification="Center">\n'
        f'<s font="{ACS_LABEL_FONT}" size="12" color="0" face="1">X</s>\n'
        f'</t>'
    )


def _split_letters(text_lines: List[str], condition_key: Optional[Dict[str, str]]) -> Tuple[str, List[str]]:
    """The line of key letters among an arrow's text ("a" or "b,c"), and the other lines."""
    for k, line in enumerate(text_lines):
        letters = [part.strip() for part in line.split(",")]
        if condition_key and all(letter in condition_key for letter in letters):
            return ",".join(letters), text_lines[:k] + text_lines[k + 1:]
    return "", text_lines


def _build_letter_label(
    letter: str,
    cx: float,
    y: float,
    ids: _IDGen,
) -> Tuple[str, int]:
    """Build a small letter label centered above an arrow."""
    tid = ids.next()
    z = ids.next()
    # Position slightly above arrow line
    py = y - 6.0
    xml = (
        f'<t id="{tid}" p="{cx:.2f} {py:.2f}" Z="{z}" '
        f'Justification="Center" InterpretChemically="no" '
        f'CaptionJustification="Center">\n'
        f'<s font="{ACS_LABEL_FONT}" size="8" color="0" face="1">'
        f'{xml_escape(letter)}</s>\n'
        f'</t>'
    )
    return xml, tid


def _build_condition_key(
    condition_key: Dict[str, str],
    left_x: float,
    top_y: float,
    ids: _IDGen,
) -> Tuple[str, float]:
    """Build the condition key block below the scheme.

    Returns (xml_string, bottom_y).
    """
    xml_parts: List[str] = []
    y = top_y
    for letter in sorted(condition_key.keys()):
        text = condition_key[letter]
        tid = ids.next()
        z = ids.next()
        # Format: "(a) conditions text" — letter in italic, rest in regular
        # Use build_formatted_s_xml for chemistry-aware subscript formatting
        letter_run = (
            f'<s font="{ACS_LABEL_FONT}" size="{ACS_CAPTION_SIZE}" '
            f'color="0" face="2">({xml_escape(letter)})</s>'
        )
        text_run = build_formatted_s_xml(
            f" {text}",
            font=ACS_LABEL_FONT,
            size=ACS_CAPTION_SIZE,
            color="0",
        )
        xml_parts.append(
            f'<t id="{tid}" p="{left_x:.2f} {y:.2f}" Z="{z}" '
            f'InterpretChemically="no">\n'
            f'{letter_run}{text_run}\n'
            f'</t>'
        )
        y += 14.0  # line spacing
    return "\n".join(xml_parts), y


def _scheme_xml(step_metadata: List[Dict[str, Any]], ids: _IDGen) -> str:
    """A <scheme> with one <step> per record of drawn reactant, product, arrow and text ids."""
    scheme_parts = [f'<scheme id="{ids.next()}">']
    for meta in step_metadata:
        attrs = [f'id="{ids.next()}"']
        for key, name in (("reactant_ids", "ReactionStepReactants"),
                          ("product_ids", "ReactionStepProducts")):
            if meta[key]:
                attrs.append(f'{name}="{" ".join(str(x) for x in meta[key])}"')
        attrs.append(f'ReactionStepArrows="{meta["arrow_id"]}"')
        for key, name in (("above_ids", "ReactionStepObjectsAboveArrow"),
                          ("below_ids", "ReactionStepObjectsBelowArrow")):
            if meta[key]:
                attrs.append(f'{name}="{" ".join(str(x) for x in meta[key])}"')
        scheme_parts.append(f'<step {" ".join(attrs)}/>')
    scheme_parts.append('</scheme>')
    return "\n".join(scheme_parts)


def _build_vertical_arrow(
    x: float,
    top_y: float,
    bottom_y: float,
    ids: _IDGen,
    condition_lines: Optional[List[str]] = None,
    condition_side: str = "right",
    dashed: bool = False,
    nogo: bool = False,
    kind: Optional[str] = None,
    reserve_top: float = 0.0,
    below_lines: Optional[List[str]] = None,
) -> Tuple[str, int, List[int]]:
    """
    Build a vertical down arrow with optional condition text beside it.

    Parameters
    ----------
    x : float
        Horizontal position of the arrow.
    top_y : float
        Y coordinate of the arrow tail (top, in CDXML y-down coords).
    bottom_y : float
        Y coordinate of the arrow head (bottom).
    condition_lines : list of str, optional
        Condition text lines placed beside the arrow.
    condition_side : "right" or "left"
        Which side of the arrow to place condition text.
    nogo : bool
        If True, adds ``NoGo="Cross"`` for failed arrow.
    reserve_top : float
        Height kept free beside the top of the shaft for structures drawn
        there; the text is centred on the rest of the shaft.
    below_lines : list of str, optional
        Lines that belong below the arrow (solvent, yield). They continue the
        same block under ``condition_lines`` but as their own text object, so
        the saved step keeps above and below apart.

    Returns (xml_string, arrow_xml_id, [text_xml_ids]): one id per non-empty group.
    """
    arrow_xml, aid = _build_arrow(x, top_y, x, bottom_y, ids, dashed=dashed, nogo=nogo, kind=kind)

    groups = [g for g in (condition_lines or [], below_lines or []) if g]
    if not groups:
        return arrow_xml, aid, []

    # Place condition text beside the arrow
    mid_y = (top_y + reserve_top + bottom_y) / 2.0
    text_offset = 12.0  # horizontal gap from arrow shaft
    if condition_side == "right":
        text_x = x + text_offset
        justification = "Left"
    else:
        text_x = x - text_offset
        justification = "Right"

    # p.y is the first line baseline. To vertically center the visual
    # text block on the arrow midpoint:
    #   visual_top = p.y - _CAP_HEIGHT
    #   visual_bottom = p.y + _lines_depth + _DESCENT
    #   visual_center = visual_top + text_h/2 = mid_y
    #   → p.y = mid_y - text_h/2 + _CAP_HEIGHT
    text_h = (_CAP_HEIGHT + sum(_lines_depth(g) for g in groups)
              + (len(groups) - 1) * _LINE_ADVANCE + _DESCENT)
    text_y = mid_y - text_h / 2.0 + _CAP_HEIGHT

    parts, tids = [arrow_xml], []
    for group in groups:
        txt_xml, tid = _build_text_element(group, text_x, text_y, ids, justification=justification)
        parts.append(txt_xml)
        tids.append(tid)
        text_y += _lines_depth(group) + _LINE_ADVANCE

    return "\n".join(parts), aid, tids


def _build_run_arrow(
    tail_x: float,
    head_x: float,
    y: float,
    input_label: str,
    output_label: str,
    ids: _IDGen,
) -> Tuple[str, List[int]]:
    """
    Build a simple run arrow with input/output labels.

    Returns (xml_string, [element_ids]).
    """
    parts = []
    all_ids = []

    # Arrow
    arrow_xml, arrow_id = _build_arrow(tail_x, y, head_x, y, ids)
    parts.append(arrow_xml)
    all_ids.append(arrow_id)

    # Input label (left of arrow) — center text vertically on arrow.
    # p.y is baseline; visual center = p.y - (_CAP_HEIGHT - _DESCENT)/2
    # To center on arrow at y: p.y = y + (_CAP_HEIGHT - _DESCENT)/2
    label_baseline_y = y + (_CAP_HEIGHT - _DESCENT) / 2.0
    inp_xml, inp_id = _build_text_element(
        [input_label], tail_x - 5.0, label_baseline_y, ids,
        justification="Right", use_formatting=False,
    )
    parts.append(inp_xml)
    all_ids.append(inp_id)

    # Output label (right of arrow) — center text vertically on arrow
    if output_label:
        out_xml, out_id = _build_text_element(
            [output_label], head_x + 5.0, label_baseline_y, ids,
            justification="Left", use_formatting=False,
        )
        parts.append(out_xml)
        all_ids.append(out_id)

    return "\n".join(parts), all_ids


# ---------------------------------------------------------------------------
# Layout helpers
# ---------------------------------------------------------------------------

def _label_overhang(atom: Dict) -> float:
    """Horizontal reach of an atom label beyond its centred first character.

    Labels start on the atom ("Br", "OH") and ChemDraw may flip hydrogens to
    the left ("HO"), so the extra characters can reach either side.
    """
    if atom.get("in_label"):  # the atom marks the extent of a group label
        return 0.0
    symbol = atom.get("symbol", "C")
    hydrogens = atom.get("num_hydrogens") or 0
    if symbol == "C" and not atom.get("charge") and not atom.get("isotope") and not atom.get("radical"):
        return 0.0
    extra = _LABEL_CHAR_W * (len(symbol) - 1)
    if hydrogens:
        extra += LABEL_H_WIDTH + (_LABEL_DIGIT_W if hydrogens > 1 else 0.0)
    if atom.get("charge"):
        extra += _LABEL_DIGIT_W
    return max(extra, _electron_reach(atom))


def _electron_reach(atom: Dict) -> float:
    """How far the dots of a radical or carbene reach past its letter."""
    return ELECTRON_CLEARANCE + 2.0 if atom.get("radical") else 0.0


def _fragment_bbox(atoms: List[Dict]) -> Tuple[float, float, float, float]:
    """Compute (min_x, min_y, max_x, max_y) from atom positions.

    Includes padding for bond lines and the first label character
    (measured: +6.6pt width, +2.9pt height) plus the width of longer
    labels such as "Br" or "OH".  A lone atom's label is drawn on one side,
    as ChemDraw writes it (OH-, Br- rightwards; H2O, HCl leftwards).
    """
    if len(atoms) == 1:
        atom = atoms[0]
        overhang = _label_overhang(atom)
        left = hydrogens_lead(atom.get("symbol", "C"), atom.get("num_hydrogens"))
        return (
            atom["x"] - _FRAG_PAD_W - (overhang if left else _electron_reach(atom)),
            atom["y"] - _FRAG_PAD_H,
            atom["x"] + _FRAG_PAD_W + (_electron_reach(atom) if left else overhang),
            atom["y"] + _FRAG_PAD_H,
        )
    return (
        min(a["x"] - _FRAG_PAD_W - _label_overhang(a) for a in atoms),
        min(a["y"] - _electron_reach(a) for a in atoms) - _FRAG_PAD_H,
        max(a["x"] + _FRAG_PAD_W + _label_overhang(a) for a in atoms),
        max(a["y"] + _electron_reach(a) for a in atoms) + _FRAG_PAD_H,
    )


def _fragment_element(frag: ResolvedFragment) -> Any:
    """The structure's <fragment> element as it will be written, for measuring its labels."""
    from xml.etree import ElementTree as ET

    token = _fragment_receipts.set(None)  # a measurement is not part of the drawing
    try:
        return ET.fromstring(_build_fragment(frag.atoms, frag.bonds, _IDGen(1000))[0])
    finally:
        _fragment_receipts.reset(token)


def _bbox_width(bbox: Tuple[float, float, float, float]) -> float:
    return bbox[2] - bbox[0]


def _bbox_height(bbox: Tuple[float, float, float, float]) -> float:
    return bbox[3] - bbox[1]


def _bbox_center(bbox: Tuple[float, float, float, float]) -> Tuple[float, float]:
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


def _shift_atoms(atoms: List[Dict], dx: float, dy: float) -> None:
    """Translate all atoms in place."""
    for a in atoms:
        a["x"] += dx
        a["y"] += dy


def _estimate_text_width(lines: List[str]) -> float:
    """Estimate text block width in CDXML points."""
    if not lines:
        return 0
    return max(len(ln) for ln in lines) * _CHAR_WIDTH


def _condition_width(lines: List[str], rules: LayoutRules) -> float:
    """Width of condition text, measured the way the layout's arrow rule asks for."""
    if not lines or rules.arrow_end_bonds is None:
        return _estimate_text_width(lines)
    from xml.etree import ElementTree as ET

    xml, _ = _build_text_element(lines, 0.0, 0.0, _IDGen(1))
    return max(text_line_widths(ET.fromstring(xml)))


def _arrow_length(content_width: float, rules: LayoutRules) -> float:
    """Length of an arrow centred on content ``content_width`` wide."""
    end = 5.0 if rules.arrow_end_bonds is None else rules.arrow_end_bonds * ACS_BOND_LENGTH
    return max(content_width + 2.0 * end, rules.min_arrow_bonds * ACS_BOND_LENGTH)


def _yield_under_product(step: StepDescriptor, rules: LayoutRules) -> Optional[str]:
    """The step's yield when it goes under its main product, else None."""
    return step.yield_ if rules.yield_under_product and step.products else None


FRAME_PAD = 6.0  # white space between a species' frame and what it surrounds


def _lines_under_structure(frag: ResolvedFragment, yield_text: Optional[str] = None) -> List[str]:
    """Every text line that is or will be under a structure: its number, yield and later notes."""
    number = [frag.ref.label + frag.ref.label_tail] if frag.ref.label else []
    return number + ([yield_text] if yield_text else []) + list(frag.ref.under_lines)


def _slot_width(frag: ResolvedFragment, yield_text: Optional[str] = None) -> float:
    """Row width a structure takes, with the text under it and its frame."""
    text = max((plain_line_width(line, 10.0) for line in _lines_under_structure(frag, yield_text)), default=0.0)
    return max(_bbox_width(frag.bbox), text) + (2 * FRAME_PAD if frag.ref.framed else 0.0)


def _slot_depth(frag: ResolvedFragment, yield_text: Optional[str] = None) -> float:
    """Room a structure needs below its box for the text under it and its frame."""
    lines = len(_lines_under_structure(frag, yield_text))
    text = 14.0 + (lines - 1) * _LINE_ADVANCE + 6.0 if lines else 0.0
    return text + (FRAME_PAD if frag.ref.framed else 0.0)


def _slot_rise(frag: ResolvedFragment) -> float:
    """Room a structure needs above its box."""
    return FRAME_PAD if frag.ref.framed else 0.0


def _draw_structure(
    frag: ResolvedFragment,
    cx: float,
    cy: float,
    ids: _IDGen,
    xml_parts: List[str],
    yield_text: Optional[str] = None,
) -> float:
    """Draw a structure centred on (cx, cy) with its number and yield; the bottom of its slot."""
    _shift_atoms(frag.atoms, cx - frag.cx, cy - frag.cy)
    frag.bbox = _fragment_bbox(frag.atoms)
    frag.cx, frag.cy = _bbox_center(frag.bbox)
    frag.xml, _, frag.frag_id = _build_fragment(frag.atoms, frag.bonds, ids)
    xml_parts.append(frag.xml)
    baseline = frag.bbox[3] + 14.0
    if frag.ref.label:
        label_xml, _ = _build_label_element(frag.ref.label, frag.cx, baseline, ids)
        xml_parts.append(label_xml)
        baseline += _LINE_ADVANCE
    if yield_text:
        yield_xml, _ = _build_text_element([yield_text], frag.cx, baseline, ids, use_formatting=False)
        xml_parts.append(yield_xml)
    bottom = frag.bbox[3] + _slot_depth(frag, yield_text)
    if frag.ref.under_lines or frag.ref.framed:
        half = _slot_width(frag, yield_text) / 2.0
        xml_parts.append(f'<room BoundingBox="{frag.cx - half:.2f} {frag.bbox[1] - _slot_rise(frag):.2f} '
                         f'{frag.cx + half:.2f} {bottom:.2f}"/>')
    return bottom


def _structures_width(structures: List[ResolvedFragment], gap: float) -> float:
    return sum(_slot_width(frag) for frag in structures) + gap * max(0, len(structures) - 1)


LETTER_ROOM = 11.0  # height of a condition-key letter on an arrow


def _above_arrow_height(structures: List[ResolvedFragment], text: List[str], letters: str = "") -> float:
    """Height of what stands on an arrow: its text and the structures above the text."""
    height = LAYOUT_BELOW_GAP + _estimate_text_height(text) if text else 0.0
    if structures:
        height = (height + 4.0 if text else LAYOUT_ABOVE_GAP) + max(
            _slot_rise(f) + _bbox_height(f.bbox) + _slot_depth(f) for f in structures)
    return height + (LETTER_ROOM if letters else 0.0)


def _below_arrow_height(structures: List[ResolvedFragment], text: List[str]) -> float:
    height = 0.0
    if structures:
        height = LAYOUT_BELOW_GAP + 4.0 + max(
            _slot_rise(f) + _bbox_height(f.bbox) + _slot_depth(f) for f in structures)
    if text:
        height = (height or LAYOUT_BELOW_GAP) + (4.0 if structures else 0.0) + _estimate_text_height(text)
    return height


def _draw_arrow_content(
    mid_x: float,
    arrow_y: float,
    above: List[ResolvedFragment],
    above_text: List[str],
    below: List[ResolvedFragment],
    below_text: List[str],
    gap: float,
    ids: _IDGen,
    xml_parts: List[str],
    step_meta: Dict[str, Any],
    letters: str = "",
    reactants: int = 0,
) -> None:
    """Structures and text over and under a horizontal arrow, structures outside the text.

    ``letters`` point into the condition key; the first ``reactants`` structures over the
    arrow are substrates of the step.
    """
    base_y = arrow_y
    if letters:
        xml, text_id = _build_letter_label(letters, mid_x, arrow_y, ids)
        xml_parts.append(xml)
        step_meta["above_ids"].append(text_id)
        base_y -= LETTER_ROOM
    x = mid_x - _structures_width(above, gap) / 2.0
    clear = _above_arrow_height([], above_text) + 4.0 if above_text else LAYOUT_ABOVE_GAP
    for k, frag in enumerate(above):
        width = _slot_width(frag)
        bottom = base_y - clear - _slot_depth(frag)
        _draw_structure(frag, x + width / 2.0, bottom - _bbox_height(frag.bbox) / 2.0, ids, xml_parts)
        step_meta["reactant_ids" if k < reactants else "above_ids"].append(frag.frag_id)
        x += width + gap
    if above_text:
        xml, text_id = _build_text_element(above_text, mid_x, above_arrow_baseline(base_y, above_text), ids,
                                           use_formatting=True)
        xml_parts.append(xml)
        step_meta["above_ids"].append(text_id)
    x = mid_x - _structures_width(below, gap) / 2.0
    for frag in below:
        width = _slot_width(frag)
        top = arrow_y + LAYOUT_BELOW_GAP + 4.0 + _slot_rise(frag)
        _draw_structure(frag, x + width / 2.0, top + _bbox_height(frag.bbox) / 2.0, ids, xml_parts)
        step_meta["below_ids"].append(frag.frag_id)
        x += width + gap
    if below_text:
        baseline = below_arrow_baseline(arrow_y)
        if below:
            baseline = arrow_y + _below_arrow_height(below, []) + 4.0 + _CAP_HEIGHT
        xml, text_id = _build_text_element(below_text, mid_x, baseline, ids)
        xml_parts.append(xml)
        step_meta["below_ids"].append(text_id)


def _estimate_text_height(lines: List[str]) -> float:
    """Estimate visual text block height (cap-height + line advances + descent)."""
    if not lines:
        return 0.0
    return _CAP_HEIGHT + _lines_depth(lines) + _DESCENT


# ---------------------------------------------------------------------------
# Structure resolver
# ---------------------------------------------------------------------------

ORIENTATIONS = ("flip_horizontal", "flip_vertical", "rotate_180")


def _orient_fragment(frag: ResolvedFragment, orientation: Optional[str]) -> ResolvedFragment:
    """Mirror or turn a resolved structure about its centre, keeping its stereochemistry.

    A mirror image swaps wedges and hashes and the side of ring double bonds, so the
    drawn molecule is the same compound; a half turn needs neither.
    """
    if not orientation:
        return frag
    if orientation not in ORIENTATIONS:
        raise ValueError(f"orientation must be one of {list(ORIENTATIONS)}, not {orientation!r}")
    cx, cy = _bbox_center(_fragment_bbox(frag.atoms))
    flip_x = orientation in ("flip_horizontal", "rotate_180")
    flip_y = orientation in ("flip_vertical", "rotate_180")
    for atom in frag.atoms:
        if flip_x:
            atom["x"] = 2 * cx - atom["x"]
        if flip_y:
            atom["y"] = 2 * cy - atom["y"]
    if orientation != "rotate_180":
        swap_cfg = {1: 6, 6: 1}
        swap_side = {"Left": "Right", "Right": "Left"}
        for bond in frag.bonds:
            bond["cfg"] = swap_cfg.get(bond.get("cfg"), bond.get("cfg"))
            if bond.get("double_pos") in swap_side:
                bond["double_pos"] = swap_side[bond["double_pos"]]
    frag.bbox = _fragment_bbox(frag.atoms)
    frag.cx, frag.cy = _bbox_center(frag.bbox)
    return frag


def _resolve_structure(
    ref: StructureRef,
    center_x: float = 200.0,
    center_y: float = 300.0,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
    straighten: bool = False,
) -> ResolvedFragment:
    """Resolve a StructureRef, then mirror or turn it as ``ref.orientation`` asks."""
    frag = _resolve_structure_unoriented(ref, center_x, center_y, source_data, reference_mol, straighten)
    frag = _orient_fragment(frag, ref.orientation)
    if ref.contract:
        collapse_groups(frag.atoms, frag.bonds, ref.contract)
        frag.bbox = _fragment_bbox(frag.atoms)
        frag.cx, frag.cy = _bbox_center(frag.bbox)
    return frag


def _resolve_structure_unoriented(
    ref: StructureRef,
    center_x: float = 200.0,
    center_y: float = 300.0,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
    straighten: bool = False,
) -> ResolvedFragment:
    """
    Resolve a StructureRef to atoms/bonds in CDXML coordinates.

    Resolution order (three tiers):
      1. Source JSON — species ID or shorthand lookup
      2. Declared SMILES — from StructureRef.smiles
      3. Name resolution — reagent_db → PubChem cascade

    Parameters
    ----------
    reference_mol : RDKit Mol, optional
        When provided, the structure is aligned to this reference via MCS.
        This orients shared scaffolds to match the reference (product) layout.
    straighten : bool
        As in ``LayoutRules``.
    """
    smiles = ref.smiles
    label = ref.label

    # Tier 1: Source JSON lookup (by ref.id)
    if source_data and not smiles:
        # Try exact id, then lowercase
        sp = source_data.get(ref.id) or source_data.get(ref.id.lower())
        if sp:
            smiles = sp.get("smiles")
            # JSON label overrides ref label when ref has none
            if label is None and sp.get("label"):
                label = sp["label"]

    # Tier 2: Declared SMILES
    if smiles:
        # Try MCS alignment to reference if available
        if reference_mol is not None and not (ref.ligand_labels or ref.hapto or ref.geometry or ref.chain):
            try:
                from ..chemistry_semantics import mark_written_hydrogens, mol_from_smiles
                target_mol = mol_from_smiles(smiles)
                if target_mol is not None:
                    mark_written_hydrogens(target_mol, smiles)
                    aligned = _align_mol_to_reference(
                        target_mol, reference_mol, center_x, center_y, straighten,
                    )
                    if aligned is not None:
                        atoms, bonds = aligned
                        bbox = _fragment_bbox(atoms)
                        cx, cy = _bbox_center(bbox)
                        resolved_ref = dataclass_replace(ref, smiles=smiles, label=label)
                        return ResolvedFragment(
                            ref=resolved_ref, atoms=atoms, bonds=bonds,
                            bbox=bbox, cx=cx, cy=cy,
                        )
            except Exception:
                pass  # Fall through to standard coords

        result = _smiles_to_fragment_data(smiles, center_x, center_y, straighten, ref.written_hydrogens,
                                          ref.ligand_labels, ref.hapto, ref.geometry, ref.chain)
        if result is None:
            raise ValueError(f"Failed to generate 2D coords for '{ref.id}' (SMILES: {smiles})")
        atoms, bonds = result
        bbox = _fragment_bbox(atoms)
        cx, cy = _bbox_center(bbox)
        resolved_ref = dataclass_replace(ref, smiles=smiles, label=label)
        return ResolvedFragment(
            ref=resolved_ref, atoms=atoms, bonds=bonds, bbox=bbox, cx=cx, cy=cy,
        )

    # Tier 3: Name resolution (reagent_db cascade)
    name = ref.name
    # If source_data had a species with a name, use it for resolution
    if not name and source_data:
        sp = source_data.get(ref.id) or source_data.get(ref.id.lower())
        if sp:
            name = sp.get("name")

    if name:
        try:
            from ..resolve.reagent_db import get_reagent_db
            db = get_reagent_db()
            entry = db.entry_for_name(name)
            if entry and entry.get("smiles"):
                smi = entry["smiles"]
                if isinstance(smi, list):
                    smi = smi[0]
                ref_copy = dataclass_replace(ref, smiles=smi, label=label)
                return _resolve_structure_unoriented(
                    ref_copy, center_x, center_y,
                    reference_mol=reference_mol, straighten=straighten,
                )
        except Exception:
            pass
        raise ValueError(
            f"Cannot resolve structure '{ref.id}' by name '{name}'. "
            f"Provide a SMILES string instead."
        )

    if ref.file:
        raise NotImplementedError(
            f"File-based structure loading not yet implemented for '{ref.id}'"
        )

    # Tier 4: Try the ID itself as a compound name in reagent_db
    try:
        from ..resolve.reagent_db import get_reagent_db
        db = get_reagent_db()
        entry = db.entry_for_name(ref.id)
        if entry and entry.get("smiles"):
            smi = entry["smiles"]
            if isinstance(smi, list):
                smi = smi[0]
            ref_copy = dataclass_replace(ref, smiles=smi, label=label)
            return _resolve_structure_unoriented(
                ref_copy, center_x, center_y,
                reference_mol=reference_mol, straighten=straighten,
            )
    except ImportError:
        pass

    raise ValueError(
        f"Structure '{ref.id}' has no smiles, name, or file — cannot resolve. "
        f"Provide explicit smiles: or name: in the structures block."
    )


# ---------------------------------------------------------------------------
# Layout engine: linear (single step)
# ---------------------------------------------------------------------------

def _layout_linear(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
    arrow_y: float = 300.0,
) -> Tuple[str, float]:
    """
    Layout a single-step scheme: substrates → products.

    Returns (inner_xml, lowest_y).
    """
    xml, lowest_y, _, _ = _layout_steps_row(scheme, scheme.steps, ids, start_x=100.0,
                                            arrow_y=arrow_y, source_data=source_data,
                                            reference_mol=reference_mol)
    return xml, lowest_y


# ---------------------------------------------------------------------------
# Layout engine: sequential (multi-step, with wrap:repeat support)
# ---------------------------------------------------------------------------

def _split_into_rows(
    steps: List[StepDescriptor],
    steps_per_row: Optional[int],
) -> List[List[StepDescriptor]]:
    """Split steps into row groups for wrap:repeat."""
    if steps_per_row is None or steps_per_row >= len(steps):
        return [steps]
    rows = []
    for i in range(0, len(steps), steps_per_row):
        rows.append(steps[i:i + steps_per_row])
    return rows


def _split_serpentine_rows(
    steps: List[StepDescriptor],
    steps_per_row: int,
) -> Tuple[List[List[StepDescriptor]], List[Optional[StepDescriptor]]]:
    """
    Split steps into horizontal rows + transition steps for serpentine layout.

    Returns (rows, transitions) where:
      - rows[i] = list of steps rendered horizontally in row i
      - transitions[i] = the step between row i and row i+1 (rendered as
        a vertical arrow), or None if row i is the last row.
    """
    rows: List[List[StepDescriptor]] = []
    transitions: List[Optional[StepDescriptor]] = []
    i = 0
    while i < len(steps):
        row = steps[i:i + steps_per_row]
        rows.append(row)
        i += steps_per_row
        if i < len(steps):
            # The next step becomes the vertical transition arrow
            transitions.append(steps[i])
            i += 1
        else:
            transitions.append(None)
    return rows, transitions


_ROW_START_X = 80.0


def _auto_steps_per_row(
    scheme: SchemeDescriptor,
    budget: float,
    source_data: Optional[Dict[str, Dict]],
    reference_mol: Optional[Any],
) -> int:
    """Largest steps-per-row whose widest row still fits in ``budget`` pt.

    Rows are measured by laying them out on a throwaway id counter, so the
    result matches what the real layout will produce. When even one step per
    row is wider than the budget, one step per row is returned and the caller's
    geometry check has to flag the overflow.
    """
    steps = scheme.steps
    token = _fragment_receipts.set(None)  # trial rows are not part of the drawing
    try:
        for per_row in range(len(steps), 0, -1):
            rows = (_split_serpentine_rows(steps, per_row)[0]
                    if scheme.wrap == "serpentine"
                    else _split_into_rows(steps, per_row))
            widest = 0.0
            for row in rows:
                _, _, edge_x, _ = _layout_steps_row(
                    scheme, row, _IDGen(1), start_x=_ROW_START_X, arrow_y=300.0,
                    source_data=source_data, reference_mol=reference_mol)
                widest = max(widest, edge_x - _ROW_START_X)
            if widest <= budget:
                return per_row
        return 1
    finally:
        _fragment_receipts.reset(token)


def _layout_sequential(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
) -> Tuple[str, float]:
    """
    Layout a multi-step sequential scheme.

    Supports wrap:repeat (multi-row L->R with repeated structures),
    wrap:serpentine (zigzag with vertical arrows between rows), and
    single-row (no wrapping).

    Returns (inner_xml, lowest_y).
    """
    scheme = dataclass_replace(scheme, steps=linked_steps(scheme.steps))
    wrap = scheme.wrap
    steps_per_row = scheme.steps_per_row
    if (steps_per_row is None and scheme.max_row_width
            and wrap in ("repeat", "serpentine") and len(scheme.steps) > 1):
        steps_per_row = _auto_steps_per_row(
            scheme, scheme.max_row_width, source_data, reference_mol)

    # Single row: no wrapping needed
    if (wrap not in ("repeat", "serpentine")
            or steps_per_row is None
            or steps_per_row >= len(scheme.steps)):
        xml, lowest_y, _, _ = _layout_steps_row(
            scheme, scheme.steps, ids, start_x=80.0, arrow_y=300.0,
            source_data=source_data, reference_mol=reference_mol)
        return xml, lowest_y

    if wrap == "serpentine":
        return _layout_serpentine(scheme, ids, steps_per_row, source_data=source_data,
                                  reference_mol=reference_mol)

    # --- Multi-row wrap:repeat ---
    rows = _split_into_rows(scheme.steps, steps_per_row)

    # Assign run arrows to rows with step numbers adjusted to be 1-indexed
    # within each row.  Step N (1-indexed overall) -> row (N-1)//spr,
    # adjusted step = N - row_idx * spr.
    row_run_arrows: Dict[int, List[StepRunArrows]] = {}
    for sra in scheme.run_arrows:
        row_idx = (sra.step - 1) // steps_per_row
        adjusted_step = sra.step - row_idx * steps_per_row
        row_run_arrows.setdefault(row_idx, []).append(
            StepRunArrows(step=adjusted_step, runs=sra.runs))

    xml_parts: List[str] = []
    arrow_y = 300.0
    lowest_y = arrow_y
    previous_bottom: Optional[float] = None

    for row_idx, row_steps in enumerate(rows):
        row_ra = row_run_arrows.get(row_idx, [])

        def layout(at_y: float, row_ids: _IDGen, row_steps=row_steps, row_ra=row_ra):
            return _layout_steps_row(
                scheme, row_steps, row_ids,
                start_x=80.0, arrow_y=at_y,
                source_data=source_data,
                run_arrows=row_ra,
                reference_mol=reference_mol,
            )

        arrow_y = _next_arrow_y(layout, arrow_y, previous_bottom, LAYOUT_ROW_GAP)
        row_xml, row_lowest, _, _ = layout(arrow_y, ids)
        xml_parts.append(row_xml)
        previous_bottom = _drawn_extent(row_xml)[1]
        lowest_y = max(row_lowest, previous_bottom)

    return "\n".join(xml_parts), lowest_y


def _next_arrow_y(layout, arrow_y: float, previous_bottom: Optional[float], gap: float) -> float:
    """Arrow height that puts a row's top ``gap`` below ``previous_bottom``.

    The row is measured by laying it out on a throwaway id counter.
    """
    if previous_bottom is None:
        return arrow_y
    token = _fragment_receipts.set(None)  # trial rows are not part of the drawing
    try:
        top, _ = _drawn_extent(layout(0.0, _IDGen(1))[0])
    finally:
        _fragment_receipts.reset(token)
    return previous_bottom + gap - top


def _drawn_extent(row_xml: str) -> Tuple[float, float]:
    """Top and bottom of what a laid-out row draws: structures with their labels, text, arrows."""
    from xml.etree import ElementTree as ET

    tops, bottoms = [], []
    for el in ET.fromstring(f"<row>{row_xml}</row>"):
        if el.tag == "fragment":
            box = drawn_fragment_bbox(el)
        elif el.get("BoundingBox"):
            box = tuple(float(v) for v in el.get("BoundingBox").split()[:4])
        else:
            continue
        if box:
            tops.append(box[1])
            bottoms.append(box[3])
    return (min(tops), max(bottoms)) if tops else (0.0, 0.0)


def _layout_serpentine(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    steps_per_row: int,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
) -> Tuple[str, float]:
    """
    Layout a serpentine (zigzag) multi-row scheme.

    Row 1 flows L→R, vertical down arrow at right edge, Row 2 flows R→L,
    vertical down arrow at left edge, Row 3 flows L→R, etc.

    Transition steps between rows are rendered as vertical arrows with
    their conditions placed beside the arrow.

    *steps_per_row* is the row length chosen by the caller (given, or picked
    from ``max_row_width``).

    Returns (inner_xml, lowest_y).
    """
    left_margin = 80.0

    rows, transitions = _split_serpentine_rows(scheme.steps, steps_per_row)

    bond_len = ACS_BOND_LENGTH
    frag_gap = bond_len * LAYOUT_FRAG_GAP_BONDS * scheme.gap_scale
    inter_gap = max(bond_len * LAYOUT_INTER_GAP_BONDS, LAYOUT_PLUS_GAP) * scheme.gap_scale

    xml_parts: List[str] = []
    arrow_y = 300.0
    right_edge = 0.0  # will be set from first row's width
    last_product_frag_id: Optional[int] = None
    last_product_cursor_x: Optional[float] = None  # cursor pos after pre-placed substrate

    def _get_ref(sid: str) -> StructureRef:
        if sid in scheme.structures:
            return scheme.structures[sid]
        return StructureRef(id=sid)

    for row_idx, row_steps in enumerate(rows):
        direction = "ltr" if row_idx % 2 == 0 else "rtl"

        if direction == "ltr":
            start_x = left_margin
        else:
            start_x = right_edge

        # For rows after the first, the first substrate was placed by
        # the transition step's product. Pass skip_first_substrate_id
        # so _layout_steps_row doesn't redraw it.
        skip_id = last_product_frag_id if row_idx > 0 else None
        skip_cursor = last_product_cursor_x if row_idx > 0 else None

        row_xml, lowest_y, row_edge, row_info = _layout_steps_row(
            scheme, row_steps, ids,
            start_x=start_x, arrow_y=arrow_y,
            source_data=source_data,
            direction=direction,
            skip_first_substrate_id=skip_id,
            skip_first_substrate_cursor_x=skip_cursor,
            reference_mol=reference_mol,
        )
        xml_parts.append(row_xml)

        # After row 1, record the right edge for RTL alignment
        if row_idx == 0:
            right_edge = row_edge

        # --- Transition: vertical arrow + product of transition step ---
        transition = transitions[row_idx]
        if transition is not None:
            # Vertical arrow position: below the CENTER of the product it
            # continues from (not at the row edge).
            vert_x = row_info["last_product_cx"]

            # Vertical arrow geometry:
            # - tail starts BELOW the last product (below its compound label)
            # - head ends with enough room for the next row's product
            last_prod_bottom = row_info["last_product_bottom"]
            vert_top_y = last_prod_bottom + 8.0  # below the last product + label
            # Conditions go on the inner side, into the space between the rows' ends,
            # so the turn is never wider than the rows: left of a right-edge arrow.
            cond_side = "left" if direction == "ltr" else "right"
            step_meta: Dict[str, Any] = {"reactant_ids": [], "product_ids": [], "arrow_id": 0,
                                         "above_ids": [], "below_ids": []}
            if row_info["last_product_id"] is not None:
                step_meta["reactant_ids"].append(row_info["last_product_id"])

            # Condition text from the transition step
            above_lines = [normalize_condition_text(t) for t in
                           (transition.above_arrow.text if transition.above_arrow else [])]
            below_lines = [normalize_condition_text(t) for t in
                           (transition.below_arrow.text if transition.below_arrow else [])]
            product_yield = _yield_under_product(transition, scheme.rules)
            if transition.yield_ and not product_yield:
                below_lines.append(transition.yield_)
            cond_lines = above_lines + below_lines

            # Structures beside the shaft, above the text: the step's other
            # substrates (reactants) and the structures given above or below
            # its arrow (reagents), stacked from the top of the shaft.
            carried = row_steps[-1].main_product
            side = ([(sid, "reactant_ids") for sid in transition.substrates if sid != carried]
                    + [(sid, "above_ids") for content in (transition.above_arrow, transition.below_arrow)
                       if content for sid in content.structures])
            side_y = vert_top_y + 4.0
            for sid, role in side:
                frag = _resolve_structure(_get_ref(sid), source_data=source_data,
                                          reference_mol=reference_mol, straighten=scheme.rules.straighten)
                offset = 12.0 + _slot_width(frag) / 2.0
                side_y = _draw_structure(
                    frag, vert_x + offset if cond_side == "right" else vert_x - offset,
                    side_y + _slot_rise(frag) + _bbox_height(frag.bbox) / 2.0, ids, xml_parts) + 6.0
                step_meta[role].append(frag.frag_id)
            reserve = side_y - vert_top_y if side else 0.0
            text_room = _estimate_text_height(cond_lines) + 16.0 if cond_lines else 0.0
            vert_bottom_y = vert_top_y + max(ROW_GAP, reserve + text_room)

            vert_xml, arrow_id, text_ids = _build_vertical_arrow(
                vert_x, vert_top_y, vert_bottom_y, ids,
                condition_lines=above_lines,
                below_lines=below_lines,
                condition_side=cond_side,
                dashed=(transition.arrow_style == "dashed"),
                nogo=(transition.arrow_style == "failed"),
                kind=_arrow_kind(transition.arrow_style),
                reserve_top=reserve,
            )
            xml_parts.append(vert_xml)
            step_meta["arrow_id"] = arrow_id
            # Text ids come back in group order: the above group first when it is not empty.
            if above_lines:
                step_meta["above_ids"].append(text_ids.pop(0))
            step_meta["below_ids"].extend(text_ids)

            # The product the next row continues from goes under the arrow;
            # any other product follows it with "+" on the side away from the next row.
            main = transition.main_product
            next_direction = "rtl" if direction == "ltr" else "ltr"
            outward = 1.0 if next_direction == "rtl" else -1.0
            outer_x: Optional[float] = None
            main_frag: Optional[ResolvedFragment] = None
            for k, pid in enumerate([main] + [p for p in transition.products if p != main]):
                prod_frag = _resolve_structure(
                    _get_ref(pid), center_x=vert_x, center_y=vert_bottom_y + 25.0,
                    source_data=source_data,
                    reference_mol=reference_mol, straighten=scheme.rules.straighten,
                )
                yield_text = product_yield if k == 0 else None
                half = _slot_width(prod_frag, yield_text) / 2.0
                if k == 0:
                    # Product top below the arrowhead with clearance
                    target_cx = vert_x
                    target_cy = (vert_bottom_y + frag_gap * 1.0 + _slot_rise(prod_frag)
                                 + _bbox_height(prod_frag.bbox) / 2.0)
                    main_frag, main_half = prod_frag, half
                else:
                    plus_x = outer_x + outward * inter_gap / 2.0
                    plus_xml, _ = _build_text_element(['+'], plus_x, main_frag.cy + 3.5, ids)
                    xml_parts.append(plus_xml)
                    target_cx = outer_x + outward * (inter_gap + half)
                    target_cy = main_frag.cy
                _draw_structure(prod_frag, target_cx, target_cy, ids, xml_parts, yield_text)
                step_meta["product_ids"].append(prod_frag.frag_id)
                outer_x = prod_frag.cx + outward * half
            last_product_frag_id = main_frag.frag_id

            xml_parts.append(_scheme_xml([step_meta], ids))

            # Compute cursor position for the next row's first step
            # (after the pre-placed substrate).
            if next_direction == "rtl":
                # RTL: cursor is at the LEFT edge of the substrate
                last_product_cursor_x = main_frag.cx - main_half - inter_gap
            else:
                # LTR: cursor is at the RIGHT edge of the substrate
                last_product_cursor_x = main_frag.cx + main_half + inter_gap

            # Next row's arrow_y = below the transition product
            arrow_y = main_frag.cy
        else:
            last_product_frag_id = None
            last_product_cursor_x = None

    return "\n".join(xml_parts), lowest_y


# ---------------------------------------------------------------------------
# Layout engine: divergent (one SM → multiple products on branch rows)
# ---------------------------------------------------------------------------

# Gap between the bottom of one branch row and the top of the next (halved
# between rows: branch rows have no run arrows, so they can sit closer).
_DIVERGENT_BRANCH_GAP = 2.5 * ACS_BOND_LENGTH


def _layout_divergent(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
) -> Tuple[str, float]:
    """
    Layout a divergent scheme: one SM gives multiple products.

    Detects the shared substrate (appears in multiple steps) and renders it
    once on the left.  Each step is a row with its own horizontal arrow; the
    arrow tails share one column joined by a vertical line.

    Returns (inner_xml, lowest_y).
    """
    steps = scheme.steps
    if not steps:
        return "", 300.0

    # --- Identify shared substrate ---
    # Count how many steps each substrate ID appears in
    from collections import Counter
    sub_counts: Counter = Counter()
    for step in steps:
        for sid in step.substrates:
            sub_counts[sid] += 1

    # The shared substrate is the one appearing in the most steps
    shared_id = sub_counts.most_common(1)[0][0] if sub_counts else None

    # If no substrate appears more than once, just stack steps vertically
    if shared_id is None or sub_counts[shared_id] < 2:
        # Fall back to stacking as independent rows
        return _layout_divergent_stacked(scheme, ids, source_data,
                                        reference_mol=reference_mol)

    shared_steps = [s for s in steps if shared_id in s.substrates]
    if len(shared_steps) < len(steps):
        raise ValueError(f"The divergent layout draws branches from one starting material ('{shared_id}'); "
                         "steps that do not start from it need a figure of their own.")

    # --- Resolve shared substrate once ---
    def _get_ref(sid: str) -> StructureRef:
        if sid in scheme.structures:
            return scheme.structures[sid]
        return StructureRef(id=sid)

    bond_len = ACS_BOND_LENGTH
    frag_gap = bond_len * LAYOUT_FRAG_GAP_BONDS * scheme.gap_scale
    inter_gap = max(bond_len * LAYOUT_INTER_GAP_BONDS, LAYOUT_PLUS_GAP) * scheme.gap_scale

    start_x = 100.0
    arrow_y = 300.0

    sm_ref = _get_ref(shared_id)
    sm_frag = _resolve_structure(sm_ref, center_x=200.0, center_y=arrow_y,
                                 source_data=source_data,
                                 reference_mol=reference_mol, straighten=scheme.rules.straighten)
    xml_parts: List[str] = []
    step_metadata: List[Dict] = []
    sm_half = _slot_width(sm_frag) / 2.0
    lowest_y = max(arrow_y + 60.0,
                   _draw_structure(sm_frag, start_x + sm_half, arrow_y, ids, xml_parts))
    sm_frag_id = sm_frag.frag_id
    sm_right_x = sm_frag.cx + sm_half

    # Every branch is a row with its own horizontal arrow.  The arrows share one
    # tail column right of the starting material, joined by a vertical connector,
    # so each product reads as made from the starting material (a column of
    # stacked vertical arrows reads as a chain, 1 -> 3 -> 4).
    branches = []
    def _resolved(species: List[str]) -> List[ResolvedFragment]:
        return [_resolve_structure(_get_ref(sid), source_data=source_data,
                                   reference_mol=reference_mol, straighten=scheme.rules.straighten)
                for sid in species]

    for step in shared_steps:
        above_text = [normalize_condition_text(t) for t in step.above_arrow.text] if step.above_arrow else []
        below_text = [normalize_condition_text(t) for t in step.below_arrow.text] if step.below_arrow else []
        letters, below_text = _split_letters(below_text, scheme.condition_key)
        if step.yield_ and not _yield_under_product(step, scheme.rules):
            below_text.append(step.yield_)
        # The branch's other substrates stand over its arrow.
        reactants = _resolved([sid for sid in step.substrates if sid != shared_id])
        above = reactants + _resolved(step.above_arrow.structures if step.above_arrow else [])
        below = _resolved(step.below_arrow.structures if step.below_arrow else [])
        branches.append((step, letters, len(reactants), above, above_text, below, below_text,
                         _resolved(step.products)))

    content_w = max((max(_condition_width(above_text, scheme.rules), _condition_width(below_text, scheme.rules),
                         _structures_width(above, inter_gap), _structures_width(below, inter_gap))
                     for _, _, _, above, above_text, below, below_text, _ in branches), default=0)
    arrow_len = _arrow_length(content_w, scheme.rules)
    tail_x = sm_right_x + frag_gap * 0.3
    head_x = tail_x + arrow_len
    arrow_mid_x = (tail_x + head_x) / 2.0
    tail_ys: List[float] = []
    previous_bottom: Optional[float] = None

    for step, letters, reactants, above, above_text, below, below_text, products in branches:
        # Extent of the row above and below its arrow line.
        above_h = _above_arrow_height(above, above_text, letters)
        below_h = _below_arrow_height(below, below_text)
        product_yield = _yield_under_product(step, scheme.rules)
        for pid, frag in zip(step.products, products):
            above_h = max(above_h, frag.cy - frag.bbox[1] + _slot_rise(frag))
            below_h = max(below_h, frag.bbox[3] - frag.cy
                          + _slot_depth(frag, product_yield if pid == step.main_product else None))
        if previous_bottom is None:
            branch_y = arrow_y
        else:
            branch_y = previous_bottom + _DIVERGENT_BRANCH_GAP / 2.0 + above_h
        tail_ys.append(branch_y)

        step_meta: Dict[str, Any] = {
            "reactant_ids": [sm_frag_id],
            "product_ids": [],
            "arrow_id": 0,
            "above_ids": [],
            "below_ids": [],
        }
        arrow_xml, arrow_id = _build_arrow(
            tail_x, branch_y, head_x, branch_y, ids,
            dashed=(step.arrow_style == "dashed"),
            nogo=(step.arrow_style == "failed"),
            kind=_arrow_kind(step.arrow_style))
        xml_parts.append(arrow_xml)
        step_meta["arrow_id"] = arrow_id

        _draw_arrow_content(arrow_mid_x, branch_y, above, above_text, below, below_text, inter_gap,
                            ids, xml_parts, step_meta, letters, reactants)

        cursor_x = head_x + frag_gap * 1.0
        for k, (pid, prod_frag) in enumerate(zip(step.products, products)):
            if k:
                plus_xml, _ = _build_text_element(['+'], cursor_x - inter_gap / 2.0, branch_y + 3.5, ids)
                xml_parts.append(plus_xml)
            yield_text = product_yield if pid == step.main_product else None
            pw = _slot_width(prod_frag, yield_text)
            _draw_structure(prod_frag, cursor_x + pw / 2.0, branch_y, ids, xml_parts, yield_text)
            step_meta["product_ids"].append(prod_frag.frag_id)
            cursor_x += pw + inter_gap

        previous_bottom = branch_y + below_h
        lowest_y = max(lowest_y, previous_bottom)
        step_metadata.append(step_meta)

    if len(tail_ys) > 1:
        line_id, line_z = ids.next(), ids.next()
        xml_parts.append(
            f'<graphic id="{line_id}" Z="{line_z}" GraphicType="Line" '
            f'BoundingBox="{tail_x:.2f} {tail_ys[0]:.2f} {tail_x:.2f} {tail_ys[-1]:.2f}"/>')

    # --- Build <scheme> ---
    xml_parts.append(_scheme_xml(step_metadata, ids))

    return "\n".join(xml_parts), lowest_y


def _layout_divergent_stacked(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
) -> Tuple[str, float]:
    """Fallback: stack divergent steps vertically when no shared substrate."""
    xml_parts: List[str] = []
    arrow_y = 300.0
    lowest_y = arrow_y

    for step in scheme.steps:
        sub_scheme = SchemeDescriptor(
            structures=scheme.structures,
            steps=[step],
            layout="linear",
            rules=scheme.rules,
        )
        row_xml, row_lowest = _layout_linear(sub_scheme, ids, arrow_y=arrow_y,
                                             source_data=source_data,
                                             reference_mol=reference_mol)
        xml_parts.append(row_xml)
        lowest_y = row_lowest
        arrow_y = row_lowest + _DIVERGENT_BRANCH_GAP

    return "\n".join(xml_parts), lowest_y


# ---------------------------------------------------------------------------
# Layout engine: stacked-rows (multiple independent sub-schemes)
# ---------------------------------------------------------------------------

SECTION_GAP = 3.0 * ACS_BOND_LENGTH  # white space between independent sections
SECTION_LABEL_X = 40.0               # left margin for section labels


def _layout_stacked_rows(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
    section_gap: float = SECTION_GAP,
) -> Tuple[str, float]:
    """
    Layout multiple independent sub-schemes stacked vertically.

    Each section is rendered as its own row (linear or sequential).
    Section labels like "(i)", "(ii)" are placed at the left margin.

    Returns (inner_xml, lowest_y).
    """
    sections = scheme.sections
    if not sections:
        # Fall back to linear if no sections defined
        return _layout_linear(scheme, ids, source_data=source_data,
                              reference_mol=reference_mol)

    # --- Partition run_arrows by section ---
    # Global step numbers are 1-indexed across all sections.  Build a map
    # from global step number → (section_index, local_step_number).
    global_step = 1
    sec_run_arrows: Dict[int, List[StepRunArrows]] = {}
    for sec_idx, sec in enumerate(sections):
        for local_step in range(1, len(sec.steps) + 1):
            # Map this global step to this section
            for sra in scheme.run_arrows:
                if sra.step == global_step:
                    sec_run_arrows.setdefault(sec_idx, []).append(
                        StepRunArrows(step=local_step, runs=sra.runs))
            global_step += 1

    xml_parts: List[str] = []
    arrow_y = 300.0
    lowest_y = arrow_y
    previous_bottom: Optional[float] = None
    # Content starts to the right of section labels
    content_start_x = 100.0

    for sec_idx, sec in enumerate(sections):
        sec = dataclass_replace(sec, steps=linked_steps(sec.steps))
        # --- Render this section's steps ---
        # Create a temporary sub-scheme sharing the structure definitions
        sub_scheme = SchemeDescriptor(
            structures=scheme.structures,
            steps=sec.steps,
            layout=sec.layout or "linear",
            gap_scale=scheme.gap_scale,
            rules=scheme.rules,
            condition_key=scheme.condition_key,
        )
        sec_ref_mol = _product_mol_for_steps(
            sec.steps, scheme.structures, source_data, straighten=scheme.rules.straighten,
        )
        if sec_ref_mol is None:
            sec_ref_mol = reference_mol  # fallback to global
        section_ra = sec_run_arrows.get(sec_idx, [])

        # A section wider than the budget wraps like a sequential scheme; run
        # arrows are numbered within the section, so they keep it on one row.
        section_rows = [sec.steps]
        if scheme.max_row_width and len(sec.steps) > 1 and not section_ra:
            per_row = _auto_steps_per_row(
                sub_scheme, scheme.max_row_width, source_data, sec_ref_mol)
            section_rows = _split_into_rows(sec.steps, per_row)

        def layout(at_y: float, row_ids: _IDGen, row_steps=None, sub_scheme=sub_scheme,
                   section_ra=section_ra, sec_ref_mol=sec_ref_mol):
            return _layout_steps_row(
                sub_scheme, row_steps, row_ids,
                start_x=content_start_x, arrow_y=at_y,
                source_data=source_data,
                run_arrows=section_ra,
                reference_mol=sec_ref_mol,
            )

        arrow_y = _next_arrow_y(partial(layout, row_steps=section_rows[0]), arrow_y,
                                previous_bottom, section_gap)

        # --- Section label ---
        if sec.label:
            # Place label at the left margin, vertically centered on arrow_y
            # Baseline is below center, so use arrow_y + small offset
            label_xml, _ = _build_text_element(
                [sec.label], SECTION_LABEL_X, arrow_y + 4.0, ids,
                justification="Left", use_formatting=False,
            )
            xml_parts.append(label_xml)

        for row_index, row_steps in enumerate(section_rows):
            if row_index:
                arrow_y = _next_arrow_y(partial(layout, row_steps=row_steps), arrow_y,
                                        previous_bottom, LAYOUT_ROW_GAP)
            row_xml, row_lowest, _, _ = layout(arrow_y, ids, row_steps=row_steps)
            xml_parts.append(row_xml)
            previous_bottom = _drawn_extent(row_xml)[1]
            lowest_y = max(row_lowest, previous_bottom)

    return "\n".join(xml_parts), lowest_y


# ---------------------------------------------------------------------------
# Core row layout: positions steps in a single row (LTR or RTL)
# ---------------------------------------------------------------------------

STACKED_PLUS_GAP = 16.0   # vertical room for the "+" between stacked substrates


def _place_stacked_substrates(
    subs: List[ResolvedFragment],
    cursor_x: float,
    arrow_y: float,
    inter_gap: float,
    is_rtl: bool,
    ids: _IDGen,
    xml_parts: List[str],
    step_meta: Dict[str, Any],
) -> Tuple[float, float]:
    """Draw a step's substrates in one column, a "+" between them, centred on the arrow.

    Returns the cursor after the column and its centre x.
    """
    col_w = max(_slot_width(s) for s in subs)
    heights = [_slot_rise(s) + _bbox_height(s.bbox) + _slot_depth(s) for s in subs]
    total = sum(heights) + STACKED_PLUS_GAP * (len(subs) - 1)
    col_cx = cursor_x - col_w / 2.0 if is_rtl else cursor_x + col_w / 2.0
    top = arrow_y - total / 2.0
    for k, sub in enumerate(subs):
        if k:
            plus_xml, _ = _build_text_element(['+'], col_cx, top + STACKED_PLUS_GAP / 2.0 + 3.5, ids)
            xml_parts.append(plus_xml)
            top += STACKED_PLUS_GAP
        _draw_structure(sub, col_cx, top + _slot_rise(sub) + _bbox_height(sub.bbox) / 2.0, ids, xml_parts)
        step_meta["reactant_ids"].append(sub.frag_id)
        top += heights[k]
    next_x = col_cx - col_w / 2.0 - inter_gap if is_rtl else col_cx + col_w / 2.0 + inter_gap
    return next_x, col_cx


def _layout_steps_row(
    scheme: SchemeDescriptor,
    steps: List[StepDescriptor],
    ids: _IDGen,
    start_x: float = 100.0,
    arrow_y: float = 300.0,
    source_data: Optional[Dict[str, Dict]] = None,
    run_arrows: Optional[List[StepRunArrows]] = None,
    direction: str = "ltr",
    skip_first_substrate_id: Optional[int] = None,
    skip_first_substrate_cursor_x: Optional[float] = None,
    reference_mol: Optional[Any] = None,
) -> Tuple[str, float, float, Dict]:
    """
    Layout multiple steps in a single row.

    Parameters
    ----------
    run_arrows : optional
        Run arrows for this row (step numbers are 1-indexed within this row).
        If None, uses scheme.run_arrows with original step numbers.
    direction : str
        "ltr" for left-to-right (default), "rtl" for right-to-left.
        For RTL, start_x is the RIGHT edge; cursor moves leftward.
        Arrows point left, substrates on right, products on left.
    skip_first_substrate_id : optional int
        If set, the first step's substrate is already placed (e.g. by a
        vertical arrow in serpentine mode). This frag_id is used in the
        scheme metadata but the structure is not drawn or positioned.
    skip_first_substrate_cursor_x : optional float
        When skip_first_substrate_id is set, the cursor position after the
        pre-placed substrate. For LTR this is the substrate's right_x + gap;
        for RTL this is the substrate's left_x - gap.

    Returns (xml_string, lowest_y, row_edge_x, row_info) where:
        lowest_y = bottom extent of this row including run arrows
        row_edge_x = rightmost x for LTR, leftmost x for RTL
        row_info = dict with extra metadata:
            "last_product_cx" : float — center x of the last product placed
            "last_product_bottom" : float — bottom y extent of last product + label
            "first_substrate_cx" : float — center x of the first substrate
    """
    is_rtl = (direction == "rtl")
    bond_len = ACS_BOND_LENGTH
    frag_gap = bond_len * LAYOUT_FRAG_GAP_BONDS * scheme.gap_scale    # gap between fragment and arrow
    inter_gap = max(bond_len * LAYOUT_INTER_GAP_BONDS, LAYOUT_PLUS_GAP) * scheme.gap_scale   # gap between adjacent fragments

    # --- Phase 1: Resolve all structures ---
    def _get_ref(sid: str) -> StructureRef:
        """Get StructureRef from declared structures or create a bare one for source lookup."""
        if sid in scheme.structures:
            return scheme.structures[sid]
        # Not declared — create a bare ref (will be resolved via source_data)
        return StructureRef(id=sid)

    resolved_steps: List[ResolvedStep] = []
    steps = linked_steps(steps)
    for position, step in enumerate(steps):
        if step.carried and position + 1 < len(steps):
            # The next arrow starts at the last product, so that is the one carried forward.
            step = dataclass_replace(
                step, products=[p for p in step.products if p != step.carried] + [step.carried])
        subs = [_resolve_structure(_get_ref(sid), source_data=source_data,
                                   reference_mol=reference_mol, straighten=scheme.rules.straighten)
                for sid in step.substrates]
        prods = [_resolve_structure(_get_ref(pid), source_data=source_data,
                                    reference_mol=reference_mol, straighten=scheme.rules.straighten)
                 for pid in step.products]

        above_structs = []
        above_text = []
        below_text = []
        below_structs = []

        if step.above_arrow:
            for sid in step.above_arrow.structures:
                above_structs.append(
                    _resolve_structure(_get_ref(sid), source_data=source_data,
                                      reference_mol=reference_mol, straighten=scheme.rules.straighten))
            above_text = [normalize_condition_text(t) for t in step.above_arrow.text]
        if step.below_arrow:
            for sid in step.below_arrow.structures:
                below_structs.append(
                    _resolve_structure(_get_ref(sid), source_data=source_data,
                                      reference_mol=reference_mol, straighten=scheme.rules.straighten))
            below_text = [normalize_condition_text(t) for t in step.below_arrow.text]

        letters, below_text = _split_letters(below_text, scheme.condition_key)
        # Add yield to below-arrow text unless it goes under the product
        if step.yield_ and not _yield_under_product(step, scheme.rules):
            below_text.append(step.yield_)

        resolved_steps.append(ResolvedStep(
            descriptor=step,
            substrates=subs,
            products=prods,
            above_structures=above_structs,
            above_text=above_text,
            below_text=below_text,
            below_structures=below_structs,
            letters=letters,
        ))

    # --- Phase 2: Compute arrow lengths from content ---
    for rs in resolved_steps:
        rs._arrow_len = _arrow_length(max(
            _condition_width(rs.above_text, scheme.rules), _condition_width(rs.below_text, scheme.rules),
            _structures_width(rs.above_structures, inter_gap), _structures_width(rs.below_structures, inter_gap),
        ), scheme.rules)

    # --- Phase 3: Position everything ---
    # For LTR: cursor_x = left edge of next element, moves right.
    # For RTL: cursor_x = right edge of next element, moves left.
    cursor_x = start_x

    xml_parts: List[str] = []
    step_metadata: List[Dict] = []  # for <scheme><step> elements

    # Track extra info for serpentine/multi-row callers
    _last_product_id: Optional[int] = None
    _last_product_cx: float = start_x
    _last_product_bottom: float = arrow_y
    _first_substrate_cx: float = start_x

    for step_idx, rs in enumerate(resolved_steps):
        step_meta: Dict[str, Any] = {
            "reactant_ids": [],
            "product_ids": [],
            "arrow_id": 0,
            "above_ids": [],
            "below_ids": [],
        }

        # -- Substrates --
        # Skip first substrate if: (a) pre-placed by vertical arrow (serpentine), or
        # (b) shared intermediate from the previous step's product.
        start_sub_idx = 0
        if step_idx == 0 and skip_first_substrate_id is not None:
            # Only the carried product is already drawn; the step's other substrates are not.
            start_sub_idx = 1
            step_meta["reactant_ids"].append(skip_first_substrate_id)
            if skip_first_substrate_cursor_x is not None:
                cursor_x = skip_first_substrate_cursor_x
        elif step_idx > 0:
            prev_products = resolved_steps[step_idx - 1].descriptor.products
            curr_substrates = rs.descriptor.substrates
            if (len(curr_substrates) >= 1 and len(prev_products) >= 1
                    and curr_substrates[0] == prev_products[-1]):
                start_sub_idx = 1
                # Use the previous step's product fragment ID
                prev_meta = step_metadata[step_idx - 1]
                if prev_meta["product_ids"]:
                    step_meta["reactant_ids"].append(prev_meta["product_ids"][-1])

        stacked = (getattr(scheme, "substrate_layout", "inline") == "stacked_plus"
                   and len(rs.substrates) - start_sub_idx >= 2)
        if stacked:
            cursor_x, column_cx = _place_stacked_substrates(
                rs.substrates[start_sub_idx:], cursor_x, arrow_y, inter_gap, is_rtl, ids,
                xml_parts, step_meta)
            if step_idx == 0 and start_sub_idx == 0:
                _first_substrate_cx = column_cx
        for i in range(len(rs.substrates) if stacked else start_sub_idx, len(rs.substrates)):
            sub = rs.substrates[i]
            if i:
                plus_x = cursor_x + inter_gap / 2 if is_rtl else cursor_x - inter_gap / 2
                plus_xml, _ = _build_text_element(['+'], plus_x, arrow_y + 3.5, ids)
                xml_parts.append(plus_xml)
            w = _slot_width(sub)
            _draw_structure(sub, cursor_x - w / 2.0 if is_rtl else cursor_x + w / 2.0, arrow_y, ids, xml_parts)
            step_meta["reactant_ids"].append(sub.frag_id)
            if step_idx == 0 and i == 0:
                _first_substrate_cx = sub.cx
            cursor_x += -(w + inter_gap) if is_rtl else w + inter_gap

        # -- Arrow --
        if is_rtl:
            # RTL: tail on right (near substrate), head on left (near product)
            arrow_tail_x = cursor_x - frag_gap * 0.3
            arrow_head_x = arrow_tail_x - rs._arrow_len
        else:
            arrow_tail_x = cursor_x + frag_gap * 0.3
            arrow_head_x = arrow_tail_x + rs._arrow_len
        arrow_mid_x = (arrow_tail_x + arrow_head_x) / 2.0

        dashed = (rs.descriptor.arrow_style == "dashed")
        failed = (rs.descriptor.arrow_style == "failed")
        arrow_xml, arrow_id = _build_arrow(
            arrow_tail_x, arrow_y, arrow_head_x, arrow_y, ids,
            dashed=dashed, nogo=failed,
            kind=_arrow_kind(rs.descriptor.arrow_style),
        )
        xml_parts.append(arrow_xml)
        step_meta["arrow_id"] = arrow_id

        rs.arrow_tail_x = arrow_tail_x
        rs.arrow_tail_y = arrow_y
        rs.arrow_head_x = arrow_head_x
        rs.arrow_head_y = arrow_y

        _draw_arrow_content(arrow_mid_x, arrow_y, rs.above_structures, rs.above_text,
                            rs.below_structures, rs.below_text, inter_gap, ids, xml_parts,
                            step_meta, rs.letters)

        if is_rtl:
            cursor_x = arrow_head_x - frag_gap * 1.0
        else:
            cursor_x = arrow_head_x + frag_gap * 1.0

        # -- Products --
        product_yield = _yield_under_product(rs.descriptor, scheme.rules)
        carried = rs.descriptor.carried or (rs.descriptor.products or [None])[-1]
        for i, (pid, prod) in enumerate(zip(rs.descriptor.products, rs.products)):
            if i:
                plus_x = cursor_x + inter_gap / 2 if is_rtl else cursor_x - inter_gap / 2
                plus_xml, _ = _build_text_element(['+'], plus_x, arrow_y + 3.5, ids)
                xml_parts.append(plus_xml)
            yield_text = product_yield if pid == rs.descriptor.main_product else None
            w = _slot_width(prod, yield_text)
            bottom = _draw_structure(prod, cursor_x - w / 2.0 if is_rtl else cursor_x + w / 2.0, arrow_y,
                                     ids, xml_parts, yield_text)
            step_meta["product_ids"].append(prod.frag_id)
            if pid == carried:
                # Where a serpentine turn starts
                _last_product_id, _last_product_cx, _last_product_bottom = prod.frag_id, prod.cx, bottom
            cursor_x += -(w + inter_gap) if is_rtl else w + inter_gap

        step_metadata.append(step_meta)

    # --- Phase 4: Build <scheme> with <step> elements ---
    xml_parts.append(_scheme_xml(step_metadata, ids))

    # --- Phase 5: Run arrows ---
    # Compute lowest_y from row content (always needed for return value)
    # A baseline estimate, or the lowest thing drawn plus a margin.
    lowest_y = max(arrow_y + 60.0, _drawn_extent("\n".join(xml_parts))[1] + 4.0)

    # Determine which run arrows to render
    effective_run_arrows = run_arrows if run_arrows is not None else scheme.run_arrows

    if effective_run_arrows:
        base_y = lowest_y + 6.0  # tighter gap between conditions text and run arrows
        lowest_y = base_y
        # Each run takes the highest free line below the conditions; runs of
        # neighbouring steps share a line unless their labels would meet.
        taken: List[Tuple[float, float, float, float]] = []

        for sra in effective_run_arrows:
            step_idx = sra.step - 1  # 0-indexed
            if step_idx < 0 or step_idx >= len(resolved_steps):
                continue
            rs = resolved_steps[step_idx]

            # Run arrow matches the reaction arrow exactly (same tail/head X),
            # just translated vertically below the scheme content.
            run_tail_x = rs.arrow_tail_x
            run_head_x = rs.arrow_head_x
            run_y = base_y

            for run_entry in sra.runs:
                note_height = 10.0 if run_entry.note else 0.0
                left = run_tail_x - 5.0 - _estimate_text_width([run_entry.input_label])
                right = run_head_x + 5.0 + _estimate_text_width([run_entry.output_label or ""])
                if run_entry.note:
                    half = _estimate_text_width([run_entry.note]) / 2.0
                    mid = (run_tail_x + run_head_x) / 2.0
                    left, right = min(left, mid - half), max(right, mid + half)
                while any(left < x2 + RUN_LABEL_GAP and x1 < right + RUN_LABEL_GAP
                          and run_y < y2 and y1 < run_y + note_height + 18.0
                          for x1, y1, x2, y2 in taken):
                    run_y += 18.0
                taken.append((left, run_y, right, run_y + note_height + 18.0))
                if run_entry.note:
                    # Text centered above this specific run arrow
                    note_y = run_y - 1.0
                    note_xml, _ = _build_text_element(
                        [run_entry.note],
                        (run_tail_x + run_head_x) / 2.0,
                        note_y, ids,
                        justification="Center",
                        use_formatting=False,
                    )
                    xml_parts.append(note_xml)
                    run_y += note_height  # space for note text
                run_xml, _ = _build_run_arrow(
                    run_tail_x, run_head_x,
                    run_y,
                    run_entry.input_label,
                    run_entry.output_label,
                    ids,
                )
                xml_parts.append(run_xml)
                run_y += 18.0  # stack multiple runs
                lowest_y = max(lowest_y, run_y)

    # Compute row edge (rightmost for LTR, leftmost for RTL)
    row_edge_x = cursor_x

    row_info = {
        "last_product_id": _last_product_id,
        "last_product_cx": _last_product_cx,
        "last_product_bottom": _last_product_bottom,
        "first_substrate_cx": _first_substrate_cx,
    }
    return "\n".join(xml_parts), lowest_y, row_edge_x, row_info


# ---------------------------------------------------------------------------
# Document assembly
# ---------------------------------------------------------------------------

def _format_header(bbox: str) -> str:
    """Format the full CDXML header with ACS style."""
    return CDXML_HEADER.format(
        bbox=bbox,
        label_font=ACS_LABEL_FONT,
        label_size=ACS_LABEL_SIZE,
        label_face=ACS_LABEL_FACE,
        caption_size=ACS_CAPTION_SIZE,
        hash_spacing=ACS_HASH_SPACING,
        margin_width=ACS_MARGIN_WIDTH,
        line_width=ACS_LINE_WIDTH,
        bold_width=ACS_BOLD_WIDTH,
        bond_length=ACS_BOND_LENGTH_STR,
        bond_spacing=ACS_BOND_SPACING,
        chain_angle=ACS_CHAIN_ANGLE_STR,
    )


_PAGE_OPEN = (
    '<page id="{page_id}" BoundingBox="0 0 {width:.0f} {height:.0f}" '
    'Width="{width:.0f}" Height="{height:.0f}" '
    'HeaderPosition="36" FooterPosition="36" '
    'PrintTrimMarks="yes" HeightPages="1" WidthPages="1">'
)
_PAGE_CLOSE = "</page>"


def _product_mol_for_steps(
    steps: List[StepDescriptor],
    structures: Dict[str, StructureRef],
    source_data: Optional[Dict[str, Dict]] = None,
    pick: str = "last",
    straighten: bool = False,
) -> Optional[Any]:
    """
    Build an RDKit Mol with 2D coords for the product of given steps.

    Parameters
    ----------
    steps : list of StepDescriptor
    structures : dict mapping structure IDs to StructureRef
    source_data : optional reaction_parser JSON species lookup
    pick : "last" (default) = last step's largest product;
           "first" = first step's largest product (for divergent).
    straighten : as in ``LayoutRules``.

    Returns an RDKit Mol with 2D conformer, or None.
    """
    try:
        from ..chemistry_semantics import mol_from_smiles
    except ImportError:
        return None

    if not steps:
        return None
    mols = []
    for pid in steps[0 if pick == "first" else -1].products:
        smiles = structures[pid].smiles if pid in structures else None
        if not smiles and source_data:
            smiles = (source_data.get(pid) or source_data.get(pid.lower()) or {}).get("smiles")
        mol = mol_from_smiles(smiles) if smiles else None
        if mol is not None:
            mols.append(mol)
    if not mols:
        return None
    mol = max(mols, key=lambda m: m.GetNumHeavyAtoms())  # not a by-product

    _lay_out(mol, straighten=straighten)
    return mol


def _identify_product_mol(
    scheme: SchemeDescriptor,
    source_data: Optional[Dict[str, Dict]] = None,
) -> Optional[Any]:
    """
    Identify the main product and create an RDKit Mol with 2D coords.

    This mol serves as the reference for MCS alignment of all other
    structures in the scheme — shared scaffolds are oriented to match
    the product's layout, producing visually consistent schemes.

    Reference product selection:
      - linear / sequential: product of the LAST step
      - divergent: product of the FIRST (horizontal) step
      - stacked-rows: product of the first section's last step

    Returns an RDKit Mol with 2D conformer, or None if RDKit is
    unavailable or no product SMILES can be resolved.
    """
    straighten = scheme.rules.straighten
    if scheme.layout == "divergent":
        return _product_mol_for_steps(
            scheme.steps, scheme.structures, source_data, pick="first", straighten=straighten,
        )
    elif scheme.layout == "stacked-rows":
        if scheme.sections:
            return _product_mol_for_steps(
                scheme.sections[0].steps, scheme.structures, source_data, straighten=straighten,
            )
        return None
    else:
        return _product_mol_for_steps(
            scheme.steps, scheme.structures, source_data, straighten=straighten,
        )


def _layout_convergent(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
) -> Tuple[str, float]:
    """Layout a convergent multi-branch route as stacked arm rows merging into the final row."""
    rows = SchemeDescriptor(
        structures=scheme.structures,
        layout="stacked-rows",
        wrap=scheme.wrap,
        max_row_width=scheme.max_row_width,
        gap_scale=scheme.gap_scale,
        rules=scheme.rules,
        condition_key=scheme.condition_key,
        run_arrows=scheme.run_arrows,
        sections=[SectionDescriptor(steps=steps) for steps in convergent_sections(scheme.steps)],
    )
    return _layout_stacked_rows(
        rows,
        ids,
        source_data=source_data,
        reference_mol=reference_mol,
        section_gap=LAYOUT_ROW_GAP,
    )


def _boxes_overlap(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _text_box_at(lines: List[str], x: float, y: float) -> Tuple[float, float, float, float]:
    max_chars = max((len(ln) for ln in lines), default=1)
    w = max_chars * _CHAR_WIDTH
    top = y - _CAP_HEIGHT
    bottom = y + _lines_depth(lines) + _DESCENT
    return (x - w / 2.0, top, x + w / 2.0, bottom)


def _place_radial_text(
    lines: List[str],
    mx: float,
    my: float,
    dir_x: float,
    dir_y: float,
    placed_boxes: List[Tuple[float, float, float, float]],
    max_dist: Optional[float] = None,
) -> Optional[Tuple[float, float, Tuple[float, float, float, float]]]:
    """Find the closest radial offset along (dir_x, dir_y) from (mx, my) with zero box overlap."""
    limit = max_dist if max_dist is not None else 220.0
    d = 12.0
    while d <= limit:
        cx_t = mx + dir_x * d
        cy_t = my + dir_y * d
        # Shift baseline y so visual vertical center of text block sits at cy_t
        block_h = _estimate_text_height(lines)
        baseline_y = cy_t - block_h / 2.0 + _CAP_HEIGHT
        tbox = _text_box_at(lines, cx_t, baseline_y)
        if not any(_boxes_overlap(tbox, ob) for ob in placed_boxes):
            return cx_t, baseline_y, tbox
        d += 2.0
    return None


def _layout_catalytic_cycle(
    scheme: SchemeDescriptor,
    ids: _IDGen,
    source_data: Optional[Dict[str, Dict]] = None,
    reference_mol: Optional[Any] = None,
) -> Tuple[str, float]:
    """A closed catalytic cycle; see :mod:`.cycle_layout`."""
    from .cycle_layout import layout_catalytic_cycle

    return layout_catalytic_cycle(scheme, ids, source_data, reference_mol)


# One renderer per layout name; ``schema.VALID_LAYOUTS`` lists the same names.
LAYOUT_RENDERERS = {
    "linear": _layout_linear,
    "sequential": _layout_sequential,
    "divergent": _layout_divergent,
    "stacked-rows": _layout_stacked_rows,
    "convergent": _layout_convergent,
    "catalytic-cycle": _layout_catalytic_cycle,
}


def _structures_in_steps(scheme: SchemeDescriptor) -> List[str]:
    """Every structure id the drawn steps refer to, those above and below the arrows included."""
    steps = [s for section in scheme.sections or [] for s in section.steps] if scheme.layout == "stacked-rows" else []
    return list(dict.fromkeys(
        ident for step in steps or scheme.steps
        for ident in (*step.substrates, *step.products,
                      *(i for content in (step.above_arrow, step.below_arrow) if content for i in content.structures))))


def _render_impl(scheme: SchemeDescriptor, source_data: Optional[Dict[str, Dict]]) -> str:
    """Lay out a scheme with its resolved source lookup."""
    ids = _IDGen(1000)

    # --- Identify product reference Mol for alignment ---
    # The product of the last step is the reference for MCS alignment.
    # All other structures are aligned to match its scaffold orientation.
    ref_mol = _identify_product_mol(scheme, source_data)

    # Choose layout
    layout = LAYOUT_RENDERERS.get(scheme.layout)
    if layout is None:
        raise ValueError(
            f"Unknown layout '{scheme.layout}'. Supported: {', '.join(sorted(LAYOUT_RENDERERS))}"
        )
    inner_xml, lowest_y = layout(scheme, ids, source_data=source_data, reference_mol=ref_mol)
    asked = _structures_in_steps(scheme)
    drawn = len(re.findall(r"<fragment\b", inner_xml))
    if drawn < len(asked):
        raise ValueError(f"Layout {scheme.layout} drew {drawn} of the {len(asked)} structures the steps name "
                         f"({', '.join(asked)}). Use another layout, or give the ones above or below an arrow as text.")

    # Condition key block below the scheme
    if scheme.condition_key:
        key_y = lowest_y + 20.0
        key_xml, _ = _build_condition_key(
            {k: normalize_condition_text(v) for k, v in scheme.condition_key.items()},
            80.0, key_y, ids,
        )
        inner_xml += "\n" + key_xml

    if scheme.title:
        x, top, _, _ = content_bounds(inner_xml)
        title_xml, _ = _build_text_element([scheme.title], x, top - TITLE_GAP, ids,
                                           justification="Left", use_formatting=False)
        inner_xml += "\n" + title_xml

    return _wrap_document(inner_xml, ids)


TITLE_GAP = 14.0  # from a title's baseline to the drawing below it
PAGE_MARGIN = 36.0  # pt of white space kept to the right of and below the content

_POINT_ATTRS_RE = re.compile(r'\b(?:p|Head3D|Tail3D)="(-?[\d.]+) (-?[\d.]+)')
_BOX_ATTR_RE = re.compile(r'\bBoundingBox="(-?[\d.]+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+)"')


# Space the layout keeps for text and frames that are added after it; never written to a file.
_ROOM_RE = re.compile(r'<room BoundingBox="[^"]*"/>\n?')


def content_bounds(inner_xml: str) -> Optional[Tuple[float, float, float, float]]:
    """``(x1, y1, x2, y2)`` over every point and bounding box in *inner_xml*, or None."""
    xs: List[float] = []
    ys: List[float] = []
    for m in _POINT_ATTRS_RE.finditer(inner_xml):
        xs.append(float(m.group(1)))
        ys.append(float(m.group(2)))
    for m in _BOX_ATTR_RE.finditer(inner_xml):
        x1, y1, x2, y2 = (float(v) for v in m.groups())
        xs += [x1, x2]
        ys += [y1, y2]
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def wrap_page(inner_xml: str, page_id: int) -> str:
    """A complete ACS-style CDXML document whose page fits *inner_xml* plus PAGE_MARGIN."""
    bounds = content_bounds(inner_xml) or (0.0, 0.0, 0.0, 0.0)
    inner_xml = _ROOM_RE.sub("", inner_xml)
    width = math.ceil(max(bounds[2], 0.0) + PAGE_MARGIN)
    height = math.ceil(max(bounds[3], 0.0) + PAGE_MARGIN)
    doc_parts = [
        _format_header("{:.2f} {:.2f} {:.2f} {:.2f}".format(*bounds)),
        _PAGE_OPEN.format(page_id=page_id, width=width, height=height),
        inner_xml,
        _PAGE_CLOSE,
        CDXML_FOOTER,
    ]
    return "\n".join(doc_parts)


def _wrap_document(inner_xml: str, ids: _IDGen) -> str:
    """Put page content into a complete CDXML document sized to the content."""
    return wrap_page(inner_xml, ids.next())


class _ValidatedCDXML(str):
    pass


def render_with(build) -> str:
    """Build page content with ``build(ids) -> inner_xml`` and wrap it like a rendered scheme.

    For figures that place their own objects (mechanisms) but still want the
    ACS document settings and the per-fragment validation receipts of ``render``.
    """
    def document() -> str:
        ids = _IDGen(1000)
        return _wrap_document(build(ids), ids)
    return _validated(document)


def render(scheme: SchemeDescriptor, yaml_dir: Optional[str] = None, *, _defer_atom_maps=False) -> str:
    """Render a scheme with per-fragment validation and native reaction atom pairs."""
    source = {}
    if scheme.source:
        path = os.path.join(yaml_dir, scheme.source) if yaml_dir else scheme.source
        source = _load_source_json(path)

    expected = None
    if not _defer_atom_maps:
        steps = scheme.steps
        if scheme.layout == 'stacked-rows' and scheme.sections:
            steps = [step for section in scheme.sections for step in section.steps]
        sides = [(step.substrates, step.products) for step in steps]
        smiles_by_id = {}
        participants = {sid for step in steps for sid in (*step.substrates, *step.products)}
        for sid in participants:
            ref = scheme.structures.get(sid) or StructureRef(id=sid)
            species = source.get(ref.id) or source.get(ref.id.lower(), {})
            smiles_by_id[sid] = ref.smiles or species.get('smiles')
        expected = atom_maps.expected_input_maps(smiles_by_id, sides)
    return _validated(lambda: _render_impl(scheme, source), expected)


def _validated(produce, expected_maps=None) -> str:
    receipts = []
    token = _fragment_receipts.set(receipts)
    try:
        result = _ValidatedCDXML(produce())
        from xml.etree import ElementTree as ET
        root = ET.fromstring(result)
        fragment_ids = {node.get('id') for node in root.iter('fragment')}
        validated_ids = {str(receipt['fragment_id']) for receipt in receipts}
        result.chemistry_validation = {
            'status': 'preserved' if fragment_ids and fragment_ids == validated_ids else 'unverified',
            'method': 'final_coordinate_fragment_roundtrips', 'fragments': receipts}
        return atom_maps.preserve_input_maps(result, expected_maps, root=root)
    finally:
        _fragment_receipts.reset(token)


def render_to_file(
    scheme: SchemeDescriptor,
    output_path: str,
    yaml_dir: Optional[str] = None,
) -> None:
    """Render and write to a file."""
    cdxml = render(scheme, yaml_dir=yaml_dir)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(cdxml)
