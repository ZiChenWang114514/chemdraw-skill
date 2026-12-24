"""ACS Document 1996 CDXML writer for exam, lecture and paper figures.

Default style: Arial 10 pt, bond 14.4 pt, line 0.6, bold 2.0, hash spacing 2.5,
margin 1.6. RDKit supplies 2D coordinates; this module adds what plain
draw_molecule does not: abbreviation nodes (C10H21, OMe...) with correct
subscripts and label direction, rich-text markup ({i:}{b:}{bi:}{sub:}{sup:}),
Chinese text (SimSun font 5), arrows, boxes, bold compound codes, JACS/Angew
pastel ring fills, atom halos, multi-center organometallic attachments,
transition-state brackets, orbital lobes, non-covalent interactions and
3D conformer/projection templates.

Library use:  fig = Fig(); fig.mol('[*:1]CC(=O)O', at=(100, 80), labels={1: 'C10H21'}); fig.write('a.cdxml')
CLI use:      cdx.py build spec.json out.cdxml --render   (spec format: build_from_spec)

Files are never written over: ``Fig.write`` and ``build_from_spec`` refuse an
existing output path. All text, including abbreviation labels, is XML-escaped.
"""
from collections.abc import Mapping
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import numpy as np
from rdkit import Chem
from rdkit.Chem import rdDepictor

from . import drawing_objects, ligand_stereo
from .cdxml_utils import (
    atom_label, back_to_front, declare_crossing_bonds, electron_marks, electron_symbols, literal_label_display)
from .chemistry_semantics import (
    conventional_halogen_oxides, is_metal, mol_from_smiles, open_double_bonds, radical_state,
    read_molecules, semantic_key, smiles_error, validate_fragment, wedge_bonds,
)
from .depiction_geometry import Skeleton
from .option_errors import unknown_keys_error
from .render.cage_layout import bonds_in_front
from .render.coordination_layout import coordination_coordinates, settle_isomer
from .render.depiction import improve
from .render.metal_stereo import drawn_bonds
from .text_formatting import SUBSCRIPT, SUPERSCRIPT, styled_runs

BL = 14.4


def _clear_layout(m):
    """Improve the coordinates of ``m``, with its labels in view unless it has atoms the renderer cannot draw."""
    from .render.renderer import _trial_fragment
    ligand_stereo.turn_chains(m)
    try:
        _trial_fragment(m)
        draw = _trial_fragment
    except Exception:
        draw = None
    improve(m, draw)


_ENHANCED_STEREO_NAMES = {
    Chem.StereoGroupType.STEREO_AND: 'And',
    Chem.StereoGroupType.STEREO_OR: 'Or',
    Chem.StereoGroupType.STEREO_ABSOLUTE: 'Absolute',
}
SYM_WIDE = {'Si', 'Cl', 'Br', 'Mg', 'Na', 'Li'}
ELEM = {
    'H': 1, 'Li': 3, 'B': 5, 'C': 6, 'N': 7, 'O': 8, 'F': 9, 'Na': 11, 'Mg': 12,
    'Al': 13, 'Si': 14, 'P': 15, 'S': 16, 'Cl': 17, 'K': 19, 'Ca': 20, 'Ti': 22,
    'Cr': 24, 'Mn': 25, 'Fe': 26, 'Co': 27, 'Ni': 28, 'Cu': 29, 'Zn': 30, 'Se': 34,
    'Br': 35, 'Ru': 44, 'Rh': 45, 'Pd': 46, 'Ag': 47, 'Sn': 50, 'I': 53, 'Ir': 77,
    'Pt': 78, 'Au': 79, 'Hg': 80,
}
# Lone pair beside an atom label: (dx, dy of the text baseline from the atom, glyph).
# CDXML y grows downward, so "up" is a negative dy. A pair above or below the label is
# two dots side by side; beside it, a bold colon.
LONE_PAIR_OFFSETS = {
    'right': (11.0, 3.2, '{b::}'),
    'left': (-14.0, 3.2, '{b::}'),
    'up': (-3.0, -5.0, '{b:\u00b7\u00b7}'),
    'down': (-3.0, 11.5, '{b:\u00b7\u00b7}'),
}
TOK = re.compile(r'\{(i|b|bi|sub|sup):([^{}]*)\}')
FACE = {'': 0, 'b': 1, 'i': 2, 'bi': 3, 'sub': 32, 'sup': 64}

JACS_PALETTE = {
    "pastel_blue": "#D6EAF8",
    "pastel_red": "#FADBD8",
    "pastel_green": "#D5F5E3",
    "pastel_yellow": "#FCF3CF",
    "pastel_purple": "#E8DAEF",
    "pastel_orange": "#FDEBD0",
    "pastel_teal": "#D1F2EB",
    "jacs_blue": "#005AB5",
    "jacs_red": "#DC3220",
    "jacs_green": "#008060",
    "jacs_purple": "#6A3D9A",
}

_EXTRA_NAMED_COLORS = {
    "white": "#FFFFFF",
    "black": "#000000",
    "red": "#DC3220",
    "blue": "#005AB5",
    "green": "#008060",
    "purple": "#6A3D9A",
    "yellow": "#FCF3CF",
    "orange": "#FDEBD0",
    "teal": "#D1F2EB",
    "gray": "#808080",
    "grey": "#808080",
}


def _is_cjk(ch):
    """CJK ideographs, CJK punctuation and full-width forms need the SimSun font entry."""
    return ('\u3000' <= ch <= '\u303f' or '\u3400' <= ch <= '\u9fff' or '\uff00' <= ch <= '\uffef')


CJK_CLASS = r'[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]'
NON_CJK_CLASS = r'[^\u3000-\u303f\u3400-\u9fff\uff00-\uffef]'


def runs(markup, font=3, size=10, base=0, color=None):
    out, pos = [], 0
    for m in TOK.finditer(markup):
        if m.start() > pos:
            out.append((markup[pos:m.start()], base))
        out.append((m.group(2), FACE[m.group(1)] | base))
        pos = m.end()
    if pos < len(markup):
        out.append((markup[pos:], base))
    s = ''
    color_attr = f' color="{color}"' if color is not None else ''
    for t, f in out:
        # Only CJK characters use SimSun (font 5); Latin text, digits and symbols stay in `font`.
        for piece in re.findall(r'(?:%s)+|(?:%s)+' % (CJK_CLASS, NON_CJK_CLASS), t):
            fnt = 5 if _is_cjk(piece[0]) else font
            piece = escape(piece)
            s += f'<s font="{fnt}" size="{size}" face="{f}"{color_attr}>{piece}</s>'
    return s


