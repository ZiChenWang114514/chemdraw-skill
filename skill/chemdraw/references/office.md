# ChemDraw objects in Office files

For Word, PowerPoint and Excel files that hold ChemDraw objects: list, extract, replace in place, embed, fill a template. Conversion and rendering of the extracted CDXML are in [existing schemes](existing-schemes.md); ChemScript is in [molecules](molecules.md#compare-molecules-or-use-chemscript). Exact signatures: `cdx.py sig TOOL`.

## Steps

1. Use `inspect_chemdraw_objects_in_office` when object identity, host location, geometry, or selective replacement matters. Use `extract_cdxml_from_office` for simple bulk extraction.
2. Modify and native-render the extracted CDXML. Keep the inspection manifest; replacements refer to its object IDs.
3. Use `replace_chemdraw_objects_in_office` to update selected objects in place. Replacement CDXML paths must remain relative to the replacement manifest; inspect the staged PDF preview when requested. Each object keeps its frame, so act on any warning that a replacement will be distorted. Pass `resize_frames=True` to size each replaced object's frame to its new drawing instead. To let the user edit one object by hand in ChemDraw (Office for macOS has no double-click editing), use `cdx.py office-edit DOCUMENT --object N`, then `cdx.py office-edit DOCUMENT --finish`.
4. Create a new one-object file with `embed_cdxml_in_office`, create a new collection with `batch_embed_cdxml_in_office`, or preserve an existing template through `fill_office_template`. The single-object tool rejects an existing Office target because the upstream builder cannot preserve its content.
5. Verify the OOXML package opens, keeps its OLE relationships and geometry, and contains editable ChemDraw objects rather than flat images.

## Entry points

- Extract editable Office objects: tool `extract_cdxml_from_office`. Extraction validates every object in a staging directory and publishes the directory only when all objects succeed.
- Inspect objects before targeted edits: tool `inspect_chemdraw_objects_in_office`. It binds each stable object ID to the host XML, OLE relationship, embedding part, preview relationship, host position, and geometry, then emits numbered CDXML and optional PNG previews.
- Replace selected objects without moving them: tool `replace_chemdraw_objects_in_office`. It replaces the selected ChemDraw OLE and linked EMF preview at their existing package paths while preserving host XML, relationship IDs, order, geometry, and all unselected parts. Because the frame is kept, a drawing with a different width-to-height ratio is stretched; the result then carries a warning naming the object.
- Create a new Office file with one editable object: tool `embed_cdxml_in_office`; it rejects existing Office targets.
- Create a PPTX/DOCX collection: tool `batch_embed_cdxml_in_office`.
- Fill a template manifest: tool `fill_office_template`.

When a user needs to keep editing a shared document, verify the object after the final Office save. Reinspect the document, extract the edited object, compare its chemical structure with the intended change, and check the updated preview. Record the Office application and platform used. A package-only probe verifies embedding and relationships; cross-platform editability requires an actual round trip in the target Office hosts.

## Inputs and outputs

CDXML is the editable interchange format. Native rendering supports PNG and SVG by extension. Office outputs are PPTX/DOCX packages with ChemDraw OLE data and EMF previews. Inspection manifests use `schema_version=1` and record the source SHA-256 plus stable object IDs. A replacement manifest supplies the same source SHA-256 and a `replacements` list whose entries contain an object ID and a relative replacement CDXML path. Template and replacement references are preflighted from the manifest directory; absolute paths and traversal outside that boundary are rejected.

All ChemDraw, Word, and PowerPoint automation runs through an ASCII-only native workspace. Unicode source and destination paths remain supported because Python copies validated inputs into that workspace and publishes validated outputs back through the existing no-overwrite transaction. This applies to CDX/CDXML conversion, PNG/SVG rendering, inspection previews, CDX/EMF embedding, template filling, replacement, and Office PDF export. Do not bypass this bridge by passing user paths directly to toolkit COM helpers.

## Failure modes

ChemDraw COM may fail when registration is missing, documents are locked, unsupported CDXML is opened, or Python bitness selects a different registered automation server than the interactive installation. Office conversion must fail if any required input is missing or if generated OLE data, package relationships, or requested object counts are incomplete. Selective replacement also rejects source-hash drift, duplicate or unknown IDs, missing preview relationships, unsafe paths, existing outputs, and failed Office PDF export; staged outputs are rolled back together. Never replace editable OLE with a flat image without explicit permission.

## Python modules behind the tools

- `chemdraw.chemscript_bridge.ChemScriptBridge`: properties, conversion, cleanup, MCS, overlay, and reaction loading.
- `office.ole_extractor.extract_from_office`: batch OOXML extraction.
- `office.ole_embedder`: batch conversion, content sizing, compound-file construction, PPTX/DOCX builders.
- `office.doc_from_template`: manifest loading and two-pass text/OLE replacement.
- `chemdraw.cdxml_to_image_rdkit`: simple-molecule diagnostic fallback only.

## Do not use directly

Do not call `_chemscript_server` commands, construct CFB/OLE bytes ad hoc, or claim full GUI automation. Do not use RDKit fallback as the final fidelity check for reactions or Office output. Catalog coverage does not mean that every SDK overload has been chemically validated with every possible input; inspect outputs and test representative examples for the intended operation.
