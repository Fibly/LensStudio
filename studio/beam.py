"""Adaptive area-beam flare integration (experimental; not a default route).

Each reflection path and spectral band is a map from the incident launch disk
to the sensor. Launch triangles are refined by edge-midpoint subdivision until
the traced map is locally affine within a position tolerance (in sensor
pixels), the transmitted power is locally linear within a relative tolerance,
no fold is detected, and mixed-validity triangles are small on the sensor.

Each final triangle is integrated over its four midpoint children, whose
vertices are all traced. A child with every vertex strictly valid is
rasterized with the production pixel-area rasterizer: its footprint is the
affine image, its density the mean of its vertex powers over its launch area,
plus a leaf-wide term (midpoint powers - corner powers) / 12 that makes the
leaf integral exact for quadratic power without changing linear power.
A child with mixed validity is clipped along a boundary polyline:
  - each mixed edge is bisected until its bracket is below a crossing tolerance
    in sensor pixels and in launch distance; the vertex's launch position is
    the bracket midpoint (the unbiased root estimate, which sets the clipped
    measure) and its ray is the traced valid end;
  - each chord of the polyline is checked at its midpoint by bisecting along
    the chord normal for the boundary; while the sagitta exceeds the position
    tolerance in pixels, or a fraction of the chord length (scale-free, so
    small, strongly curved features are refined as well as large ones), the
    boundary point is inserted and both halves are checked again;
  - two probes per child (kept and removed parts) detect more than one
    boundary, which forces subdivision of the leaf in the launch domain.

Full-domain witnesses (scrambled Sobol points over the whole launch disk)
compare traced outcomes with the integrated surrogate. A disagreement (an
opening or obstruction inside a triangle, or a position or power error beyond
tolerance) forces refinement of that triangle until it agrees or the level
limit is reached. Silence of a finite witness set is not proof that no hidden
feature exists; the report states witness counts and remaining disagreements.

Memory is bounded: maps are integrated in batches (max_maps) and each batch
persists at most max_points traced points (refinement midpoints and polygon
vertices, with a reserve for boundary vertices). Bisection, sagitta and probe
rays are traced without being stored. Work the budget cannot admit is counted
as unresolved, never silently dropped.

Every pixel measurement is the pixel-area (box) average of the integrated
footprints. Unknown transport outcomes are never treated as power or as known
loss: triangles touching them are excluded and their launch measure is
reported as an energy interval. The physical model is the native path trace
and the enabled physical models (render_project); this module only integrates.
"""
import numpy as np

from .pushforward import Stages, _check, disk_samples, sample_generator, status_counts, strict_outcomes

PRESETS = {
    # Crossing vertices sit inside the boundary by up to their bracket, bounded in
    # pixels (crossing_px) and relative to the edge in the launch domain
    # (crossing_fraction, which bounds misplaced launch measure even where the map
    # strongly demagnifies). Chord sagitta is bounded in pixels (position_px) and
    # relative to the chord (sagitta_ratio): the relative bound keeps the energy
    # error of a curved boundary scale-free.
    'fast': {'position_px': .25, 'power': .02, 'boundary_px': 1., 'crossing_px': .02, 'crossing_fraction': 1e-3,
             'sagitta_ratio': .015, 'max_levels': 7, 'witnesses': 1024, 'witness_passes': 1},
    'regular': {'position_px': .05, 'power': .005, 'boundary_px': .5, 'crossing_px': .002,
                'crossing_fraction': 1e-4, 'sagitta_ratio': .006, 'max_levels': 10, 'witnesses': 4096,
                'witness_passes': 2},
}
COMMON = {'max_points': 1 << 22, 'max_maps': 32, 'crossing_reserve': .25, 'max_sagitta_depth': 8, 'rim': None,
          'power_floor': .1, 'boundary_energy': None}
DEGENERATE_DET = 1e-10
CHILDREN = ((0, 3, 5), (3, 1, 4), (5, 4, 2), (3, 4, 5))  # (a, b, c, ab, bc, ca) indices of the four children
SPLIT_COST = 9  # traced midpoints a split may add: three per child, at most nine new per parent


class BeamBudgetError(Exception):
    """The persisted point budget cannot hold even the base mesh of one map batch.
    Not a device failure: retrying on another backend cannot help."""


def settings_for(quality, extra_presets=None, **overrides):
    if quality not in PRESETS:
        raise ValueError('Beam quality must be fast or regular')
    settings = {**PRESETS[quality], **COMMON, **(extra_presets or {}), **overrides}
    allowed = set(PRESETS['regular']) | set(COMMON) | set(extra_presets or {})
    unknown = set(settings) - allowed
    if unknown:
        raise ValueError('Unknown beam setting: ' + ', '.join(sorted(unknown)))
    return settings


class BeamMesh:
    """Launch-disk base mesh: a square pupil lattice inside 0.995 R and a dense rim.

    The rim polygon leaves circular segments between its chords and the disk
    edge (about (2 pi^2 / 3) / n^2 of the disk with n rim points, 1e-4 at the
    default 256). segment_fraction integrates them exactly: each part of a rim
    chord that is an edge of an integrated triangle adds the segment measure
    above it to that triangle, which carries it with its own footprint (the
    segment is at most R (1 - cos(pi / n)) deep in the launch domain).
    uncovered_fraction states the polygon gap that this closes."""

    def __init__(self, grid, radius, rim=None):
        from scipy.spatial import Delaunay
        from .optics import pupil
        self.grid, self.radius = int(grid), float(radius)
        rim = int(rim or max(256, 8 * self.grid))
        angle = np.linspace(0, 2 * np.pi, rim, endpoint=False)
        points = np.concatenate([pupil(self.grid, self.radius * .995),
                                 np.column_stack([np.cos(angle), np.sin(angle)]) * self.radius * (1 - 1e-9)])
        self._tri = Delaunay(points)
        self.xy = np.ascontiguousarray(points)
        self.rim = rim
        self.chord = self.radius * (1 - 1e-9) * np.cos(np.pi / rim)  # distance of each rim chord from the centre
        self.triangles = np.asarray(self._tri.simplices, np.int64)
        corners = points[self.triangles]
        cross = ((corners[:, 1, 0] - corners[:, 0, 0]) * (corners[:, 2, 1] - corners[:, 0, 1])
                 - (corners[:, 1, 1] - corners[:, 0, 1]) * (corners[:, 2, 0] - corners[:, 0, 0]))
        self.areas = np.abs(cross) * .5 / (np.pi * self.radius ** 2)
        self.uncovered_fraction = float(1 - self.areas.sum())

    def segment_fraction(self, p, q):
        """Disk measure (fraction) between the disk edge and the part p-q of a rim
        chord; zero for edges that do not lie on a rim chord."""
        result = np.zeros(len(p))
        near = (np.hypot(*p.T) >= self.chord * (1 - 1e-12)) & (np.hypot(*q.T) >= self.chord * (1 - 1e-12))
        if not near.any():
            return result
        p, q = p[near], q[near]
        middle = (p + q) / 2
        index = np.floor(np.mod(np.arctan2(middle[:, 1], middle[:, 0]), 2 * np.pi) / (2 * np.pi / self.rim))
        angle = (index + .5) * 2 * np.pi / self.rim
        normal = np.column_stack([np.cos(angle), np.sin(angle)])
        tangent = np.column_stack([-normal[:, 1], normal[:, 0]])
        tolerance = 1e-9 * self.radius
        on = (np.abs(np.einsum('ni,ni->n', p, normal) - self.chord) <= tolerance) & (
            np.abs(np.einsum('ni,ni->n', q, normal) - self.chord) <= tolerance)
        R = self.radius

        def primitive(y):
            y = np.clip(y, -R, R)
            return (y * np.sqrt(R * R - y * y) + R * R * np.arcsin(y / R)) / 2 - self.chord * y
        a, b = np.einsum('ni,ni->n', p, tangent), np.einsum('ni,ni->n', q, tangent)
        extra = np.where(on, np.abs(primitive(b) - primitive(a)), 0.)
        result[near] = extra / (np.pi * R * R)
        return result

    def locate(self, xy):
        simplex = self._tri.find_simplex(xy)
        bary = np.zeros((len(xy), 3))
        inside = simplex >= 0
        transform = self._tri.transform[simplex[inside]]
        partial = np.einsum('nij,nj->ni', transform[:, :2], xy[inside] - transform[:, 2])
        bary[inside, :2] = partial
        bary[inside, 2] = 1 - partial.sum(1)
        return simplex, bary


