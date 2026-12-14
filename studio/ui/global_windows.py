"""Global windows: application features available from every workspace.

Library, Preferences, Help, History, Export, Blender and Activity open over
the current workspace without changing it. Each has one instance, remembers
its placement (including the monitor), can be pinned above the main window,
and closes with Escape.
"""
from PySide6.QtCore import Qt, QTimer, QObject, QEvent
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QToolButton, QListWidget, QListWidgetItem,
    QStackedWidget, QWidget, QPushButton, QCheckBox, QComboBox, QSpinBox, QLineEdit, QApplication)
from ..runtime import app_settings
from .icons import icon
from .kit import Section, details
from .theme import scaled


def valid(widget):
    if widget is None:
        return False
    try:
        import shiboken6
        return shiboken6.isValid(widget)
    except ImportError:
        try:
            widget.objectName()
            return True
        except RuntimeError:
            return False


def pin_button(dialog, key):
    """The pin of a global window that is not a GlobalWindow (Library, Help)."""
    button = QToolButton()
    button.setIcon(icon('pin'))
    button.setCheckable(True)
    button.setAutoRaise(True)
    button.setToolTip('Keep this window above the main window')
    button.setAccessibleName('Pin window')

    def apply(pinned, save=True):
        geometry = dialog.geometry()
        visible = dialog.isVisible()
        dialog.setWindowFlag(Qt.WindowStaysOnTopHint, bool(pinned))
        if visible:
            dialog.setGeometry(geometry)
            dialog.show()
        if save:
            app_settings('GlobalWindows').setValue(key + '/pinned', bool(pinned))
    button.setChecked(app_settings('GlobalWindows').value(key + '/pinned', False, type=bool))
    button.toggled.connect(apply)
    if button.isChecked():
        apply(True, save=False)
    return button


