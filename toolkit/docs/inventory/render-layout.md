# Render Layout Public Symbols

> Generated from cdxml-toolkit 0.8.0. Curated guidance: [scheme-drawing.md](../../../skill/chemdraw/references/scheme-drawing.md).

## `cdxml_builder`

- **function**, line 798: `build_molecule_cdxml(atoms: Any, bonds: Optional[List[Dict]] = None, start_id: int = 1000) -> str` - Build a CDXML document containing a single molecule fragment.
- **function**, line 836: `build_reaction_cdxml(reactants: List[Dict], products: List[Dict], conditions: Optional[Dict] = None, arrow_y: Optional[float] = None, arrow_tail_x: Optional[float] = None, arrow_head_x: Optional[float] = None, start_id: int = 1000) -> str` - Build a CDXML reaction scheme document.
- **function**, line 609: `drawn_radical(atom: Dict) -> Tuple[Optional[str], int]` - ``(CDXML Radical value or None, unpaired electrons)`` of an atom dict.
- **function**, line 110: `element_number(symbol: str) -> int` - Atomic number for *symbol*; 0 only when the symbol is not an element.
- **function**, line 621: `mol_to_atom_bond_dicts(mol_or_smiles: Any, offset_index: int = 0, normalize: bool = True, center_x: float = 200.0, center_y: float = 300.0) -> Tuple[List[Dict], List[Dict]]` - Convert an RDKit Mol or SMILES string into (atoms, bonds) dicts preserving dative/coordination bonds (Order="dative"), radicals (see ``radical_state``), axial chirality and tetrahedral stereochemistry.  A bond marked wavy in the source (CXSMILES ``|w:atom.bond|``) stays wavy, and a double bond of unspecified geometry is flagged ``open_geometry``.
- **function**, line 792: `mol_to_cdxml(mol_or_smiles: Any, start_id: int = 1000) -> str` - Build a complete CDXML document directly from an RDKit Mol or SMILES string.
- **function**, line 555: `ring_double_bond_side(mol: 'Chem.Mol', bond: 'Chem.Bond') -> Optional[str]` - For a double bond that is part of a ring, determine whether the second bond line should be drawn to the Right or Left (relative to bond direction begin→end).  Returns None for non-ring double bonds.

## `cdxml_utils`

