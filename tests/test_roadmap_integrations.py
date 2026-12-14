import json
import urllib.request
import numpy as np
import pytest


def test_scene_normalization_is_explicit_and_legacy_appearance_is_preserved():
    from studio.scene import normalized_vertices

    vertices = np.array([[[0, 0, 0], [2, 0, 0], [0, 1, 0]]], float)
    legacy, metadata = normalized_vertices(vertices)
    assert np.ptp(legacy.reshape(-1, 3), axis=0).max() == pytest.approx(400)
    assert legacy.reshape(-1, 3).mean(0) == pytest.approx([0, 0, 0])
    preserved, metadata = normalized_vertices(
        vertices,
        {"mode": "preserve", "source_unit": "m", "center": False, "scale": 0.5, "translation_mm": [1, 2, 3]},
    )
    assert preserved[0, 1] == pytest.approx([1001, 2, 3]) and metadata["scale_to_mm"] == 500.0
    assert np.array_equal(vertices, np.array([[[0, 0, 0], [2, 0, 0], [0, 1, 0]]]))
    with pytest.raises(ValueError):
        normalized_vertices(vertices, {"mode": "preserve", "scale": float("nan")})


def test_blender_handshake_reports_camera_version_and_keeps_protocol_one():
    from studio.bridge import StateServer

    server = StateServer()
    try:
        root = "http://127.0.0.1:" + str(server.server.server_port)
        headers = {"Authorization": "Bearer " + server.token, "Content-Type": "application/json"}
        with urllib.request.urlopen(
            urllib.request.Request(root + "/capabilities", headers=headers)
        ) as response:
            capabilities = json.load(response)
        assert 1 in capabilities["protocols"] and capabilities["viewport_pause"]
        data = {
            "status": "Applied",
            "applied_revision": 3,
            "companion_version": "0.2.0",
            "blender_version": "4.5.0",
            "camera_identity": "Lens Camera",
            "viewport_rendered": False,
        }
        with urllib.request.urlopen(
            urllib.request.Request(root + "/status", headers=headers, data=json.dumps(data).encode())
        ) as response:
            assert response.status == 204
        status = server.connection_status()
        assert "0.2.0" in status and "Lens Camera" in status and "3" in status
        with urllib.request.urlopen(urllib.request.Request(root + "/state", headers=headers)) as response:
            assert "values" in json.load(response)
    finally:
        server.close()


def test_full_qualification_suite_keeps_gpu_fixture_selection(monkeypatch, tmp_path):
    import sys
    from scripts import qualify

    monkeypatch.setenv("LENSSTUDIO_BACKEND", "cpu")
    monkeypatch.setattr(sys, "argv", ["qualify.py", "tests", "--output", str(tmp_path / "gate")])
    monkeypatch.setattr(qualify, "source_manifest", lambda: {"source_sha256": "fixture"})
    monkeypatch.setattr(qualify, "configuration", lambda: {"version": "test"})
    selected = []

    class Child:
        pid = 123

        def __init__(self, command, **kwargs):
            selected.append(kwargs["env"].get("LENSSTUDIO_BACKEND"))

        def wait(self):
            return 0

    monkeypatch.setattr(qualify.subprocess, "Popen", Child)
    assert qualify.main() == 0
    assert selected == [None], "The full suite must exercise real CPU, CUDA and OptiX fixtures"