class GlobalWindow(QDialog):
    """Frame shared by the global windows: title, pin and content, optionally with pages."""
    document_bound = False
    KEY = ''
    TITLE = ''
    GLYPH = 'info'
    SIZE = (820, 600)

    def __init__(self, window, pages=None):
        super().__init__(window, Qt.Window | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowMinMaxButtonsHint)
        self.window = window
        self.setModal(False)
        self.setWindowTitle(self.TITLE)
        self.setWindowIcon(icon(self.GLYPH))
        self.setMinimumSize(480, 360)
        self.resize(*self.SIZE)
        self.setProperty('lens_polished', True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QWidget()
        header.setObjectName('area_header')
        header.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(header)
        row.setContentsMargins(scaled(12), scaled(4), scaled(8), scaled(4))
        title = QLabel(self.TITLE)
        title.setObjectName('dialog_title')
        row.addWidget(title)
        row.addStretch(1)
        self.header_row = row
        self.pin = QToolButton()
        self.pin.setIcon(icon('pin'))
        self.pin.setCheckable(True)
        self.pin.setToolTip('Keep this window above the main window')
        self.pin.setAccessibleName('Pin window')
        settings = app_settings('GlobalWindows')
        self.pin.setChecked(settings.value(self.KEY + '/pinned', False, type=bool))
        self.pin.toggled.connect(self.set_pinned)
        row.addWidget(self.pin)
        outer.addWidget(header)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        if pages:
            outer.addWidget(self.body, 1)
        else:
            # Single-page windows scroll like paged ones when the window is shorter than the page.
            from PySide6.QtWidgets import QScrollArea
            frame = QScrollArea()
            frame.setWidgetResizable(True)
            frame.setFrameShape(QScrollArea.NoFrame)
            frame.setWidget(self.body)
            outer.addWidget(frame, 1)
        self.pages = {}
        self.page_list = None
        if pages:
            split = QHBoxLayout()
            split.setContentsMargins(0, 0, 0, 0)
            split.setSpacing(0)
            self.page_list = QListWidget()
            self.page_list.setObjectName('page_list')
            self.page_list.setAccessibleName(self.TITLE + ' pages')
            widest = max(self.page_list.fontMetrics().horizontalAdvance(title) for _, title, _ in pages)
            self.page_list.setFixedWidth(max(scaled(112), widest + scaled(34)))
            self.stack = QStackedWidget()
            for key, title, builder in pages:
                item = QListWidgetItem(title)
                item.setData(Qt.UserRole, key)
                item.setToolTip(title)
                self.page_list.addItem(item)
                holder = QWidget()
                holder_layout = QVBoxLayout(holder)
                holder_layout.setContentsMargins(scaled(12), scaled(8), scaled(12), scaled(12))
                # A page taller than the window scrolls instead of compressing its rows.
                from PySide6.QtWidgets import QScrollArea
                frame = QScrollArea()
                frame.setAccessibleName(self.TITLE + ' · ' + title)
                frame.setWidgetResizable(True)
                frame.setFrameShape(QScrollArea.NoFrame)
                frame.setWidget(holder)
                self.stack.addWidget(frame)
                self.pages[key] = {'title': title, 'builder': builder, 'holder': holder, 'frame': frame, 'widget': None}
            window.ui_events.document_changed.connect(self.refresh_document)
            self.page_list.currentRowChanged.connect(self.show_row)
            split.addWidget(self.page_list)
            split.addWidget(self.stack, 1)
            self.body_layout.addLayout(split, 1)
        if self.pin.isChecked():
            self.set_pinned(True, save=False)

    def refresh_document(self):
        if self.isVisible() and self.page_list is not None and self.page_list.currentRow() >= 0:
            self.show_row(self.page_list.currentRow())

    def showEvent(self, event):
        if self.page_list is None and not self.property('labels_aligned'):
            # Single-page windows (Blender, Activity) share the label column of paged ones.
            from .kit import align_labels
            self.setProperty('labels_aligned', True)
            align_labels(self)
        super().showEvent(event)
        # Keyboard focus starts in the content, not on the pin button.
        if self.focusWidget() in (None, self.pin):
            self.pin.nextInFocusChain().setFocus(Qt.OtherFocusReason)

    def set_pinned(self, pinned, save=True):
        geometry = self.geometry()
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(pinned))
        if visible:
            self.setGeometry(geometry)
            self.show()
        if save:
            app_settings('GlobalWindows').setValue(self.KEY + '/pinned', bool(pinned))

    def show_row(self, row):
        if row < 0:
            return
        key = self.page_list.item(row).data(Qt.UserRole)
        self.show_page(key)

    def show_page(self, key):
        if key not in self.pages:
            return
        page = self.pages[key]
        if not valid(page['widget']) or not self.page_current(key, page['widget']):
            if valid(page['widget']):
                old = page['widget']
                page['holder'].layout().removeWidget(old)
                documents = getattr(self.window, 'documents', None)
                if documents is not None and (getattr(old, 'jobs', None) is not None or old.findChildren(QDialog)):
                    # A page whose workers may still run is deleted only after they return.
                    documents.retire(old)
                else:
                    old.setParent(None)
                    old.deleteLater()
            page['widget'] = page['builder']()
            from .kit import align_labels
            align_labels(page['widget'])
            page['holder'].layout().addWidget(page['widget'], 1)
            page['widget'].show()
            from .help import attach_help
            attach_help(page['widget'])
        # A cached page hidden by its own dialog (Escape) is shown again.
        page['widget'].show()
        self.stack.setCurrentWidget(page['frame'])
        for row in range(self.page_list.count()):
            if self.page_list.item(row).data(Qt.UserRole) == key:
                self.page_list.blockSignals(True)
                self.page_list.setCurrentRow(row)
                self.page_list.blockSignals(False)

    def page_current(self, key, widget):
        """A document-bound page is rebuilt for another document."""
        if not widget.isEnabled() and widget in self.window.documents.retired_tools:
            return False
        session = getattr(widget, 'document_session', None)
        identity = getattr(widget, 'document_id', None)
        if session is not None and getattr(widget, 'retained', False) is False and session is not self.window.session:
            return False
        if identity is not None and identity != self.window.session.identity:
            return False
        return True

    def open(self, page=None):
        if self.pages:
            if page is None:
                row = max(0, self.page_list.currentRow())
                page = self.page_list.item(row).data(Qt.UserRole)
            self.show_page(page)
        self.show()
        self.raise_()
        self.activateWindow()
        return self