def _child_choice(bary):
    """Midpoint child containing each point, and its barycentrics in that child."""
    b0, b1, b2 = bary.T
    choice = np.where(b0 >= .5, 0, np.where(b1 >= .5, 1, np.where(b2 >= .5, 2, 3)))
    child = np.column_stack([1 - 2 * b2, 1 - 2 * b0, 1 - 2 * b1])
    corner = 2 * bary
    for index in range(3):
        pick = choice == index
        child[pick] = corner[pick]
        child[pick, index] -= 1
    return choice, child


def _cross(p0, p1, p2):
    return (p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1]) - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0])


class _Frame:
    """All maps of one batch in shared, map-tagged arrays."""

    def __init__(self, maps, mesh, colors, settings, width, height, sensor_width, sensor_height, trace, weight,
                 stages, cancel):
        self.maps, self.mesh, self.colors = maps, mesh, np.asarray(colors, float)
        self.s = settings
        self.width, self.height, self.sw, self.sh = width, height, sensor_width, sensor_height
        self.trace_fn, self.weight_fn, self.stages, self.cancel = trace, weight, stages, cancel
        self.base = len(mesh.triangles)
        self.disk_area = np.pi * mesh.radius ** 2
        count = len(maps)
        self.limit = int(settings['max_points'])
        self.reserve = int(settings['crossing_reserve'] * self.limit)
        edges = mesh.triangles[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
        base = len(mesh.xy) + len(np.unique(np.sort(edges, 1), axis=0))  # vertices and first-level midpoints
        if count * base > self.limit - self.reserve:
            raise BeamBudgetError(f'{count} maps of {base} base points exceed the point budget '
                                  f'({self.limit:,} with a {self.reserve:,} boundary reserve); lower max_maps')
        self.xy = np.empty((0, 2))
        self.pmap = np.empty(0, np.int64)
        self.rays = np.empty((0, 11))
        self.valid = np.empty(0, bool)
        self.unknown = np.empty(0, bool)
        self.power = np.empty(0)
        self.statuses = np.zeros(13, np.int64)
        self.traced = 0
        self.ephemeral = 0
        self._add_points(np.tile(mesh.xy, (count, 1)), np.repeat(np.arange(count), len(mesh.xy)))
        # Triangles: map k's base triangles are rows k*base .. (k+1)*base-1.
        offsets = (np.arange(count) * len(mesh.xy))[:, None, None]
        self.tri = (mesh.triangles[None].astype(np.int64) + offsets).reshape(-1, 3)
        self.tmap = np.repeat(np.arange(count), self.base)
        self.area = np.tile(mesh.areas, count)
        self.level = np.zeros(len(self.tri), np.int64)
        self.child = np.full(len(self.tri), -1, np.int64)
        self.mid = np.full((len(self.tri), 3), -1, np.int64)
        self.evaluated = np.zeros(len(self.tri), bool)
        self.probed = np.full((len(self.tri), 4), -1, np.int8)  # child topology verdict: -1 unprobed, 0 ok, 1 not
        self.edge_key = np.empty(0, np.int64)
        self.edge_point = np.empty(0, np.int64)
        self.cross_key = np.empty(0, np.int64)
        self.cross_point = np.empty(0, np.int64)
        self.map_scale = np.full(count, np.nan)
        self.boundary_bound = 0.  # launch-area x power bound of boundary leaves left unrefined (energy option)
        self.unresolved = {'position': 0, 'power': 0, 'fold': 0, 'boundary': 0, 'witness': 0, 'budget': 0,
                           'topology': 0, 'sagitta': 0}

    # ----------------------------------------------------------- transport
    def _trace(self, xy, pmap):
        _check(self.cancel)
        if not len(xy):
            return np.empty((0, 11))
        with self.stages('transport', len(xy)):
            rays = np.asarray(self.trace_fn(xy, pmap), float)
        self.traced += len(xy)
        self.statuses += status_counts(rays)
        return rays

    def _outcomes(self, xy, pmap, rays):
        valid, _, unknown = strict_outcomes(rays)
        weights = np.asarray(self.weight_fn(xy, pmap), float) if len(rays) else np.empty(0)
        power = np.where(valid, rays[:, 7], 0.) * np.where(valid, weights, 0.)
        if not np.isfinite(power).all() or np.any(power < 0):
            raise ValueError('Launch weights must be finite and nonnegative')
        return valid, unknown, power

    def _append(self, xy, pmap, rays):
        """Persist traced points; the budget was reserved before tracing."""
        if len(self.xy) + len(xy) > self.limit:
            raise BeamBudgetError('Persisted beam points would exceed max_points')
        valid, unknown, power = self._outcomes(xy, pmap, rays)
        start = len(self.xy)
        self.xy = np.concatenate([self.xy, xy])
        self.pmap = np.concatenate([self.pmap, pmap])
        self.rays = np.concatenate([self.rays, rays])
        self.valid = np.concatenate([self.valid, valid])
        self.unknown = np.concatenate([self.unknown, unknown])
        self.power = np.concatenate([self.power, power])
        return np.arange(start, start + len(xy))

    def _add_points(self, xy, pmap):
        return self._append(xy, pmap, self._trace(xy, pmap))

    def _probe(self, xy, pmap):
        """Trace without storing: bisection, sagitta and topology rays."""
        rays = self._trace(xy, pmap)
        self.ephemeral += len(xy)
        valid, unknown, power = self._outcomes(xy, pmap, rays)
        return rays, valid, unknown, power

    def free(self, reserve=True):
        return self.limit - len(self.xy) - (self.reserve if reserve else 0)

    def _affordable(self, parents):
        """The largest parents whose subdivision fits the refinement budget."""
        fit = max(0, self.free() // SPLIT_COST)
        if len(parents) <= fit:
            return parents
        order = np.argsort(-self.area[parents], kind='stable')
        self.unresolved['budget'] += len(parents) - fit
        return np.sort(parents[order[:fit]])

    def pixels(self, index):
        return self._pixels_of(self.rays[index])

    def _pixels_of(self, rays):
        return np.stack([(.5 - rays[..., 0] / self.sw) * self.width, (.5 + rays[..., 1] / self.sh) * self.height], -1)

    # --------------------------------------------------------- refinement
    def _midpoints(self, triangles):
        a, b, c = self.tri[triangles].T
        pairs = np.stack([np.stack([a, b], -1), np.stack([b, c], -1), np.stack([c, a], -1)], 1).reshape(-1, 2)
        lo, hi = pairs.min(1), pairs.max(1)
        keys = lo * (1 << 32) + hi
        unique, inverse = np.unique(keys, return_inverse=True)
        where = np.searchsorted(self.edge_key, unique)
        found = (where < len(self.edge_key)) & (self.edge_key[np.minimum(where, len(self.edge_key) - 1)] == unique) \
            if len(self.edge_key) else np.zeros(len(unique), bool)
        index = np.empty(len(unique), np.int64)
        index[found] = self.edge_point[where[found]]
        missing = ~found
        if missing.any():
            ulo, uhi = unique[missing] >> 32, unique[missing] & ((1 << 32) - 1)
            index[missing] = self._add_points((self.xy[ulo] + self.xy[uhi]) * .5, self.pmap[ulo])
            keys_all = np.concatenate([self.edge_key, unique[missing]])
            points_all = np.concatenate([self.edge_point, index[missing]])
            order = np.argsort(keys_all, kind='stable')
            self.edge_key, self.edge_point = keys_all[order], points_all[order]
        self.mid[triangles] = index[inverse].reshape(-1, 3)

    def _six(self, triangles):
        return np.concatenate([self.tri[triangles], self.mid[triangles]], 1)

    def refine(self, pending):
        """Evaluate pending triangles level by level, subdividing where needed."""
        s = self.s
        while len(pending):
            _check(self.cancel)
            self._midpoints(pending)
            six = self._six(pending)
            valid = self.valid[six]
            every, some = valid.all(1), valid.any(1)
            mixed = some & ~every
            position = self.pixels(six.ravel()).reshape(len(six), 6, 2)
            power = self.power[six]
            split_position = np.zeros(len(six), bool)
            split_power = np.zeros(len(six), bool)
            fold = np.zeros(len(six), bool)
            if every.any():
                pv, wv = position[every], power[every]
                edges = ((0, 1, 3), (1, 2, 4), (2, 0, 5))
                error = np.max([np.linalg.norm(pv[:, m] - .5 * (pv[:, i] + pv[:, j]), axis=1)
                                for i, j, m in edges], axis=0)
                # Relative to the local mean, floored at a fraction of the map's
                # peak power: near-zero power cannot demand unbounded refinement.
                scale = np.maximum(wv.mean(1), s['power_floor'] * self._peak()[self.tmap[pending[every]]])
                scale = np.maximum(scale, 1e-300)
                deviation = np.max([np.abs(wv[:, m] - .5 * (wv[:, i] + wv[:, j])) for i, j, m in edges], axis=0)
                split_position[every] = error > s['position_px']
                split_power[every] = deviation / scale > s['power']
                dets = []
                for i, j, k in CHILDREN:
                    u, v = pv[:, j] - pv[:, i], pv[:, k] - pv[:, i]
                    dets.append(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0])
                dets = np.array(dets)
                significant = np.abs(dets) >= DEGENERATE_DET
                fold[every] = ((dets > 0) & significant).any(0) & ((dets < 0) & significant).any(0)
                # Largest sensor stretch of each map's launch edges so far.
                launch = self.xy[six[every][:, :3]]
                stretch = np.max([np.linalg.norm(pv[:, i] - pv[:, j], axis=1)
                                  / np.maximum(np.linalg.norm(launch[:, i] - launch[:, j], axis=1), 1e-300)
                                  for i, j in ((0, 1), (1, 2), (2, 0))], axis=0)
                np.fmax.at(self.map_scale, self.tmap[pending[every]], stretch)
            split_boundary = np.zeros(len(six), bool)
            if mixed.any():
                # Sensor size of the whole leaf: its launch diameter times the local
                # stretch measured between its valid points, or the map's largest
                # stretch when fewer than two points transmit (unknown: split).
                pm, vm = position[mixed], valid[mixed]
                xm = self.xy[six[mixed]]
                mapped = np.linalg.norm(np.where(vm[..., None], pm, -np.inf).max(1)
                                        - np.where(vm[..., None], pm, np.inf).min(1), axis=1)
                spread = np.linalg.norm(np.where(vm[..., None], xm, -np.inf).max(1)
                                        - np.where(vm[..., None], xm, np.inf).min(1), axis=1)
                diameter = np.max([np.linalg.norm(xm[:, i] - xm[:, j], axis=1) for i, j in ((0, 1), (1, 2), (2, 0))],
                                  axis=0)
                local = np.where((vm.sum(1) >= 2) & (spread > 0), mapped / np.where(spread > 0, spread, 1.),
                                 self.map_scale[self.tmap[pending[mixed]]])
                size = np.where(np.isfinite(local), local * diameter, np.inf)
                split_boundary[mixed] = size > s['boundary_px']
                if s.get('boundary_energy') is not None:
                    # Integral-only maps: an indicator, not a bound on unseen power.
                    indicator = self.area[pending[mixed]] * np.where(vm, power[mixed], 0.).max(1)
                    small = indicator <= s['boundary_energy'] * self._totals()[self.tmap[pending[mixed]]]
                    self.boundary_bound += float(indicator[small & split_boundary[mixed]].sum())
                    split_boundary[mixed] &= ~small
            split = split_position | split_power | fold | split_boundary
            self.evaluated[pending] = True
            allowed = self.level[pending] < s['max_levels']
            for name, flag in (('position', split_position), ('power', split_power), ('fold', fold),
                               ('boundary', split_boundary)):
                self.unresolved[name] += int(np.count_nonzero(flag & ~allowed))
            pending = self._split(self._affordable(pending[split & allowed]))

    def _split(self, parents):
        if not len(parents):
            return parents
        six = self._six(parents)
        children = np.stack([six[:, list(index)] for index in CHILDREN], 1).reshape(-1, 3)
        start = len(self.tri)
        self.tri = np.concatenate([self.tri, children])
        self.tmap = np.concatenate([self.tmap, np.repeat(self.tmap[parents], 4)])
        self.area = np.concatenate([self.area, np.repeat(self.area[parents] * .25, 4)])
        self.level = np.concatenate([self.level, np.repeat(self.level[parents] + 1, 4)])
        self.child = np.concatenate([self.child, np.full(len(children), -1, np.int64)])
        self.mid = np.concatenate([self.mid, np.full((len(children), 3), -1, np.int64)])
        self.evaluated = np.concatenate([self.evaluated, np.zeros(len(children), bool)])
        self.probed = np.concatenate([self.probed, np.full((len(children), 4), -1, np.int8)])
        self.child[parents] = start + 4 * np.arange(len(parents))
        return np.arange(start, len(self.tri))

    def _totals(self):
        """Running integral of each map over its current leaves (area x mean point power)."""
        leaves = np.flatnonzero((self.child < 0) & self.evaluated)
        total = np.zeros(len(self.maps))
        np.add.at(total, self.tmap[leaves], self.area[leaves] * self.power[self._six(leaves)].mean(1))
        return np.maximum(total, 1e-300)

    def _peak(self):
        """Largest traced power of each map so far."""
        peak = np.zeros(len(self.maps))
        np.maximum.at(peak, self.pmap, self.power)
        return peak

    # ----------------------------------------------------------- witnesses
    def locate(self, xy, pmap):
        """Leaf triangle, its midpoint child and barycentrics in that child, per point."""
        simplex, bary = self.mesh.locate(xy)
        node = np.where(simplex >= 0, pmap * self.base + simplex, -1)
        inside = node >= 0
        while True:
            deeper = inside.copy()
            deeper[inside] = self.child[node[inside]] >= 0
            if not deeper.any():
                break
            choice, bary[deeper] = _child_choice(bary[deeper])
            node[deeper] = self.child[node[deeper]] + choice
        choice = np.full(len(xy), -1)
        sub = np.zeros_like(bary)
        if inside.any():
            choice[inside], sub[inside] = _child_choice(bary[inside])
        return node, choice, sub

    def witness(self, xy, pmap):
        """Trace witnesses, compare with the surrogate, and return disagreeing leaves."""
        rays, valid, unknown, power = self._probe(xy, pmap)
        node, choice, bary = self.locate(xy, pmap)
        inside = node >= 0
        counts = {'witnesses': len(xy), 'outside_mesh': int(np.count_nonzero(~inside)),
                  'unknown': int(np.count_nonzero(unknown)), 'opening': 0, 'obstruction': 0, 'position': 0,
                  'power': 0, 'boundary_unchecked': 0}
        bad = np.zeros(len(xy), bool)
        idx = np.flatnonzero(inside & ~unknown)
        if len(idx):
            six = self._six(node[idx])
            corners = np.take_along_axis(six, np.array(CHILDREN)[choice[idx]], 1)
            cvalid = self.valid[corners]
            every, none = cvalid.all(1), ~cvalid.any(1)
            opening = none & valid[idx]
            obstruction = every & ~valid[idx]
            ok = every & valid[idx]
            position = np.zeros(len(idx), bool)
            power_bad = np.zeros(len(idx), bool)
            if ok.any():
                mapped = self.pixels(corners[ok].ravel()).reshape(-1, 3, 2)
                predicted = np.einsum('nk,nkd->nd', bary[idx][ok], mapped)
                traced = self._pixels_of(rays[idx[ok]])
                position[ok] = np.linalg.norm(predicted - traced, axis=1) > self.s['position_px']
                mean = self.power[corners[ok]].mean(1)
                floor = self.s['power_floor'] * self._peak()[pmap[idx[ok]]]
                power_bad[ok] = np.abs(power[idx[ok]] - mean) > self.s['power'] * np.maximum(np.maximum(mean, floor),
                                                                                             1e-300)
            counts.update(opening=int(opening.sum()), obstruction=int(obstruction.sum()),
                          position=int(position.sum()), power=int(power_bad.sum()),
                          boundary_unchecked=int(np.count_nonzero(~every & ~none)))
            bad[idx] = opening | obstruction | position | power_bad
        return np.unique(node[bad]), counts

    def witness_pass(self, xy, pmap):
        """Refine disagreeing leaves until the same witnesses agree or levels run out."""
        history = []
        for _ in range(self.s['max_levels'] + 1):
            leaves, counts = self.witness(xy, pmap)
            history.append(counts)
            leaves = leaves[self.level[leaves] < self.s['max_levels']]
            if not len(leaves):
                break
            affordable = self._affordable(leaves)
            if not len(affordable):
                break
            self.refine(self._split(affordable))
        final, counts = self.witness(xy, pmap)
        self.unresolved['witness'] += len(final)
        return history, counts

    # ---------------------------------------------------------- integration
    def integrate(self):
        """Raster triangles (global point indices) and launch-area fractions per map.

        Each clipped child is checked by two probes, at the centroids of its kept
        and removed parts. A disagreement means more than one boundary crosses
        the child, so its leaf is subdivided in the launch domain, whatever its
        size on the sensor, and integration repeats."""
        crossings = {'edges': 0, 'iterations': 0, 'unknown': 0, 'probes': 0, 'inconsistent': 0,
                     'sagitta_checks': 0, 'sagitta_points': 0}
        for _ in range(self.s['max_levels'] + 2):
            _check(self.cancel)
            result, inconsistent = self._integrate_once(crossings)
            crossings['inconsistent'] += len(inconsistent)
            if self.s.get('boundary_energy') is not None and len(inconsistent):
                six = self._six(inconsistent)
                indicator = self.area[inconsistent] * np.where(self.valid[six], self.power[six], 0.).max(1)
                small = indicator <= self.s['boundary_energy'] * self._totals()[self.tmap[inconsistent]]
                self.boundary_bound += float(indicator[small].sum())
                inconsistent = inconsistent[~small]
            retry = inconsistent[self.level[inconsistent] < self.s['max_levels']]
            retry = self._affordable(retry)
            if not len(retry):
                self.unresolved['topology'] += len(inconsistent)
                # Launch measure (disk fraction, summed over maps) the unresolved leaves may misassign.
                crossings['topology_measure'] = float(self.area[inconsistent].sum())
                break
            self.refine(self._split(retry))
        triangles, areas, maps, unknown_area, info = result
        return triangles, areas, maps, unknown_area, {**info, **crossings}

    def _integrate_once(self, crossings):
        leaves = np.flatnonzero((self.child < 0) & self.evaluated)
        six = self._six(leaves)
        subs = np.stack([six[:, list(index)] for index in CHILDREN], 1).reshape(-1, 3)
        sub_area = np.repeat(self.area[leaves] * .25, 4)
        sub_map = np.repeat(self.tmap[leaves], 4)
        valid = self.valid[subs]
        every = valid.all(1)
        mixed = valid.any(1) & ~every
        unknown_area = np.zeros(len(self.maps))
        touched = self.unknown[subs].any(1)
        np.add.at(unknown_area, sub_map[touched], sub_area[touched] + self._segments(subs[touched]))
        # Fully valid leaves: per-child vertex means are exact for linear power; adding
        # (sum of midpoint powers - sum of corner powers) / 12 to each child makes the
        # leaf integral exact for quadratic power (unchanged for linear power). The
        # raster carries it as a scale of the child's launch measure.
        scale = np.ones(len(subs))
        whole = np.repeat(self.valid[six].all(1), 4)
        if whole.any():
            power = self.power[six]
            delta = np.repeat((power[:, 3:].sum(1) - power[:, :3].sum(1)) / 12, 4)
            mean = self.power[subs].mean(1)
            target = mean + delta
            usable = whole & (mean > 0) & (target >= 0)
            scale[usable] = target[usable] / mean[usable]
            self.quadratic_fallback = int(np.count_nonzero(whole & ~usable & (delta != 0)))
        triangles = [subs[every]]
        areas = [sub_area[every] * scale[every]]
        maps = [sub_map[every]]
        inconsistent = np.empty(0, np.int64)
        if mixed.any():
            rows = np.flatnonzero(mixed)
            fans, fan_areas, fan_maps, bad = self._clip(subs[mixed], valid[mixed], sub_map[mixed], crossings,
                                                        (leaves[rows // 4], rows % 4))
            triangles.append(fans)
            areas.append(fan_areas)
            maps.append(fan_maps)
            inconsistent = np.unique(leaves[rows[bad] // 4])
        # A uniform child (all vertices transmit, or none does) must agree at its
        # centroid; otherwise it holds an opening or obstruction its vertices miss.
        # Only leaves holding a boundary (a mixed child) are probed here, where a child can
        # have every vertex on an open boundary; elsewhere hidden features are the witnesses' job.
        boundary_leaf = np.repeat(mixed.reshape(-1, 4).any(1), 4)
        uniform = np.flatnonzero((every | ~valid.any(1)) & ~touched & boundary_leaf)
        leaf_u, child_u = leaves[uniform // 4], uniform % 4
        new = uniform[self.probed[leaf_u, child_u] < 0]
        if len(new):
            _, inside, unknown, _ = self._probe(self.xy[subs[new]].mean(1), sub_map[new])
            crossings['probes'] += len(new)
            self.probed[leaves[new // 4], new % 4] = ((inside != every[new]) & ~unknown).astype(np.int8)
        disagree = uniform[self.probed[leaf_u, child_u] == 1]
        if len(disagree):
            crossings['uniform_disagree'] = crossings.get('uniform_disagree', 0) + len(disagree)
            inconsistent = np.union1d(inconsistent, leaves[disagree // 4])
        triangles = np.concatenate(triangles)
        areas = np.concatenate(areas) + self._segments(triangles)
        info = {'leaves': int(len(leaves)), 'max_level': int(self.level[leaves].max(initial=0)),
                'mixed_children': int(mixed.sum()), 'points': int(len(self.xy)),
                'quadratic_fallback': getattr(self, 'quadratic_fallback', 0)}
        return (triangles, areas, np.concatenate(maps), unknown_area, info), inconsistent

    def _segments(self, triangles):
        """Rim-segment measure above the edges of each triangle that lie on rim chords."""
        extra = np.zeros(len(triangles))
        for i, j in ((0, 1), (1, 2), (2, 0)):
            extra += self.mesh.segment_fraction(self.xy[triangles[:, i]], self.xy[triangles[:, j]])
        return extra

    def _bisect(self, v, u, vmap, v_rays, launch, crossings, settled=None):
        """Bisect brackets (v transmits, u does not) by ephemeral rays until each is
        below crossing_px on the sensor and below its launch tolerance, or until
        settled(v, u, v_rays) reports that a row needs no more precision."""
        v, u, v_rays = v.copy(), u.copy(), v_rays.copy()
        scale = self._scale(vmap)
        for _ in range(64):
            bracket = np.linalg.norm(v - u, axis=1)
            active = (bracket * scale > self.s['crossing_px']) | (bracket > launch)
            if settled is not None:
                active &= ~settled(v, u, v_rays)
            if not active.any():
                break
            crossings['iterations'] += 1
            mid = (v[active] + u[active]) * .5
            rays, ok, unknown, _ = self._probe(mid, vmap[active])
            crossings['unknown'] += int(np.count_nonzero(unknown))
            rows = np.flatnonzero(active)
            v[rows[ok]] = mid[ok]
            v_rays[rows[ok]] = rays[ok]
            u[rows[~ok]] = mid[~ok]
        return v, u, v_rays

    def _persist(self, xy, pmap, rays, fallback):
        """Store boundary vertices within the point budget; beyond it keep the
        fallback vertex (already stored) and count the shortfall."""
        room = max(0, self.limit - len(self.xy))
        result = np.asarray(fallback, np.int64).copy()
        take = min(room, len(xy))
        if take:
            result[:take] = self._append(xy[:take], pmap[:take], rays[:take])
        if take < len(xy):
            self.unresolved['budget'] += len(xy) - take
        return result

    def _crossings(self, good, bad, crossings):
        """Crossing vertex per mixed edge: bisected once, cached by edge, stored."""
        keys = np.minimum(good, bad) * (1 << 32) + np.maximum(good, bad)
        unique, first, inverse = np.unique(keys, return_index=True, return_inverse=True)
        where = np.searchsorted(self.cross_key, unique)
        found = np.zeros(len(unique), bool)
        if len(self.cross_key):
            found = (where < len(self.cross_key)) & (self.cross_key[np.minimum(where, len(self.cross_key) - 1)]
                                                     == unique)
        point = np.empty(len(unique), np.int64)
        point[found] = self.cross_point[where[found]]
        missing = np.flatnonzero(~found)
        if len(missing):
            crossings['edges'] += len(missing)
            g, b = good[first[missing]], bad[first[missing]]
            launch = np.linalg.norm(self.xy[g] - self.xy[b], axis=1) * self.s['crossing_fraction']
            v, u, v_rays = self._bisect(self.xy[g], self.xy[b], self.pmap[g], self.rays[g], launch, crossings)
            # The vertex's launch position is the bracket midpoint (the unbiased root
            # estimate, which sets the clipped measure); its ray is the transmitting end.
            point[missing] = self._persist((v + u) * .5, self.pmap[g], v_rays, g)
            keys_all = np.concatenate([self.cross_key, unique[missing]])
            points_all = np.concatenate([self.cross_point, point[missing]])
            order = np.argsort(keys_all, kind='stable')
            self.cross_key, self.cross_point = keys_all[order], points_all[order]
        return point[inverse]

    def _clip(self, subs, valid, sub_map, crossings, ident):
        # Crossing vertices per mixed edge, shared by the two children that meet there.
        pairs = np.stack([subs[:, [0, 1]], subs[:, [1, 2]], subs[:, [2, 0]]], 1).reshape(-1, 2)
        flags = np.stack([valid[:, [0, 1]], valid[:, [1, 2]], valid[:, [2, 0]]], 1).reshape(-1, 2)
        crossing = flags[:, 0] != flags[:, 1]
        good = np.where(flags[crossing, 0], pairs[crossing, 0], pairs[crossing, 1])
        bad = np.where(flags[crossing, 0], pairs[crossing, 1], pairs[crossing, 0])
        lookup = np.full(len(pairs), -1, np.int64)
        lookup[np.flatnonzero(crossing)] = self._crossings(good, bad, crossings)
        lookup = lookup.reshape(-1, 3)  # crossing vertex on edges (0-1, 1-2, 2-0)
        count = valid.sum(1)
        anchor = np.empty(len(subs), np.int64)
        start = np.empty(len(subs), np.int64)
        end = np.empty(len(subs), np.int64)
        kept = np.zeros((len(subs), 2))
        removed = np.zeros((len(subs), 2))
        corner = self.xy[subs]
        whole = np.abs(_cross(corner[:, 0], corner[:, 1], corner[:, 2])) * .5
        kept_area = np.zeros(len(subs))
        extra, extra_rows = [], []
        one = np.flatnonzero(count == 1)
        if len(one):
            r = np.argmax(valid[one], 1)
            a, b, c = subs[one, r], subs[one, (r + 1) % 3], subs[one, (r + 2) % 3]
            x_ab, x_ca = lookup[one, r], lookup[one, (r + 2) % 3]
            anchor[one], start[one], end[one] = a, x_ab, x_ca
            kept[one] = (self.xy[a] + self.xy[x_ab] + self.xy[x_ca]) / 3
            removed[one] = (self.xy[x_ab] + self.xy[b] + self.xy[c] + self.xy[x_ca]) / 4
            kept_area[one] = np.abs(_cross(self.xy[a], self.xy[x_ab], self.xy[x_ca])) * .5
        two = np.flatnonzero(count == 2)
        if len(two):
            r = np.argmin(valid[two], 1)            # the invalid corner C
            c, a, b = subs[two, r], subs[two, (r + 1) % 3], subs[two, (r + 2) % 3]
            x_bc, x_ca = lookup[two, (r + 2) % 3], lookup[two, r]
            anchor[two], start[two], end[two] = a, x_bc, x_ca
            extra.append(np.stack([a, b, x_bc], 1))
            extra_rows.append(two)
            kept[two] = (self.xy[a] + self.xy[b] + self.xy[x_bc] + self.xy[x_ca]) / 4
            removed[two] = (self.xy[c] + self.xy[x_ca] + self.xy[x_bc]) / 3
            kept_area[two] = whole[two] - np.abs(_cross(self.xy[c], self.xy[x_ca], self.xy[x_bc])) * .5
        # One boundary per child: its kept part must transmit, its removed part must not.
        # A part smaller than the crossing uncertainty (2 crossing_fraction of the
        # child, e.g. the sliver left when a boundary passes through a vertex) is not
        # probed: its whole measure is within the crossing error, and its centroid
        # lies within a bracket of the boundary, where a probe carries no topology.
        # Leaves and their crossings never change, so each child is probed once.
        leaf, child = ident
        new = np.flatnonzero(self.probed[leaf, child] < 0)
        if len(new):
            floor = 2 * self.s['crossing_fraction'] * whole[new]
            check_kept = kept_area[new] > floor
            check_removed = whole[new] - kept_area[new] > floor
            _, inside, _, _ = self._probe(np.concatenate([kept[new][check_kept], removed[new][check_removed]]),
                                          np.concatenate([sub_map[new][check_kept], sub_map[new][check_removed]]))
            crossings['probes'] += int(check_kept.sum() + check_removed.sum())
            wrong = np.zeros(len(new), bool)
            wrong[check_kept] |= ~inside[:check_kept.sum()]
            wrong[check_removed] |= inside[check_kept.sum():]
            self.probed[leaf[new], child[new]] = wrong.astype(np.int8)
        bad = self.probed[leaf, child] == 1
        corners = self.xy[subs]
        edge = np.max([np.linalg.norm(corners[:, i] - corners[:, j], axis=1) for i, j in ((0, 1), (1, 2), (2, 0))],
                      axis=0)
        seg_s, seg_e, seg_a, seg_row = self._polyline(start, end, anchor, np.arange(len(subs)), sub_map, edge,
                                                      crossings)
        fans = np.concatenate([np.stack([seg_a, seg_s, seg_e], 1), *extra])
        owners = np.concatenate([seg_row, *extra_rows])
        p = self.xy[fans]
        area = np.abs(_cross(p[:, 0], p[:, 1], p[:, 2])) * .5 / self.disk_area
        return fans, area, sub_map[owners], np.flatnonzero(bad)

    def _polyline(self, start, end, anchor, row, sub_map, edge, crossings):
        """Refine each boundary chord until its sagitta is within tolerance.

        The boundary point near a chord's midpoint is found by bisecting along the
        chord normal between a transmitting point (toward the anchor) and a
        blocked one; when the bracket cannot be formed the chord is kept (the
        topology probes cover that case). The relative bound is floored at the
        launch uncertainty of the chord's endpoints (crossing estimates within
        crossing_fraction of their child's edge): below it a sagitta is not
        resolvable. A chord is also settled when its sagitta measure (sagitta x
        chord) is below that of the crossing uncertainty along the child's edges
        (crossing_fraction x edge^2): at a corner of the boundary the sagitta stays
        proportional to the chord, but its measure falls quadratically. At the
        depth limit the remaining chords are checked and those still failing are
        counted as unresolved."""
        s = self.s
        done_s, done_e, done_a, done_r = [], [], [], []
        for depth in range(int(s['max_sagitta_depth']) + 1):
            if not len(start):
                break
            p0, p1, pa = self.xy[start], self.xy[end], self.xy[anchor]
            chord = p1 - p0
            length = np.linalg.norm(chord, axis=1)
            normal = np.column_stack([-chord[:, 1], chord[:, 0]]) / np.maximum(length, 1e-300)[:, None]
            middle = (p0 + p1) * .5
            normal *= np.where(np.einsum('ni,ni->n', normal, pa - middle) < 0, -1., 1.)[:, None]
            check = length > 0
            final = depth == int(s['max_sagitta_depth'])
            insert = np.zeros(len(start), bool)
            point = np.full(len(start), -1, np.int64)
            idx = np.flatnonzero(check)
            if len(idx):
                maps_all = sub_map[row[idx]]
                limit_all = np.maximum(s['sagitta_ratio'] * length[idx], 2 * s['crossing_fraction'] * edge[row[idx]])
                crossings['sagitta_checks'] += len(idx)

                def settled_for(rows, maps_rows):
                    centre, axis = middle[rows], normal[rows]
                    limit = np.maximum(s['sagitta_ratio'] * length[rows], 2 * s['crossing_fraction'] * edge[row[rows]])
                    measure = s['crossing_fraction'] * edge[row[rows]] ** 2
                    chord_b = length[rows]
                    mapped_mid = .5 * (self.pixels(start[rows]) + self.pixels(end[rows]))
                    scale_b = self._scale(maps_rows)

                    def settled(v, u, v_rays):
                        # Stop once the bracket shows the sagitta is within both bounds.
                        reach = np.maximum(np.abs(np.einsum('ni,ni->n', v - centre, axis)),
                                           np.abs(np.einsum('ni,ni->n', u - centre, axis)))
                        drift = np.linalg.norm(self._pixels_of(v_rays) - mapped_mid, axis=1)
                        slack = np.linalg.norm(v - u, axis=1) * scale_b
                        launch = (reach <= limit) | (reach * chord_b <= measure)
                        return launch & (drift + slack <= s['position_px'])
                    return settled, centre, axis, limit, measure, chord_b, mapped_mid
                # First the tight bracket: a transmitting point at +limit and a blocked one at
                # -limit along the chord normal place the boundary within the limit (the same
                # single-crossing assumption as the bisection), settling most chords in two rays.
                reach = np.minimum(limit_all, .5 * length[idx])[:, None]
                tight_in, tight_out = middle[idx] + normal[idx] * reach, middle[idx] - normal[idx] * reach
                tight_rays, in_ok, _, _ = self._probe(tight_in, maps_all)
                _, out_ok, _, _ = self._probe(tight_out, maps_all)
                done_tight = np.zeros(len(idx), bool)
                pair = np.flatnonzero(in_ok & ~out_ok)
                if len(pair):
                    settled, *_ = settled_for(idx[pair], maps_all[pair])
                    done_tight[pair] = settled(tight_in[pair], tight_out[pair], tight_rays[pair])
                crossings['sagitta_tight'] = crossings.get('sagitta_tight', 0) + int(done_tight.sum())
                idx = idx[~done_tight]
                maps = maps_all[~done_tight]
                half = (.5 * length[idx])[:, None]
                inner = middle[idx] + normal[idx] * half
                outer = middle[idx] - normal[idx] * half
                inner_rays, inner_ok, _, _ = self._probe(inner, maps)
                _, outer_ok, _, _ = self._probe(outer, maps)
                bracket = inner_ok & ~outer_ok
                if bracket.any():
                    rows_b = idx[bracket]
                    settled, centre, axis, limit, measure, chord_b, mapped_mid = settled_for(rows_b, maps[bracket])
                    v, u, v_rays = self._bisect(inner[bracket], outer[bracket], maps[bracket], inner_rays[bracket],
                                                length[rows_b] * s['crossing_fraction'], crossings, settled)
                    root = (v + u) * .5
                    sag_launch = np.abs(np.einsum('ni,ni->n', root - centre, axis))
                    sag_px = np.linalg.norm(self._pixels_of(v_rays) - mapped_mid, axis=1)
                    need = ~settled(v, u, v_rays) & ((sag_px > s['position_px'])
                                                     | ((sag_launch > limit) & (sag_launch * chord_b > measure)))
                    if final:
                        self.unresolved['sagitta'] += int(need.sum())
                        need[:] = False
                    if need.any():
                        chosen = rows_b[need]
                        fallback = np.full(len(chosen), -1, np.int64)
                        stored = self._persist(root[need], maps[bracket][need], v_rays[need], fallback)
                        ok = stored >= 0
                        point[chosen[ok]] = stored[ok]
                        insert[chosen[ok]] = True
                        crossings['sagitta_points'] += int(ok.sum())
            keep = ~insert
            done_s.append(start[keep])
            done_e.append(end[keep])
            done_a.append(anchor[keep])
            done_r.append(row[keep])
            mid_point = point[insert]
            start, end, anchor, row = (np.concatenate([start[insert], mid_point]),
                                       np.concatenate([mid_point, end[insert]]),
                                       np.concatenate([anchor[insert], anchor[insert]]),
                                       np.concatenate([row[insert], row[insert]]))
        return (np.concatenate(done_s), np.concatenate(done_e), np.concatenate(done_a), np.concatenate(done_r))

    def _scale(self, maps):
        """Conservative sensor pixels per launch millimetre for each map."""
        known = np.where(np.isfinite(self.map_scale), self.map_scale, np.nan)
        fallback = np.nanmax(known) if np.isfinite(known).any() else self.width / self.sw
        return np.where(np.isfinite(known), known, fallback)[maps]


def flare_beam(project, width, height, *, quality='regular', grid=17, selected=None, seed=0, gpu=None, cancel=None,
               raster='per_map', components=False, **overrides):
    """Adaptive area-beam flare image over the enumerated (or selected) reflection paths.

    quality selects a tolerance preset ('fast' or 'regular'); overrides replace
    individual settings (PRESETS keys plus max_points, max_maps, crossing_reserve,
    max_sagitta_depth, rim, power_floor, boundary_energy). Maps are integrated
    in batches of max_maps, each within max_points persisted points.
    raster='per_map' keeps per-path energies; 'fused' rasterizes each band of a
    batch in one call. A device failure restarts the whole frame on the CPU.
    """
    from .render import DeviceError, render_dimensions
    render_dimensions(width, height)
    if raster not in ('per_map', 'fused'):
        raise ValueError('Raster must be per_map or fused')
    settings = settings_for(quality, **overrides)
    arguments = (project, width, height, quality, grid, selected, seed, cancel, raster, components, settings)
    if gpu is not None:
        try:
            return _flare_frame(*arguments, gpu=gpu)
        except RuntimeError as error:
            result = _flare_frame(*arguments, gpu=None)
            result[1].update(fallback_reason=str(error), device_failed=isinstance(error, DeviceError))
            return result
    return _flare_frame(*arguments, gpu=None)


def merge_counts(total, part):
    for key, value in part.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total[key] = total.get(key, 0) + value
        elif key not in total:
            total[key] = value
    return total


def run_batches(maps, mesh, colors, settings, raster, trace, weight, stages, cancel, seed, consume,
                namespace=('beam_witness', 0)):
    """Refine, witness and integrate maps in batches of max_maps; consume each batch.

    trace(xy, map_ids) and weight(xy, map_ids) take global map indices.
    consume(ids, frame, triangles, areas, owners, unknown_area) runs before the
    batch's frame is released; its last return value is kept as 'last'."""
    width, height, sw, sh = raster
    unknown_area = np.zeros(len(maps))
    summary = {'unresolved': {}, 'integration': {}, 'witness_passes': [], 'traced_rays': 0, 'ephemeral_rays': 0,
               'peak_points': 0, 'triangles': 0, 'statuses': np.zeros(13, np.int64)}
    size = max(1, int(settings['max_maps']))
    last = None
    for first in range(0, len(maps), size):
        _check(cancel)
        ids = np.arange(first, min(len(maps), first + size))
        with stages('base'):
            frame = _Frame([maps[k] for k in ids], mesh, colors[ids], settings, width, height, sw, sh,
                           lambda xy, pmap, ids=ids: trace(xy, ids[pmap]),
                           lambda xy, pmap, ids=ids: weight(xy, ids[pmap]), stages, cancel)
        with stages('refine'):
            frame.refine(np.arange(len(frame.tri)))
        for k in range(int(settings['witness_passes'])):
            if not settings['witnesses']:
                break
            xy = disk_samples(int(settings['witnesses']), mesh.radius,
                              sample_generator(namespace[0], seed, namespace[1] + k))
            with stages('witness'):
                history, final = frame.witness_pass(np.tile(xy, (len(ids), 1)),
                                                    np.repeat(np.arange(len(ids)), len(xy)))
            summary['witness_passes'].append({'batch': int(first // size), 'pass': k, 'rounds': history,
                                              'final': final})
        with stages('integrate'):
            triangles, areas, owners, batch_unknown, info = frame.integrate()
        unknown_area[ids] = batch_unknown
        last = consume(ids, frame, triangles, areas, owners, batch_unknown)
        merge_counts(summary['unresolved'], frame.unresolved)
        integration = summary['integration']
        merge_counts(integration, info)
        integration['max_level'] = max(integration.get('max_level', 0), info['max_level'])
        summary['traced_rays'] += int(frame.traced)
        summary['ephemeral_rays'] += int(frame.ephemeral)
        summary['statuses'] += frame.statuses
        summary['triangles'] += int(len(triangles))
        summary['peak_points'] = max(summary['peak_points'], int(len(frame.xy)))
        del frame
    summary['statuses'] = summary['statuses'].tolist()
    summary['batches'] = -(-len(maps) // size) if len(maps) else 0
    summary['unknown_area'] = unknown_area
    summary['last'] = last
    return summary


def _flare_frame(project, width, height, quality, grid, selected, seed, cancel, raster_mode, components, settings,
                 *, gpu):
    from . import optics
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
        band_colors = spectral_weights(p.wavelengths) / bands
        packs = [optics.packed(p, w) for w in p.wavelengths]
        mesh = BeamMesh(grid, radius, settings.get('rim'))
        maps = [(path, band) for path in paths for band in range(bands)]
        nodes = np.zeros((len(maps), 9), np.int32)
        for index, (path, _) in enumerate(maps):
            nodes[index, 0] = len(path)
            nodes[index, 1:len(path) + 1] = path
        map_band = np.array([band for _, band in maps], int)
        colors = band_colors[map_band] if maps else np.zeros((0, 3))

    image = np.zeros((height, width, 3))
    per_map = np.zeros((len(maps), 3)) if raster_mode == 'per_map' else None
    uncovered = mesh.uncovered_fraction

    def trace(xy, global_map):
        origins = np.column_stack([xy, np.full(len(xy), z)])
        result = np.empty((len(xy), 11))
        for band in range(bands):
            rows = np.flatnonzero(map_band[global_map] == band)
            if not len(rows):
                continue
            if gpu is not None:
                result[rows] = gpu.flare_vertices(p, np.ascontiguousarray(origins[rows]),
                                                  np.ascontiguousarray(nodes[global_map[rows]]),
                                                  p.wavelengths[band], 'cuda', cancel)
                continue
            order_rows = rows[np.argsort(global_map[rows], kind='stable')]
            keys = global_map[order_rows]
            for k in np.unique(keys):
                chosen = order_rows[keys == k]
                result[chosen] = optics.system_trace(p, packs[band], np.ascontiguousarray(origins[chosen]),
                                                     np.tile(direction, (len(chosen), 1)), p.image_plane(),
                                                     path=list(maps[k][0]), wavelength=p.wavelengths[band])[0]
        return result

    def weight(xy, global_map):
        return np.ones(len(xy))

    def consume(ids, frame, triangles, areas, owners, unknown):
        nonlocal image
        part, part_map = _raster(frame, triangles, areas, owners, colors[ids], width, height, sw, sh, gpu,
                                 raster_mode, stages, cancel)
        image += part
        if per_map is not None:
            per_map[ids] = part_map
        return (frame, triangles, areas, owners)
    summary = run_batches(maps, mesh, colors, settings, (width, height, sw, sh), trace, weight, stages, cancel,
                          seed, consume)
    unknown_area = summary.pop('unknown_area')
    last = summary.pop('last')
    batch = summary['batches']
    unresolved = summary['unresolved']
    energy = image.sum((0, 1)) * sw * sh / (width * height)
    # Unknown launch measure may carry at most the proven per-launch power bound
    # (passive enabled models times the source radiance); the flare weight is 1.
    from .physical_models import source_power_bound
    bound = source_power_bound(p, (order + 2) * len(p.surfaces) + 4)
    upper = energy + bound * (colors * unknown_area[:, None]).sum(0) if maps else energy
    rows = []
    for index, path in enumerate(paths):
        rows.append({'path': list(path), 'energy': None if per_map is None
                     else per_map[index * bands:(index + 1) * bands].sum(0).tolist()})
    report = {
        'estimator': 'adaptive_area_beam', 'experimental': True, 'estimate': True, 'quality': quality,
        'settings': settings, 'grid': mesh.grid, 'uncovered_launch_fraction': uncovered, 'paths': len(paths),
        'bands': bands, 'seed': seed, 'batches': batch,
        'pixel_response': 'box (pixel-area average)', 'raster': raster_mode, 'mesh_raster': 'float32',
        'backend': 'cuda' if gpu is not None else 'cpu', 'fallback_reason': None, 'device_failed': False,
        'energy': energy.tolist(),
        'energy_interval': {'lower': energy.tolist(), 'upper': np.asarray(upper).tolist(),
                            'closed': bool(np.all(unknown_area == 0)),
                            'upper_basis': 'unknown launch measure x source radiance x passive transport bound '
                                           f'({bound:.9g} per unit launch measure)'},
        'unknown_launch_fraction': float(unknown_area.sum() / max(len(maps), 1)),
        **summary,
        'negative_pixels': int(np.count_nonzero(image < 0)),
        'qualified': False, 'sampling_qualified': None,
        'numerical_qualified': bool(np.all(unknown_area == 0)) and not any(unresolved.values()),
        'limits': 'Crossings and sagitta points are bisection root estimates; witness silence is not proof that no '
                  'hidden feature exists; triangles touching unknown outcomes are excluded and bounded in '
                  'energy_interval; unresolved counts work the level or point budget could not admit.',
        'target': 'Geometric transport of the native path trace and enabled physical models; numerical '
                  'integration error, not optical-model validation.',
        'intensity_units': 'relative_irradiance', 'per_path': rows, 'stages': stages.report(),
    }
    if components:
        frame, triangles, areas, owners = last if last else (None, None, None, None)
        return image, report, {'triangles': triangles, 'areas': areas, 'owners': owners, 'frame': frame}
    return image, report


def _raster(frame, triangles, areas, owners, colors, width, height, sw, sh, gpu, raster_mode, stages, cancel):
    """Pixel-area raster of the integrated triangles, per map or fused per colour."""
    from . import _core
    rays = np.zeros((len(frame.xy), 11))
    rays[:, :2] = np.where(frame.valid[:, None], frame.rays[:, :2], 0.)
    rays[:, 7] = frame.power
    rays[:, 8] = frame.valid

    def raster(points, tris, area, color):
        _check(cancel)
        with stages('raster', len(points)):
            if gpu is not None:
                project = type('Sensor', (), {'sensor_width': sw, 'sensor_height': sh})
                return np.asarray(gpu.raster_footprints(project, points, tris, area, color, width, height), float)
            return np.asarray(_core.raster_footprints(points[None], tris, area, color, width, height, sw, sh), float)

    def compact(selection):
        used, local = np.unique(triangles[selection], return_inverse=True)
        return np.ascontiguousarray(rays[used]), np.ascontiguousarray(local.reshape(-1, 3), np.int32)

    image = np.zeros((height, width, 3))
    if raster_mode == 'fused':
        for color in np.unique(colors, axis=0):
            selection = np.flatnonzero(np.all(colors[owners] == color, 1))
            if len(selection):
                points, tris = compact(selection)
                image += raster(points, tris, np.ascontiguousarray(areas[selection]), color)
        return image, None
    per_map = np.zeros((len(frame.maps), 3))
    order = np.argsort(owners, kind='stable')
    bounds = np.searchsorted(owners[order], np.arange(len(frame.maps) + 1))
    for k in range(len(frame.maps)):
        selection = order[bounds[k]:bounds[k + 1]]
        if not len(selection):
            continue
        points, tris = compact(selection)
        part = raster(points, tris, np.ascontiguousarray(areas[selection]), colors[k])
        image += part
        per_map[k] = part.sum((0, 1)) * sw * sh / (width * height)
    return image, per_map
