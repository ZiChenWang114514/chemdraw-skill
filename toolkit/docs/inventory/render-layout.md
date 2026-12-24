# Render Layout Public Symbols

> Generated from cdxml-toolkit 0.8.0. Curated guidance: [scheme-drawing.md](../../../skill/chemdraw/references/scheme-drawing.md).

## `cdxml_builder`

- **function**, line 865: `build_molecule_cdxml(atoms: Any, bonds: Optional[List[Dict]] = None, start_id: int = 1000) -> str` - Build a CDXML document containing a single molecule fragment.
- **function**, line 903: `build_reaction_cdxml(reactants: List[Dict], products: List[Dict], conditions: Optional[Dict] = None, arrow_y: Optional[float] = None, arrow_tail_x: Optional[float] = None, arrow_head_x: Optional[float] = None, start_id: int = 1000) -> str` - Build a CDXML reaction scheme document.
- **function**, line 624: `drawn_radical(atom: Dict) -> Tuple[Optional[str], int]` - ``(CDXML Radical value or None, unpaired electrons)`` of an atom dict.
- **function**, line 112: `element_number(symbol: str) -> int` - Atomic number for *symbol*; 0 only when the symbol is not an element.
- **function**, line 668: `mol_to_atom_bond_dicts(mol_or_smiles: Any, offset_index: int = 0, normalize: bool = True, center_x: float = 200.0, center_y: float = 300.0) -> Tuple[List[Dict], List[Dict]]` - Convert an RDKit Mol or SMILES string into (atoms, bonds) dicts preserving dative/coordination bonds (Order="dative"), radicals (see ``radical_state``), axial chirality and tetrahedral stereochemistry.  A bond marked wavy in the source (CXSMILES ``|w:atom.bond|``) stays wavy, and a double bond of unspecified geometry is flagged ``open_geometry``.
- **function**, line 859: `mol_to_cdxml(mol_or_smiles: Any, start_id: int = 1000) -> str` - Build a complete CDXML document directly from an RDKit Mol or SMILES string.
- **function**, line 562: `ring_double_bond_side(mol: 'Chem.Mol', bond: 'Chem.Bond') -> Optional[str]` - For a double bond that is part of a ring, determine whether the second bond line should be drawn to the Right or Left (relative to bond direction begin→end).  Returns None for non-ring double bonds.

## `cdxml_utils`

