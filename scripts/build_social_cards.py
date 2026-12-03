#!/usr/bin/env python3
"""Build the link preview images from scripts/social_card.html.

    python skill/chemdraw/scripts/cdx.py py scripts/build_social_cards.py

The words come from the home page of each language (its heading, the first sentence of its
lede, the agents line and the example conversation), so a card never says what the page does
not. Needs RDKit (the toolkit runtime has it) for the aspirin drawing and Chrome or Edge for the
screenshot (set CHROME to its path if it is not found). Writes:

- site/og.png and site/og-en.png: the cards the Chinese and English pages name in og:image.
- assets/readme/social-preview.png: the card for the repository's Settings > Social preview,
  which GitHub accepts only through its web page.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
TEMPLATE = Path(__file__).with_name("social_card.html")
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
PAGES = {"zh-CN": SITE / "index.html", "en": SITE / "en" / "index.html"}
# (page language, width, height, output)
CARDS = [
    ("zh-CN", 1200, 630, SITE / "og.png"),
    ("en", 1200, 630, SITE / "og-en.png"),
    ("en", 1280, 640, ROOT / "assets" / "readme" / "social-preview.png"),
]


def _inner(html: str, pattern: str) -> str:
    found = re.search(pattern, html, re.S)
    if not found:
        raise SystemExit(f"build_social_cards: the home page has no {pattern!r}")
    return found.group(1).strip()


def _text(fragment: str) -> str:
    return re.sub(r"<[^>]+>", "", fragment).strip()


def page_words(page: Path) -> dict[str, str]:
    """What the card says, read from one home page."""
    html = page.read_text(encoding="utf-8")
    heading = _text(_inner(html, r"<h1>(.*?)</h1>"))
    # Two lines, split at the space nearest the middle.
    spaces = [i for i, c in enumerate(heading) if c == " "]
    cut = min(spaces, key=lambda i: abs(i - len(heading) / 2))
    lede = _text(_inner(html, r'<p class="lede">(.*?)</p>'))
    first = re.match(r".+?(\u3002|\.(?=\s|$))", lede)  # a Chinese full stop has no space after it
    log = _inner(html, r'<ol class="log">(.*?)</ol>')
    rows = ""
    for key, value in re.findall(r'<span class="k">(.*?)</span>(.*?)</li>', log, re.S):
        value = re.sub(r'<span class="ok">.*?</span>', "", value)
        rows += f"<dt>{key}</dt><dd>{value.strip()}</dd>"
    return {
        "TITLE_1": heading[:cut], "TITLE_2": heading[cut + 1:],
        "LEDE": first.group(0) if first else lede,
        "AGENTS": _inner(html, r'<p class="agents">(.*?)</p>'),
        "ASK": _text(_inner(html, r'<li class="ask"[^>]*>(.*?)</li>')),
        "LOG": rows,
    }


def aspirin_svg() -> str:
    """Aspirin in RDKit's ACS 1996 mode, the closest RDKit gets to a ChemDraw drawing."""
    from rdkit import Chem
    from rdkit.Chem.Draw import rdMolDraw2D

    drawer = rdMolDraw2D.MolDraw2DSVG(-1, -1)  # a flexible canvas keeps the ACS 1996 proportions
    drawer.drawOptions().clearBackground = False
    rdMolDraw2D.DrawMoleculeACS1996(drawer, Chem.MolFromSmiles(ASPIRIN), legend="")
    drawer.FinishDrawing()
    svg = drawer.GetDrawingText()
    return svg[svg.index("<svg"):]  # the card scales it by its viewBox


def browser() -> str:
    candidates = [os.environ.get("CHROME"), shutil.which("chrome"), shutil.which("google-chrome"),
                  shutil.which("chromium"), shutil.which("msedge"),
                  r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                  r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise SystemExit("build_social_cards: no Chrome or Edge found; set CHROME to its path")


def main() -> int:
    template = TEMPLATE.read_text(encoding="utf-8")
    drawing = aspirin_svg()
    chrome = browser()
    with tempfile.TemporaryDirectory() as folder:
        for language, width, height, output in CARDS:
            values = {"LANG": language, "SITE": SITE.as_uri(), "DRAWING": drawing, **page_words(PAGES[language])}
            page = template
            for key, value in values.items():
                page = page.replace(f"__{key}__", value)
            source = Path(folder) / f"card-{language}-{width}.html"
            source.write_text(page, encoding="utf-8")
            subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            "--force-device-scale-factor=1", f"--window-size={width},{height}",
                            "--virtual-time-budget=3000", f"--screenshot={output}", source.as_uri()],
                           check=True, capture_output=True, timeout=120)
            print(output.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main())
