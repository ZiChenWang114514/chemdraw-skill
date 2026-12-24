"""Measured page layout and native editable compound groups."""
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import math
import re
from xml.etree import ElementTree as ET
from PIL import ImageFont
from rdkit import Chem
from rdkit.Chem import rdDepictor, rdFMCS
from ..cdxml_utils import crossing_issues, label_issues
from ..chemdraw.style_presets import _POINT_ATTRIBUTES, _scaled
from ..chemistry_diff import depict_on
from ..chemistry_semantics import (
    component_inventory, mol_from_smiles, open_geometry_notes, read_molecules, semantic_key,
)
from ..constants import ACS_BOND_LENGTH
from ..depiction_geometry import Skeleton
from ..mcp_runtime.figure_tools import compose_chemical_figure, _move
from ..postconditions import is_transition_metal
from ..render import declash, renderer
from ..render.group_labels import collapse_groups
from ..render.depiction import UNEVEN, lay_out, positions
from ..text_formatting import drawn_text, normalize_condition_text, styled_runs
from .data import field_text, write_json


def style_settings(spec):
    style = {'width_mm':180, 'height_mm':240, 'font_size':8, 'bond_length':14.4,
             'font':'Arial', **spec.get('style',{})}
    if not 60 <= float(style['width_mm']) <= 400 or not 60 <= float(style['height_mm']) <= 500:
        raise ValueError('Figure width/height must be 60..400 / 60..500 mm')
    if not 7 <= float(style['font_size']) <= 24 or not 10 <= float(style['bond_length']) <= 40:
        raise ValueError('Use 7..24 pt text and 10..40 pt bonds')
    return style


def font_for(style, size=None):
    return _font(style.get('font','Arial'), round(float(size or style['font_size'])*8))


@lru_cache(maxsize=64)
def _font(name, pixels):
    """The installed font, or a stand-in; looking it up walks the font folders."""
    for candidate in (name+'.ttf', name.lower()+'.ttf', 'DejaVuSans.ttf'):
        try:
            return ImageFont.truetype(candidate, pixels)
        except OSError:
            pass
    return ImageFont.load_default()


def text_width(value, style, size=None):
    font = font_for(style,size)
    return max((font.getlength(line)/8 for line in str(value).splitlines()), default=0)


def wrap(value, width, style):
    """Break lines at spaces; only a single word wider than the line is broken inside."""
    def too_wide(text): return text_width(drawn_text(text),style)>width
    lines=[]
    for paragraph in str(value).split('\n'):
        line=''
        # Marked-up text such as ^{a, b} is one word.
        for word in re.findall(r'(?:[\^_!]\{[^{}]*\}|\S)+',paragraph):
            candidate=f'{line} {word}' if line else word
            if not too_wide(candidate): line=candidate; continue
            if line: lines.append(line); line=''
            while too_wide(word) and '{' not in word:
                cut=next((n for n in range(len(word)-1,1,-1) if not too_wide(word[:n])),1)
                lines.append(word[:cut]); word=word[cut:]
                if len(word)<2: break
            line=word
        lines.append(line)
    return '\n'.join(lines)


def fragment_mol(fragment):
    molecules=read_molecules('<CDXML><page>'+ET.tostring(fragment,encoding='unicode')+'</page></CDXML>')
    mol=molecules[0]
    for other in molecules[1:]: mol=Chem.CombineMols(mol,other)
    return mol


def node_text(node):
    return ''.join(s.text or '' for s in node.iter('s')) if node is not None else ''


def _depict(mol):
    """The clearest layout, turned the little it takes for the bonds to run at multiples of 30 degrees."""
    lay_out(mol,renderer._trial_fragment)
    rdDepictor.StraightenDepiction(mol,minimizeRotation=True)


def _clashes(mol):
    """How badly a depiction runs into itself: the penalty of its skeleton and of its labels; infinite when
    the coordinates no longer read back as the molecule (a double bond turned over)."""
    try:
        labels=declash._measure(renderer._trial_fragment(mol))[0]
    except ValueError:
        return math.inf
    return Skeleton.of(mol).measure(positions(mol)).penalty+declash.CLASH*labels