def formula_markup(label):
    """C10H21 -> C{sub:10}H{sub:21}, CO2- -> CO{sub:2}{sup:−}, R1 -> R{sup:1}, by the shared text rules.

    Text that already has {...} markup is left alone.
    """
    if '{' in label:
        return label
    marks = {SUBSCRIPT: 'sub', SUPERSCRIPT: 'sup'}
    return ''.join(
        '{%s:%s}' % (marks[face], chunk.replace('-', '−') if face == SUPERSCRIPT else chunk) if face in marks else chunk
        for chunk, face in styled_runs(label))


def _fmt_rgb_component(val_255: int) -> str:
    if val_255 <= 0:
        return '0'
    if val_255 >= 255:
        return '1'
    return f'{val_255 / 255.0:.4f}'.rstrip('0').rstrip('.')


def _load_conformers_module():
    from .templates import conformers
    return conformers


def _attr(value):
    """An XML attribute value, quoted and escaped."""
    return quoteattr(str(value))


def _write_new(path, text):
    """Write a new file; an existing path is refused, never overwritten."""
    path = Path(path)
    try:
        with path.open('x', encoding='utf-8', newline='') as handle:
            handle.write(text)
    except FileExistsError:
        raise FileExistsError(f'Refusing to overwrite existing {path.resolve()}; choose a new output name') from None
    return path


def _curve_points_for_ring(ring_pts, style='polygon', inset=0.0):
    if not ring_pts:
        return ''
    n = len(ring_pts)
    rcx = sum(p[0] for p in ring_pts) / n
    rcy = sum(p[1] for p in ring_pts) / n
    adjusted = []
    for px, py in ring_pts:
        dx, dy = rcx - px, rcy - py
        dist = math.hypot(dx, dy)
        if inset and dist > 1e-6:
            step = min(float(inset), dist * 0.45)
            px += (dx / dist) * step
            py += (dy / dist) * step
        adjusted.append((px, py))

    if style == 'spline' and n >= 3:
        # Catmull-Rom to cubic Bezier control points around closed ring
        ctrl_pts = []
        for i in range(n):
            p_prev = adjusted[(i - 1) % n]
            p_curr = adjusted[i]
            p_next = adjusted[(i + 1) % n]
            tx = (p_next[0] - p_prev[0]) * 0.16
            ty = (p_next[1] - p_prev[1]) * 0.16
            c_in = (p_curr[0] - tx, p_curr[1] - ty)
            c_out = (p_curr[0] + tx, p_curr[1] + ty)
            ctrl_pts.extend([c_in, p_curr, c_out])
        return ' '.join(f'{x:.2f} {y:.2f}' for x, y in ctrl_pts)

    # Polygon: degenerate cubic handles (p, p, p) per vertex
    poly_pts = [q for p in adjusted for q in (p, p, p)]
    return ' '.join(f'{x:.2f} {y:.2f}' for x, y in poly_pts)


