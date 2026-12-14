"""Independent document sessions; only the active document owns preview work."""

from PySide6.QtWidgets import QTabBar, QDialog, QWidget
from PySide6.QtCore import QTimer
from ..session import DocumentSession
from ..recovery import RecoverySession


class Documents:
    def __init__(self, window):
        self.window = window
        self.sessions = [window.session]
        self.recoveries = {window.session: window.recovery}
        self.switching = False
        self.retired_tools = []
        # One collector polls retired tools; scheduling it again restarts it rather than adding a chain.
        self.collector = QTimer(window)
        self.collector.setSingleShot(True)
        # A weak reference: a connection to a bound method would keep the window alive after it closes.
        import weakref
        documents = weakref.ref(self)
        self.collector.timeout.connect(lambda: documents() is not None and documents().collect_tools())
        self.tabs = QTabBar(window)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setExpanding(False)
        self.tabs.setAccessibleName("Open optical documents")
        # The tab bar holds the document order; the lens strip switcher shows it.
        self.tabs.hide()
        self.tabs.addTab(window.p.name)
        self.tabs.currentChanged.connect(self.activate)
        self.tabs.tabCloseRequested.connect(self.close_tab)

    def refresh(self):
        for i, session in enumerate(self.sessions):
            self.tabs.setTabText(i, session.project.name + (" *" if session.dirty else ""))
            self.tabs.setTabToolTip(i, str(session.path or "Unsaved document"))

    def add(self, project, path=None, dirty=False):
        session = DocumentSession(project, path)
        session.dirty = dirty
        self.sessions.append(session)
        self.recoveries[session] = RecoverySession(self.window.recovery.root)
        self.tabs.blockSignals(True)
        self.tabs.addTab(project.name)
        self.tabs.blockSignals(False)
        self.activate(len(self.sessions) - 1)
        self.refresh()
        return session

    def activate(self, index):
        if self.switching or not 0 <= index < len(self.sessions):
            return
        w = self.window
        target = self.sessions[index]
        if w.session is target:
            return
        # Text being typed belongs to the document it was typed in: commit it before switching.
        from PySide6.QtWidgets import QApplication, QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit
        focus = QApplication.focusWidget()
        typing = isinstance(focus, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit))
        # Only text entry is committed here; a canvas keeps focus so its own drag is cancelled below.
        if typing and (QWidget.window(focus) is w or QWidget.window(focus) in w.workspaces.area_windows):
            w.flush_pending_edit()
            focus.clearFocus()
        self.switching = True
        try:
            old = w.session
            old.view_state["workspace"] = w.workspaces.current
            old.view_state["image"] = w.last_image
            old.view_state["selected_index"] = w.lens_view.index
            old.selection = tuple(w.p.surfaces[i].uid for i in w.lens_view.selection)
            old.sensor_selected = w.sensor_selected
            w.lens_view.cancel_gesture()
            # A scene navigation drag in an Image area ends with the document it moved.
            controls = getattr(w, 'scene_controls', None)
            if controls is not None and controls.gesture:
                controls.gesture = None
                w.cancel_interaction()
            old.view_state['layout_mode']=w.layout_mode.currentText()
            camera=w.lens_view.navigation_snapshot() or getattr(w.lens_view,'saved_3d_camera',None)
            if camera is not None:old.view_state['camera_3d']=camera
            w.end_interaction()
            w.jobs.cancel(keep=w.SNAPSHOT_JOBS)
            w.render_busy = False
            w.candidate = None
            w._document_epoch = max(w.revision, target.revision) + 1
            w.session = target
            w.recovery = self.recoveries[target]
            w.autosave = w.recovery.path
            w.compatible_revisions = {w.revision: target.optical_fingerprint}
            w.motion_report = None
            w.motion_report_request = None
            if w.mesh_scene:
                w.retired_scenes.append(w.mesh_scene)
            w.mesh_scene = None
            w.scene_path = None
            w.last_image = None
            w.lens_view.inspected_paths = []
            w.flare_panel.details.setText("Select a physical path for this document.")
            w.flare_panel.table.setRowCount(0)
            # The canvas takes the target first, so the selection below is not remapped through the old document.
            w.lens_view.set_project(w.p)
            w.lens_view.index = min(target.view_state.get("selected_index", 0), len(w.p.surfaces) - 1)
            w.lens_view.selection = [i for i, s in enumerate(w.p.surfaces) if s.uid in target.selection] or [
                w.lens_view.index
            ]
            w.sensor_selected = target.sensor_selected
            w.lens_view.view_scale = None
            w.lens_view.saved_3d_camera=None
            w.lens_view.auto_fit = True
            # Results belong to each document's session; the analysis areas show the target's.
            w.analysis_hub.clear()
            w.refresh()
            w.layout_mode.setCurrentText(target.view_state.get('layout_mode','YZ'))
            if target.view_state.get('camera_3d'):
                w.lens_view.saved_3d_camera=target.view_state['camera_3d']
                if w.lens_view.view_3d:w.lens_view.restore_navigation(target.view_state['camera_3d'])
            elif w.lens_view.view_3d:
                w.lens_view.standard_view('Isometric');w.lens_view.fit_view()
            w.restart_render()
            if w.p.preview['scene'] == 'Flare bench':
                w.compute_flare()
            if target.view_state.get("image") is not None:
                w.preview_image.show_array(
                    target.view_state["image"], exposure=w.p.preview.get("exposure", 0)
                )
                w.preview_image.badge = "Previous image · recalculating"
            else:
                w.preview_image.image = None
                w.preview_image.linear = None
                w.preview_image.display_frame = None
                w.preview_image.setText('Rendering current design…')
                w.preview_image.update()
            for kind, key in [("analysis", "analysis"), ("wave", "wave")]:
                result = target.results.get(key)
                if result and ("rows" in result if kind == "analysis" else "psf" in result):
                    w.job_done(w.revision, kind, result)
            workspace = target.view_state.get("workspace")
            if workspace and workspace != w.workspaces.current and workspace in w.workspaces.names():
                w.workspaces.switch(workspace)
                w.statusBar().showMessage(f"{workspace} workspace, where {target.project.name} was last open.", 6000)
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(index)
            self.tabs.blockSignals(False)
            if w.p.preview.get("scene_path"):
                w.prepare_scene_change(w.p, lambda: w.refresh())
            if hasattr(w, "bridge"):
                w.bridge.schedule(w.p, w.revision)
            w.release_retired()
            self.refresh()
            w.ui_events.document_changed.emit()
        finally:
            self.switching = False

    def cycle(self, step):
        if len(self.sessions) > 1:
            self.activate((self.tabs.currentIndex() + step) % len(self.sessions))

    def close_tab(self, index):
        if not 0 <= index < len(self.sessions):
            return
        self.activate(index)
        w = self.window
        session = w.session
        if not w.confirm_unsaved(lambda: self.close_tab(self.sessions.index(session))):
            return
        self.retire_tools(session)
        self.discard_recovery(session)
        self.recoveries.pop(session).close()
        self.sessions.pop(index)
        self.tabs.blockSignals(True)
        self.tabs.removeTab(index)
        self.tabs.blockSignals(False)
        if not self.sessions:
            # The replacement document follows the same startup policy as New.
            w.use_startup(new_tab=True)
            w.statusBar().showMessage('Opened a new design.', 5000)
            if not w.startup_store.path.exists() and 'workflow_guide' in w.commands.actions:
                QTimer.singleShot(0, w.commands['workflow_guide'].trigger)
        else:
            self.activate(min(index, len(self.sessions) - 1))

    def retire_tools(self, session):
        """Cancel document work and delete its widgets only after workers return."""
        w = self.window
        for dialog in w.findChildren(QDialog):
            if not getattr(dialog, "document_bound", True):
                continue
            belongs = (
                getattr(dialog, "document_session", None) is session
                or getattr(dialog, "document_id", None) == session.identity
            )
            if not belongs or dialog in self.retired_tools:
                continue
            dialog.close()
            dialog.setEnabled(False)
            # Containers such as the Optimizer have no jobs of their own; their method pages do.
            jobs = getattr(dialog, "jobs", None)
            if jobs is not None:
                jobs.begin_close()
            self.retired_tools.append(dialog)
            for name, value in list(w.__dict__.items()):
                if value is dialog:
                    delattr(w, name)
        if hasattr(w, "dashboards"):
            w.dashboards.pop(session.identity, None)
        if self.retired_tools:
            self.collector.start(0)

    def retire(self, widget):
        """Retire a tool page that is being replaced: hidden and disabled at once, deleted only after
        its workers (and those of tool dialogs inside it) have returned."""
        targets = [widget, *widget.findChildren(QDialog)]
        widget.hide()
        widget.setEnabled(False)
        for target in targets:
            if target in self.retired_tools:
                continue
            jobs = getattr(target, "jobs", None)
            if jobs is not None:
                jobs.begin_close()
            self.retired_tools.append(target)
        self.collector.start(0)

    def collect_tools(self):
        # Entries whose objects are already gone (the window was destroyed) are dropped.
        import shiboken6
        self.retired_tools = [d for d in self.retired_tools if shiboken6.isValid(d)]
        for dialog in list(self.retired_tools):
            jobs = getattr(dialog, "jobs", None)
            if jobs is None:
                # A container goes once the retired pages inside it have drained and gone.
                if any(other is not dialog and dialog.isAncestorOf(other) for other in self.retired_tools):
                    continue
                self.retired_tools.remove(dialog)
                dialog.deleteLater()
                continue
            if jobs.pending or not jobs.drained():
                continue
            jobs.close()
            if jobs in self.window.aux_jobs:
                self.window.aux_jobs.remove(jobs)
            self.retired_tools.remove(dialog)
            dialog.deleteLater()
        if self.retired_tools:
            self.collector.start(25)

    def mark_saved(self, receipt):
        session = next((s for s in self.sessions if s.identity == receipt.snapshot.session_id), None)
        if session is None:
            return False
        current = session.mark_saved(receipt.snapshot, receipt.path)
        if current:
            self.discard_recovery(session)
        self.refresh()
        return current

    def discard_recovery(self, session):
        """Retire an autosave and its writer together, including a restored source."""
        self.window.persistence.jobs.cancel('recovery-' + session.identity)
        restored = getattr(session, 'restored_autosave', None)
        paths = [self.recoveries[session].path] + ([restored] if restored is not None else [])
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                self.window.statusBar().showMessage('Recovery file retained: ' + str(error))
        session.restored_autosave = None

    def recover(self):
        for session in self.sessions:
            if session.dirty:
                self.window.persistence.save(session.snapshot(), self.recoveries[session].path, recovery=True)

    def confirm_close(self, after):
        for index, session in enumerate(self.sessions):
            if not session.dirty:
                continue
            self.activate(index)
            if not self.window.confirm_unsaved(after):
                return False
            # Discarded: its autosave must not come back as a recovery offer.
            session.dirty = False
            self.discard_recovery(session)
        return True

    def close_recoveries(self):
        for recovery in self.recoveries.values():
            recovery.close()
