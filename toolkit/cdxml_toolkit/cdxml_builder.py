#!/usr/bin/env python3
"""
cdxml_builder.py — Build valid ChemDraw 16 CDXML from structured atom/bond data.

Produces CDXML that opens correctly in ChemDraw 16 using ACS Document 1996 style:
  BondLength=14.40, ChainAngle=120, Arial 10 pt captions / 9 pt labels.

Modes
-----
Single molecule
    python cdxml_builder.py --input molecule.json --output molecule.cdxml

Reaction scheme
    python cdxml_builder.py --input reaction.json --mode reaction --output scheme.cdxml

Input JSON — single molecule
    {
      "atoms": [
        {"index": 1, "symbol": "C", "x": 150.0, "y": 300.0},
        {"index": 2, "symbol": "N", "x": 164.4, "y": 308.2, "num_hydrogens": 0},
        ...
      ],
      "bonds": [
        {"index": 1, "order": 1, "atom1": 1, "atom2": 2},
        {"index": 2, "order": 2, "atom1": 2, "atom2": 3},
        ...
      ]
    }

Input JSON — reaction
    {
      "reactants": [ <molecule>, ... ],
      "products":  [ <molecule>, ... ],
      "conditions": {
        "above": ["Pd2dba3 (5 mol%)", "BINAP (10 mol%)"],
        "below": ["Cs2CO3 (2 eq.)", "dioxane", "100 °C, 24 h"]
      }
    }

Coordinates must already be in CDXML points (run coord_normalizer.py first).

Atom dict keys
    index        int    atom number (1-based, must be unique)
    symbol       str    element symbol ("C", "N", "Br", …)
    x, y         float  position in CDXML points
    num_hydrogens int   explicit H count (omit or None for C to get implicit)
    cfg          int    stereo flag (1=wedge up, 6=wedge down, 4=either)
    charge       int    formal charge (0 = omit)
    show_symbol  bool   write the C of a carbon that would be a bare corner

Bond dict keys
    index        int    bond number (1-based, must be unique)
    order        int    1=single, 2=double, 3=triple, 4=aromatic
    atom1, atom2 int    atom indices
    cfg          int    stereo: 1=up, 4=either, 6=down (wedge/dash)
    double_pos   str    "Right" | "Left" (for double bonds in rings)
"""

import argparse
import json
import math
import sys
from copy import deepcopy
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape, quoteattr


# ---------------------------------------------------------------------------
# Constants — ACS Document 1996 (from shared constants.py)
# ---------------------------------------------------------------------------

from .constants import (
    ACS_BOND_LENGTH_STR as ACS_BOND_LENGTH,
    ACS_LABEL_FONT, ACS_LABEL_SIZE, ACS_LABEL_FACE,
)
# Arrows, condition text and the page come from render.renderer, imported
# where they are used (the renderer imports this module).
from .depiction_geometry import SMALL_RING
from .cdxml_utils import atom_label, back_to_front, declare_crossing_bonds, electron_marks, electron_symbols, incident_vectors, literal_label_display

# Element numbers for all 118 IUPAC elements
ELEMENT_NUMBERS: Dict[str, int] = {
    "H": 1, "He": 2, "Li": 3, "Be": 4, "B": 5, "C": 6, "N": 7, "O": 8, "F": 9, "Ne": 10,
    "Na": 11, "Mg": 12, "Al": 13, "Si": 14, "P": 15, "S": 16, "Cl": 17, "Ar": 18,
    "K": 19, "Ca": 20, "Sc": 21, "Ti": 22, "V": 23, "Cr": 24, "Mn": 25, "Fe": 26,
    "Co": 27, "Ni": 28, "Cu": 29, "Zn": 30, "Ga": 31, "Ge": 32, "As": 33, "Se": 34,
    "Br": 35, "Kr": 36, "Rb": 37, "Sr": 38, "Y": 39, "Zr": 40, "Nb": 41, "Mo": 42,
    "Tc": 43, "Ru": 44, "Rh": 45, "Pd": 46, "Ag": 47, "Cd": 48, "In": 49, "Sn": 50,
    "Sb": 51, "Te": 52, "I": 53, "Xe": 54, "Cs": 55, "Ba": 56, "La": 57, "Ce": 58,
    "Pr": 59, "Nd": 60, "Pm": 61, "Sm": 62, "Eu": 63, "Gd": 64, "Tb": 65, "Dy": 66,
    "Ho": 67, "Er": 68, "Tm": 69, "Yb": 70, "Lu": 71, "Hf": 72, "Ta": 73, "W": 74,
    "Re": 75, "Os": 76, "Ir": 77, "Pt": 78, "Au": 79, "Hg": 80, "Tl": 81, "Pb": 82,
    "Bi": 83, "Po": 84, "At": 85, "Rn": 86, "Fr": 87, "Ra": 88, "Ac": 89, "Th": 90,
    "Pa": 91, "U": 92, "Np": 93, "Pu": 94, "Am": 95, "Cm": 96, "Bk": 97, "Cf": 98,
    "Es": 99, "Fm": 100, "Md": 101, "No": 102, "Lr": 103, "Rf": 104, "Db": 105,
    "Sg": 106, "Bh": 107, "Hs": 108, "Mt": 109, "Ds": 110, "Rg": 111, "Cn": 112,
    "Nh": 113, "Fl": 114, "Mc": 115, "Lv": 116, "Ts": 117, "Og": 118,
}
try:
    from rdkit import Chem as _Chem
    _pt = _Chem.GetPeriodicTable()
    for _z in range(1, 119):
        _sym = _pt.GetElementSymbol(_z)
        if _sym:
            ELEMENT_NUMBERS[_sym] = _z
except Exception:
    pass

_ELEMENT_NUMBERS = ELEMENT_NUMBERS


