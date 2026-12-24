"""Check the source document through the same download button users click."""
import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

import pytest
from rdkit import Chem
from cdxml_toolkit.mcp_runtime import ui_apps


SOURCE = """<?xml version="1.0"?>
<CDXML BondLength="14.4"><page id="1"><fragment id="2">
<n id="3" p="10 20"/><n id="4" Element="34" Isotope="80" p="24 20"/>
<n id="5" p="38 20"/><b id="6" B="3" E="4"/><b id="7" B="4" E="5"/>
</fragment><arrow id="8" Tail3D="50 20 0" Head3D="80 20 0"/>
<t id="9" p="65 12"><s face="1">EtOH</s></t>
<fragment id="10"><n id="11" p="100 20" Element="118"/></fragment>
<scheme id="12"><step id="13" ReactionStepReactants="2" ReactionStepProducts="10"
ReactionStepArrows="8" ReactionStepObjectsAboveArrow="9"/></scheme>
<graphic id="14" GraphicType="Oval" BoundingBox="110 8 120 18"/>
</page></CDXML>"""


def test_named_structures_match_pubchem_stereoisomers():
    # PubChem CIDs 5997, 2733526, 10219726, 36314 respectively.
    references = {
        "cholesterol": "HVYWMOMLDIMFJA-DPAQBDIFSA-N",
        "tamoxifen": "NKANXQFJJICGDU-QPLCGJKRSA-N",
        "ferrocene": "DFRHTHSZMBROSH-UHFFFAOYSA-N",
        "taxol": "RCINICONZNJXQF-MZXODVADSA-N",
    }
    for name, expected in references.items():
        smiles, _, _ = ui_apps._resolve_smiles_input(name)
        assert Chem.MolToInchiKey(Chem.MolFromSmiles(smiles)) == expected, name


def test_a_name_outside_the_built_in_list_is_resolved():
    smiles, title, origin = ui_apps._resolve_smiles_input("DIPEA")
    assert (Chem.CanonSmiles(smiles), title, origin) == (Chem.CanonSmiles("CCN(C(C)C)C(C)C"), "DIPEA", "resolved_name")
    assert ui_apps._resolve_smiles_input("no such compound")[0] is None


def test_import_projection(tmp_path):
    source = tmp_path / "reaction.cdxml"
    source.write_text(SOURCE, encoding="utf-8")
    graph = ui_apps._cdxml_to_studio_graph(source)
    assert [a["s"] for a in graph["atoms"]] == ["C", "Se", "C", "Og"]
    assert graph["atoms"][1]["iso"] == 80
    assert graph["texts"][0]["text"] == "EtOH"
    assert len(graph["arrows"]) == 1


def test_isotopes_survive_smiles_projection_and_both_sides_of_a_reaction(tmp_path):
    result = ui_apps.open_drawing_studio(smiles="[2H]O[13CH3]>>[2H]O[13CH3]",
                                         output_path=str(tmp_path / "reaction.html"))
    atoms = result["graph"]["atoms"]
    assert [(a["s"], a.get("iso")) for a in atoms] == [("H", 2), ("O", None), ("C", 13)] * 2


# Chromium --dump-dom can finish before Blob.text() resolves. Capture the text
# passed to the real Blob constructor and verify its UTF-8 byte length.
CAPTURE_TEXT_BLOBS = """
  const NativeBlob = window.Blob;
  window.Blob = class extends NativeBlob {
    constructor(parts, options) {
      super(parts, options);
      if (!parts.every(part => typeof part === "string")) throw Error("Expected a text download");
      this.savedText = parts.join("");
      if (new TextEncoder().encode(this.savedText).length !== this.size) throw Error("Incomplete download");
    }
  };
  let blob;
  URL.createObjectURL = value => { blob = value; return "blob:test"; };
  HTMLAnchorElement.prototype.click = () => {};
"""


def _chrome_executable():
    path = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chrome")
    if path:
        return path
    candidates = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                  Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe"]
    for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        root = os.environ.get(variable)
        if root:
            candidates.append(Path(root) / "Google/Chrome/Application/chrome.exe")
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    pytest.skip("Chrome or Chromium required for Studio browser checks")


def _browser_result(tmp_path, html, script):
    chrome = _chrome_executable()
    script = script.replace("CAPTURE_TEXT_BLOBS", CAPTURE_TEXT_BLOBS)
    page = tmp_path / "labels.html"
    page.write_text(html.replace("</body>", script + "</body>"), encoding="utf-8")
    run = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'profile'}", "--disable-background-networking",
                          "--virtual-time-budget=2000", "--dump-dom", page.as_uri()], capture_output=True, timeout=40)
    payload = re.search(rb'<pre id="browser-result">([A-Za-z0-9+/=]+)</pre>', run.stdout)
    assert payload, run.stderr[-300:]
    return json.loads(unquote(base64.b64decode(payload[1]).decode()))


