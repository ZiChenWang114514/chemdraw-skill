"""text_formatting.py — Shared chemical text formatting for ChemDraw CDXML.

Provides functions for building properly formatted <s> (styled text run)
elements in CDXML, handling two chemistry-specific typographic conventions:

1. **Subscript digits in chemical formulas.**
   In chemical notation, digits that follow letters are molecular counts and
   must be rendered as subscripts: "CH3OH" → "CH₃OH", "Pd2(dba)3" → "Pd₂(dba)₃".
   Plain numbers (temperatures "80 °C", durations "2 h", percentages "95%")
   are left as normal text.

2. **Italic prefixes in IUPAC / organic nomenclature.**
   Stereochemical descriptors, positional locants, and heteroatom locants at
   the start of a reagent name are italicised per IUPAC convention:
   "n-BuLi" → "*n*-BuLi", "tert-BuOH" → "*tert*-BuOH", "N-Boc" → "*N*-Boc".

ChemDraw CDXML face codes used:
  - face="96"  (0x60 = Formula)   — normal reagent text
  - face="32"  (0x20 = Subscript) — subscript digits
  - face="64"  (0x40 = Superscript) — charges and isotope numbers
  - face="2"   (0x02 = Italic)    — italic prefix runs, stereodescriptors
  - face="0"   (Plain)            — ligand labels, numbers beside Chinese text

Previously duplicated across scheme_polisher.py and reaction_from_image.py.
Consolidated here for v0.3.
"""

from __future__ import annotations

import re
from typing import Tuple


def xml_escape(data: str) -> str:
    """Escape &, < and > as xml.sax.saxutils.escape does, without that module's import cost."""
    return data.replace("&", "&amp;").replace(">", "&gt;").replace("<", "&lt;")

# ---------------------------------------------------------------------------
# Regex: letter (or closing paren) followed by one or more digits.
# Matches subscriptable digit groups in chemical formulas.
# Examples:  CH3 → ("H", "3"),  Pd2 → ("d", "2"),  (dba)3 → (")", "3")
# ---------------------------------------------------------------------------
SUBSCRIPT_RE = re.compile(r'([A-Za-z)])(\d+)')

# Keep underscore-prefixed alias for backward compatibility with callers that
# import the private name directly.
_SUBSCRIPT_RE = SUBSCRIPT_RE

# One-letter element symbols: a lone "H2", "N2", "O2" or "I2" is a formula.
_SINGLE_LETTER_ELEMENTS = frozenset("HBCNOFPSKVYIWU")


def _is_compound_label(text: str, m: re.Match) -> bool:
    """True when a match is a compound or ligand label such as "L1", "P1" or "A2".

    The token must be one capital letter plus digits standing alone (bounded by
    start/end, space or punctuation), and either not an element symbol or
    followed by "1", which formulas never write.
    """
    letter, digits = m.group(1), m.group(2)
    if not letter.isupper():
        return False
    start, end = m.start(1), m.end(2)
    if start > 0 and (text[start - 1].isalnum() or text[start - 1] in ")]"):
        return False
    if end < len(text) and text[end].isalnum():
        return False
    return letter not in _SINGLE_LETTER_ELEMENTS or digits == "1"


def subscript_matches(text: str) -> list[re.Match]:
    """Formula digit groups in *text* that should be subscripted."""
    return [m for m in SUBSCRIPT_RE.finditer(text) if not _is_compound_label(text, m)]

# ---------------------------------------------------------------------------
# Italic prefixes recognised in organic chemistry nomenclature.
# Matched at the start of the display name, case-sensitive.
# Longer forms come first so "tert-" is tried before "t-".
# ---------------------------------------------------------------------------
ITALIC_PREFIXES: list[str] = [
    "tert-", "sec-", "iso-",          # long forms first
    "n-", "t-", "s-", "i-",           # single-letter alkyl descriptors
    "o-", "m-", "p-",                 # arene positional (ortho/meta/para)
    "cis-", "trans-",
    "rac-", "meso-",
    "R-", "S-",
    "syn-", "anti-",
    "exo-", "endo-",
    "E-", "Z-",
    "D-", "L-",
    "N-", "O-", "S-", "C-", "P-",    # heteroatom locants (N-Boc, O-alkyl …)
]

_ITALIC_PREFIXES = ITALIC_PREFIXES  # backward-compat alias