- **function**, line 957: `arc_points(arc: Tuple[float, float, float, float], tail: Tuple[float, float], count: int = 24) -> List[Tuple[float, float]]` - Points along a clockwise arc (centre x, centre y, radius, degrees) from its tail.
- **function**, line 966: `arrow_endpoints(arrow: ET.Element) -> Tuple[float, float, float, float]` - Return ``(tail_x, tail_y, head_x, head_y)`` from an arrow element.
- **function**, line 934: `arrow_style(arrow: ET.Element) -> str` - What an ``<arrow>`` (or an old ``<graphic>`` arrow) says, in the words the renderer accepts: ``solid``, ``dashed``, ``failed``, ``reversible``, ``resonance`` or ``retrosynthetic``.  The inverse of the renderer's ``_build_arrow``.
- **function**, line 78: `atom_label(symbol, hydrogens = 0, isotope = 0, charge = 0, vectors = (), tail = '')` - ``(runs, display)`` of an element label for the bonds ``vectors`` (dx, dy, y down).
- **function**, line 53: `atom_label_runs(symbol: str, hydrogens: int = 0, isotope: int = 0, charge: int = 0, tail: str = '') -> str` - Store the attachment element first. ChemDraw positions H from the incident bonds.
- **function**, line 624: `back_to_front(bonds: list) -> list` - The order in which to draw bond dicts: a bond comes after those it is ``in_front_of``.
- **function**, line 900: `build_id_map(parent: ET.Element) -> Dict[str, ET.Element]` - Build ``{id_string: element}`` map for all descendants with an ``id`` attribute.
- **function**, line 664: `crossing_issues(fragment: ET.Element, fragment_id: Optional[str] = None, disks = ()) -> list` - What makes the skeleton of one structure read as another (see :mod:`.depiction_geometry`).
- **function**, line 647: `declare_crossing_bonds(lines: list, bonds: list, written: dict) -> None` - Write ``CrossingBonds`` on both bonds of every crossing; ChemDraw then leaves a gap in the one drawn first.
- **function**, line 737: `drawn_fragment_bbox(frag: ET.Element) -> Optional[Tuple[float, float, float, float]]` - Box around what a <fragment> draws: its atoms and their labels.
- **function**, line 765: `electron_dots(frag: ET.Element) -> list` - Corners of the electron symbols drawn inside a <fragment>.
- **function**, line 96: `electron_marks(x, y, vectors, state, count = 1, symbol = 'C', hydrogens = 0, charge = 0, labelled = True)` - Centres of the dots that show an atom's unshared electrons: ``[(symbol type, dot, dot or None)]``.
- **function**, line 136: `electron_symbols(node_id, marks, next_id)` - The ``<graphic>`` elements of :func:`electron_marks`, tied to atom ``node_id``.
- **function**, line 483: `eta_attachment(node_id: Any, bond_id: Any, ligand_atoms: Any, metal_id: Any, order: Optional[str] = None, display: Optional[str] = None) -> Tuple[ET.Element, ET.Element]` - The multi-attachment node and the bond of an eta-n ligand; ``ligand_atoms`` holds (atom id, x, y).
- **function**, line 176: `fragment_bbox(frag: ET.Element) -> Optional[Tuple[float, float, float, float]]` - Atom-only bounding box for a <fragment> element.
- **function**, line 826: `fragment_bbox_with_label_extension(frag: ET.Element) -> Optional[Tuple[float, float, float, float]]` - Atom-only bounding box with hanging-label extension.
- **function**, line 783: `fragment_bottom_has_hanging_label(frag: ET.Element) -> bool` - True if the bottommost atom has a label that hangs below it.
- **function**, line 772: `fragment_centroid(frag: ET.Element) -> Optional[Tuple[float, float]]` - Center point of :func:`fragment_bbox`.
- **function**, line 993: `get_text_content(t_elem: ET.Element) -> str` - Extract concatenated text from all <s> children of a <t> element.
- **function**, line 291: `hydrogen_side(symbol, hydrogens, bonds) -> str` - Where ChemDraw draws an "Auto" label's hydrogens: right, left, above or below.
- **function**, line 274: `hydrogens_lead(symbol, hydrogens) -> bool` - Whether ChemDraw writes a lone atom's hydrogens first (H2O, HCl, not OH or NH3).
- **function**, line 27: `incident_vectors(atoms, bonds)` - Vectors from each atom to the neighbours bonded to it, in drawing coordinates.
- **function**, line 330: `label_boxes(frag: ET.Element, glyph: bool = False) -> list` - ``(atom, box)`` for every atom label of a <fragment>, as drawn.
- **function**, line 502: `label_issues(fragment: ET.Element, fragment_id: Optional[str] = None) -> list` - Atom labels of one structure that run into each other or into its bonds.
- **function**, line 231: `label_letter_width(letter: str) -> float` - Advance of one full-size letter of an atom or group label.
- **function**, line 236: `label_text_width(text: str) -> float` - Width of a formula label such as CO2Me, its counts written as subscripts.
- **function**, line 246: `line_pitch(faces, size: float = 10.0) -> float` - Distance between the lines of one text block, as ChemDraw sets it for LineHeight="auto".
- **function**, line 39: `literal_label_display(vectors)` - Anchor a fixed-order label by its end, or its middle for a vertical or bridging bond.
- **function**, line 455: `pad_box(box, by: float)` - No public docstring in the audited version.
- **function**, line 919: `page_objects(parent: ET.Element) -> Iterator[ET.Element]` - The objects drawn on a page in document order, taken out of their ``<group>`` elements.  Grouping (Object > Group) is an editing convenience; nested ``<fragment>`` elements stay inside their molecule.
- **function**, line 1002: `parse_cdxml(path: str) -> ET.ElementTree` - Parse a CDXML file, returning an :class:`~xml.etree.ElementTree.ElementTree`.
- **function**, line 241: `plain_line_width(line: str, size: float) -> float` - Approximate the advance of a single line in points.
- **function**, line 851: `recompute_text_bbox(t_elem: ET.Element) -> None` - Recompute and set BoundingBox on a ``<t>`` element.
- **function**, line 459: `segment_hits_box(a, b, box) -> bool` - Whether the segment a-b passes through ``box``.
- **function**, line 256: `text_line_widths(t: ET.Element, size: float = 10.0) -> list` - Drawn width of each line of a <t>; ``size`` is for runs that give none.
- **function**, line 150: `unmarked_radicals(root: ET.Element) -> list` - Atoms stored as radicals with no dot beside them: a reader takes them for closed-shell atoms.
- **function**, line 1007: `write_cdxml(tree: ET.ElementTree, path: str) -> None` - Write *tree* to *path*, re-inserting the DOCTYPE declaration.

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