def element_number(symbol: str) -> int:
    """Atomic number for *symbol*; 0 only when the symbol is not an element."""
    if symbol in ELEMENT_NUMBERS:
        return ELEMENT_NUMBERS[symbol]
    try:
        from rdkit import Chem
        return Chem.GetPeriodicTable().GetAtomicNumber(symbol)
    except Exception:
        return 0


# Two-character element symbols (need special handling in label alignment)
WIDE_SYMBOLS = {"Br", "Cl", "Si", "Se", "Cs"}

# Bond order -> CDXML Order attribute (1 is default so we can omit it)
BOND_ORDER_ATTR: Dict[Any, Optional[str]] = {
    1: None,   # single -- omit Order attribute
    2: "2",
    3: "3",
    4: "1.5",  # aromatic rendered as 1.5 in ChemDraw
    9: "dative",
    "1": None,
    "2": "2",
    "3": "3",
    "1.5": "1.5",
    "dative": "dative",
    "DATIVE": "dative",
    "DATIVER": "dative",
    "DATIVEL": "dative",
    "DATIVEONE": "dative",
}

# Stereo bond config → ChemDraw BS / Display attribute
BOND_STEREO_ATTR: Dict[int, str] = {
    1: "WedgeBegin",   # solid wedge up
    4: "Wavy",   # unspecified configuration must not become a solid wedge
    6: "WedgedHashBegin",  # dashed wedge
}


# ---------------------------------------------------------------------------
# ID counter
# ---------------------------------------------------------------------------

class _IDGen:
    """Simple incrementing integer ID generator."""
    def __init__(self, start: int = 1000):
        self._n = start

    def next(self) -> int:
        v = self._n
        self._n += 1
        return v


# ---------------------------------------------------------------------------
# Label position helper
# ---------------------------------------------------------------------------

def _label_offset(symbol: str) -> Tuple[float, float]:
    """
    Return (dx, dy) offset from atom position to the top-left of the <t> label.
    Approximates ChemDraw's own offsets (3.25 pt horizontal, 3.5 pt vertical).
    """
    # ChemDraw positions labels slightly to the left and above the atom centre.
    # Wide symbols shift further left.
    char_w = 7.0 if symbol in WIDE_SYMBOLS else 3.5
    return -char_w + 0.75, -7.5   # dx, dy from atom p to label top-left


def _label_bbox(x: float, y: float, symbol: str) -> str:
    """Return BoundingBox string for a heteroatom label."""
    char_w = 7.0 if symbol in WIDE_SYMBOLS else 6.0
    # p is the bottom of the label in ChemDraw convention
    lx = x - char_w / 2.0
    ty = y - 7.52   # top
    by = y          # bottom ≈ atom y
    rx = lx + char_w
    return f"{lx:.2f} {ty:.2f} {rx:.2f} {by:.2f}"


# ---------------------------------------------------------------------------
# Inner fragment builder for abbreviation nodes
# ---------------------------------------------------------------------------

def _build_abbrev_inner_fragment(
    label_smiles: str,
    anchor_x: float,
    anchor_y: float,
    ids: _IDGen,
    attachment_orders: tuple = (1,),
    attachment_vector: tuple = (-1, 0),
) -> str:
    """Build inner ``<fragment>`` XML for a ``NodeType="Fragment"`` abbreviation.

    Generates 2D coords from *label_smiles*, normalises to ACS bond length,
    positions the first attachment atom at (*anchor_x*, *anchor_y*), and writes
    external connection points in port order. A single bond can use the first
    real atom as an implicit port. Multi-port groups use [*:1], [*:2], etc.
    """
    from rdkit import Chem

    mol = Chem.MolFromSmiles(label_smiles)
    if mol is None or not mol.GetNumAtoms():
        raise ValueError(f"Invalid abbreviation expansion {label_smiles!r}")
    dummies = [atom for atom in mol.GetAtoms() if atom.GetAtomicNum() == 0]
    if dummies:
        if len(dummies) != len(attachment_orders) or any(a.GetDegree() != 1 for a in dummies):
            raise ValueError("Each attachment bond needs a terminal wildcard in the abbreviation")
        if len(dummies) > 1:
            dummies.sort(key=lambda a: a.GetAtomMapNum())
            if [a.GetAtomMapNum() for a in dummies] != list(range(1, len(dummies) + 1)):
                raise ValueError("Number abbreviation attachment points [*:1], [*:2], ...")
        for dummy, order in zip(dummies, attachment_orders):
            if dummy.GetBonds()[0].GetBondTypeAsDouble() != order:
                raise ValueError("Outer and inner abbreviation attachment bond orders must agree")
        dummy_indices = [a.GetIdx() for a in dummies]
        head_idx = dummies[0].GetNeighbors()[0].GetIdx()
    else:
        if attachment_orders != (1,):
            raise ValueError("Use one terminal wildcard per attachment, or draw the expanded group")
        # The first atom supplies the attachment by replacing one H or an open valence.
        mol = Chem.RWMol(mol)
        head_idx = 0
        head = mol.GetAtomWithIdx(head_idx)
        if head.GetNumRadicalElectrons():
            head.SetNumRadicalElectrons(head.GetNumRadicalElectrons() - 1)
        elif not head.GetNumImplicitHs() and head.GetNumExplicitHs():
            head.SetNumExplicitHs(head.GetNumExplicitHs() - 1)
        dummy_idx = mol.AddAtom(Chem.Atom(0))
        mol.AddBond(head_idx, dummy_idx, Chem.BondType.SINGLE)
        Chem.SanitizeMol(mol)
        dummy_indices = [dummy_idx]

    atoms, bonds = mol_to_atom_bond_dicts(mol)
    head, dummy = atoms[head_idx], atoms[dummy_indices[0]]
    hx, hy = head["x"], head["y"]
    dx, dy = dummy["x"] - hx, dummy["y"] - hy
    length = math.hypot(dx, dy)
    # Rotate, never reflect: the first port points towards its actual outer neighbour.
    vx, vy = attachment_vector
    norm = length * math.hypot(vx, vy)
    cos_angle, sin_angle = ((dx * vx + dy * vy) / norm, (dx * vy - dy * vx) / norm) if norm else (1, 0)
    for atom in atoms:
        dx, dy = atom["x"] - hx, atom["y"] - hy
        atom["x"] = anchor_x + cos_angle * dx - sin_angle * dy
        atom["y"] = anchor_y + sin_angle * dx + cos_angle * dy
    ports = {atoms[idx]["index"]: i for i, idx in enumerate(dummy_indices, 1)}
    # Some readers use the order of the external nodes as their implicit port order.
    atoms.sort(key=lambda a: ports.get(a["index"], 0))
    xml, _, _ = _build_fragment(atoms, bonds, ids, external_ports=ports)
    return xml


