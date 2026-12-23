#!/usr/bin/env python3
"""Single command-line entry point for the ChemDraw skill.

    python3 <skill>/scripts/cdx.py <command> ...     (Windows: python or py)

Any Python 3.9+ can start it: when the current interpreter lacks
cdxml-toolkit, cdx.py re-launches itself in the toolkit runtime (see
runtime_candidates for the search order). Every tool call goes through the toolkit's
isolated worker, so the native ChemDraw lock, worker timeouts and the JSON
envelope are preserved.
"""
from __future__ import annotations

import argparse
import codecs
import difflib
import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

SKILL_ROOT = Path(__file__).resolve().parents[1]
REFERENCES = SKILL_ROOT / 'references'
SIGNATURES = REFERENCES / 'mcp-signatures.md'
ENGINES_REFERENCE = REFERENCES / 'engines.md'
BASELINE = SKILL_ROOT / 'runtime.json'
SUMMARY_LIMIT = 6000
REEXEC_FLAG = 'CHEMDRAW_CDX_REEXEC'
# Exit codes: 0 done, 1 the command failed or was refused, 2 the command line is wrong (argparse),
# 3 there is no toolkit runtime to run it in.
EXIT_NO_RUNTIME = 3
# Written by the installer when the runtime lives somewhere cdx.py would not look.
LOCAL_CONFIG = SKILL_ROOT / 'runtime.local.json'


def extras_for(platform):
    """Modules each toolkit extra needs; ChemDraw is driven by COM/.NET on Windows, AppleScript on macOS."""
    windows = platform == 'win32'
    return {'publication': ['openpyxl'], 'scientific': ['numpy', 'scipy', 'matplotlib', 'nmrglue'],
            'office': (['win32com.client'] if windows else []) + ['docx', 'pptx', 'olefile'],
            'analysis': ['pdfplumber', 'fitz'], 'image': ['cv2', 'pytesseract'],
            # macOS answers ChemScript calls with ChemDraw and OPSIN instead of the .NET SDK.
            'chemscript': ['clr'] if windows else ['py2opsin']}


EXTRAS = extras_for(sys.platform)