- **function**, line 906: `arc_points(arc: Tuple[float, float, float, float], tail: Tuple[float, float], count: int = 24) -> List[Tuple[float, float]]` - Points along a clockwise arc (centre x, centre y, radius, degrees) from its tail.
- **function**, line 915: `arrow_endpoints(arrow: ET.Element) -> Tuple[float, float, float, float]` - Return ``(tail_x, tail_y, head_x, head_y)`` from an arrow element.
- **function**, line 883: `arrow_style(arrow: ET.Element) -> str` - What an ``<arrow>`` (or an old ``<graphic>`` arrow) says, in the words the renderer accepts: ``solid``, ``dashed``, ``failed``, ``reversible``, ``resonance`` or ``retrosynthetic``.  The inverse of the renderer's ``_build_arrow``.
- **function**, line 72: `atom_label(symbol, hydrogens = 0, isotope = 0, charge = 0, vectors = ())` - ``(runs, display)`` of an element label for the bonds ``vectors`` (dx, dy, y down).
- **function**, line 53: `atom_label_runs(symbol: str, hydrogens: int = 0, isotope: int = 0, charge: int = 0) -> str` - Store the attachment element first. ChemDraw positions H from the incident bonds.
- **function**, line 849: `build_id_map(parent: ET.Element) -> Dict[str, ET.Element]` - Build ``{id_string: element}`` map for all descendants with an ``id`` attribute.
- **function**, line 613: `crossing_issues(fragment: ET.Element, fragment_id: Optional[str] = None, disks = ()) -> list` - What makes the skeleton of one structure read as another (see :mod:`.depiction_geometry`).
- **function**, line 686: `drawn_fragment_bbox(frag: ET.Element) -> Optional[Tuple[float, float, float, float]]` - Box around what a <fragment> draws: its atoms and their labels.
- **function**, line 714: `electron_dots(frag: ET.Element) -> list` - Corners of the electron symbols drawn inside a <fragment>.
- **function**, line 89: `electron_marks(x, y, vectors, state, count = 1, symbol = 'C', hydrogens = 0, charge = 0, labelled = True)` - Centres of the dots that show an atom's unshared electrons: ``[(symbol type, dot, dot or None)]``.
- **function**, line 129: `electron_symbols(node_id, marks, next_id)` - The ``<graphic>`` elements of :func:`electron_marks`, tied to atom ``node_id``.
- **function**, line 474: `eta_attachment(node_id: Any, bond_id: Any, ligand_atoms: Any, metal_id: Any, order: Optional[str] = None, display: Optional[str] = None) -> Tuple[ET.Element, ET.Element]` - The multi-attachment node and the bond of an eta-n ligand; ``ligand_atoms`` holds (atom id, x, y).
- **function**, line 169: `fragment_bbox(frag: ET.Element) -> Optional[Tuple[float, float, float, float]]` - Atom-only bounding box for a <fragment> element.
- **function**, line 775: `fragment_bbox_with_label_extension(frag: ET.Element) -> Optional[Tuple[float, float, float, float]]` - Atom-only bounding box with hanging-label extension.
- **function**, line 732: `fragment_bottom_has_hanging_label(frag: ET.Element) -> bool` - True if the bottommost atom has a label that hangs below it.
- **function**, line 721: `fragment_centroid(frag: ET.Element) -> Optional[Tuple[float, float]]` - Center point of :func:`fragment_bbox`.
- **function**, line 942: `get_text_content(t_elem: ET.Element) -> str` - Extract concatenated text from all <s> children of a <t> element.
- **function**, line 284: `hydrogen_side(symbol, hydrogens, bonds) -> str` - Where ChemDraw draws an "Auto" label's hydrogens: right, left, above or below.
- **function**, line 267: `hydrogens_lead(symbol, hydrogens) -> bool` - Whether ChemDraw writes a lone atom's hydrogens first (H2O, HCl, not OH or NH3).
- **function**, line 27: `incident_vectors(atoms, bonds)` - Vectors from each atom to the neighbours bonded to it, in drawing coordinates.
- **function**, line 323: `label_boxes(frag: ET.Element, glyph: bool = False) -> list` - ``(atom, box)`` for every atom label of a <fragment>, as drawn.
- **function**, line 493: `label_issues(fragment: ET.Element, fragment_id: Optional[str] = None) -> list` - Atom labels of one structure that run into each other or into its bonds.
- **function**, line 224: `label_letter_width(letter: str) -> float` - Advance of one full-size letter of an atom or group label.
- **function**, line 229: `label_text_width(text: str) -> float` - Width of a formula label such as CO2Me, its counts written as subscripts.
- **function**, line 239: `line_pitch(faces, size: float = 10.0) -> float` - Distance between the lines of one text block, as ChemDraw sets it for LineHeight="auto".
- **function**, line 39: `literal_label_display(vectors)` - Anchor a fixed-order label by its end, or its middle for a vertical or bridging bond.
- **function**, line 446: `pad_box(box, by: float)` - No public docstring in the audited version.
- **function**, line 868: `page_objects(parent: ET.Element) -> Iterator[ET.Element]` - The objects drawn on a page in document order, taken out of their ``<group>`` elements.  Grouping (Object > Group) is an editing convenience; nested ``<fragment>`` elements stay inside their molecule.
- **function**, line 951: `parse_cdxml(path: str) -> ET.ElementTree` - Parse a CDXML file, returning an :class:`~xml.etree.ElementTree.ElementTree`.
- **function**, line 234: `plain_line_width(line: str, size: float) -> float` - Approximate the advance of a single line in points.
- **function**, line 800: `recompute_text_bbox(t_elem: ET.Element) -> None` - Recompute and set BoundingBox on a ``<t>`` element.
- **function**, line 450: `segment_hits_box(a, b, box) -> bool` - Whether the segment a-b passes through ``box``.
- **function**, line 249: `text_line_widths(t: ET.Element, size: float = 10.0) -> list` - Drawn width of each line of a <t>; ``size`` is for runs that give none.
- **function**, line 143: `unmarked_radicals(root: ET.Element) -> list` - Atoms stored as radicals with no dot beside them: a reader takes them for closed-shell atoms.
- **function**, line 956: `write_cdxml(tree: ET.ElementTree, path: str) -> None` - Write *tree* to *path*, re-inserting the DOCTYPE declaration.

