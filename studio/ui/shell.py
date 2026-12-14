"""Window shell: the top bar (menus and workspace tabs) and the lens strip.

The lens strip carries Undo and Redo, the document switcher, the lens picker,
the lens summary (focal length, f-number, focus distance, format, squeeze),
the key metrics, command search and the global window buttons.
"""
import math
from PySide6.QtCore import Qt, QSize, QEvent, QStringListModel, QTimer
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QMenuBar, QToolButton, QMenu, QLineEdit, QLabel,
    QSizePolicy, QCompleter, QApplication, QMessageBox, QFrame)
from .icons import icon
from .theme import scaled, size
from .controls import numeric, tool

WORKSPACE_TASKS = {
    'Layout': 'Select a lens element, then edit its shape in Properties.',
    'Design': 'Select a surface in the table to edit its radius, spacing or glass.',
    'Look': 'Choose a scene in Image and adjust the output in Render settings.',
    'Analyze': 'Choose a measurement in an Analysis panel. Use Update to recalculate.',
    'Optimize': 'Add a variable, run a search and compare the candidate before accepting it.',
    'Tolerance': 'Set manufacturing tolerances and run trials to estimate yield.',
}
WINDOW_TASKS = {
    'library': 'Open saved designs or insert a shape',
    'history': 'Inspect and compare saved analyses',
    'export': 'Save an image, prescription or report',
    'blender': 'Connect a Lens Sim camera',
    'preferences': 'Adjust text size, shortcuts and performance',
    'help': 'Find instructions or look up a message',
    'activity': 'Review calculations and errors',
}

FORMATS = [('Full frame', 36.0, 24.0), ('Super 35', 24.89, 18.66), ('APS-C', 23.6, 15.6), ('Micro Four Thirds', 17.3, 13.0),
           ('Open gate 4:3', 28.25, 18.17), ('Large format', 36.7, 25.54), ('65 mm', 54.12, 25.58), ('Medium format', 43.8, 32.9)]


def divider():
    line = QFrame()
    line.setObjectName('strip_divider')
    line.setFrameShape(QFrame.VLine)
    line.setFixedWidth(1)
    return line


