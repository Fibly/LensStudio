"""One atomic startup template containing a portable project and UI state."""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import tempfile
import zipfile

from ..model import Project, example
from ..storage import atomic_destination, file_lock


@dataclass(frozen=True)
class StartupTemplate:
    project: Project
    workspace: dict


def factory_project():
    from ..chart import fitted_width
    project = example()
    project.preview['chart_width_mm'] = fitted_width(project)
    # Display exposure measured for this design, as the bundled examples store it.
    project.preview['exposure'] = 10 / 3
    return project


class StartupFileStore:
    def __init__(self, root=None):
        if root is None:
            from ..runtime import user_directory
            root = user_directory() / 'defaults'
        self.root = Path(root)
        self.path = self.root / 'startup.lensstartup'

    def save(self, project, workspace, cancel=None):
        from ..project_bundle import save_bundle
        from ..analysis_runs import serial
        self.root.mkdir(parents=True, exist_ok=True)
        project = project.clone()
        project.validate()
        workspace_data = json.dumps(serial(workspace), allow_nan=False).encode('utf8')
        if len(workspace_data) > 8_000_000:
            raise ValueError('Startup workspace data is too large')
        with tempfile.TemporaryDirectory(prefix='.startup-save-', dir=self.root) as temporary:
            bundle = Path(temporary) / 'project.lenspack'
            save_bundle(project, bundle, cancel)
            project_data = bundle.read_bytes()
            manifest = {'version': 1, 'project_sha256': hashlib.sha256(project_data).hexdigest(),
                        'workspace_sha256': hashlib.sha256(workspace_data).hexdigest()}
            with file_lock(self.root / '.startup.lock'):
                with atomic_destination(self.path, cancel) as destination:
                    with zipfile.ZipFile(destination, 'w', zipfile.ZIP_DEFLATED) as archive:
                        archive.writestr('manifest.json', json.dumps(manifest))
                        archive.writestr('project.lenspack', project_data)
                        archive.writestr('workspace.json', workspace_data)
        return self.path

    def load(self):
        if not self.path.exists():
            return None
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with file_lock(self.root / '.startup.lock'):
                with zipfile.ZipFile(self.path) as archive:
                    if sorted(archive.namelist()) != ['manifest.json', 'project.lenspack', 'workspace.json']:
                        raise ValueError('Invalid startup file contents')
                    if sum(info.file_size for info in archive.infolist()) > 520 * 1024 * 1024:
                        raise ValueError('Startup file exceeds the size limit')
                    if archive.getinfo('workspace.json').file_size > 8_000_000 or archive.getinfo('manifest.json').file_size > 4096:
                        raise ValueError('Startup workspace data is too large')
                    manifest = json.loads(archive.read('manifest.json'))
                    if manifest.get('version') != 1:
                        raise ValueError('Unsupported startup file version')
                    project_data = archive.read('project.lenspack')
                    workspace_data = archive.read('workspace.json')
            for name, payload in [('project', project_data), ('workspace', workspace_data)]:
                if hashlib.sha256(payload).hexdigest() != manifest.get(name + '_sha256'):
                    raise ValueError('Startup file checksum mismatch')
            workspace = json.loads(workspace_data)
            if not isinstance(workspace, dict) or len(workspace_data) > 8_000_000:
                raise ValueError('Invalid startup workspace')
            # An immutable cache prevents a later startup save from replacing
            # assets still retained by another document or running render.
            digest = hashlib.sha256(project_data).hexdigest()
            folder = self.root / 'assets' / digest
            folder.mkdir(parents=True, exist_ok=True)
            bundle = folder / 'project.lenspack'
            with file_lock(self.root / '.startup.lock'):
                if not bundle.exists():
                    with atomic_destination(bundle) as temporary:
                        temporary.write_bytes(project_data)
                elif hashlib.sha256(bundle.read_bytes()).hexdigest() != digest:
                    raise ValueError('Cached startup assets have changed')
            from ..project_bundle import load_bundle
            return StartupTemplate(load_bundle(bundle), workspace)
        except (zipfile.BadZipFile, KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValueError('The saved startup file cannot be read') from error

    def reset(self):
        if self.root.exists():
            with file_lock(self.root / '.startup.lock'):
                self.path.unlink(missing_ok=True)
