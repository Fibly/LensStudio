import json,os,subprocess
from pathlib import Path
from studio.model import example
from studio.optics import autofocus
from studio.bridge import payload
from PIL import Image
import numpy as np
root=Path(__file__).resolve().parents[1]
import shutil
exe = os.environ.get('BLENDER_EXE') or shutil.which('blender')
if not exe:
    raise FileNotFoundError('Set BLENDER_EXE to your Blender executable or add it to PATH.')
exe = Path(exe)
env=os.environ.copy();env['BLENDER_USER_CONFIG']=str(root/'validation/blender-config');env['OPTIX_CACHE_PATH']=str(root/'validation/optix-cache')
for case,name in [('sphere','Studio singlet'),('cylinder','Anamorphic study'),('asphere','Studio singlet'),('doublet','Achromatic doublet'),('stop','Zoom study')]:
    p=example(name)
    if case=='asphere':p.surfaces[0].kind='asphere';p.surfaces[0].coefficients[0]=1e-6
    if case=='stop':
        from studio.model import Surface
        p.surfaces[1].thickness=7;p.surfaces.insert(2,Surface(0,8,3,'Air','stop'))
    p=autofocus(p,3000);values=payload(p);count=sum(k.startswith('r') and k[1:].isdigit() for k in values)
    (root/'validation/bridge-state.json').write_text(json.dumps({'protocol':1,'case':case,'revision':1,'surface_count':count,'values':values}))
    run=subprocess.run([str(exe),'--background','--factory-startup','--python',str(root/'scripts/blender_smoke.py')],env=env,cwd=root,capture_output=True,text=True)
    (root/'validation'/f'blender-{case}.log').write_text(run.stdout+run.stderr)
    result=json.loads((root/'validation'/f'blender-{case}-result.json').read_text())
    if 'error' in result:raise RuntimeError(result['error'])
    for device in ['CPU','OPTIX']:
        im=np.array(Image.open(root/'validation'/f'blender-{case}-{device}.png'))[:,:,:3]
        if im.std()<10:raise RuntimeError(f'{case} {device} image lacks expected checker contrast')
        result[device+'_image_std']=float(im.std())
    (root/'validation'/f'blender-{case}-result.json').write_text(json.dumps(result,indent=2));print(case,result)