class WorkspaceTabs(QWidget):
    """Workspace tabs: click switches, double-click renames, drag reorders, right-click for more."""
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(scaled(8), 0, 0, 0)
        self.row.setSpacing(0)
        self.buttons = []
        self.add_button = QToolButton()
        self.add_button.setText('+')
        self.add_button.setToolTip('Add a workspace')
        self.add_button.setAccessibleName('Add a workspace')
        self.add_button.setPopupMode(QToolButton.InstantPopup)
        self.add_button.setObjectName('workspace_add')
        self.add_menu = QMenu(self.add_button)
        self.add_menu.aboutToShow.connect(self.fill_add_menu)
        self.add_button.setMenu(self.add_menu)
        self.editor = None
        self.drag = None

    @property
    def manager(self):
        return self.window.workspaces

    def rebuild(self):
        for button in self.buttons:
            self.row.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.row.removeWidget(self.add_button)
        self.buttons = []
        for index, name in enumerate(self.manager.names()):
            button = QToolButton()
            button.setObjectName('workspace_tab')
            button.setText(name)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setChecked(index == self.manager.index)
            shortcut = f' (Ctrl+{index + 1})' if index < 9 else ''
            task = WORKSPACE_TASKS.get(self.manager.workspace(name).template, 'Custom workspace')
            button.setToolTip(f'{name} workspace{shortcut}\n{task}')
            button.setAccessibleName(f'{name} workspace')
            button.setContextMenuPolicy(Qt.CustomContextMenu)
            button.customContextMenuRequested.connect(lambda point, n=name, b=button: self.context_menu(n, b.mapToGlobal(point)))
            button.clicked.connect(lambda checked=False, n=name: self.window.switch_workspace(n))
            button.installEventFilter(self)
            self.row.addWidget(button)
            self.buttons.append(button)
        self.row.addWidget(self.add_button)
        self.row.invalidate()

    def fill_add_menu(self):
        menu = self.add_menu
        menu.clear()
        menu.addAction('Duplicate current', lambda: self.manager.add('duplicate'))
        menu.addAction('Empty', lambda: self.manager.add('empty'))
        menu.addSection('From a default workspace')
        from .areas.workspaces import DEFAULT_NAMES
        for name in DEFAULT_NAMES:
            menu.addAction(name, lambda n=name: self.manager.add(n))

    def context_menu(self, name, position):
        menu = QMenu(self)
        menu.addAction('Rename', lambda: self.begin_rename(name))
        menu.addAction('Duplicate', lambda: (self.window.switch_workspace(name), self.manager.add('duplicate')))
        reset = menu.addAction('Reset to default', lambda: self.manager.reset(name))
        reset.setEnabled(self.manager.workspace(name).template is not None)
        menu.addSeparator()
        delete = menu.addAction('Delete', lambda: self.confirm_delete(name))
        delete.setEnabled(len(self.manager.workspaces) > 1)
        menu.exec(position)

    def confirm_delete(self, name):
        answer = QMessageBox.question(self.window, 'Delete workspace', f'Delete the {name} workspace? Its layout cannot be restored afterwards.',
                                      QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if answer == QMessageBox.Yes:
            self.manager.delete(name)

    def begin_rename(self, name):
        index = self.manager.names().index(name)
        button = self.buttons[index]
        editor = self.editor = QLineEdit(name, self)
        editor.installEventFilter(self)
        editor.setGeometry(button.geometry())
        editor.selectAll()
        editor.show()
        editor.setFocus()

        def finish():
            if self.editor is not editor:
                return
            self.editor = None
            text = editor.text()
            editor.deleteLater()
            try:
                if text.strip() and text != name:
                    self.manager.rename(name, text)
            except ValueError as error:
                self.window.statusBar().showMessage(str(error), 6000)
        editor.editingFinished.connect(finish)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.editor and kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.editor = None
            obj.hide()
            obj.deleteLater()
            self.buttons[self.manager.index].setFocus()
            return True
        if obj in self.buttons:
            if kind == QEvent.MouseButtonDblClick:
                self.begin_rename(obj.text())
                return True
            if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
                self.drag = (obj, event.globalPosition().toPoint(), False)
            elif kind == QEvent.MouseMove and self.drag and self.drag[0] is obj:
                source, start, moving = self.drag
                if not moving and (event.globalPosition().toPoint() - start).manhattanLength() > QApplication.startDragDistance():
                    self.drag = (source, start, True)
                    obj.setCursor(Qt.ClosedHandCursor)
                return self.drag[2]
            elif kind == QEvent.MouseButtonRelease and self.drag and self.drag[0] is obj:
                source, start, moving = self.drag
                self.drag = None
                if moving:
                    obj.unsetCursor()
                    x = self.mapFromGlobal(event.globalPosition().toPoint()).x()
                    position = sum(1 for b in self.buttons if b is not obj and b.geometry().center().x() < x)
                    self.manager.move(obj.text(), position)
                    obj.setDown(False)
                    return True
        return super().eventFilter(obj, event)

    def sync(self):
        if len(self.buttons) != len(self.manager.workspaces) or [b.text() for b in self.buttons] != self.manager.names():
            self.rebuild()
        for index, button in enumerate(self.buttons):
            button.setChecked(index == self.manager.index)
        top = self.window.__dict__.get('top_bar')
        if top is not None:
            top.fit()


class TopBar(QWidget):
    def __init__(self, window):
        super().__init__()
        self.setObjectName('top_bar')
        self.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(scaled(4), 0, scaled(8), 0)
        row.setSpacing(0)
        self.menu_bar = QMenuBar()
        self.menu_bar.setNativeMenuBar(False)
        row.addWidget(self.menu_bar)
        row.addWidget(divider())
        self.tabs = WorkspaceTabs(window)
        row.addWidget(self.tabs)
        # On a narrow window the tabs give way to one menu of workspaces, so the menus stay whole.
        self.compact = QToolButton()
        self.compact.setObjectName('workspace_tab')
        self.compact.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.compact.setPopupMode(QToolButton.InstantPopup)
        self.compact.setToolTip('Workspaces (Ctrl+1 to Ctrl+9)')
        self.compact_menu = QMenu(self.compact)
        self.compact_menu.aboutToShow.connect(self.fill_compact)
        self.compact.setMenu(self.compact_menu)
        self.compact.hide()
        row.addWidget(self.compact)
        from .kit import ElidedLabel
        self.hint = ElidedLabel()
        self.hint.setObjectName('workspace_hint')
        row.addWidget(self.hint, 1)
        self.start = QToolButton()
        self.start.setText('Start here')
        self.start.setObjectName('start_menu')
        self.start.setPopupMode(QToolButton.InstantPopup)
        self.start.setToolTip('Open an example, follow a lesson or find a window')
        self.start_menu = QMenu(self.start)
        self.start_menu.aboutToShow.connect(self.fill_start)
        self.start.setMenu(self.start_menu)
        row.addWidget(self.start)
        self.window = window
        self.setFixedHeight(size('top.bar.height'))

    def fill_start(self):
        w = self.window
        menu = self.start_menu
        menu.clear()
        menu.addAction(w.commands['new_example'])
        menu.addAction(w.commands['learning_path'])
        menu.addAction('Workspace and window guide', self.show_workspace_guide)
        menu.addSection('Current design')
        menu.addAction('Set subject distance and focus', lambda: w.reveal_properties('lens'))
        menu.addAction('Set output size and preview scale', lambda: w.reveal_properties('render'))
        menu.addAction('Save editable project (.lens)', w.commands['save'].trigger)
        menu.addSection('Windows')
        for key, task in WINDOW_TASKS.items():
            menu.addAction(f'{key.title()}   ·   {task}', lambda k=key: w.open_global(k))

    def show_workspace_guide(self):
        from .help import show_help
        show_help(self.window, 'workspace_basics')

    def fill_compact(self):
        menu = self.compact_menu
        menu.clear()
        manager = self.window.workspaces
        for index, name in enumerate(manager.names()):
            name_text = name.replace('&', '&&')
            task = WORKSPACE_TASKS.get(manager.workspace(name).template, '')
            action = menu.addAction(name_text + ('   ·   ' + task if task else ''), lambda n=name: self.window.switch_workspace(n))
            action.setCheckable(True)
            action.setChecked(index == manager.index)
        menu.addSeparator()
        self.tabs.fill_add_menu()
        for action in self.tabs.add_menu.actions():
            menu.addAction(action)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        manager = getattr(self.window, 'workspaces', None)
        if manager is None or not manager.workspaces:
            return
        needed = self.menu_bar.sizeHint().width() + self.tabs.sizeHint().width() + self.start.sizeHint().width() + scaled(24)
        narrow = needed > self.width()
        self.tabs.setVisible(not narrow)
        self.compact.setVisible(narrow)
        self.compact.setText(self.compact.fontMetrics().elidedText(manager.current or '', Qt.ElideRight, scaled(145)))
        self.compact.setAccessibleName('Workspaces · ' + manager.current)
        task = WORKSPACE_TASKS.get(manager.workspace().template, '')
        self.hint.setText(task if self.width() - needed >= self.hint.fontMetrics().horizontalAdvance(task) + scaled(20) else '')


def readout(caption, widget):
    """A lens strip value with its caption above it."""
    box = QWidget()
    column = QVBoxLayout(box)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(0)
    label = QLabel(caption)
    label.setObjectName('readout_caption')
    # Caption and value keep their natural heights, centered as a pair, so every readout shares two lines.
    label.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    widget.setSizePolicy(widget.sizePolicy().horizontalPolicy(), QSizePolicy.Fixed)
    column.addStretch(1)
    column.addWidget(label)
    column.addWidget(widget)
    column.addStretch(1)
    return box


class MetricChip(QFrame):
    def __init__(self, strip, key, title):
        super().__init__()
        self.strip = strip
        self.key = key
        self.title = title
        self.setObjectName('metric')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.caption = QLabel(title)
        self.caption.setObjectName('readout_caption')
        self.caption.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self.value = QToolButton()
        self.value.setObjectName('metric_value')
        self.value.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.value.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.value.setAccessibleName(title)
        self.value.clicked.connect(lambda: self.strip.open_metric(self.key))
        column.addStretch(1)
        column.addWidget(self.caption)
        column.addWidget(self.value)
        column.addStretch(1)

    def text(self):
        return f'{self.title} {self.value.text()}'

    def set_value(self, text, state='', tooltip=''):
        self.value.setText(text)
        self.setProperty('state', state)
        for widget in (self, self.value):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self.setToolTip(tooltip)
        self.value.setToolTip(tooltip)

    def mousePressEvent(self, event):
        # The caption opens the analysis too.
        if event.button() == Qt.LeftButton:
            self.strip.open_metric(self.key)
        super().mousePressEvent(event)


# Key metrics: key -> (label, analysis type)
METRICS = {
    'spot_center': ('Spot center', 'spots'),
    'spot_corner': ('Spot corner', 'spots'),
    'distortion': ('Distortion', 'distortion'),
    'lateral_color': ('Lateral color', 'lateral_color'),
    'transmission': ('Corner transmission', 'transmission'),
}
DEFAULT_METRICS = ('spot_center', 'spot_corner', 'distortion')


class DocumentButton(QToolButton):
    """Shorten the middle of a long lens name, keeping its suffix and unsaved marker."""
    def paintEvent(self, event):
        from PySide6.QtWidgets import QStyle, QStyleOptionToolButton, QStylePainter
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        room = max(0, self.width() - scaled(30))
        option.text = self.fontMetrics().elidedText(self.text(), Qt.ElideMiddle, room).replace('&', '&&')
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.CC_ToolButton, option)
        painter.end()


