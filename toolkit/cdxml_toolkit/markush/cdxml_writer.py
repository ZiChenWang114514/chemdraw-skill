"""Draw a compiled Markush graph as native-style CDXML.

The CDXML is the display layer.  Readers (RDKit included) turn generic
labels into carbon and ignore multi-attachment nodes, so chemistry is taken
from the spec/CXSMILES, never from reading this file back.

Layout (points, x right, y down)::

    {"coords": {"ind:C2": [x, y], ...},
     "circles": {"ringC": {"center": [x, y], "radius": r}},
     "groups": {"RB": {"anchor": [x, y], "label": [x, y]}},
     "h_labels": {"nh": [x, y]},          # centre of a drawn H next to N/O

     "style": {"bond_length": 15, "font_size": 11, "line_width": 0.9}}

Missing coordinates are filled by RDKit coordinate generation.
"""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

from rdkit import Chem
from rdkit.Chem import rdDepictor

from ..cdxml_utils import segment_hits_box
from ..layout.reaction_cleanup import onto_the_page
from .compile import Graph, cx_label
from .spec import label_runs

FACE = {'normal': 0, 'sup': 64, 'sub': 32}
SYMBOL = {6: 'C', 7: 'N', 8: 'O', 16: 'S', 15: 'P', 9: 'F', 17: 'Cl', 35: 'Br', 53: 'I', 5: 'B', 14: 'Si'}
# Arial advance widths in em, enough to centre the attachment character
_WIDE = set('MW')
_NARROW = set('il.,;:!|')


def _char_w(ch: str, size: float) -> float:
    if ch in '()[]':
        return 0.333 * size
    if ch in _WIDE:
        return 0.85 * size
    if ch in _NARROW:
        return 0.25 * size
    if ch.isupper():
        return 0.68 * size
    return 0.55 * size


def _runs_width(runs, size):
    return sum(_char_w(c, size * (1 if kind == 'normal' else 0.75)) for text, kind in runs for c in text)


def _label_node_x(x, runs, size, display, toward):
    """Node x that puts the label's first letter at ``x`` after ChemDraw places it.

    Measured on native renders of one-bond labels: a bond within about 45 degrees
    of horizontal makes ChemDraw centre the first (Left) or last (Right)
    character on the node and ignore the stored text position; steeper bonds,
    and labels with several bonds, keep the text where it is put.
    """
    vx, vy = toward
    angle = math.degrees(math.atan2(abs(vy), abs(vx)))
    chars = [(c, size * (1 if kind == 'normal' else 0.75)) for text, kind in runs for c in text]
    if display == 'Right' and angle < 25:
        width = sum(_char_w(c, s) for c, s in chars)
        return x - _anchor_offset(runs, size) + width - _char_w(*chars[-1]) / 2
    if display != 'Right' and angle < 45 and not chars[0][0].isalnum():
        return x - _anchor_offset(runs, size) + _char_w(*chars[0]) / 2
    return x


def _anchor_offset(runs, size):
    """x distance from text start to the centre of the first letter (skips '(')."""
    x = 0.0
    for text, kind in runs:
        s = size * (1 if kind == 'normal' else 0.75)
        for c in text:
            if c.isalnum():
                return x + _char_w(c, s) / 2
            x += _char_w(c, s)
    return x / 2


def _reaches(runs, size):
    """How far a label extends left, right, up and down of the centre of its first letter."""
    # ChemDraw stands a repeated atom, [CH2]2-4, on its bracket (measured on native renders).
    repeat = runs[0][0].startswith('[')
    left = _char_w('[', size) / 2 if repeat else _anchor_offset(runs, size)
    kinds = {kind for _, kind in runs}
    return (left, _runs_width(runs, size) - left, (0.9 if 'sup' in kinds else 0.5) * size,
            (0.8 if 'sub' in kinds else 0.5) * size)


