"""Shared CDXML geometry and IO utilities.

Extracted from duplicated code across reaction_cleanup.py,
eln_enrichment.py, and scheme_polisher.py for v0.3 consolidation.

Key design decisions:
  - Fragment bounding boxes use direct-child <n> atom "p" positions ONLY.
    XML BoundingBox attributes are unreliable, especially for
    NodeType="Fragment" abbreviation groups (OTs, Boc) which report
    the expanded inner structure, not the visible abbreviation.
  - Hanging label detection: when N or P is the bottommost atom with
    <=2 explicit bonds, ChemDraw renders H as a vertical stack below
    the atom symbol, requiring extra layout gap (16pt vs 8pt).
"""

from __future__ import annotations

import math
from itertools import combinations
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterator, List, Optional, Tuple
from xml.sax.saxutils import escape

from .constants import ACS_BOND_LENGTH, NONMETALS, ACS_LABEL_FONT, ACS_LABEL_SIZE, LAYOUT_HANGING_LABEL_GAP


def incident_vectors(atoms, bonds):
    """Vectors from each atom to the neighbours bonded to it, in drawing coordinates."""
    positions = {a["index"]: (a["x"], a["y"]) for a in atoms}
    vectors = {idx: [] for idx in positions}
    for bond in bonds:
        a, b = bond["atom1"], bond["atom2"]
        dx, dy = positions[b][0] - positions[a][0], positions[b][1] - positions[a][1]
        vectors[a].append((dx, dy))
        vectors[b].append((-dx, -dy))
    return vectors


def literal_label_display(vectors):
    """Anchor a fixed-order label by its end, or its middle for a vertical or bridging bond."""
    if not vectors:
        return "Left"
    # A bond within 15 degrees of vertical can meet the top/bottom of the text.
    threshold = math.sin(math.radians(15))
    horizontal = [dx / length for dx, dy in vectors if (length := math.hypot(dx, dy))]
    left = any(x < -threshold for x in horizontal)
    right = any(x > threshold for x in horizontal)
    if left == right:
        return "Center"
    return "Left" if left else "Right"


def atom_label_runs(symbol: str, hydrogens: int = 0, isotope: int = 0, charge: int = 0, tail: str = "") -> str:
    """Store the attachment element first. ChemDraw positions H from the incident bonds.

    ``tail`` is written after the formula as plain text, so that the oxidation state of Pd(0) keeps its
    brackets and its digit on the line instead of being read as a count.
    """
    formula = symbol
    if symbol == "H" and isotope in (2, 3):
        formula, isotope = ("D" if isotope == 2 else "T"), 0
    if hydrogens:
        formula += "H" + (str(hydrogens) if hydrogens > 1 else "")
    style = f'font="{ACS_LABEL_FONT}" size="{ACS_LABEL_SIZE}"'
    runs = [f'<s {style} face="64">{isotope}</s>'] if isotope else []
    # Chemical formula face: ChemDraw subscripts counts and can place H above or below
    # a two-connected atom. Superscript isotope and charge runs remain distinct.
    runs.append(f'<s {style} face="96">{escape(formula)}</s>')
    if charge:
        magnitude = str(abs(charge)) if abs(charge) > 1 else ""
        sign = "+" if charge > 0 else "-"
        runs.append(f'<s {style} face="64">{magnitude}{sign}</s>')
    if tail:
        runs.append(f'<s {style} face="0">{escape(tail)}</s>')
    return "".join(runs)


def atom_label(symbol, hydrogens=0, isotope=0, charge=0, vectors=(), tail=""):
    """``(runs, display)`` of an element label for the bonds ``vectors`` (dx, dy, y down).

    ChemDraw turns an "Auto" label round run by run, which would leave the charge of
    H3N+-R between the hydrogens and the nitrogen. Such a label is written as it reads.
    ``tail`` follows the formula as plain text.
    """
    if not (hydrogens and charge) or hydrogen_side(symbol, hydrogens, list(vectors)) != "left":
        return atom_label_runs(symbol, hydrogens, isotope, charge, tail), "Auto"
    count = "H" + (str(hydrogens) if hydrogens > 1 else "")
    lead = f'<s font="{ACS_LABEL_FONT}" size="{ACS_LABEL_SIZE}" face="96">{count}</s>'
    return lead + atom_label_runs(symbol, 0, isotope, charge, tail), "Right"


ELECTRON_CLEARANCE = 2.8  # from the letter (or the bare atom) to the middle of a dot, pt
_PAIR_SPREAD = 2.0  # half the distance between the dots of a lone pair, pt


def electron_marks(x, y, vectors, state, count=1, symbol="C", hydrogens=0, charge=0, labelled=True):
    """Centres of the dots that show an atom's unshared electrons: ``[(symbol type, dot, dot or None)]``.

    Each mark goes to the widest free side of the atom, clear of its bonds, hydrogens and charge.
    """
    bonds = [math.degrees(math.atan2(dy, dx)) for dx, dy in vectors]
    closed = []
    if hydrogens or len(symbol) > 1:
        side = hydrogen_side(symbol, hydrogens, list(vectors))
        closed.append({"right": 0.0, "left": 180.0, "above": -90.0, "below": 90.0}[side])
    if charge:
        closed.append(-40.0)
    taken = []

    def gap(a, b):
        return abs((a - b + 180.0) % 360.0 - 180.0)

    ordered = sorted(a % 360.0 for a in bonds)
    between = [a + ((b - a) % 360.0 or 360.0) / 2.0 for a, b in zip(ordered, ordered[1:] + ordered[:1])]
    sides = [-90.0, 180.0, 0.0, 90.0] if bonds else [180.0, 0.0, -90.0, 90.0]

    def room(angle):
        return (all(gap(angle, a) > 50.0 for a in closed), all(gap(angle, a) > 40.0 for a in taken),
                min([gap(angle, a) for a in bonds] + [100.0]))

    marks = []
    for _ in range(1 if state == "Singlet" else max(1, count)):
        angle = max([*sides, -135.0, -45.0, 135.0, 45.0, *between], key=room)
        taken.append(angle)
        ux, uy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        edge = min(3.6 / max(abs(ux), 1e-6), 4.0 / max(abs(uy), 1e-6)) if labelled else 1.0
        cx, cy = x + ux * (edge + ELECTRON_CLEARANCE), y + uy * (edge + ELECTRON_CLEARANCE)
        if state == "Singlet":
            marks.append(("LonePair", (cx - uy * _PAIR_SPREAD, cy + ux * _PAIR_SPREAD),
                          (cx + uy * _PAIR_SPREAD, cy - ux * _PAIR_SPREAD)))
        else:
            marks.append(("Electron", (cx, cy), None))
    return marks


