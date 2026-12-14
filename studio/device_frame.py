"""GPU frame dispatch. The host packs the prescription and scene and reads back the finished image."""
import ctypes as ct
from pathlib import Path

import numpy as np

from . import chart, optics
from .barrel import packed_barrel
from .bokeh import light_grid, packed_grid
from .bokeh_beam import _RearDomain
from .optical_layout import ABI_VERSION
from .physical_models import physical_data
from .render import DeviceError, NumericalError, reflection_paths, spectral_weights

KINDS = ('Focus chart', 'Depth study', 'Bokeh lights', 'Flare bench')


class Frame(ct.Structure):
    """Mirror device_frame::Input in native/device_frame.h."""
    _fields_ = (
        [(key, ct.c_int) for key in 'width height kind bands count layers flags bcount samples paths cw ch'.split()]
        + [(key, ct.c_double) for key in 'sw sh z distance chart_width cx cy radius bottom top'.split()]
        + [(key, ct.c_double) for key in 'front_x front_y front_radius front_bottom front_top'.split()]
        + [('rings', ct.c_int), ('emitters', ct.c_int), ('reference_band', ct.c_int), ('hemisphere', ct.c_int)]
        + [('light', ct.c_double * 3), ('grid', ct.c_double * 14), ('settings', ct.c_double * 10)]
        + [(key, ct.c_void_p) for key in 'surfaces models spectrum barrel chart orders focused'.split()]
    )


def _rectangles(frame):
    if frame.kind == 0:
        hx = frame.chart_width / 2
        boxes = [(0., 0., -frame.distance, hx, hx * frame.ch / frame.cw)]
    elif frame.kind == 1:
        boxes = [((j - 2) * 65., 0., -frame.distance * (.55 + .25 * j), 22., 100.) for j in range(5)]
    else:
        radius, spacing = frame.grid[12:]
        boxes = [(j * spacing, k * spacing, 0., radius, radius) for j in range(-3, 4) for k in range(-2, 3)]
    vertices = []
    for x, y, z, hx, hy in boxes:
        for u, v in ((-1, -1), (1, -1), (1, 1), (-1, -1), (1, 1), (-1, 1)):
            vertices.append((x + u * hx, y + v * hy, z))
    return np.ascontiguousarray(vertices, np.float32)


