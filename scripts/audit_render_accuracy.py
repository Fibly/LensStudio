"""Accuracy and timing audit of Fast and regular rendering. Measurement only.

Lens cases compare the Fast footprint estimate with the regular sampled
render at the same resolution, wavelengths and raw linear units. Flare cases
compare every enumerated reflection path, in each mode, with a direct point
integration over the complete launch disk through the same native transport.

The point reference is an independent *integration* estimator. It shares the
optical transport and physical models with the renderers, so it can expose
mesh, quadrature and reconstruction error; it is not optical ground truth.
No regular result is treated as ground truth either: every comparison reports
raw differences, replicate uncertainty and unresolved numerical status.

Rays whose transport did not resolve (statuses other than valid, clipped,
no intersection, TIR or barrel clipped) are unknown. They are neither counted
as lost power nor as black: the reference reports an energy interval whose
upper bound adds their launch measure (passive optics transmit at most the
launched power).

Accuracy runs (``run``) and timing runs (``timing``) are separate, so
diagnostic tracing never distorts a timing. Runs are resumable: each unit of
work is stored under its own key, which includes the source, binary and
runtime identity; a directory created by different code is refused.
"""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

STATUS_NAMES = ('valid', 'clipped', 'no_intersection', 'invalid_domain', 'backward', 'singular',
                'nonconvergence', 'tir', 'invalid_image', 'path', 'aim_path', 'barrel_clipped', 'aim_ambiguous')
# The same resolved physical outcomes as studio.render.ray_count_summary.
RESOLVED_LOSS = (1, 2, 7, 11)
MESH_CLASSES = ('all_valid', 'mixed', 'all_invalid', 'outside_mesh')
DROPPED_CLASSES = ('mixed', 'all_invalid', 'outside_mesh')
REGIONS = (4, 4)
DEFAULT_MAX_MIB = 256


# ----------------------------------------------------------------- statuses

def classify_status(status, valid, corrupt=None):
    """Valid transmitted rays, resolved physical losses, and unknown outcomes.

    Only a consistent pair is resolved: a transmitted flag with status 0, or no
    transmitted flag with a physical-loss status. Contradictions (a transmitted
    flag with any nonzero status, status 0 without a transmitted ray) and rays
    marked corrupt are unknown: neither power nor known loss.
    """
    status = np.asarray(status).astype(int)
    flag = np.asarray(valid, bool)
    clean = np.ones(status.shape, bool) if corrupt is None else ~np.asarray(corrupt, bool)
    valid = flag & (status == 0) & clean
    loss = ~flag & np.isin(status, RESOLVED_LOSS) & clean
    return valid, loss, ~valid & ~loss


# ------------------------------------------------------------------- metrics

def channel_energy(image, sensor_width, sensor_height):
    """Integral of an irradiance image over the sensor, per channel."""
    height, width = image.shape[:2]
    return np.asarray(image, float).sum((0, 1)) * sensor_width * sensor_height / (width * height)


def region_sums(image, rows=REGIONS[0], cols=REGIONS[1]):
    image = np.asarray(image, float)
    row_parts = np.array_split(np.arange(image.shape[0]), rows)
    col_parts = np.array_split(np.arange(image.shape[1]), cols)
    return np.array([[image[r[0]:r[-1] + 1, c[0]:c[-1] + 1].sum((0, 1)) for c in col_parts] for r in row_parts])


def replicate_stats(values):
    values = np.asarray(values, float)
    return values.mean(0), values.std(0, ddof=1) / np.sqrt(len(values))


def z_score(value, reference, reference_se, value_se):
    scale = float(np.hypot(reference_se, value_se))
    return None if scale <= 0 or not np.isfinite(scale) else float((value - reference) / scale)


def l1_difference(a, b):
    return float(np.abs(np.asarray(a, float) - np.asarray(b, float)).sum())


def half_split_floor(a, b):
    """Expected L1 noise of the full mean, from two independent half means.

    A - B has twice the standard deviation of the full mean's noise, so the
    full mean's expected absolute noise is half the half-split difference.
    """
    return .5 * l1_difference(a, b)


def image_moments(image, sensor_width, sensor_height):
    """Energy-weighted centroid and covariance in sensor millimetres.

    Coordinates follow the renderers: column i is centred at
    x = (1/2 - (i + 1/2)/W) w and row j at y = ((j + 1/2)/H - 1/2) h.
    """
    weight = np.asarray(image, float).sum(2)
    height, width = weight.shape
    total = weight.sum()
    if total <= 0:
        return {'energy': 0., 'centroid_mm': None, 'covariance_mm2': None, 'sizes_mm': None}
    x = (.5 - (np.arange(width) + .5) / width) * sensor_width
    y = ((np.arange(height) + .5) / height - .5) * sensor_height
    wx = weight.sum(0) / total
    wy = weight.sum(1) / total
    cx, cy = float(wx @ x), float(wy @ y)
    dx, dy = x - cx, y - cy
    xx = float(wx @ (dx * dx))
    yy = float(wy @ (dy * dy))
    xy = float(dy @ weight @ dx / total)
    covariance = [[xx, xy], [xy, yy]]
    sizes = np.sqrt(np.maximum(np.linalg.eigvalsh(np.array(covariance)), 0))
    return {'energy': float(total), 'centroid_mm': [cx, cy], 'covariance_mm2': covariance,
            'sizes_mm': sizes[::-1].tolist()}


def smoothed(image, sigma=1.):
    from scipy.ndimage import gaussian_filter
    return gaussian_filter(np.asarray(image, float), sigma=(sigma, sigma, 0), mode='constant')


def relative(value, reference):
    value = np.asarray(value, float)
    reference = np.asarray(reference, float)
    with np.errstate(divide='ignore', invalid='ignore'):
        result = np.where(reference != 0, (value - reference) / np.abs(reference), np.nan)
    return result


def jsonable(value):
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return jsonable(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


# ------------------------------------------------------------------ identity

def _digest_files(paths):
    h = hashlib.sha256()
    for path in sorted(paths):
        h.update(str(path.relative_to(ROOT)).replace('\\', '/').encode())
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def _git(*args):
    try:
        return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def identity():
    """Source, binary and runtime identity. Units from other identities are never reused."""
    import scipy
    studio = [p for p in (ROOT / 'studio').rglob('*.py') if '__pycache__' not in p.parts]
    native = [p for p in (ROOT / 'native').iterdir() if p.is_file()]
    binaries = [p for pattern in ('_core*.pyd', '*.dll', '*.ptx') for p in (ROOT / 'studio').glob(pattern)]
    data = {
        'studio_source': _digest_files(studio),
        'native_source': _digest_files(native),
        'binaries': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(binaries)},
        'audit_script': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'python': sys.version.split()[0], 'numpy': np.__version__, 'scipy': scipy.__version__,
        'platform': platform.platform(),
    }
    data['digest'] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    data['git_head'] = _git('rev-parse', 'HEAD')
    data['git_dirty'] = _git('status', '--porcelain', '--', 'studio', 'native', 'scripts/audit_render_accuracy.py')
    return data


