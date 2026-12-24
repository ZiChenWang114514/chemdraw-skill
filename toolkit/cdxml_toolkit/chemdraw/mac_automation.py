"""ChemDraw for macOS automation through AppleScript.

ChemDraw for Windows is driven through COM (``ChemDraw.Application``).  ChemDraw
for macOS has no COM server, but it ships an AppleScript dictionary
(``ChemDraw.sdef``) with ``open``, ``save ... in ... as``, ``close``, ``quit``
and selection properties such as ``SMILES``.  This module wraps those commands
behind the same open -> save as -> close -> quit sequence the COM code uses, so
native renders and format conversions come from ChemDraw itself on macOS too.

Every call goes through ``osascript`` in a subprocess with a timeout.  The first
call asks macOS for Automation permission (System Settings > Privacy & Security
> Automation); a denied permission is reported with a stable error code.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from functools import lru_cache
import html
import json
import logging
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Iterable, Optional
from xml.etree import ElementTree

from ..runtime_support.resource_lock import native_resource_lock

logger = logging.getLogger(__name__)


BUNDLE_IDS = (
    "com.revvity.ChemDraw",
    "com.perkinelmer.ChemDraw",
    "com.cambridgesoft.ChemDraw",
)

# AppleScript ``save ... as`` type names (CFBundleTypeName in ChemDraw's
# Info.plist), keyed by output extension.
SAVE_TYPES = {
    ".cdx": "ChemDraw",
    ".cdxml": "ChemDraw XML",
    ".png": "PNG",
    ".svg": "Scalable Vector Graphics (SVG)",
    ".pdf": "PDF",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".gif": "GIF",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".bmp": "BMP",
    ".eps": "Encapsulated PostScript",
    ".mol": "MDL Molfile V2000",
    ".sdf": "MDL SDfile V2000",
    ".rxn": "Reaction Molfile V2000 (RXN)",
    ".cml": "Chemical Markup Language (CML)",
    ".skc": "ISIS/Sketch (SKC)",
    ".tgf": "Transportable Graphics (TGF)",
}

# Style sheets and stationery, which ChemDraw opens as new untitled documents.
STATIONERY_SUFFIXES = {".cds", ".cts"}

# How long a quitting ChemDraw may take to exit before it is terminated.
QUIT_TIMEOUT_SECONDS = 15

# Caption ChemDraw writes instead of a name when Struct=Name fails.
UNNAMED_CAPTION_PREFIX = "A name could not be generated"

# Native PNG export resolution of ChemDraw for macOS.
NATIVE_PNG_DPI = 300

# Name to Structure finishes in about a second; longer means an alert is waiting.
NAME_TIMEOUT_SECONDS = 15
# How long a converted name may take to save; ChemDraw's "not recognized" alert
# blocks the save, so a rejected name fails after this instead of the whole timeout.
NAME_CONVERSION_SECONDS = 5

# How long a ChemDraw run waits for another worker's run to finish.
NATIVE_LOCK_TIMEOUT_SECONDS = 300

_NOT_AUTHORIZED = (-1743, -10004)
_NOT_RUNNING = (-600, -609)
_TIMED_OUT = (-1712,)

# Windows fonts common in ChemDraw documents, with installed macOS equivalents in
# order of preference.  ChemDraw for macOS shows a blocking "font is not
# available" alert when a document names a missing font, which stalls
# automation, so staged copies name an installed font instead.
FONT_EQUIVALENTS = {
    "simsun": ("Songti SC", "STSong", "PingFang SC"),
    "nsimsun": ("Songti SC", "STSong", "PingFang SC"),
    "\u5b8b\u4f53": ("Songti SC", "STSong", "PingFang SC"),
    "\u65b0\u5b8b\u4f53": ("Songti SC", "STSong", "PingFang SC"),
    "simhei": ("Heiti SC", "STHeiti", "PingFang SC"),
    "\u9ed1\u4f53": ("Heiti SC", "STHeiti", "PingFang SC"),
    "microsoft yahei": ("PingFang SC", "Heiti SC"),
    "microsoft yahei ui": ("PingFang SC", "Heiti SC"),
    "\u5fae\u8f6f\u96c5\u9ed1": ("PingFang SC", "Heiti SC"),
    "dengxian": ("PingFang SC", "Heiti SC"),
    "\u7b49\u7ebf": ("PingFang SC", "Heiti SC"),
    "kaiti": ("Kaiti SC", "STKaiti"),
    "kaiti_gb2312": ("Kaiti SC", "STKaiti"),
    "\u6977\u4f53": ("Kaiti SC", "STKaiti"),
    "fangsong": ("STFangsong", "Songti SC"),
    "fangsong_gb2312": ("STFangsong", "Songti SC"),
    "\u4eff\u5b8b": ("STFangsong", "Songti SC"),
    "mingliu": ("LiSong Pro", "Songti TC"),
    "pmingliu": ("LiSong Pro", "Songti TC"),
    "\u7d30\u660e\u9ad4": ("LiSong Pro", "Songti TC"),
    "\u65b0\u7d30\u660e\u9ad4": ("LiSong Pro", "Songti TC"),
    "microsoft jhenghei": ("PingFang TC", "Heiti TC"),
    "ms gothic": ("Hiragino Sans", "Osaka"),
    "ms mincho": ("Hiragino Mincho ProN", "Osaka"),
    "malgun gothic": ("Apple SD Gothic Neo", "AppleGothic"),
    "times new roman": ("Times New Roman", "Times"),
    "arial": ("Arial", "Helvetica"),
    "calibri": ("Helvetica Neue", "Helvetica"),
    "segoe ui": ("Helvetica Neue", "Helvetica"),
    "tahoma": ("Tahoma", "Helvetica Neue", "Helvetica"),
    "verdana": ("Verdana", "Helvetica"),
    "cambria": ("Times New Roman", "Times"),
    "cambria math": ("STIX Two Math", "Times New Roman", "Times"),
    "courier new": ("Courier New", "Courier"),
    "consolas": ("Menlo", "Courier"),
    "symbol": ("Symbol",),
}
_CJK_FALLBACKS = ("PingFang SC", "Songti SC", "Heiti SC", "Arial Unicode MS")
_LATIN_FALLBACKS = ("Helvetica", "Arial")
_LATIN_CHARSETS = {"iso-8859-1", "x-mac-roman", "windows-1252", "ascii", "us-ascii", ""}
_FONT_ELEMENT = re.compile(r"<font\b[^>]*>", re.I)
_ATTRIBUTE = re.compile(r'(\b[\w:-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')

_OPEN_DOCUMENT = '''
on posixFile(p)
  return POSIX file p
end posixFile

on findDocument(srcPath)
  tell application id "@BUNDLE_ID@"
    repeat 200 times
      repeat with d in documents
        try
          set f to file of d
          if f is not missing value and (POSIX path of f) is srcPath then return contents of d
        end try
      end repeat
      delay 0.05
    end repeat
  end tell
  error "ChemDraw did not open the document" number 1001
end findDocument
'''

# One generic script runs a list of steps on a document.  Paths and menu names
# are passed as data (argv), never as script source.  The bundle identifier is
# compiled in as a literal (validated by ``_steps_script``) because ChemDraw's
# own terms such as ``menu item`` only compile inside a literal application tell.
#   hide                          hide ChemDraw again when done (opening a document
#                                 shows it; menu commands need it visible meanwhile)
#   select-all                    Edit > Select All
#   menu <menu> <item>            run a ChemDraw menu command on the document
#   menu-nowait <menu> <item>     send a menu command without waiting for its reply
#                                 (a modal alert would block the reply)
#   export <new path> <type>      save to a fresh path and wait for its contents
#   save <path> <type>            save a copy in the given format
#   save-within <s> <path> <type> save, failing with -1712 after <s> seconds (an
#                                 alert left by menu-nowait blocks the save)
#   query                         append SMILES, formula, weights and elemental
#                                 analysis of the selection
_STEPS_SCRIPT = '''use framework "AppKit"
use scripting additions
''' + _OPEN_DOCUMENT + '''
on hideApplication()
  repeat with runningApp in (current application's NSRunningApplication's runningApplicationsWithBundleIdentifier:"@BUNDLE_ID@")
    runningApp's hide()
  end repeat
end hideApplication

on awaitNewOutput(p)
  set manager to current application's NSFileManager's defaultManager()
  set lastSize to 0
  set steady to 0
  -- Python bounds the whole operation. Wait for a new nonempty file to settle.
  repeat
    set attrs to manager's attributesOfItemAtPath:p |error|:(missing value)
    if attrs is not missing value then
      set n to (attrs's fileSize()) as real
      if n > 0 and n = lastSize then
        set steady to steady + 1
        if steady is greater than or equal to 2 then return
      else
        set steady to 0
      end if
      set lastSize to n
    end if
    delay 0.1
  end repeat
end awaitNewOutput

on run argv
  set srcPath to item 1 of argv
  set srcFile to POSIX file srcPath
  set answers to {}
  set hideWhenDone to false
  tell application id "@BUNDLE_ID@"
    -- ChemDraw can open the file without returning from the open Apple event.
    -- The exact staged path below confirms which document is ready before any edits.
    ignoring application responses
      open srcFile
    end ignoring
    set doc to my findDocument(srcPath)
    try
      set i to 2
      repeat while i is less than or equal to (count of argv)
        set step to item i of argv
        if step is "hide" then
          set hideWhenDone to true
          set i to i + 1
        else if step is "select-all" then
          do menu item "Select All" of menu "Edit"
          set i to i + 1
        else if step is "menu" then
          do menu item (item (i + 2) of argv) of menu (item (i + 1) of argv)
          set i to i + 3
        else if step is "menu-nowait" then
          ignoring application responses
            do menu item (item (i + 2) of argv) of menu (item (i + 1) of argv)
          end ignoring
          set i to i + 3
        else if step is "save-within" then
          set outFile to my posixFile(item (i + 2) of argv)
          with timeout of ((item (i + 1) of argv) as integer) seconds
            save doc in outFile as (item (i + 3) of argv)
          end timeout
          set i to i + 4
        else if step is "export" then
          set p to item (i + 1) of argv
          if ((current application's NSFileManager's defaultManager()'s fileExistsAtPath:p) as boolean) then error "Export destination already exists" number 1002
          set outFile to my posixFile(p)
          set fileType to item (i + 2) of argv
          ignoring application responses
            save doc in outFile as fileType
          end ignoring
          my awaitNewOutput(p)
          set i to i + 3
        else if step is "save" then
          set outFile to my posixFile(item (i + 1) of argv)
          save doc in outFile as (item (i + 2) of argv)
          set i to i + 3
        else if step is "query" then
          set end of answers to (SMILES of selection of doc)
          set end of answers to (Molecular Formula of selection of doc)
          set end of answers to ((Molecular Weight of selection of doc) as text)
          set end of answers to ((Exact Mass of selection of doc) as text)
          set end of answers to (Elemental Analysis of selection of doc)
          set i to i + 1
        else
          error "Unknown step " & step number 1002
        end if
      end repeat
    on error errorMessage number errorNumber
      -- Behind a modal alert (-1712) close would block as well.
      if errorNumber is not -1712 then close doc saving no
      if hideWhenDone then my hideApplication()
      error errorMessage number errorNumber
    end try
    ignoring application responses
      close doc saving no
    end ignoring
  end tell
  if hideWhenDone then my hideApplication()
  set AppleScript's text item delimiters to (character id 31)
  return answers as text
end run
'''


# The reason name conversion is refused while the user's own ChemDraw is open; it
# crosses the ChemScript bridge as text, where callers recognise it.
NAME_CONVERSION_IN_USE = "ChemDraw is already open; name conversion only runs in a ChemDraw the toolkit starts"


class MacAutomationError(RuntimeError):
    """ChemDraw for macOS automation failure with a stable public error code."""

    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.public_message = message


def is_macos() -> bool:
    return sys.platform == "darwin"


def _bundle_from_executable(path: Path) -> Optional[Path]:
    for parent in (path, *path.parents):
        if parent.suffix == ".app":
            return parent
    return None


def query_number(text: str) -> Optional[float]:
    """A weight or mass from the ``query`` step (AppleScript writes the locale's decimal comma)."""
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return None


def find_application() -> Optional[Path]:
    """Return the ChemDraw ``.app`` bundle, honouring ``CHEMDRAW_EXE``."""
    configured = os.environ.get("CHEMDRAW_EXE")
    if configured:
        bundle = _bundle_from_executable(Path(configured).expanduser())
        # A path that points nowhere means "no ChemDraw here", as on Windows: never fall back
        # to the installed ChemDraw, which may be the user's own open copy.
        return bundle if bundle is not None and bundle.is_dir() else None
    roots = [Path("/Applications"), Path.home() / "Applications"]
    for root in roots:
        try:
            candidates = sorted(root.glob("ChemDraw*.app"), reverse=True)
        except OSError:
            continue
        for candidate in candidates:
            if (candidate / "Contents" / "Info.plist").is_file():
                return candidate
    for bundle_id in BUNDLE_IDS:
        try:
            found = subprocess.run(
                ["mdfind", f"kMDItemCFBundleIdentifier == '{bundle_id}'"],
                capture_output=True, encoding="utf-8", timeout=10, check=False,
            ).stdout.split("\n")
        except (OSError, subprocess.SubprocessError):
            continue
        for line in found:
            if line.endswith(".app") and Path(line).is_dir():
                return Path(line)
    return None


def find_executable() -> Optional[Path]:
    bundle = find_application()
    if bundle is None:
        return None
    info = application_info(bundle)
    executable = bundle / "Contents" / "MacOS" / info.get("CFBundleExecutable", "ChemDraw")
    return executable if executable.is_file() else None


def application_info(bundle: Path) -> dict:
    try:
        with (bundle / "Contents" / "Info.plist").open("rb") as handle:
            return plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException):
        return {}


