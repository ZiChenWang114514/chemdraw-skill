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
from copy import deepcopy
from functools import partial
from dataclasses import dataclass, field, replace as dataclass_replace
from typing import Any, Dict, List, Optional, Tuple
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
from ..cdxml_utils import LABEL_H_WIDTH, atom_label_runs, drawn_fragment_bbox, hydrogens_lead, plain_line_width, text_line_widths
from ..text_formatting import build_formatted_s_xml, normalize_condition_text

from . import atom_maps
from .route_graph import convergent_sections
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
_LINE_ADVANCE = 11.5    # line-to-line distance (ChemDraw ~1.15× multiplier)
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

from ..cdxml_builder import _IDGen  # noqa: E402  (one ID generator)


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


def _compute_coords(mol: Any, straighten: bool = False) -> None:
    """Fresh 2D coordinates; ``straighten`` as in ``LayoutRules``."""
    from rdkit.Chem import rdDepictor

    rdDepictor.Compute2DCoords(mol, useRingTemplates=straighten)
    if straighten:
        rdDepictor.StraightenDepiction(mol)


def _mol_fragment_data(mol: Any, center_x: float, center_y: float) -> Tuple[List[Dict], List[Dict]]:
    """Atom/bond dicts in CDXML points for a molecule that has 2D coordinates."""
    from rdkit import Chem
    from ..image.structure_from_image import normalize_for_cdxml

    source_mol = Chem.Mol(mol)
    # Kekulize a copy for explicit single/double bonds: clearAromaticFlags=True
    # corrupts the mol on failure. Without it, AROMATIC falls back to order 2.
    mol_kek = Chem.RWMol(mol)
    try:
        Chem.Kekulize(mol_kek, clearAromaticFlags=True)
        mol = mol_kek
    except Exception:
        pass
    atoms, bonds = _extract_mol_atom_bond_dicts(mol, source_mol=source_mol)
    return normalize_for_cdxml(atoms, bonds, center_x, center_y)


def _declash(mol: Any, straighten: bool = False) -> Optional[str]:
    """Turn, flip or lay out afresh coordinates whose atom labels clash (see :mod:`.declash`)."""
    from rdkit.Chem import rdCoordGen
    from .declash import declash

    alternatives = [("not straightened", lambda m: _compute_coords(m, False))] if straighten else []
    alternatives.append(("coordgen", rdCoordGen.AddCoords))
    token = _fragment_receipts.set(None)  # trial drawings are not part of the drawing
    try:
        return declash(mol, lambda m: _build_fragment(*_mol_fragment_data(m, 0.0, 0.0), _IDGen(1000))[0],
                       alternatives)
    finally:
        _fragment_receipts.reset(token)


def _smiles_to_fragment_data(
    smiles: str,
    center_x: float = 200.0,
    center_y: float = 300.0,
    straighten: bool = False,
) -> Optional[Tuple[List[Dict], List[Dict]]]:
    """
    Convert SMILES to atom/bond dicts in CDXML point coordinates.

    Returns (atoms, bonds) or None on failure.
    """
    cache_key = ("smiles", smiles, round(center_x, 4), round(center_y, 4), straighten)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        from rdkit import Chem
    except ImportError:
        raise RuntimeError("RDKit is required for SMILES→structure conversion")

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None

    _compute_coords(mol, straighten)
    _declash(mol, straighten)
    atoms, bonds = _mol_fragment_data(mol, center_x, center_y)
    _separate_components(atoms, bonds)

    _cache_put(cache_key, atoms, bonds)
    return atoms, bonds


def _extract_mol_atom_bond_dicts(mol: Any, source_mol: Optional[Any] = None) -> Tuple[List[Dict], List[Dict]]:
    """Extract atom/bond dicts from *mol*, preserving dative bonds, radicals, and pre-Kekulize semantic_key."""
    from rdkit import Chem
    from ..chemistry_semantics import _elemental_metal, semantic_key
    from ..image.structure_from_image import _rdkit_mol_to_atom_bond_dicts

    source_cx = semantic_key(source_mol if source_mol is not None else mol)
    try:
        atoms, bonds = _rdkit_mol_to_atom_bond_dicts(mol)
    except ValueError as exc:
        if "unsupported_radical" in str(exc):
            from ..cdxml_builder import mol_to_atom_bond_dicts
            atoms, bonds = mol_to_atom_bond_dicts(mol, normalize=False)
        else:
            raise

    if atoms:
        atoms[0]["_source_cxsmiles"] = source_cx
    for i, atom in enumerate(mol.GetAtoms()):
        if i < len(atoms):
            if atom.GetAtomMapNum():
                atoms[i]["atom_map"] = atom.GetAtomMapNum()
            n_rad = atom.GetNumRadicalElectrons()
            if n_rad > 0 and not _elemental_metal(atom):
                atoms[i]["num_radical_electrons"] = n_rad
                atoms[i]["radical"] = "Doublet" if n_rad == 1 else "Triplet"
                atoms[i]["num_hydrogens"] = atom.GetTotalNumHs(includeNeighbors=False)

    dative_right = {
        Chem.BondType.DATIVE,
        Chem.BondType.DATIVER,
        Chem.BondType.DATIVEONE,
    }
    for bi, bond in enumerate(mol.GetBonds()):
        if bi < len(bonds):
            bt = bond.GetBondType()
            if bt in dative_right:
                bonds[bi]["order"] = "dative"
            elif bt == Chem.BondType.DATIVEL:
                bonds[bi]["order"] = "dative"
                bonds[bi]["atom1"], bonds[bi]["atom2"] = bonds[bi]["atom2"], bonds[bi]["atom1"]
    return atoms, bonds


