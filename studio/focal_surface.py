"""Finite-aperture focal surfaces from exit rays, with explicit focus criteria."""
import numpy as np
from scipy.optimize import minimize_scalar
def enclosing_circle(points):
    from .optics import _core
    center,radius=_core.enclosing_circle(points)
    return np.asarray(center),radius
from .bokeh import point_bundle


def best_planes(points,slopes,weights=None,*,minimum_z_shift=-np.inf,criterion='both'):
    """Best weighted-RMS and minimum-circle focus planes. criterion='rms'
    returns the RMS plane alone: the circle search, which can fail to bracket
    its own optimum, then neither costs time nor rejects a valid RMS focus."""
    if criterion not in ('both','rms'):raise ValueError('Focus criterion must be both or rms')
    points=np.asarray(points,float);slopes=np.asarray(slopes,float)
    if len(points)<3:return {'status':'blocked','qualified':False}
    weights=np.ones(len(points)) if weights is None else np.asarray(weights,float)
    weights=weights/max(float(weights.sum()),1e-30)
    center=np.sum(points*weights[:,None],axis=0);direction=np.sum(slopes*weights[:,None],axis=0)
    a=points-center;b=slopes-direction;den=float(np.sum(weights[:,None]*b*b))
    if den<1e-20:return {'status':'no_finite_focus','qualified':False}
    rms_shift=-float(np.sum(weights[:,None]*a*b))/den
    if rms_shift<=minimum_z_shift:return {'status':'no_external_focus','qualified':False}
    if criterion=='rms':
        return {'status':'sampled','qualified':None,'rms_shift_mm':rms_shift,'sensor_rms_mm':float(np.sqrt(np.sum(weights[:,None]*a*a))),
                'minimum_rms_mm':float(np.sqrt(np.sum(weights[:,None]*(a+rms_shift*b)**2))),'sensor_centroid_mm':center.tolist(),'criterion':'rms'}
    def radius(delta):return enclosing_circle(points+float(delta)*slopes)[1]
    span=max(1.,abs(rms_shift)*.5)
    lower=max(minimum_z_shift+1e-6,rms_shift-span);upper=rms_shift+span
    for _ in range(14):
        result=minimize_scalar(radius,bounds=(lower,upper),method='bounded',options={'xatol':1e-6})
        if result.x-lower>span*.01 and upper-result.x>span*.01:break
        span*=2;lower=max(minimum_z_shift+1e-6,rms_shift-span);upper=rms_shift+span
    if not result.success or result.x-lower<=1e-5 or upper-result.x<=1e-5:
        return {'status':'unbracketed_focus','qualified':False}
    adjusted=points+result.x*slopes;circle_center,circle_radius=enclosing_circle(adjusted)
    covariance=np.einsum('ni,nj,n->ij',a,a,weights)
    _,axes=np.linalg.eigh(covariance)
    aa=a@axes;bb=b@axes;direction_den=np.sum(weights[:,None]*bb*bb,axis=0)
    directional=np.divide(-np.sum(weights[:,None]*aa*bb,axis=0),direction_den,
                          out=np.full(2,np.nan),where=direction_den>1e-20)
    return {'status':'sampled','qualified':None,'circle_shift_mm':float(result.x),
            'rms_shift_mm':rms_shift,'minimum_circle_diameter_mm':float(circle_radius*2),
            'sensor_circle_diameter_mm':float(radius(0.)*2),
            'sensor_rms_mm':float(np.sqrt(np.sum(weights[:,None]*a*a))),
            'minimum_rms_mm':float(np.sqrt(np.sum(weights[:,None]*(a+rms_shift*b)**2))),
            'circle_center_mm':circle_center.tolist(),'sensor_centroid_mm':center.tolist(),
            'principal_focus_shift_mm':[float(v) if np.isfinite(v) and v>minimum_z_shift else None for v in directional],'principal_axes':axes.tolist(),
            'solver_tolerance_mm':1e-6}