# A bundle identifier is interpolated into AppleScript source and passed to ``open``
# and ``lsappinfo``; anything outside this pattern could inject script text.
_BUNDLE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,254}$")


def checked_bundle_id(bundle_id: object) -> str:
    """``bundle_id`` if it is a well-formed bundle identifier; MacAutomationError otherwise."""
    if not isinstance(bundle_id, str) or not _BUNDLE_ID_PATTERN.fullmatch(bundle_id):
        raise MacAutomationError("invalid_bundle_identifier", "The application has an invalid bundle identifier")
    return bundle_id


def bundle_identifier(bundle: Optional[Path] = None) -> str:
    bundle = bundle or find_application()
    if bundle is None:
        raise MacAutomationError("chemdraw_not_found", "ChemDraw for macOS was not found")
    identifier = application_info(bundle).get("CFBundleIdentifier")
    return checked_bundle_id(identifier or BUNDLE_IDS[0])


def _classify(returncode: int, stderr: str) -> MacAutomationError:
    message = stderr.strip() or f"osascript exited with status {returncode}"
    for code in _NOT_AUTHORIZED:
        if f"({code})" in message:
            return MacAutomationError(
                "chemdraw_automation_not_authorized",
                "macOS blocked automation of ChemDraw; allow it in System Settings > "
                "Privacy & Security > Automation",
            )
    for code in _TIMED_OUT:
        if f"({code})" in message:
            return MacAutomationError(
                "native_timeout",
                "ChemDraw did not answer in time; a dialog may be open in ChemDraw",
            )
    for code in _NOT_RUNNING:
        if f"({code})" in message:
            return MacAutomationError(
                "chemdraw_not_running", f"ChemDraw stopped responding: {message}"
            )
    lowered = message.lower()
    if "licen" in lowered or "activation" in lowered:
        return MacAutomationError(
            "chemdraw_license_unavailable",
            "ChemDraw reports that the installed product license is unavailable",
        )
    return MacAutomationError("native_automation_failed", f"ChemDraw automation failed: {message}")