def test_browser_labels_keep_the_attachment_atom_on_the_bond_after_a_flip(tmp_path):
    graph = {"atoms": [{"s": "O", "x": 80, "y": 80}, {"s": "C", "x": 120, "y": 80},
                       {"s": "N", "x": 160, "y": 80}, {"s": "Cl", "chg": -1, "x": 270, "y": 80},
                       {"s": "OMe", "x": 160, "y": 130}, {"s": "C", "x": 120, "y": 130}],
             "bonds": [{"a": 0, "b": 1, "o": 1}, {"a": 1, "b": 2, "o": 1}, {"a": 4, "b": 5, "o": 1}]}
    html = ui_apps.render_drawing_studio_app_html({"graph": graph})
    script = """
<script>window.addEventListener("load", () => {
  function read() {
    const svg = document.querySelector("#cdx-svg");
    const texts = Array.from(svg.querySelectorAll("text")).filter(t => t.getAttribute("font-size") === "12.2");
    return texts.map(t => {
      const s = t.textContent.trim();
      const i = s.indexOf(s.includes("N") ? "N" : s.includes("O") ? "O" : "Cl");
      const box = t.getExtentOfChar(i);
      const atomX = Number(t.previousElementSibling.getAttribute("cx"));
      return [s, box.x + box.width / 2 - atomX];
    });
  }
  const first = read();
  document.getElementById("cdx-act-fliph").click();
  const result = document.createElement("pre"); result.id = "browser-result";
  result.textContent = btoa(encodeURIComponent(JSON.stringify([first,read()]))); document.body.appendChild(result);
});</script>
"""
    first, flipped = _browser_result(tmp_path, html, script)
    assert [s for s, _ in first] == ["HO", "NH2", "Cl\u2212", "OMe"]
    assert [s for s, _ in flipped] == ["OH", "H2N", "Cl\u2212", "MeO"]
    for _, offset in [*first[:2], first[3], *flipped[:2], flipped[3]]:
        assert abs(offset) < 1.0


def test_browser_import_reports_and_exports_labelled_atoms(tmp_path):
    from rdkit.Chem import Descriptors

    formula = "[2H]O[13CH3]"
    mol = Chem.MolFromSmiles(formula)
    html = ui_apps.render_drawing_studio_app_html()
    script = """
<script>window.addEventListener("load", () => {
  const results = [];
  for (const value of INPUTS) {
    document.getElementById("cdx-act-import").click();
    document.getElementById("cdx-imp-txt").value = value;
    document.getElementById("cdx-imp-go").click();
    document.getElementById("cdx-act-export").click();
    const exportAs = fmt => {
      document.querySelector('[data-ef="' + fmt + '"]').click();
      return document.getElementById("cdx-exp-txt").value;
    };
    results.push([exportAs("smiles"), exportAs("cdxml"), document.getElementById("cdx-m-exact").textContent,
                  document.getElementById("cdx-m-formula").textContent]);
    document.querySelector('[data-close="1"]').click();
  }
  const result = document.createElement("pre"); result.id = "browser-result";
  result.textContent = btoa(encodeURIComponent(JSON.stringify(results))); document.body.appendChild(result);
});</script>
""".replace("INPUTS", json.dumps([formula, Chem.MolToMolBlock(mol)]))
    for smiles, cdxml, exact, displayed_formula in _browser_result(tmp_path, html, script):
        assert Chem.MolToSmiles(Chem.MolFromSmiles(smiles)) == Chem.MolToSmiles(mol)
        assert Chem.MolToSmiles(Chem.MolsFromCDXML(cdxml)[0]) == Chem.MolToSmiles(mol)
        assert float(exact) == pytest.approx(Descriptors.ExactMolWt(mol), abs=0.00005)
        assert "[13C]" in displayed_formula and "D" in displayed_formula


@pytest.mark.parametrize("symbols, edges, expected", [
    (["OMe", "C", "C"], [(0,1), (1,2)], "CCOC"),
    (["Ph", "C", "C", "C"], [(0,1), (1,2), (2,3), (3,1)], "c1ccc(C2CC2)cc1"),
    (["C", "C", "Ph", "C"], [(0,1), (1,2), (1,3), (3,0)], "c1ccc(C2CC2)cc1"),
])
def test_exported_abbreviation_attaches_through_its_named_atom(tmp_path, symbols, edges, expected):
    graph = {"atoms": [{"s": s, "x": 80 + 30*i, "y": 100} for i,s in enumerate(symbols)],
             "bonds": [{"a": a, "b": b, "o": 1} for a,b in edges]}
    html = ui_apps.render_drawing_studio_app_html({"graph": graph})
    script = """
<script>window.addEventListener("load", () => {
  document.getElementById("cdx-act-export").click();
  document.querySelector('[data-ef="smiles"]').click();
  const smiles = document.getElementById("cdx-exp-txt").value;
  const result = document.createElement("pre"); result.id = "browser-result";
  result.textContent = btoa(encodeURIComponent(JSON.stringify(smiles))); document.body.appendChild(result);
});</script>
"""
    smiles = _browser_result(tmp_path, html, script)
    assert Chem.MolToSmiles(Chem.MolFromSmiles(smiles)) == Chem.MolToSmiles(Chem.MolFromSmiles(expected))


