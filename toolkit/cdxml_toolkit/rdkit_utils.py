"""RDKit-based CDXML fragment utilities.

Complements cdxml_utils.py (which provides pure XML geometry — bounding
boxes, centroids, text bbox, IO) with RDKit-powered chemical operations:

  - frag_to_mol()              — CDXML <fragment> → RDKit Mol (with metadata)
  - frag_to_smiles()           — CDXML <fragment> → canonical SMILES
  - frag_to_mw()               — CDXML <fragment> → molecular weight
  - frag_to_molblock()         — CDXML <fragment> → MOL block (CDXML coords)
  - cleanup_fragment_rdkit()   — 2D cleanup with Kabsch orientation preservation
  - set_cdxml_conformer()      — Set RDKit conformer from CDXML coordinates
  - rdkit_default_bond_length() — RDKit's default 2D depiction bond length
  - avg_bond_length_from_atoms() — Average bond length from CDXML atom coords

Uses shared modules (constants.py for ACS_BOND_LENGTH).

All RDKit imports are lazy so this module can be imported even if RDKit
is not installed (functions will raise ImportError at call time).
"""

import atexit
import math
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple

from .constants import ACS_BOND_LENGTH

try:
    from .chemdraw.chemscript_bridge import ChemScriptBridge
except Exception:
    ChemScriptBridge = None  # type: ignore[assignment,misc]

_shared_chemscript_bridge: Optional[Any] = None


def _close_shared_chemscript_bridge() -> None:
    """Close the process-level shared ChemScriptBridge singleton on exit."""
    global _shared_chemscript_bridge
    bridge = _shared_chemscript_bridge
    _shared_chemscript_bridge = None
    if bridge is not None:
        try:
            bridge.close()
        except Exception:
            pass


atexit.register(_close_shared_chemscript_bridge)


def _get_shared_chemscript_bridge() -> Any:
    """Return a cached process-level ChemScriptBridge singleton."""
    global _shared_chemscript_bridge
    if _shared_chemscript_bridge is None:
        cls = ChemScriptBridge
        if cls is None:
            from .chemdraw.chemscript_bridge import ChemScriptBridge as cls
        _shared_chemscript_bridge = cls()
    return _shared_chemscript_bridge


# ---------------------------------------------------------------------------
# Core: CDXML <fragment> → RDKit Mol
# ---------------------------------------------------------------------------

# The centre of an eta-n bond is a point, not an atom.
_SKIP_NODETYPES = {"ExternalConnectionPoint", "MultiAttachment", "VariableAttachment"}
_DUMMY_NODETYPES = {
    "Fragment",          # Real abbreviation groups (Boc, OTs, Me, etc.)
    "GenericNickname",   # Generic variable groups (R, X, Ar, etc.)
    "Nickname",          # Alternative label form (may or may not be real)
    "Unspecified",       # Uninterpretable text labels
}


def _reader_fragment(frag_elem: ET.Element, atoms: List[dict]) -> ET.Element:
    """A copy of *frag_elem* holding only the atoms in *atoms* and their bonds.

    Abbreviation groups become ``GenericNickname`` placeholder nodes, which
    the CDXML reader returns as dummy atoms, so one node stays one atom.
    """
    from .chemistry_semantics import eta_charges, unresolved_node_label

    charges = eta_charges(frag_elem)
    reader = ET.Element("fragment", {"id": frag_elem.get("id", "1")})
    kept = set()
    for a in atoms:
        attrs = dict(a["xml"].attrib)
        if a["is_abbrev"]:
            if attrs.get("NodeType") == "Unspecified":
                attrs = {key: value for key, value in attrs.items()
                         if key in {"id", "p", "Charge", "Isotope", "AtomMap", "Radical"}}
                attrs["NodeType"] = "GenericNickname"
            elif attrs.get("NodeType") != "GenericNickname":
                attrs = {"id": attrs["id"], "p": attrs.get("p", "0 0"), "NodeType": "GenericNickname"}
            attrs["GenericNickname"] = unresolved_node_label(a["xml"]) or "*"
        if a["xml"].get("id") in charges:
            attrs["Charge"] = str(charges[a["xml"].get("id")])
        ET.SubElement(reader, "n", attrs)
        kept.add(a["xml"].get("id"))
    for b in frag_elem.findall("b"):
        if b.get("B") in kept and b.get("E") in kept:
            ET.SubElement(reader, "b", dict(b.attrib))
    return reader


