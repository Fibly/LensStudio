"""First-party regressions for the next tester candidate."""
import os
import sys
import time

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')

from studio.model import Surface,example
from studio.optics import _core,packed


def difficult_reciprocal():
    # Original geometry generated with seed 26062; not a third-party prescription.
    p=example();p.surfaces=[
        Surface(0,8.525285286508444,6.892804539796596,'Air','stop'),
        Surface(-53.29024434548388,11.269839127876669,15,'Glass'),
        Surface(-12.236581033288791,4.147416935257502,7.953777671637715,'Air'),
        Surface(40.99398151136134,10.71637493577863,15,'Glass'),
        Surface(13.305015451697715,0,8.648260043603514,'Air')]
    p.sensor_distance=24.208708950398076
    return p


def test_reverse_solver_recovers_known_path_beyond_both_initial_guesses():
    p=example();p.surfaces=[Surface(0,3.0813169758604815,8.339196808728717,'Air','stop'),
        Surface(-68.87544101101449,4.170596774810348,15,'Glass'),
        Surface(-18.360787093998695,7.795416422398494,8.03511578259491,'Air'),
        Surface(45.82733770263303,10.993265896379615,15,'Glass'),
        Surface(19.53632081023879,0,10.379065244111334,'Air')]
    p.sensor_distance=18.335154733958817;s=packed(p)
    o=np.array([[-11.328491130875431,10.267111512150741,44.375750803407755]])
    target=np.array([[-3.8987326564809974,1.9526317494025447]])
    known=np.array([[.26293736746241503,-.27442647905501383,-.9249616469807832]])
    witness=_core.trace_detailed(s,o,known,float('nan'),True,True)
    assert witness[0,9]==0
    np.testing.assert_allclose(witness[0,:2],target[0],atol=1e-10,rtol=0)
    aimed=_core.aim_reverse(s,o,target,0)
    assert aimed[0,3]==0,'A physically transmitted reciprocal ray must be aimable'
    back=_core.trace_detailed(s,o,np.ascontiguousarray(aimed[:,:3]),float('nan'),True,True)
    assert back[0,9]==0
    np.testing.assert_allclose(back[0,:2],target[0],atol=1e-8,rtol=0)


def test_reachable_seed_solver_recovers_witness_when_centre_continuation_fails():
    p=difficult_reciprocal();s=packed(p)
    o=np.array([[-14.343421636613073,10.866548972492344,58.86762523581932]])
    target=np.array([[6.626044676133186,1.6588327303976065]])
    known=np.array([[.47164995030647416,-.19506562103225566,-.8599393745300892]])
    assert _core.trace_detailed(s,o,known,float('nan'),True,True)[0,9]==0
    aimed=_core.aim_reverse(s,o,target,0)
    assert aimed[0,3]==0
    np.testing.assert_allclose(aimed[0,:3],known[0],atol=1e-8,rtol=0)
    actual=_core.trace_detailed(s,o,np.ascontiguousarray(aimed[:,:3]),float('nan'),True,True)
    assert actual[0,9]==0
    np.testing.assert_allclose(actual[0,:2],target[0],atol=1e-8,rtol=0)


def axial_fixture():
    p=example();p.surfaces=[Surface(0,5,3,'Glass','plane'),Surface(0,4,3,'Air','plane'),
                            Surface(0,5,3,'Glass','plane'),Surface(0,0,3,'Air','plane')]
    p.sensor_distance=20
    p.motion={'enabled':True,'focus_factor':0,'controls':{'rack':{'value':1.,'label':'Rack'}},
              'anchor_uid':p.surfaces[-1].uid,'laws':[{'control':'rack','name':'Original LUT',
              'after_uid':p.surfaces[1].uid,'min':-6.,'max':0.,
              'samples':[[0.,-6.],[.5,-3.],[1.,0.]]}]}
    p.validate();return p


