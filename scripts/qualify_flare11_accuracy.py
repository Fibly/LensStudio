"""Final-source flare accuracy against retained independent dense point bins."""
import argparse,sys,json,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.render import GPU
from studio.flare_preview import PhysicalFlarePreview
from studio.model import example
from studio.startup import build_identity

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=Path('validation/performance11/flare-accuracy'));args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True);g=GPU();rows=[]
    try:
        for name,light in (('Zoom study',.1),('Double Gauss study',.1),('Double Gauss study',.35)):
            project=example(name);project.preview['light_x']=light
            path=Path('validation/preview8/dense-final')/(name.replace(' ','-')+'-'+str(light)+'-reference.npy');reference=np.load(path)
            image,_,report=PhysicalFlarePreview().render(project,320,180,g,grid=65,refinement=2)
            energy=abs(image.sum((0,1))-reference.sum((0,1)))/np.maximum(reference.sum((0,1)),1e-30);l1=float(abs(image-reference).sum()/max(reference.sum(),1e-30))
            rows.append({'lens':name,'source_x':light,'energy_error_rgb':energy.tolist(),'normalized_l1':l1,'passed':bool(energy.max()<.02 and l1<.05),'reference_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'reference':'preview8/dense-final, independent4-million-point Sobol bins per path/band, same optical prescription/conditions','report':report})
            print(name,light,'energy',float(energy.max()),'L1',l1,flush=True)
        (args.output/'report.json').write_text(json.dumps({'build':build_identity(),'cases':rows,'passed':all(r['passed'] for r in rows),'limits':'Spatial reconstruction qualification for three grid65 refinement2 order2 cases at320x180. CPU event-reference regressions independently check shared transport. Does not qualify arbitrary caustics, all physical models, interaction grids or every order.'},indent=2))
    finally:g.close()
if __name__=='__main__':main()