# ---------------------------------------------------------------------------
# Fragment (molecule) builder
# ---------------------------------------------------------------------------

def _build_fragment(
    atoms: List[Dict],
    bonds: List[Dict],
    ids: _IDGen,
    atom_id_map: Optional[Dict[int, int]] = None,  # out-param: atom index → xml id
    *,
    external_ports: Optional[Dict[int, int]] = None,
) -> Tuple[str, Dict[int, int], int]:
    """
    Build a <fragment> XML string.

    Supports three atom types via optional dict keys:

    * **Normal atoms** — standard CDXML atoms (carbon or heteroatom with label).
    * **Abbreviation atoms** (``is_abbreviation=True``) — rendered as
      ``NodeType="Fragment"`` with an inner ``<fragment>`` and a text label.
      Use ``abbrev_smiles`` for the expansion. For a bridging group, its [*:1],
      [*:2], … ports attach to outer neighbour atom indices in ``abbrev_attachments`` order.
    * **Generic group atoms** (``is_generic=True``) — rendered as
      ``NodeType="GenericNickname"`` (or other *node_type*) with a text label.
      Requires ``generic_label``.

    Returns (xml_string, atom_id_map, fragment_xml_id).
    atom_id_map maps caller's atom index → the XML element id used.
    """
    if atom_id_map is None:
        atom_id_map = {}

    frag_id = ids.next()

    # Compute bounding box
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

    vectors = incident_vectors(atoms, bonds)
    symbols: List[str] = []
    # Port order refers to outer bond IDs, so reserve the IDs of these bonds before
    # writing the group nodes. Unmapped terminal groups need no BondOrdering.
    incident = {}
    reserved_ids = {}
    groups = {a["index"] for a in atoms if a.get("is_abbreviation")}
    mapped = {a["index"] for a in atoms if a.get("abbrev_attachments") is not None}
    for i, b in enumerate(bonds):
        a1, a2 = b["atom1"], b["atom2"]
        if a1 in mapped or a2 in mapped:
            reserved_ids[i] = ids.next()
        for a, other in ((a1, a2), (a2, a1)):
            if a in groups:
                incident.setdefault(a, {})[other] = (i, b.get("order", 1))
    # Atoms
    for a in atoms:
        atom_xml_id = ids.next()
        atom_id_map[a["index"]] = atom_xml_id

        ax, ay = a["x"], a["y"]
        z = ids.next()

        if external_ports and a["index"] in external_ports:
            lines.append(f'<n id="{atom_xml_id}" NodeType="ExternalConnectionPoint" '
                         f'p="{ax:.2f} {ay:.2f}" Z="{z}" ExternalConnectionNum="{external_ports[a["index"]]}"/>')
            continue

        # ---- Abbreviation group (NodeType="Fragment") ----
        if a.get("is_abbreviation"):
            label = a.get("abbrev_label", "?")
            label_smiles = a.get("abbrev_smiles")
            attachments = a.get("abbrev_attachments")
            ordering = ""
            outer = incident.get(a["index"], {})
            ordered = list(outer) if attachments is None else attachments
            if attachments is not None:
                if (not label_smiles or not attachments or len(attachments) != len(vectors[a["index"]])
                        or set(attachments) != set(outer)):
                    raise ValueError("abbrev_attachments must list every neighbour once for a defined expansion")
                ordering = ' BondOrdering="' + " ".join(str(reserved_ids[outer[k][0]]) for k in ordered) + '"'
            elif label_smiles and len(vectors[a["index"]]) != 1:
                raise ValueError(f"Abbreviation {label!r} needs a numbered wildcard for each attachment "
                                 "and abbrev_attachments, or draw the expanded atoms and bonds")

            lines.append(
                f'<n id="{atom_xml_id}" NodeType="Fragment" '
                f'p="{ax:.2f} {ay:.2f}" Z="{z}" AS="N"{ordering}>'
            )

            # Inner fragment from SMILES (optional — ChemDraw needs it)
            if label_smiles:
                attachment_orders = tuple(float(outer[k][1]) for k in ordered)
                first_vector = vectors[a["index"]][list(outer).index(ordered[0])]
                lines.append(_build_abbrev_inner_fragment(label_smiles, ax, ay, ids,
                                                          attachment_orders, first_vector))

            # Label text
            lx = ax - 3.25
            ly = ay + 3.52
            # Estimate bbox based on label length
            label_w = max(len(label) * 5.5, 6.0)
            lbx1 = ax - label_w / 2.0
            lby1 = ay - 7.52
            lbx2 = ax + label_w / 2.0
            lby2 = ay
            tid = ids.next()
            lines.append(
                f'<t id="{tid}" p="{lx:.2f} {ly:.2f}" '
                f'BoundingBox="{lbx1:.2f} {lby1:.2f} {lbx2:.2f} {lby2:.2f}" '
                f'LabelJustification="Left">'
            )
            lines.append(
                f'<s font="{ACS_LABEL_FONT}" size="{ACS_LABEL_SIZE}" '
                f'color="0" face="{ACS_LABEL_FACE}">'
                f'{xml_escape(label)}</s>'
            )
            lines.append('</t>')
            lines.append('</n>')
            continue

        # ---- Generic variable group (R, X, Ar, R1, …) ----
        if a.get("is_generic"):
            label = a.get("generic_label", "R")
            node_type = a.get("node_type", "GenericNickname")

            display = literal_label_display(vectors[a["index"]])
            attrs = [
                f'id="{atom_xml_id}"',
                f'NodeType="{node_type}"',
                f'p="{ax:.2f} {ay:.2f}"',
                f'Z="{z}"',
                f'AS="N"',
                f'LabelDisplay="{display}"',
            ]
            if node_type == "GenericNickname":
                attrs.append(f'GenericNickname={quoteattr(label)}')

            lines.append(f'<n {" ".join(attrs)}>')

            lx = ax - 3.25
            ly = ay + 3.52
            label_w = max(len(label) * 5.5, 6.0)
            lbx1 = ax - label_w / 2.0
            lby1 = ay - 7.52
            lbx2 = ax + label_w / 2.0
            lby2 = ay
            tid = ids.next()
            lines.append(
                f'<t id="{tid}" p="{lx:.2f} {ly:.2f}" '
                f'BoundingBox="{lbx1:.2f} {lby1:.2f} {lbx2:.2f} {lby2:.2f}" '
                f'LabelJustification="{display}" LabelAlignment="{display}">'
            )
            lines.append(
                f'<s font="{ACS_LABEL_FONT}" size="{ACS_LABEL_SIZE}" '
                f'color="0" face="{ACS_LABEL_FACE}">'
                f'{xml_escape(label)}</s>'
            )
            lines.append('</t>')
            lines.append('</n>')
            continue

        # ---- Normal atom ----
        sym = a.get("symbol", "C")

        # Base attributes
        attrs = [f'id="{atom_xml_id}"', f'p="{ax:.2f} {ay:.2f}"', f'Z="{z}"']

        is_carbon = (sym == "C")
        shown = a.get("isotope") or a.get("show_symbol")

        # Charge & Radical
        charge = a.get("charge", 0)
        rad_attr_val, unpaired = drawn_radical(a)

        if not is_carbon or shown:
            el_num = element_number(sym)
            if el_num:
                attrs.append(f'Element="{el_num}"')
            nh = a.get("num_hydrogens", 0)
            attrs.append(f'NumHydrogens="{nh}"')
            attrs.append('NeedsClean="yes"')
            attrs.append('AS="N"')
        elif (charge or rad_attr_val) and "num_hydrogens" in a:
            attrs.append(f'NumHydrogens="{a["num_hydrogens"]}"')

        if charge:
            attrs.append(f'Charge="{charge}"')
        if rad_attr_val:
            attrs.append(f'Radical="{rad_attr_val}"')
        if a.get('isotope'):
            attrs.append(f'Isotope="{a["isotope"]}"')
        if a.get('enhanced_stereo_type'):
            attrs.append(f'EnhancedStereoType="{a["enhanced_stereo_type"]}"')
            attrs.append(f'EnhancedStereoGroupNum="{a["enhanced_stereo_group"]}"')

        # Stereo cfg (atom)
        cfg = a.get("cfg", 0)
        if cfg:
            attrs.append(f'Stereo="{cfg}"')

        nh = a.get("num_hydrogens", 0)
        if rad_attr_val and not external_ports:
            symbols += electron_symbols(atom_xml_id, electron_marks(
                ax, ay, vectors[a["index"]], rad_attr_val, unpaired, sym, nh, charge), ids.next)
        if external_ports or (is_carbon and not charge and not shown and not rad_attr_val):
            # The expanded fragment derives labels from its atom properties.
            lines.append(f'<n {" ".join(attrs)}/>')
        else:
            # Heteroatom: needs <t> child label
            # Label position: offset from atom centre
            lx = ax - 3.25
            ly = ay + 3.52
            bbox = _label_bbox(ax, ay, sym)

            label, display = atom_label(sym, nh, a.get("isotope", 0), charge, vectors[a["index"]])
            if display != "Auto":
                attrs.append(f'LabelDisplay="{display}"')
            lines.append(f'<n {" ".join(attrs)}>')
            lines.append(
                f'<t p="{lx:.2f} {ly:.2f}" BoundingBox="{bbox}" LabelJustification="{display}">'
            )
            lines.append(label)
            lines.append("</t>")
            lines.append("</n>")

    # Bonds
    written: Dict[Any, Tuple[int, int]] = {}
    for i in back_to_front(bonds):
        b = bonds[i]
        bond_xml_id = reserved_ids[i] if i in reserved_ids else ids.next()
        z = ids.next()
        a1_xml = atom_id_map.get(b["atom1"], 0)
        a2_xml = atom_id_map.get(b["atom2"], 0)
        order = b.get("order", 1)
        cfg = b.get("cfg", 0)

        order_str_upper = str(order).upper()
        if order_str_upper.endswith("DATIVEL"):
            a1_xml, a2_xml = a2_xml, a1_xml
            order_attr: Optional[str] = "dative"
        elif b.get("dative") or "DATIVE" in order_str_upper:
            order_attr = "dative"
        else:
            order_attr = BOND_ORDER_ATTR.get(order)

        attrs = [
            f'id="{bond_xml_id}"',
            f'Z="{z}"',
            f'B="{a1_xml}"',
            f'E="{a2_xml}"',
        ]

        if order_attr:
            attrs.append(f'Order="{order_attr}"')

        double_pos = b.get("double_pos", "")
        if double_pos:
            attrs.append(f'DoublePosition="{double_pos}"')

        if cfg and cfg in BOND_STEREO_ATTR:
            attrs.append(f'Display="{BOND_STEREO_ATTR[cfg]}"')
        elif order == 1 and not order_attr:
            # Default single bond gets BS="N" (normal, no stereo)
            attrs.append('BS="N"')
        if b.get("open_geometry"):
            attrs.append('BS="U"')

        written[b.get("index", -i - 1)] = (len(lines), bond_xml_id)
        lines.append(f'<b {" ".join(attrs)}/>')

    declare_crossing_bonds(lines, bonds, written)
    lines += symbols
    lines.append("</fragment>")
    if external_ports and len(external_ports) > 1:
        order = " ".join(str(atom_id_map[i]) for i in external_ports)
        lines[0] = lines[0][:-1] + f' ConnectionOrder="{order}">'
    fragment_xml = "\n".join(lines)
    source_cx = atoms[0].get('_source_cxsmiles') if atoms else None
    if source_cx and not external_ports:
        from .chemistry_semantics import validate_fragment
        validate_fragment(source_cx, fragment_xml)
    return fragment_xml, atom_id_map, frag_id