def _sanitize_leniently(mol) -> None:
    from rdkit import Chem
    try:
        Chem.SanitizeMol(mol)
    except Exception:
        try:
            Chem.SanitizeMol(
                mol,
                Chem.SanitizeFlags.SANITIZE_ALL
                ^ Chem.SanitizeFlags.SANITIZE_PROPERTIES,
            )
        except Exception:
            pass


def frag_to_mol(frag_elem: ET.Element):
    """Convert a CDXML <fragment> to an RDKit Mol with atom metadata.

    Returns ``(mol, atoms_data)`` where *atoms_data* is a list of dicts
    with keys: id, idx, x, y, elem, num_h, is_abbrev, xml.  Atom ``idx``
    follows the fragment's node order.

    The molecule comes from the shared CDXML reader
    (:func:`cdxml_toolkit.chemistry_semantics.read_fragment_element`), so
    wedges, charges, isotopes, radicals and aromatic or dative bonds are kept.
    Abbreviation groups (``NodeType="Fragment"``) become dummy atoms
    (element 0) so they participate in connectivity but not MCS element
    matching.

    Returns ``(None, None)`` if conversion fails.
    """
    from rdkit import Chem
    from .chemistry_semantics import read_fragment_element

    atoms: List[dict] = []
    for n in frag_elem.findall("n"):
        node_type = n.get("NodeType")
        if node_type in _SKIP_NODETYPES:
            continue
        px, py = [float(v) for v in n.get("p", "0 0").split()]
        num_h_attr = n.get("NumHydrogens")
        is_abbrev = node_type in _DUMMY_NODETYPES
        atoms.append({
            "id": int(n.get("id")), "idx": len(atoms),
            "x": px, "y": py,
            "elem": int(n.get("Element", "6")),
            "num_h": int(num_h_attr) if num_h_attr is not None else None,
            "is_abbrev": is_abbrev,
            "xml": n,
        })
    if not atoms:
        return None, None

    try:
        parsed = read_fragment_element(
            _reader_fragment(frag_elem, atoms), sanitize=False, remove_hs=False)
    except Exception:
        return None, None
    if not parsed:
        return None, None
    mol = parsed[0]
    for extra in parsed[1:]:
        mol = Chem.CombineMols(mol, extra)
    if mol.GetNumAtoms() != len(atoms):
        return None, None

    # The reader keeps CDXML coordinates (y up) and node order; check both,
    # then map atoms to nodes by position if the order ever differs.
    conf = mol.GetConformer() if mol.GetNumConformers() else None
    order = list(range(len(atoms)))
    if conf is not None and len(atoms) > 1:
        pos = [conf.GetAtomPosition(i) for i in range(len(atoms))]
        span_xml = max(abs(a["x"]) + abs(a["y"]) for a in atoms) or 1.0
        span_rd = max(abs(p.x) + abs(p.y) for p in pos) or 1.0
        k = span_rd / span_xml

        def _close(i, a):
            return (abs(pos[i].x - a["x"] * k) <= 1e-3 * span_rd
                    and abs(pos[i].y + a["y"] * k) <= 1e-3 * span_rd)

        if not all(_close(i, a) for i, a in enumerate(atoms)):
            order = []
            for a in atoms:
                hits = [i for i in range(len(atoms)) if _close(i, a) and i not in order]
                if len(hits) != 1:
                    return None, None
                order.append(hits[0])
            mol = Chem.RenumberAtoms(mol, order)

    mol = Chem.RWMol(mol)
    for a in atoms:
        if a["num_h"] is not None and not a["is_abbrev"]:
            ra = mol.GetAtomWithIdx(a["idx"])
            ra.SetNoImplicit(True)
            ra.SetNumExplicitHs(a["num_h"])
    mol = mol.GetMol()
    _sanitize_leniently(mol)
    return mol, atoms


_WEDGE_DISPLAYS = {"WedgeBegin", "WedgeEnd", "WedgedHashBegin", "WedgedHashEnd"}


def _stereo_key(mol) -> str:
    """Chemical identity used to check that a re-layout changed nothing."""
    from rdkit import Chem
    from .chemistry_semantics import semantic_key
    try:
        return semantic_key(mol)
    except Exception:
        return Chem.MolToSmiles(mol)