@pytest.mark.parametrize("source_file", [False, True], ids=["smiles", "cdxml"])
def test_mirroring_a_whole_structure_preserves_tetrahedral_and_double_bond_stereo(tmp_path, source_file):
    from cdxml_toolkit.cdxml_builder import mol_to_cdxml

    smiles = "C[C@H](O)F.F/C=C/F"
    if source_file:
        path = tmp_path / "source.cdxml"
        path.write_text(mol_to_cdxml(smiles), encoding="utf-8")
        graph = ui_apps._cdxml_to_studio_graph(path)
    else:
        graph = ui_apps._smiles_to_studio_graph(smiles)
    html = ui_apps.render_drawing_studio_app_html({"graph": graph})
    script = """
<script>window.addEventListener("load", async () => {
  CAPTURE_TEXT_BLOBS
  document.querySelector('[data-slot="select"]').click();
  const svg = document.getElementById("cdx-svg"); svg.setPointerCapture = () => {};
  const clickAt = (x,y) => {
    const p = new DOMPoint(x,y).matrixTransform(svg.getScreenCTM());
    for (const type of ["pointerdown","pointerup"]) svg.dispatchEvent(new PointerEvent(type, {
      clientX:p.x, clientY:p.y, pointerId:1, bubbles:true}));
  };
  clickAt(ATOM_X,ATOM_Y); document.getElementById("cdx-act-fliph").click();
  const partial = document.getElementById("cdx-toast").textContent;
  clickAt(-250,-250);
  const results = [];
  for (const op of ["", "fliph", "flipv", "fliph"]) {
    if (op) document.getElementById("cdx-act-" + op).click();
    blob = null; document.getElementById("cdx-btn-cdxml").click();
    results.push(blob ? blob.savedText : document.getElementById("cdx-toast").textContent);
  }
  const result = document.createElement("pre"); result.id = "browser-result";
  result.textContent = btoa(encodeURIComponent(JSON.stringify([partial,results]))); document.body.appendChild(result);
});</script>
""".replace("ATOM_X", str(graph["atoms"][0]["x"])).replace("ATOM_Y", str(graph["atoms"][0]["y"]))
    expected = Chem.MolToSmiles(Chem.MolFromSmiles(smiles))
    partial, downloads = _browser_result(tmp_path, html, script)
    assert "whole bonded structure" in partial
    previous = None
    for i, output in enumerate(downloads):
        assert "<CDXML" in output, output
        structures = Chem.MolsFromCDXML(output)
        assert Chem.MolToSmiles(Chem.MolFromSmiles(".".join(Chem.MolToSmiles(m) for m in structures))) == expected
        nodes = ET.fromstring(output).findall(".//fragment/n")
        coords = [tuple(map(float, n.get("p").split())) for n in nodes]
        if previous:
            axis = 1 if i == 2 else 0
            sums = [p[axis] + q[axis] for p, q in zip(previous, coords)]
            assert max(sums) - min(sums) < 0.03
            assert any(abs(p[axis] - q[axis]) > 1 for p, q in zip(previous, coords))
            assert all(abs(p[1-axis] - q[1-axis]) < 0.03 for p, q in zip(previous, coords))
        previous = coords


@pytest.mark.parametrize("smiles", ["C[C@H](O)F", "F/C=C/F"])
def test_browser_stereo_paste_and_copy_keep_the_last_reliable_structure(tmp_path, smiles):
    from cdxml_toolkit.cdxml_builder import mol_to_cdxml

    graph = ui_apps.open_drawing_studio(smiles=smiles, output_path=str(tmp_path / "input.html"))["graph"]
    html = ui_apps.render_drawing_studio_app_html({"graph": graph})
    script = """
<script>window.addEventListener("load", () => {
  const click = id => document.getElementById(id).click();
  function exportAs(fmt) {
    click("cdx-act-export"); document.querySelector('[data-ef="' + fmt + '"]').click();
    const out = [document.getElementById("cdx-exp-txt").value, document.getElementById("cdx-exp-copy").disabled,
                 document.getElementById("cdx-modal").textContent];
    document.querySelector('[data-close="1"]').click(); return out;
  }
  function paste(value) {
    click("cdx-act-import"); document.getElementById("cdx-imp-txt").value = value; click("cdx-imp-go");
    const feedback = document.getElementById("cdx-toast").textContent;
    if (!document.getElementById("cdx-backdrop").hidden) document.querySelector('[data-close="1"]').click();
    return feedback;
  }
  const results = [exportAs("smiles")];
  click("cdx-act-fliph");
  results.push(exportAs("smiles"), paste("CO"), exportAs("smiles"));
  for (const value of ["C[C@H](O)F", "F/C=C/F"]) results.push(paste(value), exportAs("smiles"));
  paste(SOURCE);
  results.push(exportAs("smiles"), exportAs("smarts"), exportAs("cdxml"));
  const out = document.createElement("pre"); out.id = "browser-result";
  out.textContent = btoa(encodeURIComponent(JSON.stringify(results))); document.body.appendChild(out);
});</script>
""".replace("SOURCE", json.dumps(mol_to_cdxml(smiles)))
    initial, edited, _, ordinary, chiral_error, after_chiral, ez_error, after_ez, blocked, query, cdxml = _browser_result(tmp_path, html, script)
    assert Chem.MolToSmiles(Chem.MolFromSmiles(initial[0])) == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))
    assert ordinary[0] == after_chiral[0] == after_ez[0] == "CO"
    assert all("CDXML" in error and "SMILES" in error for error in (chiral_error, ez_error))
    for value, disabled, _ in (edited, blocked):
        assert not disabled and Chem.MolToSmiles(Chem.MolFromSmiles(value)) == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))
    assert query[0] == "" and query[1] and "CDXML" in query[2]
    parts = Chem.MolsFromCDXML(cdxml[0])
    actual = Chem.MolFromSmiles(".".join(Chem.MolToSmiles(m) for m in parts))
    assert Chem.MolToSmiles(actual) == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.mark.parametrize("vscode_save", [False, True], ids=["download", "vscode-save"])
