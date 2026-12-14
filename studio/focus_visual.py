"""Finite-distance geometric waist and sensor blur, with explicit estimates."""
import numpy as np
from .optics import PreparedOptics,stop_index,_core


def focus_visual(p,*,preview=False):
    q=p.clone();q.analysis['backend']='cpu';prepared=PreparedOptics(q);q=prepared.p
    try:
        a=np.arange(12)*np.pi/6
        xy=np.vstack([[0.,0.],np.column_stack([np.cos(a),np.sin(a)])*.8])*q.surfaces[stop_index(q)].aperture
        wavelength=q.analysis.get('reference_wavelength',.5875618)
        s=prepared.surfaces(wavelength)
        if preview:
            from .bokeh import preview_point_bundle
            q.wavelengths=[wavelength];band=preview_point_bundle(q,n=25)[0]
            rays=band['rays'];o=np.ascontiguousarray(band['launch_origins']);d=np.ascontiguousarray(band['launch_directions'])
            valid=np.ones(len(rays),bool)
        else:
            aimed=prepared.aim(xy,(0.,0.),q.preview['distance'],wavelength)
            aimed=aimed[aimed[:,7]==0]
            if not len(aimed):return {'valid':False,'reason':'No finite-distance aiming solution'}
            o=np.ascontiguousarray(aimed[:,:3]);d=np.ascontiguousarray(aimed[:,3:6])
            rays=prepared.trace(o,d,wavelength,image=False);valid=(rays[:,8]>0)&(abs(rays[:,5])>1e-12);rays=rays[valid]
        if len(rays)<3:return {'valid':False,'reason':'Too few transmitted rays to estimate focus'}
        weights=rays[:,7] if preview else np.ones(len(rays))
        if weights.sum()<=0:return {'valid':False,'reason':'No transmitted power to estimate focus'}
        weights=weights/weights.sum()
        slope=rays[:,3:5]/rays[:,5,None];intercept=rays[:,:2]-rays[:,2,None]*slope
        u=slope-np.average(slope,axis=0,weights=weights);v=intercept-np.average(intercept,axis=0,weights=weights);den=(weights[:,None]*u*u).sum(0)
        if preview and den.sum()<=1e-24:return {'valid':False,'reason':'No available finite focus in sampled preview'}
        waist=np.divide(-(weights[:,None]*u*v).sum(0),den,out=np.full(2,np.nan),where=den>1e-24)
        best=float(-(weights[:,None]*u*v).sum()/max(den.sum(),1e-24))
        at_waist=v+best*u;_,axes=np.linalg.eigh(at_waist.T@(weights[:,None]*at_waist));uu=u@axes;vv=v@axes;den=(weights[:,None]*uu*uu).sum(0)
        principal=np.divide(-(weights[:,None]*uu*vv).sum(0),den,out=np.full(2,np.nan),where=den>1e-24)
        sensor=intercept+q.image_plane()*slope;delta=sensor-np.average(sensor,axis=0,weights=weights);cov=delta.T@(weights[:,None]*delta)
        oo,dd=o[valid],d[valid]
        if preview and len(oo)>13:
            display_ids=np.linspace(0,len(oo)-1,13,dtype=int);oo,dd=oo[display_ids],dd[display_ids]
        segments=_core.trace_segments(s,oo,dd,q.image_plane())
        return {'valid':True,'focus_z_mm':best,'axis_focus_z_mm':waist,'principal_focus_z_mm':principal,'principal_axes_xy':axes,'sensor_covariance_mm2':cov,'sensor_rms_mm':float(np.sqrt(np.trace(cov))),'intercept':intercept,'slope':slope,'segments':segments,'method':'Finite-distance geometric RMS waist; principal directional waists use covariance axes at best RMS focus. Aberrated or coupled bundles need not share exact principal planes.',
                **({'sampler':'entrance_projection','sampling_qualified':None} if preview else {})}
    finally:prepared.close()
