"""Optional isotropic film, polarization, absorption and uniform-temperature models."""
import math
import numpy as np


class ModelDataError(ValueError):pass


def coating_amplitudes(n_in,n_out,layers,wavelength,cos_incident,polarization='s'):
    """Complex transfer matrices, exp(-i wt), passive n+ik and real bulk media."""
    if polarization not in ('s','p'):raise ValueError('Polarization must be s or p')
    n_in,n_out=complex(n_in),complex(n_out)
    if not np.isfinite([n_in.real,n_out.real]).all() or min(n_in.real,n_out.real)<=0:raise ModelDataError('Bulk indices must be finite and positive')
    if any(not np.isfinite([n,k,d]).all() or n<=0 or k<0 or d<0 for n,k,d in layers):raise ModelDataError('Coating layers require finite passive indices and nonnegative thickness')
    if wavelength<=0 or not np.isfinite(wavelength) or not np.isfinite(cos_incident) or not 0<=cos_incident<=1+1e-12:raise ModelDataError('Invalid coating wavelength or incidence')
    cos_incident=max(1e-14,min(1.,cos_incident))
    if n_in.imag or n_out.imag:raise ModelDataError('Coating boundaries must be transparent bulk media; use glass absorption for thick material')
    invariant=n_in*np.sqrt(complex(1-cos_incident*cos_incident));indices=[n_in]+[complex(n,k) for n,k,d in layers]+[n_out]
    cosines=[]
    for n in indices:
        c=np.sqrt(1-(invariant/n)**2+0j)
        if (n*c).imag<0 or abs((n*c).imag)<1e-14 and (n*c).real<0:c=-c
        cosines.append(c)
    def interface(i):
        a,b=indices[i],indices[i+1];ca,cb=cosines[i],cosines[i+1]
        if polarization=='s':return (a*ca-b*cb)/(a*ca+b*cb),2*a*ca/(a*ca+b*cb)
        return (b*ca-a*cb)/(b*ca+a*cb),2*a*ca/(b*ca+a*cb)
    matrix=np.eye(2,dtype=complex)
    for i in range(len(indices)-1):
        r,t=interface(i);matrix=matrix@np.array([[1,r],[r,1]],complex)/t
        if i<len(layers):
            delta=2*np.pi*indices[i+1]*cosines[i+1]*layers[i][2]/wavelength
            if abs(delta.imag)>35:raise ModelDataError('Layer is too optically thick for this coherent stack model')
            matrix=matrix@np.diag([np.exp(-1j*delta),np.exp(1j*delta)])
    r=matrix[1,0]/matrix[0,0];t=1/matrix[0,0]
    numerator=(n_out*cosines[-1]).real if polarization=='s' else (n_out*np.conj(cosines[-1])).real
    denominator=(n_in*cosines[0]).real if polarization=='s' else (n_in*np.conj(cosines[0])).real
    flux=max(0.,numerator/denominator);R=float(abs(r)**2);T=float(abs(t)**2*flux);A=1-R-T
    if min(R,T,A)<-1e-8:raise ModelDataError('Coating energy balance failed; review passive indices and layer data')
    return {'r':r,'t':t,'R':R,'T':T,'A':max(0.,A),'reflection_phase_rad':float(np.angle(r)),'transmission_phase_rad':float(np.angle(t)),'power_transmission_amplitude':t*np.sqrt(flux)}


def layer_data(p,surface,wavelength,reverse=False):
    if not surface.coating:return []
    if surface.coating not in p.coatings:raise ModelDataError('Missing coating stack: '+surface.coating)
    layers=[]
    for layer in p.coatings[surface.coating].get('layers',[]):
        thickness=layer['thickness_um']
        if thickness<0 or not np.isfinite(thickness):raise ModelDataError('Invalid coating thickness')
        if 'nk' in layer:
            data=np.array(layer['nk'],float)
            if data.ndim!=2 or len(data)<2 or data.shape[1]!=3 or not np.isfinite(data).all() or np.any(np.diff(data[:,0])<=0) or not data[0,0]<=wavelength<=data[-1,0]:raise ModelDataError('Coating n/k wavelength is outside tabulated validity')
            n,k=np.interp(wavelength,data[:,0],data[:,1]),np.interp(wavelength,data[:,0],data[:,2])
        else:n,k=layer['n'],layer.get('k',0.)
        if not np.isfinite([n,k]).all() or n<=0 or k<0:raise ModelDataError('Coating layers require passive n>0 and k>=0')
        layers.append((float(n),float(k),float(thickness)))
    return layers[::-1] if reverse else layers