# ---------------------------------------------------------------------------
# Public API -- single molecule & RDKit Mol conversion
# ---------------------------------------------------------------------------

def ring_double_bond_side(
    mol: "Chem.Mol",
    bond: "Chem.Bond",
) -> Optional[str]:
    """
    For a double bond that is part of a ring, determine whether the second
    bond line should be drawn to the Right or Left (relative to bond direction
    begin→end).  Returns None for non-ring double bonds.

    Strategy: the side of the bond on which the atoms of its smallest ring lie;
    for a ring of more than 8 atoms, the ring neighbour of the begin atom. The
    cross-product of (end-begin) × (neighbour-begin) gives the side.  Positive z → neighbour is to the left → double bond offset Right,
    and vice-versa.  This matches ChemDraw's DoublePosition convention.
    """
    if not bond.IsInRing():
        return None
    conf = mol.GetConformer()
    bi = bond.GetBeginAtomIdx()
    ei = bond.GetEndAtomIdx()
    bx, by = conf.GetAtomPosition(bi).x, conf.GetAtomPosition(bi).y
    ex, ey = conf.GetAtomPosition(ei).x, conf.GetAtomPosition(ei).y
    dx, dy = ex - bx, ey - by  # bond vector

    # Find a ring neighbour of begin-atom (other than end-atom)
    ri = mol.GetRingInfo()
    # Find the smallest ring containing this bond.  For fused ring systems
    # (e.g. thienopyrimidine), using only the smallest ring's atoms ensures
    # the double-bond offset points toward the ring interior, not outward
    # (which would look exocyclic).
    containing_rings = [ring for ring in ri.AtomRings()
                        if bi in ring and ei in ring]
    if not containing_rings:
        return None
    # A ring of a cage may be seen from its edge; then the next one shows where the inside is.
    def lean(ring: Sequence[int]) -> float:
        points = [conf.GetAtomPosition(i) for i in ring]
        return sum(dx * (p.y - by) - dy * (p.x - bx) for p in points) / (len(ring) * max(dx * dx + dy * dy, 1e-9))

    small = sorted((ring for ring in containing_rings if len(ring) <= SMALL_RING), key=len)
    side = next(filter(lambda s: abs(s) > 0.1, map(lean, small)), None)
    if side is not None:
        return "Right" if side > 0 else "Left"
    ring_atoms = set(min(containing_rings, key=len))

    for nb in mol.GetAtomWithIdx(bi).GetNeighbors():
        ni = nb.GetIdx()
        if ni == ei:
            continue
        if ni not in ring_atoms:
            continue
        nx, ny = conf.GetAtomPosition(ni).x, conf.GetAtomPosition(ni).y
        # Cross product z-component: (bond vec) × (neighbour vec from begin)
        cross_z = dx * (ny - by) - dy * (nx - bx)
        # Positive cross → neighbour is to the left of bond direction
        # ChemDraw DoublePosition="Right" means the second line is on the
        # right side of the bond (i.e. away from the ring interior when
        # neighbour is to the left)
        return "Right" if cross_z > 0 else "Left"

    return None