def _laid_on_core(mol, reference, pairs):
    """``mol``'s own depiction turned (by 30 degree steps) and flipped to lie on the reference's core."""
    target=[declash._xy(reference)[i] for i,_ in pairs]
    middle=[sum(v)/len(target) for v in zip(*target)]
    best=None
    for mirror in (False,True):
        for angle in range(0,360,30):
            trial=declash._turned(mol,angle,mirror)
            core=[declash._xy(trial)[j] for _,j in pairs]
            dx,dy=(m-sum(v)/len(core) for m,v in zip(middle,zip(*core)))
            error=sum((x+dx-a)**2+(y+dy-b)**2 for (x,y),(a,b) in zip(core,target))
            if best is None or error<best[0]-1e-3: best=(error,trial,dx,dy)
    _,trial,dx,dy=best
    conf=trial.GetConformer()
    for i,(x,y) in enumerate(declash._xy(trial)): conf.SetAtomPosition(i,(x+dx,y+dy,0.0))
    return trial


def molecule_coordinates(mol, bond_length, reference=None, core=None):
    """``mol`` laid on ``reference`` by their common skeleton: ``core`` when it is known, or else searched for."""
    mol=Chem.Mol(mol)
    warning=None
    if reference is not None:
        query=core or _skeleton([reference,mol])
        if query is None:
            _depict(mol)
            warning='No usable common core; independently depicted'
        else:
            pairs=list(zip(reference.GetSubstructMatch(query),mol.GetSubstructMatch(query)))
            if not depict_on(mol,reference,pairs):
                _depict(mol)
                warning='The common core differs in E/Z; independently depicted'
            elif _clashes(mol)>UNEVEN:
                # The core's position forces parts together: keep the structure's own depiction if it is cleaner.
                free=Chem.Mol(mol); _depict(free)
                laid=_laid_on_core(free,reference,pairs)
                mol=min(enumerate((mol,laid,free)),key=lambda c:(round(_clashes(c[1]),1),c[0]))[1]
    else:
        _depict(mol)
    return mol,_scaled_points(renderer.placed_atoms(mol)[0],mol,bond_length),warning


def _skeleton(mols, share=1.0, seconds=3):
    mcs=rdFMCS.FindMCS(mols,timeout=seconds,threshold=share,ringMatchesRingOnly=True,completeRingsOnly=True)
    return None if mcs.canceled or mcs.numAtoms<3 else Chem.MolFromSmarts(mcs.smartsString)


def common_core(mols, share=1.0, seconds=3):
    """The skeleton that at least ``share`` of the structures have, as a query, or None when it has no ring."""
    mols=[m for m in mols if m is not None]
    query=_skeleton(mols,share,seconds) if len(mols)>1 else None
    if query is None: return None
    Chem.FastFindRings(query)
    return query if query.GetRingInfo().NumRings() else None


def _scaled_points(atoms, mol, bond_length):
    """The places of ``mol``'s atoms in atom dicts at ACS geometry, at another bond length."""
    scale=float(bond_length)/ACS_BOND_LENGTH
    return [(a['x']*scale,a['y']*scale) for a in atoms[:mol.GetNumAtoms()]]


def _is_complex(mol, record):
    return bool(record.get('complex')) or any(is_transition_metal(a) and a.GetDegree() for a in mol.GetAtoms())


def complex_coordinates(mol, record, bond_length):
    """A metal complex as schemes and structure grids draw it: its isomer, eta-n rings and ligand labels kept."""
    options=record.get('complex') or {}
    atoms,bonds=renderer._smiles_to_fragment_data(record['smiles'],0.0,0.0,geometry=options.get('geometry'),
                                                  hapto=options.get('hapto',()),ligand_labels=options.get('ligand_labels',()))
    renderer.show_metal_bonds(atoms,bonds)
    return _scaled_points(atoms,mol,bond_length)


def formula_runs(value):
    """Text as composer runs, styled by the shared rules of text_formatting."""
    faces={'2':{'italic':True},'32':{'subscript':True},'64':{'superscript':True}}
    return [{'text':chunk,**faces.get(face,{})} for chunk,face in styled_runs(value)] or [{'text':''}]