def test_download_preserves_objects_and_moves_only_one_node(tmp_path, vscode_save):
    chrome = _chrome_executable()
    source = tmp_path / "reaction.cdxml"
    source.write_bytes(SOURCE.replace("\n", "\r\n").encode("utf-8"))
    page = tmp_path / "studio.html"
    result = ui_apps.open_drawing_studio(cdxml_path=str(source), output_path=str(page))
    atom = result["graph"]["atoms"][0]
    script = """
<script>
window.addEventListener('load', async () => {
  const outputs = [];
  const vscodeSave = VSCODE_SAVE;
  CAPTURE_TEXT_BLOBS
  const click = id => document.getElementById(id).click();
  async function download() {
    if (vscodeSave) {
      window.saved = null; click('cdx-vs-save'); outputs.push(window.saved);
    } else {
      blob = null; click('cdx-btn-cdxml'); outputs.push(blob ? blob.savedText : null);
    }
  }
  await download();
  click('cdx-act-import');
  document.getElementById('cdx-imp-txt').value = SOURCE;
  click('cdx-imp-go');
  await download();
  document.querySelector('[data-slot="select"]').click();
  const svg = document.getElementById('cdx-svg');
  svg.setPointerCapture = () => {};
  function pointer(event, x, y) {
    const p = new DOMPoint(x, y).matrixTransform(svg.getScreenCTM());
    svg.dispatchEvent(new PointerEvent(event, {clientX:p.x, clientY:p.y, pointerId:1, bubbles:true}));
  }
  pointer('pointerdown', XPOS, YPOS);
  pointer('pointermove', XPOS + 6, YPOS + 8);
  pointer('pointerup', XPOS + 6, YPOS + 8);
  await download();
  click('cdx-act-dup');
  await download();
  outputs.push(document.getElementById('cdx-toast').textContent);
  click('cdx-act-import');
  document.getElementById('cdx-imp-txt').value = '<CDXML><page id="1"><fragment id="2"><n id="3" p="10 20" Element="34"/><n id="4" p="24 20"/><b id="5" B="3" E="4"/></fragment></page></CDXML>';
  click('cdx-imp-go'); click('cdx-act-dup'); await download();
  const out = document.createElement('pre'); out.id = 'result';
  out.textContent = btoa(JSON.stringify(outputs)); document.body.appendChild(out);
});
</script>
""".replace("VSCODE_SAVE", json.dumps(vscode_save)).replace("SOURCE", json.dumps(SOURCE)).replace("XPOS", str(atom["x"])).replace("YPOS", str(atom["y"]))
    if vscode_save:
        bridge = Path(__file__).resolve().parents[3] / "vscode/src/webview-bridge.js"
        if not bridge.exists():
            pytest.skip("VS Code bridge is packaged in the parent repository")
        script = ("<script>window.__CHEMDRAW_VSCODE_BOOT__ = {isCustomEditor:true,format:'cdxml'};"
                  "window.acquireVsCodeApi = () => ({getState(){},setState(){},postMessage(msg){"
                  "if(msg.type==='saveCustomDocument') window.saved=msg.content;}});</script>"
                  + "<script>" + bridge.read_text(encoding="utf-8") + "</script>" + script)
    script = script.replace("CAPTURE_TEXT_BLOBS", CAPTURE_TEXT_BLOBS)
    page.write_text(page.read_text(encoding="utf-8").replace("</body>", script + "</body>"), encoding="utf-8")
    run = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'profile'}", "--disable-background-networking",
                          "--virtual-time-budget=2000", "--dump-dom", page.as_uri()],
                         capture_output=True, timeout=40)
    payload = re.search(rb'<pre id="result">([A-Za-z0-9+/=]+)</pre>', run.stdout)
    assert payload is not None, run.stderr[-300:]
    first, pasted, moved, refused, message, simple = json.loads(base64.b64decode(payload[1]))
    assert first.encode("utf-8") == source.read_bytes()
    assert pasted == SOURCE
    before, after = ET.fromstring(SOURCE), ET.fromstring(moved)
    original, changed = (root.find(".//n[@id='3']") for root in (before, after))
    assert original.get("p") != changed.get("p")
    changed.set("p", original.get("p"))
    assert ET.tostring(after) == ET.tostring(before)
    assert refused is None and "edit" in message.lower()
    duplicated = ET.fromstring(simple)
    assert len(duplicated.findall(".//n")) > 2
    assert duplicated.find(".//n[@id='3']").get("Element") == "34"
    ids = [e.get("id") for e in duplicated.iter() if e.get("id")]
    assert len(ids) == len(set(ids))


def test_live_sync_never_uses_an_imported_source_as_its_destination(tmp_path):
    source = tmp_path / "studio-live.cdxml"
    source.write_text(SOURCE, encoding="utf-8")
    server, _, output = ui_apps.serve_drawing_studio(cdxml_path=str(source), sync_dir=tmp_path, open_browser=False)
    try:
        assert output.resolve() != source.resolve()
        assert source.read_text(encoding="utf-8") == SOURCE
    finally:
        server.server_close()


def test_ferrocene_uses_supplied_geometry_instead_of_overlapping_components(tmp_path):
    with pytest.raises(ValueError, match="coordinates"):
        ui_apps.view_molecule_3d("ferrocene", output_path=str(tmp_path / "viewer.html"))
    assert not (tmp_path / "viewer.html").exists()