def drawn_radical(atom: Dict) -> Tuple[Optional[str], int]:
    """``(CDXML Radical value or None, unpaired electrons)`` of an atom dict."""
    state = atom.get("radical")
    if isinstance(state, str):
        state = "Triplet" if state == "Diradical" else state
        count = int(atom.get("num_radical_electrons") or (1 if state == "Doublet" else 2))
    else:
        count = int(state or atom.get("num_radical_electrons") or 0)
        state = {0: None, 1: "Doublet"}.get(count, "Triplet")
    return (state, count) if state in ("Doublet", "Singlet", "Triplet") else (None, 0)


def _clear_wedges(mol: Any) -> Dict[int, int]:
    """Move wedges to where they read best; returns the narrow end of those that moved, by bond.

    RDKit prefers a bond in no ring. Of the bonds it is left with, one that no other bond crosses is better, and
    then one that leads out of the small rings, as the C1-O bond of a sugar in a cyclodextrin.
    """
    from rdkit import Chem

    rings = mol.GetRingInfo()
    wedges = (Chem.BondDir.BEGINWEDGE, Chem.BondDir.BEGINDASH)
    narrow: Dict[int, int] = {}

    def hard_to_read(bond: Any) -> Tuple[bool, bool]:
        return (bond.HasProp("_over") or bond.HasProp("_under"),
                0 < rings.MinBondRingSize(bond.GetIdx()) <= SMALL_RING)

    for bond in mol.GetBonds():
        centre = bond.GetBeginAtom()
        if (bond.GetBondDir() not in wedges or bond.GetIdx() in narrow or not any(hard_to_read(bond))
                or centre.GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED):
            continue
        free = [other for other in centre.GetBonds()
                if other.GetBondType() == Chem.BondType.SINGLE and other.GetBondDir() == Chem.BondDir.NONE
                and other.GetOtherAtom(centre).GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED]
        better = min(free, key=hard_to_read, default=bond)
        if hard_to_read(better) < hard_to_read(bond):
            bond.SetBondDir(Chem.BondDir.NONE)
            Chem.WedgeBond(better, centre.GetIdx(), mol.GetConformer())
            narrow[better.GetIdx()] = centre.GetIdx()
    return narrow