def sensor_fields(project,prepared,grid,limits=None,cancel=None):
    if cancel is not None and cancel.is_set():raise InterruptedError('Focal surface cancelled')
    if limits is not None:
        extent=np.asarray(limits,float)
        if extent.shape!=(2,) or not np.isfinite(extent).all() or np.any(extent<=0) or np.any(extent>=89):
            raise ValueError('Field limits require two positive angles below 89 degrees')
        x,y=np.meshgrid(np.linspace(-extent[0],extent[0],grid),np.linspace(-extent[1],extent[1],grid))
        return np.stack([x,y],axis=-1)
    from .optics import image_mapping
    distance=np.inf if project.analysis.get('conjugate')=='infinity' else project.preview['distance']
    wave=project.analysis.get('reference_wavelength',project.wavelengths[0])
    info=image_mapping(prepared,distance,wave)
    mapping=np.asarray(info['angular_mapping_mm_per_tan_angle'],float) if info is not None else np.zeros((2,2))
    if mapping.shape!=(2,2) or np.linalg.cond(mapping)>1e8:
        raise ValueError('Cannot derive sensor field coverage; enter explicit X/Y field limits')
    x,y=np.meshgrid(np.linspace(-project.sensor_width/2,project.sensor_width/2,grid),
                    np.linspace(-project.sensor_height/2,project.sensor_height/2,grid))
    targets=np.stack([x,y],axis=-1).reshape(-1,2);inverse=np.linalg.inv(mapping)
    tangents=(targets-np.asarray(info['center_mm']))@inverse.T
    # The linear map starts a Broyden solve of the traced chief-ray map, so
    # distorted corners are reached. A blocked seed or step is drawn back
    # toward the last valid field; positions the solve does not reach are NaN.
    tolerance=max(1e-6,1e-7*max(project.sensor_width,project.sensor_height))

    def image(t):
        aimed=prepared.aim(np.zeros((1,2)),np.rad2deg(np.arctan(t)),distance,wave)
        if aimed[0,7]:return None
        ray=prepared.trace(aimed[:,:3],aimed[:,3:6],wave)
        return ray[0,:2] if ray[0,8] else None
    for index,target in enumerate(targets):
        if cancel is not None and cancel.is_set():raise InterruptedError('Focal surface cancelled')
        t=tangents[index].copy();jacobian=inverse.copy();reached=False
        point=image(t);shrink=1.
        while point is None and shrink>1e-3:
            shrink*=.5;t=tangents[index]*shrink;point=image(t)
        if point is None:
            tangents[index]=np.nan;continue
        error=point-target
        for _ in range(60):
            if np.linalg.norm(error)<=tolerance:reached=True;break
            step=jacobian@error
            if not np.isfinite(step).all():break
            fraction=1.;moved=None
            while fraction>1e-4:
                candidate=t-fraction*step;point=image(candidate)
                if point is not None:moved=(candidate,point-target);break
                fraction*=.5
            if moved is None:break
            dt,de=moved[0]-t,moved[1]-error;denominator=float(dt@jacobian@de)
            if abs(denominator)>1e-300:jacobian+=np.outer(dt-jacobian@de,dt@jacobian)/denominator
            t,error=moved
        tangents[index]=t if reached else np.nan
    return np.rad2deg(np.arctan(tangents)).reshape(grid,grid,2)