- **function**, line 459: `approach_arrow_driven(page, step, id_map, arrow, verbose = False)` - Arrow-centric layout: - Arrow stays at a fixed reasonable length (70pt ≈ ~1 inch) - Reactants right-aligned to arrow tail with gap - Products left-aligned to arrow head with gap - Vertical centering on arrow midpoint
- **function**, line 395: `approach_bbox_center(page, step, id_map, arrow, verbose = False)` - Simple centroid-based layout: - All molecules vertically centered on arrow y - Uniform horizontal gaps between reactants, arrow, products - Above/below text centered over arrow
- **function**, line 697: `approach_chemdraw_mimic(page, step, id_map, arrow, verbose = False)` - Emulates ChemDraw's Clean Up Reaction behaviour: - Arrow length ≈ 1.5× bond length (BondLength from doc) - Molecules placed so nearest atom is ~1 bond length from arrow tip - Above-arrow objects stacked: structures first, then text - Below-arrow objects similarly stacked - Everything vertically centered on a common y-line - Separate above-arrow fragments from above-arrow text labels
- **function**, line 586: `approach_compact(page, step, id_map, arrow, verbose = False)` - Compact layout for space-constrained output: - Minimal gaps (5pt) - Short arrow (45pt) - Tight vertical stacking
- **function**, line 640: `approach_golden_ratio(page, step, id_map, arrow, verbose = False)` - Golden ratio aesthetics: - Arrow length = φ × average molecule width - Gaps = average molecule width / φ - Pleasing visual proportions
- **function**, line 515: `approach_proportional(page, step, id_map, arrow, verbose = False)` - Proportional spacing: - Arrow length = 0.6× the average molecule width - Gaps scale with molecule size - Looks balanced for both small and large molecules
- **function**, line 220: `onto_the_page(cdxml: str, margin: float = PAGE_MARGIN) -> str` - The drawing moved as a unit so that nothing of it starts nearer the top or left edge than ``margin``.
- **function**, line 1083: `run_cleanup(input_path: str, output_path: str, approach: str = 'chemdraw_mimic', verbose: bool = False) -> dict` - Run one cleanup approach on a CDXML file.

## `layout.scheme_merger`

- **function**, line 1060: `adjacent_place(trees: List[ET.ElementTree], *, log = None) -> ET.ElementTree` - Place multiple independent schemes side by side on one page.
- **function**, line 832: `auto_detect(schemes: List[ParsedScheme], log = None) -> MergePlan` - Analyze N schemes and determine merge strategy.
- **function**, line 777: `classify_pair(ps_a: ParsedScheme, ps_b: ParsedScheme) -> str` - Classify the relationship between two parsed schemes.
- **class**, line 70: `EquivInfo` - Equiv value for one reagent in one scheme.
- **function**, line 954: `execute_merge_plan(schemes: List[ParsedScheme], plan: MergePlan, *, equiv_mode: str = 'default', ref_cdxml: str = None, allow_adjacent: bool = True, log = None) -> ET.ElementTree` - Execute a merge plan: parallel within groups, sequential between.
- **class**, line 800: `MergePlan` - Result of auto-detection: how to merge N schemes.
- **method**, line 809: `MergePlan.describe() -> str` - Human-readable summary of the merge plan.
- **function**, line 1151: `parallel_merge(schemes: List[ParsedScheme], *, equiv_mode: str = 'default', strict: bool = True, log = None) -> ET.ElementTree` - Merge schemes for the same reaction into one with stacked run arrows.
- **function**, line 223: `parse_scheme(path: str, log = None) -> ParsedScheme` - Parse an ELN-enriched CDXML scheme file.
- **class**, line 77: `ParsedScheme` - A parsed ELN-enriched CDXML scheme with all metadata extracted.
- **method**, line 130: `ParsedScheme.get_product_smiles_set() -> set` - Set of canonical SMILES for product fragments.
- **method**, line 121: `ParsedScheme.get_reactant_smiles_set() -> set` - Set of canonical SMILES for reactant fragments.
- **class**, line 62: `RunArrowData` - Data extracted from one run arrow (mass/yield for one run).
- **function**, line 1452: `sequential_merge(schemes: List[ParsedScheme], *, ref_cdxml: str = None, log = None) -> ET.ElementTree` - Merge schemes where step N product = step N+1 starting material.

## `render.atom_maps`

- **function**, line 6: `expected_input_maps(smiles_by_id, step_sides)` - Count the labelled atoms expected on each side, including explicit hydrogen.
- **function**, line 63: `preserve_input_maps(cdxml, expected, *, root = None)` - Write native ID pairs after checking the input labels against the final nodes.

## `render.branch_layout`

- **function**, line 570: `layout_trees(scheme: SchemeDescriptor, ids: Any, source_data = None, reference_mol = None) -> Tuple[str, float]` - Draw the route of a scheme tree by tree, one below the other; (xml, lowest y).

## `render.cage_layout`

