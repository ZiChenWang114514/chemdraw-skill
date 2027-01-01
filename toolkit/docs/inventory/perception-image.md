# Perception Image Public Symbols

> Generated from cdxml-toolkit 0.8.0. Curated guidance: [image-visual-review.md](../../../skill/chemdraw/references/image-visual-review.md).

## `deterministic_pipeline.legacy.eln_cdx_cleanup`

- **function**, line 317: `cleanup_eln_cdx(input_path, output_path = None, scale_factor = 0.5, style_path = None)` - Clean up a reaction scheme exported from Findmolecule ELN.
- **function**, line 464: `cleanup_multiple(input_paths, output_dir = None, scale_factor = 0.5, style_path = None)` - Clean up multiple CDX/CDXML files.
- **function**, line 84: `scale_cdxml_coordinates(input_path, output_path, factor = 0.5)` - Scale all coordinates in a CDXML file by the given factor, centered on the centroid of all node/text positions.

## `deterministic_pipeline.legacy.eln_enrichment`

- **function**, line 738: `enrich_phase_a(root: ET.Element, enrichment: EnrichmentData, merged_text_id: Optional[str], verbose: bool = False) -> None` - Inject equivalents into text labels (modifies root in-place).
- **function**, line 926: `enrich_phase_b(root: ET.Element, enrichment: EnrichmentData, verbose: bool = False) -> None` - Add run arrow and structural eq labels after layout.
- **class**, line 62: `EnrichmentData` - All enrichment info extracted from CSV + scheme matching.
- **function**, line 113: `match_csv_to_scheme(root: ET.Element, csv_path: str, verbose: bool = False) -> EnrichmentData` - Match CSV reagents/solvents/product to scheme elements.
- **class**, line 48: `MatchedReagent` - A CSV reagent matched to a scheme element.
- **function**, line 581: `reposition_reactant_above_arrow(root: ET.Element, csv_path: str, verbose: bool = False) -> bool` - Move a non-substrate reactant from left-of-arrow to above-arrow.

## `deterministic_pipeline.legacy.scheme_aligner`

- **function**, line 211: `align_fragment(ref_mol, tgt_mol, atom_map)` - Align target fragment to reference (product) using GenerateDepictionMatching2DStructure.
- **function**, line 140: `avg_bond_length(atoms_data, mol)` - Average bond length computed from CDXML atom coordinates.
- **function**, line 181: `find_mcs(ref_mol, target_mol, timeout = 30)` - Find MCS. Returns (mcs_result, atom_map [(ref_idx, tgt_idx)]).
- **function**, line 74: `fragment_to_mol(frag_elem)` - Convert a CDXML <fragment> to an RDKit Mol (no conformer set).
- **function**, line 44: `parse_cdxml(path)` - Parse CDXML file. Returns (tree, fragments_dict, reaction_steps).
- **function**, line 154: `rdkit_bond_length()` - RDKit's default 2D depiction bond length (cached).
- **function**, line 297: `save_svg(mol, highlight_atoms, label, out_dir, stem)` - Save a single SVG with highlighted atoms.
- **function**, line 167: `set_cdxml_coords(mol, atoms_data, scale = 1.0)` - Set conformer from CDXML coordinates (y-flipped, optionally scaled).
- **function**, line 257: `write_aligned_coords(frag_elem, mol, atoms_data, scale, original_center)` - Convert aligned RDKit coords back to CDXML space and write to XML.

## `deterministic_pipeline.legacy.scheme_polisher`

- **function**, line 393: `polish_scheme(cdxml_path: str, output_path: str, verbose: bool = False, merge_conditions: bool = False, skip_alignment: bool = False, use_rxnmapper: bool = False) -> Dict` - Polish a CDXML reaction scheme in-place.

## `deterministic_pipeline.legacy.scheme_polisher_v2`