def air_index(wavelength,temperature=20.,pressure=101325.):
    """SCHOTT TIE-19 equations 8/9, dry standard-air approximation."""
    if not .365<=wavelength<=1.014 or not -100<=temperature<=140 or not 0<=pressure<=200000:raise ModelDataError('Air model outside wavelength/temperature/pressure validity')
    l2=wavelength*wavelength;standard=1e-8*(6432.8+2949810*l2/(146*l2-1)+25540*l2/(41*l2-1))
    return 1+standard/(1+3.4785e-3*(temperature-15))*pressure/101325.


def thermal_index(material,wavelength,physics):
    n=material.index(wavelength)
    if not physics.get('thermal'):return n
    temperature=physics.get('temperature_C',20.);data=material.thermooptic
    if material.name=='Air':return 1. # Relative to the environment's actual air index.
    if not data:raise ModelDataError('Missing thermo-optic data: '+material.name)
    lo,hi=data.get('temperature_range_C',[-100.,140.]);wl=data.get('wavelength_range_um',[.365,1.014])
    if not lo<=temperature<=hi or not wl[0]<=wavelength<=wl[1]:raise ModelDataError('Thermo-optic analysis outside published validity: '+material.name)
    dt=temperature-data.get('reference_temperature_C',20.);pressure=physics.get('pressure_Pa',101325.) if physics.get('air_pressure') else 101325.
    convention=data.get('index_convention','relative_air')
    if convention not in ('absolute','relative_air'):raise ModelDataError('Index convention must be absolute or relative_air')
    absolute=n if convention=='absolute' else n*air_index(wavelength,data.get('reference_temperature_C',20.),data.get('reference_pressure_Pa',101325.))
    if data.get('formula','schott')=='schott':
        try:d0,d1,d2,e0,e1,ltk=[data[k] for k in ('D0','D1','D2','E0','E1','lambda_TK_um')]
        except KeyError as exc:raise ModelDataError('Incomplete SCHOTT thermo-optic coefficients') from exc
        delta=(absolute*absolute-1)/(2*absolute)*(d0*dt+d1*dt*dt+d2*dt**3+(e0*dt+e1*dt*dt)/(wavelength*wavelength-ltk*ltk))
    elif data['formula']=='linear_absolute':delta=data['dn_absolute_dT']*dt
    else:raise ModelDataError('Unsupported thermo-optic convention')
    corrected=absolute+delta
    if not np.isfinite(corrected) or corrected<=0:raise ModelDataError('Thermo-optic data produces an invalid absolute index: '+material.name)
    relative=corrected/air_index(wavelength,temperature,pressure)
    if not np.isfinite(relative) or relative<=0:raise ModelDataError('Thermo-optic data produces an invalid relative index: '+material.name)
    return relative


def thermal_project(p):
    """Expand each complete glass element about its front vertex and each following gap."""
    if not p.physics.get('thermal') or getattr(p,'_thermal_applied',False):return p
    q=p.clone();reference=q.physics.get('reference_temperature_C',20.);temperature=q.physics.get('temperature_C',20.)
    if not np.isfinite([reference,temperature]).all():raise ModelDataError('Thermal temperatures must be finite')
    dt=temperature-reference
    q._thermal_applied=True
    if dt==0:return q
    mount=q.physics.get('mount_cte_per_K')
    if mount is None or not np.isfinite(mount):raise ModelDataError('Uniform-temperature geometry needs an explicit finite mount CTE (zero is allowed)')
    if 1+mount*dt<=0:raise ModelDataError('Invalid mount thermal expansion')
    current_material='Air'
    for i,s in enumerate(q.surfaces):
        next_material=current_material if s.kind=='stop' else s.material
        if i and current_material!='Air' and next_material!='Air' and q.materials[current_material].thermooptic.get('cte_per_K')!=q.materials[next_material].thermooptic.get('cte_per_K'):raise ModelDataError('Cemented glasses with different expansion require a mechanical interface model')
        glass=(next_material if next_material!='Air' else current_material) if s.kind!='stop' else 'Air'
        if glass!='Air':
            data=q.materials[glass].thermooptic
            if 'cte_per_K' not in data:raise ModelDataError('Missing glass expansion data: '+glass)
            cte=data['cte_per_K'];lo,hi=data.get('cte_temperature_range_C',data.get('temperature_range_C',[-100,140]))
            if not lo<=q.physics.get('temperature_C',20.)<=hi:raise ModelDataError('Glass expansion outside published validity')
            factor=1+cte*dt
            if not np.isfinite(factor) or factor<=0:raise ModelDataError('Invalid glass thermal expansion')
            s.radius*=factor;s.aperture*=factor;s.coefficients=[a*factor**(-3-2*j) for j,a in enumerate(s.coefficients)]
        spacing_factor=1+(q.materials[next_material].thermooptic['cte_per_K'] if next_material!='Air' else mount)*dt
        if not np.isfinite(spacing_factor) or spacing_factor<=0:raise ModelDataError('Invalid spacing thermal expansion')
        s.thickness*=spacing_factor;current_material=next_material
        s.decenter=[v*(1+mount*dt) for v in s.decenter]
    q.sensor_distance*=1+mount*dt;q.sensor_offset*=1+mount*dt
    for assembly in q.assemblies:
        assembly['pivot']=[v*(1+mount*dt) for v in assembly.get('pivot',[0,0,0])];assembly['decenter']=[v*(1+mount*dt) for v in assembly.get('decenter',[0,0,0])]
    for config in q.configurations:config['groups']={k:v*(1+mount*dt) for k,v in config['groups'].items()}
    for section in q.barrel.get('sections',[]):
        for key in ('z_min','z_max','inner_radius','outer_radius'):section[key]*=1+mount*dt
    for law in q.motion.get('laws',[]):
        if law.get('type','axial')=='axial':
            law['min']*=1+mount*dt;law['max']*=1+mount*dt
            if law.get('samples'):law['samples']=[[a,b*(1+mount*dt)] for a,b in law['samples']]
        if law.get('pivot') is not None:law['pivot']=[v*(1+mount*dt) for v in law['pivot']]
    for group in q.focusing.get('groups',[]):group['travel']=[v*(1+mount*dt) for v in group['travel']]
    for sample in q.focusing.get('samples',[]):sample['offsets']={k:v*(1+mount*dt) for k,v in sample['offsets'].items()}
    return q


