import pytest
from studio.model import example,Project
from studio.parameters import expression


def ref(p,i,prop='radius'):return {'surface_uid':p.surfaces[i].uid,'property':prop}


def test_pickups_follow_editing_native_roundtrip_and_solver_changes():
    from studio.optimize import put_parameter
    p=example();p.links=[{'target':ref(p,1),'expression':'-r','inputs':{'r':ref(p,0)}}]
    p.surfaces[0].radius=60;p.validate();assert p.surfaces[1].radius==-60
    q=Project.from_dict(p.to_dict());put_parameter(q,ref(q,0),75);q.validate();assert q.surfaces[1].radius==-75
    with pytest.raises(ValueError,match='linked'):put_parameter(q,ref(q,1),-80)


def test_pickup_dimensions_cycles_and_unsafe_syntax_are_rejected():
    p=example();a,b=ref(p,0),ref(p,1)
    p.links=[{'target':b,'expression':'r+1*deg','inputs':{'r':a}}]
    with pytest.raises(ValueError,match='Unit mismatch'):p.validate()
    p.links=[{'target':b,'expression':'r','inputs':{'r':a}},{'target':a,'expression':'r','inputs':{'r':b}}]
    with pytest.raises(ValueError,match='cycle'):p.validate()
    with pytest.raises(ValueError):expression('__import__("os").system("x")',{})
    assert expression('2*cm+500*um',{}).value==20.5
    assert expression('sin(90*deg)',{}).value==pytest.approx(1)


def test_fixed_and_bounded_parameters_are_optional():
    p=example();p.parameter_rules=[{**ref(p,0),'lower':40,'upper':60}];p.validate()
    p.surfaces[0].radius=70
    with pytest.raises(ValueError,match='bounds'):p.validate()
    p.parameter_rules=[{**ref(p,0),'fixed':True,'value':70}];p.validate();p.surfaces[0].radius=71
    with pytest.raises(ValueError,match='Fixed'):p.validate()
