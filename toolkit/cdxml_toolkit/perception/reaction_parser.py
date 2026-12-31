#!/usr/bin/env python3
"""
reaction_parser.py — Unified reaction semantic layer.

Parses ELN export files (any combination of CDX, CDXML, RXN, CSV) into a
single persisted JSON descriptor listing every chemical species with:
  - Canonical SMILES (full + neutral/salt-split)
  - Role classification (atom_contributing / non_contributing / product)
  - Display name (SM, DP, curated abbreviation, CSV name, or formula)
  - Mass data (exact mass, MW, ESI adducts)

The JSON output serves as the single source of truth for downstream tools
(procedure_writer, scheme_merger, flower_predictor, etc.).

CLI:
    python reaction_parser.py experiment.cdxml -o reaction.json
    python reaction_parser.py experiment.cdxml --csv exp.csv --pretty
    python reaction_parser.py --input-dir path/ --experiment KL-7001-004

Python API:
    from cdxml_toolkit.perception.reaction_parser import parse_reaction, ReactionDescriptor
    desc = parse_reaction(cdxml="scheme.cdxml", csv="exp.csv")
    desc.to_json("reaction.json")
"""

import argparse
import json
import os
import re
import sys
import datetime
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from ..chemistry_semantics import (
    STEREO_CX_FIELDS, centre_bond_warning, has_generic_atoms, mol_from_smiles, stereo_smiles, unresolved_node_label)
from ..constants import MW_MATCH_TOLERANCE, MASS_TOLERANCE
from ..resolve.name_check import is_condition as _is_condition_token

# ---------------------------------------------------------------------------
# Logging helper
# ---------------------------------------------------------------------------
_verbose = False


def _log(msg: str) -> None:
    if _verbose:
        print(msg, file=sys.stderr)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class SpeciesDescriptor:
    """A single chemical species in the reaction."""
    id: str = ""                            # "sp_0", "sp_1", ...
    smiles: Optional[str] = None            # canonical, full (salts together)
    smiles_neutral: Optional[str] = None    # largest fragment (for LCMS)
    name: str = ""                          # display name
    role: str = ""                          # atom_contributing | non_contributing | product
    role_detail: Optional[str] = None       # from reagent_db: base, catalyst, ...
    rxn_insight_role: Optional[str] = None  # from RXN Insight
    classification_method: str = ""         # role_lookup, rxnmapper, mcs, csv_type, ...
    is_sm: bool = False
    is_dp: bool = False
    exact_mass: float = 0.0                 # monoisotopic, neutral
    exact_mass_full: float = 0.0            # monoisotopic, full salt
    mw: float = 0.0                         # average MW
    formula: Optional[str] = None
    adducts: Dict[str, float] = field(default_factory=dict)
    source: str = ""                        # fragment, text_label, csv_only, rxn
    source_id: Optional[str] = None         # CDXML element id
    position: Optional[str] = None          # where it is drawn: reactant, above_arrow, below_arrow
    label: Optional[str] = None             # compound number printed under the structure
    csv_equiv: Optional[str] = None         # from the CSV, else as written at the arrow
    csv_mass: Optional[str] = None
    csv_name: Optional[str] = None
    csv_volume: Optional[str] = None
    csv_supplier: Optional[str] = None
    # v1.1 fields — ELN enrichment
    is_substrate: bool = False              # True = equiv 1.0 in CSV (for scheme layout)
    is_solvent: bool = False                # From CSV SOLVENT section or reagent_db role
    display_text: Optional[str] = None      # Formatted text for scheme: "Cs2CO3 (2 eq.)"
    # v1.2 fields — original CDXML geometry preservation
    original_geometry: Optional[Dict[str, Any]] = field(default=None)
    # Structure of original_geometry:
    # {
    #   "atoms": [
    #     {"id": 42, "x": 100.0, "y": 200.0, "symbol": "C"},
    #     {"id": 43, "x": 114.4, "y": 207.2, "symbol": "N", "num_hydrogens": 1},
    #     {"id": 44, "x": 128.8, "y": 200.0, "is_abbreviation": True,
    #      "label": "OTs", "label_smiles": "O[S](=O)(C1=CC=C(C)C=C1)=O",
    #      "is_generic": False},
    #     {"id": 45, "x": 140.0, "y": 210.0, "is_generic": True,
    #      "label": "R", "node_type": "GenericNickname"},
    #   ],
    #   "bonds": [
    #     {"begin": 42, "end": 43, "order": 1},
    #     {"begin": 43, "end": 44, "order": 1, "double_position": "Left"},
    #   ],
    #   "bond_length": 14.4,  # average bond length in CDXML points
    # }

    def to_dict(self) -> dict:
        d = asdict(self)
        # Drop None values for cleaner JSON
        return {k: v for k, v in d.items() if v is not None}


@dataclass
class ReactionDescriptor:
    """Complete parsed reaction description."""
    version: str = "1.3"
    experiment: str = ""
    input_files: Dict[str, Optional[str]] = field(default_factory=dict)
    reaction_smiles: Optional[str] = None
    reaction_class: Optional[str] = None
    reaction_name: Optional[str] = None
    classification_confidence: Optional[float] = None
    species: List[SpeciesDescriptor] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    # v1.1 fields — scheme layout and ELN enrichment
    conditions: List[str] = field(default_factory=list)       # ["80 °C", "24 h", "N2"]
    eln_data: Optional[Dict[str, Any]] = field(default=None)  # run arrow data + procedure

    def to_dict(self) -> dict:
        d = {
            "version": self.version,
            "experiment": self.experiment,
            "input_files": self.input_files,
            "reaction_smiles": self.reaction_smiles,
            "reaction_class": self.reaction_class,
            "reaction_name": self.reaction_name,
            "classification_confidence": self.classification_confidence,
            "species": [sp.to_dict() for sp in self.species],
            "warnings": self.warnings,
            "metadata": self.metadata,
            "conditions": self.conditions,
            "eln_data": self.eln_data,
        }
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ReactionDescriptor":
        species_raw = d.get("species", [])
        species = []
        for sp_d in species_raw:
            sp = SpeciesDescriptor(**{k: v for k, v in sp_d.items()
                                     if k in SpeciesDescriptor.__dataclass_fields__})
            species.append(sp)
        return cls(
            version=d.get("version", "1.0"),
            experiment=d.get("experiment", ""),
            input_files=d.get("input_files", {}),
            reaction_smiles=d.get("reaction_smiles"),
            reaction_class=d.get("reaction_class"),
            reaction_name=d.get("reaction_name"),
            classification_confidence=d.get("classification_confidence"),
            species=species,
            warnings=d.get("warnings", []),
            metadata=d.get("metadata", {}),
            conditions=d.get("conditions", []),
            eln_data=d.get("eln_data"),
        )

    def to_json(self, path: str, pretty: bool = True) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2 if pretty else None,
                      ensure_ascii=False)

    @classmethod
    def from_json(cls, path: str) -> "ReactionDescriptor":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    def get_sm(self) -> Optional[SpeciesDescriptor]:
        """Return the starting material species, or None."""
        for sp in self.species:
            if sp.is_sm:
                return sp
        return None

    def get_dp(self) -> Optional[SpeciesDescriptor]:
        """Return the desired product species, or None."""
        for sp in self.species:
            if sp.is_dp:
                return sp
        return None

    def get_expected_species(self) -> List[dict]:
        """Return ExpectedSpecies-compatible dicts for LCMS matching."""
        result = []
        for sp in self.species:
            if sp.exact_mass > 0 and sp.smiles:
                result.append({
                    "name": sp.name,
                    "role": _lcms_role(sp),
                    "exact_mass": sp.exact_mass,
                    "smiles": sp.smiles_neutral or sp.smiles,
                    "adducts": dict(sp.adducts),
                })
        return result

    # -- Default field sets for summary() ------------------------------------
    DEFAULT_SPECIES_FIELDS = [
        "id", "name", "role", "role_detail", "smiles",
        "display_text", "formula", "mw",
    ]
    DEFAULT_TOP_FIELDS = [
        "experiment", "conditions",
    ]
    DEFAULT_ELN_FIELDS = [
        "product_yield", "reaction_type",
    ]
    ALL_SPECIES_FIELDS = [
        f.name for f in SpeciesDescriptor.__dataclass_fields__.values()
    ]
    ALL_TOP_FIELDS = [
        "version", "experiment", "input_files", "reaction_smiles",
        "reaction_class", "reaction_name", "classification_confidence",
        "warnings", "metadata", "conditions",
    ]
    ALL_ELN_FIELDS = [
        "sm_mass", "product_obtained", "product_yield", "procedure_text",
        "procedure_plain", "reaction_type", "start_date", "labbook_name",
        "solvents", "solvent_details",
    ]

    def summary(
        self,
        species_fields: Optional[List[str]] = None,
        top_fields: Optional[List[str]] = None,
        eln_fields: Optional[List[str]] = None,
    ) -> dict:
        """Return a slim summary dict for LLM context.

        Parameters
        ----------
        species_fields : list of str, optional
            Per-species fields to include.  ``None`` → DEFAULT_SPECIES_FIELDS.
            Pass ``["*"]`` for all fields.
        top_fields : list of str, optional
            Top-level reaction fields to include.  ``None`` → DEFAULT_TOP_FIELDS.
            Pass ``["*"]`` for all fields.
        eln_fields : list of str, optional
            ``eln_data`` sub-fields to include.  ``None`` → DEFAULT_ELN_FIELDS.
            Pass ``["*"]`` for all eln_data fields.  Pass ``[]`` to omit eln_data.

        Returns
        -------
        dict
            A filtered copy of the reaction descriptor.
        """
        sp_keys = (self.ALL_SPECIES_FIELDS if species_fields == ["*"]
                   else (species_fields or self.DEFAULT_SPECIES_FIELDS))
        t_keys = (self.ALL_TOP_FIELDS if top_fields == ["*"]
                  else (top_fields or self.DEFAULT_TOP_FIELDS))
        e_keys = (self.ALL_ELN_FIELDS if eln_fields == ["*"]
                  else (eln_fields if eln_fields is not None
                        else self.DEFAULT_ELN_FIELDS))

        # Top-level fields
        full = self.to_dict()
        out: Dict[str, Any] = {}
        for k in t_keys:
            if k in full:
                out[k] = full[k]

        # Species
        species_out = []
        for sp in self.species:
            sp_d = sp.to_dict()
            species_out.append({k: sp_d[k] for k in sp_keys if k in sp_d})
        out["species"] = species_out

        # ELN data
        if e_keys and self.eln_data:
            eln_out = {k: self.eln_data[k] for k in e_keys
                       if k in self.eln_data}
            if eln_out:
                out["eln_data"] = eln_out

        return out


