"""Imaging reports using the common physical-stop sampling convention."""
from .errors import AimingError
import numpy as np
from .optics import analyze,wave_analysis,PreparedOptics,field_xy,stop_index

def encircled_energy(points,weights=None,radii=None,center=None):
    points=np.asarray(points);weights=np.ones(len(points)) if weights is None else np.asarray(weights)
    if not len(points) or weights.sum()<=0:raise ValueError('No energy samples')
    center=np.average(points,axis=0,weights=weights) if center is None else np.asarray(center)
    distance=np.linalg.norm(points-center,axis=1);radii=np.linspace(0,max(float(distance.max()),1e-9),101) if radii is None else np.asarray(radii)
    return {'radius_mm':radii,'fraction':np.array([weights[distance<=r].sum()/weights.sum() for r in radii]),'center_mm':center,'normalization':'energy inside sampled image/window'}

def mtf_curves(psf,coords,field=0.):
    # Evaluate the image OTF directly along field radial/tangential axes; no rotation interpolation.
    from .optics import meridional_axis
    axis=meridional_axis(field) if np.any(field_xy(field)) else np.array([1.,0.]);sag=np.array([-axis[1],axis[0]])
    xx,yy=np.meshgrid(coords,coords);points=np.column_stack([xx.ravel(),yy.ravel()]);weights=psf.ravel()/psf.sum();freq=np.linspace(0,.5/(coords[1]-coords[0]),101)
    curves=[abs(np.exp(-2j*np.pi*freq[:,None]*(points@v)[None,:])@weights) for v in (axis,sag)]
    return {'frequency_cycles_mm':freq,'tangential':curves[0],'sagittal':curves[1],'convention':'tangential frequency axis along field vector; axial field uses x'}

def spectral_psf(results,weights):
    """Incoherent spectral sum of monochromatic wave results. Each band's
    PSF is normalized inside the window; its transmitted share (pupil-averaged
    power transmission times surviving pupil fraction) scales it back, so
    spectral attenuation is kept, and the sum is normalized once."""
    throughput=np.array([r['mean_transmitted_power']*r['valid_fraction'] for r in results],float)
    psf=sum(weight*share*r['psf'] for weight,share,r in zip(weights,throughput,results))
    if np.sum(psf)<=0:raise ValueError('No wavelength transmits energy to the image window')
    return psf/np.sum(psf),throughput

def polychromatic_wave(p,field=0.,n=31,pixels=65,cancel=None,half_width_mm=None):
    distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']
    ref=p.analysis.get('reference_wavelength',.5875618)
    reference=wave_analysis(p,field,ref,n,pixels,cancel,distance=distance)
    half=half_width_mm or max(.02,float(reference['coordinates_mm'][-1]))
    coords=np.linspace(-half,half,pixels);weights=np.array(p.analysis.get('wavelength_weights') or [1.]*len(p.wavelengths),float);weights/=weights.sum()
    results=[reference if w==ref and np.array_equal(coords,reference['coordinates_mm']) else wave_analysis(p,field,w,n,pixels,cancel,distance=distance,coordinates=coords,reference_center=reference['center_mm']) for w in p.wavelengths]
    for w,r in zip(p.wavelengths,results):r['wavelength_um']=float(w)
    psf,throughput=spectral_psf(results,weights);xx,yy=np.meshgrid(coords,coords)
    return {'field_deg':list(field_xy(field)),'reference_wavelength_um':float(ref),'wavelength_weights':weights.tolist(),'psf':psf,'coordinates_mm':coords,'center_mm':reference['center_mm'],'spectral_results':results,'backend':reference['backend'],'mtf_curves':mtf_curves(psf,coords,field),'encircled_energy':encircled_energy(np.column_stack([xx.ravel(),yy.ravel()]),psf.ravel(),center=[0,0]),'sampling_sufficient':all(r['sampling_sufficient'] for r in results),'band_throughput':throughput.tolist(),'normalization':'Each monochromatic intensity normalized within the common physical window, scaled by its spectral weight and transmitted share, summed incoherently and normalized once. No independent chromatic recentering. Verify window and pupil convergence.'}