# ---------------------------------------------------------------------------
# Notation used in reaction conditions: temperature, room temperature, times.
# The number must not be glued to a preceding word character, so formulas such
# as "H2C" or "C10H21Br" are never read as temperatures. A bare "C" (no degree
# sign) followed by a capitalised word is an isotope label ("13C NMR"), not a
# temperature.
# ---------------------------------------------------------------------------
_TEMPERATURE_RE = re.compile(
    r'(?<![\w.])([-−]?\d+(?:\.\d+)?)\s*'
    r'(?:(?:°|deg(?:rees?)?\.?)\s*C|C(?!\s*[A-Z]{2}))(?![\w-])'
)
_ROOM_TEMP_RE = re.compile(
    r'(?<!\w)(?:r\.t\.|RT|room\s+temp(?:erature)?\.?)(?!\w)'
)
_HOURS_RE = re.compile(r'(?<![\w.])(\d+(?:\.\d+)?)\s*(?:hrs?|hours?)(?!\w)')
_MINUTES_RE = re.compile(r'(?<![\w.])(\d+(?:\.\d+)?)\s*(?:mins|minutes?)(?!\w)')


def normalize_condition_text(text: str) -> str:
    """Write temperatures, room temperature and times the way papers do.

    "80 C" / "80C" / "80 deg C" -> "80 °C"; "RT" / "r.t." / "room temperature"
    -> "rt"; "12 hr" / "12 hours" -> "12 h"; "30 mins" -> "30 min". Anything
    else, including formulas and reagent names, is returned unchanged, and the
    result is stable when normalised again.
    """
    text = _TEMPERATURE_RE.sub(lambda m: f"{m.group(1)} °C", text)
    text = _ROOM_TEMP_RE.sub("rt", text)
    text = _HOURS_RE.sub(lambda m: f"{m.group(1)} h", text)
    return _MINUTES_RE.sub(lambda m: f"{m.group(1)} min", text)


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def needs_subscript(text: str) -> bool:
    """Determine whether *text* contains chemical-formula digits that should
    be rendered as subscripts in ChemDraw.

    Returns ``True`` for reagent formulas like ``"CH3OH"``, ``"Cs2CO3"``,
    ``"Pd2(dba)3"`` where trailing digits represent atom counts.

    Returns ``False`` for text whose digits are not atom counts: temperatures
    (``"80 °C"``), durations (``"2 h"``), percentages (``"95%"``) and isotope
    labels (``"13C NMR"``). A line that mixes both, such as
    ``"K2CO3, DMF, 80 °C, 12 h"``, returns ``True``.

    Examples::

        >>> needs_subscript("Et3N")
        True
        >>> needs_subscript("DMF")
        False
        >>> needs_subscript("80 °C")
        False
    """
    # Temperatures, times, percentages and isotope labels have no digits
    # glued after a letter, so they never match; a line that mixes them with
    # formulas ("K2CO3, DMF, 80 °C") still needs its formula digits lowered.
    return bool(subscript_matches(text))


# Private-name alias for callers that import ``_needs_subscript``.
_needs_subscript = needs_subscript


def split_italic_prefix(text: str) -> Tuple[str, str]:
    """Split *text* into ``(italic_prefix, remainder)`` if it starts with a
    recognised chemistry italic prefix (see :data:`ITALIC_PREFIXES`).

    Returns ``("", text)`` when no prefix matches.

    Examples::

        >>> split_italic_prefix("n-BuLi")
        ('n-', 'BuLi')
        >>> split_italic_prefix("tert-BuOH")
        ('tert-', 'BuOH')
        >>> split_italic_prefix("Cs2CO3")
        ('', 'Cs2CO3')
    """
    for prefix in ITALIC_PREFIXES:
        if text.startswith(prefix):
            return prefix, text[len(prefix):]
    return "", text


_split_italic_prefix = split_italic_prefix  # backward-compat alias


# ---------------------------------------------------------------------------
# Charges, isotopes, stereodescriptors, numbers beside Chinese text
# ---------------------------------------------------------------------------
_SIGN = r"[+\-−]"
# A charge ends its token: "K2CO3-mediated" and "A+B" carry none.
_CHARGE_END = r"(?![\w(\[])"
_METALS = ("Li|Na|K|Rb|Cs|Be|Mg|Ca|Sr|Ba|Al|Ga|In|Tl|Sn|Pb|Bi|Sc|Ti|V|Cr|Mn|Fe|Co|Ni|Cu|Zn|Y|Zr|Nb|Mo|Tc|"
           "Ru|Rh|Pd|Ag|Cd|La|Ce|Pr|Nd|Sm|Eu|Gd|Tb|Dy|Ho|Er|Tm|Yb|Lu|Hf|Ta|W|Re|Os|Ir|Pt|Au|Hg|Th|U")
