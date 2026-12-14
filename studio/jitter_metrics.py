"""Measured Jitter objectives over explicit XY, spectral, focus and source conditions."""
import hashlib,json,math,os
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
import numpy as np
from .jitter_contract import condition_rows
from .jitter_registry import GOALS,get_value,put_value
from .optimize import operand_error,search_backend


def matches(condition,goal):
    selector=goal.get('selector',{})
    for name,key in [('zooms','zoom'),('wavelengths','wavelength'),('distances','distance')]:
        values=selector.get(name)
        if values and not any(condition[key]==(math.inf if v=='infinity' else v) or np.isclose(condition[key],math.inf if v=='infinity' else v) for v in values):return False
    for name,key in [('fields','field'),('source_directions','source_direction')]:
        if selector.get(name) and not any(np.allclose(condition[key],v) for v in selector[name]):return False
    return all(condition['controls'].get(name) in values for name,values in selector.get('controls',{}).items())


def wave_coma(wave,wavelength):
    # Fit normalized Noll coma jointly with piston, tilt, defocus, astigmatism
    # and primary spherical. A clipped pupil need not make these modes orthogonal.
    x,y=np.asarray(wave['stop_xy_normalized']).T;r2=x*x+y*y
    basis=np.column_stack([np.ones(len(x)),2*x,2*y,np.sqrt(3)*(2*r2-1),np.sqrt(6)*(x*x-y*y),np.sqrt(6)*2*x*y,
                           np.sqrt(8)*(3*r2-2)*x,np.sqrt(8)*(3*r2-2)*y,np.sqrt(5)*(6*r2*r2-6*r2+1)])
    coefficients,_,rank,_=np.linalg.lstsq(basis,np.asarray(wave['opd_um'])/wavelength,rcond=None)
    if rank<9:raise ValueError('Wavefront coma fit is rank deficient')
    return float(np.hypot(*coefficients[6:8]))


def image_error(image,goal):
    path=Path(goal.get('reference_image',''))
    if not path.is_file() or path.suffix.lower()!='.npy':raise ValueError('Image matching requires a raw linear .npy reference with fixed physical coordinates')
    raw=path.read_bytes()
    if goal.get('reference_sha256') and hashlib.sha256(raw).hexdigest()!=goal['reference_sha256']:raise ValueError('The image reference changed after the immutable request was created')
    reference=np.load(BytesIO(raw),allow_pickle=False)
    if reference.shape!=image.shape or not np.isfinite(reference).all():raise ValueError('Reference image dimensions/channels must match the simulated image')
    return float(np.mean((np.asarray(image,dtype=float)-reference)**2))


def close(a,b):
    """numpy.isclose for two scalars (rtol 1e-5, atol 1e-8) without array overhead."""
    return abs(a-b)<=1e-8+1e-5*abs(b)