def rewrite_wedges(frag_elem: ET.Element, mol, atoms_data: List[dict]) -> None:
    """Redraw wedge and hash bonds of *frag_elem* from *mol*'s stereo.

    *mol* and *atoms_data* come from :func:`frag_to_mol` before the atoms
    moved; the node coordinates are read from the XML as it now stands.
    Other bond displays (wavy, bold, dashed) are left alone.
    """
    from rdkit import Chem
    from rdkit.Geometry import Point3D

    work = Chem.Mol(mol)
    conf = Chem.Conformer(work.GetNumAtoms())
    for a in atoms_data:
        x, y = [float(v) for v in a["xml"].get("p", "0 0").split()]
        conf.SetAtomPosition(a["idx"], Point3D(x, -y, 0.0))
    work.RemoveAllConformers()
    work.AddConformer(conf, assignId=True)
    for bond in work.GetBonds():
        bond.SetBondDir(Chem.BondDir.NONE)
    Chem.WedgeMolBonds(work, work.GetConformer())

    node_id = {a["idx"]: a["xml"].get("id") for a in atoms_data}
    by_pair = {}
    for b in frag_elem.findall("b"):
        if b.get("Display") in _WEDGE_DISPLAYS:
            del b.attrib["Display"]
        by_pair[frozenset((b.get("B"), b.get("E")))] = b
    for bond in work.GetBonds():
        direction = bond.GetBondDir()
        if direction not in (Chem.BondDir.BEGINWEDGE, Chem.BondDir.BEGINDASH):
            continue
        begin = node_id[bond.GetBeginAtomIdx()]
        xml = by_pair.get(frozenset((begin, node_id[bond.GetEndAtomIdx()])))
        if xml is None:
            continue
        kind = "Wedge" if direction == Chem.BondDir.BEGINWEDGE else "WedgedHash"
        xml.set("Display", kind + ("Begin" if xml.get("B") == begin else "End"))


def snapshot_attributes(frag_elem: ET.Element) -> List[Tuple[ET.Element, Dict[str, str]]]:
    """Attributes of every element under *frag_elem*, for :func:`keep_stereo_or_restore`."""
    return [(el, dict(el.attrib)) for el in frag_elem.iter()]


def keep_stereo_or_restore(frag_elem: ET.Element, snapshot, mol,
                           atoms_data: List[dict]) -> bool:
    """After atoms of *frag_elem* moved, redraw its wedges and compare the
    molecule with *mol* (read before the move).  If the chemistry changed,
    restore the attributes in *snapshot* (taken before the move) and
    return False: the re-layout is abandoned."""
    rewrite_wedges(frag_elem, mol, atoms_data)
    after, _ = frag_to_mol(frag_elem)
    if after is not None and _stereo_key(after) == _stereo_key(mol):
        return True
    for el, attrs in snapshot:
        el.attrib.clear()
        el.attrib.update(attrs)
    return False


# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------

def frag_to_smiles(frag_elem: ET.Element) -> Optional[str]:
    """Convert a CDXML <fragment> to a canonical SMILES string.

    Returns None if conversion fails.
    """
    from .chemistry_semantics import stereo_smiles
    result = frag_to_mol(frag_elem)
    if result is None or result[0] is None:
        return None
    mol, _ = result
    try:
        smi = stereo_smiles(mol)
        return smi if smi else None
    except Exception:
        return None


