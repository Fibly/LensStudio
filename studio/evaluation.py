"""Operation-owned optics reused across compatible measurement families."""
import numpy as np
import copy
import os


class EvaluationContext:
    def __init__(self, cancel=None, *, batch_conditions=None):
        self.cancel = cancel
        self.batch_conditions = os.environ.get('LENSSTUDIO_EVALUATION_BATCH') == '1' if batch_conditions is None else bool(batch_conditions)
        self.optics = {}
        self.geometries = {}
        self.identities = {}
        self.launches = {}
        self.pupil_launches = {}
        self.traces = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        for prepared in self.optics.values():
            prepared.close()
        self.optics.clear()
        self.geometries.clear()
        self.identities.clear()
        self.launches.clear()
        self.pupil_launches.clear()
        self.traces.clear()

    def prepared(self, project, distance):
        from .fingerprints import computational_document, fingerprint
        from .optics import PreparedOptics
        document = computational_document(project)
        # These select measurements, not geometry, media or transport behavior.
        for name in ('fields', 'wavelength_weights'):
            document['analysis'].pop(name, None)
        for name in ('optimization', 'jitter', 'tolerancing'):
            document.pop(name, None)
        document.pop('wavelengths', None)
        key = (fingerprint(document), float(distance))
        if key not in self.optics:
            geometry = dict(document)
            # Pickups can turn an apparent plane edit into an optical edit.
            # Preserve its full identity until validation has resolved those
            # relationships; ordinary plane edits can share physical packing.
            if not project.links and not project.parameter_rules:
                for name in ('sensor_distance', 'sensor_offset', 'sensor_width', 'sensor_height'):
                    geometry.pop(name, None)
            geometry_key = (fingerprint(geometry), float(distance))
            if geometry_key in self.geometries:
                from .physical_models import thermal_project, validate_models
                p = project.clone()
                p.validate()
                validate_models(p, p.wavelengths)
                # Sensor changes share immutable physical packing and pupil
                # topology, while retaining their own image-plane snapshot.
                prepared = copy.copy(self.geometries[geometry_key])
                prepared.p = thermal_project(p)
                prepared.owns_gpu = False
                prepared._trace_backends = set()
            else:
                prepared = PreparedOptics(project, distance=distance)
                self.geometries[geometry_key] = prepared
            prepared.cancel = self.cancel
            self.optics[key] = prepared
            self.identities[id(prepared)] = geometry_key
        return self.optics[key]

    def launch(self, project, field, distance, grid, wavelength, prepared):
        from .optics import launch_bundle, field_xy
        key = (self.identities[id(prepared)], tuple(field_xy(field)), int(grid), float(wavelength))
        if key not in self.launches:
            self.launches[key] = launch_bundle(project, field, distance, grid, wavelength, prepared)
            for array in self.launches[key]:
                if isinstance(array, np.ndarray):
                    array.setflags(write=False)
        return self.launches[key]

    def pupil_launch(self, project, field, distance, grid, wavelength, prepared):
        from .optics import field_xy
        from .pupil_launch import scientific_launch
        key=(self.identities[id(prepared)],tuple(field_xy(field)),int(grid),float(wavelength))
        if key not in self.pupil_launches:
            self.pupil_launches[key]=scientific_launch(project,field,distance,grid,wavelength,prepared)
        return self.pupil_launches[key]

    def trace(self, prepared, origins, directions, wavelength, *, image=True, exit_only=False):
        from .optics import image_coordinate
        plane=('unprojected',) if image is False else ('plane',image_coordinate(prepared.p,image))
        key = (self.identities[id(prepared)], id(origins), id(directions), float(wavelength),
               plane, bool(exit_only))
        cacheable = not origins.flags.writeable and not directions.flags.writeable
        if cacheable and key in self.traces:
            rays, jones, stokes, backend = self.traces[key]
            if jones is not None:
                prepared.last_jones, prepared.last_stokes = jones, stokes
            prepared.record_trace_backend(backend)
            return rays
        rays = prepared.trace(origins, directions, wavelength, image=image, exit_only=exit_only)
        if cacheable:
            rays.setflags(write=False)
            self.traces[key] = (rays, getattr(prepared, 'last_jones', None), getattr(prepared, 'last_stokes', None), prepared.backend)
        return rays

    def trace_many(self, prepared, bundles, *, max_rays=4096):
        """Bounded, ordered condition batches; Jitter proposal feedback stays scalar."""
        if max_rays < 1:raise ValueError('Ray batch capacity must be positive')
        output = [None] * len(bundles)
        for wavelength in dict.fromkeys(w for _, _, w in bundles):
            indices = [i for i, (_, _, w) in enumerate(bundles) if w == wavelength]
            batch, size = [], 0
            def flush():
                if not batch:return
                origins = np.concatenate([bundles[i][0] for i in batch])
                directions = np.concatenate([bundles[i][1] for i in batch])
                rays = prepared.trace(origins, directions, wavelength)
                jones, stokes = getattr(prepared, 'last_jones', None), getattr(prepared, 'last_stokes', None)
                begin = 0
                for i in batch:
                    o, d, _ = bundles[i]
                    end = begin + len(o)
                    part = rays[begin:end]
                    part.setflags(write=False)
                    key = (self.identities[id(prepared)], id(o), id(d), float(wavelength), ('plane',prepared.p.image_plane()), False)
                    self.traces[key] = (part, jones[begin:end] if jones is not None else None,
                                        stokes[begin:end] if stokes is not None else None, prepared.backend)
                    output[i] = part
                    begin = end
            for i in indices:
                if self.cancel is not None and self.cancel.is_set():raise InterruptedError('Condition batching cancelled')
                rays = len(bundles[i][0])
                if rays > max_rays:
                    flush();batch, size = [], 0
                    output[i] = self.trace(prepared, *bundles[i][:2], wavelength)
                    continue
                if batch and size + rays > max_rays:
                    flush();batch, size = [], 0
                batch.append(i);size += rays
            flush()
        return output
