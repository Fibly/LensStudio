from studio.exchange import read_lenssim


def test_coincident_internal_stop_stays_between_source_elements(tmp_path):
    source=tmp_path/'coincident-internal-stop.txt'
    source.write_text('\n'.join(f'{k} = {v}' for k,v in {
        'lens name':'First-party internal stop','unit scale':.001,
        'aperture idx':1,'aperture r':4.,'aperture d':0.,
        'r1':100.,'r2':-100.,'d1':4.,'d2':6.,'ior1':1.5,'dia1':20.,
        'r3':120.,'r4':-120.,'d3':4.,'ior2':1.5,'dia3':20.,
        'focus mode':2,'sensor pos':50.
    }.items()),encoding='utf8')
    p=read_lenssim(source)
    assert [s.kind for s in p.surfaces]==['sphere','sphere','stop','sphere','sphere']
    assert p.positions()[2]==p.positions()[3]==10.
    assert p.surfaces[1].thickness==6. and p.surfaces[2].thickness==0.
    assert p.provenance['source_records']['aperture idx']=='1'