def mol_to_atom_bond_dicts(
    mol_or_smiles: Any,
    offset_index: int = 0,
    normalize: bool = True,
    center_x: float = 200.0,
    center_y: float = 300.0,
) -> Tuple[List[Dict], List[Dict]]:
    """
    Convert an RDKit Mol or SMILES string into (atoms, bonds) dicts preserving
    dative/coordination bonds (Order="dative"), radicals (see ``radical_state``),
    axial chirality and tetrahedral stereochemistry.  A bond marked wavy in the
    source (CXSMILES ``|w:atom.bond|``) stays wavy, and a double bond of
    unspecified geometry is flagged ``open_geometry``.
    """
    from rdkit import Chem
    from .chemistry_semantics import (
        _elemental_metal, conventional_halogen_oxides, mol_from_smiles, open_double_bonds, radical_state,
        require_supported, semantic_key, wedge_bonds, wedge_marks)
    from .ligand_stereo import cumulated
    from .render.depiction import lay_out
    from .render.metal_stereo import drawn_bonds, with_hydrides

    if isinstance(mol_or_smiles, str):
        mol = mol_from_smiles(mol_or_smiles)
    else:
        mol = Chem.Mol(mol_or_smiles) if mol_or_smiles is not None else None
    if mol is None:
        raise ValueError("Invalid chemical structure.")

    require_supported(mol, allow_radicals=True, allow_dative=True, allow_atropisomers=True)
    source_cx = semantic_key(mol)

    if mol.GetNumConformers() == 0:
        mol = with_hydrides(mol)
        lay_out(mol)
    metal_bonds = drawn_bonds(mol)
    open_geometry = open_double_bonds(mol)
    mol = conventional_halogen_oxides(mol)

    mol_kek = Chem.RWMol(mol)
    try:
        Chem.Kekulize(mol_kek, clearAromaticFlags=True)
        mol = mol_kek.GetMol()
    except Exception:
        pass

    wedge_bonds(mol)
    marks = wedge_marks(mol, _clear_wedges(mol))

    enhanced = {}
    group_names = {
        Chem.StereoGroupType.STEREO_AND: "And",
        Chem.StereoGroupType.STEREO_OR: "Or",
        Chem.StereoGroupType.STEREO_ABSOLUTE: "Absolute",
    }
    for group_num, group in enumerate(mol.GetStereoGroups(), 1):
        for atom in group.GetAtoms():
            enhanced[atom.GetIdx()] = (group_names[group.GetGroupType()], group_num)

    conf = mol.GetConformer()
    atoms: List[Dict] = []
    rdkit_to_local: Dict[int, int] = {}
    for i, atom in enumerate(mol.GetAtoms()):
        pos = conf.GetAtomPosition(i)
        local_idx = i + 1 + offset_index
        rdkit_to_local[i] = local_idx
        sym = atom.GetSymbol()
        a: Dict[str, Any] = {
            "index": local_idx,
            "symbol": sym,
            "x": round(float(pos.x), 4),
            "y": round(float(pos.y), 4),
            "atomic_number": atom.GetAtomicNum(),
        }
        if atom.GetAtomicNum() == 0:
            a["is_generic"] = True
            a["generic_label"] = "R"
            a["node_type"] = "GenericNickname"
        charge = atom.GetFormalCharge()
        if charge != 0:
            a["charge"] = charge
        isotope = atom.GetIsotope()
        if isotope:
            a["isotope"] = isotope
        state = radical_state(atom)
        if state:
            a["num_radical_electrons"] = atom.GetNumRadicalElectrons()
            a["radical"] = state
        nh = 0 if _elemental_metal(atom) else atom.GetTotalNumHs(includeNeighbors=False)
        if sym != "C" or charge or isotope or a.get("radical"):
            a["num_hydrogens"] = nh
        elif cumulated(atom):
            a["num_hydrogens"], a["show_symbol"] = nh, True
        if i in enhanced:
            a["enhanced_stereo_type"], a["enhanced_stereo_group"] = enhanced[i]
        if i == 0:
            a["_source_cxsmiles"] = source_cx
        atoms.append(a)

    bonds: List[Dict] = []
    order_map = {
        Chem.BondType.SINGLE: 1,
        Chem.BondType.DOUBLE: 2,
        Chem.BondType.TRIPLE: 3,
        Chem.BondType.AROMATIC: 2,
    }
    dative_right = {
        Chem.BondType.DATIVE,
        Chem.BondType.DATIVER,
        Chem.BondType.DATIVEONE,
    }
    under = {name: bond.GetIdx() for bond in mol.GetBonds() if bond.HasProp("_under")
             for name in bond.GetProp("_under").split()}
    for bi, bond in enumerate(mol.GetBonds()):
        bt = bond.GetBondType()
        a1 = rdkit_to_local[bond.GetBeginAtomIdx()]
        a2 = rdkit_to_local[bond.GetEndAtomIdx()]
        if bt in dative_right:
            order: Any = "dative"
        elif bt == Chem.BondType.DATIVEL:
            order = "dative"
            a1, a2 = a2, a1
        else:
            order = order_map.get(bt, 1)
        cfg = 0
        bd = bond.GetBondDir()
        if bi in metal_bonds:
            shown = metal_bonds[bi]
            if order == "dative" and not shown.arrow:
                order = 1
            if shown.display:
                bd = Chem.BondDir.BEGINWEDGE if shown.display == "WedgeBegin" else Chem.BondDir.BEGINDASH
                a1, a2 = rdkit_to_local[shown.metal], rdkit_to_local[shown.donor]
            cfg = 1 if bd == Chem.BondDir.BEGINWEDGE else 6 if bd == Chem.BondDir.BEGINDASH else 0
        elif bi in marks:
            narrow, height = marks[bi]
            cfg = 1 if height > 0 else 6
            if rdkit_to_local[narrow] != a1:
                a1, a2 = a2, a1
        elif bd in (Chem.BondDir.UNKNOWN, Chem.BondDir.EITHERDOUBLE):
            cfg = 4
        elif bond.GetStereo() == Chem.BondStereo.STEREOANY and not any(
                other.GetBondDir() == Chem.BondDir.UNKNOWN
                for end in (bond.GetBeginAtom(), bond.GetEndAtom()) for other in end.GetBonds()):
            cfg = 4  # the source itself says "either": a crossed double bond

        bond_dict: Dict[str, Any] = {
            "index": bi + 1 + offset_index,
            "order": order,
            "atom1": a1,
            "atom2": a2,
            "cfg": cfg,
        }
        if bi in open_geometry:
            bond_dict["open_geometry"] = True
        if bond.HasProp("_over"):
            bond_dict["in_front_of"] = [under[name] + 1 + offset_index for name in bond.GetProp("_over").split()
                                        if name in under]
        # For in-ring double bonds, add DoublePosition so ChemDraw draws the
        # second line on the correct (inside-ring) side.
        side = ring_double_bond_side(mol, bond) if order == 2 else None
        if side:
            bond_dict["double_pos"] = side
        bonds.append(bond_dict)

    if normalize and atoms:
        for a in atoms:
            a["y"] = -a["y"]
        xy = {a["index"]: (a["x"], a["y"]) for a in atoms}
        lengths = [
            math.hypot(xy[b["atom1"]][0] - xy[b["atom2"]][0], xy[b["atom1"]][1] - xy[b["atom2"]][1])
            for b in bonds
            if b["atom1"] in xy and b["atom2"] in xy
            and math.hypot(xy[b["atom1"]][0] - xy[b["atom2"]][0], xy[b["atom1"]][1] - xy[b["atom2"]][1]) > 1e-6
        ]
        avg_bl = sum(lengths) / len(lengths) if lengths else 1.5
        scale = float(ACS_BOND_LENGTH) / avg_bl if avg_bl > 1e-6 else float(ACS_BOND_LENGTH)
        for a in atoms:
            a["x"] *= scale
            a["y"] *= scale
        xs = [a["x"] for a in atoms]
        ys = [a["y"] for a in atoms]
        cx = (min(xs) + max(xs)) / 2.0
        cy = (min(ys) + max(ys)) / 2.0
        for a in atoms:
            a["x"] = round(a["x"] - cx + center_x, 3)
            a["y"] = round(a["y"] - cy + center_y, 3)

    return atoms, bonds


