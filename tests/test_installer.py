from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "install.py"


def run(*args: str, home: Path | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if home is not None:
        env.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home / "data"),
                   XDG_DATA_HOME=str(home / "data"), APPDATA=str(home / "AppData" / "Roaming"),
                   XDG_CONFIG_HOME=str(home / ".config"))
    return subprocess.run([sys.executable, str(INSTALLER), *args], capture_output=True, text=True,
                          encoding="utf-8", env=env)


def make_runtime(home: Path) -> None:
    """A shared venv under `home` whose toolkit is an empty package: enough to register a server."""
    venv = home / "data" / "chemdraw-skill" / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
    site = venv / "Lib" / "site-packages" if os.name == "nt" else next((venv / "lib").glob("python*/site-packages"))
    (site / "cdxml_toolkit").mkdir()
    (site / "cdxml_toolkit" / "__init__.py").write_text("", encoding="utf-8")


GOOSE_CONFIG = ("AppData/Roaming/Block/goose/config" if os.name == "nt" else ".config/goose") + "/config.yaml"


class InstallerTests(unittest.TestCase):
    def test_chemdraw_extras_are_default_where_chemdraw_runs(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("chemdraw_install", INSTALLER)
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)

        for platform in ("win32", "darwin"):
            self.assertIn("office", installer.default_extras(platform))
            self.assertIn("chemscript", installer.default_extras(platform))
        self.assertNotIn("office", installer.default_extras("linux"))

    def test_jsonc_reader_leaves_commas_inside_strings_alone(self) -> None:
        installer = self._installer()
        text = '{"note": "a,]", /* c */ "list": [1, 2, ], // tail\n "url": "http://x/y", }'
        self.assertEqual(json.loads(installer._strip_jsonc(text)),
                         {"note": "a,]", "list": [1, 2], "url": "http://x/y"})

    def test_config_is_backed_up_before_it_is_changed(self) -> None:
        installer = self._installer()
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            config = root / "settings.json"
            config.write_text('{"mcpServers": {"other": {"command": "x"}}}', encoding="utf-8")
            spec = {"path": str(config), "format": "json_key", "root_key": "mcpServers",
                    "entry_key": "cdxml-toolkit", "value": {"command": "python"}}
            result = installer.apply_mcp_configs([spec], "python", "SKILL.md", backups=root / "backups")[0]
            self.assertEqual(result["status"], "configured")
            self.assertEqual(Path(result["backup"]).read_text(encoding="utf-8"),
                             '{"mcpServers": {"other": {"command": "x"}}}')
            written = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(set(written["mcpServers"]), {"other", "cdxml-toolkit"})

    def test_a_commented_config_is_not_rewritten(self) -> None:
        installer = self._installer()
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            config = root / "settings.json"
            original = '{\n  // my servers\n  "mcpServers": {"other": {"command": "x"}}\n}\n'
            config.write_text(original, encoding="utf-8")
            spec = {"path": str(config), "format": "json_key", "root_key": "mcpServers",
                    "entry_key": "cdxml-toolkit", "value": {"command": "python"}}
            result = installer.apply_mcp_configs([spec], "python", "SKILL.md", backups=root / "backups")[0]
            self.assertEqual(result["status"], "manual")
            self.assertIn("cdxml-toolkit", result["snippet"])
            self.assertEqual(config.read_text(encoding="utf-8"), original)

    def _apply(self, installer, path, fmt, text, runs=2, python=r"C:\v\python.exe", skill=r"C:\s\SKILL.md", **spec):
        """Write `text`, register `runs` times and return (last result, text after each run)."""
        path.write_text(text, encoding="utf-8")
        seen = []
        for _ in range(runs):
            result = installer.apply_mcp_configs([{"path": str(path), "format": fmt, **spec}], python, skill,
                                                 backups=path.parent / "backups")[0]
            seen.append(path.read_text(encoding="utf-8"))
        return result, seen

    def test_registering_again_keeps_everything_beside_our_own_entry(self) -> None:
        installer = self._installer()
        cases = {
            "goose_yaml": "extensions:\n  developer:\n    enabled: true\n  # mine\nGOOSE_PROVIDER: openai\nGOOSE_MODEL: x\n",
            "codex_toml": 'model = "m"\n\n[mcp_servers.other]\ncommand = "node"\n\n# last\n[history]\nmax = 1\n',
            "aider_yaml": "read:\n- CONVENTIONS.md\nmodel: x\n",
            "dsh_cordis_yaml": "- insert:\n    - id: other\n",
        }
        with tempfile.TemporaryDirectory() as raw:
            for fmt, text in cases.items():
                with self.subTest(fmt=fmt):
                    result, (first, second) = self._apply(installer, Path(raw) / fmt, fmt, text)
                    self.assertEqual(result["status"], "configured")
                    self.assertEqual(first, second)
                    for line in text.splitlines():
                        self.assertIn(line + "\n", first)
                    # A new interpreter path replaces the entry and nothing else.
                    result, (moved,) = self._apply(installer, Path(raw) / fmt, fmt, first, runs=1, python="/n/py")
                    if fmt != "aider_yaml":
                        self.assertEqual(moved, first.replace(json.dumps(r"C:\v\python.exe"), '"/n/py"'))

    def test_existing_entries_in_other_spellings_are_updated_or_left_alone(self) -> None:
        installer = self._installer()
        updated = {
            "codex_toml": ['[mcp_servers."cdxml-toolkit"]\ncommand = "old"\n[z]\na = 1\n',
                           '[mcp_servers.cdxml-toolkit] # mine\ncommand = "old"\n\n[z]\na = 1\n'],
            "goose_yaml": ["extensions: {}\nz: 1\n", 'extensions:\n    "cdxml-toolkit":\n        cmd: old\n    b:\n        c: 1\n',
                           "z: 1"],
            "aider_yaml": ["read: CONVENTIONS.md # c\nz: 1\n", "read:\nz: 1\n"],
        }
        manual = {
            "codex_toml": ['[mcp_servers]\ncdxml-toolkit = { command = "old" }\n', 'mcp_servers = { other = { command = "x" } }\n'],
            "goose_yaml": ["extensions: {a: {enabled: true}}\n", "{extensions: {}}\n", "extensions:\nextensions:\n"],
            "aider_yaml": ["read: [CONVENTIONS.md]\n"],
            "dsh_cordis_yaml": ["[{insert: []}]\n"],
        }
        with tempfile.TemporaryDirectory() as raw:
            for fmt, texts in updated.items():
                for text in texts:
                    with self.subTest(fmt=fmt, text=text):
                        result, (first, second) = self._apply(installer, Path(raw) / fmt, fmt, text)
                        self.assertEqual(result["status"], "configured")
                        self.assertEqual(first, second)
                        self.assertNotIn("old", first)
                        if fmt == "codex_toml":
                            self.assertEqual(first.count("[mcp_servers"), 1)
                            self.assertIn("[z]\na = 1\n", first)
                        else:
                            keys = [line.split(":")[0] for line in first.splitlines() if line[:1].isalpha()]
                            self.assertEqual(len(keys), len(set(keys)), first)
            self.assertIn("  - CONVENTIONS.md\n",
                          self._apply(installer, Path(raw) / "a", "aider_yaml", updated["aider_yaml"][0])[1][0])
            for fmt, texts in manual.items():
                for text in texts:
                    with self.subTest(fmt=fmt, text=text):
                        result, seen = self._apply(installer, Path(raw) / fmt, fmt, text)
                        self.assertEqual(result["status"], "manual")
                        self.assertTrue(result["snippet"])
                        self.assertEqual(seen[-1], text)

    def test_codex_entries_are_as_safe_without_a_toml_parser(self) -> None:
        # Python 3.9 and 3.10 have no tomllib.
        installer = self._installer()
        with tempfile.TemporaryDirectory() as raw, mock.patch.object(installer, "_load_toml", return_value=None):
            path = Path(raw) / "c.toml"
            result, (first, _) = self._apply(installer, path, "codex_toml",
                                             "[mcp_servers.'cdxml-toolkit'] # mine\ncommand = 'old'\n[z]\na = 1\n")
            self.assertEqual(result["status"], "configured")
            self.assertNotIn("old", first)
            self.assertIn("[z]\na = 1\n", first)
            for text in ('[mcp_servers]\ncdxml-toolkit = {}\n', 'mcp_servers = {}\n'):
                result, seen = self._apply(installer, path, "codex_toml", text)
                self.assertEqual((result["status"], seen[-1]), ("manual", text))

    def test_json_configs_with_a_byte_order_mark_and_odd_sections(self) -> None:
        installer = self._installer()
        spec = {"root_key": "mcpServers", "entry_key": "cdxml-toolkit", "value": {"command": "p"}}
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "c.json"
            result, (first, _) = self._apply(installer, path, "json_key", '\ufeff{"a": 1, "mcpServers": null}', **spec)
            self.assertEqual(result["status"], "configured")
            self.assertEqual(json.loads(first), {"a": 1, "mcpServers": {"cdxml-toolkit": {"command": "p"}}})
            for text in ('[1]', '{"mcpServers": ["x"]}', '{"a": 1, "a": 2}', '{"a": '):
                result, seen = self._apply(installer, path, "json_key", text, **spec)
                self.assertEqual((result["status"], seen[-1]), ("manual", text))

    def _check(self, installer, fmt, text, expected, **spec):
        """Register twice: `expected` is the resulting text, or None when the file must be left to the user."""
        with self.subTest(fmt=fmt, text=text), tempfile.TemporaryDirectory() as raw:
            result, seen = self._apply(installer, Path(raw) / "c", fmt, text, python="/n/py", skill="C:/x/SKILL.md", **spec)
            self.assertEqual(result["status"], "manual" if expected is None else "configured", result)
            self.assertEqual(seen, [text if expected is None else expected] * 2)
            if expected is None:
                self.assertTrue(result["snippet"])
                self.assertFalse((Path(raw) / "backups").exists())
            elif fmt.endswith("yaml"):
                try:
                    import yaml
                except ImportError:
                    return
                yaml.compose(expected)

    def test_an_upgrade_keeps_the_settings_inside_a_text_entry(self) -> None:
        installer = self._installer()
        full = ' "cdxml_toolkit.mcp_runtime", "--profile", "full"'
        toml = ('[mcp_servers.cdxml-toolkit] # mine\n# note\n%s = %s # c\nargs = ["-m",' + full + ']\n'
                'startup_timeout_sec = 60\nenabled = false\nenv = { CHEMDRAW_EXE = "D:/c.exe" }\n\n'
                '[mcp_servers.cdxml-toolkit.tools]\na = 1\n')
        for key, old in (("command", '"old"'), ("command", "'C:\\old'"), ('"command"', '"C:\\\\old"')):
            self._check(installer, "codex_toml", toml % (key, old), toml % (key, '"/n/py"'))
            with mock.patch.object(installer, "_load_toml", return_value=None):
                self._check(installer, "codex_toml", toml % (key, old), toml % (key, '"/n/py"'))
        lines = '[mcp_servers.cdxml-toolkit]\nargs = [\n  "-m",\n ' + full + ',\n]\ncommand = %s'
        self._check(installer, "codex_toml", lines % '"old"', lines % '"/n/py"')
        for body in ('command = "uv"\nargs = ["run", "-m",' + full + ']\n', 'url = "http://x"\n',
                     'command = "x"\nargs = [ # c\n "-m",' + full + ']\n', 'command = """x"""\n'):
            self._check(installer, "codex_toml", "[mcp_servers.cdxml-toolkit]\n" + body, None)
            with mock.patch.object(installer, "_load_toml", return_value=None):
                self._check(installer, "codex_toml", "[mcp_servers.cdxml-toolkit]\n" + body, None)

        goose = ("extensions:\n  cdxml-toolkit: # mine\n    enabled: false\n    type: stdio\n    name: cdxml-toolkit\n"
                 "    cmd: %s # c\n    args:\n    - -m\n    - 'cdxml_toolkit.mcp_runtime' # m\n    - --profile\n    - full\n"
                 "    envs: &e\n      cmd: x\n    timeout: 900\n    description: d\n  other:\n    envs: *e\nz: 1\n")
        for old in ("old", "'C:\\o # d'", '"C:\\\\o"'):
            self._check(installer, "goose_yaml", goose % old, goose % '"/n/py"')
        inline = ("extensions:\n  cdxml-toolkit:\n    args: [-m, 'cdxml_toolkit.mcp_runtime', --profile, full]\n    cmd: %s\n"
                  "    enabled: false\n    type: stdio\n    name: n\n    timeout: 9\n    description: d\n")
        self._check(installer, "goose_yaml", inline % "old", inline % '"/n/py"')
        for body in ("cmd: uv\n    args: [run, -m, cdxml_toolkit.mcp_runtime]", "type: sse\n    uri: http://x",
                     "<<: *b\n    cmd: x", "cmd: x\n    <<: *b", "cmd: &c x", "cmd: >-\n      x"):
            self._check(installer, "goose_yaml", f"extensions:\n  cdxml-toolkit:\n    {body}\n", None)

        for fmt, extra in (("dsh_cordis_yaml", "        env:\n          A: b\n"),
                           ("continue_yaml", "    env:\n      A: b\n")):
            with tempfile.TemporaryDirectory() as raw:
                written = self._apply(installer, Path(raw) / "c", fmt, "", runs=1, python="old")[1][0]
            pad = extra[:extra.index("e")]
            args = next(line for line in written.splitlines(True) if "cdxml_toolkit.mcp_runtime" in line)
            mine = written.replace(args, args + args.split("-")[0] + "- --profile\n" + args.split("-")[0] + "- full\n" + extra)
            self._check(installer, fmt, mine, mine.replace(pad + 'command: "old"', pad + 'command: "/n/py"'))
        self._check(installer, "continue_yaml", "name: x\nmcpServers:\n  - name: other\n    command: x\n", None)

    def test_an_upgrade_keeps_the_settings_inside_a_json_entry(self) -> None:
        installer = self._installer()
        ours = ["-m", "cdxml_toolkit.mcp_runtime"]
        full = [*ours, "--profile", "full"]
        spec = {"root_key": "s", "entry_key": "cdxml-toolkit", "value": {"command": "/n/py", "args": ours, "disabled": False}}

        def text(entry, root="s"):
            return json.dumps({root: {"cdxml-toolkit": entry}}, indent=2) + "\n"

        mine = {"command": "old", "args": full, "env": {"A": "b"}, "disabled": True}
        self._check(installer, "json_key", text(mine), text({**mine, "command": "/n/py"}), **spec)
        self._check(installer, "json_key", text({"command": "old"}), text(spec["value"]), **spec)
        self._check(installer, "json_key", text({}), text(spec["value"]), **spec)
        for entry in ({"url": "http://x"}, {"command": "uv", "args": ["run", *full]}, {"command": {"path": "x"}}, "x",
                      {"command": "python -m cdxml_toolkit.mcp_runtime --profile full"}, {"command": "x", "args": "-m y"}):
            self._check(installer, "json_key", text(entry), None, **spec)
        mine = {"type": "local", "command": ["old", *full], "enabled": False, "environment": {"A": "b"}}
        self._check(installer, "opencode_json", text(mine, "mcp"), text({**mine, "command": ["/n/py", *full]}, "mcp"))
        self._check(installer, "opencode_json", text({"command": "old"}, "mcp"), None)

    def test_yaml_files_stay_valid_or_are_left_alone(self) -> None:
        installer = self._installer()
        with tempfile.TemporaryDirectory() as raw:
            block = self._apply(installer, Path(raw) / "c", "dsh_cordis_yaml", "", runs=1, python="/n/py")[1][0]
        for text in ("extensions:\n  cdxml-toolkit: &t\n    enabled: true\n  other: *t\n",
                     "extensions:\n  cdxml-toolkit:\n    &t\n    cmd: x\n  other: *t\n", "a: 1\n...\n"):
            self._check(installer, "goose_yaml", text, None)
        for text in ("- a: 1\n...\n", "- a: 1\n---\n- b: 1\n", "a: 1\n", "- id: mcp-cdxml-toolkit\n",
                     block.replace("# END chemdraw-skill mcp\n", "")):
            self._check(installer, "dsh_cordis_yaml", text, None)
        for text in ("---\n- a: 1\n", "# c\n", "# note\n\n" * 200, "\n" * 200 + "---\n", "-\n  a: 1\n"):
            self._check(installer, "dsh_cordis_yaml", text, text + block)
        self._check(installer, "dsh_cordis_yaml", "# c\n[]\n", "# c\n" + block)
        indented = "".join(line if line.startswith("#") else "  " + line for line in block.splitlines(True))
        self._check(installer, "dsh_cordis_yaml", "  - a: 1\n", "  - a: 1\n" + indented)

    def test_aider_reads_the_skill_only_when_the_list_names_it(self) -> None:
        installer = self._installer()
        item = '  - "C:/x/SKILL.md"\n'
        for text, expected in (
                ("# read: C:/x/SKILL.md\nmodel: y\n", "# read: C:/x/SKILL.md\nmodel: y\nread:\n" + item),
                ("read:\n  - C:/x/SKILL.md.bak\n", "read:\n" + item + "  - C:/x/SKILL.md.bak\n"),
                ("read:\n  # - C:/x/SKILL.md\n  - a.md\n", "read:\n" + item + "  # - C:/x/SKILL.md\n  - a.md\n"),
                ("lint-cmd: C:/x/SKILL.md\n", "lint-cmd: C:/x/SKILL.md\nread:\n" + item),
                ("read: a.md # c\n", "read:  # c\n" + item + "  - a.md\n"),
                ("read: []\n", "read:\n" + item)):
            self._check(installer, "aider_yaml", text, expected)
        for text in ("read: C:/x/SKILL.md # c\n", "read: 'C:/x/SKILL.md' # c\n", "read: [a.md, C:/x/SKILL.md]\n",
                     'read: ["a, b.md",\n  "C:/x/SKILL.md"]\n', "read:\n- a.md\n- 'C:/x/SKILL.md' # c\n"):
            self._check(installer, "aider_yaml", text, text)
        self._check(installer, "aider_yaml", "read: [C:/x/SKILL.md.bak]\n", None)

    def test_bracket_lists_are_read_in_every_layout(self) -> None:
        installer = self._installer()
        for text in ('read: [\n  "C:/x/SKILL.md"\n]\nmodel: y\n', 'read: [\n"C:/x/SKILL.md",\n] # c\nmodel: y\n',
                     "read: [ # c, d\n  a.md, # e, ]\n  # f\n  C:/x/SKILL.md # g\n  ]\n",
                     "read: [C:/O'B/a.md, C:/x/SKILL.md]\n", 'read: ["a # b.md", my notes#1.md, C:/x/SKILL.md]\n'):
            self._check(installer, "aider_yaml", text, text)
        for text in ("read: [\n  a.md # C:/x/SKILL.md\n]\n", "read: [[C:/x/SKILL.md]]\n", "read: [a.md, C:/x/SKILL.md\n",
                     "read: ['C:/x/SKILL.md': 1]\n", "read: [a.md,, C:/x/SKILL.md]\n"):
            self._check(installer, "aider_yaml", text, None)
        goose = ('extensions:\n  cdxml-toolkit:\n    enabled: true\n    type: stdio\n    name: n\n    cmd: %s\n    args: [\n'
                 '      "-m", "cdxml_toolkit.mcp_runtime", # m\n    ]\n    timeout: 9\n    description: d\nz: 1\n')
        self._check(installer, "goose_yaml", goose % "old", goose % '"/n/py"')
        self._check(installer, "goose_yaml", "extensions:\n  cdxml-toolkit:\n    cmd: old\n    args: [\n    ]\n", None)

    def test_goose_is_registered_in_the_folder_it_reads(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw).resolve()
            spec, = self._installer()._mcp_specs(["goose"], home, "p")
        self.assertEqual(Path(spec["path"]), home / GOOSE_CONFIG)

    def test_a_section_cut_off_inside_a_bracket_is_left_alone(self) -> None:
        installer = self._installer()
        ours = ("  cdxml-toolkit:\n    enabled: true\n    type: stdio\n    name: n\n    cmd: %s\n"
                "    args: [-m, cdxml_toolkit.mcp_runtime]\n    timeout: 9\n    description: d\n")
        head = "extensions:\n  other:\n    env: {\n      A: b\n"
        self._check(installer, "goose_yaml", head + "}\n" + ours % "old", None)
        for text in (head + "    }\n", 'extensions:\n  other:\n    description: "a [ b" # it\'s [\n'):
            self._check(installer, "goose_yaml", text + ours % "old", text + ours % '"/n/py"')
        self._check(installer, "aider_yaml", "read:\n  - a.md\n     - C:/x/SKILL.md\n",
                    'read:\n  - "C:/x/SKILL.md"\n  - a.md\n     - C:/x/SKILL.md\n')

    def test_continue_updates_only_the_server_of_our_name(self) -> None:
        installer = self._installer()
        head = "name: cdxml-toolkit\nversion: 1.0.0\nschema: v1\n"
        files = "  - name: files\n    command: files-server.exe\n    env:\n      ROOT: D:/d\n"
        args = "    args: [-m, cdxml_toolkit.mcp_runtime]\n"
        self._check(installer, "continue_yaml", head + "mcpServers:\n" + files, None)
        self._check(installer, "continue_yaml", head, None)
        nested = "  - name: files\n    command: x\n    env:\n      name: cdxml-toolkit\n"
        self._check(installer, "continue_yaml", "mcpServers:\n" + nested, None)
        for ours in ("  - name: cdxml-toolkit # c\n    command: %s\n" + args, "  - command: %s # c\n" + args + "    name: 'cdxml-toolkit'\n",
                     "  -\n    name: cdxml-toolkit\n    command: %s\n" + args + "    env:\n      command: y\n"):
            for text in ("mcpServers:\n" + files + ours + "z: 1\n", "mcpServers:\n" + ours + files):
                self._check(installer, "continue_yaml", text % "old", text % '"/n/py"')
            self._check(installer, "continue_yaml", "mcpServers:\n" + (ours + ours) % ("a", "b"), None)
        self._check(installer, "continue_yaml", "mcpServers:\n  - name: cdxml-toolkit\n    <<: *b\n    command: x\n", None)

    def test_config_line_ends_are_kept(self) -> None:
        installer = self._installer()
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "c.toml"
            for newline in (b"\n", b"\r\n"):
                path.write_bytes(b'model = "m"' + newline)
                installer.apply_mcp_configs([{"path": str(path), "format": "codex_toml"}], "p", "s")
                data = path.read_bytes()
                self.assertEqual(data.count(b"\r\n") == data.count(b"\n"), newline == b"\r\n")

    def test_a_folder_in_use_is_left_unchanged_and_the_others_are_installed(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            busy, free = root / "a" / "chemdraw", root / "b" / "chemdraw"
            for folder in (busy, free):
                (folder / "references").mkdir(parents=True)
                (folder / "SKILL.md").write_text("old", encoding="ascii")
                (folder / "references" / "r.md").write_text("old", encoding="ascii")
            real = os.rename

            def rename(source, target):
                if Path(source) == busy:
                    raise PermissionError(13, "in use", str(source))
                return real(source, target)

            with mock.patch.object(install.os, "rename", side_effect=rename), \
                    mock.patch("builtins.print") as printed:
                code = install.main(["--destination", str(busy), str(free), "--backup-root", str(root / "k"), "--apply"])
            record = json.loads(printed.call_args_list[-1].args[0])
            self.assertEqual(code, 1)
            self.assertEqual(record["status"], "installed_with_failures")
            self.assertEqual(record["installations"][0]["status"], "failed")
            self.assertIn("left unchanged", record["installations"][0]["error"])
            self.assertEqual(sorted(p.relative_to(busy).as_posix() for p in busy.rglob("*")),
                             ["SKILL.md", "references", "references/r.md"])
            self.assertEqual({p.name for p in busy.parent.iterdir()}, {"chemdraw", "chemdraw-figures"})
            self.assertNotEqual((free / "SKILL.md").read_text(encoding="utf-8"), "old")

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to move a folder with an open file")
    def test_the_open_file_is_named(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            skill = root / "chemdraw"
            skill.mkdir()
            for name in ("SKILL.md", "a.txt", "z.txt"):
                (skill / name).write_text("old", encoding="ascii")
            with (skill / "a.txt").open():
                with self.assertRaisesRegex(OSError, r"a\.txt open"):
                    install.install_one(skill, install.fingerprint(install.SOURCE), root / "k")
            self.assertEqual(sorted(p.name for p in skill.iterdir()), ["SKILL.md", "a.txt", "z.txt"])
            self.assertEqual([p.name for p in root.iterdir()], ["chemdraw"])

    def test_mcp_is_never_registered_silently_or_without_a_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            for args in (("--agent", "cursor", "--project", str(home / "p")), ("--destination", str(home / "d" / "chemdraw"))):
                record = json.loads(run(*args, "--mcp", home=home).stdout)
                self.assertEqual(record["mcp"], [])
                self.assertTrue(any("--mcp registered nothing" in w for w in record["warnings"]))
            record = json.loads(run("--agent", "claude", "--mcp", home=home).stdout)
            self.assertEqual([item["status"] for item in record["mcp"]], ["skipped"])
            self.assertIn("--runtime", record["mcp"][0]["reason"])
            applied = run("--agent", "claude", "--mcp", "--apply", home=home)
            self.assertEqual(applied.returncode, 1)
            self.assertFalse((home / ".claude.json").exists())

    def test_mcp_is_not_registered_after_a_failed_runtime_install(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            with mock.patch.object(install.Path, "home", return_value=home), \
                    mock.patch.object(install, "install_runtime", side_effect=OSError("no network")), \
                    mock.patch.object(install, "runtime_plan", return_value={"action": "create", "python": "py"}), \
                    mock.patch("builtins.print") as printed:
                code = install.main(["--agent", "claude", "--runtime", "--mcp", "--apply",
                                     "--backup-root", str(home / "k")])
            record = json.loads(printed.call_args_list[-1].args[0])
            self.assertEqual(code, 1)
            self.assertEqual(record["mcp"][0]["status"], "skipped")
            self.assertFalse((home / ".claude.json").exists())

    def test_a_venv_interpreter_is_compared_by_its_own_path(self) -> None:
        installer = self._installer()
        with tempfile.TemporaryDirectory() as raw:
            skill = Path(raw) / "skills" / "chemdraw"
            skill.mkdir(parents=True)
            shared = installer.venv_python(installer.cdx.default_runtime_dir())
            other = Path(raw) / "elsewhere" / "python"
            # A venv's python is often a link to the base interpreter: following links
            # would make two different environments look like the same one.
            with mock.patch.object(Path, "resolve", lambda self, *a, **k: Path("/usr/bin/python3")):
                self.assertFalse(installer.needs_local_config(skill, shared))
                self.assertTrue(installer.needs_local_config(skill, other))

    def test_a_python_managed_by_uv_is_found(self) -> None:
        installer = self._installer()
        with tempfile.TemporaryDirectory() as raw:
            managed = Path(raw) / "python"
            managed.write_text("", encoding="utf-8")
            answer = subprocess.CompletedProcess([], 0, stdout=f"{managed}\n", stderr="")

            def probe(command):
                return (3, 12, 64) if command == [str(managed)] else (3, 14, 64)

            with mock.patch.object(installer.shutil, "which", lambda name: "uv" if name == "uv" else None):
                with mock.patch.object(installer.subprocess, "run", return_value=answer):
                    with mock.patch.object(installer, "probe_python", probe):
                        command, _rejected = installer.probe_candidates(None)
            self.assertEqual(command, [str(managed)])

    def _installer(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("chemdraw_install", INSTALLER)
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        return installer

    def test_venv_creation_has_a_time_limit(self) -> None:
        installer = self._installer()
        calls = []
        with tempfile.TemporaryDirectory() as temp:
            plan = {"venv": str(Path(temp) / "venv"), "python": "python", "action": "create",
                    "base_python": ["python"], "extras": [], "toolkit_path": None}
            with mock.patch.object(installer.subprocess, "run",
                                   side_effect=lambda command, **kw: calls.append((command, kw))):
                installer.install_runtime(plan, installer.SOURCE)
        venv = next(kw for command, kw in calls if command[1:3] == ["-m", "venv"])
        self.assertGreater(venv["timeout"], 0)

    def test_opsin_download_is_verified_before_it_is_kept(self) -> None:
        installer = self._installer()
        payload = b"opsin jar bytes"
        digest = __import__("hashlib").sha256(payload).hexdigest()

        class Response:
            def __init__(self, data):
                self.data = data

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, size=-1):
                data, self.data = (self.data, b"") if size < 0 else (self.data[:size], self.data[size:])
                return data

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "opsin"
            jar = installer.install_opsin(folder, sha256=digest, opener=lambda url, timeout: Response(payload))
            self.assertEqual(jar.read_bytes(), payload)
            self.assertEqual(jar.name, installer.OPSIN_JAR_NAME)
            jar.unlink()
            with self.assertRaisesRegex(OSError, "SHA-256"):
                installer.install_opsin(folder, sha256="0" * 64, opener=lambda url, timeout: Response(payload))
            self.assertEqual(list(folder.iterdir()), [])

    def test_opsin_proposal_downloads_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run("--opsin", home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            opsin = json.loads(result.stdout)["opsin"]
            self.assertEqual(opsin["action"], "download")
            self.assertTrue(opsin["url"].startswith("https://github.com/dan2097/opsin/releases/download/"))
            self.assertEqual(Path(opsin["path"]).parent, home / "data" / "chemdraw-skill" / "opsin")
            self.assertFalse((home / "data" / "chemdraw-skill" / "opsin").exists())

    def test_default_proposal_targets_the_claude_skill_folder_and_installs_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run(home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            proposal = json.loads(result.stdout)
            self.assertEqual(proposal["status"], "proposal")
            [item] = proposal["installations"]
            self.assertEqual(Path(item["destination"]).parts[-3:], (".claude", "skills", "chemdraw"))
            self.assertEqual(proposal["runtime"], {"action": "skip"})
            self.assertFalse((home / ".claude").exists())

    def test_companion_skill_is_planned_and_installed_beside_chemdraw(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            skills = home / ".claude" / "skills"
            plan = json.loads(run(home=home).stdout)
            [companion] = plan["companion_installations"]
            self.assertEqual(Path(companion["destination"]), skills / "chemdraw-figures")
            self.assertFalse(companion["existing"])
            self.assertFalse(skills.exists())
            result = run("--apply", home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads(result.stdout)
            figures = ROOT / "skill" / "chemdraw-figures"
            self.assertTrue((skills / "chemdraw" / "SKILL.md").is_file())
            self.assertEqual(install.fingerprint(skills / "chemdraw-figures"), install.fingerprint(figures))
            self.assertEqual(record["companion_installations"][0]["installed_fingerprint"],
                             install.fingerprint(figures))
            self.assertEqual(sorted(p.name for p in skills.iterdir()), ["chemdraw", "chemdraw-figures"])
            self.assertFalse((skills / "chemdraw-figures" / "runtime.local.json").exists())

    def test_the_fingerprint_never_reads_the_files_it_leaves_out(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tests").mkdir()
            (root / "SKILL.md").write_text("skill", encoding="ascii")
            (root / "tests" / "test_a.py").write_text("x = 1", encoding="ascii")
            (root / "runtime.local.json").write_text("{}", encoding="ascii")
            before = install.fingerprint(root)
            real = install.check_installation.file_digest
            read = []
            with mock.patch.object(install.check_installation, "file_digest",
                                   side_effect=lambda p: read.append(Path(p).relative_to(root).as_posix()) or real(p)):
                (root / "tests" / "test_a.py").write_text("x = 2", encoding="ascii")
                self.assertEqual(install.fingerprint(root), before)
            self.assertEqual(read, ["SKILL.md"])

    def test_reinstall_backs_up_an_old_companion_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            old = home / ".claude" / "skills" / "chemdraw-figures"
            old.mkdir(parents=True)
            (old / "SKILL.md").write_text("old", encoding="ascii")
            record = json.loads(run("--apply", home=home).stdout)
            backup = Path(record["companion_installations"][0]["backup"])
            self.assertEqual((backup / "SKILL.md").read_text(encoding="ascii"), "old")
            self.assertEqual((backup / "BACKUP_ORIGIN.txt").read_text(encoding="utf-8").strip(), str(old))
            self.assertNotEqual((old / "SKILL.md").read_text(encoding="utf-8"), "old")

    def test_failed_companion_install_restores_the_previous_copy(self) -> None:
        install = self._module()
        source = ROOT / "skill" / "chemdraw-figures"
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            target = home / "skills" / "chemdraw-figures"
            target.mkdir(parents=True)
            (target / "SKILL.md").write_text("old", encoding="ascii")
            real = install.fingerprint(source)
            with mock.patch.object(install, "fingerprint", side_effect=[real, "corrupted"]):
                with self.assertRaises(RuntimeError):
                    install.install_one(target, real, home / "backups", source)
            self.assertEqual((target / "SKILL.md").read_text(encoding="ascii"), "old")
            self.assertEqual([p.name for p in target.parent.iterdir()], ["chemdraw-figures"])

    def test_companion_folder_follows_every_destination_and_agent(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            plan = json.loads(run("--agent", "agents", "--agent", "gemini", home=home).stdout)
            chem = [Path(i["destination"]) for i in plan["installations"]]
            comp = [Path(i["destination"]) for i in plan["companion_installations"]]
            self.assertEqual(comp, [p.parent / "chemdraw-figures" for p in chem])
            custom = home / "custom" / "chemdraw"
            plan = json.loads(run("--destination", str(custom), home=home).stdout)
            self.assertEqual(Path(plan["companion_installations"][0]["destination"]),
                             custom.parent / "chemdraw-figures")

    def test_companion_folder_linked_to_its_source_is_left_alone(self) -> None:
        install = self._module()
        source = ROOT / "skill" / "chemdraw-figures"
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp).resolve() / "chemdraw-figures"
            try:
                os.symlink(source, link, target_is_directory=True)
            except OSError:
                if os.name != "nt":
                    raise
                made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(source)],
                                      capture_output=True, text=True)
                if made.returncode != 0:
                    self.skipTest("directory links unavailable")
            self.assertTrue(install._is_link_to_source(link, source=source))
            self.assertFalse(install._is_link_to_source(link))

    def test_every_agent_preset_has_user_and_project_folders(self) -> None:
        agents = [
            "claude", "agents", "codex", "gemini", "antigravity",
            "copilot", "cursor", "windsurf", "opencode", "kimi", "pi",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            result = run("--agent", *agents, "--project", tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            folders = {Path(i["destination"]).relative_to(Path(tmp).resolve()).as_posix()
                       for i in json.loads(result.stdout)["installations"]}
        self.assertEqual(folders, {f"{d}/skills/chemdraw" for d in
                                   (".claude", ".agents", ".gemini", ".agent", ".github", ".cursor",
                                    ".windsurf", ".opencode", ".kimi-code", ".pi")})

    def test_codex_antigravity_and_windsurf_user_and_project_presets(self) -> None:
        installer = self._installer()
        self.assertIn(".pytest_cache", installer.IGNORED)
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run("--agent", "codex", "antigravity", "windsurf", home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            user_folders = [
                Path(i["destination"]).relative_to(home).as_posix()
                for i in json.loads(result.stdout)["installations"]
            ]
            self.assertEqual(
                user_folders,
                [
                    ".agents/skills/chemdraw",
                    ".gemini/antigravity/skills/chemdraw",
                    ".codeium/windsurf/skills/chemdraw",
                ],
            )
            # Passing both `agents` and `codex` deduplicates the shared `.agents/skills/chemdraw` target.
            dedup = run("--agent", "agents", "codex", home=home)
            self.assertEqual(dedup.returncode, 0, dedup.stderr)
            self.assertEqual(len(json.loads(dedup.stdout)["installations"]), 1)

    def test_kimi_and_pi_user_folders_are_the_ones_the_agents_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run("--agent", "kimi", "pi", home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            folders = {Path(i["destination"]).relative_to(home).as_posix()
                       for i in json.loads(result.stdout)["installations"]}
        self.assertEqual(folders, {".kimi-code/skills/chemdraw", ".pi/agent/skills/chemdraw"})

    def test_agent_auto_detects_existing_agent_folders_and_falls_back_when_none_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "home"
            home.mkdir()
            # Fallback when no agent folders exist yet: claude + agents.
            empty = run("--agent", "auto", home=home)
            self.assertEqual(empty.returncode, 0, empty.stderr)
            empty_folders = [
                Path(i["destination"]).relative_to(home).as_posix()
                for i in json.loads(empty.stdout)["installations"]
            ]
            self.assertEqual(empty_folders, [".claude/skills/chemdraw", ".agents/skills/chemdraw"])

            # Detect existing user-level agent folders (.claude, .gemini, .codex, .kimi).
            (home / ".claude").mkdir()
            (home / ".gemini").mkdir()
            (home / ".codex").mkdir()
            (home / ".kimi").mkdir()
            detected = run("--agent", "auto", home=home)
            self.assertEqual(detected.returncode, 0, detected.stderr)
            user_folders = {
                Path(i["destination"]).relative_to(home).as_posix()
                for i in json.loads(detected.stdout)["installations"]
            }
            self.assertEqual(
                user_folders,
                {
                    ".claude/skills/chemdraw",
                    ".gemini/skills/chemdraw",
                    ".agents/skills/chemdraw",
                    ".kimi-code/skills/chemdraw",
                },
            )

            # Detect project-level agent folders (.github and .cursor).
            project = Path(tmp).resolve() / "workspace"
            (project / ".github").mkdir(parents=True)
            (project / ".cursor").mkdir(parents=True)
            proj_res = run("--agent", "auto", "--project", str(project), home=home)
            self.assertEqual(proj_res.returncode, 0, proj_res.stderr)
            proj_folders = {
                Path(i["destination"]).relative_to(project).as_posix()
                for i in json.loads(proj_res.stdout)["installations"]
            }
            self.assertEqual(proj_folders, {".github/skills/chemdraw", ".cursor/skills/chemdraw"})

    def test_apply_installs_each_agent_copy_with_a_manifest_and_no_caches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run("--agent", "claude", "agents", "--apply", home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads(result.stdout)
            for item in record["installations"]:
                self.assertEqual(item["installed_fingerprint"], record["source_fingerprint"])
                skill = Path(item["destination"])
                self.assertEqual(list(skill.rglob("__pycache__")), [])
                self.assertFalse((skill / "tests").exists())
                check = subprocess.run([sys.executable, str(skill / "scripts" / "check_installation.py")],
                                       capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)

    def test_reinstall_moves_the_old_copy_outside_every_skill_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            skill = home / ".claude" / "skills" / "chemdraw"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("old", encoding="ascii")
            result = run("--apply", home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            backup = Path(json.loads(result.stdout)["installations"][0]["backup"])
            self.assertEqual((backup / "SKILL.md").read_text(encoding="ascii"), "old")
            self.assertEqual((backup / "BACKUP_ORIGIN.txt").read_text(encoding="utf-8").strip(), str(skill))
            self.assertNotIn("skills", backup.relative_to(home).parts)
            self.assertNotEqual((skill / "SKILL.md").read_text(encoding="utf-8"), "old")

    def test_failed_install_restores_the_previous_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            skill = home / ".claude" / "skills" / "chemdraw"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("old", encoding="ascii")
            install = self._module()
            real = install.fingerprint(install.SOURCE)
            # The staged copy verifies, the swapped-in copy does not: the old copy must come back.
            with mock.patch.object(install, "fingerprint", side_effect=[real, "corrupted"]):
                with self.assertRaises(RuntimeError):
                    install.install_one(skill, real, home / "backups")
            self.assertEqual((skill / "SKILL.md").read_text(encoding="ascii"), "old")
            self.assertEqual([p.name for p in skill.parent.iterdir()], ["chemdraw"])

    def test_runtime_proposal_uses_one_shared_venv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run("--agent", "claude", "gemini", "--runtime", "--python", sys.executable,
                         "--extras", "publication", home=home)
        if not ((3, 10) <= sys.version_info[:2] <= (3, 13)):
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("3.10-3.13", result.stdout + result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        runtime = json.loads(result.stdout)["runtime"]
        self.assertEqual(runtime["action"], "create")
        self.assertEqual(Path(runtime["venv"]).parts[-2:], ("chemdraw-skill", "venv"))
        self.assertEqual(runtime["extras"], ["publication"])
        # The runtime is built from the toolkit bundled in this checkout, never from elsewhere.
        self.assertEqual(Path(runtime["toolkit_path"]), (ROOT / "toolkit").resolve())

    def test_runtime_reuses_a_venv_beside_an_existing_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            venv = home / ".claude" / "skills" / "chemdraw-venv"
            python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python.parent.mkdir(parents=True)
            python.write_bytes(b"")
            result = run("--runtime", home=home)
            self.assertEqual(result.returncode, 0, result.stderr)
            runtime = json.loads(result.stdout)["runtime"]
        self.assertEqual(runtime["action"], "reuse")
        self.assertEqual(Path(runtime["venv"]).name, "chemdraw-venv")

    def _module(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import install
        finally:
            sys.path.pop(0)
        return install

    def test_base_python_path_with_spaces_is_passed_as_one_argument(self) -> None:
        install = self._module()
        base = r"C:\Program Files\Python312\python.exe" if os.name == "nt" else "/opt/my python/bin/python3"
        with tempfile.TemporaryDirectory() as tmp:
            venv = Path(tmp) / "venv"
            plan = {"action": "create", "venv": str(venv), "python": str(install.venv_python(venv)),
                    "base_python": [base], "extras": ["publication"], "toolkit_path": None}
            with mock.patch.object(install.subprocess, "run") as run:
                run.return_value.returncode = 0
                install.install_runtime(plan, install.SOURCE)
        self.assertEqual(run.call_args_list[0].args[0][:3], [base, "-m", "venv"])

    def test_runtime_proposal_keeps_the_base_command_as_a_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run("--runtime", "--python", sys.executable, home=home)
        if not ((3, 10) <= sys.version_info[:2] <= (3, 13)):
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["runtime"]["base_python"], [sys.executable])

    def test_runtime_location_is_recorded_for_installations_and_the_checkout(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            copy, checkout = root / "skills" / "chemdraw", root / "repo" / "skill" / "chemdraw"
            copy.mkdir(parents=True)
            checkout.mkdir(parents=True)
            python = root / "elsewhere" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            written = install.record_runtime([copy, checkout], python)["written"]
            self.assertEqual(written, [copy / "runtime.local.json", checkout / "runtime.local.json"])
            self.assertEqual(json.loads((checkout / "runtime.local.json").read_text(encoding="utf-8")),
                             {"runtime_python": str(python)})
            # A venv in a searched location needs no record.
            beside = install.venv_python(copy.parent / "chemdraw-venv")
            self.assertEqual(install.record_runtime([copy], beside)["written"], [])

    def _shared(self, install, root):
        shared = root / "shared-venv"
        return mock.patch.object(install.cdx, "default_runtime_dir", return_value=shared), install.venv_python(shared)

    def test_a_stale_runtime_record_is_removed_when_cdx_finds_the_new_venv_by_default(self) -> None:
        # The record would otherwise keep cdx.py on the old interpreter after --runtime-only rebuilt the shared venv.
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            checkout = root / "repo" / "skill" / "chemdraw"
            checkout.mkdir(parents=True)
            (checkout / "runtime.local.json").write_text(json.dumps({"runtime_python": str(root / "old" / "python")}))
            patch, shared_python = self._shared(install, root)
            with patch:
                result = install.record_runtime([checkout], shared_python)
            self.assertEqual(result, {"written": [], "removed": [checkout / "runtime.local.json"]})
            self.assertFalse((checkout / "runtime.local.json").exists())

    def test_a_chemdraw_venv_beside_the_skill_outranks_the_shared_venv(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            skill = root / "skills" / "chemdraw"
            skill.mkdir(parents=True)
            beside = install.venv_python(skill.parent / "chemdraw-venv")
            beside.parent.mkdir(parents=True)
            beside.write_text("")
            patch, shared_python = self._shared(install, root)
            with patch:
                written = install.record_runtime([skill], shared_python)["written"]
            self.assertEqual(written, [skill / "runtime.local.json"])
            self.assertEqual(json.loads((skill / "runtime.local.json").read_text(encoding="utf-8")),
                             {"runtime_python": str(shared_python)})

    def test_runtime_only_leaves_installed_skill_copies_alone(self) -> None:
        # Rebuilding the runtime for a checkout must not replace the user's installed Skill.
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            result = run("--runtime-only", "--python", sys.executable, home=home)
        if not ((3, 10) <= sys.version_info[:2] <= (3, 13)):
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(record["installations"], [])
        self.assertNotEqual(record["runtime"]["action"], "skip")
        with mock.patch.object(install, "install_one") as install_one, \
                mock.patch.object(install, "install_runtime") as install_runtime, \
                mock.patch.object(install, "record_runtime", return_value={"written": [], "removed": []}), \
                mock.patch.object(install, "runtime_plan", return_value={"action": "reuse", "python": "py"}), \
                mock.patch("builtins.print"):
            self.assertEqual(install.main(["--runtime-only", "--apply"]), 0)
        install_one.assert_not_called()
        self.assertEqual(install_runtime.call_args.args[1], install.SOURCE)

    def _git(self, folder: Path, *args: str) -> str:
        out = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                             cwd=folder, capture_output=True, text=True, check=True)
        return out.stdout.strip()

    def _toolkit_checkout_behind_its_remote(self, tmp: Path) -> tuple[Path, str]:
        """A clone whose toolkit/ is one commit behind origin, as of its last fetch."""
        upstream, clone = tmp / "upstream", tmp / "clone"
        (upstream / "toolkit").mkdir(parents=True)
        (upstream / "toolkit" / "a.py").write_text("a = 1\n", encoding="utf-8")
        self._git(upstream, "init", "-q", "-b", "main")
        self._git(upstream, "add", "-A")
        self._git(upstream, "commit", "-q", "-m", "first")
        self._git(tmp, "clone", "-q", str(upstream), str(clone))
        (upstream / "toolkit" / "a.py").write_text("a = 2\n", encoding="utf-8")
        self._git(upstream, "commit", "-q", "-am", "second")
        self._git(clone, "fetch", "-q")
        return clone / "toolkit", self._git(clone, "rev-parse", "HEAD")

    def test_toolkit_source_records_its_commit_and_how_far_it_is_behind(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            toolkit, head = self._toolkit_checkout_behind_its_remote(Path(tmp).resolve())
            state = install.toolkit_source(toolkit)
            self.assertEqual(state["commit"], head)
            self.assertEqual(state["branch"], "main")
            self.assertEqual(state["behind"], 1)
            self.assertFalse(state["modified"])
            warning = install.stale_toolkit_warning(state)
            self.assertIn("1 commit", warning)
            self.assertIn(head[:7], warning)
            (toolkit / "a.py").write_text("a = 3\n", encoding="utf-8")
            self.assertTrue(install.toolkit_source(toolkit)["modified"])

    def test_toolkit_source_outside_git_has_no_commit_and_no_warning(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(Path(tmp).resolve().parent)}):
                state = install.toolkit_source(Path(tmp))
        self.assertIsNone(state["commit"])
        self.assertIsNone(install.stale_toolkit_warning(state))

    def test_runtime_proposal_names_the_toolkit_commit_it_builds_from(self) -> None:
        install = self._module()
        ns = install.parse(["--runtime"])
        with tempfile.TemporaryDirectory() as tmp:
            ns.runtime_dir = str(Path(tmp) / "venv")
            with mock.patch.object(install, "probe_candidates", return_value=(["py"], [])):
                plan = install.runtime_plan(ns, [])
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        self.assertEqual(plan["toolkit_source"]["commit"], head)

    def test_a_venv_that_cannot_start_is_reported_with_the_fix(self) -> None:
        install = self._module()
        with tempfile.TemporaryDirectory() as tmp:
            plan = {"action": "reuse", "venv": tmp, "python": str(Path(tmp) / "python"), "extras": [],
                    "toolkit_path": None}
            with mock.patch.object(install, "probe_python", return_value=None), \
                    mock.patch.object(install.subprocess, "run") as ran:
                with self.assertRaises(OSError) as exc:
                    install.install_runtime(plan, install.SOURCE)
        ran.assert_not_called()
        self.assertIn("--rebuild-runtime", str(exc.exception))
        self.assertIn(tmp, str(exc.exception))

    def test_rebuild_runtime_clears_and_recreates_the_venv(self) -> None:
        install = self._module()
        ns = install.parse(["--runtime", "--rebuild-runtime"])
        with tempfile.TemporaryDirectory() as tmp:
            venv = Path(tmp) / "venv"
            python = install.venv_python(venv)
            python.parent.mkdir(parents=True)
            python.write_bytes(b"")
            ns.runtime_dir = str(venv)
            with mock.patch.object(install, "probe_candidates", return_value=(["py"], [])):
                plan = install.runtime_plan(ns, [])
            self.assertEqual(plan["action"], "rebuild")
            with mock.patch.object(install.subprocess, "run") as ran, \
                    mock.patch.object(install, "probe_python", return_value=(3, 12, 64)):
                install.install_runtime(plan, install.SOURCE)
        self.assertEqual(ran.call_args_list[0].args[0][:4], ["py", "-m", "venv", "--clear"])

    def test_mapping_flag_plans_the_optional_atom_mapping_backends(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(json.loads(run("--runtime-only", home=home).stdout)["mapping"], {"backends": []})
            both = json.loads(run("--runtime-only", "--mapping", home=home).stdout)
            self.assertEqual(both["mapping"]["backends"], ["rxnmapper", "localmapper"])
            one = json.loads(run("--mapping", "localmapper", home=home).stdout)
            self.assertEqual(one["mapping"]["backends"], ["localmapper"])
            self.assertTrue(one["runtime"], "--mapping needs the runtime, so it is planned too")

    def test_destination_inside_the_source_is_refused(self) -> None:
        result = run("--destination", str(ROOT / "skill" / "chemdraw" / "nested"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outside the repository Skill source", result.stderr)

    def test_unsupported_python_error_names_detected_version_and_remediation(self) -> None:
        install = self._module()
        ns = install.parse(["--runtime", "--python", sys.executable])
        with tempfile.TemporaryDirectory() as tmp:
            ns.runtime_dir = str(Path(tmp) / "new-venv")
            with mock.patch.object(install, "probe_python", return_value=(3, 14, 64)):
                with self.assertRaises(SystemExit) as exc:
                    install.runtime_plan(ns, [])
        msg = str(exc.exception)
        self.assertIn("3.10-3.13", msg)
        self.assertIn("Python 3.14 (64-bit)", msg)
        self.assertIn("uv python install 3.12", msg)

    def test_installer_is_runnable_without_third_party_packages(self) -> None:
        result = subprocess.run([sys.executable, "-I", "-S", str(INSTALLER), "--help"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--agent", result.stdout)

    def test_proposal_includes_detected_agents_and_apply_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / ".codex").mkdir()
            proposal = json.loads(run(home=home).stdout)
        self.assertEqual(proposal["status"], "proposal")
        self.assertIn("codex", proposal["detected_agents"])
        self.assertIn("--apply", proposal["apply_hint"])

    def test_source_linked_skill_folder_and_legacy_shadow_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            claude_skills = home / ".claude" / "skills"
            claude_skills.mkdir(parents=True)
            linked = claude_skills / "chemdraw"
            source = ROOT / "skill" / "chemdraw"
            try:
                os.symlink(source, linked, target_is_directory=True)
            except OSError:
                if os.name == "nt":
                    mk = subprocess.run(
                        ["cmd", "/c", "mklink", "/J", str(linked), str(source)],
                        capture_output=True, text=True,
                    )
                    if mk.returncode != 0:
                        self.skipTest(f"directory links unavailable: {mk.stderr or mk.stdout}")
                else:
                    raise
            (home / ".gemini").mkdir()
            legacy = home / ".codex" / "skills" / "chemdraw"
            legacy.mkdir(parents=True)
            (legacy / "SKILL.md").write_text("stale", encoding="utf-8")

            proposal = run("--agent", "auto", home=home)
            self.assertEqual(proposal.returncode, 0, proposal.stderr)
            rec = json.loads(proposal.stdout)
            by_dest = {Path(i["destination"]): i for i in rec["installations"]}
            self.assertTrue(by_dest[linked].get("linked_to_source"))
            gemini_dest = home / ".gemini" / "skills" / "chemdraw"
            self.assertIn(gemini_dest, by_dest)
            self.assertFalse(by_dest[gemini_dest].get("linked_to_source"))
            warnings = rec.get("warnings") or []
            self.assertTrue(any(".codex" in w and "--destination" in w for w in warnings), warnings)

            applied = run("--agent", "auto", "--apply", home=home)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertFalse((source / "manifest.json").exists())
            self.assertTrue((gemini_dest / "manifest.json").is_file())
            self.assertEqual(linked.resolve(), source.resolve())

    def test_market_harness_aliases_and_mcp_registration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            make_runtime(home)
            oc_dir = home / ".config" / "opencode"
            oc_dir.mkdir(parents=True)
            # Legacy broken entry + JSONC comments should be cleaned cleanly without losing sibling keys.
            (oc_dir / "opencode.jsonc").write_text(
                '{\n  // user comment\n  "theme": "dark",\n  "mcp": {"chemdraw": {"type": "local", "command": ["old", "scripts/mcp_server.py"]}}\n}\n',
                encoding="utf-8",
            )
            codex_dir = home / ".codex"
            codex_dir.mkdir(parents=True)
            (codex_dir / "config.toml").write_text('model = "gpt-5"\n\n[mcp_servers.other]\ncommand = "node"\n', encoding="utf-8")

            dry = run(
                "--agent", "cline", "roo", "goose", "trae", "kiro", "aider",
                "amp", "qwen", "continue", "zed", "openhands", "--mcp", home=home,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            dry_rec = json.loads(dry.stdout)
            self.assertEqual(len(dry_rec["installations"]), 11)
            self.assertGreaterEqual(len(dry_rec["mcp"]), 10)

            res = run(
                "--agent", "codex", "cursor", "opencode", "goose", "qwen",
                "--mcp", "--apply", home=home,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            rec = json.loads(res.stdout)
            self.assertEqual(rec["status"], "installed")
            toml_text = (codex_dir / "config.toml").read_text(encoding="utf-8")
            self.assertIn("[mcp_servers.cdxml-toolkit]", toml_text)
            self.assertIn("[mcp_servers.other]", toml_text)
            if sys.version_info >= (3, 11):
                import tomllib

                parsed_toml = tomllib.loads(toml_text)
                self.assertIn("cdxml-toolkit", parsed_toml["mcp_servers"])
                self.assertIn("other", parsed_toml["mcp_servers"])
            # The user's commented file is left as it is; they get the entry to add by hand.
            self.assertIn("// user comment", (oc_dir / "opencode.jsonc").read_text(encoding="utf-8"))
            manual = [item for item in rec["mcp"] if item["status"] == "manual"]
            self.assertEqual([Path(item["path"]).name for item in manual], ["opencode.jsonc"])
            self.assertIn("cdxml-toolkit", manual[0]["snippet"])
            self.assertIn("cdxml-toolkit:", (home / GOOSE_CONFIG).read_text(encoding="utf-8"))
            self.assertIn("cdxml-toolkit", json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"])
            self.assertTrue((home / ".qwen" / "skills" / "chemdraw" / "SKILL.md").is_file())

    def test_domestic_harnesses_zcode_dsh_kimi_qoder_and_codebuddy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            make_runtime(home)
            (home / ".qoder-cn").mkdir()
            (home / ".workbuddy").mkdir()
            zcode_cfg = home / ".zcode" / "cli" / "config.json"
            zcode_cfg.parent.mkdir(parents=True)
            zcode_cfg.write_text('{"skills": {"enabled": true}, "mcp": {"servers": {"existing": {"command": "npx"}}}}\n', encoding="utf-8")

            res = run(
                "--agent", "zcode", "dsh", "kimi", "qoder", "codebuddy", "lingma", "comate", "bailian", "codegeex",
                "--mcp", "--apply", home=home,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue((home / ".zcode" / "skills" / "chemdraw" / "SKILL.md").is_file())
            self.assertTrue((home / ".dsh" / "skills" / "chemdraw" / "SKILL.md").is_file())
            self.assertTrue((home / ".kimi-code" / "skills" / "chemdraw" / "SKILL.md").is_file())
            self.assertTrue((home / ".qoder" / "skills" / "chemdraw" / "SKILL.md").is_file())
            self.assertTrue((home / ".qoder-cn" / "skills" / "chemdraw" / "SKILL.md").is_file())
            self.assertTrue((home / ".codebuddy" / "skills" / "chemdraw" / "SKILL.md").is_file())
            self.assertTrue((home / ".workbuddy" / "connectors" / "skills" / "chemdraw" / "SKILL.md").is_file())

            zc_parsed = json.loads(zcode_cfg.read_text(encoding="utf-8"))
            self.assertIn("existing", zc_parsed["mcp"]["servers"])
            self.assertIn("cdxml-toolkit", zc_parsed["mcp"]["servers"])

            cordis_patch = (home / ".dsh" / "cordis.patch.yml").read_text(encoding="utf-8")
            self.assertIn("mcp-cdxml-toolkit", cordis_patch)
            self.assertIn("@deepseek-ai/dsh-mcp-client", cordis_patch)

            self.assertIn("cdxml-toolkit", json.loads((home / ".kimi-code" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"])
            self.assertIn("cdxml-toolkit", json.loads((home / ".kimi" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"])
            self.assertIn("cdxml-toolkit", json.loads((home / ".qoder-cn" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"])
            self.assertIn("cdxml-toolkit", json.loads((home / ".codebuddy" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"])


if __name__ == "__main__":
    unittest.main()