def test_motion_report_locates_negative_gap_without_altering_source_law():
    from studio.motion_validation import motion_range_report
    p=axial_fixture();before=p.to_dict();report=motion_range_report(p)
    invalid=report['controls']['rack']['invalid_intervals']
    assert len(invalid)==1
    assert invalid[0]['start']==0
    assert invalid[0]['end']==pytest.approx(1/3)
    assert 'gap' in invalid[0]['reason'].lower()
    assert p.to_dict()==before
    p.motion['controls']['rack']['value']=0
    with pytest.raises(ValueError,match='cross'):p.validate()
    p.motion['controls']['rack']['value']=.5;p.validate()


def test_motion_report_recomputes_changed_lut_and_handles_disjoint_ranges():
    from studio.motion_validation import motion_range_report
    p=axial_fixture();a=motion_range_report(p)
    p.motion['laws'][0]['samples']=[[0,0],[.25,-6],[.5,0],[.75,-6],[1,0]]
    b=motion_range_report(p)
    assert b['signature']!=a['signature']
    assert [(r['start'],r['end']) for r in b['controls']['rack']['invalid_intervals']]==pytest.approx([(1/6,1/3),(2/3,5/6)])
    # Callers cannot corrupt the cached findings.
    b['controls'].clear();assert motion_range_report(p)['controls']


def test_sensor_contact_only_at_endpoint_is_reported():
    from studio.motion_validation import motion_range_report
    p=axial_fixture();p.motion['anchor_uid']=p.surfaces[0].uid
    p.motion['laws'][0].update(samples=[[0,20],[1,0]],min=20,max=0)
    rows=motion_range_report(p)['controls']['rack']['invalid_intervals']
    assert len(rows)==1 and rows[0]['start']==rows[0]['end']==0
    assert rows[0]['start_inclusive'] and rows[0]['end_inclusive']


def test_rotary_motion_is_not_certified_as_axial_travel():
    from studio.motion_validation import motion_range_report
    p=example('Counterrotating anamorphic study')
    assert p.motion['laws']
    assert all(v['status']=='runtime_validation' for v in motion_range_report(p)['controls'].values())


def test_library_refreshes_old_native_findings_without_changing_identity_or_source(tmp_path):
    from studio.library import Library
    library=Library(tmp_path/'library');p=axial_fixture();entry=library.save_project(p)
    path=library.root/entry['id']/'project.lens';original=path.read_bytes()
    assert library.motion_findings(entry['id'])['warnings']
    assert library.entries()[0]['warnings']
    q=library.open(entry['id'])
    assert q.to_dict()==p.to_dict() and library.entries()[0]['motion_validation']['warnings']
    assert path.read_bytes()==original
    assert library.entries()[0]['hash']==entry['hash']


def test_library_keeps_plain_project_metadata_unchanged(tmp_path):
    from studio.library import Library
    library=Library(tmp_path/'library');p=example();entry=library.save_project(p)
    assert library.open(entry['id']).to_dict()==p.to_dict()


@pytest.fixture
def desktop(tmp_path,monkeypatch):
    from PySide6.QtCore import QSettings,QEvent
    from PySide6.QtWidgets import QApplication,QMessageBox
    from studio.app import Window
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'user'))
    monkeypatch.setenv('LENSSTUDIO_BACKEND','cpu')
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(tmp_path/'settings'))
    if '--smoke' not in sys.argv:sys.argv.append('--smoke')
    monkeypatch.setattr(QMessageBox,'warning',lambda *args:None)
    app=QApplication.instance() or QApplication([]);w=Window();w.analyze=lambda:None
    w.auto_timer.stop();w.render_timer.stop();w.show();app.processEvents()
    yield w
    w.dirty=False;w.close();end=time.monotonic()+10
    while w.isVisible() and time.monotonic()<end:
        app.processEvents();app.sendPostedEvents(None,QEvent.DeferredDelete);time.sleep(.002)
    assert not w.isVisible()