@lru_cache(maxsize=1)
def installed_font_families() -> frozenset:
    """Font family names installed on this Mac, read through CoreText."""
    if not is_macos():
        return frozenset()
    paths = [ctypes.util.find_library(name) for name in ("CoreText", "CoreFoundation")]
    if not all(paths):  # LoadLibrary(None) would open the running program, not fail
        return frozenset()
    try:
        core_text, core_foundation = (ctypes.cdll.LoadLibrary(path) for path in paths)
    except (OSError, TypeError):
        return frozenset()
    core_text.CTFontManagerCopyAvailableFontFamilyNames.restype = ctypes.c_void_p
    core_foundation.CFArrayGetCount.restype = ctypes.c_long
    core_foundation.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    core_foundation.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    core_foundation.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    core_foundation.CFStringGetCString.restype = ctypes.c_bool
    core_foundation.CFStringGetCString.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32,
    ]
    core_foundation.CFRelease.argtypes = [ctypes.c_void_p]
    names = core_text.CTFontManagerCopyAvailableFontFamilyNames()
    if not names:
        return frozenset()
    families = set()
    try:
        buffer = ctypes.create_string_buffer(1024)
        for index in range(core_foundation.CFArrayGetCount(names)):
            value = core_foundation.CFArrayGetValueAtIndex(names, index)
            if core_foundation.CFStringGetCString(value, buffer, len(buffer), 0x08000100):
                families.add(buffer.value.decode("utf-8"))
    finally:
        core_foundation.CFRelease(names)
    return frozenset(families)


@lru_cache(maxsize=256)
def _installed_font_face(name: str) -> bool:
    """Match a full or PostScript face name exactly, excluding CoreText's fallback."""
    if not is_macos():
        return False
    try:
        ct = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreText"))
        cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
    except (OSError, TypeError):
        return False
    pointer = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFStringCreateWithCString.restype = pointer
    ct.CTFontCreateWithName.argtypes = [pointer, ctypes.c_double, pointer]
    ct.CTFontCreateWithName.restype = pointer
    cf.CFStringCompare.argtypes = [pointer, pointer, ctypes.c_ulong]
    cf.CFStringCompare.restype = ctypes.c_long
    cf.CFRelease.argtypes = [pointer]
    requested = cf.CFStringCreateWithCString(None, name.encode("utf-8"), 0x08000100)
    if not requested:
        return False
    font = ct.CTFontCreateWithName(requested, 0, None)
    try:
        if font:
            for copy_name in (ct.CTFontCopyFullName, ct.CTFontCopyPostScriptName):
                copy_name.argtypes = [pointer]
                copy_name.restype = pointer
                actual = copy_name(font)
                if actual:
                    try:
                        if cf.CFStringCompare(requested, actual, 1) == 0:  # case insensitive
                            return True
                    finally:
                        cf.CFRelease(actual)
        return False
    finally:
        if font:
            cf.CFRelease(font)
        cf.CFRelease(requested)


