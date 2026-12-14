"""Consistent dialog hierarchy and screen fitting for specialized engineering tools."""
from PySide6.QtCore import QObject, QEvent
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QApplication, QDialog, QMessageBox, QFileDialog, QInputDialog,
    QVBoxLayout, QFormLayout, QLabel, QTableWidget, QDialogButtonBox, QWidget, QScrollArea)
from .controls import configure_table, CellSpec, NUMBER


_SHOW_HIDE = (QEvent.Show, QEvent.Hide)
_PLAIN_DIALOGS = ('QDialog', 'QMessageBox', 'QInputDialog', 'QFileDialog', 'CommandSearch')


def delete_dialog(dialog):
    """Retire a one-use dialog after its caller has read the result.

    A nested modal loop can return because the parent was destroyed; Qt has
    already deleted the child in that case.
    """
    from shiboken6 import isValid
    if not isValid(dialog):
        return
    # Help opened from this modal stays open after it: it moves back to the main window.
    help_dialog = getattr(dialog, 'help_dialog', None)
    if help_dialog is not None and isValid(help_dialog) and help_dialog.parentWidget() is dialog:
        from .help import main_window
        root = main_window(dialog.parentWidget())
        if root is not None:
            visible = help_dialog.isVisible()
            help_dialog.setParent(root, help_dialog.windowFlags())
            root.help_dialog = help_dialog
            if visible:
                help_dialog.show()
    dialog.deleteLater()


class DialogPolish(QObject):
    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in _SHOW_HIDE:
            return False
        memory = getattr(QApplication.instance(), '_lens_geometry_memory', None)
        if memory is not None:
            memory.eventFilter(obj, event)
        if kind == QEvent.Show and isinstance(obj, QDialog) and not isinstance(obj, (QMessageBox, QFileDialog, QInputDialog)):
            if not obj.property('lens_polished'):
                obj.setProperty('lens_polished', True)
                layout = obj.layout()
                if isinstance(layout, QFormLayout) and layout.rowCount() > 12:
                    buttons = obj.findChild(QDialogButtonBox)
                    if buttons and layout.getWidgetPosition(buttons)[0] >= 0:
                        layout.takeRow(buttons)
                    content = QWidget()
                    content.setLayout(layout)
                    outer = QVBoxLayout(obj)
                    scroll = QScrollArea()
                    scroll.setWidgetResizable(True)
                    scroll.setFrameShape(QScrollArea.NoFrame)
                    scroll.setWidget(content)
                    outer.addWidget(scroll, 1)
                    if buttons:
                        outer.addWidget(buttons)
                    layout = outer
                if layout:
                    layout.setContentsMargins(20, 16, 20, 16)
                    layout.setSpacing(12)
                    if not obj.findChild(QLabel, 'dialog_title') and not obj.findChild(QLabel, 'command_search') and obj.windowTitle() != 'Find a command':
                        heading = QLabel(obj.windowTitle())
                        heading.setObjectName('dialog_title')
                        if isinstance(layout, QVBoxLayout):
                            layout.insertWidget(0, heading)
                        elif isinstance(layout, QFormLayout):
                            layout.insertRow(0, heading)
                        else:
                            heading.deleteLater()
                for table in obj.findChildren(QTableWidget):
                    # Transactional table-dialog editors already carry explicit schemas.
                    if table.horizontalHeaderItem(0) and table.horizontalHeaderItem(0).text() == 'Group name':
                        configure_table(table, {1: CellSpec('integer', minimum=1), 2: CellSpec('integer', minimum=1), 3: NUMBER, 4: NUMBER})
                for buttons in obj.findChildren(QDialogButtonBox):
                    # The accepting button is the primary action, whatever its label.
                    primary = buttons.button(QDialogButtonBox.Ok) or next(
                        (b for b in buttons.buttons() if buttons.buttonRole(b) == QDialogButtonBox.AcceptRole), None)
                    if primary and not primary.objectName():
                        primary.setObjectName('primary')
                        primary.style().unpolish(primary)
                        primary.style().polish(primary)
            screen = obj.screen() or QGuiApplication.primaryScreen()
            available = screen.availableGeometry()
            obj.resize(min(obj.width(), max(450, available.width()-64)), min(obj.height(), max(320, available.height()-80)))
        return False


def install_dialog_polish(app):
    if not hasattr(app, '_lens_dialog_polish'):
        app._lens_dialog_polish = DialogPolish(app)
        app.installEventFilter(app._lens_dialog_polish)





class _GeometryMemory(QObject):
    """Tool windows reopen where the user left them."""
    def eventFilter(self, obj, event):
        # Runs for every event in the application: test the type first.
        kind = event.type()
        if kind not in _SHOW_HIDE or not isinstance(obj, QDialog) or not obj.isWindow():
            return False
        if True:
            name = obj.__class__.__name__
            if name in _PLAIN_DIALOGS:
                return False
            # One settings object: Qt batches its writes instead of flushing the
            # file each time a dialog hides.
            if getattr(self, 'settings', None) is None:
                from ..runtime import app_settings
                self.settings = app_settings('Geometry')
                self.known = {}
            if kind == QEvent.Show and not obj.property('geometry_restored'):
                obj.setProperty('geometry_restored', True)
                stored = self.known.get(name) or self.settings.value(name)
                if stored is not None:
                    obj.restoreGeometry(stored)
            elif kind == QEvent.Hide:
                geometry = obj.saveGeometry()
                if self.known.get(name) != geometry:
                    self.known[name] = geometry
                    self.settings.setValue(name, geometry)
        return False


def remember_geometry(app):
    # Dispatched from the dialog polish filter, so it adds no application-wide filter.
    if getattr(app, '_lens_geometry_memory', None) is None:
        app._lens_geometry_memory = _GeometryMemory(app)
    return app._lens_geometry_memory
