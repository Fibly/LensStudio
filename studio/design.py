"""Bounded stochastic lens design and fixed-image-plane floating-focus tools."""
import math
import numpy as np
from scipy.optimize import least_squares
from .optics import focal_lengths,autofocus,PreparedOptics,launch_bundle,image_scale
from .exchange import surface_sag

def suggest_focus_groups(p):
    """Partition at air gaps only, preserving complete cemented assemblies."""
    cells=[];start=0
    for i,s in enumerate(p.surfaces):
        if s.material=='Air' or i==len(p.surfaces)-1:
            cells.append(list(range(start,i+1)));start=i+1
    while len(cells)>5:
        i=min(range(len(cells)-1),key=lambda i:len(cells[i])+len(cells[i+1]))
        cells[i:i+2]=[cells[i]+cells[i+1]]
    return [{'name':f'Group {i+1}','surfaces':cell,'travel':[-10.,10.]} for i,cell in enumerate(cells)]

def focus_geometry_check(p):
    if p.constraints.get('enabled'):
        from .engineering import require_constraints
        require_constraints(p)


def validate_conditions(p,settings,zooms=None,distances=None,manufacturing=True):
    p.validate()
    zooms=zooms if zooms is not None else sorted({p.zoom,*[c['position'] for c in p.configurations]})
    samples=set(zooms)
    for a,b in zip(sorted(zooms),sorted(zooms)[1:]):samples.update(np.linspace(a,b,9))
    for zoom in samples:
        for distance in distances or [p.preview['distance']]:
            q=p.clone();q.zoom=float(zoom);q.preview['distance']=float(distance);q.validate()
            if manufacturing:manufacturing_check(q,settings)
            else:focus_geometry_check(q)

def enclosing_circle(points):
    """Deterministic randomized incremental smallest enclosing circle."""
    points=np.asarray(points,float)
    if not len(points):return np.zeros(2),float('inf')
    points=points[np.random.default_rng(0).permutation(len(points))];center=points[0].copy();radius=0.
    def outside(p):return np.linalg.norm(p-center)>radius+1e-10
    for i,p in enumerate(points):
        if not outside(p):continue
        center=p.copy();radius=0.
        for j,q in enumerate(points[:i]):
            if not outside(q):continue
            center=(p+q)/2;radius=np.linalg.norm(p-q)/2
            for r in points[:j]:
                if not outside(r):continue
                matrix=2*np.stack([q-p,r-p]);rhs=np.array([q@q-p@p,r@r-p@p])
                if abs(np.linalg.det(matrix))<1e-16:
                    pairs=[(p,q),(p,r),(q,r)];a,b=max(pairs,key=lambda pair:np.linalg.norm(pair[0]-pair[1]));center=(a+b)/2;radius=np.linalg.norm(a-b)/2
                else:center=np.linalg.solve(matrix,rhs);radius=np.linalg.norm(p-center)
    return center,float(radius)

def finite_spots(p,distance,n=11,cancel=None):
    q=p.clone();q.preview['distance']=float(distance);rows=[];prepared=PreparedOptics(q)
    efl=focal_lengths(q,prepared)[0];scale=image_scale(efl,distance)
    for f in q.fields:
        for w in q.wavelengths:
            xy,origins,directions,_=launch_bundle(q,f,distance,n,w,prepared)
            if cancel and cancel.is_set():raise InterruptedError('Design search cancelled')
            r=prepared.trace(origins,directions,w);valid=r[:,8]>0;spots=r[valid,:2]
            if len(spots)<3:raise ValueError('Too few transmitted rays to evaluate a design')
            mean=spots.mean(0);delta=spots-mean;rms=np.sqrt(np.mean(np.sum(delta*delta,axis=1)));_,circle=enclosing_circle(spots)
            coma=np.linalg.norm(np.mean(delta*np.sum(delta*delta,axis=1)[:,None],axis=0))/max(rms**3,1e-15)
            ideal=scale*np.tan(np.deg2rad(f));distortion=(mean[0]/ideal-1)*100 if abs(ideal)>1e-9 else 0.
            rows.append({'field_deg':f,'wavelength_um':w,'rms_mm':float(rms),'circle_radius_mm':circle,'coma_proxy':float(coma),'distortion_percent':float(distortion),'valid_fraction':float(valid.mean())})
    return rows

