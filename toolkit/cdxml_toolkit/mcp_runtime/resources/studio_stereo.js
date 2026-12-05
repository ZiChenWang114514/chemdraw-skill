/* Studio adapter for the offline OpenChemLib stereo writer. */
(function (writer) {
  // Trust a contracted label only when the source contains its registered chemical graph.
  writer.matchesStudioStamp = function (node, groups) {
    const label = node.querySelector(":scope > t")?.textContent.trim();
    if (!Object.hasOwn(groups, label) || node.getAttribute("NodeType") !== "Fragment") return false;
    const hidden = node.querySelector(":scope > fragment");
    if (!hidden) return false;
    const nodes = Array.from(hidden.querySelectorAll(":scope > n"));
    const bonds = Array.from(hidden.querySelectorAll(":scope > b"));
    const [atoms, edges] = groups[label].fragment;
    if (nodes.length !== atoms.length || bonds.length !== edges.length ||
        hidden.children.length !== nodes.length + bonds.length) return false;

    const indices = new Map(nodes.map((atom, i) => [atom.getAttribute("id"), i]));
    if (indices.size !== atoms.length) return false;
    const atomsMatch = nodes.every((atom, i) => {
      const [z, , , hydrogens, charge] = atoms[i];
      const type = atom.getAttribute("NodeType") || "Element";
      const element = type === "ExternalConnectionPoint" ? 0 : Number(atom.getAttribute("Element") || 6);
      return element === z && ["ExternalConnectionPoint", "Element", "Unspecified"].includes(type) &&
        Number(atom.getAttribute("Charge") || 0) === (charge || 0) &&
        atom.getAttribute("NumHydrogens") === (hydrogens == null ? null : String(hydrogens)) &&
        !["Isotope", "Radical", "EnhancedStereoType", "AtomMap"].some(key => atom.hasAttribute(key)) &&
        !atom.querySelector("fragment");
    });
    if (!atomsMatch) return false;
    const key = (a, b, order) => [Math.min(a,b), Math.max(a,b), order].join("/");
    const expected = new Set(edges.map(([a, b, order=1]) => key(a, b, order)));
    return bonds.every(bond => {
      if (bond.hasAttribute("Display") && bond.getAttribute("Display") !== "Solid") return false;
      const a = indices.get(bond.getAttribute("B")), b = indices.get(bond.getAttribute("E"));
      return expected.delete(key(a, b, Number(bond.getAttribute("Order") || 1)));
    });
  };

  writer.expandStudioStamps = function (input, abbreviation, neighbors, elementSymbols, normalize, position) {
    const result = {...input, atoms:input.atoms.slice(), bonds:input.bonds.slice()};
    for (let i = 0; i < input.atoms.length; i++) {
      const stamp = input.atoms[i], group = abbreviation(stamp);
      if (!group) continue;
      const adjacent = neighbors(input, i);
      if (stamp.iso || stamp.chg || stamp.rad || stamp.map || stamp.qlock ||
          adjacent.length !== 1 || ![1,4,5].includes(adjacent[0].b.o)) return null;

      const [atoms, bonds] = group.fragment;
      const port = atoms.findIndex(atom => atom[0] === 0);
      const portBond = bonds.find(([u,v]) => u === port || v === port);
      const root = portBond[0] === port ? portBond[1] : portBond[0];
      const outside = input.atoms[adjacent[0].to], indices = [];
      for (let k = 0; k < atoms.length; k++) {
        if (k === port) continue;
        const [z, x, y, hydrogens, charge] = atoms[k];
        const atom = {s:elementSymbols[z], ...position(stamp, outside, x, y)};
        if (hydrogens != null) atom.h = hydrogens;
        if (charge) atom.chg = charge;
        // Keeping the root's index preserves every outer bond, including wedges at that neighbor.
        indices[k] = k === root ? i : result.atoms.length;
        result.atoms[indices[k]] = atom;
      }
      for (const [u, v, order=1] of bonds) {
        if (u !== port && v !== port) result.bonds.push({a:indices[u], b:indices[v], o:order});
      }
    }
    return normalize(result);
  };
})(typeof exports === "object" ? exports : window.OCL);
