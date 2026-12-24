"""Stereochemistry auditing, wedge geometry, oriented depiction, and surgical graph editing."""

from __future__ import annotations

import io
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from rdkit import Chem, RDLogger, rdBase
from rdkit.Chem import Draw, rdCIPLabeler, rdDepictor, rdFMCS, rdMolDescriptors

from .. import ligand_stereo
from ..chemistry_semantics import (
    has_relative_stereo, lost_stereo, mol_for_picture, mol_from_molblock, mol_from_smiles, settle_stereo,
    smiles_atom_order, stereo_smiles, without_hydrogens,
)

RDLogger.DisableLog("rdApp.*")

try:
    _FONT = ImageFont.truetype("arial.ttf", 15)
    _BIG = ImageFont.truetype("arialbd.ttf", 17)
except OSError:
    _FONT = _BIG = ImageFont.load_default()

GREEN, RED, BLUE = (0, 160, 60), (220, 30, 30), (30, 90, 230)
KINDS = {
    "wedge": "wedge",
    "solid wedge": "wedge",
    "solid_wedge": "wedge",
    "wedgebegin": "wedge",
    "bold": "wedge",
    "solid": "wedge",
    "up": "wedge",
    "hash": "hash",
    "dashed wedge": "hash",
    "dashed_wedge": "hash",
    "wedgedhashbegin": "hash",
    "hashed": "hash",
    "dash": "hash",
    "dashed": "hash",
    "down": "hash",
    "plain": "plain",
    "single": "plain",
    "none": "plain",
}
_COMPASS = {
    "up": (0.0, -1.0),
    "down": (0.0, 1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
    "up-left": (-0.7, -0.7),
    "up-right": (0.7, -0.7),
    "down-left": (-0.7, 0.7),
    "down-right": (0.7, 0.7),
}
_ORDER = {
    1: Chem.BondType.SINGLE,
    2: Chem.BondType.DOUBLE,
    3: Chem.BondType.TRIPLE,
    4: Chem.BondType.AROMATIC,
}
_BOND_TYPE_BY_NAME = {
    "single": Chem.BondType.SINGLE,
    "1": Chem.BondType.SINGLE,
    "double": Chem.BondType.DOUBLE,
    "2": Chem.BondType.DOUBLE,
    "triple": Chem.BondType.TRIPLE,
    "3": Chem.BondType.TRIPLE,
    "aromatic": Chem.BondType.AROMATIC,
    "4": Chem.BondType.AROMATIC,
}
# Silyl groups by the three substituents on silicon
_SILYL = {
    ("Me", "Me", "Me"): "TMS",
    ("Et", "Et", "Et"): "TES",
    ("iPr", "iPr", "iPr"): "TIPS",
    ("Me", "Me", "tBu"): "TBS",
    ("Ph", "Ph", "tBu"): "TBDPS",
    ("Ph", "Ph", "Ph"): "TPS",
}
_SILYL_TEXT = ", ".join(f"{name} = Si({')('.join(subs)})" for subs, name in _SILYL.items())
_SUBSTITUENTS = {
    "C": "Me", "CC": "Et", "C(C)C": "iPr", "C(C)(C)C": "tBu", "c1ccccc1": "Ph",
}
SKELETON_OPS = ("set_atom", "set_bond", "add_group", "remove_atoms")
STEREO_OPS = ("invert", "set_rs", "set_stereo", "clear_stereo", "set_ez")
WEAK = 0.65


class EditedSmiles(str):
    """A canonical SMILES string that also supports dict-style metadata lookup."""

    def __new__(cls, value: str, meta: dict[str, Any] | None = None):
        obj = super().__new__(cls, value)
        obj._meta = dict(meta or {})
        obj._meta.setdefault("smiles", str(value))
        obj._meta.setdefault("canonical_smiles", str(value))
        return obj

    def __getitem__(self, key):
        if isinstance(key, str):
            if key in self._meta:
                return self._meta[key]
            raise KeyError(key)
        return super().__getitem__(key)

    def get(self, key: str, default=None):
        return self._meta.get(key, default)

    def to_dict(self) -> dict[str, Any]:
        return dict(self._meta)


class SmilesErrorDiagnosis(str):
    """Diagnostic string from diagnose_smiles_error that also exposes structured fields."""

    def __new__(cls, value: str, data: dict[str, Any] | None = None):
        obj = super().__new__(cls, value)
        obj._data = dict(data or {})
        obj._data.setdefault("valid", False)
        obj._data.setdefault("error", str(value))
        obj._data.setdefault("message", str(value))
        return obj

    def __getitem__(self, key):
        if isinstance(key, str):
            if key in self._data:
                return self._data[key]
            raise KeyError(key)
        return super().__getitem__(key)

    def __contains__(self, item) -> bool:
        return super().__contains__(str(item)) or (item in self._data)

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def to_dict(self) -> dict[str, Any]:
        return dict(self._data)


class StereoFromWedgesResult(dict):
    """Result of stereo_from_wedges(atoms, bonds), supporting both dict keys and atom-index lookup."""

    def __init__(self, data: dict[str, Any], mol: Chem.Mol | None = None):
        super().__init__(data)
        self._mol = mol

    @property
    def mol(self) -> Chem.Mol | None:
        return self._mol

    def __getitem__(self, key):
        if isinstance(key, int) and "centers" in self and key in self["centers"]:
            return self["centers"][key]
        if key == "mol":
            return self._mol
        return super().__getitem__(key)

    def __contains__(self, key) -> bool:
        if isinstance(key, int) and "centers" in self and key in self["centers"]:
            return True
        if key == "mol":
            return self._mol is not None
        return super().__contains__(key)

    def __getattr__(self, name: str):
        if self._mol is not None and hasattr(self._mol, name):
            return getattr(self._mol, name)
        raise AttributeError(name)


class TransferStereoResult(dict):
    """Result of transfer_stereo, usable as dict, (smiles, report) tuple, or RDKit Mol proxy."""

    def __init__(self, smiles: str, mol: Chem.Mol, report: dict[str, Any]):
        data = {
            "smiles": smiles,
            "canonical_smiles": smiles,
            **report,
        }
        super().__init__(data)
        self._mol = mol

    @property
    def mol(self) -> Chem.Mol:
        return self._mol

    def __getitem__(self, key):
        if key == "mol":
            return self._mol
        if isinstance(key, int):
            if key == 0:
                return self["smiles"]
            if key == 1:
                return dict(self)
        return super().__getitem__(key)

    def __iter__(self):
        yield self["smiles"]
        yield dict(self)

    def __eq__(self, other) -> bool:
        if isinstance(other, str):
            other_mol = mol_from_smiles(other)
            if other_mol is not None:
                return stereo_smiles(self._mol) == stereo_smiles(other_mol)
            return self["smiles"] == other
        if isinstance(other, Chem.Mol):
            return stereo_smiles(self._mol) == stereo_smiles(other)
        return super().__eq__(other)

    def __getattr__(self, name: str):
        if hasattr(self._mol, name):
            return getattr(self._mol, name)
        raise AttributeError(name)


class ReadWedgesResult(dict):
    """Result of read_wedges, usable as dict or unpacked as (smiles, cip_labels).

    ``mol`` is the molecule with its new stereo, in the atom order of the input.
    """

    def __init__(self, data: dict, mol: Chem.Mol | None = None):
        super().__init__(data)
        self.mol = mol

    def __getitem__(self, key):
        if isinstance(key, int):
            if key == 0:
                return self["smiles"]
            if key == 1:
                return self["cip_labels"]
        return super().__getitem__(key)

    def __iter__(self):
        yield self["smiles"]
        yield self["cip_labels"]

    def __eq__(self, other) -> bool:
        if isinstance(other, str):
            other_mol = mol_from_smiles(other)
            my_mol = mol_from_smiles(self["smiles"])
            if other_mol is not None and my_mol is not None:
                return stereo_smiles(my_mol) == stereo_smiles(other_mol)
            return self["smiles"] == other
        return super().__eq__(other)


class ImageResultDict(dict):
    """JSON-serializable result dictionary that also proxies PIL.Image.Image attributes."""

    def __init__(self, data: dict[str, Any], image: Image.Image | None = None):
        super().__init__(data)
        self._image = image

    @property
    def image(self) -> Image.Image | None:
        return self._image

    def __getitem__(self, key):
        if key == "image":
            return self._image
        return super().__getitem__(key)

    def __getattr__(self, name: str):
        if self._image is not None and hasattr(self._image, name):
            return getattr(self._image, name)
        raise AttributeError(name)


class SnappedPoint(dict):
    """2D atom coordinate supporting both point['x']/point['y'] and point[0]/point[1]."""

    def __getitem__(self, key):
        if key == 0:
            return super().__getitem__("x")
        if key == 1:
            return super().__getitem__("y")
        return super().__getitem__(key)

    def __iter__(self):
        yield float(super().__getitem__("x"))
        yield float(super().__getitem__("y"))

    def __len__(self) -> int:
        return 2

    def __array__(self, dtype=None):
        return np.array([super().__getitem__("x"), super().__getitem__("y")], dtype=dtype or float)


class SnappedPointsList(list):
    """List of SnappedPoint entries that also behaves like an (N, 2) numpy float array."""

    @property
    def shape(self) -> tuple[int, int]:
        return (len(self), 2)

    def __array__(self, dtype=None):
        if not self:
            return np.zeros((0, 2), dtype=dtype or float)
        return np.array([[p["x"], p["y"]] for p in self], dtype=dtype or float)

    def __getitem__(self, idx):
        if isinstance(idx, tuple):
            return np.asarray(self)[idx]
        return super().__getitem__(idx)


class MarkushEnumerationResult(dict):
    """Dictionary mapping label -> canonical SMILES while also exposing .products/.results metadata."""

    def __init__(self, mapping: dict[str, Any], meta: dict[str, Any] | None = None):
        super().__init__(mapping)
        self._meta = dict(meta or {})

    def __getitem__(self, key):
        if super().__contains__(key):
            return super().__getitem__(key)
        if key in self._meta:
            return self._meta[key]
        raise KeyError(key)

    def get(self, key, default=None):
        if super().__contains__(key):
            return super().__getitem__(key)
        return self._meta.get(key, default)


def _mol(smiles: str | Chem.Mol | None) -> Chem.Mol | None:
    if isinstance(smiles, Chem.Mol):
        return Chem.Mol(smiles) if smiles.GetNumAtoms() else None
    mol = mol_from_smiles(str(smiles or ""))
    return mol if mol is not None and mol.GetNumAtoms() else None


def _parity(perm: list[int]) -> int:
    perm = list(perm)
    swaps = 0
    for i in range(len(perm)):
        while perm[i] != i:
            j = perm[i]
            perm[i], perm[j] = perm[j], perm[i]
            swaps += 1
    return swaps % 2


def cip_labels(mol: Chem.Mol | str) -> dict[int, str]:
    """Atom index -> R/S (or '?' when unassigned) for each tetrahedral stereocenter."""
    parsed = _mol(mol)
    if parsed is None:
        return {}
    m = Chem.Mol(parsed)
    rdCIPLabeler.AssignCIPLabels(m)
    return {
        i: m.GetAtomWithIdx(i).GetPropsAsDict().get("_CIPCode", c)
        for i, c in Chem.FindMolChiralCenters(m, includeUnassigned=True, useLegacyImplementation=False)
    }


def mcs_map(tgt: Chem.Mol, src: Chem.Mol, timeout: int = 20) -> tuple[dict[int, int], int]:
    """Source atom index -> target atom index over the maximum common substructure, and its size."""
    res = rdFMCS.FindMCS(
        [tgt, src],
        atomCompare=rdFMCS.AtomCompare.CompareElements,
        bondCompare=rdFMCS.BondCompare.CompareOrder,
        ringMatchesRingOnly=True,
        completeRingsOnly=True,
        timeout=timeout,
    )
    if res.numAtoms < 0.6 * min(tgt.GetNumHeavyAtoms(), src.GetNumHeavyAtoms()):
        res = rdFMCS.FindMCS(
            [tgt, src],
            atomCompare=rdFMCS.AtomCompare.CompareAny,
            bondCompare=rdFMCS.BondCompare.CompareOrder,
            ringMatchesRingOnly=True,
            completeRingsOnly=True,
            timeout=timeout,
        )
    if not res.numAtoms:
        return {}, 0
    patt = Chem.MolFromSmarts(res.smartsString)
    if patt is None:
        return {}, 0
    src_match = src.GetSubstructMatch(patt)
    tgt_match = tgt.GetSubstructMatch(patt)
    if not src_match or not tgt_match:
        return {}, 0
    return dict(zip(src_match, tgt_match)), res.numAtoms


def copy_stereo(tgt: Chem.Mol, src: Chem.Mol, s2t: dict[int, int]) -> tuple[Chem.Mol, list[dict]]:
    """Target molecule (same atom order) carrying the source's tetrahedral stereo over the atom map s2t."""
    centers = []
    out = Chem.RWMol(tgt)
    for a in out.GetAtoms():
        a.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    for sa in src.GetAtoms():
        tag = sa.GetChiralTag()
        if tag not in (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW):
            continue
        si = sa.GetIdx()
        if si not in s2t:
            centers.append({"source_atom": si, "status": "unmapped"})
            continue
        ti = s2t[si]
        ta = out.GetAtomWithIdx(ti)
        s_nbrs = [b.GetOtherAtomIdx(si) for b in sa.GetBonds()]
        t_nbrs = [b.GetOtherAtomIdx(ti) for b in ta.GetBonds()]
        mapped = [s2t.get(n) for n in s_nbrs]
        missing_t = [n for n in t_nbrs if n not in mapped]
        if mapped.count(None) == 1 and len(missing_t) == 1:
            mapped[mapped.index(None)] = missing_t[0]
        if None in mapped or len(mapped) != len(t_nbrs) or sorted(mapped) != sorted(t_nbrs):
            centers.append({"source_atom": si, "target_atom": ti, "status": "ambiguous"})
            continue
        perm = [t_nbrs.index(m) for m in mapped]
        flip = _parity(perm) == 1
        if len(s_nbrs) == 3 and (sa.GetTotalNumHs() == 1) != (ta.GetTotalNumHs() == 1):
            centers.append({"source_atom": si, "target_atom": ti, "status": "hydrogen mismatch"})
            continue
        new = (
            tag
            if not flip
            else (
                Chem.ChiralType.CHI_TETRAHEDRAL_CCW
                if tag == Chem.ChiralType.CHI_TETRAHEDRAL_CW
                else Chem.ChiralType.CHI_TETRAHEDRAL_CW
            )
        )
        ta.SetChiralTag(new)
        centers.append({"source_atom": si, "target_atom": ti, "status": "copied"})
    mol = out.GetMol()
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return mol, centers


def _count_specified_tetrahedral(mol: Chem.Mol) -> int:
    tetra = (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW)
    return sum(1 for a in mol.GetAtoms() if a.GetChiralTag() in tetra)


def transfer_stereo(
    src_mol: Chem.Mol | str,
    dst_mol: Chem.Mol | str,
    timeout: int = 20,
) -> TransferStereoResult:
    """Transfer tetrahedral stereocenters from src_mol onto dst_mol over their MCS map.

    Also supports (target_flat, source_chiral) argument ordering when the first
    argument has no specified tetrahedral stereocenters and the second does.
    """
    m1 = _mol(src_mol)
    m2 = _mol(dst_mol)
    if m1 is None or m2 is None:
        raise ValueError("invalid SMILES or molecule for transfer_stereo")
    if _count_specified_tetrahedral(m1) == 0 and _count_specified_tetrahedral(m2) > 0:
        src, tgt = m2, m1
    else:
        src, tgt = m1, m2
    s2t, n = mcs_map(tgt, src, timeout)
    mol, centers = copy_stereo(tgt, src, s2t)
    smiles = stereo_smiles(mol)
    report = {
        "mcs_atoms": n,
        "target_atoms": tgt.GetNumHeavyAtoms(),
        "source_atoms": src.GetNumHeavyAtoms(),
        "centers": centers,
        "atom_map": s2t,
        "cip_labels": cip_labels(mol),
    }
    return TransferStereoResult(smiles, mol, report)


def _stereo_from_wedges_mapped(
    mapped_smiles: str,
    centers: dict[int, dict[int, tuple]],
    *,
    flip_y: bool = True,
) -> str:
    """Assign tetrahedral centers from wedge drawings on an atom-mapped SMILES.

    *centers* maps the map number of a centre to ``{map number of a neighbour:
    (dx, dy, kind)}``.
    """
    params = Chem.SmilesParserParams()
    params.removeHs = False
    mol = Chem.MolFromSmiles(mapped_smiles, params)
    if mol is None:
        raise ValueError("invalid mapped SMILES")
    by_map = {a.GetAtomMapNum(): a.GetIdx() for a in mol.GetAtoms() if a.GetAtomMapNum()}
    out = _apply_wedges(
        mol,
        {by_map[c]: {by_map[n]: v for n, v in nbrs.items()} for c, nbrs in centers.items()},
        flip_y=flip_y,
        name=lambda i: mol.GetAtomWithIdx(i).GetAtomMapNum(),
    )
    for a in out.GetAtoms():
        a.SetAtomMapNum(0)
    Chem.AssignStereochemistry(out, cleanIt=True, force=True)
    return stereo_smiles(without_hydrogens(out))


def _apply_wedges(mol: Chem.Mol, centers: dict[int, dict[int, tuple]], *, flip_y: bool = True, name=int) -> Chem.Mol:
    """A copy of *mol* with the tetrahedral tags that drawn wedges give.

    *centers* maps an atom index to ``{neighbour index: (dx, dy, kind)}``;
    *name* turns an index into the number the caller uses, for messages.
    """
    final = Chem.RWMol(mol)
    y_sign = -1.0 if flip_y else 1.0
    for c, nbrs in centers.items():
        work = Chem.RWMol(mol)
        missing = [
            name(n.GetIdx())
            for n in mol.GetAtomWithIdx(c).GetNeighbors()
            if n.GetAtomicNum() > 1 and n.GetIdx() not in nbrs
        ]
        if missing:
            raise ValueError(f"center {name(c)}: directions missing for neighbour atom(s) {missing}")
        rdDepictor.Compute2DCoords(work)
        conf = work.GetConformer()
        conf.SetAtomPosition(c, (0.0, 0.0, 0.0))
        for n, (dx, dy, kind) in nbrs.items():
            length = (dx * dx + dy * dy) ** 0.5 or 1.0
            conf.SetAtomPosition(n, (dx / length, y_sign * dy / length, 0.0))
            bond = work.GetBondBetweenAtoms(c, n)
            order = bond.GetBondType()
            work.RemoveBond(c, n)
            work.AddBond(c, n, order)
            bond = work.GetBondBetweenAtoms(c, n)
            norm_kind = KINDS.get(str(kind).lower().strip(), "plain")
            bond.SetBondDir(
                {
                    "wedge": Chem.BondDir.BEGINWEDGE,
                    "hash": Chem.BondDir.BEGINDASH,
                }.get(norm_kind, Chem.BondDir.NONE)
            )
        m = work.GetMol()
        Chem.SanitizeMol(m)
        Chem.AssignChiralTypesFromBondDirs(m)
        tag = m.GetAtomWithIdx(c).GetChiralTag()
        wedged = any(KINDS.get(str(v[2]).lower().strip(), "plain") in ("wedge", "hash") for v in nbrs.values())
        if tag not in (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW):
            if wedged:
                raise ValueError(
                    f"center {name(c)}: the wedges do not define a tetrahedral configuration. The narrow end of a "
                    f"wedge is at its stereocentre: check which end is narrow at atom {name(c)}, and swap atom and "
                    "neighbor if it is the other one"
                )
            continue
        # Copy the tag by neighbour-order parity (bond order differs between work and final),
        # so centres without an R/S label (ring cis/trans, pseudoasymmetric) survive.
        order_m = [b.GetOtherAtomIdx(c) for b in m.GetAtomWithIdx(c).GetBonds()]
        order_f = [b.GetOtherAtomIdx(c) for b in final.GetAtomWithIdx(c).GetBonds()]
        perm = [order_m.index(i) for i in order_f]
        swaps = sum(1 for i in range(len(perm)) for j in range(i + 1, len(perm)) if perm[i] > perm[j])
        if swaps % 2:
            tag = (
                Chem.ChiralType.CHI_TETRAHEDRAL_CCW
                if tag == Chem.ChiralType.CHI_TETRAHEDRAL_CW
                else Chem.ChiralType.CHI_TETRAHEDRAL_CW
            )
        final.GetAtomWithIdx(c).SetChiralTag(tag)
    return final.GetMol()


def _atom_from_symbol(symbol: str, charge: int = 0) -> Chem.Atom:
    sym = str(symbol or "C").strip()
    if sym.startswith("[") and sym.endswith("]"):
        sub = Chem.MolFromSmiles(sym, sanitize=False)
        if sub is not None and sub.GetNumAtoms() == 1:
            atom = Chem.Atom(sub.GetAtomWithIdx(0))
            atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
            if charge:
                atom.SetFormalCharge(int(charge))
            return atom
        sym = sym[1:-1].strip()
    pt = Chem.GetPeriodicTable()
    num = 0
    if sym and sym not in ("*", "R", "X", "Ar", "Ph", "Me", "Et", "Pr", "Bu", "Bn", "Bz", "Ac", "Boc", "TBS", "OTBS", "TMS", "TIPS"):
        try:
            cand_sym = sym[0].upper() + sym[1:].lower() if len(sym) <= 2 and sym.isalpha() else ""
            if cand_sym:
                num = pt.GetAtomicNumber(cand_sym)
        except Exception:
            num = 0
    atom = Chem.Atom(max(0, num))
    if charge:
        atom.SetFormalCharge(int(charge))
    return atom


def _build_mol_from_atoms_bonds(
    atoms: list[dict[str, Any]],
    bonds: list[dict[str, Any]],
    *,
    flip_y: bool = True,
) -> tuple[Chem.Mol, dict[int, list[float]]]:
    """Construct an RDKit molecule with a 2D conformer and bond dirs from atom/bond dicts."""
    rw = Chem.RWMol()
    for idx, a in enumerate(atoms):
        sym = a.get("symbol", a.get("element", "C"))
        charge = int(a.get("charge", 0) or 0)
        rd_atom = _atom_from_symbol(sym, charge=charge)
        rd_atom.SetIntProp("ms_i", idx)
        rw.AddAtom(rd_atom)

    degrees = Counter()
    parsed_bonds = []
    for b in bonds or []:
        pair = b.get("atoms")
        if pair is None:
            pair = [b.get("begin", b.get("u")), b.get("end", b.get("v"))]
        u, v = int(pair[0]), int(pair[1])
        degrees[u] += 1
        degrees[v] += 1
        parsed_bonds.append((u, v, b))

    wedge_conf_by_atom: dict[int, list[float]] = {}
    for u, v, b in parsed_bonds:
        raw_type = str(b.get("type", b.get("order", "single"))).lower().strip()
        kind = KINDS.get(raw_type, "plain")
        if kind in ("wedge", "hash"):
            order = Chem.BondType.SINGLE
        else:
            order = _BOND_TYPE_BY_NAME.get(raw_type, Chem.BondType.SINGLE)
        # Ensure the stereocenter (higher-degree atom when the other is degree 1) is the begin atom
        begin, end, eff_kind = u, v, kind
        if kind in ("wedge", "hash") and degrees[u] == 1 and degrees[v] >= 3:
            begin, end = v, u
            if b.get("molscribe_convention"):
                eff_kind = "hash" if kind == "wedge" else "wedge"
        if rw.GetBondBetweenAtoms(begin, end) is None:
            rw.AddBond(begin, end, order)
        bond = rw.GetBondBetweenAtoms(begin, end)
        if eff_kind == "wedge":
            bond.SetBondDir(Chem.BondDir.BEGINWEDGE)
        elif eff_kind == "hash":
            bond.SetBondDir(Chem.BondDir.BEGINDASH)
        if kind in ("wedge", "hash"):
            b_conf = b.get("confidence")
            val = float(b_conf) if b_conf is not None else float(atoms[begin].get("confidence", 1.0) or 1.0)
            wedge_conf_by_atom.setdefault(begin, []).append(val)
            wedge_conf_by_atom.setdefault(end, []).append(val)

    conf = Chem.Conformer(len(atoms))
    y_sign = -1.0 if flip_y else 1.0
    for idx, a in enumerate(atoms):
        x = float(a.get("x", 0.0))
        y = float(a.get("y", 0.0))
        conf.SetAtomPosition(idx, (x, y_sign * y, 0.0))
    mol = rw.GetMol()
    mol.AddConformer(conf, assignId=True)
    try:
        Chem.SanitizeMol(mol)
    except Exception:
        mol.UpdatePropertyCache(strict=False)
        Chem.FastFindRings(mol)
    Chem.AssignChiralTypesFromBondDirs(mol)
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    rdCIPLabeler.AssignCIPLabels(mol)
    heights = {Chem.BondDir.BEGINWEDGE: 1, Chem.BondDir.BEGINDASH: -1}
    ligand_stereo.read_drawn(mol, {(b.GetBeginAtomIdx(), b.GetEndAtomIdx()): heights[b.GetBondDir()]
                                   for b in mol.GetBonds() if b.GetBondDir() in heights})
    return mol, wedge_conf_by_atom


def stereo_from_wedges(
    atoms: list[dict[str, Any]] | str,
    bonds: list[dict[str, Any]] | dict[int, dict[int, tuple]],
    *,
    flip_y: bool = True,
) -> StereoFromWedgesResult | str:
    """Build an RDKit 2D conformer from MolScribe (x, y) + wedges and extract per-atom (R/S, confidence).

    Also supports the atom-mapped SMILES signature stereo_from_wedges(mapped_smiles, centers).
    """
    if isinstance(atoms, str):
        return _stereo_from_wedges_mapped(atoms, bonds, flip_y=flip_y)

    mol, wedge_conf_by_atom = _build_mol_from_atoms_bonds(list(atoms), list(bonds), flip_y=flip_y)
    cips = cip_labels(mol)
    centers: dict[int, tuple[str, float]] = {}
    details: list[dict[str, Any]] = []
    for idx, label in sorted(cips.items()):
        if label not in ("R", "S") and idx not in wedge_conf_by_atom:
            continue
        w_confs = wedge_conf_by_atom.get(idx)
        if w_confs:
            conf_val = float(min(w_confs))
        else:
            atom_conf = atoms[idx].get("confidence") if idx < len(atoms) else None
            conf_val = float(atom_conf) if atom_conf is not None else 1.0
        centers[idx] = (label, conf_val)
        details.append({"atom": idx, "cip": label, "confidence": conf_val})

    mol_no_h = Chem.RemoveHs(mol, sanitize=False)
    try:
        Chem.SanitizeMol(mol_no_h)
    except Exception:
        mol_no_h.UpdatePropertyCache(strict=False)
    Chem.AssignStereochemistry(mol_no_h, cleanIt=True, force=True)
    smiles = stereo_smiles(mol_no_h)
    return StereoFromWedgesResult(
        {
            "smiles": smiles,
            "centers": centers,
            "cip_labels": {idx: lab for idx, (lab, _) in centers.items()},
            "confidence": {idx: conf for idx, (_, conf) in centers.items()},
            "details": details,
        },
        mol=mol_no_h,
    )


def _counts(mol: Chem.Mol) -> Counter:
    c: Counter = Counter()
    for a in mol.GetAtoms():
        c[a.GetSymbol()] += 1
        c["H"] += a.GetTotalNumHs()
    return c


def _delta(a: Chem.Mol, b: Chem.Mol) -> str:
    ca, cb = _counts(a), _counts(b)
    parts = [
        f"{'+' if ca[e] > cb[e] else '-'}{abs(ca[e] - cb[e])}{e}"
        for e in sorted(set(ca) | set(cb))
        if ca[e] != cb[e]
    ]
    return " ".join(parts)


def _rings(mol: Chem.Mol) -> list[int]:
    return sorted(len(r) for r in mol.GetRingInfo().AtomRings())


def mol_key(mol: Chem.Mol, stereo: bool = True) -> str:
    """Identity key of a molecule: InChIKey or canonical SMILES when dummy atoms are present."""
    if not any(a.GetAtomicNum() == 0 for a in mol.GetAtoms()):
        key = Chem.MolToInchiKey(mol)
        if key:
            return key if stereo else key.split("-")[0]
    m = Chem.Mol(mol)
    for a in m.GetAtoms():
        if a.GetAtomicNum() == 0:
            a.SetAtomMapNum(0)
            a.SetIsotope(0)
    return "smiles:" + Chem.MolToSmiles(m, isomericSmiles=stereo)


def stereo_compare(cand: Chem.Mol, src: Chem.Mol, s2t: dict[int, int]) -> list[dict]:
    """Per candidate stereocenter: compare implied source label with candidate's own label."""
    img, centers = copy_stereo(cand, src, s2t)
    yours, theirs = cip_labels(cand), cip_labels(img)
    out, seen = [], set()
    for c in centers:
        t = c.get("target_atom")
        if t is None:
            continue
        seen.add(t)
        if c["status"] == "copied":
            if t in theirs:
                out.append(
                    {
                        "atom": t,
                        "source_atom": c["source_atom"],
                        "reading": theirs[t],
                        "yours": yours.get(t, "none"),
                        "same": theirs[t] == yours.get(t),
                    }
                )
        else:
            out.append(
                {
                    "atom": t,
                    "source_atom": c["source_atom"],
                    "reading": "?",
                    "yours": yours.get(t, "none"),
                    "same": None,
                    "note": c["status"],
                }
            )
    for t, lab in yours.items():
        if t not in seen and lab != "?":
            out.append({"atom": t, "reading": "none", "yours": lab, "same": None, "note": "no stereo in the reading"})
    return sorted(out, key=lambda x: x["atom"])


def reader_labels(yours: str, reader: str) -> dict[int, str] | None:
    """CIP label each stereocentre of yours has in reader's SMILES; None when skeletons differ."""
    a, b = _mol(yours), _mol(reader)
    if a is None or b is None or mol_key(a, False) != mol_key(b, False):
        return None
    match = b.GetSubstructMatch(a)
    s2t = {bi: ai for ai, bi in enumerate(match)} if match else mcs_map(a, b, 10)[0]
    return {c["atom"]: c["reading"] for c in stereo_compare(a, b, s2t) if c["reading"] in ("R", "S")}


def compare(
    a_smiles: str,
    b_smiles: str,
    a_name: str = "yours",
    b_name: str = "the reading",
    stereo: bool = True,
) -> list[str]:
    """Plain-language differences between two SMILES; atom indices are those of a_smiles."""
    a, b = _mol(a_smiles), _mol(b_smiles)
    if a is None or b is None:
        return [f"{b_name}: no valid SMILES to compare."]
    if mol_key(a) == mol_key(b):
        return [f"{b_name}: no difference from {a_name} (a reading, not a check of the image)."]
    if not stereo and mol_key(a, False) == mol_key(b, False):
        return [f"{b_name}: no skeleton difference from {a_name} (a reading, not a check of the image)."]
    lines = []
    if mol_key(a, False) == mol_key(b, False):
        match = b.GetSubstructMatch(a)
        s2t = {bi: ai for ai, bi in enumerate(match)} if match else mcs_map(a, b, 10)[0]
        head = f"{b_name}: no skeleton difference from {a_name}"
    else:
        s2t, _ = mcs_map(a, b, 10)
        common = set(s2t.values())
        outside = [f"{i} {a.GetAtomWithIdx(i).GetSymbol()}" for i in range(a.GetNumAtoms()) if i not in common]
        extra = b.GetNumAtoms() - len(s2t)
        head = (
            f"{b_name}: skeleton differs from {a_name}. Formula {a_name} {rdMolDescriptors.CalcMolFormula(a)}, "
            f"{b_name} {rdMolDescriptors.CalcMolFormula(b)} "
            + (
                f"({a_name} {_delta(a, b)} relative to {b_name}). "
                if _delta(a, b)
                else "(same formula: the same atoms connected differently, e.g. a substituent at another position). "
            )
            + f"Ring sizes {a_name} {_rings(a)}, {b_name} {_rings(b)}. "
        )
        head += (
            f"Atoms of {a_name} outside the common part: {', '.join(outside[:15])}"
            f"{' ...' if len(outside) > 15 else ''}"
            if outside
            else f"All atoms of {a_name} are in the common part"
        )
        head += f"; {b_name} has {extra} atom(s) not matched in {a_name}" if extra else ""
        lines.append(head + ".")
        head = None
    diff = [c for c in stereo_compare(a, b, s2t) if c["same"] is False] if stereo else []
    if diff:
        lines.append(
            (head + "; stereo differs at " if head else "Stereo on the common part differs at ")
            + "; ".join(f"atom {c['atom']} ({a_name} {c['yours']}, {b_name} {c['reading']})" for c in diff)
            + "."
        )
    elif head and stereo:
        lines.append(
            head
            + "; tetrahedral stereo agrees where both define it (the difference is elsewhere, "
            "e.g. a double-bond geometry or an undefined centre)."
        )
    return lines


def ms_mol(reading: dict) -> tuple[Chem.Mol | None, np.ndarray | None]:
    """Convert a MolScribe reading dict into an RDKit molecule and per-atom (x, y) pixel array."""
    if not isinstance(reading, dict) or reading.get("ok") is False:
        return None, None
    full = None
    if reading.get("molfile"):
        full = mol_from_molblock(reading["molfile"])
        if full is None:
            full = Chem.MolFromMolBlock(reading["molfile"], sanitize=False, removeHs=False)
            if full is not None:
                full.UpdatePropertyCache(strict=False)
                Chem.AssignChiralTypesFromBondDirs(full)
                Chem.AssignStereochemistry(full, cleanIt=True, force=True)
    atoms = reading.get("atoms") or []
    bonds = reading.get("bonds") or []
    if full is None and atoms and bonds:
        try:
            full, _ = _build_mol_from_atoms_bonds(atoms, bonds, flip_y=False)
        except Exception:
            full = None
    if full is None and reading.get("smiles"):
        full = mol_from_smiles(str(reading["smiles"]))
        if full is not None:
            for a in full.GetAtoms():
                a.SetIntProp("ms_i", a.GetIdx())
    if full is None:
        return None, None
    for a in full.GetAtoms():
        if not a.HasProp("ms_i"):
            a.SetIntProp("ms_i", a.GetIdx())
    mol = Chem.RemoveHs(full, sanitize=False)
    try:
        Chem.SanitizeMol(mol)
    except Exception:
        mol.UpdatePropertyCache(strict=False)
        Chem.FastFindRings(mol)
    xy = None
    if atoms and len(atoms) >= full.GetNumAtoms():
        try:
            xy = np.array(
                [[float(atoms[a.GetIntProp("ms_i")]["x"]), float(atoms[a.GetIntProp("ms_i")]["y"])] for a in mol.GetAtoms()],
                dtype=float,
            )
        except Exception:
            xy = None
    elif atoms and len(atoms) == mol.GetNumAtoms():
        try:
            xy = np.array([[float(a["x"]), float(a["y"])] for a in atoms], dtype=float)
        except Exception:
            xy = None
    return mol, xy


_T = np.linspace(0.15, 0.85, 12)


def _along(ink: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Mean ink along the segments a -> b (arrays of points, last axis x/y)."""
    h, w = ink.shape
    sx = a[..., 0, None] + (b[..., 0, None] - a[..., 0, None]) * _T
    sy = a[..., 1, None] + (b[..., 1, None] - a[..., 1, None]) * _T
    return ink[np.clip(sy.round().astype(int), 0, h - 1), np.clip(sx.round().astype(int), 0, w - 1)].mean(-1)


def _open_image(image_or_path: str | Path | Image.Image) -> Image.Image:
    if isinstance(image_or_path, Image.Image):
        return image_or_path
    return Image.open(Path(image_or_path))


def _snap_core(
    image: Image.Image,
    xy: np.ndarray,
    bond_pairs: list[tuple[int, int]],
    num_atoms: int,
    extra: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray | None]:
    if not bond_pairs or len(xy) == 0:
        return xy.copy(), (None if extra is None else extra.copy())
    ink_arr = (np.asarray(image.convert("L").filter(ImageFilter.MinFilter(3)), float) < 150).astype(float)
    bonds = np.array(bond_pairs, dtype=int)
    length = float(np.median(np.hypot(*(xy[bonds[:, 0]] - xy[bonds[:, 1]]).T))) or 10.0
    c = xy.mean(0)
    scales = np.array([(a, b) for a in np.arange(0.7, 1.31, 0.05) for b in np.arange(0.7, 1.31, 0.05)])
    steps = np.arange(-0.6 * length, 0.6 * length + 0.1, max(1.0, length / 12))
    shifts = np.array([(a, b) for a in steps for b in steps])
    scale, shift = np.ones(2), np.zeros(2)
    for _ in range(3):
        pts = c + (xy[None] - c) * scales[:, None, :] + shift
        score = _along(ink_arr, pts[:, bonds[:, 0]], pts[:, bonds[:, 1]]).mean(1) - 0.01 * np.abs(scales - 1).sum(1)
        scale = scales[int(np.argmax(score))]
        pts = c + (xy[None] - c) * scale + shifts[:, None, :]
        score = _along(ink_arr, pts[:, bonds[:, 0]], pts[:, bonds[:, 1]]).mean(1) - 0.01 * np.hypot(*shifts.T) / length
        shift = shifts[int(np.argmax(score))]
    start = c + (xy - c) * scale + shift
    moved = None if extra is None else c + (extra - c) * scale + shift
    pts = start.copy()
    nbrs: list[list[int]] = [[] for _ in range(num_atoms)]
    for u, v in bond_pairs:
        if 0 <= u < num_atoms and 0 <= v < num_atoms:
            nbrs[u].append(v)
            nbrs[v].append(u)
    r = int(max(2, 0.3 * length))
    offs = np.array(
        [(dx, dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1) if dx * dx + dy * dy <= r * r],
        float,
    )
    for _ in range(3):
        for i, nb in enumerate(nbrs):
            if nb:
                cands = start[i] + offs
                score = sum(_along(ink_arr, cands, np.broadcast_to(pts[j], cands.shape)) for j in nb) / len(nb)
                pts[i] = cands[int(np.argmax(score - 0.003 * np.hypot(*offs.T)))]
    return pts, moved


def snap_with(
    image_path: str | Path | Image.Image,
    atoms: list[dict[str, Any]] | Chem.Mol | np.ndarray,
    bonds: list[dict[str, Any]] | np.ndarray,
    extra: np.ndarray | None = None,
):
    """Align MolScribe 2D atom coordinates onto dark bond ink in image_path.

    Supports both:
    - snap_with(image_path, atoms, bonds): where atoms is a list of {'x', 'y', ...} dicts
      and bonds is a list of {'atoms': [u, v], ...} dicts.
    - snap_with(image, mol, xy, extra=None): where mol is an RDKit Mol and xy is an (N, 2) array.
    """
    image = _open_image(image_path)
    if isinstance(atoms, Chem.Mol):
        mol = atoms
        xy = np.asarray(bonds, dtype=float)
        bond_pairs = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()]
        return _snap_core(image, xy, bond_pairs, mol.GetNumAtoms(), extra=extra)

    atoms_list = list(atoms)
    if atoms_list and isinstance(atoms_list[0], dict):
        xy = np.array([[float(a["x"]), float(a["y"])] for a in atoms_list], dtype=float)
    else:
        xy = np.asarray(atoms, dtype=float)

    bond_pairs = []
    for b in bonds or []:
        if isinstance(b, dict):
            pair = b.get("atoms") or [b.get("begin", b.get("u")), b.get("end", b.get("v"))]
            bond_pairs.append((int(pair[0]), int(pair[1])))
        else:
            bond_pairs.append((int(b[0]), int(b[1])))

    pts, moved = _snap_core(image, xy, bond_pairs, len(xy), extra=extra)
    if extra is not None:
        return pts, moved
    out = SnappedPointsList()
    for idx, (nx, ny) in enumerate(pts):
        base = dict(atoms_list[idx]) if idx < len(atoms_list) and isinstance(atoms_list[idx], dict) else {}
        base["x"] = float(nx)
        base["y"] = float(ny)
        out.append(SnappedPoint(base))
    return out


def snap(image: Image.Image | str | Path, mol: Chem.Mol, xy: np.ndarray) -> np.ndarray:
    """MolScribe atom positions moved onto the drawn bonds."""
    return snap_with(image, mol, xy)[0]


def _wedges(
    reading: dict,
    mol: Chem.Mol,
    s2t: dict[int, int],
    centres: set[int],
    xy: np.ndarray | None = None,
    hpos: dict[int, np.ndarray] | None = None,
) -> dict[int, list[dict]]:
    """Extract MolScribe wedge and hash bonds mapped to candidate stereocenters."""
    full2red = {a.GetIntProp("ms_i"): a.GetIdx() for a in mol.GetAtoms() if a.HasProp("ms_i")}
    if not full2red:
        full2red = {i: i for i in range(mol.GetNumAtoms())}
    flip = {"wedge": "hash", "hash": "wedge"}
    out: dict[int, list[dict]] = {}
    for b in reading.get("bonds") or []:
        raw_type = str(b.get("type", "")).lower().strip()
        kind = KINDS.get(raw_type)
        if kind not in ("wedge", "hash"):
            if "wedge" in raw_type:
                kind = "wedge" if raw_type.startswith("solid") else "hash"
            else:
                continue
        pair = b.get("atoms") or [b.get("begin", b.get("u")), b.get("end", b.get("v"))]
        i, j = int(pair[0]), int(pair[1])
        for c_ms, n_ms, k in ((i, j, kind), (j, i, flip[kind])):
            c = s2t.get(full2red.get(c_ms, -1))
            if c is None or c not in centres:
                continue
            n = "H" if n_ms not in full2red else s2t.get(full2red[n_ms])
            if n is not None:
                entry = {"atom": c, "neighbor": n, "kind": k, "confidence": b.get("confidence")}
                if n == "H" and xy is not None and hpos and n_ms in hpos:
                    entry["dir"] = [float(v) for v in hpos[n_ms] - xy[full2red[c_ms]]]
                out.setdefault(c, []).append(entry)
    return out


def _extend(cand: Chem.Mol, mol: Chem.Mol, s2t: dict[int, int]) -> dict[int, int]:
    """Pair a lone unmapped candidate neighbor with a lone unmapped reading neighbor around each mapped atom."""
    ext = dict(s2t)
    for s, t in s2t.items():
        open_c = [n.GetIdx() for n in cand.GetAtomWithIdx(t).GetNeighbors() if n.GetIdx() not in ext.values()]
        open_r = [n.GetIdx() for n in mol.GetAtomWithIdx(s).GetNeighbors() if n.GetIdx() not in ext]
        if len(open_c) == 1 and len(open_r) == 1:
            ext[open_r[0]] = open_c[0]
    return ext


def _ligand_stereo_entries(cand: Chem.Mol, reading: Chem.Mol, s2t: dict[int, int]) -> list[dict]:
    """The allenes, cumulenes and spiro atoms of the candidate or the reading, as entries of the audit."""
    shown = Chem.Mol(cand)
    for element, _ in ligand_stereo.marked(cand):
        ligand_stereo.clear(shown, element)
    ligand_stereo.carry(reading, shown, s2t)
    yours, read = ({element.holders[0]: (sign, label) for (element, sign), (_, label) in
                    zip(ligand_stereo.marked(mol), ligand_stereo.descriptors(mol))} for mol in (cand, shown))
    entries = []
    for atom in sorted({*yours, *read}):
        sign, label = yours.get(atom, (0, "none"))
        read_sign, read_label = read.get(atom, (0, "none"))
        status = ("unreadable_in_image" if not read_sign else "missing_in_candidate" if not sign
                  else "agreed" if sign == read_sign else "conflict")
        entries.append({"atom": atom, "yours": label, "candidate": label, "reading": read_label,
                        "same": sign == read_sign if sign and read_sign else None, "status": status,
                        "note": "configuration of an allene, cumulene, spiro atom or bridged biaryl axis"})
    return entries


def audit_stereo_wedges(
    candidate_smiles: str,
    molscribe_reading: dict,
    image_path: str | Path | Image.Image | None = None,
) -> dict:
    """Map candidate_smiles onto molscribe_reading via MCS and return stereocenter agreement/conflict diagnostics."""
    cand = _mol(candidate_smiles)
    mol, xy = ms_mol(molscribe_reading)
    if cand is None or mol is None:
        return {
            "status": "unusable",
            "agreed": [],
            "conflicts": [],
            "missing_in_candidate": [],
            "unreadable_in_image": [],
            "centers": [],
            "coverage": 0.0,
            "s2t": {},
            "mol": mol,
            "xy": xy,
            "cand": cand,
            "pos": {},
        }
    atoms = molscribe_reading.get("atoms") or []
    h_ms = [i for i, at in enumerate(atoms) if str(at.get("symbol", "")).strip("[]") == "H"]
    h_raw = np.array([[atoms[i]["x"], atoms[i]["y"]] for i in h_ms], float) if h_ms else None
    hxy = h_raw
    if image_path is not None and xy is not None:
        image = _open_image(image_path)
        xy, hxy = snap_with(image, mol, xy, h_raw)
    hpos = dict(zip(h_ms, hxy)) if hxy is not None else {}
    s2t, _ = mcs_map(cand, mol, 10)
    real = [a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum() > 0]
    coverage = sum(i in s2t for i in real) / max(1, len(real))
    yours = cip_labels(cand)
    ext = _extend(cand, mol, s2t)
    wedges = _wedges(molscribe_reading, mol, ext, set(yours), xy, hpos) if xy is not None else {}
    pos = {t: (float(xy[s][0]), float(xy[s][1])) for s, t in ext.items()} if xy is not None else {}
    fallback_by_atom = {c["atom"]: c for c in stereo_compare(cand, mol, s2t)}

    centers = []
    agreed = []
    conflicts = []
    missing_in_candidate = []
    unreadable_in_image = []

    for c in sorted(yours):
        cand_label = yours.get(c, "none")
        entry: dict[str, Any] = {
            "atom": c,
            "yours": cand_label,
            "candidate": cand_label,
            "reading": "none",
            "same": None,
        }
        label = None
        conf_val = None
        if c in wedges and pos:
            try:
                new, _ = read_wedges(candidate_smiles, wedges[c], [pos])
                newmol = _mol(new)
                if newmol is not None:
                    match = newmol.GetSubstructMatch(cand)
                    if match:
                        label = cip_labels(newmol).get(match[c])
                        conf_val = min(
                            (float(w["confidence"]) if w.get("confidence") is not None else 1.0)
                            for w in wedges[c]
                        )
            except (ValueError, IndexError) as exc:
                entry["note"] = f"wedge not usable: {exc}"
        if label is None and c in fallback_by_atom:
            fb = fallback_by_atom[c]
            if fb.get("reading") in ("R", "S"):
                label = fb["reading"]
                conf_val = float(molscribe_reading.get("confidence", 1.0) or 1.0)

        if label in ("R", "S"):
            entry["reading"] = label
            if conf_val is not None:
                entry["confidence"] = conf_val
            if cand_label in ("R", "S"):
                is_same = label == cand_label
                entry["same"] = is_same
                if is_same:
                    entry["status"] = "agreed"
                    agreed.append(entry)
                else:
                    entry["status"] = "conflict"
                    conflicts.append(entry)
            else:
                entry["same"] = None
                entry["status"] = "missing_in_candidate"
                entry["note"] = "stereocenter has wedge in reading but is unassigned in candidate"
                missing_in_candidate.append(entry)
        else:
            if "note" not in entry:
                entry["note"] = "no wedge read at this centre" if c in set(s2t.values()) else "not mapped"
            if cand_label in ("R", "S"):
                entry["status"] = "unreadable_in_image"
                unreadable_in_image.append(entry)
            else:
                entry["status"] = "unassigned"
        centers.append(entry)

    for entry in _ligand_stereo_entries(cand, mol, s2t):
        centers.append(entry)
        {"agreed": agreed, "conflict": conflicts, "missing_in_candidate": missing_in_candidate,
         "unreadable_in_image": unreadable_in_image}[entry["status"]].append(entry)

    if conflicts:
        status = "conflict"
    elif missing_in_candidate:
        status = "missing_stereo"
    elif agreed and not unreadable_in_image:
        status = "agreed"
    elif agreed:
        status = "partial"
    elif unreadable_in_image:
        status = "unreadable"
    else:
        status = "no_stereo"

    return {
        "status": status,
        "agreed": agreed,
        "conflicts": conflicts,
        "missing_in_candidate": missing_in_candidate,
        "unreadable_in_image": unreadable_in_image,
        "centers": centers,
        "coverage": coverage,
        "s2t": s2t,
        "mol": mol,
        "xy": xy,
        "cand": cand,
        "pos": pos,
    }


def audit(cand_smiles: str, reading: dict, image: Image.Image | str | Path | None = None) -> dict | None:
    """Backward-compatible wrapper around audit_stereo_wedges returning None when unusable."""
    res = audit_stereo_wedges(cand_smiles, reading, image_path=image)
    if res.get("status") == "unusable":
        return None
    return res


def audit_text(a: dict, confidence: float | None = None) -> str:
    """Format human-readable stereocenter audit report."""
    conf = f", confidence {confidence:.2f}" if confidence is not None else ""
    checked = [c for c in a["centers"] if c["same"] is not None]
    bad = [c for c in checked if not c["same"]]
    lines = [
        f"Stereo check: the wedges MolScribe found in this box{conf}, at its atom positions snapped onto the "
        "drawn bonds, turned into R/S by RDKit on your skeleton:"
    ]
    if not a["centers"]:
        lines.append("  no stereocenters in your SMILES or in the reading.")
    weak = confidence is not None and confidence < WEAK
    for c in bad:
        wc = c.get("confidence") or 0
        if wc < WEAK or weak:
            lines.append(
                f"  atom {c['atom']}: a low-confidence wedge reading (wedge {wc:.2f}"
                f"{f', whole reading {confidence:.2f}' if weak else ''}) gives {c['reading']}, your SMILES has "
                f"{c['yours']}. This is only a hint: MolScribe is often wrong at this confidence; decide from the "
                "image, and keep your reading if the wedges there look as you wrote them."
            )
        else:
            lines.append(
                f"  atom {c['atom']}: the image wedges give {c['reading']}, your SMILES has {c['yours']}  "
                f"<-- differs (wedge confidence {wc:.2f})"
            )
    if checked and not bad:
        lines.append(f"  all {len(checked)} centre(s) MolScribe could map agree with your SMILES.")
    elif checked:
        lines.append(f"  {len(checked) - len(bad)} other centre(s) agree.")
    rest = [c for c in a["centers"] if c["same"] is None]
    if rest:
        lines.append("  not checked: " + ", ".join(f"atom {c['atom']} ({c.get('note', '')})" for c in rest) + ".")
    if bad:
        lines.append(
            "  MolScribe misreads wedges too: zoom on each differing centre (the patches below) and decide "
            "from the image; then fix it with read_wedges or edit_structure."
        )
    return "\n".join(lines)


def _render_overlay_with_stats(
    crop: Image.Image,
    a: dict,
    max_patches: int = 4,
) -> tuple[Image.Image | None, dict[str, int]]:
    xy, mol, cand, s2t = a["xy"], a["mol"], a["cand"], a["s2t"]
    if xy is None or mol is None or cand is None:
        return None, {"shared_bonds": 0, "candidate_only_bonds": 0, "reading_only_bonds": 0, "patch_count": 0}
    t2s = {t: s for s, t in s2t.items()}
    f = max(1.0, 700 / max(crop.size))
    base = crop.convert("RGB").resize((round(crop.width * f), round(crop.height * f)), Image.LANCZOS)
    im = Image.blend(base, Image.new("RGB", base.size, "white"), 0.6)
    d = ImageDraw.Draw(im)
    p = lambda s: (float(xy[s][0] * f), float(xy[s][1] * f))  # noqa: E731
    shared_bonds = 0
    cand_only_bonds = 0
    reading_only_bonds = 0
    for b in mol.GetBonds():
        i, j = b.GetBeginAtomIdx(), b.GetEndAtomIdx()
        if mol.GetAtomWithIdx(i).GetAtomicNum() == 0 or mol.GetAtomWithIdx(j).GetAtomicNum() == 0:
            continue
        if i not in s2t or j not in s2t or cand.GetBondBetweenAtoms(s2t[i], s2t[j]) is None:
            d.line([p(i), p(j)], fill=BLUE, width=5)
            reading_only_bonds += 1
    for b in cand.GetBonds():
        i, j = t2s.get(b.GetBeginAtomIdx()), t2s.get(b.GetEndAtomIdx())
        if i is None or j is None:
            cand_only_bonds += 1
            continue
        ok = mol.GetBondBetweenAtoms(i, j) is not None
        if ok:
            shared_bonds += 1
        else:
            cand_only_bonds += 1
        d.line([p(i), p(j)], fill=GREEN if ok else RED, width=3 if ok else 5)
    for s in range(mol.GetNumAtoms()):
        if s not in s2t and mol.GetAtomWithIdx(s).GetAtomicNum() > 0:
            x, y = p(s)
            d.ellipse([x - 7, y - 7, x + 7, y + 7], outline=BLUE, width=3)
    bad = [c for c in a["centers"] if c["same"] is False and c["atom"] in t2s]
    for c in a["centers"]:
        if c["atom"] in t2s:
            x, y = p(t2s[c["atom"]])
            col = RED if c["same"] is False else (0, 0, 0)
            if c["same"] is False:
                d.ellipse([x - 14, y - 14, x + 14, y + 14], outline=RED, width=3)
            d.text((x + 9, y - 22), f"{c['atom']}:{c['yours']}", fill=col, font=_BIG)
    d.text(
        (6, 4),
        "green: bond in both   red: only in your SMILES   blue: only in the MolScribe reading",
        fill=(0, 0, 0),
        font=_FONT,
    )
    patches = []
    if bad:
        lengths = [np.hypot(*(xy[b.GetBeginAtomIdx()] - xy[b.GetEndAtomIdx()])) for b in mol.GetBonds()]
        r = 1.8 * float(np.median(lengths)) if lengths else 40.0
        for c in bad[:max_patches]:
            s = t2s[c["atom"]]
            cx, cy = xy[s]
            box = (int(cx - r), int(cy - r), int(cx + r), int(cy + r))
            g = 240 / (2 * r)
            patch = crop.convert("RGB").crop(box).resize((240, 240), Image.LANCZOS)
            pd = ImageDraw.Draw(patch)
            for n in [s] + [nb.GetIdx() for nb in mol.GetAtomWithIdx(s).GetNeighbors()]:
                if n in s2t:
                    px, py = (xy[n][0] - box[0]) * g, (xy[n][1] - box[1]) * g
                    pd.text((px + 5, py - 18), str(s2t[n]), fill=RED if n == s else BLUE, font=_BIG)
            title = Image.new("RGB", (240, 22), "white")
            ImageDraw.Draw(title).text(
                (3, 3),
                f"atom {c['atom']}: image {c['reading']}, yours {c['yours']}",
                fill=RED,
                font=_FONT,
            )
            col = Image.new("RGB", (240, 262), "white")
            col.paste(title, (0, 0))
            col.paste(patch, (0, 22))
            patches.append(col)
    stats = {
        "shared_bonds": shared_bonds,
        "candidate_only_bonds": cand_only_bonds,
        "reading_only_bonds": reading_only_bonds,
        "patch_count": len(patches),
    }
    if not patches:
        return im, stats
    h = max(im.height, 262 * ((len(patches) + 1) // 2))
    out = Image.new("RGB", (im.width + 10 + 245 * min(2, len(patches)), h), "white")
    out.paste(im, (0, 0))
    for k, pt in enumerate(patches):
        out.paste(pt, (im.width + 10 + 245 * (k % 2), 262 * (k // 2)))
    return out, stats


def overlay(crop: Image.Image, a: dict, max_patches: int = 4) -> Image.Image | None:
    """Candidate bonds drawn at MolScribe's atom positions over the washed-out crop plus zoomed conflict patches."""
    im, _ = _render_overlay_with_stats(crop, a, max_patches=max_patches)
    return im


def render_diff_overlay(
    image_path: str | Path | Image.Image,
    candidate_smiles: str,
    molscribe_reading: dict,
    output_path: str | Path | None = None,
) -> ImageResultDict:
    """Render green (shared), red (candidate-only), and blue (reading-only) bond overlays plus 240x240 patches."""
    crop = _open_image(image_path)
    audit_res = audit_stereo_wedges(candidate_smiles, molscribe_reading, image_path=crop)
    im, stats = _render_overlay_with_stats(crop, audit_res)
    if im is None:
        im = crop.convert("RGB")
    out_str = None
    if output_path is not None:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        im.save(target)
        out_str = str(target.resolve())
    return ImageResultDict(
        {
            "ok": True,
            "output_path": out_str,
            "width": im.width,
            "height": im.height,
            "size": [im.width, im.height],
            "status": audit_res["status"],
            "agreed": audit_res["agreed"],
            "conflicts": audit_res["conflicts"],
            "missing_in_candidate": audit_res["missing_in_candidate"],
            "unreadable_in_image": audit_res["unreadable_in_image"],
            "coverage": audit_res["coverage"],
            **stats,
        },
        image=im,
    )


def _centre_list(mol: Chem.Mol) -> str:
    cs = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    return (
        "; ".join(
            f"atom {i} ({', '.join(f'{n.GetIdx()} {n.GetSymbol()}' for n in mol.GetAtomWithIdx(i).GetNeighbors())})"
            for i, _ in cs
        )
        or "none"
    )


def read_wedges(
    smiles: str,
    wedges: list[dict],
    positions: list[dict[int, tuple[float, float]]] | dict[int, tuple[float, float]] | None = None,
) -> ReadWedgesResult:
    """Set stereocentres from the wedges of a drawing.

    *positions* maps atom indices to the places where the atoms are drawn, in
    image pixels with y down.  A wedge only has a meaning together with the
    directions of the bonds around its centre, so every centre that has a wedge
    needs its own position and those of its neighbours.  All indices in the
    result, except the values of ``atom_map``, are those of the input.
    """
    mol = _mol(smiles)
    if mol is None:
        raise ValueError("the SMILES does not parse")
    by_center: dict[int, dict] = {}
    hdir: dict[int, tuple[float, float]] = {}
    for b in wedges:
        if not isinstance(b, dict):
            raise ValueError("each wedge needs atom, neighbor and kind")
        try:
            c = int(b["atom"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"each wedge needs an integer atom index, got {b.get('atom')!r}") from None
        nb = b.get("neighbor")
        kind = KINDS.get(str(b.get("kind", "")).lower().strip())
        if kind is None:
            raise ValueError(f"atom {c}: kind must be wedge, hash or plain, not {b.get('kind')!r}")
        if not 0 <= c < mol.GetNumAtoms():
            raise ValueError(
                f"atom {c} is not in the SMILES, which has atoms 0 to {mol.GetNumAtoms() - 1}; "
                f"stereocentres: {_centre_list(mol)}"
            )
        try:
            nb = "H" if str(nb).upper() == "H" else int(nb)
        except (TypeError, ValueError):
            raise ValueError(f"atom {c}: neighbor must be an atom index or \"H\", got {nb!r}") from None
        if nb != "H" and not 0 <= nb < mol.GetNumAtoms():
            raise ValueError(f"atom {c}: neighbor must be H or an index in 0..{mol.GetNumAtoms() - 1}")
        if nb in by_center.get(c, {}) and by_center[c][nb] != kind:
            raise ValueError(f"conflicting wedge kinds for atom {c} and neighbor {nb}")
        if nb != "H" and mol.GetBondBetweenAtoms(c, nb) is None:
            near = ", ".join(f"{n.GetIdx()} {n.GetSymbol()}" for n in mol.GetAtomWithIdx(c).GetNeighbors())
            raise ValueError(f"atoms {c} and {nb} are not bonded in this SMILES; atom {c} is bonded to {near}")
        if nb == "H" and mol.GetAtomWithIdx(c).GetTotalNumHs() != 1:
            near = ", ".join(f"{n.GetIdx()} {n.GetSymbol()}" for n in mol.GetAtomWithIdx(c).GetNeighbors())
            raise ValueError(
                f"atom {c} has no single implicit H to carry a wedge; its neighbours are {near}. "
                "Give the wedge as one of these atom indices (a wedge to a drawn H label only counts "
                "when the atom has exactly one H)"
            )
        if nb == "H":
            d = b.get("dir") or _COMPASS.get(str(b.get("h_at", "")).lower().replace(" ", "-").replace("_", "-"))
            if d is not None:
                hdir[c] = (float(d[0]), float(d[1]))
            elif b.get("h_at"):
                raise ValueError(f"h_at must be one of {', '.join(_COMPASS)}, not {b.get('h_at')!r}")
        by_center.setdefault(c, {})[nb] = kind

    if not by_center:
        raise ValueError("no wedge or hash bonds were given")
    for c, nbs in by_center.items():
        if not any(k != "plain" for k in nbs.values()):
            raise ValueError(f"atom {c}: no wedge or hash given; list the wedge or hashed bond at this centre")
    for c, nbs in by_center.items():
        if "H" in nbs and c not in hdir and any(k != "plain" for n, k in nbs.items() if n != "H"):
            del nbs["H"]

    pos_list = _position_maps(positions)
    h_centers = [c for c, nbs in by_center.items() if "H" in nbs]
    molh = Chem.AddHs(mol, onlyOnAtoms=tuple(h_centers)) if h_centers else Chem.Mol(mol)
    centers = {}
    for c, nbs in by_center.items():
        heavy = [n.GetIdx() for n in mol.GetAtomWithIdx(c).GetNeighbors()]
        needed = sorted([c, *heavy])
        pos = next((pm for pm in pos_list if all(i in pm for i in needed)), None)
        if pos is None:
            missing = [i for i in needed if not any(i in pm for pm in pos_list)] or needed
            raise ValueError(
                f"atom {c}: positions are needed for the wedged centre and its neighbours, and there are none for "
                f"atom(s) {', '.join(map(str, missing))}. Give positions as {{atom index: [x, y]}} read off the "
                "drawing, in image pixels with y down"
            )
        cx, cy = pos[c]
        vec = {n: (pos[n][0] - cx, pos[n][1] - cy) for n in heavy}
        entry = {n: (dx, dy, nbs.get(n, "plain")) for n, (dx, dy) in vec.items()}
        if "H" in nbs:
            h = next(n.GetIdx() for n in molh.GetAtomWithIdx(c).GetNeighbors() if n.GetIdx() >= mol.GetNumAtoms())
            if c in hdir:
                hx, hy = hdir[c]
            else:
                units = [np.array(v) / (np.hypot(*v) or 1.0) for v in vec.values()]
                hx, hy = -sum(units) if np.hypot(*sum(units)) > 0.3 else (-units[0][1], units[0][0])
            entry[h] = (float(hx), float(hy), nbs["H"])
        centers[c] = entry

    new = _apply_wedges(molh, centers)
    if h_centers:
        params = Chem.RemoveHsParameters()
        params.removeMapped = False
        for a in new.GetAtoms():
            a.SetAtomMapNum(0 if a.GetIdx() >= mol.GetNumAtoms() else a.GetIdx() + 1)
        new = Chem.RemoveHs(new, params)
        for a in new.GetAtoms():
            a.SetAtomMapNum(0)
    for a in mol.GetAtoms():
        new.GetAtomWithIdx(a.GetIdx()).SetAtomMapNum(a.GetAtomMapNum())
    Chem.AssignStereochemistry(new, cleanIt=True, force=True)

    before, after = cip_labels(mol), cip_labels(new)
    notes, warnings = [], []
    for c in centers:
        old, now = before.get(c, "none"), after.get(c, "none")
        notes.append(
            (f"atom {c}: stays {now}" if old == now else f"atom {c}: {old} -> {now}")
            + " (directions from the supplied positions)"
        )
        if new.GetAtomWithIdx(c).GetChiralTag() == Chem.ChiralType.CHI_UNSPECIFIED:
            warnings.append(
                f"the wedge at atom {c} sets no stereocentre: atom {c} has no four different substituents in this "
                "SMILES. Check the atom index, which end of the wedge is narrow, and the transcription around it"
            )
    warnings += _open_stereo(new, pos_list[0])
    drawn = Chem.Mol(new)
    _set_drawing(drawn, pos_list[0])
    smiles = stereo_smiles(new)
    order = smiles_atom_order(new)
    return ReadWedgesResult(
        {
            "smiles": smiles,
            "canonical_smiles": smiles,
            "atom_map": {int(i): k for k, i in enumerate(order)},
            "molblock": Chem.MolToMolBlock(drawn),
            "cip_labels": after,
            "notes": notes,
            "warnings": warnings,
        },
        mol=new,
    )


def _position_maps(positions) -> list[dict[int, tuple[float, float]]]:
    """Atom positions as a list of ``{index: (x, y)}``.

    Accepts such a dict (its keys may be strings, as they arrive from JSON), a
    list of dicts to try in order, or a list with one point per atom.
    """
    wrong = "positions must map atom indices to (x, y) coordinates, or list one [x, y] per atom"
    if positions is None:
        return [{}]
    raw = [positions] if isinstance(positions, dict) else list(positions)
    if raw and not any(isinstance(item, dict) or item is None for item in raw):
        raw = [dict(enumerate(raw))]
    try:
        maps = [{int(k): (float(v[0]), float(v[1])) for k, v in (pm or {}).items()} for pm in raw]
    except (TypeError, ValueError, IndexError, KeyError, AttributeError):
        raise ValueError(wrong) from None
    if not any(maps):
        raise ValueError(f"no atom coordinates were given; {wrong}")
    return maps


def _set_drawing(mol: Chem.Mol, positions: dict[int, tuple[float, float]]) -> bool:
    """Give *mol* the drawn positions (y down) with a usual bond length, or a
    computed layout and False when some atom has none."""
    pairs = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()]
    if not all(i in positions for i in range(mol.GetNumAtoms())):
        rdDepictor.Compute2DCoords(mol)
        return False
    lengths = [np.hypot(*np.subtract(positions[i], positions[j])) for i, j in pairs]
    scale = 1.5 / (float(np.median(lengths)) or 1.5) if lengths else 1.0
    conf = Chem.Conformer(mol.GetNumAtoms())
    for i in range(mol.GetNumAtoms()):
        conf.SetAtomPosition(i, (positions[i][0] * scale, -positions[i][1] * scale, 0.0))
    mol.RemoveAllConformers()
    mol.AddConformer(conf, assignId=True)
    return True


def _open_stereo(mol: Chem.Mol, positions: dict[int, tuple[float, float]]) -> list[str]:
    """Warnings for the stereocentres and double bonds *mol* leaves undefined,
    with the geometry the drawn positions imply for a double bond."""
    open_ = [s for s in Chem.FindPotentialStereo(mol) if s.specified != Chem.StereoSpecified.Specified]
    out = []
    centres = [s.centeredOn for s in open_ if s.type == Chem.StereoType.Atom_Tetrahedral]
    if centres:
        out.append(
            f"stereocentre(s) left undefined: atom {listed(centres)}. Add their wedges if the drawing shows any"
        )
    drawn = Chem.Mol(mol)
    conf = Chem.Conformer(mol.GetNumAtoms())
    for i, (x, y) in positions.items():
        if 0 <= i < mol.GetNumAtoms():
            conf.SetAtomPosition(i, (x, -y, 0.0))
    drawn.RemoveAllConformers()
    drawn.AddConformer(conf, assignId=True)
    Chem.DetectBondStereochemistry(drawn)
    Chem.AssignStereochemistry(drawn, cleanIt=True, force=True)
    names = {Chem.BondStereo.STEREOE: "E", Chem.BondStereo.STEREOZ: "Z"}
    for s in open_:
        if s.type != Chem.StereoType.Bond_Double:
            continue
        bond = drawn.GetBondWithIdx(s.centeredOn)
        ends = (bond.GetBeginAtom(), bond.GetEndAtom())
        i, j = (a.GetIdx() for a in ends)
        around = {i, j} | {n.GetIdx() for a in ends for n in a.GetNeighbors()}
        implied = names.get(bond.GetStereo()) if around <= set(positions) else None
        shown = f"; the positions show {implied}" if implied else ""
        out.append(
            f"double bond {i}={j} has no E/Z geometry{shown}. If the drawing defines it, set it with "
            "edit_structure set_ez"
        )
    return out


def listed(items, limit: int = 12) -> str:
    """The items joined by commas, with the number left out when there are more than *limit*."""
    items = [str(x) for x in items]
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return ", ".join(items[:limit]) + more


def stereo_notes(smiles: str) -> list[str]:
    """'atom 3 C: R' for each stereocenter, in the atom order of smiles."""
    mol = mol_from_smiles(smiles or "")
    if mol is None:
        return []
    rdCIPLabeler.AssignCIPLabels(mol)
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    return [
        f"atom {i} {mol.GetAtomWithIdx(i).GetSymbol()}: "
        f"{mol.GetAtomWithIdx(i).GetPropsAsDict().get('_CIPCode', c)}"
        for i, c in centers
    ]


def ink(im: Image.Image, n: int = 64) -> np.ndarray:
    g = im.convert("L")
    ys, xs = np.nonzero(np.asarray(g) < 200)
    if len(xs) == 0:
        return np.zeros((n, n))
    g = g.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)).filter(ImageFilter.MinFilter(5))
    return (np.asarray(g.resize((n, n), Image.BILINEAR)) < 200).astype(float)


