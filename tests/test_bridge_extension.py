"""The Blender bridge ships as an extension whose manifest matches its code."""
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_bridge_packages_as_a_blender_extension(tmp_path):
    target = tmp_path / 'lens_studio_bridge.zip'
    subprocess.run([sys.executable, 'scripts/package_bridge.py', '--output', str(target)], cwd=ROOT, check=True)
    with zipfile.ZipFile(target) as archive:
        names = set(archive.namelist())
        manifest = tomllib.loads(archive.read('blender_manifest.toml').decode('utf8'))
        source = archive.read('__init__.py').decode('utf8')
    assert {'blender_manifest.toml', '__init__.py'} <= names
    version = tuple(int(v) for v in re.search(r"'version':\((\d+),(\d+),(\d+)\)", source).groups())
    assert manifest['id'] == 'lens_studio_bridge' and tuple(map(int, manifest['version'].split('.'))) == version
    assert manifest['type'] == 'add-on' and 'network' in manifest['permissions']


def test_bridge_refuses_non_ascii_authorization_with_401():
    import socket
    from studio.bridge import StateServer
    server = StateServer()
    try:
        with socket.create_connection(('127.0.0.1', server.server.server_port), 3) as sock:
            sock.sendall(b'GET /state HTTP/1.0\r\nAuthorization: Bearer caf\xe9\r\n\r\n')
            assert sock.recv(64).startswith(b'HTTP/1.0 401')
    finally:
        server.close()
