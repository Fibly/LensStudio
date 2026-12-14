"""Component gallery: every kit component in each state, at a chosen density, scale and contrast.

    python -m studio.ui.kit.gallery
    python -m studio.ui.kit.gallery --capture OUT   (screenshots for review at each size and mode)
"""
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton,
                               QToolButton, QComboBox, QCheckBox, QScrollArea, QFrame, QListWidget,
                               QTreeWidget, QTreeWidgetItem, QTableWidget, QTableWidgetItem, QMenu, QSizePolicy)

from . import Section, details, Badge, EmptyState, Banner, ProgressStrip, icon_button
from ..icons import icon
from ..theme import scaled, size


def heading(text):
    label = QLabel(text)
    label.setObjectName('section_heading')
    return label


def caption(text):
    label = QLabel(text)
    label.setObjectName('caption')
    return label


def column(*widgets):
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(scaled(4))
    for widget in widgets:
        layout.addWidget(widget)
    return box


def number_fields():
    """The Number field in each state, with its name above it."""
    from ..controls import numeric
    grid = QGridLayout()
    grid.setHorizontalSpacing(scaled(16))
    grid.setVerticalSpacing(scaled(4))
    states = []
    default = numeric(-1e6, 1e6, ' mm', 4)
    default.setValue(50.8)
    states.append(('Default', default))
    focus = numeric(-1e6, 1e6, ' mm', 4)
    focus.setValue(12.5)
    focus.setProperty('gallery_focus', True)
    states.append(('Focus (editing)', focus))
    disabled = numeric(-1e6, 1e6, ' mm', 4)
    disabled.setValue(4.)
    disabled.setEnabled(False)
    disabled.setToolTip('Unavailable: add an aperture stop first.')
    states.append(('Disabled', disabled))
    mixed = numeric(-1e6, 1e6, ' mm', 4)
    mixed.setValue(10.)
    mixed.set_mixed(True)
    states.append(('Mixed', mixed))
    error = numeric(0, 100, ' mm', 4)
    error.setValue(25.)
    error.lineEdit().setText('500 mm')
    error.setProperty('error', True)
    states.append(('Error', error))
    readonly = numeric(-1e6, 1e6, ' mm', 4)
    readonly.setValue(146.6)
    readonly.setReadOnly(True)
    states.append(('Read-only', readonly))
    for index, (name, field) in enumerate(states):
        grid.addWidget(caption(name), 0, index)
        grid.addWidget(field, 1, index)
    note = caption('Error: Enter a value from 0 mm to 100 mm.')
    note.setObjectName('error')
    grid.addWidget(note, 2, 4, 1, 2)
    box = QWidget()
    box.setLayout(grid)
    return box, focus


def property_section():
    from ..controls import numeric
    section = Section('Format and focus')
    width = numeric(.001, 1e7, ' mm', 4)
    width.setValue(36.)
    section.row('Format width', width)
    gap = numeric(-1e6, 1e6, ' mm', 4)
    gap.setValue(49.1525)
    section.row('Sensor gap', gap, 'Nominal spacing from the last surface to the sensor plane.')
    combo = QComboBox()
    combo.addItems(['Subject distance', 'Infinity'])
    section.row('Object', combo)
    check = QCheckBox('Update slow analyses automatically')
    check.setChecked(True)
    section.add(check)
    collapsed = Section('Design details', collapsed=True)
    return column(section, collapsed)


def segmented_controls():
    from ..controls import segmented
    from PySide6.QtGui import QAction
    actions = []
    for index, name in enumerate(('Chart', 'Depth', 'Lights', 'Flare', 'Bokeh')):
        action = QAction(name)
        action.setCheckable(True)
        action.setChecked(index == 0)
        actions.append(action)
    first = segmented(actions, 'gallery_modes')
    first._actions = actions
    quality = []
    for index, name in enumerate(('Fast', 'Final')):
        action = QAction(name)
        action.setCheckable(True)
        action.setChecked(index == 0)
        quality.append(action)
    second = segmented(quality, 'gallery_quality')
    second._actions = quality
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(first)
    layout.addWidget(second)
    layout.addStretch(1)
    return row


def buttons():
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(scaled(8))
    standard = QPushButton('Add variable')
    pressed = QPushButton('Pressed')
    pressed.setDown(True)
    primary = QPushButton('Run')
    primary.setObjectName('primary')
    disabled = QPushButton('Accept candidate')
    disabled.setEnabled(False)
    disabled.setToolTip('Run a search first; there is no candidate yet.')
    menu_button = QToolButton()
    menu_button.setText('Compare')
    menu_button.setPopupMode(QToolButton.InstantPopup)
    menu = QMenu(menu_button)
    menu.addAction('Hold current image')
    menu_button.setMenu(menu)
    link = QPushButton('Manufacturing limits  ›')
    link.setObjectName('link')
    link.setFlat(True)
    for widget in (standard, pressed, primary, disabled, menu_button,
                   icon_button('search', 'Find a command (Ctrl+K)'), icon_button('pin', 'Pin window', checkable=True), link):
        layout.addWidget(widget)
    layout.addStretch(1)
    return row