## `coord_normalizer`

- **function**, line 304: `infer_hydrogens(atoms: List[Dict], bonds: List[Dict]) -> List[Dict]` - For any atom that has no explicit num_hydrogens set, calculate it from the default valence minus the sum of bond orders from bonds.
- **function**, line 142: `normalize_coords(atoms: List[Dict], bonds: List[Dict], center_x: float = 200.0, center_y: float = 300.0, flip_y: bool = True, target_bond_length: float = ACS_BOND_LENGTH_PT, strip_hydrogens: bool = True) -> Tuple[List[Dict], List[Dict]]` - Normalize atom coordinates and return (atoms, bonds) ready for cdxml_builder.
- **function**, line 204: `normalize_molecule(molecule: Dict, center_x: float = 200.0, center_y: float = 300.0, flip_y: bool = True, target_bond_length: float = ACS_BOND_LENGTH_PT, strip_hydrogens: bool = True) -> Dict` - Convenience wrapper: take a molecule dict {"atoms": [...], "bonds": [...]} and return a new dict with normalised coordinates.
- **function**, line 233: `normalize_reaction(reactants: List[Dict], products: List[Dict], reactant_y: float = 300.0, product_y: float = 300.0, reactant_start_x: float = 50.0, product_start_x: float = 350.0, molecule_gap: float = 80.0, flip_y: bool = True, target_bond_length: float = ACS_BOND_LENGTH_PT, strip_hydrogens: bool = True) -> Tuple[List[Dict], List[Dict]]` - Normalize a set of reactant and product molecules for a reaction scheme.
- **function**, line 101: `strip_explicit_hydrogens(atoms: List[Dict], bonds: List[Dict]) -> Tuple[List[Dict], List[Dict]]` - Remove explicit hydrogen atoms from the atom/bond lists.

## `layout.alignment`

- **function**, line 874: `align_product_to_reference(root: ET.Element, ref_cdxml_path: str, verbose: bool = False, timeout: int = 30) -> bool` - Align the product fragment to the best-matching structure in a reference CDXML file.
- **function**, line 120: `compute_rigid_rotation_2d(old_pts: List[Tuple[float, float]], new_pts: List[Tuple[float, float]]) -> Tuple[float, float]` - Compute the optimal 2D rotation from matched point pairs (Kabsch).
- **function**, line 60: `filtered_atom_nodes(frag: ET.Element) -> List[ET.Element]` - Return only real atom <n> nodes from a fragment, filtering out ExternalConnectionPoint, Fragment, and Unspecified pseudo-nodes.
- **function**, line 72: `fragment_centroid(frag: ET.Element) -> Tuple[float, float]` - Compute centroid from direct-child node positions.
- **function**, line 87: `get_visible_carbon_positions(frag: ET.Element) -> List[Tuple[float, float]]` - Extract positions of visible carbon atoms for Kabsch alignment.
- **function**, line 331: `kabsch_align_fragment_to_product(reagent_frag: ET.Element, product_frag: ET.Element, cs_bridge, verbose: bool = False) -> bool` - Align a reagent fragment's orientation to match its substructure in the product using rigid-body Kabsch rotation.
- **function**, line 594: `kabsch_align_to_product(root: ET.Element, cs_bridge = None, verbose: bool = False, frag_ids: Optional[Set[str]] = None) -> List[str]` - Align fragments to product orientation using Kabsch rigid rotation.
- **function**, line 277: `make_abbrev_dummy_copy(frag: ET.Element) -> ET.Element` - Create a deep copy of a fragment with abbreviation nodes replaced by dummy atoms (Iodine, Element=53).
- **function**, line 151: `match_and_compute_rotation(src_positions: List[Tuple[float, float]], tgt_positions: List[Tuple[float, float]]) -> Tuple[float, float, float]` - Match atoms by normalized nearest-neighbor and compute Kabsch rotation.
- **function**, line 1038: `rdkit_align_to_product(root: ET.Element, verbose: bool = False, timeout: int = 30) -> int` - Align all non-product fragments to the product's orientation.
- **function**, line 211: `rotate_fragment_in_place(frag: ET.Element, cos_a: float, sin_a: float, cx: float, cy: float) -> None` - Rotate all coordinates in a fragment around (cx, cy).
- **function**, line 1164: `rxnmapper_align_to_product(root: ET.Element, verbose: bool = False, timeout: int = 120) -> int` - Align non-product fragments using RXNMapper atom maps.
- **function**, line 44: `sp_fragment_to_cdxml(frag: ET.Element) -> str` - Wrap a single <fragment> element in a minimal CDXML document.
- **function**, line 306: `translate_subtree(elem: ET.Element, dx: float, dy: float) -> None` - Recursively shift all p and BoundingBox attributes by (dx, dy).