def _replacement_font(name: str, charset: str, available: frozenset) -> Optional[str]:
    lowered = {family.lower(): family for family in available}
    normalized = name.strip().lower()
    if normalized in lowered:
        return None
    # CDX stores face names such as "Arial Italic" alongside the family. A
    # family-only inventory would replace that installed face on the next open.
    if any(normalized.startswith((family + " ", family + "-")) for family in lowered) and _installed_font_face(name):
        return None
    candidates = FONT_EQUIVALENTS.get(name.strip().lower(), ())
    fallbacks = _LATIN_FALLBACKS if charset.strip().lower() in _LATIN_CHARSETS else _CJK_FALLBACKS
    for candidate in (*candidates, *fallbacks):
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]
    return None


def substitute_missing_fonts(path: str | Path, available: Optional[frozenset] = None) -> dict:
    """Rename fonts in a CDXML font table that are not installed on this Mac.

    Only the ``name`` attribute of ``<font>`` elements in ``<fonttable>`` changes;
    the font ids, and therefore every styled text run, stay the same.  Returns
    ``{original name: installed name}`` for the fonts that were renamed.
    """
    target = Path(path)
    available = installed_font_families() if available is None else frozenset(available)
    if not available:
        return {}
    if target.suffix.lower() == ".cdx":
        return _substitute_cdx_fonts(target, available)
    text = target.read_text(encoding="utf-8")
    start = text.find("<fonttable")
    end = text.find("</fonttable>", start)
    if start < 0 or end < 0:
        return {}
    changes: dict = {}

    def rename(match: re.Match) -> str:
        element = match.group(0)
        attributes = {
            key.lower(): html.unescape(double if double is not None else single)
            for key, _quoted, double, single in _ATTRIBUTE.findall(element)
        }
        name = attributes.get("name")
        if not name:
            return element
        replacement = _replacement_font(name, attributes.get("charset", ""), available)
        if replacement is None:
            return element
        changes[name] = replacement
        return _ATTRIBUTE.sub(
            lambda attribute: (
                f'{attribute.group(1)}="{html.escape(replacement, quote=True)}"'
                if attribute.group(1).lower() == "name" else attribute.group(0)
            ),
            element,
        )

    table = _FONT_ELEMENT.sub(rename, text[start:end])
    if changes:
        target.write_text(text[:start] + table + text[end:], encoding="utf-8")
    return changes


_CDX_HEADER = b"VjCD0100"
_CDX_HEADER_SIZE = 22
_CDX_FONT_TABLE = 0x0100


def _cdx_codec(code_page: int) -> str:
    return {0: "mac_roman", 10000: "mac_roman", 65001: "utf-8"}.get(code_page, f"cp{code_page}")


def _cdx_font_table_span(data: bytes) -> Optional[tuple]:
    """(property start, value start, value end) of the document's font table, if any."""
    if not data.startswith(_CDX_HEADER) or len(data) < _CDX_HEADER_SIZE + 6:
        return None
    if struct.unpack_from("<H", data, _CDX_HEADER_SIZE)[0] != 0x8000:
        return None
    offset = _CDX_HEADER_SIZE + 6  # document tag and object id
    while offset + 4 <= len(data):
        start = offset
        tag, length = struct.unpack_from("<HH", data, offset)
        if tag == 0 or tag & 0x8000:
            return None  # the font table comes before the document's first object
        offset += 4
        if length == 0xFFFF:
            if offset + 4 > len(data):
                return None
            length, = struct.unpack_from("<I", data, offset)
            offset += 4
        if offset + length > len(data):
            return None
        if tag == _CDX_FONT_TABLE:
            return start, offset, offset + length
        offset += length
    return None


def _substitute_cdx_fonts(target: Path, available: frozenset) -> dict:
    """The binary counterpart of the CDXML font-table rewrite (CDX font table property)."""
    from .style_sheet import _CHARSETS

    data = target.read_bytes()
    span = _cdx_font_table_span(data)
    if span is None:
        return {}
    start, value_start, value_end = span
    value = data[value_start:value_end]
    if len(value) < 4:
        return {}
    count, = struct.unpack_from("<H", value, 2)
    rebuilt = bytearray(value[:4])
    offset = 4
    changes: dict = {}
    for _ in range(count):
        if offset + 6 > len(value):
            return {}
        font_id, code_page, name_length = struct.unpack_from("<HHH", value, offset)
        raw = value[offset + 6:offset + 6 + name_length]
        offset += 6 + name_length
        try:
            name = raw.decode(_cdx_codec(code_page))
        except (LookupError, UnicodeDecodeError):
            name = raw.decode("latin-1")
        replacement = _replacement_font(name, _CHARSETS.get(code_page, "Unicode"), available)
        if replacement is not None:
            changes[name] = replacement
            raw = replacement.encode("ascii", "replace")
        rebuilt += struct.pack("<HHH", font_id, code_page, len(raw)) + raw
    if not changes:
        return {}
    rebuilt += value[offset:]
    if len(rebuilt) < 0xFFFF:
        property_header = struct.pack("<HH", _CDX_FONT_TABLE, len(rebuilt))
    else:
        property_header = struct.pack("<HHI", _CDX_FONT_TABLE, 0xFFFF, len(rebuilt))
    target.write_bytes(data[:start] + property_header + bytes(rebuilt) + data[value_end:])
    return changes


_TEXT_TAG = re.compile(r"<t\b[^>]*>")
_PLAIN_TEXT_MARK = ' InterpretChemically="no"'


def _free_caption_ids(text: str) -> set:
    """Ids of captions (``<t>`` outside atom labels) that may be interpreted chemically."""
    start = text.find("<CDXML")
    try:
        root = ElementTree.fromstring(text[start:] if start >= 0 else text)
    except ElementTree.ParseError:
        return set()
    labels = {id(t) for node in root.iter("n") for t in node.findall("t")}
    return {
        t.get("id") for t in root.iter("t")
        if t.get("id") and id(t) not in labels and t.get("InterpretChemically") is None
    }