def electron_symbols(node_id, marks, next_id):
    """The ``<graphic>`` elements of :func:`electron_marks`, tied to atom ``node_id``."""
    out = []
    for kind, first, second in marks:
        (x1, y1), (x2, y2) = first, second or first  # ChemDraw centres a dot on each corner given
        out.append(f'<graphic id="{next_id()}" Z="{next_id()}" BoundingBox="{x1:.2f} {y1:.2f} {x2:.2f} {y2:.2f}" '
                   f'GraphicType="Symbol" SymbolType="{kind}"><represent attribute="Radical" object="{node_id}"/></graphic>')
    return out


_ELECTRON_GLYPHS = {"\u2022", "\u00b7", "\u25cf", ":"}
ELECTRON_REACH = 16.0  # a dot this close to an atom belongs to it, pt


def unmarked_radicals(root: ET.Element) -> list:
    """Atoms stored as radicals with no dot beside them: a reader takes them for closed-shell atoms."""
    dots = []
    for graphic in root.iter("graphic"):
        if graphic.get("SymbolType") in ("Electron", "LonePair", "RadicalCation", "RadicalAnion"):
            box = [float(v) for v in graphic.get("BoundingBox", "").split()]
            if len(box) >= 4:
                dots.append(((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0))
    for text in root.iter("t"):
        if "".join(text.itertext()).strip() in _ELECTRON_GLYPHS and text.get("p"):
            dots.append(tuple(float(v) for v in text.get("p").split()[:2]))
    missing = []
    for node in root.iter("n"):
        if node.get("Radical") in ("Doublet", "Triplet", "Singlet", "Diradical"):
            at = [float(v) for v in node.get("p", "").split()[:2]]
            written = "".join(node.find("t").itertext()) if node.find("t") is not None else ""
            if not (len(at) == 2 and any(math.dist(at, dot) <= ELECTRON_REACH for dot in dots)
                    or _ELECTRON_GLYPHS & set(written)):
                missing.append(node)
    return missing


# ---------------------------------------------------------------------------
# Fragment geometry
# ---------------------------------------------------------------------------

def fragment_bbox(
    frag: ET.Element,
) -> Optional[Tuple[float, float, float, float]]:
    """Atom-only bounding box for a <fragment> element.

    Uses direct-child <n> atom ``p`` positions only (NOT recursive,
    NOT XML BoundingBox).  XML BoundingBox is unreliable for
    ``NodeType='Fragment'`` abbreviation groups.

    Returns ``(min_x, min_y, max_x, max_y)`` or *None* if the
    fragment has no atoms with ``p`` attributes and no fallback
    BoundingBox.
    """
    xs: list[float] = []
    ys: list[float] = []

    for n in frag.findall("n"):          # direct children only
        p = n.get("p")
        if p:
            parts = p.split()
            if len(parts) >= 2:
                xs.append(float(parts[0]))
                ys.append(float(parts[1]))

    if xs:
        return min(xs), min(ys), max(xs), max(ys)

    # Fallback: use XML BoundingBox if present
    bb = frag.get("BoundingBox", "")
    if bb:
        vals = [float(v) for v in bb.split()]
        if len(vals) >= 4:
            return vals[0], vals[1], vals[2], vals[3]

    return None


# Width of one atom-label letter (Arial 10 pt, as ACS Document 1996 sets labels)
LABEL_CHAR_WIDTH = 6.0
LABEL_SCRIPT_WIDTH = 4.0  # a subscript count or superscript charge
LABEL_H_WIDTH = 7.0  # H is wider than the average label letter
# Letters clearly wider than that average (Arial 10 pt advances).
_LABEL_WIDE = {"M": 8.3, "W": 9.4, "O": 7.8, "C": 7.2, "N": 7.2, "H": LABEL_H_WIDTH, "m": 8.3, "w": 7.2,
               **dict.fromkeys("ABDEGKPQRSUVXY", 6.7)}
# A 10 pt label letter reaches this far above and below its atom (baseline 3.52 below).
LABEL_ASCENT = 4.0
LABEL_DESCENT = 3.52

# Width of other text per point of font size: rough Arial character widths.
TEXT_CHAR_WIDTH = 0.55
_NARROW_CHARS = {**dict.fromkeys("ijlI|", 0.22), **dict.fromkeys(" .,:;'!ftr()[]-/", 0.3)}
_WIDE_CHARS = {**dict.fromkeys("mwMW%", 0.85), **dict.fromkeys("ABCDEFGHKLNOPQRSTUVXYZ", 0.68)}
SCRIPT_SCALE = 0.7


def label_letter_width(letter: str) -> float:
    """Advance of one full-size letter of an atom or group label."""
    return _LABEL_WIDE.get(letter, LABEL_CHAR_WIDTH)


def label_text_width(text: str) -> float:
    """Width of a formula label such as CO2Me, its counts written as subscripts."""
    return sum(LABEL_SCRIPT_WIDTH if c.isdigit() else label_letter_width(c) for c in text)


def plain_line_width(line: str, size: float) -> float:
    """Approximate the advance of a single line in points."""
    return size * sum(_NARROW_CHARS.get(c, _WIDE_CHARS.get(c, TEXT_CHAR_WIDTH)) for c in line)


def line_pitch(faces, size: float = 10.0) -> float:
    """Distance between the lines of one text block, as ChemDraw sets it for LineHeight="auto".

    ``faces`` are the style codes of its runs. One subscript or superscript anywhere in the
    block widens every line of it. Measured on native renders at 8 and 10 pt.
    """
    scripts = {int(face or 0) & 0x60 for face in faces}
    return size * (1.412 if 0x40 in scripts else 1.312 if 0x20 in scripts else 1.15)


def text_line_widths(t: ET.Element, size: float = 10.0) -> list:
    """Drawn width of each line of a <t>; ``size`` is for runs that give none."""
    widths = [0.0]
    for run in t.iter("s"):
        run_size = float(run.get("size") or size)
        if int(run.get("face") or 0) & 0x60 in (0x20, 0x40):
            run_size *= SCRIPT_SCALE
        for n, line in enumerate((run.text or "").split("\n")):
            if n:
                widths.append(0.0)
            widths[-1] += plain_line_width(line, run_size)
    return widths


_HYDROGEN_FIRST = {"O": 2, "S": 2, "Se": 2, "F": 1, "Cl": 1, "Br": 1, "I": 1}
_ELEMENT_SYMBOLS = {8: "O", 16: "S", 34: "Se", 9: "F", 17: "Cl", 35: "Br", 53: "I"}


def hydrogens_lead(symbol, hydrogens) -> bool:
    """Whether ChemDraw writes a lone atom's hydrogens first (H2O, HCl, not OH or NH3).

    A lone atom label is then right-aligned on the atom and reaches to its left.
    """
    if isinstance(symbol, int) or str(symbol).isdigit():
        symbol = _ELEMENT_SYMBOLS.get(int(symbol), "")
    least = _HYDROGEN_FIRST.get(str(symbol))
    return least is not None and int(hydrogens or 0) >= least


# A bond closer than this to the horizontal (degrees) takes that side from the
# hydrogens of an atom with two or more bonds. Fitted to ChemDraw 23 on 50 labels:
# 45 degrees still blocks a side, 55 degrees leaves it free.
HYDROGEN_BLOCK_ANGLE = 50.0


def hydrogen_side(symbol, hydrogens, bonds) -> str:
    """Where ChemDraw draws an "Auto" label's hydrogens: right, left, above or below.

    ``bonds`` are (dx, dy) vectors from the atom to its neighbours, y down.
    A terminal atom writes its hydrogens away from its bond (HO-, -OH). With
    two or more bonds they go right, else left, when no bond lies within
    HYDROGEN_BLOCK_ANGLE of that horizontal; otherwise above or below the
    symbol, away from the bonds (an NH between two ring bonds pointing up
    gets its H underneath).
    """
    if not bonds:
        return "left" if hydrogens_lead(symbol, hydrogens) else "right"
    if len(bonds) == 1:
        return "left" if bonds[0][0] > 0 else "right"
    limit = math.cos(math.radians(HYDROGEN_BLOCK_ANGLE))

    def free(sign: int) -> bool:
        return all(sign * dx <= limit * math.hypot(dx, dy) for dx, dy in bonds)

    if free(1):
        return "right"
    if free(-1):
        return "left"
    return "above" if sum(dy for _, dy in bonds) > 0 else "below"


def _label_reach(t: ET.Element) -> float:
    """Width a label draws beyond its first letter."""
    runs = t.findall("s") or [t]
    widths = []
    for run in runs:
        face = int(run.get("face", "0") or 0)
        script = face & 0x60 in (0x20, 0x40)
        formula = face & 0x60 == 0x60  # counts are drawn as subscripts
        widths += [LABEL_SCRIPT_WIDTH if script or (formula and c.isdigit()) else label_letter_width(c)
                   for c in "".join("".join(run.itertext()).split())]
    return sum(widths[1:])


def label_boxes(frag: ET.Element, glyph: bool = False) -> list:
    """``(atom, box)`` for every atom label of a <fragment>, as drawn.

    A label box often covers only its first letter. The rest goes where ChemDraw
    puts it: an "Auto" label with hydrogens follows :func:`hydrogen_side`, which
    can stack the H above or below the symbol; a box ChemDraw already saved that
    way (taller than wide) is kept as it is.

    With ``glyph`` the first letter is measured from its atom instead of the
    saved box. The toolkit writes that box above the atom and ChemDraw pads
    it, so only measured boxes compare alike across both kinds of file.
    A label saved with no box (ChemDraw adds one on open) is always measured
    from its atom.
    """
    atoms = [n for n in frag.findall("n") if n.get("NodeType") != "ExternalConnectionPoint"]
    xy_by_id = {n.get("id"): tuple(float(v) for v in n.get("p").split()[:2]) for n in atoms
                if len(n.get("p", "").split()) >= 2}
    x_by_id = {key: xy[0] for key, xy in xy_by_id.items()}
    if not x_by_id:
        return []
    middle = (min(x_by_id.values()) + max(x_by_id.values())) / 2.0
    neighbors = {}
    for b in frag.findall("b"):
        begin, end = b.get("B"), b.get("E")
        neighbors.setdefault(begin, []).append(end)
        neighbors.setdefault(end, []).append(begin)
    boxes = []
    for n in atoms:
        for t in n.findall("t"):
            if not "".join(t.itertext()).strip():
                continue  # an empty label shows nothing
            vals = t.get("BoundingBox", "").split()
            if len(vals) < 4:
                if n.get("id") not in xy_by_id:
                    continue
                ax, ay = xy_by_id[n.get("id")]
                vals = [str(v) for v in (ax - LABEL_CHAR_WIDTH / 2.0, ay - LABEL_ASCENT,
                                         ax + LABEL_CHAR_WIDTH / 2.0, ay + LABEL_DESCENT)]
            x1, y1, x2, y2 = (float(v) for v in vals[:4])
            stacked = y2 - y1 > 1.5 * (x2 - x1)
            if glyph and n.get("id") in xy_by_id:
                ax, ay = xy_by_id[n.get("id")]
                x1, x2 = ax - LABEL_CHAR_WIDTH / 2.0, ax + LABEL_CHAR_WIDTH / 2.0
                y1, y2 = ay - LABEL_ASCENT, ay + LABEL_DESCENT
                if stacked:  # the saved box shows which way ChemDraw stacked the H
                    line = y2 - y1
                    above = float(vals[1]) + float(vals[3]) < 2 * ay
                    y1, y2 = (y1 - line, y2) if above else (y1, y2 + line)
            extra = _label_reach(t)
            text_width = LABEL_CHAR_WIDTH + extra
            node_id = n.get("id")
            x = x_by_id.get(node_id, x1)
            adjacent = neighbors.get(node_id, [])
            display = n.get("LabelDisplay", "Auto")
            if display == "Center":
                boxes.append((n, (x - text_width / 2, y1, x + text_width / 2, y2)))
                continue
            hydrogens = int(n.get("NumHydrogens") or 0)
            symbol = "".join("".join(t.itertext()).split())
            if display in ("Left", "Right"):
                rightwards = display == "Left"
            elif not hydrogens and len(adjacent) >= 2 and len(symbol) >= 2 and symbol.isalpha():
                # ChemDraw centres a bare element symbol such as Pd or Si between its bonds.
                boxes.append((n, (x - text_width / 2, y1, x + text_width / 2, y2)))
                continue
            elif hydrogens and stacked:
                boxes.append((n, (x1, y1, x2, y2)))  # saved with the H stacked on the symbol
                continue
            elif hydrogens and node_id in xy_by_id and all(m in xy_by_id for m in adjacent):
                ax, ay = xy_by_id[node_id]
                side = hydrogen_side(n.get("Element", "6"), hydrogens,
                                     [(xy_by_id[m][0] - ax, xy_by_id[m][1] - ay) for m in adjacent])
                if side in ("above", "below"):
                    # One more line of the same height, on the symbol's column.
                    line = y2 - y1
                    boxes.append((n, (x1, y1 - line, x2, y2) if side == "above" else (x1, y1, x2, y2 + line)))
                    continue
                rightwards = side == "right"
            elif not adjacent:
                rightwards = not hydrogens_lead(n.get("Element", "6"), n.get("NumHydrogens"))
            elif len(adjacent) == 1 and adjacent[0] in x_by_id:
                rightwards = x >= x_by_id[adjacent[0]]
            else:
                rightwards = x >= middle
            if x2 - x1 > 2.0 * text_width + 6.0:
                # A stale box, far wider than its text: measure the label from its atom.
                if t.get("LabelJustification") == "Right" or not rightwards:
                    x1, x2 = x + LABEL_CHAR_WIDTH / 2.0 - text_width, x + LABEL_CHAR_WIDTH / 2.0
                else:
                    x1, x2 = x - LABEL_CHAR_WIDTH / 2.0, x - LABEL_CHAR_WIDTH / 2.0 + text_width
                boxes.append((n, (x1, y1, x2, y2)))
                continue
            if rightwards:
                x2 = max(x2, x1 + LABEL_CHAR_WIDTH + extra)
            else:
                x1 = min(x1, x2 - LABEL_CHAR_WIDTH - extra)
            boxes.append((n, (x1, y1, x2, y2)))
    return boxes


# Two atom labels of one structure clash when their boxes come closer than
# this in both directions (pt): side by side, or corner to corner as an "HN"
# drawn leftwards reaches into a carbonyl O below it. The boxes are measured
# from the atoms (label_boxes with glyph=True) and hug the letters; labels in
# a clean drawing stay about 6 pt apart, and under 2 pt they look jammed.
LABEL_CLEARANCE = 2.0
# A label clashes with a bond of its own structure (one not drawn to it) that
# passes deeper than this inside its box (pt).
LABEL_BOND_INSET = 1.0
# A bond that ends this close outside a label it does not belong to, and points at it, reads as
# bonded to that atom (pt). So does an unbonded atom closer than this part of a bond length; letters
# do not grow with longer bonds, so a standard bond is the most that counts.
LABEL_TOUCH = 2.0
LABEL_NEAR = 0.65
METAL_TOUCH, METAL_NEAR = 4.0, 0.95  # a metal takes bonds from any side, so it needs more room
# A bond between two labels needs this much of its line in sight (pt), a donor arrow enough for its head.
MIN_VISIBLE_BOND = 1.0
CHARGE_RISE = 3.0  # a charge reaches this much higher than its label (pt)
MIN_VISIBLE_ARROW = 8.5
# Unbonded atoms closer than this part of a bond length are drawn on the same spot.
COINCIDENT_ATOMS = 0.2
# Two bonds leaving one atom at less than this angle (degrees) are drawn as one line.
SAME_LINE_ANGLE = 6.0


def pad_box(box, by: float):
    return (box[0] - by, box[1] - by, box[2] + by, box[3] + by)


def segment_hits_box(a, b, box) -> bool:
    """Whether the segment a-b passes through ``box``."""
    return _part_in_box(a, b, box) is not None


def _part_in_box(a, b, box) -> Optional[Tuple[float, float]]:
    """The part of the segment a-b inside ``box`` as fractions of its length (Liang-Barsky), or None."""
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] - box[0]), (dx, box[2] - a[0]), (-dy, a[1] - box[1]), (dy, box[3] - a[1])):
        if p == 0:
            if q < 0:
                return None
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    return t0, t1