## `layout.label_anchors`

- **function**, line 6: `preserve_label_anchors(source, output)` - No public docstring in the audited version.

## `layout.reaction_cleanup`

- **function**, line 432: `approach_arrow_driven(page, step, id_map, arrow, verbose = False)` - Arrow-centric layout: - Arrow stays at a fixed reasonable length (70pt ≈ ~1 inch) - Reactants right-aligned to arrow tail with gap - Products left-aligned to arrow head with gap - Vertical centering on arrow midpoint
- **function**, line 368: `approach_bbox_center(page, step, id_map, arrow, verbose = False)` - Simple centroid-based layout: - All molecules vertically centered on arrow y - Uniform horizontal gaps between reactants, arrow, products - Above/below text centered over arrow
- **function**, line 670: `approach_chemdraw_mimic(page, step, id_map, arrow, verbose = False)` - Emulates ChemDraw's Clean Up Reaction behaviour: - Arrow length ≈ 1.5× bond length (BondLength from doc) - Molecules placed so nearest atom is ~1 bond length from arrow tip - Above-arrow objects stacked: structures first, then text - Below-arrow objects similarly stacked - Everything vertically centered on a common y-line - Separate above-arrow fragments from above-arrow text labels
- **function**, line 559: `approach_compact(page, step, id_map, arrow, verbose = False)` - Compact layout for space-constrained output: - Minimal gaps (5pt) - Short arrow (45pt) - Tight vertical stacking
- **function**, line 613: `approach_golden_ratio(page, step, id_map, arrow, verbose = False)` - Golden ratio aesthetics: - Arrow length = φ × average molecule width - Gaps = average molecule width / φ - Pleasing visual proportions
- **function**, line 488: `approach_proportional(page, step, id_map, arrow, verbose = False)` - Proportional spacing: - Arrow length = 0.6× the average molecule width - Gaps scale with molecule size - Looks balanced for both small and large molecules
- **function**, line 1056: `run_cleanup(input_path: str, output_path: str, approach: str = 'chemdraw_mimic', verbose: bool = False) -> dict` - Run one cleanup approach on a CDXML file.

## `layout.scheme_merger`

