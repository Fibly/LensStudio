"""Properties editor: settings of the lens and the selection in tabs.

Tabs: Lens, Element, Surface, Render, Flare, Analysis, Optimize and Physics.
Element and Surface apply to the selection and are hidden when nothing of
that kind is selected. The editor is a singleton; each Properties area keeps
its own current tab.
"""
from PySide6.QtCore import Qt, QSize, Signal, QObject, QEvent
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QToolButton, QStackedWidget, QScrollArea,
    QLineEdit, QPlainTextEdit, QComboBox, QButtonGroup, QSizePolicy, QFrame)
from .icons import icon
from .kit import Section, details
from .theme import scaled

TABS = [('lens', 'Lens', 'lens'), ('element', 'Element', 'element'), ('surface', 'Surface', 'surface'),
        ('render', 'Render', 'render'), ('flare', 'Flare', 'flare'), ('analysis', 'Analysis', 'analysis'),
        ('optimize', 'Optimize', 'optimizer'), ('physics', 'Physics', 'physics')]
KEYS = [key for key, _, _ in TABS]


class PageScroll(QScrollArea):
    """A Properties page: its label column narrows with the area."""
    def resizeEvent(self, event):
        super().resizeEvent(event)
        from .kit import fit_label_column
        if self.widget() is not None:
            fit_label_column(self.widget(), self.viewport().width())


def page_scroll(widget):
    scroll = PageScroll()
    scroll.setWidgetResizable(True)
    # Button rows wrap to fit the area; a page wider than a very narrow area scrolls rather than clipping.
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidget(widget)
    return scroll