- **function**, line 198: `apply_acs_settings(root: ET.Element)` - Apply ACS Document 1996 settings to the root CDXML element.
- **function**, line 242: `fix_narrow_text(root: ET.Element, verbose: bool = False) -> int` - Fix degenerate narrow text labels from Findmolecule ELN exports.
- **function**, line 149: `normalize_bond_lengths(root: ET.Element, target: float = TARGET_BOND_LENGTH, verbose: bool = False) -> int` - Normalize bond lengths in every fragment to the target length.
- **function**, line 204: `normalize_fonts(root: ET.Element, verbose: bool = False) -> int` - Set all caption text to Arial 10pt Bold (face=96).
- **function**, line 305: `resolve_orphan_reagent_text(root: ET.Element, verbose: bool = False) -> int` - Resolve orphan text labels to their reagent DB display names.
- **function**, line 815: `run_pipeline(input_path: str, output_path: str, merge_conditions: bool = True, approach: str = 'chemdraw_mimic', chemscript_cleanup: bool = True, align_mode: str = 'rdkit', eln_csv: Optional[str] = None, ref_cdxml: Optional[str] = None, verbose: bool = False) -> str` - Run the full COM-free polishing pipeline.

## `image.components`

- **function**, line 45: `main_component(entry: Dict, smiles: str) -> str` - The component of *smiles* to draw for *entry*; records what was left out on the entry.
- **function**, line 26: `split_components(smiles: str) -> Dict` - ``{"smiles", "main", "dropped_components", "warning"}`` for a recognised SMILES.

## `image.cv_io`

- **function**, line 15: `read_image(path: str, flags: Any = None) -> Any` - The image at ``path``, or None when it is no image, as ``cv2.imread`` returns it.
- **function**, line 29: `write_image(path: str, image: Any) -> None` - Write ``image`` to ``path``, making its folder. ValueError when it cannot be encoded or written.

## `image.install_decimer_models`

- **function**, line 40: `download(url: str, destination: Path, proxy: str | None) -> None` - No public docstring in the audited version.
- **function**, line 50: `file_hash(path: Path, algorithm: str) -> str` - No public docstring in the audited version.
- **function**, line 121: `install_model(model: dict[str, str], target: Path, *, proxy: str | None, downloader = download) -> dict[str, str]` - No public docstring in the audited version.
- **function**, line 58: `md5(path: Path) -> str` - No public docstring in the audited version.
- **function**, line 66: `safe_extract(archive: Path, destination: Path) -> None` - No public docstring in the audited version.
- **function**, line 79: `select_models(keys: list[str] | None) -> list[dict[str, str]]` - No public docstring in the audited version.
- **function**, line 62: `sha256(path: Path) -> str` - No public docstring in the audited version.

## `image.reaction_from_image`

- **function**, line 670: `build_reaction_scheme(structures: List[Dict], reactant_indices: List[int], product_indices: List[int], conditions_above: List[str], conditions_below: List[str], verbose: bool = False, expanded_above: Optional['ExpandedItems'] = None, expanded_below: Optional['ExpandedItems'] = None) -> str` - Assemble a CDXML reaction scheme from extracted structures + descriptor.
- **function**, line 1046: `build_reaction_scheme_chemscript(structures: List[Dict], cs_fragments: Dict[int, Tuple[str, float, float, float, float]], reactant_indices: List[int], product_indices: List[int], conditions_above: List[str], conditions_below: List[str], verbose: bool = False, expanded_above: Optional['ExpandedItems'] = None, expanded_below: Optional['ExpandedItems'] = None) -> str` - Assemble a CDXML reaction scheme using ChemScript-cleaned fragment XML.
- **function**, line 1266: `reaction_from_image(image_path: str, descriptor: Dict, page: int = 0, segment: bool = True, hand_drawn: bool = False, verbose: bool = False, merge_gap: Optional[int] = None, cleanup: bool = False, expand: bool = False) -> str` - Full pipeline: image + reaction descriptor → CDXML reaction scheme.
- **function**, line 1386: `reaction_from_image_to_json(image_path: str, descriptor: Dict, output_path: Optional[str] = None, page: int = 0, segment: bool = True, hand_drawn: bool = False, verbose: bool = False, merge_gap: Optional[int] = None, use_network: bool = False) -> 'ReactionDescriptor'` - Full pipeline: image + reaction descriptor → ReactionDescriptor JSON.
- **function**, line 90: `resolve_abbreviation(text: str) -> str` - Look up text in the reagent database.

## `image.structure_from_image`

