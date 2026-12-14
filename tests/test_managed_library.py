from studio.model import example


def test_library_import_preserves_source_and_deduplicates_content(tmp_path):
    from studio.library import Library
    source=tmp_path/'source.lens';example().save(source);before=source.read_bytes()
    library=Library(tmp_path/'library');first=library.import_file(source)
    second=library.import_file(source)
    assert first['id']==second['id'] and source.read_bytes()==before
    assert len(library.entries())==1
    q=library.open(first['id']);q.surfaces[0].radius=77
    assert library.open(first['id']).surfaces[0].radius==50


def test_shape_insertion_remaps_ids_and_profile_keeps_medium_and_spacing(tmp_path):
    from studio.library import Library
    library=Library(tmp_path/'library');p=example()
    entry=library.save_shape(p,[0,1],'Element','element')
    q,ids=library.insert_shape(p,entry['id'],2)
    assert len(q.surfaces)==4 and len({s.uid for s in q.surfaces})==4
    entry=library.save_shape(p,[0],'Profile','profile')
    source=example();source.surfaces[1].thickness=7
    q,ids=library.insert_shape(source,entry['id'],1,apply_profile=True)
    assert q.surfaces[1].material=='Air' and q.surfaces[1].thickness==7
    assert q.surfaces[1].radius==50


def test_lenssim_scaled_coefficients_and_motion(tmp_path):
    from studio.exchange import read_lenssim
    source=tmp_path/'source.txt'
    source.write_text('unit scale = 0.01\nior1 = 1.5\nV1 = 50\nr1 = 5\nr2 = -5\nd1 = 0.5\nd2 = 1\ndia1 = 2\ndia2 = 2\nasphere surface idx 01 = 1\nC5 01 = 1e-12\nzoom01 idx = 1\nzoom01 min = 0\nzoom01 max = 1\nfocus mode = 2\nsensor pos = 10\n')
    p=read_lenssim(source)
    assert p.surfaces[0].radius==50 and p.surfaces[0].thickness==5
    assert p.surfaces[0].coefficients[4]==1e-23
    assert p.motion['enabled'] and p.positions(0)==[0,5]


def test_opticalbench_resolves_variables_and_stop(tmp_path):
    from studio.importing import import_project
    source=tmp_path/'bench.txt'
    source.write_text('[Descriptive Data]\nTitle\tBench test\n[Variable Distances]\nBf\t45\n[Lens Data]\n1\t50\t5\t1.5\t50\t25\n2\t-50\t2\t\t\t25\n3AS\tAS\tBf\t\t\t10\n')
    p=import_project(source).project
    assert p.name=='Bench test' and p.surfaces[-1].kind=='stop'
    assert p.image_plane()==52