def eta_attachment(node_id: Any, bond_id: Any, ligand_atoms: Any, metal_id: Any,
                   order: Optional[str] = None, display: Optional[str] = None) -> Tuple[ET.Element, ET.Element]:
    """The multi-attachment node and the bond of an eta-n ligand; ``ligand_atoms`` holds (atom id, x, y).

    A plain line, in the style of ``display`` ("Dash"). With ``order`` "dative" it is an arrow; the bond runs
    from the ligand to the metal, so the arrow points at the metal, and ChemDraw draws no style on it.
    """
    atoms = list(ligand_atoms)
    x, y = (sum(atom[k] for atom in atoms) / len(atoms) for k in (1, 2))
    node = ET.Element("n", {"id": str(node_id), "p": f"{x:.2f} {y:.2f}", "NodeType": "MultiAttachment",
                            "Attachments": " ".join(str(atom[0]) for atom in atoms)})
    bond = ET.Element("b", {"id": str(bond_id), "B": str(node_id), "E": str(metal_id)})
    if order == "dative":
        bond.set("Order", "dative")
    if display:
        bond.set("Display", str(display))
    return node, bond


def label_issues(fragment: ET.Element, fragment_id: Optional[str] = None) -> list:
    """Atom labels of one structure that run into each other or into its bonds."""
    fragment_id = fragment_id if fragment_id is not None else fragment.get("id")
    labelled = label_boxes(fragment, glyph=True)
    issues: list = []
    for (first, a), (second, b) in combinations(labelled, 2):
        if (max(a[0], b[0]) - min(a[2], b[2]) < LABEL_CLEARANCE
                and max(a[1], b[1]) - min(a[3], b[3]) < LABEL_CLEARANCE):
            issues.append({
                "kind": "label_clash",
                "ids": [fragment_id],
                "atoms": [first.get("id"), second.get("id")],
                "message": f"Two atom labels of fragment {fragment_id} run into each other.",
            })
    points = {n.get("id"): (float(p[0]), float(p[1])) for n in fragment.findall("n")
              if len(p := n.get("p", "").split()) >= 2}
    bonds = [(b.get("id"), b.get("B"), b.get("E")) for b in fragment.findall("b")
             if b.get("B") in points and b.get("E") in points]
    if not bonds:
        return issues
    arrows = {b.get("id") for b in fragment.findall("b") if b.get("Order") == "dative"}
    centres = {n.get("id") for n in fragment.findall("n") if n.get("NodeType") == "MultiAttachment"}
    around: dict = {}
    for _, begin, end in bonds:
        around.setdefault(begin, set()).add(end)
        around.setdefault(end, set()).add(begin)
    lengths = sorted(math.dist(points[begin], points[end]) for _, begin, end in bonds)
    bond_length = lengths[len(lengths) // 2]
    metals = {n.get("id") for n in fragment.findall("n")
              if n.get("id") in around and int(n.get("Element") or 6) not in NONMETALS}
    from .depiction_geometry import ring_systems

    lettered = {atom.get("id") for atom, _ in labelled}  # a bond stops at the label of its own atom
    systems = [{atom for k in edges for atom in bonds[k][1:]} for edges in ring_systems([b[1:] for b in bonds])]

    def reads_as_bonded(ident: str, box, begin: str, end: str) -> bool:
        """The bond's bare end is no neighbour of the label's atom, yet touches the label or stands on the atom."""
        if end in centres or end in lettered or end in around.get(ident, ()) or any(ident in system and end in system for system in systems):
            return False
        a, b = points[begin], points[end]
        length = math.dist(a, b) or 1.0
        touch, near = (METAL_TOUCH, METAL_NEAR) if ident in metals else (LABEL_TOUCH, LABEL_NEAR)
        beyond = tuple(q + (q - p) * touch / length for p, q in zip(a, b))
        return math.dist(b, points[ident]) < near * min(bond_length, ACS_BOND_LENGTH) or segment_hits_box(b, beyond, box)

    boxes = {}
    for atom, box in labelled:
        ident = atom.get("id")
        boxes[ident] = box
        inner = pad_box(box, -LABEL_BOND_INSET)
        if ident not in points or inner[0] >= inner[2] or inner[1] >= inner[3]:
            continue
        around_label = pad_box((min(box[0], points[ident][0]), min(box[1], points[ident][1]),
                                max(box[2], points[ident][0]), max(box[3], points[ident][1])), ACS_BOND_LENGTH)
        for bond_id, begin, end in bonds:
            if ident in (begin, end) or not segment_hits_box(points[begin], points[end], around_label):
                continue
            across = segment_hits_box(points[begin], points[end], inner)
            if across or reads_as_bonded(ident, box, begin, end) or reads_as_bonded(ident, box, end, begin):
                issues.append({
                    "kind": "label_bond_clash",
                    "ids": [fragment_id],
                    "atoms": [ident],
                    "bond": bond_id,
                    "message": f"An atom label of fragment {fragment_id} sits on one of its bonds." if across else
                               f"A bond of fragment {fragment_id} ends at the label of an atom it is not bonded to.",
                })
    charges = {n.get("id"): abs(int(n.get("Charge") or 0)) for n in fragment.findall("n")}

    def covered(a, b, ident: str):
        """The part of the line a-b under the atom's label; a metal's charge stands higher than the letters."""
        x1, y1, x2, y2 = boxes[ident]
        parts = [_part_in_box(a, b, boxes[ident])]
        if ident in metals and charges[ident]:
            width = LABEL_CHAR_WIDTH * (1 if charges[ident] == 1 else 2)
            parts.append(_part_in_box(a, b, (x2 - width, y1 - CHARGE_RISE, x2 + 1.0, y2)))
        parts = [part for part in parts if part]
        return (min(p[0] for p in parts), max(p[1] for p in parts)) if parts else None

    for bond_id, begin, end in bonds:
        if begin not in boxes or end not in boxes:
            continue
        a, b = points[begin], points[end]
        first, last = covered(a, b, begin), covered(a, b, end)
        if first and last and (last[0] - first[1]) * math.dist(a, b) < (
                MIN_VISIBLE_ARROW if bond_id in arrows else MIN_VISIBLE_BOND):
            issues.append({
                "kind": "hidden_bond",
                "ids": [fragment_id],
                "atoms": [begin, end],
                "bond": bond_id,
                "message": f"A bond of fragment {fragment_id} is covered by the labels at its two ends.",
            })
    return issues


def _shared_lines(fragment: ET.Element, points: dict, declared: dict, near: float, belts: list) -> int:
    """Bonds drawn along another bond of the same atom, the line to an eta-n ligand included.

    Two bonds of one of the ``belts`` (sets of bond ids) may line up in perspective.
    """
    centres = {n.get("id"): (tuple(map(float, n.get("p").split()[:2])), set((n.get("Attachments") or "").split()))
               for n in fragment.findall("n") if n.get("NodeType") == "MultiAttachment" and n.get("p")}
    places = {**points, **{ident: at for ident, (at, _) in centres.items()}}
    bonds = [(b.get("id"), b.get("B"), b.get("E")) for b in fragment.findall("b")
             if b.get("B") in places and b.get("E") in places]
    leaving: dict = {}
    for bond_id, a, b in bonds:
        for start, end in ((a, b), (b, a)):
            dx, dy = places[end][0] - places[start][0], places[end][1] - places[start][1]
            if math.hypot(dx, dy) >= near:
                leaving.setdefault(start, []).append((bond_id, math.degrees(math.atan2(dy, dx))))
    count = 0
    for rays in leaving.values():
        for (first, one), (second, two) in combinations(rays, 2):
            if (abs((one - two + 180.0) % 360.0 - 180.0) < SAME_LINE_ANGLE
                    and second not in declared.get(first, ()) and first not in declared.get(second, ())
                    and not any(first in belt and second in belt for belt in belts)):
                count += 1
    return count


def back_to_front(bonds: list) -> list:
    """The order in which to draw bond dicts: a bond comes after those it is ``in_front_of``.

    Bonds that no crossing concerns keep their places; so do bonds that pass over each other in a circle.
    """
    number = {b["index"]: k for k, b in enumerate(bonds) if "index" in b}
    behind = {k: sorted(number[i] for i in b["in_front_of"] if i in number)
              for k, b in enumerate(bonds) if b.get("in_front_of")}
    order: list = []
    seen: set = set()

    def draw(k: int) -> None:
        if k not in seen:
            seen.add(k)
            for other in behind.get(k, ()):
                draw(other)
            order.append(k)

    for k in range(len(bonds)):
        draw(k)
    return order


def declare_crossing_bonds(lines: list, bonds: list, written: dict) -> None:
    """Write ``CrossingBonds`` on both bonds of every crossing; ChemDraw then leaves a gap in the one drawn first.

    ``written`` maps the index of a bond dict to its line in ``lines`` and its XML id.
    """
    partners: dict = {}
    for b in bonds:
        for other in b.get("in_front_of") or ():
            if other in written:
                partners.setdefault(b["index"], []).append(other)
                partners.setdefault(other, []).append(b["index"])
    for index, others in partners.items():
        line, _ = written[index]
        refs = " ".join(str(written[other][1]) for other in others)
        lines[line] = lines[line][:-2] + f' CrossingBonds="{refs}"/>'


def crossing_issues(fragment: ET.Element, fragment_id: Optional[str] = None, disks=()) -> list:
    """What makes the skeleton of one structure read as another (see :mod:`.depiction_geometry`).

    ``bond_overlap``: parts drawn across each other, atoms on the same spot, or two bonds that leave an
    atom along one line, the line to a ring centroid (an eta-n ligand) included. Two bonds may cross
    when a bridge is drawn over its own ring system, or when the file declares which one is in front
    (``CrossingBonds``), as a belt or cage in perspective does. ``distorted_skeleton``: bonds or small
    rings so out of shape that they are lost. Bonds to a ring centroid may cross the ring.
    ``disks`` are filled circles ``(x, y, radius)`` of the page: two bonded atoms on one spot under a disk,
    the two carbons of a Newman projection, count as one atom.
    """
    from .depiction_geometry import Skeleton, ring_systems

    fragment_id = fragment_id if fragment_id is not None else fragment.get("id")
    points = {n.get("id"): (float(p[0]), float(p[1])) for n in fragment.findall("n")
              if len(p := n.get("p", "").split()) >= 2
              and n.get("NodeType") not in ("MultiAttachment", "VariableAttachment", "ExternalConnectionPoint")}
    bonds = [b for b in fragment.findall("b")
             if b.get("B") in points and b.get("E") in points and b.get("B") != b.get("E")]
    if not bonds:
        return []
    hidden = {}
    for b in list(bonds):
        front, rear = b.get("B"), b.get("E")
        if math.dist(points[front], points[rear]) < 0.1 and any(
                math.dist(points[front], disk[:2]) <= disk[2] for disk in disks):
            hidden[rear] = front
            bonds.remove(b)
    atom = {ident: k for k, ident in enumerate(ident for ident in points if ident not in hidden)}
    atom.update({rear: atom[front] for rear, front in hidden.items() if front in atom})
    number = {b.get("id"): k for k, b in enumerate(bonds)}
    pairs = [(atom[b.get("B")], atom[b.get("E")]) for b in bonds]
    metals = {atom[n.get("id")] for n in fragment.findall("n")
              if n.get("id") in atom and int(n.get("Element") or 6) not in NONMETALS}
    skeleton = Skeleton(len(points) - len(hidden), pairs,
                        [(k, number[other]) for k, b in enumerate(bonds)
                         for other in (b.get("CrossingBonds") or "").split() if other in number],
                        elastic=[k for k, pair in enumerate(pairs) if metals & {*pair}])
    places = [at for ident, at in points.items() if ident not in hidden]
    found = skeleton.measure(places)
    lengths = sorted(math.dist(places[a], places[b]) for a, b in pairs)
    declared = {b.get("id"): (b.get("CrossingBonds") or "").split() for b in bonds}
    same_line = _shared_lines(fragment, points, declared, COINCIDENT_ATOMS * lengths[len(lengths) // 2],
                              [{bonds[k].get("id") for k in edges} for edges in ring_systems(pairs)])
    issues = []
    if found.crossings or found.stacked or same_line:
        issues.append({
            "kind": "bond_overlap",
            "ids": [fragment_id],
            "crossings": found.crossings,
            "stacked_atoms": found.stacked,
            "same_line": same_line,
            "message": f"Parts of structure {fragment_id} are drawn on top of each other "
                       f"({found.crossings} bond crossings, {found.stacked} atoms on the same spot, "
                       f"{same_line} bonds along another bond). Contract bulky groups or arrange the "
                       "structure in ChemDraw.",
        })
    # A label on a bond that is not its own is reported by label_issues.
    bare = [n.find("t") is None for n in fragment.findall("n") if n.get("id") in atom]
    lost = {"atoms_on_other_bonds": sum(bare[k] for k in found.atoms_on_bonds), "collapsed_bonds": found.squeezed,
            "stretched_bonds": found.stretched, "flattened_rings": found.flat_rings}
    if any(lost.values()):
        issues.append({
            "kind": "distorted_skeleton",
            "ids": [fragment_id],
            **lost,
            "message": f"The skeleton of structure {fragment_id} is too distorted to read ("
                       + ", ".join(f"{count} {name.replace('_', ' ')}" for name, count in lost.items() if count)
                       + "). Arrange the structure in ChemDraw.",
        })
    return issues


def drawn_fragment_bbox(
    frag: ET.Element,
) -> Optional[Tuple[float, float, float, float]]:
    """Box around what a <fragment> draws: its atoms and their labels.

    Covers each direct-child atom ``p`` (connection points excluded) and every
    label ``<t>`` on those atoms (see :func:`label_boxes`): an OH or Br reaches
    past its atom.  Unlike a fixed margin around the atoms, it does not reach
    into neighbouring objects.
    """
    xs: list[float] = []
    ys: list[float] = []
    for n in frag.findall("n"):
        parts = n.get("p", "").split()
        if n.get("NodeType") != "ExternalConnectionPoint" and len(parts) >= 2:
            xs.append(float(parts[0]))
            ys.append(float(parts[1]))
    if not xs:
        return None
    for _, (x1, y1, x2, y2) in label_boxes(frag):
        xs += [x1, x2]
        ys += [y1, y2]
    for x, y in electron_dots(frag):
        xs += [x - 1.0, x + 1.0]
        ys += [y - 1.0, y + 1.0]
    return min(xs), min(ys), max(xs), max(ys)


def electron_dots(frag: ET.Element) -> list:
    """Corners of the electron symbols drawn inside a <fragment>."""
    boxes = [[float(v) for v in g.get("BoundingBox", "").split()] for g in frag.findall("graphic")
             if g.get("SymbolType") in ("Electron", "LonePair")]
    return [point for b in boxes if len(b) >= 4 for point in ((b[0], b[1]), (b[2], b[3]))]


def fragment_centroid(frag: ET.Element) -> Optional[Tuple[float, float]]:
    """Center point of :func:`fragment_bbox`.

    Returns ``(cx, cy)`` or *None* when no bbox can be computed.
    """
    bbox = fragment_bbox(frag)
    if bbox is None:
        return None
    return (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0


def fragment_bottom_has_hanging_label(frag: ET.Element) -> bool:
    """True if the bottommost atom has a label that hangs below it.

    In ChemDraw, when N (Element=7) or P (Element=15) is the bottommost
    atom of a fragment and has only 2 or fewer explicit bonds, the
    implicit H is rendered as a vertical stack (N above, H below).
    This causes the label to extend below the atom coordinate.

    Returns *True* when extra gap is needed below this fragment.
    """
    HANGING_ELEMENTS = {"7", "15"}

    atoms: list[tuple[ET.Element, float]] = []  # (node, y)
    for n in frag.findall("n"):
        p = n.get("p")
        if p:
            parts = p.split()
            if len(parts) >= 2:
                atoms.append((n, float(parts[1])))

    if not atoms:
        return False

    max_y = max(a[1] for a in atoms)

    for n, y in atoms:
        if y < max_y - 1.0:
            continue
        if n.get("Element", "") not in HANGING_ELEMENTS:
            continue

        node_id = n.get("id", "")
        bond_count = 0
        for b in frag.findall("b"):
            if b.get("B") == node_id or b.get("E") == node_id:
                bond_count += 1

        if bond_count <= 2:
            return True

    return False


def fragment_bbox_with_label_extension(
    frag: ET.Element,
) -> Optional[Tuple[float, float, float, float]]:
    """Atom-only bounding box with hanging-label extension.

    Delegates to :func:`fragment_bbox` for the base bbox, then extends
    ``max_y`` by :data:`constants.LAYOUT_HANGING_LABEL_GAP` (+16 pt) when
    :func:`fragment_bottom_has_hanging_label` is True.

    This accounts for N-H / P-H labels that render as a vertical stack
    below the atom coordinate in ChemDraw.
    """
    bbox = fragment_bbox(frag)
    if bbox is None:
        return None
    min_x, min_y, max_x, max_y = bbox
    if fragment_bottom_has_hanging_label(frag):
        max_y += LAYOUT_HANGING_LABEL_GAP
    return (min_x, min_y, max_x, max_y)


# ---------------------------------------------------------------------------
# Text geometry
# ---------------------------------------------------------------------------

def recompute_text_bbox(t_elem: ET.Element) -> None:
    """Recompute and set BoundingBox on a ``<t>`` element.

    Uses the ``p`` attribute (anchor position) and aggregated ``<s>``
    text content to estimate bounds.  Char width 5.8 pt (Arial 10 pt),
    line height 12 pt.  Handles multi-line text and Left/Center/Right
    justification.
    """
    p = t_elem.get("p", "")
    if not p:
        return
    parts = [float(v) for v in p.split()]
    if len(parts) < 2:
        return
    px, py = parts[0], parts[1]

    text_content = "".join(s.text or "" for s in t_elem.iter("s"))
    lines = text_content.split("\n") if "\n" in text_content else [text_content]
    max_line_len = max((len(l) for l in lines), default=0)
    n_lines = max(1, len(lines))

    char_w = 5.8
    line_h = 12.0
    w = max_line_len * char_w
    h = n_lines * line_h  # noqa: F841  (kept for clarity)

    just = t_elem.get(
        "CaptionJustification", t_elem.get("Justification", "Left")
    )
    if just == "Center":
        x1 = px - w / 2.0
        x2 = px + w / 2.0
    elif just == "Right":
        x1 = px - w
        x2 = px
    else:  # Left (default)
        x1 = px
        x2 = px + w

    y1 = py - line_h                              # ascender above baseline
    y2 = py + (n_lines - 1) * line_h + 3.0        # descender below last

    t_elem.set("BoundingBox", f"{x1:.2f} {y1:.2f} {x2:.2f} {y2:.2f}")


# ---------------------------------------------------------------------------
# ID map
# ---------------------------------------------------------------------------

def build_id_map(parent: ET.Element) -> Dict[str, ET.Element]:
    """Build ``{id_string: element}`` map for all descendants with an
    ``id`` attribute.

    This is **recursive** — it walks the entire subtree via
    ``parent.iter()``, so nested elements at any depth are included.

    Note: ``reaction_cleanup._build_id_map()`` is intentionally
    **shallow** (direct children only via ``for el in page``).
    The two are NOT interchangeable.
    """
    m: Dict[str, ET.Element] = {}
    for el in parent.iter():
        eid = el.get("id", "")
        if eid:
            m[eid] = el
    return m


def page_objects(parent: ET.Element) -> Iterator[ET.Element]:
    """The objects drawn on a page in document order, taken out of their
    ``<group>`` elements.  Grouping (Object > Group) is an editing
    convenience; nested ``<fragment>`` elements stay inside their molecule."""
    for el in parent:
        if el.tag == "group":
            yield from page_objects(el)
        else:
            yield el


# ---------------------------------------------------------------------------
# Arrow geometry
# ---------------------------------------------------------------------------

def arrow_style(arrow: ET.Element) -> str:
    """What an ``<arrow>`` (or an old ``<graphic>`` arrow) says, in the words
    the renderer accepts: ``solid``, ``dashed``, ``failed``, ``reversible``,
    ``resonance`` or ``retrosynthetic``.  The inverse of the renderer's
    ``_build_arrow``."""
    line = (arrow.get("LineType") or "").lower()
    shape = (arrow.get("ArrowheadType") or "").lower()
    head = (arrow.get("ArrowheadHead") or "").lower()
    tail = (arrow.get("ArrowheadTail") or "").lower()
    legacy = (arrow.get("ArrowType") or "").lower()
    if (arrow.get("NoGo") or "None") != "None":
        return "failed"
    if "retro" in legacy or (shape == "angle" and "double" in line):
        return "retrosynthetic"
    if "equilibrium" in legacy or head.startswith("half"):
        return "reversible"
    if "resonance" in legacy or (head == "full" and tail == "full"):
        return "resonance"
    if "dash" in line or "dot" in line or shape == "dashed":
        return "dashed"
    return "solid"


def arc_points(arc: Tuple[float, float, float, float], tail: Tuple[float, float],
               count: int = 24) -> List[Tuple[float, float]]:
    """Points along a clockwise arc (centre x, centre y, radius, degrees) from its tail."""
    x, y, r, degrees = arc
    start = math.atan2(tail[1] - y, tail[0] - x)
    turns = [start + math.radians(degrees) * i / count for i in range(count + 1)]
    return [(x + r * math.cos(t), y + r * math.sin(t)) for t in turns]


def arrow_endpoints(
    arrow: ET.Element,
) -> Tuple[float, float, float, float]:
    """Return ``(tail_x, tail_y, head_x, head_y)`` from an arrow element.

    Reads ``Head3D`` and ``Tail3D`` attributes first, falling back to
    ``BoundingBox``.  Returns a default (450, 250, 550, 250) if neither
    is available.
    """
    head = arrow.get("Head3D", "")
    tail = arrow.get("Tail3D", "")
    if head and tail:
        hp = [float(v) for v in head.split()]
        tp = [float(v) for v in tail.split()]
        return tp[0], tp[1], hp[0], hp[1]
    # Fallback: BoundingBox
    bb = arrow.get("BoundingBox", "")
    if bb:
        vals = [float(v) for v in bb.split()]
        return vals[0], (vals[1] + vals[3]) / 2, vals[2], (vals[1] + vals[3]) / 2
    return 450.0, 250.0, 550.0, 250.0


# ---------------------------------------------------------------------------
# CDXML IO
# ---------------------------------------------------------------------------

def get_text_content(t_elem: ET.Element) -> str:
    """Extract concatenated text from all <s> children of a <t> element."""
    parts = []
    for s in t_elem.iter("s"):
        if s.text:
            parts.append(s.text)
    return "".join(parts).strip()


def parse_cdxml(path: str) -> ET.ElementTree:
    """Parse a CDXML file, returning an :class:`~xml.etree.ElementTree.ElementTree`."""
    return ET.parse(path)


def write_cdxml(tree: ET.ElementTree, path: str) -> None:
    """Write *tree* to *path*, re-inserting the DOCTYPE declaration.

    ``ElementTree.write()`` drops the DOCTYPE.  This function writes
    the XML first, then patches the file to re-add it and strip any
    ``ns0:`` namespace prefixes.
    """
    tree.write(path, xml_declaration=True, encoding="UTF-8")

    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    if "<!DOCTYPE" not in content:
        content = content.replace(
            "?>",
            '?>\n<!DOCTYPE CDXML SYSTEM "http://www.cambridgesoft.com/xml/cdxml.dtd" >',
            1,
        )

    # Strip namespace prefixes that ElementTree may inject
    content = content.replace("ns0:", "").replace(":ns0", "")

    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("cdxml_utils self-test\n" + "=" * 40)

    # Minimal fragment with 3 atoms and 2 bonds
    xml_str = """\
    <fragment id="100">
      <n id="1" p="100 200" Element="6" />
      <n id="2" p="120 180" Element="7" NumHydrogens="1" />
      <n id="3" p="140 200" />
      <b id="10" B="1" E="2" />
      <b id="11" B="2" E="3" />
    </fragment>"""
    frag = ET.fromstring(xml_str)

    # fragment_bbox
    bbox = fragment_bbox(frag)
    assert bbox is not None, "bbox should not be None"
    assert bbox == (100.0, 180.0, 140.0, 200.0), f"unexpected bbox: {bbox}"
    print(f"  fragment_bbox:    {bbox}  OK")

    # fragment_centroid
    c = fragment_centroid(frag)
    assert c is not None
    assert c == (120.0, 190.0), f"unexpected centroid: {c}"
    print(f"  fragment_centroid: {c}  OK")

    # hanging label — atom 2 (N, Element=7) is NOT bottommost (y=180 < 200)
    assert not fragment_bottom_has_hanging_label(frag), "should be False"
    print("  hanging_label (no):  OK")

    # Fragment where N IS bottommost
    xml_hang = """\
    <fragment id="200">
      <n id="1" p="100 180" />
      <n id="2" p="120 200" Element="7" />
      <b id="10" B="1" E="2" />
    </fragment>"""
    frag_hang = ET.fromstring(xml_hang)
    assert fragment_bottom_has_hanging_label(frag_hang), "should be True"
    print("  hanging_label (yes): OK")

    # Empty fragment — no atoms
    frag_empty = ET.fromstring('<fragment id="300" />')
    assert fragment_bbox(frag_empty) is None, "empty frag should return None"
    assert fragment_centroid(frag_empty) is None
    print("  empty fragment:      OK")

    # recompute_text_bbox
    t_xml = '<t id="50" p="100 200"><s>Hello</s></t>'
    t_el = ET.fromstring(t_xml)
    recompute_text_bbox(t_el)
    bb = t_el.get("BoundingBox")
    assert bb is not None, "BoundingBox should be set"
    vals = [float(v) for v in bb.split()]
    assert len(vals) == 4
    print(f"  recompute_text_bbox: {bb}  OK")

    # build_id_map
    page_xml = '<page><n id="1" /><n id="2"><n id="3" /></n></page>'
    page = ET.fromstring(page_xml)
    m = build_id_map(page)
    assert "1" in m and "2" in m and "3" in m, f"missing ids: {set(m)}"
    print(f"  build_id_map:      {len(m)} entries  OK")

    print("\nAll tests passed.")