- **function**, line 295: `arranged(mol: Any, skeleton: Skeleton, starts: Sequence[np.ndarray], uneven: float, look_again: bool, seed: int = MODELS[0]) -> list[tuple[float, np.ndarray]]` - (penalty, drawing) of ``mol`` with its hard ring systems laid out anew and the groups on them turned to a free side, the best first.
- **function**, line 395: `bonds_in_front(mol: Any, xy: np.ndarray, skeleton: Skeleton) -> list[tuple[int, int]]` - (nearer, farther) for every two bonds that cross in ``xy``, as the 3D model has them when it is looked at from the side that the drawing shows; a crossing whose depth the model does not settle is left out.
- **class**, line 451: `Dressing` - The groups on one ring system of ``mol``, shaped as in the drawing ``xy`` (bond lengths).
- **method**, line 475: `Dressing.clashes(core: np.ndarray) -> float` - The cost of the letters of the ring system that stand on each other or on its bonds in ``core``.
- **method**, line 568: `Dressing.crowding(whole: np.ndarray) -> float` - How much the groups stand in each other's way in the drawing ``whole``.
- **method**, line 488: `Dressing.near_ring(atom: int) -> list[int]` - The neighbours of a ring atom in its ring system.
- **method**, line 538: `Dressing.on(core: np.ndarray, rounds: int = 2) -> tuple[np.ndarray, float]` - The drawing with the ring system at ``core``, and how much the groups stand in each other's way.
- **function**, line 238: `model_of(mol: Any, inside: Sequence[int], seed: int = MODELS[0]) -> Optional[tuple[np.ndarray, frozenset]]` - A 3D model of the ring system with the atoms ``inside`` and the atoms on it: the positions of the atoms of ``mol``, in bond lengths (not a number for the others), and the stereocentres that are not as given. None when no model can be made.
- **function**, line 276: `model_shapes(ring: Skeleton, points: np.ndarray) -> list[np.ndarray]` - The clearest flat views of the 3D ``points`` of a ring system, as they are and evened out.
- **function**, line 371: `penalty(mol: Any, xy: np.ndarray, skeleton: Skeleton) -> float` - The penalty of the skeleton, less what the crossings of groups with their own cage count for when it is known which bond is in front.
- **function**, line 366: `ring_penalty(xy: np.ndarray, skeleton: Skeleton) -> float` - The penalty of the worst ring system by itself.
- **function**, line 117: `symmetric_shapes(ring: Skeleton, elements: Sequence[int], steps: int = 200) -> list[np.ndarray]` - Drawings of a ring system of equal units joined in a circle, with that symmetry.
- **function**, line 440: `upright(xy: np.ndarray, pairs: np.ndarray) -> np.ndarray` - Turned so that as many bonds as possible stand at multiples of 30 degrees, wider than high.

## `render.chain_layout`

- **function**, line 14: `chain_coordinates(mol: Any, start: int, end: int) -> None` - Lay ``mol`` out with the path from atom ``start`` to ``end`` horizontal, substituents hanging off it.

## `render.chelate_layout`

- **function**, line 795: `chelate_coordinates(mol: Any, hapto: Hapto = (), stretch: float = 1.0, lean: float = LEANS[0], reach: float = 1.0, turned: bool = False) -> None` - Give ``mol`` 2D coordinates, the core of its complex first; metal bonds ``stretch`` times their usual length.
- **function**, line 809: `chelate_layouts(hapto: Hapto = (), longest: bool = False) -> List[Tuple[str, Callable[[Any], None]]]` - The layouts to choose from, the usual one first, each a function that gives a molecule coordinates.
- **function**, line 56: `chelate_metals(mol: Any, hapto: Hapto = ()) -> List[int]` - The metals this layout is for: those in a ring of the molecule or with an eta-n ligand.

## `render.compact_parser`

- **function**, line 369: `parse_compact(text: str) -> SchemeDescriptor` - Parse compact syntax text into a :class:`SchemeDescriptor`.
- **function**, line 669: `parse_compact_file(path: str) -> SchemeDescriptor` - Read a file and parse it as compact syntax.
- **class**, line 38: `ParseError` - Syntax or semantic error with optional line number.

## `render.coordination_layout`

- **function**, line 398: `coordination_coordinates(mol: Any, metal: int, geometry: Optional[str] = None, stretch: float = 1.0, reach_out: float = 1.0, rigid: bool = False, even: bool = False) -> None` - Give ``mol`` 2D coordinates with ``metal`` in the middle, its bonds ``stretch`` times their usual length.
- **function**, line 303: `coordination_metal(mol: Any, geometry: Optional[str] = None) -> Optional[int]` - The metal this layout is for: the one ``geometry`` is about, or one with chelates RDKit tangles.
- **function**, line 346: `crossing_layouts(mol: Any, geometry: Optional[str] = None) -> List[Tuple[str, Callable[[Any], None]]]` - Layouts for a six-coordinate metal whose chelate rings cannot all lie side by side: a few cross.
- **function**, line 355: `five_ligand_layouts(mol: Any) -> List[Tuple[str, Callable[[Any], None]]]` - Layouts for a metal with five separate ligands and no stated isomer, such as Grubbs' catalysts.
- **function**, line 383: `other_layouts(mol: Any, metal: int, geometry: Optional[str] = None) -> List[Tuple[str, Callable[[Any], None]]]` - More layouts to choose from when the first one is not clear, each a function that gives coordinates.
- **function**, line 314: `settle_isomer(mol: Any, geometry: Optional[str] = None) -> Optional[int]` - Give the metal that ``geometry`` is about its stereo tag; returns the metal when this layout has a view for it.
- **function**, line 330: `settled_smiles(smiles: str, geometry: Optional[str] = None) -> str` - ``smiles`` with the stereo tag of the isomer that is drawn; unchanged when no layout here is for it.
- **function**, line 337: `stated_isomer(smiles: str, geometry: Optional[str] = None) -> Optional[tuple]` - What tells the isomer of a complex from its others, when its stereo tag or ``geometry`` states one.
- **class**, line 29: `View` - A way to draw a polyhedron: the angle of each site, and the sites whose bonds lie in the plane.

