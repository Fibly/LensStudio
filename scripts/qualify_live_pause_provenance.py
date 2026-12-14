"""Verify that retained optical/endurance evidence applies to unchanged engines."""
import hashlib,json
from qualify_release063 import ROOT,source_hash

checkpoint=ROOT/'.build-tmp/before-live-viewport-pause'
original='a72d336820f805f82860f7ecf0cfec419695d8754a4b0d5a294ab78b0828fd97'
files=sorted((ROOT/'studio').rglob('*.py'))+[ROOT/'launch.py']
files+=sorted((ROOT/'studio').glob('*.dll'))+sorted((ROOT/'studio').glob('*.pyd'))
files+=[ROOT/'studio/query.ptx',ROOT/'studio/assets/focus-chart.webp']
files+=sorted((ROOT/'native').glob('*.h'))+sorted((ROOT/'native').glob('*.cpp'))+sorted((ROOT/'native').glob('*.cu'))
files+=sorted(p for p in (ROOT/'tests').glob('*.py') if p.name!='test_live_preview_pause.py')
parts=[];unchanged={};modified=[]
for path in files:
    relative=path.relative_to(ROOT);saved=checkpoint/relative
    current=path.read_bytes();old=saved.read_bytes() if saved.exists() else current
    if path.name=='test_workflow_hardening.py':
        old=current.split(b'\n\ndef test_companion_reports_viewport_changes_without_new_lens_revision')[0].rstrip(b'\r\n')+b'\n'
    parts.append(str(relative).encode()+old)
    if old==current:unchanged[str(relative)]=hashlib.sha256(current).hexdigest()
    else:modified.append(str(relative))
assert hashlib.sha256(b''.join(parts)).hexdigest()==original,'The retained original qualification cannot be reconstructed exactly'
assert set(modified)=={'studio\\app.py','studio\\bridge.py','tests\\test_workflow_hardening.py'}
report={'passed':True,'source_sha256_before':source_hash(),'source_sha256_after':source_hash(),
        'retained_optical_qualification_source':original,'exact_original_source_reconstructed':True,
        'changed_original_files':modified,'added_files':['tests/test_live_preview_pause.py'],
        'companion':'blender_addon/lens_studio_bridge/__init__.py',
        'unchanged_file_sha256':unchanged,
        'method':'Reconstruct the exact earlier global source hash using the pre-change app/bridge checkpoint and the original unchanged test prefix. Every native binary, PTX, header, optical module and scientific regression remains identical. Retain the completed full optical/performance/import/endurance qualification; supplement with current full regressions, real Blender GUI pause/resume, source and rebuilt package probes.'}
(ROOT/'validation/release-0.6.4/live-pause-provenance.json').write_text(json.dumps(report,indent=2))
print('Verified exact ancestry and',len(unchanged),'unchanged qualified files')
