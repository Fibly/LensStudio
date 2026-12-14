"""Optional sampled manufacturing checks and coupled paraxial system reports."""
import numpy as np
from .geometry import frames
from .exchange import surface_sag
from .optics import PreparedOptics,_core


def surface_slope(s,x,y):
    """Analytic sag gradient magnitude. With q the squared (projected)
    radius, |grad z| = 2 sqrt(q) |dz/dq|; a vertical tangent is infinite."""
    if s.kind in ('plane','stop'):return np.zeros(np.shape(x))
    q=(x*np.cos(np.deg2rad(s.angle))+y*np.sin(np.deg2rad(s.angle)))**2 if s.kind=='cylinder' else x*x+y*y
    c=1/s.radius if s.radius else 0.;disc=1-(1+s.conic)*c*c*q
    if np.any(disc<0):raise ValueError('Surface outside real sag domain')
    with np.errstate(divide='ignore'):
        derivative=np.where(disc>0,c/(2*np.sqrt(np.where(disc>0,disc,1.))),np.inf if c else 0.)
    if s.kind=='asphere':
        for j,a in enumerate(s.coefficients):derivative=derivative+(j+2)*a*q**(j+1)
    with np.errstate(invalid='ignore'):
        return np.where(q>0,2*np.sqrt(q)*abs(derivative),0.)


