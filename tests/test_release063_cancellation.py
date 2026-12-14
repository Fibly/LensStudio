"""Cancelled scientific jobs must not enter another native optical batch."""
from threading import Event
import numpy as np
import pytest
from studio.model import example
from studio.optics import PreparedOptics, _core, wave_analysis


def forbidden(*args, **kwargs):
    raise AssertionError('Native optical work entered after cancellation')


def test_cancelled_prepared_trace_stops_before_native_work(monkeypatch):
    p=example();p.analysis['backend']='cpu'
    prepared=PreparedOptics(p);prepared.cancel=Event();prepared.cancel.set()
    monkeypatch.setattr(_core,'trace',forbidden)
    with pytest.raises(InterruptedError):
        prepared.trace(np.array([[0.,0.,-10.]]),np.array([[0.,0.,1.]]))


def test_cancelled_wave_stops_before_aiming(monkeypatch):
    p=example();p.analysis['backend']='cpu';cancel=Event();cancel.set()
    monkeypatch.setattr(_core,'aim',forbidden)
    monkeypatch.setattr(_core,'forward_seedmap',forbidden)
    with pytest.raises(InterruptedError):
        wave_analysis(p,n=7,pixels=9,cancel=cancel)
