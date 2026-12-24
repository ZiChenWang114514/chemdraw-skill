"""text_formatting.py — Shared chemical text formatting for ChemDraw CDXML.

One formatter for the free text of every figure: condition lines, titles,
captions, footnotes, table values and condensed labels. :func:`styled_runs`
splits a text into runs with these ChemDraw face codes:

  - 0  (plain)       — everything not listed below
  - 2  (italic)      — name prefixes (*n*-BuLi, *tert*-butyl, *N*-Boc) and stereodescriptors
  - 32 (subscript)   — atom counts of formulas (K2CO3, Pd2(dba)3), IC50, S_N2, t_1/2
  - 64 (superscript) — charges, isotope numbers, R-group numbers, sp3, unit exponents, powers of ten

A digit is an atom count only when the whole word reads as a formula, so names
such as B3LYP, P450 and C18 stay as typed. ChemDraw's own formula face (96) is
not used: it also lowers the digits of ">20:1", "~2 h" and "±5 °C".

Explicit markup wins over these rules and is not drawn: ``^{...}`` superscript,
``_{...}`` subscript, ``!{...}`` exactly as typed, and the short forms ``SO4^2-``,
``cm^2`` and ``88%^a``.
"""

from __future__ import annotations

import re
from typing import Iterable, Tuple


def xml_escape(data: str) -> str:
    """Escape &, < and > as xml.sax.saxutils.escape does, without that module's import cost."""
    return data.replace("&", "&amp;").replace(">", "&gt;").replace("<", "&lt;")


PLAIN, ITALIC, SUBSCRIPT, SUPERSCRIPT = "0", "2", "32", "64"

# Characters (for use inside [...]) that continue a word: Latin, Greek and Cyrillic letters and digits.
# \w also holds the letters of Chinese, Japanese and Korean, which follow a formula or a unit without a space.
_WORD = (r"A-Za-z0-9_\u00aa\u00b2\u00b3\u00b5\u00b9\u00ba\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02af"
         r"\u0370-\u052f\u2070-\u209c\u2126\u212b")
# Those scripts with their punctuation.
_CJK = r"\u2e80-\ud7af\uf900-\ufaff\uff00-\uffef"

# ---------------------------------------------------------------------------
# Explicit markup
# ---------------------------------------------------------------------------
_MARKUP_RE = re.compile(
    r"(?P<kind>[\^_!])\{(?P<braced>[^{}]*)\}"
    rf"|\^(?P<short>\d*[+\-−](?![{_WORD}])"
    r"|[+\-−]?\d+|[a-z](?:,[a-z])*(?![A-Za-z]))")
_MARKUP_FACES = {"^": SUPERSCRIPT, "_": SUBSCRIPT, "!": PLAIN}
_MASK = "\x00"  # stands for marked-up text while the automatic rules run

# ---------------------------------------------------------------------------
# Formulas: element symbols, group and ligand abbreviations, counts
# ---------------------------------------------------------------------------
_METALS = ("Li|Na|K|Rb|Cs|Be|Mg|Ca|Sr|Ba|Al|Ga|In|Tl|Sn|Pb|Bi|Sc|Ti|V|Cr|Mn|Fe|Co|Ni|Cu|Zn|Y|Zr|Nb|Mo|Tc|"
           "Ru|Rh|Pd|Ag|Cd|La|Ce|Pr|Nd|Sm|Eu|Gd|Tb|Dy|Ho|Er|Tm|Yb|Lu|Hf|Ta|W|Re|Os|Ir|Pt|Au|Hg|Th|U")
_NONMETALS = "H|D|He|B|C|N|O|F|Ne|Si|P|S|Cl|Ar|Ge|As|Se|Br|Kr|Sb|Te|I|Xe"
_GROUPS = (
    "nPr|iPr|nBu|iBu|sBu|tBu|tAm|Pr|Bu|Me|Et|Am|Pent|Hex|Hept|Oct|Ph|Bn|Bz|Ac|Piv|Ts|Ms|Ns|Tf|Cy|Cp\\*|Cp|Vi|"
    "Tol|tol|Mes|mes|Xyl|Dipp|Naph|Np|Fc|Py|py|All|Alloc|Boc|Cbz|Fmoc|Troc|Teoc|TMS|TES|TBS|TIPS|TBDPS|TBDMS|"
    "SEM|MOM|PMB|DMB|Trt|Tr|TBA|TMP|HMDS|pin|Pin|cat|neop|nep|dan|dba|cod|coe|nbd|acac|hfac|bpy|dtbbpy|phen|ppy|"
    "en|dppm|dppe|dppp|dppb|dppf|dcype|binap|BINAP|dme|DME|thf|THF|dmso|DMSO|OAc|OTf|R|Ar|Ln|Nu")