def media(p):
    """Stops are apertures inside the existing medium, never glass interfaces."""
    before=[];after=[];current='Air'
    for surface in p.surfaces:
        before.append(current)
        if surface.kind!='stop':current=surface.material
        after.append(current)
    return before,after


def validate_models(p,wavelengths,model=None):
    """Validate enabled data independently of whether any sampled ray survives."""
    names=('coatings','polarization','absorption','thermal') if model is None else (model,)
    before,after=media(p)
    for name in names:
        if not p.physics.get(name):continue
        if name=='polarization':coherency(p.physics.get('source_stokes',[1,0,0,0]))
        for wavelength in wavelengths:
            if name=='coatings':
                for i,surface in enumerate(p.surfaces):
                    if not surface.coating or surface.kind=='stop':continue
                    layers=layer_data(p,surface,wavelength)
                    air=air_index(wavelength,p.physics.get('temperature_C',20.),p.physics.get('pressure_Pa',101325.) if p.physics.get('air_pressure') else 101325.) if p.physics.get('thermal') else 1.
                    indices=[thermal_index(p.materials[medium],wavelength,p.physics)*air for medium in (before[i],after[i])]
                    for n1,n2,stack in ((indices[0],indices[1],layers),(indices[1],indices[0],layers[::-1])):
                        for cosine in (1.,.5,1e-6):coating_amplitudes(n1,n2,stack,wavelength,cosine)
            elif name=='absorption':
                for medium in set(before+after):absorption(p.materials[medium],wavelength)
            elif name=='thermal':
                air_index(wavelength,p.physics.get('temperature_C',20.),p.physics.get('pressure_Pa',101325.) if p.physics.get('air_pressure') else 101325.)
                for medium in set(before+after):thermal_index(p.materials[medium],wavelength,p.physics)
        if name=='thermal':thermal_project(p)


MODEL_LABELS={'thermal':'Thermal','absorption':'Absorption','coatings':'Coatings','polarization':'Polarization'}


def render_project(p):
    """The project every image render uses, with each enabled model's data validated.

    Invalid data for an enabled model raises ModelDataError naming the model
    and the remedy; the effect is never disabled to return plausible imagery.
    Returns (project, warnings) like preview_project; warnings is always empty."""
    q=p.clone()
    for model in ('thermal','absorption','coatings','polarization'):
        if not q.physics.get(model):continue
        try:
            validate_models(q,q.wavelengths,model)
        except (ModelDataError,KeyError,ValueError,TypeError,IndexError) as exc:
            label=MODEL_LABELS[model]
            error=ModelDataError(f'{label} data is invalid for rendering: {exc}. Correct the data or turn off {label} to render.')
            error.model=model
            raise error from exc
    return thermal_project(q),[]