- **function**, line 612: `enrich_with_mass_data(results: List[Dict]) -> None` - Add formula, mw, exact_mass, and adducts to each extracted structure.
- **function**, line 1029: `extract_structures_from_image(image_path: str, page: int = 0, segment: bool = True, hand_drawn: bool = False, verbose: bool = False, merge_gap: Optional[int] = None, detect_labels: bool = True) -> Dict` - Extract all chemical structures from an image using DECIMER.
- **function**, line 268: `load_image(path: str, page: int = 0) -> 'np.ndarray'` - Load an image from a PNG/JPG file or from a specific page of a PDF.
- **function**, line 566: `normalize_for_cdxml(atoms: List[Dict], bonds: List[Dict], center_x: float = 200.0, center_y: float = 300.0, unit: Optional[float] = None) -> Tuple[List[Dict], List[Dict]]` - Scale + flip-y + centre coordinates for CDXML output (ACS 1996, 14.40 pt bonds). RDKit coords are Angstroms, y-up. CDXML is points, y-down. ``unit`` is the length of a normal bond in the given coordinates (default: their average bond).
- **function**, line 1222: `results_to_cdxml(results: List[Dict]) -> str` - Convert extracted structures to a CDXML document (multiple molecules on one page).
- **function**, line 1338: `results_to_cdxml_chemscript(results: List[Dict], verbose: bool = False) -> str` - Convert extracted structures to CDXML using ChemScript for cleanup.
- **function**, line 402: `segment_structures(bgr: 'np.ndarray', merge_gap: Optional[int] = None) -> List[Tuple['np.ndarray', Tuple[int, int, int, int]]]` - Detect chemical structure regions in a BGR image.
- **function**, line 493: `smiles_to_coords(smiles: str, offset_index: int = 0) -> Optional[Dict]` - Convert a SMILES string to 2D atom/bond data using RDKit.

## `perception.compound_search`

- **function**, line 73: `search_compound(smiles: str, experiment_dir: str, similarity_threshold: float = 0.85) -> Dict[str, Any]` - Search for a molecule (by SMILES) across all experiments in a directory.

## `perception.eln_csv_parser`

- **class**, line 66: `ExperimentData` - No public docstring in the audited version.
- **function**, line 107: `extract_procedure_body(full_text: str) -> str` - Extract the procedure portion, cutting off literature references.
- **class**, line 55: `LCMSFileInfo` - No public docstring in the audited version.
- **function**, line 126: `parse_eln_csv(csv_path: str) -> Optional[ExperimentData]` - Parse a Findmolecule ELN CSV export.
- **class**, line 46: `ProductInfo` - No public docstring in the audited version.
- **class**, line 27: `ReagentInfo` - No public docstring in the audited version.
- **class**, line 39: `SolventInfo` - No public docstring in the audited version.
- **function**, line 89: `strip_html(html_str: str) -> str` - Strip HTML tags and convert to plain text.

## `perception.rdf_parser`

- **class**, line 29: `Atom` - A single atom from a V3000 MOL block.
- **class**, line 40: `Bond` - A single bond from a V3000 MOL block.
- **class**, line 57: `Molecule` - A molecule parsed from a $MOL block.
- **function**, line 207: `parse_rdf(filepath: str) -> List[Reaction]` - Parse a SciFinder .rdf file and return a list of Reaction objects.
- **function**, line 117: `parse_v3000_mol(lines: List[str]) -> tuple` - Parse a V3000 MOL block into atoms, bonds, and stereo collections.
- **class**, line 102: `Reaction` - A complete parsed reaction record from an RDF file.
- **function**, line 504: `reaction_to_dict(rxn: Reaction) -> Dict[str, Any]` - Convert a Reaction dataclass to a clean dictionary for JSON output.
- **class**, line 88: `ReactionVariation` - One experimental variation of a reaction (SciFinder VAR block).
- **class**, line 69: `ReagentEntry` - A reagent, catalyst, or solvent identified by CAS in $DTYPE/$DATUM.
- **class**, line 80: `Reference` - A literature reference from the reaction record.
- **function**, line 475: `resolve_cas_numbers(reaction: Reaction) -> None` - Resolve all CAS numbers in the reaction using cas_resolver. Populates name, MW, formula, SMILES for reagents/catalysts/solvents.
- **class**, line 50: `StereoCollection` - Stereo collection from V3000 (ABS, REL, RAC).

## `perception.reactant_heuristic`