@pytest.mark.parametrize("route", ["standalone", "fragment-sidecar", "vscode-csp"])
def test_draw_replace_wedge_and_copy_current_canvas(tmp_path, route):
    full = tmp_path / "studio.html"
    part = tmp_path / "fragment.html"
    ui_apps.open_drawing_studio(output_path=str(full), fragment_path=str(part))
    html = full.read_text(encoding="utf-8")
    if route == "fragment-sidecar":
        html = "<html><body>" + part.read_text(encoding="utf-8") + "</body></html>"
        assert part.stat().st_size < 200_000
        assert b"\r\n" not in part.read_bytes()
    if route == "vscode-csp":
        csp = "default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-test' 'unsafe-inline'"
        fragment = ui_apps.render_drawing_studio_fragment(embed_stereo_writer=True)
        html = (f'<html><head><meta http-equiv="Content-Security-Policy" content="{csp}"></head><body>'
                + fragment.replace("<script>", '<script nonce="test">', 1) + "</body></html>")
    script = """
<script>window.addEventListener("load", async () => {
  const svg = document.getElementById("cdx-svg"); svg.setPointerCapture = () => {};
  const click = id => document.getElementById(id).click();
  const key = key => document.dispatchEvent(new KeyboardEvent("keydown",{key,bubbles:true}));
  function pointer(type,x,y) {
    const p = new DOMPoint(x,y).matrixTransform(svg.getScreenCTM());
    svg.dispatchEvent(new PointerEvent(type,{clientX:p.x,clientY:p.y,pointerId:1,bubbles:true,button:0}));
  }
  function drag(x,y,u,v) { pointer("pointerdown",x,y); pointer("pointermove",u,v); pointer("pointerup",u,v); }
  function tap(x,y) { pointer("pointerdown",x,y); pointer("pointerup",x,y); }
  let clipboard;
  Object.defineProperty(navigator,"clipboard",{value:{writeText:async value=>{clipboard=value;}}});
  CAPTURE_TEXT_BLOBS
  async function capture() {
    clipboard = null; click("cdx-act-export"); document.querySelector('[data-ef="smiles"]').click(); click("cdx-exp-copy");
    document.querySelector('[data-close="1"]').click(); click("cdx-btn-cdxml");
    return [clipboard, blob.savedText];
  }
  key("1"); drag(260,150,288,150);
  document.querySelector('[data-elem="O"]').click(); drag(260,150,246,174);
  document.querySelector('[data-elem="F"]').click(); drag(260,150,246,126);
  key("w"); tap(274,150); const wedge = await capture();
  key("h"); tap(274,150); const hash = await capture();
  click("cdx-act-fliph"); const mirror = await capture();
  const urls = [...performance.getEntriesByType("resource").map(e=>e.name), ...Array.from(document.scripts,s=>s.src)];
  const out = document.createElement("pre"); out.id = "browser-result";
  out.textContent = btoa(encodeURIComponent(JSON.stringify([wedge,hash,mirror,urls]))); document.body.appendChild(out);
});</script>
"""
    if route == "vscode-csp":
        script = script.replace("<script>", '<script nonce="test">')
    *copies, urls = _browser_result(tmp_path, html, script)
    identities = []
    for copied, downloaded in copies:
        assert copied and "@" in copied, downloaded
        expected = Chem.MolToSmiles(Chem.MolsFromCDXML(downloaded)[0])
        assert Chem.MolToSmiles(Chem.MolFromSmiles(copied)) == expected
        identities.append(expected)
    assert set(identities[:2]) == {"C[C@H](O)F", "C[C@@H](O)F"}
    assert identities[2] == identities[1]
    assert not any(u.startswith(("http:", "https:")) for u in urls)
    assert any("openchemlib" in u for u in urls) == (route == "fragment-sidecar")


def test_stereo_projection_preserves_neighbour_order_charge_isotopes_and_undefined_geometry(tmp_path):
    from cdxml_toolkit.cdxml_builder import mol_to_cdxml

    cases = ["C[C@H](Cl)[C@@H](F)O", "[13CH3][C@H](O)F", "[2H][C@H](O)C",
             "C[C@@H](F)C(=O)[O-]", "F/C=C/F", "F/C=C\\F", "CC=CC"]
    documents = [mol_to_cdxml(case) for case in cases[:-1]]
    unknown = ET.fromstring(mol_to_cdxml("C/C=C/C"))
    unknown.find(".//b[@Order='2']").set("Display", "Wavy")
    documents.append(ET.tostring(unknown, encoding="unicode"))
    root = ET.fromstring(documents[0])
    frag = root.find(".//fragment")
    frag[:] = list(reversed(list(frag)))
    atom_only = ET.fromstring(mol_to_cdxml("C[C@H](O)F"))
    edge = next(e for e in atom_only.findall(".//b") if e.get("Display", "").startswith(("Wedge","WedgedHash")))
    center = edge.get("B") if edge.get("Display").endswith("Begin") else edge.get("E")
    atom_only.find(f".//n[@id='{center}']").set("AS", "R")
    del edge.attrib["Display"]
    hydrogen_count = ET.fromstring(mol_to_cdxml("C[C@H](O)F"))
    ET.SubElement(hydrogen_count.find(".//fragment"), "n", id="9000", p="140 160", Element="8", NumHydrogens="1")
    documents.extend([ET.tostring(root, encoding="unicode"), ET.tostring(atom_only, encoding="unicode"),
                      ET.tostring(hydrogen_count, encoding="unicode"),
                      mol_to_cdxml("C[C@H](O)F |&1:1|"), "CC=CC"])
    script = """
<script>window.addEventListener("load", () => {
  const click = id => document.getElementById(id).click();
  const records = [];
  for (const input of INPUTS) {
    click("cdx-act-import"); document.getElementById("cdx-imp-txt").value=input; click("cdx-imp-go");
    click("cdx-act-export"); document.querySelector('[data-ef="smiles"]').click();
    const value = document.getElementById("cdx-exp-txt").value, modal = document.getElementById("cdx-modal").textContent;
    document.querySelector('[data-ef="cdxml"]').click();
    records.push([value,modal,document.getElementById("cdx-exp-txt").value]); document.querySelector('[data-close="1"]').click();
  }
  const out=document.createElement("pre"); out.id="browser-result";
  out.textContent=btoa(encodeURIComponent(JSON.stringify(records))); document.body.appendChild(out);
});</script>""".replace("INPUTS", json.dumps(documents))
    records = _browser_result(tmp_path, ui_apps.render_drawing_studio_app_html(), script)
    for (copied, message, _), expected in zip(records, [*cases, cases[0], None, None, None, "CC=CC"]):
        if expected:
            assert copied, (expected, message)
            assert Chem.MolToSmiles(Chem.MolFromSmiles(copied)) == Chem.MolToSmiles(Chem.MolFromSmiles(expected)), expected
        else:
            assert not copied and "CDXML" in message and "AND/OR" in message
    assert "EnhancedStereoType" in records[-2][2]
    assert Chem.MolToSmiles(Chem.MolsFromCDXML(records[-1][2])[0]) == "CC=CC"


