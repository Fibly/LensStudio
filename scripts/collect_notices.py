"""Copy installed dependency notices into a local distribution, without fetching code."""
import importlib.metadata,re,sys,shutil
from pathlib import Path
destination=Path(sys.argv[1]);destination.mkdir(parents=True,exist_ok=True);index=[]
for dist in sorted(importlib.metadata.distributions(),key=lambda d:d.metadata.get('Name','').lower()):
    name=dist.metadata.get('Name','unknown');folder=destination/re.sub(r'[^A-Za-z0-9_.-]','_',name);copied=[]
    for entry in dist.files or []:
        source=Path(dist.locate_file(entry));upper=source.name.upper()
        if source.is_file() and source.suffix.lower() in ('','.txt','.md','.rst') and any(word in upper for word in ('LICENSE','COPYING','NOTICE')):
            folder.mkdir(exist_ok=True);target=folder/(str(len(copied)+1)+'-'+source.name);target.write_bytes(source.read_bytes());copied.append(target.name)
    index.append(f'{name} {dist.version}\nLicense metadata: {dist.metadata.get("License-Expression") or dist.metadata.get("License") or "See installed package notices"}\nCopied notices: {", ".join(copied) or "No standalone notice file found"}\n')
root=Path(__file__).resolve().parents[1]
cuda,optix=map(Path,sys.argv[2:4])
additional={
    'Python/LICENSE.txt': Path(sys.base_prefix)/'LICENSE.txt',
    'Qt/GPL-3.0.txt': root/'LICENSE',
    'Qt/LGPL-3.0.txt': root/'COPYING.LESSER',
    'NVIDIA/CUDA-EULA.txt': cuda/'EULA.txt',
    'NVIDIA/OptiX-LICENSE.txt': optix/'LICENSE.txt',
    'NVIDIA/OptiX-third-party.txt': optix/'OptiX_ThirdParty_Licenses.txt',
}
for relative,source in additional.items():
    target=destination/relative
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(source,target)
index.insert(0,'See ../NOTICE.md for source locations and license terms. Qt, PySide6 and Shiboken use the open-source terms in Qt/.\n'
             +'Additional notices: '+', '.join(additional)+'\n')
(destination/'INDEX.txt').write_text('\n'.join(index),encoding='utf8')