def drawn_extent(mol, xy, groups, bond_length):
    """The points that stay in sight when ``groups`` (of a contraction plan) are written as labels."""
    if not groups: return xy
    scale=float(bond_length)/ACS_BOND_LENGTH
    atoms=[{'index':a.GetIdx(),'symbol':a.GetSymbol(),'x':x/scale,'y':y/scale} for a,(x,y) in zip(mol.GetAtoms(),xy)]
    collapse_groups(atoms,[{'atom1':b.GetBeginAtomIdx(),'atom2':b.GetEndAtomIdx()} for b in mol.GetBonds()],groups)
    return [(a['x']*scale,a['y']*scale) for a in atoms]


def prepare(records,spec,contracted=None):
    style=style_settings(spec); size=style['font_size']
    usable=style['width_mm']*72/25.4-32
    # A narrow column still takes three small structures side by side.
    least=min(100,(usable-2*GAP)/3)
    refs={}; prepared=[]; warnings=[]; first=None
    by_id={r['compound_id']:r for r in records}
    for record in records:
        group=record['group']; ref_id=spec.get('core_by_group',{}).get(group)
        if group not in refs and ref_id:
            if ref_id not in by_id: raise ValueError(f'Unknown reference compound: {ref_id}')
            ref=mol_from_smiles(by_id[ref_id]['smiles'])
            if _is_complex(ref,by_id[ref_id]): refs[group]=None
            else: _depict(ref); refs[group]=ref
        mol=mol_from_smiles(record['smiles']); warning=None
        # One skeleton faces one way down the whole figure: the first of a group is laid on the first of all, and
        # the rest on the first of their group, with which they share more. A second is enough for ordinary scopes.
        core=common_core([first,mol],seconds=1) if group not in refs and first is not None else None
        if _is_complex(mol,record): xy=complex_coordinates(mol,record,style['bond_length'])
        else:
            mol,xy,warning=molecule_coordinates(mol,style['bond_length'],first if core else refs.get(group),core)
            if core: warning=None  # it is the reference of its group either way
            refs.setdefault(group,mol)
            first=first or refs[group]
        for message in (*filter(None,[warning]),*open_geometry_notes(record['smiles'])):
            warnings.append({'compound_id':record['compound_id'],'message':message})
        xs,ys=zip(*drawn_extent(mol,xy,(contracted or {}).get(record['compound_id']),style['bond_length'])); molecule_width=max(xs)-min(xs)+size*LABEL_ROOM
        if molecule_width>usable:
            raise ValueError(f"Structure {record['compound_id']} exceeds figure width at requested bond length")
        texts={'label':record['label'],**{f['column']:field_text(record,f) for f in spec.get('fields',[])}}
        width=max(least,molecule_width,min(usable,max(text_width(drawn_text(v),style)+16 for v in texts.values())))
        width=min(width,usable)
        texts={k:wrap(v,width-12,style) for k,v in texts.items()}
        # Centred on x; y stays in the depiction's frame, so aligned cores line up along a row.
        middle=(max(xs)+min(xs))/2
        coords=[[x-middle,y] for x,y in xy]
        prepared.append({'input':record,'coords':coords,'texts':texts,'width':width,'top':min(ys),'bottom':max(ys),
                         'text_height':sum((v.count('\n')+1)*size*LINE for v in texts.values())})
    return prepared,warnings


LINE=1.45  # line spacing under a structure, in text heights
GAP=12     # between columns and between rows, pt
LABEL_ROOM=2.4  # for the atom labels at both ends of a structure, in text heights; as bounds() measures them


def grid_rows(groups, usable):
    """Rows of [(item, first column, columns taken)] on the grid that needs the fewest rows.

    One grid serves every group, so the columns line up down the page. An item wider
    than a column takes as many as it needs, but at most a quarter of the items may,
    or there would be no columns to see.
    """
    best=None
    for count in range(1,13):
        pitch=(usable+GAP)/count
        wide=sum(item['width']+GAP>pitch+1e-6 for items in groups for item in items)
        if count>1 and wide*4>sum(map(len,groups)): break
        layout=[]
        for items in groups:
            rows=[[]]; column=0
            for item in items:
                span=min(count,math.ceil((item['width']+GAP)/pitch-1e-6))
                if column+span>count: rows.append([]); column=0
                rows[-1].append((item,column,span)); column+=span
            layout.append(rows)
        total=sum(len(rows) for rows in layout)
        if best is None or total<best[0]: best=(total,pitch,layout)
    return best[1],best[2]