def _exit(runs, size, dx, dy):
    """How far a line from the first letter towards the unit vector (dx, dy) runs over the label."""
    left, right, up, down = _reaches(runs, size)
    return min([reach / abs(part) for part, reach in ((dx, right if dx > 0 else left), (dy, down if dy > 0 else up))
                if abs(part) > 1e-6])


def default_style(style=None):
    out = {'bond_length': 15.0, 'font_size': 11.0, 'line_width': 0.9, 'bond_spacing': 18.0}
    out.update({k: v for k, v in (style or {}).items() if v is not None})
    return out


def link_text(graph: Graph, ref: str, atom) -> str:
    """What ChemDraw writes for a repeated chain atom, as a label: ``[CH_{2}]_{2-4}``."""
    link = next(l for l in graph.links if l['atom'] == ref)
    hydrogens = atom.GetTotalNumHs()
    inside = SYMBOL.get(atom.GetAtomicNum(), atom.GetSymbol()) + (
        'H' + (f'_{{{hydrogens}}}' if hydrogens > 1 else '') if hydrogens else '')
    count = str(link['min']) if link['min'] == link['max'] else f"{link['min']}-{link['max']}"
    return f'[{inside}]_{{{count}}}'


def auto_layout(graph: Graph, style=None) -> dict:
    """RDKit CoordGen coordinates for atoms the layout does not place."""
    style = default_style(style)
    skip = {g['star'] for g in graph.groups} | {g['label_atom'] for g in graph.groups}
    mol = Chem.RWMol(graph.mol)
    for idx in sorted(skip, reverse=True):
        mol.RemoveAtom(idx)
    keep = [i for i in range(graph.mol.GetNumAtoms()) if i not in skip]
    previous = rdDepictor.GetPreferCoordGen()  # process-wide setting; restore it
    rdDepictor.SetPreferCoordGen(True)
    try:
        rdDepictor.Compute2DCoords(mol)
    finally:
        rdDepictor.SetPreferCoordGen(previous)
    conf = mol.GetConformer()
    lengths = [(conf.GetAtomPosition(b.GetBeginAtomIdx()) - conf.GetAtomPosition(b.GetEndAtomIdx())).Length()
               for b in mol.GetBonds()]
    # Keep the RDKit angles. Allow room for the text at both ends of a bond,
    # including the inward shift of right-displayed terminal labels.
    size = style['font_size']
    bl = style['bond_length']
    scale = bl / (sorted(lengths)[len(lengths) // 2] or 1.0) if lengths else 1.0

    def extent(atom):
        info = graph.atoms[keep[atom.GetIdx()]]
        if info.get('kind') == 'ring':
            return 0.8 * bl
        if info.get('label'):
            runs = label_runs(info['label'])
            return max(_anchor_offset(runs, size), _runs_width(runs, size) - _anchor_offset(runs, size))
        if atom.GetAtomicNum() != 6 or atom.GetFormalCharge():
            return size * (0.4 + 0.6 * bool(atom.GetTotalNumHs()) + 0.45 * bool(atom.GetFormalCharge()))
        return 0

    for bond, length in zip(mol.GetBonds(), lengths):
        if length:
            scale = max(scale, (extent(bond.GetBeginAtom()) + extent(bond.GetEndAtom()) + 0.55 * bl) / length)
    coords = {}
    for new, old in enumerate(keep):
        p = conf.GetAtomPosition(new)
        coords[graph.atoms[old]['ref']] = [p.x * scale, -p.y * scale]
    _clear_repeats(graph, mol, [graph.atoms[old]['ref'] for old in keep], coords, style)
    xs = [c[0] for c in coords.values()]
    ys = [c[1] for c in coords.values()]
    dx, dy = 40 - min(xs), 40 - min(ys)
    return {'coords': {k: [x + dx, y + dy] for k, (x, y) in coords.items()}, 'style': style}


def _clear_repeats(graph, mol, refs, coords, style):
    """Lengthen the bonds of each repeated chain atom until its text, [CH2]2-4, runs into nothing.

    Only those two bonds grow, each by moving what hangs on it, so the rest keeps its bond length.
    """
    size, bl = style['font_size'], style['bond_length']
    texts = {link['atom']: label_runs(link_text(graph, link['atom'], mol.GetAtomWithIdx(refs.index(link['atom']))))
             for link in graph.links}

    def around(ref):
        info = graph.atoms[graph.index[ref]]
        if info.get('kind') == 'ring':
            return (0.8 * bl,) * 4
        runs = texts.get(ref) or (label_runs(info['label']) if info.get('label') else None)
        return _reaches(runs, size) if runs else (0.4 * size,) * 4

    for ref, runs in texts.items():
        atom = mol.GetAtomWithIdx(refs.index(ref))
        left, right, up, down = _reaches(runs, size)
        for near in atom.GetNeighbors():
            if mol.GetBondBetweenAtoms(atom.GetIdx(), near.GetIdx()).IsInRing():
                continue
            beyond, todo = {near.GetIdx()}, [near]
            while todo:
                for other in todo.pop().GetNeighbors():
                    if other.GetIdx() not in beyond and other.GetIdx() != atom.GetIdx():
                        beyond.add(other.GetIdx())
                        todo.append(other)
            x, y = coords[ref]
            nx, ny = coords[refs[near.GetIdx()]]
            length = math.hypot(nx - x, ny - y) or 1.0
            ux, uy = (nx - x) / length, (ny - y) / length

            def blocked(by):
                if length + by < _exit(runs, size, ux, uy) + 0.55 * bl:
                    return True
                there = {i: (coords[refs[i]][0] + ux * by - x, coords[refs[i]][1] + uy * by - y) for i in beyond}
                for index, (cx, cy) in there.items():
                    to_left, to_right, over, under = around(refs[index])
                    if (cx - to_left < right + 3 and cx + to_right > -left - 3
                            and cy - over < down and cy + under > -up):
                        return True
                return any(segment_hits_box(there[b.GetBeginAtomIdx()], there[b.GetEndAtomIdx()],
                                            (-left - 2, -up, right + 2, down))
                           for b in mol.GetBonds() if {b.GetBeginAtomIdx(), b.GetEndAtomIdx()} <= beyond)

            by = next((k for k in range(0, int(8 * bl)) if not blocked(k)), 0)
            for index in beyond:
                coords[refs[index]][0] += ux * by
                coords[refs[index]][1] += uy * by


def _circumcircle(a, b, c):
    (ax, ay), (bx, by), (cx, cy) = a, b, c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-9:
        return None
    ux = ((ax**2 + ay**2) * (by - cy) + (bx**2 + by**2) * (cy - ay) + (cx**2 + cy**2) * (ay - by)) / d
    uy = ((ax**2 + ay**2) * (cx - bx) + (bx**2 + by**2) * (ax - cx) + (cx**2 + cy**2) * (bx - ax)) / d
    return (ux, uy), math.hypot(ax - ux, ay - uy)


def _angle(center, p):
    return math.atan2(p[1] - center[1], p[0] - center[0])


def _arc_points(center, r, a0, a1):
    """Cubic Bezier anchors/handles in ChemDraw CurvePoints order, angle a0 -> a1 (y down)."""
    sweep = a1 - a0
    n = max(1, math.ceil(abs(sweep) / (math.pi / 4)))
    step = sweep / n
    k = 4 / 3 * math.tan(step / 4) * r
    pts = []
    for i in range(n + 1):
        a = a0 + i * step
        x, y = center[0] + r * math.cos(a), center[1] + r * math.sin(a)
        tx, ty = -math.sin(a), math.cos(a)
        pts += [(x - k * tx, y - k * ty), (x, y), (x + k * tx, y + k * ty)]
    return pts


def _sweep_avoiding(center, a_from, a_to, avoid):
    """Signed sweep from a_from to a_to that does not pass the angles in ``avoid``."""
    def norm(a):
        return a % (2 * math.pi)
    ccw = norm(a_to - a_from)
    hits = [norm(a - a_from) for a in avoid]
    if all(not (0 < h < ccw) for h in hits):
        return ccw
    return ccw - 2 * math.pi


class _Doc:
    def __init__(self, style):
        self.style = style
        self.next_id = 100
        self.nodes, self.bonds, self.extras = [], [], []

    def nid(self):
        self.next_id += 1
        return self.next_id

    def runs_xml(self, runs, size):
        return ''.join(f'<s font="3" size="{size:g}" face="{FACE[k]}">{escape(t)}</s>' for t, k in runs)

    def label_t(self, x, y, runs):
        size = self.style['font_size']
        tx = x - _anchor_offset(runs, size)
        ty = y + 0.36 * size
        return (f'<t p="{tx:.2f} {ty:.2f}" LabelJustification="Left" LabelAlignment="Left" '
                f'InterpretChemically="no">{self.runs_xml(runs, size)}</t>')

    def node(self, x, y, element=None, runs=None, generic=None, extra='', display=None, toward=None, centered=False):
        i = self.nid()
        tx, ty = x, y
        if centered:
            size = self.style['font_size']
            tx += _anchor_offset(runs, size) - _runs_width(runs, size) / 2
        if runs and display and toward is not None:
            x = _label_node_x(x, runs, self.style['font_size'], display, toward)
        attrs = f'id="{i}" p="{x:.2f} {y:.2f}"'
        if element and element != 6:
            attrs += f' Element="{element}"'
        if generic is not None:
            attrs += f' NodeType="GenericNickname" GenericNickname="{escape(generic)}"'
        if extra:
            attrs += ' ' + extra
        if display:
            # Left: first character on the node; Right: last character.  Without it ChemDraw
            # reverses multi-part labels ("q(R^B)") when the bond arrives from the right.
            attrs += f' LabelDisplay="{display}"'
        body = self.label_t(tx, ty, runs) if runs else ''
        self.nodes.append(f'<n {attrs}>{body}</n>')
        return i

    def bond(self, a, b, order=1):
        o = f' Order="{order}"' if order != 1 else ''
        self.bonds.append(f'<b id="{self.nid()}" B="{a}" E="{b}"{o}/>')

    def text(self, x, y, runs, center=True):
        size = self.style['font_size']
        tx = x - (_runs_width(runs, size) / 2 if center else 0)
        self.extras.append(f'<t id="{self.nid()}" p="{tx:.2f} {y + 0.36 * size:.2f}" '
                           f'InterpretChemically="no">{self.runs_xml(runs, size)}</t>')

    def circle(self, c, r):
        cx, cy = c
        self.extras.append(
            f'<graphic id="{self.nid()}" GraphicType="Oval" OvalType="Circle" '
            f'BoundingBox="{cx - r:.2f} {cy - r:.2f} {cx + r:.2f} {cy + r:.2f}" '
            f'Center3D="{cx:.2f} {cy:.2f} 0" MajorAxisEnd3D="{cx + r:.2f} {cy:.2f} 0" '
            f'MinorAxisEnd3D="{cx:.2f} {cy + r:.2f} 0"/>')

    def arc(self, c, r, a0, sweep):
        pts = _arc_points(c, r, a0, a0 + sweep)
        flat = ' '.join(f'{x:.2f} {y:.2f}' for x, y in pts)
        self.extras.append(f'<curve id="{self.nid()}" CurvePoints="{flat}" FillType="None" '
                           f'LineWidth="{self.style["line_width"]}"/>')


def to_points(layout: dict | None) -> dict:
    """Convert a ``"units": "px"`` layout (image pixels) to points with ``scale``/``offset``."""
    layout = dict(layout or {})
    if layout.get('units') != 'px':
        return layout
    s = float(layout.get('scale', 0.45))
    ox, oy = layout.get('offset', [20, 10])
    P = lambda p: [p[0] * s + ox, p[1] * s + oy]
    out = {'style': layout.get('style'), 'coords': {k: P(v) for k, v in (layout.get('coords') or {}).items()}}
    out['circles'] = {k: {'center': P(v['center']), 'radius': v['radius'] * s}
                      for k, v in (layout.get('circles') or {}).items()}
    out['groups'] = {k: {kk: P(vv) for kk, vv in v.items()} for k, v in (layout.get('groups') or {}).items()}
    out['h_labels'] = {k: P(v) for k, v in (layout.get('h_labels') or {}).items()}
    return out


def write_cdxml(graph: Graph, layout: dict | None = None) -> str:
    layout = to_points(layout)
    style = default_style(layout.get('style'))
    coords = {k: list(v) for k, v in (layout.get('coords') or {}).items()}
    coords.update({k: v['center'] for k, v in (layout.get('circles') or {}).items()})
    if any(a['ref'] not in coords for a in graph.atoms if a.get('kind') != 'attach' and not a.get('plain')):
        coords = {**auto_layout(graph, style)['coords'], **coords}
    doc = _Doc(style)
    bl = style['bond_length']
    ring_refs = {r['ref']: r for r in graph.rings}
    group_refs = {g['group'] for g in graph.groups} | {f"{g['group']}:attach" for g in graph.groups}
    node_of: dict[str, int] = {}
    # ring geometry
    circles = {}
    for ring in graph.rings:
        given = (layout.get('circles') or {}).get(ring['ref'])
        if given:
            circles[ring['ref']] = (tuple(given['center']), float(given['radius']))
        elif ring['members']:
            pts = [coords[m] for m in ring['members']]
            three = pts if len(pts) >= 3 else [pts[0], coords[ring['ref']], pts[-1]]
            cc = _circumcircle(*three[:3]) or (tuple(coords[ring['ref']]), 0.8 * bl)
            circles[ring['ref']] = cc
        else:
            circles[ring['ref']] = (tuple(coords[ring['ref']]), 0.8 * bl)
    def display_for(i, x, y, extra_points=()):
        pts = list(extra_points)
        for nbr in graph.mol.GetAtomWithIdx(i).GetNeighbors():
            ref = graph.atoms[nbr.GetIdx()]['ref']
            if ref in ring_refs:
                pts.append(circles[ref][0])
            elif ref in coords:
                pts.append(coords[ref])
        if not pts:
            return 'Left', None
        vx = sum(p[0] - x for p in pts) / len(pts)
        vy = sum(p[1] - y for p in pts) / len(pts)
        return ('Right' if vx > 0.8 * math.hypot(vx, vy) else 'Left'), (vx, vy)

    # A source-specified H position or a decorative arc needs an independent caption.
    # Other hydrogens belong to their atom so the editor can place them after a rotation.
    hydrogen_positions = layout.get('h_labels') or {}
    positioned_h = set(hydrogen_positions)
    for bond in graph.bonds:
        a, b = bond['a'], bond['b']
        if a in ring_refs or b in ring_refs or bond.get('display') == 'arc':
            positioned_h.update((a, b))

    links = {link['atom']: link for link in graph.links}
    # atoms
    for i, info in enumerate(graph.atoms):
        ref = info['ref']
        if ref in ring_refs or ref in group_refs:
            continue
        x, y = coords[ref]
        atom = graph.mol.GetAtomWithIdx(i)
        if info.get('kind') == 'generic':
            display, toward = display_for(i, x, y)
            if graph.mol.GetAtomWithIdx(i).GetDegree() != 1:
                toward = None
            node_of[ref] = doc.node(x, y, runs=label_runs(info['label']), generic=cx_label(info),
                                    display=display, toward=toward,
                                    centered=atom.GetDegree() > 1 and ref not in (layout.get('coords') or {}))
        elif ref in links:
            # ChemDraw writes the atom in brackets with its range after it, as [CH2]2-4; a count of our
            # own would be the same text twice, and it would land on whatever stands next to the chain.
            link = links[ref]
            node_of[ref] = doc.node(x, y, element=atom.GetAtomicNum(),
                                    extra=f'NodeType="LinkNode" LinkCountLow="{link["min"]}" '
                                          f'LinkCountHigh="{link["max"]}"')
        elif atom.GetAtomicNum() != 6 or atom.GetFormalCharge():
            sym = SYMBOL.get(atom.GetAtomicNum(), atom.GetSymbol())
            runs = [(sym, 'normal')] if ref in positioned_h and atom.GetTotalNumHs() else None
            extra = f'NumHydrogens="{atom.GetTotalNumHs()}"'
            if atom.GetFormalCharge():
                extra += f' Charge="{atom.GetFormalCharge()}"'
            node_of[ref] = doc.node(x, y, element=atom.GetAtomicNum(), runs=runs, extra=extra)
        else:
            node_of[ref] = doc.node(x, y)
    for ref in sorted(positioned_h):
        if ref not in node_of:
            continue
        atom = graph.mol.GetAtomWithIdx(graph.index[ref])
        if atom.GetAtomicNum() in (0, 6) or not atom.GetTotalNumHs():
            continue
        x, y = coords[ref]
        vx = vy = 0.0
        for nbr in atom.GetNeighbors():
            neighbour = graph.atoms[nbr.GetIdx()]['ref']
            p = circles[neighbour][0] if neighbour in ring_refs else coords[neighbour]
            d = math.hypot(p[0] - x, p[1] - y) or 1
            vx += (p[0] - x) / d
            vy += (p[1] - y) / d
        d = math.hypot(vx, vy) or 1
        hx, hy = hydrogen_positions.get(ref) or (x - vx / d * 0.95 * style['font_size'],
                                                y - vy / d * 0.95 * style['font_size'])
        runs = [('H', 'normal')]
        if atom.GetTotalNumHs() > 1:
            runs.append((str(atom.GetTotalNumHs()), 'sub'))
        doc.text(hx, hy, runs)
    # bonds

    def on_ring(ring_ref, toward):
        c, r = circles[ring_ref]
        a = _angle(c, toward)
        px, py = c[0] + r * math.cos(a), c[1] + r * math.sin(a)
        return doc.node(px, py)

    arc_bonds = []
    for bond in graph.bonds:
        a, b = bond['a'], bond['b']
        if a in ring_refs or b in ring_refs:
            ring, other = (a, b) if a in ring_refs else (b, a)
            if other in ring_refs[ring]['members']:
                continue  # ring closure: drawn as the arc
            if other in ring_refs:
                doc.bond(on_ring(ring, circles[other][0]), on_ring(other, circles[ring][0]), bond['order'])
            else:
                doc.bond(node_of[other], on_ring(ring, coords[other]), bond['order'])
            continue
        if bond.get('display') == 'arc' and any(
                a in ring['members'] and b in ring['members'] for ring in graph.rings):
            arc_bonds.append(bond)
            continue
        doc.bond(node_of[a], node_of[b], bond['order'])
    # ring graphics
    for ring in graph.rings:
        c, r = circles[ring['ref']]
        members = ring['members']
        if not members:
            doc.circle(c, r)
        else:
            ang = {m: _angle(c, coords[m]) for m in members}
            # closure arc from last member to first member, away from the other members
            others = [ang[m] for m in members[1:-1]]
            start, end = ang[members[-1]], ang[members[0]]
            sweep = _sweep_avoiding(c, start, end, others)
            if not others and sweep < math.pi:  # two fused members share the short chord
                sweep -= 2 * math.pi
            doc.arc(c, r, start, sweep)
            for bond in arc_bonds:
                if bond['a'] in ang and bond['b'] in ang:
                    rest = [ang[m] for m in members if m not in (bond['a'], bond['b'])]
                    doc.arc(c, r, ang[bond['a']], _sweep_avoiding(c, ang[bond['a']], ang[bond['b']], rest))
        doc.text(c[0], c[1], label_runs(ring['label']))
    # variable-position groups
    occupied = [(point, 0) for ref, point in coords.items() if ref not in ring_refs] + list(circles.values())

    def free_label(anchor, radius, runs):
        # Search around the actual anchor, including for a symmetric set of
        # sites whose centroid supplies no outward direction.
        size = style['font_size']
        width = _runs_width(runs, size)
        best = None
        for i in range(24):
            angle = math.pi * i / 12
            dx, dy = math.cos(angle), math.sin(angle)
            # The line shows for the same length whichever side the label stands on.
            reach = radius + 1.2 * bl + _exit(runs, size, -dx, -dy)
            x, y = anchor[0] + dx * reach, anchor[1] + dy * reach
            centre = (x + width / 2 - _anchor_offset(runs, size), y)
            clearance = min(math.dist(centre, p) - r for p, r in occupied)
            # Avoid passing through a vertex on the way out of the ring.
            path = min(math.dist((anchor[0] + dx * t, anchor[1] + dy * t), p)
                       for p, _ in occupied for t in range(int(0.6 * bl), int(radius + 1.2 * bl), 2))
            score = min(clearance, 2 * bl) + min(path, bl)
            if best is None or score > best[0]:
                best = (score, (x, y))
        return best[1]

    for g in graph.groups:
        given = (layout.get('groups') or {}).get(g['group']) or {}
        runs = label_runs(g['label'])
        ring = g['on'][0] if g['on'][0] in ring_refs else None
        if ring:
            anchor, radius = circles[ring]
        else:
            pts = [coords[r] for r in g['on']]
            anchor = tuple(sum(axis) / len(pts) for axis in zip(*pts))
            radius = max(math.dist(anchor, p) for p in pts)
        anchor = given.get('anchor') or anchor
        lx, ly = given.get('label') or free_label(anchor, radius, runs)
        if ring:
            ma = doc.node(*anchor) if given.get('anchor') else on_ring(ring, (lx, ly))
        else:
            ma = doc.nid()
            ids = ' '.join(str(node_of[r]) for r in g['on'])
            doc.nodes.append(f'<n id="{ma}" p="{anchor[0]:.2f} {anchor[1]:.2f}" '
                             f'NodeType="MultiAttachment" Attachments="{ids}"/>')
        vx, vy = anchor[0] - lx, anchor[1] - ly
        lab = doc.node(lx, ly, runs=runs, generic=g['group'], toward=(vx, vy),
                       display='Right' if vx > 0.8 * math.hypot(vx, vy) else 'Left')
        doc.bond(ma, lab)
        occupied.append(((lx, ly), _runs_width(runs, style['font_size']) / 2))
    fs = style['font_size']
    frag = f'<fragment id="{doc.nid()}">' + ''.join(doc.nodes) + ''.join(doc.bonds) + '</fragment>'
    return onto_the_page(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE CDXML SYSTEM "http://www.cambridgesoft.com/xml/cdxml.dtd">\n'
        f'<CDXML BondLength="{bl:.2f}" LineWidth="{style["line_width"]}" BoldWidth="{style["line_width"] * 2.6:.2f}" '
        f'MarginWidth="{style["line_width"] * 2:.2f}" BondSpacing="{style["bond_spacing"]}" '
        f'HashSpacing="2.7" LabelFont="3" CaptionFont="3" LabelSize="{fs:g}" CaptionSize="{fs:g}" LabelFace="96">'
        '<fonttable><font id="3" charset="iso-8859-1" name="Arial"/></fonttable>'
        '<colortable><color r="1" g="1" b="1"/><color r="0" g="0" b="0"/></colortable>'
        f'<page id="{doc.nid()}">{frag}{"".join(doc.extras)}</page></CDXML>\n')
