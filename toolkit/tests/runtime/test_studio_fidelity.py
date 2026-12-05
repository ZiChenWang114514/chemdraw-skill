"""Check the source document through the same download button users click."""
import base64
import json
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


def _browser_result(tmp_path, html, script):
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not Path(chrome).is_file():
        pytest.skip("Chrome or Chromium required for SVG geometry")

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
  let blob;
  URL.createObjectURL = value => { blob = value; return 'blob:test'; };
  HTMLAnchorElement.prototype.click = function () {};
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
    results.push(blob ? await blob.text() : document.getElementById("cdx-toast").textContent);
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
    for value, disabled, notice in (edited, blocked, query):
        assert value == "" and disabled and "stereo" in notice.lower() and "CDXML" in notice
    parts = Chem.MolsFromCDXML(cdxml[0])
    actual = Chem.MolFromSmiles(".".join(Chem.MolToSmiles(m) for m in parts))
    assert Chem.MolToSmiles(actual) == Chem.MolToSmiles(Chem.MolFromSmiles(smiles))


@pytest.mark.parametrize("vscode_save", [False, True], ids=["download", "vscode-save"])
def test_download_preserves_objects_and_moves_only_one_node(tmp_path, vscode_save):
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if not mac.is_file():
            pytest.skip("Chrome or Chromium required for browser download test")
        chrome = str(mac)
    source = tmp_path / "reaction.cdxml"
    source.write_text(SOURCE, encoding="utf-8")
    page = tmp_path / "studio.html"
    result = ui_apps.open_drawing_studio(cdxml_path=str(source), output_path=str(page))
    atom = result["graph"]["atoms"][0]
    script = """
<script>
window.addEventListener('load', async () => {
  const outputs = [];
  const vscodeSave = VSCODE_SAVE;
  let blob;
  URL.createObjectURL = value => { blob = value; return 'blob:test'; };
  HTMLAnchorElement.prototype.click = function () {};
  const click = id => document.getElementById(id).click();
  async function download() {
    if (vscodeSave) {
      window.saved = null; click('cdx-vs-save'); outputs.push(window.saved);
    } else {
      blob = null; click('cdx-btn-cdxml'); outputs.push(blob ? await blob.text() : null);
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
    page.write_text(page.read_text(encoding="utf-8").replace("</body>", script + "</body>"), encoding="utf-8")
    run = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'profile'}", "--disable-background-networking",
                          "--virtual-time-budget=2000", "--dump-dom", page.as_uri()],
                         capture_output=True, timeout=40)
    payload = re.search(rb'<pre id="result">([A-Za-z0-9+/=]+)</pre>', run.stdout)
    assert payload is not None, run.stderr[-300:]
    first, pasted, moved, refused, message, simple = json.loads(base64.b64decode(payload[1]))
    assert first == pasted == source.read_text(encoding="utf-8") == SOURCE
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