def placed_rows(groups, usable):
    """Per group, rows of (item, centre x): on the common grid, or by actual widths when a grid would
    leave one column although neighbours fit side by side."""
    pitch,layout=grid_rows(groups,usable)
    if pitch<usable:
        return [[[(item,column*pitch+(span*pitch-GAP)/2) for item,column,span in row] for row in rows]
                for rows in layout]
    placed=[]
    for items in groups:
        rows=[[]]
        for item in items:
            if rows[-1] and sum(i['width']+GAP/2 for i in rows[-1])+item['width']>usable: rows.append([])
            rows[-1].append(item)
        placed.append([])
        for row in rows:
            spare=(usable-sum(i['width'] for i in row))/len(row); left=0; placed[-1].append([])
            for item in row:
                placed[-1][-1].append((item,left+(spare+item['width'])/2)); left+=spare+item['width']
    return placed


HEADER_MIN_TEXT=5  # a general reaction is scaled to the page until its smallest text is this size, pt


def header_scale(header, usable, margins):
    """Factor that fits the general reaction to the page width; ValueError names the width it needs."""
    page=ET.fromstring(header).find('page')
    x1,_,x2,_=drawing_box(page)
    if x2-x1<=usable+.5: return 1.0
    least=min(1.0,HEADER_MIN_TEXT/min((float(s.get('size',10)) for s in page.iter('s')),default=10))
    if (x2-x1)*least>usable:
        needed=math.ceil(((x2-x1)*least+margins)*25.4/72)
        raise ValueError(f'The general reaction does not fit this page even with its text at {HEADER_MIN_TEXT} pt; '
                         f'set width_mm to {needed} or more, or shorten its condition lines')
    return usable/(x2-x1)


def place_header(root, page, header, width, top, scale=1.0):
    """Copy the drawing ``header`` (CDXML text) onto ``page``, centred, its top edge at ``top``."""
    from ..layout.scheme_merger import _merge_style_tables, _remap_element_ids
    source=ET.fromstring(header)
    if scale!=1:
        for node in source.find('page').iter():
            for name in _POINT_ATTRIBUTES:
                if node.get(name): node.set(name,_scaled(node.get(name),scale))
            if node.tag=='s': node.set('size',f"{float(node.get('size',10))*scale:.2f}")
    ids=[int(n.get('id')) for n in root.iter() if (n.get('id') or '').isdigit()]
    holder=ET.Element('page')
    holder.extend(deepcopy(list(source.find('page'))))
    _merge_style_tables(root,source,holder)
    _remap_element_ids(holder,{},max(ids,default=0)+1,max(ids,default=0)+1)
    x1,y1,x2,y2=drawing_box(source.find('page'))
    for node in list(holder):
        if node.tag!='scheme': _move(node,(width-(x1+x2))/2,top-y1)
        page.append(node)


def drawing_box(page):
    """Extent of what is drawn on a page, as the scheme's own width check measures it."""
    boxes=[list(map(float,n.get('BoundingBox').split())) for tag in ('fragment','arrow','t') for n in page.iter(tag)
           if n.get('BoundingBox')]
    if not boxes: raise ValueError('The reaction drawing is empty')
    return [min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes)]


