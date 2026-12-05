// The canvas is a projection of a ChemDraw document. Edits are applied back to
// the original tree, so objects outside that projection retain their identity.
function parseStudioCdxml(source) {
  const doc = new DOMParser().parseFromString(source, "application/xml");
  if (doc.documentElement.localName !== "CDXML" || doc.querySelector("parsererror")) {
    throw new Error("Invalid CDXML document.");
  }
  const atoms = [], bonds = [], arrows = [], texts = [];
  const indices = new Map();
  const coordinates = (el, attr) => el.getAttribute(attr).trim().split(/\s+/).map(Number);
  for (const node of doc.querySelectorAll("fragment > n[id][p]")) {
    if (node.parentElement.closest("n") || node.getAttribute("NodeType") === "ExternalConnectionPoint") continue;
    const id = node.getAttribute("id");
    if (indices.has(id)) throw new Error("Duplicate CDXML atom ID: " + id);
    const z = node.hasAttribute("Element") ? Number(node.getAttribute("Element")) : 6;
    if (!Number.isInteger(z) || z < 0 || z >= ELEMENT_SYMBOLS.length) {
      throw new Error("Unknown CDXML atomic number: " + node.getAttribute("Element"));
    }
    const type = node.getAttribute("NodeType") || "Element";
    const label = Array.from(node.querySelectorAll(":scope > t > s"), s => s.textContent).join("");
    const symbol = ["Element", "Unspecified"].includes(type) ? ELEMENT_SYMBOLS[z] : (label.trim() || "*");
    const [x, y] = coordinates(node, "p");
    if (!Number.isFinite(x) || !Number.isFinite(y)) throw new Error("Invalid CDXML atom coordinates.");
    const atom = {sourceId: id, s: symbol, x: x * 2, y: y * 2};
    if (type === "Fragment" && ELEM_Z[symbol] && Object.hasOwn(ABBR,symbol)) atom.abbreviation = true;
    for (const [attr, key] of [["Isotope", "iso"], ["Charge", "chg"], ["NumHydrogens", "h"]]) {
      if (node.hasAttribute(attr)) atom[key] = Number(node.getAttribute(attr));
    }
    indices.set(id, atoms.length);
    atoms.push(atom);
  }
  for (const b of doc.querySelectorAll("fragment > b")) {
    let a = indices.get(b.getAttribute("B")), end = indices.get(b.getAttribute("E"));
    if (a === undefined || end === undefined || b.parentElement.closest("n")) continue;
    const display = b.getAttribute("Display");
    if (["WedgeEnd", "WedgedHashEnd"].includes(display)) [a, end] = [end, a];
    const order = {WedgeBegin:4, WedgeEnd:4, WedgedHashBegin:5, WedgedHashEnd:5, Wavy:6}[display]
      || ({"2":2, "3":3}[b.getAttribute("Order")] || 1);
    bonds.push(display === "Wavy" && b.getAttribute("Order") === "2"
      ? {a, b:end, o:2, ez:true} : {a, b:end, o:order});
  }
  for (const ar of doc.querySelectorAll("arrow[Tail3D][Head3D]")) {
    if (ar.closest("n")) continue;
    const [x1,y1] = coordinates(ar, "Tail3D"), [x2,y2] = coordinates(ar, "Head3D");
    arrows.push({x1:x1*2, y1:y1*2, x2:x2*2, y2:y2*2, style:"solid", above:"", below:""});
  }
  for (const t of doc.querySelectorAll("t[p]")) {
    if (t.closest("fragment")) continue;
    const [x,y] = coordinates(t, "p");
    texts.push({x:x*2, y:y*2, text:Array.from(t.querySelectorAll(":scope > s"), s => s.textContent).join("")});
  }
  return {doc, graph:{atoms, bonds, arrows, texts, sourceCdxml:source}};
}