_COUNT = r"(?:\d+\.\d+|[2-9]|[1-9]\d|1[0-4]\d)n?"
# L (ligand) needs a metal, a halide or a bracket before it, and M (metal) opens a formula:
# B3LYP, PM6, MCF7 and HL60 are names.
_FORMULA_RE = re.compile(
    rf"(?:M(?=\d|X|L|[OHFSI]\d|Cl|Br)(?:{_COUNT})?)?"
    rf"(?:(?:{_GROUPS}|{_METALS}|{_NONMETALS}|(?<!O)X"
    rf"|(?:(?<=[MX)\]])|(?<=[A-Z][a-z])|(?<=[Xlr)\]FI]\d))L)(?:{_COUNT})?)*")
# A lone element with a count is a species only for these; C18, F254 and P450 are names, C2 is a position.
_LONE_COUNTS = {"H": {"2"}, "D": {"2"}, "O": {"2", "3"}, "N": {"2", "3"}, "F": {"2"}, "I": {"2", "3"},
                "S": {"8"}, "P": {"4"}, "C": {"60", "70"}}
# Names that would also parse as formulas.
_NAMES = frozenset("U2OS COS7 PC3 PC9 PC12 OP9 BP86 PW91 NOS2 NOS3 PI3K SH3 CB2 CK2 SKOV3 DH5 Cy3 Cy5 Cy7 "
                   "COVID19".split())
# "La0.6Sr0.4CoO3" is one word; the point of "CuSO4.5H2O" separates two.
_WORD_RE = re.compile(r"[A-Za-z0-9\u0370-\u03ff]+(?:\*[A-Za-z0-9]*|(?<=\d)\.(?=\d)(?!\d*H2O)[A-Za-z0-9]+)*")
_R_NUMBER_RE = re.compile(r"(?:R|Ar)(\d)(?!\d)")

# ---------------------------------------------------------------------------
# Charges
# ---------------------------------------------------------------------------
_ANIONS = frozenset("H D F Cl Br I OH HO SH HS CN SCN OCN MeO EtO iPrO tBuO PhO AcO TsO TfO RO ArO CH3O C2H5O C6H5O "
                     "RS MeS CH3S PhS HCOO RCOO CH3COO CF3COO PhCOO OAc OTf OTs OMs e".split())
# A charge ends its token ("K2CO3-mediated" and "A+B" carry none), and the hyphen of
# "Pd-/Cu-catalyzed" or "Ir- and Ni-catalysed" is suspended, not a charge.
_SUSPENDED = (r"(?:\s*[,/]\s*[A-Z][A-Za-z0-9]*-)*(?:\s*/\s*|,?\s+(?:and|or|to)\s+)[A-Z][A-Za-z0-9]*-[a-z]{2}")
_SIGN = rf"(?:\+|[\-−](?!{_SUSPENDED}))(?![{_WORD}(\[\x00])"
_SIGN_RE = re.compile(_SIGN)
# Chinese, Japanese and Korean also write a hyphen or a plus sign straight before the next word, as in
# "K2CO3-mediated", "MeO-benzene" or "Na + liquid ammonia". There a sign is a charge only on an ion that has
# no other reading, or before the word "ion" (not "ionic liquid") or "attack"; ^{...} marks any other.
_SURE_ION_RE = re.compile(
    rf"(?:{_METALS})[2-7]\+|[HD]\+|H3O\+|(?:H|D|Me|Et|Pr|Bu|Ph)4(?:N|P|As|Sb)\+|(?:N|P|As|Sb)(?:H|D|Me|Et|Pr|Bu|Ph)4\+"
    r"|(?:SO[34]|S2O[3-8]|CO3|HPO[34]|C2O4|CrO4|Cr2O7|MoO4|WO4|SiO3|SiF6|MnO4)2[-−]|(?:PO4|AsO4|BO3)3[-−]"
    r"|(?:MnO4|ClO[234]|IO[34]|NO3|HCO3|HSO[34]|H2PO4|I3|BF4|PF6|SbF6|AlCl4)[-−]")
_ION_WORD_RE = re.compile(
    r"(?:[\u9634\u9633\u8ca0\u8d1f\u6b63\u9670\u967d])?[\u79bb\u96e2]\u5b50(?!\u6db2)"
    r"|[\u9670\u967d]?\u30a4\u30aa\u30f3(?!\u6db2)|[\uc74c\uc591]?\uc774\uc628|[\u8fdb\u9032]\u653b|\u653b[\u51fb\u64ca\u6483]")