def _group_fragment(label: str) -> Optional[ET.Element]:
    """The embedded ``<fragment>`` ChemDraw would save under *label*, built
    from the superatom table, or None for a label it does not hold."""
    from rdkit import Chem
    from rdkit.Chem import AllChem
    from .resolve.superatom_table import lookup_smiles

    smiles = lookup_smiles(label)
    mol = Chem.MolFromSmiles(smiles) if smiles else None
    if mol is None:
        return None
    # The first atom carries the open bond; about 120 entries write it as a radical.
    rw = Chem.RWMol(mol)
    port = rw.AddAtom(Chem.Atom(0))
    first = rw.GetAtomWithIdx(0)
    first.SetNumRadicalElectrons(0)
    first.SetNoImplicit(False)
    first.SetNumExplicitHs(0)
    rw.AddBond(0, port, Chem.BondType.SINGLE)
    try:
        Chem.SanitizeMol(rw)
    except Exception:
        return None
    Chem.Kekulize(rw, clearAromaticFlags=True)
    AllChem.Compute2DCoords(rw)
    conf = rw.GetConformer()
    group = ET.Element("fragment", {"id": "1"})
    for atom in rw.GetAtoms():
        pos = conf.GetAtomPosition(atom.GetIdx())
        attrs = {"id": str(atom.GetIdx() + 1),
                 "p": f"{pos.x * ACS_BOND_LENGTH / 1.5:.2f} {-pos.y * ACS_BOND_LENGTH / 1.5:.2f}"}
        if atom.GetIdx() == port:
            attrs["NodeType"] = "ExternalConnectionPoint"
        else:
            attrs["Element"] = str(atom.GetAtomicNum())
            attrs["NumHydrogens"] = str(atom.GetTotalNumHs())
            if atom.GetFormalCharge():
                attrs["Charge"] = str(atom.GetFormalCharge())
            if atom.GetIsotope():
                attrs["Isotope"] = str(atom.GetIsotope())
        ET.SubElement(group, "n", attrs)
    for i, bond in enumerate(rw.GetBonds()):
        ET.SubElement(group, "b", {
            "id": str(rw.GetNumAtoms() + i + 1),
            "B": str(bond.GetBeginAtomIdx() + 1), "E": str(bond.GetEndAtomIdx() + 1),
            "Order": str(int(bond.GetBondTypeAsDouble()))})
    return group


def frag_to_expanded_mol(frag_elem: ET.Element):
    """The molecule of *frag_elem* with every abbreviation written out, or None.

    The structure ChemDraw saves inside an abbreviation node defines the
    group.  The label table is used only for a node saved without one, or
    with one that does not say which atom carries the bond; a label it does not hold, or one with several bonds, stays a dummy atom,
    as R groups do.
    """
    import copy
    from .chemistry_semantics import read_fragment_element
    from .resolve.superatom_table import get_abbrev_label

    frag = copy.deepcopy(frag_elem)
    bonds = frag.findall("b")
    # Inner ids have to be unique in the document.
    serial = max([int(el.get("id")) for el in frag.iter() if (el.get("id") or "").isdigit()] or [0])
    for node in frag.findall("n"):
        if node.get("NodeType") not in ("Fragment", "Nickname"):
            continue
        degree = sum(node.get("id") in (b.get("B"), b.get("E")) for b in bonds)
        inner = node.find("fragment")
        if inner is not None:
            if not degree or any(n.get("NodeType") == "ExternalConnectionPoint" for n in inner.findall("n")):
                continue
            node.remove(inner)
        label = get_abbrev_label(node)
        group = _group_fragment(label) if label and degree == 1 else None
        if group is None:
            node.set("NodeType", "GenericNickname")
            node.set("GenericNickname", label or "*")
        else:
            for el in group.iter():
                for key in ("id", "B", "E"):
                    if el.get(key):
                        el.set(key, str(serial + int(el.get(key))))
            serial += 1 + sum(1 for _ in group.iter())
            node.set("NodeType", "Fragment")
            node.append(group)
    try:
        parsed = read_fragment_element(frag)
    except Exception:
        return None
    return parsed[0] if len(parsed) == 1 else None


def _has_abbreviation(frag_elem: ET.Element) -> bool:
    return any(n.get("NodeType") in ("Fragment", "Nickname") for n in frag_elem.findall("n"))


def frag_to_smiles_resolved(frag_elem: ET.Element) -> Optional[str]:
    """Convert a CDXML <fragment> to SMILES, writing abbreviation groups out.

    Unlike :func:`frag_to_smiles`, which turns abbreviation groups into
    dummy atoms, this expands them with :func:`frag_to_expanded_mol`.
    Generic groups (R, X, Ar) stay dummy atoms.  Falls back to
    :func:`frag_to_smiles` when the fragment cannot be expanded.
    """
    from .chemistry_semantics import stereo_smiles

    mol = frag_to_expanded_mol(frag_elem) if _has_abbreviation(frag_elem) else None
    if mol is None:
        return frag_to_smiles(frag_elem)
    return stereo_smiles(mol) or None


