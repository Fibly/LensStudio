import pytest
from studio.model import example, Surface


def fixture():
    p=example();p.surfaces=[Surface(0,10,5,'Air','plane') for _ in range(4)]
    p.sensor_distance=20
    return p


def test_surface_drag_keeps_neighbors_and_sensor_fixed():
    from studio.construction import move_selection
    p=fixture();q=move_selection(p,[1],3)
    assert q.positions()==[0,13,20,30]
    assert q.image_plane()==50
    assert p.positions()==[0,10,20,30]


def test_front_surface_move_rebases_without_moving_other_geometry():
    from studio.construction import move_selection
    q=move_selection(fixture(),[0],2)
    assert q.positions()==[0,8,18,28]
    assert q.image_plane()==48


def test_group_drag_preserves_internal_spacing_and_zoom_offsets():
    from studio.construction import move_selection
    p=fixture();p.surfaces[1].group=p.surfaces[2].group='G'
    p.configurations[1]['groups']['G']=2
    q=move_selection(p,[1,2],3)
    assert q.positions()==[0,13,23,30]
    assert q.positions(1)==[0,15,25,30]
    assert q.image_plane()==50
    with pytest.raises(ValueError):move_selection(p,[1,2],20)


def test_reorder_remaps_focus_and_optimizer_references():
    from studio.construction import restructure
    p=fixture();p.focusing={'enabled':False,'groups':[{'name':'F','surfaces':[1,2],'travel':[-1,1]}],'samples':[]}
    p.optimization['variables']=[{'surface':1,'property':'radius','lower':2,'upper':20}]
    q,note=restructure(p,'reorder',[1,2],4)
    assert q.focusing['groups'][0]['surfaces']==[2,3]
    assert q.optimization['variables'][0]['surface']==2
    assert q.image_plane()==50


def test_duplicate_does_not_duplicate_constraints_or_group_identity():
    from studio.construction import restructure
    p=fixture();p.surfaces[1].group=p.surfaces[2].group='G'
    p.optimization['variables']=[{'surface':1,'property':'radius','lower':2,'upper':20}]
    q,note=restructure(p,'duplicate',[1,2])
    assert len(q.surfaces)==6
    assert q.surfaces[3].group==q.surfaces[4].group!='G'
    assert len(q.optimization['variables'])==1


def test_delete_removes_dangling_references_and_reports_them():
    from studio.construction import restructure
    p=fixture();p.optimization['variables']=[{'surface':1,'property':'radius','lower':2,'upper':20}]
    q,note=restructure(p,'delete',[1])
    assert not q.optimization['variables']
    assert 'constraint' in note.lower()
    with pytest.raises(ValueError):restructure(p,'delete',[0,1,2,3])


def test_focus_assembly_cannot_be_split_and_whole_delete_cleans_samples():
    from studio.construction import restructure
    p=fixture();p.focusing={'enabled':True,'groups':[{'name':'F','surfaces':[1,2],'travel':[-1,1]}],'samples':[{'distance_mm':2000,'offsets':{'F':.5}}]}
    with pytest.raises(ValueError):restructure(p,'delete',[1])
    q,note=restructure(p,'delete',[1,2])
    assert not q.focusing['groups'] and q.focusing['samples'][0]['offsets']=={}


def test_duplicate_rear_element_has_air_separation_and_keeps_internal_thickness():
    from studio.construction import restructure
    p=example();q,note=restructure(p,'duplicate',[0,1])
    assert q.positions()==[0,5,10,15]
    assert [s.material for s in q.surfaces]==['Glass','Air','Glass','Air']
    assert q.surfaces[2].thickness==p.surfaces[0].thickness


def test_regrouping_preserves_zoom_motion_and_does_not_silently_merge_different_motion():
    from studio.construction import restructure
    p=fixture();p.surfaces[1].group=p.surfaces[2].group='Rear';p.configurations[1]['groups']['Rear']=2
    q,note=restructure(p,'group',[1,2])
    assert q.positions(1)==p.positions(1)
    with pytest.raises(ValueError):restructure(p,'group',[0,1,2])
    with pytest.raises(ValueError):restructure(p,'ungroup',[1,2])
