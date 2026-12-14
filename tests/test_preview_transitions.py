import pytest
from studio.model import example
from studio.preview_state import transition,is_fast,zoom_available


@pytest.mark.parametrize('fast',[True,False])
def test_flare_restores_scene_and_quality(fast):
    p=transition(example(),scene='Bokeh lights',fast=fast)
    flare=transition(p,toggle_flare=True)
    assert flare.preview['scene']=='Flare bench'
    restored=transition(flare,toggle_flare=True)
    assert restored.preview['scene']=='Bokeh lights'
    assert is_fast(restored)==fast
    assert p.preview['scene']=='Bokeh lights'


def test_quality_and_content_are_independent_and_imported_subject_requires_reference():
    p=transition(example(),toggle_flare=True)
    reference=transition(p,fast=False)
    assert reference.preview['scene']=='Flare bench' and reference.preview['mode']=='Physical reference'
    back=transition(reference,flare=False)
    assert back.preview['scene']=='Focus chart' and back.preview['mode']=='Physical reference'
    chosen=transition(p,scene='Depth study')
    assert chosen.preview['scene']=='Flare bench' and transition(chosen,flare=False).preview['scene']=='Depth study'
    image=transition(example(),fast=True);image.preview['scene_path']='subject.glb'
    assert not is_fast(transition(image,fast=True))


def test_zoom_uses_motion_instead_of_names():
    assert not zoom_available(example())
    assert zoom_available(example('Zoom study'))
    p=example('Counterrotating anamorphic study')
    assert not zoom_available(p)
    p.motion['laws'][0]['control']='zoom'
    assert zoom_available(p)
    p.motion['laws'][0]['enabled']=False
    assert not zoom_available(p)