def device_description(gpu):
    if gpu is None:
        return 'cpu'
    query = None
    try:
        query = subprocess.run(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'],
                               capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return 'cuda:' + (query or 'unknown device')


# ------------------------------------------------------------------- storage

class Store:
    """Resumable units and bounded output under one explicit directory."""

    def __init__(self, root, identity, max_bytes=DEFAULT_MAX_MIB << 20):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.identity = identity
        self.max_bytes = int(max_bytes)
        self.computed = self.reused = 0
        self.skipped = []
        manifest = self.root / 'manifest.json'
        if manifest.exists():
            recorded = json.loads(manifest.read_text(encoding='utf8'))['identity']
            if recorded.get('digest') != identity.get('digest'):
                raise SystemExit(f'{self.root} holds results from a different source/binary/runtime identity '
                                 f'({recorded.get("digest")}); choose a new output directory')
        else:
            self._bounded_write(manifest, json.dumps({'identity': identity}, indent=2).encode())

    def written_bytes(self):
        return sum(p.stat().st_size for p in self.root.rglob('*') if p.is_file())

    def fits(self, path, size):
        """Whether the retained output stays within the budget after writing
        size bytes to path; an overwritten file's old size is released."""
        old = path.stat().st_size if path.exists() else 0
        return self.written_bytes() - old + size <= self.max_bytes

    def _bounded_write(self, path, data):
        if not self.fits(path, len(data)):
            raise SystemExit(f'Writing {path.name} would exceed the {self.max_bytes:,}-byte output budget. '
                             'Completed units and the previous file are kept; stop and retire output or resume '
                             'with a larger --max-output-mib')
        self._write(path, data)

    def _write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.tmp')
        temporary.write_bytes(data)
        os.replace(temporary, path)

    @staticmethod
    def _encode(arrays, meta):
        import io
        buffer = io.BytesIO()
        payload = {k: np.asarray(v) for k, v in arrays.items()}
        payload['__meta__'] = np.frombuffer(json.dumps(jsonable(meta)).encode(), np.uint8)
        np.savez_compressed(buffer, **payload)
        return buffer.getvalue()

    def key(self, case, params):
        text = json.dumps({'identity': self.identity['digest'], 'case': case, **jsonable(params)}, sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:32]

    def load(self, case, params):
        path = self.root / 'units' / case / (self.key(case, params) + '.npz')
        if not path.exists():
            return None
        with np.load(path, allow_pickle=False) as data:
            arrays = {k: data[k] for k in data.files if k != '__meta__'}
            meta = json.loads(data['__meta__'].tobytes().decode())
        return arrays, meta

    def unit(self, case, params, compute):
        path = self.root / 'units' / case / (self.key(case, params) + '.npz')
        stored = self.load(case, params)
        if stored is not None:
            self.reused += 1
            return stored
        arrays, meta = compute()
        self._bounded_write(path, self._encode(arrays, meta))
        self.computed += 1
        return arrays, meta

    def save_images(self, case, name, arrays):
        """Representative linear images; skipped (and recorded) beyond the budget."""
        data = self._encode({k: np.asarray(v, np.float32) for k, v in arrays.items()}, {'units': 'linear'})
        path = self.root / 'images' / case / (name + '.npz')
        if not self.fits(path, len(data)):
            self.skipped.append({'case': case, 'name': name, 'reason': 'output budget'})
            return None
        self._write(path, data)
        return str(path.relative_to(self.root))

    def write_json(self, name, value):
        self._bounded_write(self.root / name, json.dumps(jsonable(value), indent=1).encode())


# ------------------------------------------------------------------- cases

def _case_table():
    def decenter(p):
        p.surfaces[0].decenter = [3., 0., 0.]

    def defocus(p):
        p.sensor_distance += 2.

    def oblique(p):
        decenter(p)
        p.preview.update(light_x=.25, light_y=.12)
    return {
        'singlet_chart': ('lens', 'Studio singlet', 'Focus chart', None),
        'gauss_chart': ('lens', 'Double Gauss study', 'Focus chart', None),
        'gauss_clipped_chart': ('lens', 'Double Gauss study', 'Focus chart', decenter),
        'gauss_bokeh': ('lens', 'Double Gauss study', 'Bokeh lights', defocus),
        'anamorphic_rotated_chart': ('lens', 'Counterrotating anamorphic study', 'Focus chart', None),
        'singlet_flare': ('flare', 'Studio singlet', 'Flare bench', None),
        'gauss_flare': ('flare', 'Double Gauss study', 'Flare bench', None),
        'gauss_clipped_flare': ('flare', 'Double Gauss study', 'Flare bench', oblique),
        'anamorphic_rotated_flare': ('flare', 'Counterrotating anamorphic study', 'Flare bench', None),
    }


CASES = tuple(_case_table())


def build_case(name):
    from studio.model import example
    kind, lens, scene, modify = _case_table()[name]
    p = example(lens)
    p.preview.update(scene=scene)
    if modify:
        modify(p)
    return kind, p


def input_digest(p):
    """Computational inputs with generated surface ids replaced by surface positions.

    example() assigns fresh ids, so the raw document would never match on resume.
    """
    from studio.fingerprints import computational_document, fingerprint
    names = {s.uid: f'#surface{i}' for i, s in enumerate(p.surfaces)}

    def canonical(value):
        if isinstance(value, dict):
            return {names.get(k, k): canonical(v) for k, v in value.items()}
        if isinstance(value, list):
            return [canonical(v) for v in value]
        return names.get(value, value) if isinstance(value, str) else value
    return fingerprint(canonical(computational_document(p, scene=True)))


# ----------------------------------------------------------- flare reference

def launch_geometry(p):
    """Incident disk radius, launch plane and source direction of the flare renderers."""
    radius = p.surfaces[0].aperture
    z = p.positions()[0] - max(20, radius)
    direction = np.array([p.preview.get('light_x', .1), p.preview.get('light_y', .05), 1.])
    return radius, z, direction / np.linalg.norm(direction)


def disk_points(count, radius, seed):
    """Scrambled Sobol points, uniform over the complete disk (area measure)."""
    if count < 2 or count & (count - 1):
        raise ValueError('Point samples must be a power of two')
    from scipy.stats import qmc
    u = qmc.Sobol(2, scramble=True, seed=seed).random_base2(int(np.log2(count)))
    angle = 2 * np.pi * u[:, 0]
    rho = radius * np.sqrt(u[:, 1])
    return np.column_stack([rho * np.cos(angle), rho * np.sin(angle)])


def reference_seed(seed, replicate):
    """Replayable reference scramble in a namespace separate from regular passes.

    Regular flare uses small consecutive pass indices. Reserve the upper half
    of the 32-bit seed space for the audit; SeedSequence mixes the experiment
    seed and replicate without sharing the regular pass scrambles.
    """
    mixed = np.random.SeedSequence([0x524546, seed, replicate]).generate_state(1)[0]
    return int(mixed) | 0x80000000


def trace_points(p, s, origins, direction, path, wavelength, gpu=None):
    """The renderers' own path transport: native system_trace, or the CUDA flare vertex trace."""
    if gpu is not None:
        nodes = np.zeros((len(origins), 9), np.int32)
        nodes[:, 0] = len(path)
        nodes[:, 1:len(path) + 1] = path
        return gpu.flare_vertices(p, origins, nodes, wavelength, 'cuda')
    from studio import optics
    directions = np.ascontiguousarray(np.tile(direction, (len(origins), 1)))
    return optics.system_trace(p, s, np.ascontiguousarray(origins), directions, p.image_plane(),
                               path=list(path), wavelength=wavelength)[0]


def _ray_outcomes(rays):
    """Strict reference outcomes. Nonfinite or negative power, or a transmitted
    ray without a finite position, is unknown whatever its status says."""
    flag = rays[:, 8] > 0
    power = rays[:, 7]
    with np.errstate(invalid='ignore'):
        corrupt = ~np.isfinite(power) | (power < 0) | (flag & ~np.isfinite(rays[:, :2]).all(1))
    return classify_status(rays[:, 9], flag, corrupt)


def _raster_vertex_valid(rays):
    """The footprint rasterizer's own vertex test (flag and finite position), so
    mesh classes describe exactly what the production mesh keeps or discards."""
    return (rays[:, 8] != 0) & np.isfinite(rays[:, :2]).all(1)


def sensor_cells(x, y, width, height, sensor_width, sensor_height):
    """Audit pixel coordinates and membership in the half-open sensor domain."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    # Discard points beyond a full sensor extent before scaling, so extreme
    # finite coordinates cannot overflow; on-sensor points are unaffected.
    near = np.isfinite(x) & np.isfinite(y)
    near[near] = (np.abs(x[near]) <= sensor_width) & (np.abs(y[near]) <= sensor_height)
    u = np.floor((.5 - x[near] / sensor_width) * width)
    v = np.floor((.5 + y[near] / sensor_height) * height)
    kept = (u >= 0) & (u < width) & (v >= 0) & (v < height)
    inside = near.copy()
    inside[near] = kept
    column, row = np.zeros(x.shape, np.int64), np.zeros(y.shape, np.int64)
    column[inside], row[inside] = u[kept].astype(np.int64), v[kept].astype(np.int64)
    return column, row, inside


def deposit(x, y, weights, width, height, sensor_width, sensor_height):
    """Pixel-integrated irradiance of point power, in the renderers' image units."""
    column, row, inside = sensor_cells(x, y, width, height, sensor_width, sensor_height)
    weights = np.asarray(weights)
    flat = row[inside] * width + column[inside]
    scale = width * height / (sensor_width * sensor_height)
    image = np.empty((height, width, weights.shape[1]))
    for c in range(weights.shape[1]):
        image[..., c] = np.bincount(flat, weights[inside, c], minlength=width * height).reshape(height, width)
    return image * scale


def _mesh(grid, radius, z):
    from scipy.spatial import Delaunay
    from studio.flare_preview import launch_mesh
    origins, triangles, areas = launch_mesh(grid, radius, z)
    tri = Delaunay(origins[:, :2])
    if not np.array_equal(tri.simplices, triangles):
        raise RuntimeError('Delaunay point location does not reproduce the launch mesh')
    return origins, triangles, areas, tri


def point_flare_path(project, path, width, height, samples, replicates, seed, grids=(), gpu=None):
    """Direct point integration of one reflection path over the full incident disk.

    Each replicate is an independently scrambled Sobol set, shared by all bands.
    For each refinement-0 launch mesh in grids, samples are partitioned by the
    triangle class (all valid, mixed, all invalid vertices, or outside the
    polygon), so the energy those meshes discard is measured directly.
    """
    from studio.optics import packed
    from studio.physical_models import render_project
    from studio.render import spectral_weights
    if replicates < 2 or replicates % 2:
        raise ValueError('Replicates must be an even number of at least two')
    p, warnings = render_project(project)
    radius, z, direction = launch_geometry(p)
    bands = len(p.wavelengths)
    colors = spectral_weights(p.wavelengths) / bands
    packs = [packed(p, w) for w in p.wavelengths]
    sw, sh = p.sensor_width, p.sensor_height
    meshes = {g: _mesh(g, radius, z) for g in grids}
    total = np.zeros((height, width, 3))
    squares = np.zeros_like(total)
    half = np.zeros_like(total)
    transmitted = np.zeros((replicates, 3))
    on_sensor = np.zeros((replicates, 3))
    loss = np.zeros(replicates)
    unknown = np.zeros(replicates)
    unknown_channel = np.zeros((replicates, 3))
    regions = np.zeros((replicates, *REGIONS, 3))
    statuses = np.zeros(len(STATUS_NAMES), np.int64)
    classes = {g: np.zeros((replicates, len(MESH_CLASSES), 3)) for g in grids}
    classes_on = {g: np.zeros_like(classes[g]) for g in grids}
    trapezoid = {g: np.zeros(3) for g in grids}
    trapezoid_on = {g: np.zeros(3) for g in grids}
    counts = {g: dict.fromkeys(('all_valid', 'mixed', 'all_invalid', 'unknown_vertex'), 0) for g in grids}
    vertex_rays = {}
    for g, (origins, triangles, areas, _) in meshes.items():
        for band, wavelength in enumerate(p.wavelengths):
            rays = trace_points(p, packs[band], origins, direction, path, wavelength, gpu)
            _, _, unresolved = _ray_outcomes(rays)
            valid = _raster_vertex_valid(rays)
            vertex_rays[g, band] = valid
            corners = valid[triangles].sum(1)
            # The rasterizer's flux uses the vertex powers as traced.
            power = np.where(valid, rays[:, 7], 0.)
            trapezoid[g] += colors[band] * float(areas[corners == 3] @ power[triangles[corners == 3]].mean(1))
            from studio import _core
            raster = _core.raster_footprints(rays[None], triangles, areas, colors[band], width, height, sw, sh)
            trapezoid_on[g] += channel_energy(raster, sw, sh)
            counts[g]['all_valid'] += int(np.count_nonzero(corners == 3))
            counts[g]['mixed'] += int(np.count_nonzero((corners > 0) & (corners < 3)))
            counts[g]['all_invalid'] += int(np.count_nonzero(corners == 0))
            counts[g]['unknown_vertex'] += int(np.count_nonzero(unresolved[triangles].any(1)))
    for r in range(replicates):
        xy = disk_points(samples, radius, reference_seed(seed, r))
        origins = np.column_stack([xy, np.full(samples, z)])
        located = {g: meshes[g][3].find_simplex(xy) for g in grids}
        image = np.zeros((height, width, 3))
        for band, wavelength in enumerate(p.wavelengths):
            rays = trace_points(p, packs[band], origins, direction, path, wavelength, gpu)
            valid, lost, unresolved = _ray_outcomes(rays)
            statuses += np.bincount(np.clip(rays[:, 9].astype(int), 0, 12), minlength=len(STATUS_NAMES))
            power = np.where(valid, rays[:, 7], 0.)
            weights = power[:, None] * colors[band][None, :] / samples
            transmitted[r] += weights.sum(0)
            loss[r] += np.count_nonzero(lost) / samples / bands
            unknown[r] += np.count_nonzero(unresolved) / samples / bands
            unknown_channel[r] += colors[band] * np.count_nonzero(unresolved) / samples
            x, y = np.where(valid, rays[:, 0], 0.), np.where(valid, rays[:, 1], 0.)
            image += deposit(x, y, weights, width, height, sw, sh)
            landed = valid & sensor_cells(x, y, width, height, sw, sh)[2]
            for g in grids:
                _, triangles, _, _ = meshes[g]
                simplex = located[g]
                corners = vertex_rays[g, band][triangles].sum(1)
                kind = np.full(samples, MESH_CLASSES.index('outside_mesh'))
                inside = simplex >= 0
                kind[inside] = np.select([corners[simplex[inside]] == 3, corners[simplex[inside]] == 0],
                                         [MESH_CLASSES.index('all_valid'), MESH_CLASSES.index('all_invalid')],
                                         MESH_CLASSES.index('mixed'))
                for index in range(len(MESH_CLASSES)):
                    classes[g][r, index] += weights[kind == index].sum(0)
                    classes_on[g][r, index] += weights[(kind == index) & landed].sum(0)
        on_sensor[r] = channel_energy(image, sw, sh)
        regions[r] = region_sums(image)
        total += image
        squares += image * image
        if r < replicates // 2:
            half += image
    mean = total / replicates
    variance = np.maximum(squares / replicates - mean * mean, 0) * replicates / (replicates - 1)
    return {'mean': mean, 'se': np.sqrt(variance / replicates), 'half_a': half / (replicates // 2),
            'half_b': (total - half) / (replicates - replicates // 2),
            'transmitted': transmitted, 'on_sensor': on_sensor, 'loss_fraction': loss,
            'unknown_fraction': unknown, 'unknown_channel': unknown_channel, 'regions': regions,
            'statuses': statuses, 'model_warnings': warnings,
            'mesh': {g: {'class_transmitted': classes[g], 'trapezoid_transmitted': trapezoid[g],
                         'class_on_sensor': classes_on[g], 'trapezoid_on_sensor': trapezoid_on[g],
                         'triangles': counts[g]} for g in grids}}


def energy_interval(result):
    """Transmitted energy bounds per channel; unresolved launch measure may add up to its weight."""
    lower = result['transmitted'].mean(0)
    width = result['unknown_channel'].mean(0)
    return {'lower': lower.tolist(), 'upper': (lower + width).tolist(), 'closed': bool(np.all(width == 0))}


def _flatten_point(result):
    arrays = {k: v for k, v in result.items() if isinstance(v, np.ndarray)}
    meta = {'model_warnings': result['model_warnings'], 'triangles': {}}
    for g, data in result['mesh'].items():
        arrays[f'mesh{g}_classes'] = data['class_transmitted']
        arrays[f'mesh{g}_trapezoid'] = data['trapezoid_transmitted']
        arrays[f'mesh{g}_class_on_sensor'] = data['class_on_sensor']
        arrays[f'mesh{g}_trapezoid_on_sensor'] = data['trapezoid_on_sensor']
        meta['triangles'][str(g)] = data['triangles']
    return arrays, meta


# --------------------------------------------------------------- flare modes

def _report_status(report):
    keys = ('numerical', 'rays', 'valid', 'clipped', 'tir', 'barrel_clipped', 'mixed_boundary_triangles',
            'triangles', 'grid', 'refinement_levels', 'backend', 'fallback_reason', 'estimate',
            'resident_refinement_fallback', 'model_warnings', 'adaptive_split_triangles')
    return {k: report[k] for k in keys if k in report}


def flare_mode(project, mode, path, width, height, settings, gpu=None):
    from studio.flare_preview import PhysicalFlarePreview
    from studio.render import physical_flare
    backend = 'cuda' if gpu is not None else 'cpu'
    if mode == 'regular':
        images, energies, region_list, reports = [], [], [], []
        for k in range(settings['flare_passes']):
            image, _, report = physical_flare(project, width, height, samples=settings['flare_rays'], seed=k,
                                              order=settings['order'], limit=settings['limit'], gpu=gpu,
                                              selected=[tuple(path)], diagnostics=True, reconstruct=True)
            images.append(np.asarray(image, float))
            energies.append(channel_energy(image, project.sensor_width, project.sensor_height))
            region_list.append(region_sums(image))
            reports.append(_report_status(report))
        images = np.array(images)
        half = len(images) // 2
        return ({'image': images.mean(0), 'half_a': images[:half].mean(0), 'half_b': images[half:].mean(0),
                 'pass_energy': np.array(energies), 'pass_regions': np.array(region_list)},
                {'reports': reports, 'numerical': sum(r.get('numerical', 0) for r in reports),
                 'model_warnings': sorted({w for r in reports for w in r.get('model_warnings', [])})})
    if mode.startswith('beam_'):
        from studio.beam import flare_beam
        image, report = flare_beam(project, width, height, quality=mode[5:], grid=settings['beam_grid'],
                                   selected=[tuple(path)], seed=settings['seed'], gpu=gpu, raster='per_map')
        keys = ('estimator', 'quality', 'backend', 'fallback_reason', 'device_failed', 'energy_interval', 'unresolved',
                'integration', 'traced_rays', 'triangles', 'uncovered_launch_fraction', 'unknown_launch_fraction',
                'numerical_qualified')
        return {'image': np.asarray(image, float)}, {**{k: report[k] for k in keys},
                                                     'numerical': 0 if report['numerical_qualified'] else 1}
    if mode == 'control_variate':
        from studio.pushforward import flare_control_variate
        image, report, parts = flare_control_variate(project, width, height, grid=settings['cv_grid'],
                                                     samples=settings['cv_samples'],
                                                     replicates=settings['cv_replicates'], seed=settings['seed'],
                                                     selected=[tuple(path)], gpu=gpu, components=True,
                                                     surrogate=settings['cv_surrogate'],
                                                     levels=settings['cv_levels'],
                                                     accumulate=settings['cv_accumulate'])
        images = np.array([parts['mesh'] + r for r in parts['residual']])
        half = len(images) // 2
        keys = ('estimator', 'backend', 'fallback_reason', 'device_failed', 'grid', 'samples', 'replicates',
                'mesh_energy', 'residual_energy', 'energy_interval', 'unresolved_fraction', 'unknown_vertices',
                'negative_pixels', 'negative_sum', 'qualified')
        return ({'image': images.mean(0), 'half_a': images[:half].mean(0), 'half_b': images[half:].mean(0),
                 'pass_energy': np.array([channel_energy(i, project.sensor_width, project.sensor_height)
                                          for i in images]),
                 'pass_regions': np.array([region_sums(i) for i in images])},
                {**{k: report[k] for k in keys}, 'numerical': 0 if report['qualified'] else 1})
    if mode.startswith('draft_g'):
        options = {'grid': int(mode[7:]), 'refinement': 0}
    elif mode == 'fast':
        options = {'grid': settings['fast_grid'], 'refinement': 0}
    elif mode == 'fast_refined':
        options = {'grid': None, 'refinement': settings['refinement']}
    else:
        raise ValueError(f'Unknown flare mode {mode}')
    image, _, report = PhysicalFlarePreview().render(project, width, height, gpu, None, backend=backend,
                                                     selected=[tuple(path)], **options)
    return {'image': np.asarray(image, float)}, _report_status(report)


def _flare_metrics(arrays, meta, reference, sw, sh, width):
    image = arrays['image']
    energy = channel_energy(image, sw, sh)
    ref_energy, ref_se = replicate_stats(reference['on_sensor'])
    mode_se = np.zeros(3)
    if 'pass_energy' in arrays and len(arrays['pass_energy']) > 1:
        mode_se = replicate_stats(arrays['pass_energy'])[1]
    moments = image_moments(image, sw, sh)
    ref_moments = image_moments(reference['mean'], sw, sh)
    shift = None
    if moments['centroid_mm'] and ref_moments['centroid_mm']:
        shift = float(np.hypot(*np.subtract(moments['centroid_mm'], ref_moments['centroid_mm'])))
    ref_l1 = float(np.abs(reference['mean']).sum()) or np.nan
    result = {
        'energy': energy, 'energy_se': mode_se, 'relative_error': relative(energy, ref_energy),
        'z': [z_score(energy[c], ref_energy[c], ref_se[c], mode_se[c]) for c in range(3)],
        'centroid_mm': moments['centroid_mm'], 'centroid_shift_mm': shift,
        'centroid_shift_px': None if shift is None else shift * width / sw,
        'sizes_mm': moments['sizes_mm'], 'reference_sizes_mm': ref_moments['sizes_mm'],
        'l1_relative': l1_difference(image, reference['mean']) / ref_l1,
        'l1_smoothed_relative': l1_difference(smoothed(image), smoothed(reference['mean'])) / ref_l1,
        'numerical': meta.get('numerical', 0), 'status': {k: v for k, v in meta.items() if k != 'reports'},
    }
    if 'half_a' in arrays:
        result['own_noise_floor_relative'] = half_split_floor(arrays['half_a'], arrays['half_b']) / ref_l1
    return result


def _reference_summary(reference, meta, grids, sw, sh, width):
    energy, se = replicate_stats(reference['on_sensor'])
    transmitted, transmitted_se = replicate_stats(reference['transmitted'])
    ref_l1 = float(np.abs(reference['mean']).sum()) or np.nan
    moments = image_moments(reference['mean'], sw, sh)
    centroid_noise = None
    a, b = image_moments(reference['half_a'], sw, sh), image_moments(reference['half_b'], sw, sh)
    if a['centroid_mm'] and b['centroid_mm']:
        centroid_noise = .5 * float(np.hypot(*np.subtract(a['centroid_mm'], b['centroid_mm']))) * width / sw
    boundary = {}
    for g in grids:
        entry = {'units': 'Relative RGB power over the unit-power launch disk. Plane includes off-sensor '
                          'hits; on_sensor includes only power inside the sensor rectangle. Unknown '
                          'outcomes are excluded.', 'triangles': meta['triangles'][str(g)]}
        for domain, class_key, mesh_key, total in (
                ('plane', 'classes', 'trapezoid', transmitted),
                ('on_sensor', 'class_on_sensor', 'trapezoid_on_sensor', energy)):
            classes = reference[f'mesh{g}_{class_key}']
            mean, class_se = replicate_stats(classes)
            dropped = classes[:, [MESH_CLASSES.index(c) for c in DROPPED_CLASSES]].sum(1)
            dropped_mean, dropped_se = replicate_stats(dropped)
            valid_mean, valid_se = replicate_stats(classes[:, 0])
            trapezoid = reference[f'mesh{g}_{mesh_key}']
            entry[domain] = {
                'class_energy': {name: mean[i].tolist() for i, name in enumerate(MESH_CLASSES)},
                'class_energy_se': {name: class_se[i].tolist() for i, name in enumerate(MESH_CLASSES)},
                'dropped': dropped_mean, 'dropped_se': dropped_se,
                'dropped_fraction': np.divide(dropped_mean, total, out=np.full(3, np.nan), where=total > 0),
                'mesh_all_valid': trapezoid, 'interpolation_error_all_valid': trapezoid - valid_mean,
                'interpolation_error_se': valid_se,
            }
        boundary[str(g)] = entry
    return {
        'energy_on_sensor': energy, 'energy_on_sensor_se': se,
        'transmitted': transmitted, 'transmitted_se': transmitted_se,
        'transmitted_interval': energy_interval(reference),
        'resolved_loss_fraction': float(reference['loss_fraction'].mean()),
        'unknown_fraction': float(reference['unknown_fraction'].mean()),
        'statuses': dict(zip(STATUS_NAMES, reference['statuses'].tolist())),
        'centroid_mm': moments['centroid_mm'], 'centroid_noise_px': centroid_noise, 'sizes_mm': moments['sizes_mm'],
        'noise_floor_relative': half_split_floor(reference['half_a'], reference['half_b']) / ref_l1,
        'noise_floor_smoothed_relative': half_split_floor(smoothed(reference['half_a']),
                                                          smoothed(reference['half_b'])) / ref_l1,
        'model_warnings': meta['model_warnings'], 'boundary': boundary,
    }


def run_flare_case(store, name, project, settings, gpu, device):
    from studio.physical_models import render_project
    from studio.render import reflection_paths
    p, warnings = render_project(project)
    sw, sh = p.sensor_width, p.sensor_height
    from studio.render_settings import sensor_dimensions
    width, height = sensor_dimensions(p, settings['long_edge'])
    order = int(p.preview.get('reflection_order', 2))
    limit = int(p.preview.get('path_budget', 2048))
    paths = reflection_paths(p, order, limit)
    selected = paths[settings['path_slice']] if settings['path_slice'] else paths
    flare = {'order': order, 'limit': limit, 'flare_passes': settings['flare_passes'] or int(
        p.preview.get('flare_passes', 16)), 'flare_rays': settings['flare_rays'] or int(p.preview.get('flare_rays', 2048)),
        'fast_grid': int(p.preview.get('flare_grid', 33)), 'refinement': int(p.preview.get('flare_refinement', 2))}
    # Experimental full-domain control variate (studio.pushforward); 0 samples disables it.
    flare.update(cv_grid=settings['cv_grid'] or flare['fast_grid'], cv_samples=settings['cv_samples'],
                 cv_replicates=settings['cv_replicates'], seed=settings['seed'],
                 cv_surrogate=settings['cv_surrogate'], cv_levels=settings['cv_levels'],
                 cv_accumulate=settings['cv_accumulate'])
    grids = tuple(sorted(set(settings['grids']) | {flare['fast_grid']}))
    modes = [f'draft_g{g}' for g in settings['grids']] + ['fast', 'fast_refined', 'regular']
    if flare['cv_samples']:
        modes.append('control_variate')
    # Experimental adaptive area beams (studio.beam), per path; off unless requested.
    flare.update(beam_grid=settings['beam_grid'], beam_modes=list(settings['beam_modes']))
    modes += ['beam_' + quality for quality in settings['beam_modes']]
    digest = input_digest(project)
    base = {'input': digest, 'device': device, 'width': width, 'height': height}
    entries, totals, reference_total = [], {}, None
    for path in selected:
        point_params = {**base, 'kind': 'point', 'path': list(path), 'samples': settings['point_samples'],
                        'replicates': settings['replicates'], 'seed': settings['seed'], 'grids': list(grids)}
        ref, ref_meta = store.unit(name, point_params, lambda path=path: _flatten_point(point_flare_path(
            project, path, width, height, settings['point_samples'], settings['replicates'], settings['seed'],
            grids, gpu)))
        entry = {'path': list(path), 'reference': _reference_summary(ref, ref_meta, grids, sw, sh, width), 'modes': {}}
        reference_total = _accumulate(reference_total, ref, ('mean', 'half_a', 'half_b', 'on_sensor', 'regions'))
        for mode in modes:
            params = {**base, 'kind': mode, 'path': list(path), **flare}
            arrays, meta = store.unit(name, params, lambda mode=mode, path=path: flare_mode(
                project, mode, path, width, height, flare, gpu))
            entry['modes'][mode] = _flare_metrics(arrays, meta, ref, sw, sh, width)
            totals[mode] = _accumulate(totals.get(mode), arrays,
                                       ('image', 'half_a', 'half_b', 'pass_energy', 'pass_regions'))
        entries.append(entry)
    total = _total_flare(totals, reference_total, sw, sh, width)
    images = {'reference_mean': reference_total['mean']}
    for mode, arrays in totals.items():
        images[mode] = arrays['image']
        images[mode + '_minus_reference'] = arrays['image'] - reference_total['mean']
    saved = [store.save_images(name, 'totals', images)]
    ranked = sorted(entries, key=lambda e: -max(abs(z) for m in e['modes'].values() for z in m['z'] if z is not None)
                    if any(z is not None for m in e['modes'].values() for z in m['z']) else 0.)
    for entry in ranked[:settings['keep_top']]:
        label = 'path_' + '_'.join(map(str, entry['path']))
        ref, _ = store.load(name, {**base, 'kind': 'point', 'path': entry['path'], 'samples': settings['point_samples'],
                                   'replicates': settings['replicates'], 'seed': settings['seed'],
                                   'grids': list(grids)})
        maps = {'reference_mean': ref['mean'], 'reference_se': ref['se']}
        for mode in modes:
            arrays, _ = store.load(name, {**base, 'kind': mode, 'path': entry['path'], **flare})
            maps[mode + '_minus_reference'] = arrays['image'] - ref['mean']
        saved.append(store.save_images(name, label, maps))
    return {'status': 'complete', 'kind': 'flare', 'input_digest': digest, 'resolution': [width, height],
            'wavelengths': list(p.wavelengths), 'model_warnings': warnings, 'paths_enumerated': len(paths),
            'paths_audited': len(selected), 'complete_path_coverage': len(selected) == len(paths),
            'settings': {**flare, 'grids': list(grids), 'point_samples': settings['point_samples'],
                         'replicates': settings['replicates'], 'seed': settings['seed']},
            'total': total, 'paths': entries, 'images': [s for s in saved if s]}


def _accumulate(total, arrays, keys):
    if total is None:
        return {k: np.array(arrays[k], float) for k in keys if k in arrays}
    for k in keys:
        if k in arrays:
            total[k] = total[k] + arrays[k]
    return total


def _total_flare(totals, reference, sw, sh, width):
    ref_energy, ref_se = replicate_stats(reference['on_sensor'])
    ref_regions, ref_region_se = replicate_stats(reference['regions'])
    ref_l1 = float(np.abs(reference['mean']).sum()) or np.nan
    result = {'reference': {'energy_on_sensor': ref_energy, 'energy_on_sensor_se': ref_se,
                            'noise_floor_relative': half_split_floor(reference['half_a'], reference['half_b']) / ref_l1,
                            'noise_floor_smoothed_relative': half_split_floor(
                                smoothed(reference['half_a']), smoothed(reference['half_b'])) / ref_l1},
              'modes': {}}
    for mode, arrays in totals.items():
        image = arrays['image']
        energy = channel_energy(image, sw, sh)
        regions = region_sums(image)
        energy_se = replicate_stats(arrays['pass_energy'])[1] if 'pass_energy' in arrays else np.zeros(3)
        region_se = replicate_stats(arrays['pass_regions'])[1] if 'pass_regions' in arrays else np.zeros_like(regions)
        result['modes'][mode] = {
            'energy': energy, 'relative_error': relative(energy, ref_energy),
            'z': [z_score(energy[c], ref_energy[c], ref_se[c], energy_se[c]) for c in range(3)],
            'region_relative_error': relative(regions, ref_regions),
            'region_z': np.vectorize(lambda v, r, a, b: np.nan if z_score(v, r, a, b) is None else z_score(v, r, a, b))(
                regions, ref_regions, ref_region_se, region_se),
            'l1_relative': l1_difference(image, reference['mean']) / ref_l1,
            'l1_smoothed_relative': l1_difference(smoothed(image), smoothed(reference['mean'])) / ref_l1,
        }
    return result


# ------------------------------------------------------------------ lens case

def lens_regular_batch(project, width, height, start, count, gpu=None):
    from studio.render import cpu_preview
    if gpu is not None:
        accumulator = np.zeros((height, width, 3))
        statuses = {}
        done = 0
        bands = len(project.wavelengths)
        while done < count:
            batch = min(count - done, max(bands, 256 // bands * bands))
            image, report = gpu.render_samples(project, width, height, start + done, batch)
            accumulator += np.asarray(image, float) * batch
            for key in ('numerical', 'rays', 'valid', 'barrel_clipped'):
                statuses[key] = statuses.get(key, 0) + int(report.get(key, 0))
            warnings = report.get('model_warnings', [])
            done += batch
        return {'image': accumulator / count}, {**statuses, 'model_warnings': warnings, 'backend': 'CUDA'}
    accumulator = np.zeros((height, width, 3))
    statuses = {}
    for sample in range(start, start + count):
        image, report = cpu_preview(project, width, height, sample, diagnostics=True)
        accumulator += image
        for key in ('numerical', 'rays', 'valid', 'barrel_clipped'):
            statuses[key] = statuses.get(key, 0) + int(report.get(key, 0))
    return {'image': accumulator / count}, {**statuses, 'model_warnings': report.get('model_warnings', []),
                                            'backend': report.get('backend')}


def lens_fast(project, width, height, gpu=None):
    from studio.fast_preview import FastPreview
    image, report = FastPreview().render(project, width, height, gpu=gpu)
    keys = ('numerical', 'barrel_clipped', 'calibration_rays', 'method', 'field_grid', 'pupil_samples',
            'adaptive_quadrature', 'backend', 'model_warnings', 'estimate', 'sampler')
    return {'image': np.asarray(image, float)}, {k: report[k] for k in keys if k in report}


def run_lens_case(store, name, project, settings, gpu, device):
    from studio.physical_models import render_project
    from studio.render import balanced_sample_budget
    from studio.render_settings import sensor_dimensions
    p, warnings = render_project(project)
    sw, sh = p.sensor_width, p.sensor_height
    width, height = sensor_dimensions(p, settings['long_edge'])
    bands = len(p.wavelengths)
    batches = settings['regular_batches']
    requested = settings['regular_samples'] or balanced_sample_budget(p)
    per_batch = max(bands, -(-requested // (batches * bands)) * bands)
    digest = input_digest(project)
    base = {'input': digest, 'device': device, 'width': width, 'height': height}
    fast, fast_meta = store.unit(name, {**base, 'kind': 'lens_fast'}, lambda: lens_fast(project, width, height, gpu))
    images, regions, meta = [], [], []
    for k in range(batches):
        arrays, batch_meta = store.unit(name, {**base, 'kind': 'lens_regular', 'start': k * per_batch,
                                               'count': per_batch},
                                        lambda k=k: lens_regular_batch(project, width, height, k * per_batch,
                                                                       per_batch, gpu))
        images.append(arrays['image'])
        regions.append(region_sums(arrays['image']))
        meta.append(batch_meta)
    images = np.array(images)
    regular = images.mean(0)
    regular_se = images.std(0, ddof=1) / np.sqrt(batches)
    half = batches // 2
    half_a, half_b = images[:half].mean(0), images[half:].mean(0)
    region_mean, region_se = replicate_stats(np.array(regions))
    energy_mean, energy_se = replicate_stats(np.array([channel_energy(i, sw, sh) for i in images]))
    ref_l1 = float(np.abs(regular).sum()) or np.nan
    fast_image = fast['image']
    fast_energy = channel_energy(fast_image, sw, sh)
    fast_regions = region_sums(fast_image)
    region_z = np.where(region_se > 0, (fast_regions - region_mean) / np.where(region_se > 0, region_se, 1), np.nan)
    summary = {
        'status': 'complete', 'kind': 'lens', 'input_digest': digest, 'resolution': [width, height],
        'wavelengths': list(p.wavelengths), 'model_warnings': warnings, 'scene': p.preview['scene'],
        'regular': {'samples': per_batch * batches, 'requested_samples': requested, 'batches': batches,
                    'energy': energy_mean, 'energy_se': energy_se,
                    'numerical': sum(m.get('numerical', 0) for m in meta),
                    'barrel_clipped': sum(m.get('barrel_clipped', 0) for m in meta),
                    'model_warnings': sorted({w for m in meta for w in m.get('model_warnings', [])}),
                    'l1_noise_floor_relative': half_split_floor(half_a, half_b) / ref_l1,
                    'l1_smoothed_noise_floor_relative': half_split_floor(smoothed(half_a), smoothed(half_b)) / ref_l1,
                    'sequence_note': 'Batches use consecutive deterministic sample indices; batch-means '
                                     'uncertainty treats them as independent.'},
        'modes': {'fast': {
            'energy': fast_energy, 'relative_error': relative(fast_energy, energy_mean),
            'z': [z_score(fast_energy[c], energy_mean[c], energy_se[c], 0.) for c in range(3)],
            'region_relative_error': relative(fast_regions, region_mean), 'region_z': region_z,
            'l1_relative': l1_difference(fast_image, regular) / ref_l1,
            'l1_smoothed_relative': l1_difference(smoothed(fast_image), smoothed(regular)) / ref_l1,
            'status': fast_meta,
            'uncertainty_note': 'z and region_z divide by consecutive deterministic batch-mean spreads: '
                                'diagnostic scales only, not calibrated significance or interval coverage. '
                                'The regular render is the comparison target, not ground truth.'}},
    }
    saved = store.save_images(name, 'images', {'fast': fast_image, 'regular_mean': regular, 'regular_se': regular_se,
                                               'fast_minus_regular': fast_image - regular})
    summary['images'] = [saved] if saved else []
    return summary


# ------------------------------------------------------------------- timing

def timed_series(render, change, repeats, cached=None):
    """Cold first call, unchanged repeats (labelled as cache when reported so)
    and changed frames, each change applied before its timed call."""
    def call():
        start = time.perf_counter()
        report = render()
        return (time.perf_counter() - start) * 1000, report
    cold, report = call()
    unchanged = [call() for _ in range(repeats)]
    changed = []
    for k in range(repeats):
        change(k)
        changed.append(call())

    def stats(values):
        values = np.array([v for v, _ in values])
        return {'ms': values.tolist(), 'p50_ms': float(np.percentile(values, 50)) if len(values) else None,
                'p95_ms': float(np.percentile(values, 95)) if len(values) else None}
    return {'cold_ms': cold, 'cold_cache_hit': bool(cached(report)) if cached else None,
            'unchanged': {**stats(unchanged), 'cache_hits': [bool(cached(r)) for _, r in unchanged] if cached else None},
            'changed': {**stats(changed), 'cache_hits': [bool(cached(r)) for _, r in changed] if cached else None}}


def timing_case(name, settings, gpu):
    from studio.render_settings import sensor_dimensions
    kind, p = build_case(name)
    width, height = sensor_dimensions(p, settings['long_edge'])
    repeats = settings['repeats']
    base_sensor = p.sensor_distance
    base_light = p.preview.get('light_x', .1)
    result = {'case': name, 'kind': kind, 'resolution': [width, height], 'repeats': repeats, 'modes': {},
              'note': 'cold = first call in this process; unchanged repeats may be cache hits and are not render '
                      'speedups; changed frames perturb optics so calibrations and frames are recomputed.'}
    if kind == 'lens':
        from studio.fast_preview import FastPreview
        renderer = FastPreview()

        def sensor(k):
            p.sensor_distance = base_sensor + (k + 1) * 1e-4
        result['modes']['fast'] = timed_series(lambda: renderer.render(p, width, height, gpu=gpu)[1], sensor, repeats,
                                               cached=lambda r: r.get('raster_cached') or r.get('cache_hit'))
        p.sensor_distance = base_sensor
        samples = settings['regular_samples']
        if samples:
            result['modes']['regular'] = timed_series(lambda: lens_regular_batch(p, width, height, 0, samples, gpu)[1],
                                                      sensor, repeats)
            result['modes']['regular']['samples'] = samples
        return result
    from studio.flare_preview import PhysicalFlarePreview
    from studio.render import physical_flare

    def light(k):
        p.preview['light_x'] = base_light + (k + 1) * 1e-4
    backend = 'cuda' if gpu is not None else 'cpu'
    for mode, options in (('fast', {'refinement': 0, 'grid': int(p.preview.get('flare_grid', 33))}),
                          ('fast_refined', {'refinement': int(p.preview.get('flare_refinement', 2))})):
        renderer = PhysicalFlarePreview()
        p.preview['light_x'] = base_light
        result['modes'][mode] = timed_series(
            lambda options=options, renderer=renderer: renderer.render(p, width, height, gpu, None, backend=backend,
                                                                       **options)[2],
            light, repeats, cached=lambda r: r.get('frame_cache_hit'))
    passes = settings['flare_passes'] or int(p.preview.get('flare_passes', 16))
    rays = settings['flare_rays'] or int(p.preview.get('flare_rays', 2048))
    p.preview['light_x'] = base_light

    def regular():
        for k in range(passes):
            physical_flare(p, width, height, samples=rays, seed=k, order=int(p.preview.get('reflection_order', 2)),
                           limit=int(p.preview.get('path_budget', 2048)), gpu=gpu, reconstruct=True)
        return {}
    result['modes']['regular'] = {**timed_series(regular, light, repeats), 'passes': passes, 'flare_rays': rays}
    if settings.get('cv_samples'):
        from studio.pushforward import flare_control_variate
        p.preview['light_x'] = base_light
        grid = settings.get('cv_grid') or int(p.preview.get('flare_grid', 33))

        def control_variate():
            return flare_control_variate(p, width, height, grid=grid, samples=settings['cv_samples'],
                                         replicates=settings['cv_replicates'], gpu=gpu,
                                         surrogate=settings['cv_surrogate'], levels=settings['cv_levels'],
                                         raster=settings['cv_raster'], accumulate=settings['cv_accumulate'])[1]
        result['modes']['control_variate'] = {**timed_series(control_variate, light, repeats), 'grid': grid,
                                              'samples': settings['cv_samples'],
                                              'replicates': settings['cv_replicates'],
                                              'surrogate': settings['cv_surrogate'],
                                              'levels': settings['cv_levels'], 'raster': settings['cv_raster'],
                                              'accumulate': settings['cv_accumulate'],
                                              'note': 'experimental full-domain control variate; CPU host residual'}
    return result


# ----------------------------------------------------------------------- CLI

PRESETS = {
    'default': {'long_edge': 320, 'point_samples': 1 << 15, 'replicates': 8, 'regular_batches': 8,
                'regular_samples': None, 'flare_passes': None, 'flare_rays': None, 'grids': (9, 13, 17),
                'keep_top': 4, 'repeats': 5, 'cv_samples': 4096, 'cv_replicates': 4, 'cv_grid': None,
                'cv_surrogate': 'uniform', 'cv_levels': 2, 'cv_raster': 'per_map', 'cv_accumulate': 'dense',
                'beam_modes': (), 'beam_grid': 17},
    'smoke': {'long_edge': 48, 'point_samples': 256, 'replicates': 2, 'regular_batches': 2, 'regular_samples': 2,
              'flare_passes': 2, 'flare_rays': 64, 'grids': (9,), 'keep_top': 1, 'repeats': 1, 'cv_samples': 64,
              'cv_replicates': 2, 'cv_grid': None, 'cv_surrogate': 'uniform', 'cv_levels': 2,
              'cv_raster': 'per_map', 'cv_accumulate': 'dense', 'beam_modes': (), 'beam_grid': 9},
}


def _parser():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list', help='List the audit cases')
    for command in ('run', 'timing'):
        sub = commands.add_parser(command)
        sub.add_argument('--output', required=True, type=Path, help='Explicit output directory')
        sub.add_argument('--cases', default=','.join(CASES), help='Comma-separated case names')
        sub.add_argument('--backend', choices=('cpu', 'cuda'), default='cpu')
        sub.add_argument('--preset', choices=tuple(PRESETS), default='default')
        sub.add_argument('--long-edge', type=int)
        sub.add_argument('--regular-samples', type=int, help='Lens regular samples (default: project budget)')
        sub.add_argument('--flare-passes', type=int)
        sub.add_argument('--flare-rays', type=int)
        sub.add_argument('--max-output-mib', type=int, default=DEFAULT_MAX_MIB)
    run = commands.choices['run']
    run.add_argument('--point-samples', type=int, help='Power of two per replicate, band and path')
    run.add_argument('--replicates', type=int)
    run.add_argument('--regular-batches', type=int)
    run.add_argument('--grids', help='Comma-separated refinement-0 flare draft grids')
    run.add_argument('--paths', help='Python slice of enumerated paths, e.g. 0:8 (default: all)')
    run.add_argument('--keep-top', type=int)
    run.add_argument('--cv-samples', type=int, help='Control-variate residual samples per replicate (power of two; '
                                                    '0 disables the experimental mode)')
    run.add_argument('--cv-replicates', type=int)
    run.add_argument('--cv-grid', type=int, help='Control-variate launch mesh grid (default: the Fast grid)')
    run.add_argument('--cv-surrogate', choices=('uniform', 'refined'), help='Control-variate surrogate mesh')
    run.add_argument('--cv-levels', type=int, help='Refinement levels of the refined surrogate (1-3)')
    run.add_argument('--cv-accumulate', choices=('dense', 'sparse'), help='Control-variate residual accumulation')
    run.add_argument('--beam-modes', help='Comma-separated adaptive area-beam qualities to audit: fast,regular')
    run.add_argument('--beam-grid', type=int, help='Area-beam base launch grid')
    run.add_argument('--seed', type=int, default=0)
    timing = commands.choices['timing']
    timing.add_argument('--repeats', type=int)
    timing.add_argument('--cv-samples', type=int, help='Time the experimental control variate (0 disables)')
    timing.add_argument('--cv-replicates', type=int)
    timing.add_argument('--cv-surrogate', choices=('uniform', 'refined'))
    timing.add_argument('--cv-levels', type=int)
    timing.add_argument('--cv-raster', choices=('per_map', 'fused'))
    timing.add_argument('--cv-accumulate', choices=('dense', 'sparse'))
    timing.add_argument('--in-process', action='store_true',
                        help='Time every case in this process (default: one fresh process per case)')
    return parser


def _settings(args):
    settings = dict(PRESETS[args.preset])
    for key in ('long_edge', 'regular_samples', 'flare_passes', 'flare_rays', 'point_samples', 'replicates',
                'regular_batches', 'keep_top', 'repeats', 'seed', 'cv_samples', 'cv_replicates', 'cv_grid',
                'cv_surrogate', 'cv_levels', 'cv_raster', 'cv_accumulate', 'beam_grid'):
        value = getattr(args, key, None)
        if value is not None:
            settings[key] = value
    if getattr(args, 'beam_modes', None):
        settings['beam_modes'] = tuple(q for q in args.beam_modes.split(',') if q)
        if set(settings['beam_modes']) - {'fast', 'regular'}:
            raise SystemExit('Beam modes are fast and regular')
    if getattr(args, 'grids', None):
        settings['grids'] = tuple(int(g) for g in args.grids.split(','))
    settings['path_slice'] = None
    if getattr(args, 'paths', None):
        parts = [int(x) if x else None for x in args.paths.split(':')]
        settings['path_slice'] = slice(*parts) if len(parts) > 1 else slice(parts[0], parts[0] + 1)
    settings.setdefault('seed', 0)
    return settings


def _cases(text):
    names = [n for n in text.split(',') if n]
    unknown = [n for n in names if n not in CASES]
    if unknown or not names:
        raise SystemExit(f'Unknown case(s): {", ".join(unknown) or "(none)"}; choose from {", ".join(CASES)}')
    return names


def _gpu(backend):
    if backend != 'cuda':
        return None
    from studio.render import GPU
    return GPU()


def main(argv=None):
    args = _parser().parse_args(argv)
    if args.command == 'list':
        print('\n'.join(CASES))
        return 0
    names = _cases(args.cases)
    settings = _settings(args)
    if args.command == 'timing':
        return _timing(args, names, settings)
    store = Store(args.output, identity(), args.max_output_mib << 20)
    gpu = _gpu(args.backend)
    device = device_description(gpu)
    summary_path = args.output / 'summary.json'
    summary = {'identity': store.identity, 'cases': {}}
    if summary_path.exists():
        summary['cases'] = json.loads(summary_path.read_text(encoding='utf8')).get('cases', {})
    started = time.perf_counter()
    failed = False
    try:
        for name in names:
            kind, project = build_case(name)
            try:
                run = run_lens_case if kind == 'lens' else run_flare_case
                summary['cases'][name] = run(store, name, project, settings, gpu, device)
            except SystemExit:
                raise
            except Exception as error:  # recorded per case; other cases still run
                failed = True
                summary['cases'][name] = {'status': 'failed', 'error': f'{type(error).__name__}: {error}'}
            summary['run'] = {'device': device, 'settings': {k: v for k, v in settings.items() if k != 'path_slice'},
                              'paths': args.paths, 'units_computed': store.computed, 'units_reused': store.reused,
                              'elapsed_s': time.perf_counter() - started, 'output_bytes': store.written_bytes(),
                              'skipped_outputs': store.skipped,
                              'scope': 'Point reference shares the renderers\' transport and models: it qualifies '
                                       'integration, not optical ground truth. No tolerance is applied here.',
                              'uncertainty': 'Flare z-scores use replicate/pass spreads; lens z-scores use '
                                             'consecutive deterministic batch means and are not calibrated '
                                             'significance. Half-split noise floors are diagnostic noise '
                                             'indicators, not image error bounds.'}
            store.write_json('summary.json', summary)
    finally:
        if gpu is not None:
            gpu.close()
    return 2 if failed else 0


def _timing(args, names, settings):
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    ident = identity()
    if not args.in_process and len(names) > 1:
        for name in names:
            command = [sys.executable, str(Path(__file__).resolve()), 'timing', '--output', str(output), '--cases',
                       name, '--backend', args.backend, '--preset', args.preset, '--in-process']
            for key in ('long_edge', 'regular_samples', 'flare_passes', 'flare_rays', 'repeats', 'cv_samples',
                        'cv_replicates', 'cv_surrogate', 'cv_levels', 'cv_raster', 'cv_accumulate'):
                value = getattr(args, key, None)
                if value is not None:
                    command += ['--' + key.replace('_', '-'), str(value)]
            subprocess.run(command, check=True)
        return 0
    gpu = _gpu(args.backend)
    try:
        for name in names:
            result = {'identity': ident, 'device': device_description(gpu), **timing_case(name, settings, gpu)}
            path = output / 'timing' / f'{name}-{args.backend}.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + '.tmp')
            temporary.write_text(json.dumps(jsonable(result), indent=1), encoding='utf8')
            os.replace(temporary, path)
    finally:
        if gpu is not None:
            gpu.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