def frag_to_smiles_chemscript(frag_elem: ET.Element) -> Optional[str]:
    """Convert a CDXML ``<fragment>`` to SMILES using ChemScript.

    ChemScript (PerkinElmer ChemDraw .NET library) natively understands
    ALL ChemDraw abbreviation groups (Nicknames, Fragments, generic groups)
    and expands them to full structures.  This gives far better results than
    :func:`frag_to_smiles_resolved` for fragments with complex or rare
    abbreviations (NHTrs, PO(OH)₂, Bn, etc.).

    Falls back to ``None`` if ChemScript is unavailable or fails.
    Requires ChemDraw 16+ installed on Windows.
    """
    import copy
    import tempfile
    import os

    try:
        from .chemdraw.chemscript_bridge import ChemScriptBridge
    except ImportError:
        return None

    # Wrap the fragment in a minimal CDXML document
    frag_copy = copy.deepcopy(frag_elem)
    wrapper = ET.Element("CDXML")
    page_el = ET.SubElement(wrapper, "page")
    page_el.append(frag_copy)

    tmp_path = None
    try:
        tmp = tempfile.NamedTemporaryFile(
            suffix=".cdxml", delete=False, mode="w", encoding="utf-8"
        )
        tmp.write('<?xml version="1.0" encoding="UTF-8" ?>')
        tmp.write(ET.tostring(wrapper, encoding="unicode"))
        tmp.close()
        tmp_path = tmp.name

        cs = _get_shared_chemscript_bridge()
        info = cs.get_info(tmp_path)
        if info and info.get("ok"):
            smi = info.get("smiles")
            if smi:
                return smi
            # Reaction-type response — shouldn't happen for a single fragment
            # but handle gracefully
            reactants = info.get("reactants", [])
            if reactants and reactants[0].get("smiles"):
                return reactants[0]["smiles"]
        return None
    except Exception:
        return None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def frag_to_mw(frag_elem: ET.Element) -> Optional[float]:
    """Molecular weight of a CDXML <fragment>, abbreviations written out.

    None when the fragment holds a generic group or an unknown label.
    """
    from rdkit.Chem import Descriptors
    from .chemistry_semantics import has_generic_atoms

    if _has_abbreviation(frag_elem):
        mol = frag_to_expanded_mol(frag_elem)
    else:
        mol = frag_to_mol(frag_elem)[0]
    if mol is None or has_generic_atoms(mol):
        return None
    try:
        return Descriptors.MolWt(mol)
    except Exception:
        return None


def frag_to_molblock(frag_elem: ET.Element) -> Optional[str]:
    """Convert a CDXML <fragment> to a MOL block string (with CDXML coords).

    Sets the RDKit conformer from CDXML coordinates before export so the
    MOL block preserves the drawn layout.

    Returns None if conversion fails.
    """
    from rdkit import Chem
    result = frag_to_mol(frag_elem)
    if result is None or result[0] is None:
        return None
    mol, atoms_data = result

    set_cdxml_conformer(mol, atoms_data, scale=1.0)

    try:
        return Chem.MolToMolBlock(mol)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 2D Cleanup with orientation preservation
# ---------------------------------------------------------------------------