class Fig:
    def __init__(self):
        self.items = []
        self.page = self.items
        self.nid = 1000
        self.warnings = []
        self._background = 0
        self.bbox = [1e9, 1e9, -1e9, -1e9]
        self._colortable = [('1', '1', '1'), ('0', '0', '0')]
        self._color_map = {(255, 255, 255): '2', (0, 0, 0): '3'}

    def _id(self):
        self.nid += 1
        return self.nid

    def _background_z(self):
        """The next stacking position behind every structure."""
        self._background += 1
        return self._background

    def _bb(self, x, y, pad=8):
        b = self.bbox
        b[0] = min(b[0], x - pad); b[1] = min(b[1], y - pad); b[2] = max(b[2], x + pad); b[3] = max(b[3], y + pad)

    def resolve_color(self, color):
        """Resolve a JACS_PALETTE name, #RRGGBB hex string, or integer index into a CDXML colortable index."""
        if color is None:
            return None
        if isinstance(color, int):
            return str(color)
        text = str(color).strip()
        if not text:
            return None
        if text.isdigit():
            return text
        lower = text.lower()
        if lower in JACS_PALETTE:
            text = JACS_PALETTE[lower]
        elif lower in _EXTRA_NAMED_COLORS:
            text = _EXTRA_NAMED_COLORS[lower]
        if text.startswith('#'):
            text = text[1:]
        if len(text) == 3:
            text = ''.join(ch * 2 for ch in text)
        if len(text) != 6:
            raise ValueError(f'Unknown or invalid color specification: {color!r}')
        rgb = (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
        if rgb in self._color_map:
            return self._color_map[rgb]
        idx = str(len(self._colortable) + 2)
        self._colortable.append((
            _fmt_rgb_component(rgb[0]),
            _fmt_rgb_component(rgb[1]),
            _fmt_rgb_component(rgb[2]),
        ))
        self._color_map[rgb] = idx
        return idx

    color = resolve_color

    # ------------------------------------------------------------------ molecule
    def mol(self, smiles, at=(100, 100), labels=None, coords=None, rotate=0.0, flip=False, scale=BL,
            displays=None, radicals=(), wedge=True, explicitH=None, center=True, hide_charge_label=False,
            lone_pairs=(), double_pos=None, label_text=None, ring_fills=None, atom_halos=None,
            multi_attachments=None, repeat_unit=None):
        """smiles may contain [*:n] dummy atoms; labels maps n -> label text (e.g. 'C10H21').
        coords: optional list of (x,y) in drawing units (y down) per atom index (overrides layout).
        displays: dict bond_idx -> CDXML Display (WedgeBegin etc., B = bond begin atom in the SMILES); the
        other bonds keep the wedges of the SMILES, and a drawing with other stereochemistry is refused.
        label_text: dict atom_idx -> explicit label markup.
        ring_fills: optional list of {'ring_index': 0, 'color': 'pastel_blue', 'style': 'polygon'|'spline', 'inset': 1.0}.
        atom_halos: optional list of {'atoms': [0, 1], 'color': 'pastel_yellow', 'radius': 8.0}.
        multi_attachments: optional list of {'metal_atom': 0, 'ligand_atoms': [1..5]}, a plain line from the metal to the
        centre of the ligand; add 'bond_display': 'Dash', or 'bond_order': 'dative' for an arrow from the ligand.
        repeat_unit: optional {'atoms': [1, 2], 'label': 'n'}, or true for every atom but the '*' chain ends; an Sg:n
        group in a CXSMILES is drawn without it."""
        labels = labels or {}
        displays = displays or {}
        if isinstance(smiles, str):
            m = mol_from_smiles(smiles, hydrogens=True)
            if problem := smiles_error(smiles):
                raise ValueError(problem)
        else:
            m = Chem.Mol(smiles)
        m = self._with_radicals(m, radicals)
        source = Chem.Mol(m)
        dummies = {a.GetAtomMapNum() for a in m.GetAtoms() if a.GetAtomicNum() == 0}
        if set(labels) - dummies:
            raise ValueError(f'labels name dummy atoms the SMILES does not have: {sorted(set(labels) - dummies)}; '
                             f'it has [*:n] with n in {sorted(dummies - {0})}')
        for what, given, count in (('displays', displays, m.GetNumBonds()), ('radicals', radicals, m.GetNumAtoms()),
                                   ('lone_pairs', [i for i, _ in lone_pairs], m.GetNumAtoms())):
            if any(not 0 <= int(i) < count for i in given):
                raise ValueError(f'{what} indices must be below {count}, got {sorted(given)}')
        for display in displays.values():
            if display not in (None, 'None'):
                drawing_objects.choice(display, drawing_objects.BOND_DISPLAYS, 'bond display')
        unit = drawing_objects.repeat_unit_of(source, repeat_unit)
        unknown_double_bonds = {
            stereo.centeredOn for stereo in Chem.FindPotentialStereo(source)
            if stereo.type == Chem.StereoType.Bond_Double and stereo.specified != Chem.StereoSpecified.Specified
        } & open_double_bonds(source)
        enhanced = {}
        for number, group in enumerate(source.GetStereoGroups(), 1):
            group_type = _ENHANCED_STEREO_NAMES[group.GetGroupType()]
            for atom in group.GetAtoms():
                enhanced[atom.GetIdx()] = (group_type, number)
        radical_states = {atom.GetIdx(): state for atom in source.GetAtoms() if (state := radical_state(atom))}
        if any(source.GetAtomWithIdx(i).GetNumRadicalElectrons() > 2 for i in radical_states):
            raise ValueError('ACS CDXML supports at most two radical electrons per atom')
        try:
            Chem.Kekulize(m, clearAromaticFlags=True)
        except Exception:
            pass
        m = conventional_halogen_oxides(m)
        if coords is None:
            if unit:
                from .render.chain_layout import chain_coordinates
                chain_coordinates(m, *unit['ends'])
            elif any(is_metal(a) and (a.GetDegree() == 6 or a.GetChiralTag()) for a in m.GetAtoms()) and (
                    centre := settle_isomer(m)) is not None:
                coordination_coordinates(m, centre)
            else:
                rdDepictor.SetPreferCoordGen(True)
                try:
                    rdDepictor.Compute2DCoords(m)
                finally:
                    rdDepictor.SetPreferCoordGen(False)
                _clear_layout(m)
            conf = m.GetConformer()
            pts = [(conf.GetAtomPosition(i).x, -conf.GetAtomPosition(i).y) for i in range(m.GetNumAtoms())]
            ds = [math.dist(pts[b.GetBeginAtomIdx()], pts[b.GetEndAtomIdx()]) for b in m.GetBonds()]
            ds.sort(); med = ds[len(ds) // 2] if ds else 1.0
            if med < 1e-6:
                med = 1.0
            pts = [(x / med * scale, y / med * scale) for x, y in pts]
            if flip:
                pts = [(-x, y) for x, y in pts]
            if rotate:
                c, s = math.cos(math.radians(rotate)), math.sin(math.radians(rotate))
                pts = [(x * c + y * s, -x * s + y * c) for x, y in pts]
        else:
            pts = list(coords)
            if len(pts) != m.GetNumAtoms():
                raise ValueError('coords must contain one position per atom')
        ends = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in m.GetBonds()]
        extra = {}  # the wedges of allenes and spiro axes, which RDKit does not set
        metal_bonds = {}
        if wedge:
            # Wedge the final coordinates, including supplied or reflected layouts.
            conf = Chem.Conformer(m.GetNumAtoms())
            conf.Set3D(False)
            for i, (x, y) in enumerate(pts):
                conf.SetAtomPosition(i, (x, -y, 0))
            m.RemoveAllConformers()
            m.AddConformer(conf, assignId=True)
            wedge_bonds(m)
            extra = ligand_stereo.wedges_for(m, self._make_way_for_displays(m, displays, ends))
            metal_bonds = {k: b for k, b in drawn_bonds(m).items() if k not in displays}
            for k, shown in metal_bonds.items():
                ends[k] = (shown.metal, shown.donor)
        if center and pts:
            cx = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
            cy = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
        else:
            cx = cy = 0
        pts = [(x - cx + at[0], y - cy + at[1]) for x, y in pts]
        ids = [self._id() for _ in pts]
        nb = {i: [] for i in range(len(pts))}
        for b in m.GetBonds():
            nb[b.GetBeginAtomIdx()].append(b.GetEndAtomIdx()); nb[b.GetEndAtomIdx()].append(b.GetBeginAtomIdx())
        ring = m.GetRingInfo()

        # Background decorations (inserted into <page> BEFORE <fragment> so black bonds stay crisp on top)
        bg_elements = []
        if ring_fills:
            atom_rings = list(ring.AtomRings())
            for rf in ring_fills:
                if 'atoms' in rf:
                    r_atoms = [int(idx) for idx in rf['atoms']]
                else:
                    r_idx = int(rf.get('ring_index', 0))
                    if not 0 <= r_idx < len(atom_rings):
                        raise ValueError(f'ring_index {r_idx} does not exist; the molecule has {len(atom_rings)} rings')
                    r_atoms = list(atom_rings[r_idx])
                if len(r_atoms) < 3:
                    raise ValueError('ring_fills atoms must list at least three atoms')
                r_pts = [pts[idx] for idx in r_atoms]
                style = str(rf.get('style', 'polygon')).lower()
                inset = float(rf.get('inset', 0.0))
                c_idx = self.resolve_color(rf.get('color', 'pastel_blue'))
                curve_pts_str = _curve_points_for_ring(r_pts, style=style, inset=inset)
                rx1 = min(p[0] for p in r_pts)
                ry1 = min(p[1] for p in r_pts)
                rx2 = max(p[0] for p in r_pts)
                ry2 = max(p[1] for p in r_pts)
                bg_z = self._background_z()
                bg_elements.append(
                    f'<curve id="{self._id()}" Closed="yes" FillType="Solid" LineType="None" '
                    f'color="{c_idx}" Z="{bg_z}" BoundingBox="{rx1:.2f} {ry1:.2f} {rx2:.2f} {ry2:.2f}" '
                    f'CurvePoints="{curve_pts_str}"/>'
                )

        if atom_halos:
            for halo in atom_halos:
                h_atoms = halo.get('atoms')
                if h_atoms is None and 'atom' in halo:
                    h_atoms = [halo['atom']]
                if not h_atoms:
                    continue
                r = float(halo.get('radius', 8.0))
                c_idx = self.resolve_color(halo.get('color', 'pastel_yellow'))
                for a_idx in h_atoms:
                    ax, ay = pts[int(a_idx)]
                    self._bb(ax, ay, r + 2)
                    bg_z = self._background_z()
                    bg_elements.append(
                        f'<graphic id="{self._id()}" GraphicType="Oval" OvalType="Circle Filled" '
                        f'color="{c_idx}" Z="{bg_z}" '
                        f'BoundingBox="{ax - r:.2f} {ay - r:.2f} {ax + r:.2f} {ay + r:.2f}" '
                        f'Center3D="{ax:.2f} {ay:.2f} 0" '
                        f'MajorAxisEnd3D="{ax + r:.2f} {ay:.2f} 0" '
                        f'MinorAxisEnd3D="{ax:.2f} {ay + r:.2f} 0"/>'
                    )

        for bg_el in reversed(bg_elements):
            self.page.insert(0, bg_el)

        frag_id = self._id()
        xml = [f'<fragment id="{frag_id}" Z="{self._id()}">']
        symbols = []
        for i, a in enumerate(m.GetAtoms()):
            x, y = pts[i]; self._bb(x, y)
            sym = a.GetSymbol()
            attrs = f'id="{ids[i]}" Z="{self._id()}" p="{x:.2f} {y:.2f}"'
            if i in enhanced:
                group_type, group_num = enhanced[i]
                attrs += f' EnhancedStereoType="{group_type}" EnhancedStereoGroupNum="{group_num}" ShowAtomEnhancedStereo="yes"'
            # Explicit nickname and custom text keep their authored orientation.
            text = None
            vectors = [(pts[j][0] - x, pts[j][1] - y) for j in nb[i]]
            just = literal_label_display(vectors)
            chemical_label = None
            if a.GetAtomicNum() == 0:
                lab = labels.get(a.GetAtomMapNum())
                if lab is None and unit and i in unit['ends'] and not a.GetAtomMapNum():
                    lab = '*'
                elif lab is None:
                    lab = 'R'
                    self.warnings.append(f'Dummy atom {i} of {Chem.MolToSmiles(source)} has no entry in labels; '
                                         'it is drawn as R.')
                attrs += f' NodeType="GenericNickname" GenericNickname={_attr(lab)}'
                # CnHm is the conventional condensed alkyl label supported here. Keep
                # arbitrary nicknames, punctuation and parenthesized groups intact.
                alkyl = re.fullmatch(r'(C[0-9]+)(H[0-9]*)', lab)
                text = alkyl[2] + alkyl[1] if just == "Right" and alkyl else lab
                text = formula_markup(text)
            else:
                chg = a.GetFormalCharge()
                nh = a.GetTotalNumHs()
                isotope = a.GetIsotope()
                if isotope:
                    attrs += f' Isotope="{isotope}"'
                if i in radical_states:
                    attrs += f' Radical="{radical_states[i]}"'
                    marks = electron_marks(x, y, vectors, radical_states[i], a.GetNumRadicalElectrons(), sym, nh, chg)
                    symbols += electron_symbols(ids[i], marks, self._id)
                    for _, first, second in marks:
                        self._bb(*first, 2); self._bb(*(second or first), 2)
                if sym != 'C' or chg or isotope or i in radical_states or ligand_stereo.cumulated(a) or (label_text and i in label_text):
                    attrs += f' Element="{ELEM.get(sym, a.GetAtomicNum())}" NumHydrogens="{nh}"'
                    if chg:
                        attrs += f' Charge="{chg}"'
                    if label_text and i in label_text:
                        text = label_text[i]
                    else:
                        chemical_label, just = atom_label(sym, nh, isotope, 0 if hide_charge_label else chg, vectors)
            if chemical_label is not None:
                if just != 'Auto':
                    attrs += f' LabelDisplay="{just}"'
                xml.append(f'<n {attrs}><t p="{x:.2f} {y + 3.5:.2f}" LabelJustification="{just}">{chemical_label}</t></n>')
            elif text is not None:
                attrs += f' LabelDisplay="{just}"'
                xml.append(f'<n {attrs}><t p="{x:.2f} {y + 3.5:.2f}" LabelJustification="{just}" LabelAlignment="{just}">{runs(text)}</t></n>')
            else:
                xml.append(f'<n {attrs}/>')

        first_bond, bond_ids = len(xml), []
        for b in m.GetBonds():
            bond_ids.append(self._id())
            i, j = (ends[b.GetIdx()] if b.GetIdx() in displays or b.GetIdx() in metal_bonds
                    else (b.GetBeginAtomIdx(), b.GetEndAtomIdx()))
            attrs = f'id="{bond_ids[-1]}" Z="{self._id()}" B="{ids[i]}" E="{ids[j]}"'
            bt = b.GetBondType()
            if bt == Chem.BondType.DOUBLE:
                attrs += ' Order="2"'
                pos = None
                if double_pos and b.GetIdx() in double_pos:
                    pos = double_pos[b.GetIdx()]
                elif ring.NumBondRings(b.GetIdx()):
                    # put second line toward ring centre (smallest ring)
                    rr = min((r for r in ring.BondRings() if b.GetIdx() in r), key=len)
                    atoms = set()
                    for bi in rr:
                        bb = m.GetBondWithIdx(bi); atoms |= {bb.GetBeginAtomIdx(), bb.GetEndAtomIdx()}
                    rx = sum(pts[k][0] for k in atoms) / len(atoms); ry = sum(pts[k][1] for k in atoms) / len(atoms)
                    pos = self._side(pts[i], pts[j], (rx, ry))
                else:
                    others = [k for k in nb[i] if k != j] + [k for k in nb[j] if k != i]
                    if len(nb[i]) == 1 or len(nb[j]) == 1 or not others:
                        pos = 'Center' if (len(nb[i]) == 1 or len(nb[j]) == 1) else None
                    else:
                        sx = sum(pts[k][0] for k in others) / len(others); sy = sum(pts[k][1] for k in others) / len(others)
                        pos = self._side(pts[i], pts[j], (sx, sy))
                if pos:
                    attrs += f' DoublePosition={_attr(pos)}'
            elif bt == Chem.BondType.TRIPLE:
                attrs += ' Order="3"'
            elif bt == Chem.BondType.DATIVE and (b.GetIdx() not in metal_bonds or metal_bonds[b.GetIdx()].arrow):
                attrs += ' Order="dative"'
            disp = None
            if b.GetIdx() in displays:
                disp = None if displays[b.GetIdx()] == 'None' else displays[b.GetIdx()]
            elif b.GetIdx() in metal_bonds:
                disp = metal_bonds[b.GetIdx()].display
            elif b.GetIdx() in unknown_double_bonds:
                # Coordinates alone would give this double bond an E/Z assignment.
                disp = 'Wavy'
            elif b.GetIdx() in extra:
                narrow, height = extra[b.GetIdx()]
                disp = ('Wedge' if height > 0 else 'WedgedHash') + ('Begin' if narrow == b.GetBeginAtomIdx() else 'End')
            elif wedge:
                d = b.GetBondDir()
                if d == Chem.BondDir.BEGINWEDGE:
                    disp = 'WedgeBegin'
                elif d == Chem.BondDir.BEGINDASH:
                    disp = 'WedgedHashBegin'
            if disp:
                attrs += f' Display={_attr(disp)}'
            xml.append(f'<b {attrs}/>')
        xml.extend(symbols)
        xml.append('</fragment>')
        fragment = '\n'.join(xml)
        # A wedge on a centre the SMILES leaves open adds a configuration; it contradicts nothing.
        added = {k: ends[k][0 if str(d).endswith('Begin') else 1] for k, d in displays.items()
                 if str(d).startswith('Wedge')}
        known = {i for element, _ in ligand_stereo.marked(source) for i in element.anchors}
        added = {k: i for k, i in added.items() if i not in known
                 and source.GetAtomWithIdx(i).GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED}
        checked = ET.fromstring(fragment)
        for k in added:
            del checked.findall('b')[k].attrib['Display']
        self._validate(source, checked, ids)
        open_centres = {s.centeredOn for s in Chem.FindPotentialStereo(source) if s.type == Chem.StereoType.Atom_Tetrahedral}
        for i in sorted(open_centres & set(added.values())):
            self.warnings.append(f'displays gives atom {i} of {Chem.MolToSmiles(source)} a configuration that the '
                                 'SMILES leaves open; write it in the SMILES to have it checked.')
        crossed = bonds_in_front(m, np.array(pts) * (1, -1) / scale, Skeleton.of(m)) if coords is None else []
        if crossed:
            # The rear bond of a crossing is drawn first and interrupted.
            bonds = [{'index': k, 'in_front_of': [back for front, back in crossed if front == k]}
                     for k in range(len(bond_ids))]
            lines = xml[first_bond:first_bond + len(bonds)]
            declare_crossing_bonds(lines, bonds, dict(enumerate(enumerate(bond_ids))))
            xml[first_bond:first_bond + len(bonds)] = [
                re.sub(r' Z="\d+"', f' Z="{self._id()}"', lines[k], count=1) for k in back_to_front(bonds)]
            fragment = '\n'.join(xml)
        if multi_attachments or unit:
            root = ET.fromstring(fragment)
            for ma in multi_attachments or ():
                root.extend(drawing_objects.hapto_bond(ma, ids, pts, self._id))
            fragment = ET.tostring(root, encoding='unicode')
        for (i, side) in lone_pairs:
            x, y = pts[i]
            dx, dy, glyph = LONE_PAIR_OFFSETS[side]
            self.text(x + dx, y + dy, glyph, size=10, align='Left')
        self.items.append(fragment)
        if unit:
            elements, caption = drawing_objects.repeat_unit_brackets(
                root, [str(ids[k]) for k in unit['atoms']], unit['label'], self._id)
            self._draw(elements)
            self.text(caption['x'], caption['y'], caption['text'], align=caption['align'])
        self.last_pts = pts
        self.last_fragment_id = frag_id
        return pts

    add_smiles = mol

    def _draw(self, elements):
        """Append elements of drawing_objects to the page."""
        self.items += [ET.tostring(element, encoding='unicode') for element in elements]

    @staticmethod
    def _make_way_for_displays(m, displays, ends):
        """Keep the wedges RDKit chose readable beside the bond displays the caller asked for.

        A centre marked by the caller loses its own wedge; a centre whose wedge bond is redrawn
        as something else is marked on another of its bonds. Returns the bonds that are spoken for.
        """
        directions = (Chem.BondDir.BEGINWEDGE, Chem.BondDir.BEGINDASH)
        wedged = {b.GetIdx(): b.GetBeginAtomIdx() for b in m.GetBonds() if b.GetBondDir() in directions}
        marked = {ends[k][0 if str(d).endswith('Begin') else 1] for k, d in displays.items()
                  if str(d).startswith('Wedge')}
        for k, centre in wedged.items():
            if centre in marked:
                m.GetBondWithIdx(k).SetBondDir(Chem.BondDir.NONE)
            elif k in displays:
                free = [b for b in m.GetAtomWithIdx(centre).GetBonds()
                        if b.GetIdx() not in displays and b.GetIdx() not in wedged
                        and b.GetBondType() == Chem.BondType.SINGLE]
                if free:
                    other = min(free, key=lambda b: (b.IsInRing(),
                                                     m.GetAtomWithIdx(b.GetOtherAtomIdx(centre)).GetDegree()))
                    Chem.WedgeBond(other, centre, m.GetConformer())
        return {b.GetIdx() for b in m.GetBonds() if b.GetBondDir() in directions or b.GetIdx() in displays
                or {b.GetBeginAtomIdx(), b.GetEndAtomIdx()} & marked}

    @staticmethod
    def _validate(source, root, ids):
        """Refuse a fragment that reads back as another molecule than ``source``.

        Abbreviation labels stand for groups the SMILES does not spell out, so both sides are compared
        with a numbered wildcard in their place.
        """
        dummies = [a.GetIdx() for a in source.GetAtoms() if a.GetAtomicNum() == 0]
        if not dummies:
            validate_fragment(source, ET.tostring(root, encoding='unicode'))
            return
        expected = Chem.Mol(source)
        nodes = {n.get('id'): n for n in root.findall('n')}
        for number, i in enumerate(dummies, 1):
            expected.GetAtomWithIdx(i).SetIsotope(number)
            node = nodes[str(ids[i])]
            node.set('GenericNickname', f'R{number}')
            node.remove(node.find('t'))
        block = '<CDXML><page id="90000000">' + ET.tostring(root, encoding='unicode') + '</page></CDXML>'
        drawn = None
        for part in read_molecules(block):
            drawn = part if drawn is None else Chem.CombineMols(drawn, part)
        wanted, found = semantic_key(expected), semantic_key(drawn)
        if wanted != found:
            raise ValueError(f'chemical_semantics_changed: source={wanted}; roundtrip={found}')

    @staticmethod
    def _with_radicals(mol, radicals):
        """``mol`` with one hydrogen fewer and one unpaired electron at each listed atom that is not yet a radical."""
        named = [int(i) for i in radicals if not mol.GetAtomWithIdx(int(i)).GetNumRadicalElectrons()]
        if not named:
            return mol
        edited = Chem.RWMol(mol)
        for i in named:
            atom = edited.GetAtomWithIdx(i)
            hydrogens = atom.GetTotalNumHs()
            if not hydrogens:
                raise ValueError(f'radicals: atom {i} ({atom.GetSymbol()}) has no hydrogen to give up. '
                                 'Name an atom with an implicit hydrogen, or write the radical in the SMILES, e.g. C[CH]C.')
            atom.SetNoImplicit(True)
            atom.SetNumExplicitHs(hydrogens - 1)
            atom.SetNumRadicalElectrons(1)
        Chem.SanitizeMol(edited)
        return edited.GetMol()

    @staticmethod
    def _side(p, q, s):
        # CDXML y down; cross product sign tells which side of B->E the point s lies
        cr = (q[0] - p[0]) * (s[1] - p[1]) - (q[1] - p[1]) * (s[0] - p[0])
        return 'Left' if cr > 0 else 'Right'

    # ------------------------------------------------------------------ annotations & power-user primitives
    def text(self, x, y, markup, size=10, align='Center', bold=False, font=3, color=None):
        self._bb(x, y)
        base = 1 if bold else 0
        j = f' Justification={_attr(align)} CaptionJustification={_attr(align)}' if align != 'Left' else ''
        c_idx = self.resolve_color(color)
        c_attr = f' color="{c_idx}"' if c_idx is not None else ''
        # Captions are annotations; without this ChemDraw reads codes such as "B" as atoms on CDX conversion.
        self.items.append(f'<t id="{self._id()}" p="{x:.2f} {y:.2f}"{j}{c_attr} InterpretChemically="no">'
                          f'{runs(markup, font, size, base, color=c_idx)}</t>')

    def arrow(self, x1, y1, x2, y2, kind='forward'):
        self._bb(x1, y1); self._bb(x2, y2)
        self._draw(drawing_objects.straight_arrow((x1, y1), (x2, y2), kind, self._id))

    def box(self, x1, y1, x2, y2, round_=True):
        self._bb(x1, y1, 2); self._bb(x2, y2, 2)
        rt = ' RectangleType="RoundEdge"' if round_ else ''
        self.items.append(f'<graphic id="{self._id()}" BoundingBox="{x2:.2f} {y2:.2f} {x1:.2f} {y1:.2f}" GraphicType="Rectangle"{rt}/>')

    def label_box(self, x, y, markup, w=None):
        """bold Arial code in a rounded box centred at (x,y)"""
        n = len(re.sub(r'\{[a-z]+:|\}', '', markup))
        w = w or max(16, 7.5 * n + 8)
        self.box(x - w / 2, y - 9, x + w / 2, y + 7)
        if n == 1:
            self.text(x - 3.6, y + 3.5, markup, bold=True, align='Left')
        else:
            self.text(x, y + 3.5, markup, bold=True)

    def add_ts_bracket(self, box, superscript='\u2021', bracket_type='Square', lip_size=5.0, object_ids=None,
                       charge=None, label=None, color=None):
        """Brackets around ``box`` with a double dagger (and charge) at the top right and a label underneath."""
        c_idx = self.resolve_color(color)
        elements, captions = drawing_objects.ts_bracket(
            box, {'superscript': superscript, 'bracket_type': bracket_type, 'lip_size': lip_size, 'charge': charge,
                  'label': label}, self._id, color=c_idx, object_ids=object_ids or ())
        for x, y in ((box[0], box[1]), (box[2], box[3])):
            self._bb(float(x), float(y), 6)
        self._draw(elements)
        for caption in captions:
            self.text(caption['x'], caption['y'], caption['text'], align=caption['align'], color=color)
        return elements[-1].get('id')

    def add_orbital(self, cx, cy, orbital_type=None, angle_deg=None, length=None, width=None, color='jacs_blue',
                    **options):
        """An orbital centred at (cx, cy); see :func:`drawing_objects.orbital` for kind, shaded, angle and size."""
        options.update(orbital_type=orbital_type, angle_deg=angle_deg, length=length, width=width)
        elements, (x1, y1, x2, y2) = drawing_objects.orbital((cx, cy), options, self._id,
                                                             color=self.resolve_color(color))
        self._bb(x1, y1, 2); self._bb(x2, y2, 2)
        self._draw(elements)
        return elements[-1].get('id')

    def add_interaction(self, p1, p2, style='dashed', color='jacs_blue', label=None, clip_margin=3.5):
        """Draw an endpoint-clipped dashed line for H-bonds, pi-stacking, or TS partial bonds."""
        x1, y1 = float(p1[0]), float(p1[1])
        x2, y2 = float(p2[0]), float(p2[1])
        dist = math.hypot(x2 - x1, y2 - y1)
        if dist > 1e-6:
            ux, uy = (x2 - x1) / dist, (y2 - y1) / dist
            clip = min(float(clip_margin), dist * 0.4)
        else:
            ux, uy, clip = 1.0, 0.0, 0.0
        cx1, cy1 = x1 + ux * clip, y1 + uy * clip
        cx2, cy2 = x2 - ux * clip, y2 - uy * clip
        self._bb(cx1, cy1, 4); self._bb(cx2, cy2, 4)

        c_idx = self.resolve_color(color)
        c_attr = f' color="{c_idx}"' if c_idx is not None else ''
        line_type = {'dashed': 'Dashed', 'solid': 'Solid'}[
            drawing_objects.choice(style, ('dashed', 'solid'), 'interaction style')]
        gid = self._id()
        self.items.append(
            f'<graphic id="{gid}" GraphicType="Line" LineType="{line_type}" '
            f'BoundingBox="{min(cx1, cx2):.2f} {min(cy1, cy2):.2f} {max(cx1, cx2):.2f} {max(cy1, cy2):.2f}" '
            f'Head3D="{cx2:.2f} {cy2:.2f} 0" Tail3D="{cx1:.2f} {cy1:.2f} 0"{c_attr}/>'
        )
        if label:
            mx = (cx1 + cx2) / 2.0 - uy * 6.0
            my = (cy1 + cy2) / 2.0 + ux * 6.0 + 3.0
            self.text(mx, my, str(label), size=9, align='Center', color=color)
        return gid

    def add_conformer(self, spec_or_template, **kwargs):
        """Insert a 3D conformer or projection template from cdxml_toolkit.templates.conformers."""
        conformers = _load_conformers_module()
        if isinstance(spec_or_template, Mapping):
            conf_spec = dict(spec_or_template)
            conf_spec.update(kwargs)
        else:
            conf_spec = {'template': str(spec_or_template), **kwargs}

        res = conformers.conformer_from_spec(conf_spec)
        # Templates also serve as standalone CDXML documents and thus start at the
        # same IDs. Allocate figure IDs for both the outer and nested objects.
        from .layout.scheme_merger import _remap_references
        root = ET.fromstring(res['cdxml'])
        page = root.find('page')
        remap = {}
        for child in page:
            for element in child.iter():
                old = element.get('id')
                if old is not None:
                    remap[old] = str(self._id())
                    element.set('id', remap[old])
        _remap_references(page, remap)
        # ChemDraw reorders objects that share a Z value, so the template's stacking (rear bonds, disk,
        # front bonds) gets positions of its own.
        for element in sorted((e for e in page.iter() if e.get('Z')), key=lambda e: int(e.get('Z'))):
            element.set('Z', str(self._id()))
        res['fragment_xml'] = ET.tostring(page.find('fragment'), encoding='unicode')
        res['graphics_xml'] = [ET.tostring(g, encoding='unicode') for g in page.findall('graphic')]
        if 'graphic_xml' in res:
            res['graphic_xml'] = res['graphics_xml'][0]
        res['cdxml'] = ET.tostring(root, encoding='unicode')
        for a in res.get('atoms', ()):
            self._bb(float(a['x']), float(a['y']), 12)
        for g_xml in reversed(res.get('graphics_xml', ())):
            self.page.insert(0, g_xml)
        self.items.append(res['fragment_xml'])
        return res

    def to_cdxml(self):
        b = self.bbox
        # Root BoundingBox: ChemDraw writes one, and Office embedding sizes the OLE object from it.
        box = f' BoundingBox="{b[0]:.2f} {b[1]:.2f} {b[2]:.2f} {b[3]:.2f}"' if b[0] < b[2] and b[1] < b[3] else ''
        colors_xml = ''.join(f'<color r="{r}" g="{g}" b="{bl}"/>' for r, g, bl in self._colortable)
        head = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE CDXML SYSTEM "http://www.cambridgesoft.com/xml/cdxml.dtd">\n'
                f'<CDXML{box} BondLength="14.4" LabelFont="3" LabelSize="10" LabelFace="96" CaptionFont="3" CaptionSize="10" '
                'LineWidth="0.6" BoldWidth="2" HashSpacing="2.5" MarginWidth="1.6" BondSpacing="18" ChainAngle="120" '
                'LabelJustification="Auto" CaptionJustification="Left" color="0" bgcolor="1">'
                f'<colortable>{colors_xml}</colortable>'
                '<fonttable><font id="3" charset="iso-8859-1" name="Arial"/><font id="5" charset="Unicode" name="SimSun"/></fonttable>'
                '<page id="1">\n')
        return head + '\n'.join(self.items) + '\n</page></CDXML>\n'

    def write(self, path):
        """Write the figure to a new file; FileExistsError if ``path`` exists."""
        return _write_new(path, self.to_cdxml())