# The next item of a list of ions ("Cl-, Br-, I-" with the enumeration comma or a word for "and" or "or").
_NEXT_ION_RE = re.compile(r"[\u3001\u548c\u4e0e\u8207\u6216\u53ca]\s*([A-Za-z0-9()\[\]*]+?)([+\-−])(?![A-Za-z0-9(])")
# What a sign stands glued to: a letter, or the enumeration comma.
_GLUED_RE = re.compile(r"[\w\u3001]")
# A mass spectrometry adduct, "[M+H]+", a metal with one kind of ligand, "[Fe(CN)6]", and a metal with ammonia,
# water, cyanide or another ligand of the classical complex ions; "[Ir(cod)Cl]2" is a dimer.
_ION_LIGAND = r"(?:NH3|H2O|OH2|en|bpy|phen|terpy|py|CN|SCN|NCS|S2O3|C2O4|ox|OH|NO2|NO|edta|EDTA)"
_BRACKET_ION_RE = re.compile(
    rf"\d?M(?:[+\-−].*)?|(?:{_METALS})(?:\([^()]*\)|[A-Z][a-z]?)[3-9]"
    rf"|(?:{_METALS})(?=.*{_ION_LIGAND})(?:\({_ION_LIGAND}\)\d?|{_ION_LIGAND}|(?:F|Cl|Br|I)\d?)+")
_ONIUM_RE = re.compile(r"4(?:N|P|As|Sb)$|3(?:S|Se|O|C)$")
_METAL_RE = re.compile(rf"({_METALS})([2-7]?)")
_BRACKET_CHARGE_RE = re.compile(rf"\](\d?{_SIGN})")

# ---------------------------------------------------------------------------
# Isotopes. A glued 11C, 13C or 14C is a label, never a temperature, unless a
# range, a sign or "at" shows that it is one ("10-14C").
# ---------------------------------------------------------------------------
_CARBON_ISOTOPE = (rf"(?<![{_WORD}.])(?<!^[-−])(?<![\s\d][-–−])(?<![\dC] to )(?<!\bat )"
                   r"(?:1[134]|12(?=C/1[34]C)|(?<=1[134]C/)12)C(?![a-z])")
_ISOTOPE_CONTEXT = r"(?=\s*NMR|\{|\]|=|[HO]\d?|\d|\s*(?:label|enriched|satellite)|[-–]label|[-–/]\d+[A-Z]|,\s*\d+\s*MHz)"
_ISOTOPE_RES = tuple(re.compile(p) for p in (
    r"(?:(?<=\[)|(?<=\[U-)|(?<=\[\d\d[A-Z],))(\d{1,3}m?)(?=(?:[A-Z][a-z]?)\d{0,2}[\],])",  # [13C]MeI, [13C,15N]
    rf"(?={_CARBON_ISOTOPE})(\d+)",
    rf"(?<![{_WORD}.])([123])(?=H(?:\s*NMR|\{{|\}}|\s*label|[-–/]\d+[A-Z]|,\s*\d+\s*MHz))",
    rf"(?<![{_WORD}.])([123])(?=H(?:\s*(?:,|and\b|&|[-–−/])\s*\d+[A-Z][a-z]?)+\s*(?:NMR|HMBC|HSQC|HMQC|COSY))",  # 1H and 13C NMR
    rf"(?<![{_WORD}.])(\d{{1,3}})(?=(?:Li|Na|Al|V|Cr|Co|Cu|Ga|Rh|Ag|Cd|Te|Xe|Hg|Pb)\s*NMR)",
    rf"(?<![{_WORD}.])(10|11|15|17|18|19|29|31|77|119|195)(?=(?:B|N|O|F|Si|P|Se|Sn|Pt){_ISOTOPE_CONTEXT})",
))

# ---------------------------------------------------------------------------
# Units with exponents, powers of ten, hybrid orbitals, hapticity
# ---------------------------------------------------------------------------
_UNIT = (r"(?:[kmcdnpfµμ]?(?:mol|m|g|L|l|s|A|W|V|J|Pa|M|eq|C|F|S|N)|K|h|min|d|[kMG]?Hz|k?eV|k?cal|m?bar|atm|Å|"
         r"m?[AW]h|equiv|Ω|photons?)")