_CHARGE_RES = tuple(re.compile(pattern) for pattern in (
    rf"\^(\d*{_SIGN})",                                                    # SO4^2-
    rf"(?<![A-Za-z\d)\]])(?:{_METALS})(\d?{_SIGN}){_CHARGE_END}",          # Fe3+, Na+
    rf"\](\d?{_SIGN}){_CHARGE_END}",                                       # [Fe(CN)6]3-
    rf"(?<=[A-Za-z\d)])[O)][2-7]([2-4]{_SIGN}){_CHARGE_END}",              # SO42-, Fe(CN)63-
    rf"(?<=[A-Za-z)])\d+({_SIGN}){_CHARGE_END}",                           # NH4+, NO3-, I3-
    rf"(?<![A-Za-z\d)\]-])(?:H|F|Cl|Br|I|OH|HO|SH|CN|SCN|OCN|H3O|(?:Me|Et|iPr|tBu|Ph|Ac|Ts|Tf|R)O)"
    rf"({_SIGN}){_CHARGE_END}",                                            # OH-, Cl-, MeO-
))
_ISOTOPE_RE = re.compile(
    r"(?<![\w.])(?:([123])(?=H(?:\s*NMR|\{))"
    r"|(11|13|14|15|17|18|19|29|31|77|119|195)(?=(?:B|C|N|O|F|Si|P|Se|Sn|Pt)(?:\s*NMR|\{|\s*label|[HO]\d?)))")
_DESCRIPTOR_RE = re.compile(r"\((?:\d*[a-z]?[RSEZ])(?:,\s*\d*[a-z]?[RSEZ])*\)|(?<![\w/])(?:E/Z|Z/E|R/S)(?![\w/])")
_CJK_NUMBER_RE = re.compile(r"(?<=[$\u20ac\u00a3\u3000-\u303f\u3400-\u9fff\uff00-\uffef])\d+")


def _charge_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pattern in _CHARGE_RES:
        for m in pattern.finditer(text):
            if not any(m.start(1) < end and start < m.end(1) for start, end in spans):
                spans.append(m.span(1))
    return spans


def styled_runs(text: str) -> list[tuple[str, str]]:
    """Split *text* into ``(characters, face)`` runs.

    Faces: 32 subscript, 64 superscript, 2 italic, 96 formula, 0 plain. Formula
    face makes ChemDraw subscript any digit that follows a letter on its own, or
    a Chinese character or currency sign, so a label such as "L1", a price and a
    number beside Chinese text leave the formula face. The caret of "SO4^2-" is markup and is dropped.
    """
    faces = ["96"] * len(text)

    def mark(start: int, end: int, face: str) -> None:
        faces[start:end] = [face] * (end - start)

    for m in SUBSCRIPT_RE.finditer(text):
        if _is_compound_label(text, m):
            mark(m.start(), m.end(), "0")
        else:
            mark(m.start(2), m.end(2), "32")
    for m in _CJK_NUMBER_RE.finditer(text):
        mark(m.start(), m.end(), "0")
    for m in _DESCRIPTOR_RE.finditer(text):
        for i in range(m.start(), m.end()):
            if text[i] in "RSEZ":
                faces[i] = "2"
    for m in _ISOTOPE_RE.finditer(text):
        mark(*m.span(m.lastindex), "64")
    for start, end in _charge_spans(text):
        mark(start, end, "64")
        if text[start - 1:start] == "^":
            faces[start - 1] = ""
    runs: list[tuple[str, str]] = []
    for char, face in zip(text, faces):
        if not face:
            continue
        if runs and runs[-1][1] == face:
            runs[-1] = (runs[-1][0] + char, face)
        else:
            runs.append((char, face))
    return runs


def drawn_text(text: str) -> str:
    """The characters :func:`build_formatted_s_xml` writes for *text* (caret markup removed)."""
    return "".join(chunk for chunk, _ in styled_runs(text))


