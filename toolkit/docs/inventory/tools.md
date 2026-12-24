# Tools Public Symbols

> Generated from cdxml-toolkit 0.8.0. Curated guidance: [operations.md](../../../skill/chemdraw/references/operations.md).

## `mcp_server._compat`

- **function**, line 128: `high_level_server() -> type[Any]` - The class the core module builds its `mcp` object from.
- **function**, line 56: `install_legacy_fastmcp_alias() -> None` - Provide the removed FastMCP import path when MCP SDK 2.x is installed.
- **class**, line 78: `RecordedTool` - What the tool registry reads from a registered tool.
- **function**, line 20: `sdk_major(version: str | None = None) -> int` - Return a supported MCP SDK major version or raise a clear error.
- **function**, line 13: `sdk_version() -> str` - Return the installed MCP Python SDK distribution version.
- **function**, line 35: `server_class() -> type[Any]` - Return the high-level server class for the installed SDK.
- **function**, line 46: `tool_error_class() -> type[Exception]` - The exception whose text reaches the client. SDK 2.x withholds the text of any other one.
- **class**, line 89: `ToolRecorder` - Stands in for the MCP server object in a process that only calls tools.
- **method**, line 112: `ToolRecorder.list_tools()` - No public docstring in the audited version.
- **method**, line 115: `ToolRecorder.run(*args, **kwargs)` - No public docstring in the audited version.
- **method**, line 102: `ToolRecorder.tool(*args, **options)` - No public docstring in the audited version.
- **function**, line 122: `tools_only() -> None` - Call before the tool modules are imported, in a process that will not serve MCP.

## `mcp_server.server`

- **function**, line 987: `convert_cdx_cdxml(input_path: str, output_path: Optional[str] = None) -> dict` - Convert bidirectionally between CDX (binary) and CDXML (XML) formats.
- **function**, line 413: `draw_molecule(mol_json: dict, output_path: Optional[str] = None, layout_from: Optional[str] = None, layout_atom_map: Optional[list] = None) -> dict` - Render a single molecule to a standalone CDXML document.
- **function**, line 1347: `embed_cdxml_in_office(cdxml_path: str, office_path: str, output_path: Optional[str] = None) -> dict` - Embed a CDXML file as an editable ChemDraw OLE object in PPTX or DOCX.
- **function**, line 1258: `extract_cdxml_from_office(file_path: str, output_dir: Optional[str] = None) -> dict` - Extract embedded ChemDraw objects from a PPTX, DOCX, XLS, or XLSX file.
- **async function**, line 841: `extract_structures_from_image(image_path: str, detect_labels: bool = True) -> dict` - Extract chemical structures from an image using local DECIMER models (offline).
- **function**, line 1126: `format_lab_entry(entries_json: Union[List[dict], dict, str], output_path: Optional[str] = None) -> dict` - Format a list of entry dicts into a structured lab book text entry.
- **function**, line 1605: `http_bind_host(host)` - The address the HTTP transport listens on: this machine only.
- **function**, line 267: `modify_molecule(mol_json: dict, operation: str, add: Optional[List[dict]] = None, remove: Optional[List[str]] = None, new_smiles: Optional[str] = None, new_name: Optional[str] = None, reaction_name: Optional[str] = None, reagent: Optional[dict] = None, smarts: Optional[str] = None, description: Optional[str] = None) -> dict` - Analyze or transform a molecule with structural verification.
- **function**, line 1052: `parse_analysis_file(pdf_path: str, output_path: Optional[str] = None) -> dict` - Parse an LCMS or NMR analysis file to extract peaks and data.
- **function**, line 660: `parse_reaction(cdxml: Optional[str] = None, cdx: Optional[str] = None, csv: Optional[str] = None, rxn: Optional[str] = None, input_dir: Optional[str] = None, output_path: Optional[str] = None, confirm_pubchem: bool = False) -> dict` - Parse reaction files (CDXML, CDX, CSV, RXN) into species with roles and ELN data. For only a drawn scheme's steps and labels, use parse_scheme.
- **function**, line 928: `parse_scheme(cdxml_path: str, output_path: Optional[str] = None, confirm_pubchem: bool = False) -> dict` - Parse a CDXML reaction scheme into a structured description.
- **function**, line 488: `render_scheme(yaml_text: Optional[str] = None, compact_text: Optional[str] = None, json_path: Optional[str] = None, layout: str = 'auto', output_path: Optional[str] = None) -> str` - Render an editable chemical reaction scheme with per-fragment chemical validation.
- **function**, line 1539: `render_to_png(cdxml_path: str, output_path: Optional[str] = None) -> dict` - Render a CDXML file to PNG using ChemDraw.
- **function**, line 219: `resolve_name(query: str, use_network: bool = True) -> dict` - Resolve any chemical identifier to a rich molecule descriptor.
- **function**, line 1463: `search_compound(smiles: str, experiment_dir: str, similarity_threshold: float = 0.85) -> dict` - Search for a compound across experiment JSON files by SMILES similarity.
- **function**, line 770: `summarize_reaction(json_path: str, species_fields: Optional[List[str]] = None, top_fields: Optional[List[str]] = None, eln_fields: Optional[List[str]] = None) -> dict` - Return a compact, context-efficient view of a reaction JSON file.
- **class**, line 163: `UnknownOperation` - An operation that is neither a known operation nor a reaction template.
