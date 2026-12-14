"""Settings editors shown inline in Properties instead of in modal dialogs.

Editor builders create their content as before and end with finish(): from
the main window the editor opens at the top of the matching Properties tab,
Apply commits the result as one Undo step, and Cancel discards it. An editor
started for one design state is not applied after the design changes; it
offers Reopen instead. Elsewhere (tool windows, tests without a window)
finish() runs the dialog modally as before.
"""
from PySide6.QtCore import Qt
from .dialogs import delete_dialog
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton

# Editor title -> Properties tab.
TABS = {
    'Barrel and baffles': 'lens', 'Linked motion': 'lens', 'Focus groups': 'lens',
    'Zoom configurations': 'lens', 'Glass catalog': 'lens', 'Parameter links': 'lens',
    'Parameter limits': 'lens', 'Physical models': 'physics', 'Surface reflectance': 'surface',
    'Merit function': 'optimize', 'Alignment and rigid assemblies': 'optimize', 'Manufacturing tolerances': 'optimize',
    'Tolerance trials and compensators': 'optimize', 'Manufacturing limits': 'optimize',
    'Tolerance Gaussian-copula correlations': 'optimize',
}


def host_window(parent):
    """The main window when the editor can be shown inline in its Properties."""
    while parent is not None:
        if hasattr(parent, 'properties') and hasattr(parent, 'workspaces'):
            return parent
        if parent.isWindow():
            return None
        parent = parent.parentWidget()
    return None


def finish(parent, dialog, value=None, on_accept=None):
    """Run an editor: inline in Properties from the main window, else modally.

    value() returns the edited project after the dialog's own accept handler
    accepted it; on_accept() is called instead when the editor commits itself.
    Returns the value for a modal run and None for an inline one.
    """
    window = host_window(parent)
    tab = TABS.get(dialog.windowTitle())
    if window is None or tab is None or getattr(window, 'loading', False):
        try:
            if dialog.exec() != QDialog.Accepted:
                return None
            if on_accept is not None:
                on_accept()
                return None
            return value() if value is not None else None
        finally:
            delete_dialog(dialog)
    InlineEditor(window, dialog, tab, value, on_accept)
    return None


class InlineEditor(QFrame):
    def __init__(self, window, dialog, tab, value, on_accept):
        super().__init__()
        self.window = window
        self.dialog = dialog
        self.value = value
        self.on_accept = on_accept
        self.identity = window.session.identity
        self.revision = window.revision
        self.setObjectName('inline_editor')
        self.setFrameShape(QFrame.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.banner = QFrame()
        self.banner.setObjectName('banner')
        self.banner.setProperty('kind', 'stale')
        row = QHBoxLayout(self.banner)
        row.setContentsMargins(8, 4, 8, 4)
        self.banner_text = QLabel('The design changed after this editor opened. Reopen it to edit the current design.')
        self.banner_text.setWordWrap(True)
        row.addWidget(self.banner_text, 1)
        self.banner.hide()
        layout.addWidget(self.banner)
        dialog.setWindowFlags(Qt.Widget)
        dialog.setModal(False)
        dialog.setParent(self)
        layout.addWidget(dialog)
        buttons = dialog.findChild(QDialogButtonBox)
        if buttons is not None:
            ok = buttons.button(QDialogButtonBox.Ok)
            if ok is not None:
                ok.setText('Apply')
            self.ok = ok
        else:
            self.ok = None
        dialog.accepted.connect(self.accepted)
        dialog.rejected.connect(self.close_editor)
        properties = window.properties
        current = properties.editors.get(tab)
        if current is not None:
            current.dialog.reject()
        properties.editors[tab] = self
        self.tab = tab
        properties.layouts[tab].insertWidget(0, self)
        window.ui_events.preview_changed.connect(self.check_state)
        window.ui_events.document_changed.connect(self.check_state)
        window.reveal_properties(tab)
        from .help import attach_help
        attach_help(self)
        dialog.show()
        self.show()
        scroll = properties.pages[tab].parentWidget().parentWidget()
        if hasattr(scroll, 'verticalScrollBar'):
            scroll.verticalScrollBar().setValue(0)

    def current(self):
        w = self.window
        return w.session.identity == self.identity and w.revision == self.revision

    def check_state(self):
        try:
            stale = not self.current()
        except RuntimeError:
            return
        if stale and not self.banner.isVisible():
            self.banner.show()
            if self.ok is not None:
                self.ok.setEnabled(False)
                self.ok.setToolTip('The design changed after this editor opened.')
            buttons = self.dialog.findChild(QDialogButtonBox)
            if buttons is not None and not getattr(self, 'reopen', None):
                self.reopen = QPushButton('Reopen')
                self.reopen.setToolTip('Open this editor again for the current design')
                buttons.addButton(self.reopen, QDialogButtonBox.ActionRole)
                self.reopen.clicked.connect(self.reopen_editor)

    def reopen_editor(self):
        title = self.dialog.windowTitle()
        self.dialog.reject()
        command = {'Barrel and baffles': 'barrel', 'Linked motion': 'mechanisms', 'Focus groups': 'focus_groups',
                   'Zoom configurations': 'configurations', 'Physical models': 'physical_settings',
                   'Surface reflectance': 'coating', 'Merit function': 'merit_editor', 'Alignment and rigid assemblies': 'alignment',
                   'Manufacturing tolerances': 'tolerance_editor', 'Tolerance trials and compensators': 'tolerance_run_settings',
                   'Parameter links': 'relationships', 'Parameter limits': 'parameter_bounds',
                   'Manufacturing limits': 'constraint_profiles', 'Tolerance Gaussian-copula correlations': 'tolerance_correlation'}.get(title)
        if command and command in self.window.commands.actions:
            self.window.commands[command].trigger()
        elif title == 'Glass catalog' and hasattr(self.window, 'materials'):
            # The catalog editor has no command of its own; Library opens it.
            self.window.materials()

    def accepted(self):
        w = self.window
        if not self.current():
            w.statusBar().showMessage('The design changed after the editor opened; nothing was applied.', 8000)
            self.close_editor()
            return
        if self.on_accept is not None:
            w.guard(self.on_accept)
        elif self.value is not None:
            result = self.value()
            if result is not None:
                w.guard(lambda: w.commit(result))
        self.close_editor()

    def close_editor(self):
        properties = self.window.properties
        if properties.editors.get(self.tab) is self:
            properties.editors.pop(self.tab)
        try:
            self.window.ui_events.preview_changed.disconnect(self.check_state)
            self.window.ui_events.document_changed.disconnect(self.check_state)
        except (RuntimeError, TypeError):
            pass
        self.hide()
        self.deleteLater()