Doc = Fig


# One row per object type of a build spec: required fields, optional fields, other spellings.
# The table in skill/chemdraw/references/acs1996-drawings.md lists the same fields.
OBJECT_FIELDS = {
    'molecule': (('smiles',), ('at', 'labels', 'coords', 'rotate', 'flip', 'displays', 'radicals', 'lone_pairs',
                               'hide_charge_label', 'ring_fills', 'atom_halos', 'multi_attachments', 'repeat_unit'), {}),
    'text': (('at', 'text'), ('size', 'align', 'bold', 'color'), {}),
    'arrow': (('from', 'to'), ('kind',), {}),
    'box': (('from', 'to'), ('round',), {}),
    'label_box': (('at', 'text'), ('width',), {}),
    'ts_bracket': (('box',), ('superscript', 'charge', 'label', 'bracket_type', 'lip_size', 'color', 'object_ids'),
                   {'bbox': 'box'}),
    'orbital': (('at',), (*drawing_objects.ORBITAL_FIELDS, 'color'), {'center': 'at'}),
    'interaction': (('from', 'to'), ('style', 'color', 'label', 'clip_margin'), {'p1': 'from', 'p2': 'to'}),
}
CONFORMER_TYPES = ('conformer', 'chair', 'newman', 'haworth', 'fischer', 'norbornane', 'bicyclo_222', 'adamantane')
_RING_FILL_FIELDS = ('ring_index', 'atoms', 'color', 'style', 'inset')
_HALO_FIELDS = ('atoms', 'atom', 'color', 'radius')