- **function**, line 1001: `classify_from_cdxml(cdxml_path: str, mcs_threshold: float = 0.3, use_rxnmapper: bool = False, use_network: bool = False) -> Dict[str, Any]` - Parse a CDXML reaction file and classify all reagents.
- **function**, line 1125: `classify_from_smiles(reagent_smiles: List[str], product_smiles: str, reagent_names: Optional[List[str]] = None, mcs_threshold: float = 0.3, use_rxnmapper: bool = True) -> Dict[str, Any]` - Classify reagents given as SMILES strings.
- **function**, line 966: `classify_reagents(reagents: List[ReagentInfo], product_smiles: Union[str, List[str]], mcs_threshold: float = 0.3, use_rxnmapper: bool = True) -> List[ReagentInfo]` - Classify each reagent using a two-tier strategy.
- **function**, line 471: `mcs_ratio(reagent_smiles: str, product_smiles: str) -> Optional[float]` - Compute MCS heavy-atom ratio: MCS_atoms / reagent_heavy_atoms.
- **class**, line 37: `ReagentInfo` - Information about a single reagent being classified.
- **function**, line 399: `role_lookup(smiles: Optional[str], name: Optional[str]) -> Optional[Tuple[str, str]]` - Tier 1 classification.  Returns (role, method) or None.

## `perception.reaction_parser`

- **function**, line 460: `extract_conditions_from_text(text: str) -> List[str]` - Extract condition tokens (temperature, time, atmosphere) from text.
- **class**, line 686: `MultiStepSchemeError` - The file holds more than the one reaction this parser describes.
- **function**, line 1797: `parse_reaction(cdxml: Optional[str] = None, cdx: Optional[str] = None, csv: Optional[str] = None, rxn: Optional[str] = None, input_dir: Optional[str] = None, experiment: Optional[str] = None, use_rxnmapper: bool = False, use_rxn_insight: bool = True, use_network: bool = False, verbose: bool = False) -> ReactionDescriptor` - Parse reaction from ELN files and return a ReactionDescriptor.
- **function**, line 290: `reaction_summary(json_path: str, species_fields: Optional[List[str]] = None, top_fields: Optional[List[str]] = None, eln_fields: Optional[List[str]] = None) -> dict` - Load a reaction JSON and return a slim summary for LLM context.
- **class**, line 114: `ReactionDescriptor` - Complete parsed reaction description.
- **method**, line 148: `ReactionDescriptor.from_dict(d: dict) -> 'ReactionDescriptor'` - No public docstring in the audited version.
- **method**, line 176: `ReactionDescriptor.from_json(path: str) -> 'ReactionDescriptor'` - No public docstring in the audited version.
- **method**, line 187: `ReactionDescriptor.get_dp() -> Optional[SpeciesDescriptor]` - Return the desired product species, or None.
- **method**, line 194: `ReactionDescriptor.get_expected_species() -> List[dict]` - Return ExpectedSpecies-compatible dicts for LCMS matching.
- **method**, line 180: `ReactionDescriptor.get_sm() -> Optional[SpeciesDescriptor]` - Return the starting material species, or None.
- **method**, line 233: `ReactionDescriptor.summary(species_fields: Optional[List[str]] = None, top_fields: Optional[List[str]] = None, eln_fields: Optional[List[str]] = None) -> dict` - Return a slim summary dict for LLM context.
- **method**, line 130: `ReactionDescriptor.to_dict() -> dict` - No public docstring in the audited version.
- **method**, line 170: `ReactionDescriptor.to_json(path: str, pretty: bool = True) -> None` - No public docstring in the audited version.
- **function**, line 377: `reagent_and_amount(text: str) -> Tuple[str, Optional[str]]` - The reagent without its amounts and qualifiers, and its amount and strength as written.
- **class**, line 57: `SpeciesDescriptor` - A single chemical species in the reaction.
- **method**, line 107: `SpeciesDescriptor.to_dict() -> dict` - No public docstring in the audited version.
- **function**, line 410: `split_condition_text(text: str) -> List[str]` - Split a merged condition text block into individual chemical tokens.
- **function**, line 405: `strip_loading(text: str) -> str` - The reagent without its amount or qualifier: "Pd(OAc)2 (5 mol %)" and "HCl (aq.)" as Pd(OAc)2 and HCl.

## `perception.scheme_reader`