- **function**, line 1061: `adjacent_place(trees: List[ET.ElementTree], *, log = None) -> ET.ElementTree` - Place multiple independent schemes side by side on one page.
- **function**, line 833: `auto_detect(schemes: List[ParsedScheme], log = None) -> MergePlan` - Analyze N schemes and determine merge strategy.
- **function**, line 778: `classify_pair(ps_a: ParsedScheme, ps_b: ParsedScheme) -> str` - Classify the relationship between two parsed schemes.
- **class**, line 71: `EquivInfo` - Equiv value for one reagent in one scheme.
- **function**, line 955: `execute_merge_plan(schemes: List[ParsedScheme], plan: MergePlan, *, equiv_mode: str = 'default', ref_cdxml: str = None, allow_adjacent: bool = True, log = None) -> ET.ElementTree` - Execute a merge plan: parallel within groups, sequential between.
- **class**, line 801: `MergePlan` - Result of auto-detection: how to merge N schemes.
- **method**, line 810: `MergePlan.describe() -> str` - Human-readable summary of the merge plan.
- **function**, line 1152: `parallel_merge(schemes: List[ParsedScheme], *, equiv_mode: str = 'default', strict: bool = True, log = None) -> ET.ElementTree` - Merge schemes for the same reaction into one with stacked run arrows.
- **function**, line 224: `parse_scheme(path: str, log = None) -> ParsedScheme` - Parse an ELN-enriched CDXML scheme file.
- **class**, line 78: `ParsedScheme` - A parsed ELN-enriched CDXML scheme with all metadata extracted.
- **method**, line 131: `ParsedScheme.get_product_smiles_set() -> set` - Set of canonical SMILES for product fragments.
- **method**, line 122: `ParsedScheme.get_reactant_smiles_set() -> set` - Set of canonical SMILES for reactant fragments.
- **class**, line 63: `RunArrowData` - Data extracted from one run arrow (mass/yield for one run).
- **function**, line 1453: `sequential_merge(schemes: List[ParsedScheme], *, ref_cdxml: str = None, log = None) -> ET.ElementTree` - Merge schemes where step N product = step N+1 starting material.

## `render.atom_maps`

- **function**, line 6: `expected_input_maps(smiles_by_id, step_sides)` - Count the labelled atoms expected on each side, including explicit hydrogen.
- **function**, line 63: `preserve_input_maps(cdxml, expected, *, root = None)` - Write native ID pairs after checking the input labels against the final nodes.

## `render.chain_layout`

- **function**, line 14: `chain_coordinates(mol: Any, start: int, end: int) -> None` - Lay ``mol`` out with the path from atom ``start`` to ``end`` horizontal, substituents hanging off it.

## `render.compact_parser`

- **function**, line 370: `parse_compact(text: str) -> SchemeDescriptor` - Parse compact syntax text into a :class:`SchemeDescriptor`.
- **function**, line 672: `parse_compact_file(path: str) -> SchemeDescriptor` - Read a file and parse it as compact syntax.
- **class**, line 38: `ParseError` - Syntax or semantic error with optional line number.

## `render.coordination_layout`

- **function**, line 295: `check_geometry(mol: Any, geometry: str) -> None` - Raise ValueError, saying what fits, when ``geometry`` cannot be drawn for the complex.
- **function**, line 332: `coordination_coordinates(mol: Any, metal: int, geometry: Optional[str] = None, stretch: float = 1.0, reach_out: float = 1.0, rigid: bool = False) -> None` - Give ``mol`` 2D coordinates with ``metal`` in the middle, its bonds ``stretch`` times their usual length.
- **function**, line 272: `coordination_metal(mol: Any, geometry: Optional[str] = None) -> Optional[int]` - The metal this layout is for: the one ``geometry`` is about, or one with chelates RDKit tangles.
- **function**, line 138: `drawn_isomers(mol: Any, stated: bool = False) -> List[Tuple[int, Optional[str]]]` - (metal, isomer) as drawn, for the metals whose isomer is an open question, or for all with ``stated``.
- **function**, line 68: `isomer(special: Sequence[int], order: Sequence[int]) -> Optional[str]` - cis, trans, fac or mer for donors listed going round the metal; None when these words do not apply.
- **function**, line 98: `open_question(mol: Any, metal: int) -> bool` - Whether the complex has geometric isomers that its connectivity does not decide.
- **function**, line 283: `other_layouts(mol: Any, metal: int, geometry: Optional[str] = None) -> List[Tuple[str, Callable[[Any], None]]]` - More layouts to choose from when the first one is not clear, each a function that gives coordinates.
- **function**, line 305: `read_geometry_tag(smiles: str) -> Tuple[str, Optional[str]]` - ``smiles`` without its square-planar tag, and the isomer the tag states.