def test_keeps_enhanced_source_groups_and_rejects_ambiguous_v2000_paste(tmp_path):
    source = "C[C@H](O)F |&1:1|"
    mol = Chem.MolFromSmiles("C[C@H](O)F")
    relative_block = Chem.MolToMolBlock(mol)
    assert relative_block.splitlines()[3][12:15].strip() == "0"
    page = tmp_path / "input.html"
    ui_apps.open_drawing_studio(smiles=source, output_path=str(page))
    script = """
<script>window.addEventListener("load", () => {
  const click = id => document.getElementById(id).click();
  click("cdx-act-import"); document.getElementById("cdx-imp-txt").value = BLOCK; click("cdx-imp-go");
  const feedback = document.getElementById("cdx-toast").textContent;
  if (!document.getElementById("cdx-backdrop").hidden) document.querySelector('[data-close="1"]').click();
  click("cdx-act-export"); document.querySelector('[data-ef="smiles"]').click();
  const disabled=document.getElementById("cdx-exp-copy").disabled;
  document.querySelector('[data-ef="cdxml"]').click(); const cdxml=document.getElementById("cdx-exp-txt").value;
  const out=document.createElement("pre"); out.id="browser-result";
  out.textContent=btoa(encodeURIComponent(JSON.stringify([feedback,disabled,cdxml]))); document.body.appendChild(out);
});</script>""".replace("BLOCK", json.dumps(relative_block))
    message, disabled, cdxml = _browser_result(tmp_path, page.read_text(encoding="utf-8"), script)
    assert "chiral flag" in message and disabled
    observed = Chem.MolsFromCDXML(cdxml)[0]
    assert Chem.MolToCXSmiles(observed, Chem.SmilesWriteParams(), Chem.CXSmilesFields.CX_ENHANCEDSTEREO) == source


def test_detached_fragment_points_to_full_html_and_keeps_editable_cdxml(tmp_path):
    graph = ui_apps._smiles_to_studio_graph("C[C@H](O)F")
    html = "<html><body>" + ui_apps.render_drawing_studio_fragment({"graph": graph}) + "</body></html>"
    script = """
<script>window.addEventListener("load", () => {
  document.getElementById("cdx-act-export").click();
  document.querySelector('[data-ef="smiles"]').click();
  const message=document.getElementById("cdx-modal").textContent, blocked=document.getElementById("cdx-exp-copy").disabled;
  document.querySelector('[data-ef="cdxml"]').click();
  const out=document.createElement("pre"); out.id="browser-result";
  out.textContent=btoa(encodeURIComponent(JSON.stringify([message,blocked,document.getElementById("cdx-exp-txt").value])));
  document.body.appendChild(out);
});</script>"""
    message, disabled, cdxml = _browser_result(tmp_path, html, script)
    assert "complete Studio HTML" in message and disabled
    assert Chem.MolToSmiles(Chem.MolsFromCDXML(cdxml)[0]) == "C[C@H](O)F"