def preview_project(p):
    """Layout and editing displays only: disable a model with invalid data and say so.

    Image renders use render_project, which refuses invalid data instead."""
    q=p.clone();warnings=[]
    for model in ('thermal','absorption','coatings','polarization'):
        if not q.physics.get(model):continue
        try:
            validate_models(q,q.wavelengths,model)
        except (ModelDataError,KeyError,ValueError,TypeError,IndexError) as exc:q.physics[model]=False;warnings.append(f'{model}: {exc}; preview uses the ordinary model')
    return thermal_project(q),warnings


PASSIVE_EVENT_GAIN=1+1e-8  # native energy check: R+T <= 1 within 1e-8 at every event


def source_power_bound(p,events=64):
    """Proven upper bound of transported power per unit of launch measure and weight.

    Every enabled model is passive: each event's power coefficient is at most
    PASSIVE_EVENT_GAIN (the native energy check rejects R+T above 1+1e-8),
    absorption factors are at most 1, and Jones transport cannot exceed its
    largest singular value squared. The launch power is the source radiance S0
    (source_stokes[0] for a polarized source; 1 for the scalar unpolarized
    source contract). events bounds the number of interface events per path."""
    source=float(np.asarray(p.physics.get('source_stokes',[1.,0.,0.,0.]),float)[0]) if p.physics.get('polarization') else 1.
    if not np.isfinite(source) or source<0:raise ModelDataError('Stokes input is not physical')
    return source*PASSIVE_EVENT_GAIN**events


def weighting_enabled(p):return any(p.physics.get(k) for k in ('coatings','polarization','absorption'))


def basis(direction):
    d=np.asarray(direction,float);d=d/np.linalg.norm(d);x=np.array([1.,0.,0.]);x-=d*np.dot(x,d)
    if np.linalg.norm(x)<1e-8:x=np.array([0.,1.,0.]);x-=d*np.dot(x,d)
    x/=np.linalg.norm(x);return np.column_stack([x,np.cross(d,x)])


def coherency(stokes):
    i,q,u,v=np.asarray(stokes,float)
    if not np.isfinite([i,q,u,v]).all() or i<0 or (i==0 and any((q,u,v))) or (i>0 and math.hypot(q/i,u/i,v/i)>1+1e-12):raise ModelDataError('Stokes input is not physical')
    return np.array([[i*.5+q*.5,u*.5-1j*v*.5],[u*.5+1j*v*.5,i*.5-q*.5]],complex)


def stokes(coherence):
    return np.array([np.trace(coherence).real,(coherence[0,0]-coherence[1,1]).real,2*coherence[0,1].real,-2*coherence[0,1].imag])


def jones_to_mueller(jones):
    """Map Stokes [I,Q,U,V] with the same transverse-basis convention as coherency."""
    J=np.asarray(jones,complex)
    if J.shape!=(2,2) or not np.isfinite(J).all():raise ModelDataError('Jones matrix must be finite and 2 by 2')
    sigma=np.array([np.eye(2),[[1,0],[0,-1]],[[0,1],[1,0]],[[0,-1j],[1j,0]]],complex)
    return np.array([[.5*np.trace(a@J@b@J.conj().T).real for b in sigma] for a in sigma])


def absorption(material,wavelength):
    if material.name=='Air':return 0.
    data=np.array(material.absorption,float)
    if data.ndim!=2 or data.shape[1]!=2 or len(data)<2 or not np.isfinite(data).all() or np.any(data[:,1]<0) or np.any(np.diff(data[:,0])<=0) or not data[0,0]<=wavelength<=data[-1,0]:raise ModelDataError('Missing/out-of-range absorption coefficient per mm: '+material.name)
    return float(np.interp(wavelength,data[:,0],data[:,1]))


REVERSE_BASIS=np.diag([1.,-1.])