function checkStereoLayout(before, after, doc, reflected) {
  const adjacency = before.atoms.map(() => []);
  for (const b of before.bonds) {
    adjacency[b.a].push(b.b);
    adjacency[b.b].push(b.a);
  }
  const orientation = (atoms, i, j, k) => {
    const [a,b,c] = [atoms[i], atoms[j], atoms[k]];
    const cross = (b.x-a.x)*(c.y-a.y) - (b.y-a.y)*(c.x-a.x);
    return Math.abs(cross) < 1e-6 ? 0 : Math.sign(cross);
  };
  const verify = (i,j,k) => {
    const mirror = [i,j,k].every(index => reflected.has(before.atoms[index].sourceId));
    if (orientation(before.atoms,i,j,k) * (mirror ? -1 : 1) !== orientation(after.atoms,i,j,k)) {
      throw new Error("This move changes stereo geometry. Undo it or edit the original in ChemDraw.");
    }
  };
  const stereoCenters = new Set();
  const byId = new Map(before.atoms.map((a,i) => [a.sourceId,i]));
  for (const b of doc.querySelectorAll("fragment > b[Display]")) {
    if (!/(wedge|hash|bold)/i.test(b.getAttribute("Display"))) continue;
    for (const attr of ["B","E"]) {
      const i = byId.get(b.getAttribute(attr));
      if (i !== undefined) stereoCenters.add(i);
    }
  }
  for (const center of stereoCenters) {
    const adjacent = adjacency[center];
    for (let j=0; j<adjacent.length; j++) {
      for (let k=j+1; k<adjacent.length; k++) verify(center, adjacent[j], adjacent[k]);
    }
  }
  for (const bond of before.bonds.filter(b => b.o === 2)) {
    for (const side of adjacency[bond.a]) if (side !== bond.b) verify(bond.a, bond.b, side);
    for (const side of adjacency[bond.b]) if (side !== bond.a) verify(bond.a, bond.b, side);
  }
}

function exportStudioSource(g) {
  const {doc, graph} = parseStudioCdxml(g.sourceCdxml);
  const baseline = normalizeGraph(graph);
  const noMatch = () => { throw new Error("This edit cannot be applied to the source CDXML. Undo it or edit the original in ChemDraw."); };
  const canonical = (key, value) => value && typeof value === "object" && !Array.isArray(value)
    ? Object.fromEntries(Object.keys(value).sort().map(k => [k, value[k]])) : value;
  const same = (a,b) => JSON.stringify(a, canonical) === JSON.stringify(b, canonical);
  for (const key of ["arrows","texts","pluses","curved","brackets","ring_fills","circles","spokes","arom_circles"]) {
    if (!same(g[key], baseline[key])) noMatch();
  }
  const withoutPosition = ({x, y, ...properties}) => properties;
  const reflected = new Set(g.reflectedSourceIds || []);
  const bothReflected = b => reflected.has(baseline.atoms[b.a].sourceId) && reflected.has(baseline.atoms[b.b].sourceId);
  const expectedBonds = baseline.bonds.map(b => bothReflected(b) && (b.o === 4 || b.o === 5) ? {...b, o:9-b.o} : b);
  if (!same(g.atoms.map(withoutPosition), baseline.atoms.map(withoutPosition))
      || !same(g.bonds, expectedBonds)) return editSimpleFragment(doc, baseline, g);
  const nodes = new Map(Array.from(doc.querySelectorAll("fragment > n[id]"), n => [n.getAttribute("id"),n]));
  let changed = false;
  for (let i=0; i<g.atoms.length; i++) {
    const {x, y, sourceId} = g.atoms[i];
    const {x:oldX, y:oldY} = baseline.atoms[i];
    if (x === oldX && y === oldY) continue;
    const node = nodes.get(sourceId);
    if (!Number.isFinite(x) || !Number.isFinite(y) || node.querySelector("fragment") || node.hasAttribute("xyz")) noMatch();
    const dx = (x-oldX)/2, dy = (y-oldY)/2;
    for (const item of [node, ...node.querySelectorAll(":scope > t")]) {
      shiftCoordinates(item, dx, dy);
    }
    // A fragment boundary is derived from all its nodes. Clear it after a
    // move so ChemDraw also accounts for labels and positions outside it.
    node.parentElement.removeAttribute("BoundingBox");
    changed = true;
  }
  const opposite = {WedgeBegin:"WedgedHashBegin", WedgedHashBegin:"WedgeBegin",
                    WedgeEnd:"WedgedHashEnd", WedgedHashEnd:"WedgeEnd"};
  for (const bond of doc.querySelectorAll("fragment > b[Display]")) {
    if (!reflected.has(bond.getAttribute("B")) || !reflected.has(bond.getAttribute("E"))) continue;
    const display = bond.getAttribute("Display");
    if (opposite[display]) { bond.setAttribute("Display", opposite[display]); changed = true; }
    else if (!["Solid", "Wavy"].includes(display)) noMatch();
  }
  if (!changed) return g.sourceCdxml;
  checkStereoLayout(baseline, g, doc, reflected);
  return new XMLSerializer().serializeToString(doc);
}