## `render.cycle_layout`

- **function**, line 961: `layout_catalytic_cycle(scheme: Any, ids: Any, source_data: Optional[Dict[str, Dict]] = None, reference_mol: Optional[Any] = None) -> Tuple[str, float]` - Page XML of a catalytic cycle and the y coordinate of its lowest content.

## `render.declash`

- **class**, line 38: `Candidate` - Another layout of the molecule, the penalty of its skeleton, and what of it no turned group can take off.
- **function**, line 173: `choose(mol, draw: Callable[[object], Optional[str]], penalty: Callable[[object], float], more: Callable[[bool], Iterable[list[Candidate]]], tolerance: float) -> Optional[str]` - Replace ``mol``'s 2D conformer in place by the best candidate.

## `render.depiction`

- **function**, line 125: `compute_coords(mol: Any, straighten: bool = False) -> None` - RDKit's layout with ring templates; ``straighten`` as in ``LayoutRules``.
- **function**, line 97: `conventional(mol: Any) -> None` - Turn a skeleton of ``CONVENTIONAL`` or a square-planar metal the usual way round; leave any other molecule as it is.
- **function**, line 228: `declare_crossings(mol: Any) -> None` - Name every crossing of a finished drawing on its two bonds, as ``_over`` and ``_under``.
- **function**, line 249: `display_hydrogens(mol: Any, written: Sequence[int] = (), fusion: bool = True) -> Any` - A copy of a molecule with 2D coordinates that shows the hydrogens a chemist would draw.
- **function**, line 208: `improve(mol: Any, draw: Optional[Callable[[Any], str]] = None, orient: Callable[[Any], None] = conventional, tolerance: float = UNEVEN, extra: Layouts = (), layouts: Optional[Layouts] = None) -> Optional[str]` - Replace the coordinates of ``mol`` when its skeleton is uneven or its labels clash.
- **function**, line 241: `lay_out(mol: Any, draw: Optional[Callable[[Any], str]] = None, straighten: bool = False) -> Optional[str]` - Give ``mol`` its final 2D coordinates; see :func:`improve`.
- **function**, line 55: `orient_like(mol: Any, atoms: Sequence[int], target: Any, step: float = 0.0) -> None` - Turn, and mirror if that fits better, so that ``atoms`` point the way ``target`` does.
- **function**, line 45: `place(mol: Any, xy: Any) -> None` - Give ``mol`` these 2D coordinates and no others.
- **function**, line 41: `positions(mol: Any) -> np.ndarray` - No public docstring in the audited version.

## `render.group_labels`