def cleanup_fragment_rdkit(frag_elem: ET.Element,
                           verbose: bool = False) -> bool:
    """Clean up a single fragment's 2D geometry using RDKit.

    Uses ``AllChem.Compute2DCoords()`` for cleanup, then applies Kabsch
    rotation to restore the original orientation.

    Abbreviation groups (``NodeType="Fragment"``) are included as dummy
    atoms (element 0) in the RDKit mol — they participate in layout but
    not element matching.  When an abbreviation node moves, its inner
    fragment atoms and text label are translated by the same delta.

    Wedges are redrawn for the new coordinates.  If the re-laid-out
    fragment no longer reads as the same molecule (stereo included), the
    original coordinates are kept and False is returned.

    Modifies *frag_elem* in place.  Returns True if cleanup was applied.
    """
    import copy as _copy
    from rdkit import Chem
    from rdkit.Chem import AllChem
    from .chemistry_semantics import centre_bond_warning

    result = frag_to_mol(frag_elem)
    if result is None or result[0] is None:
        return False
    mol, atoms_data = result

    if mol.GetNumAtoms() < 2 or centre_bond_warning(frag_elem):
        return False  # a new layout would pull the parts of a sandwich complex apart
    snapshot = snapshot_attributes(frag_elem)

    # Save original coordinates
    orig_coords = [(a["x"], a["y"]) for a in atoms_data]

    # Compute new 2D coords
    mol_copy = _copy.deepcopy(mol)
    AllChem.Compute2DCoords(mol_copy)
    conf = mol_copy.GetConformer()

    # Get new coords (RDKit space: y-up)
    new_coords_rdk = []
    for i in range(mol_copy.GetNumAtoms()):
        pos = conf.GetAtomPosition(i)
        new_coords_rdk.append((pos.x, pos.y))

    # Scale new coords to ACS standard bond length
    avg_bl_new = _avg_bond_length_from_conf(mol_copy)
    if avg_bl_new < 1e-6:
        return False
    scale = ACS_BOND_LENGTH / avg_bl_new

    # Convert to CDXML space (y-flip + scale)
    new_coords_cdxml = [(x * scale, -y * scale) for x, y in new_coords_rdk]

    # Kabsch: find best rotation from new → original
    cx_orig = sum(x for x, y in orig_coords) / len(orig_coords)
    cy_orig = sum(y for x, y in orig_coords) / len(orig_coords)
    cx_new = sum(x for x, y in new_coords_cdxml) / len(new_coords_cdxml)
    cy_new = sum(y for x, y in new_coords_cdxml) / len(new_coords_cdxml)

    orig_centered = [(x - cx_orig, y - cy_orig) for x, y in orig_coords]
    new_centered = [(x - cx_new, y - cy_new) for x, y in new_coords_cdxml]

    # Compute optimal rotation angle via atan2(cross, dot)
    dot_sum = 0.0
    cross_sum = 0.0
    for (ox, oy), (nx, ny) in zip(orig_centered, new_centered):
        dot_sum += nx * ox + ny * oy
        cross_sum += nx * oy - ny * ox
    angle = math.atan2(cross_sum, dot_sum)

    cos_a = math.cos(angle)
    sin_a = math.sin(angle)

    # Apply rotation to new coords and translate to original centroid
    final_coords = []
    for x, y in new_centered:
        rx = x * cos_a - y * sin_a + cx_orig
        ry = x * sin_a + y * cos_a + cy_orig
        final_coords.append((rx, ry))

    # For salt products (disconnected components like amine + HCl):
    # RDKit's Compute2DCoords places disconnected fragments arbitrarily.
    # The Kabsch rotation preserves overall orientation but scrambles the
    # relative position of small counterions. Fix: reposition small
    # components to preserve their original offset from the main structure.
    frags = Chem.GetMolFrags(mol)
    if len(frags) > 1:
        largest = max(frags, key=len)
        # Original centroid of largest component
        ocx_main = sum(orig_coords[i][0] for i in largest) / len(largest)
        ocy_main = sum(orig_coords[i][1] for i in largest) / len(largest)
        # New centroid of largest component (after Kabsch)
        ncx_main = sum(final_coords[i][0] for i in largest) / len(largest)
        ncy_main = sum(final_coords[i][1] for i in largest) / len(largest)
        for comp in frags:
            if comp is largest:
                continue
            # Original offset from main component
            ocx_s = sum(orig_coords[i][0] for i in comp) / len(comp)
            ocy_s = sum(orig_coords[i][1] for i in comp) / len(comp)
            off_x = ocx_s - ocx_main
            off_y = ocy_s - ocy_main
            # Where it should be (preserve original offset from main)
            tgt_x = ncx_main + off_x
            tgt_y = ncy_main + off_y
            # Where it currently is
            cur_x = sum(final_coords[i][0] for i in comp) / len(comp)
            cur_y = sum(final_coords[i][1] for i in comp) / len(comp)
            # Shift
            dx = tgt_x - cur_x
            dy = tgt_y - cur_y
            for idx in comp:
                fx, fy = final_coords[idx]
                final_coords[idx] = (fx + dx, fy + dy)

    # Write back to CDXML — also translate inner abbreviation fragments
    has_abbrev = False
    for atom_d, (fx, fy) in zip(atoms_data, final_coords):
        node = atom_d["xml"]
        old_x, old_y = atom_d["x"], atom_d["y"]
        node.set("p", f"{fx:.4f} {fy:.4f}")
        dx = fx - old_x
        dy = fy - old_y

        if atom_d["is_abbrev"]:
            has_abbrev = True
            inner_frag = node.find("fragment")
            if inner_frag is not None:
                for inner_n in inner_frag.findall("n"):
                    ip = inner_n.get("p")
                    if ip:
                        ix, iy = [float(v) for v in ip.split()]
                        inner_n.set("p", f"{ix + dx:.4f} {iy + dy:.4f}")
        # Every label (OH, Br, an abbreviation) moves with its atom.
        for t_elem in node.findall("t"):
            tp = t_elem.get("p")
            if tp:
                tx, ty = [float(v) for v in tp.split()]
                t_elem.set("p", f"{tx + dx:.4f} {ty + dy:.4f}")
            bb = t_elem.get("BoundingBox")
            if bb:
                bvals = [float(v) for v in bb.split()]
                if len(bvals) == 4:
                    t_elem.set("BoundingBox",
                               f"{bvals[0]+dx:.4f} {bvals[1]+dy:.4f} "
                               f"{bvals[2]+dx:.4f} {bvals[3]+dy:.4f}")

    if not keep_stereo_or_restore(frag_elem, snapshot, mol, atoms_data):
        if verbose:
            import sys
            print(f"    [RDKit cleanup] fragment {frag_elem.get('id', '?')}: "
                  "skipped, the new layout would change the stereochemistry",
                  file=sys.stderr)
        return False

    if verbose:
        import sys
        frag_id = frag_elem.get("id", "?")
        abbrev_note = " (with abbreviations)" if has_abbrev else ""
        print(f"    [RDKit cleanup] fragment {frag_id}: "
              f"{mol.GetNumAtoms()} atoms{abbrev_note}",
              file=sys.stderr)

    return True