def _checked_object(o, number):
    """``(type, fields)`` of one spec object with its fields under their main names; refuses what is not drawn."""
    where = f'objects[{number}]'
    if not isinstance(o, Mapping) or 'type' not in o:
        raise ValueError(f'{where} needs a "type"; accepted: {[*OBJECT_FIELDS, *CONFORMER_TYPES]}')
    kind = o['type']
    fields = {k: v for k, v in o.items() if k != 'type' and not str(k).startswith('_')}
    if kind in CONFORMER_TYPES:
        return kind, fields
    drawing_objects.choice(kind, [*OBJECT_FIELDS, *CONFORMER_TYPES], f'{where} type')
    if kind == 'ts_bracket' and 'from' in fields and 'to' in fields:
        fields['box'] = [*fields.pop('from'), *fields.pop('to')]
    if kind == 'orbital' and 'cx' in fields and 'cy' in fields:
        fields['at'] = [fields.pop('cx'), fields.pop('cy')]
    required, optional, aliases = OBJECT_FIELDS[kind]
    for alias, name in aliases.items():
        if alias in fields:
            fields[name] = fields.pop(alias)
    if set(fields) - {*required, *optional}:
        raise unknown_keys_error(fields, (*required, *optional), f'{where} ({kind}) fields')
    missing = [name for name in required if fields.get(name) is None]
    if missing:
        raise ValueError(f'{where} ({kind}) needs {missing}')
    for name, allowed in (('ring_fills', _RING_FILL_FIELDS), ('atom_halos', _HALO_FIELDS)):
        for entry in fields.get(name) or ():
            if set(entry) - set(allowed):
                raise unknown_keys_error(entry, allowed, f'{where} {name} fields')
    return kind, fields


