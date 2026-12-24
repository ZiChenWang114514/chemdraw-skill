import json
from pathlib import Path
import pytest
from PIL import Image
from image_review_workspace import prepare,compare,digest

def fixture(tmp_path,regions):
    im=tmp_path/'source.png';Image.new('RGB',(100,60),'white').save(im)
    reg=tmp_path/'regions.json';reg.write_text(json.dumps(regions))
    return im,reg

def test_prepare_tracks_original_and_crop(tmp_path):
    im,r=fixture(tmp_path,[{'id':'A','box':[10,10,50,40]}])
    result=prepare(im,r,tmp_path/'out',2)
    assert result['source_sha256']==digest(im)
    assert result['regions'][0]['crop_dimensions']==[80,60]
    assert result['chemical_acceptance']=='not_evaluated'

@pytest.mark.parametrize('regions',[[{'id':'../A','box':[0,0,5,5]}],
    [{'id':'A','box':[-1,0,5,5]}],[{'id':'A','box':[0,0,101,5]}],
    [{'id':'A','box':[0,0,5,5]}]*2,[]])
def test_invalid_regions_leave_no_directory(tmp_path,regions):
    im,r=fixture(tmp_path,regions)
    with pytest.raises(ValueError):prepare(im,r,tmp_path/'out')
    assert not (tmp_path/'out').exists()

def test_comparison_is_pending_and_protects_existing_files(tmp_path):
    im,r=fixture(tmp_path,[{'id':'A','box':[0,0,5,5]}])
    output=tmp_path/'pair.png';receipt=compare(im,im,output,100)
    assert receipt['visual_review']=='pending_agent_inspection'
    assert receipt['display_uniform_scale_factors']==[100/60]*2
    assert not receipt['mirroring'] and not receipt['warping']
    with pytest.raises(FileExistsError):compare(im,im,output,100)

def test_exclusion_and_coordinate_mapping_preserve_source(tmp_path):
    im,r=fixture(tmp_path,[{'id':'A','box':[10,10,50,40],'exclude_boxes':[[12,12,15,16]]}])
    Image.new('RGB',(100,60),'black').save(im)
    original=digest(im)
    result=prepare(im,r,tmp_path/'out',1)
    with Image.open(tmp_path/'out/A.png') as crop:
        assert crop.getpixel((2,2))==(255,255,255)
        assert crop.getpixel((5,2))==(0,0,0)
    assert result['regions'][0]['crop_to_source']=={'scale':1,'offset':[10,10]}
    assert digest(im)==original

def test_outside_exclusion_rejected_before_writing(tmp_path):
    im,r=fixture(tmp_path,[{'id':'A','box':[10,10,50,40],'exclude_boxes':[[0,0,15,16]]}])
    with pytest.raises(ValueError,match='inside'):prepare(im,r,tmp_path/'out')
    assert not (tmp_path/'out').exists()


def test_candidate_without_receipt_is_not_native(tmp_path):
    im,_=fixture(tmp_path,[{'id':'A','box':[0,0,5,5]}])
    receipt=compare(im,im,tmp_path/'pair.png',100)
    assert receipt['candidate_provenance']=='unverified'


def test_native_receipt_hash_must_match(tmp_path):
    im,_=fixture(tmp_path,[{'id':'A','box':[0,0,5,5]}])
    proof=tmp_path/'native.json'
    proof.write_text(json.dumps({'ok':True,'outputs':{'rendered':[str(im)]},
        'metadata':{'renderer':'ChemDraw COM','artifacts':[{'path':str(im),'sha256':'wrong'}]}}))
    with pytest.raises(ValueError,match='receipt'):
        compare(im,im,tmp_path/'pair.png',100,native_receipt=proof)
    assert not (tmp_path/'pair.png').exists()


def test_macos_native_receipt_is_accepted(tmp_path):
    im,_=fixture(tmp_path,[{'id':'A','box':[0,0,5,5]}])
    proof=tmp_path/'native.json'
    proof.write_text(json.dumps({'ok':True,'outputs':{'rendered':[str(im)]},
        'metadata':{'renderer':'ChemDraw for macOS','artifacts':[{'path':str(im),'sha256':digest(im)}]}}))
    receipt=compare(im,im,tmp_path/'pair.png',100,native_receipt=proof)
    assert receipt['candidate_provenance']=='native_receipt_matched'


def _bar(path,size,box):
    im=Image.new('RGB',size,'white');im.paste((0,0,0),box);im.save(path);return path


def test_aligned_comparison_scales_a_tight_candidate_onto_the_reference(tmp_path):
    reference=_bar(tmp_path/'source.png',(200,100),(50,40,150,60))
    candidate=_bar(tmp_path/'native.png',(420,100),(10,10,410,90))
    receipt=compare(reference,candidate,tmp_path/'pair.png',100,mode='aligned',
                    match=(50,40,150,60,10,10,410,90))
    assert receipt['candidate_scale']==pytest.approx(0.25) and receipt['ink_iou']>0.9


def test_aligned_comparison_refuses_rotated_points(tmp_path):
    im=_bar(tmp_path/'source.png',(100,100),(20,20,40,40))
    with pytest.raises(ValueError,match='rotated'):
        compare(im,im,tmp_path/'pair.png',100,mode='aligned',match=(20,20,40,20,20,20,20,40))


def test_aligned_comparison_ignores_white_margin_and_rejects_clipped_ink(tmp_path):
    im=_bar(tmp_path/'source.png',(100,60),(10,10,99,50))
    assert compare(im,im,tmp_path/'shift.png',100,mode='aligned',offset=(1,0))['translation_pixels']==[1,0]
    with pytest.raises(ValueError,match='clip'):
        compare(im,im,tmp_path/'pair.png',100,mode='aligned',offset=(2,0))


def test_comparison_receipt_failure_does_not_publish_image(tmp_path,monkeypatch):
    im,_=fixture(tmp_path,[{'id':'A','box':[0,0,5,5]}])
    original=Path.write_text
    def fail_receipt(self,*args,**kwargs):
        if self.suffix=='.json':raise OSError('receipt failed')
        return original(self,*args,**kwargs)
    monkeypatch.setattr(Path,'write_text',fail_receipt)
    with pytest.raises(OSError):compare(im,im,tmp_path/'pair.png',100)
    assert not (tmp_path/'pair.png').exists()

def test_unknown_region_kind_names_the_accepted_kinds(tmp_path):
    im,r=fixture(tmp_path,[{'id':'A','box':[0,0,5,5],'kind':'label'}])
    with pytest.raises(ValueError,match="region A: unknown kind 'label'; use one of structure, conditions, annotation"):
        prepare(im,r,tmp_path/'out')
