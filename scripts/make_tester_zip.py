"""Create a versioned tester ZIP and a manifest of every bundled file."""
import sys,json,hashlib,zipfile
from pathlib import Path
folder=Path(sys.argv[1]).resolve();output=Path(sys.argv[2]).resolve()
if not (folder/'LensStudio.exe').is_file():raise SystemExit('Missing LensStudio.exe')
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as stream:
  for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
 return h.hexdigest()
manifest={str(p.relative_to(folder)).replace('\\','/'):sha(p) for p in sorted(folder.rglob('*')) if p.is_file() and p.name!='manifest-sha256.json'}
(folder/'manifest-sha256.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
 for path in sorted(folder.rglob('*')):
  if path.is_file():archive.write(path,str(Path('LensStudio')/path.relative_to(folder)))
checksum=sha(output);output.with_suffix(output.suffix+'.sha256').write_text(checksum+'  '+output.name+'\n',encoding='ascii')
print(json.dumps({'path':str(output),'bytes':output.stat().st_size,'sha256':checksum,'files':len(manifest)},indent=2))