def build_from_spec(spec_path, output_path=None, warnings=None):
    """Build a CDXML from a JSON spec (or dict); coordinates are points, x right, y down.

    {"objects": [
      {"type": "molecule", "smiles": "[*:1]CC(=O)O", "at": [100, 80], "labels": {"1": "C10H21"},
       "rotate": 0, "flip": false, "displays": {"0": "Bold"}, "radicals": [], "lone_pairs": [[2, "right"]],
       "ring_fills": [{"ring_index": 0, "color": "pastel_blue", "style": "polygon", "inset": 1.0}],
       "atom_halos": [{"atoms": [0, 1], "color": "pastel_yellow", "radius": 8.0}],
       "multi_attachments": [{"metal_atom": 0, "ligand_atoms": [1, 2, 3, 4, 5], "bond_display": "Dash"}]},
      {"type": "ts_bracket", "box": [60, 40, 140, 120], "charge": "-", "label": "TS1"},
      {"type": "orbital", "at": [100, 80], "kind": "p", "shaded": "shaded", "angle": -90, "size": 36},
      {"type": "interaction", "from": [120, 80], "to": [170, 80], "style": "dashed", "color": "jacs_blue", "label": "2.1 A"},
      {"type": "conformer", "template": "chair", "flip": false, "at": [180, 160]},
      {"type": "text", "at": [100, 130], "text": "{b:A} (note)", "size": 10, "align": "Center", "bold": false},
      {"type": "arrow", "from": [150, 80], "to": [200, 80], "kind": "forward"},
      {"type": "box", "from": [10, 10], "to": [60, 40], "round": true},
      {"type": "label_box", "at": [100, 150], "text": "B"}
    ], "style": "acs1996"}

    The optional "style" names a built-in style preset from ChemDraw's stock style
    sheets (acs1996, wiley, rsc, nature, ...; `cdx.py styles` lists them).  The figure
    is built at ACS geometry and then rescaled to the preset's bond length.

    An unknown object type, field or value is refused with the accepted ones (``OBJECT_FIELDS``); names
    starting with "_" are comments. ``warnings`` is an optional list that receives what was assumed.
    """
    if isinstance(spec_path, Mapping):
        spec = dict(spec_path)
    else:
        spec = json.loads(Path(spec_path).read_bytes())
    if not isinstance(spec, dict) or not isinstance(spec.get('objects'), list):
        raise ValueError('a spec is a JSON object with an "objects" list')
    comments = {k for k in spec if str(k).startswith('_')}
    if set(spec) - comments - {'objects', 'style'}:
        raise unknown_keys_error(set(spec) - comments, ('objects', 'style'), 'spec fields')
    style = spec.get('style')
    if style is not None:
        from .chemdraw.style_presets import style_preset_slug
        style = style_preset_slug(str(style))  # refuse an unknown preset before building
    fig = Fig()
    for number, item in enumerate(spec['objects']):
        kind, o = _checked_object(item, number)
        if kind == 'molecule':
            keyed = {name: {int(k): v for k, v in (o.pop(name, None) or {}).items()} for name in ('labels', 'displays')}
            o['lone_pairs'] = [tuple(x) for x in o.pop('lone_pairs', None) or ()]
            for _, side in o['lone_pairs']:
                drawing_objects.choice(side, LONE_PAIR_OFFSETS, 'lone pair side')
            fig.mol(o.pop('smiles'), **keyed, **{k: v for k, v in o.items() if v is not None})
        elif kind == 'text':
            drawing_objects.choice(o.get('align', 'Center'), ('Left', 'Center', 'Right'), 'text align')
            fig.text(*o.pop('at'), o.pop('text'), **o)
        elif kind == 'arrow':
            fig.arrow(*o['from'], *o['to'], kind=o.get('kind', 'forward'))
        elif kind == 'box':
            fig.box(*o['from'], *o['to'], round_=o.get('round', True))
        elif kind == 'label_box':
            fig.label_box(*o['at'], o['text'], w=o.get('width'))
        elif kind == 'ts_bracket':
            fig.add_ts_bracket(o.pop('box'), **o)
        elif kind == 'orbital':
            fig.add_orbital(*o.pop('at'), **o)
        elif kind == 'interaction':
            fig.add_interaction(o.pop('from'), o.pop('to'), **o)
        else:
            if kind != 'conformer':
                o.setdefault('template', kind)
            fig.add_conformer(o)
    if warnings is not None:
        warnings += fig.warnings
    if style not in (None, 'acs1996'):
        from .chemdraw.style_presets import apply_style_preset
        text = apply_style_preset(fig.to_cdxml(), style, rescale=True)
        if output_path is not None:
            return _write_new(output_path, text)
        return text
    if output_path is not None:
        return fig.write(output_path)
    return fig.to_cdxml()
