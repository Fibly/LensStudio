"""Resident reference batches must own their accumulation through readback."""
from concurrent.futures import ThreadPoolExecutor
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from studio.model import example
from studio.render import GPU


@pytest.mark.parametrize('device_error', [False, True])
def test_imported_scene_failure_propagates_without_cpu_intersection(device_error):
    from studio.render import DeviceError
    from studio.services.preview import PreviewService
    from studio.session import DocumentSession

    p = example()
    p.preview['scene_path'] = 'fixture.glb'
    subject = SimpleNamespace(handle=1, intersect=lambda *args: pytest.fail('CPU retry'))
    error = DeviceError('Device context was lost') if device_error else RuntimeError('Scene visibility unavailable')

    class FailedSceneDevice:
        def complete_frame(self, prepared, cancel, *, scene, samples):
            assert scene is subject and prepared.route == 'mesh'
            raise error

    service = PreviewService()
    snapshot = DocumentSession(p).snapshot(calculation_only=True)
    try:
        with pytest.raises(type(error)) as failure:
            service.render(snapshot, 16, 12, 0, threading.Event(), gpu=FailedSceneDevice(), scene=subject)
        assert failure.value is error
        assert not service.frame_entries
    finally:
        service.close()


@pytest.mark.gpu
def test_concurrent_reference_batches_do_not_reset_or_mix_each_others_pixels(monkeypatch):
    first = example()
    second = example('Zoom study')
    first.preview['adaptive_sampling'] = False
    second.preview.update(scene='Depth study', adaptive_sampling=False)
    gpu = GPU()
    paused = threading.Event()
    release = threading.Event()
    second_called = threading.Event()
    try:
        expected_first = gpu.render_samples(first, 32, 24, 0, 6)[0]
        expected_second = gpu.render_samples(second, 32, 24, 6, 3)[0]
        render = gpu.render

        def pause_after_first_sample(project, width, height, sample, *args, **kwargs):
            result = render(project, width, height, sample, *args, **kwargs)
            if threading.current_thread().name.endswith('_0') and sample == 0:
                paused.set()
                assert release.wait(5), 'Test did not release the first batch'
            return result

        def other_batch():
            second_called.set()
            return gpu.render_samples(second, 32, 24, 6, 3)

        monkeypatch.setattr(gpu, 'render', pause_after_first_sample)
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix='resident') as workers:
            one = workers.submit(gpu.render_samples, first, 32, 24, 0, 6)
            try:
                assert paused.wait(3)
                # Nonresident interaction must still run between batch samples.
                interaction = workers.submit(gpu.render, second, 32, 24, 12)
                assert np.isfinite(interaction.result(timeout=2)).all()
                two = workers.submit(other_batch)
                assert second_called.wait(2)
                # The defective implementation lets this batch complete and
                # overwrite the paused batch's resident accumulation.
                try:
                    two.result(timeout=.2)
                except TimeoutError:
                    pass
            finally:
                release.set()
            actual_first, first_report = one.result(timeout=3)
            actual_second, second_report = two.result(timeout=3)
        np.testing.assert_allclose(actual_first, expected_first, rtol=3e-6, atol=1e-9)
        np.testing.assert_allclose(actual_second, expected_second, rtol=3e-6, atol=1e-9)
        assert first_report['rays'] == 32 * 24 * 6
        assert second_report['rays'] == 32 * 24 * 3
    finally:
        release.set()
        gpu.close()


@pytest.mark.gpu
def test_reference_cancellation_during_final_readback_does_not_return_a_frame(monkeypatch):
    gpu = GPU()
    cancel = threading.Event()
    original = gpu.lib.render_samples_read_gpu

    def cancel_during_transfer(*args):
        code = original(*args)
        cancel.set()
        return code

    monkeypatch.setattr(gpu.lib, 'render_samples_read_gpu', cancel_during_transfer)
    try:
        with pytest.raises(InterruptedError):
            gpu.render_samples(example(), 24, 16, 0, 3, cancel)
        # Cancellation must release ownership; a subsequent batch starts fresh.
        monkeypatch.setattr(gpu.lib, 'render_samples_read_gpu', original)
        image, report = gpu.render_samples(example(), 24, 16, 3, 1)
        assert image.max() > 0 and report['sample_count'] == 1
    finally:
        gpu.close()


@pytest.mark.gpu
def test_reference_batch_waiting_for_accumulation_can_be_cancelled():
    gpu = GPU()
    cancel = threading.Event()
    entered = threading.Event()
    gpu.sample_lock.acquire()
    try:
        with ThreadPoolExecutor(max_workers=1) as worker:
            def render_waiting():
                entered.set()
                return gpu.render_samples(example(), 24, 16, 0, 3, cancel)

            queued = worker.submit(render_waiting)
            try:
                assert entered.wait(2)
                cancel.set()
                with pytest.raises(InterruptedError):
                    queued.result(timeout=1)
            finally:
                gpu.sample_lock.release()
    finally:
        gpu.close()
