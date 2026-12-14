import json,urllib.request,urllib.error,threading
import numpy as np
import pytest
from studio.model import example
from studio.optics import autofocus,focal_lengths,wave_analysis
from studio.optimize import solve
from studio.bridge import StateServer
from studio import exchange

def test_optimizer_reduces_focal_error_without_mutating_source():
    p=example();original=p.to_dict();target=65
    q,report=solve(p,[{'surface':0,'property':'radius','lower':20,'upper':200},{'surface':1,'property':'radius','lower':-200,'upper':-20},{'surface':-1,'property':'sensor_distance','lower':20,'upper':150}],target)
    assert abs(focal_lengths(q)[0]-target)<abs(focal_lengths(p)[0]-target)
    assert p.to_dict()==original

def test_optimizer_cancellation():
    e=threading.Event();e.set()
    with pytest.raises(InterruptedError):solve(example(),[{'surface':0,'property':'radius','lower':20,'upper':100}],50,cancel=e)

def test_bridge_requires_token_and_preserves_state_on_incompatible_design():
    s=StateServer()
    try:
        url=f'http://127.0.0.1:{s.server.server_port}/state'
        with pytest.raises(urllib.error.HTTPError) as e:urllib.request.urlopen(url)
        assert e.value.code==401
        s.update(example(),4)
        req=urllib.request.Request(url,headers={'Authorization':'Bearer '+s.token})
        with urllib.request.urlopen(req) as r:assert json.load(r)['revision']==4
        bad=example();bad.surfaces[0].kind='stop'
        with pytest.raises(ValueError):s.update(bad,5)
        assert s.state['revision']==4
    finally:s.close()

@pytest.mark.gpu
def test_glb_import_real_optix_render_is_nonblank(tmp_path):
    import trimesh
    from studio.scene import load_scene,render_scene
    from studio.render import GPU
    f=tmp_path/'subject.glb';trimesh.creation.icosphere(subdivisions=1).export(f)
    scene=load_scene(f)
    try:
        assert scene.backend=='OptiX',scene.backend_reason
        im=render_scene(autofocus(example(),2000),scene,64,40,0,GPU())
        assert np.isfinite(im).all() and im.max()>.03 and im.std()>.005
    finally:scene.close()

def test_bridge_revision_status_disconnect_and_reconnect():
    import time
    s=StateServer()
    try:
        s.update(example(),8);s.update(example(),3);assert s.state['revision']==8
        base=f'http://127.0.0.1:{s.server.server_port}'
        headers={'Authorization':'Bearer '+s.token,'Content-Type':'application/json'}
        req=urllib.request.Request(base+'/status',data=json.dumps({'status':'Applied','applied_revision':8}).encode(),headers=headers)
        with urllib.request.urlopen(req) as r:assert r.status==204
        assert 'applied 8' in s.connection_status()
        s.last_contact=time.monotonic()-10;assert 'Disconnected' in s.connection_status()
        with urllib.request.urlopen(urllib.request.Request(base+'/state',headers=headers)) as r:assert json.load(r)['revision']==8
        assert 'Disconnected' not in s.connection_status()
        import http.client
        connection=http.client.HTTPConnection('127.0.0.1',s.server.server_port)
        try:
            connection.request('POST','/status',body=b'',headers={**headers,'Content-Length':'invalid'})
            assert connection.getresponse().status==400
        finally:connection.close()
    finally:s.close()

def test_step_can_be_read_by_cad_kernel(tmp_path):
    import cadquery as cq
    f=tmp_path/'lens.step';exchange.write_step(example(),f);s=cq.importers.importStep(str(f))
    assert len(s.solids().vals())==1
    assert s.val().Volume()>0

def test_dxf_and_pdf_consumers_open_exports(tmp_path):
    import ezdxf
    f=tmp_path/'lens.dxf';exchange.write_dxf(example(),f);assert len(ezdxf.readfile(f).modelspace())>0
    f=tmp_path/'lens.pdf';exchange.write_pdf(example(),f);assert f.read_bytes().startswith(b'%PDF')

def test_wave_analysis_normalized_psf_and_mtf():
    p=autofocus(example());p.surfaces[0].aperture=3;p.surfaces[1].aperture=3
    w=wave_analysis(p,n=21,pixels=33)
    assert w['psf'].sum()==pytest.approx(1)
    assert w['mtf'][16,16]==pytest.approx(1)
    assert np.isfinite(w['psf']).all()