def constraint_report(p,zooms=None,distances=None,cancel=None):
    if cancel is not None and cancel.is_set():raise InterruptedError('Constraints cancelled')
    settings=p.constraints
    if not settings.get('enabled'):return {'backend':'CPU','enabled':False,'met':True,'qualified':True,'conditions':[],'method':'Manufacturing constraints disabled'}
    rows=[]
    motion_checks=[]
    for limit in settings.get('motion_limits',[]):
        laws=[law for law in p.motion.get('laws',[]) if law['control']==limit['control'] and law.get('type','axial')==limit.get('type','axial')]
        if not laws:raise ValueError('Motion constraint matches no law')
        lower,upper=limit['lower'],limit['upper']
        if not np.isfinite([lower,upper]).all() or lower>upper:raise ValueError('Invalid motion constraint bounds')
        for law in laws:
            # The evaluator interpolates a sample table when there is one, so its
            # endpoints are then unused metadata (motion.law_value).
            values=[v for f,v in law['samples']] if law.get('samples') else [law['min'],law['max']]
            motion_checks.append({'control':law['control'],'type':law.get('type','axial'),'minimum':min(values),'maximum':max(values),'units':'deg' if law.get('type')=='rotation' else 'mm','limits':[lower,upper],'met':min(values)>=lower and max(values)<=upper})
    for zoom in zooms or [p.zoom]:
        for distance in distances or [p.preview['distance']]:
            if cancel is not None and cancel.is_set():raise InterruptedError('Constraints cancelled')
            q=p.clone();q.zoom=float(zoom)
            if np.isfinite(distance):q.preview['distance']=float(distance)
            q.analysis['backend']='cpu';prepared=None;previous=None;uncertainty=None
            try:
                prepared=PreparedOptics(q,distance=distance);q=prepared.p;poses=frames(q,prepared.positions);packed=prepared.surfaces()
                # Stops are apertures inside the medium they sit in, so the medium
                # after a stop is the one before it.
                media=[];medium='Air'
                for s in q.surfaces:
                    medium=medium if s.kind=='stop' else s.material;media.append(medium)
                worst={};stable=0;previous=None;uncertainty=None;converged=False
                for rings in (9,17,33,65):
                    if cancel is not None and cancel.is_set():raise InterruptedError('Constraints cancelled')
                    checks=[];current={}
                    for i,s in enumerate(q.surfaces):
                        if cancel is not None and cancel.is_set():raise InterruptedError('Constraints cancelled')
                        r,a=np.meshgrid(np.linspace(0,s.aperture,rings),np.linspace(0,2*np.pi,4*rings+1));x,y=(r*np.cos(a)).ravel(),(r*np.sin(a)).ravel();sag=surface_sag(s,x,y)
                        slope=surface_slope(s,x,y)
                        base=s.__class__(**{**s.__dict__,'kind':'cylinder' if s.kind=='cylinder' else 'sphere','coefficients':[0.]*12})
                        departure=float(np.max(abs(sag-surface_sag(base,x,y)))) if s.kind=='asphere' else 0.
                        witness_index=int(np.argmax(slope));witness_point=(np.array([x[witness_index],y[witness_index],sag[witness_index]])@poses[i][0].T+poses[i][1]).tolist()
                        current[(s.uid,'slope')]=float(slope.max());current[(s.uid,'asphere_departure_mm')]=departure
                        # Every refinement samples the real surface, so the worst value
                        # seen at any level is a valid sampled bound.
                        for key,value in (((s.uid,'slope'),float(slope.max())),((s.uid,'asphere_departure_mm'),departure)):
                            if key not in worst or value>worst[key][0]:worst[key]=(value,witness_point)
                        checks.append({'surface_uid':s.uid,'quantity':'slope','sampled_max':worst[(s.uid,'slope')][0],'sampled_max_point_mm':worst[(s.uid,'slope')][1],'limit':settings.get('max_surface_slope'),'met':settings.get('max_surface_slope') is None or worst[(s.uid,'slope')][0]<=settings['max_surface_slope']})
                        checks.append({'surface_uid':s.uid,'quantity':'asphere_departure_mm','sampled_max':worst[(s.uid,'asphere_departure_mm')][0],'limit':settings.get('max_asphere_departure_mm'),'met':settings.get('max_asphere_departure_mm') is None or worst[(s.uid,'asphere_departure_mm')][0]<=settings['max_asphere_departure_mm']})
                        if i==len(q.surfaces)-1:continue
                        glass=media[i]!='Air'
                        if glass and s.kind=='stop':continue  # inside glass: measured from the entering face
                        # Glass runs from its entering face to the next real interface;
                        # air gaps end at the next surface, a stop included.
                        j=i+1
                        if glass:
                            while j<len(q.surfaces)-1 and q.surfaces[j].kind=='stop':j+=1
                        radius=s.aperture;r,a=np.meshgrid(np.linspace(0,radius,rings),np.linspace(0,2*np.pi,4*rings+1));x,y=(r*np.cos(a)).ravel(),(r*np.sin(a)).ravel()
                        ra,oa=poses[i];points=np.column_stack([x,y,surface_sag(s,x,y)])@ra.T+oa
                        # Include the next aperture's projected sampling too: a
                        # small decentered overlap can lie between front-grid rings.
                        next_surface=q.surfaces[j];rb,ob=poses[j]
                        nr,na=np.meshgrid(np.linspace(0,next_surface.aperture,rings),np.linspace(0,2*np.pi,4*rings+1))
                        nx,ny=(nr*np.cos(na)).ravel(),(nr*np.sin(na)).ravel()
                        back_points=np.column_stack([nx,ny,surface_sag(next_surface,nx,ny)])@rb.T+ob
                        projected=back_points.copy();projected[:,2]=min(oa[2],ob[2])-4*max(s.aperture,next_surface.aperture)-10
                        front=_core.trace_detailed(packed[i:i+1],projected,np.tile([0.,0.,1.],(len(projected),1)),float('nan'),False,False)
                        front_local=(front[:,:3]-oa)@ra
                        front_valid=(front[:,9]==0)&(np.sum(front_local[:,:2]**2,axis=1)<=s.aperture**2*(1+1e-12))
                        points=np.vstack([points,front[front_valid,:3]])
                        origins=points.copy();origins[:,2]=min(oa[2],ob[2])-4*max(s.aperture,next_surface.aperture)-10
                        rays=_core.trace_detailed(packed[j:j+1],origins,np.tile([0.,0.,1.],(len(points),1)),float('nan'),False,False)
                        local=(rays[:,:3]-ob)@rb;overlap=np.sum(local[:,:2]**2,axis=1)<=next_surface.aperture**2
                        valid=(rays[:,9]==0)&overlap
                        if np.any(overlap&~valid):raise ValueError('Clearance sampling encountered an unresolved intersection')
                        clearance=float(np.min(rays[valid,2]-points[valid,2])) if valid.any() else None
                        key=(s.uid,next_surface.uid,'gap');current[key]=clearance if clearance is not None else np.nan
                        witness_points=[points[valid][np.argmin(rays[valid,2]-points[valid,2])].tolist(),rays[valid,:3][np.argmin(rays[valid,2]-points[valid,2])].tolist()] if valid.any() else []
                        if clearance is not None and (key not in worst or clearance<worst[key][0]):worst[key]=(clearance,witness_points)
                        clearance,witness_points=worst.get(key,(None,[]))
                        limit=settings.get('min_edge_thickness_mm',0.) if glass else settings.get('min_clearance_mm',0.)
                        checks.append({'surface_uid':s.uid,'next_surface_uid':next_surface.uid,'quantity':'glass_thickness_mm' if glass else 'air_clearance_mm','sampled_min':clearance,'sampled_min_points_mm':witness_points,'limit':limit,'met':clearance is not None and clearance>=limit,'sampling_status':'sampled overlap' if clearance is not None else 'no overlap resolved; constraint unqualified'})
                    if previous is not None:
                        # Lengths converge to the tolerance; slopes, being
                        # dimensionless, to a relative 1e-3.
                        changes=[];settled=True;tolerance=settings.get('refinement_tolerance_mm',.001)
                        for key,value in current.items():
                            old=previous.get(key)
                            finite=old is not None and np.isfinite(value) and np.isfinite(old)
                            if not finite:
                                # A quantity resolved at one level and not the next
                                # is unsettled; one unresolved at both stays unqualified.
                                if old is None or np.isfinite(value) or np.isfinite(old):settled=False
                                continue
                            if key[-1]=='slope':settled=settled and abs(value-old)<=1e-3*max(abs(value),1.)
                            else:changes.append(abs(value-old));settled=settled and abs(value-old)<=tolerance
                        uncertainty=float(max(changes)) if changes else None
                        stable=stable+1 if settled else 0
                        # Two stable refinements in a row: one can agree by coincidence.
                        if stable>=2:converged=True;break
                    previous=current
                for check in checks:
                    if not converged:check['sampling_status']=check.get('sampling_status','sampled')+'; refinement did not converge by 65 rings'
                rows.append({'zoom':zoom,'distance_mm':distance,'checks':checks,'sample_rings':rings,'refinement_change_mm':uncertainty,'refinement_converged':converged,'met':all(c['met'] for c in checks)})
            except ValueError as exc:rows.append({'zoom':zoom,'distance_mm':distance,'met':False,'error':str(exc),'uncertainty':'unresolved'})
            finally:
                if prepared:prepared.close()
    qualified=all(not row.get('error') and row.get('refinement_converged',False) and all(check.get('sampled_min',0) is not None for check in row.get('checks',[])) for row in rows)
    return {'backend':'CPU','enabled':True,'met':all(r['met'] for r in rows) and all(r['met'] for r in motion_checks),'qualified':qualified,'qualified_scope':'Resolved sampled projected apertures converged over two successive refinements, and piecewise-linear motion limits; no certified global geometry bound','conditions':rows,'motion_checks':motion_checks,'method':'Adaptive radial/azimuthal sampling of actual projected apertures with analytic slopes; reported values are the worst seen at any refinement, which stops after two successive refinements agree. Refinement changes are empirical uncertainty estimates. They provide no certified global bounds. Stops are apertures within their medium. Motion limits evaluate extrema of all piecewise-linear segments across each complete control range.'}