def steepest_surface(p):
    """(slope, surface number) of the steepest sampled surface, on the grid manufacturing_check uses."""
    from .engineering import surface_slope
    angles=np.linspace(0,2*np.pi,33);radii=np.linspace(0,1,17);worst=(0.,None)
    for i,s in enumerate(p.surfaces):
        rr,aa=np.meshgrid(radii*s.aperture,angles)
        try:slope=float(np.max(surface_slope(s,rr*np.cos(aa),rr*np.sin(aa))))
        except ValueError:continue
        if np.isfinite(slope) and slope>worst[0]:worst=(slope,i+1)
    return worst

def manufacturing_check(p,settings):
    """Sampled geometric constraints, not manufacturing certification."""
    z=p.positions();angles=np.linspace(0,2*np.pi,33);radii=np.linspace(0,1,17)
    # A gap is sampled at the smaller neighbouring aperture, which repeats one
    # surface's own grid: grids and sags are computed once per check.
    grids={};sags={}
    def grid(radius):
        if radius not in grids:rr,aa=np.meshgrid(radii*radius,angles);grids[radius]=(rr*np.cos(aa),rr*np.sin(aa))
        return grids[radius]
    def sampled(index,radius):
        if (index,radius) not in sags:sags[index,radius]=surface_sag(p.surfaces[index],*grid(radius))
        return sags[index,radius]
    from .engineering import surface_slope
    for i,s in enumerate(p.surfaces):
        x,y=grid(s.aperture)
        # Analytic gradients stay inside the clear aperture, unlike a finite difference at its edge.
        try:sag=sampled(i,s.aperture);slopes=surface_slope(s,x,y)
        except ValueError as error:raise ValueError(f'Surface {i+1}: {error}') from error
        limit=settings.get('max_surface_slope',1.)
        if not (np.isfinite(sag).all() and np.isfinite(slopes).all()):raise ValueError(f'Surface {i+1} has a non-finite sag or slope')
        if np.max(slopes)>limit:raise ValueError(f'Surface slope exceeds search constraint: surface {i+1} slope {np.max(slopes):.4g}, limit {limit:.4g}')
        if s.kind=='asphere':
            sphere=s.__class__(**{**s.__dict__,'kind':'sphere','conic':0.})
            if np.max(abs(sag-surface_sag(sphere,x,y)))>settings.get('max_asphere_departure_mm',.05):raise ValueError('Asphere departure exceeds search constraint')
        if i<len(p.surfaces)-1:
            b=p.surfaces[i+1];radius=min(s.aperture,b.aperture)
            gap=z[i+1]+sampled(i+1,radius)-z[i]-sampled(i,radius)
            limit=settings.get('min_air_gap_mm',.05) if s.material=='Air' else settings.get('min_edge_thickness_mm',.5)
            if s.thickness==0 and s.material=='Air':limit=0
            from .geometry import transformed,sampled_clearance
            if transformed(p):sampled_clearance(p,i,limit)
            elif np.min(gap)<limit-1e-8:raise ValueError('Edge thickness or clearance constraint violated')