class _EmbeddedEscape(QObject):
    """Escape never hides an embedded tool page: in a global window it closes the window, in an area
    it does nothing."""
    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            top = QWidget.window(obj)
            if top is not obj and isinstance(top, QDialog):
                top.reject()
            event.accept()
            return True
        return False


_ESCAPE = _EmbeddedEscape()


def embed(dialog):
    """A tool dialog shown as a page of a global window: no second title or dialog margins, and
    content that fits the window width (button rows wrap, lists narrow) instead of scrolling sideways."""
    from PySide6.QtWidgets import QScrollArea, QComboBox, QLabel, QVBoxLayout, QLineEdit
    from .kit import wrap_button_rows
    if dialog.isWindow():
        dialog.setWindowFlags(Qt.Widget)
    for target in (dialog, *dialog.findChildren(QDialog)):
        if not target.property('lens_escape'):
            target.setProperty('lens_escape', True)
            target.installEventFilter(_ESCAPE)
    dialog.setSizeGripEnabled(False) if hasattr(dialog, 'setSizeGripEnabled') else None
    # Tool dialogs nested in the page (method tabs) are pages too: no dialog title or margins.
    for target in (dialog, *dialog.findChildren(QDialog)):
        if target.property('lens_embedded'):
            continue
        target.setProperty('lens_embedded', True)
        target.setProperty('lens_polished', True)
        # The standalone window minimum would force the area or page wider than it is.
        target.setMinimumSize(0, 0)
        if target.layout() is not None:
            target.layout().setContentsMargins(0, 0, 0, 0)
        box = getattr(target, 'layout_box', None)
        if box is not None:
            box.setContentsMargins(0, 0, scaled(4), 0)
            box.setSpacing(scaled(6))
    for scroll in dialog.findChildren(QScrollArea):
        if scroll.widgetResizable():
            scroll.setFrameShape(QScrollArea.NoFrame)
    for combo in dialog.findChildren(QComboBox):
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)
    for edit in dialog.findChildren(QLineEdit):
        # Short fields such as targets stay readable when a row narrows.
        # Only free-standing fields: the editors inside spin boxes, lists and shortcut fields size with their control.
        from PySide6.QtWidgets import QAbstractSpinBox, QKeySequenceEdit
        if not isinstance(edit.parentWidget(), (QComboBox, QAbstractSpinBox, QKeySequenceEdit)):
            edit.setMinimumWidth(max(edit.minimumWidth(), scaled(90)))
    for label in dialog.findChildren(QLabel):
        # Notes stacked in a column wrap; a long single line would set the page's minimum width.
        holder = label.parentWidget().layout() if label.parentWidget() is not None else None
        stacked = isinstance(holder, QVBoxLayout) and holder.indexOf(label) >= 0
        if not label.wordWrap() and (stacked or len(label.text()) > 60):
            label.setWordWrap(True)
    wrap_button_rows(dialog)
    # Fields narrow with the page instead of widening it.
    from .kit import allow_narrow
    allow_narrow(dialog)
    return dialog


