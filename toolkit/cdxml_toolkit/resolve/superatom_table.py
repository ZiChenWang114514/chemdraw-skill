"""Superatom label → SMILES lookup table for abbreviation group expansion.

Maps common abbreviation labels (as they appear in ChemDraw CDXML
``NodeType="Fragment"`` nodes) to SMILES strings.  Used by
``rdkit_utils`` for labels saved without the structure they stand for.

``superatom_data.json`` holds the entries.  A lowercase key matches the
label in any case.  A key with capitals (``Mes``, ``MeS``) exists where two
groups differ only in case: it matches that spelling alone, and any other
spelling of the same letters is ambiguous and stays unresolved.

The SMILES represent standalone fragments whose first atom is the
attachment point.  When computing MW contribution to a parent molecule,
callers must subtract 1.008 Da per attachment bond (one implicit H is
lost when the fragment bonds to the parent).
"""

import json
import os
from typing import Dict, Optional

# Pre-cached MW values for superatom SMILES (avoids RDKit import at load time).
# Computed as: Descriptors.MolWt(Chem.MolFromSmiles(smiles)).
# This is the "standalone" MW — callers subtract 1.008 per attachment bond.
_MW_CACHE: Dict[str, float] = {}

# The lookup table: label → SMILES
_TABLE: Optional[Dict[str, str]] = None

# Path to the JSON data file (same directory as this module)
_JSON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "superatom_data.json")


def get_superatom_table() -> Dict[str, str]:
    """Return the label → SMILES table (singleton, read on first call).

    Use :func:`lookup_smiles` to look a label up: it applies the case rule.
    """
    global _TABLE
    if _TABLE is None:
        with open(_JSON_PATH, encoding="utf-8") as f:
            _TABLE = json.load(f)
    return _TABLE


def substituent_labels() -> frozenset:
    """The lowercase labels of the data file; each names a group, not a whole molecule. Needs no RDKit."""
    with open(_JSON_PATH, encoding="utf-8") as f:
        return frozenset(label.lower() for label in json.load(f))


def lookup_smiles(label: str) -> Optional[str]:
    """Look up a superatom label and return its SMILES, or None.

    The exact spelling wins; otherwise the label matches a lowercase key.
    """
    table = get_superatom_table()
    return table.get(label) or table.get(label.lower())


def lookup_mw(label: str) -> Optional[float]:
    """Look up a superatom label and return its standalone MW, or None.

    The returned MW is for the standalone fragment (includes all implicit H).
    Callers computing MW for an attached group should subtract 1.008 per
    attachment bond (one H is lost when the group bonds to the parent).

    Requires RDKit — returns None if RDKit is not available.
    """
    smiles = lookup_smiles(label)
    if smiles is None:
        return None

    # Check cache
    if smiles in _MW_CACHE:
        return _MW_CACHE[smiles]

    try:
        from rdkit import Chem
        from rdkit.Chem import Descriptors
        # Try parsing as SMILES first (most entries), then as SMARTS
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            mol = Chem.MolFromSmarts(smiles)
            if mol is not None:
                mol = Chem.AddHs(mol)
        if mol is None:
            return None
        # About 120 entries are written in radical form ("[Si](CC)(CC)CC"):
        # the unpaired electron marks the attachment point. Cap every open
        # valence with H so all entries are standalone molecules and the
        # caller's one-H subtraction per bond is applied exactly once.
        radicals = sum(a.GetNumRadicalElectrons() for a in mol.GetAtoms())
        mw = Descriptors.MolWt(mol) + radicals * Descriptors.MolWt(Chem.MolFromSmiles("[H]"))
        _MW_CACHE[smiles] = mw
        return mw
    except (ImportError, Exception):
        return None


def get_abbrev_label(node) -> Optional[str]:
    """Extract the visible abbreviation label text from a CDXML node.

    Expects an ``<n NodeType="Fragment">`` element.  The label is in
    a ``<t><s>...</s></t>`` child of the ``<n>`` (not inside the inner
    ``<fragment>``).

    Returns the concatenated text of all ``<s>`` elements, or None.
    """
    for t in node.findall("t"):
        parts = []
        for s in t.findall("s"):
            if s.text:
                parts.append(s.text)
        if parts:
            return "".join(parts)
    return None
