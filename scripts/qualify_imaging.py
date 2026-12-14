"""Produce portable numerical qualification evidence from stored independent data."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import Project
from studio.optics import PreparedOptics,analyze
p=Project.load('examples/Geiser-Sasian-triplet.lens');data=json.loads(Path('validation/reference/sasian-triplet.json').read_text());report={'reference_versions':data['versions'],'reference_url':data['url'],'gates':data['gates'],'backends':{}}
for backend in ['cpu','cuda']:
 p.analysis['backend']=backend;prepared=PreparedOptics(p);position=[];direction=[]
 # Direct fixture rays use enlarged clear apertures to isolate intersection/refraction accuracy.
 direct=p.clone()
 for s in direct.surfaces:s.aperture=10.1
 traced=PreparedOptics(direct)
 for f in data['rays']:
  r=traced.trace([f['origin']],[f['direction']],f['wavelength_um'])[0]
  assert r[8];position.append(float(np.linalg.norm(r[:2]-f['image_xy'])));direction.append(float(np.linalg.norm(r[3:6]-f['image_direction'])))
 p.wavelengths=[.5875618];p.analysis['wavelength_weights']=[1.];a=analyze(p,n=17);spots=[]
 for row,f in zip(a['rows'],data['spot_fixtures']):
  error=abs(row['rms_mm']-f['rms_mm']);gate=max(.0001,.01*f['rms_mm']);assert error<=gate
  spots.append({'field_y_deg':f['field_y_deg'],'reference_rms_mm':f['rms_mm'],'app_rms_mm':row['rms_mm'],'absolute_error_mm':error,'gate_mm':gate})
 report['backends'][backend]={'active_backend':traced.backend,'max_ray_position_error_mm':max(position),'max_direction_vector_error':max(direction),'spots':spots}
 assert max(position)<=1e-6 and max(direction)<=1e-8
 prepared.close();traced.close()
report['scope']='60 direct triplet rays at three wavelengths; 17x17 physical-stop grids at 0,14.14,20 degrees. Published surface semi-apertures are used as physical clear radii; this is not a separately imposed 12.5 mm entrance-pupil diameter. Wave gates use independent analytic circular-pupil MTF/Airy/encircled-energy fixtures; no commercial parity claim.'
Path('validation/imaging-accuracy.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
