"""Presentation transforms never modify sensor-space linear data."""
import numpy as np


class PreparedImage(np.ndarray):
    """Read-only worker image carrying an already packed presentation payload."""


def prepare_image(array, *, copy=True):
    if isinstance(array, PreparedImage) and hasattr(array, 'display_frame'):
        return array
    import time
    started=time.perf_counter()
    raw = np.asarray(array)
    if raw.ndim == 2:
        raw = np.repeat(raw[:, :, None], 3, axis=2)
    if raw.ndim != 3 or raw.shape[2] < 3:
        raise ValueError('Image needs an H × W × RGB array')
    raw = np.array(raw[:, :, :3], dtype=np.float32, copy=True) if copy else np.ascontiguousarray(raw[:, :, :3], dtype=np.float32)
    raw.setflags(write=False)
    image = raw.view(PreparedImage)
    image.display_frame = LinearFrame(raw)
    image.display_frame.payload  # Pack and compute maximum on the producing worker.
    image.display_frame.preparation_ms=(time.perf_counter()-started)*1000
    return image


def prepare_preview(result):
    if isinstance(result, tuple):
        return (prepare_image(result[0], copy=False), *result[1:])
    return prepare_image(result, copy=False)


class LinearFrame:
    """Immutable sensor data and one shared presentation payload.

    Presentation packing never changes the raw linear values. Native textures
    belong to their RHI owner; this object contains no graphics handles.
    """
    def __init__(self, linear):
        self.linear = linear
        self._rgba = None
        self._maximum = None
        self._payload = None

    @property
    def payload(self):
        if self._payload is None:
            from .optics import _core
            if hasattr(_core, 'pack_rgba') and self.linear.dtype == np.float32 and self.linear.ndim == 3 and self.linear.shape[2] == 3:
                # Native single pass: payload, maximum and finite check together.
                self._payload, maximum, _ = _core.pack_rgba(np.ascontiguousarray(self.linear))
                if self._maximum is None:self._maximum = max(float(maximum), 1e-20)
            else:
                self._payload = self.rgba.tobytes()
        return self._payload

    @property
    def rgba(self):
        if self._rgba is None:
            rgba = np.empty((*self.linear.shape[:2], 4), np.float32)
            rgba[:, :, :3] = self.linear
            rgba[:, :, 3] = 1.
            rgba.setflags(write=False)
            self._rgba = rgba
        return self._rgba

    @property
    def maximum(self):
        if self._maximum is None:
            self._maximum = max(float(np.max(self.linear, where=np.isfinite(self.linear), initial=0.)), 1e-20)
        return self._maximum


def desqueeze_image(image,factor=1.):
    from scipy.ndimage import map_coordinates
    factor=float(factor)
    if not np.isfinite(factor) or not 1<=factor<=4:raise ValueError('Desqueeze must be between 1 and 4')
    a=np.asarray(image)
    if factor==1:return a.copy()
    width=max(1,round(a.shape[1]*factor))
    x=(np.arange(width)+.5)/factor-.5;y=np.arange(a.shape[0])
    yy,xx=np.meshgrid(y,x,indexing='ij')
    return np.stack([map_coordinates(a[:,:,i],[yy,xx],order=1,mode='nearest',prefilter=False) for i in range(a.shape[2])],axis=-1)


def cleanup_image(image,*,denoise=False,fireflies=False):
    from scipy.ndimage import median_filter,uniform_filter
    a=np.array(image,dtype=np.float32,copy=True)
    if fireflies:
        luminance=np.maximum(a,0).mean(2);local=median_filter(luminance,size=3,mode='nearest')
        surrounding=uniform_filter(luminance,size=3,mode='nearest')*9-luminance
        isolated=(luminance>np.maximum(local*20,1e-8))&(surrounding<luminance*.15)
        replacement=median_filter(a,size=(3,3,1),mode='nearest')
        a[isolated]=replacement[isolated]
    if denoise:
        scale=max(float(np.percentile(np.maximum(a,0),80)),1e-6)*.15
        total=np.zeros_like(a);weight=np.zeros((*a.shape[:2],1),np.float32)
        pad=np.pad(a,((1,1),(1,1),(0,0)),mode='edge')
        for dy in range(3):
            for dx in range(3):
                shifted=pad[dy:dy+a.shape[0],dx:dx+a.shape[1]]
                w=np.exp(-np.mean((shifted-a)**2,axis=2,keepdims=True)/(2*scale*scale))
                total+=shifted*w;weight+=w
        a=total/np.maximum(weight,1e-20)
    return a