def _draw_acs(mol: Chem.Mol, w: int, h: int) -> Image.Image:
    """ACS 1996 style drawing of a molecule with coordinates, scaled to fit a w x h canvas."""
    from rdkit.Chem.Draw import rdMolDraw2D

    bond = Draw.MeanBondLength(mol) or 1.0
    ready = mol_for_picture(mol)

    def render(f):
        d = rdMolDraw2D.MolDraw2DCairo(-1, -1)
        rdMolDraw2D.SetACS1996Mode(d.drawOptions(), bond / f)
        d.drawOptions().annotationFontScale = 0.9
        d.drawOptions().prepareMolsBeforeDrawing = False
        d.DrawMolecule(ready)
        d.FinishDrawing()
        return Image.open(io.BytesIO(d.GetDrawingText())).convert("RGB")

    probe = render(1.0)
    img = render(max(0.5, min(8.0, 0.95 * min(w / probe.width, h / probe.height))))
    if img.width > w or img.height > h:
        f = min(w / img.width, h / img.height)
        img = img.resize((max(1, int(img.width * f)), max(1, int(img.height * f))), Image.LANCZOS)
    out = Image.new("RGB", (w, h), "white")
    out.paste(img, ((w - img.width) // 2, (h - img.height) // 2))
    return out


def depict_like(
    smiles: str,
    reference_image_path: str | Path | Image.Image,
    output_path: str | Path | None = None,
    annotate_indices: bool = True,
    *,
    size: int = 500,
    annotate: bool | None = None,
    coords: bool = False,
):
    """Search all 16 rotations/reflections (8 x 45 deg x flip) against reference_image_path ink mask."""
    mol = mol_from_smiles(smiles or "")
    if mol is None:
        return (None, None) if coords else None
    do_annotate = annotate_indices if annotate is None else bool(annotate)
    if do_annotate:
        notes = stereo_notes(smiles)
        if notes:
            for note in notes:
                i, label = int(note.split()[1]), note.rsplit(": ", 1)[1]
                mol.GetAtomWithIdx(i).SetProp("atomNote", f"{i}:{label}")
                for n in mol.GetAtomWithIdx(i).GetNeighbors():
                    if not n.HasProp("atomNote"):
                        n.SetProp("atomNote", str(n.GetIdx()))
        else:
            for a in mol.GetAtoms():
                a.SetProp("atomNote", str(a.GetIdx()))
    rdDepictor.SetPreferCoordGen(True)
    try:
        rdDepictor.Compute2DCoords(mol)
    finally:
        rdDepictor.SetPreferCoordGen(False)
    base = mol.GetConformer().GetPositions()[:, :2]
    ref_im = _open_image(reference_image_path)
    ref = ink(ref_im)
    w, h = (
        (size, max(150, int(size * ref_im.height / max(1, ref_im.width))))
        if ref_im.width >= ref_im.height
        else (max(150, int(size * ref_im.width / max(1, ref_im.height))), size)
    )
    best = None
    for k in range(16):
        ang = (k % 8) * np.pi / 4
        rot = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
        xy = base @ rot.T
        if k >= 8:
            xy[:, 0] *= -1
        m = Chem.Mol(mol)
        conf = m.GetConformer()
        for i, (x, y) in enumerate(xy):
            conf.SetAtomPosition(i, (float(x), float(y), 0.0))
        Chem.WedgeMolBonds(m, conf)
        img = _draw_acs(m, w, h)
        a = ink(img)
        score = float((a * ref).sum() / max(1.0, ((a + ref) > 0).sum()))
        if best is None or score > best[0]:
            best = (score, img, xy, k)

    best_score, best_img, best_xy, best_k = best
    final_img = best_img
    out_str = None
    if output_path is not None:
        ref_rgb = ref_im.convert("RGB")
        scale = best_img.height / max(1, ref_rgb.height)
        ref_resized = ref_rgb.resize((max(1, int(round(ref_rgb.width * scale))), best_img.height), Image.LANCZOS)
        side_by_side = Image.new("RGB", (ref_resized.width + 10 + best_img.width, best_img.height), "white")
        side_by_side.paste(ref_resized, (0, 0))
        side_by_side.paste(best_img, (ref_resized.width + 10, 0))
        final_img = side_by_side
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        final_img.save(target)
        out_str = str(target.resolve())

    if coords:
        return (final_img, best_xy)

    return ImageResultDict(
        {
            "ok": True,
            "smiles": stereo_smiles(mol_from_smiles(smiles)),
            "output_path": out_str,
            "reference_image_path": str(reference_image_path) if isinstance(reference_image_path, (str, Path)) else None,
            "best_score": best_score,
            "best_transform": {
                "index": best_k,
                "angle_deg": (best_k % 8) * 45,
                "flipped": bool(best_k >= 8),
            },
            "width": final_img.width,
            "height": final_img.height,
            "coordinates": [[float(x), float(y)] for x, y in best_xy],
        },
        image=final_img,
    )


def _syntax_notes(smiles: str) -> tuple[list[str], dict[str, list]]:
    """Problems visible in the SMILES string itself: parentheses, brackets, and ring-closure digits."""
    notes, stack, rings, i = [], [], {}, 0
    unclosed_brackets = []
    unmatched_close_parens = []
    while i < len(smiles):
        ch = smiles[i]
        if ch == "[":
            j = smiles.find("]", i)
            if j < 0:
                notes.append(f"'[' at position {i} has no closing ']'")
                unclosed_brackets.append(i)
                break
            i = j + 1
            continue
        if ch == "(":
            stack.append(i)
        elif ch == ")":
            if stack:
                stack.pop()
            else:
                notes.append(f"')' at position {i} has no matching '('")
                unmatched_close_parens.append(i)
        elif ch == "%" or ch.isdigit():
            label, step = (smiles[i + 1 : i + 3], 3) if ch == "%" else (ch, 1)
            if label in rings:
                del rings[label]
            else:
                rings[label] = i
            i += step
            continue
        i += 1
    notes += [f"'(' at position {k} is never closed" for k in stack]
    if rings:
        notes.append(
            "ring-closure digit(s) opened but never closed: "
            + ", ".join(f"{lab} (position {pos})" for lab, pos in rings.items())
            + "; every ring digit must appear exactly twice (a digit can be reused after it closes)"
        )
    details = {
        "unclosed_parens": list(stack) + unmatched_close_parens,
        "unclosed_brackets": unclosed_brackets,
        "unclosed_rings": [{"digit": lab, "position": pos} for lab, pos in rings.items()],
    }
    return notes, details


def diagnose_smiles_error(smiles: str) -> SmilesErrorDiagnosis:
    """Capture RDKit parse errors and pinpoint unclosed parens/brackets, unclosed ring digits, and bare-bracket radicals."""
    smiles = str(smiles or "")
    msgs: list[str] = []

    class Catch(logging.Handler):
        def emit(self, rec):
            msgs.append(re.sub(r"^\[[\d:]+\]\s*", "", rec.getMessage().strip()))

    log = logging.getLogger("rdkit")
    h, kept, propagate = Catch(), log.handlers[:], log.propagate
    log.handlers, log.propagate = [h], False
    rdBase.LogToPythonLogger()
    mol = None
    try:
        mol = mol_from_smiles(smiles)
    finally:
        log.handlers, log.propagate = kept, propagate
        rdBase.LogToCppStreams()
    seen = []
    for m in msgs:
        m = re.sub(r"\s+for input:\s*'.*$", "", m.splitlines()[0] if m else "").strip()
        if m and m not in seen:
            seen.append(m)
    notes, syntax_details = _syntax_notes(smiles)
    hints = []
    bare_radicals = [
        {"match": m.group(0), "element": m.group(1), "position": m.start()}
        for m in re.finditer(r"\[(C|N|O|S|P|B)\]", smiles)
    ]
    if "(H)" in smiles:
        hints.append("write hydrogens implicitly (C, not C(H)) or inside brackets ([C@H])")
    if bare_radicals:
        hints.append("[C], [N] etc. in brackets carry no hydrogens (radical); write C, N, O or give the count ([CH2])")
    if "OO" in smiles.replace("O=O", ""):
        hints.append("OO is a peroxide; check that two oxygens are really bonded to each other")
    if "." in smiles:
        hints.append("a dot separates fragments; join a ring or substituent with a bond or ring digit")
    if any("valence" in m.lower() for m in seen):
        hints.append("an atom has more bonds than its valence allows; remove a bond or add a charge")
    if mol is not None and mol.GetNumAtoms() > 0:
        rad_atoms = [f"{a.GetSymbol()} (atom {a.GetIdx()})" for a in mol.GetAtoms() if a.GetNumRadicalElectrons()]
        if rad_atoms and not any("radical" in h for h in hints):
            hints.append(
                f"radical at {', '.join(rad_atoms)}: a bracket atom gets no implicit H, so [C] or [CH] is a radical."
            )
    reason = "; ".join(seen[:2]) or ("the string is not valid SMILES" if not notes and mol is None else "")
    if mol is None or mol.GetNumAtoms() == 0:
        out = "RDKit cannot parse this SMILES" + (f": {reason}" if reason else "") + "."
    elif bare_radicals or notes or hints:
        out = "SMILES warning" + (f": {reason}" if reason else "") + "."
    else:
        out = "Valid SMILES."
    if notes:
        out += " In the string: " + "; ".join(notes) + "."
    if hints:
        out += " Hints: " + "; ".join(hints) + "."
    return SmilesErrorDiagnosis(
        out,
        data={
            "valid": bool(mol is not None and mol.GetNumAtoms() > 0),
            "smiles": smiles,
            "error": out,
            "message": out,
            "rdkit_errors": seen,
            "syntax_notes": notes,
            "hints": hints,
            "bare_bracket_radicals": bare_radicals,
            **syntax_details,
        },
    )


parse_error = diagnose_smiles_error


def smiles_warnings(mol: Chem.Mol, centers=None) -> list[str]:
    """Things that parse in RDKit but are almost never what a journal figure shows."""
    out = []
    rad = [f"{a.GetSymbol()} (atom {a.GetIdx()})" for a in mol.GetAtoms() if a.GetNumRadicalElectrons()]
    if rad:
        out.append(
            f"radical at {', '.join(rad)}: a bracket atom gets no implicit H, so [C] or [CH] is a radical. "
            "Write C, or [C@H]/[C@@H] with its H."
        )
    n_frag = len(Chem.GetMolFrags(mol))
    if n_frag > 1:
        out.append(f"{n_frag} disconnected fragments: fine for a salt, otherwise a bond is missing.")
    charge = Chem.GetFormalCharge(mol)
    if charge:
        out.append(f"net charge {charge:+d}: check that the drawing shows these charges.")
    if centers is None:
        centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    if any(c == "?" for _, c in centers):
        out.append("some stereocenters have no configuration: set them if the drawing has wedges there.")
    return out


def check_smiles(smiles: str) -> dict:
    """Validity, canonical form, formula, stereocenters, and warnings of a SMILES."""
    quiet = rdBase.BlockLogs()
    mol = mol_from_smiles(smiles or "")
    del quiet
    if mol is None or mol.GetNumAtoms() == 0:
        diag = diagnose_smiles_error(smiles or "")
        return {"valid": False, "error": str(diag), "diagnosis": diag.to_dict()}
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    return {
        "valid": True,
        "canonical": stereo_smiles(mol),
        "formula": rdMolDescriptors.CalcMolFormula(mol),
        "heavy_atoms": mol.GetNumHeavyAtoms(),
        "stereocenters": [f"atom {i} {mol.GetAtomWithIdx(i).GetSymbol()}: {c}" for i, c in centers],
        "unassigned_stereocenters": sum(c == "?" for _, c in centers),
        "rings": mol.GetRingInfo().NumRings(),
        "warnings": smiles_warnings(mol, centers),
        "checkpoints": visual_checkpoints(smiles),
    }


def _normalize_edit_ops(
    ops: list[dict] | None = None,
    *,
    set_atom: list[dict] | None = None,
    set_bond: list[dict] | None = None,
    add_group: list[dict] | None = None,
    remove_atoms: list[int] | list[dict] | None = None,
    set_ez: list[dict] | None = None,
    set_stereo: list[dict] | dict | None = None,
) -> list[dict]:
    normalized = []

    def integer(key, value):
        if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
            try:
                value = int(value)
            except ValueError:
                pass
        if type(value) is not int:
            raise ValueError(f"{key} must be an integer, got {value!r}")
        return value

    def collect(kind, records):
        if records is None:
            return
        if not isinstance(records, (list, tuple)):
            raise ValueError(f"{kind or 'ops'} needs a list of edit records")
        for record in records:
            if kind == "remove_atoms" and not isinstance(record, dict):
                record = {"atoms": [record]}
            if not isinstance(record, dict):
                raise ValueError(f"{kind or 'ops'} needs an object for each edit")
            op = dict(record)
            action = kind or op.get("op")
            if not isinstance(action, str) or action not in _EDIT_FIELDS:
                raise ValueError(f"unknown op {action!r}; use {', '.join(_EDIT_FIELDS)}")
            op["op"] = action
            fields = _EDIT_FIELDS[action]
            if set(op) - {"op", *fields}:
                raise ValueError(f"{action} accepts these keys: {', '.join(fields)}")
            if action == "remove_atoms" and "atom" in op:
                op["atoms"] = [op.pop("atom")]
            if "atoms" in fields:
                values = op.get("atoms")
                if (not isinstance(values, (list, tuple)) or not values
                        or (action != "remove_atoms" and len(values) != 2)):
                    raise ValueError(f"{action} needs atoms as a list of indices"
                                     + ("" if action == "remove_atoms" else " (two atoms)"))
                op["atoms"] = [integer("atoms", x) for x in values]
            elif "atom" in fields:
                if action == "clear_stereo":
                    op.setdefault("atom", "all")
                if "atom" not in op:
                    raise ValueError(f"{action} requires atom")
                if op["atom"] != "all" or action in SKELETON_OPS:
                    op["atom"] = integer("atom", op["atom"])
            if action == "set_atom" and not op.get("element"):
                raise ValueError("set_atom requires element")
            if action == "add_group" and not (op.get("group") or op.get("smiles")):
                raise ValueError("add_group requires smiles or group")
            for key in ("h", "hs", "isotope", "order", "charge"):
                if key in op and op[key] is None and key != "order":
                    del op[key]
                if key in op:
                    op[key] = integer(key, op[key])
                    if key in ("h", "hs", "isotope") and not 0 <= op[key] <= 65535:
                        raise ValueError(f"{key} must be in 0..65535")
                    if key == "charge" and not -128 <= op[key] <= 127:
                        raise ValueError("charge must be in -128..127")
            if action in ("set_ez", "set_rs", "set_stereo"):
                alias = "geometry" if action == "set_ez" else "stereo"
                value = op.get("label", op.get(alias))
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{action} requires label or {alias}")
                label = op["label"] = value.strip().upper()
                if action == "set_ez":
                    if label not in ("E", "Z", *_CLEARED):
                        raise ValueError("set_ez geometry must be E, Z or clear")
                elif label in _CLEARED:
                    op["op"] = "clear_stereo"
                elif label == "INVERT":
                    op["op"] = "invert"
                elif op["atom"] == "all":
                    raise ValueError("use an atom index for R or S; all accepts invert or clear")
            normalized.append(op)

    collect(None, ops)
    collect("set_atom", set_atom)
    collect("set_bond", set_bond)
    collect("add_group", add_group)
    collect("remove_atoms", remove_atoms)
    collect("set_ez", set_ez)
    if isinstance(set_stereo, dict):
        set_stereo = [{"atom": i, "stereo": st} for i, st in set_stereo.items()]
    collect("set_stereo", set_stereo)
    return normalized


_EDIT_FIELDS = {
    "set_atom": ("atom", "element", "charge", "h", "hs", "isotope"),
    "set_bond": ("atoms", "order"),
    "add_group": ("atom", "group", "smiles"),
    "remove_atoms": ("atom", "atoms"),
    "set_ez": ("atoms", "geometry", "label"),
    "set_rs": ("atom", "label", "stereo"),
    "set_stereo": ("atom", "label", "stereo"),
    "invert": ("atom",),
    "clear_stereo": ("atom",),
}


_TETRAHEDRAL = (Chem.ChiralType.CHI_TETRAHEDRAL_CW, Chem.ChiralType.CHI_TETRAHEDRAL_CCW)
_CLEARED = ("NONE", "UNSPECIFIED", "CLEAR")
_CIS_TRANS = {
    Chem.BondStereo.STEREOZ: Chem.BondStereo.STEREOCIS,
    Chem.BondStereo.STEREOCIS: Chem.BondStereo.STEREOCIS,
    Chem.BondStereo.STEREOE: Chem.BondStereo.STEREOTRANS,
    Chem.BondStereo.STEREOTRANS: Chem.BondStereo.STEREOTRANS,
}


def _cut_bond(rw: Chem.RWMol, i: int, j: int, instead: tuple[int, Any] | None = None) -> None:
    """Remove the bond i-j and keep the geometry around both ends.

    A hydrogen (or a lone pair) takes the place of the group that leaves. With ``instead``, an (atom,
    bond type) pair, that atom takes the place of j at i.
    """
    for end, other in ((i, j), (j, i)):
        a = rw.GetAtomWithIdx(end)
        order = [b.GetOtherAtomIdx(end) for b in a.GetBonds()]
        # A chiral tag counts the bonds in order, and what replaces the bond comes last.
        if a.GetChiralTag() in _TETRAHEDRAL and (len(order) - 1 - order.index(other)) % 2:
            a.InvertChirality()
    geometry = []
    for b in rw.GetBonds():
        ends, refs = (b.GetBeginAtomIdx(), b.GetEndAtomIdx()), list(b.GetStereoAtoms())
        stereo = _CIS_TRANS.get(b.GetStereo())
        if stereo is None or len(refs) != 2 or set(ends) == {i, j}:
            continue
        for side, end in enumerate(ends):
            if {end, refs[side]} != {i, j}:
                continue
            if instead is not None and end == i:
                refs[side] = instead[0]
                geometry.append((ends, refs, stereo))
                continue
            rest = [n.GetIdx() for n in rw.GetAtomWithIdx(end).GetNeighbors()
                    if n.GetIdx() not in (ends[1 - side], refs[side])]
            if rest:  # the other group of this end is on the opposite side
                refs[side] = rest[0]
                flipped = (Chem.BondStereo.STEREOCIS if stereo == Chem.BondStereo.STEREOTRANS
                           else Chem.BondStereo.STEREOTRANS)
                geometry.append((ends, refs, flipped))
    rw.RemoveBond(i, j)
    if instead is not None:
        rw.AddBond(instead[0], i, instead[1])
    for ends, refs, stereo in geometry:
        b = rw.GetBondBetweenAtoms(*ends)
        b.SetStereoAtoms(*refs)
        b.SetStereo(stereo)


def _restore_replaced_ligands(source: Chem.Mol, rw: Chem.RWMol, removed: set[int]) -> None:
    """A single incoming ligand occupies the outgoing ligand's position, in either edit order.

    All cuts and attachments are complete. Atom numbers still refer to the input.
    """
    def neighbours(atom):
        return [a.GetIdx() for a in atom.GetNeighbors()]

    replacements = {}
    for atom in source.GetAtoms():
        i = atom.GetIdx()
        if i in removed:
            continue
        target = rw.GetAtomWithIdx(i)
        old, new = neighbours(atom), neighbours(target)
        gone, incoming = set(old) - set(new), set(new) - set(old)
        if len(gone) != 1 or len(incoming) != 1:
            continue
        leaving, arriving = gone.pop(), incoming.pop()
        replacements[i, leaving] = arriving
        if atom.GetChiralTag() in _TETRAHEDRAL:
            old[old.index(leaving)] = arriving
            target.SetChiralTag(atom.GetChiralTag())
            if _parity([old.index(n) for n in new]):
                target.InvertChirality()

    for bond in source.GetBonds():
        stereo = _CIS_TRANS.get(bond.GetStereo())
        ends = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        refs = list(bond.GetStereoAtoms())
        if stereo is None or len(refs) != 2 or not any(pair in replacements for pair in zip(ends, refs)):
            continue
        target = rw.GetBondBetweenAtoms(*ends)
        if target is None or target.GetBondType() != Chem.BondType.DOUBLE:
            continue
        for side, end in enumerate(ends):
            refs[side] = replacements.get((end, refs[side]), refs[side])
            if not rw.GetBondBetweenAtoms(end, refs[side]):
                rest = set(neighbours(rw.GetAtomWithIdx(end))) - set(ends)
                if not rest:
                    break
                refs[side] = rest.pop()
                stereo = (Chem.BondStereo.STEREOCIS if stereo == Chem.BondStereo.STEREOTRANS
                          else Chem.BondStereo.STEREOTRANS)
        else:
            target.SetStereoAtoms(*refs)
            target.SetStereo(stereo)


def stereo_labels(mol: Chem.Mol) -> dict:
    """CIP labels of the atoms (by index) and double bonds (by the set of their two indices)."""
    mol = Chem.Mol(mol)
    for obj in (*mol.GetAtoms(), *mol.GetBonds()):
        obj.ClearProp("_CIPCode")
    rdCIPLabeler.AssignCIPLabels(mol)
    labels = {a.GetIdx(): a.GetProp("_CIPCode") for a in mol.GetAtoms() if a.HasProp("_CIPCode")}
    labels.update({frozenset(element.holders) if element.kind == ligand_stereo.PLANE else element.holders[0]: label
                   for element, label in ligand_stereo.descriptors(mol) if label})
    labels.update({
        frozenset((b.GetBeginAtomIdx(), b.GetEndAtomIdx())): b.GetProp("_CIPCode")
        for b in mol.GetBonds() if b.GetBondType() == Chem.BondType.DOUBLE and b.HasProp("_CIPCode")
    })
    return labels


def _small_ring(mol: Chem.Mol, bond: Chem.Bond) -> set[int]:
    """The atoms of the ring of fewer than eight that holds ``bond`` in the cis form, or an empty set.

    RDKit keeps no E/Z on such a bond.
    """
    rings = [r for r in Chem.GetSymmSSSR(mol) if {bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()} <= set(r)]
    smallest = min(rings, key=len, default=())
    return set(smallest) if len(smallest) < 8 else set()


def _ring_label(mol: Chem.Mol, site: frozenset) -> str:
    """The E/Z label of the double bond ``site`` that is cis across its small ring ("" for none)."""
    mol = Chem.Mol(mol)
    bond = mol.GetBondBetweenAtoms(*site)
    ring = _small_ring(mol, bond)
    bond.SetStereoAtoms(*(next(n.GetIdx() for n in a.GetNeighbors() if n.GetIdx() in ring - site)
                          for a in (bond.GetBeginAtom(), bond.GetEndAtom())))
    bond.SetStereo(Chem.BondStereo.STEREOCIS)
    return stereo_labels(mol).get(site, "").upper()


def _choose_label(rw: Chem.RWMol, site, want: str) -> None:
    """Give the atom or double bond ``site`` the configuration labelled ``want``, if it has one now."""
    element = _ligand_element(rw, site)
    if element is not None:
        choose, options = lambda sign: ligand_stereo.mark(rw, element, sign), (1, -1)
    elif isinstance(site, frozenset):
        obj = rw.GetBondBetweenAtoms(*site)
        choose, options = obj.SetStereo, (Chem.BondStereo.STEREOCIS, Chem.BondStereo.STEREOTRANS)
    else:
        obj = rw.GetAtomWithIdx(site)
        if obj.GetDegree() < 3:  # the caller reports that no label was reached
            return
        choose, options = obj.SetChiralTag, _TETRAHEDRAL
    for option in options:
        choose(option)
        if stereo_labels(rw).get(site, "").upper() == want:
            return


def _ligand_element(rw: Chem.RWMol, site):
    """The allene, cumulene or spiro atom with two configurations at ``site``, else None.

    An atom that is a stereocentre by RDKit's own rules is left to RDKit.
    """
    if isinstance(site, frozenset):
        element = ligand_stereo.element_at(rw, min(site))
        return element if element is not None and set(element.holders) == site else None
    if any(item.centeredOn == site and item.type == Chem.StereoType.Atom_Tetrahedral
           for item in Chem.FindPotentialStereo(rw)):
        return None
    element = ligand_stereo.element_at(rw, site)
    return element if element is not None and ligand_stereo.is_stereogenic(rw, element) else None


def _check_labels(labels: dict, wanted: dict, names: dict[int, int]) -> None:
    for site, want in wanted.items():
        found = labels.get(site, "")
        if found.upper() == want:
            continue
        name = (f"atom {names.get(site, site)}" if isinstance(site, int)
                else "the double bond " + "=".join(str(names[i]) for i in sorted(site)))
        why = ("" if isinstance(site, frozenset) or not want
               else f": with the other changes it is {found}" if found else ": it is not a stereocenter")
        raise ValueError(f"{name} cannot be {want or 'unspecified'!r}{why}")


def apply_stereo_ops(rw: Chem.RWMol, ops: list[dict], index=int) -> dict:
    """Apply invert, set_rs, clear_stereo and set_ez records to the sanitized ``rw``, in place.

    ``index`` turns an atom number of the records into one of ``rw``. Returns the labels asked for, by atom
    index or set of two indices ("" for none); every one of them holds on the result, or ValueError is raised.
    A double bond in a small ring takes the label its ring gives it, without a mark.
    """
    wanted: dict = {}
    in_ring: dict[frozenset, str] = {}
    names: dict[int, int] = {}

    def at(number):
        site = index(number)
        names[site] = int(number)
        return site

    def given(site):
        """The allene, cumulene or spiro atom at ``site`` whose configuration is given, else None."""
        return next((element for element, _ in ligand_stereo.marked(rw) if site in element.holders), None)

    def clear(a):
        if element := given(a.GetIdx()):
            ligand_stereo.clear(rw, element)
        a.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
        wanted[a.GetIdx()] = ""

    for op in ops:
        kind = op["op"]
        if kind == "set_ez":
            i, j = (at(x) for x in op["atoms"])
            b = rw.GetBondBetweenAtoms(i, j)
            want = str(op.get("label", op.get("geometry", ""))).strip().upper()
            if b is None or b.GetBondType() != Chem.BondType.DOUBLE:
                raise ValueError(f"atoms {names[i]} and {names[j]} are not joined by a double bond")
            for other in rw.GetBonds():
                other.SetBondDir(Chem.BondDir.NONE)
            site = frozenset((i, j))
            in_ring.pop(site, None)
            if want not in (*_CLEARED, "") and _small_ring(rw, b):
                b.SetStereo(Chem.BondStereo.STEREONONE)
                wanted.pop(site, None)
                in_ring[site] = want
                continue
            if want in (*_CLEARED, ""):
                if element := given(i):
                    ligand_stereo.clear(rw, element)
                b.SetStereo(Chem.BondStereo.STEREONONE)
                wanted[site] = ""
                continue
            begin, end = b.GetBeginAtom(), b.GetEndAtom()
            refs = [next((x.GetIdx() for x in a.GetNeighbors() if x.GetIdx() != o.GetIdx()), None)
                    for a, o in ((begin, end), (end, begin))]
            if None in refs:
                raise ValueError(f"the double bond {names[i]}={names[j]} has no E/Z (a terminal atom)")
            b.SetStereoAtoms(*refs)
            wanted[site] = want
            _choose_label(rw, site, want)
            continue
        label = str(op.get("label", op.get("stereo", ""))).strip().upper()
        if kind == "clear_stereo" or label in _CLEARED:
            if op.get("atom", "all") != "all":
                clear(rw.GetAtomWithIdx(at(op["atom"])))
                continue
            for a in rw.GetAtoms():
                clear(a)
            if kind == "clear_stereo":
                for b in rw.GetBonds():
                    b.SetStereo(Chem.BondStereo.STEREONONE)
                    b.SetBondDir(Chem.BondDir.NONE)
                wanted = {site: want for site, want in wanted.items() if isinstance(site, int)}
                in_ring.clear()
        elif kind == "invert" or label == "INVERT":
            if op["atom"] == "all":
                centres = [a for a in rw.GetAtoms() if a.GetChiralTag() in _TETRAHEDRAL]
                if not centres:
                    raise ValueError("no tetrahedral configuration to invert; use set_rs with an atom index")
                for a in centres:
                    a.InvertChirality()
                    wanted.pop(a.GetIdx(), None)
                continue
            a = rw.GetAtomWithIdx(at(op["atom"]))
            element = given(a.GetIdx())
            if element is not None:
                ligand_stereo.mark(rw, element, -dict(ligand_stereo.marked(rw))[element])
                wanted.pop(a.GetIdx(), None)
                continue
            if a.GetChiralTag() not in _TETRAHEDRAL:
                raise ValueError(f"atom {names[a.GetIdx()]} has no configuration to invert; use set_rs")
            a.InvertChirality()
            wanted.pop(a.GetIdx(), None)
        else:
            if label not in ("R", "S"):
                raise ValueError(f"atom {op['atom']}: {label!r} is not a label; use R, S, invert or unspecified")
            i = at(op["atom"])
            element = ligand_stereo.element_at(rw, i)
            if element is not None and element.biaryl:  # either end names the axis; its label is kept at the first
                names[element.holders[0]] = names[i]
                i = element.holders[0]
            if any(i == a.GetIdx() for g in rw.GetStereoGroups() for a in g.GetAtoms()
                   if g.GetGroupType() != Chem.StereoGroupType.STEREO_ABSOLUTE):
                raise ValueError(f"atom {names[i]} belongs to an AND/OR stereo group, where R and S are relative; "
                                 "invert it, or give the structure without the group")
            wanted[i] = label
            _choose_label(rw, i, label)
    # A label can depend on another centre, so one set later can change it.
    for _ in wanted:
        labels = stereo_labels(rw)
        off = [site for site, want in wanted.items() if want and labels.get(site, "").upper() != want]
        if not off:
            break
        for site in off:
            _choose_label(rw, site, wanted[site])
    settle_stereo(rw)
    _check_labels(stereo_labels(rw), wanted, names)
    for site, want in in_ring.items():
        only = _ring_label(rw, site)
        if want != only:
            name = "=".join(str(names[i]) for i in sorted(site))
            raise ValueError(f"the double bond {name} cannot be {want!r}: "
                             + (f"its ring is small and allows only {only!r}" if only else "it has no E/Z"))
    return {**wanted, **in_ring}


def edit_structure(
    smiles: str,
    ops: list[dict] | None = None,
    *,
    set_atom: list[dict] | None = None,
    set_bond: list[dict] | None = None,
    add_group: list[dict] | None = None,
    remove_atoms: list[int] | list[dict] | None = None,
    set_ez: list[dict] | None = None,
    set_stereo: list[dict] | dict | None = None,
) -> EditedSmiles:
    """Surgical atom-index molecular graph and stereochemistry editor.

    ``smiles`` may be a molecule object; its atom numbering is then the one the
    operations refer to. The skeleton is edited first, so that R/S and E/Z are
    the labels of the structure that is returned.
    """
    mol = _mol(smiles)
    if mol is None:
        raise ValueError("RDKit cannot parse this SMILES")
    all_ops = _normalize_edit_ops(
        ops,
        set_atom=set_atom,
        set_bond=set_bond,
        add_group=add_group,
        remove_atoms=remove_atoms,
        set_ez=set_ez,
        set_stereo=set_stereo,
    )
    rw = Chem.RWMol(mol)
    skeleton = [op for op in all_ops if op["op"] in SKELETON_OPS]
    if skeleton:
        Chem.Kekulize(rw, clearAromaticFlags=True)
    total = rw.GetNumAtoms()
    removed: set[int] = set()

    def index(i):
        i = int(i)
        if not 0 <= i < total:
            raise ValueError(f"atom {i} is out of range (0..{total - 1})")
        return i

    def present(i):
        if index(i) in removed:
            raise ValueError(f"atom {i} is removed by the same edit")
        return int(i)

    def atom(i):
        return rw.GetAtomWithIdx(present(i))

    gained: dict[int, int] = {}
    explicit_h = set()

    def bonds_changed(a, delta):
        gained[a.GetIdx()] = gained.get(a.GetIdx(), 0) + delta

    for op in skeleton:
        kind = op["op"]
        if kind == "set_atom":
            a = atom(op["atom"])
            try:
                num = Chem.GetPeriodicTable().GetAtomicNumber(str(op.get("element", "")).capitalize())
            except RuntimeError:
                num = 0
            if num <= 0:
                raise ValueError(f"unknown element {op.get('element')!r}")
            if num != a.GetAtomicNum() or "isotope" in op:
                a.SetIsotope(op.get("isotope", 0))
            a.SetAtomicNum(num)
            a.SetIsAromatic(False)
            if op.get("charge") is not None:
                a.SetFormalCharge(int(op["charge"]))
            h_val = op.get("hs", op.get("h", None))
            if h_val is not None:
                explicit_h.add(a.GetIdx())
                a.SetNumExplicitHs(int(h_val))
                a.SetNoImplicit(True)
            else:
                a.SetNumExplicitHs(0)
                a.SetNoImplicit(False)
        elif kind == "set_bond":
            i, j = (atom(x).GetIdx() for x in op["atoms"])
            order = int(op.get("order", 1))
            if i == j or order not in (0, 1, 2, 3):
                raise ValueError("set_bond needs two different atoms and an order of 0, 1, 2 or 3")
            b = rw.GetBondBetweenAtoms(i, j)
            old = int(b.GetBondTypeAsDouble()) if b is not None else 0
            if order == 0:
                if b is None:
                    raise ValueError(f"atoms {i} and {j} are not bonded; check the indices before cutting")
                _cut_bond(rw, i, j)
            elif b is None:
                rw.AddBond(i, j, _ORDER[order])
            else:
                b.SetBondType(_ORDER[order])
                b.SetIsAromatic(False)
            for k in (i, j):
                bonds_changed(rw.GetAtomWithIdx(k), order - old)
        elif kind == "add_group":
            a = atom(op["atom"])
            grp_str = str(op.get("group", op.get("smiles", "")))
            frag = mol_from_smiles(grp_str)
            stars = [x.GetIdx() for x in frag.GetAtoms() if x.GetAtomicNum() == 0] if frag is not None else []
            if frag is None or len(stars) != 1 or frag.GetAtomWithIdx(stars[0]).GetDegree() != 1:
                raise ValueError("group must be a SMILES with exactly one [*], e.g. [*]C(C)(C)C")
            Chem.Kekulize(frag, clearAromaticFlags=True)
            bond = frag.GetAtomWithIdx(stars[0]).GetBonds()[0]
            site, star, nbr = a.GetIdx(), total + stars[0], total + bond.GetOtherAtomIdx(stars[0])
            rw.InsertMol(frag)
            _cut_bond(rw, nbr, star, instead=(site, bond.GetBondType()))
            rw.RemoveAtom(star)
            total = rw.GetNumAtoms()
            bonds_changed(rw.GetAtomWithIdx(site), int(bond.GetBondTypeAsDouble()))
        else:
            removed.update(index(x) for x in op.get("atoms") or [])
    for i in removed:
        a = rw.GetAtomWithIdx(i)
        for b in a.GetBonds():
            other = b.GetOtherAtom(a)
            bonds_changed(other, -int(b.GetValenceContrib(other)))
    for i, d in gained.items():
        a = rw.GetAtomWithIdx(i)
        if i not in removed and i not in explicit_h and (a.GetNoImplicit() or a.GetNumExplicitHs()):
            a.SetNumExplicitHs(max(0, a.GetNumExplicitHs() - d))
    for i in sorted(removed, reverse=True):
        for n in [n.GetIdx() for n in rw.GetAtomWithIdx(i).GetNeighbors()]:
            _cut_bond(rw, n, i)
    if skeleton:
        _restore_replaced_ligands(mol, rw, removed)
    for i in sorted(removed, reverse=True):
        rw.RemoveAtom(i)
    if not rw.GetNumAtoms():
        raise ValueError("the edit leaves no atoms; keep at least one atom")
    kept = {old: new for new, old in enumerate(i for i in range(total) if i not in removed)}
    try:
        if skeleton:
            Chem.SanitizeMol(rw)
            settle_stereo(rw)
    except Exception as exc:
        raise ValueError(f"the edit gave an invalid structure ({str(exc).splitlines()[0]})") from None
    stereo_ops = [op for op in all_ops if op["op"] in STEREO_OPS]
    requested = apply_stereo_ops(rw, stereo_ops, lambda i: kept[present(i)])
    cleared = {site for site, label in requested.items() if not label}
    clear_all = any(op["op"] == "clear_stereo" and op["atom"] == "all" for op in stereo_ops)
    warning = None if clear_all else lost_stereo(mol, rw, mapping=kept, cleared=cleared)
    out = stereo_smiles(rw)
    out_mol = mol_from_smiles(out)
    if out_mol is None:
        raise ValueError("the edit gave an invalid structure")
    if skeleton and Chem.MolToSmiles(out_mol).count(".") > Chem.MolToSmiles(mol).count("."):
        raise ValueError(f"the edit splits the structure into pieces ({out}); remove or reconnect the loose atoms")
    # The labels in an AND/OR group are relative: the writer may give the mirror image.
    if not has_relative_stereo(rw) and (
            sorted(stereo_labels(out_mol).values()) != sorted(stereo_labels(rw).values())):
        raise ValueError(f"the edited structure does not read back from its SMILES ({out})")
    return EditedSmiles(
        out,
        meta={
            "smiles": out,
            "canonical_smiles": out,
            "formula": rdMolDescriptors.CalcMolFormula(out_mol),
            "before_formula": rdMolDescriptors.CalcMolFormula(mol),
            "warnings": [warning] if warning else [],
            "checkpoints": visual_checkpoints(out),
        },
    )


def _carbon_substituents(mol: Chem.Mol, si: Chem.Atom) -> list[tuple[str | None, int]]:
    """``(name, number of carbons)`` of each group bonded to *si* through carbon."""
    groups = []
    for first in si.GetNeighbors():
        if first.GetAtomicNum() != 6:
            continue
        seen, todo = set(), [first]
        while todo:
            a = todo.pop()
            if a.GetIdx() not in seen and a.GetIdx() != si.GetIdx():
                seen.add(a.GetIdx())
                todo += a.GetNeighbors()
        frag = Chem.MolFragmentToSmiles(
            mol, sorted(seen), rootedAtAtom=first.GetIdx(), isomericSmiles=False
        )
        carbons = sum(mol.GetAtomWithIdx(i).GetAtomicNum() == 6 for i in seen)
        groups.append((_SUBSTITUENTS.get(frag), carbons))
    return groups


def _silyl_checkpoint(mol: Chem.Mol, si: Chem.Atom) -> str:
    groups = sorted(_carbon_substituents(mol, si), key=lambda g: g[1])
    # Four carbon neighbours: the largest is the molecule the silyl group sits on.
    groups = groups[:3]
    name = _SILYL.get(tuple(sorted((g[0] or "?" for g in groups), key=("Me", "Et", "iPr", "Ph", "tBu", "?").index)))
    tag = f" [{name}]" if name else ""
    return (
        f"Si at atom {si.GetIdx()} carries {sum(g[1] for g in groups)} carbons{tag} "
        f"({', '.join(g[0] or 'other' for g in groups) or 'no carbon group'}): check the label drawn there ({_SILYL_TEXT})."
    )


def visual_checkpoints(smiles: str | Chem.Mol, limit: int = 12) -> list[str]:
    """What to compare with the drawing by eye: double bonds, terminal =CH2, heteroatoms, charges, isotopes and
    radicals, silyl groups, ring sizes, benzene substitution and stereocentres.

    Atom numbers are those of the molecule or SMILES that is passed in.
    """
    mol = Chem.Mol(smiles) if isinstance(smiles, Chem.Mol) else mol_from_smiles(smiles or "")
    if mol is None:
        return []
    out = []
    dbl = [b for b in mol.GetBonds() if b.GetBondType() == Chem.BondType.DOUBLE]
    if dbl:
        out.append(
            "double bonds outside aromatic rings (is each drawn, and to the right atom?): "
            + listed(
                (
                    f"{b.GetBeginAtomIdx()}{b.GetBeginAtom().GetSymbol()}={b.GetEndAtomIdx()}{b.GetEndAtom().GetSymbol()}"
                    for b in dbl
                ),
                limit,
            )
        )
    ch2 = [
        b
        for b in dbl
        if any(x.GetSymbol() == "C" and x.GetDegree() == 1 for x in (b.GetBeginAtom(), b.GetEndAtom()))
    ]
    if ch2:
        out.append(
            "terminal =CH2 at "
            + ", ".join(f"{b.GetBeginAtomIdx()}={b.GetEndAtomIdx()}" for b in ch2)
            + ": readers often turn a drawn C=O into C=CH2; is an O written there?"
        )
    het = [a for a in mol.GetAtoms() if a.GetSymbol() not in ("C", "H", "*", "Si")]
    if het:
        out.append(
            "heteroatoms (right element in the right place?): "
            + listed((f"{a.GetIdx()} {a.GetSymbol()}" for a in het), limit)
        )
    special = []
    for a in mol.GetAtoms():
        charge, radical = a.GetFormalCharge(), a.GetNumRadicalElectrons()
        if charge or radical or a.GetIsotope():
            size = str(abs(charge)) if abs(charge) > 1 else ""
            special.append(
                f"{a.GetIdx()} {a.GetIsotope() or ''}{a.GetSymbol()}"
                + (f" charge {size}{'+' if charge > 0 else '-'}" if charge else "")
                + (f" {radical} unpaired electron(s)" if radical else "")
            )
    if special:
        out.append("charges, isotopes and radicals (is each drawn?): " + listed(special, limit))
    out += [_silyl_checkpoint(mol, a) for a in mol.GetAtoms() if a.GetSymbol() == "Si"]
    rings = mol.GetRingInfo().AtomRings()
    if rings:
        out.append(
            "rings (count the corners): "
            + listed((f"{len(r)}-membered {'-'.join(map(str, r))}" for r in rings), limit)
        )
    rel = {1: "ortho", 2: "meta", 3: "para"}
    for ring in rings:
        if len(ring) != 6 or not all(mol.GetAtomWithIdx(i).GetIsAromatic() for i in ring):
            continue
        subs = [
            (p, i)
            for p, i in enumerate(ring)
            if any(n.GetIdx() not in ring for n in mol.GetAtomWithIdx(i).GetNeighbors())
        ]
        if 2 <= len(subs) <= 4:
            pairs = [
                f"{i}/{j} {rel[min(abs(p - q), 6 - abs(p - q))]}"
                for k, (p, i) in enumerate(subs)
                for q, j in subs[k + 1 :]
            ]
            out.append(
                f"benzene-type ring {'-'.join(map(str, ring))}: substituents at "
                f"{', '.join(str(i) for _, i in subs)} ({'; '.join(pairs)})"
            )
    rdCIPLabeler.AssignCIPLabels(mol)
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    if centers:
        out.append(
            "stereocentres (is a wedge drawn at each, and which way?): "
            + listed((f"{i} {c}" for i, c in centers), limit)
        )
    return out


def check_transcription(
    molecule: str | Chem.Mol,
    positions,
    image: str | Path | Image.Image,
    output_path: str | Path | None = None,
) -> dict:
    """Lay a transcribed molecule over the picture it was read from.

    Lists the bonds with no line under them and the places with ink that no
    atom or bond explains (a missed methyl, a missed ring, but also numbers and
    arrows inside the crop).  These are places to look at, not a verdict: bond
    orders, elements and wedges are not compared.  *output_path* takes a PNG
    with the bonds and the unexplained places marked.
    """
    from scipy import ndimage

    mol = _mol(molecule)
    if mol is None:
        raise ValueError("the SMILES does not parse")
    pos = _position_maps(positions)[0]
    missing = [a.GetIdx() for a in mol.GetAtoms() if a.GetIdx() not in pos]
    if missing:
        raise ValueError(
            f"check_transcription needs the pixel position of every atom; missing for atom(s) {listed(missing)}"
        )
    pairs = [(b.GetBeginAtomIdx(), b.GetEndAtomIdx()) for b in mol.GetBonds()]
    if not pairs:
        raise ValueError("check_transcription needs a molecule with at least one bond")
    picture = _open_image(image).convert("RGBA")
    picture = Image.alpha_composite(Image.new("RGBA", picture.size, "white"), picture).convert("RGB")
    dark = np.asarray(picture).min(axis=2) < 160
    h, w = dark.shape
    xy = np.array([pos[a.GetIdx()] for a in mol.GetAtoms()], float)
    outside = [i for i, (x, y) in enumerate(xy) if not (0 <= x < w and 0 <= y < h)]
    if outside:
        raise ValueError(
            f"atom(s) {listed(outside)} lie outside the {w} x {h} pixel image; give positions in pixels of this "
            "image, y down"
        )
    length = float(np.median([np.hypot(*(xy[i] - xy[j])) for i, j in pairs]))
    to_ink = ndimage.distance_transform_edt(~dark) if dark.any() else np.full(dark.shape, np.inf)

    bare = []
    along = np.linspace(0.25, 0.75, 21)[:, None]
    for i, j in pairs:
        pts = (xy[i] + (xy[j] - xy[i]) * along).round().astype(int)
        found = float((to_ink[pts[:, 1], pts[:, 0]] <= max(1.5, 0.12 * length)).mean())
        if found < 0.6:
            bare.append({"atoms": [i, j], "ink_fraction": round(found, 2)})

    # Everything near the skeleton is explained, and so are letters beside a labelled atom.
    skeleton = Image.new("1", (w, h))
    pen = ImageDraw.Draw(skeleton)
    for i, j in pairs:
        pen.line([tuple(xy[i]), tuple(xy[j])], fill=1)
    explained = ndimage.distance_transform_edt(~np.asarray(skeleton)) <= 0.25 * length
    labelled = [xy[a.GetIdx()] for a in mol.GetAtoms() if a.GetAtomicNum() != 6 or a.GetFormalCharge()]
    parts, _ = ndimage.label(dark, structure=np.ones((3, 3)))
    for k, (rows, cols) in enumerate(ndimage.find_objects(parts), 1):
        if max(rows.stop - rows.start, cols.stop - cols.start) > 0.8 * length:
            continue
        cx, cy = (cols.start + cols.stop) / 2, (rows.start + rows.stop) / 2
        if any(abs(cx - x) <= 1.3 * length and abs(cy - y) <= length for x, y in labelled):
            explained[rows, cols] |= parts[rows, cols] == k
    rest = ndimage.binary_dilation(dark & ~explained, iterations=max(1, round(0.1 * length)))
    rest, _ = ndimage.label(rest, structure=np.ones((3, 3)))
    boxes = []
    for k, (rows, cols) in enumerate(ndimage.find_objects(rest), 1):
        ys, xs = np.nonzero((rest[rows, cols] == k) & dark[rows, cols] & ~explained[rows, cols])
        box = [int(cols.start + xs.min()), int(rows.start + ys.min()),
               int(cols.start + xs.max() + 1), int(rows.start + ys.max() + 1)]
        if max(box[2] - box[0], box[3] - box[1]) >= 0.3 * length:
            boxes.append(box)

    hints = [f"no line under bond {a}-{b} (ink on {r['ink_fraction']:.0%} of it)" for r in bare for a, b in [r["atoms"]]]
    if boxes:
        hints.append(
            f"{len(boxes)} place(s) with ink that no atom or bond explains, as pixel boxes: {listed(boxes)}. "
            "Look there for a missed atom, bond or ring; a drawn H, a number or an arrow is no error"
        )
    result = {
        "bonds_without_ink": bare,
        "unexplained_ink": boxes,
        "hints": hints + _open_stereo(mol, pos),
        "bond_length_pixels": round(length, 1),
        "not_compared": ["bond orders", "elements", "wedges"],
        "visual_review": "pending_agent_inspection",
    }
    if output_path is not None:
        draw = ImageDraw.Draw(picture)
        line = max(1, round(0.05 * length))
        bad = {tuple(r["atoms"]) for r in bare}
        for i, j in pairs:
            draw.line([tuple(xy[i]), tuple(xy[j])], fill=RED if (i, j) in bad else GREEN, width=line)
        for i, (x, y) in enumerate(xy):
            draw.text((x + 2, y + 2), str(i), fill=BLUE, font=_FONT)
        for box in boxes:
            draw.rectangle([box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3], outline=RED, width=line)
        picture.save(output_path)
        result["overlay_path"] = str(output_path)
    return result


check_points = visual_checkpoints


def _zip_single_markush(core: str, frags: str | list[str]) -> str | None:
    params = Chem.SmilesParserParams()
    params.removeHs = False
    mol = Chem.MolFromSmiles(core or "", params)
    if mol is None:
        return None
    try:
        frag_list = [frags] if isinstance(frags, str) else list(frags)
        for f in frag_list:
            norm_f = re.sub(r"^(\[\*:\d+\])H$", r"\1[H]", str(f).strip())
            frag_mol = Chem.MolFromSmiles(norm_f, params)
            if frag_mol is None:
                return None
            mol = Chem.molzip(mol, frag_mol)
        mol = Chem.RemoveHs(mol)
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        return stereo_smiles(mol)
    except Exception:
        return None


def enumerate_markush_r_groups(
    core_smiles: str,
    r_groups_by_label: dict[str, list[str] | str] | list[str] | str,
):
    """Take a [*:1]/[*:2] core SMILES and r_groups_by_label (e.g. {'5a': ['[*:1]F', '[*:2]C']}) and enumerate products via Chem.molzip."""
    if isinstance(r_groups_by_label, (str, list, tuple)):
        return _zip_single_markush(core_smiles, r_groups_by_label)
    if not isinstance(r_groups_by_label, dict):
        raise ValueError("r_groups_by_label must be a dict, list, or str")

    core_mol = mol_from_smiles(core_smiles or "")
    if core_mol is None:
        raise ValueError("core_smiles is not a valid SMILES")

    core_points = sorted(set(re.findall(r"\[\*:(\d+)\]", core_smiles)), key=int)
    products: dict[str, Any] = {}
    errors: dict[str, str] = {}
    records: list[dict[str, Any]] = []

    for label, raw_frags in r_groups_by_label.items():
        if isinstance(raw_frags, dict):
            frags = [
                v if re.search(r"\[\*:\d+\]", str(v)) else f"[*:{str(k).lstrip('R*:[]')}]{v}"
                for k, v in raw_frags.items()
            ]
        elif isinstance(raw_frags, str):
            frags = [raw_frags]
        else:
            frags = list(raw_frags)

        given = [p for f in frags for p in re.findall(r"\[\*:(\d+)\]", str(f))]
        problems = []
        for f in frags:
            if "." in str(f):
                problems.append(f"fragment {f!r} has a dot")
            if re.search(r"\[\*:\d+\]", str(f)) is None:
                problems.append(f"fragment {f!r} has no [*:n] attachment point")
        if core_points and sorted(set(given), key=int) != core_points:
            problems.append(f"core has points {core_points}, fragments give {sorted(set(given), key=int)}")
        if len(given) != len(set(given)):
            problems.append("an attachment point is given twice")

        smi = None if problems else _zip_single_markush(core_smiles, frags)
        if smi is None and not problems:
            problems.append("Chem.molzip failed to join fragments onto core")

        if problems or smi is None:
            err_msg = "; ".join(problems)
            errors[str(label)] = err_msg
            records.append({"label": str(label), "valid": False, "smiles": None, "error": err_msg})
        else:
            prod_mol = mol_from_smiles(smi)
            formula = rdMolDescriptors.CalcMolFormula(prod_mol) if prod_mol is not None else ""
            item = EditedSmiles(
                smi,
                meta={
                    "label": str(label),
                    "valid": True,
                    "smiles": smi,
                    "canonical_smiles": smi,
                    "formula": formula,
                    "checkpoints": visual_checkpoints(smi),
                },
            )
            products[str(label)] = item
            records.append(item.to_dict())

    return MarkushEnumerationResult(
        products,
        meta={
            "core": core_smiles,
            "products": dict(products),
            "members": dict(products),
            "results": records,
            "errors": errors,
        },
    )


enumerate_markush = enumerate_markush_r_groups


def _is_line(comp: np.ndarray, glyph: int) -> bool:
    ys, xs = np.nonzero(comp)
    pts = np.stack([xs, ys], 1).astype(float)
    pts -= pts.mean(0)
    _, vecs = np.linalg.eigh(pts.T @ pts)
    off = np.abs(pts @ vecs[:, 0])
    return float((off <= 0.3 * glyph).mean()) >= 0.75


def _is_frame(comp: np.ndarray) -> bool:
    h, w = comp.shape
    if min(h, w) < 20:
        return False
    edges = [
        comp[:3].any(axis=0).mean(),
        comp[-3:].any(axis=0).mean(),
        comp[:, :3].any(axis=1).mean(),
        comp[:, -3:].any(axis=1).mean(),
    ]
    return min(edges) > 0.6


def find_structures(im: Image.Image | str | Path, min_side: int = 40) -> list[list[int]]:
    """Candidate boxes [x0, y0, x1, y1] of drawn structures, from connected ink."""
    from scipy import ndimage

    image = _open_image(im)
    ink_mask = np.asarray(image.convert("L")) < 160
    lab, n = ndimage.label(ink_mask, structure=np.ones((3, 3)))
    if n == 0:
        return []
    heights = sorted(s[0].stop - s[0].start for s in ndimage.find_objects(lab))
    glyph = max(8, heights[len(heights) // 2])
    run = 5 * glyph
    ink_mask = ink_mask & ~(
        ndimage.binary_opening(ink_mask, np.ones((1, run)))
        | ndimage.binary_opening(ink_mask, np.ones((run, 1)))
    )
    lab, n = ndimage.label(ink_mask, structure=np.ones((3, 3)))
    slices = ndimage.find_objects(lab)
    boxes = [(s[1].start, s[0].start, s[1].stop, s[0].stop) for s in slices]
    seeds, small = [], []
    for k, (b, sl) in enumerate(zip(boxes, slices)):
        w, h = b[2] - b[0], b[3] - b[1]
        if max(w, h) < 2.5 * glyph:
            small.append(b)
            continue
        comp = lab[sl] == k + 1
        if _is_line(comp, glyph) or _is_frame(comp):
            continue
        seeds.append(list(b))
    pad = 0.9 * glyph

    def near(a, b, p):
        return a[0] - p <= b[2] and b[0] - p <= a[2] and a[1] - p <= b[3] and b[1] - p <= a[3]

    def union(a, b):
        return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]

    def merge(p):
        merged = True
        while merged:
            merged = False
            for i in range(len(seeds)):
                j = next((j for j in range(i + 1, len(seeds)) if near(seeds[i], seeds[j], p)), None)
                if j is not None:
                    seeds[i] = union(seeds[i], seeds.pop(j))
                    merged = True
                    break

    merge(pad)
    words = []
    for b in sorted(small):
        w = next(
            (
                w
                for w in words
                if b[0] - w[2] <= 0.35 * glyph
                and w[0] <= b[2]
                and min(w[3], b[3]) - max(w[1], b[1]) > 0.3 * min(w[3] - w[1], b[3] - b[1])
            ),
            None,
        )
        if w is None:
            words.append(list(b))
        else:
            w[:] = union(w, b)
    for k, s in enumerate(list(seeds)):
        for w in words:
            if near(s, w, 0.6 * glyph):
                seeds[k] = union(seeds[k], w)
    merge(0)
    out = [s for s in seeds if min(s[2] - s[0], s[3] - s[1]) >= min_side]
    return sorted(out, key=lambda b: (b[1] // max(1, 4 * glyph), b[0]))