def mol_to_cdxml(mol_or_smiles: Any, start_id: int = 1000) -> str:
    """Build a complete CDXML document directly from an RDKit Mol or SMILES string."""
    atoms, bonds = mol_to_atom_bond_dicts(mol_or_smiles, normalize=True)
    return build_molecule_cdxml(atoms, bonds, start_id=start_id)


def build_molecule_cdxml(
    atoms: Any,
    bonds: Optional[List[Dict]] = None,
    start_id: int = 1000,
) -> str:
    """
    Build a CDXML document containing a single molecule fragment.

    Parameters
    ----------
    atoms : list of atom dicts (coordinates already in CDXML pts), or an RDKit Mol / SMILES string
    bonds : list of bond dicts (optional if *atoms* is an RDKit Mol, SMILES string, or dict)
    start_id : first XML element id to use

    Returns
    -------
    CDXML document as a string
    """
    if bonds is None:
        if isinstance(atoms, dict) and "atoms" in atoms:
            bonds = atoms.get("bonds", [])
            atoms = atoms["atoms"]
        else:
            atoms, bonds = mol_to_atom_bond_dicts(atoms, normalize=True)

    ids = _IDGen(start_id)

    atom_id_map: Dict[int, int] = {}
    frag_xml, atom_id_map, _ = _build_fragment(atoms, bonds, ids, atom_id_map)

    from .render.renderer import wrap_page
    return wrap_page(frag_xml, ids.next())


# ---------------------------------------------------------------------------
# Public API — reaction scheme
# ---------------------------------------------------------------------------