_EXPONENT_RE = re.compile(rf"(?<![A-Za-zÅΩµμ])({_UNIT})([-−]?[1-4])(?![{_WORD}]|\.\d|\s+\1\b)")
_LENGTH_RE = re.compile(r"(?:[cmnpdkµμ]?m|Å)")
_AFTER_UNIT = re.compile(rf"(?:^|[\d\s/(·.×]){_UNIT}(?:[-−]?\d|\x00+)?[\s·./]*$")
_AFTER_NUMBER = re.compile(r"(?:\d\s?|/\s?|%\s|\x00\s?)$")
_POWER_RE = re.compile(
    rf"(?:(?<=[×·])|(?<=[×·]\s)|(?<=\dx)|(?<=\dx\s)|(?<=\sx\s))10([-−]\d{{1,2}})(?![{_WORD}])"
    rf"|(?<![{_WORD}.])10([-−]\d)(?=\s*(?:M|mol|mbar|Torr|Pa|S\s*cm|s[-−]1)(?![{_WORD}]))")
_SUPERSCRIPT_RES = (
    re.compile(r"(?<![A-Za-z])C?sp([1-3])(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z])sp([1-3])d([1-3])?(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])[ηκ](\d)(?!\d)"),
)
# Subscripts that are not atom counts.
_SUBSCRIPT_RES = (
    re.compile(r"(?<![A-Za-z0-9])(?:IC|EC|LD|LC|GI|CC|DC|ED|ID|TD|MIC)(50|90|99)(?!\d)"),
    re.compile(r"(?<![A-Za-z0-9])S([NE])(?:[12]'?|Ar|i)(?![A-Za-z0-9])"),
    re.compile(rf"(?<![A-Za-z0-9])[tE](1/2)(?![{_WORD}/])"),
    re.compile(r"(?<![A-Za-z0-9])k([HD])/k([HD])(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])C(n)H(2?n(?:[+\-−]\d)?)"),
    re.compile(r"(?<=-)d(\d{1,2})(?![A-Za-z0-9])"),  # DMSO-d6
    re.compile(r"(?<=[·•])\s*[nx]H(2)O(?![A-Za-z0-9])"),  # RhCl3 with x H2O
)
_DESCRIPTOR_RE = re.compile(
    r"(?<![A-Za-z])\((?:\d*[a-z]?[RSEZ])(?:,\s*\d*[a-z]?[RSEZ])*\)"
    rf"|(?<![{_WORD}/])(?:E/Z|Z/E|R/S)(?![{_WORD}/])")

# ---------------------------------------------------------------------------
# Italic prefixes of organic nomenclature: prefix -> what must follow it.
# ---------------------------------------------------------------------------
_ALKYL = r"(?=(?:Pr|Bu|Am|Pent|Hex|Hept|Oct|Non|Dec|C\d|prop|but|pent|hex|hept|oct|non|dec|undec|dodec|amyl|alk))"
_NAME = r"(?=[A-Za-z0-9(])(?!(?:type|value|block|group|factor|shaped|rate|doped|rich|bound|cent|donor|atom|termin|hetero|ligand|Markovnikov)"
_ARENE = _NAME + r"|n\b)(?=[A-Za-z(]{2}|[A-Z(])"
_DESCRIBED = _NAME + r"|[A-Z][a-z]?\b)"
# A heteroatom locant needs a group or a name after it: C-H, N-H and C-N are bonds.
_LOCANT = (_NAME + rf"|(?!(?:Ac|Pr|Ts|Np)\b)(?:{_METALS}|{_NONMETALS})(?![A-Za-z0-9]))")
_ITALIC_RULES: dict[str, str] = {
    "tert-": _NAME + ")", "sec-": _NAME + ")", "iso-": _NAME + ")",
    "n-": _ALKYL, "t-": _ALKYL, "s-": r"(?:" + _ALKYL + r"|(?=cis|trans))", "i-": _ALKYL,
    "o-": _ARENE, "m-": _ARENE, "p-": _ARENE,
    "cis-": _NAME + ")", "trans-": _NAME + ")", "rac-": _NAME + ")", "meso-": _NAME + ")",
    "syn-": _NAME + ")", "anti-": _NAME + ")", "exo-": _NAME + ")", "endo-": _NAME + ")",
    "R-": _DESCRIBED, "E-": _DESCRIBED, "Z-": _DESCRIBED,
    "N-": _LOCANT, "O-": _LOCANT, "S-": _LOCANT, "P-": _LOCANT, "C-": _NAME + r")(?=[a-z])",
}
ITALIC_PREFIXES: list[str] = list(_ITALIC_RULES)
# The same prefixes before a Chinese name; a heteroatom locant needs an alkyl, aryl or acyl stem after it.
_CJK_PREFIX = (r"(?:tert|sec|cis|trans|rac)-(?=[\u4e00-\u9fff])"
               r"|(?:[NOS]'?,)*[NOS]'?-(?=[\u4e8c\u4e09]?[\u7532\u4e59\u4e19\u4e01\u82ef\u70f7\u82b3\u9170])")
