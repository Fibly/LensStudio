"""Editor types: Layout, Image, Outliner, Properties, Table, Analysis, Optimizer, Tolerance."""
from PySide6.QtCore import Qt, QObject, QEvent
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QToolButton, QButtonGroup, QDialog)
from .areas.registry import Bundle, EditorType, register
from .theme import scaled


class WidgetBundle(Bundle):
    """A singleton bundle around widgets the main window already owns."""
    def __init__(self, header_widgets=(), body=None, stretch=True):
        super().__init__()
        row = self.header.layout()
        for widget in header_widgets:
            if widget is None:
                row.addSpacing(scaled(6))
            else:
                row.addWidget(widget)
        row.addStretch(1)
        if body is not None:
            self.body.layout().addWidget(body, 1 if stretch else 0)


class StateBundle(WidgetBundle):
    """Keeps a per-area key in the area state, for editors with an inner choice."""
    def __init__(self, header_widgets=(), body=None, key=None, getter=None, setter=None):
        super().__init__(header_widgets, body)
        self.key, self.getter, self.setter = key, getter, setter

    def save_state(self):
        return {self.key: self.getter()} if self.key else {}

    def restore_state(self, state):
        if self.key and state.get(self.key) is not None:
            self.setter(state[self.key])


# Image editor ------------------------------------------------------------------------
IMAGE_MODES = [('Chart', 'Focus chart'), ('Depth', 'Depth study'), ('Lights', 'Bokeh lights'), ('Flare', 'Flare bench'), ('Bokeh', None)]


class ImageModes(QWidget):
    """Per-area mode buttons: the document scene, or the bokeh view."""
    def __init__(self, window, area):
        super().__init__()
        self.window = window
        self.area = area
        self.setObjectName('segmented')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAccessibleName('Image mode')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.buttons = {}
        group = QButtonGroup(self)
        for index, (label, scene) in enumerate(IMAGE_MODES):
            button = QToolButton()
            button.setText(label)
            button.setCheckable(True)
            button.setObjectName('segment_first' if index == 0 else 'segment_last' if index == len(IMAGE_MODES) - 1 else 'segment')
            tips = {'Chart': 'Focus chart rendered through the lens', 'Depth': 'Objects at several distances', 'Lights': 'Point lights for bokeh',
                    'Flare': 'Reflections of a bright light inside the lens', 'Bokeh': 'Bokeh across the frame and the focal surface'}
            button.setToolTip(tips[label])
            button.clicked.connect(lambda checked=False, l=label: self.choose(l))
            group.addButton(button)
            row.addWidget(button)
            self.buttons[label] = button
        window.ui_events.preview_changed.connect(self.sync)
        self.sync()

    def choose(self, label):
        w = self.window
        scene = dict(IMAGE_MODES)[label]
        manager = w.workspaces
        mode = 'bokeh' if label == 'Bokeh' else 'render'
        if self.area.leaf.state.get('mode', 'render') != mode:
            manager.store_states()
            self.area.leaf.state['mode'] = mode
            manager.workspace().owners['image.' + mode] = self.area.uid
            # Only this area changes content; the others stay where they are.
            manager.readopt(self.area.uid)
            manager.schedule_save()
        if scene is None:
            w.optical_previews.request_bokeh()
            return
        from ..preview_state import transition, FLARE
        if scene == FLARE:
            w.open_flare()
        else:
            p = transition(w.p, flare=False) if w.p.preview['scene'] == FLARE else w.p
            if p.preview['scene'] != scene:
                p = transition(p, scene=scene)
            if p is not w.p:
                w.guard(lambda: w.commit(p))
        self.sync()

    def sync(self):
        try:
            mode = self.area.leaf.state.get('mode', 'render')
        except RuntimeError:
            return
        w = self.window
        scene = w.p.preview['scene']
        for label, target in IMAGE_MODES:
            checked = mode == 'bokeh' if label == 'Bokeh' else mode != 'bokeh' and scene == target
            self.buttons[label].blockSignals(True)
            self.buttons[label].setChecked(checked)
            self.buttons[label].blockSignals(False)


def image_controls(window, area):
    return ImageModes(window, area)


class RenderBundle(WidgetBundle):
    def __init__(self, window, header, body):
        super().__init__(header, body)
        self.window = window

    def status(self):
        w = self.window
        badge = getattr(w.preview_image, 'badge', '')
        if badge and ('failed' in badge.lower() or 'failure' in badge.lower()):
            return 'Failed', 'failed'
        return '', ''


class BokehBundle(WidgetBundle):
    def __init__(self, window, body):
        calculate = QToolButton()
        calculate.setText('Focal surface')
        calculate.setToolTip('Calculate the focal surface across the frame')
        calculate.clicked.connect(lambda: window.optical_previews.calculate())
        refresh = QToolButton()
        refresh.setText('Update bokeh')
        refresh.setToolTip('Trace the bokeh at the selected field again')
        refresh.clicked.connect(lambda: window.optical_previews.request_bokeh())
        super().__init__([refresh, calculate], body)
        self.window = window

    def shown(self, area):
        super().shown(area)
        tools = self.window.preview_tools
        if tools.bokeh_stale:
            tools.request_bokeh_if_visible(tools.optical_key)