def jitter_optimize(project,settings=None,cancel=None,progress=None):
    settings={**project.jitter,**(settings or {})};rng=np.random.default_rng(int(settings['seed']));base=project.clone();distance=float(base.preview['distance']);n=int(settings['sample_grid'])
    if not 3<=n<=41:raise ValueError('Search pupil grid must be between 3 and 41')
    if not 1<=int(settings['iterations'])<=100000:raise ValueError('Iterations must be in [1,100000]')
    base=autofocus(base,distance);base.jitter=settings;manufacturing_check(base,settings)
    starting_aspheres=sum(s.kind=='asphere' for s in base.surfaces)
    zooms=sorted({float(z) for z in settings.get('zooms',[c['position'] for c in base.configurations])})
    distances=settings.get('focus_distances',[distance]);targets={}
    for zoom in zooms:
        q=base.clone();q.zoom=zoom;targets[zoom]=focal_lengths(q)[0]
    def all_rows(p):
        rows=[]
        for zoom in zooms:
            for subject in distances:
                q=p.clone();q.zoom=zoom;q.preview['distance']=subject
                for row in finite_spots(q,subject,n,cancel):rows.append({**row,'zoom':zoom,'subject_distance_mm':subject})
        return rows
    ref=all_rows(base);scales=np.maximum([np.mean([r['circle_radius_mm'] for r in ref]),np.mean([r['coma_proxy'] for r in ref]),np.mean([abs(r['distortion_percent']) for r in ref])],[.001,.1,.1])
    def score(p):
        validate_conditions(p,settings,zooms,distances)
        for zoom in zooms:
            q=p.clone();q.zoom=zoom;f=focal_lengths(q)[0]
            if not math.isfinite(f) or abs(f/targets[zoom]-1)>.1:raise ValueError('Focal length changed by more than 10% at a selected configuration')
        rows=all_rows(p);metrics=np.array([np.mean([r['circle_radius_mm'] for r in rows]),np.mean([r['coma_proxy'] for r in rows]),np.mean([abs(r['distortion_percent']) for r in rows])]);clipping=np.mean([(1-r['valid_fraction'])**2 for r in rows]);new=sum(s.kind=='asphere' for s in p.surfaces)-starting_aspheres
        return float(np.dot(metrics/scales,[settings.get('spot_weight',1.),settings.get('coma_weight',.2),settings.get('distortion_weight',.2)])+2*clipping+settings.get('asphere_penalty',.05)*max(0,new)),rows
    best=base.clone();best_score,best_rows=score(best);initial=best_score;history=[];rejected=0
    from .surrogate import Surrogate
    surrogate=Surrogate();ranked=0
    library=None;guided=0
    if settings.get('reference_model'):
        from .reference_library import load_library,guide_proposal
        library=load_library(settings['reference_model'])
    def features(p):
        values=[]
        for s,b in zip(p.surfaces,base.surfaces):values.extend([(s.radius-b.radius)/max(abs(b.radius)*settings['radius_fraction'],1), (s.thickness-b.thickness)/max(b.thickness*.15,.1),s.coefficients[0]*s.aperture**4/max(settings.get('max_asphere_departure_mm',.05),1e-8),float(s.kind=='asphere')])
        return np.array(values)
    surrogate.add(features(best),best_score)
    def propose(temperature):
        q=best.clone()
        for i,s in enumerate(q.surfaces):
            original=base.surfaces[i];fraction=float(settings.get('radius_fraction',.1))
            if s.radius:
                mag=np.clip(abs(s.radius)*(1+rng.normal(0,temperature*fraction)),abs(original.radius)*(1-fraction),abs(original.radius)*(1+fraction));s.radius=float(np.copysign(mag,original.radius))
            fraction=float(settings.get('air_gap_fraction',settings.get('spacing_fraction',.15)) if s.material=='Air' else settings.get('glass_thickness_fraction',settings.get('spacing_fraction',.1)))
            if original.thickness>0:s.thickness=float(np.clip(s.thickness*(1+rng.normal(0,temperature*fraction)),original.thickness*(1-fraction),original.thickness*(1+fraction)))
            if s.kind=='asphere':
                for k in range(4):s.coefficients[k]+=rng.normal(0,temperature)*settings.get('max_asphere_departure_mm',.05)/max(s.aperture**(4+2*k),1e-9)/4
                if original.kind=='sphere' and rng.random()<.1:s.kind='sphere';s.coefficients=[0.]*4;s.conic=0.
        new_count=sum(s.kind=='asphere' for s in q.surfaces)-starting_aspheres
        if new_count<int(settings.get('max_new_aspheres',2)) and rng.random()<.25:
            indices=[i for i,s in enumerate(q.surfaces) if s.kind=='sphere' and s.radius]
            if indices:
                i=int(rng.choice(indices));s=q.surfaces[i];s.kind='asphere';s.coefficients[0]=rng.uniform(-.5,.5)*settings.get('max_asphere_departure_mm',.05)/max(s.aperture**4,1e-9)
        return q
    for iteration in range(int(settings['iterations'])):
        if cancel and cancel.is_set():raise InterruptedError('Jitter search cancelled')
        temperature=.12*(1-iteration/settings['iterations'])+.008
        q=propose(temperature)
        if library and iteration%3==0:
            suggestion=guide_proposal(q,base,library,settings,rng)
            if suggestion is not None:q=suggestion;guided+=1
        if settings.get('surrogate',False) and iteration%3!=0 and surrogate.fit():
            candidates=[q]+[propose(temperature) for _ in range(7)];q=candidates[int(np.argmin(surrogate.acquisition([features(c) for c in candidates])))];ranked+=1
        try:
            q=autofocus(q,distance);value,rows=score(q)
            surrogate.add(features(q),value)
            if value<best_score:
                best=q;best_score=value;best_rows=rows;history.append({'iteration':iteration+1,'score':value,'aspheres':[i+1 for i,s in enumerate(q.surfaces) if s.kind=='asphere']})
        except ValueError:rejected+=1
        if progress:progress(iteration+1,best_score)
    return best,{'initial_score':initial,'best_score':best_score,'accepted_steps':len(history),'rejected_geometry':rejected,'seed':settings['seed'],'history':history,'rows':best_rows,'surrogate_ranked_proposals':ranked,'reference_guided_proposals':guided,'surrogate_validation_error':surrogate.validation_error,'note':'Coma uses a normalized third central moment proxy; clear apertures fixed. Geometry constraints are checked by sampling. These checks provide no fabrication certification. Every accepted candidate was evaluated by ray tracing.'}