class Evaluator:
    def __init__(self,settings,cancel=None,gpu=None):
        self.settings=settings;self.cancel=cancel;self.gpu=gpu;self.cache={};self.measurements=0;self.cache_hits=0
    def poll(self):
        if self.cancel is not None and self.cancel.is_set():raise InterruptedError('Jitter cancelled')
    def __call__(self,project,grid,*,independent=False):
        self.poll();p=project.clone();p.validate()
        for path,digest in self.settings.get('scene_assets',{}).items():
            if not Path(path).is_file() or hashlib.sha256(Path(path).read_bytes()).hexdigest()!=digest:raise ValueError('The imported scene changed after the immutable request was created')
        from .fingerprints import optical_fingerprint,scene_fingerprint
        request_key=(optical_fingerprint(p),scene_fingerprint(p),grid,independent)
        if not independent and request_key in self.cache:self.cache_hits+=1;return self.cache[request_key]
        self.measurements+=1
        from .evaluation import EvaluationContext
        goals=[g for g in self.settings['goals'] if g.get('weight',1)>0]
        # Geometric heads already share one analyze() per condition group.
        # Fingerprinting a second cache cannot help that scalar fast path.
        reuse=any(g['type'] in ('transmission','field_curvature','directional_focus_x','directional_focus_y') or
                  GOALS[g['type']]['family'] in ('wave','bokeh') for g in goals)
        manager=EvaluationContext(self.cancel) if reuse or os.environ.get('LENSSTUDIO_EVALUATION_BATCH')=='1' else nullcontext(None)
        with manager as context:
            return self._evaluate(p,grid,independent,request_key,context)
    def evaluate_many(self,projects,grid,*,independent=False,max_evaluations=None):
        """Ordered scalar-equivalent measurements; failures never hide cancellation."""
        import copy
        results=[]
        for index,project in enumerate(projects):
            self.poll()
            if max_evaluations is not None and index>=max_evaluations:break
            try:
                before=self.measurements;data=self(project,grid,independent=independent)
                results.append({'status':'measured','data':copy.deepcopy(data),'error':None,'physical_evaluations':self.measurements-before})
            except ValueError as error:
                results.append({'status':'failed','data':None,'error':str(error),'physical_evaluations':self.measurements-before})
        return results
    def _evaluate(self,p,grid,independent,request_key,context):
        from .optics import analyze
        from .physical_models import validate_models
        from .design import manufacturing_check
        settings=self.settings;goals=[g for g in settings['goals'] if g.get('weight',1)>0];conditions=list(condition_rows(settings,p));limits=settings['constraints'];findings=[]
        if any(g['type'].endswith('image_mse') or g['type']=='image_mse' for g in goals):
            from .physical_models import preview_project
            _,warnings=preview_project(p)
            if warnings:raise ValueError('Image matching cannot silently simplify enabled physical models: '+' | '.join(warnings))
        if independent:p.analysis['backend']='cpu'
        elif all(GOALS[g['type']]['family']!='wave' for g in goals):search_backend(p,grid)
        validate_models(p,sorted({c['wavelength'] for c in conditions}))
        if p.constraints.get('enabled'):
            from .engineering import require_constraints
            proof=require_constraints(p,sorted({c['zoom'] for c in conditions}),sorted({c['distance'] for c in conditions}),self.cancel)
            findings.append(proof)
        analyses={};bundles={};waves={};flare={};images={};focus={};measured=[[] for _ in goals];details=[[] for _ in goals]
        def group(c):return (c['zoom'],c['distance'],json.dumps(c['controls'],sort_keys=True))
        def image_waves(c,goal):
            if goal.get('spectral_mode','polychromatic')=='monochromatic':return [c['wavelength']]
            return sorted({v['wavelength'] for v in conditions if group(v)==group(c) and matches(v,goal)})
        def at(c):
            q=p.clone();q.zoom=c['zoom']
            if np.isfinite(c['distance']):q.preview['distance']=c['distance']
            q.analysis['conjugate']='infinity' if np.isinf(c['distance']) else 'finite'
            q.preview.update(light_x=c['source_direction'][0],light_y=c['source_direction'][1])
            for name,value in c['controls'].items():q.motion['controls'][name]['value']=value
            return q
        def analysis(c):
            k=group(c)
            if k not in analyses:
                q=at(c);q.analysis['fields']=[{'x':f[0],'y':f[1],'weight':1.} for f in sorted({tuple(v['field']) for v in conditions if group(v)==k})]
                if limits.get('geometry',True):manufacturing_check(q,limits)
                q.wavelengths=sorted({v['wavelength'] for v in conditions if group(v)==k});q.analysis['wavelength_weights']=[]
                # Only vector distortion reads the chief-ray image mappings.
                analyses[k]=analyze(q,grid,self.cancel,distance=c['distance'],context=context,mappings=any(g['type']=='distortion' for g in goals),refine=False)
            a=analyses[k];index=next(i for i,r in enumerate(a['rows']) if close(r['field_deg'],c['field'][0]) and close(r['field_y_deg'],c['field'][1]) and close(r['wavelength_um'],c['wavelength']))
            return a,a['rows'][index],a['spots'][index]
        def bundle(c):
            from .bokeh import point_bundle,project_band
            k=(group(c),tuple(c['field']),c['wavelength'])
            if k not in bundles:
                q=at(c);q.wavelengths=[c['wavelength']];q.analysis['reference_wavelength']=c['wavelength']
                b=point_bundle(q,c['field'],distance=c['distance'],n=grid,cancel=self.cancel,context=context)[0]
                projected=project_band(b,q.image_plane());rays=projected[projected[:,8]>0]
                if len(rays)<3:raise ValueError('A selected field is blocked; fewer than three valid rays')
                b={**b,'rays':rays,'valid_rays':len(rays)}
                bundles[k]=(q,b,rays[:,:2])
            return bundles[k]
        def best_focus(c,criterion='both'):
            from .focal_surface import best_planes
            k=(group(c),tuple(c['field']),c['wavelength'],criterion)
            if k not in focus:
                q,b,points=bundle(c);r=b['rays'];slopes=r[:,3:5]/r[:,5,None]
                result=best_planes(points,slopes,r[:,7],minimum_z_shift=q.positions()[-1]-q.image_plane(),criterion=criterion)
                if result['status']!='sampled':raise ValueError('Best focus is unavailable: '+result['status'])
                focus[k]=result
            return focus[k]
        for c in conditions:
            self.poll();a,row,points=analysis(c)
            if not len(points) or not np.isfinite(points).all():raise ValueError('Blocked or numerically invalid field condition')
            if row['throughput_fraction']<limits.get('min_throughput',.05):raise ValueError('Pupil throughput is below the run constraint')
            for index,goal in enumerate(goals):
                if not matches(c,goal):continue
                kind=goal['type'];family=GOALS[kind]['family'];value=None
                if kind=='rms_spot':value=row['rms_mm']
                elif kind=='spot_circle':
                    from .focal_surface import enclosing_circle
                    value=enclosing_circle(points)[1]
                elif kind=='coma_proxy':
                    delta=points-points.mean(0);rms=np.sqrt(np.mean(np.sum(delta*delta,axis=1)));value=np.linalg.norm(np.mean(delta*np.sum(delta*delta,axis=1)[:,None],axis=0))/max(rms**3,1e-15)
                elif kind=='polychromatic_rms':
                    selected_waves=image_waves(c,{**goal,'spectral_mode':'polychromatic'})
                    # Equal spectral weights; each wavelength counts by its transmitted pupil area, as in its row.
                    selected=[r for r in a['rows'] if np.allclose([r['field_deg'],r['field_y_deg']],c['field']) and r['wavelength_um'] in selected_waves and r['throughput_fraction']>0]
                    weights=np.array([r['throughput_fraction'] for r in selected]);centers=np.array([[r['centroid_x_mm'],r['centroid_y_mm']] for r in selected])
                    center=np.average(centers,axis=0,weights=weights)
                    value=float(np.sqrt(np.average([r['rms_mm']**2+np.sum((c_-center)**2) for r,c_ in zip(selected,centers)],weights=weights)))
                elif kind in ('focal_length','focal_length_y','squeeze'):value=a['efl_y_mm']/a['efl_x_mm'] if kind=='squeeze' else a['efl_y_mm' if kind=='focal_length_y' else 'efl_x_mm']
                elif kind=='distortion':value=row['distortion_vector_percent']
                elif kind=='clipping':value=1-row['throughput_fraction']
                elif kind=='chromatic_displacement':
                    selected_waves=image_waves(c,goal)
                    centers=np.array([[r['centroid_x_mm'],r['centroid_y_mm']] for r in a['rows'] if np.allclose([r['field_deg'],r['field_y_deg']],c['field']) and r['wavelength_um'] in selected_waves]);value=float(np.linalg.norm(centers[:,None,:]-centers[None,:,:],axis=2).max())
                elif kind=='field_curvature':
                    circle=goal.get('criterion','circle')=='circle';mode='circle_shift_mm' if circle else 'rms_shift_mm';criterion='both' if circle else 'rms'
                    value=best_focus(c,criterion)[mode]-best_focus({**c,'field':goal.get('reference_field',[0,0])},criterion)[mode]
                elif kind.startswith('directional_focus_'):
                    q,b,points=bundle(c);slopes=b['rays'][:,3:5]/b['rays'][:,5,None];axis=0 if kind.endswith('x') else 1
                    aa=points[:,axis]-points[:,axis].mean();bb=slopes[:,axis]-slopes[:,axis].mean();den=bb@bb
                    if den<1e-20:raise ValueError('No finite directional focus')
                    value=-float(aa@bb)/den
                elif kind=='transmission':
                    q,b,_=bundle(c);value=float(b['rays'][:,7].sum()/b['total_rays'])
                elif kind=='illumination':
                    from .imaging import relative_illumination
                    q=at(c);q.wavelengths=[c['wavelength']];q.analysis.update(reference_wavelength=c['wavelength'],fields=[{'x':c['field'][0],'y':c['field'][1]}]);value=relative_illumination(q,grid,self.cancel)['rows'][-1]['projected_solid_angle_sr']
                elif family=='wave':
                    from .optics import wave_analysis
                    from .imaging import mtf_curves
                    k=(group(c),tuple(c['field']),c['wavelength'],int(goal.get('pixels',65)))
                    if k not in waves:waves[k]=wave_analysis(at(c),c['field'],c['wavelength'],grid,int(goal.get('pixels',65)),self.cancel,distance=c['distance'],context=context)
                    wave=waves[k]
                    if not wave['sampling_sufficient']:raise ValueError('Wave/MTF sampling is insufficient; increase pupil and image sampling/window')
                    if kind=='wavefront':value=wave['rms_waves']
                    elif kind=='wavefront_coma':value=wave_coma(wave,c['wavelength'])
                    else:
                        curve=mtf_curves(wave['psf'],wave['coordinates_mm'],c['field']);frequency=goal.get('frequency',30.)
                        if frequency>curve['frequency_cycles_mm'][-1]:raise ValueError('MTF frequency exceeds sampled bandwidth')
                        value=float(np.interp(frequency,curve['frequency_cycles_mm'],curve[goal.get('axis','tangential')]))
                elif family=='bokeh':
                    q,b,points=bundle(c);weights=b['rays'][:,7];center=np.average(points,axis=0,weights=weights);d=points-center
                    if kind=='bokeh_axis_ratio':
                        eigen=np.linalg.eigvalsh(np.einsum('ni,nj,n->ij',d,d,weights)/weights.sum());value=math.sqrt(max(eigen[-1],1e-30)/max(eigen[0],1e-30))
                    elif kind=='bokeh_encircled_energy':value=float(weights[np.linalg.norm(d,axis=1)<=goal.get('radius_mm',.05)].sum()/weights.sum())
                    else:
                        from .bokeh import bundle_image
                        if not goal.get('bounds_mm'):raise ValueError('Bokeh image matching requires fixed physical bounds_mm')
                        wavelengths=image_waves(c,goal);q.wavelengths=wavelengths;bands=[bundle({**c,'wavelength':w})[1] for w in wavelengths]
                        image,_=bundle_image(q,bands,pixels=int(goal.get('pixels',64)),bounds=goal['bounds_mm']);value=image_error(image,goal)
                elif family=='flare':
                    from .flare_preview import PhysicalFlarePreview
                    wavelengths=image_waves(c,goal) if kind=='flare_image_mse' else [c['wavelength']]
                    k=(group(c),tuple(c['source_direction']),tuple(wavelengths),int(goal.get('width',128)),int(goal.get('height',72)))
                    if k not in flare:
                        q=at(c);q.wavelengths=wavelengths
                        flare[k]=PhysicalFlarePreview().render(q,int(goal.get('width',128)),int(goal.get('height',72)),None if independent else self.gpu,self.cancel,grid=max(17,grid),refinement=1 if independent else 0)
                    image,ghosts,_=flare[k];chosen=[m for m in ghosts if not goal.get('path') or list(m['path'])==goal['path']]
                    if not chosen:raise ValueError('The reflection path matches no enabled path')
                    if kind=='flare_energy':value=sum(m['energy'] for m in chosen)
                    elif kind=='flare_image_mse':value=image_error(image,goal)
                    else:
                        active=[m for m in chosen if m['centroid_mm'] is not None]
                        if not active:raise ValueError('The reflection path is blocked or has no projected energy')
                        if kind in ('flare_x','flare_y'):
                            weight=np.array([m['energy'] for m in active]);weight=weight if weight.sum()>0 else np.ones(len(active));value=float(np.average([m['centroid_mm'][0 if kind=='flare_x' else 1] for m in active],weights=weight))
                        else:
                            axis=0 if kind=='flare_width' else 2;value=max(m['bounds_mm'][axis+1] for m in active)-min(m['bounds_mm'][axis] for m in active)
                elif kind=='image_mse':
                    from .render import cpu_preview
                    if not np.isfinite(c['distance']):raise ValueError('Scene image matching requires a finite scene distance')
                    q=at(c);q.wavelengths=image_waves(c,goal);key=(group(c),tuple(c['source_direction']),tuple(q.wavelengths),int(goal.get('width',128)),int(goal.get('height',72)),int(goal.get('samples',48)))
                    if key not in images:
                        spp=max(len(q.wavelengths),int(goal.get('samples',48)));spp=((spp+len(q.wavelengths)-1)//len(q.wavelengths))*len(q.wavelengths)
                        if q.preview.get('scene_path'):
                            from .scene import load_scene,render_scene
                            scene=load_scene(q.preview['scene_path'],q.preview.get('scene_normalization'),self.cancel,cpu=True)
                            try:
                                frames=[render_scene(q,scene,int(goal.get('width',128)),int(goal.get('height',72)),i,None,self.cancel,device=False) for i in range(spp)]
                                images[key]=np.mean(frames,axis=0)
                            finally:scene.close()
                        else:images[key]=sum(cpu_preview(q,int(goal.get('width',128)),int(goal.get('height',72)),i,False,self.cancel) for i in range(spp))/spp
                    value=image_error(images[key],goal)
                elif kind=='total_length':
                    q=at(c)
                    value=q.image_plane()-q.positions(distance=c['distance'])[0]
                elif kind=='package_diameter':
                    from .barrel import sections
                    value=2*max([s.aperture for s in p.surfaces]+[s['outer_radius'] for s in sections(p)] if p.barrel.get('enabled') else [s.aperture for s in p.surfaces])
                elif kind=='element_count':
                    from .transforms import complete_selection
                    value=len({tuple(complete_selection(p,[i])) for i,s in enumerate(p.surfaces) if s.material!='Air' and s.kind!='stop'})
                elif kind=='motion_span':
                    laws=[law for law in p.motion.get('laws',[]) if law['control']==goal.get('control','zoom')]
                    if not laws:raise ValueError('The motion goal requires an applicable mechanism')
                    value=max(max([law['min'],law['max'],*[v for f,v in law.get('samples',[])]])-min([law['min'],law['max'],*[v for f,v in law.get('samples',[])]]) for law in laws)
                elif kind=='motion_error':
                    q=at(c);target=goal.get('positions_mm');positions=q.positions(distance=c['distance'])
                    if target is None or len(target)!=len(positions):raise ValueError('Motion matching requires one target position per surface')
                    value=float(np.sqrt(np.mean((np.asarray(positions)-target)**2)))
                elif kind=='tolerance_robustness':
                    q=at(c);defs=goal.get('variables') or p.tolerancing.get('variables',[])
                    if not defs:raise ValueError('Define tolerance variables before selecting robustness')
                    rng=np.random.default_rng(settings['seed']);values=[]
                    for trial in range(max(4,int(goal.get('trials',8)))):
                        self.poll();perturbed=q.clone()
                        for v in defs:
                            ref=v.get('reference') or {k:v[k] for k in v if k not in ('lower','upper','distribution')}
                            put_value(perturbed,ref,get_value(q,ref)+rng.uniform(v['lower'],v['upper']))
                        perturbed.analysis['fields']=[{'x':c['field'][0],'y':c['field'][1]}];perturbed.wavelengths=[c['wavelength']]
                        values.append(analyze(perturbed,grid,self.cancel,distance=c['distance'],refine=False)['rows'][0]['rms_mm'])
                    value=max(values)
                if value is None or not np.isfinite(value):raise ValueError('Unavailable or nonfinite measured goal: '+kind)
                measured[index].append(float(value));details[index].append({**c,'value':float(value),'grid':grid})
        objectives=[];residual=[]
        for goal,values,rows in zip(goals,measured,details):
            if not values:raise ValueError('A goal selector matches no requested condition')
            value=max(values,key=lambda v:abs(operand_error(v,goal))) if goal.get('reduction','mean')=='worst' else float(np.mean(values))
            error=operand_error(value,goal);scaled=error/goal.get('tolerance',1.);r=math.sqrt(goal.get('weight',1.))*scaled;residual.append(r)
            objectives.append({'type':goal['type'],'value':value,'error':error,'normalized_error':abs(scaled),'units':GOALS[goal['type']]['units'],'weight':goal.get('weight',1.),'conditions':rows})
        with np.errstate(over='ignore'):merit=float(np.dot(residual,residual))
        # A tiny tolerance can overflow the squared residual; such a measurement is never accepted.
        if not math.isfinite(merit):raise ValueError('The measured merit is too large to compare; use larger goal tolerances')
        result={'merit':merit,'residual':residual,'objectives':objectives,'constraint_findings':findings,
                'condition_count':len(conditions),'qualification':{'numerical':True,'complete_conditions':True,'pupil_grid':grid,'sampling_converged':None,'wave_and_image_requirements_enforced':True}}
        if not independent:
            if len(self.cache)>=96:self.cache.pop(next(iter(self.cache)))
            self.cache[request_key]=result
        return result