def _tag_id(tag: str) -> Optional[str]:
    for key, _quoted, double, single in _ATTRIBUTE.findall(tag):
        if key == "id":
            return double if double is not None else single
    return None


def protect_captions(path: str | Path) -> list[str]:
    """Mark free captions in a CDXML file as plain text; return their ids.

    ChemDraw reads a caption such as "MeOH" as a nickname fragment when the
    document interprets text chemically, and Clean Up Reaction then lists it as
    an extra reactant.  Only captions without their own ``InterpretChemically``
    are marked; atom labels are never touched.
    """
    target = Path(path)
    text = target.read_text(encoding="utf-8")
    wanted = _free_caption_ids(text)
    marked: list[str] = []

    def mark(match: re.Match) -> str:
        tag = match.group(0)
        caption = _tag_id(tag)
        if caption not in wanted:
            return tag
        marked.append(caption)
        return "<t" + _PLAIN_TEXT_MARK + tag[2:]

    updated = _TEXT_TAG.sub(mark, text)
    if marked:
        target.write_text(updated, encoding="utf-8")
    return marked


def release_captions(path: str | Path, ids: Iterable[str]) -> None:
    """Remove the marks ``protect_captions`` added from a saved CDXML file."""
    wanted = set(ids)
    target = Path(path)
    if not wanted or not target.is_file():
        return
    text = target.read_text(encoding="utf-8")

    def release(match: re.Match) -> str:
        tag = match.group(0)
        if _tag_id(tag) not in wanted:
            return tag
        return re.sub(r'\s+InterpretChemically="no"', "", tag, count=1)

    updated = _TEXT_TAG.sub(release, text)
    if updated != text:
        target.write_text(updated, encoding="utf-8")


