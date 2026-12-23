# 🗂️ Compact Text Syntax Reference

Write a reaction as a line of text with named structures, arrows and conditions, then render it as editable CDXML. Try the example below or open a complete [single-step source](showcase/29_compact_syntax_linear.txt) and its [ChemDraw preview](showcase/29_compact_syntax_linear.png). The [YAML reference](YAML_SYNTAX.md) describes the same renderer’s structured input.

```text
ArBr: {Brc1ncnc2sccc12}
Morph: {C1COCCN1}

ArBr + Morph --> Product{c1nc(N2CCOCC2)c2ccsc2n1} (72%)
  above: Morph
  below: "Pd2(dba)3", "BINAP", "Cs2CO3", "toluene, 110 °C, 16 h"
```

Files use `.txt`, `.scheme`, or `.rxn` extension and are rendered the same way as YAML:

```bash
cdxml-render scheme.txt -o scheme.cdxml
```

## <a id="structure-definitions"></a>⚛️ Structure Definitions

Define structures by ID with a SMILES in curly braces:

```text
ArBr: {Brc1ncnc2sccc12}
Morph: {C1COCCN1}
Product: {c1nc(N2CCOCC2)c2ccsc2n1}
```

**Name resolution** (looked up via reagent database or PubChem):
```text
catalyst: name "Pd2(dba)3"
```

**File reference:**
```text
reference: file "path/to/structure.cdxml"
```

**Compound labels** (displayed below the structure):
```text
ArBr: {Brc1ncnc2sccc12} label "1"
```

Or use quoted IDs — they automatically become labels:
```text
"1"{Brc1ncnc2sccc12}
```

## <a id="reaction-chain"></a>🧭 Reaction Chain

The core of every scheme is the reaction chain — a line containing at least one arrow:

```text
ArBr + Morph --> Product
```

### Arrow Types

| Arrow | Style | Description |
|-------|-------|-------------|
| `-->` | Solid | Normal reaction arrow |
| `..>` | Dashed | Tentative or unproven step |
| `<=>` | Reversible | Equilibrium arrow (two half-headed shafts) |
| `<->` | Resonance | Double-headed arrow between resonance forms |
| `X>` | Failed | Reaction did not work (X overlay) |

### Multi-Step Chains

Chain multiple steps on one line:

```text
A --> B --> C --> Product (80%)
```

This creates 3 separate steps. The renderer draws shared intermediates once.

The steps can also stand on separate lines, in any order. Indented condition lines then belong to the reaction above them:

```text
A + X --> B
  above: "Pd(PPh3)4"
B + Y --> C + Z
```

The route (linear, convergent, divergent or a cycle) is read from the shared IDs. A catalytic cycle with entering and leaving species has to be written this way.

### Inline Structure Definitions

Define structures directly in the chain:

```text
"1"{Brc1ccc2ccccc2n1} --> "2"{c1ccc2nc(N3CCOCC3)ccc2c1}
```

Each `ID{SMILES}` pair defines the structure inline. Quoted IDs like `"1"` also set the compound label.

### Yield

Add yield in parentheses at the end of the last product:

```text
A + B --> Product (72%)
A + B --> Product (1.60 g, 72% yield)
```

## <a id="condition-blocks"></a>⚗️ Condition Blocks

Indented lines after the reaction chain specify conditions for each step.

### Below-Arrow Text

```text
A + B --> Product
  below: "Cs2CO3 (2 eq.)", "Dioxane, 110 °C, 24 h"
```

Multiple items are comma-separated. Each becomes a separate line of text below the arrow.

### Above-Arrow Structures and Text

```text
A --> Product
  above: Morph, "1.2 eq."
  below: "Pd2(dba)3", "BINAP", "Cs2CO3"
```

Bare IDs (like `Morph`) are drawn as structures. Quoted strings are rendered as text.

You can define structures inline in the above block:

```text
  above: catalyst{c1ccc(P(c2ccccc2)c2ccccc2)cc1}
```

### Step-Indexed Conditions

For multi-step chains, target conditions to specific steps:

```text
A --> B --> C --> Product

step 1:
  below: "NBS (1.1 eq)", "DMF, 0 °C, 2 h"

step 2:
  below: "PhB(OH)2, Pd(dppf)Cl2", "K2CO3, dioxane/H2O, 80 °C"

step 3:
  below: "H2, Pd/C", "MeOH, RT, 4 h"
```