class PreferencesWindow(GlobalWindow):
    KEY = 'preferences'
    TITLE = 'Preferences'
    GLYPH = 'settings'
    SIZE = (760, 560)

    def __init__(self, window):
        super().__init__(window, [('interface', 'Interface', self.interface_page), ('metrics', 'Key metrics', self.metrics_page),
                                  ('editing', 'Editing', self.editing_page), ('analysis', 'Analysis', self.analysis_page),
                                  ('library', 'Library', self.library_page), ('performance', 'Performance', self.performance_page),
                                  ('diagnostics', 'Diagnostics', self.diagnostics_page)])

    def interface_page(self):
        from .preferences import readability, density, apply_preferences
        settings = app_settings('Readability')
        scale_value, contrast_value = readability(settings)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section('Display')
        scale = QSpinBox()
        scale.setRange(80, 160)
        scale.setSingleStep(10)
        scale.setSuffix('%')
        scale.setValue(scale_value)
        scale.setAccessibleName('Interface scale')
        section.row('Interface scale', scale, 'Text and controls, 80 to 160%. The display scale of each monitor applies on top.')
        contrast = QCheckBox('High contrast')
        contrast.setChecked(contrast_value)
        section.row('Contrast', contrast, 'Raises text, line and border contrast in the interface and the canvases.')
        dense = QComboBox()
        dense.addItem('Comfortable', 'comfortable')
        dense.addItem('Compact', 'compact')
        dense.setCurrentIndex(1 if density(settings) == 'compact' else 0)
        section.row('Density', dense, 'Compact uses shorter rows and controls for small screens.')

        def apply():
            settings.setValue('font_scale', scale.value())
            settings.setValue('high_contrast', contrast.isChecked())
            settings.setValue('density', dense.currentData())
            apply_preferences(QApplication.instance(), scale.value(), contrast.isChecked(), dense.currentData())
        scale.valueChanged.connect(apply)
        contrast.toggled.connect(apply)
        dense.currentIndexChanged.connect(apply)
        layout.addWidget(section)
        hints = Section('Layout editor')
        box = QCheckBox('Show key hints under the layout')
        action = self.window.commands['shortcut_hints']
        box.setChecked(action.isChecked())
        box.toggled.connect(lambda value: (action.setChecked(not value), action.trigger()))
        hints.row('Hints', box)
        layout.addWidget(hints)
        layout.addStretch(1)
        return page

    def metrics_page(self):
        from .shell import METRICS
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section('Lens strip metrics')
        section.add(details('Up to four results shown beside the lens summary. Clicking one opens its analysis.'))
        current = self.window.lens_strip.saved_metrics()
        boxes = {}

        def apply():
            keys = [k for k, b in boxes.items() if b.isChecked()][:4]
            app_settings('Readability').setValue('key_metrics', ','.join(keys))
            self.window.lens_strip.set_metrics(keys)
            for key, box in boxes.items():
                box.setEnabled(box.isChecked() or len(keys) < 4)
        for key, (label, kind) in METRICS.items():
            box = QCheckBox(label)
            box.setChecked(key in current)
            box.toggled.connect(apply)
            section.add(box)
            boxes[key] = box
        apply()
        layout.addWidget(section)
        layout.addStretch(1)
        return page

    def editing_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        from .editor_tools import KeymapEditor
        editor = KeymapEditor(self.window.lens_view, self.window)
        layout.addWidget(editor, 1)
        return page

    def analysis_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section('Update policy')
        section.add(details('Spot, distortion, field curvature, lateral color and the other ray results update after every design change. '
                            'MTF, PSF, encircled energy, ray fans and through focus take longer and show Stale with Update.'))
        box = QCheckBox('Update slow analyses automatically in new Analysis areas')
        settings = app_settings('Analysis')
        box.setChecked(settings.value('auto_default', False, type=bool))
        box.toggled.connect(lambda value: settings.setValue('auto_default', bool(value)))
        section.add(box)
        layout.addWidget(section)
        layout.addStretch(1)
        return page

    def library_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section('Location')
        from ..library import Library
        try:
            root = str(Library().root)
        except (ValueError, OSError) as error:
            root = str(error)
        label = QLabel(root)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        section.row('Folder', label)
        button = QPushButton('Choose folder…')

        def choose():
            self.window.open_library()
            library = getattr(self.window, 'library_window', None)
            if library is not None:
                library.location()
                label.setText(str(library.library.root))
        button.clicked.connect(choose)
        section.add_buttons(button)
        layout.addWidget(section)
        layout.addStretch(1)
        return page

    def performance_page(self):
        w = self.window
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section('Calculation device')
        device = QLabel(w.backend)
        device.setTextFormat(Qt.PlainText)
        device.setWordWrap(True)
        if getattr(w, 'backend_reason', None):
            device.setText(f'{w.backend}\n{w.backend_reason}')
        section.row('Device', device)
        retry = QPushButton(w.commands['retry_gpu'].text())
        retry.clicked.connect(w.commands['retry_gpu'].trigger)
        # Retrying applies only after a launch fell back to the CPU.
        from ..startup import fallback_file
        retry.setEnabled(fallback_file().exists())
        retry.setToolTip('Available when Lens Studio disabled the GPU at startup')
        retry.clicked.connect(lambda: retry.setEnabled(False))
        section.add_buttons(retry)
        layout.addWidget(section)
        layout.addStretch(1)
        return page

    def diagnostics_page(self):
        w = self.window
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section('Installation')
        buttons = []
        for key in ('doctor', 'export_diagnostics'):
            button = QPushButton(w.commands[key].text())
            button.clicked.connect(w.commands[key].trigger)
            buttons.append(button)
        section.add_buttons(*buttons)
        layout.addWidget(section)
        layout.addStretch(1)
        return page