def create_pages(records,spec,stage,start_index=0,finish=None,contracted=None):
    """Lay out ``records`` on new pages; ``finish(path, compound_ids)`` may restyle each saved page.

    ``contracted`` maps compound IDs to the groups that ``finish`` writes as labels, so that each
    structure gets the room it needs once they are.
    """
    style=style_settings(spec); prepared,warnings=prepare(records,spec,contracted)
    width=style['width_mm']*72/25.4; height=style['height_mm']*72/25.4
    margin=16; gap=GAP; size=style['font_size']; pages=[]; compounds={}
    # Keep first-occurrence group order, and preserve row order within each group.
    groups=list(dict.fromkeys(p['input']['group'] for p in prepared))
    layout=placed_rows([[p for p in prepared if p['input']['group']==group] for group in groups],width-2*margin)
    # The general reaction heads the first page of a new figure.
    header=spec.get('reaction_cdxml') if start_index==0 else None
    header_box=drawing_box(ET.fromstring(header).find('page')) if header else None
    scale=header_scale(header,width-2*margin,2*margin) if header else 1.0
    if scale<1:
        warnings.append({'compound_id':'General reaction','message':f'scaled to {scale:.0%} to fit the page width'})
    manifests=[]; current=None; y=0
    footer=normalize_condition_text('\n'.join(spec.get('footnotes',[])))
    footer=wrap(footer,width-2*margin,style) if footer else ''
    bottom=height-margin-((footer.count('\n')+1)*size*1.5+8 if footer else 0)
    def new_page():
        index=start_index+len(manifests)
        title=spec.get('title', 'Substrate scope' if spec.get('mode','scope')=='scope' else 'Structure–activity relationships')
        title=wrap(title,width-2*margin,style)
        conditions=wrap(normalize_condition_text(spec.get('conditions') or ''),width-2*margin,style)
        objects=[{'type':'text','id':'title','runs':formula_runs(title),'position':[margin,margin+size],'size':size}]
        top=margin+(title.count('\n')+1)*size*1.5+8
        if conditions:
            objects.append({'type':'text','id':'conditions','runs':formula_runs(conditions),'position':[margin,top+size],'size':size})
            top+=(conditions.count('\n')+1)*size*1.5+8
        foot=None
        if footer:
            foot={'type':'text','id':'footnotes','runs':formula_runs(footer),'position':[margin,bottom+size+8],'size':size}
            objects.append(foot)
        current={'index':index,'objects':objects,'entries':[],'footer':foot}
        if header and not manifests:
            current['header_top']=top
            top+=(header_box[3]-header_box[1])*scale+2*gap
        manifests.append(current)
        return current,top
    def heading(text):
        lines=wrap(text,width-2*margin,style)
        current['objects'].append({'type':'text','runs':formula_runs(lines),'position':[margin,y+size],'size':size})
        return (lines.count('\n')+1)*size*1.5+8
    for group,rows in zip(groups,layout):
        for number,row in enumerate(rows):
            up=min(p['top'] for p,_ in row); down=max(p['bottom'] for p,_ in row)
            text_top=down-up+size*4.25  # the first text baseline, clear of atom labels under the lowest atom
            row_height=text_top+max(p['text_height'] for p,_ in row)-size*LINE+size*.4
            title_room=size*1.5+8 if group and number==0 else 0
            if current is None or y+title_room+row_height>bottom:
                current,y=new_page()
                if group: y+=heading(group if number==0 else group+' (continued)')
            elif title_room: y+=heading(group)
            if y+row_height>bottom:
                raise ValueError(f"Compound {row[0][0]['input']['compound_id']} exceeds page height")
            for p,offset in row:
                centre=margin+offset
                key=f'c{len(compounds)}'; cid=p['input']['compound_id']
                current['objects'].append({'type':'molecule','id':key+'_mol','smiles':p['input']['smiles'],
                                           'coordinates':[[a+centre,b-up+size*2+y] for a,b in p['coords']],
                                           'multi_attachments':[{'metal_atom':metal,'ligand_atoms':list(ring)} for metal,ring
                                                                in (p['input'].get('complex') or {}).get('hapto',())]})
                ty=y+text_top
                for field,value in p['texts'].items():
                    # Compound numbers are bold, as the journal style sheets set them.
                    current['objects'].append({'type':'text','id':key+'_'+field,'position':[centre,ty],'size':size,'align':'Center',
                                               **({'runs':[{'text':value,'bold':True}]} if field=='label' else {'runs':formula_runs(value)})})
                    ty+=(value.count('\n')+1)*size*LINE
                entry={'key':key,'cid':cid,'bbox':[centre-p['width']/2,y,centre+p['width']/2,y+row_height]}
                current['entries'].append(entry)
                compounds[cid]={'input':p['input'],'page':current['index'],'bbox':entry['bbox'],
                                'display':{k:v if k=='label' else drawn_text(v) for k,v in p['texts'].items()},'locked':False}
            y+=row_height+gap
    stage=Path(stage)
    fixed_height='height_mm' in spec.get('style',{})
    full_height=height
    for page in manifests:
        height=full_height
        if not fixed_height and page['entries']:
            # A page with one row of compounds is not printed on a full sheet.
            content=max(entry['bbox'][3] for entry in page['entries'])
            if page['footer'] is not None:
                page['footer']['position']=[margin,content+gap+size]
                content+=gap+(footer.count('\n')+1)*size*1.5
            height=min(full_height,content+margin)
        page['height']=height
        name=f"page-{page['index']+1:03d}.cdxml"
        manifest=stage/f"page-{page['index']+1:03d}.manifest.json"
        write_json(manifest,{'style':{k:style[k] for k in ('font','font_size','bond_length','line_width','bold_width','hash_spacing','margin_width') if k in style},'objects':page['objects']})
        result=compose_chemical_figure(str(manifest),str(stage/name))
        tree=ET.parse(stage/name); root=tree.getroot(); native_page=root.find('page')
        root.set('BoundingBox',f'0 0 {width:g} {height:g}')
        native_page.set('BoundingBox',f'0 0 {width:g} {height:g}')
        native_page.set('WidthPages','1');native_page.set('HeightPages','1')
        ids=result['metadata']['object_ids']
        next_id=max(int(n.get('id','0')) for n in root.iter())+1
        for entry in page['entries']:
            record=compounds[entry['cid']]; key=entry['key']
            group=ET.SubElement(native_page,'group',{'id':str(next_id)});next_id+=1
            object_ids={'group':group.get('id'),'fragment':ids[key+'_mol'],'label':ids[key+'_label'],
                        'fields':{f['column']:ids[key+'_'+f['column']] for f in spec.get('fields',[])}}
            for oid in [object_ids['fragment'],object_ids['label'],*object_ids['fields'].values()]:
                node=next(n for n in native_page if n.get('id')==oid)
                native_page.remove(node);group.append(node)
            record['objects']=object_ids
            record['displayed_identity']=semantic_key(fragment_mol(group.find('fragment')))
        if 'header_top' in page: place_header(root,native_page,header,width,page['header_top'],scale)
        tree.write(stage/name,encoding='utf-8',xml_declaration=True)
        if finish: finish(stage/name,[entry['cid'] for entry in page['entries']])
        pages.append({'file':name,'width_pt':width,'height_pt':height,
                      **({'header_scale':scale} if 'header_top' in page else {})})
    return pages,compounds,warnings


