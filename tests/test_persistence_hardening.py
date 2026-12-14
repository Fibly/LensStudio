import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from studio.model import example, Project
from studio.library import Library
from studio.project_bundle import save_bundle, load_bundle


def test_failed_save_preserves_document_and_cleans_its_temporary_file(tmp_path, monkeypatch):
    target=tmp_path/'design.lens';p=example();p.save(target);before=target.read_bytes()
    sentinel=tmp_path/'design.lens.tmp';sentinel.write_text('another writer owns this')
    def denied(*args):raise PermissionError('injected replace failure')
    monkeypatch.setattr(os,'replace',denied)
    p.name='Modified'
    with pytest.raises(PermissionError):p.save(target)
    assert target.read_bytes()==before
    assert sentinel.read_text()=='another writer owns this'
    assert sorted(f.name for f in tmp_path.iterdir())==['design.lens','design.lens.tmp']


def test_two_processes_publish_shapes_without_losing_catalog_entries(tmp_path):
    script='''from studio.library import Library
from studio.model import example
import sys
lib=Library(sys.argv[1]);p=example()
for i in range(30):lib.save_shape(p,[0],sys.argv[2]+str(i),'profile')
'''
    processes=[subprocess.Popen([sys.executable,'-c',script,str(tmp_path),name],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for name in ('A','B')]
    outcomes=[proc.communicate(timeout=30) for proc in processes]
    assert all(proc.returncode==0 for proc in processes),outcomes
    entries=Library(tmp_path).entries()
    assert {e['name'] for e in entries}=={name+str(i) for name in ('A','B') for i in range(30)}
    assert len({e['id'] for e in entries})==60


@pytest.mark.parametrize('name',['assets/NUL.txt','assets/file.','assets/folder /file','assets/../hidden'])
def test_bundle_rejects_unsafe_windows_asset_names_before_extracting(tmp_path,name):
    path=tmp_path/'bad.lenspack';data=b'asset'
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('project.json',json.dumps(example().to_dict()))
        z.writestr('assets.json',json.dumps({name:hashlib.sha256(data).hexdigest()}))
        z.writestr(name,data)
    with pytest.raises(ValueError,match='Unsafe'):load_bundle(path)
    assert not path.with_suffix('.assets').exists()


def test_bundle_rejects_duplicate_archive_members(tmp_path):
    path=tmp_path/'duplicate.lenspack'
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('project.json',json.dumps(example().to_dict()))
        z.writestr('assets.json','{}')
        with pytest.warns(UserWarning):z.writestr('project.json',json.dumps(example().to_dict()))
    with pytest.raises(ValueError,match='Duplicate'):load_bundle(path)


def test_loading_replacement_bundle_does_not_change_previous_project_assets(tmp_path):
    p=example();asset=tmp_path/'material.json';asset.write_text('first asset');p.jitter['reference_model']=str(asset)
    bundle=tmp_path/'portable.lenspack';save_bundle(p,bundle);first=load_bundle(bundle)
    old_path=Path(first.jitter['reference_model']);assert old_path.read_text()=='first asset'
    asset.write_text('second asset');save_bundle(p,bundle);second=load_bundle(bundle)
    assert old_path.read_text()=='first asset'
    assert Path(second.jitter['reference_model']).read_text()=='second asset'


def test_recovery_excludes_live_sessions_and_preserves_separate_documents(tmp_path):
    from studio.recovery import RecoverySession
    a=RecoverySession(tmp_path);b=RecoverySession(tmp_path)
    try:
        p=example();p.name='First';p.save(a.path)
        p.name='Second';p.save(b.path)
        assert a.path!=b.path and not a.candidates() and not b.candidates()
        a.close()
        assert b.candidates()==[a.path]
        assert Project.load(a.path).name=='First' and Project.load(b.path).name=='Second'
    finally:a.close();b.close()
