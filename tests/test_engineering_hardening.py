import numpy as np
import pytest
from studio.model import example, Surface


def test_independent_merit_selectors_do_not_evaluate_unrequested_combined_pose():
    from studio.optimize import merit
    p=example();p.analysis['backend']='cpu';p.fields=[0.];p.wavelengths=[.5875618]
    p.motion={'enabled':True,'focus_factor':0.,'controls':{'a':{'value':0.},'b':{'value':0.}},'laws':[{'control':c,'after_uid':p.surfaces[0].uid,'affected_uids':[s.uid for s in p.surfaces],'min':0.,'max':30.} for c in ('a','b')]}
    ops=[{'type':'sensor_distance','target':p.sensor_distance,'weight':1.,'tolerance':1.,'selector':{'controls':{c:[0.,1.]}}} for c in ('a','b')]
    result=merit(p,ops,n=5)
    np.testing.assert_array_equal(result[0],0.)


def test_decentered_aperture_overlap_has_measured_clearance():
    from studio.engineering import constraint_report
    p=example();p.surfaces=[Surface(0,1,12.5,'Air','plane'),Surface(0,0,2,'Air','plane',decenter=[8.,0.,0.])];p.sensor_distance=20.;p.analysis['backend']='cpu'
    p.constraints={'enabled':True,'min_clearance_mm':2.}
    report=constraint_report(p);assert not report['met']
    row=next(c for c in report['conditions'][0]['checks'] if c['quantity']=='air_clearance_mm')
    assert row['sampled_min']==pytest.approx(1.) and not row['met']
    p.constraints['min_clearance_mm']=.5;assert constraint_report(p)['met']


def test_immersed_single_refractor_principal_planes_are_at_its_vertex():
    from studio.engineering import system_report
    p=example();name=p.surfaces[0].material;p.materials[name].formula='constant';p.materials[name].coefficients=[1.5]
    p.surfaces=[Surface(50,0,3,name,'sphere')];p.sensor_distance=20.;p.analysis['backend']='cpu';p.fields=[0.]
    report=system_report(p,n=7)
    for point in report['paraxial']['principal_cardinal_points']:
        assert point['front_principal_z_mm']==pytest.approx(0.,abs=1e-5)
        assert point['rear_principal_z_mm']==pytest.approx(0.,abs=1e-5)
        assert point['object_efl_mm']==pytest.approx(100.,abs=1e-4)


@pytest.mark.parametrize('field,value',[('dn_absolute_dT',-.1),('dn_absolute_dT',float('nan')),('cte_per_K',float('nan'))])
def test_invalid_thermal_data_isolated_from_ordinary_preview(field,value):
    from studio.physical_models import preview_project,validate_models,ModelDataError
    p=example();p.physics.update(thermal=True,temperature_C=40.,mount_cte_per_K=0.)
    p.materials[p.surfaces[0].material].thermooptic={'formula':'linear_absolute','dn_absolute_dT':0.,'cte_per_K':0.,field:value}
    with pytest.raises(ModelDataError):validate_models(p,p.wavelengths)
    q,warnings=preview_project(p);assert not q.physics['thermal'] and warnings