def lists_and_tables():
    from ..controls import configure_table, CellSpec
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(scaled(12))
    plain = QListWidget()
    plain.addItems(['Interface', 'Key metrics', 'Editing', 'Analysis'])
    plain.setCurrentRow(1)
    plain.setFixedSize(scaled(180), scaled(110))
    tree = QTreeWidget()
    tree.setHeaderHidden(True)
    lens = QTreeWidgetItem(['Studio singlet'])
    element = QTreeWidgetItem(['Element 1 · Glass · 5 mm'])
    element.addChildren([QTreeWidgetItem(['01  Sphere']), QTreeWidgetItem(['02  Sphere'])])
    lens.addChild(element)
    tree.addTopLevelItem(lens)
    tree.expandAll()
    tree.setCurrentItem(element.child(0))
    tree.setFixedSize(scaled(220), scaled(110))
    table = QTableWidget(3, 4)
    table.setHorizontalHeaderLabels(['Type', 'Radius · mm', 'Gap · mm', 'Medium'])
    configure_table(table, {1: CellSpec('number'), 2: CellSpec('number')})
    for r, values in enumerate([('sphere', '50', '5', 'Glass'), ('sphere', '-50', '49.15', 'Air'), ('plane', '0', '0', 'Air')]):
        for c, value in enumerate(values):
            item = QTableWidgetItem(value)
            if c in (1, 2):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(r, c, item)
    table.selectRow(0)
    table.setFixedSize(scaled(380), scaled(110))
    for widget in (plain, tree, table):
        layout.addWidget(widget)
    layout.addStretch(1)
    return row


def area_header():
    """The area header as editors show it: editor menu, controls, state badge and overflow."""
    header = QWidget()
    header.setObjectName('area_header')
    header.setAttribute(Qt.WA_StyledBackground, True)
    header.setProperty('focused', True)
    header.setFixedHeight(size('area.header.height'))
    row = QHBoxLayout(header)
    row.setContentsMargins(scaled(5), 0, scaled(5), 0)
    editor = QToolButton()
    editor.setObjectName('editor_menu')
    editor.setText('Analysis')
    editor.setIcon(icon('analysis'))
    editor.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    row.addWidget(editor)
    kind = QComboBox()
    kind.addItems(['MTF'])
    row.addWidget(kind)
    summary = QLabel('3 fields · 3 wavelengths · 2 m')
    summary.setObjectName('caption')
    row.addWidget(summary, 1)
    badge = Badge()
    badge.set_state('Stale', 'stale', 'The design changed since this result.')
    row.addWidget(badge)
    row.addWidget(QPushButton('Update'))
    more = QToolButton()
    more.setIcon(icon('more'))
    more.setAutoRaise(True)
    more.setToolTip('Area actions')
    row.addWidget(more)
    frame = QFrame()
    frame.setObjectName('area')
    frame.setAttribute(Qt.WA_StyledBackground, True)
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    outer.addWidget(header)
    body = EmptyState('No MTF yet', 'Update calculates it for the current design.', 'Update', lambda: None, 'analysis')
    body.setObjectName('area_content')
    body.setAttribute(Qt.WA_StyledBackground, True)
    body.setMinimumHeight(scaled(150))
    outer.addWidget(body)
    return frame


def states_and_messages():
    badges = QWidget()
    row = QHBoxLayout(badges)
    row.setContentsMargins(0, 0, 0, 0)
    for text, kind in (('Updating', 'updating'), ('Stale', 'stale'), ('Failed', 'failed')):
        badge = Badge()
        badge.set_state(text, kind)
        row.addWidget(badge)
    row.addWidget(caption('Current shows no badge.'))
    row.addStretch(1)
    progress = ProgressStrip()
    progress.set_progress('Final · pass 6 of 16 · 9 s left', 6, 16)
    busy = ProgressStrip()
    busy.set_progress('Tracing reflection paths')
    info = Banner('Physical models are off. Turn them on in Properties > Physics.', 'info', 'Open', lambda: None)
    stale = Banner('The design changed since these numbers were calculated.', 'stale', 'Update', lambda: None)
    error = Banner('The calculation failed: the aperture stop is outside the clear radius.', 'error')
    tip = QLabel('Sensor gap\nNominal spacing from the last surface to the sensor plane.\nValue: 49.15250000000001 mm')
    tip.setObjectName('gallery_tooltip')
    tip.setAttribute(Qt.WA_StyledBackground, True)
    tip.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)
    return column(badges, progress, busy, info, stale, error, caption('Tooltip'), tip)