def bounds(node, style):
    if node.tag=='t':
        coords=list(map(float,node.get('p','0 0').split()))
        size=max((float(s.get('size',style['font_size'])) for s in node.findall('s')),default=style['font_size'])
        text=node_text(node); width=text_width(text,style,size)
        left=coords[0]
        if node.get('Justification')=='Center': left-=width/2
        elif node.get('Justification')=='Right':left-=width
        return [left,coords[1]-size,left+width,coords[1]+max(0,text.count('\n'))*size*1.5+size*.3]
    points=[]
    for n in node.findall('n'):  # not the atoms a label such as PPh3 stands for
        if n.get('p'): points.append(list(map(float,n.get('p').split()))[:2])
    if not points: return None
    pad=style['font_size']*1.2
    # The label of a contracted group reaches further than half a letter from its atom.
    labels=[list(map(float,t.get('BoundingBox').split())) for n in node.findall("n[@NodeType='Fragment']")
            for t in n.findall('t') if t.get('BoundingBox')]
    return [min([p[0]-pad for p in points]+[b[0] for b in labels]),min([p[1]-pad for p in points]+[b[1] for b in labels]),
            max([p[0]+pad for p in points]+[b[2] for b in labels]),max([p[1]+pad for p in points]+[b[3] for b in labels])]


def overlap(a,b):
    return min(a[2],b[2])-max(a[0],b[0])>1 and min(a[3],b[3])-max(a[1],b[1])>1


def _at_acs_size(fragment, bond_length):
    """The fragment scaled to ACS bonds, the size the limits of the clash checks and every other figure's check have."""
    scaled=deepcopy(fragment)
    for node in scaled.iter():
        for name in ('p','BoundingBox'):
            if node.get(name): node.set(name,_scaled(node.get(name),ACS_BOND_LENGTH/float(bond_length)))
    return scaled