- **function**, line 55: `collapse_groups(atoms: List[Dict], bonds: List[Dict], groups: Iterable[tuple]) -> None` - Move every group's atoms onto the line its label will cover, beside the attachment atom.
- **function**, line 20: `label_box(head: Point, text: str, rightwards: bool) -> Box` - Box of a label whose attachment letter sits on ``head`` and whose rest reads away from it.
- **function**, line 30: `label_side(name: str, head: Point, outside: Point, bonds: Iterable[Tuple[Point, Point]], atoms: Iterable[Point]) -> Tuple[bool, bool]` - ``(reads rightwards, is not ChemDraw's own choice)`` for a group's label.

## `render.ligand_labels`

- **function**, line 77: `compute_contracted(mol: Any, groups: Iterable[str], compute: Callable[[Any, Any], Any]) -> bool` - Lay ``mol`` out with its ligands reduced to their donor atoms; False when it has none of them.
- **function**, line 32: `crowding_groups(smiles: str) -> list[str]` - The groups to write as labels in a complex that has no clear drawing and none of the ligand labels.
- **function**, line 48: `has_bulky_donor(smiles: str) -> bool` - Whether a donor atom of a complex carries two tert-butyl groups, which are usually written as tBu.
- **function**, line 55: `lengthen_metal_bonds(mol: Any) -> None` - Move what hangs from the metal outwards: labels at both ends hide most of a normal bond.
- **function**, line 26: `ligand_groups(smiles: str) -> list[str]` - The ligand labels that apply to a structure, in table order.

## `render.metal_stereo`

- **function**, line 435: `choose_order(sphere: Sphere, geometry: Optional[str], cost: Callable[[Order], Any], allowed: Optional[Callable[[Order], bool]] = None) -> Order` - The order of lowest ``cost`` that is the isomer of the metal's stereo tag and of ``geometry``.
- **function**, line 558: `drawn_bonds(mol: Any) -> Dict[int, DrawnBond]` - Bond index -> how it is drawn, for the bonds of the metals with a stereo tag.
- **function**, line 543: `drawn_plain(bond: Any, metal: Any) -> bool` - Whether a donor bond drawn as a plain one still reads as a donor bond.
- **class**, line 550: `DrawnBond` - How the bond of a metal is drawn: from the metal to the donor, with this ``Display`` or none.
- **function**, line 684: `findings(source: Any, geometry: Optional[str], readings: Sequence[Reading]) -> Tuple[bool, List[Tuple[str, str]]]` - (the drawing is the isomer asked for, what the drawing shows that was not asked for).
- **function**, line 100: `mirrored(shape: str, order: Sequence[int]) -> Order` - No public docstring in the audited version.
- **function**, line 619: `read_drawing(fragment: Any) -> List[Reading]` - What a CDXML ``<fragment>`` shows of its metals with four to six donors, from places and bond styles alone.
- **function**, line 522: `read_order(shape: str, donors: Sequence[int], points: Sequence[Sequence[float]], styles: Sequence[int]) -> List[Order]` - The orders that a drawing shows: one, or both mirror images when it is flat, or none when it is unclear.
- **class**, line 610: `Reading` - One metal of a drawing and the orders it shows (see :func:`read_order`).
- **class**, line 381: `Request` - A ``geometry`` read into its terms.
- **method**, line 417: `Request.fits(sphere: Sphere, order: Sequence[int]) -> bool` - No public docstring in the audited version.
- **method**, line 390: `Request.of(text: Any) -> 'Request'` - ValueError when ``text`` is not a geometry.
- **function**, line 135: `set_tag(atom: Any, order: Sequence[int]) -> None` - Give the metal the stereo tag of ``order``.
- **function**, line 109: `shape_of(atom: Any) -> Optional[str]` - The shape of the metal's stereo tag, or None.
- **function**, line 482: `shown_name(geometry: str) -> str` - ``geometry`` as it is written in text: trans-N,N Δ for trans-N,N delta.
- **function**, line 670: `shows_tags(mol: Any, readings: Sequence[Reading]) -> bool` - Whether a drawing shows the isomer of every stereo tag on the metals of ``mol``.
- **class**, line 188: `Sphere` - The donors of one metal, and which of their orders are the same isomer.
- **method**, line 355: `Sphere.described(order: Sequence[int]) -> str` - Which donors are trans to each other, for the isomers that have no short name.
- **method**, line 311: `Sphere.element(donor: int) -> str` - No public docstring in the audited version.
- **method**, line 249: `Sphere.key(order: Sequence[int]) -> tuple` - Equal for two orders, also of two molecules, exactly when they are the same isomer.
- **method**, line 360: `Sphere.name(order: Sequence[int]) -> Optional[str]` - The shortest ``geometry`` that asks for this isomer, mirror images set aside; None when there is none.
- **method**, line 270: `Sphere.orders() -> Iterator[Order]` - Every order that the chelates allow.
- **method**, line 314: `Sphere.screw(order: Sequence[int]) -> Optional[str]` - delta or lambda of a complex with chelate rings, or None.
- **method**, line 262: `Sphere.shape_key(order: Sequence[int]) -> tuple` - :meth:`key` without the difference between two mirror images.
- **property**, line 212: `Sphere.square_planar` - No public docstring in the audited version.
- **method**, line 266: `Sphere.trans(order: Sequence[int], a: int, b: int) -> bool` - No public docstring in the audited version.
- **method**, line 350: `Sphere.trans_kinds(order: Sequence[int]) -> Tuple[Tuple[int, int], ...]` - The kinds of donor that stand trans to each other.
- **method**, line 306: `Sphere.words(order: Sequence[int]) -> Tuple[str, ...]` - What fac or mer and cis or trans say of this order; empty when these words do not apply.
- **function**, line 118: `tagged_order(atom: Any) -> Optional[Order]` - The isomer that the metal's stereo tag names, or None. ValueError when the tag does not fit the atom.
- **function**, line 150: `with_hydrides(mol: Any) -> Any` - ``mol`` with the hydrogens of a six-coordinate, square-planar or tagged metal as atoms (added at the end).

## `render.parser`

- **function**, line 171: `bare_species_is_structure(text: str) -> bool` - Decide whether a bare species string is a structure (SMILES) or a name.
- **function**, line 58: `parse_yaml(source: Union[str, Path]) -> SchemeDescriptor` - Parse a YAML file or string into a SchemeDescriptor.
- **class**, line 53: `SchemeParseError` - Raised when YAML content is invalid or violates schema rules.

## `render.polydentate_layout`

- **function**, line 53: `chain_view(sphere: Sphere, order: Order) -> Optional[ChainView]` - The first view that draws every chelate ring of ``order`` between neighbouring donors, or None.
- **class**, line 25: `ChainView` - The angle of every site; ``inside`` are sites whose ligands stand within a chelate ring.
- **function**, line 59: `crossing_view(sphere: Sphere, order: Order) -> Tuple[int, ChainView]` - The view with the narrowest chelate rings, for a ligand no view keeps free of crossings (edta), and its cost.
- **function**, line 209: `even_out(mol: Any, metal: int, xy: Dict[int, Point]) -> None` - Move the parts of all chelate ligands, which have places, out of the way of each other and of the rest.
- **function**, line 196: `place_chains(mol: Any, metal: int, order: Order, view: ChainView, xy: Dict[int, Point], length: float) -> None` - Put every ligand with three or more donors round the metal; ``xy`` holds the other ligands already.
- **function**, line 73: `view_rank(sphere: Sphere, order: Order) -> int` - The place of the view for ``order`` in the order of preference.

## `render.renderer`

- **function**, line 1027: `above_arrow_baseline(arrow_y: float, lines: List[str]) -> float` - First-line baseline of an above-arrow text block whose lines stack upward.
- **function**, line 1036: `below_arrow_baseline(arrow_y: float) -> float` - First-line baseline of a below-arrow text block (its top LAYOUT_BELOW_GAP under the shaft).
- **function**, line 3002: `content_bounds(inner_xml: str) -> Optional[Tuple[float, float, float, float]]` - ``(x1, y1, x2, y2)`` over every point and bounding box in *inner_xml*, or None.
- **function**, line 217: `placed_atoms(mol: Any, exactly: bool = False) -> Tuple[List[Dict], List[Dict]]` - Atom/bond dicts in CDXML points for a molecule that has 2D coordinates, its origin kept in place.
- **function**, line 3055: `render(scheme: SchemeDescriptor, yaml_dir: Optional[str] = None, *, _defer_atom_maps = False) -> str` - Render a scheme with per-fragment validation and native reaction atom pairs.
- **function**, line 3097: `render_to_file(scheme: SchemeDescriptor, output_path: str, yaml_dir: Optional[str] = None) -> None` - Render and write to a file.
- **function**, line 3043: `render_with(build) -> str` - Build page content with ``build(ids) -> inner_xml`` and wrap it like a rendered scheme.
- **class**, line 146: `ResolvedFragment` - A structure that has been resolved to atom/bond data + XML.
- **class**, line 161: `ResolvedStep` - A step with all structures resolved and laid out.
- **function**, line 1714: `show_metal_bonds(atoms: List[Dict], bonds: List[Dict]) -> bool` - Lengthen the metal bonds that two labels cover, such as Pd-Br; whether any changed.
- **function**, line 1505: `text_baseline(element: ET.Element, bottom: float, middle: float, lines: Sequence[Any]) -> float` - First baseline of the text ``lines`` centred at ``middle`` under a ``<fragment>`` whose box ends at ``bottom``: clear of the labels of the atoms above it, such as OH at the foot of a ring.
- **function**, line 3018: `wrap_page(inner_xml: str, page_id: int) -> str` - A complete ACS-style CDXML document whose page fits *inner_xml* plus PAGE_MARGIN.

## `render.route_graph`

- **function**, line 387: `arrange_route(steps: list[StepDescriptor], run_arrows: list[StepRunArrows]) -> tuple[str, list[StepDescriptor], list[StepRunArrows]]` - The layout the steps ask for, the steps in drawing order, and the run arrows renumbered to it.
- **function**, line 297: `catalytic_cycle(steps: list[StepDescriptor], metals: Mapping[str, frozenset[str]] = MappingProxyType({})) -> CatalyticCycle` - Split the steps into circles that touch and the steps beside them; ValueError if they do not fit.
- **class**, line 109: `CatalyticCycle` - One or more circles that touch, and the steps beside them, as indices into the given steps.
- **property**, line 116: `CatalyticCycle.ring` - No public docstring in the audited version.
- **function**, line 349: `classify_route(steps: list[StepDescriptor]) -> tuple[str, list[int]]` - Return ``(kind, order)``: kind is linear, convergent, divergent, branched or catalytic-cycle.
- **class**, line 99: `Contact` - How a circle meets one before it: a reaction or a species they share, or a species one hands the other.
- **function**, line 520: `convergent_sections(steps: list[StepDescriptor]) -> list[list[StepDescriptor]]` - Rows of a route in which every row starts by drawing its substrates again.
- **function**, line 327: `cycle_order(steps: list[StepDescriptor]) -> list[int]` - The steps around a catalytic cycle, then those attached to it; ValueError if there is no cycle.
- **function**, line 555: `drawn_steps(steps: list[StepDescriptor], layout: str, wrap: str = DEFAULT_WRAP) -> list[tuple[StepDescriptor, str | None]]` - The steps in the order a layout writes them, each with the substrate that is already drawn.
- **function**, line 550: `draws_once(layout: str, wrap: str = DEFAULT_WRAP, runs: bool = False) -> bool` - Whether a layout draws the route as :func:`route_trees`, with every intermediate drawn once.
- **function**, line 59: `linked_steps(steps: list[StepDescriptor]) -> list[StepDescriptor]` - The steps of a chain with each intermediate marked in both steps that share it.
- **class**, line 85: `OffRing` - A step that is not on a circle: an arrow from ``start`` to ``end``.
- **function**, line 572: `route_rows(steps: list[StepDescriptor], layout: str) -> list[list[StepDescriptor]]` - The rows of a layout that redraws intermediates (see :func:`convergent_sections`).
- **function**, line 463: `route_trees(steps: list[StepDescriptor]) -> list[RouteTree]` - The route as trees, each before the ones that use what it makes.
- **class**, line 398: `RouteStep` - One arrow of a drawn route and the arrows that start from its products.
- **method**, line 404: `RouteStep.walk()` - This step and every later one of its tree, each before the steps that follow it.
- **class**, line 413: `RouteTree` - Steps drawn as one connected piece; several of them start from one shared species.
- **method**, line 417: `RouteTree.walk()` - No public docstring in the audited version.
- **function**, line 377: `separate_routes(steps: list[StepDescriptor]) -> int` - How many groups of steps share no species with each other.

## `render.sandwich_layout`

- **function**, line 78: `branch_atoms(mol: Any, start: int, stop: int) -> List[int]` - No public docstring in the audited version.
- **function**, line 88: `depict(mol: Any, atoms: Sequence[int]) -> Dict[int, Point]` - RDKit's own depiction of a part of the molecule, forked ends turned away from what they come close to.
- **function**, line 122: `hang(mol: Any, anchor: int, first: int, direction: float, xy: Dict[int, Point], length: float = BOND) -> None` - Place the branch that starts at ``first``, its bond from ``anchor`` pointing along ``direction``.
- **function**, line 168: `sandwich_coordinates(mol: Any, hapto: Sequence[Tuple[int, Sequence[int]]]) -> None` - Give ``mol`` 2D coordinates; ``hapto`` lists (metal, ring atoms). ValueError if it cannot be drawn so.
- **function**, line 202: `set_coordinates(mol: Any, xy: Dict[int, Point]) -> None` - Store ``xy`` as the molecule's 2D coordinates, separate ions placed beside the complex.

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

## `render.visible_bonds`

- **class**, line 18: `Ink` - What one placed structure draws: atom positions, label boxes and the visible part of each bond.
- **function**, line 34: `ink(atoms: List[Dict], element: ET.Element, nodes: List[str]) -> Ink` - The ink of the ``<fragment>`` written for ``atoms``; ``nodes`` holds the node id of each atom.
- **function**, line 25: `leaves(box: Any, point: Any, direction: Any) -> float` - How far from ``point`` a ray leaves ``box``; 0 when it starts outside.
- **function**, line 54: `lengthen_hidden_bonds(atoms: List[Dict], build: Callable[[], Tuple[ET.Element, List[str]]], at_metals_only: bool = False) -> bool` - Pull apart atoms whose labels cover most of the bond between them, as in O-Mg-Br; whether any moved.

## `text_formatting`

- **function**, line 441: `ambiguous_charge_warnings(texts: Iterable[str]) -> list[str]` - One warning for each charge whose digits can be split in more than one way, such as "B12H122-".
- **function**, line 506: `broken_lines(lines: list[str], line_chars: int | None) -> list[str]` - Break each condition line longer than ``line_chars``; the text is unchanged.
- **function**, line 478: `build_formatted_s_xml(text: str, font: str = '3', size: str = '10', color: str = '0', italic_font: str | None = None) -> str` - The CDXML ``<s>`` elements of *text*, one for each run of :func:`styled_runs`.
- **function**, line 436: `drawn_text(text: str) -> str` - The characters :func:`build_formatted_s_xml` writes for *text* (markup removed).
- **function**, line 448: `needs_subscript(text: str) -> bool` - Whether *text* contains digits that are drawn as subscripts, such as atom counts.
- **function**, line 213: `normalize_condition_text(text: str) -> str` - Write temperatures, room temperature and times the way papers do.
- **function**, line 461: `split_italic_prefix(text: str) -> Tuple[str, str]` - Split *text* into ``(italic_prefix, remainder)``; the prefix is "" when it has none.
- **function**, line 423: `styled_runs(text: str) -> list[tuple[str, str]]` - Split *text* into ``(characters, face)`` runs; markup characters are dropped.
- **function**, line 27: `xml_escape(data: str) -> str` - Escape &, < and > as xml.sax.saxutils.escape does, without that module's import cost.
