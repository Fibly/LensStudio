import numpy as np
import pytest
from studio.model import example
from studio.optics import trace
from studio.render import path_trace,reflection_paths,GPU,FlareCache

@pytest.mark.gpu
def test_explicit_path_matches_pair_and_gpu():
    p=example();o=np.array([[0.,0.,-20],[1,1,-20]]);d=np.array([[0.,0.,1]]*2)
    r=path_trace(p,o,d,[1,0],.5875618)
    assert r==pytest.approx(trace(p,o,d,ghost=(0,1)))
    assert path_trace(p,o,d,[1,0,1,0],.5875618,GPU())==pytest.approx(path_trace(p,o,d,[1,0,1,0],.5875618),abs=1e-8)
    higher=path_trace(p,o,d,[1,0,1,0],.5875618)
    assert higher[0,8]==1 and higher[0,7]<r[0,7]

def test_path_budget_is_explicit():
    with pytest.raises(ValueError,match='budget'):reflection_paths(example('Double Gauss study'),4,10)

def test_flare_cache_invalidates_geometry_but_reuses_nearby_light():
    p=example();cache=FlareCache();_,_,a=cache.render(p,64,40)
    p.preview['light_x']+=.001;_,_,b=cache.render(p,64,40)
    p.surfaces[0].radius+=1;_,_,c=cache.render(p,64,40)
    assert not a['cache_hit'] and b['cache_hit'] and not c['cache_hit']
