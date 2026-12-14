from studio.model import example,Surface
from studio.motion_validation import motion_range_report


def coupled():
    p=example();p.surfaces=[Surface(0,4,3,'Air','plane'),Surface(0,0,3,'Air','plane')]
    p.motion={'enabled':True,'controls':{'a':{'value':0.},'b':{'value':1.}},'laws':[
        {'control':'a','after_uid':p.surfaces[0].uid,'min':-6.,'max':0.},
        {'control':'b','after_uid':p.surfaces[0].uid,'min':0.,'max':6.}]}
    p.validate();return p


def test_conditional_ranges_refresh_when_another_control_moves():
    p=coupled();before=p.to_dict();first=motion_range_report(p)
    assert first['controls']['a']['current_invalid_intervals']==[]
    p.motion['controls']['b']['value']=0.;p.motion['controls']['a']['value']=1.;p.validate()
    second=motion_range_report(p)
    invalid=second['controls']['a']['current_invalid_intervals']
    assert len(invalid)==1 and abs(invalid[0]['end']-1/3)<1e-12
    assert first['signature']!=second['signature']
    assert before['motion']['laws']==p.to_dict()['motion']['laws']


def test_current_valid_zoom_is_not_labelled_invalid_by_another_configuration():
    p=coupled();p.motion['controls']['b']['value']=0;p.motion['controls']['a']['value']=1
    p.surfaces[-1].group='moving';p.configurations[1]['groups']={'moving':6.};p.zoom=1.
    p.validate();info=motion_range_report(p)['controls']['a']
    assert info['current_invalid_intervals']==[]
    assert info['across_zoom_invalid_intervals']
    assert info['condition']['zoom']==1.


def test_transformed_axial_travel_does_not_claim_whole_range_certification():
    p=coupled();p.surfaces[-1].tilt=[0,1,0]
    report=motion_range_report(p)
    assert all(c['status']=='runtime_validation' for c in report['controls'].values())
