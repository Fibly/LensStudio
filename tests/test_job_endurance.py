"""Bounded job ownership and payload retention after Qt worker completion."""
import gc
import os
import threading
import time
import weakref

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import shiboken6
from PySide6.QtWidgets import QApplication

from studio.jobs import Job, Jobs


def pump_until(app, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        gc.collect()
        time.sleep(.002)
    assert predicate(), 'Owned jobs or payloads did not retire within the deadline'


def test_repeated_drained_previews_release_native_wrappers_and_frames():
    app = QApplication.instance() or QApplication([])
    wrappers = []; frames = []; failures = []; completed = []
    jobs = Jobs(lambda *args: completed.append(True), lambda *args: failures.append(args))
    def frame(cancel):
        value = np.ones((200, 320, 3), dtype=np.float32)
        frames.append(weakref.ref(value))
        return value
    try:
        for _ in range(24):
            identity = jobs.submit(0, 'render', frame)
            wrappers.append(weakref.ref(jobs.pending[identity]))
            assert jobs.preview_pool.waitForDone(2000)
            app.processEvents()
        assert len(completed) == 24 and not failures and not jobs.pending and not jobs.active
        pump_until(app, lambda: all(ref() is None for ref in frames + wrappers))
    finally:
        jobs.close(); app.processEvents()


def test_cancelled_queued_job_releases_captured_data_while_another_worker_runs():
    app = QApplication.instance() or QApplication([])
    entered = threading.Event(); release = threading.Event()
    jobs = Jobs(lambda *args: None, lambda *args: None)
    jobs.pool.setMaxThreadCount(1)
    def blocker(cancel):
        entered.set()
        release.wait(5)
    try:
        jobs.submit(0, 'analysis', blocker)
        assert entered.wait(2)
        captured = np.ones((200, 320, 3), dtype=np.float32)
        captured_ref = weakref.ref(captured)
        def queued(cancel, value=captured):
            raise AssertionError('Cancelled queued work must never execute')
        callable_ref = weakref.ref(queued)
        identity = jobs.submit(0, 'scene', queued)
        wrapper_ref = weakref.ref(jobs.pending[identity])
        del captured, queued
        jobs.cancel('scene')
        pump_until(app, lambda: captured_ref() is None and callable_ref() is None and wrapper_ref() is None)
        assert not release.is_set() and not jobs.pool.waitForDone(0)
    finally:
        release.set(); jobs.close(); app.processEvents()


def test_idle_preview_pool_retires_frames_during_long_analysis():
    app = QApplication.instance() or QApplication([])
    entered = threading.Event(); release = threading.Event(); failures = []
    jobs = Jobs(lambda *args: None, lambda *args: failures.append(args))
    def blocker(cancel):
        entered.set()
        release.wait(5)
    try:
        jobs.submit(0, 'analysis', blocker)
        assert entered.wait(2)
        refs = []
        for _ in range(12):
            identity = jobs.submit(0, 'render', lambda cancel: np.ones((200, 320, 3), dtype=np.float32))
            job = jobs.pending[identity]
            refs.append(weakref.ref(job))
            assert jobs.preview_pool.waitForDone(2000)
            refs.append(weakref.ref(job.result))
            del job
            app.processEvents()
        pump_until(app, lambda: all(ref() is None for ref in refs))
        assert not failures and not release.is_set() and not jobs.pool.waitForDone(0)
    finally:
        release.set(); jobs.close(); app.processEvents()


def test_terminal_consumption_keeps_runnable_valid_until_worker_leaves_pool(monkeypatch):
    app = QApplication.instance() or QApplication([])
    entered = threading.Event(); release = threading.Event(); completed = []; failures = []
    original_run = Job.run
    def hold_after_terminal(self):
        original_run(self)
        entered.set()
        release.wait(5)
    monkeypatch.setattr(Job, 'run', hold_after_terminal)
    jobs = Jobs(lambda *args: completed.append(True), lambda *args: failures.append(args))
    try:
        identity = jobs.submit(0, 'render', lambda cancel: np.ones((200, 320, 3), dtype=np.float32))
        wrapper = jobs.pending[identity]; wrapper_ref = weakref.ref(wrapper)
        assert entered.wait(2)
        result_ref = weakref.ref(wrapper.result)
        app.processEvents(); gc.collect()
        assert completed == [True] and not failures and not jobs.pending
        assert not jobs.preview_pool.waitForDone(0) and shiboken6.isValid(wrapper)
        # Keep the worker held long enough for the retirement timer to fire.
        deadline = time.monotonic() + .075
        while time.monotonic() < deadline:
            app.processEvents(); time.sleep(.002)
        assert shiboken6.isValid(wrapper)
        assert result_ref() is None, 'A consumed frame must not remain attached to a busy runnable'
        del wrapper
        release.set()
        pump_until(app, lambda: wrapper_ref() is None)
    finally:
        release.set(); jobs.close(); app.processEvents()


def test_chained_previews_retire_wrappers_while_the_pool_stays_busy():
    # Progressive renders queue the next batch from the completion handler, so
    # the preview pool is never idle; finished wrappers must still be released.
    app = QApplication.instance() or QApplication([])
    retained = []; completed = []
    def done(revision, kind, result):
        completed.append(result)
        if len(completed) < 60:
            jobs.submit(0, 'render', lambda cancel: len(completed))
        retained.append(len(jobs.retired))
    jobs = Jobs(done, lambda *args: None)
    try:
        jobs.submit(0, 'render', lambda cancel: 0)
        pump_until(app, lambda: len(completed) == 60, timeout=10)
        assert max(retained[5:]) <= 3
    finally:
        jobs.close()