class Properties(QWidget):
    """The tab column and pages."""
    tabChanged = Signal(str)

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setObjectName('properties')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        column = QWidget()
        column.setObjectName('properties_tabs')
        column.setAttribute(Qt.WA_StyledBackground, True)
        tabs = QVBoxLayout(column)
        tabs.setContentsMargins(scaled(4), scaled(6), scaled(4), scaled(6))
        tabs.setSpacing(scaled(2))
        self.buttons = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for key, title, glyph in TABS:
            button = QToolButton()
            button.setObjectName('properties_tab')
            button.setIcon(icon(glyph))
            button.setIconSize(QSize(scaled(18), scaled(18)))
            button.setText(title)
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            button.setFocusPolicy(Qt.StrongFocus)
            button.setCheckable(True)
            button.setToolTip(title)
            button.setAccessibleName(title + ' properties')
            button.clicked.connect(lambda checked=False, k=key: self.show_tab(k))
            self.group.addButton(button)
            tabs.addWidget(button, 0, Qt.AlignHCenter)
            self.buttons[key] = button
        tabs.addStretch(1)
        # A compact area replaces the column with one native selector.
        self.rail = QScrollArea()
        self.rail.setWidget(column)
        self.rail.setWidgetResizable(True)
        self.rail.setFrameShape(QFrame.NoFrame)
        self.rail.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rail.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.rail.viewport().setObjectName('properties_tabs')
        self.rail.viewport().setAttribute(Qt.WA_StyledBackground, True)
        self.rail.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.tab_column = tabs
        row.addWidget(self.rail)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        from .kit import ElidedLabel
        heading = QHBoxLayout()
        heading.setSpacing(scaled(8))
        heading.setContentsMargins(scaled(10), scaled(5), scaled(10), scaled(5))
        self.selector = QComboBox()
        self.selector.setAccessibleName('Properties category')
        self.selector.activated.connect(lambda i: self.show_tab(self.selector.itemData(i)))
        heading.addWidget(self.selector)
        self.title = ElidedLabel(elide=Qt.ElideLeft)
        self.title.setObjectName('breadcrumb')
        heading.addWidget(self.title, 1)
        right.addLayout(heading)
        self.stack = QStackedWidget()
        # Fields narrow with the area, whichever way a page is shown.
        self.stack.currentChanged.connect(self.narrow_current)
        right.addWidget(self.stack, 1)
        row.addLayout(right, 1)
        self.pages = {}
        self.layouts = {}
        for key, title, _ in TABS:
            content = QWidget()
            content.setObjectName('properties_page')
            layout = QVBoxLayout(content)
            layout.setContentsMargins(scaled(8), scaled(2), scaled(8), scaled(10))
            layout.setSpacing(scaled(3))
            scroll = page_scroll(content)
            self.stack.addWidget(scroll)
            self.pages[key] = content
            self.layouts[key] = layout
        self.current = 'element'
        self.applicable = set()
        self.editors = {}  # tab -> inline editor
        self.set_applicable(KEYS)
        self.fit_rail()

    def fit_rail(self):
        """Tab buttons and the rail at the current interface scale."""
        width = max(scaled(60), max(b.fontMetrics().horizontalAdvance(b.text()) for b in self.buttons.values()) + scaled(10))
        height = max(scaled(44), scaled(26) + self.buttons['lens'].fontMetrics().height())
        for button in self.buttons.values():
            button.setFixedSize(width, height)
            button.setIconSize(QSize(scaled(18), scaled(18)))
        self.tab_column.setContentsMargins(scaled(4), scaled(6), scaled(4), scaled(6))
        self.tab_column.setSpacing(scaled(2))
        self.rail.setFixedWidth(width + scaled(8) + 1)
        self.fit_navigation()

    def fit_navigation(self):
        roomy = (self.width() >= self.rail.width() + scaled(245)
                 and self.height() >= scaled(12) + len(TABS) * (self.buttons['lens'].height() + scaled(2)))
        if roomy == self.selector.isHidden():
            return
        transfer = self.selector.hasFocus() or any(b.hasFocus() for b in self.buttons.values())
        self.selector.setVisible(not roomy)
        self.rail.setVisible(roomy)
        if transfer:
            (self.buttons[self.current] if roomy else self.selector).setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_navigation()

    def changeEvent(self, event):
        super().changeEvent(event)
        # A new interface scale restyles the application; the rail follows it.
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.StyleChange and hasattr(self, 'selector'):
            self.fit_rail()

    def show_tab(self, key):
        if key not in self.pages:
            return
        if key not in self.applicable:
            key = 'lens'
        self.current = key
        # Fields narrow with the area; the page does not scroll sideways at ordinary widths.
        from .kit import allow_narrow
        allow_narrow(self.pages[key])
        self.stack.setCurrentWidget(self.pages[key].parentWidget().parentWidget())
        self.buttons[key].setChecked(True)
        self.selector.setCurrentIndex(self.selector.findData(key))
        self.rail.ensureWidgetVisible(self.buttons[key], 0, 0)
        self.title.setText(self.breadcrumb(key))
        self.tabChanged.emit(key)

    def narrow_current(self, index=None):
        from .kit import allow_narrow
        page = self.stack.currentWidget()
        if page is not None:
            allow_narrow(page)

    def breadcrumb(self, key):
        """Where the shown settings belong: the lens, then the tab and the selection."""
        return self.window.p.name + '  \u203a  ' + self.subtitle(key)

    def subtitle(self, key):
        w = self.window
        if key == 'surface':
            from ..app import surface_list
            return 'Sensor' if getattr(w, 'sensor_selected', False) else surface_list(w.lens_view.selection)
        if key == 'element':
            element = current_element(w)
            if element:
                return f'Element {element[2]}'
        return dict((k, t) for k, t, _ in TABS)[key]

    def set_applicable(self, keys):
        if self.applicable != set(keys):
            self.selector.clear()
            for key, title, glyph in TABS:
                if key in keys:
                    self.selector.addItem(icon(glyph), title, key)
            self.selector.setCurrentIndex(self.selector.findData(self.current))
        self.applicable = set(keys)
        for key, button in self.buttons.items():
            button.setVisible(key in self.applicable)
        if self.current not in self.applicable:
            self.show_tab('lens')
        else:
            self.title.setText(self.breadcrumb(self.current))


def current_element(w):
    """(front index, back index, element number) of the glass element holding the active surface."""
    p = w.p
    if getattr(w, 'sensor_selected', False) or not p.surfaces:
        return None
    index = min(w.lens_view.index, len(p.surfaces) - 1)
    front = index if p.surfaces[index].material != 'Air' else index - 1 if index > 0 and p.surfaces[index - 1].material != 'Air' else None
    if front is None or front + 1 >= len(p.surfaces):
        return None
    number = sum(1 for s in p.surfaces[:front + 1] if s.material != 'Air')
    return front, front + 1, number


