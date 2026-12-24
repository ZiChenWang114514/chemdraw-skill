"""Interactive 3D Mol* viewer and publication-grade 2D molecular studio MCP App views."""

from __future__ import annotations

import functools
import hashlib
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
import json
import math
import re
from pathlib import Path
from typing import Any
import webbrowser
import xml.etree.ElementTree as ET

from ..resolve.network_policy import OFFLINE_ENV, network_allowed
from ..runtime_support import artifact_safety

MOLSTAR_RESOURCE_URI = "ui://cdxml-toolkit/molstar-viewer.html"
# One exact Mol* build, checked by the browser against these hashes: a changed file is not run.
MOLSTAR_VERSION = "4.18.0"
MOLSTAR_JS_SRI = "sha384-IiSuw0ZVWERio9X4J4ian0a+G3vZcCyeR8Cx1iRsQXhrRYcwTf28LGxwzvnnQiqT"
MOLSTAR_CSS_SRI = "sha384-aRsrMWWFsk+900B52au0Ko9CyDCzgjjtE6C+oumkJpQmvmLh5CZSKbau6QRYGo/P"
_MOLSTAR_BUILD = f"https://cdn.jsdelivr.net/npm/molstar@{MOLSTAR_VERSION}/build/viewer/molstar"
_MOLSTAR_STYLE = (f'<link rel="stylesheet" href="{_MOLSTAR_BUILD}.css" integrity="{MOLSTAR_CSS_SRI}" '
                  'crossorigin="anonymous">')
_MOLSTAR_SCRIPT = (f'<script src="{_MOLSTAR_BUILD}.js" integrity="{MOLSTAR_JS_SRI}" '
                   'crossorigin="anonymous" async></script>')
STUDIO_SYNC_MAX_BYTES = 32 * 1024 * 1024
DRAWING_STUDIO_RESOURCE_URI = "ui://cdxml-toolkit/drawing-studio.html"

MOLSTAR_CSP_META: dict[str, Any] = {
    "ui": {
        "prefersBorder": True,
        "csp": {
            "resourceDomains": ["https://cdn.jsdelivr.net"],
            "connectDomains": [
                "https://cdn.jsdelivr.net",
                "https://files.rcsb.org",
                "https://pubchem.ncbi.nlm.nih.gov",
            ],
        },
    }
}

DRAWING_STUDIO_CSP_META: dict[str, Any] = {
    "ui": {
        "prefersBorder": True,
        "csp": {
            "resourceDomains": [],
            "connectDomains": [],
        },
    }
}

MCP_APPS_PROTOCOL_VERSION = "2026-01-26"

# The one MCP Apps host bridge both views embed. A host shows a view only after the full
# handshake: ui/initialize (appInfo, appCapabilities, protocolVersion), its response, then the
# ui/notifications/initialized notification. Outside an iframe every call is a no-op.
@functools.lru_cache(maxsize=None)
def _resource(name: str) -> str:
    """The text of a packaged page or script (mcp_runtime/resources)."""
    return resources.files(__package__).joinpath("resources", name).read_text(encoding="utf-8")


def _fill(name: str, **values: str) -> str:
    """A packaged page with each `__KEY__` replaced once; a value is never searched for further keys."""
    return re.sub(r"__([A-Z_]+?)__", lambda m: values.get(m.group(1), m.group(0)), _resource(name))


_MCP_APP_BRIDGE_JS = _resource("mcp_app_bridge.js").replace("__PROTOCOL__", MCP_APPS_PROTOCOL_VERSION)
_STUDIO_WRITER = "openchemlib-minimal-8.21.0.js"


@functools.lru_cache(maxsize=1)
def _studio_writer_js() -> str:
    """Pinned OpenChemLib npm distribution, including its license in portable copies."""
    source = _resource(_STUDIO_WRITER)
    if hashlib.sha256(source.encode()).hexdigest() != "a6f135ae1b104100e6f0ed173162c99cb7310353030537120bc13193a5121d70":
        raise ValueError("The packaged Studio stereo writer failed its integrity check.")
    return "/*" + _resource("openchemlib-8.21.0-LICENSE.txt") + "*/\n" + source + "\n" + _resource("studio_stereo.js")

_BUILTIN_SMILES: dict[str, tuple[str, str]] = {
    "aspirin": ("Aspirin", "CC(=O)Oc1ccccc1C(=O)O"),
    "acetylsalicylic acid": ("Aspirin", "CC(=O)Oc1ccccc1C(=O)O"),
    "caffeine": ("Caffeine", "Cn1c(=O)c2c(ncn2C)n(C)c1=O"),
    "paracetamol": ("Paracetamol", "CC(=O)Nc1ccc(O)cc1"),
    "acetaminophen": ("Paracetamol", "CC(=O)Nc1ccc(O)cc1"),
    "ibuprofen": ("Ibuprofen", "CC(C)Cc1ccc(C(C)C(=O)O)cc1"),
    "vanillin": ("Vanillin", "COc1cc(C=O)ccc1O"),
    "benzene": ("Benzene", "c1ccccc1"),
    "pyridine": ("Pyridine", "c1ccncc1"),
    "naphthalene": ("Naphthalene", "c1ccc2ccccc2c1"),
    "indole": ("Indole", "c1ccc2[nH]ccc2c1"),
    "quinoline": ("Quinoline", "c1ccc2ncccc2c1"),
    "purine": ("Purine", "c1ncc2[nH]cnc2n1"),
    "cyclohexane": ("Cyclohexane", "C1CCCCC1"),
    "glucose": ("beta-D-Glucose", "OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O"),
    "dopamine": ("Dopamine", "NCCc1ccc(O)c(O)c1"),
    "serotonin": ("Serotonin", "NCCc1c[nH]c2ccc(O)cc12"),
    "morphine": ("Morphine", "CN1CC[C@]23c4c5ccc(O)c4O[C@H]2[C@@H](O)C=C[C@H]3[C@H]1C5"),
    "nicotine": ("(S)-Nicotine", "CN1CCC[C@H]1c1cccnc1"),
    "cholesterol": (
        "Cholesterol",  # PubChem CID 5997
        "C[C@H](CCCC(C)C)[C@H]1CC[C@@H]2[C@@]1(CC[C@H]3[C@H]2CC=C4[C@@]3(CC[C@@H](C4)O)C)C",
    ),
    "penicillin": ("Penicillin G", "CC1(C)S[C@@H]2[C@H](NC(=O)Cc3ccccc3)C(=O)N2[C@H]1C(=O)O"),
    "tamoxifen": (
        "Tamoxifen",  # PubChem CID 2733526
        "CC/C(=C(\\C1=CC=CC=C1)/C2=CC=C(C=C2)OCCN(C)C)/C3=CC=CC=C3",
    ),
    "ferrocene": (
        "Ferrocene",  # PubChem CID 10219726
        "C1=C[CH]C=C1.C1=C[CH]C=C1.[Fe]",
    ),
    "atp": ("ATP", "Nc1ncnc2c1ncn2[C@@H]1O[C@H](COP(=O)(O)OP(=O)(O)OP(=O)(O)O)[C@@H](O)[C@H]1O"),
    "taxol": (
        "Paclitaxel",  # PubChem CID 36314
        "CC1=C2[C@H](C(=O)[C@@]3([C@H](C[C@@H]4[C@]([C@H]3[C@@H]([C@@](C2(C)C)(C[C@@H]1OC(=O)[C@@H]([C@H](C5=CC=CC=C5)NC(=O)C6=CC=CC=C6)O)O)OC(=O)C7=CC=CC=C7)(CO4)OC(=O)C)O)C)OC(=O)C",
    ),
}

_STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "acs1996": {"label": "ACS 1996 / JACS", "bondLength": 14.4, "lineWidth": 0.6, "font": "Arial", "labelSize": 10},
    "jacs": {"label": "JACS Publication", "bondLength": 14.4, "lineWidth": 0.6, "font": "Arial", "labelSize": 10},
    "angew": {"label": "Angewandte", "bondLength": 14.2, "lineWidth": 0.68, "font": "Helvetica", "labelSize": 10},
    "nature": {"label": "Nature Chem.", "bondLength": 14.0, "lineWidth": 0.6, "font": "Helvetica", "labelSize": 9.5},
    "science": {"label": "Science", "bondLength": 13.8, "lineWidth": 0.58, "font": "Helvetica", "labelSize": 9.5},
    "rsc": {"label": "RSC Chem. Sci.", "bondLength": 14.4, "lineWidth": 0.6, "font": "Arial", "labelSize": 10},
    "wiley": {"label": "Wiley Adv.", "bondLength": 14.5, "lineWidth": 0.66, "font": "Arial", "labelSize": 10},
    "org_lett": {"label": "Organic Letters", "bondLength": 14.4, "lineWidth": 0.6, "font": "Arial", "labelSize": 10},
    "synthesis": {"label": "Synthesis", "bondLength": 14.4, "lineWidth": 0.6, "font": "Arial", "labelSize": 10},
}

_SUPERATOM_FORMULAS: dict[str, dict[str, int]] = {
    "Me": {"C": 1, "H": 3},
    "Et": {"C": 2, "H": 5},
    "iPr": {"C": 3, "H": 7},
    "tBu": {"C": 4, "H": 9},
    "Ph": {"C": 6, "H": 5},
    "Bn": {"C": 7, "H": 7},
    "CF3": {"C": 1, "F": 3},
    "OMe": {"C": 1, "H": 3, "O": 1},
    "NO2": {"N": 1, "O": 2},
    "CN": {"C": 1, "N": 1},
    "COOH": {"C": 1, "H": 1, "O": 2},
    "CO2Et": {"C": 3, "H": 5, "O": 2},
    "Boc": {"C": 5, "H": 9, "O": 2},
    "OTs": {"C": 7, "H": 7, "O": 3, "S": 1},
    "Bpin": {"B": 1, "C": 6, "H": 12, "O": 2},
    "TMS": {"Si": 1, "C": 3, "H": 9},
}


_PDB_CODE_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


def _html_json(value: Any, *, compact: bool = False) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":") if compact else None).replace("</", "<\\/")