# ------------------------------------------------------------- runtime bootstrap
def _runs(python, code, timeout):
    """True when `python -c code` exits 0. A venv whose base interpreter was removed or is
    blocked fails here (its launcher exits without running Python), so it is skipped instead
    of producing an opaque launcher error later."""
    try:
        probe = subprocess.run([str(python), '-c', code], capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0


def _has_toolkit(python):
    """True when `python` starts and its environment contains cdxml_toolkit.mcp_runtime."""
    root = Path(python).resolve().parent
    if root.name.lower() in ('scripts', 'bin'):
        root = root.parent
    patterns = ('Lib/site-packages/cdxml_toolkit/mcp_runtime', 'lib/python3*/site-packages/cdxml_toolkit/mcp_runtime')
    if any(glob.glob(str(root / pattern)) for pattern in patterns):
        return _runs(python, 'import sys', 30)
    # Editable (pip -e) installs live outside site-packages: ask the interpreter.
    return _runs(python, 'import cdxml_toolkit.mcp_runtime', 60)


def _interpreter(env_root):
    for name in ('Scripts/python.exe', 'python.exe', 'bin/python3', 'bin/python'):
        if (env_root / name).is_file():
            return env_root / name
    return None


def default_runtime_dir():
    """Shared runtime venv used by every agent's copy of the skill."""
    if os.name == 'nt':
        base = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
    else:
        base = os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local' / 'share')
    return Path(base) / 'chemdraw-skill' / 'venv'


def runtime_candidates():
    """Ordered runtime interpreters: CHEMDRAW_MCP_PYTHON, runtime.local.json,
    a `chemdraw-venv` beside the skill folder, the shared venv, conda env `cdxml`."""
    found = []
    explicit = os.environ.get('CHEMDRAW_MCP_PYTHON')
    if explicit:
        found.append(('CHEMDRAW_MCP_PYTHON', Path(explicit)))
    try:
        local = json.loads(LOCAL_CONFIG.read_text(encoding='utf-8')).get('runtime_python')
        if local:
            found.append(('runtime.local.json', Path(local)))
    except (OSError, ValueError, AttributeError):
        pass
    for source, env_root in (('chemdraw-venv', SKILL_ROOT.parent / 'chemdraw-venv'),
                             ('shared venv', default_runtime_dir())):
        python = _interpreter(env_root)
        if python:
            found.append((source, python))
    registry = Path.home() / '.conda' / 'environments.txt'
    if registry.is_file():
        for line in registry.read_text(encoding='utf-8', errors='ignore').splitlines():
            env_root = Path(line.strip())
            if env_root.name.lower() == 'cdxml' and _interpreter(env_root):
                found.append(('conda cdxml', _interpreter(env_root)))
    return found


def _baseline():
    try:
        value = json.loads(BASELINE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def install_help():
    """How to get a runtime, from a repository checkout or from the Skill folder alone."""
    python = 'Scripts\\python.exe' if os.name == 'nt' else 'bin/python'
    venv = default_runtime_dir()
    return [
        'Repository checkout: python scripts/install.py --runtime-only --apply '
        '(or add --agent auto --runtime --apply to also install or update Skill copies).',
        f'Skill folder only: python -m venv "{venv}", then '
        f'"{venv / python}" "{Path(__file__).resolve().parent / "install_runtime.py"}" '
        '--extras publication scientific office analysis image chemscript',
        f'Repository: {_baseline().get("repository", "see runtime.json")}',
        'Or point CHEMDRAW_MCP_PYTHON at an interpreter that has the toolkit installed.',
    ]


def _warn_unusable_explicit_runtime():
    """Say so when CHEMDRAW_MCP_PYTHON is set but cannot be used; another runtime may be picked."""
    explicit = os.environ.get('CHEMDRAW_MCP_PYTHON')
    if not explicit:
        return
    python = Path(explicit)
    if not python.is_file():
        reason = 'no such file'
    elif not _has_toolkit(python):
        reason = 'it cannot import cdxml_toolkit'
    else:
        return
    sys.stderr.write(f'cdx.py: CHEMDRAW_MCP_PYTHON={explicit} is ignored ({reason}).\n')


def _ensure_runtime(argv):
    try:
        import cdxml_toolkit.mcp_runtime  # noqa: F401
        # Do not leak the loop guard into child processes (nested cdx.py calls must re-launch normally).
        os.environ.pop(REEXEC_FLAG, None)
        return
    except ImportError:
        pass
    if os.environ.get(REEXEC_FLAG):
        raise SystemExit(f'cdx.py: the selected runtime {sys.executable} cannot import cdxml_toolkit.')
    _warn_unusable_explicit_runtime()
    for source, python in runtime_candidates():
        if python.is_file() and _has_toolkit(python):
            env = dict(os.environ, **{REEXEC_FLAG: '1'})
            raise SystemExit(subprocess.call([str(python), str(Path(__file__).resolve()), *argv], env=env))
    searched = ['CHEMDRAW_MCP_PYTHON', str(LOCAL_CONFIG), str(SKILL_ROOT.parent / 'chemdraw-venv'),
                str(default_runtime_dir()), 'conda env "cdxml"']
    if argv[:1] == ['doctor']:
        print(json.dumps({'runtime': 'missing', 'python': sys.version.split()[0], 'searched': searched,
                          'install': install_help(),
                          'note': 'The runtime needs a 64-bit Python 3.10-3.13; cdx.py itself runs on 3.9+.'},
                         ensure_ascii=False, indent=2))
        raise SystemExit(EXIT_NO_RUNTIME)
    sys.stderr.write(
        'cdx.py: no working cdxml-toolkit runtime found.\n'
        f'Looked for: {", ".join(searched)} (candidates whose interpreter does not start are skipped).\n'
        + ''.join(f'- {line}\n' for line in install_help())
        + f'The runtime needs a 64-bit Python 3.10 to 3.13; this Python is {sys.version.split()[0]}.\n')
    raise SystemExit(EXIT_NO_RUNTIME)


def _chemscript_lib():
    """ChemScript's Python folder from a standard ChemOffice install, if any."""
    roots = {os.environ.get(k) for k in ('ProgramFiles', 'ProgramW6432', 'ProgramFiles(x86)')}
    roots |= {rf'{d}:\Program Files' for d in 'CDE'}
    for root in sorted(r for r in roots if r):
        hits = sorted(glob.glob(os.path.join(root, '*', 'ChemOffice*', 'ChemScript', 'Lib')))
        if hits:
            return hits[-1]
    return None


def _chemscript_env(env=None):
    """Environment for the ChemScript bridge subprocess, without a global PYTHONPATH."""
    env = dict(os.environ if env is None else env)
    parts = [p for p in env.get('PYTHONPATH', '').split(os.pathsep) if p]
    if not any('ChemScript' in p for p in parts):
        found = _chemscript_lib()
        if found:
            parts.append(found)
    if parts:
        env['PYTHONPATH'] = os.pathsep.join(parts)
    return env


def _suggest(name, choices):
    """Case-insensitive substring + fuzzy suggestions (up to 6 unique names)."""
    options = [str(c) for c in choices if str(c).strip()]
    needle = str(name or '').strip().lower()
    if not options or not needle:
        return []
    sub_hits = [c for c in options if needle in c.lower() or c.lower() in needle]
    lower_map = {}
    for opt in options:
        lower_map.setdefault(opt.lower(), opt)
    close_hits = [lower_map[m] for m in difflib.get_close_matches(needle, list(lower_map), n=5, cutoff=0.5)]
    return list(dict.fromkeys([*sub_hits, *close_hits]))[:6]


def _next_free_path(path):
    """Return the first non-existing candidate next to an existing file or directory."""
    candidate = Path(path)
    if not candidate.exists():
        return candidate
    index = 2
    while True:
        alt = candidate.with_name(f'{candidate.stem}_{index}{candidate.suffix}')
        if not alt.exists():
            return alt
        index += 1


def _tools_only():
    """The command line calls tools and does not serve MCP, so it skips the MCP SDK import."""
    from cdxml_toolkit.mcp_server import _compat
    # Every tool is callable here; a server's default profile lists fewer.
    os.environ.setdefault('CHEMDRAW_MCP_PROFILE', 'full')
    switch = getattr(_compat, 'tools_only', None)  # absent in a runtime older than this Skill
    if switch is not None:
        switch()


def _manifest():
    """The runtime's generated tool table: {name: {group, timeout_seconds, parameters, ...}}."""
    _tools_only()
    from cdxml_toolkit.mcp_runtime import tool_registry
    return getattr(tool_registry, 'tool_manifest', dict)()  # absent in a runtime older than this Skill


def _check_arguments(tool, known, kwargs):
    """Refuse a keyword the tool does not take, naming the ones it does."""
    accepted = known.get('parameters')
    if accepted is None or known.get('open_parameters'):
        return
    unknown = [key for key in kwargs if key not in accepted]
    if not unknown:
        return
    hits = [hit for key in unknown for hit in _suggest(key, accepted)]
    hint = f' Did you mean: {", ".join(dict.fromkeys(hits))}?' if hits else ''
    raise SystemExit(f'{tool} takes no argument {", ".join(map(repr, unknown))}.{hint} '
                     f'It takes: {", ".join(accepted) or "nothing"}. `cdx.py sig {tool}` prints the signature.')


def _worker(tool, kwargs, args=()):
    from cdxml_toolkit.mcp_runtime import tool_registry
    # The generated manifest answers "does this tool exist, what does it take, how long may it
    # run" without importing every tool module; a runtime without one builds the registry as before.
    known = _manifest().get(tool)
    if isinstance(known, dict):
        _check_arguments(tool, known, kwargs)
        from cdxml_toolkit.mcp_runtime.mcp_server import _run_worker
        return _run_worker(tool, list(args), kwargs, timeout_seconds=known.get('timeout_seconds'))
    from cdxml_toolkit.mcp_runtime.mcp_server import _run_worker
    reg = tool_registry.build_registry()
    spec = reg.get(tool)
    if spec is None:
        hits = _suggest(tool, sorted(reg))
        hint = f' Did you mean: {", ".join(hits)}?' if hits else ''
        raise SystemExit(f'Unknown tool {tool!r};{hint} run `cdx.py tools`. If the Skill documents it, the runtime '
                         'may be older than the Skill: `cdx.py doctor` reports runtime_matches_skill.')
    return _run_worker(tool, list(args), kwargs, timeout_seconds=spec.timeout_seconds)


def _worker_each(tool, calls):
    """One tool, once per keyword-argument dict, in a single worker when the runtime can batch."""
    calls = list(calls)
    if len(calls) < 2:
        return [_worker(tool, kwargs) for kwargs in calls]
    _tools_only()
    from cdxml_toolkit.mcp_runtime import mcp_server, tool_registry
    batch = getattr(mcp_server, '_run_worker_each', None)  # absent in a runtime older than this Skill
    known = getattr(tool_registry, 'tool_manifest', dict)().get(tool)
    if batch is None or not isinstance(known, dict):
        return [_worker(tool, kwargs) for kwargs in calls]
    return batch(tool, calls, timeout_seconds=known.get('timeout_seconds'))


def _layers(result):
    out, cur = [], result
    for _ in range(8):
        if isinstance(cur, str):
            try:
                cur = json.loads(cur)
            except ValueError:
                break
        if not isinstance(cur, dict):
            break
        out.append(cur)
        cur = cur.get('result')
    return out


def _error_id(result):
    """{'error_id': ..., 'log_hint': ...} when the worker logged the failure."""
    for layer in _layers(result):
        error, meta = layer.get('error'), layer.get('metadata')
        found = (error.get('id') if isinstance(error, dict) else None) or \
            (meta.get('error_id') if isinstance(meta, dict) else None)
        if found:
            return {'error_id': found, 'log_hint': f'cdx.py doctor --log {found}'}
    return {}


def _scalar_str(val, limit=300):
    return isinstance(val, str) and len(val) <= limit


def _summary(tool, result, path=None):
    layers = _layers(result)
    failed = any(x.get('ok') is False or x.get('error') or x.get('errors') for x in layers)
    errors = [x.get('error') for x in layers if x.get('error')]
    if not errors:
        flat_errs = []
        for layer in layers:
            errs = layer.get('errors')
            if isinstance(errs, (list, tuple)) and errs:
                flat_errs.extend(str(e) for e in errs)
        if flat_errs:
            errors = ['; '.join(flat_errs[:3])]
    warning_texts = []
    warnings = 0
    for layer in layers:
        w = layer.get('warnings')
        if isinstance(w, list):
            warnings += len(w)
            for item in w:
                s = str(item)
                if s not in warning_texts:
                    warning_texts.append(s)
        elif w:
            warnings += 1
            s = str(w)
            if s not in warning_texts:
                warning_texts.append(s)
    out = {'ok': bool(layers) and layers[0].get('ok') is True and not failed, 'tool': tool,
           'warning_count': warnings}
    if errors:
        out['error'] = errors[-1]
    if layers:
        inner = layers[-1]
        payload = inner.get('outputs') if isinstance(inner.get('outputs'), dict) else inner
        for key in ('output_path', 'output_dir'):
            if _scalar_str(payload.get(key)):
                out[key] = payload[key]
        if 'output_path' not in out:
            for alt in ('output', 'cdxml'):
                v = payload.get(alt)
                if _scalar_str(v) and not v.lstrip().startswith('<'):
                    out['output_path'] = v
                    break
        png_path = payload.get('png_path')
        if not _scalar_str(png_path) and isinstance(payload.get('native'), dict):
            png_path = payload['native'].get('png_path')
        if _scalar_str(png_path):
            out['png_path'] = png_path
        for layer in layers:
            metadata = layer.get('metadata')
            if not isinstance(metadata, dict):
                continue
            for record in metadata.get('artifacts') or []:
                if not isinstance(record, dict) or not record.get('sha256'):
                    continue
                for kind in ('output', 'png'):
                    if record.get('path') and record['path'] == out.get(kind + '_path'):
                        out[kind + '_sha256'] = record['sha256']
        if isinstance(payload.get('pages'), list):
            out['page_count'] = len(payload['pages'])
        if isinstance(payload.get('review_required'), list):
            out['review_required'] = payload['review_required']
        if 'checks_passed' in payload:
            out['checks_passed'] = payload['checks_passed']
        if isinstance(payload.get('readback'), dict) and 'status' in payload['readback']:
            out['readback'] = payload['readback']['status']
        cleanup = payload.get('reaction_cleanup')
        if isinstance(cleanup, dict) and _scalar_str(cleanup.get('status')):
            out['reaction_cleanup'] = {'status': cleanup['status']}
            if isinstance(cleanup.get('reason'), str):
                out['reaction_cleanup']['reason'] = cleanup['reason'][:300]
        if _scalar_str(payload.get('smiles')):
            out['smiles'] = payload['smiles']
        if isinstance(payload.get('comparison'), dict) and _scalar_str(payload['comparison'].get('agreed_smiles')):
            out['agreed_smiles'] = payload['comparison']['agreed_smiles']
        for key in ('formula', 'mw', 'balanced', 'confidence'):
            v = payload.get(key)
            if isinstance(v, (bool, int, float)) or _scalar_str(v, 80):
                out[key] = v
        if isinstance(payload.get('structures'), list):
            out['structure_count'] = len(payload['structures'])
    if warning_texts:
        out['warnings_preview'] = [w[:200] for w in warning_texts[:5]]
    out.update(_error_id(result))
    if path:
        out['evidence'] = str(path)
    return out


def _inline_payload(result):
    """Drop redundant top-level `outputs` copy when printing inline to stdout."""
    if not isinstance(result, dict) or 'result' not in result or 'outputs' not in result:
        return result
    res_val = result.get('result')
    out_val = result.get('outputs')
    dup = (out_val == res_val)
    if not dup and isinstance(res_val, str):
        try:
            dup = (json.loads(res_val) == out_val)
        except ValueError:
            dup = False
    if dup:
        return {k: v for k, v in result.items() if k != 'outputs'}
    return result


def _refuse_existing_out(ns):
    """Every --out names a new file: refuse before the tool runs, not after it has written its outputs."""
    out_path = getattr(ns, 'out', None)
    if out_path and Path(out_path).resolve().exists():
        target = Path(out_path).resolve()
        raise SystemExit(f'Refusing to overwrite existing evidence file {target} '
                         f'(next available: {_next_free_path(target)})')


def _emit(tool, result, out_path=None, *, full=False, summary_only=False):
    full_text = json.dumps(result, ensure_ascii=False, indent=2)
    inline_text = json.dumps(_inline_payload(result), ensure_ascii=False, indent=2)
    if out_path is not None:
        target = Path(out_path).resolve()
        if target.exists():
            raise SystemExit(f'Refusing to overwrite existing evidence file {target} '
                             f'(next available: {_next_free_path(target)})')
        target.write_text(full_text, encoding='utf-8')
        if full:
            print(inline_text)
            return 0 if _summary(tool, result)['ok'] else 1
        summary = _summary(tool, result, target)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if summary['ok'] else 1
    if not summary_only and (full or len(inline_text) <= SUMMARY_LIMIT):
        print(inline_text)
        return 0 if _summary(tool, result)['ok'] else 1
    evidence = None
    if len(inline_text) > SUMMARY_LIMIT:
        root = Path(tempfile.gettempdir()) / 'chemdraw-cdx'
        root.mkdir(exist_ok=True)
        evidence = (root / f'{tool}-{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}.json').resolve()
        if evidence.exists():
            evidence = _next_free_path(evidence)
        evidence.write_text(full_text, encoding='utf-8')
    summary = _summary(tool, result, evidence)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary['ok'] else 1


def _preflight_report(envelope):
    """A preflight that uploaded nothing did what was asked: report the plan as a success."""
    inner = envelope.get('result') if isinstance(envelope, dict) else None
    engines = inner.get('engines') if isinstance(inner, dict) else None
    plans = [e['preflight'] for e in engines or [] if isinstance(e, dict) and e.get('preflight')]
    if not plans or len(plans) != len(engines):
        return envelope
    return {'ok': True, 'status': 'preflight', 'uploaded': False,
            'result': {'image': inner.get('image'), 'preflight': plans[0] if len(plans) == 1 else plans}}


def _parse_cli_value(raw):
    """Coerce --arg VALUE without corrupting SMILES, formulas, or CAS numbers."""
    s = raw.strip()
    if s == 'true':
        return True
    if s == 'false':
        return False
    if s == 'null':
        return None
    if re.fullmatch(r'-?(?:0|[1-9]\d*)', s):
        return int(s)
    if re.fullmatch(r'-?(?:0|[1-9]\d*)\.\d+', s):
        return float(s)
    if s.startswith('[') and s.endswith(']'):
        try:
            return json.loads(s)
        except ValueError:
            return raw  # bracket atoms: [Na+].[Cl-], [Pd]
    if (s.startswith('{') and s.endswith('}')) or (s.startswith('"') and s.endswith('"')):
        try:
            return json.loads(s)
        except ValueError as exc:
            raise SystemExit(f'Invalid JSON in --arg value {raw!r}: {exc}') from None
    return raw


def read_text_file(path):
    """A text file the user wrote, in UTF-8 or (as Windows PowerShell's ">" saves it) UTF-16."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise SystemExit(f'{path}: cannot be read ({exc.strerror or exc})') from None
    encoding = 'utf-16' if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else 'utf-8-sig'
    try:
        return data.decode(encoding).replace('\r\n', '\n')
    except UnicodeDecodeError:
        raise SystemExit(f'{path} is not UTF-8 or UTF-16 text; save it as UTF-8 and try again') from None


def _load_args(ns):
    if getattr(ns, 'json', None) and getattr(ns, 'args', None):
        raise SystemExit('Use either --json or --args, not both')
    # Either flag takes inline JSON, '-' for stdin, or a JSON file; agents mix them up and the intent is never unclear.
    given = (getattr(ns, 'args', None) or getattr(ns, 'json', None) or '{}').lstrip('\ufeff').strip()
    if given == '-':
        text = sys.stdin.read().lstrip('\ufeff')
    elif given.startswith(('{', '[')):
        text = given
    elif Path(given).is_file():
        text = read_text_file(given)
    else:
        raise SystemExit(f"{given!r} is neither a JSON object nor an existing file; "
                         "pass inline JSON with --json '{...}' or a file with --args FILE")
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise SystemExit(f'{given!r} is not valid JSON: {exc}') from None
    if not isinstance(value, dict):
        raise SystemExit('Tool arguments must be a JSON object')
    for pair in getattr(ns, 'arg', None) or ():
        if '=' not in pair or not pair.split('=', 1)[0].strip():
            raise SystemExit(f'Invalid --arg {pair!r}; expected KEY=VALUE (e.g. -a query=aspirin)')
        key, raw_val = pair.split('=', 1)
        value[key.strip()] = _parse_cli_value(raw_val)
    return value


# ---------------------------------------------------------------- commands
def _tool_table():
    """{name: (timeout_seconds, holds the native lock)} from the manifest, or from the registry
    when the runtime's manifest predates the fields this listing shows."""
    manifest = _manifest()
    if manifest and all('parameters' in entry for entry in manifest.values()):
        return {name: (entry.get('timeout_seconds'), bool(entry.get('resource_class')))
                for name, entry in manifest.items()}
    from cdxml_toolkit.mcp_runtime.tool_registry import build_registry
    return {name: (spec.timeout_seconds, bool(getattr(spec, 'resource_class', None)))
            for name, spec in build_registry().items()}


def cmd_tools(ns):
    reg = _tool_table()
    query = getattr(ns, 'query', None)
    if query:
        needle = query.lower()
        names = [name for name in sorted(reg) if needle in name.lower()]
    else:
        names = sorted(reg)
    if query and not names:
        print('No tool matches the query. Run cdx.py tools to list them all.', file=sys.stderr)
        return 1
    if ns.detail == 'summary':
        print(f'{len(names)} tools: ' + ', '.join(names))
        return 0
    for name in names:
        seconds, locked = reg[name]
        print(f"{name:42s} timeout={f'{seconds}s' if seconds else 'default'}{' [native lock]' if locked else ''}")
    print(f'-- {len(names)} tools; `cdx.py sig <tool>` prints a signature')
    return 0


def cmd_sig(ns):
    text = SIGNATURES.read_text(encoding='utf-8')
    tools = [ns.tool] if isinstance(ns.tool, str) else list(ns.tool)
    all_tools = re.findall(r'^### `([^\(`]+)\(', text, re.M)
    blocks = []
    for name in tools:
        m = re.search(rf'^### `{re.escape(name)}\(.*?(?=^### |^## |\Z)', text, re.S | re.M)
        if not m:
            suggestions = _suggest(name, all_tools)
            hint = f' Did you mean: {", ".join(suggestions)}?' if suggestions else ''
            raise SystemExit(f'No signature for {name!r};{hint} Run `cdx.py tools`.')
        blocks.append(m.group(0).rstrip())
    print('\n\n'.join(blocks))
    return 0


def _apply_accel_flags(ns):
    if getattr(ns, 'accel', None):
        os.environ['CHEMDRAW_ACCEL'] = ns.accel


def cmd_call(ns):
    _apply_accel_flags(ns)
    return _emit(ns.tool, _worker(ns.tool, _load_args(ns)), ns.out,
                 full=getattr(ns, 'full', False), summary_only=getattr(ns, 'summary', False))


def render_log_path():
    """PNGs written by `cdx.py render` and their SHA-256; only these may be replaced without --replace."""
    return default_runtime_dir().parent / 'render-log.json'


def _render_log():
    try:
        value = json.loads(render_log_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _record_render(png, digest):
    log = _render_log()
    log.pop(str(png), None)
    log[str(png)] = digest
    path = render_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        staged = Path(folder) / path.name
        staged.write_text(json.dumps(dict(list(log.items())[-5000:]), indent=0), encoding='utf-8')
        os.replace(staged, path)


def _png_snapshot(png):
    """Identify the particular regular file a render can replace, or an unused name."""
    import stat
    try:
        info = png.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f'Refusing a PNG destination that is a symlink or not a regular file: {png}')
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, _sha256(png))


def _publish_new_png(staged, png):
    """Publish without replacing a file created while ChemDraw was rendering."""
    if os.name == 'nt':
        os.rename(staged, png)  # Windows rename refuses any existing destination.
        return
    try:
        os.link(staged, png)
    except FileExistsError:
        raise
    except OSError:
        # Some removable and network filesystems do not support hard links.
        with staged.open('rb') as source, png.open('xb') as output:
            created = os.fstat(output.fileno())
            try:
                shutil.copyfileobj(source, output)
                output.flush()
            except OSError:
                if os.path.samestat(created, png.lstat()):
                    png.unlink()
                raise


def _render_one_png(source, png, replace):
    snapshot = _png_snapshot(png)
    if snapshot is not None and not replace and _render_log().get(str(png)) != snapshot[-1]:
        raise ValueError(f'{png} exists and was not written by cdx.py render (it may be the source '
                         'image); choose another folder with --out-dir, or pass --replace if it '
                         'is safe to overwrite')
    png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.render-', dir=png.parent) as folder:
        staged = Path(folder) / png.name
        result = _worker('render_to_png', {'output_path': str(staged)}, [str(source)])
        summary = _summary('render_to_png', result)
        if not summary['ok']:
            return summary
        if staged.is_symlink() or not staged.is_file():
            raise ValueError('The renderer returned without creating a regular PNG.')
        digest = _sha256(staged)
        if snapshot is None:
            _publish_new_png(staged, png)
        elif _png_snapshot(png) == snapshot:
            os.replace(staged, png)
        else:
            raise ValueError(f'{png} changed during rendering; the new preview was not published')
        _record_render(png, digest)
    return summary


def cmd_render(ns):
    jobs = []
    for src in ns.files:
        source = Path(src).resolve()
        out_dir = Path(ns.out_dir).resolve() if ns.out_dir else source.parent
        jobs.append((source, out_dir, out_dir / (source.stem + '.png')))
    targets = [png for _, _, png in jobs]
    clashes = sorted({str(png) for png in targets if targets.count(png) > 1})
    if clashes:
        raise SystemExit(f'Several inputs would render to the same file: {", ".join(clashes)}; render them separately')
    status = 0
    for source, out_dir, png in jobs:
        if not source.is_file():
            status = 1
            print(json.dumps({'source': str(source), 'png': None, 'ok': False, 'error': f'{source} not found'},
                             ensure_ascii=False))
            continue
        try:
            summary = _render_one_png(source, png, ns.replace)
        except (OSError, ValueError) as exc:
            summary = {'ok': False, 'error': str(exc)}
        ok = summary['ok']
        status |= 0 if ok else 1
        print(json.dumps({'source': str(source), 'png': str(png) if ok else None, 'ok': ok,
                          **({} if ok else {k: summary[k] for k in ('error', 'error_id') if k in summary})},
                         ensure_ascii=False))
    return status


def cmd_build(ns):
    sys.path.insert(0, str(Path(__file__).parent))
    import acs_builder
    from cdxml_toolkit.runtime_support import artifact_safety

    target = Path(ns.output).absolute()
    png = target.with_suffix('.png')
    if ns.render and target.suffix.lower() == '.png':
        raise SystemExit('The editable CDXML and PNG preview need distinct paths; choose a .cdxml output.')
    for destination in ([target, png] if ns.render else [target]):
        if os.path.lexists(destination):
            raise SystemExit(f'Refusing to overwrite existing {destination} '
                             f'(next available: {_next_free_path(destination)}); choose a new output name')

    with artifact_safety.staging_file(target) as staged:
        try:
            notes = []
            acs_builder.build_from_spec(ns.spec, staged, notes)
        except ValueError as exc:
            raise SystemExit(f'{ns.spec} is not valid JSON: {exc}' if isinstance(exc, json.JSONDecodeError)
                             else f'{ns.spec}: {exc}') from None
        except KeyError as exc:
            raise SystemExit(f'{ns.spec}: an object is missing {exc}') from None
        for note in notes:
            print(f'note: {note}', file=sys.stderr)
        outputs = [(staged, target)]
        rendered = False
        if ns.render:
            preview = staged.with_suffix('.png')
            result = _worker('render_to_png', {'output_path': str(preview)}, [str(staged)])
            summary = _summary('render_to_png', result)
            rendered = summary['ok'] and preview.is_file()
            if rendered:
                digest = _sha256(preview)
                outputs.append((preview, png))
        try:
            artifact_safety.publish_files(outputs)
        except artifact_safety.OutputExistsError as exc:
            raise SystemExit(str(exc)) from None
    if rendered:
        _record_render(png, digest)
    if ns.render and ns.allow_draft:
        report = {'cdxml': str(target), 'png': str(png) if rendered else None, 'ok': True,
                  'status': 'rendered' if rendered else 'unrendered_draft'}
        if not rendered:
            report['native_render'] = 'unavailable'
        print(json.dumps(report, ensure_ascii=False))
        return 0
    print(json.dumps({'cdxml': str(target), 'ok': True}))
    if ns.render:
        print(json.dumps({'source': str(target), 'png': str(png) if rendered else None, 'ok': rendered,
                          **({} if rendered else {k: summary[k] for k in ('error', 'error_id') if k in summary})},
                         ensure_ascii=False))
        return 0 if rendered else 1
    return 0


SCIENTIFIC_OPERATIONS = ('nmr', 'plot', 'tlc', 'apparatus', 'mechanism', 'stack_nmr', 'lcms_plate')


def cmd_scientific(ns):
    spec = getattr(ns, 'spec_opt', None) or getattr(ns, 'spec_pos', None)
    output = getattr(ns, 'output_opt', None) or getattr(ns, 'output_pos', None)
    if not spec or not output:
        raise SystemExit(f'scientific needs SPEC.json and OUTPUT, e.g. cdx.py scientific {ns.operation} spec.json OUTPUT')
    from cdxml_toolkit.scientific import __main__ as sci_main
    main_fn = getattr(sci_main, 'main', None)
    if callable(main_fn):
        rc = main_fn([ns.operation, '--spec', str(spec), '--output', str(output)])
        return int(rc) if isinstance(rc, int) else 0
    out = sci_main.run(ns.operation, spec, output)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


DRAW_NUMBER_STYLES = (
    'arabic', 'roman', 'letter',
    'bold_number', 'bold_roman', 'plain_roman', 'bold_letter', 'int_number', 'none',
)


def _rdkit_mol(token):
    try:
        from rdkit import Chem
    except ImportError:
        return None if ' ' in token else True
    from rdkit import rdBase
    with rdBase.BlockLogs():  # a name is not a SMILES; RDKit's parse error for it is not the user's problem
        mol = Chem.MolFromSmiles(token)
        if mol is None and ('->' in token or '<-' in token):
            mol = Chem.MolFromSmiles(token, sanitize=False)
    return mol


def _canonical_smiles(token, mol):
    """RDKit's canonical SMILES of a parsed token; the token itself without RDKit."""
    if mol is True:
        return token
    from rdkit import Chem
    return Chem.MolToSmiles(mol)


def _split_reaction_side(text):
    side = text.strip()
    if not side:
        return []
    parts = re.split(r'\s+\+\s+', side) if ' + ' in side else side.split('.')
    return [p.strip() for p in parts if p.strip()]


def _group_list(abbreviate):
    """--abbreviate as the brief's list: None when not given, [] for "none"."""
    if abbreviate is None:
        return None
    return [] if abbreviate.strip().lower() == 'none' else [g.strip() for g in abbreviate.split(',') if g.strip()]


def _reads_as_name(token):
    """True for a token the reagent tables list as a name, or that is not a SMILES."""
    if _rdkit_mol(token) is None:
        return True
    from cdxml_toolkit.resolve.reagent_db import get_reagent_db
    return get_reagent_db().lookup_name(token) is not None


def _agent_entries(mid, smiles_mode, add_structure):
    """The middle of a reaction string as brief lines: reagents as text, one without a label as its structure."""
    raw = (mid or '').strip()
    if not raw:
        return []
    if ' ' in raw and ' + ' not in raw:
        return [raw]
    from cdxml_toolkit.resolve.reagent_db import get_reagent_db, reagent_labels
    db = get_reagent_db()
    texts, structures = [], []
    if smiles_mode and _rdkit_mol(raw) is not None and db.lookup_name(raw, ('primary',)) is None:
        found = reagent_labels(raw)
    else:
        found = []
        for token in _split_reaction_side(raw):
            entry = db.lookup_name(token, ('primary',))
            if smiles_mode and entry is None and _rdkit_mol(token) is not None:
                found += reagent_labels(token)
            else:
                found.append((token, entry[0]['display'] if entry else token))
    for smiles, text in found:
        if text:
            texts.append(text)
        else:
            structures.append({'structure': add_structure(smiles)})
    return structures + ([', '.join(texts)] if texts else [])


def _step_annotations(values, step_count, flag_name):
    items = list(values or [])
    if not items:
        return [[] for _ in range(step_count)]
    if step_count == 1:
        return [items]
    if len(items) != step_count:
        raise SystemExit(f'draw: got {len(items)} {flag_name} value(s) for {step_count} --reaction steps; '
                         f'pass one {flag_name} per step (separate multiple lines with "; ")')
    return [[p.strip() for p in item.split(';') if p.strip()] for item in items]


def _reaction_brief(reactions, above_vals, below_vals, yield_vals, arrow_style, layout, labels, abbrev, number=None):
    species = []
    seen = {}
    steps = []

    def add_token(tok, smiles_mode=True):
        mol = _rdkit_mol(tok) if smiles_mode or not _reads_as_name(tok) else None
        is_smiles = mol is not None
        # One compound written two ways is one species, so a route links through it.
        key = ('smiles', _canonical_smiles(tok, mol)) if is_smiles else ('name', tok.lower())
        if key in seen:
            return seen[key]
        sid = f's{len(species) + 1}'
        entry = {'id': sid, ('smiles' if is_smiles else 'name'): tok}
        idx = len(species) + 1
        if idx <= len(labels):
            entry['label'] = labels[idx - 1]
        elif number not in (None, 'none'):
            from cdxml_toolkit.mcp_runtime.figure_molecule import _format_number
            entry['label'] = _format_number(idx, number)
        if abbrev is not None:
            entry['abbreviate'] = abbrev
        species.append(entry)
        seen[key] = sid
        return sid

    aboves = _step_annotations(above_vals, len(reactions), '--above')
    belows = _step_annotations(below_vals, len(reactions), '--below')
    yields = list(yield_vals or [])
    if len(yields) > len(reactions):
        raise SystemExit(f'draw: got {len(yields)} --yield values for {len(reactions)} --reaction step(s)')

    for step_idx, rxn in enumerate(reactions):
        # Split on '>' not preceded by '-' so RDKit dative bonds (`->`) inside SMILES stay intact.
        parts = re.split(r'(?<!-)>', rxn.strip())
        if len(parts) == 2:
            lhs, mid, rhs = parts[0], '', parts[1]
        elif len(parts) == 3:
            lhs, mid, rhs = parts
        else:
            raise SystemExit(f'draw: invalid --reaction {rxn!r}; expected "reactants>>products" or "reactants>agents>products"')
        sides = [_split_reaction_side(lhs), _split_reaction_side(rhs)]
        if not all(sides):
            raise SystemExit(f'draw: --reaction {rxn!r} needs at least one reactant and one product')
        # The whole string is SMILES or names: "CO" is methanol in one and carbon monoxide in the other.
        smiles_mode = all(_rdkit_mol(tok) is not None for side in sides for tok in side)
        substrates, products = ([add_token(tok, smiles_mode) for tok in side] for side in sides)
        step = {'substrates': substrates, 'products': products}
        step_above = _agent_entries(mid, smiles_mode, add_token) + aboves[step_idx]
        if step_above:
            step['above'] = step_above
        if belows[step_idx]:
            step['below'] = belows[step_idx]
        if step_idx < len(yields) and yields[step_idx]:
            step['yield'] = yields[step_idx]
        if arrow_style:
            step['arrow'] = arrow_style
        steps.append(step)

    if len(labels) > len(species):
        raise SystemExit(f'draw: got {len(labels)} --label values for {len(species)} unique species')
    brief = {'kind': 'scheme', 'species': species, 'steps': steps}
    if layout:
        brief['layout'] = layout
    return brief


# What each way of giving a figure can use; --render, --no-cleanup and the report options go with all of them.
DRAW_FLAGS = {
    '--style': ('structures', 'reaction', 'brief'),
    '--title': ('structures', 'reaction', 'brief'),
    '--label': ('structures', 'reaction'),
    '--abbreviate': ('structures', 'reaction'),
    '--number': ('structures', 'reaction', 'brief'),
    '--columns': ('structures',),
    '--properties': ('structures', 'brief'),
    '--above': ('reaction',),
    '--below': ('reaction',),
    '--yield': ('reaction',),
    '--arrow': ('reaction',),
    '--layout': ('reaction', 'brief'),
}
DRAW_MODES = {
    'structures': '--name/--smiles',
    'reaction': '--reaction',
    'brief': 'a JSON brief',
    'compact': '--compact',
}


def _refuse_unused_flags(mode, given):
    """Stop with every given flag that this mode would ignore, and say which modes take it."""
    unused = [flag for flag in given if mode not in DRAW_FLAGS[flag]]
    if not unused:
        return
    advice = {'compact': '--compact takes the whole scheme from its text; write it there, or use --reaction or a JSON brief',
              'brief': 'it is for the shorthand forms, so put it in the JSON brief instead'}.get(mode)
    takes = '; '.join(f'{flag} goes with {" or ".join(DRAW_MODES[m] for m in DRAW_FLAGS[flag])}' for flag in unused)
    raise SystemExit(f'draw: {", ".join(unused)} would be ignored with {DRAW_MODES[mode]}: {advice or takes}.')


def cmd_draw(ns):
    """Brief (JSON file or '-'), --name/--smiles, --reaction, or --compact -> checked CDXML."""
    entries = ns.structures or []
    reaction_list = list(getattr(ns, 'reaction', None) or [])
    compact_arg = getattr(ns, 'compact', None)
    labels = list(getattr(ns, 'label', None) or [])
    title = getattr(ns, 'title', None)
    abbreviate = getattr(ns, 'abbreviate', None)
    columns = getattr(ns, 'columns', None)
    number = getattr(ns, 'number', None)
    properties = bool(getattr(ns, 'properties', False))
    above_list = list(getattr(ns, 'above', None) or [])
    below_list = list(getattr(ns, 'below', None) or [])
    yield_list = list(getattr(ns, 'yield_pct', None) or [])
    arrow_style = getattr(ns, 'arrow', None)
    layout = getattr(ns, 'layout', None)
    full = getattr(ns, 'full', False)
    summary_only = getattr(ns, 'summary', False)
    brief_arg = ns.brief
    for kind, smiles in entries:  # a comma is never part of a SMILES (CXSMILES extensions follow a space)
        if kind == 'smiles' and ',' in smiles.split(' ', 1)[0]:
            raise SystemExit(f'draw: --smiles takes one SMILES; repeat the flag for each structure, e.g. '
                             f'--smiles {" --smiles ".join(p.strip() for p in smiles.split(",") if p.strip())}')
    if number is not None and number not in DRAW_NUMBER_STYLES:
        if (number.lower().endswith('.cdxml') or '/' in number or '\\' in number) and brief_arg is None and ns.output is None:
            brief_arg = number
            number = 'arabic'
        else:
            raise SystemExit(f"draw: --number must be one of {', '.join(DRAW_NUMBER_STYLES)}")

    given_flags = [flag for flag, given in (
        ('--style', getattr(ns, 'style', None)), ('--label', labels), ('--title', title is not None),
        ('--abbreviate', abbreviate is not None), ('--columns', columns is not None),
        ('--number', number is not None), ('--properties', properties), ('--above', above_list),
        ('--below', below_list), ('--yield', yield_list), ('--arrow', arrow_style), ('--layout', layout)) if given]
    if compact_arg is not None:
        if (entries or reaction_list) or (brief_arg and ns.output is not None) or \
                (brief_arg and brief_arg.lower().endswith('.json') and Path(brief_arg).is_file()):
            raise SystemExit('draw: cannot combine --compact with a brief file, --name, --smiles, or --reaction')
        _refuse_unused_flags('compact', given_flags)
        compact_path = Path(compact_arg)
        compact_text = read_text_file(compact_path) if compact_path.is_file() else compact_arg
        out_target = ns.output if ns.output is not None else brief_arg
        if not out_target:
            root = Path(tempfile.gettempdir()) / 'chemdraw-cdx'
            root.mkdir(exist_ok=True)
            out_target = str(_next_free_path(root / f'scheme-{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}.cdxml'))
        res = _worker('render_scheme', {'compact_text': compact_text, 'output_path': str(out_target)})
        if ns.render and _summary('render_scheme', res)['ok']:
            render_rc = cmd_render(argparse.Namespace(files=[str(out_target)], out_dir=None, replace=False))
            emit_rc = _emit('render_scheme', res, ns.out, full=full, summary_only=summary_only)
            return emit_rc or render_rc
        return _emit('render_scheme', res, ns.out, full=full, summary_only=summary_only)

    if reaction_list:
        if entries:
            raise SystemExit('draw: cannot combine --reaction with --name or --smiles')
        if (brief_arg is not None and ns.output is not None) or \
                (brief_arg and brief_arg.lower().endswith('.json') and Path(brief_arg).is_file()):
            raise SystemExit('draw: cannot combine a brief JSON file with --reaction')
        _refuse_unused_flags('reaction', given_flags)
        brief = _reaction_brief(reaction_list, above_list, below_list, yield_list, arrow_style, layout, labels,
                                _group_list(abbreviate), number)
        if title is not None:
            brief['title'] = title
        output_path = ns.output if ns.output is not None else brief_arg
    elif entries:
        if brief_arg is not None and ns.output is not None:
            if not brief_arg.lower().endswith('.json'):
                raise SystemExit(f'draw: unexpected argument {brief_arg!r}; with --name or --smiles give only the '
                                 'output .cdxml (--properties and --render take no value)')
            raise SystemExit('draw: cannot combine a brief JSON file with --name or --smiles')
        if brief_arg and brief_arg.lower().endswith('.json') and Path(brief_arg).is_file():
            raise SystemExit('draw: cannot combine a brief JSON file with --name or --smiles')
        _refuse_unused_flags('structures', given_flags)
        if len(labels) > len(entries):
            raise SystemExit(f'draw: got {len(labels)} --label values for {len(entries)} structure(s)')
        abbrev = _group_list(abbreviate)
        species = []
        for idx, (kind_key, value) in enumerate(entries, 1):
            item = {'id': f's{idx}', kind_key: value}
            if idx <= len(labels):
                item['label'] = labels[idx - 1]
            if abbrev is not None:
                item['abbreviate'] = abbrev
            species.append(item)
        brief = {'kind': 'molecule', 'species': species}
        if title is not None:
            brief['title'] = title
        if columns is not None:
            brief['columns'] = columns
        if number is not None:
            brief['numbering'] = number
        if properties:
            brief['properties'] = True
        output_path = ns.output if ns.output is not None else brief_arg
    else:
        if brief_arg is None:
            raise SystemExit('draw: give a brief JSON file (or "-"), --name/--smiles, --reaction, or --compact, '
                             'e.g. cdx.py draw --name aspirin aspirin.cdxml --render')
        _refuse_unused_flags('brief', given_flags)
        text = sys.stdin.read().lstrip('\ufeff') if brief_arg == '-' else read_text_file(brief_arg)
        try:
            brief = json.loads(text)
        except ValueError as exc:
            raise SystemExit(f'The brief is not valid JSON: {exc}')
        if title is not None:
            if not isinstance(brief, dict):
                raise SystemExit('--title needs a brief that is a JSON object')
            brief['title'] = title
        if layout is not None:
            if not isinstance(brief, dict):
                raise SystemExit('--layout needs a brief that is a JSON object')
            brief['layout'] = layout
        if number is not None or properties:
            if not isinstance(brief, dict) or brief.get('kind') not in ('molecule', 'structures', 'structure_panel'):
                raise SystemExit('--number and --properties only apply to molecule / structure_panel briefs')
            if number is not None:
                brief['numbering'] = number
            if properties:
                brief['properties'] = True
        output_path = ns.output
    if getattr(ns, 'no_cleanup', False) and isinstance(brief, dict) and brief.get('kind', 'scheme') == 'scheme':
        brief['cleanup_reaction'] = False
    if getattr(ns, 'style', None):
        if not isinstance(brief, dict):
            raise SystemExit('--style needs a brief that is a JSON object')
        brief['style'] = ns.style
    kwargs = {'brief': brief, 'render': ns.render}
    if output_path:
        kwargs['output_path'] = output_path
    return _emit('draw_figure', _worker('draw_figure', kwargs), ns.out, full=full, summary_only=summary_only)


def _unwrap_worker(result):
    layers = _layers(result)
    return layers[-1] if layers else result


def _resolver_warnings(found):
    """What a resolve_name answer says against using it as it is."""
    stereo = found.get('stereo_check') or {}
    message = [stereo['message']] if stereo.get('status') in ('conflict', 'missing', 'unverified') else []
    return [*(found.get('warnings') or []), *message]


def cmd_resolve(ns):
    """Resolve one or more chemical names, abbreviations, formulas, or CAS numbers."""
    queries = list(ns.queries or [])
    use_network = not getattr(ns, 'offline', False)
    full = getattr(ns, 'full', False)
    summary_only = getattr(ns, 'summary', False)
    if len(queries) == 1:
        return _emit('resolve_name', _worker('resolve_name', {'query': queries[0], 'use_network': use_network}),
                     ns.out, full=full, summary_only=summary_only)
    results = []
    answers = _worker_each('resolve_name', [{'query': q, 'use_network': use_network} for q in queries])
    for q, answer in zip(queries, answers):
        inner = _unwrap_worker(answer)
        if isinstance(inner, dict):
            results.append({'query': q, **inner})
        else:
            results.append({'query': q, 'ok': False, 'error': str(inner)})
    combined = {'ok': all(item.get('ok') is True for item in results), 'count': len(results),
                'warnings': [w for item in results for w in _resolver_warnings(item)], 'results': results}
    return _emit('resolve_name', combined, ns.out, full=full, summary_only=summary_only)


def _inspect_cdxml(cdxml_path, objects=False, display_source=None):
    if objects:
        return 'chemdraw_object', _worker('chemdraw_object', {'op': 'list', 'input_path': str(cdxml_path)})
    res = _worker('export_structures', {'source': str(cdxml_path)})
    inner = _unwrap_worker(res)
    changed = False
    if isinstance(inner, dict):
        inner = dict(inner)
        if display_source and 'source_file' in inner:
            inner['source_file'] = str(display_source)
            changed = True
        xml_text = Path(cdxml_path).read_text(encoding='utf-8', errors='ignore')
        if '<step' in xml_text or 'GraphicType="Arrow"' in xml_text or 'ArrowType=' in xml_text:
            with tempfile.TemporaryDirectory(prefix='cdx-inspect-scheme-') as scratch:
                staged_json = Path(scratch) / 'scheme_parsed.json'
                scheme_res = _worker('parse_scheme', {'cdxml_path': str(cdxml_path), 'output_path': str(staged_json)})
                scheme_inner = json.loads(staged_json.read_text(encoding='utf-8')) if staged_json.is_file() \
                    else _unwrap_worker(scheme_res)
            if isinstance(scheme_inner, dict) and scheme_inner.get('ok') is not False:
                scheme_payload = scheme_inner.get('outputs') if isinstance(scheme_inner.get('outputs'), dict) \
                    else scheme_inner
                scheme_summary = {k: scheme_payload[k] for k in ('topology', 'steps', 'narrative', 'content_type')
                                  if k in scheme_payload}
                species = scheme_payload.get('species')
                if isinstance(species, dict):
                    species = {sid: s for sid, s in species.items() if isinstance(s, dict)}
                    # What each id in the steps stands for: a compound number, else a name or formula.
                    scheme_summary['species'] = {sid: s.get('label') or s.get('name') or s.get('formula')
                                                 for sid, s in species.items()}
                    numbered = {str(s.get('cdxml_element_id')): s['label'] for s in species.values()
                                if s.get('element_type') == 'fragment' and s.get('label')}
                    inner['structures'] = [
                        {**st, 'label': numbered[str(st.get('fragment_id'))]}
                        if isinstance(st, dict) and st.get('label') is None and str(st.get('fragment_id')) in numbered
                        else st for st in inner.get('structures') or []]
                if scheme_summary:
                    inner['scheme'] = scheme_summary
                    changed = True
    if changed:
        return 'export_structures', {'ok': res.get('ok', True), 'result': inner}
    return 'export_structures', res


def _terminal_labels(root):
    import math

    pairs = [('HO', 'OH'), ('H2O', 'OH2'), ('H2N', 'NH2'), ('MeO', 'OMe')]
    forms = {text: pair for pair in pairs for text in pair}
    for fragment in root.iter('fragment'):
        nodes = {n.get('id'): n for n in fragment.findall('n') if n.get('id')}
        neighbors = {key: [] for key in nodes}
        for bond in fragment.findall('b'):
            a, b = bond.get('B'), bond.get('E')
            for src, dst in ((a, b), (b, a)):
                if src in nodes:
                    neighbors[src].append(nodes.get(dst))
        for key, node in nodes.items():
            t = node.find('t')
            if t is None or len(neighbors[key]) != 1:
                continue
            text = ''.join(''.join(t.itertext()).split())
            other = neighbors[key][0]
            if text not in forms or other is None or any(
                    n.get('NodeType') == 'ExternalConnectionPoint' for n in (node, other)):
                continue
            expected = None
            try:
                x, y = map(float, node.get('p', '').split())
                u, v = map(float, other.get('p', '').split())
            except ValueError:
                pass
            else:
                # Within 30 degrees of vertical, leave placement to native review.
                if abs(x - u) > 0.5 * math.hypot(x - u, y - v):
                    expected = forms[text][int(x > u)]
            yield {'node': key, 'stored': text, 'expected': expected,
                   'alignment': t.get('LabelAlignment', 'Auto'),
                   'display': t.get('LabelDisplay', 'Auto')}


def cmd_terminal_labels(ns):
    import xml.etree.ElementTree as ET

    try:
        root = ET.parse(ns.path).getroot()
    except ET.ParseError as exc:
        raise SystemExit(f'Invalid CDXML: {exc}') from None
    if root.tag != 'CDXML':
        raise SystemExit('Expected a CDXML document')
    print(json.dumps({'visual_review': 'pending', 'labels': list(_terminal_labels(root))}, indent=2))
    return 0


def cmd_inspect(ns):
    """Read-only inspection of CDXML, CDX, MOL/SDF/SMI, Office, or LCMS/NMR files."""
    target = Path(ns.path).expanduser().resolve()
    if not target.exists():
        raise SystemExit(f'Input path does not exist: {target}')
    ext = target.suffix.lower()
    full = getattr(ns, 'full', False)
    summary_only = getattr(ns, 'summary', False)
    if ext == '.cdxml':
        tool, res = _inspect_cdxml(target, objects=getattr(ns, 'objects', False))
        return _emit(tool, res, ns.out, full=full, summary_only=summary_only)
    if ext in ('.mol', '.sd', '.sdf', '.smi', '.smiles'):
        return _emit('export_structures', _worker('export_structures', {'source': str(target)}),
                     ns.out, full=full, summary_only=summary_only)
    if ext == '.cdx':
        with tempfile.TemporaryDirectory(prefix='cdx-inspect-') as scratch:
            tmp_cdxml = Path(scratch) / f'{target.stem}.cdxml'
            conv = _worker('convert_cdx_cdxml', {'input_path': str(target), 'output_path': str(tmp_cdxml)})
            if not _summary('convert_cdx_cdxml', conv)['ok'] or not tmp_cdxml.is_file():
                return _emit('convert_cdx_cdxml', conv, ns.out, full=full, summary_only=summary_only)
            tool, res = _inspect_cdxml(tmp_cdxml, objects=getattr(ns, 'objects', False), display_source=target)
            return _emit(tool, res, ns.out, full=full, summary_only=summary_only)
    if ext in ('.pptx', '.docx', '.xlsx', '.xls'):
        keep = getattr(ns, 'keep', None)
        if keep and Path(keep).expanduser().exists():
            raise SystemExit(f'inspect: --keep must name a new folder; {keep} exists')
        with tempfile.TemporaryDirectory(prefix='cdx-inspect-office-') as scratch:
            inspection = Path(keep).expanduser().resolve() if keep else Path(scratch) / 'inspection'
            res = _worker('inspect_chemdraw_objects_in_office',
                          {'input_path': str(target), 'output_dir': str(inspection), 'render_previews': False})
            if not _summary('inspect_chemdraw_objects_in_office', res)['ok']:
                return _emit('inspect_chemdraw_objects_in_office', res, ns.out, full=full, summary_only=summary_only)
            manifest = json.loads((inspection / 'manifest.json').read_text(encoding='utf-8'))
            objects = manifest.get('objects', [])
            payload = {
                'ok': True,
                'result': {
                    'ok': True,
                    'input_path': str(target),
                    'source_sha256': manifest.get('source_sha256'),
                    'object_count': len(objects),
                    'objects': objects,
                    # With --keep, each object's "cdxml" is a file under this folder.
                    **({'output_dir': str(inspection)} if keep else {}),
                },
            }
            return _emit('inspect_chemdraw_objects_in_office', payload, ns.out, full=full, summary_only=summary_only)
    if ext in ('.pdf', '.rpt', '.daml', '.txt', '.mzml', '.mzxml', '.raw') or \
            (target.is_dir() and ext == '.raw'):
        with tempfile.TemporaryDirectory(prefix='cdx-inspect-analysis-') as scratch:
            staged_json = Path(scratch) / 'analysis_parsed.json'
            res = _worker('parse_analysis_file', {'pdf_path': str(target), 'output_path': str(staged_json)})
            if _summary('parse_analysis_file', res)['ok'] and staged_json.is_file():
                parsed = json.loads(staged_json.read_text(encoding='utf-8'))
                return _emit('parse_analysis_file', {'ok': True, 'result': parsed},
                             ns.out, full=full, summary_only=summary_only)
            return _emit('parse_analysis_file', res, ns.out, full=full, summary_only=summary_only)
    raise SystemExit(f'inspect: unsupported file type {ext or target.name}; supported: '
                     '.cdxml, .cdx, .mol, .sd, .sdf, .smi, .smiles, .pptx, .docx, .xlsx, .xls, .pdf, .rpt, .daml, .mzML, .mzXML, .raw')


_MULTI_STRUCTURE_FILE_EXTS = {'.cdxml', '.sd', '.sdf', '.smi', '.smiles'}
_STRUCTURE_FILE_EXTS = _MULTI_STRUCTURE_FILE_EXTS | {'.mol'}


def _report_molecules(ns):
    """(records, warnings) of the structures and names to report on."""
    records, warnings = [], []

    def add_name(name):
        found = _unwrap_worker(_worker('resolve_name', {'query': name, 'use_network': not getattr(ns, 'offline', False)}))
        if not isinstance(found, dict) or not found.get('smiles'):
            reason = found.get('error') if isinstance(found, dict) else None
            raise SystemExit(f"report: {reason or f'could not resolve {name!r}'}")
        records.append({'smiles': found['smiles'], 'label': name})
        warnings.extend(f'{name}: {text}' for text in _resolver_warnings(found))

    for raw in getattr(ns, 'targets', None) or ():
        p = Path(raw)
        if p.is_file() or p.suffix.lower() in _STRUCTURE_FILE_EXTS:
            if not p.is_file():
                raise SystemExit(f'report: structure file not found: {p}')
            rec = {'file': str(p.resolve())}
            if p.suffix.lower() in _MULTI_STRUCTURE_FILE_EXTS:
                rec['all_fragments'] = True
            records.append(rec)
        elif _rdkit_mol(raw) is not None:
            records.append({'smiles': raw})
        else:
            add_name(raw)
    for smi in getattr(ns, 'smiles', None) or ():
        records.append({'smiles': smi})
    for name in getattr(ns, 'name', None) or ():
        add_name(name)
    return records, warnings


def _with_warnings(result, warnings):
    """Add what the resolver said about the names to the payload of a report."""
    inner = _unwrap_worker(result)
    if warnings and isinstance(inner, dict):
        inner['warnings'] = [*warnings, *(inner.get('warnings') or [])]
    return result


REPORT_FIELDS = ('label', 'smiles', 'formula', 'mw', 'exact_mass', 'charge', 'logp', 'tpsa', 'error')
REPORT_MORE = ('--full prints every property (InChI, QED, Lipinski, Veber, isotope pattern); '
               '--output FILE.md, .csv or .json saves the table')


def _short_report(result):
    """The property sheet as the few numbers a question usually wants, or None when it has no rows."""
    inner = _unwrap_worker(result)
    rows = inner.get('results') if isinstance(inner, dict) else None
    if not isinstance(rows, list) or not rows or not _summary('molecule_report', result)['ok']:
        return None
    molecules = []
    for row in rows:
        item = {key: row[key] for key in REPORT_FIELDS if row.get(key) is not None}
        adducts = {a['name']: a.get('mz') for a in row.get('adducts') or [] if isinstance(a, dict) and a.get('name')}
        if adducts:
            item['adducts'] = adducts
        molecules.append(item)
    out = {'ok': True, 'tool': 'molecule_report', 'molecules': molecules}
    if inner.get('warnings'):
        out['warnings'] = inner['warnings']
    out['more'] = REPORT_MORE
    return out


def cmd_report(ns):
    """Zero-JSON chemistry reports: properties, HRMS, reaction balance, atom mapping."""
    balance = getattr(ns, 'balance', None)
    rxn_map = getattr(ns, 'map', None)
    hrms = bool(getattr(ns, 'hrms', False))
    chemdraw_props = bool(getattr(ns, 'chemdraw', False))
    modes = sum([bool(balance), bool(rxn_map), hrms, chemdraw_props])
    if modes > 1:
        raise SystemExit('report: choose only one of --balance, --map, --hrms, or --chemdraw')
    full = getattr(ns, 'full', False)
    summary_only = getattr(ns, 'summary', False)
    out_file = str(Path(ns.output).resolve()) if getattr(ns, 'output', None) else None

    if balance:
        p = Path(balance)
        rxn_arg = {'cdxml': str(p.resolve())} if p.suffix.lower() == '.cdxml' and p.is_file() else balance
        kwargs = {'reaction': rxn_arg}
        if getattr(ns, 'scale_mmol', None) is not None:
            kwargs['options'] = {'scale_mmol': ns.scale_mmol}
        if out_file:
            kwargs['output_path'] = out_file
        return _emit('check_reaction_balance', _worker('check_reaction_balance', kwargs),
                     ns.out, full=full, summary_only=summary_only)

    if rxn_map:
        p = Path(rxn_map)
        rxn_arg = {'cdxml': str(p.resolve())} if p.suffix.lower() == '.cdxml' and p.is_file() else rxn_map
        opts = {}
        if getattr(ns, 'method', None):
            opts['method'] = ns.method
        if getattr(ns, 'classify', False):
            opts['classify'] = True
        if getattr(ns, 'compare', False):
            opts['compare'] = True
        kwargs = {'reaction': rxn_arg}
        if opts:
            kwargs['options'] = opts
        if out_file:
            kwargs['output_path'] = out_file
        return _emit('map_reaction_atoms', _worker('map_reaction_atoms', kwargs),
                     ns.out, full=full, summary_only=summary_only)

    adduct, found = getattr(ns, 'adduct', None), getattr(ns, 'found', None)
    if (adduct or found is not None) and not hrms:
        raise SystemExit('report: --adduct and --found belong to --hrms')
    molecules, name_warnings = _report_molecules(ns)
    if not molecules:
        raise SystemExit('report: give structures, --smiles, --name, --balance RXN, or --map RXN, '
                         'e.g. cdx.py report aspirin --hrms')

    if hrms:
        if found is not None and len(molecules) > 1:
            raise SystemExit(f'report: --found is one measured m/z but {len(molecules)} structures were given; '
                             'run one structure per call, or pass found_mz per record to `cdx.py call hrms_line`')
        for record in molecules:
            if adduct:
                record['adduct'] = adduct
            if found is not None:
                record['found_mz'] = found
        opts = {}
        if getattr(ns, 'mode', None):
            opts['mode'] = ns.mode
        if getattr(ns, 'ionization', None):
            opts['ionization'] = ns.ionization
        kwargs = {'molecules': molecules}
        if opts:
            kwargs['options'] = opts
        if out_file:
            kwargs['output_path'] = out_file
        return _emit('hrms_line', _with_warnings(_worker('hrms_line', kwargs), name_warnings), ns.out, full=full, summary_only=summary_only)

    if chemdraw_props:
        kwargs = {'molecules': molecules}
        if out_file:
            kwargs['output_path'] = out_file
        return _emit('chemdraw_chemical_properties',
                     _with_warnings(_worker('chemdraw_chemical_properties', kwargs), name_warnings), ns.out, full=full, summary_only=summary_only)

    kwargs = {'molecules': molecules}
    if out_file:
        kwargs['output_path'] = out_file
    result = _with_warnings(_worker('molecule_report', kwargs), name_warnings)
    short = None if (full or summary_only or ns.out or out_file) else _short_report(result)
    if short is not None:
        print(json.dumps(short, ensure_ascii=False, indent=2))
        return 0
    return _emit('molecule_report', result, ns.out, full=full, summary_only=summary_only)


def cmd_styles(ns):
    """List the measurement presets (ChemDraw stock style sheets) and the house styles."""
    from cdxml_toolkit.chemdraw.style_presets import list_style_presets
    from cdxml_toolkit.publication.house_styles import house_style_summary, list_house_styles, resolve_style
    if ns.preset:
        try:
            kind, value = resolve_style(ns.preset)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        print(json.dumps(value.as_dict() if kind == 'house' else value, indent=2, ensure_ascii=False))
        return 0
    presets, houses = list_style_presets(), list_house_styles()
    if ns.json:
        print(json.dumps({'presets': presets, 'house_styles': [h.as_dict() for h in houses]}, indent=2,
                         ensure_ascii=False))
        return 0
    for item in presets:
        a, fonts = item['attributes'], item['fonts']
        print(f"{item['slug']:<21} {a['BondLength']:>5} pt  {fonts['label'][0]} {a['LabelSize']} pt  "
              f"{item['sheet']}: {item['used_by']}")
    print()
    print('House styles (drawing conventions on top of a preset; cdx.py styles NAME prints the card):')
    for house in houses:
        h = house_style_summary(house)
        print(f"{h['slug']:<21} {h['kind']:<9} base {h['base_preset']:<12} {h['evidence']} evidence  "
              f"{h['display_name']}")
        if h.get('figure_types'):
            print(f"{'':<21} figures: {', '.join(h['figure_types'])}")
    if not houses:
        print('(none installed)')
    return 0


def _markush_render(source, png):
    """Native render for the Markush driver, through the worker (native lock, timeout)."""
    result = _worker('render_to_png', {'output_path': str(png)}, [str(source)])
    return _summary('render_to_png', result)['ok'] and Path(png).is_file()


def _markush_exit(out):
    """Non-zero when the step failed (ok false) or the answer was not accepted."""
    return 0 if out.get('ok', True) is not False and out.get('accepted', True) else 1


def cmd_markush(ns):
    if ns.action == 'validate':
        return _emit('markush_validate', _worker('markush_validate', {'spec_path': ns.workdir}),
                     getattr(ns, 'out', None))
    if ns.action == 'compile':
        out_dir = getattr(ns, 'output_dir', None) or ns.task
        if not out_dir:
            raise SystemExit('compile needs OUTPUT_DIR (positional or --output-dir)')
        kwargs = {'spec_path': ns.workdir, 'output_dir': out_dir,
                  'render': not getattr(ns, 'no_render', False)}
        if getattr(ns, 'layout', None):
            kwargs['layout_path'] = ns.layout
        return _emit('markush_compile', _worker('markush_compile', kwargs), getattr(ns, 'out', None))
    if ns.action == 'enumerate':
        kwargs = {'spec_path': ns.workdir, 'count': getattr(ns, 'count', 5), 'seed': getattr(ns, 'seed', 0)}
        return _emit('markush_enumerate', _worker('markush_enumerate', kwargs), getattr(ns, 'out', None))
    if ns.action == 'detect':
        out_dir = getattr(ns, 'output_dir', None) or ns.task
        if not out_dir:
            raise SystemExit('detect needs OUTPUT_DIR (positional or --output-dir)')
        return _emit('markush_detect', _worker('markush_detect', {'image_path': ns.workdir, 'output_dir': out_dir}),
                     getattr(ns, 'out', None))
    # Plain checks first: the workflow needs the runtime's optional image packages.
    if ns.action == 'init':
        if not ns.image:
            raise SystemExit('init needs --image')
        for given in filter(None, (ns.image, ns.text)):  # before the folder is created
            if not Path(given).is_file():
                raise SystemExit(f'{given} not found')
    elif not (Path(ns.workdir) / 'state.json').is_file():
        raise SystemExit(f'No Markush run in {ns.workdir}; start one with: cdx.py markush init WORKDIR --image IMAGE')
    try:
        from cdxml_toolkit.markush import workflow
    except ImportError as exc:
        raise SystemExit(f'cdx.py markush needs the image extra ({exc.name} is missing). '
                         f'Rebuild the runtime: {install_help()[0]}') from None
    if ns.action == 'init':
        crop = [int(v) for v in ns.crop] if ns.crop else None
        out = workflow.init(ns.workdir, ns.image, text=ns.text, crop=crop, reuse=ns.reuse)
    elif ns.action == 'next':
        out = workflow.next_task(ns.workdir, renderer=_markush_render)
    elif ns.action == 'submit':
        if not (ns.task and ns.answer):
            raise SystemExit('submit needs TASK and ANSWER.json')
        out = workflow.submit(ns.workdir, ns.task, ns.answer, renderer=_markush_render)
    else:
        out = workflow.status(ns.workdir)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return _markush_exit(out)


def cmd_chemscript_info(ns):
    from cdxml_toolkit.runtime_support.resource_lock import native_resource_lock
    with native_resource_lock('chemdraw_com', ns.timeout):
        proc = subprocess.run([sys.executable, '-m', 'cdxml_toolkit.chemdraw.chemscript_bridge', 'info', ns.source],
                              capture_output=True, text=True, timeout=ns.timeout, env=_chemscript_env())
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    return proc.returncode


def cmd_decimer(ns):
    """Alias of `cdx.py ocsr IMAGE --engines decimer-api`."""
    return cmd_ocsr(argparse.Namespace(
        image=ns.image, engines='decimer-api', hand_drawn=ns.hand_drawn, preflight=ns.preflight, no_upload=False, confirm_upload=ns.confirm_upload,
        timeout=ns.timeout, out=ns.out, accel=None, full=ns.full, summary=ns.summary))


def cmd_molstar(ns):
    """Open or export an interactive 3D Mol* + offline WebGL/Canvas viewer."""
    kwargs = {
        'query': ns.target or 'aspirin',
        'representation': ns.rep,
        'launch_browser': not ns.no_browser,
    }
    if ns.smiles:
        kwargs['smiles'] = ns.smiles
    if ns.pdb:
        if not re.fullmatch(r'[0-9][0-9A-Za-z]{3}', ns.pdb):
            raise SystemExit('molstar: --pdb needs a 4-character PDB ID, e.g. 1CRN')
        kwargs['pdb_id'] = ns.pdb
    if ns.output:
        kwargs['output_path'] = ns.output
    return _emit('view_molecule_3d', _worker('view_molecule_3d', kwargs), ns.out)


def cmd_studio(ns):
    """Open, export, or live-serve the interactive 2D ChemDraw drawing studio."""
    if getattr(ns, 'serve', False):
        from cdxml_toolkit.mcp_runtime.ui_apps import serve_drawing_studio

        server, url, sync_cdxml = serve_drawing_studio(
            template=ns.template or 'blank',
            cdxml_path=ns.cdxml,
            smiles=ns.smiles,
            style=ns.style,
            sync_dir=ns.sync_dir or '.',
            port=ns.port,
            open_browser=not ns.no_browser,
        )
        print(json.dumps({'ok': True, 'url': url, 'sync_cdxml': str(sync_cdxml)}, indent=2), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.server_close()
        return 0
    kwargs = {
        'template': ns.template or 'blank',
        'style': ns.style,
        'launch_browser': not ns.no_browser,
    }
    if ns.cdxml:
        kwargs['cdxml_path'] = ns.cdxml
    if ns.smiles:
        kwargs['smiles'] = ns.smiles
    if ns.output:
        kwargs['output_path'] = ns.output
    if getattr(ns, 'fragment', None):
        kwargs['fragment_path'] = ns.fragment
    return _emit('open_drawing_studio', _worker('open_drawing_studio', kwargs), ns.out)


def runtime_paths():
    from cdxml_toolkit.mcp_runtime import official_overrides, tool_worker
    from cdxml_toolkit.runtime_support import resource_lock
    base = os.environ.get('LOCALAPPDATA') or os.environ.get('TEMP') or str(Path.home())
    # The runtime names its folder (~/Library/Logs/chemdraw-skill on macOS); runtimes before
    # that used <base>/chemdraw-skill/logs, older ones <base>/<client>/chemdraw-mcp/logs.
    current = str(tool_worker.worker_log_dir()) if hasattr(tool_worker, 'worker_log_dir') \
        else os.path.join(base, 'chemdraw-skill', 'logs')
    logs = sorted({*glob.glob(current), *glob.glob(os.path.join(base, 'chemdraw-skill', 'logs')),
                   *glob.glob(os.path.join(base, '*', 'chemdraw-mcp', 'logs'))})
    native_lock = resource_lock.CHEMDRAW_COM_MUTEX if os.name == 'nt' else str(resource_lock.CHEMDRAW_LOCK_FILE)
    return {'python': sys.executable, 'skill_root': str(SKILL_ROOT),
            'worker_logs': logs or current + ' (created on first worker failure)',
            'native_lock': native_lock,
            'native_temp': os.environ.get('CHEMDRAW_NATIVE_TEMP') or str(official_overrides._TEMP_OUTPUT),
            'chemscript_pythonpath': _chemscript_env().get('PYTHONPATH')}


def _check_installation():
    sys.path.insert(0, str(Path(__file__).parent))
    import check_installation
    return check_installation


def checkout_toolkit():
    """`<repo>/toolkit/cdxml_toolkit` when this Skill is the skill/chemdraw folder of a checkout."""
    package = SKILL_ROOT.parent.parent / 'toolkit' / 'cdxml_toolkit'
    return package if SKILL_ROOT.parent.name == 'skill' and package.is_dir() else None


def expected_fingerprint():
    """Toolkit this Skill documents: the checkout's toolkit/ source, else the one pinned in runtime.json."""
    package = checkout_toolkit()
    if package:
        return _check_installation().toolkit_fingerprint(package)
    return _baseline().get('toolkit_fingerprint')


def runtime_fingerprint():
    import cdxml_toolkit
    return _check_installation().toolkit_fingerprint(Path(cdxml_toolkit.__file__).resolve().parent)


TOOLKIT_SOURCE = ('toolkit/cdxml_toolkit', 'toolkit/pyproject.toml')


def toolkit_commit(repo):
    """The commit an installed copy builds the toolkit from: the last one that changed it.

    None when that cannot be told: uncommitted toolkit changes, a shallow clone, or no git.
    """
    def git(*args):
        try:
            done = subprocess.run(['git', *args], cwd=repo, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.stdout.strip() if done.returncode == 0 else None

    if git('rev-parse', '--is-shallow-repository') != 'false':
        return None
    if git('status', '--porcelain', '--', *TOOLKIT_SOURCE) != '':
        return None
    return git('log', '-1', '--format=%H', '--', *TOOLKIT_SOURCE) or None


def runtime_hint():
    return ('The runtime was built from another toolkit revision than this Skill documents, so tools may be '
            'missing or behave differently. Rebuild it: ' + ' | '.join(install_help()[:2]))


def _signatures_current():
    from cdxml_toolkit.mcp_runtime import generate_reference
    return normalize_signatures(generate_reference.render_reference()) == \
        normalize_signatures(SIGNATURES.read_text(encoding='utf-8'))


def normalize_signatures(text):
    text = re.sub(r'^(Distribution|Profile): .*\n', '', text, flags=re.M)
    return '\n'.join(line.strip() for line in text.splitlines() if line.strip())


def _audit_interfaces():
    sys.path.insert(0, str(Path(__file__).parent))
    import audit_toolkit_interfaces
    return audit_toolkit_interfaces


def _engine_tables_current():
    from cdxml_toolkit.engines import table
    text = ENGINES_REFERENCE.read_text(encoding='utf-8').replace('\r\n', '\n')
    return text == table.render(text)


def signatures_stale():
    """Generated reference, schema, inventory, and baseline files that differ from the toolkit."""
    stale = []
    if not _signatures_current():
        stale.append('references/mcp-signatures.md')
    if not _engine_tables_current():
        stale.append('references/engines.md')
    package = checkout_toolkit()
    if package is not None:
        from cdxml_toolkit import __version__ as version
        from cdxml_toolkit.mcp_runtime import generate_reference

        repo = package.parent.parent
        docs_dir = package.parent / 'docs'
        commit = toolkit_commit(repo)
        if _baseline().get('toolkit_fingerprint') != expected_fingerprint() or                 (commit and _baseline().get('commit') != commit):
            stale.append('runtime.json')
        md_path = docs_dir / 'mcp-tools.md'
        expected_md = generate_reference.render_markdown().replace('\r\n', '\n')
        if not md_path.is_file() or md_path.read_text(encoding='utf-8').replace('\r\n', '\n') != expected_md:
            stale.append(md_path.relative_to(repo).as_posix())
        json_path = docs_dir / 'mcp-schema.json'
        expected_json = json.dumps(generate_reference.manifest(), indent=2, ensure_ascii=False) + '\n'
        if not json_path.is_file() or json_path.read_text(encoding='utf-8').replace('\r\n', '\n') != expected_json:
            stale.append(json_path.relative_to(repo).as_posix())
        audit = _audit_interfaces()
        index, shards = audit.render_inventory_shards(version, audit.scan_package(package))
        stale += [path.relative_to(repo).as_posix() for path in audit.drift(docs_dir, index, shards)]
    return stale


def write_checkout_artifacts(package):
    """Regenerate toolkit docs, public inventory shards, and runtime.json in a repository checkout."""
    from cdxml_toolkit import __version__ as version
    from cdxml_toolkit.mcp_runtime import generate_reference

    written = []
    baseline = _baseline()
    baseline['toolkit_fingerprint'] = expected_fingerprint()
    baseline['commit'] = toolkit_commit(package.parent.parent) or baseline.get('commit')
    BASELINE.write_bytes((json.dumps(baseline, indent=2) + '\n').encode('utf-8'))
    written.append(BASELINE)

    docs_dir = package.parent / 'docs'
    md_path = docs_dir / 'mcp-tools.md'
    json_path = docs_dir / 'mcp-schema.json'
    generate_reference.main(['--markdown', str(md_path), '--json', str(json_path)])
    written.extend([md_path, json_path])

    audit = _audit_interfaces()
    index, shards = audit.render_inventory_shards(version, audit.scan_package(package))
    written += audit.write(docs_dir, index, shards)
    return written


def cmd_sync(ns):
    """Bring every generated file and runtime.json in step with toolkit/, or report which are not."""
    # Generating from a stale runtime would roll the committed files back to its tool set.
    if runtime_fingerprint() != expected_fingerprint():
        raise SystemExit('cdx.py: refusing to sync generated files. ' + runtime_hint())
    package = checkout_toolkit()
    if ns.check:
        stale = signatures_stale() + catalog_stale()
        print(json.dumps({'current': not stale, 'stale': stale}, indent=2))
        return 1 if stale else 0
    write_signatures()
    written = [SIGNATURES, ENGINES_REFERENCE] + [REFERENCES / name for name in write_catalog()]
    pinned = True
    if package:  # toolkit docs, inventory shards and runtime.json exist only in a checkout
        written += write_checkout_artifacts(package)
        pinned = toolkit_commit(package.parent.parent) is not None
    for path in written:
        print(path)
    if not pinned:
        print('cdx.py: runtime.json keeps its old commit: commit the toolkit change (in a full clone), '
              'then run `cdx.py sync` again and commit the result.', file=sys.stderr)
    return 0


def write_signatures():
    from cdxml_toolkit.mcp_runtime import generate_reference
    text = generate_reference.render_reference()
    text = re.sub(r'^Profile: .*$', 'Profile: `full (default)`', text, count=1, flags=re.M)
    SIGNATURES.write_bytes(text.encode('utf-8').replace(b'\r\n', b'\n'))
    write_engine_tables()


def write_engine_tables():
    """The engine and bundle tables of engines.md, from the engine registry."""
    from cdxml_toolkit.engines import table
    ENGINES_REFERENCE.write_bytes(table.render(ENGINES_REFERENCE.read_text(encoding='utf-8')).encode('utf-8'))


def _catalog_pages():
    from cdxml_toolkit.catalog import render
    return render.render_all()


def catalog_stale():
    """Names of generated interface pages that differ from the catalogs or are missing."""
    pages = _catalog_pages()
    stale = []
    for name, text in pages.items():
        path = REFERENCES / name
        if not path.is_file() or path.read_bytes().decode('utf-8').replace('\r\n', '\n') != text:
            stale.append(name)
    return stale


def write_catalog():
    """Write the generated interface pages (LF)."""
    pages = _catalog_pages()
    for name, text in pages.items():
        path = REFERENCES / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
    return list(pages)


def cmd_catalog(ns):
    """Print one type's members from the ChemDraw interface catalogs the runtime carries."""
    from cdxml_toolkit.catalog import render
    if not ns.layer or not ns.name:  # list what can be looked up instead of failing on a bare `catalog`
        blocks = render.member_blocks()
        if ns.layer in blocks:
            print(f'{ns.layer} types: ' + ', '.join(title for title, _ in blocks[ns.layer]))
        else:
            print('layers: ' + ', '.join(blocks) + '; then `cdx.py catalog LAYER NAME`, e.g. catalog com Document')
        return 0 if not ns.layer or ns.layer in blocks else 1
    found = render.lookup(ns.layer, ns.name)
    if found.get('ok'):
        sys.stdout.write(found['text'].rstrip('\n') + '\n')
        return 0
    print(found['error'], file=sys.stderr)
    if found.get('matches'):
        print('Matches: ' + ', '.join(found['matches']), file=sys.stderr)
    return 1


def _probe_healthy(ns, layers, inner, caps):
    if not (ns.native or ns.office or ns.chemscript):
        return True
    if any(x.get('ok') is False for x in layers):
        return False
    probes = (inner.get('outputs') or {}).get('probes') or {}
    checks = []
    if ns.native:
        checks.append(('native', ('native_probe', 'native_render', 'chemdraw')))
    if ns.office:
        checks.append(('office', ('office_probe', 'office')))
    if ns.chemscript:
        checks.append(('chemscript', ('chemscript_probe', 'chemscript')))
    for probe_key, cap_keys in checks:
        p = probes.get(probe_key)
        if isinstance(p, dict) and (p.get('ok') is False or p.get('status') in ('failed', 'unavailable', 'missing', 'error')):
            return False
        present = [caps[k] for k in cap_keys if k in caps]
        for item in present:
            status = item.get('status') if isinstance(item, dict) else item
            if status not in ('available', 'ok', True):
                return False
            if isinstance(item, dict):
                sub = item.get('probe')
                if item.get('ok') is False or (isinstance(sub, dict) and sub.get('ok') is False):
                    return False
    return True


def _worker_log_dirs():
    raw = runtime_paths().get('worker_logs')
    dirs = []
    if isinstance(raw, list):
        dirs.extend(Path(p) for p in raw)
    elif isinstance(raw, str) and raw:
        dirs.append(Path(raw.split(' (', 1)[0]))
    try:
        from cdxml_toolkit.mcp_runtime import tool_worker
        d = Path(tool_worker.worker_log_dir())
        if d not in dirs:
            dirs.insert(0, d)
    except Exception:
        pass
    return dirs


def _read_worker_log(spec):
    dirs = _worker_log_dirs()
    existing = [d for d in dirs if d.is_dir()]
    if spec == 'latest':
        candidates = [f for d in existing for f in d.glob('worker-*.log') if f.is_file()]
        if not candidates:
            searched = ', '.join(str(d) for d in dirs)
            raise SystemExit(f'No worker logs found in: {searched}')
        chosen = max(candidates, key=lambda p: p.stat().st_mtime)
        return chosen.read_text(encoding='utf-8', errors='replace')
    clean = str(spec).strip()
    if clean.startswith('worker-'):
        clean = clean[len('worker-'):]
    if clean.endswith('.log'):
        clean = clean[:-4]
    filename = f'worker-{clean}.log'
    for d in existing:
        target = d / filename
        if target.is_file():
            return target.read_text(encoding='utf-8', errors='replace')
    searched = ', '.join(str(d) for d in dirs)
    raise SystemExit(f'Worker log {filename} not found in: {searched}')


def _stale_skill_warnings():
    home = Path(os.environ.get('USERPROFILE') or os.environ.get('HOME') or Path.home())
    curr = _baseline()
    curr_id = curr.get('toolkit_fingerprint') or curr.get('commit')
    if not curr_id or not home.is_dir():
        return []
    try:
        dot_dirs = sorted(p for p in home.iterdir() if p.name.startswith('.') and p.is_dir())
    except OSError:
        return []
    warnings = []
    skill_resolved = SKILL_ROOT.resolve()
    curr_short = (curr.get('commit') or curr_id)[:12]
    for dot in dot_dirs:
        for rel in ('skills/chemdraw', 'agent/skills/chemdraw'):
            cand = dot / rel
            if not ((cand / 'SKILL.md').is_file() and (cand / 'runtime.json').is_file()):
                continue
            try:
                if cand.resolve() == skill_resolved:
                    continue
                other = json.loads((cand / 'runtime.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            other_id = other.get('toolkit_fingerprint') or other.get('commit')
            if other_id and other_id != curr_id:
                other_short = (other.get('commit') or other_id)[:12]
                warnings.append(
                    f'Stale Skill copy at {cand} (revision {other_short} != current {curr_short}); '
                    'update or remove it so agents do not load an older copy.'
                )
    return warnings


def _format_doctor_text(report, healthy):
    lines = [
        f"ChemDraw Skill v{report.get('skill_version')} | toolkit {report.get('toolkit')} | "
        f"Python {report.get('python')} | healthy={healthy}",
        f"Runtime: {report.get('runtime')}",
        f"Checks: runtime_matches_skill={report.get('runtime_matches_skill')}, "
        f"signatures_current={report.get('signatures_current')}, "
        f"catalog_current={report.get('catalog_current')}, installation={report.get('installation')}",
    ]
    missing_extras = {k: v for k, v in (report.get('extras') or {}).items() if v != 'ok'}
    lines.append(
        'Extras: ' + (', '.join(f'{k} (missing: {", ".join(v)})' for k, v in missing_extras.items())
                      if missing_extras else 'all installed extras ok')
    )
    caps = report.get('capabilities') or {}
    if caps:  # the JSON report keeps every capability; the summary names only what is not available
        missing = {k: v for k, v in caps.items() if v != 'available'}
        line = f'Capabilities: {len(caps) - len(missing)} available'
        if missing:
            line += '; not available: ' + ', '.join(f'{k}={v}' for k, v in missing.items())
        probes = [flag for name, flag in (('chemscript', '--chemscript'), ('office', '--office'))
                  if missing.get(name) == 'unverified']
        if probes:
            line += '. Verify with cdx.py doctor ' + ' or '.join(probes)
        lines.append(line)
    warnings = report.get('warnings') or ()
    stale = [w for w in warnings if w.startswith('Stale Skill copy at')]
    for w in warnings:
        if w in stale and len(stale) > 1:
            continue
        lines.append(f'Warning: {w}')
    if len(stale) > 1:  # the JSON report keeps every copy; the text names the count and the first one
        lines.append(
            f"Warning: {len(stale)} installed Skill copies are older than this runtime (first: {stale[0]}). "
            'Update them from the repository checkout with: python scripts/install.py --agent auto --apply'
        )
    if report.get('runtime_hint'):
        lines.append('Next: ' + report['runtime_hint'])
    if report.get('chemscript_hint'):
        lines.append('Next: ' + report['chemscript_hint'])
    if report.get('signatures_current') is False:
        lines.append(
            'Next: the generated reference files in this Skill do not match this runtime; reinstall from the '
            'repository checkout with: python scripts/install.py --agent auto --apply (maintainers run cdx.py sync there).'
        )
    if report.get('catalog_current') is False:
        lines.append(
            'Next: the ChemDraw interface catalog in this Skill is stale; reinstall from the repository checkout '
            'with: python scripts/install.py --agent auto --apply (maintainers run cdx.py sync there).'
        )
    return '\n'.join(lines)


def cmd_doctor(ns):
    if getattr(ns, 'log', None):
        text = _read_worker_log(ns.log)
        sys.stdout.write(text if text.endswith('\n') else text + '\n')
        return 0
    import importlib.metadata as md
    import importlib.util
    baseline = _baseline()
    # The Skill and its toolkit are released together under one version tag.
    report = {'skill_version': baseline.get('toolkit_version'), 'toolkit': md.version('cdxml-toolkit-community'),
              'runtime_source': baseline.get('ref') or (baseline.get('commit') or '')[:12] or None,
              'python': sys.version.split()[0], 'runtime': sys.executable}
    report['extras'] = {k: [m for m in v if importlib.util.find_spec(m.split('.')[0]) is None] or 'ok'
                        for k, v in EXTRAS.items()}
    if ns.paths:
        report['paths'] = runtime_paths()
    expected = expected_fingerprint()
    report['runtime_matches_skill'] = None if expected is None else runtime_fingerprint() == expected
    if report['runtime_matches_skill'] is False:
        report['runtime_hint'] = runtime_hint()
    report['signatures_current'] = _signatures_current()
    report['catalog_current'] = not catalog_stale()
    check_installation = _check_installation()
    if (SKILL_ROOT / check_installation.MANIFEST).is_file():
        inst = check_installation.check_manifest(SKILL_ROOT)
        report['installation'] = 'ok' if inst['ok'] else {k: inst[k] for k in ('missing', 'modified', 'extra')}
    else:
        report['installation'] = 'no manifest (source checkout, or installed without the installer)'
    diag = _worker('diagnose_runtime', {'run_native_probe': ns.native, 'run_office_probe': ns.office,
                                        'run_chemscript_probe': ns.chemscript})
    layers = _layers(diag)
    inner = layers[-1] if layers else {}
    outputs = inner.get('outputs') or {}
    caps = outputs.get('capabilities') or {}
    report['capabilities'] = {k: (v.get('status') if isinstance(v, dict) else v) for k, v in caps.items()}
    if isinstance(outputs.get('passive_capabilities'), dict):  # the runtime's own reading, never guessed here
        report['passive_capabilities'] = outputs['passive_capabilities']
    report['warnings'] = [*(inner.get('warnings') or []), *_stale_skill_warnings()]
    if (report['capabilities'].get('chemscript_probe') == 'missing'
            and (report.get('passive_capabilities') or {}).get('chemscript_dll') == 'available'):
        report['chemscript_hint'] = (
            f'python "{SKILL_ROOT / "scripts" / "cdx.py"}" py -m cdxml_toolkit.doctor '
            '--no-tests --configure-chemscript'
        )
    if ns.full:
        report['diagnose_runtime'] = inner
    healthy = report['signatures_current'] and report['catalog_current'] \
        and not isinstance(report['installation'], dict) \
        and report['runtime_matches_skill'] is not False \
        and _probe_healthy(ns, layers, inner, caps)
    if getattr(ns, 'text', False):
        print(_format_doctor_text(report, healthy))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if healthy else 1


def _sha256(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _open_in_chemdraw(path):
    """Show one file to the user in ChemDraw (they asked to edit it, so a window is expected)."""
    if sys.platform == 'darwin':
        return subprocess.run(['open', '-a', 'ChemDraw', str(path)], capture_output=True).returncode == 0
    if sys.platform == 'win32':
        os.startfile(str(path))  # noqa: S606 - ChemDraw is the .cdxml handler
        return True
    return False


def _office_edit_start(ns):
    document = Path(ns.target).resolve()
    workdir = Path(ns.workdir or document.with_name(document.stem + '_chemdraw_edit')).resolve()
    if workdir.exists():
        raise SystemExit(f'Refusing to reuse existing edit folder {workdir} '
                         f'(next available: {_next_free_path(workdir)}); pass --workdir')
    # Inspect into a scratch folder: the edit folder is made only once an object is chosen,
    # so listing the objects or a wrong --object leaves nothing that blocks the rerun.
    with tempfile.TemporaryDirectory(prefix='cdx-office-edit-') as scratch:
        inspection = Path(scratch) / 'inspection'
        result = _worker('inspect_chemdraw_objects_in_office',
                         {'input_path': str(document), 'output_dir': str(inspection), 'render_previews': False})
        if not _summary('inspect_chemdraw_objects_in_office', result)['ok']:
            return _emit('inspect_chemdraw_objects_in_office', result)
        manifest = json.loads((inspection / 'manifest.json').read_text(encoding='utf-8'))
        objects = manifest['objects']
        listing = [{'object': item['ordinal'], 'host': item['host'], 'shape': item.get('shape_name')}
                   for item in objects]
        if ns.object is None and len(objects) > 1:
            print(json.dumps({'ok': False, 'error': 'choose one object with --object N', 'objects': listing},
                             ensure_ascii=False, indent=2))
            return 2
        number = 1 if ns.object is None else ns.object
        chosen = next((item for item in objects if item['ordinal'] == number), None)
        if chosen is None:
            raise SystemExit(f'No ChemDraw object {number}; the document has {len(objects)} (numbered from 1)')
        workdir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(inspection, workdir / 'inspection')
    cdxml = workdir / f'object_{number:03d}.cdxml'
    cdxml.write_bytes((workdir / 'inspection' / chosen['cdxml']).read_bytes())
    (workdir / 'replacements.json').write_text(json.dumps({
        'schema_version': 1, 'source_sha256': manifest['source_sha256'],
        'replacements': [{'object_id': chosen['object_id'], 'replacement_cdxml': cdxml.name}],
    }, indent=2), encoding='utf-8')
    (workdir / 'session.json').write_text(json.dumps({
        'document': str(document), 'object': number, 'object_id': chosen['object_id'],
        'cdxml': cdxml.name, 'cdxml_sha256': _sha256(cdxml),
    }, indent=2), encoding='utf-8')
    opened = False if ns.no_open else _open_in_chemdraw(cdxml)
    print(json.dumps({'ok': True, 'workdir': str(workdir), 'cdxml': str(cdxml), 'object': number,
                      'opened_in_chemdraw': opened,
                      'next': f'edit and save {cdxml.name} in ChemDraw, then: cdx.py office-edit --finish "{workdir}"'},
                     ensure_ascii=False, indent=2))
    return 0


def _office_edit_finish(ns):
    target = Path(ns.target).resolve()
    if target.is_dir():
        workdir = Path(ns.workdir).resolve() if ns.workdir else target
    else:  # the document: its edit folder is --workdir or the default one
        workdir = Path(ns.workdir or target.with_name(target.stem + '_chemdraw_edit')).resolve()
    if not (workdir / 'session.json').is_file():
        print(json.dumps({'ok': False, 'error': f'No office-edit session in {workdir}; start one with '
                          f'cdx.py office-edit DOCUMENT, or pass its folder with --workdir'},
                         ensure_ascii=False, indent=2))
        return 2
    session = json.loads((workdir / 'session.json').read_text(encoding='utf-8'))
    cdxml = workdir / session['cdxml']
    deadline = time.monotonic() + max(0, ns.wait)
    while True:
        try:
            saved = _sha256(cdxml) != session['cdxml_sha256']
            age = time.time() - cdxml.stat().st_mtime
        except OSError:  # ChemDraw replaces the file while saving
            saved, age = False, 0
        if saved and age >= 2:
            break
        if saved:  # a save just landed: let it settle, whatever --wait says
            deadline = max(deadline, time.monotonic() + 2 - age)
        if time.monotonic() >= deadline:
            print(json.dumps({'ok': False, 'error': f'{cdxml.name} has not been saved since the edit started',
                              'cdxml': str(cdxml)}, ensure_ascii=False, indent=2))
            return 1
        time.sleep(1)
    args = {'input_path': session['document'], 'replacements_manifest': str(workdir / 'replacements.json'),
            'render_pdf_preview': ns.pdf, 'resize_frames': True}
    if ns.output:
        args['output_path'] = str(Path(ns.output).resolve())
    return _emit('replace_chemdraw_objects_in_office', _worker('replace_chemdraw_objects_in_office', args))


def cmd_office_edit(ns):
    """Edit one ChemDraw object of a PPTX/DOCX in ChemDraw and write it back to a new copy.

    Stands in for double-click editing, which Office for macOS does not offer for
    ChemDraw objects: the frame grows or shrinks with the drawing, the source is kept.
    """
    return _office_edit_finish(ns) if ns.finish else _office_edit_start(ns)


def cmd_py(ns):
    """Run the toolkit runtime's interpreter, e.g. `cdx.py py -m cdxml_toolkit.scientific ...`."""
    return subprocess.call([sys.executable, *ns.rest], env=_chemscript_env())


def cmd_calc(ns):
    """Run ChemDraw's own stoichiometry grid (Structure > Analyze Stoichiometry) on a reaction.

    Writes the grid into a copy, opens it in ChemDraw for editing and prints the grid as JSON;
    `--read FILE` reads the numbers back after the user has edited and saved.
    """
    return subprocess.call([sys.executable, '-m', 'cdxml_toolkit.chemdraw.stoichiometry_grid', *ns.rest],
                           env=_chemscript_env())


def cmd_install_mappers(ns):
    """Install RXNMapper / LocalMapper, each in its own environment beside the runtime (several hundred MB).

    map_reaction_atoms works without them (built-in substructure method); with them, method auto
    prefers the learned mappers. The weights ship inside the packages, so mapping stays local.
    """
    return subprocess.call([sys.executable, '-m', 'cdxml_toolkit.mapping_backends', *ns.rest], env=_chemscript_env())


def cmd_engines(ns):
    """Which optional engines are installed and how much disk each uses; `--recommend NEED` says what to install."""
    if ns.recommend == '':  # bare --recommend: list the needs it accepts
        from cdxml_toolkit.engines.env import RECOMMEND, RECOMMEND_ALIASES
        print('needs: ' + ', '.join([*RECOMMEND, *RECOMMEND_ALIASES]))
        return 0
    if ns.recommend:
        flags = ['--recommend', ns.recommend]
    else:
        flags = ['--status', *(['--sizes'] if ns.sizes else [])]
    return subprocess.call([sys.executable, '-m', 'cdxml_toolkit.engines', *flags], env=_chemscript_env())


def cmd_stop_daemons(ns):
    """Stop the warm resident engine workers (they also end on their own after CHEMDRAW_ACCEL_IDLE seconds)."""
    return subprocess.call([sys.executable, '-m', 'cdxml_toolkit.engines', '--stop-daemons'], env=_chemscript_env())


def cmd_remove_engines(ns):
    """Delete installed engines (a dry run unless --yes)."""
    return subprocess.call([sys.executable, '-m', 'cdxml_toolkit.engines', '--remove', *ns.rest], env=_chemscript_env())


def cmd_install_engines(ns):
    """Install optional engines, each in its own environment (hundreds of MB to a few GB with weights)."""
    return subprocess.call([sys.executable, '-m', 'cdxml_toolkit.engines', *ns.rest], env=_chemscript_env())


def _local_ocsr_engines():
    """The installed local OCSR engines, from the runtime's engine listing."""
    for layer in _layers(_worker('list_engines', {})):
        if isinstance(layer.get('engines'), dict):
            return [name for name, engine in layer['engines'].items()
                    if engine.get('task') == 'ocsr' and engine.get('kind') != 'remote' and engine.get('available')]
    return []


def cmd_vision_route(ns):
    from cdxml_toolkit.mcp_runtime.vision_policy import route
    print(json.dumps(route(), indent=2))
    return 0


def cmd_ocsr(ns):
    _apply_accel_flags(ns)
    if ns.engines is None and ns.no_upload:  # the default engine is the remote one, which --no-upload forbids
        installed = _local_ocsr_engines()
        raise SystemExit('no local engine selected, use --engines ' + (','.join(installed[:2]) or 'molscribe,...') +
                         ' (installed: ' + (', '.join(installed) or 'none; install one with `cdx.py install-engines '
                                                                   'molscribe`') + ')')
    ns.engines = ns.engines or 'decimer-api'
    kwargs = {'image_path': str(Path(ns.image).resolve()), 'engines': ns.engines, 'hand_drawn': ns.hand_drawn,
              'confirm_upload': ns.confirm_upload and not (ns.preflight or ns.no_upload), 'timeout_seconds': ns.timeout}
    result = _worker('recognize_structure', kwargs)
    if ns.preflight:
        result = _preflight_report(result)
    return _emit('recognize_structure', result, ns.out,
                 full=getattr(ns, 'full', False), summary_only=getattr(ns, 'summary', False))


PREDICT = {  # task: (tool, the argument SMILES fills, a working example)
    'products': ('predict_products', 'reactants', 'cdx.py predict products "CCO.CC(=O)O"'),
    'retro': ('predict_retrosynthesis', 'product', 'cdx.py predict retro "CC(=O)Oc1ccccc1C(=O)O"'),
    'nmr': ('predict_nmr', 'smiles', 'cdx.py predict nmr "CCOC(C)=O"'),
    'conditions': ('predict_conditions', 'reactants',
                   'cdx.py predict conditions "CCO.CC(=O)O" --products "CCOC(C)=O"'),
}


def _parse_shift_list(raw):
    if raw is None:
        return None
    if isinstance(raw, list):
        tokens = []
        for item in raw:
            tokens.extend(re.split(r'[\s,]+', str(item).strip('[] ')))
        return [float(t) for t in tokens if t]
    text = str(raw).strip()
    if text.startswith('['):
        return [float(x) for x in json.loads(text)]
    return [float(t) for t in re.split(r'[\s,]+', text) if t]


def cmd_predict(ns):
    _apply_accel_flags(ns)
    tool, field, example = PREDICT[ns.task]
    if ns.products and ns.task != 'conditions':
        raise SystemExit('--products belongs to `cdx.py predict conditions`')
    nmr_only = any(getattr(ns, attr, None) is not None for attr in (
        'solvent', 'nucleus', 'experimental_1h', 'experimental_13c', 'output_csv'))
    if nmr_only and ns.task != 'nmr':
        raise SystemExit('--solvent, --nucleus, --experimental-1h, --experimental-13c, and --output-csv belong to `cdx.py predict nmr`')
    kwargs = _load_args(ns)
    if ns.smiles:
        kwargs[field] = ns.smiles
    if ns.products:
        kwargs['products'] = ns.products
    if ns.engine:
        kwargs['engine'] = ns.engine
    if getattr(ns, 'solvent', None):
        kwargs['solvent'] = ns.solvent
    if getattr(ns, 'nucleus', None):
        kwargs['nucleus'] = ns.nucleus
    if getattr(ns, 'experimental_1h', None) is not None:
        kwargs['experimental_1h'] = _parse_shift_list(ns.experimental_1h)
    if getattr(ns, 'experimental_13c', None) is not None:
        kwargs['experimental_13c'] = _parse_shift_list(ns.experimental_13c)
    if getattr(ns, 'output_csv', None):
        kwargs['output_path'] = ns.output_csv
    if not kwargs.get(field) or (ns.task == 'conditions' and not kwargs.get('products')):
        raise SystemExit(f'Say which molecules to predict for, for example: {example}')
    return _emit(tool, _worker(tool, kwargs), getattr(ns, 'out', None),
                 full=getattr(ns, 'full', False), summary_only=getattr(ns, 'summary', False))


def _add_output_mode_flags(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--full', action='store_true',
                       help='print full JSON to stdout without truncating at the 6 KB summary threshold')
    group.add_argument('--summary', action='store_true',
                       help='print a compact summary JSON to stdout instead of full output')


# These hand every word after the command to another parser (argparse would eat -m, -c, --status).
PASS_THROUGH = ('py', 'calc', 'install-engines', 'remove-engines', 'install-mappers')


def build_parser():
    p = argparse.ArgumentParser(
        prog='cdx.py', description=__doc__.split('\n')[0],
        epilog='Start here: cdx.py doctor --text, then cdx.py draw --name aspirin aspirin.cdxml --render. '
               'Each command explains itself: cdx.py COMMAND --help.')
    sub = p.add_subparsers(dest='cmd', required=True, metavar='command')
    s = sub.add_parser('tools', help='list registered tools')
    s.add_argument('query', nargs='?', default=None, help='case-insensitive substring filter')
    s.add_argument('--detail', choices=['full', 'summary'], default='full',
                   help='full: one line per tool with timeout; summary: names only')
    s.set_defaults(fn=cmd_tools)
    s = sub.add_parser('sig', help='print one or more tool signatures')
    s.add_argument('tool', nargs='+', help='tool name, or several names')
    s.set_defaults(fn=cmd_sig)
    s = sub.add_parser('call', help='run any registered tool by name (list them with cdx.py tools)')
    s.add_argument('tool')
    s.add_argument('--json', help='keyword arguments as a JSON object string')
    s.add_argument('--args', help='keyword arguments in a JSON file (or - for stdin)')
    s.add_argument('-a', '--arg', action='append', metavar='KEY=VALUE',
                   help='pass a tool argument directly without JSON quoting (repeatable)')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full result')
    _add_output_mode_flags(s)
    s.add_argument('--accel', choices=['auto', 'on', 'off'],
                   help='warm resident engine workers: auto (default; batches and multi-step searches), on, off')
    s.set_defaults(fn=cmd_call)
    s = sub.add_parser('render', help='native 300 dpi PNG next to each CDXML (replaces only its own earlier render)')
    s.add_argument('files', nargs='+', help='CDXML files to render')
    s.add_argument('--out-dir', help='new folder for the PNG files instead of beside each CDXML')
    s.add_argument('--replace', action='store_true', help='also replace a same-named PNG this command did not write')
    s.set_defaults(fn=cmd_render)
    s = sub.add_parser('build', help='ACS Document 1996 (or a "style" preset) CDXML from a JSON spec (acs_builder)')
    s.add_argument('spec', help='JSON spec file')
    s.add_argument('output', help='new .cdxml path')
    s.add_argument('--render', action='store_true', help='also render a native PNG preview')
    s.add_argument('--allow-draft', action='store_true',
                   help='succeed with unrendered_draft status when native ChemDraw rendering is unavailable')
    s.set_defaults(fn=cmd_build)
    s = sub.add_parser('scientific', help='scientific figure or spectrum workflow: '
                                          'cdx.py scientific <nmr|plot|tlc|apparatus|mechanism|stack_nmr|lcms_plate> SPEC.json OUTPUT')
    s.add_argument('operation', choices=list(SCIENTIFIC_OPERATIONS))
    s.add_argument('spec_pos', nargs='?', metavar='SPEC.json', help='the JSON spec (required; or --spec)')
    s.add_argument('output_pos', nargs='?', metavar='OUTPUT', help='the new output file or folder (required; or --output)')
    s.add_argument('--spec', dest='spec_opt', metavar='SPEC.json', help='same as the SPEC.json argument')
    s.add_argument('--output', dest='output_opt', metavar='OUTPUT', help='same as the OUTPUT argument')
    s.set_defaults(fn=cmd_scientific)
    s = sub.add_parser('draw', help='checked molecule, scheme, scope panel or mechanism (JSON brief or --name/--smiles/--reaction): '
                                    'cdx.py draw [BRIEF|--name NAME|--smiles SMILES|--reaction RXN|--compact DSL] [OUTPUT] [--render]')
    s.add_argument('brief', nargs='?', help='JSON brief file, or - for stdin (omit when using --name/--smiles/--reaction)')
    s.add_argument('output', nargs='?', help='new .cdxml path, or a new folder for kind "scope" '
                                              '(default: a fresh name in the temp folder)')
    s.add_argument('--name', dest='structures', action='append', type=lambda value: ('name', value),
                   metavar='NAME',
                   help='compound name to resolve and draw without a brief file (repeatable)')
    s.add_argument('--smiles', dest='structures', action='append', type=lambda value: ('smiles', value),
                   metavar='SMILES',
                   help='SMILES to draw without a brief file (repeatable)')
    s.add_argument('--reaction', action='append', metavar='RXN',
                   help='reaction string "R1.R2>agents>P" or "R1>>P" without a brief file (repeatable)')
    s.add_argument('--no-cleanup', '--no-cleanup-reaction', action='store_true',
                   help='skip the default ChemDraw Clean Up Reaction pass for --reaction or a scheme JSON brief')
    s.add_argument('--above', action='append', metavar='TEXT',
                   help='condition line above arrow for --reaction (repeatable; use "; " per step for multi-step)')
    s.add_argument('--below', action='append', metavar='TEXT',
                   help='condition line below arrow for --reaction (repeatable; use "; " per step for multi-step)')
    s.add_argument('--yield', dest='yield_pct', action='append', metavar='YIELD',
                   help='step yield for --reaction, e.g. "88%%" (repeatable)')
    s.add_argument('--arrow', choices=['solid', 'dashed', 'failed', 'reversible', 'resonance'],
                   help='arrow style for --reaction steps')
    s.add_argument('--layout', metavar='LAYOUT',
                   help='scheme layout override (linear, sequential, convergent, divergent, catalytic-cycle)')
    s.add_argument('--compact', metavar='DSL_OR_FILE',
                   help='Compact Scheme DSL string or file path rendered via render_scheme')
    s.add_argument('--label', action='append', metavar='LABEL',
                   help='compound label in input order for --name/--smiles/--reaction species (repeatable)')
    s.add_argument('--title', help='figure title drawn above the structure or scheme')
    s.add_argument('--abbreviate', metavar='GROUPS',
                   help='comma-separated groups to contract (e.g. Boc,OTBS), or none')
    s.add_argument('--columns', type=int, metavar='N',
                   help='structures per row when drawing multiple molecules')
    s.add_argument('--number', nargs='?', const='arabic', metavar='STYLE',
                   help='number structures or the species of --reaction automatically (arabic, roman, letter, plain_roman, int_number, none)')
    s.add_argument('--properties', action='store_true',
                   help='add chemical formula and molecular weight captions under structures')
    s.add_argument('--render', action='store_true', help='also render a native PNG')
    s.add_argument('--style', metavar='STYLE', help='measurement preset or house style '
                                                   '(overrides the brief; see cdx.py styles)')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full report')
    _add_output_mode_flags(s)
    s.set_defaults(fn=cmd_draw)
    s = sub.add_parser('resolve', help='resolve one or more chemical names, abbreviations, formulas or CAS numbers')
    s.add_argument('queries', nargs='+', metavar='QUERY', help='names, abbreviations, formulas or CAS numbers')
    s.add_argument('--offline', action='store_true', help='disable PubChem network lookup')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full result')
    _add_output_mode_flags(s)
    s.set_defaults(fn=cmd_resolve)
    s = sub.add_parser('terminal-labels', help='list expected terminal label directions for native review')
    s.add_argument('path', help='saved CDXML file')
    s.set_defaults(fn=cmd_terminal_labels)
    s = sub.add_parser('inspect', help='inspect structures, objects or peaks in a CDXML, CDX, MOL/SDF/SMI, Office or LCMS/NMR file')
    s.add_argument('path', metavar='FILE', help='structure, object or peak file to inspect')
    s.add_argument('--objects', action='store_true', help='for .cdxml/.cdx: list raw CDXML objects instead of exporting structures')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full result')
    s.add_argument('--keep', metavar='DIR',
                   help='for Office files: a new folder that keeps each embedded object as CDXML')
    _add_output_mode_flags(s)
    s.set_defaults(fn=cmd_inspect)
    s = sub.add_parser('report', help='property sheet, HRMS line, reaction balance or atom mapping without writing JSON')
    s.add_argument('targets', nargs='*', metavar='TARGET',
                   help='structure files (.cdxml/.mol/.sd/.sdf/.smi/.smiles), SMILES strings or compound names')
    s.add_argument('--smiles', action='append', metavar='SMILES', help='add a SMILES structure (repeatable)')
    s.add_argument('--name', action='append', metavar='NAME', help='resolve and add a compound name (repeatable)')
    s.add_argument('--offline', action='store_true', help='disable PubChem network lookup when resolving names')
    s.add_argument('--chemdraw', action='store_true', help='use ChemDraw engine for formula/mass/ClogP instead of RDKit')
    s.add_argument('--balance', metavar='RXN_OR_CDXML', help='check reaction balance for a reaction SMILES or .cdxml file')
    s.add_argument('--scale-mmol', type=float, metavar='MMOL', help='with --balance: compute stoichiometry table at scale (mmol)')
    s.add_argument('--hrms', action='store_true', help='format calculated HRMS characterization lines')
    s.add_argument('--adduct', metavar='ADDUCT', help='with --hrms: adduct ion such as [M+Na]+ or [M-H]-')
    s.add_argument('--found', type=float, metavar='MZ', help='with --hrms: measured m/z for ppm error check')
    s.add_argument('--mode', choices=['positive', 'negative'], help='with --hrms: ionization polarity')
    s.add_argument('--ionization', metavar='ION', help='with --hrms: ionization label (ESI, APCI, EI, ...)')
    s.add_argument('--map', metavar='RXN_OR_CDXML', help='map product atoms back to reactant atoms')
    s.add_argument('--method', choices=['auto', 'mcs', 'rxnmapper', 'localmapper'], help='with --map: atom-mapping method')
    s.add_argument('--classify', action='store_true', help='with --map: identify matching reaction template class')
    s.add_argument('--compare', action='store_true', help='with --map: compare all installed mapping methods')
    s.add_argument('--output', metavar='FILE', help='the report file (.json, .csv, .md, .txt, .smi or .svg); '
                                                    'the JSON envelope goes to --evidence')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full JSON envelope')
    _add_output_mode_flags(s)
    s.set_defaults(fn=cmd_report)
    s = sub.add_parser('styles', help='list the measurement presets (ChemDraw stock style sheets) and the '
                                    'house styles of journals and research groups')
    s.add_argument('preset', nargs='?', help='print one preset or house-style card as JSON')
    s.add_argument('--json', action='store_true', help='print all presets and house styles as JSON')
    s.set_defaults(fn=cmd_styles)
    s = sub.add_parser('chemscript-info')  # maintainer/diagnostic: ChemScript reading of a saved file
    s.add_argument('source')
    s.add_argument('--timeout', type=int, default=120, help='seconds to wait (default %(default)s)')
    s.set_defaults(fn=cmd_chemscript_info)
    s = sub.add_parser('vision-route', help='show how structure images are read (CHEMDRAW_VISION: assisted or native); no image is sent')
    s.set_defaults(fn=cmd_vision_route)
    s = sub.add_parser('decimer', help='alias of: ocsr IMAGE --engines decimer-api (the built-in DECIMER endpoint)')
    s.add_argument('image', help='structure image file')
    s.add_argument('--hand-drawn', action='store_true', help='the image is a hand-drawn structure')
    s.add_argument('--preflight', action='store_true', help='no upload; print size/sha256/origin only')
    s.add_argument('--timeout', type=int, default=120, help='seconds to wait for the recognition (default %(default)s)')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new JSON file for the raw recognition result')
    _add_output_mode_flags(s)
    s.add_argument('--confirm-upload', action='store_true', help='permit remote recognition for an approved image on the assisted route')
    s.set_defaults(fn=cmd_decimer)
    s = sub.add_parser('ocsr', help='recognize one structure image with several engines and compare them: '
                                    'cdx.py ocsr image.png --engines molscribe,molnextr,molvec|all (predictions, '
                                    'never picked silently; decimer-api uploads, --no-upload keeps it local)')
    s.add_argument('image', help='structure image file')
    s.add_argument('--engines', help='default decimer-api (with --no-upload there is no default: name local engines)')
    s.add_argument('--hand-drawn', action='store_true', help='the image is a hand-drawn structure')
    s.add_argument('--preflight', action='store_true', help='no upload; the remote engine only reports what it would send')
    s.add_argument('--no-upload', action='store_true', help='never use a remote engine')
    s.add_argument('--timeout', type=int, default=600, help='seconds to wait for the recognition (default %(default)s)')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full result')
    _add_output_mode_flags(s)
    s.add_argument('--accel', choices=['auto', 'on', 'off'],
                   help='warm resident engine workers: auto (default; batches and multi-step searches), on, off')
    s.add_argument('--confirm-upload', action='store_true', help='permit remote recognition for an approved image on the assisted route')
    s.set_defaults(fn=cmd_ocsr)
    s = sub.add_parser('predict', help='model predictions: cdx.py predict products "A.B" | retro "TARGET" | nmr "SMILES" | '
                                       'conditions "A.B" --products "P" '
                                       '[--engine NAME] [--json ARGS | --args FILE] [--evidence NEW.json]; always labelled as predictions')
    s.add_argument('task', choices=list(PREDICT))
    s.add_argument('smiles', nargs='?')
    s.add_argument('--products', help='with conditions: the product SMILES')
    s.add_argument('--engine', help='engine name (see cdx.py engines)')
    s.add_argument('--solvent', help='with nmr: solvent name (e.g. chloroform, dmso)')
    s.add_argument('--nucleus', help='with nmr: 1H, 13C or both')
    s.add_argument('--experimental-1h', help='with nmr: comma-separated or JSON list of measured 1H shifts (ppm)')
    s.add_argument('--experimental-13c', help='with nmr: comma-separated or JSON list of measured 13C shifts (ppm)')
    s.add_argument('--output-csv', help='with nmr: output CSV path for the simulated spectrum')
    s.add_argument('--json', help='further tool arguments as a JSON object or file (steps, count, nucleus, solvent, ...)')
    s.add_argument('--args', help='further tool arguments in a JSON file (or - for stdin)')
    s.add_argument('-a', '--arg', action='append', metavar='KEY=VALUE',
                   help='pass an extra tool argument as KEY=VALUE (repeatable)')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full result')
    _add_output_mode_flags(s)
    s.add_argument('--accel', choices=['auto', 'on', 'off'],
                   help='warm resident engine workers: auto (default; batches and multi-step searches), on, off')
    s.set_defaults(fn=cmd_predict)
    s = sub.add_parser('engines', help='list the optional engines, what each is for and its disk use; '
                                       '--recommend NEED (a task such as ocsr, pdf or retrosynthesis; an unknown one '
                                       'lists them) suggests what to install (downloads nothing)')
    s.add_argument('--recommend', metavar='NEED', nargs='?', const='',
                   help='what to install for a need, with sizes; downloads nothing. Give no NEED to list the needs')
    s.add_argument('--sizes', action='store_true', help='measure every engine folder again (slow; otherwise the size '
                                                        'recorded when the engine was installed is shown)')
    s.set_defaults(fn=cmd_engines)
    s = sub.add_parser('stop-daemons', help='stop the warm resident engine workers started by --accel')
    s.set_defaults(fn=cmd_stop_daemons)
    s = sub.add_parser('remove-engines', help='delete installed engines: cdx.py remove-engines molnextr [--yes] (dry run '
                                              'without --yes)')
    s.add_argument('rest', nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_remove_engines)
    s = sub.add_parser('install-engines', help='install optional engines, each in its own environment: cdx.py install-engines '
                                               'molscribe molnextr molvec | --bundle ocsr-standard | --task ocsr [--dry-run] [--status]')
    s.add_argument('rest', nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_install_engines)
    s = sub.add_parser('markush', help='Markush workflow: init, next, submit, status, validate, compile, enumerate, detect')
    s.add_argument('action', choices=['init', 'next', 'submit', 'status', 'validate', 'compile', 'enumerate', 'detect'])
    s.add_argument('workdir')
    s.add_argument('task', nargs='?', help='submit: the task id printed by next; compile/detect: output directory')
    s.add_argument('answer', nargs='?', help='submit: JSON answer file')
    s.add_argument('--image', help='init: the structure image (crop of the figure)')
    s.add_argument('--text', help='init: claim text (.txt or .pdf) with the variable definitions')
    s.add_argument('--crop', nargs=4, metavar=('X0', 'Y0', 'X1', 'Y1'), help='init: crop box in image pixels')
    s.add_argument('--reuse', help='init: earlier workdir whose answers are reused when the task input is unchanged')
    s.add_argument('--output-dir', help='compile/detect: new output directory')
    s.add_argument('--layout', help='compile: optional layout.json path')
    s.add_argument('--no-render', action='store_true', help='compile: skip native PNG rendering')
    s.add_argument('--count', type=int, default=5, help='enumerate: number of concrete SMILES members (1..200)')
    s.add_argument('--seed', type=int, default=0, help='enumerate: random seed')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='validate/compile/enumerate/detect: new JSON evidence file')
    s.set_defaults(fn=cmd_markush)
    s = sub.add_parser('doctor', help='runtime, extras, signatures, installation and capability report')
    s.add_argument('--paths', action='store_true', help='also print log, lock and temp locations')
    s.add_argument('--native', action='store_true', help='run the native ChemDraw render probe')
    s.add_argument('--office', action='store_true', help='run the Word/PowerPoint OLE probes')
    s.add_argument('--chemscript', action='store_true', help='run the ChemScript bridge ping')
    s.add_argument('--full', action='store_true', help='include the complete runtime diagnosis')
    s.add_argument('--text', action='store_true', help='print a concise human-readable summary instead of JSON')
    s.add_argument('--log', metavar='ID_OR_LATEST', help='print worker-<id>.log (or "latest") and exit')
    s.set_defaults(fn=cmd_doctor)
    s = sub.add_parser('office-edit', help='edit one ChemDraw object of a PPTX/DOCX in ChemDraw, then --finish')
    s.add_argument('target', help='the PPTX/DOCX, or with --finish the edit folder')
    s.add_argument('--object', type=int, help='object number from the listing (needed when there are several)')
    s.add_argument('--workdir', help='new edit folder (default: <document>_chemdraw_edit beside it)')
    s.add_argument('--no-open', action='store_true', help='do not open the drawing in ChemDraw')
    s.add_argument('--finish', action='store_true', help='write the saved drawing back to a new copy')
    s.add_argument('--output', help='with --finish: new Office file (default: <document>_replaced beside it)')
    s.add_argument('--wait', type=int, default=0, help='with --finish: seconds to wait for the save')
    s.add_argument('--pdf', action='store_true', help='with --finish: also export a PDF preview through Office')
    s.set_defaults(fn=cmd_office_edit)
    s = sub.add_parser('py', help='run the runtime Python: cdx.py py SCRIPT_OR_-m ... (helper scripts, examples)',
                       description='Run the Python of the toolkit runtime with every following argument, '
                                   'e.g. cdx.py py -m pytest skill/chemdraw/tests -q or cdx.py py SCRIPT.py.')
    s.add_argument('rest', nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_py)
    s = sub.add_parser('calc', help="ChemDraw's own stoichiometry grid: cdx.py calc REACTION|file.cdxml [--output FILE] "
                                    '[--no-open] | cdx.py calc --read FILE (needs desktop ChemDraw, except --read)')
    s.add_argument('rest', nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_calc)
    s = sub.add_parser('install-mappers', help='one-click install of the optional RXNMapper / LocalMapper atom-mapping '
                                               'backends beside the runtime: cdx.py install-mappers [rxnmapper] [localmapper] '
                                               '[--dry-run] [--status] (map_reaction_atoms works without them)')
    s.add_argument('rest', nargs=argparse.REMAINDER)
    s.set_defaults(fn=cmd_install_mappers)
    s = sub.add_parser('molstar', help='open an interactive 3D Mol* + offline WebGL viewer for a molecule, PDB ID, SMILES, or CDXML/PDB/SDF file')
    s.add_argument('target', nargs='?', default='aspirin', help='molecule name, 4-letter PDB ID, SMILES, or file path')
    s.add_argument('--smiles', help='explicit SMILES string to embed into 3D')
    s.add_argument('--pdb', help='4-character RCSB PDB ID (e.g. 1CRN, 6LU7)')
    s.add_argument('--rep', default='ball-and-stick', help='initial 3D representation (ball-and-stick, spacefill, licorice, wire)')
    s.add_argument('--output', metavar='FILE', help='optional destination .html file')
    s.add_argument('--no-browser', action='store_true', help='write HTML viewer without opening a browser window')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full JSON envelope')
    s.set_defaults(fn=cmd_molstar)
    s = sub.add_parser('studio', help='open, inline-fragment export, or live-serve the interactive 2D ChemDraw studio')
    s.add_argument('template', nargs='?', default='aspirin', help='template slug (aspirin, suzuki_coupling, chair, newman, catalytic_cycle, ...)')
    s.add_argument('--cdxml', help='load an existing .cdxml file into the studio')
    s.add_argument('--smiles', help='load an explicit SMILES or reaction SMILES string into the studio')
    s.add_argument('--style', default='acs1996', help='style preset (acs1996, jacs, angew, nature, science, rsc, wiley)')
    s.add_argument('--output', metavar='FILE', help='optional destination standalone .html file')
    s.add_argument('--fragment', metavar='FILE', help='write a pure HTML fragment (no html/head/body tags) for inline chat mounting')
    s.add_argument('--serve', action='store_true', help='run loopback HTTP live-sync server writing edits to studio-live.cdxml')
    s.add_argument('--port', type=int, default=0, help='with --serve: loopback port (0 picks a free port)')
    s.add_argument('--sync-dir', metavar='DIR', help='with --serve: folder where studio-live.cdxml is saved')
    s.add_argument('--no-browser', action='store_true', help='write HTML studio without opening a browser window')
    s.add_argument('--evidence', '--out', dest='out', metavar='NEW.json', help='new evidence file for the full JSON envelope')
    s.set_defaults(fn=cmd_studio)
    s = sub.add_parser('sync')  # maintainer: rewrite every generated file and runtime.json from toolkit/
    s.add_argument('--check', action='store_true', help='report stale generated files and exit 1 instead of writing')
    s.set_defaults(fn=cmd_sync)
    s = sub.add_parser('catalog', help="one ChemDraw type's members: catalog com IChemDrawDocument")
    s.add_argument('layer', nargs='?', default='', help='chemscript, com or cdxml; leave out to list the layers')
    s.add_argument('name', nargs='?', default='', help='a type or element name, or part of one; leave out to list the types')
    s.set_defaults(fn=cmd_catalog)
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    # `py --help` would print the interpreter's own help; the other pass-through commands answer --help
    # through their own parsers once the runtime is there.
    if argv[:1] == ['py'] and argv[1:2] in (['-h'], ['--help']):
        build_parser().parse_args(['py', '--help'])
    if argv[:1] and argv[0] in PASS_THROUGH:
        _ensure_runtime(argv)
        fn = globals()['cmd_' + argv[0].replace('-', '_')]
        return fn(argparse.Namespace(rest=argv[1:]))
    # Parse before looking for a runtime: a wrong command line and --help answer at once, and
    # neither needs one. `sig` reads a generated reference, so it needs none either.
    ns = build_parser().parse_args(argv)
    _refuse_existing_out(ns)
    if ns.cmd != 'sig':
        _ensure_runtime(argv)
    try:
        return ns.fn(ns)
    except OSError as exc:  # a missing or unreadable file is the user's to fix, not a crash
        raise SystemExit(f'{exc.strerror}: {exc.filename}' if exc.filename else str(exc)) from None


if __name__ == '__main__':
    if not sys.stdout.isatty() and hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