def run_applescript(script: str, args: Iterable[str] = (), *, timeout_seconds: float = 60) -> str:
    """Run an AppleScript through ``osascript`` and return its stdout."""
    try:
        completed = subprocess.run(
            ["osascript", "-", *args],
            input=script, capture_output=True, encoding="utf-8",
            timeout=timeout_seconds, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise MacAutomationError(
            "native_timeout", f"ChemDraw did not finish within {timeout_seconds} seconds"
        ) from exc
    except OSError as exc:
        raise MacAutomationError("native_automation_failed", f"osascript is unavailable: {exc}") from exc
    if completed.returncode != 0:
        raise _classify(completed.returncode, completed.stderr)
    return completed.stdout.strip()


def is_running(bundle_id: str) -> bool:
    script = f'return application id "{checked_bundle_id(bundle_id)}" is running'
    try:
        return run_applescript(script, timeout_seconds=15) == "true"
    except MacAutomationError:
        return False


def application_pid(bundle_id: str) -> Optional[int]:
    """Process id of the running application, read without Apple events."""
    bundle_id = checked_bundle_id(bundle_id)
    try:
        completed = subprocess.run(
            ["lsappinfo", "info", "-only", "pid", "-app", bundle_id],
            capture_output=True, encoding="utf-8", timeout=10, check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r'"pid"\s*=\s*(\d+)', completed.stdout)
    return int(match.group(1)) if match else None


def terminate_process(pid: Optional[int], grace_seconds: float = 5) -> None:
    """SIGTERM ``pid``, then SIGKILL it if it is still alive after the grace period."""
    if not pid or sys.platform == "win32":
        # No macOS application runs here, and os.kill on Windows terminates without a grace period.
        return
    try:
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + grace_seconds
        while time.monotonic() < deadline:
            os.kill(pid, 0)
            time.sleep(0.1)
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        pass


# Applications this toolkit launched, one JSON record per pid naming the owner
# process. A worker killed mid-run cannot quit what it launched; the record lets
# the next session (and the doctor's process audit) recognize and stop it.
LAUNCH_REGISTRY = Path("~/Library/Caches/chemdraw-skill/launched").expanduser()


# Copies the toolkit opens carry this name; any other document belongs to the user.
STAGED_PREFIX = "cdx-"


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        # os.kill(pid, 0) on Windows terminates the process instead of probing it.
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def register_launch(pid: int, bundle_id: str, *, owner_pid: Optional[int] = None) -> None:
    record = {"pid": pid, "bundle_id": checked_bundle_id(bundle_id), "owner_pid": owner_pid or os.getpid()}
    try:
        LAUNCH_REGISTRY.mkdir(parents=True, exist_ok=True)
        (LAUNCH_REGISTRY / f"{pid}.json").write_text(json.dumps(record), encoding="utf-8")
    except OSError:
        pass


def unregister_launch(pid: Optional[int]) -> None:
    if pid:
        try:
            (LAUNCH_REGISTRY / f"{pid}.json").unlink(missing_ok=True)
        except OSError:
            pass


def launched_instances() -> dict[int, dict]:
    """Recorded launches whose process is still alive (stale records are dropped)."""
    instances = {}
    for path in sorted(LAUNCH_REGISTRY.glob("*.json")) if LAUNCH_REGISTRY.is_dir() else []:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            pid, owner = int(record["pid"]), int(record["owner_pid"])
            bundle_id = checked_bundle_id(record["bundle_id"])
        except (OSError, ValueError, KeyError, TypeError, MacAutomationError):
            path.unlink(missing_ok=True)
            continue
        if not _pid_alive(pid):
            path.unlink(missing_ok=True)
            continue
        instances[pid] = {"pid": pid, "bundle_id": bundle_id, "owner_pid": owner}
    return instances


def launch_hidden(bundle_id: str, *, timeout_seconds: float = 60) -> Optional[int]:
    """Launch an application in the background and hidden; record and return its pid."""
    bundle_id = checked_bundle_id(bundle_id)
    subprocess.run(
        ["open", "-g", "-j", "-b", bundle_id], check=False, timeout=30,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + timeout_seconds
    while (pid := application_pid(bundle_id)) is None:
        if time.monotonic() > deadline:
            raise MacAutomationError("native_timeout", f"{bundle_id} did not start in time")
        time.sleep(0.25)
    register_launch(pid, bundle_id)
    return pid


_FOREIGN_DOCUMENTS_SCRIPT = '''tell application id "@BUNDLE_ID@"
  repeat with d in documents
    if name of d does not start with "@PREFIX@" then
      set f to missing value
      try
        set f to file of d
      end try
      if f is not missing value or modified of d then return "true"
    end if
  end repeat
end tell
return "false"
'''


def _foreign_documents(bundle_id: str) -> Optional[bool]:
    """Whether ChemDraw holds a document that is not a staged copy; None when it does not answer."""
    script = _FOREIGN_DOCUMENTS_SCRIPT.replace("@BUNDLE_ID@", checked_bundle_id(bundle_id))
    try:
        return run_applescript(script.replace("@PREFIX@", STAGED_PREFIX), timeout_seconds=10) == "true"
    except MacAutomationError:
        return None


def _running_application(bundle_id: str, expression: str) -> str:
    """Ask macOS about the application, which itself receives no Apple event."""
    script = (
        'use framework "AppKit"\n'
        "set found to current application's NSRunningApplication's "
        f'runningApplicationsWithBundleIdentifier:"{checked_bundle_id(bundle_id)}"\n'
        f"if (count of found) is 0 then return \"\"\nreturn ((item 1 of found)'s {expression}()) as text"
    )
    try:
        return run_applescript(script, timeout_seconds=10)
    except MacAutomationError:
        return ""


def in_use_by_user(bundle_id: str) -> bool:
    """Whether an application the toolkit launched may hold the user's work.

    macOS opens a double-clicked file in the running instance, which also brings it on
    screen. An application that does not list its documents is therefore free only while
    it is hidden.
    """
    foreign = None if bundle_id.startswith("com.microsoft.") else _foreign_documents(bundle_id)
    if foreign is None:
        return _running_application(bundle_id, "isHidden") != "true"
    return foreign


def hand_over(pid: Optional[int], bundle_id: str) -> None:
    """Leave an application to the user: show it and stop treating it as ours."""
    logger.warning("%s was left running because it may hold a document of the user", bundle_id)
    _running_application(bundle_id, "unhide")
    unregister_launch(pid)


def reap_orphans() -> list[int]:
    """Stop applications the toolkit launched for a process that no longer exists."""
    reaped = []
    for pid, record in launched_instances().items():
        if _pid_alive(record["owner_pid"]):
            continue
        if application_pid(record["bundle_id"]) == pid:
            if in_use_by_user(record["bundle_id"]):
                hand_over(pid, record["bundle_id"])
                continue
            terminate_process(pid)
            reaped.append(pid)
        unregister_launch(pid)
    return reaped


def _steps_script(bundle_id: str) -> str:
    return _STEPS_SCRIPT.replace("@BUNDLE_ID@", checked_bundle_id(bundle_id))


def save_type_for(path: Path) -> str:
    try:
        return SAVE_TYPES[path.suffix.lower()]
    except KeyError:
        raise MacAutomationError(
            "native_format_unsupported",
            f"ChemDraw for macOS cannot save {path.suffix or 'files without an extension'}",
        ) from None


class MacChemDrawSession:
    """Launch ChemDraw once (hidden, in the background) and reuse it for exports.

    ChemDraw is quit on exit only when this session launched it and the user has
    opened nothing in it, matching the COM sessions on Windows.
    """

    def __init__(self, *, timeout_seconds: int = 60, bundle: Optional[Path] = None):
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.timeout_seconds = timeout_seconds
        self.bundle = bundle
        self.bundle_id: Optional[str] = None
        self.launched = False
        self.pid: Optional[int] = None

    def __enter__(self):
        return self

    def start(self) -> None:
        if self.bundle_id is not None:
            return
        bundle = self.bundle or find_application()
        if bundle is None:
            raise MacAutomationError("chemdraw_not_found", "ChemDraw for macOS was not found")
        self.bundle = bundle
        bundle_id = bundle_identifier(bundle)
        reap_orphans()
        if not is_running(bundle_id):
            # Wait for the pid before anything else: without it this session could
            # neither record nor stop its ChemDraw (lsappinfo can lag the launch).
            self.pid = launch_hidden(bundle_id, timeout_seconds=self.timeout_seconds)
            self.launched = True
            deadline = time.monotonic() + self.timeout_seconds
            while not is_running(bundle_id):
                if time.monotonic() > deadline:
                    raise MacAutomationError(
                        "native_timeout", "ChemDraw did not start in time"
                    )
                time.sleep(0.25)
        self.bundle_id = bundle_id

    def _terminate(self) -> None:
        """Stop the ChemDraw this session launched (a modal alert blocks ``quit``)."""
        pid = self.pid
        self.launched = False
        self.bundle_id = None
        self.pid = None
        terminate_process(pid)
        unregister_launch(pid)

    def _openable(self, source: str | Path, workspace: Path, *, protect: bool = False) -> Path:
        """Return a copy of ``source`` that ChemDraw opens without a font alert.

        With ``protect``, free captions in the copy are marked as plain text
        (see ``protect_captions``)."""
        source_path = Path(source).expanduser().resolve()
        if not source_path.is_file():
            raise FileNotFoundError(f"ChemDraw input not found: {source_path}")
        if source_path.suffix.lower() in STATIONERY_SUFFIXES:
            # ChemDraw opens these as new untitled documents, which no step can find.
            raise MacAutomationError(
                "native_format_unsupported",
                f"ChemDraw for macOS opens {source_path.suffix} files as stationery; "
                "read style sheets with cdxml_toolkit.chemdraw.style_sheet",
            )
        # ChemDraw refers to the opened document by name, so the name must be
        # one no other open document (a leftover, or the user's own) can have.
        staged = workspace / f"{STAGED_PREFIX}{uuid.uuid4().hex}{source_path.suffix.lower()}"
        shutil.copy2(source_path, staged)
        if staged.suffix in (".cdxml", ".cdx"):
            substitute_missing_fonts(staged)
        if staged.suffix == ".cdxml" and protect:
            protect_captions(staged)
        return staged.resolve()

    def run_steps(
        self, source: str | Path, steps: Iterable[str], *, timeout_seconds: Optional[float] = None,
        protect_captions: bool = False,
    ) -> list[str]:
        """Open ``source`` and run ChemDraw steps on it (see ``_STEPS_SCRIPT``).

        A ChemDraw launched by this session is hidden again once the document
        closes.  If it stops answering (a modal alert), it is terminated so the
        next call starts a fresh one; a ChemDraw the user started is never touched.
        """
        steps = [str(step) for step in steps]
        self.start()
        if self.launched and _foreign_documents(self.bundle_id):
            hand_over(self.pid, self.bundle_id)
            self.launched = False
        if self.launched:
            steps.insert(0, "hide")
        # ChemDraw menu commands act on its front document, so runs never overlap.
        with native_resource_lock("chemdraw_com", NATIVE_LOCK_TIMEOUT_SECONDS), \
                tempfile.TemporaryDirectory(prefix="cdx-mac-") as workspace:
            staged = self._openable(source, Path(workspace), protect=protect_captions)
            try:
                output = run_applescript(
                    _steps_script(self.bundle_id), [str(staged), *steps],
                    timeout_seconds=timeout_seconds or self.timeout_seconds,
                )
            except MacAutomationError as exc:
                if exc.error_code == "native_timeout" and self.launched:
                    self._terminate()
                raise
        return output.split("\x1f") if output else []

    def export(self, source: str | Path, *destinations: str | Path) -> list[str]:
        """Open ``source`` and save it to every destination (format from extension).

        ChemDraw for macOS cannot write EMF; an ``.emf`` destination is its SVG
        export replayed as vector EMF, or its PNG export in a bitmap EMF when
        the drawing has features the vector converter does not reproduce.
        """
        if not destinations:
            raise ValueError("at least one destination is required")
        steps, outputs, metafiles = [], [], []
        with tempfile.TemporaryDirectory(prefix="cdx-mac-emf-") as workspace:
            for index, destination in enumerate(destinations):
                destination_path = Path(destination).expanduser().resolve()
                outputs.append(str(destination_path))
                if destination_path.suffix.lower() == ".emf":
                    svg = Path(workspace) / f"metafile{index}.svg"
                    png = Path(workspace) / f"metafile{index}.png"
                    steps += ["export", str(svg), SAVE_TYPES[".svg"], "export", str(png), SAVE_TYPES[".png"]]
                    metafiles.append((svg, png, destination_path))
                    continue
                # A fresh output can acknowledge the save itself, even when the application
                # omits its Apple event reply. Never accept an old file as that acknowledgement.
                verb = "save" if destination_path.exists() else "export"
                steps += [verb, str(destination_path), save_type_for(destination_path)]
            self.run_steps(source, steps)
            for svg, png, destination_path in metafiles:
                from ..office.emf_preview import png_to_emf
                from ..office.emf_vector import UnsupportedSvg, svg_to_emf

                try:
                    data = svg_to_emf(svg)
                except UnsupportedSvg:
                    data = png_to_emf(png)
                destination_path.write_bytes(data)
            from ..runtime_support.native_io import validate_native_output
            for output in outputs:
                validate_native_output(output)
        return outputs

    def analyze(self, source: str | Path) -> dict:
        """ChemDraw's own reading of every structure in ``source``.

        Returns ``smiles`` (reactions as ``reactants>>products``),
        ``formula``, ``molecular_weight``, ``exact_mass`` and ``elemental_analysis``.
        """
        answers = self.run_steps(source, ["select-all", "query"])
        if len(answers) != 5:
            raise MacAutomationError("native_automation_failed", "ChemDraw returned no structure data")
        smiles, formula, weight, exact, analysis = answers
        return {
            "smiles": smiles,
            "formula": formula,
            "molecular_weight": query_number(weight),
            "exact_mass": query_number(exact),
            "elemental_analysis": analysis or None,
        }

    def smiles(self, source: str | Path) -> str:
        """Return ChemDraw's own SMILES for every structure in ``source``."""
        return self.analyze(source)["smiles"]

    def apply_menu(
        self, source: str | Path, destination: str | Path, *commands: tuple[str, str],
        select_all: bool = True,
    ) -> str:
        """Run ChemDraw menu ``commands`` (``(menu, item)`` pairs) and save the result.

        Free captions stay text: ChemDraw does not turn them into structures or
        reaction participants, and the saved CDXML carries no extra marks.
        """
        destination_path = Path(destination).expanduser().resolve()
        steps: list[str] = ["select-all"] if select_all else []
        for menu, item in commands:
            steps += ["menu", menu, item]
        steps += ["save", str(destination_path), save_type_for(destination_path)]
        source_path = Path(source).expanduser()
        captions = (
            _free_caption_ids(source_path.read_text(encoding="utf-8"))
            if source_path.suffix.lower() == ".cdxml" and source_path.is_file() else set()
        )
        self.run_steps(source, steps, protect_captions=True)
        if destination_path.suffix.lower() == ".cdxml":
            release_captions(destination_path, captions)
        return str(destination_path)

    def clean(self, source: str | Path, destination: str | Path, *, reaction: bool = False) -> str:
        """ChemDraw Structure > Clean Up Structure (or Clean Up Reaction)."""
        item = "Clean Up Reaction" if reaction else "Clean Up Structure"
        return self.apply_menu(source, destination, ("Structure", item))

    def structure_names(self, source: str | Path) -> list[str]:
        """Names from ChemDraw Structure > Convert Structure to Name, in document order."""
        with tempfile.TemporaryDirectory(prefix="cdx-mac-") as workspace:
            named = Path(workspace) / "named.cdxml"
            self.apply_menu(source, named, ("Structure", "Convert Structure to Name"))
            return [
                caption for caption in new_captions(source, named)
                if not caption.startswith(UNNAMED_CAPTION_PREFIX)
            ]

    def name_to_structure(self, name: str, destination: str | Path) -> str:
        """ChemDraw Structure > Convert Name to Structure for one chemical name, as CDXML.

        ChemDraw answers a name it cannot interpret with a modal alert, so this
        only runs in a ChemDraw this session launched (hidden, and terminated if
        the alert appears); it never puts an alert in front of the user's own
        ChemDraw.
        """
        destination_path = Path(destination).expanduser().resolve()
        if destination_path.suffix.lower() != ".cdxml":
            raise MacAutomationError("native_format_unsupported", "name conversion writes CDXML")
        self.start()
        if not self.launched:
            raise MacAutomationError("chemdraw_in_use", NAME_CONVERSION_IN_USE)
        with tempfile.TemporaryDirectory(prefix="cdx-mac-") as workspace:
            source = Path(workspace) / "name.cdxml"
            source.write_text(_caption_document(name), encoding="utf-8")
            steps = ["select-all", "menu-nowait", "Structure", "Convert Name to Structure",
                     "save-within", str(NAME_CONVERSION_SECONDS), str(destination_path),
                     save_type_for(destination_path)]
            try:
                self.run_steps(source, steps, timeout_seconds=min(self.timeout_seconds, NAME_TIMEOUT_SECONDS))
            except MacAutomationError as exc:
                if exc.error_code != "native_timeout":
                    raise
                raise MacAutomationError("name_not_recognized", f"ChemDraw did not recognize {name!r}") from exc
        if "<fragment" not in destination_path.read_text(encoding="utf-8", errors="replace"):
            destination_path.unlink(missing_ok=True)
            raise MacAutomationError("name_not_recognized", f"ChemDraw did not recognize {name!r}")
        return str(destination_path)

    def _wait_for_exit(self) -> None:
        """Return once our ChemDraw has exited; ``quit`` only starts the shutdown."""
        if not self.pid:
            return
        deadline = time.monotonic() + QUIT_TIMEOUT_SECONDS
        while _pid_alive(self.pid):
            if time.monotonic() > deadline:
                terminate_process(self.pid)
                return
            time.sleep(0.1)

    def close(self) -> None:
        if self.launched and self.pid and not _pid_alive(self.pid):
            # Gone already; a quit event would relaunch ChemDraw to deliver it.
            self.launched = False
            unregister_launch(self.pid)
        if self.launched and self.bundle_id and in_use_by_user(self.bundle_id):
            hand_over(self.pid, self.bundle_id)
        elif self.launched and self.bundle_id:
            try:
                run_applescript(
                    f'tell application id "{checked_bundle_id(self.bundle_id)}" to quit saving no',
                    timeout_seconds=30,
                )
            except MacAutomationError:
                # A modal alert refuses ``quit``; never leave our ChemDraw behind.
                terminate_process(self.pid)
            else:
                self._wait_for_exit()
            unregister_launch(self.pid)
        self.launched = False
        self.bundle_id = None
        self.pid = None

    def __exit__(self, exc_type, exc, traceback):
        self.close()


def _caption_texts(path: Path) -> list[str]:
    """Plain text of every free caption (``<t>`` outside fragments) in a CDXML file."""
    import xml.etree.ElementTree as ET

    root = ET.parse(path).getroot()
    texts = []

    def walk(element, inside_fragment: bool) -> None:
        for child in element:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "t" and not inside_fragment:
                text = "".join(child.itertext()).strip()
                if text:
                    texts.append(text)
            walk(child, inside_fragment or tag == "fragment")

    walk(root, False)
    return texts


def new_captions(source: str | Path, named: str | Path) -> list[str]:
    """Captions present in ``named`` but not in ``source`` (the names ChemDraw added)."""
    source = Path(source)
    remaining = _caption_texts(source) if source.suffix.lower() == ".cdxml" else []
    names = []
    for text in _caption_texts(Path(named)):
        if text in remaining:
            remaining.remove(text)
        else:
            names.append(text)
    return names


def _caption_document(text: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        '<!DOCTYPE CDXML SYSTEM "http://www.cambridgesoft.com/xml/cdxml.dtd" >\n'
        '<CDXML><fonttable><font id="3" charset="iso-8859-1" name="Arial"/></fonttable>'
        '<page id="1"><t id="2" p="100 100"><s font="3" size="10">'
        f"{html.escape(text, quote=False)}</s></t></page></CDXML>"
    )


def convert_file(source: str | Path, destination: str | Path, *, timeout_seconds: int = 60) -> str:
    """Convert one file with ChemDraw for macOS (format from the destination extension)."""
    with MacChemDrawSession(timeout_seconds=timeout_seconds) as session:
        return session.export(source, destination)[0]


def export_high_dpi_png(session: MacChemDrawSession, source: str | Path,
                        destination: str | Path, dpi: int) -> None:
    """Rasterize ChemDraw's SVG at the requested DPI, preserving native PNG dimensions in print."""
    from PIL import Image

    target = Path(destination)
    with tempfile.TemporaryDirectory(prefix=".cdx-raster-", dir=target.parent) as directory:
        workspace = Path(directory)
        reference = workspace / "size.png"
        vector = workspace / "drawing.svg"
        raster = workspace / "result.png"
        session.export(source, reference, vector)
        with Image.open(reference) as image:
            width, height = (max(1, round(n * dpi / NATIVE_PNG_DPI)) for n in image.size)
        try:
            subprocess.run(
                ["/usr/bin/sips", "-s", "format", "png", "-z", str(height), str(width),
                 str(vector), "--out", str(raster)],
                check=True, capture_output=True, timeout=session.timeout_seconds,
            )
            with Image.open(raster) as image:
                if image.size != (width, height):
                    raise ValueError("unexpected raster dimensions")
            flatten_png(raster, dpi=dpi, source_dpi=dpi)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise MacAutomationError(
                "native_rasterization_failed",
                "macOS could not rasterize the ChemDraw SVG at the requested size. "
                "Export SVG to retain vector detail or request a smaller PNG.",
            ) from exc
        raster.replace(target)


def flatten_png(path: str | Path, dpi: int = NATIVE_PNG_DPI, *, source_dpi: int = NATIVE_PNG_DPI) -> None:
    """Composite a PNG onto white and set its print resolution."""
    from PIL import Image

    target = Path(path)
    with Image.open(target) as image:
        image.load()
        rgba = image.convert("RGBA")
    flattened = Image.new("RGB", rgba.size, "white")
    flattened.paste(rgba, mask=rgba.getchannel("A"))
    if dpi != source_dpi and dpi > 0:
        scale = dpi / source_dpi
        size = (max(1, round(flattened.width * scale)), max(1, round(flattened.height * scale)))
        flattened = flattened.resize(size, Image.LANCZOS)
    flattened.save(target, dpi=(dpi, dpi))


def export_isolated(source: str | Path, destination: str | Path) -> str:
    """Export one file in a private ChemDraw process, including native PNG and CDX."""
    from .mac_isolated import export_isolated as export
    return export(source, destination)