class HistoryWindow(GlobalWindow):
    KEY = 'history'
    TITLE = 'History'
    GLYPH = 'history'
    SIZE = (1000, 640)

    def __init__(self, window):
        super().__init__(window, [('runs', 'Runs', self.runs), ('pinned', 'Pinned', self.pinned), ('sweeps', 'Sweeps', self.sweeps),
                                  ('compare', 'Compare designs', self.compare), ('storage', 'Storage', self.storage)])

    def runs(self):
        from .analysis_runs import RunLibrary
        page = embed(RunLibrary(self.window))
        self.window.run_library = page
        return page

    def pinned(self):
        from .dashboard import Dashboard
        page = embed(Dashboard(self.window))
        self.window.__dict__.setdefault('dashboards', {})[self.window.session.identity] = page
        return page

    def sweeps(self):
        from .productivity import SweepBuilder
        page = embed(SweepBuilder(self.window))
        self.window.sweeps_window = page
        return page

    def storage(self):
        from .productivity import StorageManager
        page = embed(StorageManager(self.window))
        page.retained = True
        self.window.storage_window = page
        return page

    def compare(self):
        w = self.window
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section('Compare designs')
        section.add(details('Compares the current design with the design before the last edit, or with the candidate of the last search. '
                            'Images and numbers open side by side.'))
        button = QPushButton('Compare')
        button.setObjectName('primary')
        button.clicked.connect(w.compare_designs)
        section.add_buttons(button)
        layout.addWidget(section)
        layout.addStretch(1)
        return page


class ExportWindow(GlobalWindow):
    KEY = 'export'
    TITLE = 'Export'
    GLYPH = 'export'
    SIZE = (820, 600)

    def __init__(self, window):
        super().__init__(window, [('design', 'Design', self.design), ('image', 'Image', self.image), ('queue', 'Queue', self.queue),
                                  ('reports', 'Reports', self.reports)])

    def actions(self, title, note, keys, primary=None):
        w = self.window
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        section = Section(title)
        section.add(details(note))
        buttons = []
        for key in keys:
            button = QPushButton(w.commands[key].text())
            if key == primary:
                button.setObjectName('primary')
            button.clicked.connect(w.commands[key].trigger)
            button.setEnabled(w.commands[key].isEnabled())
            w.commands[key].changed.connect(lambda b=button, k=key: b.setEnabled(w.commands[k].isEnabled()) if valid(b) else None)
            buttons.append(button)
        section.add_buttons(*buttons)
        layout.addWidget(section)
        layout.addStretch(1)
        return page

    def design(self):
        return self.actions('Design', 'Exports the prescription for other optical software. The compatibility report lists what the format cannot hold before the file is written.',
                            ('export_design', 'export_configs', 'portable'), 'export_design')

    def image(self):
        w = self.window
        page = self.actions('Image', 'Export image renders a new file at the size set in Properties > Render. Save preview image uses the displayed resolution and becomes available when the current preview passes its checks. Desqueeze applies to both.',
                            ('export_image', 'save_image'), 'export_image')
        box = QCheckBox('Desqueeze saved images')
        box.setChecked(w.export_desqueezed.isChecked())
        box.toggled.connect(w.export_desqueezed.setChecked)
        w.export_desqueezed.toggled.connect(box.setChecked)
        page.findChild(Section).form.insertRow(1, box)
        return page

    def queue(self):
        from .productivity import ExportQueue
        current = getattr(self.window, 'queue_window', None)
        if not valid(current):
            current = self.window.queue_window = ExportQueue(self.window)
        page = embed(current)
        page.retained = True
        return page

    def reports(self):
        return self.actions('Reports', 'Configuration reports and sampled wave tables as files.', ('export_reports', 'export_wave'))