- **function**, line 286: `leave_out_long_texts(page: ET.Element) -> List[str]` - Empty every text of ``page`` with a line that is too long for a name or a condition; a warning for each.
- **function**, line 2541: `read_scheme(cdxml_path: str, use_network: bool = False, use_chemscript: bool = False, verbose: bool = False, segment: bool = False, _scheme_filter: Optional[Set[str]] = None) -> SchemeDescription` - Read a CDXML reaction scheme and return a structured description.
- **class**, line 116: `SchemeDescription` - Complete structured description of a reaction scheme.
- **method**, line 180: `SchemeDescription.from_dict(d: dict) -> 'SchemeDescription'` - No public docstring in the audited version.
- **method**, line 175: `SchemeDescription.from_json(path: str) -> 'SchemeDescription'` - No public docstring in the audited version.
- **method**, line 141: `SchemeDescription.to_dict() -> dict` - No public docstring in the audited version.
- **method**, line 169: `SchemeDescription.to_json(path: str, pretty: bool = True) -> None` - No public docstring in the audited version.
- **method**, line 213: `SchemeDescription.to_scheme_descriptor() -> 'SchemeDescriptor'` - Convert to a DSL SchemeDescriptor for round-trip rendering.
- **class**, line 101: `ScopeEntry` - One entry in a substrate scope table.
- **method**, line 111: `ScopeEntry.to_dict() -> dict` - No public docstring in the audited version.
- **class**, line 56: `SpeciesRecord` - One chemical entity identified in the scheme.
- **method**, line 75: `SpeciesRecord.to_dict() -> dict` - No public docstring in the audited version.
- **class**, line 81: `StepRecord` - One reaction step extracted from the scheme.
- **method**, line 94: `StepRecord.to_dict() -> dict` - No public docstring in the audited version.

## `perception.scheme_segmenter`

- **function**, line 506: `classify_scheme_complexity(cdxml_path: str) -> str` - Classify a CDXML file's complexity for mode selection.
- **class**, line 41: `SchemeSegment` - One independent sub-scheme identified within a CDXML file.
- **method**, line 51: `SchemeSegment.to_dict() -> dict` - No public docstring in the audited version.
- **function**, line 291: `segment_scheme(cdxml_path: str, verbose: bool = False) -> SegmentationResult` - Detect independent sub-schemes within a CDXML file.
- **class**, line 58: `SegmentationResult` - Result of segmenting a CDXML file.
- **property**, line 71: `SegmentationResult.num_segments` - No public docstring in the audited version.
- **method**, line 74: `SegmentationResult.to_dict() -> dict` - No public docstring in the audited version.

## `perception.spatial_assignment`

- **class**, line 48: `ArrowVector` - Fully characterised arrow with direction, type, and spatial metadata.
- **function**, line 977: `assign_elements(arrows: List[ArrowVector], page: ET.Element, layout: Optional[LayoutPattern] = None) -> Tuple[List[RawStep], List[AssignmentResult]]` - Assign all fragments and texts on the page to arrows.
- **class**, line 89: `AssignmentResult` - Single element-to-arrow assignment with confidence.
- **function**, line 194: `build_arrow_vector(arrow: ET.Element) -> ArrowVector` - Build an :class:`ArrowVector` from a CDXML ``<arrow>`` or ``<graphic>`` element.
- **function**, line 226: `build_arrow_vectors(page: ET.Element) -> List[ArrowVector]` - Find all arrows on the page and build ArrowVector objects.
- **function**, line 471: `classify_layout(arrows: List[ArrowVector]) -> LayoutPattern` - Classify the scheme layout pattern from arrow geometry.
- **function**, line 349: `cluster_arrows_into_rows(arrows: List[ArrowVector], gap_threshold: Optional[float] = None) -> List[List[ArrowVector]]` - Cluster arrows into horizontal rows by y-coordinate.
- **function**, line 274: `collect_fragments(page: ET.Element) -> List[FragmentInfo]` - Collect all fragments on the page with spatial metadata.
- **function**, line 294: `collect_texts(page: ET.Element) -> List[TextInfo]` - Collect all free text elements on the page with positions.
- **class**, line 72: `FragmentInfo` - Spatial metadata for a CDXML fragment.
- **class**, line 62: `LayoutPattern` - No public docstring in the audited version.
- **function**, line 167: `point_to_segment_distance(point: Tuple[float, float], seg_start: Tuple[float, float], seg_end: Tuple[float, float]) -> float` - Shortest distance from *point* to the line segment [seg_start, seg_end].
- **function**, line 123: `project_onto_arrow(point: Tuple[float, float], tail: Tuple[float, float], head: Tuple[float, float]) -> Tuple[float, float]` - Project *point* into the arrow-relative coordinate system.
- **class**, line 99: `RawStep` - One reaction step derived from spatial assignment.
- **class**, line 81: `TextInfo` - Spatial metadata for a CDXML text element.