def test_all_directional_abbreviations_keep_the_attachment_on_the_bond(tmp_path):
    # start with each substituent placed to the left of its attached carbon
    labels = {
        "COOH": ("C", "HOOC", "COOH"), "CO2H": ("C", "HO2C", "CO2H"),
        "CO2Me": ("C", "MeO2C", "CO2Me"), "CO2Et": ("C", "EtO2C", "CO2Et"),
        "CHO": ("C", "OHC", "CHO"), "CN": ("C", "NC", "CN"), "NO2": ("N", "O2N", "NO2"),
        "OMe": ("O", "MeO", "OMe"), "OEt": ("O", "EtO", "OEt"), "OAc": ("O", "AcO", "OAc"),
        "OTs": ("O", "TsO", "OTs"), "OTf": ("O", "TfO", "OTf"), "OMs": ("O", "MsO", "OMs"),
        "OTBS": ("O", "TBSO", "OTBS"), "CF3": ("C", "F3C", "CF3"), "CCl3": ("C", "Cl3C", "CCl3"),
        "NMe2": ("N", "Me2N", "NMe2"), "NEt2": ("N", "Et2N", "NEt2"), "NHBoc": ("N", "BocHN", "NHBoc"),
        "SO2Me": ("S", "MeO2S", "SO2Me"), "CONH2": ("C", "H2NC", "CNH2"), "Bpin": (None, "Bpin", "Bpin"),
        "Cl": ("Cl", "Cl", "Cl"), "Br": ("Br", "Br", "Br"), "Ph": (None, "Ph", "Ph"), "Boc": (None, "Boc", "Boc"),
    }
    graph = {"atoms": [], "bonds": []}
    for i, label in enumerate(labels):
        graph["atoms"].extend([{"s": label, "x": 160, "y": 35*i + 45}, {"s": "C", "x": 200, "y": 35*i + 45}])
        graph["bonds"].append({"a": 2*i, "b": 2*i + 1, "o": 1})
    script = """
<script>window.addEventListener("load", () => {
  const svg = document.getElementById("cdx-svg");
  function read() {
    const rows = [...svg.querySelectorAll('text[font-size="12.2"]')].map(text=>{
      const run=text.querySelector("[data-attachment]"), box=run?.getBBox();
      const x=Number(text.previousElementSibling.getAttribute("cx"));
      return [text.textContent,run?.textContent||null,box ? box.x+box.width/2-x : null, x];
    });
    const oxo=svg.querySelector('[data-carbonyl]');
    return [rows,oxo ? [oxo.querySelector("text").textContent, ...Array.from(oxo.querySelectorAll("line"),line=>Number(line.getAttribute("x1")))] : []];
  }
  const seen=[read()]; document.getElementById("cdx-act-fliph").click(); seen.push(read());
  const out=document.createElement("pre"); out.id="browser-result";
  out.textContent=btoa(encodeURIComponent(JSON.stringify(seen))); document.body.appendChild(out);
});</script>"""
    sides = _browser_result(tmp_path, ui_apps.render_drawing_studio_app_html({"graph": graph}), script)
    for index, (rows, oxo) in enumerate(sides):
        assert len(rows) == len(labels)
        for (name, (atom, left, right)), (shown, attachment, offset, _) in zip(labels.items(), rows):
            assert shown == (right if index else left), name
            assert attachment == atom, name
            if atom:
                assert abs(offset) < 1, (name, offset)
        carbon_x = rows[list(labels).index("CONH2")][3]
        assert oxo[0] == "O" and len(oxo) == 3
        assert (oxo[1] + oxo[2]) / 2 == pytest.approx(carbon_x)


def test_condensed_amide_expands_to_its_carbonyl_carbon_on_both_sides(tmp_path):
    graph = {"atoms": [{"s": "CONH2", "x": 140, "y": 80}, {"s": "C", "x": 180, "y": 80}],
             "bonds": [{"a": 0, "b": 1, "o": 1}]}
    script = """
<script>window.addEventListener("load", () => {
  const click=id=>document.getElementById(id).click();
  function exportAs(fmt) {
    click("cdx-act-export"); document.querySelector('[data-ef="'+fmt+'"]').click();
    const value=document.getElementById("cdx-exp-txt").value;
    document.querySelector('[data-close="1"]').click(); return value;
  }
  const before=exportAs("smiles");click("cdx-act-fliph");const after=exportAs("smiles");
  click("cdx-act-expand");
  const out=document.createElement("pre");out.id="browser-result";
  out.textContent=btoa(encodeURIComponent(JSON.stringify([before, after, exportAs("cdxml")]))); document.body.appendChild(out);
});</script>"""
    before, after, expanded = _browser_result(tmp_path, ui_apps.render_drawing_studio_app_html({"graph": graph}), script)
    expected = Chem.MolToSmiles(Chem.MolFromSmiles("CC(=O)N"))
    assert all(Chem.MolToSmiles(Chem.MolFromSmiles(s)) == expected for s in [before, after])
    mol = Chem.MolsFromCDXML(expanded)[0]
    assert Chem.MolToSmiles(mol) == expected
    assert len(mol.GetSubstructMatches(Chem.MolFromSmarts("[C;X4]-[C;X3](=[O])-[NH2]"))) == 1