def test_workspace_switch_reuses_editors_and_keeps_the_document(desktop):
    from PySide6.QtWidgets import QApplication
    w=desktop;w.switch_workspace('Design');w.switch_workspace('Layout')
    layout=w.bundles['layout'];image=w.bundles['image.render']
    before=w.p.to_dict();revision=w.revision
    w.switch_workspace('Design');QApplication.processEvents()
    # The same editor widgets move between workspaces; nothing is rebuilt.
    assert w.bundles['layout'] is layout and w.lens_view.isVisible()
    assert w.workspaces.bundle_area('image.render') is not None
    w.switch_workspace('Analyze');QApplication.processEvents()
    assert not w.lens_view.isVisible()
    w.switch_workspace('Layout');QApplication.processEvents()
    assert w.bundles['image.render'] is image and w.preview_image.isVisible()
    assert w.p.to_dict()==before and w.revision==revision


def test_a_failing_rebuild_resets_flags(desktop,monkeypatch):
    w=desktop
    def fail(*args):raise RuntimeError('injected layout failure')
    monkeypatch.setattr(w.workspaces.view,'build',fail)
    with pytest.raises(RuntimeError):w.switch_workspace('Design')
    assert not w.workspaces.restoring and w.updatesEnabled()
    with pytest.raises(RuntimeError):w.workspaces.reset()
    assert not w.workspaces.restoring and w.updatesEnabled()


def test_model_paths_reuse_on_pan_and_refresh_on_physical_change(desktop):
    from PySide6.QtCore import QPointF
    view=desktop.lens_view;path=view.curve_paths[0];ray=view.ray_paths[0]
    view.offset+=QPointF(8,5);view.view_scale*=1.1;view.set_project(view.p)
    assert view.curve_paths[0] is path and view.ray_paths[0] is ray
    q=view.p.clone();q.surfaces[0].radius+=1;view.set_project(q)
    assert view.curve_paths[0] is not path and view.ray_paths[0] is not ray
    path=view.curve_paths[0];view.set_view('XZ');assert view.curve_paths[0] is not path


def test_unbounded_aperture_refreshes_cached_ray_segments(desktop):
    view=desktop.lens_view;p=example();p.surfaces[1].aperture=3;view.set_project(p)
    finite_before=sum(np.isfinite(row).all(1).sum() for row in view.segments);paths=view.ray_paths;focus=view.focus_estimate
    q=p.clone();q.surfaces[1].aperture_unbounded=True;view.set_project(q)
    finite_after=sum(np.isfinite(row).all(1).sum() for row in view.segments)
    assert finite_after>finite_before and view.ray_paths is not paths
    assert view.focus_estimate is not focus


def test_motion_drag_keeps_last_valid_pose_one_undo_and_ignores_stale_findings(desktop):
    w=desktop;w.replace_document(axial_fixture());w.begin_interaction();w.motion_changed('rack',500)
    w.motion_changed('rack',0);w.finish_zoom()
    assert w.p.motion['controls']['rack']['value']==.5 and len(w.undo_stack)==1
    assert w.motion_sliders['rack'].value()==500
    from studio.motion_validation import motion_range_report
    w.job_done(w.revision,'motion_diagnostics',motion_range_report(w.p))
    assert 'invalid source travel' in w.motion_warning.text()
    text=w.motion_warning.text();w.job_done(w.revision-1,'motion_diagnostics',{'warnings':['stale']})
    assert w.motion_warning.text()==text


def test_plain_document_clears_previous_motion_tooltip(desktop):
    from studio.motion_validation import motion_range_report
    w=desktop;p=axial_fixture();p.motion['laws'][0].update(control='zoom',samples=[[0,0],[.1,-6],[.2,0],[1,0]])
    p.motion['controls']={};w.replace_document(p);w.present_motion_findings(motion_range_report(w.p))
    assert 'Invalid travel:' in w.zoom.toolTip()
    w.replace_document(example())
    assert 'Invalid travel:' not in w.zoom.toolTip() and not w.motion_warning.isVisible()
