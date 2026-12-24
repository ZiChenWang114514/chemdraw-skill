"""Pure-Python deterministic 2D conformer and perspective projection generators for CDXML.

Provides exact parametric coordinate and CDXML fragment/graphic builders for:
  - chair_cyclohexane (chair1 and ring-flipped chair2 with vertical axial and parallel equatorial vectors)
  - newman_projection (staggered and eclipsed with circle graphic and perimeter-clipped rear spokes)
  - haworth_pyranose (alpha/beta 6-membered perspective pyranose ring with a bold front edge)
  - fischer_projection (orthogonal Fischer cross backbone)
  - bicyclic_cage (norbornane, bicyclo_222, and adamantane with CrossingBonds)
  - build_conformer_cdxml (dispatcher to full ACS 1996 CDXML document)
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Mapping, Sequence
from xml.sax.saxutils import escape as xml_escape, quoteattr

from ..cdxml_utils import incident_vectors, literal_label_display
from ..cdxml_builder import _IDGen, _build_abbrev_inner_fragment
from ..option_errors import unknown_keys_error


_SIMPLE_ELEMENTS: dict[str, int] = {
    "H": 1,
    "B": 5,
    "C": 6,
    "N": 7,
    "O": 8,
    "F": 9,
    "Si": 14,
    "P": 15,
    "S": 16,
    "Cl": 17,
    "Br": 35,
    "I": 53,
}


def _runs_xml(label: str, font: int = 3, size: int = 10) -> str:
    """Format a chemical label with subscripted digits as CDXML <s> runs."""
    parts = re.split(r"(?<=[A-Za-z\)])(\d+)", label)
    out: list[str] = []
    for idx, piece in enumerate(parts):
        if not piece:
            continue
        face = 32 if (idx % 2 == 1 and piece.isdigit()) else 0
        out.append(
            f'<s font="{font}" size="{size}" color="0" face="{face}">{xml_escape(piece)}</s>'
        )
    if not out:
        out.append(f'<s font="{font}" size="{size}" color="0" face="0">{xml_escape(label)}</s>')
    return "".join(out)


# Labels that are one heavy atom plus hydrogens: written as a plain element node.
_HYDRIDE_LABELS: dict[str, tuple[int, int]] = {
    "OH": (8, 1), "NH2": (7, 2), "SH": (16, 1), "Me": (6, 3), "CH3": (6, 3), "NH": (7, 1),
}

# Every expansion starts at the atom bonded to the rest of the projection.
_ABBREVIATION_SMILES: dict[str, str] = {
    "CH2OH": "CO", "CHO": "C=O", "COOH": "C(=O)O", "CO2H": "C(=O)O",
    "CO2Me": "C(=O)OC", "OMe": "OC", "OAc": "OC(C)=O", "NHAc": "NC(C)=O",
    "Et": "CC", "iPr": "C(C)C", "tBu": "C(C)(C)C", "Ph": "c1ccccc1", "CN": "C#N",
    "CH2OAc": "COC(C)=O", "CH2NH2": "CN", "OBn": "OCc1ccccc1",
}

# ChemDraw lays these tokens out from their attachment atom. Accept the displayed
# spelling of a known template substituent as input without reordering arbitrary nicknames.
_ATTACHMENT_FIRST = {
    "HO": "OH", "H2N": "NH2", "HS": "SH", "H3C": "CH3", "HOCH2": "CH2OH",
    "OHC": "CHO", "HOOC": "COOH", "MeO2C": "CO2Me", "MeO": "OMe",
    "AcO": "OAc", "AcHN": "NHAc", "NC": "CN", "BnO": "OBn",
}
_ATTACHMENT_LAST = {last: first for first, last in _ATTACHMENT_FIRST.items()}

# A substituent bond of a chair or Haworth formula carries the stereochemistry of the file but is
# drawn as a plain line, as chemists draw it: a wedge this narrow, or a hash this dense, prints as one.
_PLAIN_STEREO = {"bold_width": 0.4, "hash_spacing": 0.5}


def _label_width(label: str) -> float:
    """Printed width of a 10 pt label, to the point or so."""
    return sum(5.0 if ch.isdigit() else 7.5 if ch.isupper() else 5.5 for ch in label)


def _checked_substituents(substituents: Any, positions: Sequence[int], keys: Mapping[str, str]) -> dict[int, dict[str, str]]:
    """``{position: {key: label}}``; ``keys`` maps every accepted spelling to its main one."""
    if not isinstance(substituents, Mapping):
        raise ValueError(f"substituents must map ring positions to labels, got {substituents!r}")
    checked: dict[int, dict[str, str]] = {}
    for raw_pos, entry in substituents.items():
        if str(raw_pos) not in {str(p) for p in positions}:
            raise ValueError(f"No substituent position {raw_pos!r}; accepted: {list(positions)}")
        if not isinstance(entry, Mapping):
            raise ValueError(f"Position {raw_pos} needs {{key: label}} with a key of {sorted(keys)}, got {entry!r}")
        if set(entry) - set(keys):
            raise unknown_keys_error(entry, keys, f"keys at position {raw_pos}")
        labels = checked.setdefault(int(raw_pos), {})
        for key, label in entry.items():
            label = str(label or "").strip()
            if label and labels.setdefault(keys[key], label) != label:
                raise ValueError(f"Ring position {raw_pos} has conflicting {key} substituents")
    return checked


def _segments_intersect(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    """Return True if open segment AB strictly intersects open segment CD."""
    def ccw(p1: tuple[float, float], p2: tuple[float, float], p3: tuple[float, float]) -> float:
        return (p2[0] - p1[0]) * (p3[1] - p1[1]) - (p2[1] - p1[1]) * (p3[0] - p1[0])

    d1 = ccw(a, b, c)
    d2 = ccw(a, b, d)
    d3 = ccw(c, d, a)
    d4 = ccw(c, d, b)
    return (d1 * d2 < -1e-6) and (d3 * d4 < -1e-6)


def _build_fragment_and_cdxml(
    atoms: list[dict[str, Any]],
    bonds: list[dict[str, Any]],
    *,
    graphics_xml: list[str] | None = None,
    bond_length: float = 14.4,
    start_id: int = 1000,
) -> tuple[str, str, dict[int, int], dict[int, int]]:
    """Build `<fragment>` XML and full ACS 1996 `<CDXML>` document from atom/bond dicts."""
    ids = _IDGen(start_id + 1)
    next_id = ids.next

    frag_id = next_id()
    xs = [float(a["x"]) for a in atoms] if atoms else [0.0]
    ys = [float(a["y"]) for a in atoms] if atoms else [0.0]
    pad = 12.0
    bb_x1, bb_y1 = min(xs) - pad, min(ys) - pad
    bb_x2, bb_y2 = max(xs) + pad, max(ys) + pad

    atom_id_map: dict[int, int] = {}
    bond_id_map: dict[int, int] = {}

    for a in atoms:
        atom_id_map[int(a["index"])] = next_id()
    for b in bonds:
        bond_id_map[int(b["index"])] = next_id()

    frag_lines: list[str] = [
        f'<fragment id="{frag_id}" BoundingBox="{min(xs):.2f} {min(ys):.2f} {max(xs):.2f} {max(ys):.2f}" Z="{next_id()}">'
    ]

    vectors = incident_vectors(atoms, bonds)
    for a in atoms:
        idx = int(a["index"])
        aid = atom_id_map[idx]
        ax = float(a["x"])
        ay = float(a["y"])
        sym = str(a.get("symbol", "C"))
        show_label = bool(a.get("show_label", sym != "C"))
        z_atom = next_id()
        attrs = [f'id="{aid}"', f'p="{ax:.2f} {ay:.2f}"', f'Z="{a.get("z", z_atom)}"']

        if not show_label and sym == "C":
            frag_lines.append(f'<n {" ".join(attrs)}/>')
            continue

        inner_xml = ""
        just = str(a.get("justification", "Left"))
        if not a.get("generic"):
            sym = _ATTACHMENT_FIRST.get(sym, sym)
        if sym in _SIMPLE_ELEMENTS and not a.get("generic"):
            el_num = _SIMPLE_ELEMENTS[sym]
            nh = int(a.get("num_hydrogens", 0))
            attrs.append(f'Element="{el_num}"')
            attrs.append(f'NumHydrogens="{nh}"')
        elif sym in _HYDRIDE_LABELS and not a.get("generic"):
            el_num, nh = _HYDRIDE_LABELS[sym]
            attrs.append(f'Element="{el_num}"')
            attrs.append(f'NumHydrogens="{nh}"')
        elif sym in _ABBREVIATION_SMILES and not a.get("generic"):
            attrs.append('NodeType="Fragment"')
            inner_xml = _build_abbrev_inner_fragment(_ABBREVIATION_SMILES[sym], ax, ay, ids,
                                                     attachment_vector=vectors[idx][0])
        else:
            attrs.append('NodeType="GenericNickname"')
            attrs.append(f'GenericNickname={quoteattr(sym)}')
            just = literal_label_display(vectors[idx])
            attrs.append(f'LabelDisplay="{just}"')
        shown = sym
        if 'NodeType="GenericNickname"' not in attrs and all(abs(dx) < 0.2 * abs(dy) for dx, dy in vectors[idx]) \
                and vectors[idx]:
            # Beside a vertical bond ChemDraw stacks or centres a label unless it is told which way it reads.
            just = "Right" if a.get("reads_left") else "Left"
            attrs.append(f'LabelDisplay="{just}"')
            if a.get("reads_left"):
                shown = _ATTACHMENT_LAST.get(sym, sym)

        tid = next_id()
        lx = ax - 3.25
        ly = ay + 3.50
        w = max(6.0, len(sym) * 5.5)
        frag_lines.append(
            f'<n {" ".join(attrs)}>{inner_xml}'
            f'<t id="{tid}" p="{lx:.2f} {ly:.2f}" '
            f'BoundingBox="{lx:.2f} {ay - 7.5:.2f} {lx + w:.2f} {ay:.2f}" '
            f'LabelJustification="{just}" LabelAlignment="{just}">'
            f'{_runs_xml(shown)}</t></n>'
        )

    for b in bonds:
        b_idx = int(b["index"])
        bid = bond_id_map[b_idx]
        a1 = atom_id_map[int(b["atom1"])]
        a2 = atom_id_map[int(b["atom2"])]
        z_bond = next_id()
        attrs = [f'id="{bid}"', f'Z="{b.get("z", z_bond)}"', f'B="{a1}"', f'E="{a2}"']
        order = b.get("order", 1)
        if order in (2, "2"):
            attrs.append('Order="2"')
        elif order in (3, "3"):
            attrs.append('Order="3"')
        elif order == "dative":
            attrs.append('Order="dative"')

        display = b.get("display")
        if display:
            attrs.append(f'Display="{display}"')
        if b.get("bold_width") is not None:
            attrs.append(f'BoldWidth="{b["bold_width"]:g}"')
        if b.get("hash_spacing") is not None:
            attrs.append(f'HashSpacing="{b["hash_spacing"]:g}"')

        crossing = b.get("crossing_bonds") or []
        if crossing:
            crossed_xml_ids = " ".join(str(bond_id_map[int(c)]) for c in crossing if int(c) in bond_id_map)
            if crossed_xml_ids:
                attrs.append(f'CrossingBonds="{crossed_xml_ids}"')

        frag_lines.append(f'<b {" ".join(attrs)}/>')

    frag_lines.append("</fragment>")
    fragment_xml = "\n".join(frag_lines)

    page_items: list[str] = []
    if graphics_xml:
        page_items.extend(graphics_xml)
    page_items.append(fragment_xml)

    cdxml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE CDXML SYSTEM "http://www.cambridgesoft.com/xml/cdxml.dtd">\n'
        f'<CDXML BoundingBox="{bb_x1:.2f} {bb_y1:.2f} {bb_x2:.2f} {bb_y2:.2f}" '
        f'BondLength="{bond_length:g}" LabelFont="3" LabelSize="10" LabelFace="96" '
        'CaptionFont="3" CaptionSize="10" LineWidth="0.6" BoldWidth="2" HashSpacing="2.5" '
        'MarginWidth="1.6" BondSpacing="18" ChainAngle="120" LabelJustification="Auto" '
        'CaptionJustification="Left" color="0" bgcolor="1">'
        '<colortable>'
        '<color r="1" g="1" b="1"/>'
        '<color r="0" g="0" b="0"/>'
        '<color r="0.8392" g="0.9176" b="0.9725"/>'
        '</colortable>'
        '<fonttable>'
        '<font id="3" charset="iso-8859-1" name="Arial"/>'
        '<font id="5" charset="Unicode" name="SimSun"/>'
        '</fonttable>'
        '<page id="1">\n'
        + "\n".join(page_items)
        + "\n</page></CDXML>\n"
    )
    return fragment_xml, cdxml, atom_id_map, bond_id_map


def _mark_ring_faces(atoms, bonds, ring):
    """Store the face of every substituent bond (its ``up`` flag) of a perspective ring seen from above.

    One bond per centre carries the mark; it is a wedge or a hash as the projected angles need it, so the
    drawing stays as it is.
    """
    from rdkit import Chem

    n = len(ring)
    counterclockwise = sum(ring[k][0] * ring[(k + 1) % n][1] - ring[(k + 1) % n][0] * ring[k][1] for k in range(n)) < 0
    groups = {}
    for bond in bonds:
        if "up" in bond:
            groups.setdefault(bond["atom1"], []).append(bond)
    for position, substituents in groups.items():
        k = position - 1
        # In the order (previous ring atom, next ring atom, substituent, fourth ligand/H) the upper
        # face of a ring numbered counter-clockwise is clockwise.
        clockwise = substituents[0]["up"] == counterclockwise
        neighbours = [ring[(k - 1) % n], ring[(k + 1) % n]]
        for bond in substituents:
            atom = atoms[bond["atom2"] - 1]
            neighbours.append((atom["x"], atom["y"]))

        # WedgeBond uses local ligand order and the actual final XY geometry.
        # The placeholder neighbours are only used for this parity calculation.
        local = Chem.RWMol()
        center = Chem.Atom(6)
        center.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CW if clockwise
                           else Chem.ChiralType.CHI_TETRAHEDRAL_CCW)
        local.AddAtom(center)
        conf = Chem.Conformer(len(neighbours) + 1)
        conf.Set3D(False)
        conf.SetAtomPosition(0, (ring[k][0], -ring[k][1], 0))
        for x, y in neighbours:
            idx = local.AddAtom(Chem.Atom(0))
            local.AddBond(0, idx, Chem.BondType.SINGLE)
            conf.SetAtomPosition(idx, (x, -y, 0))
        local.UpdatePropertyCache(strict=False)
        stereo_bond = local.GetBondBetweenAtoms(0, 3)
        local.AddConformer(conf)
        Chem.WedgeBond(stereo_bond, 0, local.GetConformer())
        wedge = stereo_bond.GetBondDir() == Chem.BondDir.BEGINWEDGE
        substituents[0].update(_PLAIN_STEREO, display="WedgeBegin" if wedge else "WedgedHashBegin")


_CHAIR_KEYS = {"ax": "ax", "axial": "ax", "eq": "eq", "equatorial": "eq"}


def chair_cyclohexane(
    *,
    flip: bool = False,
    substituents: Mapping[int, Mapping[str, str]] | None = None,
    cx: float = 180.0,
    cy: float = 160.0,
    bond_length: float = 14.4,
) -> dict[str, Any]:
    """Generate a 6-membered chair cyclohexane (chair1 or ring-flipped chair2).

    Parameters
    ----------
    flip : bool
        When False (`chair1`), C1/C3/C5 are down-puckered (`+y` axial) and C2/C4/C6
        are up-puckered (`-y` axial). When True (`chair2`), puckers and axial vectors
        invert while opposite ring bonds remain strictly parallel. Both rings are numbered
        counter-clockwise, so exchanging ax and eq at every position keeps the compound.
    substituents : mapping of 1..6 -> {"ax": label, "eq": label}, optional
        Substituents placed along exact vertical axial or parallel equatorial vectors. An axial bond
        that passes a ring bond is lengthened until its label is clear of that bond.
    cx, cy : float
        Ring centroid in CDXML points.
    bond_length : float
        Substituent bond length in points (default 14.4); the ring bonds are 1.3 times as long, which
        keeps two neighbouring equatorial labels apart.
    """
    L = float(bond_length)
    ring = 1.3 * L
    sign_y = -1.0 if flip else 1.0

    # Three generator bond vectors (u = C1->C2, v = C2->C3, w = C3->C4) of one length.
    # Central symmetry guarantees opposite bonds (C4->C5 = -u, C5->C6 = -v, C6->C1 = -w)
    # are strictly parallel and equal in length.
    u = (ring * math.cos(math.radians(-70.0)), sign_y * ring * math.sin(math.radians(-70.0)))
    v = (ring * math.cos(math.radians(166.0)), sign_y * ring * math.sin(math.radians(166.0)))
    w = (ring * math.cos(math.radians(-166.0)), sign_y * ring * math.sin(math.radians(-166.0)))

    p1 = (cx - 0.5 * (u[0] + v[0] + w[0]), cy - 0.5 * (u[1] + v[1] + w[1]))
    p2 = (p1[0] + u[0], p1[1] + u[1])
    p3 = (p2[0] + v[0], p2[1] + v[1])
    p4 = (2.0 * cx - p1[0], 2.0 * cy - p1[1])
    p5 = (2.0 * cx - p2[0], 2.0 * cy - p2[1])
    p6 = (2.0 * cx - p3[0], 2.0 * cy - p3[1])
    # The other chair is the mirror image on the page, numbered the same way round.
    ring_coords: list[tuple[float, float]] = [p1, p6, p5, p4, p3, p2] if flip else [p1, p2, p3, p4, p5, p6]

    # Exact vertical axial vectors:
    # flip=False: C1, C3, C5 down (+L), C2, C4, C6 up (-L)
    # flip=True:  C1, C3, C5 up (-L), C2, C4, C6 down (+L)
    axial_vectors: dict[int, tuple[float, float]] = {}
    equatorial_vectors: dict[int, tuple[float, float]] = {}

    for k in range(6):
        pos = k + 1
        is_odd = (pos % 2 == 1)
        ay_dir = (1.0 if is_odd else -1.0) * sign_y
        axial_vectors[pos] = (0.0, ay_dir * L)

        # Equatorial vector is strictly parallel to the (k+1 -> k+2) and (k-1 -> k-2) ring bonds,
        # oriented outward from the ring centroid (cx, cy).
        b_start = ring_coords[(k + 1) % 6]
        b_end = ring_coords[(k + 2) % 6]
        dx = b_end[0] - b_start[0]
        dy = b_end[1] - b_start[1]
        norm = math.hypot(dx, dy) or 1.0
        ux, uy = dx / norm, dy / norm
        outward_x = ring_coords[k][0] - cx
        outward_y = ring_coords[k][1] - cy
        if ux * outward_x + uy * outward_y < 0.0:
            ux, uy = -ux, -uy
        equatorial_vectors[pos] = (ux * L, uy * L)

    atoms: list[dict[str, Any]] = []
    bonds: list[dict[str, Any]] = []
    for k, (rx, ry) in enumerate(ring_coords, start=1):
        atoms.append({"index": k, "symbol": "C", "x": rx, "y": ry, "ring_position": k})
    for k in range(6):
        bonds.append({
            "index": k + 1,
            "atom1": k + 1,
            "atom2": ((k + 1) % 6) + 1,
            "order": 1,
            "is_ring_bond": True,
        })

    if substituents:
        for pos, labels in _checked_substituents(substituents, range(1, 7), _CHAIR_KEYS).items():
            rx, ry = ring_coords[pos - 1]
            for key, vec in (("ax", axial_vectors[pos]), ("eq", equatorial_vectors[pos])):
                label = labels.get(key)
                if not label:
                    continue
                crossed = []
                for k in range(6) if key == "ax" else ():
                    (ax, ay), (bx, by) = ring_coords[k], ring_coords[(k + 1) % 6]
                    if (rx - ax) * (rx - bx) >= -1e-6:
                        continue
                    passed = ay + (rx - ax) * (by - ay) / (bx - ax) - ry
                    if passed * vec[1] > 0.0:
                        vec = (0.0, math.copysign(max(L, abs(passed) + 7.0), vec[1]))
                        crossed.append(k + 1)
                new_idx = len(atoms) + 1
                sx, sy = rx + vec[0], ry + vec[1]
                atoms.append({
                    "index": new_idx,
                    "symbol": label,
                    "x": sx,
                    "y": sy,
                    "show_label": True,
                    "attachment": key,
                    "ring_position": pos,
                    "reads_left": key == "ax" and pos == (5 if flip else 3),  # away from the axial bond of C1
                })
                bonds.append({
                    "index": len(bonds) + 1,
                    "atom1": pos,
                    "atom2": new_idx,
                    "order": 1,
                    "attachment": key,
                    "up": (axial_vectors[pos][1] < 0.0) == (key == "ax"),
                    "crossing_bonds": crossed,
                })

        _mark_ring_faces(atoms, bonds, ring_coords)

    fragment_xml, cdxml, _, _ = _build_fragment_and_cdxml(atoms, bonds, bond_length=L)
    return {
        "template": "chair",
        "conformation": "chair2" if flip else "chair1",
        "flip": bool(flip),
        "cx": float(cx),
        "cy": float(cy),
        "bond_length": L,
        "ring_coords": ring_coords,
        "axial_vectors": axial_vectors,
        "equatorial_vectors": equatorial_vectors,
        "atoms": atoms,
        "bonds": bonds,
        "fragment_xml": fragment_xml,
        "graphics_xml": [],
        "cdxml": cdxml,
    }


def newman_projection(
    *,
    conformation: str = "staggered",
    dihedral_offset: float | None = None,
    front: Sequence[str] = ("Me", "H", "H"),
    rear: Sequence[str] = ("Br", "H", "Me"),
    cx: float = 180.0,
    cy: float = 160.0,
    bond_length: float = 24.0,
) -> dict[str, Any]:
    """Generate a Newman projection (staggered or eclipsed) with circle graphic and perimeter-clipped rear spokes.

    The front and rear carbons are bonded. For a stereogenic projection the rear carbon
    is offset slightly inside the opaque disk to preserve tetrahedral parity on 2D exchange.
    Rear spokes sit beneath the disk and appear to start at its rim. ``conformation="eclipsed"`` uses a
    14 degree dihedral offset (reported as ``dihedral_offset``) rather than 0, so eclipsed rear
    bonds stay visible beside the front bonds; pass ``dihedral_offset=0`` for exact eclipsing.
    """
    if isinstance(front, str) or isinstance(rear, str) or len(front) != 3 or len(rear) != 3:
        raise ValueError("Newman projection requires a list of exactly 3 front and 3 rear substituents.")

    L = float(bond_length)
    R = 0.48 * L
    front_angles = (-90.0, 30.0, 150.0)
    if dihedral_offset is not None:
        offset = float(dihedral_offset)
    else:
        conf_norm = conformation.strip().lower()
        if conf_norm == "staggered":
            offset = 60.0
        elif conf_norm == "eclipsed":
            offset = 14.0
        else:
            raise ValueError(f"Unsupported Newman conformation: {conformation!r}")
    rear_angles = tuple(a + offset for a in front_angles)
    # Near an eclipsed arrangement the rear bonds are longer, so that their labels clear the front ones.
    rear_reach = L if 40.0 <= offset % 120.0 <= 80.0 else L + 13.0

    atoms: list[dict[str, Any]] = [
        {"index": 1, "symbol": "C", "x": float(cx), "y": float(cy), "role": "front_center"}
    ]
    bonds: list[dict[str, Any]] = []
    front_spoke_ends: list[tuple[float, float]] = []
    rear_spoke_starts: list[tuple[float, float]] = []
    rear_spoke_ends: list[tuple[float, float]] = []

    for theta_deg, label in zip(front_angles, front):
        rad = math.radians(theta_deg)
        ex = cx + L * math.cos(rad)
        ey = cy + L * math.sin(rad)
        front_spoke_ends.append((ex, ey))
        sub_idx = len(atoms) + 1
        atoms.append({
            "index": sub_idx,
            "symbol": str(label),
            "x": ex,
            "y": ey,
            "show_label": True,
            "role": "front_substituent",
            "reads_left": 0.0 < offset % 120.0 < 40.0,  # the top label, away from the rear bond beside it
            "angle_deg": theta_deg,
        })
        bonds.append({
            "index": len(bonds) + 1,
            "atom1": 1,
            "atom2": sub_idx,
            "order": 1,
            "role": "front_spoke",
        })

    # One real rear carbon behind the front carbon, bonded to it: the graph is a substituted
    # ethane. Rear spokes start at the rear carbon but are drawn beneath the filled disk, so
    # only the part outside the circle shows (the Newman convention).
    rear_idx = len(atoms) + 1
    atoms.append({
        "index": rear_idx, "symbol": "C", "x": float(cx), "y": float(cy),
        "show_label": False, "role": "rear_center", "z": 3,
    })
    bonds.append({
        "index": len(bonds) + 1, "atom1": 1, "atom2": rear_idx, "order": 1,
        "role": "front_rear", "z": 4,
    })
    for theta_deg, label in zip(rear_angles, rear):
        rad = math.radians(theta_deg)
        sx = cx + R * math.cos(rad)
        sy = cy + R * math.sin(rad)
        ex = cx + rear_reach * math.cos(rad)
        ey = cy + rear_reach * math.sin(rad)
        rear_spoke_starts.append((sx, sy))
        rear_spoke_ends.append((ex, ey))
        sub_idx = len(atoms) + 1
        atoms.append({
            "index": sub_idx,
            "symbol": str(label),
            "x": ex,
            "y": ey,
            "show_label": True,
            "role": "rear_substituent",
            "angle_deg": theta_deg,
        })
        bonds.append({
            "index": len(bonds) + 1,
            "atom1": rear_idx,
            "atom2": sub_idx,
            "order": 1,
            "role": "rear_spoke",
            "z": 5 + len(bonds),
        })

    # A zero-length axis cannot carry tetrahedral parity in a 2D structure file.
    # Offset the hidden rear atom towards its first spoke, keeping the projected
    # substituents and disk at their specified angles. Rotation about the axis
    # must preserve both configurations and swapping two ligands must invert one.
    front_chiral = len(set(front)) == 3
    rear_chiral = len(set(rear)) == 3
    if front_chiral or rear_chiral:
        angle = math.radians(rear_angles[0])
        atoms[rear_idx - 1]["x"] += L * math.cos(angle) / 24
        atoms[rear_idx - 1]["y"] += L * math.sin(angle) / 24
        if front_chiral:
            bonds[3]["display"] = "WedgedHashBegin"  # Hidden axis points away.
        if rear_chiral:
            bonds[4]["display"] = "WedgeBegin"
            # ChemDraw's wedge tip is 1.5 × BoldWidth. Match the ordinary
            # 0.6 pt spoke so the visible Newman projection uses a plain line.
            bonds[4]["bold_width"] = 0.4

    circle_graphic = (
        f'<graphic id="950" GraphicType="Oval" OvalType="Circle Filled" color="2" Z="100" '
        f'BoundingBox="{cx - R:.2f} {cy - R:.2f} {cx + R:.2f} {cy + R:.2f}" '
        f'Center3D="{cx:.2f} {cy:.2f} 0" MajorAxisEnd3D="{cx + R:.2f} {cy:.2f} 0" '
        f'MinorAxisEnd3D="{cx:.2f} {cy + R:.2f} 0"/>'
    )
    circle_outline_graphic = (
        f'<graphic id="951" GraphicType="Oval" OvalType="Circle" color="3" Z="101" '
        f'BoundingBox="{cx - R:.2f} {cy - R:.2f} {cx + R:.2f} {cy + R:.2f}" '
        f'Center3D="{cx:.2f} {cy:.2f} 0" MajorAxisEnd3D="{cx + R:.2f} {cy:.2f} 0" '
        f'MinorAxisEnd3D="{cx:.2f} {cy + R:.2f} 0"/>'
    )
    fragment_xml, cdxml, _, _ = _build_fragment_and_cdxml(
        atoms, bonds, graphics_xml=[circle_graphic, circle_outline_graphic], bond_length=L
    )
    return {
        "template": "newman",
        "conformation": conformation,
        "dihedral_offset": offset,
        "cx": float(cx),
        "cy": float(cy),
        "bond_length": L,
        "circle_radius": R,
        "front_angles": front_angles,
        "rear_angles": rear_angles,
        "front_spoke_ends": front_spoke_ends,
        "rear_spoke_starts": rear_spoke_starts,
        "rear_spoke_ends": rear_spoke_ends,
        "graphic_xml": circle_graphic,
        "graphics_xml": [circle_graphic, circle_outline_graphic],
        "atoms": atoms,
        "bonds": bonds,
        "fragment_xml": fragment_xml,
        "cdxml": cdxml,
    }


def haworth_pyranose(
    *,
    anomer: str | None = None,
    substituents: Mapping[int, Mapping[str, str]] | None = None,
    cx: float = 180.0,
    cy: float = 160.0,
    bond_length: float = 18.0,
) -> dict[str, Any]:
    """Generate a 6-membered Haworth perspective pyranose ring with vertical substituents.

    Without ``substituents`` the sugar is D-glucose. ``anomer`` (beta unless given) sets the OH on C1;
    with ``substituents`` it does so only when they leave position 1 out.
    """
    L = float(bond_length)
    anomer_norm = (anomer or "beta").strip().lower()
    if anomer_norm not in ("alpha", "beta"):
        raise ValueError(f"anomer must be 'alpha' or 'beta', got {anomer!r}")

    anomeric = {"up": "OH"} if anomer_norm == "beta" else {"down": "OH"}
    if substituents is None:
        sub_spec: Mapping[int, Mapping[str, str]] = {
            1: anomeric,
            2: {"down": "OH"},
            3: {"up": "OH"},
            4: {"down": "OH"},
            5: {"up": "CH2OH"},
        }
    else:
        sub_spec = _checked_substituents(substituents, range(1, 6), {"up": "up", "down": "down"})
        if anomer and 1 not in sub_spec:
            sub_spec = {1: anomeric, **sub_spec}

    # Ring vertices: C1 rightmost, C2 bottom-right, C3 bottom-left, C4 leftmost, C5 top-left, O6 top-right.
    # The up labels of C2 and C3 share the inside of the ring, which is made wide enough for both.
    inner_labels = [str(sub_spec.get(pos, {}).get("up", "")) for pos in (2, 3)]
    half = max(0.95 * L, sum(_label_width(text) for text in inner_labels) / 2.0 - 2.0)
    ring_coords: dict[int, tuple[float, float]] = {
        1: (cx + half + 0.95 * L, cy),
        2: (cx + half, cy + L),
        3: (cx - half, cy + L),
        4: (cx - half - 0.95 * L, cy),
        5: (cx - half, cy - L),
        6: (cx + half, cy - L),
    }

    atoms: list[dict[str, Any]] = []
    for pos in range(1, 7):
        rx, ry = ring_coords[pos]
        if pos == 6:
            atoms.append({
                "index": 6,
                "symbol": "O",
                "x": rx,
                "y": ry,
                "show_label": True,
                "num_hydrogens": 0,
                "ring_position": 6,
            })
        else:
            atoms.append({
                "index": pos,
                "symbol": "C",
                "x": rx,
                "y": ry,
                "show_label": False,
                "ring_position": pos,
            })

    # The bold front edge conveys perspective. A wedge on a ring edge also
    # assigns a stereocenter, including when that center has no up/down substituent.
    bonds: list[dict[str, Any]] = [
        {"index": 1, "atom1": 1, "atom2": 2, "order": 1, "is_ring_bond": True},
        {"index": 2, "atom1": 2, "atom2": 3, "order": 1, "display": "Bold", "is_ring_bond": True},
        {"index": 3, "atom1": 4, "atom2": 3, "order": 1, "is_ring_bond": True},
        {"index": 4, "atom1": 4, "atom2": 5, "order": 1, "is_ring_bond": True},
        {"index": 5, "atom1": 5, "atom2": 6, "order": 1, "is_ring_bond": True},
        {"index": 6, "atom1": 6, "atom2": 1, "order": 1, "is_ring_bond": True},
    ]

    for pos, pos_map in sub_spec.items():
        rx, ry = ring_coords[pos]
        for direction, dy_sign in (("up", -1.0), ("down", 1.0)):
            label = pos_map.get(direction)
            if not label:
                continue
            new_idx = len(atoms) + 1
            sx, sy = rx, ry + dy_sign * 0.66 * L
            atoms.append({
                "index": new_idx,
                "symbol": str(label),
                "x": sx,
                "y": sy,
                "show_label": True,
                # Up labels of the front atoms read into the ring, all others away from it.
                "reads_left": pos == 4 or (pos, direction) in ((2, "up"), (3, "down")),
                "direction": direction,
                "ring_position": pos,
            })
            bonds.append({
                "index": len(bonds) + 1,
                "atom1": pos,
                "atom2": new_idx,
                "order": 1,
                "direction": direction,
                "up": direction == "up",
            })
    _mark_ring_faces(atoms, bonds, list(ring_coords.values()))

    fragment_xml, cdxml, _, _ = _build_fragment_and_cdxml(atoms, bonds, bond_length=L)
    return {
        "template": "haworth",
        "anomer": anomer_norm,
        "cx": float(cx),
        "cy": float(cy),
        "bond_length": L,
        "ring_coords": ring_coords,
        "atoms": atoms,
        "bonds": bonds,
        "fragment_xml": fragment_xml,
        "graphics_xml": [],
        "cdxml": cdxml,
    }


def fischer_projection(
    *,
    centers: Sequence[Mapping[str, str]] = ({"left": "H", "right": "OH"},),
    top: str = "CHO",
    bottom: str = "CH2OH",
    cx: float = 180.0,
    cy: float = 120.0,
    bond_length: float = 18.0,
) -> dict[str, Any]:
    """Draw an orthogonal Fischer cross with the horizontal bonds toward the viewer; a side left out is H."""
    checked: list[dict[str, str]] = []
    for center in centers or ({"left": "H", "right": "OH"},):
        if not isinstance(center, Mapping):
            raise ValueError(f"A Fischer center needs {{'left': label, 'right': label}}, got {center!r}")
        if set(center) - {"left", "right"}:
            raise unknown_keys_error(center, ("left", "right"), "keys of a Fischer center")
        labels = {side: str(center.get(side) or "").strip() for side in ("left", "right")}
        if not any(labels.values()):
            raise ValueError("A Fischer center names a left or right substituent; a side left out is H")
        checked.append({side: label or "H" for side, label in labels.items()})
    L = float(bond_length)
    n_centers = len(checked)
    y_start = float(cy)

    atoms: list[dict[str, Any]] = [
        {"index": 1, "symbol": str(top), "x": float(cx), "y": y_start, "show_label": True, "role": "top"}
    ]
    bonds: list[dict[str, Any]] = []
    backbone_indices: list[int] = [1]

    for k, center in enumerate(checked, start=1):
        yk = y_start + k * L
        c_idx = len(atoms) + 1
        atoms.append({
            "index": c_idx,
            "symbol": "C",
            "x": float(cx),
            "y": yk,
            "show_label": False,
            "role": "chiral_center",
            "center_number": k,
        })
        bonds.append({
            "index": len(bonds) + 1,
            "atom1": backbone_indices[-1],
            "atom2": c_idx,
            "order": 1,
            "orientation": "vertical",
        })
        backbone_indices.append(c_idx)

        left_label = center["left"]
        right_label = center["right"]

        left_idx = len(atoms) + 1
        atoms.append({
            "index": left_idx,
            "symbol": left_label,
            "x": float(cx) - L,
            "y": yk,
            "show_label": True,
            "justification": "Right",
            "role": "left",
            "center_number": k,
        })
        bonds.append({
            "index": len(bonds) + 1,
            "atom1": c_idx,
            "atom2": left_idx,
            "order": 1,
            "orientation": "horizontal",
            "display": "WedgeBegin",
        })

        right_idx = len(atoms) + 1
        atoms.append({
            "index": right_idx,
            "symbol": right_label,
            "x": float(cx) + L,
            "y": yk,
            "show_label": True,
            "justification": "Left",
            "role": "right",
            "center_number": k,
        })
        bonds.append({
            "index": len(bonds) + 1,
            "atom1": c_idx,
            "atom2": right_idx,
            "order": 1,
            "orientation": "horizontal",
            "display": "WedgeBegin",
        })

    bot_idx = len(atoms) + 1
    y_bot = y_start + (n_centers + 1) * L
    atoms.append({
        "index": bot_idx,
        "symbol": str(bottom),
        "x": float(cx),
        "y": y_bot,
        "show_label": True,
        "role": "bottom",
    })
    bonds.append({
        "index": len(bonds) + 1,
        "atom1": backbone_indices[-1],
        "atom2": bot_idx,
        "order": 1,
        "orientation": "vertical",
    })

    fragment_xml, cdxml, _, _ = _build_fragment_and_cdxml(atoms, bonds, bond_length=L)
    return {
        "template": "fischer",
        "cx": float(cx),
        "cy": float(cy),
        "bond_length": L,
        "centers_count": n_centers,
        "atoms": atoms,
        "bonds": bonds,
        "fragment_xml": fragment_xml,
        "graphics_xml": [],
        "cdxml": cdxml,
    }


def _free_place(origin, centre, atoms, bonds, length):
    """End of a substituent bond at ``origin``: straight away from ``centre``, or the nearest place clear of the cage."""
    (px, py), (cx, cy) = origin, centre
    outward = math.atan2(py - cy, px - cx)
    at = {a["index"]: (a["x"], a["y"]) for a in atoms}
    lines = [(at[b["atom1"]], at[b["atom2"]]) for b in bonds]

    def distance(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.dist(p, (a[0] + t * dx, a[1] + t * dy))

    def room(place):
        return min(*(distance(place, a, b) / 0.65 for a, b in lines),
                   *(distance(q, origin, place) / 0.3 for q in at.values() if q != origin)) / length

    places = [(px + reach * length * math.cos(angle), py + reach * length * math.sin(angle))
              for reach in (1.0, 1.4, 1.8)
              for step in range(13) for angle in (outward + math.radians(15 * step), outward - math.radians(15 * step))]
    return next((place for place in places if room(place) >= 1.0), None) or max(places, key=room)


def bicyclic_cage(
    *,
    scaffold: str = "norbornane",
    substituents: Mapping[int, str] | None = None,
    cx: float = 180.0,
    cy: float = 160.0,
    bond_length: float = 16.0,
) -> dict[str, Any]:
    """Generate a 3D perspective bridged cage (norbornane, bicyclo_222, adamantane) with CrossingBonds."""
    L = float(bond_length)
    scaf = scaffold.strip().lower()

    if scaf == "norbornane":
        # Bicyclo[2.2.1]heptane: C1, C4 bridgeheads; C2-C3 front; C6-C5 rear; C7 top methano bridge.
        # C1-C7 and C4-C7 cross in front of rear bond C5-C6.
        coords = {
            1: (cx - 1.15 * L, cy + 0.15 * L),
            2: (cx - 0.60 * L, cy + 0.85 * L),
            3: (cx + 0.60 * L, cy + 0.85 * L),
            4: (cx + 1.15 * L, cy + 0.15 * L),
            5: (cx + 0.42 * L, cy - 0.25 * L),
            6: (cx - 0.42 * L, cy - 0.25 * L),
            7: (cx, cy - 1.10 * L),
        }
        raw_bonds = [
            (1, 2, False),
            (2, 3, False),
            (3, 4, False),
            (4, 5, False),
            (5, 6, False),  # bond 5: rear horizontal C5-C6
            (6, 1, False),
            (1, 7, True),   # bond 7: front bridge C1-C7 crosses bond 5
            (4, 7, True),   # bond 8: front bridge C4-C7 crosses bond 5
        ]
    elif scaf in ("bicyclo_222", "bicyclo[2.2.2]octane"):
        scaf = "bicyclo_222"
        coords = {
            1: (cx, cy - 1.20 * L),
            2: (cx - 0.95 * L, cy - 0.50 * L),
            3: (cx - 0.95 * L, cy + 0.50 * L),
            4: (cx, cy + 1.20 * L),
            5: (cx + 0.95 * L, cy + 0.45 * L),
            6: (cx + 0.95 * L, cy - 0.45 * L),
            7: (cx + 0.32 * L, cy - 0.35 * L),
            8: (cx + 0.32 * L, cy + 0.35 * L),
        }
        raw_bonds = [
            (1, 2, False),
            (2, 3, False),
            (3, 4, False),
            (4, 5, False),
            (5, 6, False),
            (6, 1, False),
            (1, 7, True),
            (7, 8, True),   # front bridge C7-C8
            (8, 4, True),
        ]
    elif scaf == "adamantane":
        # Tricyclo[3.3.1.1(3,7)]decane: CH at 1, 3, 5, 7; CH2 at 2, 4, 6, 8, 9, 10. The view is that of the
        # regular cage with the axis through C1 upright, from slightly above.
        coords = {
            1: (cx, cy - 1.11 * L),
            2: (cx + 0.81 * L, cy - 1.04 * L),
            3: (cx + 0.81 * L, cy + 0.08 * L),
            4: (cx - 0.27 * L, cy + 0.33 * L),
            5: (cx - 1.09 * L, cy + 0.25 * L),
            6: (cx - 0.81 * L, cy + 1.04 * L),
            7: (cx + 0.27 * L, cy + 0.78 * L),
            8: (cx + 0.27 * L, cy - 0.33 * L),
            9: (cx - 1.09 * L, cy - 0.86 * L),
            10: (cx + 1.09 * L, cy + 0.86 * L),
        }
        raw_bonds = [
            (1, 2, False),
            (2, 3, False),
            (3, 4, False),
            (4, 5, False),
            (5, 6, False),
            (6, 7, False),
            (7, 8, True),   # passes in front of C3-C4
            (8, 1, False),
            (1, 9, False),
            (9, 5, False),
            (3, 10, False),
            (10, 7, False),
        ]
    else:
        raise ValueError(f"Unsupported bicyclic/cage scaffold: {scaffold!r}")

    atoms: list[dict[str, Any]] = [
        {"index": idx, "symbol": "C", "x": pt[0], "y": pt[1], "show_label": False}
        for idx, pt in sorted(coords.items())
    ]

    bonds: list[dict[str, Any]] = []
    for b_idx, (a1, a2, is_front) in enumerate(raw_bonds, start=1):
        bonds.append({
            "index": b_idx,
            "atom1": a1,
            "atom2": a2,
            "order": 1,
            "is_front": is_front,
            "crossing_bonds": [],
        })

    # Detect geometric crossings between front bonds and rear bonds
    any_crossing = False
    for fb in bonds:
        if not fb["is_front"]:
            continue
        p1 = coords[fb["atom1"]]
        p2 = coords[fb["atom2"]]
        for rb in bonds:
            if rb["is_front"] or rb["index"] == fb["index"]:
                continue
            if len({fb["atom1"], fb["atom2"], rb["atom1"], rb["atom2"]}) < 4:
                continue
            q1 = coords[rb["atom1"]]
            q2 = coords[rb["atom2"]]
            if _segments_intersect(p1, p2, q1, q2):
                fb["crossing_bonds"].append(rb["index"])
                any_crossing = True

    if not any_crossing:
        # Ensure the primary front bridge carries explicit CrossingBonds over the rear bridge
        front_candidates = [b for b in bonds if b["is_front"]]
        rear_candidates = [b for b in bonds if not b["is_front"]]
        if front_candidates and rear_candidates:
            front_candidates[0]["crossing_bonds"].append(rear_candidates[-1]["index"])

    if substituents:
        for raw_pos, label in substituents.items():
            if str(raw_pos) not in {str(k) for k in coords}:
                raise ValueError(f"No position {raw_pos!r} in {scaf}; accepted: {sorted(coords)}")
            pos = int(raw_pos)
            if not label:
                continue
            px, py = coords[pos]
            sx, sy = _free_place((px, py), (cx, cy), atoms, bonds, L)
            new_idx = len(atoms) + 1
            atoms.append({
                "index": new_idx,
                "symbol": str(label),
                "x": sx,
                "y": sy,
                "show_label": True,
                "attached_to": pos,
            })
            bond = {
                "index": len(bonds) + 1,
                "atom1": pos,
                "atom2": new_idx,
                "order": 1,
                # A substituent lies in front of or behind the cage together with the atom that bears it.
                "is_front": any(b["is_front"] for b in bonds if pos in (b["atom1"], b["atom2"])),
                "crossing_bonds": [],
            }
            for other in bonds:
                ends = [(atoms[other[end] - 1]["x"], atoms[other[end] - 1]["y"]) for end in ("atom1", "atom2")]
                if pos not in (other["atom1"], other["atom2"]) and _segments_intersect((px, py), (sx, sy), *ends):
                    front, rear = (bond, other) if bond["is_front"] else (other, bond)
                    front["crossing_bonds"].append(rear["index"])
            bonds.append(bond)

    fragment_xml, cdxml, _, _ = _build_fragment_and_cdxml(atoms, bonds, bond_length=L)
    return {
        "template": scaf,
        "scaffold": scaf,
        "cx": float(cx),
        "cy": float(cy),
        "bond_length": L,
        "atoms": atoms,
        "bonds": bonds,
        "fragment_xml": fragment_xml,
        "graphics_xml": [],
        "cdxml": cdxml,
    }


_PLACE_FIELDS = ("template", "kind", "scaffold", "at", "center", "cx", "cy", "bond_length")
# Template name -> (its family, the fields it takes besides _PLACE_FIELDS).
_FAMILIES = {
    "chair": (("chair", "chair_cyclohexane"), ("flip", "substituents")),
    "newman": (("newman", "newman_projection"),
               ("conformation", "dihedral_offset", "dihedral_deg", "front", "rear", "back")),
    "haworth": (("haworth", "haworth_pyranose"), ("anomer", "substituents")),
    "fischer": (("fischer", "fischer_projection"), ("centers", "top", "bottom")),
    "cage": (("norbornane", "bicyclo_222", "adamantane", "bicyclic_cage", "cage"), ("substituents",)),
}


def conformer_from_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Generate one projection for either a standalone document or a composed figure."""
    if not isinstance(spec, Mapping):
        raise ValueError("spec must be a mapping with a 'template' key.")
    tmpl = str(spec.get("template") or spec.get("kind") or spec.get("scaffold") or "").strip().lower()
    family = next((name for name, (names, _) in _FAMILIES.items() if tmpl in names), None)
    if family is None:
        raise ValueError(f"Unknown conformer template: {tmpl!r}; accepted: "
                         f"{[name for names, _ in _FAMILIES.values() for name in names]}")
    allowed = (*_PLACE_FIELDS, *_FAMILIES[family][1])
    given = {k for k in spec if k != "type" and not str(k).startswith("_")}
    if given - set(allowed):
        raise unknown_keys_error(given, allowed, f"{family} fields")
    at = spec.get("at") or spec.get("center")
    cx = float(at[0] if isinstance(at, (list, tuple)) and len(at) >= 2 else spec.get("cx", 180.0))
    cy = float(at[1] if isinstance(at, (list, tuple)) and len(at) >= 2 else spec.get("cy", 160.0))

    if family == "chair":
        res = chair_cyclohexane(
            flip=bool(spec.get("flip", False)),
            substituents=spec.get("substituents"),
            cx=cx,
            cy=cy,
            bond_length=float(spec.get("bond_length", 14.4)),
        )
    elif family == "newman":
        angle = spec.get("dihedral_offset", spec.get("dihedral_deg"))
        res = newman_projection(
            conformation=str(spec.get("conformation", "staggered")),
            dihedral_offset=float(angle) if angle is not None else None,
            front=spec.get("front", ("Me", "H", "H")),
            rear=spec.get("rear", spec.get("back", ("Br", "H", "Me"))),
            cx=cx,
            cy=cy,
            bond_length=float(spec.get("bond_length", 24.0)),
        )
    elif family == "haworth":
        res = haworth_pyranose(
            anomer=spec.get("anomer"),
            substituents=spec.get("substituents"),
            cx=cx,
            cy=cy,
            bond_length=float(spec.get("bond_length", 18.0)),
        )
    elif family == "fischer":
        res = fischer_projection(
            centers=tuple(spec.get("centers", ({"left": "H", "right": "OH"},))),
            top=str(spec.get("top", "CHO")),
            bottom=str(spec.get("bottom", "CH2OH")),
            cx=cx,
            cy= float(at[1] if isinstance(at, (list, tuple)) and len(at) >= 2 else spec.get("cy", 120.0)),
            bond_length=float(spec.get("bond_length", 18.0)),
        )
    else:
        scaffold_name = str(spec.get("scaffold", "norbornane" if tmpl in ("bicyclic_cage", "cage") else tmpl))
        res = bicyclic_cage(
            scaffold=scaffold_name,
            substituents=spec.get("substituents"),
            cx=cx,
            cy=cy,
            bond_length=float(spec.get("bond_length", 16.0)),
        )

    return res


def build_conformer_cdxml(
    spec: Mapping[str, Any],
    output_path: str | Path | None = None,
) -> str:
    """Dispatch on the template name and return a complete ACS 1996 CDXML document."""
    cdxml = conformer_from_spec(spec)["cdxml"]
    if output_path is not None:
        Path(output_path).write_text(cdxml, encoding="utf-8")
    return cdxml