def calculate(project,*,grid=9,pupil_grid=25,limits=None,cancel=None,progress=None,convergence=False):
    from .optics import PreparedOptics
    grid=int(grid);pupil_grid=int(pupil_grid)
    if not 3<=grid<=33 or not 7<=pupil_grid<=129:raise ValueError('Focal surface sampling is out of range')
    distance=np.inf if project.analysis.get('conjugate')=='infinity' else project.preview['distance']
    # One optical state: the analysis conjugate's focusing positions and the
    # thermally expanded prescription, whose sensor plane is the observation plane.
    prepared=PreparedOptics(project,distance=distance);rows=[];sensor=prepared.p.image_plane()
    ref_wave=float(project.analysis.get('reference_wavelength',project.wavelengths[0]));bundle_project=prepared.p.clone()
    if ref_wave not in bundle_project.wavelengths:bundle_project.wavelengths.append(ref_wave)
    try:
        prepared.cancel=cancel
        fields=sensor_fields(project,prepared,grid,limits,cancel)
        spectral=np.asarray(project.analysis.get('wavelength_weights') or [1.]*len(project.wavelengths),float)
        spectral/=spectral.sum()
        if len(bundle_project.wavelengths)>len(spectral):spectral=np.r_[spectral,0.]
        for index,field in enumerate(fields.reshape(-1,2)):
            if cancel and cancel.is_set():raise InterruptedError('Focal surface cancelled')
            row={'field_deg':field.tolist(),'grid_xy':[index%grid,index//grid]}
            if not np.isfinite(field).all():
                # None keeps the record valid strict JSON.
                row.update(field_deg=None,status='unresolved',qualified=False,error='No chief ray was found for this sensor position');rows.append(row)
                if progress:progress(index+1,(index+1)/(grid*grid))
                continue
            try:
                bands=point_bundle(bundle_project,field,distance=distance,n=pupil_grid,cancel=cancel,prepared=prepared)
                profiles=[];poly_points=[];poly_slopes=[];poly_weights=[];exit_bound=-np.inf
                for i,band in enumerate(bands):
                    from .bokeh import project_band
                    projected=project_band(band,sensor);rays=projected[projected[:,8]>0];points=rays[:,:2]
                    slopes=rays[:,3:5]/rays[:,5,None]
                    bound=float(band['rays'][:,2].max()-sensor) if len(band['rays']) else 0.
                    profile=best_planes(points,slopes,rays[:,7],minimum_z_shift=bound)
                    profile.update(wavelength_um=band['wavelength_um'],rays=band['total_rays'],valid_rays=len(rays))
                    profiles.append(profile)
                    if spectral[i]>0:
                        poly_points.extend(points);poly_slopes.extend(slopes)
                        poly_weights.extend(rays[:,7]*spectral[i]/max(band['total_rays'],1));exit_bound=max(exit_bound,bound)
                row['wavelengths']=profiles
                row['polychromatic']=best_planes(poly_points,poly_slopes,poly_weights,minimum_z_shift=exit_bound)
                ref=bundle_project.wavelengths.index(ref_wave)
                row.update(profiles[ref]);row['wavelength_index']=ref
            except ValueError as error:
                row.update(status='invalid',qualified=False,error=str(error))
            rows.append(row)
            if progress:progress(index+1,(index+1)/(grid*grid))
        if convergence:
            coarse=calculate(project,grid=grid,pupil_grid=max(7,(pupil_grid+1)//2),limits=limits,cancel=cancel)
            for row,previous in zip(rows,coarse['rows']):
                pairs=[(row,previous),(row.get('polychromatic',{}),previous.get('polychromatic',{})),*zip(row.get('wavelengths',[]),previous.get('wavelengths',[]))]
                for profile,old in pairs:
                    if 'circle_shift_mm' not in profile or 'circle_shift_mm' not in old:continue
                    delta=abs(profile['circle_shift_mm']-old['circle_shift_mm']);diameter=abs(profile['minimum_circle_diameter_mm']-old['minimum_circle_diameter_mm'])
                    threshold=max(.002,profile['minimum_circle_diameter_mm']*.02)
                    circle=delta<=threshold and diameter<=max(.001,profile['minimum_circle_diameter_mm']*.02)
                    # The RMS plane and blur are reported too, so they are tested on
                    # the same scale: their own blur diameter.
                    rms_delta=abs(profile['rms_shift_mm']-old['rms_shift_mm']);rms_blur=abs(profile['minimum_rms_mm']-old['minimum_rms_mm'])
                    rms=rms_delta<=max(.002,profile['minimum_rms_mm']*.04) and rms_blur<=max(.001,profile['minimum_rms_mm']*.04)
                    passed=circle and rms
                    profile.update(pupil_convergence={'focus_delta_mm':delta,'diameter_delta_mm':diameter,'rms_focus_delta_mm':rms_delta,'rms_blur_delta_mm':rms_blur,
                                                      'circle_passed':circle,'rms_passed':rms,'coarse_grid':coarse['pupil_grid'],'passed':passed},qualified=passed,status='converged' if passed else 'unconverged')
        qualifications=[v.get('qualified') for row in rows for v in [row,row.get('polychromatic',{}),*row.get('wavelengths',[])]]
        return {'rows':rows,'grid':grid,'pupil_grid':pupil_grid,'sensor_z_mm':sensor,
                'sensor_width_mm':project.sensor_width,'sensor_height_mm':project.sensor_height,
                'distance_mm':None if np.isinf(distance) else float(distance),'conjugate':project.analysis.get('conjugate','finite'),
                'reference_wavelength_um':project.analysis.get('reference_wavelength',project.wavelengths[0]),
                'sampling_qualified':all(v is True for v in qualifications) if convergence else None,'qualified':False if any(v is False for v in qualifications) else True if convergence and all(v is True for v in qualifications) else None,
                'method':'sampled minimum enclosing blur circle; weighted RMS and principal-axis comparison',
                'sampling_note':'Finite stop-disk sampling; pupil convergence is required for numerical qualification.',
                'backend':prepared.backend,'fallback_reason':prepared.fallback_reason}
    finally:prepared.close()