def _normalize_molecule_key(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", raw.strip().lower()).strip()


def _resolve_smiles_input(query: str) -> tuple[str | None, str, str]:
    clean = (query or "").strip()
    if not clean:
        return "CC(=O)Oc1ccccc1C(=O)O", "Aspirin", "builtin"
    key = _normalize_molecule_key(clean)
    if key in _BUILTIN_SMILES:
        title, smi = _BUILTIN_SMILES[key]
        return smi, title, "builtin"
    from ..chemistry_semantics import mol_from_smiles, stereo_smiles

    candidate = mol_from_smiles(clean)
    if candidate is not None:
        return stereo_smiles(candidate), clean, "smiles"
    try:
        from ..naming.mol_builder import name_to_smiles
    except Exception:
        name_to_smiles = None
    if callable(name_to_smiles):
        try:
            resolved = name_to_smiles(clean)
        except Exception:
            resolved = None
        if isinstance(resolved, str) and resolved.strip():
            return resolved.strip(), clean, "resolved_name"
        if isinstance(resolved, dict) and resolved.get("smiles"):
            return str(resolved["smiles"]), clean, "resolved_name"
    return None, clean, "unknown"


def _mol_3d_from_rdkit(mol: Any, *, title: str) -> dict[str, Any]:
    from rdkit import Chem
    from rdkit.Chem import AllChem, Descriptors, rdMolDescriptors

    from .. import ligand_stereo
    from ..chemistry_semantics import stereo_smiles

    mol_h = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    # Embedding does not know allenes and spiro axes: the first model that shows them is taken.
    for params.randomSeed in range(42, 142):
        embed_status = AllChem.EmbedMolecule(mol_h, params)
        if embed_status != 0:
            embed_status = AllChem.EmbedMolecule(mol_h, randomSeed=params.randomSeed, useRandomCoords=True)
        if embed_status != 0 or ligand_stereo.shown_by_model(mol_h):
            break
    else:
        raise ValueError("No 3D model with the given configuration was found; pass a structure file with coordinates.")
    if embed_status == 0:
        try:
            if AllChem.MMFFHasAllMoleculeParams(mol_h):
                AllChem.MMFFOptimizeMolecule(mol_h, maxIters=250)
            else:
                AllChem.UFFOptimizeMolecule(mol_h, maxIters=250)
        except Exception:
            pass
    else:
        AllChem.Compute2DCoords(mol_h)

    conf = mol_h.GetConformer()
    sdf_data = Chem.MolToMolBlock(mol_h)
    try:
        pdb_data = Chem.MolToPDBBlock(mol_h)
    except Exception:
        pdb_data = ""

    atoms = []
    for idx, atom in enumerate(mol_h.GetAtoms()):
        pos = conf.GetAtomPosition(idx)
        atoms.append({
            "idx": idx,
            "s": atom.GetSymbol(),
            "x": round(float(pos.x), 4),
            "y": round(float(pos.y), 4),
            "z": round(float(pos.z), 4),
            "charge": int(atom.GetFormalCharge()),
        })
    bonds = []
    for bond in mol_h.GetBonds():
        btype = bond.GetBondType()
        order = 2 if btype == Chem.BondType.DOUBLE else (3 if btype == Chem.BondType.TRIPLE else 1)
        bonds.append({
            "a": int(bond.GetBeginAtomIdx()),
            "b": int(bond.GetEndAtomIdx()),
            "o": order,
            "aromatic": bool(bond.GetIsAromatic()),
        })
    formula = rdMolDescriptors.CalcMolFormula(mol)
    mw = round(float(Descriptors.MolWt(mol)), 3)
    canon = stereo_smiles(mol)
    return {
        "title": title,
        "format": "sdf",
        "mol_data": sdf_data,
        "pdb_data": pdb_data,
        "smiles": canon,
        "formula": formula,
        "molecular_weight": mw,
        "scene": {"atoms": atoms, "bonds": bonds},
    }


def _parse_pdb_or_cif_scene(text: str, ext: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    atoms: list[dict[str, Any]] = []
    bonds: list[dict[str, Any]] = []
    serial_to_idx: dict[int, int] = {}
    if ext in {".pdb", ".ent"}:
        for line in text.splitlines():
            rec = line[:6].strip()
            if rec in {"ATOM", "HETATM"} and len(line) >= 54:
                try:
                    serial = int(line[6:11].strip() or len(atoms) + 1)
                    atom_name = line[12:16].strip()
                    res_name = line[17:20].strip()
                    chain = line[21:22].strip()
                    x = float(line[30:38])
                    y = float(line[38:46])
                    z = float(line[46:54])
                    elem = (line[76:78].strip() if len(line) >= 78 else "") or re.sub(r"[^A-Za-z]", "", atom_name)[:1] or "C"
                    elem = elem[0].upper() + (elem[1:].lower() if len(elem) > 1 and elem[1].islower() else "")
                except ValueError:
                    continue
                if len(atoms) < 2500:
                    serial_to_idx[serial] = len(atoms)
                    atoms.append({
                        "idx": len(atoms),
                        "s": elem,
                        "x": round(x, 4),
                        "y": round(y, 4),
                        "z": round(z, 4),
                        "atomName": atom_name,
                        "resName": res_name,
                        "chain": chain,
                    })
            elif rec == "CONECT" and len(line) >= 16:
                try:
                    src = int(line[6:11].strip())
                except ValueError:
                    continue
                if src not in serial_to_idx:
                    continue
                for start in (11, 16, 21, 26):
                    token = line[start:start + 5].strip()
                    if not token:
                        continue
                    try:
                        dst = int(token)
                    except ValueError:
                        continue
                    if dst in serial_to_idx and serial_to_idx[src] < serial_to_idx[dst]:
                        bonds.append({"a": serial_to_idx[src], "b": serial_to_idx[dst], "o": 1})
    if not bonds and 1 < len(atoms) <= 320:
        for i in range(len(atoms)):
            ai = atoms[i]
            for j in range(i + 1, len(atoms)):
                aj = atoms[j]
                dx = ai["x"] - aj["x"]
                dy = ai["y"] - aj["y"]
                dz = ai["z"] - aj["z"]
                dist2 = dx * dx + dy * dy + dz * dz
                cutoff = 1.9 * 1.9 if (ai["s"] != "H" and aj["s"] != "H") else 1.25 * 1.25
                if 0.2 < dist2 <= cutoff:
                    bonds.append({"a": i, "b": j, "o": 1})
    is_macromol = len(atoms) > 120 or any(a.get("resName") not in {"", "UNL", "LIG", "MOL", "HOH"} for a in atoms[:20])
    return atoms, bonds, is_macromol


def _parse_xyz_scene(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    atoms: list[dict[str, Any]] = []
    start = 2 if len(lines) >= 2 and lines[0].isdigit() else 0
    for line in lines[start:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        try:
            x, y, z = float(parts[1]), float(parts[2]), float(parts[3])
        except ValueError:
            continue
        atoms.append({"idx": len(atoms), "s": parts[0], "x": round(x, 4), "y": round(y, 4), "z": round(z, 4)})
    bonds: list[dict[str, Any]] = []
    for i in range(len(atoms)):
        for j in range(i + 1, len(atoms)):
            dx = atoms[i]["x"] - atoms[j]["x"]
            dy = atoms[i]["y"] - atoms[j]["y"]
            dz = atoms[i]["z"] - atoms[j]["z"]
            if 0.2 < dx * dx + dy * dy + dz * dz <= 1.85 * 1.85:
                bonds.append({"a": i, "b": j, "o": 1})
    return atoms, bonds


def _cdxml_to_rdkit_mol(cdxml_path: Path):
    from rdkit import Chem
    from ..rdkit_utils import frag_to_mol, frag_to_smiles

    root = ET.parse(cdxml_path).getroot()
    fragments = root.findall(".//fragment")
    mols = []
    smiles_parts = []
    for frag in fragments:
        mol, _ = frag_to_mol(frag)
        if mol is not None and mol.GetNumAtoms() > 0:
            mols.append(mol)
            smi = frag_to_smiles(frag)
            if smi:
                smiles_parts.append(smi)
    if not mols:
        raise ValueError(f"No chemical fragments found in CDXML file: {cdxml_path}")
    combined = mols[0]
    for extra in mols[1:]:
        combined = Chem.CombineMols(combined, extra)
    try:
        Chem.SanitizeMol(combined)
    except Exception:
        pass
    return combined, ".".join(smiles_parts) or None


def render_molstar_app_html(initial_payload: dict[str, Any] | None = None) -> str:
    """Render the 3D viewer page: a built-in renderer, plus Mol* from its CDN unless work is offline."""
    payload_json = _html_json(initial_payload or {})
    return _fill("molstar_app.html", PAYLOAD_JSON=payload_json,
                 MCP_APP_BRIDGE_JS=_MCP_APP_BRIDGE_JS,
                 MOLSTAR_STYLE=_MOLSTAR_STYLE if network_allowed() else "",
                 MOLSTAR_SCRIPT=_MOLSTAR_SCRIPT if network_allowed() else "")


_STUDIO_TEMPLATES: dict[str, dict[str, Any]] = {
    "blank": {"name": "Blank Structure", "category": "Canvas", "atoms": [], "bonds": []},
    "empty": {"name": "Empty Canvas", "category": "Canvas", "atoms": [], "bonds": []},
    "aspirin": {"name": "Aspirin", "smiles": "CC(=O)Oc1ccccc1C(=O)O", "category": "Molecules"},
    "caffeine": {"name": "Caffeine", "smiles": "Cn1c(=O)c2c(ncn2C)n(C)c1=O", "category": "Molecules"},
    "ibuprofen": {"name": "Ibuprofen", "smiles": "CC(C)Cc1ccc(C(C)C(=O)O)cc1", "category": "Molecules"},
    "paracetamol": {"name": "Paracetamol", "smiles": "CC(=O)Nc1ccc(O)cc1", "category": "Molecules"},
    "vanillin": {"name": "Vanillin", "smiles": "COc1cc(C=O)ccc1O", "category": "Molecules"},
    "benzene": {"name": "Benzene", "smiles": "c1ccccc1", "category": "Molecules"},
    "pyridine": {"name": "Pyridine", "smiles": "c1ccncc1", "category": "Molecules"},
    "indole": {"name": "Indole", "smiles": "c1ccc2[nH]ccc2c1", "category": "Molecules"},
    "quinoline": {"name": "Quinoline", "smiles": "c1ccc2ncccc2c1", "category": "Molecules"},
    "purine": {"name": "Purine", "smiles": "c1ncc2[nH]cnc2n1", "category": "Molecules"},
    "chair": {
        "name": "Chair Cyclohexane",
        "category": "Conformers",
        "atoms": [
            {"s": "C", "x": 195, "y": 165}, {"s": "C", "x": 240, "y": 142}, {"s": "C", "x": 292, "y": 160},
            {"s": "C", "x": 324, "y": 128}, {"s": "C", "x": 278, "y": 150}, {"s": "C", "x": 226, "y": 132},
            {"s": "O", "x": 324, "y": 88}, {"s": "Me", "x": 195, "y": 204},
        ],
        "bonds": [
            {"a": 0, "b": 1, "o": 1}, {"a": 1, "b": 2, "o": 4}, {"a": 2, "b": 3, "o": 1},
            {"a": 3, "b": 4, "o": 1}, {"a": 4, "b": 5, "o": 1}, {"a": 5, "b": 0, "o": 1},
            {"a": 3, "b": 6, "o": 1}, {"a": 0, "b": 7, "o": 5},
        ],
    },
    "newman": {
        "name": "Staggered Newman",
        "category": "Conformers",
        "atoms": [
            {"s": "C", "x": 270, "y": 142}, {"s": "Me", "x": 270, "y": 84}, {"s": "H", "x": 220, "y": 172},
            {"s": "H", "x": 320, "y": 172}, {"s": "Me", "x": 270, "y": 206}, {"s": "H", "x": 214, "y": 108},
            {"s": "H", "x": 326, "y": 108},
        ],
        "bonds": [
            {"a": 0, "b": 1, "o": 1}, {"a": 0, "b": 2, "o": 1}, {"a": 0, "b": 3, "o": 1},
        ],
        "circles": [{"cx": 270, "cy": 142, "r": 26}],
        "spokes": [
            [270, 168, 270, 196], [248, 129, 224, 114], [292, 129, 316, 114],
        ],
    },
    "suzuki_coupling": {
        "name": "Suzuki-Miyaura",
        "category": "Reactions",
        "smiles": "Brc1ccccc1.OB(O)c1ccc(C)cc1",
        "arrows": [{"x1": 215, "y1": 145, "x2": 315, "y2": 145, "style": "solid", "above": "Pd(PPh3)4 (5 mol%)", "below": "K2CO3, THF/H2O, 80 °C"}],
        "pluses": [{"x": 118, "y": 148}],
        "product_smiles": "Cc1ccc(-c2ccccc2)cc1",
    },
    "amide_coupling": {
        "name": "HATU Amide",
        "category": "Reactions",
        "smiles": "O=C(O)c1ccccc1.Nc1ccc(F)cc1",
        "arrows": [{"x1": 215, "y1": 145, "x2": 315, "y2": 145, "style": "solid", "above": "HATU, DIPEA", "below": "DMF, rt, 2 h"}],
        "product_smiles": "O=C(Nc1ccc(F)cc1)c1ccccc1",
    },
    "buchwald_hartwig": {
        "name": "Buchwald-Hartwig",
        "category": "Reactions",
        "smiles": "Clc1ccc(OC)cc1.C1CCNCC1",
        "arrows": [{"x1": 215, "y1": 145, "x2": 315, "y2": 145, "style": "solid", "above": "Pd2(dba)3, RuPhos", "below": "NaOtBu, PhMe, 100 °C"}],
        "product_smiles": "COc1ccc(N2CCCCC2)cc1",
    },
    "sonogashira": {
        "name": "Sonogashira",
        "category": "Reactions",
        "smiles": "Ic1ccccc1.C#Cc1ccc(OC)cc1",
        "arrows": [{"x1": 215, "y1": 145, "x2": 315, "y2": 145, "style": "solid", "above": "PdCl2(PPh3)2, CuI", "below": "Et3N, THF, rt"}],
        "product_smiles": "COc1ccc(C#Cc2ccccc2)cc1",
    },
    "catalytic_cycle": {
        "name": "Pd Catalytic Cycle",
        "category": "Reactions",
        "smiles": "[Pd]",
        "texts": [
            {"x": 275, "y": 58, "text": "LnPd(0)"},
            {"x": 405, "y": 145, "text": "Ar-Pd(II)-X"},
            {"x": 275, "y": 232, "text": "Ar-Pd(II)-R"},
            {"x": 145, "y": 145, "text": "Ar-R + HX"},
            {"x": 355, "y": 88, "text": "OA: Ar-X"},
            {"x": 358, "y": 204, "text": "TM: R-B(OH)2"},
            {"x": 188, "y": 204, "text": "RE"},
        ],
    },
    "sar_2x2": {
        "name": "SAR Core Scaffold",
        "category": "Reactions",
        "smiles": "c1ccc(C(=O)N[C@@H](C)c2ccccc2)cc1",
        "texts": [
            {"x": 275, "y": 244, "text": "1a (R = H, 92%)  |  1b (R = OMe, 95%)  |  1c (R = CF3, 84%)"},
        ],
    },
}


def _smiles_to_studio_graph(
    smiles: str,
    *,
    offset_x: float = 275.0,
    offset_y: float = 142.0,
    bond_scale: float = 28.0,
) -> dict[str, Any]:
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem

        from ..chemistry_semantics import mol_from_smiles, wedge_marks
        from ..ligand_stereo import chain_holders, marked, turn_chains
    except ImportError:
        return {"atoms": [], "bonds": []}

    mol = mol_from_smiles(smiles)
    if mol is None:
        raise ValueError(f"Could not parse SMILES: {smiles!r}")
    unknown_double = {info.centeredOn for info in Chem.FindPotentialStereo(mol)
                      if info.type == Chem.StereoType.Bond_Double and info.specified != Chem.StereoSpecified.Specified}
    fixed = {i for element, _ in marked(mol) for i in element.holders}
    unknown_double -= {i for i in unknown_double if fixed & chain_holders(mol.GetBondWithIdx(i))}
    Chem.Kekulize(mol, clearAromaticFlags=True)
    AllChem.Compute2DCoords(mol)
    turn_chains(mol)
    conf = mol.GetConformer()
    marks = wedge_marks(mol)

    raw_coords = [(float(conf.GetAtomPosition(i).x), float(conf.GetAtomPosition(i).y)) for i in range(mol.GetNumAtoms())]
    lengths = []
    for bond in mol.GetBonds():
        x1, y1 = raw_coords[bond.GetBeginAtomIdx()]
        x2, y2 = raw_coords[bond.GetEndAtomIdx()]
        d = math.hypot(x2 - x1, y2 - y1)
        if d > 1e-4:
            lengths.append(d)
    avg_len = sum(lengths) / len(lengths) if lengths else 1.5
    factor = bond_scale / avg_len

    xs = [p[0] for p in raw_coords] or [0.0]
    ys = [p[1] for p in raw_coords] or [0.0]
    cx = (min(xs) + max(xs)) * 0.5
    cy = (min(ys) + max(ys)) * 0.5

    stereo_groups = {
        atom.GetIdx(): {"stereoGroup": str(group.GetGroupType()).removeprefix("STEREO_").title(),
                        "stereoGroupNum": number}
        for number, group in enumerate(mol.GetStereoGroups(), 1) for atom in group.GetAtoms()
    }
    atoms = []
    for i, atom in enumerate(mol.GetAtoms()):
        rx, ry = raw_coords[i]
        entry: dict[str, Any] = {
            **stereo_groups.get(i, {}),
            "s": atom.GetSymbol(),
            "x": round(offset_x + (rx - cx) * factor, 2),
            "y": round(offset_y - (ry - cy) * factor, 2),
        }
        chg = int(atom.GetFormalCharge())
        if chg:
            entry["chg"] = chg
        if atom.GetIsotope():
            entry["iso"] = atom.GetIsotope()
        if atom.GetNoImplicit():
            entry["h"] = atom.GetNumExplicitHs()
        atoms.append(entry)
    bonds = []
    for bond in mol.GetBonds():
        bt = bond.GetBondType()
        order = 2 if bt == Chem.BondType.DOUBLE else (3 if bt == Chem.BondType.TRIPLE else 1)
        begin, end = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
        if bond.GetIdx() in marks:
            narrow, height = marks[bond.GetIdx()]
            order = 4 if height > 0 else 5
            begin, end = narrow, end if narrow == begin else begin
        edge = {"a": int(begin), "b": int(end), "o": order}
        if bond.GetIdx() in unknown_double:
            edge["ez"] = True
        bonds.append(edge)
    return {"atoms": atoms, "bonds": bonds}


def _cdxml_to_studio_graph(cdxml_path: Path) -> dict[str, Any]:
    from lxml import etree
    from rdkit import Chem

    # Preserve the XML as the editing master, including the prolog, object IDs,
    # nonchemical objects and features outside the canvas projection.
    raw = cdxml_path.read_bytes()
    tree = etree.fromstring(raw, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    if tree.tag != "CDXML":
        raise ValueError("Expected a CDXML document")
    encoding = tree.getroottree().docinfo.encoding or "UTF-8"
    source = raw.decode(encoding).lstrip("\ufeff")
    # All web downloads use UTF-8. Match the declaration for transcoded sources.
    if encoding.lower().replace("-", "") != "utf8":
        source = re.sub(r'^(<\?xml\s[^?]*?encoding=["\'])[^"\']+', r'\g<1>UTF-8', source)
    table = Chem.GetPeriodicTable()
    atoms, bonds, arrows, texts = [], [], [], []
    index = {}
    for node in tree.xpath(".//fragment/n[not(ancestor::n)]"):
        if not node.get("id") or not node.get("p") or node.get("NodeType") == "ExternalConnectionPoint":
            continue
        z = int(node.get("Element", "6"))
        if not 0 <= z <= 118:
            raise ValueError(f"Unknown CDXML atomic number {z}")
        symbol = table.GetElementSymbol(z)
        if node.get("NodeType", "Element") not in {"Element", "Unspecified"}:
            symbol = "".join(node.xpath("./t/s//text()")).strip() or "*"
        x, y = map(float, node.get("p").split())
        index[node.get("id")] = len(atoms)
        atom = {"sourceId": node.get("id"), "s": symbol, "x": x * 2, "y": y * 2}
        if node.get("NodeType") == "Fragment" and symbol == "Ac":
            atom["abbreviation"] = True
        for attr, key in (("Isotope", "iso"), ("Charge", "chg"), ("NumHydrogens", "h")):
            if node.get(attr):
                atom[key] = int(node.get(attr))
        atoms.append(atom)
    for bond in tree.xpath(".//fragment/b[not(ancestor::n)]"):
        a, b = index.get(bond.get("B")), index.get(bond.get("E"))
        if a is None or b is None:
            continue
        display = bond.get("Display", "")
        if display in {"WedgeEnd", "WedgedHashEnd"}:
            a, b = b, a
        order = {"WedgeBegin": 4, "WedgeEnd": 4, "WedgedHashBegin": 5,
                 "WedgedHashEnd": 5, "Wavy": 6}.get(display)
        if order is None:
            order = {"2": 2, "3": 3}.get(bond.get("Order"), 1)
        if display == "Wavy" and bond.get("Order") == "2":
            bonds.append({"a": a, "b": b, "o": 2, "ez": True})
        else:
            bonds.append({"a": a, "b": b, "o": order})
    for arrow in tree.xpath(".//arrow[not(ancestor::n)]"):
        if arrow.get("Tail3D") and arrow.get("Head3D"):
            x1, y1 = map(float, arrow.get("Tail3D").split()[:2])
            x2, y2 = map(float, arrow.get("Head3D").split()[:2])
            arrows.append({"x1": x1*2, "y1": y1*2, "x2": x2*2, "y2": y2*2,
                           "style": "solid", "above": "", "below": ""})
    for label in tree.xpath(".//t[@p and not(ancestor::fragment)]"):
        x, y = map(float, label.get("p").split())
        texts.append({"x": x*2, "y": y*2, "text": "".join(label.xpath("./s//text()"))})
    return {"atoms": atoms, "bonds": bonds, "texts": texts, "arrows": arrows, "sourceCdxml": source}


def _build_studio_graph_for_template(key: str) -> dict[str, Any]:
    tmpl = _STUDIO_TEMPLATES[key]
    graph: dict[str, Any] = {
        "name": tmpl["name"],
        "template_key": key,
        "category": tmpl.get("category", "Molecules"),
        "atoms": [],
        "bonds": [],
        "arrows": [dict(a) for a in (tmpl.get("arrows") or [])],
        "pluses": [dict(p) for p in (tmpl.get("pluses") or [])],
        "texts": [dict(t) for t in (tmpl.get("texts") or [])],
        "circles": [dict(c) for c in (tmpl.get("circles") or [])],
        "spokes": [list(s) for s in (tmpl.get("spokes") or [])],
        "ring_fills": [],
    }
    if "atoms" in tmpl:
        graph["atoms"] = [dict(a) for a in tmpl["atoms"]]
        graph["bonds"] = [dict(b) for b in tmpl["bonds"]]
    elif "arrows" in tmpl and "product_smiles" in tmpl:
        parts_smi = tmpl["smiles"].split(".")
        if len(parts_smi) == 2:
            g1 = _smiles_to_studio_graph(parts_smi[0], offset_x=112.0, offset_y=96.0, bond_scale=22.0)
            g2 = _smiles_to_studio_graph(parts_smi[1], offset_x=112.0, offset_y=192.0, bond_scale=22.0)
            off1 = len(g1["atoms"])
            left_atoms = g1["atoms"] + g2["atoms"]
            left_bonds = g1["bonds"] + [{**b, "a": b["a"] + off1, "b": b["b"] + off1} for b in g2["bonds"]]
            if not graph["pluses"]:
                graph["pluses"] = [{"x": 112, "y": 145}]
        else:
            left = _smiles_to_studio_graph(tmpl["smiles"], offset_x=115.0, offset_y=145.0, bond_scale=22.0)
            left_atoms, left_bonds = left["atoms"], left["bonds"]
        right = _smiles_to_studio_graph(tmpl["product_smiles"], offset_x=438.0, offset_y=145.0, bond_scale=22.0)
        offset = len(left_atoms)
        graph["atoms"] = left_atoms + right["atoms"]
        graph["bonds"] = left_bonds + [
            {**b, "a": b["a"] + offset, "b": b["b"] + offset} for b in right["bonds"]
        ]
        graph["smiles"] = f"{tmpl['smiles']}>>{tmpl['product_smiles']}"
    elif "smiles" in tmpl:
        built = _smiles_to_studio_graph(tmpl["smiles"], offset_x=275.0, offset_y=142.0, bond_scale=28.0)
        graph["atoms"] = built["atoms"]
        graph["bonds"] = built["bonds"]
        graph["smiles"] = tmpl["smiles"]
    return graph


def _studio_template_catalog() -> dict[str, dict[str, Any]]:
    return {key: _build_studio_graph_for_template(key) for key in _STUDIO_TEMPLATES}


def _compute_graph_metrics(graph: dict[str, Any]) -> tuple[str, float, int]:
    from collections import Counter

    from rdkit import Chem

    table = Chem.GetPeriodicTable()
    weights = {table.GetElementSymbol(i): table.GetAtomicWeight(i) for i in range(1, 119)}
    valence = {"H": 1, "B": 3, "C": 4, "N": 3, "O": 2, "S": 2, "P": 3, "F": 1, "Cl": 1,
               "Br": 1, "I": 1, "Si": 4, "Se": 2, "Te": 2}
    atoms = graph.get("atoms") or []
    bonds = graph.get("bonds") or []
    order_sum = [0] * len(atoms)
    for b in bonds:
        order = 1 if b.get("o", 1) >= 4 else int(b.get("o", 1))
        if b["a"] < len(atoms):
            order_sum[b["a"]] += order
        if b["b"] < len(atoms):
            order_sum[b["b"]] += order
    counts: Counter[str] = Counter()
    for i, a in enumerate(atoms):
        sym = a.get("s", "C")
        chg = int(a.get("chg", 0) or 0)
        if sym in _SUPERATOM_FORMULAS:
            for el, n in _SUPERATOM_FORMULAS[sym].items():
                counts[el] += n
            continue
        if sym in weights:
            counts[sym] += 1
        base_val = valence.get(sym, 0)
        if sym == "N" and chg == 1:
            base_val = 4
        elif sym == "O" and chg == -1:
            base_val = 1
        elif sym == "B" and chg == -1:
            base_val = 4
        imp_h = max(0, base_val - order_sum[i])
        counts["H"] += imp_h
    parts = []
    for el in ("C", "H"):
        if counts.get(el):
            parts.append(el if counts[el] == 1 else f"{el}{counts[el]}")
    for el in sorted(k for k in counts if k not in {"C", "H"}):
        if counts[el]:
            parts.append(el if counts[el] == 1 else f"{el}{counts[el]}")
    formula = "".join(parts) or "-"
    mw = round(sum(weights.get(el, 0.0) * n for el, n in counts.items()), 2)
    c_count = counts.get("C", 0)
    h_count = counts.get("H", 0)
    n_count = counts.get("N", 0)
    hal_count = counts.get("F", 0) + counts.get("Cl", 0) + counts.get("Br", 0) + counts.get("I", 0)
    dbe = max(0, int(round(c_count + 1 - (h_count + hal_count - n_count) / 2.0)))
    return formula, mw, dbe


def _studio_isotope_masses(graph: dict[str, Any]) -> dict[str, float]:
    try:
        from rdkit import Chem
    except ImportError:
        return {}
    table = Chem.GetPeriodicTable()
    requested = {(atom.get("s"), atom["iso"]) for atom in graph.get("atoms", []) if atom.get("iso")}
    requested.update({("H", 2), ("H", 3), ("C", 13), ("N", 15), ("O", 18), ("F", 19)})
    numbers = {table.GetElementSymbol(z): z for z in range(1, 119)}
    masses = {}
    for symbol, isotope in requested:
        if symbol in numbers and isinstance(isotope, int) and 0 < isotope < 1000:
            mass = table.GetMassForIsotope(numbers[symbol], isotope)
            if mass:
                masses[f"{isotope}{symbol}"] = mass
    return masses


@functools.lru_cache(maxsize=1)
def _studio_abbreviations_json() -> str:
    """Give each Studio stamp the same hidden molecular fragment as a publication figure."""
    from xml.etree import ElementTree as ET
    from cdxml_toolkit.cdxml_builder import _IDGen
    from cdxml_toolkit.mcp_runtime.figure_house import _inner_fragment

    groups = json.loads(_resource("studio_abbreviations.json"))
    for group in groups.values():
        # The outside atom is one bond length to the left of the attachment atom.
        fragment = ET.fromstring(_inner_fragment(group["smi"], (0, 0), (-10, 0), _IDGen()))
        nodes = fragment.findall("n")
        indices = {node.get("id"): i for i, node in enumerate(nodes)}
        atoms = []
        for node in nodes:
            x, y = (round(float(value)) for value in node.get("p").split())
            element = 0 if node.get("NodeType") == "ExternalConnectionPoint" else int(node.get("Element", "6"))
            atom = [element, x, y]
            if node.get("NumHydrogens") is not None:
                atom.append(int(node.get("NumHydrogens")))
            if node.get("Charge"):
                atom.append(int(node.get("Charge")))
            atoms.append(atom)
        bonds = []
        for bond in fragment.findall("b"):
            edge = [indices[bond.get("B")], indices[bond.get("E")]]
            if bond.get("Order", "1") != "1":
                edge.append(int(bond.get("Order")))
            bonds.append(edge)
        group["fragment"] = [atoms, bonds]
    return json.dumps(groups, separators=(",", ":"))


def render_drawing_studio_fragment(initial_payload: dict[str, Any] | None = None, *, embed_stereo_writer: bool = False,
                                   writer_filename: str = _STUDIO_WRITER) -> str:
    """Render a pure HTML fragment (<div id='cdx-studio-root'>...</div>) with NO document tags.

    Implements a full general-purpose Reaxys / SciFinder-class 2D chemical structure, reaction,
    mechanism, and substructure-query editor (4-edge docked vector-icon toolbars, dynamic ghost
    ring fusion/spiro preview, zigzag alkane chain tool, lasso/marquee selection with rotation
    handle, 118-element periodic table + isotopes, substructure query generics A/Q/X/M/R1..R6 &
    atom locks, curved electron-pushing arrows, polymer brackets, Markush variable ring attachment,
    2D coordinate cleanup, Kekule/Thiele aromatize toggle, and live SMILES / SMARTS / V2000 Molfile /
    ACS 1996 CDXML / SVG import-export).
    """
    catalog = _studio_template_catalog()
    payload = initial_payload or {"graph": catalog["blank"], "style": "acs1996", "styles": _STYLE_PRESETS}
    if "styles" not in payload:
        payload = {**payload, "styles": _STYLE_PRESETS}
    initial_json = _html_json(payload, compact=True)
    catalog_json = _html_json(catalog, compact=True)
    writer = ("(function () { const exports = {};\n" + _studio_writer_js() + "\nreturn exports; }).call(window)"
              if embed_stereo_writer else "window.OCL")
    writer_tag = "" if embed_stereo_writer else f'<script src="{html.escape(writer_filename, quote=True)}"></script>'
    return _fill("drawing_studio.html", INITIAL_JSON=initial_json, CATALOG_JSON=catalog_json,
                 STUDIO_WRITER=writer, STUDIO_WRITER_TAG=writer_tag, STUDIO_ABBREVIATIONS=_studio_abbreviations_json(),
                 ISOTOPE_MASSES=_html_json(_studio_isotope_masses(payload["graph"])), STUDIO_CDXML_JS=_resource("studio_cdxml.js"),
                 MCP_APP_BRIDGE_JS=_MCP_APP_BRIDGE_JS)

def render_drawing_studio_app_html(
    initial_payload: dict[str, Any] | None = None,
    *,
    live_sync_url: str | None = None,
) -> str:
    """Render the standalone / MCP-App HTML document wrapping the 2D Studio fragment."""
    fragment = render_drawing_studio_fragment(initial_payload, embed_stereo_writer=True)
    # Mark standalone theme auto-detection on root element
    fragment = fragment.replace('id="cdx-studio-root"', 'id="cdx-studio-root" data-standalone="1"', 1)
    sync_boot = (
        f"<script>window.__CDX_LIVE_SYNC_URL__ = {_html_json(live_sync_url)};</script>\n"
        if live_sync_url
        else ""
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        "<title>ChemDraw Toolkit Interactive 2D Studio</title>\n"
        "<style>html,body{margin:0;padding:0;background:transparent;}</style>\n"
        "</head>\n"
        "<body>\n"
        f"{sync_boot}"
        f"{fragment}\n"
        "</body>\n"
        "</html>\n"
    )


def _write_html_artifact(
    html_text: str,
    *,
    source: Path | None,
    output_path: str | None,
    tag: str,
) -> Path:
    destination = artifact_safety.resolve_destination(
        source=source,
        output_path=output_path,
        tag=tag,
        suffix=".html",
    )
    _, published = artifact_safety.stage_validate_publish(
        destination,
        lambda staged: staged.write_text(html_text, encoding="utf-8", newline="\n"),
    )
    return published


def view_molecule_3d(
    query: str = "aspirin",
    *,
    structure_path: str | None = None,
    smiles: str | None = None,
    pdb_id: str | None = None,
    format: str | None = None,
    representation: str = "ball-and-stick",
    output_path: str | None = None,
    launch_browser: bool = False,
) -> dict[str, Any]:
    """Build an interactive 3D viewer page (MCP App + standalone HTML).

    Accepts a PDB/mmCIF/SDF/MOL/XYZ/CDXML file path, a SMILES string, a chemical name
    (e.g. ``"aspirin"``, ``"caffeine"``, ``"taxol"``), or a 4-character PDB ID
    (e.g. ``"1CRN"``, ``"6LU7"``). Returns an MCP Apps UI resource hint plus the path of a
    standalone HTML viewer.

    The page holds the structure and a built-in renderer. When opened it also loads the Mol*
    viewer from cdn.jsdelivr.net, and a PDB ID from an online PDB archive; the hosts are listed
    in ``metadata.page_remote_hosts`` and the structure is not sent to them. With
    ``CHEMDRAW_OFFLINE=1`` the page contacts nothing and a PDB ID is refused.
    """
    source_anchor: Path | None = None
    warnings: list[str] = []
    payload: dict[str, Any] = {
        "title": query or pdb_id or "Molecule 3D",
        "representation": representation,
        "format": (format or "sdf").lower(),
        "source_kind": "builtin",
        "mol_data": None,
        "pdb_data": None,
        "smiles": None,
        "pdb_id": None,
        "formula": None,
        "molecular_weight": None,
        "scene": {"atoms": [], "bonds": []},
        "is_macromolecule": False,
    }

    candidate_file: Path | None = None
    if structure_path:
        candidate_file = Path(structure_path).expanduser().resolve()
        if not candidate_file.is_file():
            raise FileNotFoundError(f"Structure file not found: {candidate_file}")
    elif query and Path(query).expanduser().is_file():
        candidate_file = Path(query).expanduser().resolve()

    if candidate_file is not None:
        source_anchor = candidate_file
        ext = candidate_file.suffix.lower()
        payload["title"] = candidate_file.stem
        if ext == ".cdxml":
            mol, extracted_smi = _cdxml_to_rdkit_mol(candidate_file)
            built = _mol_3d_from_rdkit(mol, title=candidate_file.stem)
            payload.update(built)
            if extracted_smi and not payload.get("smiles"):
                payload["smiles"] = extracted_smi
            payload["source_kind"] = "cdxml-3d"
        elif ext in {".sdf", ".mol"}:
            from rdkit import Chem

            from ..chemistry_semantics import mol_from_molblock, stereo_smiles, without_hydrogens

            text = candidate_file.read_text(encoding="utf-8", errors="replace")
            mol = mol_from_molblock(text)
            if mol is not None:
                from rdkit.Chem import Descriptors, rdMolDescriptors

                conf = mol.GetConformer()
                atoms = [
                    {
                        "idx": i,
                        "s": a.GetSymbol(),
                        "x": round(float(conf.GetAtomPosition(i).x), 4),
                        "y": round(float(conf.GetAtomPosition(i).y), 4),
                        "z": round(float(conf.GetAtomPosition(i).z), 4),
                    }
                    for i, a in enumerate(mol.GetAtoms())
                ]
                bonds = [
                    {
                        "a": int(b.GetBeginAtomIdx()),
                        "b": int(b.GetEndAtomIdx()),
                        "o": 2 if b.GetBondType() == Chem.BondType.DOUBLE else (3 if b.GetBondType() == Chem.BondType.TRIPLE else 1),
                    }
                    for b in mol.GetBonds()
                ]
                payload.update({
                    "format": "sdf",
                    "mol_data": text,
                    "smiles": stereo_smiles(without_hydrogens(mol)),
                    "formula": rdMolDescriptors.CalcMolFormula(mol),
                    "molecular_weight": round(float(Descriptors.MolWt(mol)), 3),
                    "scene": {"atoms": atoms, "bonds": bonds},
                    "source_kind": "sdf-file",
                })
            else:
                payload.update({"format": "sdf", "mol_data": text, "source_kind": "sdf-file"})
        elif ext in {".pdb", ".ent", ".cif", ".mmcif"}:
            text = candidate_file.read_text(encoding="utf-8", errors="replace")
            atoms, bonds, is_macro = _parse_pdb_or_cif_scene(text, ext)
            fmt = "mmcif" if ext in {".cif", ".mmcif"} else "pdb"
            payload.update({
                "format": fmt,
                "mol_data": text if len(text) <= 524288 else text[:524288],
                "scene": {"atoms": atoms, "bonds": bonds},
                "is_macromolecule": is_macro,
                "source_kind": "pdb-file",
            })
            if len(text) > 524288:
                warnings.append("Structure exceeded 512 KB inline payload limit; truncated preview in MCP response.")
        elif ext == ".xyz":
            text = candidate_file.read_text(encoding="utf-8", errors="replace")
            atoms, bonds = _parse_xyz_scene(text)
            payload.update({
                "format": "xyz",
                "mol_data": text,
                "scene": {"atoms": atoms, "bonds": bonds},
                "source_kind": "xyz-file",
            })
        else:
            raise ValueError(f"Unsupported 3D structure extension {ext!r}: {candidate_file}")
    elif pdb_id or (not smiles and query and _PDB_CODE_RE.fullmatch(query.strip())):
        code = (pdb_id or query).strip().upper()
        if not network_allowed():
            raise ValueError(f"PDB {code} is loaded online by the viewer page and {OFFLINE_ENV} is set; "
                             "pass a local PDB or mmCIF file instead.")
        payload.update({
            "title": f"PDB {code}",
            "pdb_id": code,
            "format": (format or "mmcif").lower(),
            "is_macromolecule": True,
            "source_kind": "rcsb-pdb",
        })
    else:
        from ..chemistry_semantics import mol_from_smiles

        target_smiles = smiles
        title = query or "Molecule"
        source_kind = "smiles"
        if not target_smiles:
            target_smiles, title, source_kind = _resolve_smiles_input(query)
        if not target_smiles:
            raise ValueError(f"Could not interpret 3D structure target {query!r}; pass SMILES, file path, or PDB ID.")
        mol = mol_from_smiles(target_smiles)
        if mol is None:
            raise ValueError(f"Invalid SMILES for 3D viewer: {target_smiles!r}")
        if source_kind == "builtin" and title == "Ferrocene":
            # PubChem CID 10219726 uses three disconnected components. ETKDG embeds
            # those separately and cannot determine the metal-to-ring geometry.
            raise ValueError("Ferrocene needs supplied 3D coordinates. Pass its SDF, MOL, PDB or XYZ file.")
        built = _mol_3d_from_rdkit(mol, title=title)
        payload.update(built)
        payload["source_kind"] = source_kind

    remote_hosts = re.findall(r"https://([^/]+)", _MOLSTAR_SCRIPT) if network_allowed() else []
    if payload["pdb_id"]:
        warnings.append(f"Opening the page downloads PDB {payload['pdb_id']} from an online PDB archive.")
    html_text = render_molstar_app_html(payload)
    html_file = _write_html_artifact(
        html_text,
        source=source_anchor,
        output_path=output_path,
        tag="molstar-viewer",
    )
    viewer_url = html_file.as_uri()
    opened_browser = False
    if launch_browser:
        try:
            opened_browser = bool(webbrowser.open(viewer_url))
        except Exception as exc:
            warnings.append(f"Could not launch browser window: {exc}")

    atom_count = len((payload.get("scene") or {}).get("atoms") or [])
    bond_count = len((payload.get("scene") or {}).get("bonds") or [])
    artifacts = artifact_safety.artifact_records([html_file])
    outputs = {
        "title": payload["title"],
        "format": payload["format"],
        "representation": payload["representation"],
        "smiles": payload.get("smiles"),
        "pdb_id": payload.get("pdb_id"),
        "formula": payload.get("formula"),
        "molecular_weight": payload.get("molecular_weight"),
        "atom_count": atom_count,
        "bond_count": bond_count,
        "html_path": str(html_file),
        "viewer_url": viewer_url,
        "ui_resource_uri": MOLSTAR_RESOURCE_URI,
        "opened_browser": opened_browser,
        "source_kind": payload["source_kind"],
    }
    return {
        "ok": True,
        **outputs,
        "mol_data": payload.get("mol_data"),
        "pdb_data": payload.get("pdb_data"),
        "scene": payload.get("scene"),
        "is_macromolecule": payload.get("is_macromolecule", False),
        "outputs": outputs,
        "warnings": warnings,
        "artifacts": artifacts,
        "metadata": {"network_used": False, "page_remote_hosts": remote_hosts, "artifacts": artifacts},
    }


view_molecule_3d._chemdraw_mcp_meta = {"ui": {"resourceUri": MOLSTAR_RESOURCE_URI}}  # type: ignore[attr-defined]


def open_drawing_studio(
    template: str = "blank",
    *,
    cdxml_path: str | None = None,
    smiles: str | None = None,
    name: str | None = None,
    style: str = "acs1996",
    output_path: str | None = None,
    fragment_path: str | None = None,
    launch_browser: bool = False,
) -> dict[str, Any]:
    """Open the interactive 2D ChemDraw Studio with ring fusion, drag-bond drawing & templates.

    Outputs both a standalone/MCP-App HTML document (``html_path``) and a pure inline HTML
    fragment without document tags (``fragment_path``) so conversational agent hosts can
    mount the 2D molecular canvas directly inline inside an assistant reply.
    """
    source_anchor: Path | None = None
    warnings: list[str] = []
    style_slug = (style or "acs1996").strip().lower()
    if style_slug not in _STYLE_PRESETS:
        warnings.append(f"Unknown style {style!r}; falling back to 'acs1996'.")
        style_slug = "acs1996"

    if cdxml_path:
        src = Path(cdxml_path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"CDXML file not found: {src}")
        source_anchor = src
        graph = _cdxml_to_studio_graph(src)
        graph["name"] = name or src.stem
        graph["category"] = "Loaded CDXML"
    elif smiles:
        if ">>" in smiles:
            lhs, rhs = smiles.split(">>", 1)
            left = _smiles_to_studio_graph(lhs, offset_x=125.0, offset_y=145.0, bond_scale=23.0)
            right = _smiles_to_studio_graph(rhs, offset_x=435.0, offset_y=145.0, bond_scale=23.0)
            off = len(left["atoms"])
            graph = {
                "name": name or smiles,
                "template_key": "custom",
                "category": "Reaction SMILES",
                "smiles": smiles,
                "atoms": left["atoms"] + right["atoms"],
                "bonds": left["bonds"] + [{**b, "a": b["a"] + off, "b": b["b"] + off} for b in right["bonds"]],
                "arrows": [{"x1": 225, "y1": 145, "x2": 325, "y2": 145, "style": "solid", "above": "", "below": ""}],
            }
        else:
            built = _smiles_to_studio_graph(smiles, offset_x=275.0, offset_y=142.0, bond_scale=28.0)
            graph = {
                "name": name or smiles,
                "template_key": "custom",
                "category": "Custom SMILES",
                "smiles": smiles,
                **built,
            }
        if any(marker in smiles for marker in ("@", "/", "\\")):
            graph["sourceStereoSmiles"] = smiles
    else:
        norm = (template or "blank").strip().lower().replace("-", "_").replace(" ", "_")
        if norm in _STUDIO_TEMPLATES:
            graph = _build_studio_graph_for_template(norm)
            if name:
                graph["name"] = name
        else:
            resolved_smi, title, _ = _resolve_smiles_input(template)
            if resolved_smi is None:
                available = ", ".join(sorted(_STUDIO_TEMPLATES))
                raise ValueError(f"Unknown studio template {template!r}. Available: {available}")
            built = _smiles_to_studio_graph(resolved_smi, offset_x=275.0, offset_y=142.0, bond_scale=28.0)
            graph = {
                "name": name or title,
                "template_key": "custom",
                "category": "Resolved Molecule",
                "smiles": resolved_smi,
                **built,
            }

    formula, mw, dbe = _compute_graph_metrics(graph)
    payload = {
        "graph": graph,
        "style": style_slug,
        "styles": _STYLE_PRESETS,
    }
    html_text = render_drawing_studio_app_html(payload)
    html_file = _write_html_artifact(
        html_text,
        source=source_anchor,
        output_path=output_path,
        tag="drawing-studio",
    )
    published_files = [html_file]
    frag_file: Path | None = None
    if fragment_path is not None:
        directory = Path(fragment_path).expanduser().resolve().parent
        writer = directory / _STUDIO_WRITER
        code = _studio_writer_js().encode()
        if not writer.is_file() or writer.read_bytes() != code:
            writer = artifact_safety.resolve_destination(source=None, output_path=None, tag=writer.stem,
                                                         suffix=".js", base_dir=directory)
            try:
                artifact_safety.stage_validate_publish(writer, lambda staged: staged.write_bytes(code))
            except artifact_safety.OutputExistsError:
                if writer.read_bytes() != code:
                    raise
        frag_text = render_drawing_studio_fragment(payload, writer_filename=writer.name)
        frag_file = _write_html_artifact(
            frag_text,
            source=source_anchor,
            output_path=fragment_path,
            tag="drawing-studio-fragment",
        )
        published_files.extend([frag_file, writer])

    studio_url = html_file.as_uri()
    opened_browser = False
    if launch_browser:
        try:
            opened_browser = bool(webbrowser.open(studio_url))
        except Exception as exc:
            warnings.append(f"Could not launch browser window: {exc}")

    artifacts = artifact_safety.artifact_records(published_files)
    outputs = {
        "title": graph.get("name", template),
        "template": graph.get("template_key", template),
        "style": style_slug,
        "formula": formula,
        "molecular_weight": mw,
        "dbe": dbe,
        "atom_count": len(graph.get("atoms") or []),
        "bond_count": len(graph.get("bonds") or []),
        "available_templates": sorted(_STUDIO_TEMPLATES),
        "html_path": str(html_file),
        "fragment_path": str(frag_file) if frag_file is not None else None,
        "studio_url": studio_url,
        "ui_resource_uri": DRAWING_STUDIO_RESOURCE_URI,
        "opened_browser": opened_browser,
    }
    return {
        "ok": True,
        **outputs,
        "graph": graph,
        "outputs": outputs,
        "warnings": warnings,
        "artifacts": artifacts,
        "metadata": {"network_used": False, "artifacts": artifacts},
    }


open_drawing_studio._chemdraw_mcp_meta = {"ui": {"resourceUri": DRAWING_STUDIO_RESOURCE_URI}}  # type: ignore[attr-defined]


def serve_drawing_studio(
    *,
    template: str = "blank",
    cdxml_path: str | None = None,
    smiles: str | None = None,
    style: str = "acs1996",
    sync_dir: str | Path = ".",
    port: int = 0,
    open_browser: bool = True,
) -> tuple[ThreadingHTTPServer, str, Path]:
    """Start a local loopback HTTP bridge so terminal CLI agents receive live 2D edits."""
    sync_folder = Path(sync_dir).expanduser().resolve()
    sync_folder.mkdir(parents=True, exist_ok=True)
    info = open_drawing_studio(
        template=template,
        cdxml_path=cdxml_path,
        smiles=smiles,
        style=style,
        launch_browser=False,
    )
    payload = {"graph": info["graph"], "style": info["style"], "styles": _STYLE_PRESETS}
    # The port is reachable from any page open in the user's browser. Writing files needs the
    # token this page was served with, and the request must name this server and come from it.
    import hmac
    import secrets
    from urllib.parse import parse_qs, urlsplit

    import os
    import tempfile
    import threading

    write_lock = threading.Lock()
    token = secrets.token_urlsafe(32)
    html_bytes = render_drawing_studio_app_html(
        payload, live_sync_url=f"/api/studio-sync?token={token}").encode("utf-8")

    def allowed(handler) -> bool:
        port_now = handler.server.server_address[1]
        own = {f"127.0.0.1:{port_now}", f"localhost:{port_now}"}
        origin = handler.headers.get("Origin")
        given = (parse_qs(urlsplit(handler.path).query).get("token") or [""])[0]
        return (handler.headers.get("Host") in own
                and (origin is None or origin in {f"http://{name}" for name in own})
                and hmac.compare_digest(given, token))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _fmt: str, *_args: Any) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html_bytes)

        def do_POST(self) -> None:  # noqa: N802
            if urlsplit(self.path).path != "/api/studio-sync":
                self.send_response(404)
                self.end_headers()
                return
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                length = -1
            if not allowed(self) or not 0 <= length <= STUDIO_SYNC_MAX_BYTES:
                self.send_response(413 if allowed(self) else 403)
                self.end_headers()
                return
            try:
                body = json.loads(self.rfile.read(length))
                cdxml = body["cdxml"]
                if not isinstance(cdxml, str) or ET.fromstring(cdxml).tag != "CDXML":
                    raise ValueError("Expected CDXML")
                sidecar = json.dumps({k: body.get(k) for k in ("smiles", "style", "graph")}, indent=2) + "\n"
            except (ValueError, TypeError, KeyError, ET.ParseError):
                self.send_error(400, "Expected a valid CDXML document")
                return
            with write_lock, tempfile.TemporaryDirectory(dir=sync_folder) as staging:
                staged_xml = Path(staging) / "studio-live.cdxml"
                staged_json = Path(staging) / "studio-live.json"
                staged_xml.write_text(cdxml, encoding="utf-8")
                staged_json.write_text(sidecar, encoding="utf-8")
                os.replace(staged_json, sync_folder / staged_json.name)
                os.replace(staged_xml, sync_folder / staged_xml.name)
            resp = json.dumps({"ok": True, "cdxml_path": str(sync_folder / "studio-live.cdxml")}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(resp)

    class StudioServer(ThreadingHTTPServer):
        marker: Path | None = None

        def server_close(self) -> None:
            super().server_close()
            if self.marker is not None:
                self.marker.unlink(missing_ok=True)
                self.marker = None

    server = StudioServer(("127.0.0.1", port), Handler)
    # Keep the familiar names in an unused sync directory. A second session or
    # pre-existing user files get fresh destinations without overwriting them.
    marker = sync_folder / ".studio-live-session"
    try:
        marker.touch(exist_ok=False)
    except FileExistsError:
        sync_folder = Path(tempfile.mkdtemp(prefix="studio-", dir=sync_folder))
    else:
        if any((sync_folder / name).exists() or (sync_folder / name).is_symlink()
               for name in ("studio-live.cdxml", "studio-live.json")):
            sync_folder = Path(tempfile.mkdtemp(prefix="studio-", dir=sync_folder))
            marker.unlink()
        else:
            server.marker = marker
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    return server, url, sync_folder / "studio-live.cdxml"


UI_APP_TOOLS = {
    "view_molecule_3d": view_molecule_3d,
    "open_drawing_studio": open_drawing_studio,
}
