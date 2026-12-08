"""Hand-written Markdown follows docs/markdown-style.md; the palette is read from that page."""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

from tests.test_public_language import PAIRS


ROOT = Path(__file__).resolve().parents[1]
STANDARD = "docs/markdown-style.md"
GENERATED = re.compile(r"^> Generated (from|by) ", re.MULTILINE)
EMOJI = r"[\U0001F000-\U0001FAFF←-⇿⌀-⏿■-◿☀-➿⬀-⯿]️?"
LEADING = re.compile(rf"^({EMOJI})+ ")
ANCHOR = re.compile(r'^<a id="([^"]*)"></a>')
FENCE = re.compile(r"^\s*(```|~~~)(.*)$")
LANGUAGES = {"bash", "powershell", "console", "json", "python", "yaml", "toml", "text"}
SEPARATOR = re.compile(r" · |&nbsp;·&nbsp;")


def _plain(emoji: str) -> str:
    return emoji.replace("️", "")


def _slug(title: str) -> str:
    return re.sub(r"[^\w\- ]", "", title.replace("`", "").lower()).replace(" ", "-")


def hand_written_pages() -> dict[str, str]:
    names = subprocess.check_output(["git", "ls-files", "*.md"], cwd=ROOT, text=True).split()
    pages = {}
    for name in names:
        text = (ROOT / name).read_text(encoding="utf-8")
        if not GENERATED.search("\n".join(text.splitlines()[:5])):
            pages[name] = text
    return pages


def headings(text: str) -> list[tuple[int, str]]:
    """(level, title) outside code fences."""
    found, fence = [], None
    for line in text.splitlines():
        opened = FENCE.match(line)
        if opened:
            fence = None if fence else opened.group(1)
            continue
        heading = None if fence else re.match(r"^(#{1,6}) (.*)$", line)
        if heading:
            found.append((len(heading.group(1)), heading.group(2)))
    return found


def palette() -> set[str]:
    text = (ROOT / STANDARD).read_text(encoding="utf-8")
    table = text.split('<a id="emoji-palette"></a>', 1)[1].split("\n## ", 1)[0]
    return {_plain(cell) for cell in re.findall(rf"(?m)^\| ({EMOJI}) \|", table)}


def leading_emoji(title: str) -> str:
    title = ANCHOR.sub("", title, count=1)
    match = re.match(EMOJI, title)
    return _plain(match.group(0)) if match else ""


class MarkdownStyleTests(unittest.TestCase):
    pages = hand_written_pages()

    def test_the_palette_is_read_from_the_standard(self):
        self.assertGreater(len(palette()), 50)

    def test_h1_and_h2_open_with_one_palette_emoji(self):
        allowed, found = palette(), []
        for name, text in self.pages.items():
            for level, title in headings(text):
                bare = ANCHOR.sub("", title, count=1)
                if level > 2:
                    if LEADING.match(bare):
                        found.append(f"{name}: h{level} has an emoji: {title}")
                    continue
                opened = LEADING.match(bare)
                if not opened or len(re.findall(EMOJI, opened.group(0))) != 1:
                    found.append(f"{name}: h{level} needs one emoji: {title}")
                elif leading_emoji(bare) not in allowed:
                    found.append(f"{name}: {leading_emoji(bare)} is not in {STANDARD}")
        self.assertEqual(found, [])

    def test_one_h1_per_page(self):
        found = [name for name, text in self.pages.items() if [l for l, _ in headings(text)].count(1) > 1]
        self.assertEqual(found, [])

    def test_every_h2_keeps_its_plain_slug_as_an_anchor(self):
        found = []
        for name, text in self.pages.items():
            seen: dict[str, int] = {}
            for level, title in headings(text):
                if level != 2:
                    continue
                anchor = ANCHOR.match(title)
                key = _slug(LEADING.sub("", title[anchor.end():] if anchor else title, count=1))
                seen[key] = seen.get(key, -1) + 1
                expected = key if not seen[key] else f"{key}-{seen[key]}"
                if not anchor or anchor.group(1) != expected:
                    found.append(f"{name}: expected <a id=\"{expected}\"> on: {title}")
        self.assertEqual(found, [])

    def test_translations_use_the_same_emoji_in_the_same_order(self):
        for english, chinese in PAIRS:
            if english.endswith(".md"):
                sequence = [[leading_emoji(t) for l, t in headings(self.pages[page]) if l <= 2]
                            for page in (english, chinese)]
                self.assertEqual(sequence[0], sequence[1], f"{english} vs {chinese}")

    def test_code_fences_name_their_language(self):
        found = []
        for name, text in self.pages.items():
            fence = None
            for number, line in enumerate(text.splitlines(), 1):
                opened = FENCE.match(line)
                if not opened:
                    continue
                if fence is None:
                    fence = opened.group(1)
                    if opened.group(2).strip() not in LANGUAGES:
                        found.append(f"{name}:{number} {line.strip()}")
                elif opened.group(1) == fence and not opened.group(2).strip():
                    fence = None
        self.assertEqual(found, [])

    def test_no_middle_dot_separators_or_corner_quotes(self):
        found = [f"{name}: {line.strip()[:60]}"
                 for name, text in self.pages.items()
                 for line in text.splitlines()
                 if SEPARATOR.search(line) or re.search("[「」]", line)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
