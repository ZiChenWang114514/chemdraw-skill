#!/usr/bin/env python3
"""Build the link preview images from scripts/social_card.html.

    python skill/chemdraw/scripts/cdx.py py scripts/build_social_cards.py

Needs RDKit (the toolkit runtime has it) for the aspirin drawing and Chrome or Edge for the
screenshot (set CHROME to its path if it is not found). Writes:

- site/og.png and site/og-en.png: the cards the Chinese and English pages name in og:image.
- assets/readme/social-preview.png: the card for the repository's Settings > Social preview,
  which GitHub accepts only through its web page.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = Path(__file__).with_name("social_card.html")
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"

AGENTS = "Claude Code、Codex、Gemini CLI、GitHub Copilot、Cursor、OpenCode"
WORDS = {
    "zh": {
        "TITLE_1": "让 AI 画出可编辑的",
        "TITLE_2": "ChemDraw 结构式",
        # Chinese breaks between any two characters, so the lines end at the commas.
        "LEDE": "说出分子名称、反应式或文献截图，<br>Agent 先查证结构，再写出原生 CDXML，<br>交给 ChemDraw 渲染并回读核对。",
        "AGENTS": f"适用于 <b>{AGENTS}</b>，以及任何能执行命令行的 Agent。",
        "ASK": "“把阿司匹林画成可编辑的 CDXML，渲染后给我看。”",
        "RENDER": "ChemDraw 原生 PNG，300 dpi",
        "READBACK": "与输入一致",
    },
    "en": {
        "TITLE_1": "Let your AI agent",
        "TITLE_2": "draw in ChemDraw",
        "LEDE": "Name a molecule, paste a reaction or share a paper figure: your agent resolves the chemistry, "
                "writes native CDXML, renders it in ChemDraw and reads it back.",
        "AGENTS": "Works with <b>" + AGENTS.replace("、", ", ") + "</b> and any agent that runs shell commands.",
        "ASK": "\u201cUse ChemDraw Skill to draw aspirin as editable CDXML and show me the render.\u201d",
        "RENDER": "native ChemDraw PNG, 300 dpi",
        "READBACK": "matches the input",
    },
}
# (language, width, height, output)
CARDS = [
    ("zh", 1200, 630, ROOT / "site" / "og.png"),
    ("en", 1200, 630, ROOT / "site" / "og-en.png"),
    ("en", 1280, 640, ROOT / "assets" / "readme" / "social-preview.png"),
]


def aspirin_svg() -> str:
    """Aspirin in RDKit's ACS 1996 mode, the closest RDKit gets to a ChemDraw drawing."""
    from rdkit import Chem
    from rdkit.Chem.Draw import rdMolDraw2D

    mol = Chem.MolFromSmiles(ASPIRIN)
    drawer = rdMolDraw2D.MolDraw2DSVG(-1, -1)  # a flexible canvas keeps the ACS 1996 proportions
    drawer.drawOptions().clearBackground = False
    rdMolDraw2D.DrawMoleculeACS1996(drawer, mol, legend="")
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
            values = {"LANG": "zh-CN" if language == "zh" else "en", "SITE": (ROOT / "site").as_uri(),
                      "DRAWING": drawing, **WORDS[language]}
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
