"""The first-run documentation stays in step with the installer and works in every shell it names."""

from __future__ import annotations

import importlib.util
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
README_PAGES = ("README.md", "README.zh-cn.md")
GUIDE_PAGES = ("docs/guide.md", "docs/guide.zh-cn.md")
SITE_PAGES = ("site/en/index.html", "site/index.html")
# The manual install command; README (in its collapsed manual section) and guide show the same line.
CANONICAL_INSTALL = "python scripts/install.py --agent claude agents --runtime --apply"
# What a new user copies: one line for their agent, which then follows the agent install guide.
AGENT_GUIDE = "docs/install.md"
# The site publishes the guide at its root (pages.yml), which keeps the line short.
AGENT_GUIDE_URL = "https://zichenwang114514.github.io/chemdraw-skill/install.md"
AGENT_LINES = {
    "README.md": f"Install ChemDraw Skill by following {AGENT_GUIDE_URL}",
    "README.zh-cn.md": f"\u6309 {AGENT_GUIDE_URL} \u5b89\u88c5 ChemDraw Skill",
    "site/en/index.html": f"Install ChemDraw Skill by following {AGENT_GUIDE_URL}",
    "site/index.html": f"\u6309 {AGENT_GUIDE_URL} \u5b89\u88c5 ChemDraw Skill",
}
# Agents the site names; its FAQ must name each of them too.
SITE_AGENTS = ("Claude Code", "Codex", "Gemini CLI", "GitHub Copilot", "Cursor", "OpenCode", "Kimi CLI", "pi")
PREREQUISITES = "<!-- prerequisites -->"


def _text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _installer_agents(every: bool = False) -> dict:
    """The installer's agents; `every` adds aliases such as `codex`."""
    spec = importlib.util.spec_from_file_location("chemdraw_install_docs", ROOT / "scripts" / "install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ALL_AGENTS if every else module.AGENTS


def _fences(text: str) -> list[str]:
    return re.findall(r"(?ms)^```[a-z]*\n(.*?)^```", text)


class FirstRunDocsTests(unittest.TestCase):
    def test_the_first_thing_to_copy_is_one_line_for_the_agent(self):
        for page, line in AGENT_LINES.items():
            text = _text(page)
            # The site shows it in the hero and in the quick start, and repeats it in its JSON-LD install steps.
            self.assertEqual(text.count(line), 1 if page.endswith(".md") else 3, page)
            # Manual commands may follow (README keeps them collapsed), never come first.
            if "git clone" in text:
                self.assertLess(text.index(line), text.index("git clone"), page)

    def test_the_site_publishes_the_agent_guide_where_the_line_points(self):
        workflow = _text(".github/workflows/pages.yml")
        self.assertIn(f"cp {AGENT_GUIDE} _site/install.md", workflow)
        self.assertIn(f'- "{AGENT_GUIDE}"', workflow)
        # Served from the site, the guide cannot use links relative to the repository.
        self.assertNotRegex(_text(AGENT_GUIDE), r"\]\((?!https?://)")

    def test_the_agent_guide_installs_verifies_and_reports(self):
        guide = _text(AGENT_GUIDE)
        for needed in ("git clone", "scripts/install.py --agent <you> --runtime --apply", "auto", "cdx.py doctor",
                       "--python", "--destination", "SKILL.md"):
            self.assertIn(needed, guide)
        names = re.findall(r"`([a-z]+)`", guide.split("## 3. Install", 1)[1].split("```", 1)[0])
        unknown = [name for name in names if name not in _installer_agents(every=True) and name != "auto"]
        self.assertEqual(unknown, [])

    def test_readme_and_guide_name_every_installer_agent(self):
        for page in README_PAGES + GUIDE_PAGES:
            text = _text(page)
            missing = [name for name in _installer_agents() if f"`{name}`" not in text]
            self.assertEqual(missing, [], page)

    def test_readme_and_guide_share_one_install_command(self):
        for page in README_PAGES + GUIDE_PAGES:
            self.assertIn(CANONICAL_INSTALL, _text(page), page)

    def test_prerequisites_come_before_the_first_native_request(self):
        for page in README_PAGES:
            text = _text(page)
            self.assertIn(PREREQUISITES, text, page)
            first_request = "**Then ask" if page == "README.md" else "**\u7136\u540e"
            self.assertLess(text.index(PREREQUISITES), text.index(first_request), page)
        for page in SITE_PAGES:
            text = _text(page)
            self.assertIn('class="prereq"', text, page)
            # On the site the agent line comes first; the prerequisites sit in the same section.
            start = text.index('<section id="start">')
            self.assertLess(start, text.index('class="prereq"'), page)
            self.assertLess(text.index('class="prereq"'), text.index("</section>", start), page)

    def test_prerequisites_name_what_a_new_user_must_bring(self):
        for page in README_PAGES + SITE_PAGES:
            text = _text(page)
            block = text[text.index(PREREQUISITES if page.endswith(".md") else 'class="prereq"'):]
            block = block[:2500]
            for needed in ("ChemDraw", "3.10", "MB", "--opsin", "Java", "Tesseract", "--extras"):
                self.assertIn(needed, block, f"{page}: {needed}")

    def test_documented_commands_avoid_shell_specific_forms(self):
        found = []
        for page in README_PAGES + GUIDE_PAGES:
            text = _text(page)
            commands = _fences(text) + re.findall(r"`(python [^`]+)`", text)
            for command in commands:
                if "~/" in command:
                    found.append(f"{page}: ~/ in {command.strip()[:60]}")
                if re.search(r"--json\s+'", command):
                    found.append(f"{page}: single-quoted JSON in {command.strip()[:60]}")
        self.assertEqual(found, [])

    def test_site_faq_names_every_picker_agent(self):
        for page in SITE_PAGES:
            text = _text(page)
            labels = re.findall(r'name="agent" value="[^"]+" data-dir="[^"]+"[^>]*><span>([^<]+)</span>', text)
            faq = text[text.index('id="faq"'):]
            missing = [label for label in labels if not re.search(rf"\b{re.escape(label)}\b", faq)]
            self.assertEqual(missing, [], page)


if __name__ == "__main__":
    unittest.main()