Or use bracket notation:

```text
  [1] below: "conditions for step 1"
  [2] below: "conditions for step 2"
```

## <a id="run-arrows"></a>📐 Run Arrows

Show starting material mass and product yield:

```text
A --> Product
  run: "2.15 g" -> "1.60 g, 72% yield"
```

Step-indexed for multi-step:

```text
  run[1]: "2.15 g" -> "1.60 g, 72% yield"
  run[2]: "1.25 g" -> "600 mg, 44% yield"
```

## <a id="directives"></a>🗂️ Directives

Lines starting with `@` set scheme-level options:

| Directive | Example | Description |
|-----------|---------|-------------|
| `@layout` | `@layout sequential` | Layout pattern |
| `@wrap` | `@wrap serpentine` | Wrapping mode |
| `@steps_per_row` | `@steps_per_row 3` | Steps per row |
| `@max_row_width` | `@max_row_width 504` | Widest allowed row in points; picks steps per row when `@steps_per_row` is not given |
| `@title` | `@title "My Synthesis"` | Scheme title |
| `@conditions` | (block) | Letter condition definitions |

### Layout Values

| Value | Description |
|-------|-------------|
| `linear` | Single-step (default) |
| `sequential` | Multi-step chain (auto-detected if >1 step) |
| `divergent` | One SM → multiple products |
| `stacked-rows` | Independent rows |
| `serpentine` | Zigzag rows |

Layout is auto-detected if not specified: multi-step chains default to `sequential`, single-step to `linear`.

## <a id="letter-conditions"></a>⚗️ Letter Conditions

Define conditions once and reference them by letter on each arrow:

```text
@conditions
(a) "Pd2(dba)3, BINAP, Cs2CO3, toluene, 110 °C, 16 h"
(b) "NBS, DMF, 0 °C, 2 h"
(c) "PhB(OH)2, Pd(dppf)Cl2, K2CO3, dioxane/H2O, 80 °C"

A -->|a| B -->|b| C -->|c| Product
```

The letter in `|...|` after the arrow inserts the corresponding condition text below that arrow. This keeps the reaction chain concise when conditions are long.

## <a id="complete-examples"></a>💡 Complete Examples

### Single-Step Buchwald Coupling

```text
@layout linear

"1"{Brc1ccc2ccccc2n1} --> "2"{c1ccc2nc(N3CCOCC3)ccc2c1}

step 1:
  below: "morpholine (1.2 eq)", "Pd2(dba)3 (5 mol%)", "rac-BINAP (10 mol%)", "Cs2CO3 (2.0 eq)", "1,4-dioxane", "reflux, 24 h"
```

### Three-Step Sequential Synthesis

```text
@layout sequential

"1"{Brc1ccc2ccccc2n1} --> "2"{c1ccc2nc(N3CCOCC3)ccc2c1} --> "3"{Brc1cc2ccccc2nc1N1CCOCC1} --> "4"{c1ccc(-c2cc3ccccc3nc2N2CCOCC2)cc1}

step 1:
  below: "morpholine (1.2 eq)", "Pd2(dba)3, BINAP", "Cs2CO3, dioxane, reflux"

step 2:
  below: "NBS (1.1 eq)", "DMF, 0 °C, 2 h"

step 3:
  below: "PhB(OH)2, Pd(dppf)Cl2", "K2CO3, dioxane/H2O, 80 °C"
```

### With Run Arrows

```text
ArBr: {Brc1ncnc2sccc12}
Product: {c1nc(N2CCOCC2)c2ccsc2n1}

ArBr --> Product (72%)
  above: Morph{C1COCCN1}
  below: "Pd2(dba)3 (0.05 eq.)", "rac-BINAP (0.1 eq.)", "Cs2CO3 (2 eq.)", "Dioxane, 105 °C, 24 h"
  run: "2.15 g" -> "1.60 g, 72% yield"
```

## <a id="text-formatting"></a>📐 Text Formatting

Same automatic formatting as YAML — subscripts in chemical formulas and italic IUPAC prefixes are handled automatically from plain text input.

## <a id="more-examples"></a>💡 More Examples

See `experiments/scheme_dsl/showcase/` for 30 working examples. Files 29 and 30 use compact syntax; the rest use YAML (both produce equivalent output).