function inSmallRing(adjacent, {a, b}) {
  // Rings smaller than eight cannot have a separately assigned E/Z double
  // bond here. Permit ordinary edits to Kekule depictions of aromatic rings.
  let frontier = [a];
  const seen = new Set([a]);
  for (let depth = 0; depth < 6; depth++) {
    const next = [];
    for (const u of frontier) {
      for (const v of adjacent[u]) {
        if (u === a && v === b) continue;
        if (v === b) return true;
        if (!seen.has(v)) { next.push(v); seen.add(v); }
      }
    }
    frontier = next;
  }
  return false;
}

function editSimpleFragment(doc, before, g) {
  const refuse = () => { throw new Error("This edit needs ChemDraw to preserve the original objects. Undo the change or edit the source in ChemDraw."); };
  const fragment = doc.querySelector("page > fragment");
  if (!fragment || doc.querySelectorAll("page").length !== 1 || fragment.parentElement.children.length !== 1) refuse();
  const allowed = (node, names) => Array.from(node.attributes).every(attr => names.includes(attr.name));
  if (!allowed(fragment, ["id","Z","BoundingBox"])) refuse();
  const originals = new Map(), originalBonds = new Map(), usedIds = new Set();
  const key = (a,b) => [a,b].sort().join(":");
  for (const item of doc.querySelectorAll("[id]")) usedIds.add(item.getAttribute("id"));
  let next = 1;
  const freshId = () => { while (usedIds.has(String(next))) ++next; return String(next++); };
  function plainElementLabel(node) {
    const z = Number(node.getAttribute("Element") || 6);
    const symbol = ELEMENT_SYMBOLS[z], h = "H[0-9]*";
    const printed = Array.from(node.children, child => child.textContent.trim()).join("");
    return !printed || new RegExp("^(?:" + symbol + "(?:" + h + ")?|(?:" + h + ")?" + symbol + ")$").test(printed);
  }
  for (const item of fragment.children) {
    if (item.tagName === "n") {
      if (!allowed(item, ["id","Z","p","Element","Isotope","Charge","NumHydrogens","NeedsClean"])
          || !item.hasAttribute("id") || !item.hasAttribute("p")
          || Array.from(item.children).some(child => child.tagName !== "t") || !plainElementLabel(item)) refuse();
      originals.set(item.getAttribute("id"), item);
    } else if (item.tagName === "b") {
      if (!allowed(item, ["id","Z","B","E","Order","Display","DoublePosition"])
          || !["1","2","3"].includes(item.getAttribute("Order") || "1")
          || !["","Solid","WedgeBegin","WedgeEnd","WedgedHashBegin","WedgedHashEnd","Wavy"].includes(item.getAttribute("Display") || "")) refuse();
      originalBonds.set(key(item.getAttribute("B"), item.getAttribute("E")), item);
    } else refuse();
  }
  // A drawing containing stereo is editable by coordinate patch, with a geometry check.
  // A connectivity change can alter stereo assignments beyond the touched bond.
  const adjacent = before.atoms.map(() => []);
  for (const bond of before.bonds) {
    adjacent[bond.a].push(bond.b); adjacent[bond.b].push(bond.a);
  }
  if (before.bonds.some(b => b.o >= 4 || (b.o === 2 && adjacent[b.a].length > 1
      && adjacent[b.b].length > 1 && !inSmallRing(adjacent, b)))) refuse();
  const ids = [], kept = new Set(), changedValence = new Set();
  for (const a of g.atoms) {
    if (Object.keys(a).some(k => !["sourceId","s","x","y","chg","iso","h","hEnv"].includes(k))
        || !ELEM_Z[a.s] || !Number.isFinite(a.x) || !Number.isFinite(a.y)) refuse();
    const old = originals.get(a.sourceId);
    const id = old && !kept.has(a.sourceId) ? a.sourceId : freshId();
    const n = id === a.sourceId ? old : doc.createElement("n");
    ids.push(id); kept.add(id);
    if (!n.parentElement) fragment.appendChild(n);
    n.setAttribute("id", id);
    const p = (a.x/2) + " " + (a.y/2);
    if (old && n === old) {
      const [x,y] = n.getAttribute("p").trim().split(/\s+/).map(Number);
      if (x !== a.x/2 || y !== a.y/2) {
        for (const label of n.children) shiftCoordinates(label, a.x/2-x, a.y/2-y);
      }
    }
    n.setAttribute("p", p);
    if (Number(n.getAttribute("Element") || 6) !== ELEM_Z[a.s] || Number(n.getAttribute("Charge") || 0) !== (a.chg || 0)) {
      changedValence.add(id);
    }
    for (const [attr, value, implicit] of [["Element", ELEM_Z[a.s], 6],["Isotope", a.iso || 0, 0],["Charge", a.chg || 0, 0]]) {
      if (Number(n.getAttribute(attr) || implicit) !== value) n.setAttribute(attr, String(value));
    }
  }
  for (const [id, n] of originals) if (!kept.has(id)) n.remove();
  const seen = new Set();
  for (const b of g.bonds) {
    const a = ids[b.a], e = ids[b.b], pair = key(a,e);
    if (!a || !e || a === e || seen.has(pair) || Object.keys(b).some(k => !["a","b","o"].includes(k))
        || ![1,2,3,4,5,6].includes(b.o)) refuse();
    seen.add(pair);
    let edge = originalBonds.get(pair);
    const order = b.o > 3 ? 1 : b.o;
    if (!edge || Number(edge.getAttribute("Order") || 1) !== order) {
      changedValence.add(a); changedValence.add(e);
    }
    if (!edge) {
      edge = doc.createElement("b"); edge.setAttribute("id", freshId()); fragment.appendChild(edge);
    }
    edge.setAttribute("B", a); edge.setAttribute("E", e); edge.setAttribute("Order", String(order));
    const display = b.ez ? "Wavy" : {4:"WedgeBegin",5:"WedgedHashBegin",6:"Wavy"}[b.o];
    if (display) edge.setAttribute("Display", display); else edge.removeAttribute("Display");
  }
  for (const [pair, edge] of originalBonds) {
    if (seen.has(pair)) continue;
    changedValence.add(edge.getAttribute("B")); changedValence.add(edge.getAttribute("E")); edge.remove();
  }
  for (const id of changedValence) {
    const node = originals.get(id);
    if (!node) continue;
    node.removeAttribute("NumHydrogens");
    for (const label of Array.from(node.children)) label.remove();
  }
  // ChemDraw recomputes a fragment's bounds from its children.
  fragment.removeAttribute("BoundingBox");
  return new XMLSerializer().serializeToString(doc);
}

function shiftCoordinates(item, dx, dy) {
  for (const attr of ["p","BoundingBox"]) {
    if (!item.hasAttribute(attr)) continue;
    const moved = item.getAttribute(attr).trim().split(/\s+/).map((n,k) =>
      Number((Number(n) + (k % 2 ? dy : dx)).toFixed(6)));
    item.setAttribute(attr, moved.join(" "));
  }
}