_ITALIC_RE = re.compile(
    r"(?:(?<![^\s,;/(\[{+·•:\-–\x00" + _CJK + r"])|(?<=O)(?=[nsti]-))"
    r"(?:(?:[NOSCP]'?,)+[NOSCP]'?-(?=[A-Za-z(])|" + _CJK_PREFIX + "|"
    + "|".join(re.escape(prefix) + rule for prefix, rule in _ITALIC_RULES.items()) + ")")

# Notation used in reaction conditions: temperature, room temperature, times.
# The number must not be glued to a preceding word character, so formulas such
# as "H2C" or "C10H21Br" are never read as temperatures.
# ---------------------------------------------------------------------------
_TEMPERATURE_RE = re.compile(rf"(?<![{_WORD}.])([-−]?\d+(?:\.\d+)?)(\s*)(°|deg(?:rees?)?\.?)?\s*C(?!\w)")
_CARBON_ISOTOPE_RE = re.compile(_CARBON_ISOTOPE)
# What follows a bare "C" that means carbon, coulombs or a battery rate: "2 C–C bonds", "0.1 C passed".
_CARBON_AFTER_RE = re.compile(
    r"-(?!\d|rt\b)|(?!\s+(?:DMF|DMSO|DMA|DME|DCE|DCM|THF|TFA|NMP|HFIP)\b)\s*[A-Z]{2}|\s*[-–—=≡]\s*[A-Z]"
    r"|\s+(?:atom|bond|rate|passed|unit|cent|chain|signal|peak|site|position|nucle)")
_ROOM_TEMP_RE = re.compile(rf"(?<![{_WORD}])(?:r\.t\.|RT(?!-[A-Z])|room\s+temp(?:erature)?\.?)(?![{_WORD}])")
_HOURS_RE = re.compile(rf"(?<![{_WORD}.])(\d+(?:\.\d+)?)\s*(?:hrs?|hours?)(?![{_WORD}])")
_MINUTES_RE = re.compile(rf"(?<![{_WORD}.])(\d+(?:\.\d+)?)\s*(?:mins|minutes?)(?![{_WORD}])")


def _temperature(m: re.Match) -> str:
    number, space, degree = m.groups()
    if not degree:
        text = m.string
        rate = not space and ("." in number or text[:m.start()].endswith("C/")
                              or re.match(r"/\d+(?:\.\d+)?C(?![A-Za-z])", text[m.end():]))  # 0.2C, 0.5C/1C
        if rate or _CARBON_ISOTOPE_RE.match(text, m.start()) or _CARBON_AFTER_RE.match(text, m.end()):
            return m.group(0)
    return f"{number} °C"


def normalize_condition_text(text: str) -> str:
    """Write temperatures, room temperature and times the way papers do.

    "80 C" / "80C" / "80 deg C" -> "80 °C"; "RT" / "r.t." / "room temperature"
    -> "rt"; "12 hr" / "12 hours" -> "12 h"; "30 mins" -> "30 min". Anything
    else, including formulas, isotope labels ("[13C]MeI"), carbon counts and text
    inside explicit markup, is returned unchanged, and the result is stable when
    normalised again.
    """
    out, at = [], 0
    for m in [*_MARKUP_RE.finditer(text), None]:
        piece = text[at:m.start() if m else len(text)]
        piece = _ROOM_TEMP_RE.sub("rt", piece)
        piece = _TEMPERATURE_RE.sub(_temperature, piece)
        piece = _HOURS_RE.sub(lambda n: f"{n.group(1)} h", piece)
        out.append(_MINUTES_RE.sub(lambda n: f"{n.group(1)} min", piece))
        if m:
            out.append(m.group(0))
            at = m.end()
    return "".join(out)


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def _is_formula(text: str, start: int, end: int, joined: bool) -> bool:
    """Whether text[start:end] reads as a formula; ``joined`` when a bracket or isotope adjoins it."""
    body = text[start:end]
    if body in _NAMES or not _FORMULA_RE.fullmatch(text, start, end):
        return False
    lone = re.fullmatch(r"([A-Z])(\d+)", body)
    if not lone or (joined and lone[1] != "D"):
        return True
    return lone[2] in _LONE_COUNTS.get(lone[1], ())