class LensStrip(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        w = window
        self.setObjectName('lens_strip')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(size('lens.strip.height'))
        row = self.row = QHBoxLayout(self)
        row.setContentsMargins(scaled(6), 0, scaled(8), 0)
        row.setSpacing(scaled(6))
        c = w.commands
        self.secondary = []  # give way on a narrow strip, in this order; each is also in a menu or on a key
        for key in ('undo', 'redo'):
            button = tool(c[key])
            row.addWidget(button)
            self.secondary.append(button)
        self.history_divider = divider()
        row.addWidget(self.history_divider)
        self.document = DocumentButton()
        self.document.setObjectName('document_switcher')
        self.document.setPopupMode(QToolButton.InstantPopup)
        self.document.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.document.setToolTip('Open documents (Ctrl+Tab cycles)')
        self.document.setAccessibleName('Open documents')
        self.document_menu = QMenu(self.document)
        self.document_menu.aboutToShow.connect(self.fill_documents)
        self.document.setMenu(self.document_menu)
        row.addWidget(self.document)
        self.picker = QLineEdit()
        self.picker.setObjectName('search')
        self.picker.setPlaceholderText('Find a lens')
        self.picker.setToolTip('Search the Library by name, focal length, f-number or era. Enter opens the lens in a new document.')
        self.picker.setAccessibleName('Find a lens in the library')
        self.picker.setClearButtonEnabled(True)
        self.picker.setMaximumWidth(scaled(200))
        self.picker.setMinimumWidth(scaled(120))
        self.picker_model = QStringListModel()
        self.completer = QCompleter(self.picker_model, self.picker)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchContains)
        self.picker.setCompleter(self.completer)
        # Enter can fire both signals. Resolve once after the completer
        # has put its chosen caption into the field.
        self.open_timer = QTimer(self)
        self.open_timer.setSingleShot(True)
        self.open_timer.timeout.connect(self.submit_picker)
        self.completer.activated.connect(lambda _: self.open_timer.start(0))
        self.picker.returnPressed.connect(lambda: self.open_timer.start(0))
        self.picker.installEventFilter(self)
        self.picker_entries = {}
        self.pending_query = None
        from ..jobs import Jobs
        self.picker_jobs = Jobs(self.entries_ready, self.entries_failed)
        w.aux_jobs.append(self.picker_jobs)
        row.addWidget(self.picker)
        row.addWidget(divider())
        # Lens summary.
        self.focal = QToolButton()
        self.focal.setObjectName('summary_value')
        self.focal.setToolTip('Focal length: paraxial effective focal length at the reference wavelength and current zoom. Click to open the Optimizer.')
        self.focal.setAccessibleName('Focal length')
        self.focal.clicked.connect(self.focal_goal)
        row.addWidget(readout('Focal length', self.focal))
        self.f_number = numeric(.1, 256, '', 3, step=.1)
        self.f_number.setPrefix('f/')
        self.f_number.setMinimumWidth(scaled(74))
        self.f_number.setMaximumWidth(scaled(90))
        self.f_number.setToolTip('f-number: focal length divided by the entrance pupil diameter (paraxial). Editing resizes the aperture stop.')
        self.f_number.setAccessibleName('f-number')
        self.f_number.valueChanged.connect(self.set_f_number)
        self.f_number.setProperty('keep_alignment', True)
        self.f_number.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        row.addWidget(readout('f-number', self.f_number))
        self.focus = numeric(.001, 1e12, ' mm', 6, adaptive=True)
        self.focus.setMinimumWidth(scaled(96))
        self.focus.setMaximumWidth(scaled(120))
        self.focus.setToolTip('Focus distance: subject distance from the first surface. Editing refocuses by moving the sensor.')
        self.focus.setAccessibleName('Focus distance')
        self.focus.valueChanged.connect(self.set_focus)
        self.focus.setProperty('keep_alignment', True)
        self.focus.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        row.addWidget(readout('Focus', self.focus))
        self.format = QToolButton()
        self.format.setObjectName('format_value')
        self.format.setPopupMode(QToolButton.InstantPopup)
        self.format.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.format.setToolTip('Format: sensor width and height')
        self.format.setAccessibleName('Format')
        menu = QMenu(self.format)
        for name, width, height in FORMATS:
            menu.addAction(f'{name}  ·  {width:g} × {height:g} mm', lambda w_=width, h_=height: self.set_format(w_, h_))
        menu.addSeparator()
        menu.addAction('Custom…', lambda: self.window.reveal_properties('lens'))
        self.format.setMenu(menu)
        row.addWidget(readout('Format', self.format))
        self.squeeze = QToolButton()
        self.squeeze.setObjectName('static_value')
        self.squeeze.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.squeeze.setFocusPolicy(Qt.NoFocus)
        self.squeeze.setToolTip('Squeeze: anamorphic ratio of vertical to horizontal focal length')
        row.addWidget(readout('Squeeze', self.squeeze))
        self.metrics_divider = divider()
        row.addWidget(self.metrics_divider)
        self.chips = {}
        self.metric_row = QHBoxLayout()
        self.metric_row.setSpacing(scaled(6))
        row.addLayout(self.metric_row)
        self.set_metrics(self.saved_metrics())
        row.addStretch(1)
        search = tool(c['search'])
        row.addWidget(search)
        self.search_button = search
        self.search_divider = divider()
        row.addWidget(self.search_divider)
        self.global_buttons = {}
        for key, glyph, title in (('library', 'library', 'Library (Ctrl+L)'), ('history', 'history', 'History'),
                                  ('export', 'export', 'Export (Ctrl+E)'), ('blender', 'blender', 'Blender'),
                                  ('preferences', 'settings', 'Preferences (Ctrl+,)'), ('help', 'help', 'Help (F1)')):
            button = QToolButton()
            button.setIcon(icon(glyph))
            button.setIconSize(QSize(scaled(16), scaled(16)))
            button.setText(title.split(' (')[0])
            button.setObjectName('window_shortcut')
            button.setToolTip(title + '\n' + WINDOW_TASKS[key])
            button.setAccessibleName(title.split(' (')[0])
            button.setAutoRaise(True)
            button.clicked.connect(lambda checked=False, k=key: self.window.open_global(k))
            row.addWidget(button)
            self.global_buttons[key] = button
        self.summary_key = None
        self.summary = {}

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit_signature(self):
        """The widths the arrangement depends on; visibility does not change them."""
        widgets = [getattr(self, name, None) for name in ('document', 'focal', 'f_number', 'focus', 'format', 'squeeze')]
        return (self.width(), *(widget.sizeHint().width() for widget in widgets if widget is not None),
                *(chip.sizeHint().width() for chip in self.chips.values()))

    def event(self, event):
        # A readout that changes width (a new value, a renamed document) re-arranges the strip once.
        result = super().event(event)
        if event.type() == QEvent.LayoutRequest and hasattr(self, 'squeeze'):
            self.refit()
        return result

    def refit(self):
        try:
            if self.fit_signature() != getattr(self, '_fit_signature', None):
                self.fit()
        except RuntimeError:
            pass

    def fit(self):
        """On a narrow window the key metrics give way from the right, then the lens picker narrows."""
        chips = list(self.chips.values())
        self.history_divider.show()
        self.metrics_divider.setVisible(bool(chips))
        if hasattr(self, 'search_divider'):
            self.search_divider.show()
        for chip in chips:
            chip.show()
        self.picker.show()
        if hasattr(self, 'squeeze'):
            self.squeeze.parentWidget().show()
        for button in [*getattr(self, 'global_buttons', {}).values(), *getattr(self, 'secondary', []),
                       *([self.search_button] if hasattr(self, 'search_button') else [])]:
            button.show()
        self.picker.setMaximumWidth(scaled(200))
        # Let Qt elide long names before they push the picker and shortcuts away.
        self.document.setMaximumWidth(scaled(240))
        self.document.setMinimumWidth(min(self.document.sizeHint().width(), scaled(160)))
        def needed():
            # Nested rows cache their width; measure after hiding, not before.
            self.metric_row.invalidate()
            self.row.invalidate()
            return self.row.sizeHint().width()
        # Use the strip's second line for names. At narrow widths keep the
        # shortcuts in the same order and retain their labels in Start here.
        from .theme import mark_icon_only
        shortcuts = getattr(self, 'global_buttons', {})
        for button in shortcuts.values():
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            mark_icon_only(button)
        if needed() > self.width():
            for button in shortcuts.values():
                button.setToolButtonStyle(Qt.ToolButtonIconOnly)
                mark_icon_only(button)
        for chip in reversed(chips):
            if needed() <= self.width():
                break
            chip.hide()
        self.metrics_divider.setVisible(any(not chip.isHidden() for chip in chips))
        if needed() > self.width():
            self.picker.setMaximumWidth(scaled(120))
        if needed() > self.width():
            self.document.setMaximumWidth(scaled(160))
        if needed() > self.width() and 'blender' in shortcuts:
            shortcuts['blender'].hide()
        if needed() > self.width():
            # The Library window also finds lenses.
            self.picker.hide()
        # Then buttons that also live in menus or on keys: Undo and Redo (Edit, Ctrl+Z/Ctrl+Y),
        # command search (Ctrl+K) and the global windows (Window and Help menus). The lens summary stays.
        buttons = getattr(self, 'global_buttons', {})
        order = [buttons.get(key) for key in ('history', 'export')]
        order += [*getattr(self, 'secondary', []), getattr(self, 'search_button', None)]
        order += [buttons.get(key) for key in ('library', 'preferences', 'help')]
        for button in order:
            if button is None or needed() <= self.width():
                break
            button.hide()
            self.history_divider.setVisible(any(not b.isHidden() for b in self.secondary))
            if hasattr(self, 'search_divider'):
                self.search_divider.setVisible(not self.search_button.isHidden() and any(not b.isHidden() for b in buttons.values()))
        # Last, at very large interface scales: a squeeze of 1x says nothing, and the document name elides.
        if needed() > self.width() and self.squeeze.text() == '1×':
            self.squeeze.parentWidget().hide()
        if needed() > self.width():
            self.document.setMinimumWidth(min(self.document.sizeHint().width(), scaled(90)))
            self.document.setMaximumWidth(scaled(90))
        if hasattr(self, 'squeeze'):
            self._fit_signature = self.fit_signature()

    # Documents -------------------------------------------------------------------
    def fill_documents(self):
        w = self.window
        menu = self.document_menu
        menu.clear()
        documents = getattr(w, 'documents', None)
        if documents is not None:
            for index, session in enumerate(documents.sessions):
                text = session.project.name + (' •' if session.dirty else '')
                action = menu.addAction(text, lambda i=index: documents.activate(i))
                action.setCheckable(True)
                action.setChecked(session is w.session)
                action.setToolTip(str(session.path or 'Unsaved document'))
        menu.addSeparator()
        for key in ('new_tab', 'open', 'close_tab'):
            menu.addAction(w.commands[key])

    def sync_document(self):
        w = self.window
        self.document.setText(w.p.name + (' •' if w.dirty else ''))
        self.document.setAccessibleName('Open documents · ' + self.document.text())
        self.document.setToolTip(f"{w.p.name}\n{w.path or 'Unsaved document'}\nOpen documents (Ctrl+Tab cycles)")

    # Lens picker -------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if obj is self.picker:
            if event.type() == QEvent.FocusIn and event.reason() != Qt.PopupFocusReason:
                self.load_entries()
            elif event.type() == QEvent.FocusOut and event.reason() != Qt.PopupFocusReason:
                self.pending_query = None
            elif event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
                self.pending_query = None
                self.open_timer.stop()
        return super().eventFilter(obj, event)

    def load_entries(self):
        # The catalog can be locked by a simultaneous import.
        self.picker_jobs.submit(0, 'index', self.read_entries)

    @staticmethod
    def read_entries(cancel):
        from ..library import Library
        captions = {}
        for entry in Library().entries():
            if cancel.is_set():
                raise InterruptedError()
            if entry.get('kind') == 'shape':
                continue
            summary = entry.get('optical_summary') or {}
            parts = [entry['name']]
            efl = summary.get('efl_xy_mm')
            if efl and isinstance(efl[0], (int, float)):
                parts.append(f'{efl[0]:.3g} mm')
            fno = summary.get('f_number_xy')
            if fno and isinstance(fno[0], (int, float)):
                parts.append(f'f/{fno[0]:.2g}')
            parts += entry.get('tags', [])[:2]
            caption = ' · '.join(parts)
            if caption in captions:
                caption += ' · ' + entry['id']
            captions[caption] = entry['id']
        return captions

    def entries_failed(self, revision, kind, error):
        self.pending_query = None
        self.picker_entries = {}
        self.picker_model.setStringList([])
        self.window.statusBar().showMessage('Could not search the library. ' + str(error), 8000)

    def entries_ready(self, revision, kind, captions):
        query, self.pending_query = self.pending_query, None
        self.picker_entries = captions
        self.picker_model.setStringList(sorted(captions))
        text = self.picker.text().strip()
        if query == text:
            self.open_lens(text)
        elif text and self.picker.hasFocus() and captions:
            self.completer.setCompletionPrefix(text)
            self.completer.complete()

    def submit_picker(self):
        text = self.picker.text().strip()
        if 'index' in self.picker_jobs.active:
            self.pending_query = text
            self.window.statusBar().showMessage('Searching the library…', 2000)
        else:
            self.open_lens(text)

    def open_lens(self, text):
        identity = self.picker_entries.get(text)
        if identity is None and text:
            matches = [caption for caption in self.picker_entries if text.casefold() in caption.casefold()]
            if len(matches) == 1:
                identity = self.picker_entries[matches[0]]
            elif matches:
                self.completer.setCompletionPrefix(text)
                self.completer.complete()
                return
        if identity is None:
            self.window.open_global('library')
            library = getattr(self.window, 'library_window', None)
            if library is not None:
                if library.tabs.currentWidget() is library.glass_holder:
                    library.show_page('preset')
                library.search.setText(text)
                library.search.setFocus()
                library.search.selectAll()
            return
        self.window.open_library_entry(identity)
        self.picker.clear()

    # Summary -------------------------------------------------------------------------
    def compute_summary(self):
        """Paraxial focal length and f-number, cached per optical state."""
        w = self.window
        key = (w.session.identity, w.session.optical_fingerprint)
        if key == self.summary_key:
            return self.summary
        summary = {}
        try:
            from ..optics import PreparedOptics, focal_lengths, pupil_info
            prepared = PreparedOptics(w.p, device=False)
            try:
                summary['efl'] = list(focal_lengths(w.p, prepared))
                info = pupil_info(w.p, prepared)
                summary['f_number'] = (info.get('f_number_xy') or [None])[0]
                summary['stop'] = info.get('explicit_stop', False)
                summary['pupil_note'] = info.get('note', 'The entrance pupil or finite paraxial f-number could not be resolved.')
            finally:
                prepared.close()
        except Exception as error:
            summary['error'] = str(error)
        self.summary_key, self.summary = key, summary
        return summary

    def sync(self):
        w = self.window
        if getattr(w, 'interacting', False):
            return
        self.sync_document()
        summary = self.compute_summary()
        efl = summary.get('efl')
        if efl and all(isinstance(v, float) and math.isfinite(v) for v in efl[:1]):
            self.focal.setText(f'{efl[0]:.4g} mm')
            if len(efl) > 1 and math.isfinite(efl[1]) and abs(efl[0]) > 1e-12 and abs(efl[1] / efl[0] - 1) > 1e-6:
                self.squeeze.setText(f'{efl[1] / efl[0]:.3g}×')
                self.squeeze.setToolTip(f'Squeeze: anamorphic ratio of vertical to horizontal focal length ({efl[1]:.4g} / {efl[0]:.4g} mm)')
            else:
                self.squeeze.setText('1×')
        else:
            self.focal.setText('Focal length unavailable')
            self.focal.setToolTip(summary.get('error', 'The focal length could not be calculated for this design.'))
            self.squeeze.setText('')
        fno = summary.get('f_number')
        self.f_number.blockSignals(True)
        if isinstance(fno, float) and math.isfinite(fno):
            self.f_number.setEnabled(True)
            self.f_number.setSpecialValueText('')
            self.f_number.setValue(fno)
        else:
            self.f_number.setEnabled(False)
            self.f_number.setSpecialValueText('Unavailable' if summary.get('stop') else 'No stop')
            self.f_number.setValue(self.f_number.minimum())
        self.f_number.setToolTip(('f-number: focal length divided by the entrance pupil diameter (paraxial). Editing resizes the aperture stop.'
                                  if self.f_number.isEnabled() else summary.get('pupil_note', 'The entrance pupil could not be resolved.'))
                                 if summary.get('stop') else 'Add an aperture stop to set the f-number (Lens > Use selected surface as stop).')
        self.f_number.blockSignals(False)
        self.focus.blockSignals(True)
        self.focus.setValue(w.p.preview['distance'])
        self.focus.blockSignals(False)
        self.format.setText(f'{w.p.sensor_width:g} × {w.p.sensor_height:g} mm')
        self.sync_metrics()

    def set_f_number(self, value):
        w = self.window
        if w.loading:
            return
        from ..optics import set_f_number
        current = self.summary.get('f_number')
        if isinstance(current, float) and abs(current - value) <= 1e-12 * max(1., abs(current)):
            return
        w.guard(lambda: w.commit(set_f_number(w.p, value)))

    def set_focus(self, value):
        w = self.window
        if w.loading:
            return
        from ..optics import autofocus

        def apply():
            p = w.p.clone()
            p.preview['distance'] = value
            w.commit(autofocus(p, value))
        w.guard(apply)

    def set_format(self, width, height):
        w = self.window

        def apply():
            p = w.p.clone()
            p.sensor_width, p.sensor_height = width, height
            w.commit(p)
        w.guard(apply)

    def focal_goal(self):
        self.window.reveal_editor('optimizer')

    # Key metrics -----------------------------------------------------------------------
    @staticmethod
    def saved_metrics():
        from ..runtime import app_settings
        value = app_settings('Readability').value('key_metrics', ','.join(DEFAULT_METRICS))
        keys = [k for k in str(value).split(',') if k in METRICS][:4]
        if value and not keys:
            return list(DEFAULT_METRICS)
        return keys

    def set_metrics(self, keys):
        for chip in self.chips.values():
            self.metric_row.removeWidget(chip)
            # Hidden at once: until deletion it would still paint at its old place.
            chip.hide()
            chip.deleteLater()
        self.chips = {}
        for key in keys:
            chip = MetricChip(self, key, METRICS[key][0])
            self.metric_row.addWidget(chip)
            self.chips[key] = chip
        self.sync_metrics()
        self.fit()

    def sync_metrics(self):
        w = self.window
        result = w.analysis_result
        hub = getattr(w, 'analysis_hub', None)
        state = hub.state('analysis')[0] if hub is not None else ''
        values = metric_values(w.p, result) if result else {}
        for key, chip in self.chips.items():
            label = METRICS[key][0]
            value = values.get(key)
            if value is None:
                chip.set_value('\u2026' if state == 'updating' else 'n/a', 'stale' if state == 'updating' else '',
                               f'{label}: calculating' if state == 'updating' else f'{label}: no ray analysis yet')
            else:
                chip.set_value(value[0], 'stale' if state in ('updating', 'stale') else 'failed' if state == 'failed' else '',
                               value[1] + ('. Updating for the changed design.' if state == 'updating' else '') + ' Click to open the analysis.')
        self.fit()

    def open_metric(self, key):
        self.window.reveal_analysis(METRICS[key][1])