class DeviceFrames:
    def __init__(self, lib):
        if (lib.scene_abi_version() != ABI_VERSION or not hasattr(lib.library, 'device_frame_size')
                or lib.device_frame_size() != ct.sizeof(Frame) or not hasattr(lib.library, 'device_frame_gpu')):
            raise DeviceError('GPU frame renderer is out of date. Rebuild the CUDA engines.')
        ptr = ct.c_void_p
        lib.scene_create.argtypes = [ptr, ct.c_int, ct.c_char_p]
        lib.scene_create.restype = ptr
        lib.scene_destroy.argtypes = [ptr]
        lib.scene_destroy.restype = None
        lib.scene_error.restype = ct.c_char_p
        lib.device_frame_gpu.argtypes = [ptr, ct.POINTER(Frame), ptr, ptr, ptr, ptr]
        lib.device_frame_gpu.restype = ct.c_int
        self.lib = lib
        # The flag occupies former alignment padding, so sizeof alone cannot
        # distinguish an older renderer that would silently clip the sample domain.
        self.hemisphere = (hasattr(lib.library, 'device_frame_hemisphere')
                           and lib.device_frame_hemisphere() == 1)
        self.motion_flares = (hasattr(lib.library, 'device_flare_motion_min_samples')
                              and lib.device_flare_motion_min_samples() == 8)
        self.motion_orders = None
        self.texture = None
        self.handle = None
        self.key = None

    def close(self):
        self.motion_orders = None
        if self.handle:
            self.lib.scene_destroy(self.handle)
            self.handle = self.key = self.texture = None

    def scene(self, frame, texture):
        if frame.kind == 3:
            return None
        vertices = _rectangles(frame)
        key = vertices.tobytes()
        if self.key != key or self.texture is not texture or (texture is not None and texture.flags.writeable):
            ptx = str(Path(__file__).with_name('query.ptx')).encode()
            handle = self.lib.scene_create(vertices.ctypes.data, len(vertices), ptx)
            if not handle:
                raise DeviceError('OptiX scene creation failed. ' + self.lib.scene_error().decode(errors='replace'))
            self.close()
            self.handle, self.key, self.texture = handle, key, texture
        return self.handle

    def _flare_orders(self, prepared):
        p = prepared.project
        paths = prepared.selected
        if paths is None:
            order = int(p.preview.get('reflection_order', 2))
            limit = int(p.preview.get('path_budget', 2048))
            if prepared.motion:
                # Only the indices of reflecting interfaces affect enumeration.
                # Retain one launch table, never ray states or measured powers.
                key = (tuple(s.kind == 'stop' for s in p.surfaces), order, limit)
                cached = self.motion_orders
                if cached is not None and cached[0] == key:
                    return cached[1], cached[2]
            paths = reflection_paths(p, order, limit)
        if not paths:
            raise ValueError('This lens has no reflection paths to render')
        orders = np.zeros((len(paths), 9), np.int32)
        for row, path in zip(orders, paths):
            row[0], row[1:1 + len(path)] = len(path), path
        if prepared.motion and prepared.selected is None:
            orders.setflags(write=False)
            self.motion_orders = key, paths, orders
        return paths, orders

    def render(self, prepared, cancel, scene=None, samples=None):
        p = prepared.project
        f = Frame()
        f.width, f.height = prepared.width, prepared.height
        f.kind = 4 if scene is not None else KINDS.index(p.preview['scene'])
        f.sw, f.sh, f.z = p.sensor_width, p.sensor_height, p.image_plane()
        f.bands, f.count = len(p.wavelengths), len(p.surfaces)
        surfaces = np.ascontiguousarray(optics.packed_bands(p, p.wavelengths), float)
        models = []
        for wavelength in p.wavelengths:
            meta, layers, flags, source = physical_data(p, wavelength, endpoint=f.kind != 3)
            if models and (len(layers) != f.layers or flags != f.flags):
                raise ValueError('All spectral bands must share the same coating layer layout')
            f.layers, f.flags = len(layers), flags
            models.append(np.concatenate([meta.ravel(), layers.ravel(), source]))
        models = np.ascontiguousarray(models, float)
        spectrum = np.ascontiguousarray(np.c_[p.wavelengths, spectral_weights(p.wavelengths) / f.bands], float)
        barrel = packed_barrel(p)
        f.surfaces, f.models = surfaces.ctypes.data, models.ctypes.data
        f.spectrum, f.barrel, f.bcount = spectrum.ctypes.data, barrel.ctypes.data, len(barrel)
        draft = prepared.quality == 'draft'
        fast = prepared.quality != 'regular'
        texture = None
        paths = []
        f.rings = 1
        if f.kind == 3:
            paths, orders = self._flare_orders(prepared)
            f.paths, f.orders = len(paths), orders.ctypes.data
            f.radius = p.surfaces[0].aperture
            f.bottom = p.positions()[0] - max(20., f.radius)
            direction = np.array([p.preview.get('light_x', .1), p.preview.get('light_y', .05), 1.])
            f.light[:] = direction / np.linalg.norm(direction)
            reference = p.analysis.get('reference_wavelength', p.wavelengths[0])
            f.reference_band = int(np.argmin(abs(spectrum[:, 0] - reference)))
            f.samples = 1
            # Path count grows quadratically with the number of interfaces.
            # Keep isolated ghosts and the corresponding complete render on
            # the same quadrature by sizing from the lens, not the selection.
            edge = max(f.width, f.height)
            long_lens = f.count >= 21
            if draft and prepared.motion and self.motion_flares:
                f.rings = 1  # Reserved for uncached editor motion.
                f.samples = 8 if f.flags & 3 and f.paths >= 500 else 32
            elif draft:
                f.rings = (4 if edge <= 112 else 6) if long_lens and edge <= 150 else 8
            elif fast and long_lens and edge <= 640:
                f.rings = 24 if edge <= 320 else 32
            else:
                f.rings = 48 if fast else 96
        else:
            f.distance = float(p.preview['distance'])
            if not np.isfinite(f.distance) or f.distance <= 0:
                raise ValueError('Choose a finite positive subject distance')
            rear = surfaces[0, -1:]
            if p.surfaces[-1].aperture_unbounded:
                if not self.hemisphere:
                    raise DeviceError('Update the CUDA renderer to preview lenses with an unspecified rear diameter.')
                # The importer's nominal radius sets only the sampling density.
                # Keep the actual optical surface unbounded for intersection tests.
                f.hemisphere = 1
                f.cx, f.cy, f.top = rear[0, 22:25]
                if f.z <= f.top:
                    raise ValueError('Place the sensor behind the rear lens vertex')
                f.radius = p.surfaces[-1].aperture
            else:
                domain = _RearDomain(rear)
                if not domain.bounded or f.z <= domain.top:
                    raise ValueError('Place the sensor behind the bounded rear lens surface')
                f.cx, f.cy = domain.centre[:2]
                f.radius, f.bottom, f.top = domain.radius, domain.bottom, domain.top
            # Small previews cover more of the scene in each pixel. Spend the
            # spare ray budget on subpixel detail in powers of two for Sobol.
            pixels = f.width * f.height
            fast_samples = 1 << max(8, min(13, (20_000_000 // pixels).bit_length() - 1))
            f.samples = 4 if draft else fast_samples if fast else 16384
            if f.kind == 4:
                if scene.closed or not scene.handle:
                    raise DeviceError('OptiX mesh unavailable. ' + (scene.backend_reason or 'Reload the subject.'))
                v = p.preview
                f.settings[:] = (v.get('subject_x', 0), v.get('subject_y', 0), -f.distance,
                                 v.get('subject_scale', 1), np.deg2rad(v.get('subject_rotation_y', 0)),
                                 v.get('environment_strength', .15), v.get('light_intensity', .85),
                                 v.get('light_x', .1), v.get('light_y', .05), 1.)
                if not np.isfinite(f.settings[:]).all() or f.settings[3] <= 0:
                    raise ValueError('Invalid scene pose or light settings')
                f.samples = (samples + f.bands - 1) // f.bands
            elif f.kind == 0:
                texture = np.ascontiguousarray(chart.pixels(), np.float32)
                f.ch, f.cw = texture.shape[:2]
                f.chart_width = chart.width_mm(p)
                f.chart = texture.ctypes.data
            elif f.kind == 2:
                from .native_bokeh import front_domain
                f.grid[:] = packed_grid(p)
                f.front_bottom, center, f.front_radius, _, f.front_top = front_domain(surfaces[0, :1])
                f.front_x, f.front_y = center[:2]
                positions, _, basis, radius = light_grid(p)
                if positions[:, 2].max() + radius * np.linalg.norm(basis[:2, 2]) >= f.front_bottom:
                    raise ValueError('Move the light grid in front of the lens by increasing subject distance')
                # Overlapping lights require first-hit visibility for the entire grid.
                if 2 * radius <= f.grid[13]:
                    f.emitters = 1 if draft else 2 if fast else 4
                    f.paths = 105 * f.emitters ** 2
                    f.rings = 8 if draft else 16 if fast else 24
                    f.samples = 4 if draft else min(2048, fast_samples // 2) if fast else 4096
        image = np.empty((f.height, f.width, 3))
        rows = np.empty((f.paths + 1, 11))
        stats = np.empty(2, np.uint64)
        callback = ct.CFUNCTYPE(ct.c_int)(lambda: int(cancel is not None and cancel.is_set()))
        handle = self.scene(f, texture) if scene is None else scene.handle
        code = self.lib.device_frame_gpu(handle, ct.byref(f), image.ctypes.data, rows.ctypes.data,
                                         stats.ctypes.data, callback)
        if code == 600 or (cancel is not None and cancel.is_set()):
            raise InterruptedError('Frame cancelled')
        if code:
            raise DeviceError('GPU rendering failed. ' + self.lib.scene_error().decode(errors='replace'))
        if not np.isfinite(image).all() or np.any(image < 0):
            raise NumericalError('The GPU returned invalid irradiance')
        report = _report(f, image, paths, rows, stats)
        if f.kind == 3:
            power, x, y, valid, lost = rows[-1, :5]
            source = {'status': 'numerical_failure' if lost else 'blocked', 'valid_rays': int(valid),
                      'wavelength_um': float(spectrum[f.reference_band, 0]),
                      'method': 'GPU direct-ray centroid at the nearest rendered reference wavelength'}
            if power > 0 and not lost:
                source['sensor_xy_mm'] = [float(x / power), float(y / power)]
                inside = abs(x / power) <= f.sw / 2 and abs(y / power) <= f.sh / 2
                source['status'] = 'on_sensor' if inside else 'off_sensor'
            report['source'] = source
            report['diagnostic_rays'] = 1024
        return image, report


def _report(f, image, paths, rows, stats):
    energy = (image.sum((0, 1)) * (f.sw * f.sh / (f.width * f.height))).tolist()
    unknown = int(stats[0])
    report = {
        'backend': 'CUDA' if f.kind == 3 else 'CUDA / OptiX',
        'estimator': 'device_area_flare' if f.kind == 3 else 'device_pixel_box',
        'pixel_response': 'box (pixel-area average)', 'energy': energy,
        'energy_interval': {'lower': energy, 'upper': None if unknown else energy, 'closed': not unknown,
                            'scope': 'sampled transport only, excludes quadrature error'},
        'unresolved': {'unknown_transport': unknown}, 'model_warnings': [],
        'numerical_qualified': not unknown, 'qualified': False, 'sampling_qualified': None,
        'physical_validation': 'unverified', 'intensity_units': 'relative_irradiance',
    }
    report['traced_rays'] = 0
    if f.kind == 3 and f.rings == 1:
        report.update(estimator='device_motion_flare', pupil_samples=f.samples,
                      traced_rays=f.paths * f.bands * f.samples, pixel_response='filtered ellipse')
    elif f.paths:
        report['traced_rays'] = f.paths * f.bands * (f.rings + 1) * 6 * f.rings + int(stats[1])
        report['bisection_rays'] = int(stats[1])
        report['rings'] = f.rings
    if f.kind == 3:
        report['paths'] = len(paths)
        report['per_path'] = []
        for path, row in zip(paths, rows.tolist()):
            power = row[0]+row[1]+row[2]
            centroid = None if not power else [(0.5 - row[3] / power / f.width) * f.sw,
                                               (row[4] / power / f.height - 0.5) * f.sh]
            bounds = None if not power else [(0.5 - row[7] / f.width) * f.sw, (row[6] / f.width - 0.5) * f.sw,
                                              (0.5 - row[8] / f.height) * f.sh, (row[9] / f.height - 0.5) * f.sh]
            report['per_path'].append({'path': list(path), 'energy': row[:3], 'centroid_mm': centroid,
                                       'bounds_mm': bounds, 'valid_rays': int(row[5]),
                                       'unknown_launch_fraction': None if row[10] else 0.})
    else:
        if f.hemisphere:
            report['domain'] = 'sensor-facing hemisphere'
        scale = max(1, int(rows[-1, 0])) if f.emitters else 1
        samples = min(256, f.samples) if scale > 1 else f.samples
        width, height = (f.width + scale - 1) // scale, (f.height + scale - 1) // scale
        report['samples_per_pixel_per_band'] = samples
        report['optix_queries'] = width * height * f.bands * samples
        report['traced_rays'] += report['optix_queries']
        if f.emitters:
            report['estimator'] = 'device_area_lights'
            report['camera_grid'] = [width, height]
            report['reduced_surround'] = scale > 1
            cells = 3 * f.emitters ** 2
            report['cells_per_light'] = cells
            skipped = int(rows[:-1, 5].sum())
            report['camera_light_bands'] = skipped // cells
            report['pilot_rays'] = 35 * f.bands * 256
            report['traced_rays'] += report['pilot_rays'] - skipped * (f.rings + 1) * 6 * f.rings
    return report
