"""Experimental pushforward integration with a full-domain control variate.

Sensor irradiance from a launch disk is the pushforward of the disk's area
measure through the traced optical map, weighted by transmitted power. The
estimate is M + R:

M  The production footprint raster of every launch-mesh triangle whose three
   vertices are strictly valid: affine map and linear interpolation of vertex
   power, integrated over each pixel's launch preimage (native/footprint.h).
   This rule also integrates line and point images without an inverse map.
R  A residual over N samples drawn uniformly from the complete disk. Each
   strictly valid sample deposits +power/N at the pixel its traced ray
   reaches. Each sample inside a surrogate triangle deposits -(interpolated
   power)/N at the pixel the triangle's affine map sends it to.

In exact arithmetic E[R] = (integral) - M, so the estimate converges to the
geometric-transport integral defined by the same native trace, including
openings inside triangles whose vertices are blocked and obstructions inside
triangles whose vertices transmit. M is accumulated in FP64 and returned in
FP32, so finite results also carry readback roundoff. Residual images are
signed and kept in FP64; nothing is clamped.

Unknown ray outcomes (numerical statuses, contradictory flags, nonfinite or
negative power) are neither power nor known loss: they are excluded from
surrogates and deposits and reported as an unresolved interval.

This is not the default renderer. It reuses the native transport and
rasterizer and is selected only explicitly.
"""
import numpy as np

RESOLVED_LOSS = (1, 2, 7, 11)
NAMESPACES = {'flare_residual': 0x50465231, 'bokeh_emitter': 0x424B4531, 'bokeh_launch': 0x424B4C31,
              'bokeh_background': 0x424B4231, 'beam_witness': 0x4257544E, 'beam_emitter': 0x4245454D}


def sample_generator(namespace, *keys):
    """Replayable generator in a namespace no other sampler uses (other
    samplers seed Sobol scrambles with plain integers)."""
    return np.random.default_rng(np.random.SeedSequence([NAMESPACES[namespace], *map(int, keys)]))


def disk_samples(count, radius, generator):
    """Scrambled Sobol points uniform over the complete disk (area measure)."""
    if count < 1 or count & (count - 1):
        raise ValueError('Sample counts must be powers of two')
    from scipy.stats import qmc
    u = qmc.Sobol(2, scramble=True, seed=generator).random_base2(int(np.log2(count)))
    angle = 2 * np.pi * u[:, 0]
    rho = radius * np.sqrt(u[:, 1])
    return np.column_stack([rho * np.cos(angle), rho * np.sin(angle)])


def strict_outcomes(rays):
    """Valid transmitted rays, resolved physical losses and unknown outcomes."""
    rays = np.asarray(rays, float)
    flag = rays[:, 8] > 0
    status = rays[:, 9]
    with np.errstate(invalid='ignore'):
        clean = (np.isfinite(rays[:, 7]) & (rays[:, 7] >= 0) & np.isfinite(rays[:, 8])
                 & ~(flag & ~np.isfinite(rays[:, :2]).all(1)))
    valid = flag & (status == 0) & clean
    loss = ~flag & np.isin(status, RESOLVED_LOSS) & clean
    return valid, loss, ~valid & ~loss


def status_counts(rays):
    """Count unknown/noninteger statuses without overflowing integer conversion."""
    status = np.asarray(rays)[:, 9]
    known = np.isfinite(status) & (status >= 0) & (status <= 12)
    known[known] &= status[known] == np.floor(status[known])
    code = np.full(status.shape, 12, np.int64)
    code[known] = status[known].astype(np.int64)
    return np.bincount(code, minlength=13)