@pytest.mark.parametrize("standalone", [True, False], ids=["full", "detached-fragment"])
def test_all_registered_stamps_download_hidden_structure_and_reopen(tmp_path, standalone):
    from cdxml_toolkit.publication.house_styles import ABBREVIATIONS

    groups = json.loads(ui_apps._resource("studio_abbreviations.json"))
    graph = {"atoms": [], "bonds": []}
    for k, name in enumerate(groups):
        graph["atoms"].extend([{"s": name, "abbreviation": True, "x": 165, "y": 40*k},
                               {"s": "C", "x": 195, "y": 40*k}])
        graph["bonds"].append({"a": 2*k, "b": 2*k+1, "o": 1})
    extra = ui_apps._smiles_to_studio_graph("[13CH3][C@H](F)O.[Ac]")
    n = len(graph["atoms"])
    graph["atoms"].extend(extra["atoms"])
    graph["bonds"].extend([{**b, "a": b["a"]+n, "b": b["b"]+n} for b in extra["bonds"]])
    graph["atoms"].append({"s": "LocalGroupZ", "x": 25, "y": 25})
    page = ui_apps.render_drawing_studio_app_html({"graph": graph}) if standalone else (
        "<html><body>" + ui_apps.render_drawing_studio_fragment({"graph": graph}) + "</body></html>")
    script = """
<script>window.addEventListener("load", () => {
  const click=id=>document.getElementById(id).click(), svg=document.getElementById("cdx-svg");
  CAPTURE_TEXT_BLOBS
  const names=()=>Array.from(svg.querySelectorAll('text[font-size="12.2"]'),t=>t.textContent);
  function save(){click("cdx-btn-cdxml");return blob.savedText;}
  const left=names(), first=save();click("cdx-act-fliph");const right=names(), second=save();
  click("cdx-act-import");document.getElementById("cdx-imp-txt").value=second;click("cdx-imp-go");
  const reopened=save()===second;
  const out=document.createElement("pre");out.id="browser-result";
  out.textContent=btoa(encodeURIComponent(JSON.stringify([left,right,first,second,reopened])));document.body.appendChild(out);
});</script>"""
    left, right, first, second, reopened = _browser_result(tmp_path, page, script)
    assert reopened
    for label in sorted(set(groups) & set(ABBREVIATIONS)):
        i = list(groups).index(label)
        assert (right[i], left[i]) == ABBREVIATIONS[label][2:], label
    for out in (first, second):
        tree = ET.fromstring(out)
        outer = tree.find("./page/fragment")
        ids = [node.get("id") for node in tree.iter() if node.get("id")]
        assert len(ids) == len(set(ids))
        known = outer.findall("./n[@NodeType='Fragment']")
        assert len(known) == len(groups)
        for k, node in enumerate(known):
            name = node.findtext("./t/s")
            hidden = node.find("fragment")
            port = hidden.find("./n[@NodeType='ExternalConnectionPoint']").get("id")
            edge = next(e for e in hidden.findall("b") if port in (e.get("B"),e.get("E")))
            attachment = edge.get("E") if edge.get("B") == port else edge.get("B")
            expected_group = Chem.MolFromSmiles(groups[name]["smi"])
            assert int(hidden.find(f"./n[@id='{attachment}']").get("Element")) == expected_group.GetAtomWithIdx(0).GetAtomicNum()
            piece = ET.fromstring("<CDXML><page id='5000'><fragment id='5001'/></page></CDXML>")
            fragment = piece.find(".//fragment")
            fragment.extend([node, outer.find(f"./n[@id='{2*k+2}']"), outer.find(f"./b[@id='{1000+k}']")])
            mol, = Chem.MolsFromCDXML(ET.tostring(piece,encoding="unicode"))
            expected = Chem.MolFromSmiles("C"+groups[name]["smi"])
            assert Chem.MolToSmiles(mol) == Chem.MolToSmiles(expected), name
        assert outer.find("./n[@Element='89']") is not None
        assert outer.find("./n[@NodeType='Nickname']/t/s").text == "LocalGroupZ"
        smiles = [Chem.MolToSmiles(m) for m in Chem.MolsFromCDXML(out)]
        assert any("[13CH3][C@@H](O)F" in m for m in smiles)


@pytest.mark.parametrize("stamp,expansion", [("Ac", "C(=O)C"), ("Bpin", "B1OC(C)(C)C(C)(C)O1")])
@pytest.mark.parametrize("sidecar", [False, True], ids=["full", "fragment-sidecar"])
def test_export_stereo_with_real_stamp_on_canvas_and_after_cdxml_import(tmp_path, stamp, expansion, sidecar):
    graph = ui_apps._smiles_to_studio_graph("[13CH3][C@H](F)Cl")
    for a in graph["atoms"]:
        if a["s"] == "Cl":
            a.update(s=stamp, abbreviation=True)
    if sidecar:
        ui_apps.open_drawing_studio(output_path=str(tmp_path / "blank.html"), fragment_path=str(tmp_path / "part.html"))
        html = "<html><body>" + ui_apps.render_drawing_studio_fragment({"graph": graph}) + "</body></html>"
    else:
        html = ui_apps.render_drawing_studio_app_html({"graph": graph})
    script = """
<script>window.addEventListener("load", () => {
  const click=id=>document.getElementById(id).click();
  function get(fmt){click("cdx-act-export");document.querySelector('[data-ef="'+fmt+'"]').click();
    const s=document.getElementById("cdx-exp-txt").value;document.querySelector('[data-close="1"]').click();return s;}
  click("cdx-act-fliph");const first=get("smiles"), xml=get("cdxml");
  click("cdx-act-import");document.getElementById("cdx-imp-txt").value=xml;click("cdx-imp-go");
  const reread=get("smiles"), same=get("cdxml");
  const doc=new DOMParser().parseFromString(xml,"application/xml");
  const e=doc.querySelector('n[NodeType="Fragment"] fragment n[Element]');
  e.setAttribute("Element","7"); // the name now disagrees with the actual hidden graph
  click("cdx-act-import");document.getElementById("cdx-imp-txt").value=new XMLSerializer().serializeToString(doc);
  click("cdx-imp-go");const conflicting=get("smiles");
  const out=document.createElement("pre");out.id="browser-result";
  out.textContent=btoa(encodeURIComponent(JSON.stringify([first,reread,xml,same,conflicting])));document.body.appendChild(out);
});</script>"""
    first, reread, xml, same, conflicting = _browser_result(tmp_path, html, script)
    expected = Chem.MolToSmiles(Chem.MolFromSmiles("[13CH3][C@H](F)" + expansion))
    assert first and reread and not conflicting
    for smiles in [first, reread]:
        assert Chem.MolToSmiles(Chem.MolFromSmiles(smiles)) == expected
    assert Chem.MolToSmiles(Chem.MolsFromCDXML(xml)[0]) == expected
    assert xml == same and ET.fromstring(xml).find(".//n[@NodeType='Fragment']/t/s").text == stamp
