"""Optional first-order residual prior for staged optimizer models.

This estimates unvignetted linear optics. It supplies no physical measurement,
feasibility decision, uncertainty bound or authority to apply a prescription.
"""
import numpy as np

from .jitter_descriptor import HEADS, MAX_SURFACES, SURFACE_FEATURES, transformed

NAME = 'paraxial_v1'


def transformed_prior(vectors):
    x = np.asarray(vectors, dtype=float)
    if x.ndim != 2 or x.shape[1] != MAX_SURFACES * SURFACE_FEATURES + 11 or not np.isfinite(x).all():
        raise ValueError('The paraxial prior requires finite version-2 descriptors')
    if not len(x):
        return np.empty((0, len(HEADS)))
    s = x[:, :-11].reshape(-1, MAX_SURFACES, SURFACE_FEATURES)
    g = x[:, -11:]
    if np.any(g[:, 7] <= 0):
        raise ValueError('The prior requires positive wavelengths')
    counts = np.rint(g[:, 0] * MAX_SURFACES).astype(int)
    stops = np.rint(g[:, 10] * MAX_SURFACES).astype(int)
    if np.any(counts < 1) or np.any(counts > MAX_SURFACES) or np.any(stops < 0) or np.any(stops >= counts):
        raise ValueError('Invalid prior surface count or stop')
    scale = np.exp(g[:, 8])
    # Interpolation in inverse wavelength squared recovers all three stored
    # material bands exactly; departures between them are part of the residual.
    bands = 1 / np.array([.4861327, .5875618, .6562725]) ** 2
    wave = 1 / g[:, 7] ** 2
    blend = np.stack([np.prod([(wave-bands[j])/(bands[i]-bands[j]) for j in range(3) if i != j], axis=0)
                      for i in range(3)], axis=1)
    before = 1 + np.einsum('bsk,bk->bs', s[:, :, 30:33], blend)
    after = 1 + np.einsum('bsk,bk->bs', s[:, :, 33:36], blend)
    reference_before = 1 + s[:, :, 31]
    reference_after = 1 + s[:, :, 34]
    if np.any(before[np.arange(MAX_SURFACES)[None] < counts[:, None]] <= 0) or np.any(after[np.arange(MAX_SURFACES)[None] < counts[:, None]] <= 0):
        raise ValueError('The prior requires positive material indices')
    size = len(x)
    eye = np.broadcast_to(np.eye(2), (size, 2, 2)).copy()
    h = eye.copy()
    divisor = 1 + s[:, 0, 29] * g[:, 4]
    valid = abs(divisor) > 1e-12
    inverse = np.divide(1., divisor, out=np.zeros(size), where=valid)
    u = eye * (before[:, 0] * g[:, 4] * inverse)[:, None, None]
    offset = np.zeros((size, 2))
    slope = before[:, 0, None] * g[:, 5:7] * inverse[:, None]
    hi = eye.copy()
    ui = np.zeros_like(hi)
    stop_h = np.zeros_like(h)
    stop_offset = np.zeros_like(offset)
    stop_radius = np.zeros(size)
    for i in range(int(counts.max())):
        active = i < counts
        row = s[:, i]
        selected = active & (stops == i)
        stop_h[selected] = h[selected]
        stop_offset[selected] = offset[selected]
        stop_radius[selected] = row[selected, 2]
        rotation = row[:, 18:27].reshape(-1, 3, 3)
        axes = rotation[:, :2, :2]
        profile = row[:, 36] + row[:, 38]
        cylinder = np.stack([row[:, 17], row[:, 16]], axis=1)
        vector = np.einsum('bij,bj->bi', axes, cylinder)
        shape = profile[:, None, None] * (axes @ axes.transpose(0, 2, 1))
        shape += row[:, 39, None, None] * vector[:, :, None] * vector[:, None, :]
        power = shape * row[:, 0, None, None] * (after[:, i]-before[:, i])[:, None, None]
        power_reference = shape * row[:, 0, None, None] * (reference_after[:, i]-reference_before[:, i])[:, None, None]
        power[~active] = 0.
        power_reference[~active] = 0.
        u -= power @ h
        ui -= power_reference @ hi
        normal = np.divide(rotation[:, :2, 2], rotation[:, 2, 2, None], out=np.zeros_like(offset),
                           where=abs(rotation[:, 2, 2, None]) > 1e-12)
        slope -= np.einsum('bij,bj->bi', power, offset-row[:, 27:29])
        slope += normal * ((after[:, i]-before[:, i])*active)[:, None]
        next_z = s[:, i+1, 29] if i+1 < MAX_SURFACES else g[:, 1]
        next_z = np.where(i+1 < counts, next_z, g[:, 1])
        gap = np.where(active, next_z-row[:, 29], 0.)
        h += (gap / after[:, i])[:, None, None] * u
        hi += (gap / reference_after[:, i])[:, None, None] * ui
        offset += (gap / after[:, i])[:, None] * slope
    determinant = np.linalg.det(stop_h)
    valid &= abs(determinant) > 1e-12
    inverse_stop = np.zeros_like(stop_h)
    inverse_stop[valid] = np.linalg.inv(stop_h[valid])
    mapping = h @ inverse_stop
    raw = np.zeros((size, len(HEADS)))
    raw[:, 0] = .995 * stop_radius * scale / 2 * np.sqrt(np.sum(mapping*mapping, axis=(1, 2)))
    raw[:, 6:8] = scale[:, None] * (offset-np.einsum('bij,bj->bi', mapping, stop_offset))
    outgoing = reference_after[np.arange(size), counts-1]
    for axis in range(2):
        raw[:, 1+axis] = np.divide(-scale*outgoing, ui[:, axis, axis], out=np.zeros(size), where=abs(ui[:, axis, axis]) > 1e-12)
    raw[~valid] = 0.
    # A singular linear model is an absent prior, never an absent physical ray.
    raw[~np.isfinite(raw)] = 0.
    return transformed(raw)