def reaction_summary(
    json_path: str,
    species_fields: Optional[List[str]] = None,
    top_fields: Optional[List[str]] = None,
    eln_fields: Optional[List[str]] = None,
) -> dict:
    """Load a reaction JSON and return a slim summary for LLM context.

    Convenience wrapper around ``ReactionDescriptor.from_json().summary()``.
    See :meth:`ReactionDescriptor.summary` for parameter docs.

    Available species fields
    ------------------------
    id, name, role, role_detail, smiles, smiles_neutral, classification_method,
    is_sm, is_dp, is_substrate, is_solvent, exact_mass, exact_mass_full, mw,
    formula, adducts, source, source_id, csv_equiv, csv_mass, csv_name,
    csv_volume, csv_supplier, display_text, original_geometry

    Available top-level fields
    --------------------------
    version, experiment, input_files, reaction_smiles, reaction_class,
    reaction_name, classification_confidence, warnings, metadata, conditions

    Available eln_data fields
    -------------------------
    sm_mass, product_obtained, product_yield, procedure_text, procedure_plain,
    reaction_type, start_date, labbook_name, solvents, solvent_details
    """
    desc = ReactionDescriptor.from_json(json_path)
    return desc.summary(
        species_fields=species_fields,
        top_fields=top_fields,
        eln_fields=eln_fields,
    )


def _lcms_role(sp: SpeciesDescriptor) -> str:
    """Map SpeciesDescriptor role to ExpectedSpecies role string."""
    if sp.is_sm:
        return "substrate"
    if sp.is_dp:
        return "product"
    if sp.role == "product":
        return "product"
    return "reactant"


# ---------------------------------------------------------------------------
# Condition text splitting
# ---------------------------------------------------------------------------

_NUMBER = r"(?:\d+(?:\.\d+)?\s*[-\u2013x\u00d7]\s*)?\d+(?:\.\d+)?\s*"
# How much of a reagent is taken, and how strong it is.
_DOSE = r"(?:eq(?:uiv(?:alents?)?)?\.?|(?:mol|wt)\s*%|m?mol|mg|g|mL)"
_STRENGTH = r"(?:atm|bar|psi|[mk]Pa|m?M|N)"
# A comma inside a pair of brackets does not separate reagents: "NaH (1.2 equiv, 60%)".
_SEPARATOR = re.compile(r"[;,]\s*(?![^()]*\))")
# The number of a stage: "1. ", "ii) ", "(2) ".
_STAGE = re.compile(r"(^|[;,])\s*\(?(?:\d|[ivx]+)[.)]\s+")
# A comma between the locants of a name does not either: "1,4-dioxane", "N,N-DMF", "2,2'-bipyridine".
_LOCANTS = re.compile(r"(?<![^\s,;/(\[])(?:\d+[a-z]?|[NOSP])'*(?:,(?:\d+[a-z]?|[NOSP])'*)+(-?)")
_QUALIFIER = (r"(?:cat\.?|catalytic|aq\.?|sat\.?|conc\.?|dil\.?|anhyd\.?|anhydrous|xs\.?|excess|dry|degassed|fuming|"
              r"balloon)")
# What an amount refers to: "10 mol % Pd", "2.5 M in hexanes", "30% aq.", "10% v/v". A yield or an ee is no amount.
_BASIS = r"(?:in\s[^,;()]*[^,;()\s]|each|[vw]/[vw]|solution|dispersion|[A-Z][a-z]?)"
_ENTRY = (rf"(?:(?:{_NUMBER}(?:{_DOSE}|{_STRENGTH}|%)|{_QUALIFIER})(?:\s+{_QUALIFIER})*(?:\s+(?-i:{_BASIS}))?|"
          rf"\d+(?::\d+)+(?:\s+[vw]/[vw])?|[vw]/[vw])")
# What stands between the brackets behind a reagent: "5 mol %", "60%, 1.2 equiv", "1:1, v/v".
_LOADING = re.compile(rf"\s*{_ENTRY}(?:\s*[,;]\s*{_ENTRY})*\s*", re.IGNORECASE)
_STATED = re.compile(rf"(?<![\d.]){_NUMBER}(?:{_DOSE}|{_STRENGTH}|%)", re.IGNORECASE)
# The same in front of it: "5 mol % Pd(OAc)2", "2 M HCl", "10% Pd/C", "sat. aq. NaHCO3". A bare percentage before a
# word or a bracket is a yield: "88% isolated", "60% (single isomer)".
_WORDS_AHEAD = r"(?:(?:cat\.|catalytic|aq\.|sat\.|conc\.|dil\.|anhyd\.|anhydrous|of)\s+)"
_AHEAD = re.compile(rf"(?:(?P<percent>{_NUMBER}%)\s+{_WORDS_AHEAD}*(?=(?-i:[A-Z]))|"
                    rf"(?:(?P<amount>{_NUMBER}(?:eq(?:uiv)?\.?|(?:mol|wt)\s*%|{_STRENGTH}))\s+{_WORDS_AHEAD}*|"
                    rf"{_WORDS_AHEAD}+)(?=[A-Za-z(\[]))"
                    r"(?!(?:yield|ee|de|dr|er|conv|brsm|b\.r|over|after|in|to|for|and|or|combined|purity)\b)",
                    re.IGNORECASE)


def _separated(line: str) -> List[str]:
    """The entries of a line that lists reagents and conditions, without the numbers of the stages."""
    # The hyphen is looked at after the match: asked for in the pattern, a list without one is read from every number.
    kept = _LOCANTS.sub(lambda found: found[0].replace(",", "\0") if found[1] else found[0], _STAGE.sub(r"\1", line))
    return [part.replace("\0", ",") for part in _SEPARATOR.split(kept)]


def reagent_and_amount(text: str) -> Tuple[str, Optional[str]]:
    """The reagent without its amounts and qualifiers, and its amount and strength as written.

    "Pd/C (10 wt %)" is ("Pd/C", "10 wt %"), "NaH (60%, 1.2 equiv)" is ("NaH", "60%, 1.2 equiv") and
    "HCl (aq.)" is ("HCl", None).
    """
    text = text.strip()
    start, end = 0, len(text)
    stated: List[str] = []
    ahead = _AHEAD.match(text)
    if ahead:
        start = ahead.end()
        stated += [part for part in ahead.groups() if part]
    while text.endswith(")", start, end):  # from the end, so that every character is read once
        opening = text.rfind("(", start, end)
        if opening < 0 or not _LOADING.fullmatch(text, opening + 1, end - 1):
            break
        before = opening
        while before > start and text[before - 1].isspace():
            before -= 1
        if before == start:
            break
        if _STATED.search(text, opening + 1, end - 1):
            stated.append(text[opening + 1:end - 1].strip())
        end = before
    return text[start:end], ", ".join(stated) or None


def strip_loading(text: str) -> str:
    """The reagent without its amount or qualifier: "Pd(OAc)2 (5 mol %)" and "HCl (aq.)" as Pd(OAc)2 and HCl."""
    return reagent_and_amount(text)[0]


