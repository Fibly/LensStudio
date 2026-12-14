"""The interactive light control schedules drafts at up to 45 Hz."""
from types import SimpleNamespace

import pytest

from studio.model import example
from studio import window_preview


def test_next_draft_deadline_uses_45_updates_per_second(monkeypatch):
    monkeypatch.setattr(window_preview,'time',SimpleNamespace(monotonic=lambda:100.))
    p=example()
    owner=SimpleNamespace(blender_preview_paused=False,interacting=True,draft_busy=False,
        draft_pending=(1,p),draft_next_start=0.,p=p,gpu=None,mesh_scene=None,
        fast_mode=False,revision=0,preview_service=None,
        jobs=SimpleNamespace(submit=lambda *args:1))
    window_preview.PreviewControl.render_draft(owner)
    assert owner.draft_next_start==pytest.approx(100.+1/45,abs=1e-12)
    assert owner.draft_busy and owner.draft_pending is None