def apply_events_reference(p,rays,events,counts,wavelength,reverse=False,endpoint=False):
    """Parallel basis transport and Jones/coherency propagation for each traced path."""
    validate_models(p,[wavelength]);before,after=media(p)
    output=rays.copy();jones=np.zeros((len(rays),2,2),complex);reports=np.zeros((len(rays),4))
    polarized=p.physics.get('polarization') or p.physics.get('coatings');source=coherency(p.physics.get('source_stokes',[1,0,0,0]) if p.physics.get('polarization') else [1,0,0,0])
    for ri,(ray,count) in enumerate(zip(rays,counts)):
        if not ray[8]:continue
        path=events[ri,:count];J=np.eye(2,dtype=complex);B=basis(path[0,2:5]) if count else basis(ray[3:6]);direction=-1 if reverse else 1;attenuation=1.;last_medium='Air';optical_distance=0.
        for event in path:
            index=int(event[0]);surface=p.surfaces[index];incoming=event[2:5];normal=event[5:8];outgoing=event[8:11];n1,n2=event[11:13];reflection=bool(event[13])
            medium=before[index] if direction==1 else after[index]
            optical_distance+=max(0,event[1])*n1
            if p.physics.get('absorption'):attenuation*=math.exp(-absorption(p.materials[medium],wavelength)*max(0,event[1]))
            if polarized and surface.kind!='stop':
                axis=np.cross(incoming,normal)
                if np.linalg.norm(axis)<1e-9:axis=B[:,0]
                else:axis/=np.linalg.norm(axis)
                U=np.column_stack([axis,np.cross(axis,incoming)]).T@B;cosine=abs(float(np.dot(incoming,normal)))
                layers=layer_data(p,surface,wavelength,reverse=direction==-1) if p.physics.get('coatings') else []
                coefficients=[]
                for pol in ('s','p'):
                    amplitude=coating_amplitudes(n1,n2,layers,wavelength,cosine,pol);coefficient=amplitude['r'] if reflection else amplitude['power_transmission_amplitude']
                    if surface.reflectance and not layers:
                        fraction=float(np.interp(wavelength,*np.array(sorted(surface.reflectance)).T));power=fraction if reflection else 1-fraction
                        coefficient=np.exp(1j*np.angle(coefficient))*np.sqrt(power)
                    coefficients.append(coefficient)
                J=np.diag(coefficients)@U@J;B=np.column_stack([axis,np.cross(axis,outgoing)])
            if reflection:direction=-direction;last_medium=medium
            else:last_medium=after[index] if direction==1 else before[index]
        if p.physics.get('absorption') and count:
            exit_index=path[-1,11] if path[-1,13] else path[-1,12]
            remaining=max(0.,(ray[6]-optical_distance)/exit_index);attenuation*=math.exp(-absorption(p.materials[last_medium],wavelength)*remaining)
        if polarized:
            J=basis(ray[3:6]).T@B@J*np.sqrt(attenuation)
            # Camera endpoint source on a reverse trace: the forward Jones matrix of the
            # path is Z J^T Z (Z=diag(1,-1)); raw transport uses J with the launch source.
            F=REVERSE_BASIS@J.T@REVERSE_BASIS if reverse and endpoint else J
            C=F@source@F.conj().T;output[ri,7]=float(np.trace(C).real);reports[ri]=stokes(C)
        else:
            output[ri,7]*=attenuation;J=np.eye(2,dtype=complex)*np.sqrt(output[ri,7]);reports[ri]=[output[ri,7],0,0,0]
        jones[ri]=J
    return output,jones,reports


ENDPOINT_SOURCE=8


def physical_data(p,wavelength,endpoint=False):
    """Validate and pack only the enabled models; lengths are mm and um.

    endpoint selects the camera measurement contract for reverse traces of a
    polarized source (flag ENDPOINT_SOURCE): the source is at the far end of the
    reverse path and is contracted with the forward Jones matrix Z J^T Z.
    Without it the source is the launch-side coherency (raw propagation)."""
    validate_models(p,[wavelength]);before,after=media(p);meta=[];layers=[]
    for i,surface in enumerate(p.surfaces):
        stack=layer_data(p,surface,wavelength) if p.physics.get('coatings') and surface.kind!='stop' else []
        override=float(np.interp(wavelength,*np.array(sorted(surface.reflectance)).T)) if surface.reflectance else -1.
        a=absorption(p.materials[before[i]],wavelength) if p.physics.get('absorption') else 0.
        b=absorption(p.materials[after[i]],wavelength) if p.physics.get('absorption') else 0.
        meta.append([len(layers),len(stack),a,b,override,surface.kind=='stop']);layers.extend(stack)
    flags=int(bool(p.physics.get('coatings')))+2*int(bool(p.physics.get('polarization')))+4*int(bool(p.physics.get('absorption')))
    if endpoint and p.physics.get('polarization'):flags|=ENDPOINT_SOURCE
    source=np.asarray(p.physics.get('source_stokes',[1,0,0,0]) if p.physics.get('polarization') else [1,0,0,0],float);coherency(source)
    return np.asarray(meta,float),np.asarray(layers,float).reshape(-1,3),flags,source


def apply_events(p,rays,events,counts,wavelength,reverse=False,endpoint=False):
    from . import _core
    meta,layers,flags,source=physical_data(p,wavelength,endpoint)
    try:return _core.physical_events(rays,events,counts,meta,layers,flags,source,wavelength,reverse)
    except ValueError as exc:raise ModelDataError(str(exc)) from exc