# ---------------------------------------------------------------------------
# Scale / coordinate helpers
# ---------------------------------------------------------------------------

_rdk_bl_cache: Optional[float] = None


def rdkit_default_bond_length() -> float:
    """RDKit's default 2D depiction bond length (cached)."""
    global _rdk_bl_cache
    if _rdk_bl_cache is None:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        m = Chem.MolFromSmiles("CC")
        AllChem.Compute2DCoords(m)
        c = m.GetConformer()
        p0, p1 = c.GetAtomPosition(0), c.GetAtomPosition(1)
        _rdk_bl_cache = math.sqrt(
            (p1.x - p0.x) ** 2 + (p1.y - p0.y) ** 2)
    return _rdk_bl_cache


def avg_bond_length_from_atoms(atoms_data: List[dict], mol) -> float:
    """Average bond length computed from CDXML atom coordinates."""
    return _avg_bond_length(atoms_data, mol)


def set_cdxml_conformer(mol, atoms_data: List[dict], scale: float = 1.0):
    """Set conformer from CDXML coordinates (y-flipped, scaled to RDKit space).

    CDXML y-axis points down; RDKit y-axis points up. The *scale* factor
    converts from CDXML points (~14.40 pt bond length) to RDKit units
    (~1.5 unit bond length).
    """
    from rdkit import Chem
    from rdkit.Geometry import Point3D

    conf = Chem.Conformer(mol.GetNumAtoms())
    for a in atoms_data:
        conf.SetAtomPosition(
            a["idx"], Point3D(a["x"] * scale, -a["y"] * scale, 0.0))
    mol.RemoveAllConformers()
    mol.AddConformer(conf, assignId=True)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _avg_bond_length(atoms_data: List[dict], mol) -> float:
    """Average bond length from CDXML atom coordinates."""
    total, count = 0.0, 0
    for bond in mol.GetBonds():
        i, j = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        dx = atoms_data[i]["x"] - atoms_data[j]["x"]
        dy = atoms_data[i]["y"] - atoms_data[j]["y"]
        total += math.sqrt(dx * dx + dy * dy)
        count += 1
    return total / count if count else ACS_BOND_LENGTH


def _avg_bond_length_from_conf(mol) -> float:
    """Average bond length from RDKit conformer coordinates."""
    conf = mol.GetConformer()
    total, count = 0.0, 0
    for bond in mol.GetBonds():
        p0 = conf.GetAtomPosition(bond.GetBeginAtomIdx())
        p1 = conf.GetAtomPosition(bond.GetEndAtomIdx())
        total += math.sqrt(
            (p1.x - p0.x) ** 2 + (p1.y - p0.y) ** 2)
        count += 1
    return total / count if count else 1.5
