import threading
import pytest
from studio.model import example


def test_display_edit_keeps_optical_results_and_fingerprints_but_has_independent_undo():
    from studio.session import DocumentSession, ChangeCategory

    session = DocumentSession(example())
    session.results["analysis"] = {"qualified": True, "efl_mm": 50.0}
    optics, motion = session.optical_fingerprint, session.motion_fingerprint
    q = session.project.clone()
    q.preview["exposure"] = 2.0
    change = session.commit(q)
    assert change.categories == frozenset({ChangeCategory.DISPLAY})
    assert session.results["analysis"]["efl_mm"] == 50.0
    assert session.optical_fingerprint == optics and session.motion_fingerprint == motion
    assert session.dirty and session.revision == 1
    session.undo()
    assert session.project.preview["exposure"] == 0.0 and session.results["analysis"]["efl_mm"] == 50.0
    session.redo()
    assert session.project.preview["exposure"] == 2.0


def test_save_receipt_for_old_revision_does_not_clear_dirty_or_adopt_another_document_path(tmp_path):
    from studio.session import DocumentSession

    session = DocumentSession(example())
    before = session.snapshot()
    q = session.project.clone()
    q.sensor_distance += 1.0
    session.commit(q)
    assert not session.mark_saved(before, tmp_path / "study.lens")
    assert session.dirty and session.path == tmp_path / "study.lens"
    other = DocumentSession(example())
    assert not other.mark_saved(before, tmp_path / "study.lens")
    assert other.path is None
    assert session.mark_saved(session.snapshot(), tmp_path / "study.lens") and not session.dirty


def test_worker_snapshot_is_immutable_and_does_not_follow_later_edits():
    from studio.session import DocumentSession

    session = DocumentSession(example())
    snapshot = session.snapshot()
    q = session.project.clone()
    q.surfaces[0].radius = 65.0
    session.commit(q)
    assert snapshot.project().surfaces[0].radius == 50.0
    worker_copy = snapshot.project()
    worker_copy.surfaces[0].radius = 20.0
    assert snapshot.project().surfaces[0].radius == 50.0
    assert session.project.surfaces[0].radius == 65.0


def test_invalid_transaction_does_not_change_revision_selection_or_history():
    from studio.session import DocumentSession

    session = DocumentSession(example())
    session.selection = (session.project.surfaces[1].uid,)
    q = session.project.clone()
    q.surfaces[0].aperture = -1.0
    with pytest.raises(ValueError):
        session.commit(q)
    assert session.revision == 0 and not session.undo_stack
    assert session.project.surfaces[0].aperture == 12.5
    assert session.selection == (session.project.surfaces[1].uid,)


def test_analysis_and_motion_cache_ignore_snapshots_and_exposure_but_invalidate_distance_and_pose():
    from studio.analysis_cache import AnalysisCache
    from studio.motion_validation import motion_signature

    p = example()
    cache = AnalysisCache()
    initial = cache.key(p, "spots", {"grid": 9})
    motion = motion_signature(p)
    q = p.clone()
    q.preview["exposure"] = 3.0
    q.provenance["source_text"] = "x" * 100000
    q.snapshots["before"] = p.to_dict()
    assert cache.key(q, "spots", {"grid": 9}) == initial
    assert motion_signature(q) == motion
    q.preview["distance"] += 1.0
    assert cache.key(q, "spots", {"grid": 9}) != initial
    q = p.clone()
    q.surfaces[0].decenter[0] = 0.1
    assert cache.key(q, "spots", {"grid": 9}) != initial and motion_signature(q) != motion


def test_cancelled_save_does_not_replace_existing_document(tmp_path):
    from studio.session import DocumentSession
    from studio.services.persistence import save_document

    p = example()
    path = tmp_path / "study.lens"
    p.save(path)
    original = path.read_bytes()
    session = DocumentSession(p)
    q = p.clone()
    q.name = "Unpublished"
    session.commit(q)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        save_document(session.snapshot(), path, cancel)
    assert path.read_bytes() == original


def test_replacing_a_document_rejects_its_pending_save_receipt(tmp_path):
    from studio.session import DocumentSession

    session = DocumentSession(example())
    pending = session.snapshot()
    session.replace(example("Achromatic doublet"), dirty=True)
    assert not session.mark_saved(pending, tmp_path / "old.lens")
    assert session.path is None and session.dirty


def test_computational_snapshot_omits_history_and_material_source_metadata():
    from studio.session import DocumentSession

    p = example()
    p.snapshots["old"] = p.to_dict()
    p.materials["Glass"].metadata["source_text"] = "x" * 100000
    session = DocumentSession(p)
    fingerprint = session.optical_fingerprint
    snapshot = session.snapshot()
    assert len(snapshot.calculation_document) < 10000
    worker = snapshot.project(calculation=True)
    assert worker.snapshots == {} and worker.materials["Glass"].metadata == {}
    assert (
        snapshot.project().snapshots["old"]
        and len(snapshot.project().materials["Glass"].metadata["source_text"]) == 100000
    )
    q = p.clone()
    q.materials["Glass"].metadata["source_text"] = "Changed source label"
    session.commit(q)
    assert session.optical_fingerprint == fingerprint