class PropertiesBundle(Bundle):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.body.layout().addWidget(window.properties, 1)
        self.wanted = None

    def save_state(self):
        return {'tab': self.window.properties.current}

    def restore_state(self, state):
        tab = state.get('tab')
        if tab:
            self.window.properties.show_tab(tab)


class _KeepEmbedded(QObject):
    """An embedded tool page stays open: Escape does not reject the dialog it is built on."""
    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            event.accept()
            return True
        return False


class HostBundle(Bundle):
    """Hosts a document-bound tool page (Optimizer, Tolerance) for the current document."""
    def __init__(self, window, make, title):
        super().__init__()
        self.window = window
        self.make = make
        self.page = None
        self.title = title
        window.ui_events.document_changed.connect(self.refresh)

    def shown(self, area):
        super().shown(area)
        self.refresh()

    def refresh(self):
        if self.area is None:
            return
        page = self.make(self.window)
        if page is self.page:
            if page.isHidden():
                page.show()
            return
        layout = self.body.layout()
        if self.page is not None:
            try:
                layout.removeWidget(self.page)
                documents = getattr(self.window, 'documents', None)
                if documents is not None:
                    documents.retire(self.page)
            except RuntimeError:
                pass
        self.page = page
        page.setParent(self.body)
        page.setWindowFlags(Qt.Widget)
        if not hasattr(self, 'keep'):
            self.keep = _KeepEmbedded(self.body)
        for target in (page, *page.findChildren(QDialog)):
            target.installEventFilter(self.keep)
        layout.addWidget(page, 1)
        self.fit(page)
        tabs = getattr(page, 'tabs', None)
        if tabs is not None and not page.property('lens_fit_tabs'):
            # Method pages are built when first shown; each is fitted to the area then.
            page.setProperty('lens_fit_tabs', True)
            tabs.currentChanged.connect(lambda _index, p=page: self.fit(p))
        page.show()

    def fit(self, page):
        from .global_windows import embed
        embed(page)
        if page.layout() is not None:
            page.layout().setContentsMargins(scaled(10), scaled(6), scaled(10), scaled(8))


def optimizer_page(w):
    from .optimize_window import OptimizeWindow
    current = getattr(w, 'optimize_window', None)
    try:
        valid = current is not None and current.document_id == w.session.identity and current.isEnabled()
    except RuntimeError:
        valid = False
    if not valid:
        current = w.optimize_window = OptimizeWindow(w)
        from .optimize_window import METHODS
        current.page(METHODS[max(0, current.tabs.currentIndex())])
        w.optimization_workbench = current.pages.get('Local least squares')
        w.jitter_workbench = current.pages.get('Jitter search')
    return current


def tolerance_page(w):
    from .workbenches import StudyWorkbench
    current = getattr(w, 'tolerance_workbench', None)
    try:
        valid = current is not None and current.document_id == w.session.identity and current.isEnabled()
    except RuntimeError:
        valid = False
    if not valid:
        current = w.tolerance_workbench = StudyWorkbench(w, True)
    return current


def register_editors():
    def singleton(key):
        return lambda window, state: window.bundles[key]

    register(EditorType('layout', 'Layout', 'layout', 'Lens', singleton('layout'),
                        description='Section and 3D view of the lens, with editing tools', order=0))
    register(EditorType('outliner', 'Outliner', 'outliner', 'Lens', singleton('outliner'),
                        description='Elements, surfaces, groups, stop and sensor as a tree', order=1))
    register(EditorType('table', 'Table', 'table', 'Lens', singleton('table'),
                        description='The surface prescription as a table', order=2))
    register(EditorType('properties', 'Properties', 'properties', 'Lens', singleton('properties'),
                        description='Settings of the lens and the selection', order=3))
    register(EditorType('image', 'Image', 'image', 'Image',
                        lambda window, state: window.bundles['image.' + ('bokeh' if state.get('mode') == 'bokeh' else 'render')],
                        description='The image through the lens: chart, depth, lights, flare or bokeh',
                        area_controls=image_controls,
                        bundle_key=lambda state: 'image.' + ('bokeh' if state.get('mode') == 'bokeh' else 'render')))
    from . import analysis_editor
    register(EditorType('analysis', 'Analysis', 'analysis', 'Measure', analysis_editor.build, singleton=False,
                        description='One analysis of the design: spots, MTF, distortion and more'))
    register(EditorType('optimizer', 'Optimizer', 'optimizer', 'Improve', singleton('optimizer'),
                        description='Goals, allowed changes and runs that improve the design', order=0))
    register(EditorType('tolerance', 'Tolerance', 'tolerance', 'Improve', singleton('tolerance'),
                        description='Manufacturing tolerances, sensitivity and yield', order=1))


def build_bundles(w):
    """Singleton bundles from the widgets build_ui created."""
    b = w.bundles = {}
    b['layout'] = w.layout_bundle
    b['image.render'] = w.render_bundle
    b['image.bokeh'] = BokehBundle(w, w.bokeh_body)
    b['outliner'] = WidgetBundle([w.browser.filter_edit, w.browser.surfaces_toggle], w.browser_panel)
    b['properties'] = PropertiesBundle(w)
    b['table'] = WidgetBundle([], w.prescription_panel)
    b['optimizer'] = HostBundle(w, optimizer_page, 'Optimizer')
    b['tolerance'] = HostBundle(w, tolerance_page, 'Tolerance')