class BlenderWindow(GlobalWindow):
    KEY = 'blender'
    TITLE = 'Blender'
    GLYPH = 'blender'
    SIZE = (560, 420)

    def __init__(self, window):
        super().__init__(window)
        from ..bridge import Bridge
        if not hasattr(window, 'bridge'):
            window.bridge = Bridge(window)
        bridge = window.bridge
        bridge.schedule(window.p, window.revision)
        layout = QVBoxLayout()
        layout.setContentsMargins(scaled(16), scaled(12), scaled(16), scaled(12))
        self.body_layout.addLayout(layout)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName('section_heading')
        layout.addWidget(self.status)
        steps = Section('Setup')
        steps.add(details('1. In Blender, install lens_studio_bridge.zip from the Lens Studio folder with Edit > Preferences > Get Extensions > Install from Disk.\n'
                          '2. Select a Lens Sim camera and open its Lens Studio panel in the camera properties.\n'
                          '3. Enter the port and session token below. Automatic previews pause while that camera uses the rendered viewport.'))
        server = bridge.server
        for label, value, secret in [('Port', str(server.server.server_port), False), ('Session token', server.token, True)]:
            row = QHBoxLayout()
            field = QLineEdit(value)
            field.setReadOnly(True)
            if secret:
                field.setEchoMode(QLineEdit.Password)
            row.addWidget(field, 1)
            if secret:
                show = QCheckBox('Show')
                show.toggled.connect(lambda checked, f=field: f.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password))
                row.addWidget(show)
            copy = QPushButton('Copy')
            copy.clicked.connect(lambda checked=False, v=value: QApplication.clipboard().setText(v))
            row.addWidget(copy)
            holder = QWidget()
            holder.setLayout(row)
            steps.row(label, holder)
        layout.addWidget(steps)
        layout.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_status)
        self.timer.start(300)
        self.update_status()

    def update_status(self):
        if not self.isVisible() and self.timer.isActive():
            return
        text = self.window.bridge.server.connection_status()
        self.status.setText(text)
        connected = not text.startswith(('Waiting', 'Disconnected'))
        self.window.lens_strip.global_buttons['blender'].setToolTip('Blender connection: ' + ('connected' if connected else 'not connected'))


class ActivityWindow(GlobalWindow):
    KEY = 'activity'
    TITLE = 'Activity'
    GLYPH = 'activity'
    SIZE = (720, 420)

    def __init__(self, window):
        super().__init__(window)
        layout = QVBoxLayout()
        layout.setContentsMargins(scaled(8), scaled(8), scaled(8), scaled(8))
        self.body_layout.addLayout(layout)
        hint = QLabel('Choose a line in the log, then select Explain message for help with it.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        row = QHBoxLayout()
        explain = QPushButton('Explain message')
        explain.setToolTip('Read what the selected message means and what to do next')
        explain.clicked.connect(self.explain_message)
        row.addWidget(explain)
        copy = QPushButton('Copy log')
        copy.clicked.connect(lambda: QApplication.clipboard().setText(window.activity.log_view.toPlainText()))
        row.addStretch(1)
        row.addWidget(copy)
        layout.addLayout(row)
        layout.addWidget(window.activity.log_view, 1)
        window.activity.log_view.show()

    def explain_message(self):
        from PySide6.QtGui import QTextCursor
        from .help import show_message_help

        cursor = QTextCursor(self.window.activity.log_view.textCursor())
        cursor.setPosition(cursor.selectionStart())
        return show_message_help(self, cursor.block().text())


WINDOWS = {'preferences': PreferencesWindow, 'history': HistoryWindow, 'export': ExportWindow, 'blender': BlenderWindow, 'activity': ActivityWindow}


def open_window(window, key, page=None):
    """Open (or bring forward) a global window; the workspace layout is untouched."""
    if key == 'library':
        window.open_library()
        library = getattr(window, 'library_window', None)
        if library is not None and page:
            library.show_page(page)
        return library
    if key == 'help':
        from .help import show_help
        return show_help(window)
    windows = window.__dict__.setdefault('global_windows', {})
    current = windows.get(key)
    if not valid(current):
        current = windows[key] = WINDOWS[key](window)
    return current.open(page)