def split_condition_text(text: str) -> List[str]:
    """Split a merged condition text block into individual chemical tokens.

    Handles merged ``<t>`` blocks where reagent names are separated by
    newlines and/or commas.  Filters out non-chemical tokens (temperature,
    time, "rt", "reflux", etc.).

    Returns a list of chemical name strings.
    """
    from ..resolve.reagent_db import get_reagent_db
    db = get_reagent_db()

    # Split on newlines first (scheme_polisher merges with \n)
    lines = text.split("\n")
    tokens: List[str] = []

    for line in lines:
        line = line.strip()
        if not line:
            continue

        line = strip_loading(line)

        # If the entire line (before comma-split) is a known reagent, keep it
        if db.entry_for_name(line):
            tokens.append(line)
            continue

        # Split on comma/semicolon, but protect names like "1,4-dioxane"
        # Strategy: try splitting, and if any resulting segment is a known
        # chemical, use the split; otherwise keep the line intact.
        parts = [strip_loading(part) for part in _separated(line)]
        if len(parts) == 1:
            # No delimiter found
            token = parts[0]
            if token and not _is_condition_token(token):
                tokens.append(token)
        else:
            # Multiple parts — filter each
            for part in parts:
                part = part.strip()
                if not part:
                    continue
                if _is_condition_token(part):
                    continue
                tokens.append(part)

    return tokens