## `render.cycle_layout`

- **function**, line 344: `layout_catalytic_cycle(scheme: Any, ids: Any, source_data: Optional[Dict[str, Dict]] = None, reference_mol: Optional[Any] = None) -> Tuple[str, float]` - Page XML of a catalytic cycle and the y coordinate of its lowest content.

## `render.declash`

- **class**, line 33: `Candidate` - Another layout of the molecule and the penalty of its skeleton.
- **function**, line 157: `choose(mol, draw: Callable[[object], Optional[str]], penalty: Callable[[object], float], more: Callable[[bool], list[Candidate]], tolerance: float) -> Optional[str]` - Replace ``mol``'s 2D conformer in place by the best candidate.

## `render.depiction`

- **function**, line 86: `compute_coords(mol: Any, straighten: bool = False) -> None` - RDKit's layout with ring templates; ``straighten`` as in ``LayoutRules``.
- **function**, line 76: `conventional(mol: Any) -> None` - Turn a skeleton of ``CONVENTIONAL`` the usual way round; leave any other molecule as it is.
- **function**, line 197: `display_hydrogens(mol: Any, written: Sequence[int] = (), fusion: bool = True) -> Any` - A copy of a molecule with 2D coordinates that shows the hydrogens a chemist would draw.
- **function**, line 174: `improve(mol: Any, draw: Optional[Callable[[Any], str]] = None, orient: Callable[[Any], None] = conventional, tolerance: float = UNEVEN, extra: Layouts = (), layouts: Optional[Layouts] = None) -> Optional[str]` - Replace the coordinates of ``mol`` when its skeleton is uneven or its labels clash.
- **function**, line 191: `lay_out(mol: Any, draw: Optional[Callable[[Any], str]] = None, straighten: bool = False) -> Optional[str]` - Give ``mol`` its final 2D coordinates; see :func:`improve`.
- **function**, line 52: `orient_like(mol: Any, atoms: Sequence[int], target: Any, step: float = 0.0) -> None` - Turn, and mirror if that fits better, so that ``atoms`` point the way ``target`` does.
- **function**, line 42: `place(mol: Any, xy: Any) -> None` - Give ``mol`` these 2D coordinates and no others.
- **function**, line 38: `positions(mol: Any) -> np.ndarray` - No public docstring in the audited version.

## `render.group_labels`