_ION_GAP = 3.0  # white space between the labels of two ions of a salt (pt)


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
        from rdkit.Chem import AllChem, rdFMCS
    except ImportError:
        return None

    if target_mol is None or ref_mol is None:
        return None

    cache_key: Optional[Tuple[Any, ...]] = None
    try:
        cache_key = (
            "align",
            Chem.MolToCXSmiles(target_mol),
            Chem.MolToCXSmiles(ref_mol),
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

    # Ensure reference has 2D coordinates
    if ref_mol.GetNumConformers() == 0:
        _compute_coords(ref_mol, straighten)

    # Generate aligned 2D coordinates for target
    try:
        _compute_coords(target_mol, straighten)
        AllChem.GenerateDepictionMatching2DStructure(
            target_mol, ref_mol, atomMap=atom_map
        )
    except Exception:
        # Alignment failed — fall back to standard coords
        _compute_coords(target_mol, straighten)
    # Clear labels matter more than matching the reference's orientation.
    _declash(target_mol, straighten)
    atoms, bonds = _mol_fragment_data(target_mol, center_x, center_y)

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
        rad = a.get("radical")
        rad_attr_val: Optional[str] = None
        if isinstance(rad, str) and rad in ("Doublet", "Triplet", "Singlet", "Diradical"):
            rad_attr_val = "Triplet" if rad == "Diradical" else rad
        else:
            n_rad = int(rad) if isinstance(rad, (int, float)) else int(a.get("num_radical_electrons", 0))
            if n_rad == 1:
                rad_attr_val = "Doublet"
            elif n_rad >= 2:
                rad_attr_val = "Triplet"

        attrs = [
            f'id="{atom_xml_id}"',
            f'p="{ax:.2f} {ay:.2f}"',
            f'Z="{z}"',
        ]

        is_carbon = (sym == "C" and not charge and not isotope)
        is_variable = elem_num == 0
        if is_variable:
            # Element=0 is accepted by some parsers but cannot be opened by
            # ChemDraw. Use its native generic substituent node instead.
            if charge or isotope:
                raise ValueError('Charged or isotopically labelled variable atoms are unsupported')
            attrs.extend(['NodeType="GenericNickname"', 'GenericNickname="R"'])
        elif not is_carbon:
            attrs.append(f'Element="{elem_num}"')
            if nh is not None:
                attrs.append(f'NumHydrogens="{nh}"')
            if isotope:
                attrs.append(f'Isotope="{isotope}"')
            attrs.append('NeedsClean="yes"')
            if charge:
                attrs.append(f'Charge="{charge}"')
        elif rad_attr_val and nh is not None:
            attrs.append(f'NumHydrogens="{nh}"')

        if rad_attr_val:
            attrs.append(f'Radical="{rad_attr_val}"')

        if a.get('enhanced_stereo_type'):
            attrs.append(f'EnhancedStereoType="{a["enhanced_stereo_type"]}"')
            attrs.append(f'EnhancedStereoGroupNum="{a["enhanced_stereo_group"]}"')

        if is_carbon:
            lines.append(f'<n {" ".join(attrs)}/>')
        else:
            # Heteroatom needs a text label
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
                f'LabelJustification="Auto">'
            )
            if is_variable:
                lines.append(f'<s font="{ACS_LABEL_FONT}" size="{ACS_LABEL_SIZE}" '
                             f'color="0" face="{ACS_LABEL_FACE}">R</s>')
            else:
                lines.append(atom_label_runs(sym, nh, isotope, charge))
            lines.append('</t>')
            lines.append('</n>')

    # Bonds
    for b in bonds:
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

        lines.append(f'<b {" ".join(attrs)}/>')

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
    line_adv = _LINE_ADVANCE * scale

    tid = ids.next()
    z = ids.next()

    max_chars = max((len(ln) for ln in text_lines), default=1)
    n = len(text_lines)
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
    by2 = y + max(0, n - 1) * line_adv + descent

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


def above_arrow_baseline(arrow_y: float, n_lines: int) -> float:
    """First-line baseline of an above-arrow text block whose lines stack upward.

    The block's visual bottom sits LAYOUT_BELOW_GAP above the arrow shaft, so
    extra lines push the first line up instead of running into the arrow.
    """
    return arrow_y - LAYOUT_BELOW_GAP - (max(0, n_lines - 1) * _LINE_ADVANCE + _DESCENT)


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
    """The ``kind`` for _build_arrow: only reversible and resonance change the shape."""
    return style if style in ("reversible", "resonance") else None

def _build_arrow(
    tail_x: float,
    tail_y: float,
    head_x: float,
    head_y: float,
    ids: _IDGen,
    dashed: bool = False,
    nogo: bool = False,
    kind: Optional[str] = None,
) -> Tuple[str, int]:
    """Build an <arrow> element. Returns (xml_string, arrow_xml_id).

    Parameters
    ----------
    nogo : bool
        If True, adds ``NoGo="Cross"`` — ChemDraw's native failed-arrow
        rendering (bold X through the arrow shaft).
    kind : "reversible" | "resonance" | None
        ``reversible`` is ChemDraw's equilibrium arrow (two half-headed
        shafts); ``resonance`` is one shaft with a full head at both ends.
    """
    aid = ids.next()
    z = ids.next()

    bx1 = min(tail_x, head_x)
    by1 = min(tail_y, head_y) - 4.0
    bx2 = max(tail_x, head_x)
    by2 = max(tail_y, head_y) + 4.0

    cx3 = (tail_x + head_x) / 2.0
    cy3 = tail_y + 100.0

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
    if dashed:
        attrs.append('LineType="Dashed"')
    if nogo:
        attrs.append('NoGo="Cross"')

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


def _is_letter_condition(text_lines: List[str]) -> bool:
    """Check if below-arrow text is a letter condition like 'a' or 'b,c'."""
    if len(text_lines) != 1:
        return False
    import re
    return bool(re.match(r'^[a-z](,\s*[a-z])*$', text_lines[0].strip()))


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
    #   visual_bottom = p.y + (n-1)*_LINE_ADVANCE + _DESCENT
    #   visual_center = visual_top + text_h/2 = mid_y
    #   → p.y = mid_y - text_h/2 + _CAP_HEIGHT
    text_h = _estimate_text_height([line for g in groups for line in g])
    text_y = mid_y - text_h / 2.0 + _CAP_HEIGHT

    parts, tids = [arrow_xml], []
    for group in groups:
        txt_xml, tid = _build_text_element(group, text_x, text_y, ids, justification=justification)
        parts.append(txt_xml)
        tids.append(tid)
        text_y += len(group) * _LINE_ADVANCE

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
    symbol = atom.get("symbol", "C")
    hydrogens = atom.get("num_hydrogens") or 0
    if symbol == "C" and not atom.get("charge") and not atom.get("isotope"):
        return 0.0
    extra = _LABEL_CHAR_W * (len(symbol) - 1)
    if hydrogens:
        extra += LABEL_H_WIDTH + (_LABEL_DIGIT_W if hydrogens > 1 else 0.0)
    if atom.get("charge"):
        extra += _LABEL_DIGIT_W
    return extra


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
            atom["x"] - _FRAG_PAD_W - (overhang if left else 0.0),
            atom["y"] - _FRAG_PAD_H,
            atom["x"] + _FRAG_PAD_W + (0.0 if left else overhang),
            atom["y"] + _FRAG_PAD_H,
        )
    return (
        min(a["x"] - _FRAG_PAD_W - _label_overhang(a) for a in atoms),
        min(a["y"] for a in atoms) - _FRAG_PAD_H,
        max(a["x"] + _FRAG_PAD_W + _label_overhang(a) for a in atoms),
        max(a["y"] for a in atoms) + _FRAG_PAD_H,
    )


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
    """The step's yield when it goes under its first product, else None."""
    return step.yield_ if rules.yield_under_product and step.products else None


def _product_slot_width(prod: ResolvedFragment, yield_text: Optional[str]) -> float:
    """Row width a product takes: a yield wider than the structure needs the room too."""
    return max(_bbox_width(prod.bbox), _estimate_text_width([yield_text] if yield_text else []))


def _build_product_yield(text: str, prod: ResolvedFragment, ids: _IDGen) -> Tuple[str, float]:
    """The yield on the line under a placed product and its number, and the bottom of that line."""
    baseline = prod.bbox[3] + 14.0 + (_LINE_ADVANCE if prod.ref.label else 0.0)
    xml, _ = _build_text_element([text], prod.cx, baseline, ids, use_formatting=False)
    return xml, baseline + _DESCENT