def build_formatted_s_xml(
    text: str,
    font: str = "3",
    size: str = "10",
    color: str = "0",
    italic_font: str | None = None,
) -> str:
    """Build one or more CDXML ``<s>`` elements with correct chemical styling.

    This is the primary text-formatting entry point. It handles:

    1. **Italic prefix** (``n-``, ``tert-``, ``sec-``, ``N-``, …) rendered
       with ``face="2"`` (Italic).
    2. **Subscript digits** after letters/closing-parens rendered with
       ``face="32"`` (Subscript).
    3. **Charges and isotope numbers** rendered with ``face="64"``
       (Superscript), **stereodescriptors** with ``face="2"``.
    4. **Normal formula text** rendered with ``face="96"`` (Formula).

    Parameters
    ----------
    text : str
        The display text for a reagent or chemical name (e.g. ``"n-BuLi"``,
        ``"Cs2CO3"``, ``"Pd2(dba)3"``).
    font : str
        CDXML font id for normal + subscript runs (default ``"3"`` = Arial).
    size : str
        Font size in points (default ``"10"``).
    color : str
        CDXML color id (default ``"0"`` = black).
    italic_font : str or None
        If given, use this font id for the italic prefix run instead of
        *font*. Useful when the italic style lives in a separate font entry.

    Returns
    -------
    str
        Raw XML string of ``<s>`` elements ready to embed inside a ``<t>``
        element.  Example for ``"n-BuLi"``::

            <s font="3" size="10" color="0" face="2">n-</s>
            <s font="3" size="10" color="0" face="96">BuLi</s>

    Notes
    -----
    The function is XML-safe: all text content is escaped via
    ``xml.sax.saxutils.escape``.
    """
    italic_prefix, rest = split_italic_prefix(text)
    ifont = italic_font if italic_font is not None else font

    parts: list[str] = []

    # ---- italic prefix ----
    if italic_prefix:
        parts.append(
            f'<s font="{ifont}" size="{size}" color="{color}" '
            f'face="2">{xml_escape(italic_prefix)}</s>'
        )

    for chunk, face in styled_runs(rest):
        parts.append(f'<s font="{font}" size="{size}" color="{color}" face="{face}">{xml_escape(chunk)}</s>')

    return "".join(parts)


# Backward-compatible aliases (used by scheme_polisher and reaction_from_image).
_build_formatted_s_xml = build_formatted_s_xml
build_subscripted_s_xml = build_formatted_s_xml
_build_subscripted_s_xml = build_formatted_s_xml


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    passed = 0
    failed = 0

    def check(label: str, got, expected):
        global passed, failed
        if got == expected:
            print(f"  PASS  {label}")
            passed += 1
        else:
            print(f"  FAIL  {label}")
            print(f"        expected: {expected!r}")
            print(f"        got:      {got!r}")
            failed += 1

    print("text_formatting.py self-test")
    print("=" * 50)

    # --- needs_subscript ---
    check("needs_subscript('CH3OH')", needs_subscript("CH3OH"), True)
    check("needs_subscript('DMF')", needs_subscript("DMF"), False)
    check("needs_subscript('Et3N')", needs_subscript("Et3N"), True)
    check("needs_subscript('Cs2CO3')", needs_subscript("Cs2CO3"), True)
    check("needs_subscript('80 °C')", needs_subscript("80 °C"), False)
    check("needs_subscript('2 h')", needs_subscript("2 h"), False)
    check("needs_subscript('95%')", needs_subscript("95%"), False)

    # --- split_italic_prefix ---
    check("split_italic_prefix('n-BuLi')", split_italic_prefix("n-BuLi"), ("n-", "BuLi"))
    check("split_italic_prefix('Cs2CO3')", split_italic_prefix("Cs2CO3"), ("", "Cs2CO3"))
    check("split_italic_prefix('tert-BuOH')", split_italic_prefix("tert-BuOH"), ("tert-", "BuOH"))
    check("split_italic_prefix('N-Boc')", split_italic_prefix("N-Boc"), ("N-", "Boc"))

    # --- build_formatted_s_xml ---
    xml_et3n = build_formatted_s_xml("Et3N")
    check("build_formatted_s_xml('Et3N') contains <s>",
          "<s " in xml_et3n, True)
    check("build_formatted_s_xml('Et3N') has subscript face",
          'face="32"' in xml_et3n, True)
    check("build_formatted_s_xml('Et3N') has formula face",
          'face="96"' in xml_et3n, True)

    xml_nbuli = build_formatted_s_xml("n-BuLi")
    check("build_formatted_s_xml('n-BuLi') has italic face",
          'face="2"' in xml_nbuli, True)
    check("build_formatted_s_xml('n-BuLi') italic run contains 'n-'",
          'face="2">n-</s>' in xml_nbuli, True)

    xml_dmf = build_formatted_s_xml("DMF")
    check("build_formatted_s_xml('DMF') — no subscript for plain text",
          'face="32"' in xml_dmf, False)

    # --- aliases ---
    check("build_subscripted_s_xml is build_formatted_s_xml",
          build_subscripted_s_xml is build_formatted_s_xml, True)
    check("_build_formatted_s_xml is build_formatted_s_xml",
          _build_formatted_s_xml is build_formatted_s_xml, True)

    print("=" * 50)
    print(f"Results: {passed} passed, {failed} failed")
    if failed:
        raise SystemExit(1)
    print("All tests passed.")