def ray_fans(p,field=0.,wavelength=.5875618,count=65,cancel=None,*,all_conditions=False):
    if cancel is not None and cancel.is_set():raise InterruptedError('Ray fans cancelled')
    if all_conditions:return _fan_set(p,count,cancel)
    distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']
    prepared=PreparedOptics(p,distance=distance);p=prepared.p;rad=p.surfaces[stop_index(p)].aperture*.995;u=np.linspace(-rad,rad,count);fans=[]
    try:
        prepared.cancel=cancel
        chief=prepared.aim(np.zeros((1,2)),field,distance,wavelength)
        if chief[0,7]!=0:raise AimingError('Chief aiming failed')
        chief=prepared.trace(chief[:,:3],chief[:,3:6],wavelength)
        if not chief[0,8]:raise ValueError('Chief ray clipped')
        for xy in [np.column_stack([u,u*0]),np.column_stack([u*0,u])]:
            if cancel is not None and cancel.is_set():raise InterruptedError('Ray fans cancelled')
            aimed=prepared.aim(xy,field,distance,wavelength)
            if np.any(aimed[:,7]):raise AimingError('Ray fan aiming failed')
            rays=prepared.trace(aimed[:,:3],aimed[:,3:6],wavelength);fans.append({'pupil_mm':u,'intercept_error_mm':rays[:,:2]-chief[0,:2],'valid':rays[:,8]>0})
        return {'x_fan':fans[0],'y_fan':fans[1],'reference':'stop-aimed chief ray image intercept','backend':prepared.backend}
    finally:prepared.close()

def _fan_set(p,count,cancel):
    """Tangential and sagittal fans for every field and wavelength. The
    tangential plane contains the field vector (Y for the axial field); every
    wavelength is referred to the reference wavelength's chief ray, so lateral
    color appears as an offset between the curves."""
    from .optics import field_specs
    distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']
    prepared=PreparedOptics(p,distance=distance);p=prepared.p;rad=p.surfaces[stop_index(p)].aperture*.995;u=np.linspace(-rad,rad,count)
    ref=p.analysis.get('reference_wavelength',.5875618);fields=[]
    try:
        prepared.cancel=cancel
        for spec in field_specs(p):
            if cancel is not None and cancel.is_set():raise InterruptedError('Ray fans cancelled')
            from .optics import meridional_axis
            fxy=np.array(field_xy(spec),float);radial=meridional_axis(spec);sagittal=np.array([radial[1],-radial[0]])
            chief=prepared.aim(np.zeros((1,2)),spec,distance,ref)
            if chief[0,7]!=0:raise AimingError('Chief aiming failed')
            chief=prepared.trace(chief[:,:3],chief[:,3:6],ref)
            if not chief[0,8]:raise ValueError('Chief ray clipped')
            entry={'field_deg':fxy.tolist(),'tangential_axis':radial.tolist(),'sagittal_axis':sagittal.tolist(),'chief_image_mm':chief[0,:2].tolist()}
            for name,axis in (('tangential',radial),('sagittal',sagittal)):
                errors=[];valid=[]
                for w in p.wavelengths:
                    if cancel is not None and cancel.is_set():raise InterruptedError('Ray fans cancelled')
                    aimed=prepared.aim(u[:,None]*axis[None,:],spec,distance,w)
                    if np.any(aimed[:,7]):raise AimingError('Ray fan aiming failed')
                    rays=prepared.trace(aimed[:,:3],aimed[:,3:6],w);ok=rays[:,8]>0
                    error=(rays[:,:2]-chief[0,:2])@axis;error[~ok]=np.nan;errors.append(error);valid.append(ok)
                entry[name]={'error_mm':np.array(errors),'valid':np.array(valid)}
            fields.append(entry)
        return {'fans':fields,'pupil_mm':u,'pupil_normalized':u/rad,'wavelengths_um':[float(w) for w in p.wavelengths],'reference_wavelength_um':float(ref),
                'reference':'reference-wavelength chief ray image intercept','convention':'tangential pupil and error components along the field vector (Y on axis); sagittal perpendicular','backend':prepared.backend}
    finally:prepared.close()

def focus_offsets(p,count=25,n=25,cancel=None):
    """Sensor shifts that bracket every field's best RMS focus at the
    reference wavelength and the current sensor plane, with a margin."""
    a=analyze(p,n,cancel,mappings=False);ref=p.analysis.get('reference_wavelength',.5875618)
    waves=sorted({r['wavelength_um'] for r in a['rows']});wave=min(waves,key=lambda w:abs(w-ref))
    shifts=[r['best_focus_shift_mm'] for r in a['rows'] if r['wavelength_um']==wave and np.isfinite(r['best_focus_shift_mm'])]
    low,high=min([0.,*shifts]),max([0.,*shifts]);pad=max(1.,.25*(high-low))
    # The sensor stays behind the lens: the gap remains positive.
    return np.linspace(max(low-pad,-(p.sensor_distance-min(.01,.5*p.sensor_distance))),high+pad,count)