def check_pages(project, roots, spec):
    style=style_settings(spec); issues=[]; errors=[]
    expected=[Counter() for _ in roots]; boxes=[[] for _ in roots]
    # The general reaction keeps the text size of its style, which the scheme check has accepted.
    header_sizes={}
    if spec.get('reaction_cdxml') and expected:
        expected[0].update(component_inventory(read_molecules(
            spec['reaction_cdxml'])))
        scale=project['pages'][0].get('header_scale',1)
        for t in ET.fromstring(spec['reaction_cdxml']).iter('t'):
            sizes=[float(s.get('size',10))*scale for s in t.findall('s')]
            if sizes: header_sizes[node_text(t)]=min(sizes)
    for cid,record in project['compounds'].items():
        index=record['page']; root=roots[index]; ids=record['objects']
        group=root.find(f".//group[@id='{ids['group']}']")
        if group is None:
            errors.append({'page':index+1,'compound_id':cid,'error':'missing_group'});continue
        fragment=group.find(f"fragment[@id='{ids['fragment']}']")
        if fragment is None:
            errors.append({'page':index+1,'compound_id':cid,'error':'missing_structure'});continue
        mol=fragment_mol(fragment)
        if semantic_key(mol)!=record['displayed_identity']:
            errors.append({'page':index+1,'compound_id':cid,'error':'structure_changed'})
        expected[index].update(component_inventory([mol_from_smiles(record['displayed_identity'])]))
        drawn=_at_acs_size(fragment,style['bond_length'])
        clashes=[i['kind'] for i in (*crossing_issues(drawn),*label_issues(drawn))]
        for kind in dict.fromkeys(clashes):
            issues.append({'page':index+1,'compound_id':cid,'object_id':ids['fragment'],'issue':kind})
        for field,oid in {'label':ids['label'],**ids['fields']}.items():
            node=group.find(f"t[@id='{oid}']")
            if node is None or node_text(node)!=record['display'][field]:
                errors.append({'page':index+1,'compound_id':cid,'error':'label_binding_changed','field':field})
        elements=[fragment,*group.findall('t')]
        for element in elements:
            box=bounds(element,style)
            if box:
                boxes[index].append((cid,element.get('id'),box))
        # Atom labels may have the size the document's style sets for them.
        label_size=float(root.get('LabelSize') or 7)
        atom_runs=set(fragment.iter('s'))
        if any(float(run.get('size',style['font_size']))<(min(7,label_size-.05) if run in atom_runs else 7)
               for run in group.iter('s')):
            issues.append({'page':index+1,'compound_id':cid,'issue':'text_below_7pt'})
    for index,root in enumerate(roots):
        managed={oid for cid,oid,box in boxes[index]}
        parents={child:parent for parent in root.iter() for child in parent}
        for node in root.iter('t'):
            if node.get('id') in managed:continue
            parent=parents.get(node)
            in_structure=False
            while parent is not None:
                if parent.tag in {'fragment','n'}:in_structure=True;break
                parent=parents.get(parent)
            if in_structure:continue
            box=bounds(node,style)
            if box:boxes[index].append(('annotation',node.get('id'),box))
            smallest=min(7,header_sizes.get(node_text(node),7)-.05) if index==0 else 7
            if any(float(run.get('size',style['font_size']))<smallest for run in node.findall('s')):
                issues.append({'page':index+1,'object_id':node.get('id'),'issue':'text_below_7pt'})
        actual=component_inventory(read_molecules(ET.tostring(root,encoding='unicode'))) if root.find('.//fragment') is not None else Counter()
        if actual!=expected[index]: errors.append({'page':index+1,'error':'document_inventory_changed'})
        page=project['pages'][index]
        for cid,oid,box in boxes[index]:
            if box[0]<0 or box[1]<0 or box[2]>page['width_pt'] or box[3]>page['height_pt']:
                issues.append({'page':index+1,'compound_id':cid,'object_id':oid,'issue':'outside_page'})
        for i,(cid,oid,box) in enumerate(boxes[index]):
            for other,oid2,box2 in boxes[index][i+1:]:
                if overlap(box,box2): issues.append({'page':index+1,'compound_id':cid,'other_compound_id':other,
                                                   'objects':[oid,oid2],'issue':'overlap'})
    return {'data_binding':{'status':'failed' if errors else 'passed','errors':errors},
            'chemistry':{'status':'failed' if errors else 'passed','scope':'rdkit_readback_consistency'},
            'layout':{'status':'review_required' if issues else 'passed','issues':issues,
                      'measurement':'font_metrics_and_structure_bounds; confirm native pixels'},
            'native_preview':{'status':'not_run'}}