def _focus_single(project,distances,n=9,cancel=None,progress=None):
    q=project.clone();groups=q.focusing.get('groups',[])
    if not 1<=len(groups)<=5:raise ValueError('Define one to five focus sections before solving')
    q.focusing['enabled']=True;q.focusing['samples']=[];q.validate();image_plane=q.image_plane();samples=[];reports=[]
    initial=np.zeros(len(groups));lower=np.array([g['travel'][0] for g in groups]);upper=np.array([g['travel'][1] for g in groups]);initial=np.clip(initial,lower,upper)
    for distance in sorted(set(float(d) for d in distances),reverse=True):
        if not math.isfinite(distance) or distance<=0:raise ValueError('Focus distances must be finite and positive')
        def at(x):
            p=q.clone();p.preview['distance']=distance;p.focusing['samples']=[{'distance_mm':distance,'offsets':dict(zip([g['name'] for g in groups],map(float,x)))}];return p
        residual_count=len(q.fields)*len(q.wavelengths)*3
        def residual(x):
            if cancel and cancel.is_set():raise InterruptedError('Focus solve cancelled')
            try:
                p=at(x);p.validate();focus_geometry_check(p);rows=finite_spots(p,distance,n,cancel)
                return np.array([v for r in rows for v in [r['rms_mm'],.002*r['distortion_percent'],.5*(1-r['valid_fraction'])]])
            except ValueError:return np.full(residual_count,1e3)
        def jacobian(x):
            # Absolute differences remain meaningful when a group crosses zero offset.
            columns=[]
            for axis in range(len(x)):
                h=max(1e-4,(upper[axis]-lower[axis])*1e-5);a=x.copy();b=x.copy();a[axis]=min(upper[axis],x[axis]+h);b[axis]=max(lower[axis],x[axis]-h)
                columns.append((residual(a)-residual(b))/(a[axis]-b[axis]))
            return np.column_stack(columns)
        r=least_squares(residual,initial,jac=jacobian,bounds=(lower,upper),x_scale=np.maximum(upper-lower,1),max_nfev=120)
        fitted=at(r.x);fitted.validate();focus_geometry_check(fitted);rows=finite_spots(fitted,distance,n,cancel)
        samples.append(fitted.focusing['samples'][0]);reports.append({'distance_mm':distance,'offsets':samples[-1]['offsets'],'cost':float(r.cost),'success':bool(r.success),'mean_rms_mm':float(np.mean([row['rms_mm'] for row in rows]))});initial=r.x
        if progress:progress(len(samples),float(r.cost))
    q.focusing['samples']=sorted(samples,key=lambda s:s['distance_mm'])
    # Validate intervening cam positions in inverse-distance space.
    powers=sorted(1/s['distance_mm'] for s in samples)
    for a,b in zip(powers,powers[1:]):
        for power in np.linspace(a,b,9):
            check=q.clone();check.preview['distance']=1/power;check.validate();focus_geometry_check(check)
    assert q.image_plane()==image_plane
    return q,{'sensor_plane_mm':image_plane,'samples':reports,'interpolation':'Linear in inverse object distance; eight intervals checked between solved positions','note':'Independent bounded axial sections; sampled clearance. No manufacturing certification.'}