class ElementTab:
    """A glass element: its position, thickness, glass, diameter, radii and pose."""
    def __init__(self, w, layout):
        from .controls import numeric
        self.w = w
        section = self.section = Section('Element')
        self.position = numeric(-1e300, 1e300, adaptive=True)
        self.position.valueChanged.connect(self.move)
        section.row('Position', self.position, tooltip='Front vertex along the axis. Moving the element changes the gaps on either side.')
        self.thickness = numeric(0, 1e300, adaptive=True)
        self.thickness.valueChanged.connect(lambda v: self.edit_surface(0, 'thickness', v))
        section.row('Thickness', self.thickness, tooltip='Center thickness of the glass')
        self.glass = QComboBox()
        self.glass.setEditable(True)
        self.glass.setInsertPolicy(QComboBox.NoInsert)
        from PySide6.QtWidgets import QCompleter
        self.glass.completer().setFilterMode(Qt.MatchContains)
        self.glass.completer().setCompletionMode(QCompleter.PopupCompletion)
        self.glass.textActivated.connect(self.set_glass)
        section.row('Glass', self.glass, tooltip='Type part of a name to search the catalog.')
        self.diameter = numeric(1e-6, 1e300, adaptive=True)
        self.diameter.valueChanged.connect(self.set_diameter)
        section.row('Clear diameter', self.diameter, tooltip='Applied to both surfaces of the element')
        layout.addWidget(section)
        shape = self.shape = Section('Shape')
        self.front = numeric(-1e300, 1e300, adaptive=True)
        self.front.valueChanged.connect(lambda v: self.edit_surface(0, 'radius', v))
        shape.row('Front radius', self.front, tooltip='Radius of curvature of the front surface. Positive places the center of curvature on the image side (+Z).')
        self.back = numeric(-1e300, 1e300, adaptive=True)
        self.back.valueChanged.connect(lambda v: self.edit_surface(1, 'radius', v))
        shape.row('Back radius', self.back, tooltip='Radius of curvature of the back surface')
        self.front_conic = numeric(-1e300, 1e300, '', step=.01, default=0.)
        self.front_conic.valueChanged.connect(lambda v: self.edit_surface(0, 'conic', v))
        shape.row('Front conic', self.front_conic)
        self.back_conic = numeric(-1e300, 1e300, '', step=.01, default=0.)
        self.back_conic.valueChanged.connect(lambda v: self.edit_surface(1, 'conic', v))
        shape.row('Back conic', self.back_conic)
        layout.addWidget(shape)
        pose = self.pose = Section('Decenter')
        self.pose_numbers = {}
        pose.button.setToolTip('Offset both surfaces together. Use Rotate (R) in Layout to tilt the element.')
        for key, suffix in (('decenter', ' mm'),):
            for axis, label in enumerate('XY'):
                number = numeric(-1e6, 1e6, suffix, default=0.)
                number.setAccessibleName(f'Element {key} {label}')
                number.valueChanged.connect(lambda value, k=key, a=axis: self.edit_pose(k, a, value))
                pose.row(f'{key.title()} {label}', number)
                self.pose_numbers[key, axis] = number
        # Scrubbing a Mixed field offsets each surface by the same amount from where the scrub began.
        self.scrub_base = {}
        for field in (self.diameter, *self.pose_numbers.values()):
            field.scrubStarted.connect(lambda f=field: self.begin_scrub(f))
            field.scrubFinished.connect(lambda f=field: self.scrub_base.pop(f, None))
            field.scrubCancelled.connect(lambda f=field: self.scrub_base.pop(f, None))
        pose.add(details('Use Surface to adjust one face independently.'))
        layout.addWidget(pose)
        layout.addStretch(1)
        self.loading = False

    def element(self):
        return current_element(self.w)

    def sync(self, p=None):
        """Show the selected element; `p` is a live draft while a gesture moves it."""
        element = self.element()
        if element is None:
            return
        w = self.w
        front, back, number = element
        p = w.p if p is None else p
        if back >= len(p.surfaces):
            return
        a, b = p.surfaces[front], p.surfaces[back]
        self.loading = True
        try:
            for field, value in ((self.position, p.positions()[front]), (self.thickness, a.thickness), (self.diameter, 2 * min(a.aperture, b.aperture)),
                                 (self.front, a.radius), (self.back, b.radius), (self.front_conic, a.conic), (self.back_conic, b.conic)):
                field.blockSignals(True)
                field.setValue(value)
                field.blockSignals(False)
            self.front.setEnabled(a.kind in ('sphere', 'asphere', 'cylinder'))
            self.back.setEnabled(b.kind in ('sphere', 'asphere', 'cylinder'))
            names = list(p.materials)
            if [self.glass.itemText(i) for i in range(self.glass.count())] != names:
                self.glass.blockSignals(True)
                self.glass.clear()
                self.glass.addItems(names)
                self.glass.blockSignals(False)
            self.glass.blockSignals(True)
            self.glass.setCurrentText(a.material)
            self.glass.blockSignals(False)
            self.diameter.set_mixed(abs(a.aperture - b.aperture) > 1e-12)
            for (key, axis), number_field in self.pose_numbers.items():
                number_field.blockSignals(True)
                number_field.setValue(getattr(a, key)[axis])
                number_field.blockSignals(False)
                number_field.set_mixed(abs(getattr(a, key)[axis] - getattr(b, key)[axis]) > 1e-12)
            self.section.setTitle(f'Element {number} · surfaces {front + 1} and {back + 1}')
        finally:
            self.loading = False

    def commit(self, function, merge):
        w = self.w
        if w.loading or self.loading:
            return
        element = self.element()
        if element is None:
            return

        def apply():
            p = w.p.clone()
            function(p, element)
            w.commit(p, merge)
        w.guard(apply)

    def edit_surface(self, which, key, value):
        def change(p, element):
            setattr(p.surfaces[element[which]], key, value)
        self.commit(change, ('element', key, which, self.uid()))

    def set_glass(self, value):
        if self.glass.findText(value) < 0:
            self.w.statusBar().showMessage(f'No glass named "{value}". Choose one from the list.')
            self.sync()
            return
        self.edit_surface(0, 'material', value)

    def begin_scrub(self, field):
        element = self.element()
        if not field.mixed or element is None:
            return
        surfaces = [self.w.p.surfaces[i] for i in element[:2]]
        if field is self.diameter:
            values = [s.aperture for s in surfaces]
        else:
            key, axis = next(k for k, f in self.pose_numbers.items() if f is field)
            values = [getattr(s, key)[axis] for s in surfaces]
        self.scrub_base[field] = (field.value(), values)

    def set_diameter(self, value):
        base = self.scrub_base.get(self.diameter)

        def change(p, element):
            for n, index in enumerate(element[:2]):
                # The field shows the smaller diameter; a Mixed scrub moves both by the same amount.
                p.surfaces[index].aperture = base[1][n] + (value - base[0]) / 2 if base else value / 2
        self.commit(change, ('element', 'aperture', self.uid()))

    def edit_pose(self, key, axis, value):
        base = self.scrub_base.get(self.pose_numbers[key, axis])

        def change(p, element):
            for n, index in enumerate(element[:2]):
                getattr(p.surfaces[index], key)[axis] = base[1][n] + value - base[0] if base else value
        self.commit(change, ('element', key, axis, self.uid()))

    def move(self, value):
        from ..construction import move_selection
        w = self.w
        if w.loading or self.loading:
            return
        element = self.element()
        if element is None:
            return
        delta = value - w.p.positions()[element[0]]
        w.guard(lambda: w.commit(move_selection(w.p, [element[0], element[1]], delta), ('element', 'position', self.uid())))

    def uid(self):
        element = self.element()
        return self.w.p.surfaces[element[0]].uid if element else None