def through_focus(p,offsets,n=25,cancel=None):
    rows=[]
    for offset in offsets:
        if cancel and cancel.is_set():raise InterruptedError('Through-focus cancelled')
        q=p.clone();q.sensor_distance+=float(offset);a=analyze(q,n,cancel)
        rows.append({'sensor_shift_mm':float(offset),'rows':a['rows']})
    return rows

def jsonable(value):
    if isinstance(value,np.ndarray):return value.tolist()
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,dict):return {k:jsonable(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [jsonable(v) for v in value]
    return value

def relative_illumination(p,n=17,cancel=None):
    """Projected image-side pupil solid angle, normalized to the axial field.

    Uniform object radiance and scalar Fresnel transmission; not calibrated radiometry.
    """
    from .validation import validate_analysis_settings
    validate_analysis_settings({'grid':n})
    distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']
    prepared=PreparedOptics(p,distance=distance)
    try:return _relative_illumination(prepared,distance,n,cancel)
    finally:prepared.close()


def _relative_illumination(prepared,distance,n,cancel):
    from .optics import pupil_quadrature,field_specs
    from .path_solver import reverse_derivatives,CERTIFIED_ABSENT,ReverseAimContext
    p=prepared.p;wave=p.analysis.get('reference_wavelength',.5875618);stop=stop_index(p)
    prepared.cancel=cancel
    fields=[{'x':0.,'y':0.,'weight':1.},*field_specs(p)];images=[]
    for field in fields:
        chief=prepared.aim(np.zeros((1,2)),field,distance,wave)
        if chief[0,7]:raise AimingError('Chief aiming failed')
        image=prepared.trace(chief[:,:3],chief[:,3:6],wave)
        if not image[0,8]:raise ValueError('Chief ray is clipped')
        images.append(image[0,:3].copy())
    # Gaussian nodes lie inside the disk, so its entire physical area can be
    # integrated without shrinking the stop to keep lattice points off the rim.
    initial=int(n);grid=initial;limit=max(initial,min(257,max(65,4*initial-3)))
    previous=None;stable=0;refinements=[];tolerance=.005;s=prepared.surfaces(wave);aim_context=ReverseAimContext()
    while True:
        if cancel is not None and cancel.is_set():raise InterruptedError('Illumination cancelled')
        xy,area=pupil_quadrature(grid,p.surfaces[stop].aperture);values=[];qualification=[]
        for field,image in zip(fields,images):
            origins=np.tile(image,(len(xy),1))
            rays,proof=reverse_derivatives(s,origins,np.ascontiguousarray(xy),stop,cancel,aim_context=aim_context)
            qualification.append(proof)
            if np.any((rays[:,3]!=0)&(rays[:,3]!=CERTIFIED_ABSENT)):raise AimingError('Reverse pupil aiming unresolved or ambiguous; illumination is unqualified')
            direction=rays[:,:3];dx=rays[:,4:7];dy=rays[:,7:10]
            solid_angle=abs(np.einsum('ij,ij->i',direction,np.cross(dx,dy)));traced=prepared.trace(origins,direction,wave,image=False,reverse=True,endpoint=True)
            integral=area@(solid_angle*abs(direction[:,2])*traced[:,7]*(traced[:,8]>0))
            values.append({'field':field,'projected_solid_angle_sr':float(integral)})
        current=np.array([v['projected_solid_angle_sr'] for v in values])
        change=None if previous is None else float(np.max(abs(current-previous)/np.maximum(abs(current),1e-30)))
        stable=stable+1 if change is not None and change<=tolerance else 0
        refinements.append({'grid':grid,'pupil_samples':len(xy),'max_relative_change':change})
        if stable>=2 or grid>=limit:break
        previous=current;grid=min(2*grid-1,limit)
    axial=values[0]['projected_solid_angle_sr']
    if axial<=0:raise ValueError('Axial pupil has no transmitted projected solid angle')
    for value in values[1:]:value['relative_illumination']=value['projected_solid_angle_sr']/axial
    sufficient=stable>=2
    sampling_note=('Every projected pupil integral changed by at most 0.5% over each of two successive refinements.' if sufficient else 'Pupil integration did not converge within the bounded refinement grid; refine before using these values for acceptance.')+' This is empirical convergence, without a certified error bound.'
    return {'rows':values[1:],'aiming_qualification':qualification,'sampling_grid':grid,'initial_grid':initial,'refinements':refinements,'relative_tolerance':tolerance,'sampling_sufficient':sufficient,'sampling_note':sampling_note,'normalization':'axial projected pupil solid angle = 1','model':'Uniform object radiance, enabled physical transmission, implicit branch-consistent pupil-direction Jacobian and area-weighted Gauss-Legendre disk quadrature. Separate from geometric survival; not calibrated radiometry.'}
