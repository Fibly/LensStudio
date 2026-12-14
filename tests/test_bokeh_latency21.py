"""Exact persistent bokeh topology, including independent process launches."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest


_PROBE = r'''
import hashlib,json,sys,time
import numpy as np
from studio.model import example
from studio.bokeh import PointBundleCache,bundle_image
p=example('Anamorphic study');p.analysis['backend']='cpu'
p.surfaces[0].angle=27.;p.surfaces[0].decenter=[.1,.05,0.]
p.physics['polarization']=True
cache=PointBundleCache();start=time.perf_counter()
try:
    bands,_=cache.trace(p,(3,1),n=49)
    image,report=bundle_image(p,bands,pixels=97)
finally:cache.close()
elapsed=1000*(time.perf_counter()-start)
loaded='scipy.spatial' in sys.modules
def digest(values):
    h=hashlib.sha256()
    for value in values:h.update(np.ascontiguousarray(value).tobytes())
    return h.hexdigest()
result={'elapsed_ms':elapsed,'scipy_spatial_loaded':loaded,
        'triangles':digest([b['triangles'] for b in bands]),
        'areas':digest([b['areas'] for b in bands]),
        'rays':digest([b['all_rays'] for b in bands]),
        'weights':digest([b['incident_weights'] for b in bands]),
        'image':digest([image]),'energy':float(image.sum(dtype=float)),
        'valid_rays':report['valid_rays'],'total_rays':report['rays']}
# The public triangulator independently checks every cached index and order.
from scipy.spatial import Delaunay
result['exact_scipy_triangles']=all(np.array_equal(b['triangles'],Delaunay(b['all_targets_mm']).simplices) for b in bands)
print(json.dumps(result))
'''


def _probe(profile):
    env=dict(os.environ,LOCALAPPDATA=str(profile/'local'),
             LENSSTUDIO_SETTINGS_DIR=str(profile/'settings'),LENSSTUDIO_BACKEND='cpu')
    result=subprocess.run([sys.executable,'-c',_PROBE],cwd=Path(__file__).resolve().parents[1],
                          env=env,text=True,capture_output=True,check=True,timeout=25)
    return json.loads(result.stdout)


def test_later_process_reuses_exact_mesh_without_initializing_scipy_spatial(tmp_path):
    first=_probe(tmp_path);second=_probe(tmp_path)
    assert first['scipy_spatial_loaded']
    assert not second['scipy_spatial_loaded'], 'An exact persisted mesh must avoid first-use SciPy initialization'
    assert first['exact_scipy_triangles'] and second['exact_scipy_triangles']
    for key in ('triangles','areas','rays','weights','image','energy','valid_rays','total_rays'):
        assert first[key]==second[key],key
    assert first['energy']>0 and 0<first['valid_rays']<first['total_rays']


@pytest.fixture
def isolated_topology(monkeypatch,tmp_path):
    import studio.bokeh as bokeh
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    bokeh._topology.cache_clear()
    yield bokeh,tmp_path/'LensStudio'/'bokeh-topology-v1'
    bokeh._topology.cache_clear()


def _mesh(bokeh,xy):
    xy=np.ascontiguousarray(xy,np.float64)
    return bokeh._topology(xy.tobytes(),len(xy))


def _checksum(triangles):
    return hashlib.sha256(np.asarray(triangles,np.int32).tobytes()).hexdigest()


@pytest.mark.parametrize('damage',['truncated','shape','index','duplicate','degenerate','float','checksum'])
def test_corrupt_topology_falls_back_to_exact_triangulation(isolated_topology,damage):
    bokeh,directory=isolated_topology
    xy=np.array([[0.,0.],[1.,0.],[2.,0.],[0.,2.],[2.,2.],[.5,.5]])
    triangles,areas=_mesh(bokeh,xy)
    file,=directory.glob('*.json')
    record=json.loads(file.read_text(encoding='utf8'))
    if damage=='truncated':file.write_text('{',encoding='utf8')
    else:
        if damage=='shape':record['triangles']=[[0,1]]
        elif damage=='index':record['triangles'][0][0]=len(xy)
        elif damage=='duplicate':record['triangles'][0]=[0,0,3]
        elif damage=='degenerate':record['triangles'][0]=[0,1,2]
        elif damage=='float':record['triangles'][0][0]+=.25
        if damage!='checksum':record['checksum']=_checksum(record['triangles'])
        else:record['checksum']='0'*64
        file.write_text(json.dumps(record),encoding='utf8')
    bokeh._topology.cache_clear()
    actual,actual_areas=_mesh(bokeh,xy)
    np.testing.assert_array_equal(actual,triangles)
    np.testing.assert_array_equal(actual_areas,areas)
    assert not actual.flags.writeable and not actual_areas.flags.writeable


def test_topology_key_uses_exact_coordinates_and_library_versions(isolated_topology,monkeypatch):
    import importlib.metadata
    bokeh,directory=isolated_topology
    xy=np.array([[0.,0.],[1.,0.],[0.,1.],[1.,1.],[.4,.2]])
    _mesh(bokeh,xy)
    changed=xy.copy();changed[-1,0]=np.nextafter(changed[-1,0],np.inf)
    _mesh(bokeh,changed)
    assert len(list(directory.glob('*.json')))==2
    original=importlib.metadata.version
    monkeypatch.setattr(importlib.metadata,'version',lambda name:'changed-scipy' if name=='scipy' else original(name))
    bokeh._topology.cache_clear();_mesh(bokeh,xy)
    assert len(list(directory.glob('*.json')))==3


def test_topology_retention_obeys_entry_and_byte_limits(isolated_topology,monkeypatch):
    bokeh,directory=isolated_topology
    monkeypatch.setattr(bokeh,'_TOPOLOGY_CACHE_MAX_ENTRIES',2)
    xy=np.array([[0.,0.],[1.,0.],[0.,1.],[1.,1.],[.4,.2]])
    for scale in (1.,2.,3.):_mesh(bokeh,xy*scale)
    files=list(directory.glob('*.json'))
    assert len(files)==2
    monkeypatch.setattr(bokeh,'_TOPOLOGY_CACHE_MAX_BYTES',max(file.stat().st_size for file in files)+10)
    _mesh(bokeh,xy*4.)
    files=list(directory.glob('*.json'))
    assert len(files)==1 and sum(file.stat().st_size for file in files)<=bokeh._TOPOLOGY_CACHE_MAX_BYTES


def test_optical_request_skips_a_cache_write_lock_held_by_another_thread(isolated_topology,monkeypatch):
    import threading
    from scipy.spatial import Delaunay
    from studio.model import example,Surface
    from studio.storage import file_lock
    bokeh,directory=isolated_topology
    directory.mkdir(parents=True)
    project=example();project.analysis['backend']='cpu';project.wavelengths=[.5875618]
    project.surfaces=[Surface(0.,1.,4.,'Air','plane'),Surface(0.,0.,10.,'Air','plane')]
    project.sensor_distance=10.;project.preview['distance']=1000.
    writing=threading.Event();finished=threading.Event();results=[];errors=[]
    publish=bokeh._write_topology

    def observed_publish(*args):
        writing.set()
        return publish(*args)

    monkeypatch.setattr(bokeh,'_write_topology',observed_publish)

    def calculate():
        try:
            bands=bokeh.preview_point_bundle(project,n=17)
            image,report=bokeh.bundle_image(project,bands,pixels=65)
            results.append((bands,image,report))
        except BaseException as error:errors.append(error)
        finally:finished.set()

    worker=threading.Thread(target=calculate,daemon=True)
    with file_lock(directory/'.ls-topology.lock'):
        worker.start()
        reached_publication=writing.wait(5)
        # The owner deliberately retains the real cache lock until after this
        # signal. Completion therefore cannot depend on its eventual release.
        completed_while_locked=finished.wait(1) if reached_publication else False
    worker.join(5)
    assert not worker.is_alive()
    assert reached_publication and completed_while_locked, 'Optional publication blocked optical tracing'
    if errors:raise errors[0]
    bands,image,report=results[0];band=bands[0]
    np.testing.assert_array_equal(band['triangles'],Delaunay(band['all_targets_mm']).simplices)
    np.testing.assert_allclose(bokeh.plane_points(band,project.image_plane()),
                               band['all_targets_mm']*(1+project.image_plane()/1000.),atol=1e-11)
    assert np.isfinite(image).all() and image.sum()>0 and report['valid_rays']==report['rays']
    assert not list(directory.glob('*.json'))
    # A subsequent request can publish after contention, proving the extra
    # nonblocking mutex acquisition is released on every exit path.
    bokeh._topology.cache_clear()
    retried=bokeh.preview_point_bundle(project,n=17)
    np.testing.assert_array_equal(retried[0]['all_rays'],band['all_rays'])
    assert len(list(directory.glob('*.json')))==1


def test_retention_skips_links_and_preserves_their_targets(isolated_topology,monkeypatch,tmp_path):
    bokeh,directory=isolated_topology
    directory.mkdir(parents=True)
    target=tmp_path/'preserve.json';target.write_text('original',encoding='utf8')
    link=directory/('0'*64+'.json')
    try:link.symlink_to(target)
    except OSError as error:pytest.skip('Symlink creation is unavailable: '+str(error))
    monkeypatch.setattr(bokeh,'_TOPOLOGY_CACHE_MAX_ENTRIES',1)
    xy=np.array([[0.,0.],[1.,0.],[0.,1.],[1.,1.]])
    _mesh(bokeh,xy);_mesh(bokeh,xy*2)
    assert target.read_text(encoding='utf8')=='original' and link.is_symlink()


def test_unwritable_cache_keeps_original_triangulation(monkeypatch,tmp_path):
    import studio.bokeh as bokeh
    from scipy.spatial import Delaunay
    occupied=tmp_path/'profile';occupied.write_text('preserve',encoding='utf8')
    monkeypatch.setenv('LOCALAPPDATA',str(occupied))
    bokeh._topology.cache_clear()
    xy=np.array([[0.,0.],[1.,0.],[0.,1.],[1.,1.],[.4,.2]])
    triangles,areas=_mesh(bokeh,xy)
    np.testing.assert_array_equal(triangles,Delaunay(xy).simplices)
    assert np.isfinite(areas).all() and areas.sum()==pytest.approx(1.)
    assert occupied.read_text(encoding='utf8')=='preserve'
