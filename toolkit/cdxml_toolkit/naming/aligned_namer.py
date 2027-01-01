"""
aligned_namer.py — Aligned IUPAC Name Generation

Pairwise alignment of starting-material and product names.

Uses name_decomposer to exhaustively generate alternative names for each
molecule, then picks names that share the same naming parent, making the
transformation obvious from the names alone.
"""
import difflib
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from typing import List, Tuple, Optional

from rdkit import Chem, RDLogger
from rdkit.Chem import rdFMCS
RDLogger.logger().setLevel(RDLogger.ERROR)

from cdxml_toolkit.naming.name_decomposer import (
    decompose_name, DecompositionResult, name_fragment_as_substituent,
)

try:
    from rdkit.Chem.inchi import MolToInchi
except ImportError:
    MolToInchi = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Levenshtein distance
# ---------------------------------------------------------------------------

def _levenshtein(s1: str, s2: str) -> int:
    """Compute Levenshtein edit distance between two strings."""
    if len(s1) < len(s2):
        return _levenshtein(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr = [i + 1]
        for j, c2 in enumerate(s2):
            # insertion, deletion, substitution
            curr.append(min(
                prev[j + 1] + 1,
                curr[j] + 1,
                prev[j] + (0 if c1 == c2 else 1)
            ))
        prev = curr
    return prev[-1]


def name_similarity(name1: str, name2: str) -> float:
    """Compute similarity between two names as 1 - normalized Levenshtein.

    Returns a float in [0, 1] where 1.0 means identical.
    """
    if not name1 or not name2:
        return 0.0
    dist = _levenshtein(name1.lower(), name2.lower())
    max_len = max(len(name1), len(name2))
    return 1.0 - (dist / max_len) if max_len > 0 else 0.0


# ---------------------------------------------------------------------------
# Chemistry-aware tokeniser
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Parent ring extraction
# ---------------------------------------------------------------------------

# Known ring systems for parent classification.
# Fused names like "thieno[2,3-d]pyrimidine" are intentionally omitted —
# they contain "pyrimidine" as substring, so the simpler ring name matches.
# This avoids false switches when the decomposer reports different levels
# of specificity for the same scaffold.
_KNOWN_RINGS = {
    # 6-membered N-heterocycles
    "pyridine", "pyrimidine", "pyrazine", "pyridazine", "triazine",
    "pyran", "thiopyran",
    # 5-membered heterocycles
    "thiophene", "furan", "pyrrole", "imidazole", "oxazole",
    "thiazole", "tetrazole", "pyrazole", "isoxazole", "isothiazole",
    "triazole", "oxadiazole", "thiadiazole",
    "selenophene",
    # Saturated 5-membered
    "pyrrolidine", "oxazolidine", "thiazolidine", "dioxolane",
    # Saturated 6-membered
    "piperidine", "piperazine", "morpholine",
    "dioxane", "dithiane",
    # 3- and 4-membered
    "oxirane", "aziridine", "thiirane",
    "azetidine", "oxetane", "thietane",
    # 7-membered
    "diazepine", "oxazepine", "azepane", "azepine", "oxepane",
    # Benzo-fused N-heterocycles
    "quinoline", "isoquinoline", "quinoxaline", "quinazoline",
    "phthalazine", "cinnoline",
    "indole", "isoindole", "indazole", "indoline", "isoindoline",
    "benzimidazole", "benzotriazole",
    # Benzo-fused O/S heterocycles
    "benzofuran", "benzothiophene", "benzoxazole",
    "benzothiazole", "benzisoxazole", "benzisothiazole",
    "chromene", "chromone", "coumarin", "chroman",
    "benzodioxole", "benzodioxane",
    # Larger fused heterocycles
    "carbazole", "acridine", "phenanthroline",
    "phenothiazine", "phenoxazine", "phenazine", "phenanthridine",
    "purine", "xanthine", "xanthene", "pteridine",
    "naphthyridine", "benzodiazepine",
    # Fused N-rich (common in kinase inhibitors)
    "pyrrolopyrimidine", "pyrazolopyrimidine", "imidazopyridine",
    "pyrrolizine", "indolizine",
    "thienopyridine", "thienopyrimidine",
    # Drug-relevant lactams/imides
    "hydantoin",
    # Saturated fused / partial
    "tetrahydroisoquinoline", "tetrahydroquinoline",
    # Carbocycles — simple
    "benzene", "toluene", "naphthalene", "anthracene",
    "cyclopropane", "cyclobutane",
    "cyclopentane", "cyclopentene", "cyclopentadiene",
    "cyclohexane", "cyclohexene", "cyclohexadiene",
    "cycloheptane", "cyclooctane",
    # Carbocycles — polycyclic
    "indene", "indane", "fluorene", "phenanthrene", "azulene",
    "decalin", "tetralin",
    "adamantane", "norbornane",
    "biphenyl",
}


# Pre-compute elided stems: "quinazoline" → "quinazolin", etc.
# IUPAC drops terminal 'e' before vowel-starting suffixes (-ol, -one, -amine).
_KNOWN_RING_STEMS = {}
for _ring in _KNOWN_RINGS:
    if _ring.endswith('e'):
        _KNOWN_RING_STEMS[_ring[:-1]] = _ring
    _KNOWN_RING_STEMS[_ring] = _ring


# ---------------------------------------------------------------------------
# Post-hoc alignment variant generator
# ---------------------------------------------------------------------------
# Expands the candidate name set with IUPAC-equivalent alternatives that
# the decomposer may not have produced, specifically:
#   1. Ester naming: "alkyl X-ate" ↔ "X-ic acid alkyl ester"
#   2. Retained→systematic: "aniline" → "phenylamine", etc.
#   3. Indicated-H lactam suffix→prefix: "-4(3H)-one" → "4-oxo-"


# ---------------------------------------------------------------------------
# Extended suffix→prefix for principal characteristic groups
# ---------------------------------------------------------------------------
# Suffixes that extend beyond the parent ring stem (carboxylate,
# carbaldehyde, carboxamide, carbonitrile, carboxylic acid).
# These follow the same ring_stem-LOCANT-SUFFIX pattern as the simple
# suffixes handled by _general_suffix_prefix_variants, but the suffix
# words themselves are longer and sometimes require an alkyl ester prefix.


# ---------------------------------------------------------------------------
# Retained name → substitutive prefix + ring decomposition
# ---------------------------------------------------------------------------
# Retained names like "aniline" are systematically "aminobenzene" (prefix
# + ring).  When the retained name appears as a parent with numbered
# substituent prefixes (e.g. "4-fluoroaniline"), we can generate the
# fully substitutive form "4-fluoro-1-aminobenzene" where the retained
# name's defining substituent gets its own locant.  This often yields a
# closer text match in aligned sequences.


# ---------------------------------------------------------------------------
# Two-pass contextual variant generation
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# DP Viterbi for multi-step sequence alignment
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Name diff
# ---------------------------------------------------------------------------

def _tokenize_iupac(name: str) -> List[str]:
    """Split an IUPAC name into tokens at dashes, parens, spaces, commas.

    Delimiters are kept as separate tokens so that the reconstructed
    string ``''.join(tokens)`` equals the original name.
    """
    tokens: List[str] = []
    buf: List[str] = []
    for ch in name:
        if ch in '-() ,':
            if buf:
                tokens.append(''.join(buf))
                buf = []
            tokens.append(ch)
        else:
            buf.append(ch)
    if buf:
        tokens.append(''.join(buf))
    return tokens


def _refine_replace(t1: str, t2: str,
                    min_affix: int = 3) -> List[Tuple[str, str, str]]:
    """Refine a 'replace' op by stripping the shared prefix/suffix.

    IUPAC substituents are often concatenated without a delimiter
    (e.g. "bromoquinolin"), so the token-level diff may lump a
    substituent and its parent into one replace op.  Stripping the
    common head/tail recovers the clean diff.

    Only strips a prefix/suffix if it is at least *min_affix* characters
    long, to avoid noisy single-character splits (e.g. the shared "e"
    in "carbamate" / "amine").

    Returns a list of (tag, text1, text2) ops.
    """
    # Common prefix
    i = 0
    while i < min(len(t1), len(t2)) and t1[i] == t2[i]:
        i += 1
    if i < min_affix:
        i = 0  # too short — don't split

    # Common suffix (not overlapping prefix)
    j = 0
    while (j < min(len(t1), len(t2)) - i
           and t1[-(j + 1)] == t2[-(j + 1)]):
        j += 1
    if j < min_affix:
        j = 0  # too short — don't split

    prefix = t1[:i]
    suffix = t1[len(t1) - j:] if j else ""
    mid1 = t1[i:len(t1) - j] if j else t1[i:]
    mid2 = t2[i:len(t2) - j] if j else t2[i:]

    ops: List[Tuple[str, str, str]] = []
    if prefix:
        ops.append(('equal', prefix, prefix))
    if mid1 and mid2:
        ops.append(('replace', mid1, mid2))
    elif mid1:
        ops.append(('delete', mid1, ''))
    elif mid2:
        ops.append(('insert', '', mid2))
    if suffix:
        ops.append(('equal', suffix, suffix))
    return ops


def name_diff(name1: str, name2: str) -> List[Tuple[str, str, str]]:
    """Token-level diff between two IUPAC names.

    Tokenises both names at IUPAC delimiters (``- ( ) , space``), then
    runs ``SequenceMatcher`` on the token lists.  Replace ops are further
    refined by stripping shared prefix/suffix within the replaced text,
    so that concatenated tokens like ``bromoquinolin`` are split into
    ``bromo`` (changed) + ``quinolin`` (equal).

    Returns list of ``(tag, from_text, to_text)`` tuples where *tag* is
    ``'equal'``, ``'replace'``, ``'delete'``, or ``'insert'``, and
    *from_text* / *to_text* are the joined token strings.

    Example::

        >>> name_diff('4-fluoropyridine', '4-(piperidin-1-yl)pyridine')
        [('equal', '4-', '4-'),
         ('replace', 'fluoro', '(piperidin-1-yl)'),
         ('equal', 'pyridine', 'pyridine')]
    """
    tok1 = _tokenize_iupac(name1)
    tok2 = _tokenize_iupac(name2)
    sm = difflib.SequenceMatcher(None, tok1, tok2, autojunk=False)

    result: List[Tuple[str, str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        t1 = ''.join(tok1[i1:i2])
        t2 = ''.join(tok2[j1:j2])
        if tag == 'replace':
            result.extend(_refine_replace(t1, t2))
        else:
            result.append((tag, t1, t2))
    return result


def format_name_diff(name1: str, name2: str) -> str:
    """Plain-text summary of changes between two aligned names.

    Returns a string like ``fluoro -> (piperidin-1-yl)``.
    Multiple changes are separated by `` ; ``.
    """
    ops = name_diff(name1, name2)
    changes = []
    for tag, t1, t2 in ops:
        if tag == 'replace':
            changes.append(f"{t1} -> {t2}")
        elif tag == 'delete':
            changes.append(f"(-{t1})")
        elif tag == 'insert':
            changes.append(f"(+{t2})")
    return " ; ".join(changes) if changes else "(identical)"


# ---------------------------------------------------------------------------
# Alignment result dataclass
# ---------------------------------------------------------------------------

@dataclass
class AlignmentResult:
    """Result of aligning names for an SM→product pair."""
    sm_smiles: str
    prod_smiles: str
    sm_result: Optional[DecompositionResult] = None
    prod_result: Optional[DecompositionResult] = None

    # Exact parent matches: (sm_name, prod_name, shared_parent)
    aligned_pairs: List[Tuple[str, str, str]] = field(default_factory=list)

    # Best similarity pair (may or may not be an exact match)
    best_sm_name: str = ""
    best_prod_name: str = ""
    best_similarity: float = 0.0

    @property
    def is_aligned(self) -> bool:
        return len(self.aligned_pairs) > 0

    @property
    def alignment_quality(self) -> str:
        """Classify alignment: ALIGNED / SEMI-ALIGNED / UNALIGNED."""
        if self.aligned_pairs:
            return "ALIGNED"
        elif self.best_similarity >= 0.5:
            return "SEMI-ALIGNED"
        else:
            return "UNALIGNED"


# ---------------------------------------------------------------------------
# Core alignment function
# ---------------------------------------------------------------------------

def find_aligned_names(sm_smiles: str, prod_smiles: str,
                       verbose: bool = False,
                       preferred_parent: Optional[str] = None,
                       ) -> AlignmentResult:
    """Find aligned name pairs for SM→product that share a naming parent.

    Parameters
    ----------
    sm_smiles, prod_smiles : str
        Canonical SMILES for starting material and product.
    verbose : bool
        Print debug info.
    preferred_parent : str, optional
        Substring to match against available naming parents.  When set,
        aligned pairs whose shared parent contains this string receive a
        similarity bonus, biasing selection toward a consistent naming
        parent across a multi-step scheme.  Example: ``"quinoline"``
        would prefer quinoline-rooted names over morpholine-rooted ones.

    Returns an AlignmentResult with exact matches and similarity ranking.
    """
    result = AlignmentResult(sm_smiles=sm_smiles, prod_smiles=prod_smiles)

    sm_result = decompose_name(sm_smiles, verbose=verbose)
    prod_result = decompose_name(prod_smiles, verbose=verbose)
    result.sm_result = sm_result
    result.prod_result = prod_result

    if sm_result.errors or prod_result.errors:
        return result

    # Collect all valid names + their naming parent for each
    sm_names = [(sm_result.canonical_name,
                 sm_result.canonical_parent or "(unknown)")]
    for alt in sm_result.alternatives:
        if alt.valid:
            sm_names.append((alt.name, alt.parent_name))

    prod_names = [(prod_result.canonical_name,
                   prod_result.canonical_parent or "(unknown)")]
    for alt in prod_result.alternatives:
        if alt.valid:
            prod_names.append((alt.name, alt.parent_name))

    # Find pairs sharing the same parent name
    sm_by_parent = defaultdict(list)
    prod_by_parent = defaultdict(list)

    for name, parent in sm_names:
        sm_by_parent[parent.lower()].append(name)
    for name, parent in prod_names:
        prod_by_parent[parent.lower()].append(name)

    # Direct parent match
    for parent_key in sm_by_parent:
        if parent_key in prod_by_parent:
            for sm_name in sm_by_parent[parent_key]:
                for prod_name in prod_by_parent[parent_key]:
                    result.aligned_pairs.append(
                        (sm_name, prod_name, parent_key))

    # Remove trivial "(canonical)" matches
    result.aligned_pairs = [(s, p, par) for s, p, par in result.aligned_pairs
                            if par != "(canonical)"]

    # When a preferred_parent is specified, first try to find the best
    # pair where BOTH parents contain the preferred substring.  This keeps
    # naming consistent across a multi-step scheme.  Only fall back to
    # unrestricted similarity if no preferred-parent pair exists.
    pref_key = preferred_parent.lower().strip() if preferred_parent else ""
    # Also match the truncated form (e.g. "quinolin" for "quinoline")
    # because -yl suffixed names drop the final 'e'.
    pref_keys = []
    if pref_key:
        pref_keys.append(pref_key)
        if pref_key.endswith('e'):
            pref_keys.append(pref_key[:-1])

    def _has_pref(text: str) -> bool:
        """Check if text contains the preferred parent (or its stem)."""
        t = text.lower()
        return any(pk in t for pk in pref_keys)

    best_sim = 0.0
    best_pair = ("", "")
    best_pref_sim = 0.0
    best_pref_pair = ("", "")

    for sm_name, sm_par in sm_names:
        for prod_name, prod_par in prod_names:
            sim = name_similarity(sm_name, prod_name)
            if sim > best_sim:
                best_sim = sim
                best_pair = (sm_name, prod_name)
            # Track best pair matching preferred parent separately.
            # Check the parent string — use stem matching because -yl
            # suffixed parents drop the final 'e' (e.g. "quinolin-2-yl"
            # inside "4-(4-phenylquinolin-2-yl)morpholine").
            if (pref_keys
                    and _has_pref(sm_par)
                    and _has_pref(prod_par)
                    and sim > best_pref_sim):
                best_pref_sim = sim
                best_pref_pair = (sm_name, prod_name)

    # Use preferred-parent pair if it exists and has reasonable similarity
    # (at least 30% — just enough to filter out nonsense).
    if best_pref_pair[0] and best_pref_sim >= 0.30:
        result.best_sm_name = best_pref_pair[0]
        result.best_prod_name = best_pref_pair[1]
        result.best_similarity = best_pref_sim
    else:
        result.best_sm_name = best_pair[0]
        result.best_prod_name = best_pair[1]
        result.best_similarity = best_sim

    return result


# ---------------------------------------------------------------------------
# Multi-step sequence alignment
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Molecular diff (MCS-based)
# ---------------------------------------------------------------------------

@dataclass
class FragmentChange:
    """One changed fragment in a molecular diff."""
    sm_frag_smiles: str   # [*]-bearing SMILES from SM side ("" for additions)
    prod_frag_smiles: str # [*]-bearing SMILES from product side ("" for removals)
    sm_name: str          # substituent name ("fluoro", "H", etc.)
    prod_name: str        # substituent name ("phenyl", etc.)
    change_type: str      # "replace" | "addition" | "removal"


@dataclass
class MolecularDiffResult:
    """Result of MCS-based molecular diff between SM and product."""
    sm_smiles: str
    prod_smiles: str
    changes: List[FragmentChange]
    mcs_num_atoms: int
    fallback_used: bool = False
    fallback_text: str = ""
    stereo_only: bool = False


def _get_connected_components(mol: Chem.Mol,
                               atom_indices: set) -> List[set]:
    """Group atom indices into connected components within the molecule."""
    visited: set = set()
    components: List[set] = []
    for start in atom_indices:
        if start in visited:
            continue
        comp: set = set()
        queue = [start]
        while queue:
            idx = queue.pop()
            if idx in visited:
                continue
            visited.add(idx)
            comp.add(idx)
            atom = mol.GetAtomWithIdx(idx)
            for nbr in atom.GetNeighbors():
                nidx = nbr.GetIdx()
                if nidx in atom_indices and nidx not in visited:
                    queue.append(nidx)
        components.append(comp)
    return components


def _extract_fragment_smiles(mol: Chem.Mol, frag_atoms: set,
                              attachments: List[Tuple[int, int]]
                              ) -> str:
    """Extract a fragment as SMILES with [*] at each attachment point.

    Args:
        mol: Source molecule.
        frag_atoms: Set of atom indices belonging to this fragment.
        attachments: List of (frag_atom_idx, core_atom_idx) pairs
                     representing bonds crossing from fragment to MCS core.

    Returns:
        SMILES like "[*]c1ccccc1" for a phenyl fragment.
    """
    frag = Chem.RWMol()
    old_to_new: dict = {}

    # Add fragment atoms
    for old_idx in sorted(frag_atoms):
        src = mol.GetAtomWithIdx(old_idx)
        new_atom = Chem.Atom(src.GetAtomicNum())
        new_atom.SetFormalCharge(src.GetFormalCharge())
        new_atom.SetNumExplicitHs(src.GetNumExplicitHs())
        new_atom.SetIsAromatic(src.GetIsAromatic())
        new_idx = frag.AddAtom(new_atom)
        old_to_new[old_idx] = new_idx

    # Add [*] dummy atoms for each attachment point
    attach_dummies: dict = {}   # core_atom_idx -> new_dummy_idx
    for frag_idx, core_idx in attachments:
        if core_idx not in attach_dummies:
            dummy_idx = frag.AddAtom(Chem.Atom(0))  # [*]
            attach_dummies[core_idx] = dummy_idx
        bond = mol.GetBondBetweenAtoms(frag_idx, core_idx)
        btype = bond.GetBondType() if bond else Chem.BondType.SINGLE
        frag.AddBond(old_to_new[frag_idx], attach_dummies[core_idx], btype)

    # Add intra-fragment bonds
    for old_idx in frag_atoms:
        atom = mol.GetAtomWithIdx(old_idx)
        for bond in atom.GetBonds():
            other = bond.GetOtherAtomIdx(old_idx)
            if other in frag_atoms and old_idx < other:
                frag.AddBond(old_to_new[old_idx], old_to_new[other],
                             bond.GetBondType())

    try:
        Chem.SanitizeMol(frag)
        return Chem.MolToSmiles(frag)
    except Exception:
        # If sanitization fails, try without aromaticity perception
        try:
            Chem.SanitizeMol(frag, Chem.SanitizeFlags.SANITIZE_ALL
                             ^ Chem.SanitizeFlags.SANITIZE_SETAROMATICITY)
            return Chem.MolToSmiles(frag)
        except Exception:
            return ""


def _name_fragment(frag_smiles: str) -> str:
    """Name a fragment, returning substituent prefix or raw SMILES fallback."""
    if not frag_smiles:
        return "H"
    # Normalise [*][H] variants
    mol = Chem.MolFromSmiles(frag_smiles)
    if mol is None:
        return frag_smiles
    heavy = sum(1 for a in mol.GetAtoms() if a.GetAtomicNum() > 1)
    if heavy == 0:
        return "H"

    # Detect =O (oxo/carbonyl) vs -OH (hydroxy) — the generic substituent
    # namer may not distinguish bond order.
    if heavy == 1:
        atom = next(a for a in mol.GetAtoms() if a.GetAtomicNum() > 1)
        if atom.GetAtomicNum() == 8:  # oxygen
            # Check if any bond to a dummy atom is a double bond
            for bond in atom.GetBonds():
                if bond.GetOtherAtom(atom).GetAtomicNum() == 0:  # [*]
                    if bond.GetBondTypeAsDouble() == 2.0:
                        return "oxo"
            return "hydroxy"
        if atom.GetAtomicNum() == 16:  # sulfur
            for bond in atom.GetBonds():
                if bond.GetOtherAtom(atom).GetAtomicNum() == 0:
                    if bond.GetBondTypeAsDouble() == 2.0:
                        return "thioxo"
            return "sulfanyl"

    result = name_fragment_as_substituent(frag_smiles, verbose=False)
    return result if result else frag_smiles


def molecular_diff(sm_smiles: str, prod_smiles: str,
                   min_mcs_ratio: float = 0.4,
                   verbose: bool = False) -> MolecularDiffResult:
    """Compute molecular-level diff between SM and product using MCS.

    Finds the Maximum Common Substructure (invariant core), extracts
    changed fragments from each side, names them as IUPAC substituents,
    and returns structured diff results.

    Falls back to text diff when MCS is too small.

    Args:
        sm_smiles: Starting material SMILES.
        prod_smiles: Product SMILES.
        min_mcs_ratio: Minimum fraction of smaller molecule covered by MCS.
                       Below this, falls back to text diff.
        verbose: Print debug info.

    Returns:
        MolecularDiffResult with list of FragmentChange entries.
    """
    empty = MolecularDiffResult(sm_smiles=sm_smiles, prod_smiles=prod_smiles,
                                changes=[], mcs_num_atoms=0)

    sm_mol = Chem.MolFromSmiles(sm_smiles)
    prod_mol = Chem.MolFromSmiles(prod_smiles)
    if sm_mol is None or prod_mol is None:
        empty.fallback_used = True
        empty.fallback_text = "(invalid SMILES)"
        return empty

    sm_n = sm_mol.GetNumAtoms()
    prod_n = prod_mol.GetNumAtoms()

    # --- MCS computation ---
    try:
        mcs = rdFMCS.FindMCS(
            [sm_mol, prod_mol],
            threshold=1.0,
            ringMatchesRingOnly=True,
            completeRingsOnly=True,
            atomCompare=rdFMCS.AtomCompare.CompareElements,
            bondCompare=rdFMCS.BondCompare.CompareOrder,
            timeout=5,
        )
    except Exception:
        empty.fallback_used = True
        return empty

    if mcs.canceled or mcs.numAtoms < 3:
        empty.fallback_used = True
        return empty

    # --- Quality gate ---
    smaller = min(sm_n, prod_n)
    if mcs.numAtoms < min_mcs_ratio * smaller:
        if verbose:
            print(f"  MCS too small: {mcs.numAtoms}/{smaller} "
                  f"({mcs.numAtoms/smaller:.0%})", file=sys.stderr)
        empty.fallback_used = True
        return empty

    # --- Atom mappings ---
    core = Chem.MolFromSmarts(mcs.smartsString)
    if core is None:
        empty.fallback_used = True
        return empty

    sm_match = sm_mol.GetSubstructMatch(core)
    prod_match = prod_mol.GetSubstructMatch(core)
    if not sm_match or not prod_match:
        empty.fallback_used = True
        return empty

    sm_core = set(sm_match)
    prod_core = set(prod_match)

    # --- Stereo-only check ---
    if mcs.numAtoms == sm_n == prod_n:
        return MolecularDiffResult(
            sm_smiles=sm_smiles, prod_smiles=prod_smiles,
            changes=[], mcs_num_atoms=mcs.numAtoms, stereo_only=True)

    # --- Extract non-MCS atoms ---
    sm_non_mcs = set(range(sm_n)) - sm_core
    prod_non_mcs = set(range(prod_n)) - prod_core

    # --- Group into connected components ---
    sm_comps = _get_connected_components(sm_mol, sm_non_mcs)
    prod_comps = _get_connected_components(prod_mol, prod_non_mcs)

    if verbose:
        print(f"  MCS: {mcs.numAtoms} atoms.  SM changed: {len(sm_non_mcs)} "
              f"in {len(sm_comps)} frag(s).  Prod changed: {len(prod_non_mcs)} "
              f"in {len(prod_comps)} frag(s).", file=sys.stderr)

    # --- Find attachment points ---
    # For each component, find bonds from non-MCS to MCS atoms.
    # Key: MCS core position (index in sm_match/prod_match tuple)
    # Multiple fragments can attach to the same core atom (e.g. Grignard
    # addition: C=O → C(OH)(R) produces two product fragments on one atom).
    def _find_attachments(mol, components, core_set, match_tuple):
        """Return {mcs_pos: [(component, [(frag_idx, core_idx), ...]), ...]}."""
        attach_map: dict = {}  # mcs_pos -> list of (comp, atts)
        for comp in components:
            atts: List[Tuple[int, int]] = []
            for atom_idx in comp:
                for nbr in mol.GetAtomWithIdx(atom_idx).GetNeighbors():
                    nidx = nbr.GetIdx()
                    if nidx in core_set:
                        atts.append((atom_idx, nidx))
            # Key by MCS core position (to enable pairing)
            # A component may attach to multiple core atoms; use the first.
            mcs_positions_seen: set = set()
            for _, core_idx in atts:
                mcs_pos = match_tuple.index(core_idx)
                if mcs_pos not in mcs_positions_seen:
                    mcs_positions_seen.add(mcs_pos)
                    attach_map.setdefault(mcs_pos, []).append((comp, atts))
        return attach_map

    sm_attach = _find_attachments(sm_mol, sm_comps, sm_core, sm_match)
    prod_attach = _find_attachments(prod_mol, prod_comps, prod_core, prod_match)

    # --- Pair fragments by shared MCS attachment point ---
    all_mcs_positions = set(sm_attach.keys()) | set(prod_attach.keys())
    changes: List[FragmentChange] = []

    for mcs_pos in sorted(all_mcs_positions):
        sm_list = sm_attach.get(mcs_pos, [])
        prod_list = prod_attach.get(mcs_pos, [])

        # Extract all fragment SMILES and names for each side
        sm_frags = []
        for comp, atts in sm_list:
            smi = _extract_fragment_smiles(sm_mol, comp, atts)
            sm_frags.append((smi, _name_fragment(smi) if smi else "H"))
        prod_frags = []
        for comp, atts in prod_list:
            smi = _extract_fragment_smiles(prod_mol, comp, atts)
            prod_frags.append((smi, _name_fragment(smi) if smi else "H"))

        if sm_frags and prod_frags:
            # Replacement at this position.  Multiple fragments on one
            # side are part of the same transformation (e.g. Grignard
            # C=O → C(OH)(R)), so combine all names with " + ".
            sm_names = " + ".join(n for _, n in sm_frags)
            prod_names = " + ".join(n for _, n in prod_frags)
            changes.append(FragmentChange(
                sm_frag_smiles=sm_frags[0][0],
                prod_frag_smiles=prod_frags[0][0],
                sm_name=sm_names, prod_name=prod_names,
                change_type="replace",
            ))
        elif sm_frags:
            # Pure removals (nothing on product side at this position)
            for smi, name in sm_frags:
                changes.append(FragmentChange(
                    sm_frag_smiles=smi, prod_frag_smiles="",
                    sm_name=name, prod_name="H",
                    change_type="removal",
                ))
        elif prod_frags:
            # Pure additions (nothing on SM side at this position)
            for smi, name in prod_frags:
                changes.append(FragmentChange(
                    sm_frag_smiles="", prod_frag_smiles=smi,
                    sm_name="H", prod_name=name,
                    change_type="addition",
                ))

    # --- Post-processing: merge unpaired removals + additions ---
    # Symmetric molecules (e.g. benzene) can cause the MCS to map
    # substituted carbons to different positions, so a true substitution
    # appears as a removal + addition.  Merge them into replacements.
    removals = [c for c in changes if c.change_type == "removal"]
    additions = [c for c in changes if c.change_type == "addition"]

    if removals and additions:
        paired_changes = [c for c in changes if c.change_type == "replace"]
        # Pair removals with additions (1:1, in order)
        n_pairs = min(len(removals), len(additions))
        for i in range(n_pairs):
            paired_changes.append(FragmentChange(
                sm_frag_smiles=removals[i].sm_frag_smiles,
                prod_frag_smiles=additions[i].prod_frag_smiles,
                sm_name=removals[i].sm_name,
                prod_name=additions[i].prod_name,
                change_type="replace",
            ))
        # Keep any leftover unpaired removals/additions
        for r in removals[n_pairs:]:
            paired_changes.append(r)
        for a in additions[n_pairs:]:
            paired_changes.append(a)
        changes = paired_changes

    return MolecularDiffResult(
        sm_smiles=sm_smiles, prod_smiles=prod_smiles,
        changes=changes, mcs_num_atoms=mcs.numAtoms)


# ---------------------------------------------------------------------------
# Molecular diff formatting
# ---------------------------------------------------------------------------

def format_molecular_diff(sm_smiles: str, prod_smiles: str,
                          alignment_result: Optional['AlignmentResult'] = None
                          ) -> str:
    """Plain-text molecular diff: ``fluoro → phenyl``.

    Uses MCS to identify changed fragments, names them as substituents.
    Falls back to text diff (``format_name_diff``) when MCS is too small.

    Multiple changes separated by `` ; ``.
    """
    result = molecular_diff(sm_smiles, prod_smiles)

    if result.fallback_used:
        # Fall back to text diff using best available names
        if alignment_result:
            n1 = alignment_result.best_sm_name or ""
            n2 = alignment_result.best_prod_name or ""
        else:
            n1 = _quick_name(sm_smiles)
            n2 = _quick_name(prod_smiles)
        if n1 and n2:
            return format_name_diff(n1, n2)
        return result.fallback_text or "(no diff available)"

    if result.stereo_only:
        return "(stereo change)"
    if not result.changes:
        return "(identical)"

    parts = []
    for ch in result.changes:
        if ch.change_type == "replace":
            parts.append(f"{ch.sm_name} \u2192 {ch.prod_name}")
        elif ch.change_type == "removal":
            parts.append(f"{ch.sm_name} \u2192 H")
        elif ch.change_type == "addition":
            parts.append(f"H \u2192 {ch.prod_name}")
    return " ; ".join(parts) if parts else "(identical)"


def _quick_name(smiles: str) -> str:
    """Get IUPAC name for a SMILES without full decomposition."""
    try:
        from cdxml_toolkit.chemdraw.chemscript_bridge import ChemScriptBridge
        cs = ChemScriptBridge.get_instance()
        return cs.get_name(smiles)
    except Exception:
        return ""
