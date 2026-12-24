"""Reaction outcomes shared by the name and atom-index editors."""
from collections import Counter

from rdkit import Chem
from rdkit.Chem import rdChemReactions

from .chemistry_semantics import carry_stereo, settle_stereo, stereo_smiles


def _spectators(source, products, index):
    """Keep disconnected counterions of a one-component SMARTS match."""
    if len(Chem.GetMolFrags(source)) == 1:
        return []
    used = {a.GetIntProp('react_atom_idx') for p in products for a in p.GetAtoms()
            if a.HasProp('react_atom_idx') and a.GetIntProp('react_idx') == index}
    if not used:
        raise ValueError('For a salt, map a reactant atom into the product to identify the edited component.')
    indices = []
    fragments = Chem.GetMolFrags(source, asMols=True, fragsMolAtomMapping=indices)
    return [mol for mol, atoms in zip(fragments, indices) if used.isdisjoint(atoms)]


def reaction_products(smarts, reactants, *, priority=()):
    """One record per distinct outcome, keeping the product order specified by the template."""
    if not isinstance(smarts, str):
        raise ValueError('smarts must be a reaction SMARTS string')
    try:
        rxn = rdChemReactions.ReactionFromSmarts(smarts)
    except (ValueError, RuntimeError) as exc:
        raise ValueError(f'Invalid reaction SMARTS: {exc}') from None
    if not rxn or not rxn.GetNumProductTemplates():
        raise ValueError('Reaction SMARTS needs a product after >>')
    if rxn.GetNumReactantTemplates() != len(reactants):
        raise ValueError('Use a single reactant SMARTS or a named reaction with a reagent.')
    try:
        sets = rxn.RunReactants(reactants)
        if not sets and len(reactants) == 2:
            reactants = reactants[::-1]
            sets = rxn.RunReactants(reactants)
    except (RuntimeError, ValueError) as exc:
        raise ValueError(f'Check the reaction SMARTS and atom maps: {exc}') from None
    if not sets:
        return []

    # Template order is significant for arbitrary SMARTS. For named halide
    # substitutions prefer the usual leaving group and retain every other site.
    unique = {}
    for products in sets:
        spectators = [fragment for i, source in enumerate(reactants)
                      for fragment in _spectators(source, products, i)]
        outcome = []
        try:
            for prod in products:
                Chem.SanitizeMol(prod)
                if len(reactants) == 1:
                    prod = carry_stereo(reactants[0], prod)
                settle_stereo(prod)
                if not outcome:
                    for fragment in spectators:
                        prod = Chem.CombineMols(prod, fragment)
                smiles = stereo_smiles(prod)
                if not smiles or Chem.MolFromSmiles(smiles) is None:
                    raise ValueError('Invalid product')
                outcome.append(smiles)
        except (RuntimeError, ValueError):
            continue  # Never return half of an invalid product set.
        counts = Counter(a.GetSymbol() for p in products for a in p.GetAtoms())
        unique[tuple(outcome)] = tuple(counts[elem] for elem in priority)
    if not unique:
        raise ValueError('Reaction produced no valid products. Check product valences and atom maps.')
    if len(reactants) == 1 and len(unique) > 1 and (stereo_smiles(reactants[0]),) in unique:
        del unique[(stereo_smiles(reactants[0]),)]
    return [dict(smiles=main, **({'coproducts': rest} if rest else {}))
            for main, *rest in sorted(unique, key=unique.get)]


def product_report(products):
    """Expose distinct matches separately from fragments produced together."""
    report = {'product_count': len(products)}
    warnings = []
    if len(products) > 1:
        report['alternative_products'] = products[1:]
        warnings.append(f'The pattern matches at several sites and gives {len(products)} different products. '
                        'Check alternative_products before accepting the selected site.')
    if products[0].get('coproducts'):
        report['coproducts'] = products[0]['coproducts']
        warnings.append('The selected match also gives coproducts: ' + ', '.join(report['coproducts']))
    if warnings:
        report['warnings'] = warnings
    return report
