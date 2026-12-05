"""Check the source document through the same download button users click."""
import base64
import json
import re
import shutil
import subprocess
from pathlib import Path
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
