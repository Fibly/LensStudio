"""Calibrated uniform spectral-radiance field, integrated over sensor solid angle."""
import numpy as np
from .physical_models import ModelDataError
from .optics import PreparedOptics

PLANCK=6.62607015e-34
LIGHT_SPEED=299792458.


def calibration(p):
    if not p.physics.get('radiometry'):raise ModelDataError('Enable calibrated radiometry for this report')
    if p.physics.get('polarization') and any(p.physics.get('source_stokes',[1,0,0,0])[1:]):raise ModelDataError('Calibrated radiometry currently supports unpolarized uniform sources; polarized directional radiance requires a source-basis model')
    source=p.physics.get('radiometric_source',{})
    if source.get('type')!='uniform_radiance':raise ModelDataError('Supported calibrated source: uniform_radiance over the object-side hemisphere')
    table=np.asarray(source.get('spectrum',[]),float)
    if table.ndim!=2 or table.shape[1]!=2 or len(table)<2 or not np.isfinite(table).all() or np.any(table[:,0]<=0) or np.any(table[:,1]<0) or np.any(np.diff(table[:,0])<=0):raise ModelDataError('Source spectrum needs increasing wavelength (µm) and spectral radiance (W/m²/sr/µm) pairs')
    sensor=p.sensor_response
    if sensor:
        quantum=np.asarray(sensor.get('quantum_efficiency',[]),float)
        if quantum.ndim!=2 or quantum.shape[1]!=2 or len(quantum)<2 or not np.isfinite(quantum).all() or np.any(np.diff(quantum[:,0])<=0) or np.any((quantum[:,1]<0)|(quantum[:,1]>1)) or quantum[0,0]>table[0,0] or quantum[-1,0]<table[-1,0]:raise ModelDataError('Sensor QE must cover source wavelengths, with efficiencies in [0,1]')
        values=[sensor.get('pixel_width_um',0),sensor.get('pixel_height_um',0),sensor.get('exposure_s',0),sensor.get('read_noise_electrons',0)]
        if not np.isfinite(values).all() or min(values[:3])<=0 or values[3]<0:raise ModelDataError('Sensor needs positive pixel dimensions and exposure; read noise cannot be negative')
    return table,sensor


def electron_count(wavelengths,irradiance,sensor):
    # Irradiance and QE are both piecewise linear: integrate on the union of
    # their breakpoints, subdivided for the curvature of E*QE*lambda, so QE
    # features between source samples are kept.
    source=np.asarray(wavelengths,float);quantum=np.asarray(sensor['quantum_efficiency'],float)
    knots=np.union1d(source,quantum[(quantum[:,0]>source[0])&(quantum[:,0]<source[-1]),0])
    wavelength=np.unique(np.concatenate([np.linspace(a,b,17) for a,b in zip(knots[:-1],knots[1:])]))
    qe=np.interp(wavelength,*quantum.T);photons=np.interp(wavelength,source,np.asarray(irradiance,float))*wavelength*1e-6/(PLANCK*LIGHT_SPEED)
    return float(np.trapezoid(photons*qe,wavelength)*sensor['pixel_width_um']*sensor['pixel_height_um']*1e-12*sensor['exposure_s'])


def report(p,n=25,sensor_points=None,cancel=None):
    table,sensor=calibration(p);q=p.clone();q.analysis['backend']='cpu';q.physics['source_stokes']=[1,0,0,0]
    from .physical_models import validate_models
    validate_models(q,[float(w) for w in table[:,0]])
    prepared=PreparedOptics(q);q=prepared.p
    try:
        from .pupil_sampling import domain,batch_slices
        integration_domain=domain(prepared.surfaces(float(table[0,0])));points=sensor_points or [[0.,0.]];rows=[]
        # A cap bounding the entire rear surface prevents clipping the integration
        # domain for tilted/decentered/aspheric elements. Actual ray intersections
        # select its transmitted subset. Equal-solid-angle midpoint quadrature.
        for point in points:
            origin=np.array([*point,q.image_plane()]);integrals=[];refinement=[]
            for count in (max(9,int(n)),max(9,int(n))*2):
                u,v=np.meshgrid((np.arange(count)+.5)/count,(np.arange(2*count)+.5)/(2*count));origins=np.tile(origin,(u.size,1))
                directions,pdf=integration_domain.sample(origins,u.ravel(),v.ravel());solid_angle=1/(pdf[0]*len(directions));values=[];invalid=[]
                for wavelength,radiance in table:
                    if cancel and cancel.is_set():raise InterruptedError('Radiometry cancelled')
                    from .optics import system_trace
                    detail=np.concatenate([system_trace(q,prepared.surfaces(float(wavelength)),origins[tile],directions[tile],float('nan'),reverse=True,endpoint=True,wavelength=float(wavelength))[0] for tile in batch_slices(len(origins),cancel,64)])
                    rays=detail[:,:9]
                    failures=~np.isin(detail[:,9],[0,1,2,7,11])
                    if failures.any():raise ModelDataError(f'Radiometry has {int(failures.sum())} numerical ray failures at {wavelength:g} µm')
                    indices=prepared.surfaces(float(wavelength));radiance_ratio=(indices[-1,11]/indices[0,10])**2
                    weights=radiance_ratio*np.maximum(0,-directions[:,2])*rays[:,7]*(rays[:,8]>0)*(rays[:,5]<0)
                    values.append(float(radiance*solid_angle*weights.sum()));invalid.append(int((rays[:,8]==0).sum()))
                integrals.append(np.array(values));refinement.append({'pupil_samples':len(directions),'spectral_irradiance_W_m2_um':values,'blocked_samples':invalid})
            irradiance=float(np.trapezoid(integrals[-1],table[:,0]));change=float(np.trapezoid(abs(integrals[1]-integrals[0]),table[:,0]));row={'sensor_xy_mm':point,'irradiance_W_m2':irradiance,'refinement_change_W_m2':change,'refinement_relative_change':change/max(irradiance,1e-30),'quadrature':refinement}
            if sensor:
                electrons=electron_count(table[:,0],integrals[-1],sensor);row['expected_electrons']=electrons
                row['noise_std_electrons']=float(np.sqrt((electrons if sensor.get('shot_noise') else 0)+sensor.get('read_noise_electrons',0)**2))
                if sensor.get('sample_noise'):
                    rng=np.random.default_rng(np.random.SeedSequence([int(sensor.get('seed',0)),len(rows)]));row['noise_sample_electrons']=float((rng.poisson(electrons) if sensor.get('shot_noise') else electrons)+rng.normal(0,sensor.get('read_noise_electrons',0)))
            rows.append(row)
        return {'backend':prepared.backend,'source':p.physics['radiometric_source'],'wavelength_um':table[:,0],'sensor':sensor,'rows':rows,'calibrated':True,'method':'Reference transmission times calibrated uniform radiance with L/n^2 invariant across entrance/exit media, sensor cosine and equal-solid-angle pupil quadrature; trapezoidal spectral integration. Pixel-center irradiance times physical pixel area and exposure, QE and hc/lambda for electrons. Refinement change is empirical; spectral and pixel-area convergence require verification. No calibrated values inferred from RGB chart, point lights, flare or glTF brightness.'}
    finally:prepared.close()