def metric_values(p, result):
    """Display text and tooltip of each key metric from a ray analysis."""
    rows = result.get('rows') or []
    if not rows:
        return {}
    waves = sorted({r['wavelength_um'] for r in rows})
    reference = p.analysis.get('reference_wavelength')
    wave = min(waves, key=lambda v: abs(v - reference)) if reference is not None else waves[len(waves) // 2]
    at = [r for r in rows if r['wavelength_um'] == wave]
    def field(r):
        return math.hypot(math.tan(math.radians(r['field_deg'])), math.tan(math.radians(r.get('field_y_deg', 0.) or 0.)))
    center = min(at, key=field)
    corner = max(at, key=field)
    def um(value):
        return f'{value * 1000:.3g} µm' if isinstance(value, float) and math.isfinite(value) else 'n/a'
    values = {
        'spot_center': (um(center.get('rms_mm', float('nan'))), f'RMS spot radius at the center field, {wave:.4g} µm'),
        'spot_corner': (um(corner.get('rms_mm', float('nan'))), f'RMS spot radius at the corner field ({corner["field_deg"]:g}°), {wave:.4g} µm'),
    }
    distortion = corner.get('distortion_percent')
    if isinstance(distortion, float) and math.isfinite(distortion):
        values['distortion'] = (f'{distortion:+.2f}%', f'Distortion at the corner field ({corner["field_deg"]:g}°)')
    transmission = corner.get('throughput_fraction')
    if isinstance(transmission, float) and math.isfinite(transmission):
        values['transmission'] = (f'{transmission:.0%}', 'Geometric transmission at the corner field')
    key = (corner['field_deg'], corner.get('field_y_deg', 0.) or 0.)
    same = [r for r in rows if (r['field_deg'], r.get('field_y_deg', 0.) or 0.) == key]
    if len(same) > 1:
        cx, cy = corner.get('centroid_x_mm', float('nan')), corner.get('centroid_y_mm', float('nan'))
        shift = max(math.hypot(r.get('centroid_x_mm', cx) - cx, r.get('centroid_y_mm', cy) - cy) for r in same)
        if math.isfinite(shift):
            values['lateral_color'] = (f'{shift * 1000:.3g} µm', f'Largest color centroid shift from {wave:.4g} µm at the corner field ({corner["field_deg"]:g}°)')
    return values