class DesignDetails:
    """Design provenance edited in place: family, patent, source, designer, notes."""
    FIELDS = [('design_family', 'Design family'), ('patent', 'Patent number or link'), ('source', 'Source'),
              ('designer', 'Designer'), ('notes', 'Notes')]

    def __init__(self, w, section):
        self.w = w
        self.widgets = {}
        for key, label in self.FIELDS:
            if key == 'notes':
                widget = QPlainTextEdit()
                widget.setMaximumHeight(scaled(90))
                widget.installEventFilter(_FocusCommit(self, key, widget))
            else:
                widget = QLineEdit()
                widget.editingFinished.connect(lambda k=key: self.apply(k))
            section.row(label, widget)
            self.widgets[key] = widget

    def value(self, key):
        widget = self.widgets[key]
        return widget.toPlainText() if isinstance(widget, QPlainTextEdit) else widget.text()

    def apply(self, key):
        w = self.w
        if w.loading:
            return
        value = self.value(key)
        if str(w.p.provenance.get(key, '')) == value:
            return
        p = w.p.clone()
        p.provenance[key] = value
        w.guard(lambda: w.commit(p, ('provenance', key)))

    def sync(self):
        for key, widget in self.widgets.items():
            value = str(self.w.p.provenance.get(key, ''))
            modified = widget.document().isModified() if isinstance(widget, QPlainTextEdit) else widget.isModified()
            if self.value(key) != value and not (widget.hasFocus() and modified):
                widget.blockSignals(True)
                widget.setPlainText(value) if isinstance(widget, QPlainTextEdit) else widget.setText(value)
                widget.blockSignals(False)


class _FocusCommit(QObject):
    def __init__(self, owner, key, widget):
        super().__init__(widget)
        self.owner, self.key = owner, key

    def eventFilter(self, obj, event):
        if event.type() == QEvent.FocusOut:
            self.owner.apply(self.key)
        return False


def sync_properties(w):
    """Tab visibility and the Element tab follow the selection."""
    properties = getattr(w, 'properties', None)
    if properties is None:
        return
    keys = set(KEYS)
    if current_element(w) is None:
        keys.discard('element')
    if getattr(w, 'sensor_selected', False):
        keys.discard('surface')
    properties.set_applicable(keys)
    if 'element' in keys:
        w.element_tab.sync()
    w.design_details.sync()