def pixel_cells(x, y, sensor_width, sensor_height, width, height):
    """Image cells of sensor points; column i covers u in [i, i+1) with u = (1/2 - x/w) W."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    near = np.isfinite(x) & np.isfinite(y)
    near[near] = (np.abs(x[near]) <= sensor_width) & (np.abs(y[near]) <= sensor_height)
    u = (.5 - x[near] / sensor_width) * width
    v = (.5 + y[near] / sensor_height) * height
    inside = near.copy()
    inside[near] = (u >= 0) & (u < width) & (v >= 0) & (v < height)
    column = np.zeros(x.shape, np.int64)
    row = np.zeros(x.shape, np.int64)
    kept = inside[near]
    column[inside] = np.minimum(np.floor(u[kept]), width - 1)
    row[inside] = np.minimum(np.floor(v[kept]), height - 1)
    return column, row, inside


def surrogate_cells(vertices, bary, sensor_width, sensor_height, width, height):
    """Where each triangle's footprint surrogate deposits a launch sample.

    vertices: (n, 3, 2) sensor positions in mm of the sample's triangle;
    bary: (n, 3) barycentric coordinates of the sample in its launch triangle.
    The affine map applies to line and point images too, matching the native
    raster's integration over the launch preimage of each pixel.
    """
    vertices = np.asarray(vertices, float)
    point = np.einsum('nk,nkd->nd', bary, vertices)
    return pixel_cells(point[:, 0], point[:, 1], sensor_width, sensor_height, width, height)


class LaunchMesh:
    """The production flare launch mesh over a disk, with point location."""

    def __init__(self, grid, radius):
        from scipy.spatial import Delaunay
        from .flare_preview import launch_mesh
        origins, triangles, areas = launch_mesh(int(grid), float(radius), 0.)
        self.grid, self.radius = int(grid), float(radius)
        self.xy = np.ascontiguousarray(origins[:, :2])
        self.triangles = triangles
        self.areas = areas  # fractions of the disk area
        self._tri = Delaunay(self.xy)
        if not np.array_equal(self._tri.simplices, triangles):
            raise RuntimeError('Delaunay point location does not reproduce the launch mesh')

    def locate(self, xy):
        simplex = self._tri.find_simplex(xy)
        bary = np.zeros((len(xy), 3))
        inside = simplex >= 0
        transform = self._tri.transform[simplex[inside]]
        partial = np.einsum('nij,nj->ni', transform[:, :2], xy[inside] - transform[:, 2])
        bary[inside, :2] = partial
        bary[inside, 2] = 1 - partial.sum(1)
        return simplex, bary


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Pushforward integration cancelled')


def _deposit(image, column, row, inside, values, color, scale):
    flat = row[inside] * image.shape[1] + column[inside]
    for c in range(3):
        if color[c]:
            image[..., c] += np.bincount(flat, values[inside] * (color[c] * scale),
                                         minlength=image.shape[0] * image.shape[1]).reshape(image.shape[:2])


class RefinedLocator:
    """Point location in an adaptively refined launch mesh.

    The leaves come from production midpoint refinement (studio.adaptive_flare):
    each launch triangle is split into four children at its edge midpoints, up to
    levels times. A leaf at depth d covers every level-L descent code that
    starts with its own d-digit code, so a (base triangle, code) table maps a
    sample's geometric descent to the leaf that contains it. The surrogate is
    rasterized over exactly these leaves, so its integral and point location
    describe the same triangulation."""

    def __init__(self, mesh, xy, triangles, areas, levels):
        self.mesh, self.levels = mesh, int(levels)
        self.xy = np.asarray(xy, float)[:, :2]
        self.triangles = np.asarray(triangles)
        corners = self.xy[self.triangles]
        base, bary = mesh.locate(corners.mean(1))
        if np.any(base < 0):
            raise RuntimeError('A refined triangle lies outside the launch mesh')
        ratio = mesh.areas[base] / np.asarray(areas, float)
        depth = np.rint(np.log(ratio) / np.log(4.)).astype(np.int64)
        if np.any(depth < 0) or np.any(depth > self.levels) or not np.allclose(ratio, 4. ** depth, rtol=1e-9):
            raise RuntimeError('Refined triangles are not midpoint subdivisions of the launch mesh')
        code = _descend(bary, depth)
        span = 4 ** (self.levels - depth)
        table = np.full((len(mesh.triangles), 4 ** self.levels), -1, np.int64)
        hits = np.zeros(table.shape, np.int64)
        for width in np.unique(span):
            leaves = np.flatnonzero(span == width)
            for offset in range(int(width)):
                table[base[leaves], code[leaves] * width + offset] = leaves
                np.add.at(hits, (base[leaves], code[leaves] * width + offset), 1)
        if np.any(hits != 1):
            raise RuntimeError('Refined triangles do not partition the launch mesh')
        self.table = table

    def shared(self, points):
        return refined_shared(self.mesh, points, self.levels)

    def locate(self, shared):
        simplex, code, points = shared
        leaf = np.full(len(points), -1, np.int64)
        inside = simplex >= 0
        leaf[inside] = self.table[simplex[inside], code[inside]]
        bary = np.zeros((len(points), 3))
        corners = self.xy[self.triangles[leaf[inside]]]
        a = corners[:, 0]
        v0, v1, v2 = corners[:, 1] - a, corners[:, 2] - a, points[inside] - a
        det = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / det
        l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / det
        bary[inside] = np.column_stack([1 - l1 - l2, l1, l2])
        return leaf, bary


def _descend(bary, depth):
    """Midpoint-subdivision descent codes (base 4, most significant first).

    Children of (a, b, c) in production order: (a, ab, ca), (ab, b, bc),
    (ca, bc, c) and the centre (ab, bc, ca); barycentrics transform exactly."""
    bary = np.array(bary, float)
    depth = np.broadcast_to(np.asarray(depth), (len(bary),))
    code = np.zeros(len(bary), np.int64)
    for level in range(int(depth.max(initial=0))):
        active = depth > level
        b0, b1, b2 = bary[active].T
        choice = np.where(b0 >= .5, 0, np.where(b1 >= .5, 1, np.where(b2 >= .5, 2, 3)))
        child = np.column_stack([1 - 2 * b2, 1 - 2 * b0, 1 - 2 * b1])
        corner = np.column_stack([2 * b0, 2 * b1, 2 * b2])
        for index in range(3):
            pick = choice == index
            child[pick] = corner[pick]
            child[pick, index] -= 1
        bary[active] = child
        code[active] = code[active] * 4 + choice
    return code


def refined_shared(mesh, points, levels):
    """Base triangle and full-depth descent code of sample points; independent of
    which triangles a particular map refined, so shared by every path and band."""
    simplex, bary = mesh.locate(points)
    code = np.zeros(len(points), np.int64)
    inside = simplex >= 0
    code[inside] = _descend(bary[inside], int(levels))
    return simplex, code, np.asarray(points, float)


class Stages:
    """Wall time, calls and rays per stage of one frame. A stage that runs inside
    another is also recorded as nested time of its parent, so unstaged_ms counts
    every millisecond once."""

    def __init__(self):
        import time
        self.data = {}
        self.chunks = 0
        self.stack = []
        self.started = time.perf_counter()

    def __call__(self, name, rays=0):
        import contextlib
        import time

        @contextlib.contextmanager
        def timed():
            start = time.perf_counter()
            parent = self.stack[-1] if self.stack else None
            self.stack.append(name)
            try:
                yield
            finally:
                self.stack.pop()
                elapsed = (time.perf_counter() - start) * 1000
                entry = self.data.setdefault(name, {'ms': 0., 'calls': 0, 'rays': 0, 'nested_ms': 0.})
                entry['ms'] += elapsed
                entry['calls'] += 1
                entry['rays'] += int(rays)
                if parent is not None and parent != name:
                    self.data.setdefault(parent, {'ms': 0., 'calls': 0, 'rays': 0, 'nested_ms': 0.})
                    self.data[parent]['nested_ms'] += elapsed
        return timed()

    def report(self):
        import time
        frame = (time.perf_counter() - self.started) * 1000
        exclusive = sum(v['ms'] - v['nested_ms'] for v in self.data.values())
        return {**{k: dict(v) for k, v in self.data.items()}, 'chunks': self.chunks, 'frame_ms': frame,
                'unstaged_ms': max(0., frame - exclusive)}


class MeshTerm:
    """Strict vertex transport and the rasterized surrogate of one map."""

    def __init__(self, trace, weight, mesh, color, width, height, sensor_width, sensor_height, raster, cancel=None):
        _check(cancel)
        rays = np.asarray(trace(mesh.xy), float)
        self._build(rays, weight(mesh.xy), mesh.triangles, mesh.areas, color, raster)

    @classmethod
    def from_rays(cls, rays, weights, triangles, areas, color, raster):
        """The same term from vertex rays traced elsewhere (batched transport).
        raster=None defers rasterization (fused raster)."""
        term = cls.__new__(cls)
        term._build(np.asarray(rays, float), weights, triangles, areas, color, raster)
        return term

    def _build(self, rays, weights, triangles, areas, color, raster):
        valid, _, unknown = strict_outcomes(rays)
        power = np.where(valid, rays[:, 7], 0.) * np.where(valid, weights, 0.)
        if not np.isfinite(power).all() or np.any(power < 0):
            raise ValueError('Launch weights must be finite and nonnegative')
        self.triangles, self.areas = triangles, areas
        self.surrogate = valid[triangles].all(1)
        self.mean_power = power[triangles].mean(1)
        self.vertex_power = power
        self.positions = np.where(valid[:, None], rays[:, :2], 0.)
        self.unknown_vertices = int(np.count_nonzero(unknown))
        surrogate_rays = np.zeros((len(rays), 11))
        surrogate_rays[:, :2] = self.positions
        surrogate_rays[:, 7] = power
        surrogate_rays[:, 8] = valid
        # Triangles with a non-strict vertex are excluded from the raster too.
        self.raster_rays = surrogate_rays
        self.image = None if raster is None else np.asarray(raster(surrogate_rays, triangles, areas, color),
                                                            np.float64)


def residual_term(trace, weight, mesh, term, xy, color, width, height, sensor_width, sensor_height, cancel=None):
    """Signed FP64 residual image and outcome measures for one sample set."""
    _check(cancel)
    rays = np.asarray(trace(xy), float)
    weights = np.asarray(weight(xy), float)
    return residual_from_rays(rays, weights, mesh.locate(xy), term, color, width, height, sensor_width,
                              sensor_height)


def residual_parts(rays, weights, located, term, width, height, sensor_width, sensor_height):
    """Signed residual deposits of sample rays traced elsewhere, before colour and
    image scale: [(flat pixel index, value)] for the traced and surrogate terms.
    located = (index into the term's triangles, or -1; barycentric coordinates)."""
    count = len(rays)
    valid, loss, unknown = strict_outcomes(rays)
    traced = np.where(valid, rays[:, 7] * weights, 0.) / count
    column, row, inside = pixel_cells(np.where(valid, rays[:, 0], 0.), np.where(valid, rays[:, 1], 0.),
                                      sensor_width, sensor_height, width, height)
    keep = inside & valid
    parts = [(row[keep] * width + column[keep], traced[keep])]
    simplex, bary = located
    covered = simplex >= 0
    covered[covered] = term.surrogate[simplex[covered]]
    if covered.any():
        index = simplex[covered]
        cells = surrogate_cells(term.positions[term.triangles[index]], bary[covered], sensor_width, sensor_height,
                                width, height)
        surrogate = np.zeros(count)
        surrogate[covered] = -np.einsum('nk,nk->n', bary[covered],
                                       term.vertex_power[term.triangles[index]]) / count
        column = np.zeros(count, np.int64)
        row = np.zeros(count, np.int64)
        inside = np.zeros(count, bool)
        column[covered], row[covered], inside[covered] = cells
        parts.append((row[inside] * width + column[inside], surrogate[inside]))
    return parts, {'unknown_fraction': float(np.count_nonzero(unknown)) / count,
                   'unknown_weight': float(weights[unknown].sum()) / count,
                   'loss_fraction': float(np.count_nonzero(loss)) / count,
                   'statuses': status_counts(rays)}


def residual_from_rays(rays, weights, located, term, color, width, height, sensor_width, sensor_height):
    """The dense FP64 residual image of sample rays traced elsewhere (the per-map reference)."""
    parts, stats = residual_parts(rays, weights, located, term, width, height, sensor_width, sensor_height)
    scale = width * height / (sensor_width * sensor_height)
    image = np.zeros((height, width, 3))
    for flat, values in parts:
        for c in range(3):
            if color[c]:
                image[..., c] += np.bincount(flat, values * (color[c] * scale),
                                             minlength=height * width).reshape(height, width)
    return image, stats


class SparseImage:
    """Signed FP64 pixel deposits buffered across maps and reduced once.

    Each deposit stores the same per-channel product value * (colour * scale) the
    dense path forms; only the order of FP64 summation changes. The buffer is
    reduced into the image whenever it exceeds limit points, so memory stays
    bounded without dropping a sample."""

    def __init__(self, width, height, limit, stages):
        self.width, self.height, self.limit, self.stages = width, height, int(limit), stages
        self.image = np.zeros((height, width, 3))
        self.index, self.values = [], []
        self.count = self.points = self.peak = self.flushes = 0

    def add(self, flat, values, color, scale):
        weight = np.asarray(color, float) * scale
        if not len(flat):
            return
        self.index.append(flat)
        self.values.append(values[:, None] * weight[None, :])
        self.count += len(flat)
        self.points += len(flat)
        self.peak = max(self.peak, self.count)
        if self.count > self.limit:
            self.flush()

    def flush(self):
        if not self.index:
            return
        with self.stages('reduce', self.count):
            flat = np.concatenate(self.index)
            values = np.concatenate(self.values)
            for c in range(3):
                self.image[..., c] += np.bincount(flat, values[:, c],
                                                  minlength=self.height * self.width).reshape(self.height, self.width)
        self.flushes += 1
        self.index, self.values, self.count = [], [], 0

    def result(self):
        self.flush()
        return self.image


def _energy(image, sensor_width, sensor_height):
    height, width = image.shape[:2]
    return image.sum((0, 1)) * sensor_width * sensor_height / (width * height)


def _fused_raster(raster, terms, color):
    """One raster call over several maps, with one final FP32 readback."""
    rays, triangles, areas, offset = [], [], [], 0
    for term in terms:
        rays.append(term.raster_rays)
        triangles.append(term.triangles + offset)
        areas.append(term.areas)
        offset += len(term.raster_rays)
    return np.asarray(raster(np.concatenate(rays), np.ascontiguousarray(np.concatenate(triangles), np.int32),
                             np.concatenate(areas), color), np.float64)


def _options(strategy, raster, surrogate, levels, accumulate='dense'):
    if accumulate not in ('dense', 'sparse'):
        raise ValueError('Accumulation must be dense or sparse')
    if strategy == 'serial' and accumulate != 'dense':
        raise ValueError('The serial reference implements only dense accumulation')
    if strategy not in ('batched', 'serial'):
        raise ValueError('Strategy must be batched or serial')
    if raster not in ('per_map', 'fused'):
        raise ValueError('Raster must be per_map or fused')
    if surrogate not in ('uniform', 'refined'):
        raise ValueError('Surrogate must be uniform or refined')
    if strategy == 'serial' and (raster != 'per_map' or surrogate != 'uniform'):
        raise ValueError('The serial reference implements only the per-map uniform surrogate')
    if surrogate == 'refined' and not 1 <= int(levels) <= 3:
        raise ValueError('Refinement levels must be between 1 and 3')


def flare_control_variate(project, width, height, *, grid=33, samples=4096, replicates=4, seed=0, selected=None,
                          gpu=None, cancel=None, components=False, strategy='batched', raster='per_map',
                          surrogate='uniform', levels=2, max_ray_bytes=128 << 20, accumulate='dense',
                          max_sparse_points=1 << 22):
    """Control-variate flare image over the enumerated (or selected) reflection paths.

    strategy='batched' traces every path's vertices and residual samples in
    shared calls per band (max_ray_bytes targets host ray chunks, with a minimum
    of one complete map) and repeats the serial host arithmetic in the serial
    order. With raster='per_map' CPU results match strategy='serial' bit for bit;
    device grouping can introduce transport roundoff.
    raster='fused' rasterizes all maps of a band in one call (float32
    accumulation across maps; per-path mesh energies are then unavailable).
    surrogate='refined' uses production adaptive midpoint refinement (levels
    1-3) of the launch mesh as the surrogate; the full-disk residual is unchanged.
    accumulate='sparse' (batched only) buffers signed residual deposits across
    maps and reduces them once per replicate (or whenever max_sparse_points are
    buffered) instead of forming a dense image per map: the same products, FP64
    sums in a different order. Per-map energies come from the deposits.

    Returns (image, report) or, with components, (image, report, parts) where
    parts holds the FP64 mesh image and one residual image per replicate.
    A device failure restarts the whole frame on the CPU with the same samples.
    """
    from .render import DeviceError, render_dimensions
    render_dimensions(width, height)
    if replicates < 2:
        raise ValueError('At least two residual replicates are needed for an uncertainty')
    _options(strategy, raster, surrogate, levels, accumulate)
    arguments = (project, width, height, grid, samples, replicates, seed, selected, cancel, components, strategy,
                 raster, surrogate, int(levels), max_ray_bytes, accumulate, max_sparse_points)
    if gpu is not None:
        try:
            return _flare_frame(*arguments, gpu=gpu)
        except RuntimeError as error:
            result = _flare_frame(*arguments, gpu=None)
            result[1].update(fallback_reason=str(error), device_failed=isinstance(error, DeviceError))
            return result
    return _flare_frame(*arguments, gpu=None)


class _Totals:
    """Frame accumulation in the serial reference's order."""

    def __init__(self, width, height, replicates, bands, paths, sparse=None):
        self.mesh = np.zeros((height, width, 3))
        self.sparse = sparse
        self.residuals = [np.zeros((height, width, 3)) for _ in range(replicates)] if sparse is None else None
        self.rows = []
        self.unknown = np.zeros(replicates)
        self.unknown_upper = np.zeros((replicates, 3))
        self.statuses = np.zeros(13, np.int64)
        self.unknown_vertices = self.surrogates = 0
        self.replicates, self.bands, self.paths = replicates, bands, paths

    def term(self, term, path_mesh, sw, sh):
        if term.image is not None:
            self.mesh += term.image
            path_mesh += _energy(term.image, sw, sh)
        self.unknown_vertices += term.unknown_vertices
        self.surrogates += int(term.surrogate.sum())

    def residual(self, k, image, stats, path_residual, color, sw, sh):
        self.residuals[k] += image
        path_residual[k] += _energy(image, sw, sh)
        self.unknown = self.unknown + np.eye(self.replicates)[k] * stats['unknown_fraction'] / (
            self.bands * self.paths)
        self.unknown_upper[k] += color * stats['unknown_weight']
        self.statuses += stats['statuses']

    def residual_sparse(self, k, parts, stats, path_residual, color, scale):
        for flat, values in parts:
            self.sparse[k].add(flat, values, color, scale)
            path_residual[k] += values.sum() * np.asarray(color, float)
        self.unknown = self.unknown + np.eye(self.replicates)[k] * stats['unknown_fraction'] / (
            self.bands * self.paths)
        self.unknown_upper[k] += color * stats['unknown_weight']
        self.statuses += stats['statuses']

    def finish(self):
        if self.sparse is not None:
            self.residuals = [image.result() for image in self.sparse]

    def path(self, path, path_mesh, path_residual, fused):
        totals = path_mesh + path_residual
        self.rows.append({'path': list(path), 'mesh_energy': None if fused else path_mesh.tolist(),
                          'energy': None if fused else totals.mean(0).tolist(),
                          'energy_se': (totals.std(0, ddof=1) / np.sqrt(self.replicates)).tolist(),
                          'residual_energy': path_residual.mean(0).tolist()})


def _flare_frame(project, width, height, grid, samples, replicates, seed, selected, cancel, components, strategy,
                 raster_mode, surrogate, levels, max_ray_bytes, accumulate, max_sparse_points, *, gpu):
    from . import optics, _core
    from .physical_models import render_project
    from .render import reflection_paths, spectral_weights, validate_path
    stages = Stages()
    with stages('setup'):
        p, _ = render_project(project)
        sw, sh = p.sensor_width, p.sensor_height
        order = int(p.preview.get('reflection_order', 2))
        limit = int(p.preview.get('path_budget', 2048))
        paths = reflection_paths(p, order, limit) if selected is None else [tuple(path) for path in selected]
        for path in paths:
            validate_path(p, path)
        radius = p.surfaces[0].aperture
        z = p.positions()[0] - max(20, radius)
        direction = np.array([p.preview.get('light_x', .1), p.preview.get('light_y', .05), 1.])
        direction /= np.linalg.norm(direction)
        bands = len(p.wavelengths)
        colors = spectral_weights(p.wavelengths) / bands
        packs = [optics.packed(p, w) for w in p.wavelengths]
        mesh = LaunchMesh(grid, radius)
        sample_sets = [disk_samples(samples, radius, sample_generator('flare_residual', seed, k))
                       for k in range(replicates)]

    def raster(rays, triangles, areas, color):
        _check(cancel)
        with stages('raster', len(rays)):
            if gpu is not None:
                return gpu.raster_footprints(p, rays, triangles, areas, color, width, height)
            return _core.raster_footprints(rays[None], triangles, areas, color, width, height, sw, sh)

    def path_rows(path, count):
        nodes = np.zeros((count, 9), np.int32)
        nodes[:, 0] = len(path)
        nodes[:, 1:len(path) + 1] = path
        return nodes

    def trace_cpu(origins, path, band):
        with stages('transport', len(origins)):
            return optics.system_trace(p, packs[band], origins, np.tile(direction, (len(origins), 1)),
                                       p.image_plane(), path=list(path), wavelength=p.wavelengths[band])[0]

    def weight(xy):
        return np.ones(len(xy))
    sparse = None
    if accumulate == 'sparse':
        sparse = [SparseImage(width, height, max_sparse_points, stages) for _ in range(replicates)]
    totals = _Totals(width, height, replicates, bands, len(paths), sparse)
    if strategy == 'serial':
        for path in paths:
            path_mesh = np.zeros(3)
            path_residual = np.zeros((replicates, 3))
            for band, wavelength in enumerate(p.wavelengths):
                def trace(xy, band=band, wavelength=wavelength, path=path):
                    _check(cancel)
                    origins = np.column_stack([xy, np.full(len(xy), z)])
                    if gpu is not None:
                        with stages('transport', len(xy)):
                            return gpu.flare_vertices(p, origins, path_rows(path, len(xy)), wavelength, 'cuda',
                                                      cancel)
                    return trace_cpu(origins, path, band)
                term = MeshTerm(trace, weight, mesh, colors[band], width, height, sw, sh, raster, cancel)
                totals.term(term, path_mesh, sw, sh)
                for k, xy in enumerate(sample_sets):
                    with stages('host_residual'):
                        image, stats = residual_term(trace, weight, mesh, term, xy, colors[band], width, height, sw,
                                                     sh, cancel)
                    totals.residual(k, image, stats, path_residual, colors[band], sw, sh)
            totals.path(path, path_mesh, path_residual, False)
        refinement = None
    else:
        refinement = _flare_batched(p, paths, mesh, sample_sets, z, colors, width, height, sw, sh, gpu, cancel,
                                    stages, raster, path_rows, trace_cpu, totals, raster_mode, surrogate, levels,
                                    max_ray_bytes)
    totals.finish()
    mesh_image, residuals = totals.mesh, totals.residuals
    residual = np.mean(residuals, axis=0)
    image = mesh_image + residual
    replicate_energy = np.array([_energy(mesh_image + r, sw, sh) for r in residuals])
    lower = replicate_energy.mean(0)
    upper = lower + totals.unknown_upper.mean(0)
    unresolved = float(totals.unknown.mean())
    report = {
        'estimator': 'mesh_control_variate', 'experimental': True, 'estimate': True,
        'method': 'Production footprint raster of strictly valid launch-mesh triangles plus a signed FP64 residual '
                  'over uniform full-disk samples (traced power minus the affine/constant-power surrogate).',
        'target': 'Geometric transport of the native path trace and enabled physical models; numerical '
                  'convergence, not independent optical truth.',
        'backend': 'cuda' if gpu is not None else 'cpu', 'fallback_reason': None, 'device_failed': False,
        'strategy': strategy, 'raster': raster_mode, 'surrogate': surrogate, 'refinement': refinement,
        'max_ray_bytes': int(max_ray_bytes), 'accumulate': accumulate,
        'memory': _memory(sparse, max_sparse_points, len(sample_sets[0]) + len(mesh.xy), bands, max_ray_bytes,
                          len(paths)),
        'grid': mesh.grid, 'samples': samples, 'replicates': replicates, 'seed': seed,
        'sample_namespace': 'flare_residual', 'paths': len(paths), 'bands': bands,
        'mesh_raster': 'float32', 'mesh_energy': _energy(mesh_image, sw, sh).tolist(),
        'residual_energy': _energy(residual, sw, sh).tolist(),
        'energy': lower.tolist(), 'energy_se': (replicate_energy.std(0, ddof=1) / np.sqrt(replicates)).tolist(),
        'energy_interval': {'lower': lower.tolist(), 'upper': upper.tolist(), 'closed': bool(np.all(upper == lower))},
        'unresolved_fraction': unresolved, 'unknown_vertices': totals.unknown_vertices,
        'surrogate_triangles': totals.surrogates, 'statuses': totals.statuses.tolist(),
        'negative_pixels': int(np.count_nonzero(image < 0)), 'negative_sum': float(image[image < 0].sum()),
        'qualified': False, 'sampling_qualified': None,
        'numerical_qualified': unresolved == 0 and totals.unknown_vertices == 0,
        'uncertainty': 'Replicate spread of independently scrambled Sobol residuals; few replicates give a '
                       'diagnostic scale, not calibrated coverage.',
        'intensity_units': 'relative_irradiance', 'per_path': totals.rows, 'stages': stages.report(),
    }
    if components:
        return image, report, {'mesh': mesh_image, 'residual': residuals}
    return image, report


def _flare_batched(p, paths, mesh, sample_sets, z, colors, width, height, sw, sh, gpu, cancel, stages, raster,
                   path_rows, trace_cpu, totals, raster_mode, surrogate, levels, max_ray_bytes):
    """Shared transport per band and chunk of paths; host work in serial order."""
    replicates, samples = len(sample_sets), len(sample_sets[0])
    vertices = len(mesh.xy)
    launch = np.vstack([mesh.xy, *sample_sets])
    origins = np.column_stack([launch, np.full(len(launch), z)])
    vertex_origins = np.ascontiguousarray(origins[:vertices])
    bands = len(p.wavelengths)
    chunk = max(1, int(max_ray_bytes) // (len(launch) * 11 * 8 * bands))
    fused = raster_mode == 'fused'
    located = []
    for xy in sample_sets:
        with stages('locate'):
            located.append(mesh.locate(xy) if surrogate == 'uniform' else refined_shared(mesh, xy, levels))
    refinement = None
    if surrogate == 'refined':
        refinement = {'levels': levels, 'leaves': 0, 'base_triangles': 0, 'midpoint_rays': 0}

    def trace_rows(points, nodes, band):
        _check(cancel)
        if gpu is not None:
            with stages('transport', len(points)):
                return np.asarray(gpu.flare_vertices(p, np.ascontiguousarray(points), np.ascontiguousarray(nodes),
                                                     p.wavelengths[band], 'cuda', cancel), float)
        # The CPU trace takes one path per call. Group rows by an integer key of
        # their node row (a lexicographic row sort dominated whole frames).
        result = np.empty((len(points), 11))
        base = int(nodes.max(initial=0)) + 1
        if base ** nodes.shape[1] < 2 ** 62:
            key = nodes.astype(np.int64) @ (base ** np.arange(nodes.shape[1], dtype=np.int64))
            unique, first, inverse = np.unique(key, return_index=True, return_inverse=True)
            rows = nodes[first]
        else:
            rows, inverse = np.unique(nodes, axis=0, return_inverse=True)
        order = np.argsort(inverse.ravel(), kind='stable')
        bounds = np.searchsorted(inverse.ravel()[order], np.arange(len(rows) + 1))
        for index, row in enumerate(rows):
            chosen = order[bounds[index]:bounds[index + 1]]
            result[chosen] = trace_cpu(np.ascontiguousarray(points[chosen]), tuple(row[1:row[0] + 1]), band)
        return result

    for start in range(0, len(paths), chunk):
        stages.chunks += 1
        group = paths[start:start + chunk]
        nodes = np.concatenate([path_rows(path, len(launch)) for path in group])
        points = np.tile(origins, (len(group), 1))
        rays = [trace_rows(points, nodes, band).reshape(len(group), len(launch), 11) for band in range(bands)]
        maps = [[None] * bands for _ in group]
        for band in range(bands):
            if surrogate == 'refined':
                from .adaptive_flare import refine
                states = [[vertex_origins, rays[band][i, :vertices].copy(), mesh.triangles, mesh.areas]
                          for i in range(len(group))]
                with stages('refine'):
                    states, info = refine(p, states, group, p.wavelengths[band],
                                          lambda pts, rows, wavelength, c, band=band: trace_rows(pts, rows, band),
                                          levels, width, height, cancel)
                refinement['midpoint_rays'] += int(info['adaptive_traced_rays'])
                for i, (leaf_origins, leaf_rays, triangles, areas) in enumerate(states):
                    with stages('locate'):
                        locator = RefinedLocator(mesh, leaf_origins, triangles, areas, levels)
                    maps[i][band] = (leaf_rays, triangles, areas, locator)
                    refinement['leaves'] += len(triangles)
                    refinement['base_triangles'] += len(mesh.triangles)
            else:
                for i in range(len(group)):
                    maps[i][band] = (rays[band][i, :vertices], mesh.triangles, mesh.areas, None)
        terms = [[None] * bands for _ in group]
        for i, path in enumerate(group):
            path_mesh = np.zeros(3)
            path_residual = np.zeros((replicates, 3))
            for band in range(bands):
                _check(cancel)
                vertex_rays, triangles, areas, locator = maps[i][band]
                term = MeshTerm.from_rays(vertex_rays, np.ones(len(vertex_rays)), triangles, areas, colors[band],
                                          None if fused else raster)
                # Only fused raster needs the map after this loop, and only its raster rays.
                terms[i][band] = term if fused else None
                totals.term(term, path_mesh, sw, sh)
                term.image = None
                for k in range(replicates):
                    _check(cancel)
                    sample_rays = rays[band][i, vertices + k * samples:vertices + (k + 1) * samples]
                    where = located[k] if locator is None else locator.locate(located[k])
                    if totals.sparse is not None:
                        with stages('host_residual'):
                            parts, stats = residual_parts(sample_rays, np.ones(samples), where, term, width,
                                                          height, sw, sh)
                        totals.residual_sparse(k, parts, stats, path_residual, colors[band],
                                               width * height / (sw * sh))
                        continue
                    with stages('host_residual'):
                        image, stats = residual_from_rays(sample_rays, np.ones(samples), where, term, colors[band],
                                                          width, height, sw, sh)
                    totals.residual(k, image, stats, path_residual, colors[band], sw, sh)
            totals.path(path, path_mesh, path_residual, fused)
        if fused:
            for band in range(bands):
                totals.mesh += _fused_raster(raster, [terms[i][band] for i in range(len(group))], colors[band])
    return refinement


def _memory(sparse, limit, rows_per_map, bands, max_ray_bytes, maps):
    """Host buffer evidence: sparse deposit buffering and the ray chunk bound."""
    chunk_maps = max(1, int(max_ray_bytes) // (rows_per_map * 11 * 8 * bands))
    result = {'host_ray_chunk_bytes': min(maps, chunk_maps) * rows_per_map * 11 * 8 * bands,
              'max_sparse_points': int(limit) if sparse is not None else None}
    if sparse is not None:
        result.update(sparse_points=sum(s.points for s in sparse), sparse_peak_points=max(s.peak for s in sparse),
                      sparse_flushes=sum(s.flushes for s in sparse),
                      sparse_peak_bytes=max(s.peak for s in sparse) * (8 + 3 * 8))
    return result
