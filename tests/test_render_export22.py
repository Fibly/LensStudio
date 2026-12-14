"""A recoverable render failure must not retire a healthy queued-export GPU."""
import threading

import numpy as np
import pytest

from studio.model import example
from studio.render import GPU
from studio.session import DocumentSession


@pytest.mark.gpu
@pytest.mark.parametrize('numerical', [False, True])
def test_failed_export_is_atomic_and_next_export_uses_cuda(tmp_path, monkeypatch, numerical):
    from studio.errors import NumericalError
    from studio.services.export_queue import render_export

    project = example()
    project.preview['adaptive_sampling'] = False
    from studio import frame
    reference = GPU()
    try:
        expected, _ = frame.render_frame(frame.prepare(project, 16, 16, 'regular'), reference)
    finally:
        reference.close()

    original = GPU.complete_frame
    error = NumericalError('Recoverable frame failure') if numerical else RuntimeError('Recoverable frame failure')
    calls = []

    def fail_once(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise error
        return original(self, *args, **kwargs)

    monkeypatch.setattr(GPU, 'complete_frame', fail_once)
    output = tmp_path / 'reference.npy'
    output.write_bytes(b'previous')
    progress = []
    def export():
        return render_export(DocumentSession(project).snapshot(), output,
                             {'backend': 'cuda', 'width': 16, 'height': 16, 'samples': 9},
                             threading.Event(), lambda done, total: progress.append((done, total)))

    with pytest.raises(type(error), match='Recoverable'):
        export()
    assert output.read_bytes() == b'previous' and not progress
    result = export()
    assert result['metadata']['diagnostics']['backend'] == 'CUDA / OptiX'
    assert not result['metadata']['diagnostics']['fallback_reason']
    assert len(calls) == 2 and progress == [(1, 1)]
    np.testing.assert_allclose(np.load(output), expected, rtol=3e-6, atol=2e-8)
