"""Verify final frozen bytecode against the current source, including lazy bridge."""
import argparse,hashlib,json,types
from pathlib import Path
from PyInstaller.archive.readers import CArchiveReader
from qualify_release063 import ROOT,source_hash

def canonical(code):
    if isinstance(code,types.CodeType):
        return (code.co_code,code.co_argcount,code.co_posonlyargcount,code.co_kwonlyargcount,
                code.co_nlocals,code.co_stacksize,code.co_flags,canonical(code.co_consts),
                code.co_names,code.co_varnames,code.co_freevars,code.co_cellvars,
                code.co_firstlineno,code.co_linetable,code.co_exceptiontable)
    if isinstance(code,tuple):return tuple(canonical(value) for value in code)
    return code

parser=argparse.ArgumentParser();parser.add_argument('--executable',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();exe=args.executable.resolve()
before=source_hash();archive=CArchiveReader(str(exe));pyz=archive.open_embedded_archive('PYZ.pyz');checked=[]
qualification_helpers={'studio.scientific_reference','studio.scientific_polynomial'}
for path in sorted((ROOT/'studio').rglob('*.py')):
    parts=list(path.relative_to(ROOT).with_suffix('').parts)
    if parts[-1]=='__init__':parts.pop()
    name='.'.join(parts)
    if name in qualification_helpers:continue # Used only by independent offline path-verification scripts.
    assert name in pyz.toc,'Missing runtime module: '+name
    frozen=pyz.extract(name);current=compile(path.read_bytes(),str(path),'exec')
    assert canonical(current)==canonical(frozen),name
    checked.append(name)
assert 'studio.app' in checked and 'studio.bridge' in checked and 'studio.ui.dashboard' in checked
native={}
for path in [* (ROOT/'studio').glob('_core*.pyd'),ROOT/'studio'/'lens_gpu.dll',ROOT/'studio'/'lens_scene.dll',ROOT/'studio'/'query.ptx',* (ROOT/'studio'/'assets').rglob('*')]:
    if not path.is_file():continue
    packaged=exe.parent/'_internal'/path.relative_to(ROOT)
    expected=hashlib.sha256(path.read_bytes()).hexdigest()
    assert packaged.is_file() and hashlib.sha256(packaged.read_bytes()).hexdigest()==expected,str(path)
    native[path.relative_to(ROOT).as_posix()]=expected
after=source_hash();assert before==after,'Source changed during frozen verification'
report={'passed':True,'source_sha256_before':before,'source_sha256_after':after,'native_and_asset_hashes':native,
        'executable_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),'modules':checked,
        'method':'Compare recursively normalized frozen code objects to current source compilation. Bytecode, constants, names, signatures, flags, exception tables and line tables must match; only file paths are ignored.'}
args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2))
print('Verified current frozen source for',len(checked),'modules')