- **function**, line 55: `collapse_groups(atoms: List[Dict], bonds: List[Dict], groups: Iterable[tuple]) -> None` - Move every group's atoms onto the line its label will cover, beside the attachment atom.
- **function**, line 20: `label_box(head: Point, text: str, rightwards: bool) -> Box` - Box of a label whose attachment letter sits on ``head`` and whose rest reads away from it.
- **function**, line 30: `label_side(name: str, head: Point, outside: Point, bonds: Iterable[Tuple[Point, Point]], atoms: Iterable[Point]) -> Tuple[bool, bool]` - ``(reads rightwards, is not ChemDraw's own choice)`` for a group's label.

## `render.ligand_labels`

- **function**, line 52: `compute_contracted(mol: Any, groups: Iterable[str], compute: Callable[[Any, Any], Any]) -> bool` - Lay ``mol`` out with its ligands reduced to their donor atoms; False when it has none of them.
- **function**, line 30: `lengthen_metal_bonds(mol: Any) -> None` - Move what hangs from the metal outwards: labels at both ends hide most of a normal bond.
- **function**, line 24: `ligand_groups(smiles: str) -> list[str]` - The ligand labels that apply to a structure, in table order.

## `render.parser`

- **function**, line 170: `bare_species_is_structure(text: str) -> bool` - Decide whether a bare species string is a structure (SMILES) or a name.
- **function**, line 57: `parse_yaml(source: Union[str, Path]) -> SchemeDescriptor` - Parse a YAML file or string into a SchemeDescriptor.
- **class**, line 52: `SchemeParseError` - Raised when YAML content is invalid or violates schema rules.

## `render.renderer`

- **function**, line 866: `above_arrow_baseline(arrow_y: float, lines: List[str]) -> float` - First-line baseline of an above-arrow text block whose lines stack upward.
- **function**, line 875: `below_arrow_baseline(arrow_y: float) -> float` - First-line baseline of a below-arrow text block (its top LAYOUT_BELOW_GAP under the shaft).
- **function**, line 2962: `content_bounds(inner_xml: str) -> Optional[Tuple[float, float, float, float]]` - ``(x1, y1, x2, y2)`` over every point and bounding box in *inner_xml*, or None.
- **function**, line 221: `placed_atoms(mol: Any) -> Tuple[List[Dict], List[Dict]]` - Atom/bond dicts in CDXML points for a molecule that has 2D coordinates, its origin kept in place.
- **function**, line 3015: `render(scheme: SchemeDescriptor, yaml_dir: Optional[str] = None, *, _defer_atom_maps = False) -> str` - Render a scheme with per-fragment validation and native reaction atom pairs.
- **function**, line 3055: `render_to_file(scheme: SchemeDescriptor, output_path: str, yaml_dir: Optional[str] = None) -> None` - Render and write to a file.
- **function**, line 3003: `render_with(build) -> str` - Build page content with ``build(ids) -> inner_xml`` and wrap it like a rendered scheme.
- **class**, line 145: `ResolvedFragment` - A structure that has been resolved to atom/bond data + XML.
- **class**, line 160: `ResolvedStep` - A step with all structures resolved and laid out.
- **function**, line 2978: `wrap_page(inner_xml: str, page_id: int) -> str` - A complete ACS-style CDXML document whose page fits *inner_xml* plus PAGE_MARGIN.

## `render.route_graph`

- **function**, line 115: `catalytic_cycle(steps: list[StepDescriptor], min_steps: int = 2) -> CatalyticCycle` - Split the steps into one ring and the branches attached to it; ValueError if they do not fit.
- **class**, line 66: `CatalyticCycle` - The steps on the circle and the steps that hang off it, as indices into the given steps.
- **function**, line 166: `classify_route(steps: list[StepDescriptor]) -> tuple[str, list[int]]` - Return ``(kind, order)``: kind is linear, convergent, divergent or catalytic-cycle.
- **function**, line 204: `convergent_sections(steps: list[StepDescriptor]) -> list[list[StepDescriptor]]` - Rows of a convergent route: each arm first, then the merge row (with any chain after it).
- **function**, line 149: `cycle_order(steps: list[StepDescriptor]) -> list[int]` - The steps around a catalytic cycle, then those attached to it; ValueError if there is no cycle.
- **function**, line 48: `linked_steps(steps: list[StepDescriptor]) -> list[StepDescriptor]` - The steps of a chain with each intermediate marked in both steps that share it.

## `render.sandwich_layout`

- **function**, line 74: `branch_atoms(mol: Any, start: int, stop: int) -> List[int]` - No public docstring in the audited version.
- **function**, line 84: `depict(mol: Any, atoms: Sequence[int]) -> Dict[int, Point]` - RDKit's own depiction of a part of the molecule.
- **function**, line 98: `hang(mol: Any, anchor: int, first: int, direction: float, xy: Dict[int, Point], length: float = BOND) -> None` - Place the branch that starts at ``first``, its bond from ``anchor`` pointing along ``direction``.
- **function**, line 144: `sandwich_coordinates(mol: Any, hapto: Sequence[Tuple[int, Sequence[int]]]) -> None` - Give ``mol`` 2D coordinates; ``hapto`` lists (metal, ring atoms). ValueError if it cannot be drawn so.
- **function**, line 178: `set_coordinates(mol: Any, xy: Dict[int, Point]) -> None` - Store ``xy`` as the molecule's 2D coordinates, separate ions placed beside the complex.

## `render.schema`

- **class**, line 36: `ArrowContent` - Content placed above or below an arrow.
- **class**, line 99: `LayoutRules` - How a reaction layout draws arrows, fresh structures and yields.
- **class**, line 62: `RunArrowEntry` - A single run (one scale) of a reaction step.
- **class**, line 115: `SchemeDescriptor` - Complete scheme description.
- **class**, line 91: `SectionDescriptor` - A section in a stacked-rows layout.
- **class**, line 43: `StepDescriptor` - A single reaction step.
- **property**, line 56: `StepDescriptor.main_product` - The product that takes the yield: the one carried forward, else the first.
- **class**, line 70: `StepRunArrows` - Run arrows for a specific step (may have multiple scales).
- **class**, line 15: `StructureRef` - Reference to a chemical structure — resolved later by the renderer.

## `render.scheme_maker`

- **function**, line 293: `build_scheme(input_path: str, output: Optional[str] = None, approach: str = 'chemdraw_mimic', align_mode: str = 'rdkit', run_arrow: bool = True, verbose: bool = False) -> str` - Build a CDXML reaction scheme from a reaction JSON file.

## `render.scheme_yaml_writer`

- **function**, line 1091: `build_merged_scheme_yaml_dict(json_paths: List[str], layout: str = 'auto', include_run_arrows: bool = True, use_eln_labels: bool = False) -> Dict[str, Any]` - Build a combined YAML dict from multiple reaction JSONs.
- **function**, line 133: `build_scheme_yaml_dict(json_path: str, layout: str = 'auto', include_run_arrows: bool = True, use_eln_labels: bool = False) -> Dict[str, Any]` - Read reaction JSON and return the YAML dict (without writing to disk).
- **class**, line 489: `MergePlan` - How to combine N reaction JSONs into a merged scheme.
- **method**, line 495: `MergePlan.describe() -> str` - No public docstring in the audited version.
- **class**, line 472: `ReactionSummary` - Extracted summary of one reaction JSON for merge classification.
- **function**, line 1358: `write_merged_scheme_yaml(json_paths: List[str], output_path: str, layout: str = 'auto', include_run_arrows: bool = True, use_eln_labels: bool = False) -> str` - Read multiple reaction JSONs, detect relationships, write merged YAML.
- **function**, line 80: `write_scheme_yaml(json_path: str, output_path: str, layout: str = 'auto', include_run_arrows: bool = True, use_eln_labels: bool = False) -> str` - Read reaction JSON, make layout decisions, write YAML file.

## `text_formatting`

- **function**, line 441: `ambiguous_charge_warnings(texts: Iterable[str]) -> list[str]` - One warning for each charge whose digits can be split in more than one way, such as "B12H122-".
- **function**, line 478: `build_formatted_s_xml(text: str, font: str = '3', size: str = '10', color: str = '0', italic_font: str | None = None) -> str` - The CDXML ``<s>`` elements of *text*, one for each run of :func:`styled_runs`.
- **function**, line 436: `drawn_text(text: str) -> str` - The characters :func:`build_formatted_s_xml` writes for *text* (markup removed).
- **function**, line 448: `needs_subscript(text: str) -> bool` - Whether *text* contains digits that are drawn as subscripts, such as atom counts.
- **function**, line 213: `normalize_condition_text(text: str) -> str` - Write temperatures, room temperature and times the way papers do.
- **function**, line 461: `split_italic_prefix(text: str) -> Tuple[str, str]` - Split *text* into ``(italic_prefix, remainder)``; the prefix is "" when it has none.
- **function**, line 423: `styled_runs(text: str) -> list[tuple[str, str]]` - Split *text* into ``(characters, face)`` runs; markup characters are dropped.
- **function**, line 27: `xml_escape(data: str) -> str` - Escape &, < and > as xml.sax.saxutils.escape does, without that module's import cost.
