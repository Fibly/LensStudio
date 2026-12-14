"""Compare frozen code objects and every native/shader/model asset with source."""
import argparse,hashlib,json,marshal,sys,types
from pathlib import Path
from PyInstaller.archive.readers import CArchiveReader
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from studio.release import source_manifest

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def normalized(code):
    return code.replace(co_filename='<qualified>',co_consts=tuple(normalized(c) if isinstance(c,types.CodeType) else c for c in code.co_consts))
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--package',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    before=source_manifest(ROOT)['source_sha256'];exe=args.package/'LensStudio.exe'
    archive=CArchiveReader(str(exe));pyz=archive.open_embedded_archive(next(n for n in archive.toc if n.endswith('.pyz')))
    assert not any(n.split('.')[0] in ('sklearn','joblib','cloudpickle','threadpoolctl','torch') for n in pyz.toc),'Training dependency leaked into runtime'
    modules={};assets={}
    for name in sorted(n for n in pyz.toc if n=='studio' or n.startswith('studio.')):
        path=ROOT/(name.replace('.','/')+'.py')
        if not path.exists():path=ROOT/name.replace('.','/')/'__init__.py'
        expected=normalized(compile(path.read_bytes(),str(path),'exec',optimize=0));actual=normalized(pyz.extract(name))
        assert expected==actual,f'Frozen code mismatch: {name}'
        modules[name]=sha(path)
    assert normalized(marshal.loads(archive.extract('launch')))==normalized(compile((ROOT/'launch.py').read_bytes(),'launch.py','exec',optimize=0))
    for path in (ROOT/'studio').rglob('*'):
        if not path.is_file() or '__pycache__' in path.parts:continue
        if path.suffix not in ('.dll','.pyd','.ptx') and 'assets' not in path.parts:continue
        relative=path.relative_to(ROOT);frozen=args.package/'_internal'/relative
        assert frozen.exists() and sha(path)==sha(frozen),f'Frozen asset mismatch: {relative}'
        assets[relative.as_posix()]=sha(path)
    assert len(modules)>120
    after=source_manifest(ROOT)['source_sha256'];assert before==after
    report={'passed':True,'source_sha256_before':before,'source_sha256_after':after,'modules':modules,'native_and_asset_hashes':assets,'executable_sha256':sha(exe)}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2))
    print(f'Verified {len(modules)} frozen modules and {len(assets)} native/assets; {before}')
if __name__=='__main__':main()