def require_constraints(p,zooms=None,distances=None,cancel=None):
    """Admission requires both satisfied limits and resolved sampled geometry."""
    report=constraint_report(p,zooms,distances,cancel)
    if not report['met']:raise ValueError('Enabled manufacturing thickness/clearance or mechanism constraints are violated')
    if not report.get('qualified',False):raise ValueError('Enabled manufacturing constraints are unqualified: aperture refinement did not converge or overlap could not be resolved')
    return report


def system_report(p,n=17,cancel=None):
    if cancel is not None and cancel.is_set():raise InterruptedError('System report cancelled')
    from .optics import launch_bundle,focal_lengths
    from .focus_visual import focus_visual
    distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']
    prepared=PreparedOptics(p,distance=distance);p=prepared.p;reference=float(p.analysis.get('reference_wavelength',.5875618));s=prepared.surfaces(reference);start=float(np.min(s[:,24])-2*max(v.aperture for v in p.surfaces)-5);end=float(np.max(s[:,24])+2*max(v.aperture for v in p.surfaces)+5);h=1e-4
    try:
        prepared.cancel=cancel
        states=np.zeros((8,4))
        for i in range(4):states[2*i,i]=h;states[2*i+1,i]=-h
        origins=np.column_stack([states[:,:2],np.full(8,start)]);directions=np.column_stack([states[:,2:],np.ones(8)])
        rays=prepared.trace(origins,directions,reference,image=end)
        if not np.all(rays[:,8]>0):raise ValueError('Paraxial probe is blocked or has no output-plane solution')
        output=np.column_stack([rays[:,:2],rays[:,3:5]/rays[:,5,None]]);matrix=np.column_stack([(output[2*i]-output[2*i+1])/(2*h) for i in range(4)])
        power=-matrix[2:,:2];symmetric=(power+power.T)/2;values,axes=np.linalg.eigh(symmetric)
        efl=np.divide(1.,values,out=np.full(2,np.inf),where=abs(values)>1e-14)
        cardinal=[]
        # Scalar reductions along principal power axes are explicitly paraxial.
        for axis,f in zip(axes.T,efl):
            a=float(axis@matrix[:2,:2]@axis);d=float(axis@matrix[2:,2:]@axis)
            eta=float(s[0,10]/s[-1,11])
            cardinal.append({'axis_xy':axis,'efl_mm':f,'image_efl_mm':f,'object_efl_mm':eta*f,'front_principal_z_mm':start+(eta-d)*f,'rear_principal_z_mm':end-(1-a)*f,'front_focal_z_mm':start-d*f,'back_focal_z_mm':end+a*f})
        distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance'];wave=p.analysis.get('reference_wavelength',.5875618)
        chiefs=[];magnification=np.zeros((2,2));theta=1e-4
        for axis in range(2):
            fields=[np.eye(2)[axis]*sign*np.rad2deg(theta) for sign in (1,-1)];points=[];valid_chiefs=[]
            for field in fields:
                aimed=prepared.aim(np.zeros((1,2)),field,distance,wave)
                ray=prepared.trace(aimed[:,:3],aimed[:,3:6],wave);points.append(ray[0,:2]);chiefs.append({'field_xy_deg':field,'image_mm':ray[0,:2],'image_direction':ray[0,3:6],'valid':bool(not aimed[0,7] and ray[0,8])})
                valid_chiefs.append(chiefs[-1]['valid'])
            magnification[:,axis]=(points[0]-points[1])/(2*theta)*(-1/distance if np.isfinite(distance) else 1.) if all(valid_chiefs) else np.nan
        xy,o,d,_=launch_bundle(p,(0,0),distance,n,wave,prepared);bundle=prepared.trace(o,d,wave);valid=bundle[:,8]>0
        if not valid.all():
            from .optics import trace_detailed
            diagnostics=trace_detailed(p,o[~valid],d[~valid],wave)
            if np.any(np.isin(diagnostics['status'],['invalid_domain','backward','singular','nonconverged','invalid_image','invalid_path','aim_path'])):raise ValueError('System report has unresolved numerical ray failures')
        exit_index=prepared.surfaces(wave)[-1,11];numerical_aperture=float(exit_index*np.max(np.linalg.norm(bundle[valid,3:5],axis=1))) if valid.any() else 0.
        from .optics import pupil_info as calculate_pupils
        pupil_info=calculate_pupils(p,prepared)
        return {'backend':prepared.backend,'paraxial':{'reference_planes_z_mm':[start,end],'ray_transfer_matrix':matrix,'power_tensor_per_mm':power,'principal_axes_xy':axes,'principal_cardinal_points':cardinal,'efl_xy_mm':focal_lengths(p,prepared),'magnification_matrix' if np.isfinite(distance) else 'angular_mapping_mm_per_rad':magnification},'measured_rays':{'chief_rays':chiefs,'axial_image_na':numerical_aperture,'image_f_number_from_na':float(exit_index)/(2*numerical_aperture) if numerical_aperture else None,'image_telecentric_error_deg':float(np.rad2deg(np.max([np.arctan2(np.linalg.norm(c['image_direction'][:2]),abs(c['image_direction'][2])) for c in chiefs if c['valid']]))) if any(c['valid'] for c in chiefs) else None,'pupils':pupil_info,'focus_estimate':focus_visual(p)},'notes':['Principal cardinal reductions use a symmetric paraxial power tensor; cross-axis coupling remains in the full 4x4 matrix.','Measured NA is n_exit sin(theta) from the transmitted bundle; n_exit/(2 NA) is an image-space f-number estimate.','Finite-conjugate magnification uses a numerical chief-ray derivative.']}
    finally:prepared.close()