def focus_optimize(project,distances,n=9,cancel=None,progress=None):
    """Coupled focus/zoom cam fitting with a shared fixed sensor and smoothness penalty."""
    zooms=sorted({c['position'] for c in project.configurations}) if any(c['groups'] for c in project.configurations) else [project.zoom]
    seeds=[];reports=[];groups=project.focusing.get('groups',[])
    if not 1<=len(groups)<=5:raise ValueError('Define one to five focus sections before solving')
    for zoom in zooms:
        p=project.clone();p.zoom=zoom;fitted,report=_focus_single(p,distances,n,cancel,progress)
        for sample in fitted.focusing['samples']:sample['zoom']=zoom;seeds.append(sample)
        for row in report['samples']:row['zoom']=zoom;reports.append(row)
    result=project.clone();result.focusing['enabled']=True;result.focusing['samples']=seeds
    if len(zooms)>1:
        initial=np.array([sample['offsets'][g['name']] for sample in seeds for g in groups]);lower=np.tile([g['travel'][0] for g in groups],len(seeds));upper=np.tile([g['travel'][1] for g in groups],len(seeds))
        def apply(x):
            p=result.clone()
            for row,sample in enumerate(p.focusing['samples']):sample['offsets']={g['name']:float(x[row*len(groups)+i]) for i,g in enumerate(groups)}
            return p
        edges=[(i,j) for i,a in enumerate(seeds) for j,b in enumerate(seeds) if i<j and (a['zoom']==b['zoom'] or a['distance_mm']==b['distance_mm'])]
        count=len(seeds)*len(project.fields)*len(project.wavelengths)*3+len(edges)*len(groups)
        def residual(x):
            if cancel and cancel.is_set():raise InterruptedError('Focus solve cancelled')
            p=apply(x);values=[]
            try:
                for sample in seeds:
                    p.zoom=sample['zoom'];p.preview['distance']=sample['distance_mm'];p.validate();focus_geometry_check(p)
                    for row in finite_spots(p,sample['distance_mm'],n,cancel):values.extend([row['rms_mm'],.002*row['distortion_percent'],.5*(1-row['valid_fraction'])])
                offsets=x.reshape(len(seeds),len(groups))
                for i,j in edges:values.extend(.0005*(offsets[i]-offsets[j]))
                return values
            except ValueError:return np.full(count,1000.)
        solution=least_squares(residual,initial,bounds=(lower,upper),x_scale=np.maximum(upper-lower,1),max_nfev=40)
        result=apply(solution.x)
        reports=[]
        for sample in result.focusing['samples']:
            p=result.clone();p.zoom=sample['zoom'];p.preview['distance']=sample['distance_mm'];rows=finite_spots(p,sample['distance_mm'],n,cancel)
            reports.append({**sample,'mean_rms_mm':float(np.mean([r['rms_mm'] for r in rows])),'success':bool(solution.success),'cost':float(solution.cost)})
    distances=sorted(set(float(d) for d in distances));dense=[]
    for a,b in zip(distances,distances[1:]):dense.extend(1/np.linspace(1/a,1/b,9))
    validate_conditions(result,result.jitter,zooms,dense or distances,manufacturing=False)
    return result,{'sensor_plane_mm':result.image_plane(),'samples':reports,'interpolation':'Bilinear in zoom and inverse object distance; eight intervals checked in each dimension','note':'The sensor is fixed. Complete sections have bounded travel, and cam samples are refined jointly. Clearance checks use sampling and provide no manufacturing certification.'}