def window_frame():
    """The global window frame: title row with the pin, and the page list."""
    frame = QFrame()
    frame.setObjectName('area')
    frame.setAttribute(Qt.WA_StyledBackground, True)
    frame.setFixedHeight(scaled(150))
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    header = QWidget()
    header.setObjectName('area_header')
    header.setAttribute(Qt.WA_StyledBackground, True)
    row = QHBoxLayout(header)
    row.setContentsMargins(scaled(12), scaled(4), scaled(8), scaled(4))
    title = QLabel('Preferences')
    title.setObjectName('dialog_title')
    row.addWidget(title)
    row.addStretch(1)
    row.addWidget(icon_button('pin', 'Keep this window above the main window', checkable=True))
    outer.addWidget(header)
    body = QHBoxLayout()
    pages = QListWidget()
    pages.setObjectName('page_list')
    pages.addItems(['Interface', 'Key metrics', 'Editing'])
    pages.setCurrentRow(0)
    pages.setFixedWidth(scaled(180))
    body.addWidget(pages)
    body.addWidget(details('Each global window has one instance, a pin, and closes with Escape.'), 1)
    outer.addLayout(body, 1)
    return frame


class Gallery(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Lens Studio components')
        self.setObjectName('shell_root')
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QWidget()
        bar.setObjectName('top_bar')
        bar.setAttribute(Qt.WA_StyledBackground, True)
        controls = QHBoxLayout(bar)
        controls.setContentsMargins(scaled(12), scaled(4), scaled(12), scaled(4))
        self.scale = QComboBox()
        self.scale.addItems(['80%', '100%', '125%', '160%'])
        self.scale.setCurrentText('100%')
        self.density = QComboBox()
        self.density.addItems(['Comfortable', 'Compact'])
        self.contrast = QCheckBox('High contrast')
        for label, widget in (('Interface scale', self.scale), ('Density', self.density)):
            controls.addWidget(caption(label))
            controls.addWidget(widget)
        controls.addWidget(self.contrast)
        controls.addStretch(1)
        layout.addWidget(bar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        layout.addWidget(self.scroll, 1)
        for widget in (self.scale, self.density):
            widget.currentIndexChanged.connect(self.apply)
        self.contrast.toggled.connect(self.apply)
        self.build()

    def apply(self, *_):
        from ..preferences import apply_preferences
        app = QApplication.instance()
        apply_preferences(app, int(self.scale.currentText().rstrip('%')), self.contrast.isChecked(),
                          'compact' if self.density.currentText() == 'Compact' else 'comfortable')
        self.build()

    def build(self):
        page = QWidget()
        page.setObjectName('area_view')
        page.setAttribute(Qt.WA_StyledBackground, True)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(scaled(16), scaled(12), scaled(16), scaled(16))
        layout.setSpacing(scaled(10))
        fields, self.focus_field = number_fields()
        for title, widget in (('Number field', fields), ('Property rows and sections', property_section()),
                              ('Segmented control', segmented_controls()), ('Buttons', buttons()),
                              ('Lists, trees and tables', lists_and_tables()), ('Area header and empty state', area_header()),
                              ('Result states, progress, banners and tooltip', states_and_messages()),
                              ('Global window frame', window_frame())):
            layout.addWidget(heading(title))
            layout.addWidget(widget)
        layout.addStretch(1)
        self.scroll.setWidget(page)
        self.focus_field.setFocus()
        # The error sample keeps its typed entry, as a rejected Enter does.
        for field in page.findChildren(type(self.focus_field)):
            if field.property('error'):
                field.lineEdit().setText('500 mm')


def capture(out):
    """Screenshots at each scale and density, in normal and high contrast."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    gallery = Gallery()
    gallery.resize(1280, 1600)
    gallery.show()
    app = QApplication.instance()
    for scale in ('80%', '100%', '160%'):
        for density in ('Comfortable', 'Compact'):
            for contrast in (False, True):
                gallery.scale.setCurrentText(scale)
                gallery.density.setCurrentText(density)
                gallery.contrast.setChecked(contrast)
                gallery.apply()
                app.processEvents()
                page = gallery.scroll.widget()
                gallery.resize(1280, max(900, page.sizeHint().height() + scaled(60)))
                app.processEvents()
                name = f"gallery-{scale.rstrip('%')}-{density.lower()}-{'contrast' if contrast else 'normal'}.png"
                gallery.grab().save(str(out / name))
                print(out / name)


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    from ..theme import apply_theme
    app = QApplication.instance() or QApplication(argv[:1])
    apply_theme(app)
    if '--capture' in argv:
        capture(argv[argv.index('--capture') + 1])
        return 0
    gallery = Gallery()
    gallery.resize(1280, 960)
    gallery.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