def _before_ion(text: str, end: int) -> bool:
    """Whether a list goes on at ``end`` with an item whose own sign is a charge."""
    item = _NEXT_ION_RE.match(text, end)
    return bool(item) and (not _GLUED_RE.match(text, item.end()) or bool(
        _SURE_ION_RE.fullmatch(text, item.start(1), item.end()) or _ION_WORD_RE.match(text, item.end())
        or _before_ion(text, item.end())))


def _is_bracket_ion(text: str, close: int, sign: re.Match) -> bool:
    """Whether the sign after the square bracket closed at ``close``, and a digit before it, is its charge."""
    if not _GLUED_RE.match(text, sign.end()):
        return True
    if _numeric_bracket(text, close):  # [2]-rotaxane
        return False
    opened, depth = close, 0
    while opened >= 0:
        depth += {"]": 1, "[": -1}.get(text[opened], 0)
        if not depth:
            break
        opened -= 1
    return bool(_ION_WORD_RE.match(text, sign.end()) or _before_ion(text, sign.end()) or _BRACKET_ION_RE.fullmatch(text, opened + 1, close))


def _charge_after(text: str, start: int, end: int) -> re.Match | None:
    """The sign after text[start:end] when it is the charge of that word."""
    sign = _SIGN_RE.match(text, end)
    if not sign or not _GLUED_RE.match(text, sign.end()):
        return sign
    if text[start - 1:start] == "]" and end - start == 1 and text[start].isdigit():
        return sign if _is_bracket_ion(text, start - 1, sign) else None
    return sign if (_SURE_ION_RE.fullmatch(text, start, sign.end()) or _ION_WORD_RE.match(text, sign.end())
                    or _before_ion(text, sign.end())) else None


def _numeric_bracket(text: str, close: int) -> bool:
    """Whether the bracket closed at ``close`` holds only a number, as in a citation or a list mark."""
    opened = max(text.rfind("(", 0, close), text.rfind("[", 0, close))
    return opened < 0 or not re.search(r"[A-Za-z]", text[opened:close])


def _style_words(text: str, mark, ambiguous: list) -> None:
    """Mark the atom counts, R-group numbers and charges of every word."""
    for word in _WORD_RE.finditer(text):
        start, end = word.span()
        sign = _charge_after(text, start, end)
        if (not sign and re.search(r"(?<!\d)[2-9]?\d[234]$", word[0]) and _SIGN_RE.match(text, end)
                and len(re.findall(r"[A-Z]", word[0])) != 1):
            ambiguous.append(text[start:end + 1])  # a count, or a count and a charge
        before = text[start - 1] if start else ""
        lead = re.match(r"\d+(?:\.\d+(?=[A-Z]))?", word[0])
        body = start + (lead.end() if lead else 0)
        closes = before in (")", "]") and bool(before) and not _numeric_bracket(text, start - 1)
        if closes and lead and body < end:
            mark(start, body, SUBSCRIPT)
        if body == end:  # digits only: a count or a charge after a bracket
            if not closes:
                continue
            digits = word[0]
            if sign and before == "]" and len(digits) == 1:
                mark(start, sign.end(), SUPERSCRIPT)  # [Fe(CN)6]3-
                continue
            split = end - 1 if sign and len(digits) > 1 and digits[-1] in "234" else end
            mark(start, split, SUBSCRIPT)
            if not sign and before == "]" and len(digits) == 1 and _SIGN_RE.match(text, end):
                ambiguous.append(text[max(text.rfind("[", 0, start), 0):end + 1])  # a dimer, or a charge
            if sign:
                mark(split, sign.end(), SUPERSCRIPT)  # Fe(CN)63-
            continue
        isotope = bool(lead) and text[start:body] in ("2", "11", "13", "14", "15") and before == "["
        joined = closes or isotope or text[end:end + 1] in ("(", "[") and bool(text[end:end + 1])
        name = text[body:end]
        tail = re.search(r"(?:([A-Z][a-z]?)|[a-z*])(\d+)$", name)
        if sign and before not in (")", "]"):
            metal = _METAL_RE.fullmatch(name)
            if metal and sign[0] == "+":
                mark(body + len(metal[1]), sign.end(), SUPERSCRIPT)  # Fe3+, Na+
                continue
            if name in ("S2", "Se2", "Te2") and sign[0] != "+":
                mark(end - 1, sign.end(), SUPERSCRIPT)
                continue
        if sign and not tail and name in _ANIONS and (
                before not in (")", "]", "-") or re.search(r"\[\d+[A-Z][a-z]?\]$", text[:start])):
            mark(end, sign.end(), SUPERSCRIPT)  # Cl-, MeO-, [18F]F-
        elif sign and sign[0] == "+" and (_ONIUM_RE.search(name) or not tail and re.match(r"C\d+H\d+", name)) and (
                _is_formula(text, body, end, True)):
            mark(end, sign.end(), SUPERSCRIPT)  # Bu4N+, C9H11BrN+
        if not tail:
            if not re.search(r"\d", name):
                continue
        elif sign:
            element, digits = tail.groups()
            carbon = element in ("C", "H", "D")
            split = end - 1 if len(digits) > 1 and digits[-1] in "234" and not carbon else end
            if len(digits) > 2 and split == end:
                ambiguous.append(text[start:sign.end()])
            if _is_formula(text, body, split, True) and not (carbon and not _is_formula(text, body, split, joined)):
                mark(split, sign.end(), SUPERSCRIPT)  # SO42-, PtCl62-, NH4+
                end, joined = split, True
        numbers = [m.span(1) for m in _R_NUMBER_RE.finditer(text, body, end)]
        alone = len(numbers) == 1 and _R_NUMBER_RE.fullmatch(text, body, end)
        if numbers and (alone or any(text[a:b] == "1" for a, b in numbers)):
            for a, b in numbers:
                mark(a, b, SUPERSCRIPT)  # R1, NR1R2
            rest = _R_NUMBER_RE.sub(lambda m: m[0][:-1], text[body:end])
            if not _is_formula(rest, 0, len(rest), True):
                continue
        elif numbers or _is_formula(text, body, end, joined):
            numbers = []
        else:
            continue
        for m in re.finditer(r"\d+(?:\.\d+)?n?", text[body:end]):
            if (body + m.start(), body + m.end()) not in numbers:
                mark(body + m.start(), body + m.end(), SUBSCRIPT)