def _estimate_text_height(lines: List[str]) -> float:
    """Estimate visual text block height (cap-height + line advances + descent)."""
    n = len(lines)
    if n == 0:
        return 0.0
    return _CAP_HEIGHT + max(0, n - 1) * _LINE_ADVANCE + _DESCENT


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
    if not ref.orientation:
        return frag
    frag = _orient_fragment(frag, ref.orientation)
    frag.ref = dataclass_replace(frag.ref, orientation=ref.orientation)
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
        if reference_mol is not None:
            try:
                from rdkit import Chem
                target_mol = Chem.MolFromSmiles(smiles)
                if target_mol is not None:
                    aligned = _align_mol_to_reference(
                        target_mol, reference_mol, center_x, center_y, straighten,
                    )
                    if aligned is not None:
                        atoms, bonds = aligned
                        bbox = _fragment_bbox(atoms)
                        cx, cy = _bbox_center(bbox)
                        resolved_ref = StructureRef(
                            id=ref.id, smiles=smiles, name=ref.name, file=ref.file,
                            cdxml_id=ref.cdxml_id, label=label,
                        )
                        return ResolvedFragment(
                            ref=resolved_ref, atoms=atoms, bonds=bonds,
                            bbox=bbox, cx=cx, cy=cy,
                        )
            except Exception:
                pass  # Fall through to standard coords

        result = _smiles_to_fragment_data(smiles, center_x, center_y, straighten)
        if result is None:
            raise ValueError(f"Failed to generate 2D coords for '{ref.id}' (SMILES: {smiles})")
        atoms, bonds = result
        bbox = _fragment_bbox(atoms)
        cx, cy = _bbox_center(bbox)
        resolved_ref = StructureRef(
            id=ref.id, smiles=smiles, name=ref.name, file=ref.file,
            cdxml_id=ref.cdxml_id, label=label,
        )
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
            entry = db.entry_for_name(name.lower())
            if entry and entry.get("smiles"):
                smi = entry["smiles"]
                if isinstance(smi, list):
                    smi = smi[0]
                ref_copy = StructureRef(
                    id=ref.id, smiles=smi, label=label,
                )
                return _resolve_structure(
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
        entry = db.entry_for_name(ref.id.lower())
        if entry and entry.get("smiles"):
            smi = entry["smiles"]
            if isinstance(smi, list):
                smi = smi[0]
            ref_copy = StructureRef(
                id=ref.id, smiles=smi, label=label,
            )
            return _resolve_structure(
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


def _carried_intermediate_first(steps: List[StepDescriptor]) -> List[StepDescriptor]:
    """Move the previous step's product to the front of each step's substrates.

    The row layout draws a step's first substrate once, as the product it
    continues from; an intermediate listed after a reagent would be drawn again.
    """
    out: List[StepDescriptor] = []
    for i, step in enumerate(steps):
        carried = steps[i - 1].products[-1] if i and steps[i - 1].products else None
        if carried in step.substrates[1:]:
            rest = [s for s in step.substrates if s != carried]
            step = dataclass_replace(step, substrates=[carried, *rest])
        out.append(step)
    return out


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
    scheme = dataclass_replace(scheme, steps=_carried_intermediate_first(scheme.steps))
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
            # Vertical arrow position: below the CENTER of the last product
            # in the current row (not at the row edge).
            if direction == "ltr":
                vert_x = row_info["last_product_cx"]
            else:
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
            carried = row_steps[-1].products[-1] if row_steps[-1].products else None
            side = ([(sid, "reactant_ids") for sid in transition.substrates if sid != carried]
                    + [(sid, "above_ids") for content in (transition.above_arrow, transition.below_arrow)
                       if content for sid in content.structures])
            side_y = vert_top_y + 4.0
            for sid, role in side:
                frag = _resolve_structure(_get_ref(sid), source_data=source_data,
                                          reference_mol=reference_mol, straighten=scheme.rules.straighten)
                edge = vert_x + 12.0 if cond_side == "right" else vert_x - 12.0 - _bbox_width(frag.bbox)
                _shift_atoms(frag.atoms, edge - frag.bbox[0], side_y - frag.bbox[1])
                frag.bbox = _fragment_bbox(frag.atoms)
                frag.cx, frag.cy = _bbox_center(frag.bbox)
                frag_xml, _, frag_id = _build_fragment(frag.atoms, frag.bonds, ids)
                xml_parts.append(frag_xml)
                step_meta[role].append(frag_id)
                side_y = frag.bbox[3] + 6.0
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
            next_step = rows[row_idx + 1][0] if row_idx + 1 < len(rows) else None
            main = next((p for p in transition.products
                         if next_step and next_step.substrates and p == next_step.substrates[0]),
                        transition.products[-1])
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
                prod_h = _bbox_height(prod_frag.bbox)
                if k == 0:
                    # Shift so product top is below arrowhead with clearance
                    target_cx = vert_x
                    target_cy = vert_bottom_y + frag_gap * 1.0 + prod_h / 2.0
                else:
                    plus_x = outer_x + outward * inter_gap / 2.0
                    plus_xml, _ = _build_text_element(['+'], plus_x, main_frag.cy + 3.5, ids)
                    xml_parts.append(plus_xml)
                    target_cx = outer_x + outward * (inter_gap + _bbox_width(prod_frag.bbox) / 2.0)
                    target_cy = main_frag.cy
                _shift_atoms(prod_frag.atoms, target_cx - prod_frag.cx, target_cy - prod_frag.cy)
                prod_frag.bbox = _fragment_bbox(prod_frag.atoms)
                prod_frag.cx, prod_frag.cy = _bbox_center(prod_frag.bbox)
                outer_x = prod_frag.bbox[2] if outward > 0 else prod_frag.bbox[0]

                frag_xml, _, frag_id = _build_fragment(
                    prod_frag.atoms, prod_frag.bonds, ids,
                )
                xml_parts.append(frag_xml)
                step_meta["product_ids"].append(frag_id)

                # Compound label
                if prod_frag.ref.label:
                    lbl_xml, _ = _build_label_element(
                        prod_frag.ref.label, prod_frag.cx,
                        prod_frag.bbox[3] + 14.0, ids,
                    )
                    xml_parts.append(lbl_xml)

                if product_yield and k == 0:
                    yield_xml, _ = _build_product_yield(product_yield, prod_frag, ids)
                    xml_parts.append(yield_xml)
                if k == 0:
                    main_frag = prod_frag
                    last_product_frag_id = frag_id

            xml_parts.append(_scheme_xml([step_meta], ids))

            # Compute cursor position for the next row's first step
            # (after the pre-placed substrate).
            if next_direction == "rtl":
                # RTL: cursor is at the LEFT edge of the substrate
                last_product_cursor_x = main_frag.bbox[0] - inter_gap
            else:
                # LTR: cursor is at the RIGHT edge of the substrate
                last_product_cursor_x = main_frag.bbox[2] + inter_gap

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

    # Separate steps: those sharing the substrate vs others
    shared_steps = [s for s in steps if shared_id in s.substrates]
    other_steps = [s for s in steps if shared_id not in s.substrates]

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
    # Position SM at start
    sm_w = _bbox_width(sm_frag.bbox)
    cx_target = start_x + sm_w / 2.0
    dx = cx_target - sm_frag.cx
    dy = arrow_y - sm_frag.cy
    _shift_atoms(sm_frag.atoms, dx, dy)
    sm_frag.bbox = _fragment_bbox(sm_frag.atoms)
    sm_frag.cx, sm_frag.cy = _bbox_center(sm_frag.bbox)

    xml_parts: List[str] = []
    all_frag_ids: List[int] = []
    step_metadata: List[Dict] = []

    # Build SM fragment
    sm_xml, _, sm_frag_id = _build_fragment(sm_frag.atoms, sm_frag.bonds, ids)
    xml_parts.append(sm_xml)
    all_frag_ids.append(sm_frag_id)

    # SM label
    if sm_frag.ref.label:
        lbl_xml, _ = _build_label_element(
            sm_frag.ref.label, sm_frag.cx, sm_frag.bbox[3] + 14.0, ids)
        xml_parts.append(lbl_xml)

    sm_right_x = sm_frag.bbox[2]
    lowest_y = arrow_y + 60.0

    # Every branch is a row with its own horizontal arrow.  The arrows share one
    # tail column right of the starting material, joined by a vertical connector,
    # so each product reads as made from the starting material (a column of
    # stacked vertical arrows reads as a chain, 1 -> 3 -> 4).
    branches = []
    for step in shared_steps:
        above_text = [normalize_condition_text(t) for t in step.above_arrow.text] if step.above_arrow else []
        below_text = [normalize_condition_text(t) for t in step.below_arrow.text] if step.below_arrow else []
        if step.yield_ and not _yield_under_product(step, scheme.rules):
            below_text.append(step.yield_)
        products = [_resolve_structure(_get_ref(sid), source_data=source_data,
                                       reference_mol=reference_mol, straighten=scheme.rules.straighten)
                    for sid in step.products]
        branches.append((step, above_text, below_text, products))

    content_w = max((max(_condition_width(above, scheme.rules), _condition_width(below, scheme.rules))
                     for _, above, below, _ in branches), default=0)
    arrow_len = _arrow_length(content_w, scheme.rules)
    tail_x = sm_right_x + frag_gap * 0.3
    head_x = tail_x + arrow_len
    arrow_mid_x = (tail_x + head_x) / 2.0
    tail_ys: List[float] = []
    previous_bottom: Optional[float] = None

    for step, above_text, below_text, products in branches:
        # Extent of the row above and below its arrow line.
        above_h = 0.0
        if above_text:
            above_h = (LAYOUT_BELOW_GAP + max(0, len(above_text) - 1) * _LINE_ADVANCE
                       + _DESCENT + _CAP_HEIGHT)
        below_h = 0.0
        if below_text:
            below_h = (LAYOUT_BELOW_GAP + _CAP_HEIGHT
                       + max(0, len(below_text) - 1) * _LINE_ADVANCE + _DESCENT)
        product_yield = _yield_under_product(step, scheme.rules)
        for k, frag in enumerate(products):
            above_h = max(above_h, frag.cy - frag.bbox[1])
            # The compound label sits 14 pt below the structure, a yield on the next line.
            lines = bool(frag.ref.label) + (bool(product_yield) and k == 0)
            text_h = 14.0 + (lines - 1) * _LINE_ADVANCE + _DESCENT if lines else 0.0
            below_h = max(below_h, frag.bbox[3] - frag.cy + text_h)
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

        # Above-arrow text (p.y = baseline of the first line), its visual bottom
        # LAYOUT_BELOW_GAP above the arrow like the text below it.
        if above_text:
            text_y = above_arrow_baseline(branch_y, len(above_text))
            txt_xml, txt_id = _build_text_element(above_text, arrow_mid_x, text_y, ids,
                                                  use_formatting=True)
            xml_parts.append(txt_xml)
            step_meta["above_ids"].append(txt_id)
        if below_text:
            text_y = below_arrow_baseline(branch_y)
            txt_xml, txt_id = _build_text_element(below_text, arrow_mid_x, text_y, ids)
            xml_parts.append(txt_xml)
            step_meta["below_ids"].append(txt_id)

        cursor_x = head_x + frag_gap * 1.0
        for k, prod_frag in enumerate(products):
            pw = _product_slot_width(prod_frag, product_yield if k == 0 else None)
            _shift_atoms(prod_frag.atoms, cursor_x + pw / 2.0 - prod_frag.cx, branch_y - prod_frag.cy)
            prod_frag.bbox = _fragment_bbox(prod_frag.atoms)
            prod_frag.cx, prod_frag.cy = _bbox_center(prod_frag.bbox)
            pfrag_xml, _, pfrag_id = _build_fragment(prod_frag.atoms, prod_frag.bonds, ids)
            xml_parts.append(pfrag_xml)
            step_meta["product_ids"].append(pfrag_id)
            all_frag_ids.append(pfrag_id)
            if prod_frag.ref.label:
                lbl_xml, _ = _build_label_element(
                    prod_frag.ref.label, prod_frag.cx, prod_frag.bbox[3] + 14.0, ids)
                xml_parts.append(lbl_xml)
            if product_yield and k == 0:
                yield_xml, _ = _build_product_yield(product_yield, prod_frag, ids)
                xml_parts.append(yield_xml)
            cursor_x = prod_frag.cx + pw / 2.0 + inter_gap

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
        # --- Render this section's steps ---
        # Create a temporary sub-scheme sharing the structure definitions
        sub_scheme = SchemeDescriptor(
            structures=scheme.structures,
            steps=sec.steps,
            layout=sec.layout or "linear",
            gap_scale=scheme.gap_scale,
            rules=scheme.rules,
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
LABEL_ROOM = 20.0         # a compound number below a structure: baseline 14 pt + descent


def _place_stacked_substrates(
    subs: List[ResolvedFragment],
    cursor_x: float,
    arrow_y: float,
    inter_gap: float,
    is_rtl: bool,
    ids: _IDGen,
    xml_parts: List[str],
    step_meta: Dict[str, Any],
    all_frag_ids: List[int],
) -> Tuple[float, float, float]:
    """Draw a step's substrates in one column, a "+" between them, centred on the arrow.

    Returns the cursor after the column, the column's bottom and its centre x.
    """
    col_w = max(_bbox_width(s.bbox) for s in subs)
    heights = [_bbox_height(s.bbox) + (LABEL_ROOM if s.ref.label else 0.0) for s in subs]
    total = sum(heights) + STACKED_PLUS_GAP * (len(subs) - 1)
    col_cx = cursor_x - col_w / 2.0 if is_rtl else cursor_x + col_w / 2.0
    top = arrow_y - total / 2.0
    for k, sub in enumerate(subs):
        if k:
            plus_xml, _ = _build_text_element(['+'], col_cx, top + STACKED_PLUS_GAP / 2.0 + 3.5, ids)
            xml_parts.append(plus_xml)
            top += STACKED_PLUS_GAP
        _shift_atoms(sub.atoms, col_cx - sub.cx, top + _bbox_height(sub.bbox) / 2.0 - sub.cy)
        sub.bbox = _fragment_bbox(sub.atoms)
        sub.cx, sub.cy = _bbox_center(sub.bbox)
        frag_xml, _, frag_id = _build_fragment(sub.atoms, sub.bonds, ids)
        sub.xml, sub.frag_id = frag_xml, frag_id
        xml_parts.append(frag_xml)
        step_meta["reactant_ids"].append(frag_id)
        all_frag_ids.append(frag_id)
        if sub.ref.label:
            lbl_xml, _ = _build_label_element(sub.ref.label, sub.cx, sub.bbox[3] + 14.0, ids)
            xml_parts.append(lbl_xml)
        top += heights[k]
    next_x = col_cx - col_w / 2.0 - inter_gap if is_rtl else col_cx + col_w / 2.0 + inter_gap
    return next_x, top, col_cx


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
    for step in steps:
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
        ))

    # --- Phase 2: Compute arrow lengths from content ---
    use_letter_conditions = bool(scheme.condition_key)

    for rs in resolved_steps:
        # Check if this step uses letter conditions
        is_letter = (use_letter_conditions
                     and _is_letter_condition(rs.below_text))
        rs._is_letter_cond = is_letter

        # Width of above-arrow content
        above_width = 0.0
        for af in rs.above_structures:
            above_width += _bbox_width(af.bbox) + inter_gap
        above_text_w = _condition_width(rs.above_text, scheme.rules)
        above_width = max(above_width, above_text_w)

        # Width of below-arrow content (skip if using letter label)
        below_width = 0.0
        if not is_letter:
            for bf in rs.below_structures:
                below_width += _bbox_width(bf.bbox) + inter_gap
            below_text_w = _condition_width(rs.below_text, scheme.rules)
            below_width = max(below_width, below_text_w)

        content_width = max(above_width, below_width)
        rs._arrow_len = _arrow_length(content_width, scheme.rules)

    # --- Phase 3: Position everything ---
    # For LTR: cursor_x = left edge of next element, moves right.
    # For RTL: cursor_x = right edge of next element, moves left.
    cursor_x = start_x

    xml_parts: List[str] = []
    all_frag_ids: List[int] = []
    step_metadata: List[Dict] = []  # for <scheme><step> elements

    # Track extra info for serpentine/multi-row callers
    _last_product_cx: float = start_x
    _last_product_bottom: float = arrow_y
    _first_substrate_cx: float = start_x
    _stack_bottom: float = arrow_y
    _yield_bottom: float = arrow_y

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
            cursor_x, column_bottom, column_cx = _place_stacked_substrates(
                rs.substrates[start_sub_idx:], cursor_x, arrow_y, inter_gap, is_rtl, ids,
                xml_parts, step_meta, all_frag_ids)
            _stack_bottom = max(_stack_bottom, column_bottom)
            if step_idx == 0 and start_sub_idx == 0:
                _first_substrate_cx = column_cx
        for i in range(len(rs.substrates) if stacked else start_sub_idx, len(rs.substrates)):
            sub = rs.substrates[i]
            if i:
                plus_x = cursor_x + inter_gap / 2 if is_rtl else cursor_x - inter_gap / 2
                plus_xml, _ = _build_text_element(['+'], plus_x, arrow_y + 3.5, ids)
                xml_parts.append(plus_xml)
            bbox = sub.bbox
            w = _bbox_width(bbox)
            # Shift to position
            if is_rtl:
                cx_target = cursor_x - w / 2.0
            else:
                cx_target = cursor_x + w / 2.0
            cy_target = arrow_y
            dx = cx_target - sub.cx
            dy = cy_target - sub.cy
            _shift_atoms(sub.atoms, dx, dy)
            sub.bbox = _fragment_bbox(sub.atoms)
            sub.cx, sub.cy = _bbox_center(sub.bbox)

            frag_xml, _, frag_id = _build_fragment(sub.atoms, sub.bonds, ids)
            sub.xml = frag_xml
            sub.frag_id = frag_id
            xml_parts.append(frag_xml)
            step_meta["reactant_ids"].append(frag_id)
            all_frag_ids.append(frag_id)

            # Track first substrate center
            if step_idx == 0 and i == 0:
                _first_substrate_cx = sub.cx

            # Compound label below structure
            if sub.ref.label:
                label_x = sub.cx
                label_y = sub.bbox[3] + 14.0  # below structure
                lbl_xml, lbl_id = _build_label_element(
                    sub.ref.label, label_x, label_y, ids,
                )
                xml_parts.append(lbl_xml)

            if is_rtl:
                cursor_x = sub.bbox[0] - inter_gap
            else:
                cursor_x = sub.bbox[2] + inter_gap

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

        # -- Above-arrow content --
        # Structures above arrow
        above_cursor_x = arrow_mid_x
        if rs.above_structures:
            total_above_w = sum(_bbox_width(af.bbox) for af in rs.above_structures)
            total_above_w += inter_gap * max(0, len(rs.above_structures) - 1)
            above_cursor_x = arrow_mid_x - total_above_w / 2.0

            # If there's text below above-arrow structures (e.g. "(1.2 eq)"),
            # push structures higher to make room for the text between
            # structure bottom and arrow.
            # Gap layout: struct -(4pt)- text -(2pt)- arrow
            above_text_height = 0.0
            if rs.above_text:
                n_abt = len(rs.above_text)
                # Visual text height + struct-to-text gap (4pt)
                above_text_height = (
                    _CAP_HEIGHT + max(0, n_abt - 1) * _LINE_ADVANCE + _DESCENT + 4.0
                )

            for af in rs.above_structures:
                af_w = _bbox_width(af.bbox)
                af_h = _bbox_height(af.bbox)
                label_height = 20.0 if af.ref.label else 0.0
                # Position above the arrow, with extra room for text below structure
                target_cx = above_cursor_x + af_w / 2.0
                if rs.above_text:
                    # text sits LAYOUT_BELOW_GAP above arrow; struct sits above text
                    target_cy = arrow_y - LAYOUT_BELOW_GAP - above_text_height - label_height - af_h / 2.0
                else:
                    # no text: struct sits LAYOUT_ABOVE_GAP above arrow
                    target_cy = arrow_y - LAYOUT_ABOVE_GAP - label_height - af_h / 2.0
                dx = target_cx - af.cx
                dy = target_cy - af.cy
                _shift_atoms(af.atoms, dx, dy)
                af.bbox = _fragment_bbox(af.atoms)
                af.cx, af.cy = _bbox_center(af.bbox)

                frag_xml, _, frag_id = _build_fragment(af.atoms, af.bonds, ids)
                af.xml = frag_xml
                af.frag_id = frag_id
                xml_parts.append(frag_xml)
                step_meta["above_ids"].append(frag_id)
                all_frag_ids.append(frag_id)

                # Label for above-arrow structure
                if af.ref.label:
                    lbl_xml, _ = _build_label_element(
                        af.ref.label, af.cx, af.bbox[3] + 14.0, ids,
                    )
                    xml_parts.append(lbl_xml)

                above_cursor_x += af_w + inter_gap

        # Above-arrow text (equiv text for above structures, or condition text)
        # p.y is the BASELINE of the first line.
        # Position so that the visual bottom (last baseline + descent) sits
        # LAYOUT_BELOW_GAP above the arrow (same gap as below-arrow content).
        if rs.above_text:
            text_y = above_arrow_baseline(arrow_y, len(rs.above_text))
            if rs.above_structures:
                # Text sits between above-arrow structures and the arrow.
                # Structures were already pushed higher to make room.
                pass  # text_y is already correct
            txt_xml, txt_id = _build_text_element(
                rs.above_text, arrow_mid_x, text_y, ids,
                use_formatting=True,
            )
            xml_parts.append(txt_xml)
            step_meta["above_ids"].append(txt_id)

        # -- Below-arrow content --
        # p.y is the BASELINE of the first line.
        # Visual top = p.y - _CAP_HEIGHT, so set p.y so that
        # (p.y - _CAP_HEIGHT) = arrow_y + LAYOUT_BELOW_GAP.
        below_y = below_arrow_baseline(arrow_y)

        # Below-arrow structures first
        if rs.below_structures:
            below_struct_y = arrow_y + LAYOUT_BELOW_GAP
            total_below_w = sum(_bbox_width(bf.bbox) for bf in rs.below_structures)
            total_below_w += inter_gap * max(0, len(rs.below_structures) - 1)
            below_cursor_x = arrow_mid_x - total_below_w / 2.0

            for bf in rs.below_structures:
                bf_w = _bbox_width(bf.bbox)
                bf_h = _bbox_height(bf.bbox)
                target_cx = below_cursor_x + bf_w / 2.0
                target_cy = below_struct_y + bf_h / 2.0 + 4.0
                dx = target_cx - bf.cx
                dy = target_cy - bf.cy
                _shift_atoms(bf.atoms, dx, dy)
                bf.bbox = _fragment_bbox(bf.atoms)
                bf.cx, bf.cy = _bbox_center(bf.bbox)

                frag_xml, _, frag_id = _build_fragment(bf.atoms, bf.bonds, ids)
                bf.xml = frag_xml
                bf.frag_id = frag_id
                xml_parts.append(frag_xml)
                step_meta["below_ids"].append(frag_id)
                all_frag_ids.append(frag_id)

                if bf.ref.label:
                    lbl_xml, _ = _build_label_element(
                        bf.ref.label, bf.cx, bf.bbox[3] + 14.0, ids,
                    )
                    xml_parts.append(lbl_xml)

                below_cursor_x += bf_w + inter_gap

            # Adjust text Y to be below the structures
            below_y = max(bf.bbox[3] for bf in rs.below_structures) + 14.0

        # Below-arrow text (or letter label for condition key mode)
        if rs.below_text:
            if rs._is_letter_cond:
                # Letter condition: render small italic label above arrow
                letter_text = rs.below_text[0].strip()
                lbl_xml, lbl_id = _build_letter_label(
                    letter_text, arrow_mid_x, arrow_y, ids,
                )
                xml_parts.append(lbl_xml)
                step_meta["above_ids"].append(lbl_id)
            else:
                txt_xml, txt_id = _build_text_element(
                    rs.below_text, arrow_mid_x, below_y, ids,
                )
                xml_parts.append(txt_xml)
                step_meta["below_ids"].append(txt_id)

        if is_rtl:
            cursor_x = arrow_head_x - frag_gap * 1.0
        else:
            cursor_x = arrow_head_x + frag_gap * 1.0

        # -- Products --
        product_yield = _yield_under_product(rs.descriptor, scheme.rules)
        for i, prod in enumerate(rs.products):
            if i:
                plus_x = cursor_x + inter_gap / 2 if is_rtl else cursor_x - inter_gap / 2
                plus_xml, _ = _build_text_element(['+'], plus_x, arrow_y + 3.5, ids)
                xml_parts.append(plus_xml)
            w = _product_slot_width(prod, product_yield if i == 0 else None)
            if is_rtl:
                cx_target = cursor_x - w / 2.0
            else:
                cx_target = cursor_x + w / 2.0
            cy_target = arrow_y
            dx = cx_target - prod.cx
            dy = cy_target - prod.cy
            _shift_atoms(prod.atoms, dx, dy)
            prod.bbox = _fragment_bbox(prod.atoms)
            prod.cx, prod.cy = _bbox_center(prod.bbox)

            frag_xml, _, frag_id = _build_fragment(prod.atoms, prod.bonds, ids)
            prod.xml = frag_xml
            prod.frag_id = frag_id
            xml_parts.append(frag_xml)
            step_meta["product_ids"].append(frag_id)
            all_frag_ids.append(frag_id)

            prod_bottom = prod.bbox[3]
            if prod.ref.label:
                lbl_xml, _ = _build_label_element(
                    prod.ref.label, prod.cx, prod.bbox[3] + 14.0, ids,
                )
                xml_parts.append(lbl_xml)
                prod_bottom = prod.bbox[3] + 14.0 + 6.0  # label baseline + descent
            if product_yield and i == 0:
                yield_xml, yield_bottom = _build_product_yield(product_yield, prod, ids)
                xml_parts.append(yield_xml)
                prod_bottom = yield_bottom + 4.0
                _yield_bottom = max(_yield_bottom, yield_bottom)

            # Track last product info for serpentine callers
            _last_product_cx = prod.cx
            _last_product_bottom = prod_bottom

            if is_rtl:
                cursor_x = prod.cx - w / 2.0 - inter_gap
            else:
                cursor_x = prod.cx + w / 2.0 + inter_gap

        step_metadata.append(step_meta)

    # --- Phase 4: Build <scheme> with <step> elements ---
    xml_parts.append(_scheme_xml(step_metadata, ids))

    # --- Phase 5: Run arrows ---
    # Compute lowest_y from row content (always needed for return value)
    lowest_y = arrow_y + 60.0  # baseline estimate
    for rs in resolved_steps:
        if rs.below_text:
            n_blt = len(rs.below_text)
            # below_y baseline + distance to visual bottom + margin
            below_vis_bottom = (
                arrow_y + LAYOUT_BELOW_GAP + _CAP_HEIGHT  # first baseline
                + max(0, n_blt - 1) * _LINE_ADVANCE + _DESCENT  # to visual bottom
                + 4.0  # margin
            )
            lowest_y = max(lowest_y, below_vis_bottom)
        for bf in rs.below_structures:
            lowest_y = max(lowest_y, bf.bbox[3] + 20.0)
    lowest_y = max(lowest_y, _stack_bottom + 4.0, _yield_bottom + 4.0)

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
        "last_product_id": (step_metadata[-1]["product_ids"] or [None])[-1] if step_metadata else None,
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
    pick : "last" (default) = last step's last product;
           "first" = first step's first product (for divergent).
    straighten : as in ``LayoutRules``.

    Returns an RDKit Mol with 2D conformer, or None.
    """
    try:
        from rdkit import Chem
    except ImportError:
        return None

    pid: Optional[str] = None
    if pick == "first":
        if steps and steps[0].products:
            pid = steps[0].products[0]
    else:
        if steps and steps[-1].products:
            pid = steps[-1].products[-1]

    if pid is None:
        return None

    product_smiles: Optional[str] = None
    ref = structures.get(pid)
    if ref and ref.smiles:
        product_smiles = ref.smiles
    elif source_data:
        sp = source_data.get(pid) or source_data.get(pid.lower())
        if sp:
            product_smiles = sp.get("smiles")

    if not product_smiles:
        return None

    mol = Chem.MolFromSmiles(product_smiles)
    if mol is None:
        return None

    _compute_coords(mol, straighten)
    _declash(mol, straighten)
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
        # linear / sequential — last step's last product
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


def _ray_box_exit_t(
    px: float,
    py: float,
    dx: float,
    dy: float,
    box: Tuple[float, float, float, float],
    pad: float,
) -> float:
    """Return smallest positive t in (0, 1) where P(t) = (px + t*dx, py + t*dy) exits padded *box*."""
    bx0, by0, bx1, by1 = box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad
    tx = ((bx1 - px) / dx if dx > 0 else (bx0 - px) / dx) if abs(dx) > 1e-6 else float("inf")
    ty = ((by1 - py) / dy if dy > 0 else (by0 - py) / dy) if abs(dy) > 1e-6 else float("inf")
    t = min(tx, ty)
    if not math.isfinite(t):
        return 0.25
    return max(0.08, min(0.45, t))


def _text_box_at(lines: List[str], x: float, y: float) -> Tuple[float, float, float, float]:
    max_chars = max((len(ln) for ln in lines), default=1)
    w = max_chars * _CHAR_WIDTH
    top = y - _CAP_HEIGHT
    bottom = y + max(0, len(lines) - 1) * _LINE_ADVANCE + _DESCENT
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
        block_h = max(0, len(lines) - 1) * _LINE_ADVANCE + _CAP_HEIGHT + _DESCENT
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
    """
    Layout a closed catalytic cycle around a circle centered at (280.0, 240.0)
    with radius R = max(90.0, n_steps * 32.0), chord reaction arrows between
    consecutive intermediates, and radial condition labels outside/inside each arrow.
    """
    from .route_graph import cycle_order

    if not scheme.steps:
        return "", 240.0

    try:
        order = cycle_order(scheme.steps)
        steps = [scheme.steps[i] for i in order]
    except Exception:
        steps = list(scheme.steps)

    n_steps = len(steps)
    cx, cy = 280.0, 240.0
    gap_scale = max(float(getattr(scheme, "gap_scale", 1.0) or 1.0), 0.5)
    radius = max(90.0, n_steps * 32.0) * gap_scale

    # Prepare one intermediate fragment per step around the ring
    inter_frags: List[_ResolvedFragment] = []
    for k, step in enumerate(steps):
        sub_id = step.substrates[0] if step.substrates else None
        if not sub_id or sub_id not in scheme.structures:
            raise ValueError(f"Catalytic cycle step {k + 1} has no valid substrate structure.")
        frag = _resolve_structure(
            scheme.structures[sub_id],
            center_x=cx,
            center_y=cy,
            source_data=source_data,
            reference_mol=reference_mol, straighten=scheme.rules.straighten,
        )
        if frag is None:
            raise ValueError(f"Could not prepare structure '{sub_id}' in catalytic cycle.")
        inter_frags.append(frag)

    pad = 8.0 * gap_scale
    min_arrow_len = 28.0

    # Ensure radius is large enough that structures do not overlap and chord arrows fit cleanly
    for _ in range(12):
        angles = [-math.pi / 2.0 + 2.0 * math.pi * k / n_steps for k in range(n_steps)]
        centers = [(cx + radius * math.cos(a), cy + radius * math.sin(a)) for a in angles]
        boxes: List[Tuple[float, float, float, float]] = []
        for (ix, iy), frag in zip(centers, inter_frags):
            hw = _bbox_width(frag.bbox) / 2.0
            hh = _bbox_height(frag.bbox) / 2.0
            lbl_extra = (14.0 + _DESCENT) if frag.ref.label else 0.0
            boxes.append((ix - hw, iy - hh, ix + hw, iy + hh + lbl_extra))

        any_struct_overlap = any(
            _boxes_overlap(
                (boxes[i][0] - pad, boxes[i][1] - pad, boxes[i][2] + pad, boxes[i][3] + pad),
                (boxes[j][0] - pad, boxes[j][1] - pad, boxes[j][2] + pad, boxes[j][3] + pad),
            )
            for i in range(n_steps)
            for j in range(i + 1, n_steps)
        )
        arrows_ok = True
        for k in range(n_steps):
            nk = (k + 1) % n_steps
            x0, y0 = centers[k]
            x1, y1 = centers[nk]
            dx, dy = x1 - x0, y1 - y0
            chord = math.hypot(dx, dy)
            t0 = _ray_box_exit_t(x0, y0, dx, dy, boxes[k], pad)
            t1 = 1.0 - _ray_box_exit_t(x1, y1, -dx, -dy, boxes[nk], pad)
            if chord * (t1 - t0) < min_arrow_len:
                arrows_ok = False
                break
        if not any_struct_overlap and arrows_ok:
            break
        radius += 8.0

    xml_parts: List[str] = []
    placed_boxes: List[Tuple[float, float, float, float]] = []
    frag_ids: List[int] = []
    final_boxes: List[Tuple[float, float, float, float]] = []
    angles = [-math.pi / 2.0 + 2.0 * math.pi * k / n_steps for k in range(n_steps)]
    centers = [(cx + radius * math.cos(a), cy + radius * math.sin(a)) for a in angles]
    lowest_y = cy + radius

    # 1. Place intermediate structures around the ring
    for k, ((ix, iy), frag) in enumerate(zip(centers, inter_frags)):
        _shift_atoms(frag.atoms, ix - frag.cx, iy - frag.cy)
        frag.bbox = _fragment_bbox(frag.atoms)
        frag.cx, frag.cy = _bbox_center(frag.bbox)
        frag_xml, _, fid = _build_fragment(frag.atoms, frag.bonds, ids)
        xml_parts.append(frag_xml)
        frag_ids.append(fid)

        box_y2 = frag.bbox[3]
        if frag.ref.label:
            lbl_y = frag.bbox[3] + 14.0
            lbl_xml, _ = _build_label_element(frag.ref.label, frag.cx, lbl_y, ids)
            xml_parts.append(lbl_xml)
            box_y2 = lbl_y + _DESCENT

        fbox = (frag.bbox[0] - 2.0, frag.bbox[1] - 2.0, frag.bbox[2] + 2.0, box_y2 + 2.0)
        final_boxes.append(fbox)
        placed_boxes.append(fbox)
        lowest_y = max(lowest_y, box_y2)

    # 2. Place chord reaction arrows between consecutive intermediates
    arrow_records: List[Tuple[float, float, float, float, int]] = []
    for k, step in enumerate(steps):
        nk = (k + 1) % n_steps
        x0, y0 = centers[k]
        x1, y1 = centers[nk]
        dx, dy = x1 - x0, y1 - y0
        t0 = _ray_box_exit_t(x0, y0, dx, dy, final_boxes[k], pad)
        t1 = 1.0 - _ray_box_exit_t(x1, y1, -dx, -dy, final_boxes[nk], pad)
        if t1 <= t0 + 0.14:
            mid_t = (t0 + t1) / 2.0
            t0 = max(0.12, mid_t - 0.08)
            t1 = min(0.88, mid_t + 0.08)
        tx = x0 + dx * t0
        ty = y0 + dy * t0
        hx = x0 + dx * t1
        hy = y0 + dy * t1
        arrow_xml, arrow_id = _build_arrow(
            tx,
            ty,
            hx,
            hy,
            ids,
            dashed=(step.arrow_style == "dashed"),
            nogo=(step.arrow_style == "failed"),
            kind=_arrow_kind(step.arrow_style),
        )
        xml_parts.append(arrow_xml)
        arrow_records.append((tx, ty, hx, hy, arrow_id))
        abox = (min(tx, hx) - 1.5, min(ty, hy) - 3.0, max(tx, hx) + 1.5, max(ty, hy) + 3.0)
        placed_boxes.append(abox)
        lowest_y = max(lowest_y, abox[3])

    # 3. Place above / below condition labels radially outside / inside each arrow
    step_metadata: List[Dict[str, Any]] = []
    for k, step in enumerate(steps):
        nk = (k + 1) % n_steps
        tx, ty, hx, hy, arrow_id = arrow_records[k]
        mx, my = (tx + hx) / 2.0, (ty + hy) / 2.0
        rx, ry = mx - cx, my - cy
        r_norm = math.hypot(rx, ry)
        if r_norm > 1e-6:
            rx, ry = rx / r_norm, ry / r_norm
        else:
            dx, dy = hx - tx, hy - ty
            c_len = math.hypot(dx, dy) or 1.0
            rx, ry = dy / c_len, -dx / c_len

        above_lines: List[str] = []
        if step.above_arrow and step.above_arrow.text:
            for raw in step.above_arrow.text:
                above_lines.append(normalize_condition_text(raw))

        below_lines: List[str] = []
        if step.below_arrow and step.below_arrow.text:
            for raw in step.below_arrow.text:
                below_lines.append(normalize_condition_text(raw))
        if step.yield_:
            y_str = f"({step.yield_})" if not step.yield_.startswith("(") else step.yield_
            below_lines.append(y_str)

        above_ids: List[int] = []
        below_ids: List[int] = []

        if above_lines:
            placed = _place_radial_text(above_lines, mx, my, rx, ry, placed_boxes)
            if placed is not None:
                px_t, py_t, tbox = placed
                placed_boxes.append((tbox[0] - 2.0, tbox[1] - 2.0, tbox[2] + 2.0, tbox[3] + 2.0))
                txt_xml, txt_id = _build_text_element(
                    above_lines, px_t, py_t, ids, use_formatting=True
                )
                xml_parts.append(txt_xml)
                above_ids.append(txt_id)
                lowest_y = max(lowest_y, tbox[3])

        if below_lines:
            # Try radially inside first; fall back to radially outside if interior is tight
            placed = _place_radial_text(
                below_lines, mx, my, -rx, -ry, placed_boxes, max_dist=radius * 0.58
            )
            if placed is None:
                placed = _place_radial_text(below_lines, mx, my, rx, ry, placed_boxes)
            if placed is not None:
                px_t, py_t, tbox = placed
                placed_boxes.append((tbox[0] - 2.0, tbox[1] - 2.0, tbox[2] + 2.0, tbox[3] + 2.0))
                txt_xml, txt_id = _build_text_element(
                    below_lines, px_t, py_t, ids, use_formatting=True
                )
                xml_parts.append(txt_xml)
                below_ids.append(txt_id)
                lowest_y = max(lowest_y, tbox[3])

        step_metadata.append({
            "reactant_ids": [frag_ids[k]],
            "product_ids": [frag_ids[nk]],
            "arrow_id": arrow_id,
            "above_ids": above_ids,
            "below_ids": below_ids,
        })

    # 4. Build <scheme> with <step> elements
    scheme_id = ids.next()
    scheme_parts = [f'<scheme id="{scheme_id}">']
    for meta in step_metadata:
        step_id = ids.next()
        attrs = [
            f'id="{step_id}"',
            f'ReactionStepReactants="{" ".join(str(x) for x in meta["reactant_ids"])}"',
            f'ReactionStepProducts="{" ".join(str(x) for x in meta["product_ids"])}"',
            f'ReactionStepArrows="{meta["arrow_id"]}"',
        ]
        if meta["above_ids"]:
            attrs.append(
                f'ReactionStepObjectsAboveArrow="{" ".join(str(x) for x in meta["above_ids"])}"'
            )
        if meta["below_ids"]:
            attrs.append(
                f'ReactionStepObjectsBelowArrow="{" ".join(str(x) for x in meta["below_ids"])}"'
            )
        scheme_parts.append(f'<step {" ".join(attrs)}/>')
    scheme_parts.append("</scheme>")
    xml_parts.append("\n".join(scheme_parts))

    return "\n".join(xml_parts), lowest_y


# One renderer per layout name; ``schema.VALID_LAYOUTS`` lists the same names.
LAYOUT_RENDERERS = {
    "linear": _layout_linear,
    "sequential": _layout_sequential,
    "divergent": _layout_divergent,
    "stacked-rows": _layout_stacked_rows,
    "convergent": _layout_convergent,
    "catalytic-cycle": _layout_catalytic_cycle,
}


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

    # Condition key block below the scheme
    if scheme.condition_key:
        key_y = lowest_y + 20.0
        key_xml, _ = _build_condition_key(
            {k: normalize_condition_text(v) for k, v in scheme.condition_key.items()},
            80.0, key_y, ids,
        )
        inner_xml += "\n" + key_xml

    return _wrap_document(inner_xml, ids)


PAGE_MARGIN = 36.0  # pt of white space kept to the right of and below the content

_POINT_ATTRS_RE = re.compile(r'\b(?:p|Head3D|Tail3D)="(-?[\d.]+) (-?[\d.]+)')
_BOX_ATTR_RE = re.compile(r'\bBoundingBox="(-?[\d.]+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+)"')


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
