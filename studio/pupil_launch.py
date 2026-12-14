"""Explicit scientific pupil contributions, with complete exclusion evidence."""
from dataclasses import dataclass
import time

import numpy as np


@dataclass(frozen=True)
class PupilLaunch:
    targets: np.ndarray
    origins: np.ndarray
    directions: np.ndarray
    phase: np.ndarray
    active: np.ndarray
    traced_origins: np.ndarray
    traced_directions: np.ndarray
    certificates: dict

    def trace(self,prepared,wavelength,*,image=True,exit_only=False,context=None):
        """Trace real launches only; proved absent samples have exactly zero power."""
        if prepared.cancel is not None and prepared.cancel.is_set():raise InterruptedError('Optical work cancelled')
        count=len(self.targets)
        if self.active.all():
            return (prepared.trace(self.origins,self.directions,wavelength,image=image,exit_only=exit_only) if context is None else
                    context.trace(prepared,self.origins,self.directions,wavelength,image=image,exit_only=exit_only))
        output=np.zeros((count,9))
        if self.active.any():
            rays=(prepared.trace(self.traced_origins,self.traced_directions,wavelength,image=image,exit_only=exit_only) if context is None else
                  context.trace(prepared,self.traced_origins,self.traced_directions,wavelength,image=image,exit_only=exit_only))
            output[self.active]=rays
        from .physical_models import weighting_enabled
        if weighting_enabled(prepared.p):
            jones=np.zeros((count,2,2),complex);stokes=np.zeros((count,4))
            if self.active.any():jones[self.active]=prepared.last_jones;stokes[self.active]=prepared.last_stokes
            prepared.last_jones=jones;prepared.last_stokes=stokes
        return output


def scientific_launch(p,field,distance,n,wavelength,prepared,*,xy=None):
    from .optics import pupil,stop_index,_launch_failure
    from .path_solver import certify_forward_absence
    if distance<=0 or np.isnan(distance):raise ValueError('Subject distance must be positive or infinity')
    if xy is None:xy=pupil(n,prepared.p.surfaces[stop_index(prepared.p)].aperture*.995)
    xy=np.array(xy,dtype=float,order='C',copy=True)
    aimed=prepared.aim(xy,field,distance,wavelength);active=aimed[:,7]==0
    absent=np.zeros(len(xy),bool);certificates={}
    if not active.all() and np.isfinite(distance):
        surfaces,source,_,_=prepared.aim_source(field,distance,wavelength)
        deadline=time.monotonic()+.5
        for index in np.flatnonzero(~active):
            remaining=deadline-time.monotonic()
            if remaining<=0:break
            proof=certify_forward_absence(surfaces,source,xy[index],stop_index(prepared.p),prepared.cancel,time_budget=min(.05,remaining))
            if proof['classification']=='certified_absent' and proof['coverage_complete'] and proof['remaining_boxes']==0:
                absent[index]=True;certificates[int(index)]=proof
    unknown=~active&~absent
    if unknown.any():
        error=_launch_failure(p,field,distance,wavelength,prepared,xy,unknown)
        error.diagnostics['certified_absent_targets_mm']=xy[absent]
        error.diagnostics['absence_certificates']=certificates
        raise error
    origins=aimed[:,:3].copy();directions=aimed[:,3:6].copy();phase=aimed[:,6].copy()
    # Inactive placeholders are never passed to a transport kernel. They preserve
    # sample/area indexing; consumers use this explicit contribution mask.
    origins[absent]=0.;directions[absent]=0.;phase[absent]=0.
    traced_origins=origins if active.all() else np.ascontiguousarray(origins[active])
    traced_directions=directions if active.all() else np.ascontiguousarray(directions[active])
    for array in (xy,origins,directions,phase,active,traced_origins,traced_directions):array.setflags(write=False)
    return PupilLaunch(xy,origins,directions,phase,active,traced_origins,traced_directions,certificates)