def _is_exponent(text: str, m: re.Match) -> bool:
    """Whether the number after a unit symbol is its exponent: cm2, h-1, mol-1."""
    unit, power = m.groups()
    before = text[:m.start()]
    after_unit = bool(_AFTER_UNIT.search(before))
    if power.isdigit():
        return power in "23" and bool(_LENGTH_RE.fullmatch(unit)) and (
            len(unit) > 1 or after_unit or bool(_AFTER_NUMBER.search(before)))
    if unit in ("h", "min", "d") and (power[1:] != "1" or re.match(r"\s+(?:h|min|d|days?)\b", text[m.end():])):
        return False  # "1 h-2 h" is a range
    if unit == "cm" and power[1:] == "1":
        return True  # "IR (KBr, cm-1)"
    if unit in tuple("ACFSNVWKL"):
        return after_unit or before.endswith("/")
    return after_unit or bool(_AFTER_NUMBER.search(before)) or (before.endswith("(") and unit in ("h", "s", "min"))


def _faces(text: str) -> tuple[list[str], list[str]]:
    """A face for every character ("" for markup that is not drawn) and the ambiguous charges."""
    faces = [PLAIN] * len(text)
    masked = text
    fixed: list[tuple[int, int, str]] = []
    for m in _MARKUP_RE.finditer(text):
        group = "braced" if m["kind"] else "short"
        fixed += [(m.start(), m.end(), ""), (*m.span(group), _MARKUP_FACES[m["kind"] or "^"])]
        masked = masked[:m.start()] + _MASK * (m.end() - m.start()) + masked[m.end():]

    def mark(start: int, end: int, face: str) -> None:
        faces[start:end] = [face] * (end - start)

    ambiguous: list[str] = []
    _style_words(masked, mark, ambiguous)
    for m in _BRACKET_CHARGE_RE.finditer(masked):
        if _is_bracket_ion(masked, m.start(), _SIGN_RE.match(masked, m.end() - 1)):
            mark(*m.span(1), SUPERSCRIPT)
    for m in _EXPONENT_RE.finditer(masked):
        if _is_exponent(masked, m):
            mark(*m.span(2), SUPERSCRIPT)
    for patterns, face in ((_ISOTOPE_RES, SUPERSCRIPT), ((_POWER_RE, *_SUPERSCRIPT_RES), SUPERSCRIPT),
                           (_SUBSCRIPT_RES, SUBSCRIPT)):
        for pattern in patterns:
            for m in pattern.finditer(masked):
                if face == SUBSCRIPT:
                    mark(*m.span(), PLAIN)  # the 2 of SN2 is no atom count
                for n in range(1, pattern.groups + 1):
                    if m[n]:
                        mark(*m.span(n), face)
    for m in _DESCRIPTOR_RE.finditer(masked):
        for i in range(m.start(), m.end()):
            if masked[i] in "RSEZ":
                faces[i] = ITALIC
    for m in _ITALIC_RE.finditer(masked):
        mark(*m.span(), ITALIC)
    for start, end, face in fixed:
        mark(start, end, face)
    return faces, ambiguous


