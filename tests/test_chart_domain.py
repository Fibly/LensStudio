"""Exercise the real chart descriptor up to the native call without a GPU."""
import ctypes as ct
from threading import Event
from unittest.mock import Mock

import pytest

from studio import frame
from studio.device_frame import DeviceFrames, Frame
from studio.exchange import read_lenssim
from studio.optical_layout import ABI_VERSION, SURFACE_STRIDE
from studio.render import DeviceError


@pytest.fixture
def imported(tmp_path):
    path = tmp_path / 'singlet.txt'
    path.write_text('unit scale = 0.001\nior1 = 1.5\nr1 = 50\nr2 = -50\n'
                    'dia1 = 20\ndia2 = 0\nd1 = 5\nfocus mode = 2\nsensor pos = 55\n')
    return read_lenssim(path)


def renderer(hemisphere=True):
    lib = Mock()
    lib.scene_abi_version.return_value = ABI_VERSION
    lib.device_frame_size.return_value = ct.sizeof(Frame)
    lib.device_frame_hemisphere.return_value = int(hemisphere)
    return DeviceFrames(lib)


@pytest.mark.parametrize('quality', ['draft', 'fast', 'regular'])
def test_unspecified_rear_diameter_reaches_chart_dispatch(imported, quality):
    assert imported.surfaces[-1].aperture_unbounded
    frames = renderer()

    def inspect(handle, descriptor, image, rows, stats, cancel):
        f = ct.cast(descriptor, ct.POINTER(Frame)).contents
        assert f.kind == 0 and f.chart and f.cw > 1 and f.ch > 1
        assert f.hemisphere == 1 and f.radius == imported.surfaces[-1].aperture and f.top == 5
        surfaces = ct.cast(f.surfaces, ct.POINTER(ct.c_double))
        assert surfaces[SURFACE_STRIDE + 2] == 1e9  # no invented clear aperture
        return 600  # cancelled at launch, no dummy image

    frames.lib.device_frame_gpu.side_effect = inspect
    with pytest.raises(InterruptedError, match='cancelled'):
        frames.render(frame.prepare(imported, 640, 427, quality), Event())
    frames.lib.device_frame_gpu.assert_called_once()


def test_older_renderer_cannot_silently_clip_unbounded_chart(imported):
    frames = renderer(hemisphere=False)
    with pytest.raises(DeviceError, match='unspecified rear diameter'):
        frames.render(frame.prepare(imported, 32, 21), Event())
    frames.lib.scene_create.assert_not_called()
    imported.surfaces[-1].aperture_unbounded = False
    frames.lib.device_frame_gpu.return_value = 600
    with pytest.raises(InterruptedError):
        frames.render(frame.prepare(imported, 32, 21), Event())
    descriptor = frames.lib.device_frame_gpu.call_args.args[1]
    assert ct.cast(descriptor, ct.POINTER(Frame)).contents.hemisphere == 0