def build_reaction_cdxml(
    reactants: List[Dict],
    products: List[Dict],
    conditions: Optional[Dict] = None,
    arrow_y: Optional[float] = None,
    arrow_tail_x: Optional[float] = None,
    arrow_head_x: Optional[float] = None,
    start_id: int = 1000,
) -> str:
    """
    Build a CDXML reaction scheme document.

    Each molecule in reactants/products is a dict::

        {
          "atoms": [...],
          "bonds": [...],
          # optional: "name", "role"
        }

    conditions is a dict::

        {
          "above": ["Pd2dba3 (5 mol%)", "BINAP (10 mol%)"],
          "below": ["Cs2CO3 (2 eq.)", "dioxane", "100 °C, 24 h"]
        }

    Arrow position is auto-calculated from molecule bounding boxes if not given.

    Parameters
    ----------
    reactants : list of molecule dicts
    products  : list of molecule dicts
    conditions: dict with optional "above" and "below" lists of strings
    arrow_y   : y-coordinate of arrow shaft (auto if None)
    arrow_tail_x, arrow_head_x : x-coords of arrow ends (auto if None)
    start_id  : first XML element id

    Returns
    -------
    CDXML document string
    """
    if conditions is None:
        conditions = {}

    ids = _IDGen(start_id)

    # ---- Build all fragment XMLs ----
    all_xml_parts: List[str] = []
    reactant_frag_ids: List[int] = []
    product_frag_ids:  List[int] = []

    # Collect all atom positions to determine arrow y and bounding box
    all_xs: List[float] = []
    all_ys: List[float] = []

    for mol in reactants:
        atom_id_map: Dict[int, int] = {}
        frag_xml, _, frag_id = _build_fragment(
            mol.get("atoms", []), mol.get("bonds", []), ids, atom_id_map
        )
        all_xml_parts.append(frag_xml)
        reactant_frag_ids.append(frag_id)
        for a in mol.get("atoms", []):
            all_xs.append(a["x"])
            all_ys.append(a["y"])

    for mol in products:
        atom_id_map = {}
        frag_xml, _, frag_id = _build_fragment(
            mol.get("atoms", []), mol.get("bonds", []), ids, atom_id_map
        )
        all_xml_parts.append(frag_xml)
        product_frag_ids.append(frag_id)
        for a in mol.get("atoms", []):
            all_xs.append(a["x"])
            all_ys.append(a["y"])

    if not all_xs:
        raise ValueError("No atoms found in reactants or products")

    # ---- Auto-calculate arrow position ----
    # Arrow y: vertical midpoint of all molecules
    mid_y = (min(all_ys) + max(all_ys)) / 2.0
    if arrow_y is None:
        arrow_y = mid_y

    # Arrow x: gap between right edge of last reactant and left edge of first product
    reactant_xs = []
    product_xs  = []
    for mol in reactants:
        reactant_xs.extend(a["x"] for a in mol.get("atoms", []))
    for mol in products:
        product_xs.extend(a["x"] for a in mol.get("atoms", []))

    reactant_right = max(reactant_xs) if reactant_xs else 100.0
    product_left   = min(product_xs)  if product_xs  else 300.0

    gap = product_left - reactant_right
    margin = max(10.0, gap * 0.15)

    if arrow_tail_x is None:
        arrow_tail_x = reactant_right + margin
    if arrow_head_x is None:
        arrow_head_x = product_left - margin

    # ---- Conditions text and arrow (shared with the scheme renderer) ----
    from .render.renderer import (
        _build_arrow, _build_text_element, above_arrow_baseline, below_arrow_baseline,
    )
    above_ids: List[int] = []
    below_ids: List[int] = []
    above_xml_parts: List[str] = []
    below_xml_parts: List[str] = []
    arrow_mid_x = (arrow_tail_x + arrow_head_x) / 2.0

    from .text_formatting import PLAIN, styled_runs

    def chemical(lines: List[str]) -> bool:
        # Plain conditions ("100 °C, 24 h") stay in caption face.
        return any(face != PLAIN for ln in lines for _, face in styled_runs(ln))

    above_lines = conditions.get("above", [])
    below_lines = conditions.get("below", [])
    if above_lines:
        txt_xml, txt_id = _build_text_element(
            above_lines, arrow_mid_x, above_arrow_baseline(arrow_y, above_lines), ids,
            use_formatting=chemical(above_lines))
        above_xml_parts.append(txt_xml)
        above_ids.append(txt_id)
    if below_lines:
        txt_xml, txt_id = _build_text_element(
            below_lines, arrow_mid_x, below_arrow_baseline(arrow_y), ids,
            use_formatting=chemical(below_lines))
        below_xml_parts.append(txt_xml)
        below_ids.append(txt_id)

    arrow_xml, arrow_id = _build_arrow(arrow_tail_x, arrow_y, arrow_head_x, arrow_y, ids)

    # ---- Scheme / step ----
    scheme_id = ids.next()
    step_id   = ids.next()

    reactant_str = " ".join(str(i) for i in reactant_frag_ids)
    product_str  = " ".join(str(i) for i in product_frag_ids)
    above_str    = " ".join(str(i) for i in above_ids)
    below_str    = " ".join(str(i) for i in below_ids)

    step_attrs = [
        f'id="{step_id}"',
        f'ReactionStepReactants="{reactant_str}"',
        f'ReactionStepProducts="{product_str}"',
        f'ReactionStepArrows="{arrow_id}"',
    ]
    if above_str:
        step_attrs.append(f'ReactionStepObjectsAboveArrow="{above_str}"')
    if below_str:
        step_attrs.append(f'ReactionStepObjectsBelowArrow="{below_str}"')

    scheme_xml = (
        f'<scheme id="{scheme_id}">'
        f'<step {" ".join(step_attrs)}/>'
        f'</scheme>'
    )

    from .render.renderer import wrap_page
    inner = all_xml_parts + above_xml_parts + below_xml_parts + [arrow_xml, scheme_xml]
    return wrap_page("\n".join(inner), ids.next())


# ---------------------------------------------------------------------------
# Helpers for loading from JSON
# ---------------------------------------------------------------------------

def _load_json(path: str) -> Dict:
    if path == "-":
        return json.load(sys.stdin)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Build CDXML from structured atom/bond JSON (ACS Document 1996 style).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument(
        "--input", "-i",
        default="-",
        help="Input JSON file (default: stdin)",
    )
    p.add_argument(
        "--output", "-o",
        default="-",
        help="Output CDXML file (default: stdout)",
    )
    p.add_argument(
        "--mode", "-m",
        choices=["molecule", "reaction"],
        default="molecule",
        help="Output mode: 'molecule' (single fragment) or 'reaction' (scheme with arrow)",
    )
    p.add_argument(
        "--start-id",
        type=int,
        default=1000,
        help="First XML element id to use (default: 1000)",
    )
    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    data = _load_json(args.input)

    if args.mode == "molecule":
        atoms = data.get("atoms", [])
        bonds = data.get("bonds", [])
        if not atoms:
            print("ERROR: no atoms in input", file=sys.stderr)
            return 1
        cdxml = build_molecule_cdxml(atoms, bonds, start_id=args.start_id)

    else:  # reaction
        reactants  = data.get("reactants", [])
        products   = data.get("products",  [])
        conditions = data.get("conditions", {})
        if not reactants or not products:
            print("ERROR: reaction mode requires 'reactants' and 'products'", file=sys.stderr)
            return 1
        cdxml = build_reaction_cdxml(
            reactants, products, conditions,
            start_id=args.start_id,
        )

    if args.output == "-":
        print(cdxml)
    else:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(cdxml)
        print(f"Written to {args.output}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