def styled_runs(text: str) -> list[tuple[str, str]]:
    """Split *text* into ``(characters, face)`` runs; markup characters are dropped."""
    runs: list[tuple[str, str]] = []
    for char, face in zip(text, _faces(text)[0]):
        if not face:
            continue
        if runs and runs[-1][1] == face:
            runs[-1] = (runs[-1][0] + char, face)
        else:
            runs.append((char, face))
    return runs


def drawn_text(text: str) -> str:
    """The characters :func:`build_formatted_s_xml` writes for *text* (markup removed)."""
    return "".join(chunk for chunk, _ in styled_runs(text))


def ambiguous_charge_warnings(texts: Iterable[str]) -> list[str]:
    """One warning for each charge whose digits can be split in more than one way, such as "B12H122-"."""
    found = dict.fromkeys(token for text in texts for token in _faces(text)[1])
    return [f"The charge of {token!r} can be read in more than one way; write it with a caret, "
            "for example B12H12^2-." for token in found]


def needs_subscript(text: str) -> bool:
    """Whether *text* contains digits that are drawn as subscripts, such as atom counts.

    Temperatures, times, percentages, names (``"B3LYP"``) and isotope labels have
    none; a line that mixes them with formulas (``"K2CO3, DMF, 80 °C"``) has.
    """
    return any(face == SUBSCRIPT for _, face in styled_runs(text))


# Private-name alias for callers that import ``_needs_subscript``.
_needs_subscript = needs_subscript


def split_italic_prefix(text: str) -> Tuple[str, str]:
    """Split *text* into ``(italic_prefix, remainder)``; the prefix is "" when it has none.

    Examples::

        >>> split_italic_prefix("n-BuLi")
        ('n-', 'BuLi')
        >>> split_italic_prefix("C-H activation")
        ('', 'C-H activation')
    """
    m = _ITALIC_RE.match(text)
    return (m[0], text[m.end():]) if m else ("", text)


_split_italic_prefix = split_italic_prefix  # backward-compat alias


def build_formatted_s_xml(
    text: str,
    font: str = "3",
    size: str = "10",
    color: str = "0",
    italic_font: str | None = None,
) -> str:
    """The CDXML ``<s>`` elements of *text*, one for each run of :func:`styled_runs`.

    ``font``, ``size`` (points) and ``color`` are CDXML ids and values;
    ``italic_font`` names another font entry for the italic runs. The text is
    XML-escaped. Example for ``"n-BuLi"``::

        <s font="3" size="10" color="0" face="2">n-</s>
        <s font="3" size="10" color="0" face="0">BuLi</s>
    """
    return "".join(
        f'<s font="{italic_font if italic_font is not None and face == ITALIC else font}" size="{size}" '
        f'color="{color}" face="{face}">{xml_escape(chunk)}</s>'
        for chunk, face in styled_runs(text))


# Backward-compatible aliases (used by scheme_polisher and reaction_from_image).
_build_formatted_s_xml = build_formatted_s_xml
build_subscripted_s_xml = build_formatted_s_xml
_build_subscripted_s_xml = build_formatted_s_xml


def broken_lines(lines: list[str], line_chars: int | None) -> list[str]:
    """Break each condition line longer than ``line_chars``; the text is unchanged.

    A line breaks after a comma or semicolon or before "(", and a part that is still too long between
    two words, but not between a number and its unit.
    """
    if not line_chars:
        return lines
    out: list[str] = []
    for line in lines:
        current = ""
        parts = re.split(r"(?:(?<=[,;]) | (?=\())(?![^{]*\})", line)
        for part in [word for part in parts for word in
                     (re.split(r"(?<=[A-Za-z]) (?=[A-Za-z])(?![^{]*\})", part) if len(part) > line_chars else [part])]:
            candidate = f"{current} {part}" if current else part
            if current and len(candidate) > line_chars:
                out.append(current)
                current = part
            else:
                current = candidate
        out.append(current)
    return out
