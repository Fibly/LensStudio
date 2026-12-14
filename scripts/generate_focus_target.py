"""Synthesize the chart signal from analytic geometry, with 4x4 subpixel coverage."""
from pathlib import Path

import numpy as np
from PySide6.QtGui import QImage


def target():
    width, height, samples = 3072, 1728, 4
    page = np.full((height, width, 3), 240, dtype=np.uint8)
    ink = (15, 21, 25)
    for index, color in enumerate(((24, 145, 171), (214, 80, 55), (225, 159, 43), (42, 96, 148))):
        # Distinct corner fiducials make inversion and mirroring obvious.
        corner = page[::1 if index < 2 else -1, ::1 if index % 2 == 0 else -1]
        corner[:24, :264] = corner[:264, :24] = color
        corner[74:148, 74:148] = color
        corner[186:192, 74:192] = corner[74:192, 186:192] = ink

    def patch(cx, cy, radius, pattern):
        x = (np.arange(2 * radius * samples) + .5) / samples - radius
        dx, dy = x[None, :], x[:, None]
        # Work in strips to keep the generator's memory use bounded.
        for i in range(0, 2 * radius, 32):
            span = min(32, 2 * radius - i)
            mask = pattern(dx, dy[i * samples:(i + span) * samples])
            coverage = mask.reshape(span, samples, 2 * radius, samples).mean((1, 3))
            region = page[cy-radius+i:cy-radius+i+span, cx-radius:cx+radius]
            region[:] = np.rint(240 + (np.asarray(ink) - 240) * coverage[..., None])

    def star(x, y):
        r = np.hypot(x, y)
        return ((r < 420) & (np.sin(48 * np.arctan2(y, x)) > 0)) | ((r > 438) & (r < 444))

    patch(1536, 864, 448, star)
    for cx in (460, 2612):
        for cy in (328, 1400):
            patch(cx, cy, 182, lambda x, y: (x * .105 + y > 0) ^ (y * .105 - x > 0))
        for k, period in enumerate((48, 32, 24, 16, 12, 8, 6, 4)):
            start = cx - 316 + (k % 4) * 164
            top = 704 if k < 4 else 872
            phase = np.arange(144) % period < period / 2
            block = page[top:top+144, start:start+144]
            if cx < 1536:
                block[:, phase] = ink
            else:
                block[phase] = ink
    for cx in (896, 2176):
        for cy in (328, 864, 1400):
            patch(cx, cy, 136, lambda x, y: (np.hypot(x, y) < 132) & (np.hypot(x, y) % 32 < 16))
    for k in range(12):
        x = 1080 + k * 76
        page[216:318, x:x+76] = round(255 * k / 11)
        page[1410:1512, x:x+76] = round(255 * (11 - k) / 11)
    for strip in (page, page[::-1]):
        strip[68:76, 324:-324] = ink
        for k in range(-18, 19):
            x = 1536 + k * 64
            strip[76:148 if k % 4 == 0 else 108, x-3:x+3] = ink
    return page


if __name__ == '__main__':
    data = target()
    chart = QImage(data.data, data.shape[1], data.shape[0], data.strides[0], QImage.Format_RGB888)
    path = Path(__file__).resolve().parents[1] / 'studio/assets/focus-chart.webp'
    if not chart.save(str(path), 'WEBP', 100):
        raise OSError(f'Could not write {path}')
    assert chart == QImage(str(path)).convertToFormat(chart.format())
