"""A native frame owns its context through every batch and its readback."""
import importlib
import threading
from types import SimpleNamespace

import numpy as np
import pytest


@pytest.mark.parametrize('name', ['native_flare', 'native_bokeh'])
def test_another_context_user_cannot_overwrite_a_partial_frame(monkeypatch, name):
    module = importlib.import_module('studio.'+name)
    device = SimpleNamespace(production_flare=True, area_maps=True, lock=threading.RLock(), frame=0.)
    first_batch = threading.Event()
    attempting = threading.Event()
    overwritten = threading.Event()
    def competing_user():
        assert first_batch.wait(2)
        attempting.set()
        with device.lock:
            device.frame = 9.
        overwritten.set()
    def render(*args, **kwargs):
        with device.lock:  # a single native batch's usual lock
            device.frame = 1.
        first_batch.set()
        assert attempting.wait(2)
        overwritten.wait(.15)
        with device.lock:
            report = {'backend': 'cuda'}
            if name == 'native_flare':
                report['limit_detail'] = {'levels': 0, 'boundary_bracket': 0}
            return np.full((4, 6, 3), device.frame), report
    monkeypatch.setattr(module, '_render', render)
    worker = threading.Thread(target=competing_user)
    worker.start()
    try:
        image, _ = getattr(module, name)(object(), 6, 4, gpu=device)
        np.testing.assert_array_equal(image, 1.)
    finally:
        first_batch.set()
        worker.join(2)
    assert not worker.is_alive() and overwritten.is_set()