def extract_conditions_from_text(text: str) -> List[str]:
    """Extract condition tokens (temperature, time, atmosphere) from text.

    Inverse of ``split_condition_text`` — returns ONLY the non-chemical
    tokens that represent reaction conditions.
    """
    conditions: List[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        for part in _separated(strip_loading(line)):
            part = part.strip()
            if part and _is_condition_token(part):
                conditions.append(part)
    return conditions


# ---------------------------------------------------------------------------
# Text label → SMILES resolution
# ---------------------------------------------------------------------------

def _resolve_text_label(text: str,
                        use_network: bool = False,
                        sent: Optional[List[str]] = None) -> Optional[str]:
    """Resolve a text label to canonical SMILES.

    Resolution chain (first success wins):
      1. reagent_db name → SMILES  (curated dictionary)
      2. condensed formula parser  (generative, offline)
      3. OPSIN                     (offline, IUPAC/systematic names)
      4. PubChem                   (online, only with *use_network*; the
                                    string is added to *sent*)

    An answer that contradicts the text ("CO" and cobalt) is dropped.
    Returns canonical SMILES or None.
    """
    from ..resolve.name_check import judge, substituent
    from ..resolve.reagent_db import get_reagent_db
    db = get_reagent_db()

    clean = strip_loading(text)
    if substituent(clean) and not db.lookup_name(clean, ("primary",)):
        return None  # "Boc" is a group, not a species

    # 1. Reagent DB name → SMILES
    entry = db.entry_for_name(clean)
    if entry:
        smi = entry.get("smiles")
        if smi:
            # May be a list of SMILES variants — take the first
            if isinstance(smi, list):
                smi = smi[0]
            # Try to canonicalize
            try:
                from rdkit import Chem
                mol = mol_from_smiles(smi)
                if mol:
                    return stereo_smiles(mol)
            except ImportError:
                pass
            return smi

    # 2. Condensed formula parser (generative, offline)
    try:
        from ..resolve.condensed_formula import resolve_condensed_formula
        smi = resolve_condensed_formula(clean)
        if smi and judge(clean, smi, "condensed").status != "reject":
            return smi
    except (ImportError, Exception):
        pass

    # 3. OPSIN (offline)
    try:
        from .reactant_heuristic import _opsin_name_to_smiles
        smi = _opsin_name_to_smiles(clean)
        if smi:
            return smi
    except (ImportError, Exception):
        pass

    # 4. PubChem (online)
    if use_network:
        try:
            from ..resolve.cas_resolver import resolve_name_to_smiles
            from ..resolve.network_policy import network_allowed
            if sent is not None and network_allowed():
                sent.append(clean)
            smi = resolve_name_to_smiles(clean)
            if smi and judge(clean, smi, "pubchem").status != "reject":
                return smi
        except (ImportError, Exception):
            pass

    return None


_WHOLE_BOND_ORDERS = {"1": 1, "2": 2, "3": 3}


def _extract_geometry(frag_elem) -> Optional[Dict[str, Any]]:
    """Extract original CDXML geometry from a <fragment> element.

    Returns a dict with atoms, bonds, and average bond length that can be
    stored in ``SpeciesDescriptor.original_geometry``.  Abbreviation groups
    (``NodeType="Fragment"``) and generic groups (``GenericNickname``, etc.)
    are flagged with their label text so downstream tools can re-abbreviate.

    Returns None for a structure this form cannot hold (charge, isotope,
    radical, wedge, dative, eta-n or aromatic bond): it is then redrawn from its
    SMILES, which keeps them.
    """
    if any(b.get("Order", "1") not in _WHOLE_BOND_ORDERS or b.get("Display")
           for b in frag_elem.findall("b")) or centre_bond_warning(frag_elem):
        return None
    if any(n.get("Charge", "0") != "0" or n.get("Isotope") or n.get("Radical")
           for n in frag_elem.findall("n")):
        return None

    from rdkit import Chem
    symbol_of = Chem.GetPeriodicTable().GetElementSymbol
    _GENERIC_NODETYPES = {"GenericNickname", "Nickname", "Unspecified"}

    atoms = []
    id_set = set()
    for n in frag_elem.findall("n"):
        nid_str = n.get("id")
        if nid_str is None:
            continue
        nid = int(nid_str)
        node_type = n.get("NodeType")
        if node_type == "ExternalConnectionPoint":
            continue

        p = n.get("p", "0 0").split()
        x, y = float(p[0]), float(p[1])
        elem = int(n.get("Element", "6"))
        sym = symbol_of(elem) if elem else "C"
        num_h_attr = n.get("NumHydrogens")

        atom_d: Dict[str, Any] = {"id": nid, "x": x, "y": y, "symbol": sym}
        if num_h_attr is not None:
            atom_d["num_hydrogens"] = int(num_h_attr)

        # Abbreviation groups (real superatom abbreviations)
        if node_type == "Fragment":
            # Get label text
            label = None
            for t in n.findall("t"):
                parts = []
                for s in t.findall("s"):
                    if s.text:
                        parts.append(s.text)
                if parts:
                    label = "".join(parts)
                    break
            atom_d["is_abbreviation"] = True
            atom_d["is_generic"] = False
            if label:
                atom_d["label"] = label
                # Look up the SMILES for this abbreviation
                try:
                    from ..resolve.superatom_table import lookup_smiles
                    lsmi = lookup_smiles(label)
                    if lsmi:
                        atom_d["label_smiles"] = lsmi
                except ImportError:
                    pass

        # Generic variable groups (R, X, Ar, R1, etc.)
        elif node_type in _GENERIC_NODETYPES:
            label = None
            # Try GenericNickname attribute first
            label = n.get("GenericNickname")
            if not label:
                for t in n.findall("t"):
                    parts = []
                    for s in t.findall("s"):
                        if s.text:
                            parts.append(s.text)
                    if parts:
                        label = "".join(parts)
                        break
            atom_d["is_abbreviation"] = False
            atom_d["is_generic"] = True
            atom_d["node_type"] = node_type
            if label:
                atom_d["label"] = label

        atoms.append(atom_d)
        id_set.add(nid)

    bonds = []
    bond_lengths = []
    atom_pos = {a["id"]: (a["x"], a["y"]) for a in atoms}
    for b in frag_elem.findall("b"):
        bi, ei = int(b.get("B", "0")), int(b.get("E", "0"))
        if bi not in id_set or ei not in id_set:
            continue
        order = _WHOLE_BOND_ORDERS[b.get("Order", "1")]
        bond_d: Dict[str, Any] = {"begin": bi, "end": ei, "order": order}
        dp = b.get("DoublePosition")
        if dp:
            bond_d["double_position"] = dp
        bonds.append(bond_d)
        # Compute bond length for average
        if bi in atom_pos and ei in atom_pos:
            dx = atom_pos[bi][0] - atom_pos[ei][0]
            dy = atom_pos[bi][1] - atom_pos[ei][1]
            bl = (dx * dx + dy * dy) ** 0.5
            if bl > 0:
                bond_lengths.append(bl)

    if not atoms:
        return None

    result: Dict[str, Any] = {"atoms": atoms, "bonds": bonds}
    if bond_lengths:
        result["bond_length"] = round(sum(bond_lengths) / len(bond_lengths), 2)
    return result


# ---------------------------------------------------------------------------
# CDXML extraction (fragments + text labels)
# ---------------------------------------------------------------------------

class MultiStepSchemeError(ValueError):
    """The file holds more than the one reaction this parser describes."""


_ARROW_WARNINGS = {
    "retrosynthetic": "The arrow is retrosynthetic: the structure at its tail is "
                      "given as the product and those at its head as reactants.",
    "reversible": "The arrow is an equilibrium arrow; reaction_smiles is written "
                  "in the direction tail to head.",
    "resonance": "The arrow joins resonance forms of one species, not a "
                 "reaction; reaction_smiles is left empty.",
    "failed": "The arrow is crossed out: the drawing says this reaction fails.",
}


def _extract_from_cdxml(cdxml_path: str,
                        use_network: bool = False,
                        sent: Optional[List[str]] = None,
                        ) -> Tuple[List[SpeciesDescriptor], List[str], List[str], Optional[str]]:
    """Extract species from a one-step CDXML scheme.

    Returns (species_list, warnings, conditions, arrow_style).  The sides
    and the objects at the arrow come from the scheme reader; this function
    only describes them as species.  Conditions are non-chemical tokens
    (temperatures, times, atmospheres) of the text at the arrow.
    """
    from ..cdxml_utils import (
        arrow_style, build_id_map, get_text_content, page_objects, parse_cdxml)
    from ..rdkit_utils import frag_to_mw, frag_to_smiles_resolved
    from .scheme_reader import (
        _chemical_names, _classify_text_species, _find_nearby_label,
        _find_steps, _resolve_arrow, leave_out_long_texts)

    page = parse_cdxml(cdxml_path).getroot().find(".//page")
    if page is None:
        return [], ["No <page> element found in CDXML"], [], None
    too_long = leave_out_long_texts(page)
    id_map = build_id_map(page)
    steps, _, _ = _find_steps(page, id_map)
    if not steps:
        return [], ["No reaction arrow found in CDXML"], [], None
    if len(steps) > 1:
        raise MultiStepSchemeError(
            f"this scheme has {len(steps)} reaction steps and parse_reaction describes one "
            "reaction; read it with parse_scheme, which lists every step")
    step = steps[0]
    arrow = _resolve_arrow(page, step.arrow_elem_id, id_map) if step.arrow_elem_id else None
    style = arrow_style(arrow) if arrow is not None else "solid"
    warnings = too_long + ([_ARROW_WARNINGS[style]] if style in _ARROW_WARNINGS else [])

    left, right = step.reactant_elem_ids, step.product_elem_ids
    if style == "retrosynthetic":
        left, right = right, left
    at_arrow = step.above_arrow_ids + step.below_arrow_ids
    roles = {eid: "candidate" for eid in left + at_arrow}  # classified later
    roles.update((eid, "product") for eid in right)
    positions = {eid: "below_arrow" for eid in step.below_arrow_ids}
    positions.update((eid, "above_arrow") for eid in step.above_arrow_ids)
    positions.update((eid, "reactant") for eid in left)
    positions.update((eid, None) for eid in right)

    species: List[SpeciesDescriptor] = []
    conditions: List[str] = []

    def add(**fields) -> None:
        species.append(SpeciesDescriptor(id=f"sp_{len(species)}", **fields))

    for eid, role in roles.items():
        el = id_map.get(eid)
        if el is not None and el.tag == "fragment":
            smi = frag_to_smiles_resolved(el)
            warnings.extend(filter(None, [centre_bond_warning(el)]))
            generic = any(unresolved_node_label(n) is not None for n in el.iter("n"))
            if generic:
                warnings.append(f"Fragment {eid} contains a generic group; its exact composition is unknown.")
            elif smi is None or "*" in smi:
                native = _try_chemscript_smiles(el, cdxml_path)
                if native and "*" not in native:
                    smi = native
            add(smiles=smi, role=role, source="fragment", source_id=eid, position=positions[eid],
                mw=0.0 if generic else frag_to_mw(el) or 0.0,
                label=_find_nearby_label(el, page, id_map),
                original_geometry=_extract_geometry(el))
        elif el is not None and el.tag == "t":
            text = get_text_content(el)
            if eid in at_arrow:
                conditions.extend(extract_conditions_from_text(text))
            if _classify_text_species(text) != "chemical":
                continue
            for name, amount in _chemical_names(text):
                equiv = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*eq", amount or "", re.IGNORECASE)
                add(smiles=_resolve_text_label(name, use_network=use_network, sent=sent),
                    name=name, role=role, source="text_label", source_id=eid, position=positions[eid],
                    csv_equiv=equiv.group(1) if equiv else None)

    apart = sum(1 for el in page_objects(page)
                if el.tag == "fragment" and el.get("id", "") not in roles)
    if apart:
        warnings.append(f"{apart} structure(s) on the page belong to neither side of the arrow and are not listed.")
    _log(f"  CDXML: {len(species)} species, arrow {style}")
    return species, warnings, conditions, style


def _get_shared_chemscript_bridge():
    """Return the process-level shared ChemScriptBridge singleton."""
    from ..rdkit_utils import _get_shared_chemscript_bridge as _get_bridge
    return _get_bridge()


def _try_chemscript_smiles(frag_elem: ET.Element,
                           cdxml_path: str) -> Optional[str]:
    """Try to extract SMILES from a fragment via ChemScript.

    Wraps the fragment in a minimal CDXML, writes to temp file,
    and calls ChemScript to export SMILES.
    """
    try:
        from ..constants import CDXML_MINIMAL_HEADER, CDXML_FOOTER
    except ImportError:
        return None

    import tempfile

    # Build minimal CDXML containing just this fragment
    frag_xml = ET.tostring(frag_elem, encoding="unicode")
    cdxml_str = f"{CDXML_MINIMAL_HEADER}<page>{frag_xml}</page>{CDXML_FOOTER}"

    try:
        with tempfile.NamedTemporaryFile(suffix=".cdxml", delete=False,
                                         mode="w", encoding="utf-8") as f:
            f.write(cdxml_str)
            tmp_path = f.name
        try:
            cs = _get_shared_chemscript_bridge()
            smi = cs.write_data(tmp_path, "smiles")
            return smi.strip() if smi else None
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    except Exception:
        return None


# ---------------------------------------------------------------------------
# RXN file extraction
# ---------------------------------------------------------------------------

def _extract_from_rxn(rxn_path: str) -> Tuple[List[SpeciesDescriptor], List[str]]:
    """Extract species from an RXN file.

    Tier 1: ChemScript ``load_reaction()`` → SMILES for each component.
    Tier 2: RDKit ``ReactionFromRxnFile()`` → MOL templates → SMILES.

    .. warning::
        Neither tier handles V2000 S-group superatom abbreviations
        (``M  STY ... SUP`` / ``M  SMT ... label``).  Findmolecule RXN
        exports commonly use these for groups like COOH, COOtBu, etc.
        The placeholder atom is read as bare C, producing an incorrect
        SMILES.  **Best practice:** parse CDX (via ChemDraw COM) + CSV
        together; RXN is a supplementary source only.

    Returns (species_list, warnings).
    """
    species = []
    warnings = []

    # Tier 1: ChemScript
    try:
        cs = _get_shared_chemscript_bridge()
        result = cs.load_reaction(rxn_path)
        if result and result.get("ok"):
            sp_idx = 0
            for rct in result.get("reactants", []):
                sp = SpeciesDescriptor(
                    id=f"sp_{sp_idx}",
                    smiles=rct.get("smiles"),
                    name=rct.get("name", ""),
                    role="candidate",
                    position="reactant",
                    source="rxn",
                    formula=rct.get("formula"),
                )
                species.append(sp)
                sp_idx += 1
            for prod in result.get("products", []):
                sp = SpeciesDescriptor(
                    id=f"sp_{sp_idx}",
                    smiles=prod.get("smiles"),
                    name=prod.get("name", ""),
                    role="product",
                    source="rxn",
                    formula=prod.get("formula"),
                )
                species.append(sp)
                sp_idx += 1
            _log(f"  RXN via ChemScript: {len(species)} species")
            return species, warnings
    except Exception as e:
        _log(f"  ChemScript RXN load failed: {e}")

    # Tier 2: RDKit
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem

        rxn = AllChem.ReactionFromRxnFile(rxn_path)
        if rxn is None:
            warnings.append(f"RDKit could not parse RXN file: {rxn_path}")
            return [], warnings

        sp_idx = 0
        for i in range(rxn.GetNumReactantTemplates()):
            mol = rxn.GetReactantTemplate(i)
            if mol is None or mol.GetNumAtoms() == 0:
                continue
            try:
                Chem.SanitizeMol(mol)
            except Exception:
                pass
            smi = stereo_smiles(mol) if mol else None
            sp = SpeciesDescriptor(
                id=f"sp_{sp_idx}",
                smiles=smi,
                role="candidate",
                position="reactant",
                source="rxn",
            )
            species.append(sp)
            sp_idx += 1

        for i in range(rxn.GetNumProductTemplates()):
            mol = rxn.GetProductTemplate(i)
            if mol is None or mol.GetNumAtoms() == 0:
                continue
            try:
                Chem.SanitizeMol(mol)
            except Exception:
                pass
            smi = stereo_smiles(mol) if mol else None
            sp = SpeciesDescriptor(
                id=f"sp_{sp_idx}",
                smiles=smi,
                role="product",
                source="rxn",
            )
            species.append(sp)
            sp_idx += 1

        _log(f"  RXN via RDKit: {len(species)} species")
    except ImportError:
        warnings.append("Neither ChemScript nor RDKit available for RXN parsing")
    except Exception as e:
        warnings.append(f"RXN parsing failed: {e}")

    return species, warnings


# ---------------------------------------------------------------------------
# CSV matching
# ---------------------------------------------------------------------------

def _match_csv_data(species: List[SpeciesDescriptor],
                    csv_path: str) -> Tuple[List[SpeciesDescriptor], List[str], Any]:
    """Match CSV reagent data to species by MW or name.

    Supplements species with CSV metadata (equiv, mass, name, substrate flag).
    Species not matched to any structural source are added as csv_only.

    Returns (updated_species, warnings, exp_data).
    """
    warnings = []

    try:
        from .eln_csv_parser import parse_eln_csv
    except ImportError:
        warnings.append("eln_csv_parser not available for CSV parsing")
        return species, warnings, None

    exp_data = parse_eln_csv(csv_path)
    if exp_data is None:
        warnings.append(f"Could not parse CSV: {csv_path}")
        return species, warnings, None

    from ..resolve.reagent_db import get_reagent_db
    db = get_reagent_db()

    # Build match tracking
    matched_species = set()     # species indices already matched
    matched_csv = set()         # CSV reagent indices already matched

    # --- Pass 1: Name match ---
    for ci, rgt in enumerate(exp_data.reactants):
        if ci in matched_csv:
            continue
        csv_name_lower = rgt.name.strip().lower()
        csv_display = db.resolve_display(rgt.name)

        for si, sp in enumerate(species):
            if si in matched_species:
                continue
            if sp.role == "product":
                continue

            # Compare against text label name
            sp_name_lower = (sp.name or "").strip().lower()
            sp_display_lower = db.resolve_display(sp.name or "").lower()

            if (sp_name_lower and (sp_name_lower == csv_name_lower
                                   or sp_display_lower == csv_display.lower())):
                _apply_csv_match(sp, rgt)
                matched_species.add(si)
                matched_csv.add(ci)
                _log(f"  CSV name match: '{rgt.name}' → sp_{si}")
                break

    # --- Pass 2: MW match (species with known MW) ---
    for ci, rgt in enumerate(exp_data.reactants):
        if ci in matched_csv:
            continue
        if rgt.mw <= 0:
            continue

        best_si = None
        best_delta = MW_MATCH_TOLERANCE

        for si, sp in enumerate(species):
            if si in matched_species:
                continue
            if sp.role == "product":
                continue
            if sp.mw <= 0:
                continue

            delta = abs(sp.mw - rgt.mw)
            if delta < best_delta:
                best_delta = delta
                best_si = si

        if best_si is not None:
            _apply_csv_match(species[best_si], rgt)
            matched_species.add(best_si)
            matched_csv.add(ci)
            _log(f"  CSV MW match: '{rgt.name}' (MW={rgt.mw:.1f}) "
                 f"→ sp_{best_si} (MW={species[best_si].mw:.1f})")

    # --- Pass 3: MW match via SMILES from reagent_db ---
    try:
        from rdkit import Chem
        from rdkit.Chem import Descriptors
        has_rdkit = True
    except ImportError:
        has_rdkit = False

    if has_rdkit:
        for ci, rgt in enumerate(exp_data.reactants):
            if ci in matched_csv:
                continue
            if rgt.mw <= 0:
                continue

            for si, sp in enumerate(species):
                if si in matched_species:
                    continue
                if sp.role == "product":
                    continue
                if sp.smiles or sp.mw > 0:
                    continue  # already has structural data

                # Try to get SMILES from reagent_db for this text label
                sp_name = (sp.name or "").strip()
                if not sp_name:
                    continue
                entry = db.entry_for_name(sp_name)
                if not entry:
                    continue
                smi = entry.get("smiles")
                if not smi:
                    continue
                if isinstance(smi, list):
                    smi = smi[0]

                mol = mol_from_smiles(smi)
                if mol is None:
                    continue
                text_mw = Descriptors.MolWt(mol)
                delta = abs(text_mw - rgt.mw)
                if delta < MW_MATCH_TOLERANCE:
                    sp.smiles = stereo_smiles(mol)
                    sp.mw = text_mw
                    _apply_csv_match(sp, rgt)
                    matched_species.add(si)
                    matched_csv.add(ci)
                    _log(f"  CSV MW→DB match: '{rgt.name}' → sp_{si} "
                         f"via DB SMILES '{sp_name}'")
                    break

    # --- Add unmatched CSV reagents as csv_only species ---
    sp_idx = max((int(sp.id.split("_")[1]) for sp in species), default=-1) + 1
    for ci, rgt in enumerate(exp_data.reactants):
        if ci in matched_csv:
            continue
        sp = SpeciesDescriptor(
            id=f"sp_{sp_idx}",
            name=rgt.name,
            role="candidate",
            source="csv_only",
            mw=rgt.mw,
            csv_name=rgt.name,
            csv_equiv=rgt.equiv,
            csv_mass=rgt.mass,
        )
        # Try to resolve SMILES from name
        smi = _resolve_text_label(rgt.name, use_network=False)
        if smi:
            sp.smiles = smi
        if rgt.is_substrate:
            sp.is_sm = True
        species.append(sp)
        sp_idx += 1
        _log(f"  CSV-only species: '{rgt.name}' (MW={rgt.mw:.1f})")

    # --- Match product to CSV ---
    if exp_data.product and exp_data.product.mw > 0:
        for sp in species:
            if sp.role != "product":
                continue
            if sp.mw > 0:
                delta = abs(sp.mw - exp_data.product.mw)
                if delta < MW_MATCH_TOLERANCE:
                    sp.csv_name = exp_data.product.name
                    sp.is_dp = True
                    _log(f"  Product CSV match: '{exp_data.product.name}'")
                    break

    return species, warnings, exp_data


def _apply_csv_match(sp: SpeciesDescriptor, rgt) -> None:
    """Apply CSV reagent data to a species descriptor."""
    sp.csv_name = rgt.name
    sp.csv_equiv = rgt.equiv
    sp.csv_mass = rgt.mass
    if hasattr(rgt, "volume") and rgt.volume:
        sp.csv_volume = rgt.volume
    if hasattr(rgt, "supplier") and rgt.supplier:
        sp.csv_supplier = rgt.supplier
    if hasattr(rgt, "is_substrate") and rgt.is_substrate:
        sp.is_sm = True  # Mark from CSV substrate flag
        sp.is_substrate = True


# ---------------------------------------------------------------------------
# Species classification
# ---------------------------------------------------------------------------

def _classify_species(species: List[SpeciesDescriptor],
                      use_rxnmapper: bool = True,
                      use_rxn_insight: bool = True,
                      ) -> Optional[float]:
    """Classify non-product species using the tiered pipeline.

    Returns Schneider FP score (if classification ran), or None.
    use_rxnmapper is deprecated and ignored (kept for API compat).
    """
    from .reactant_heuristic import (
        ReagentInfo, classify_reagents, role_lookup,
    )

    # Find product SMILES (needed for classification)
    products = [sp.smiles for sp in species if sp.role == "product" and sp.smiles]
    product_smiles = products[0] if products else None

    if not product_smiles:
        _log("  WARNING: No product SMILES found, cannot classify reagents")
        return None

    # Build ReagentInfo list for the classification pipeline
    reagents = []
    sp_to_ri = {}  # map species index → ReagentInfo index
    for i, sp in enumerate(species):
        if sp.role == "product":
            continue
        if sp.role == "candidate":
            ri = ReagentInfo(
                source_id=sp.source_id or sp.id,
                source_type=sp.source,
                name=sp.name or None,
                smiles=sp.smiles,
                position=sp.position or "",
                classification="",
                classification_method="",
            )
            sp_to_ri[i] = len(reagents)
            reagents.append(ri)

    if not reagents:
        return None

    # Run 2-tier classification (Schneider FP → DB enrichment)
    classify_reagents(reagents, products)

    # Apply results back to species
    schneider_score = None
    for sp_i, ri_i in sp_to_ri.items():
        ri = reagents[ri_i]
        sp = species[sp_i]
        sp.role = ri.classification or "unclassified"
        sp.classification_method = ri.classification_method
        sp.role_detail = ri.role
        if ri.schneider_score is not None and schneider_score is None:
            schneider_score = ri.schneider_score

    # --- Optional RXN Insight enrichment ---
    rxn_class = None
    rxn_name = None
    if use_rxn_insight:
        rxn_class, rxn_name = _try_rxn_insight(species, product_smiles)

    return schneider_score


def _try_rxn_insight(species: List[SpeciesDescriptor],
                     product_smiles: str,
                     ) -> Tuple[Optional[str], Optional[str]]:
    """Try RXN Insight enrichment for reaction class and per-species roles.

    Returns (reaction_class, reaction_name) or (None, None).
    """
    try:
        from experiments.role_classification.rxn_role_classifier import (
            classify_roles_enriched,
        )
    except ImportError:
        return None, None

    # Build full reaction SMILES: all reactant/reagent SMILES >> product
    lhs_parts = []
    for sp in species:
        if sp.role != "product" and sp.smiles:
            lhs_parts.append(sp.smiles)
    if not lhs_parts:
        return None, None

    rxn_smi = ".".join(lhs_parts) + ">>" + product_smiles

    try:
        result = classify_roles_enriched(rxn_smi)
    except Exception as e:
        _log(f"  RXN Insight failed: {e}")
        return None, None

    if not result:
        return None, None

    rxn_class = result.get("reaction_class")
    rxn_name = result.get("reaction_name")

    # Map per-component roles back to species
    try:
        from rdkit import Chem
        def _canon(smi):
            mol = mol_from_smiles(smi)
            return stereo_smiles(mol) if mol else smi
    except ImportError:
        def _canon(smi):
            return smi

    comp_map = {}
    for comp in result.get("components", []):
        canon = _canon(comp.get("smiles", ""))
        comp_map[canon] = comp.get("role")

    for sp in species:
        if sp.smiles and sp.role != "product":
            canon = _canon(sp.smiles)
            insight_role = comp_map.get(canon)
            if insight_role:
                sp.rxn_insight_role = insight_role

    _log(f"  RXN Insight: class={rxn_class}, name={rxn_name}")
    return rxn_class, rxn_name


# ---------------------------------------------------------------------------
# SM / DP identification and display names
# ---------------------------------------------------------------------------

def _identify_sm_dp(species: List[SpeciesDescriptor]) -> None:
    """Identify SM and DP, then apply display name precedence rules."""

    # --- DP: single product or largest product ---
    products = [sp for sp in species if sp.role == "product"]
    if len(products) == 1:
        products[0].is_dp = True
    elif len(products) > 1:
        # If one already matched CSV product, it stays DP
        dp_found = any(sp.is_dp for sp in products)
        if not dp_found:
            # Pick largest by MW
            best = max(products, key=lambda sp: sp.mw)
            best.is_dp = True

    # --- SM: CSV substrate flag → most contributing → largest ---
    # Priority 0: Check if CSV already marked a substrate
    csv_substrates = [sp for sp in species
                      if sp.is_sm and sp.role != "product"]
    if csv_substrates:
        # Pick largest MW among CSV substrates (handles multi-substrate)
        sm = max(csv_substrates, key=lambda sp: sp.mw)
        # Clear other substrate flags — only keep the primary SM
        for sp in csv_substrates:
            if sp is not sm:
                sp.is_sm = False
    else:
        # Priority 1: Largest atom_contributing non-solvent by MW
        atom_contributing = [sp for sp in species
                             if sp.role == "atom_contributing"
                             and not sp.is_solvent]
        atom_contributing = [sp for sp in atom_contributing if sp.mw > 50] or atom_contributing
        if atom_contributing:
            sm = max(atom_contributing, key=lambda sp: sp.mw)
            sm.is_sm = True
        else:
            # Priority 2: Largest non-product, non-solvent species by MW
            # Exclude counterions (MW < 50: HCl=36, HBr=81 — use 50 cutoff)
            fallback = [sp for sp in species
                        if sp.role != "product"
                        and not sp.is_solvent
                        and sp.mw > 50]
            if fallback:
                sm = max(fallback, key=lambda sp: sp.mw)
                sm.is_sm = True


def _apply_display_names(species: List[SpeciesDescriptor]) -> None:
    """Apply display name precedence rules to all species."""
    from ..resolve.reagent_db import get_reagent_db
    db = get_reagent_db()

    for sp in species:
        # SM / DP are identified by is_sm / is_dp flags — their display names
        # follow the same precedence as other species (no special "SM"/"DP"
        # override; compound labels are a layout-layer decision).

        # 1. Curated display name from SMILES; the unreviewed table would
        #    call benzaldehyde "Bz"
        if sp.smiles:
            entry = db.entry_for_smiles(sp.smiles)
            if entry:
                sp.name = entry["display"]
                continue

        # 3. Reagent DB display name from name
        if sp.name:
            display = db.resolve_display(sp.name)
            if display and display.lower() != sp.name.lower():
                sp.name = display
                continue
            # Keep existing name if resolve_display just returns input
            if display:
                sp.name = display
                continue

        # 3b. Reagent DB display name from csv_name (abbreviation > full name)
        if sp.csv_name:
            display = db.display_for_name(sp.csv_name)
            if display:
                sp.name = display
                continue

        # 4. CSV name
        if sp.csv_name:
            sp.name = sp.csv_name
            continue

        # 5. Molecular formula
        if sp.formula:
            sp.name = sp.formula
            continue

        # 6. SMILES as last resort
        if sp.smiles:
            sp.name = sp.smiles




def _detect_solvents(species: List[SpeciesDescriptor],
                     exp_data: Optional[Any] = None) -> None:
    """Mark solvent species from CSV SOLVENT section and reagent_db role."""
    from ..resolve.reagent_db import get_reagent_db
    db = get_reagent_db()

    # From reagent_db role_detail
    for sp in species:
        if sp.role_detail == "solvent":
            sp.is_solvent = True

    if exp_data is None:
        return

    # From CSV SOLVENT section — match by name to existing species
    csv_solvents = getattr(exp_data, "solvents", [])
    matched_solvent_names = set()

    for solv in csv_solvents:
        solv_name = solv.name.strip()
        if not solv_name:
            continue
        solv_lower = solv_name.lower()
        solv_display = db.resolve_display(solv_name).lower()

        for sp in species:
            sp_name_lower = (sp.name or "").strip().lower()
            sp_csv_lower = (sp.csv_name or "").strip().lower()
            sp_display_lower = db.resolve_display(sp.name or "").lower()
            sp_display_text_lower = (sp.display_text or "").strip().lower()
            candidates = {sp_name_lower, sp_csv_lower, sp_display_lower,
                          sp_display_text_lower} - {""}
            if candidates & {solv_lower, solv_display}:
                sp.is_solvent = True
                matched_solvent_names.add(solv_lower)
                break

    # Add unmatched solvents as csv_only species
    sp_idx = max((int(sp.id.split("_")[1]) for sp in species), default=-1) + 1
    for solv in csv_solvents:
        solv_name = solv.name.strip()
        if not solv_name or solv_name.lower() in matched_solvent_names:
            continue
        # Check if this is a known reagent
        smi = None
        entry = db.entry_for_name(solv_name)
        if entry:
            smi_val = entry.get("smiles")
            if isinstance(smi_val, list):
                smi_val = smi_val[0] if smi_val else None
            smi = smi_val
        sp = SpeciesDescriptor(
            id=f"sp_{sp_idx}",
            name=solv_name,
            role="non_contributing",
            role_detail="solvent",
            source="csv_only",
            smiles=smi,
            is_solvent=True,
        )
        species.append(sp)
        sp_idx += 1
        matched_solvent_names.add(solv_lower)  # prevent duplicate csv_only entries
        _log(f"  CSV solvent added: '{solv_name}'")


def _format_equiv(equiv_str: str) -> str:
    """Format equivalents for display: '2.0' → '2', '0.05' → '0.05'."""
    if not equiv_str:
        return ""
    try:
        val = float(equiv_str)
        if val == int(val):
            return str(int(val))
        return equiv_str.strip()
    except (ValueError, TypeError):
        return equiv_str.strip()


def _build_display_texts(species: List[SpeciesDescriptor]) -> None:
    """Build display_text for each species (name + equiv annotation).

    display_text is what would appear on a rendered scheme:
      - Reagents with equiv > 1: "Cs2CO3 (2 eq.)"
      - Solvents: just the name (no equiv)
      - SM/DP substrates: just the name (equiv=1 suppressed)
    """
    for sp in species:
        base = sp.name or ""
        if not base:
            sp.display_text = None
            continue

        # Substrates and products: just the name
        if sp.is_substrate or sp.is_sm or sp.is_dp:
            sp.display_text = base
        elif sp.is_solvent:
            sp.display_text = base
        elif sp.csv_equiv:
            # Non-substrate species with equiv → "Name (X eq.)"
            equiv_str = _format_equiv(sp.csv_equiv)
            if equiv_str and equiv_str != "1":
                sp.display_text = f"{base} ({equiv_str} eq.)"
            else:
                sp.display_text = base
        else:
            sp.display_text = base


def _populate_eln_data(desc: "ReactionDescriptor",
                       exp_data: Optional[Any]) -> None:
    """Populate desc.eln_data from parsed CSV ExperimentData."""
    if exp_data is None:
        return

    eln = {}

    # SM mass from substrate species
    sm = desc.get_sm()
    if sm and sm.csv_mass:
        eln["sm_mass"] = sm.csv_mass.strip()

    # Product yield data
    product = getattr(exp_data, "product", None)
    if product:
        if hasattr(product, "obtained_mass") and product.obtained_mass:
            eln["product_obtained"] = product.obtained_mass.strip()
        if hasattr(product, "yield_pct") and product.yield_pct:
            eln["product_yield"] = product.yield_pct.strip()

    # Procedure text (HTML + plain text)
    procedure = getattr(exp_data, "procedure_html", "")
    if procedure:
        eln["procedure_text"] = procedure
    procedure_plain = getattr(exp_data, "procedure_text", "")
    if procedure_plain:
        eln["procedure_plain"] = procedure_plain

    # Experiment metadata
    reaction_type = getattr(exp_data, "reaction_type", "")
    if reaction_type:
        eln["reaction_type"] = reaction_type
    start_date = getattr(exp_data, "start_date", "")
    if start_date:
        eln["start_date"] = start_date
    labbook = getattr(exp_data, "labbook_name", "")
    if labbook:
        eln["labbook_name"] = labbook

    # Solvents list (names only, backward compat)
    solvents = getattr(exp_data, "solvents", [])
    if solvents:
        eln["solvents"] = [s.name.strip() for s in solvents if s.name.strip()]
        # Full solvent details with volume/concentration
        eln["solvent_details"] = [
            {
                "name": s.name.strip(),
                "volume": getattr(s, "volume", "").strip(),
                "concentration": getattr(s, "concentration", "").strip(),
            }
            for s in solvents if s.name.strip()
        ]

    if eln:
        desc.eln_data = eln


# ---------------------------------------------------------------------------
# Mass computation
# ---------------------------------------------------------------------------

def _compute_all_masses(species: List[SpeciesDescriptor]) -> None:
    """Compute exact masses, neutral masses, MW, formula, and adducts."""
    try:
        from rdkit import Chem
        from rdkit.Chem import Descriptors, rdMolDescriptors
        has_rdkit = True
    except ImportError:
        has_rdkit = False

    for sp in species:
        if not sp.smiles or not has_rdkit:
            continue

        mol = mol_from_smiles(sp.smiles)
        if mol is None:
            continue

        if has_generic_atoms(mol):
            continue
        # Full mass (including counterions)
        sp.exact_mass_full = Descriptors.ExactMolWt(mol)

        # Average MW (for CSV matching)
        if sp.mw <= 0:
            sp.mw = Descriptors.MolWt(mol)

        # Formula
        if not sp.formula:
            sp.formula = rdMolDescriptors.CalcMolFormula(mol)

        # Salt splitting: neutral = largest fragment
        frags = Chem.GetMolFrags(mol, asMols=True)
        if len(frags) > 1:
            neutral_mol = max(frags, key=lambda m: m.GetNumHeavyAtoms())
            sp.exact_mass = Descriptors.ExactMolWt(neutral_mol)
            sp.smiles_neutral = stereo_smiles(neutral_mol)
        else:
            sp.exact_mass = sp.exact_mass_full
            sp.smiles_neutral = sp.smiles

        # Adducts from neutral mass (for LCMS matching)
        # [M+H]+, [M-H]-, [M+Na]+, [M+formate]-
        sp.adducts = {
            "[M+H]+": sp.exact_mass + 1.00728,
            "[M-H]-": sp.exact_mass - 1.00728,
            "[M+Na]+": sp.exact_mass + 22.98922,
            "[M+formate]-": sp.exact_mass + 44.99820,
        }


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

def _deduplicate_species(species: List[SpeciesDescriptor]) -> List[SpeciesDescriptor]:
    """Remove duplicate species by canonical SMILES.

    When duplicates exist, prefer the one with the most metadata
    (CSV match, fragment source, etc.).  SMILES are canonicalized via
    RDKit before comparison so that different representations of the
    same molecule (kekulized vs aromatic, different atom ordering) are
    recognized as duplicates.

    Species with no SMILES are merged into a SMILES-bearing entry by MW,
    but only when MW values are unambiguous (no two remaining species
    share the same MW within tolerance).
    """
    if not species:
        return species

    # --- Build canonicalizer ---
    try:
        from rdkit import Chem

        def _canon(smi: str) -> str:
            mol = mol_from_smiles(smi)
            return stereo_smiles(mol) if mol else smi
    except ImportError:
        def _canon(smi: str) -> str:
            return smi

    _ROLE_PRIO = {"product": 0, "atom_contributing": 1,
                  "non_contributing": 2, "candidate": 3,
                  "unclassified": 4}

    seen: Dict[str, int] = {}  # canonical SMILES → index in result
    result = []

    for sp in species:
        if not sp.smiles:
            result.append(sp)
            continue

        key = _canon(sp.smiles)
        # Also update the stored SMILES to canonical form
        sp.smiles = key

        if key in seen:
            _merge_into(result[seen[key]], sp, _ROLE_PRIO)
        else:
            seen[key] = len(result)
            result.append(sp)

    # --- MW-based merge for no-SMILES entries ---
    # Only when MW values are unambiguous: if two SMILES-bearing entries
    # have the same MW (within tolerance), skip MW-based merging entirely
    # to avoid wrong matches.
    try:
        from rdkit.Chem import Descriptors as _Desc
        from rdkit import Chem as _Chem
        _has_rdkit = True
    except ImportError:
        _has_rdkit = False

    merged_indices: set = set()
    if _has_rdkit:
        # Compute MW for all SMILES-bearing entries
        smiles_mws: List[Tuple[int, float]] = []  # (index, mw)
        for i, sp in enumerate(result):
            if not sp.smiles:
                continue
            mol = mol_from_smiles(sp.smiles)
            if mol is not None:
                smiles_mws.append((i, _Desc.MolWt(mol)))

        # Check for ambiguous MWs (two entries within tolerance)
        mw_ambiguous = False
        for a_idx in range(len(smiles_mws)):
            for b_idx in range(a_idx + 1, len(smiles_mws)):
                if abs(smiles_mws[a_idx][1] - smiles_mws[b_idx][1]) < MW_MATCH_TOLERANCE:
                    mw_ambiguous = True
                    break
            if mw_ambiguous:
                break

        if not mw_ambiguous:
            for i, sp in enumerate(result):
                if sp.smiles:
                    continue
                sp_mw = sp.mw
                if not sp_mw:
                    continue
                best_delta = MW_MATCH_TOLERANCE
                best_idx = -1
                for j, mw_val in smiles_mws:
                    if j in merged_indices:
                        continue
                    delta = abs(mw_val - sp_mw)
                    if delta < best_delta:
                        best_delta = delta
                        best_idx = j
                if best_idx >= 0:
                    _merge_into(result[best_idx], sp, _ROLE_PRIO)
                    merged_indices.add(i)
                    _log(f"  Dedup MW-merge: {sp.name or sp.csv_name} → "
                         f"{result[best_idx].name or result[best_idx].csv_name} "
                         f"(delta={best_delta:.1f} Da)")
        elif any(not sp.smiles and sp.mw for sp in result):
            _log("  Dedup: skipping MW-merge (ambiguous MW among species)")

    if merged_indices:
        result = [sp for i, sp in enumerate(result) if i not in merged_indices]

    # Re-index
    for i, sp in enumerate(result):
        sp.id = f"sp_{i}"

    return result


def _merge_into(existing: "SpeciesDescriptor", incoming: "SpeciesDescriptor",
                role_prio: Dict[str, int]) -> None:
    """Merge *incoming* metadata into *existing*, mutating existing in place."""
    if not existing.csv_name and incoming.csv_name:
        existing.csv_name = incoming.csv_name
        existing.csv_equiv = incoming.csv_equiv
        existing.csv_mass = incoming.csv_mass
    if not existing.name and incoming.name:
        existing.name = incoming.name
    if incoming.is_sm:
        existing.is_sm = True
    if incoming.is_dp:
        existing.is_dp = True
    if incoming.is_substrate and not existing.is_substrate:
        existing.is_substrate = True
    if incoming.is_solvent and not existing.is_solvent:
        existing.is_solvent = True
    # Prefer non-empty role_detail
    if not existing.role_detail and incoming.role_detail:
        existing.role_detail = incoming.role_detail
    # Prefer source with more info: fragment > rxn > text_label > csv_only
    _SRC_PRIO = {"fragment": 0, "rxn": 1, "text_label": 2, "csv_only": 3}
    if _SRC_PRIO.get(incoming.source, 9) < _SRC_PRIO.get(existing.source, 9):
        existing.source = incoming.source
    if incoming.position == "reactant" or not existing.position:
        existing.position = incoming.position
    # Keep higher role (product > atom_contributing > non_contributing)
    if role_prio.get(incoming.role, 5) < role_prio.get(existing.role, 5):
        existing.role = incoming.role
    # Prefer SMILES from the incoming entry if existing has none
    if not existing.smiles and incoming.smiles:
        existing.smiles = incoming.smiles
    # Merge MW
    if not existing.mw and incoming.mw:
        existing.mw = incoming.mw


# ---------------------------------------------------------------------------
# Build reaction SMILES
# ---------------------------------------------------------------------------

def _build_reaction_smiles(species: List[SpeciesDescriptor]) -> Optional[str]:
    """Build full reaction SMILES from species list."""
    lhs_parts = []
    rhs_parts = []

    for sp in species:
        if not sp.smiles:
            continue
        if sp.role == "product":
            rhs_parts.append(sp.smiles)
        else:
            lhs_parts.append(sp.smiles)

    if not rhs_parts or not lhs_parts:
        return None

    if any(" |" in part for part in lhs_parts + rhs_parts):
        # A reaction has one shared atom index space and one CX extension after the products.
        from rdkit import Chem
        from rdkit.Chem import rdChemReactions

        reaction = rdChemReactions.ChemicalReaction()
        for parts, add in ((lhs_parts, reaction.AddReactantTemplate),
                           (rhs_parts, reaction.AddProductTemplate)):
            for part in parts:
                molecule = mol_from_smiles(part)
                if molecule is None:
                    return None
                add(molecule)
        flags = (STEREO_CX_FIELDS | Chem.CXSmilesFields.CX_ATOM_LABELS
                 | Chem.CXSmilesFields.CX_COORDINATE_BONDS)
        return rdChemReactions.ReactionToCXSmiles(reaction, Chem.SmilesWriteParams(), flags)

    return ".".join(lhs_parts) + ">>" + ".".join(rhs_parts)


# ---------------------------------------------------------------------------
# Main public API
# ---------------------------------------------------------------------------

def parse_reaction(
    cdxml: Optional[str] = None,
    cdx: Optional[str] = None,
    csv: Optional[str] = None,
    rxn: Optional[str] = None,
    input_dir: Optional[str] = None,
    experiment: Optional[str] = None,
    use_rxnmapper: bool = False,
    use_rxn_insight: bool = True,
    use_network: bool = False,
    verbose: bool = False,
) -> ReactionDescriptor:
    """Parse reaction from ELN files and return a ReactionDescriptor.

    Accepts any combination of input files.  Each contributes different
    information (see plan).

    Args:
        cdxml: Path to CDXML file (polished or raw)
        cdx: Path to CDX file (converted to CDXML internally)
        csv: Path to Findmolecule ELN CSV
        rxn: Path to RXN file
        input_dir: Directory to auto-discover files from
        experiment: Experiment name (with input_dir)
        use_rxnmapper: Deprecated, ignored. Classification uses Schneider FP.
        use_rxn_insight: Enable RXN Insight enrichment
        use_network: Send text labels no local source resolves to PubChem.
            Off by default; the strings sent are listed in
            ``metadata["pubchem_lookups"]``.
        verbose: Print diagnostic messages to stderr

    Returns:
        ReactionDescriptor with all species and metadata.

    Raises:
        MultiStepSchemeError: the CDXML has more than one reaction arrow.
    """
    global _verbose
    _verbose = verbose

    # --- Step 0: Auto-discover files if input_dir given ---
    if input_dir and experiment:
        try:
            from ..analysis.deterministic.discover_experiment_files import discover_experiment_files
            disc = discover_experiment_files(input_dir, experiment)
            if not cdxml and disc.cdx_files:
                cdx = cdx or disc.cdx_files[0]
            if not csv and disc.csv_files:
                csv = csv or disc.csv_files[0]
            if not rxn and disc.rxn_files:
                rxn = rxn or disc.rxn_files[0]
        except Exception as e:
            _log(f"  File discovery failed: {e}")

    # --- Step 0b: CDX → CDXML conversion ---
    if cdx and not cdxml:
        cdxml = _convert_cdx_to_cdxml(cdx)

    desc = ReactionDescriptor(
        experiment=experiment or _stem(cdxml or cdx or rxn or csv or "unknown"),
        input_files={
            "cdxml": cdxml,
            "csv": csv,
            "rxn": rxn,
            "cdx": cdx,
        },
    )

    # Metadata
    desc.metadata["parser_version"] = "1.3"
    desc.metadata["timestamp"] = datetime.datetime.now().isoformat(
        timespec="seconds")
    desc.metadata["rdkit_available"] = _check_rdkit()
    desc.metadata["chemscript_available"] = _check_chemscript()

    # --- Step 1: Extract species from structural source ---
    species: List[SpeciesDescriptor] = []
    warnings: List[str] = []
    cdxml_conditions: List[str] = []
    style: Optional[str] = None
    sent: List[str] = []

    if cdxml:
        _log(f"Extracting from CDXML: {os.path.basename(cdxml)}")
        sp, w, conds, style = _extract_from_cdxml(
            cdxml, use_network=use_network, sent=sent)
        species.extend(sp)
        warnings.extend(w)
        cdxml_conditions.extend(conds)
    elif rxn:
        _log(f"Extracting from RXN: {os.path.basename(rxn)}")
        sp, w = _extract_from_rxn(rxn)
        species.extend(sp)
        warnings.extend(w)

    # --- Step 2: Match CSV data (also returns exp_data for ELN enrichment) ---
    exp_data = None
    if csv:
        _log(f"Matching CSV: {os.path.basename(csv)}")
        species, w, exp_data = _match_csv_data(species, csv)
        warnings.extend(w)

    # --- Step 3: Deduplicate ---
    species = _deduplicate_species(species)

    # --- Step 4: Compute masses (needed before classification MW checks) ---
    _compute_all_masses(species)

    # --- Step 5: Classify roles ---
    _log("Classifying species roles...")
    confidence = _classify_species(
        species,
        use_rxnmapper=use_rxnmapper,
        use_rxn_insight=use_rxn_insight,
    )
    desc.classification_confidence = confidence

    # --- Step 6: Identify SM and DP ---
    _identify_sm_dp(species)

    # --- Step 6.5: Detect solvents (from CSV + reagent_db) ---
    _detect_solvents(species, exp_data=exp_data)

    # --- Step 7: Apply display names ---
    _apply_display_names(species)

    # --- Step 8.5: Build display_text ---
    _build_display_texts(species)

    # --- Step 9: Build reaction SMILES ---
    if style != "resonance":
        desc.reaction_smiles = _build_reaction_smiles(species)

    # --- Step 10: Get RXN Insight reaction class (from classify step) ---
    for sp in species:
        if sp.rxn_insight_role:
            # _try_rxn_insight was called — check if it set reaction class
            break

    desc.species = species
    desc.warnings = warnings
    if style:
        desc.metadata["arrow_style"] = style
    desc.metadata["unresolved_labels"] = [
        s.name for s in species if s.source == "text_label" and not s.smiles]
    desc.metadata["network_used"] = bool(sent)
    desc.metadata["pubchem_lookups"] = sent

    # --- Step 11: Populate ELN data (run arrow, procedure, solvents) ---
    _populate_eln_data(desc, exp_data)

    # --- Step 12: Populate conditions (from CDXML text extraction) ---
    desc.conditions = cdxml_conditions

    _log(f"Parsed {len(species)} species, "
         f"{sum(1 for s in species if s.is_sm)} SM, "
         f"{sum(1 for s in species if s.is_dp)} DP")

    return desc


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _stem(path: str) -> str:
    """Filename stem without extension."""
    return os.path.splitext(os.path.basename(path))[0]


def _check_rdkit() -> bool:
    try:
        from rdkit import Chem  # noqa: F401
        return True
    except ImportError:
        return False


def _check_chemscript() -> bool:
    try:
        from ..chemdraw.chemscript_bridge import ChemScriptBridge  # noqa: F401
        return True
    except ImportError:
        return False


def _convert_cdx_to_cdxml(cdx_path: str) -> Optional[str]:
    """The CDXML of a CDX file, or None when no converter can read it."""
    from ..chemdraw.cdx_converter import cdxml_of

    try:
        return cdxml_of(cdx_path)
    except Exception as e:
        _log(f"  CDX conversion failed: {e}")
        return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Parse reaction from ELN files into a persisted JSON descriptor.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python reaction_parser.py experiment.cdxml -o reaction.json
  python reaction_parser.py experiment.cdxml --csv exp.csv --pretty
  python reaction_parser.py --input-dir path/ --experiment KL-7001-004
""",
    )
    # Input files
    p.add_argument("cdxml_positional", nargs="?", default=None,
                   help="Input CDXML file (positional)")
    p.add_argument("--cdxml", dest="cdxml_named", default=None,
                   help="Input CDXML file (named)")
    p.add_argument("--cdx", default=None,
                   help="Input CDX file (converted to CDXML)")
    p.add_argument("--csv", default=None,
                   help="Findmolecule ELN CSV file")
    p.add_argument("--rxn", default=None,
                   help="RXN file")
    p.add_argument("--input-dir", default=None,
                   help="Experiment directory (auto-discover files)")
    p.add_argument("--experiment", default=None,
                   help="Experiment name (with --input-dir)")
    # Output
    p.add_argument("-o", "--output", default=None,
                   help="Output JSON file (default: stdout)")
    p.add_argument("--pretty", action="store_true",
                   help="Pretty-print JSON output")
    # Options
    p.add_argument("--no-rxnmapper", action="store_true",
                   help="Deprecated (RXNMapper no longer used for classification)")
    p.add_argument("--no-rxn-insight", action="store_true",
                   help="Skip RXN Insight enrichment")
    p.add_argument("--pubchem", action="store_true",
                   help="Send text labels no local source resolves to PubChem")
    p.add_argument("--json-errors", action="store_true",
                   help="Output structured JSON errors to stderr")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="Print diagnostic messages to stderr")
    return p


def main(argv=None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    # Resolve CDXML from positional or named argument
    cdxml = args.cdxml_positional or args.cdxml_named

    if not any([cdxml, args.cdx, args.csv, args.rxn,
                args.input_dir]):
        parser.error("No input files specified")

    try:
        desc = parse_reaction(
            cdxml=cdxml,
            cdx=args.cdx,
            csv=args.csv,
            rxn=args.rxn,
            input_dir=args.input_dir,
            experiment=args.experiment,
            use_rxnmapper=not args.no_rxnmapper,
            use_rxn_insight=not args.no_rxn_insight,
            use_network=args.pubchem,
            verbose=args.verbose,
        )

        if args.output:
            desc.to_json(args.output, pretty=args.pretty)
            print(f"Wrote {args.output} ({len(desc.species)} species)",
                  file=sys.stderr)
        else:
            output = json.dumps(desc.to_dict(),
                                indent=2 if args.pretty else None,
                                ensure_ascii=False)
            print(output)

        return 0

    except Exception as e:
        if args.json_errors:
            err = {"error": "parse_failed", "detail": str(e)}
            print(json.dumps(err), file=sys.stderr)
        else:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
