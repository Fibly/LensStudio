"""Main window composition: top bar, lens strip, workspaces of areas and the status line."""
import sys
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QObject, Signal
from PySide6.QtGui import QActionGroup, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QComboBox, QPushButton, QSlider, QScrollArea, QMenu, QToolButton, QSizePolicy)
from .commands import Commands
from .controls import numeric, tool, configure_table, CellSpec, NUMBER
from .browser import LensBrowser
from .activity import Activity
from .icons import icon
from .kit import Section
from .theme import scaled


class UiEvents(QObject):
    """Window-wide notifications editors subscribe to."""
    preview_changed = Signal()
    document_changed = Signal()
    selection_changed = Signal()


MENU_ORDER = ('File', 'Edit', 'Lens', 'Render', 'Analyze', 'Optimize', 'Window', 'Help')
# None separates groups; a (title, keys) pair is a submenu.
MENUS = {
    'File': ('new', 'new_example', 'new_tab', 'open', None, 'save', 'save_as', 'portable', None,
             'export', ('Export as', ('export_configs', 'export_reports', None, 'export_image', 'save_image', 'export_wave')), None,
             'library', 'save_shape', None, ('Defaults', ('save_startup', 'load_startup', 'reset_startup')), None, 'close_tab'),
    'Edit': ('undo', 'redo', None, 'snapshot', 'restore_snapshot', None, 'search', 'cancel', None, 'readability', 'editor_keys'),
    'Lens': (('Insert', ('insert_element', 'insert_sphere', 'insert_plane', 'insert_asphere', 'insert_cylinder', 'insert_stop')),
             'duplicate', 'delete', None, 'move', 'rotate', 'scale', 'reorder', 'z_lock', None, 'group', 'ungroup', None,
             'set_stop', 'aperture', 'focus', None, 'materials', 'configurations', 'focus_groups', 'mechanisms', 'barrel', None,
             ('Physical models', ('physical_settings', 'coating')), 'details'),
    'Render': ('show_image', 'flare', None, 'fast_mode', 'reference_mode', None, 'restart', 'flare_run', None,
               'import_scene', 'fit_chart', 'render_settings', None, 'queue', 'bridge'),
    'Analyze': ('analyze', 'update_analyses', 'settings', None, 'polychromatic_spots', 'ray_fans', 'polychromatic_wave', 'through_focus',
                'relative_illumination', 'system_report', 'constraints', 'radiometry', 'wave', None, 'bokeh', 'focal_surface', None,
                'compare', 'dashboard', 'sweeps', None, ('Saved analyses', ('analysis_runs', 'storage'))),
    'Optimize': ('optimize', 'jitter', None, 'merit_editor', 'parameter_bounds', 'relationships', 'constraint_profiles', 'dependencies', None,
                 'optimization_report', ('Reference lenses', ('reference_manifest', 'train_references')), None,
                 'tolerance_workbench', ('Tolerance settings', ('tolerance_editor', 'tolerance_correlation', 'tolerance_run_settings', 'alignment')),
                 'resume_tolerances'),
    'Window': (),  # filled by install_window_menu
    'Help': ('learning_path', 'workflow_guide', 'help', 'message_help', 'shortcuts', 'whats_new', None,
             ('Troubleshooting tools', ('activity', 'doctor', 'retry_gpu', 'export_diagnostics')), None, 'about'),
}


def fill_menus(w, menus):
    def fill(menu, keys):
        for key in keys:
            if key is None:
                menu.addSeparator()
            elif isinstance(key, tuple):
                fill(menu.addMenu(key[0]), key[1])
            elif key in w.commands.actions:
                menu.addAction(w.commands[key])
    for name, keys in MENUS.items():
        fill(menus[name], keys)


def install_shortcut_hints(w):
    """The hint under the layout follows the current context and can be hidden."""
    from ..runtime import app_settings
    guide = w.editor_guide
    refresh = lambda *_: QTimer.singleShot(0, lambda: guide.setText(w.lens_view.shortcut_guide()))
    for signal in (w.lens_view.gesture_started, w.lens_view.committed, w.lens_view.cancelled, w.lens_view.view_changed):
        signal.connect(refresh)

    def show(visible):
        w.shortcut_hints_visible = visible
        app_settings('Editor').setValue('shortcut_hints', visible)
        guide.setVisible(visible)
    action = w.commands.add('shortcut_hints', 'Show shortcut hints', lambda: show(action.isChecked()), 'info', None, 'Display keyboard hints below the lens layout')
    action.setCheckable(True)
    w.shortcut_hints_visible = app_settings('Editor').value('shortcut_hints', True, type=bool)
    action.setChecked(w.shortcut_hints_visible)
    guide.setVisible(w.shortcut_hints_visible)
    guide.setContextMenuPolicy(Qt.ActionsContextMenu)
    guide.addAction(action)


def make_commands(w):
    c = w.commands = Commands(w)
    from .preferences import preferences, guide
    c.add('readability', 'Preferences', lambda: preferences(w), 'settings', 'Ctrl+,')
    c.add('help', 'Workflow guide and examples…', lambda: guide(w), 'info', 'F1')
    c.add('doctor', 'Check installation', lambda: w.jobs.submit(w.revision, 'doctor', lambda cancel: __import__('studio.doctor', fromlist=['diagnose']).diagnose()), 'info')
    c.add('new_tab', 'Open new tab', w.new_tab, 'new', 'Ctrl+Shift+N')
    c.add('new_example', 'New from example…', lambda: __import__('studio.ui.templates', fromlist=['choose_template']).choose_template(w), 'new')
    c.add('save_startup', 'Save startup file', w.save_startup_file, 'save')
    c.add('load_startup', 'Load startup file', w.load_startup_file, 'open')
    c.add('reset_startup', 'Restore factory startup', w.restore_factory_startup, 'refresh')
    c.add('tolerance_workbench', 'Tolerance', lambda: __import__('studio.ui.workbenches', fromlist=['tolerances']).tolerances(w), 'tolerance')
    c.add('dashboard', 'Pinned metrics', lambda: w.open_global('history', 'pinned'), 'chart')
    for key, title, page in [('sweeps', 'Parameter sweeps', 'sweeps'), ('queue', 'Render and export queue', 'queue'),
                             ('storage', 'Storage', 'storage')]:
        c.add(key, title, lambda p=page, k=key: w.open_global('export' if k == 'queue' else 'history', p), 'chart')
    from .productivity import show as show_tool
    c.add('dependencies', 'Parameter links and checks', lambda: show_tool(w, 'dependencies'), 'chart')
    definitions = [
        ('new', 'New design', w.new, 'new', 'Ctrl+N'),
        ('open', 'Open project…', w.open, 'open', 'Ctrl+O'),
        ('save', 'Save project', w.save, 'save', 'Ctrl+S'),
        ('save_as', 'Save project as…', w.save_as, 'save', 'Ctrl+Shift+S'),
        ('portable', 'Save portable project…', w.save_portable, 'save', None),
        ('library', 'Library', w.open_library, 'library', 'Ctrl+L'),
        ('save_shape', 'Save selected shape…', w.save_shape, 'save', None),
        ('export', 'Export', lambda: w.open_global('export'), 'export', 'Ctrl+E'),
        ('export_design', 'Export design…', w.export, 'export', None),
        ('export_configs', 'Zoom configurations (ZMX)…', w.export_configurations, 'export', None),
        ('export_reports', 'Configuration reports…', w.export_reports, 'export', None),
        ('export_diagnostics', 'Export diagnostics…', w.export_diagnostics, 'info', None),
        ('undo', 'Undo', w.undo, 'undo', 'Ctrl+Z'),
        ('redo', 'Redo', w.redo, 'redo', ('Ctrl+Y', 'Ctrl+Shift+Z')),
        ('snapshot', 'Save snapshot…', w.snapshot, 'save', None),
        ('restore_snapshot', 'Restore snapshot…', w.restore_snapshot, 'open', None),
        ('cancel', 'Cancel calculations', w.cancel_calculations, 'cancel', 'Ctrl+.'),
        ('search', 'Find a command…', c.search, 'search', ('Ctrl+K', 'Ctrl+Shift+P', 'F3')),
        ('duplicate', 'Duplicate selection', lambda: w.construct('duplicate', None), 'duplicate', None),
        ('delete', 'Delete selection', w.delete_surface, 'delete', None),
        ('group', 'Group selection', lambda: w.construct('group', None), 'group', None),
        ('ungroup', 'Ungroup selection', lambda: w.construct('ungroup', None), 'group', None),
        ('reorder', 'Reorder selection', w.lens_view.begin_reorder, 'reorder', None),
        ('fit', 'Frame all', w.lens_view.fit_view, 'fit', None),
        ('move', 'Move selection', lambda: w.lens_view.begin_transform('move'), 'move', None),
        ('rotate', 'Rotate selection', lambda: w.lens_view.begin_transform('rotate'), 'rotate', None),
        ('scale', 'Scale selection', lambda: w.lens_view.begin_transform('scale'), 'scale', None),
        ('editor_keys', 'Editor shortcuts and snapping', lambda: w.open_global('preferences', 'editing'), 'settings', None),
        ('set_stop', 'Set aperture stop', w.set_selected_stop, 'stop', None),
        ('aperture', 'Set f-number…', w.aperture_stop, 'stop', None),
        ('coating', 'Edit surface reflectance…', w.coating, 'surface', None),
        ('focus', 'Focus on subject', w.focus, 'focus', None),
        ('jitter', 'Jitter search', w.jitter_dialog, 'optimizer', None),
        ('reference_manifest', 'Review prescriptions…', w.reference_manifest, 'table', None),
        ('train_references', 'Build reference model…', w.train_references, 'chart', None),
        ('focus_groups', 'Edit focus groups…', w.focus_dialog, 'group', None),
        ('mechanisms', 'Edit linked motion…', lambda: w.edit_mechanism('mechanism_editor'), 'group', None),
        ('barrel', 'Edit barrel and baffles…', lambda: w.edit_mechanism('barrel_editor'), 'lens', None),
        ('physical_settings', 'Edit physical models…', w.physical_settings, 'physics', None),
        ('analysis_runs', 'Run history', lambda: w.open_global('history', 'runs'), 'history', None),
        ('resume_tolerances', 'Resume tolerance trials…', w.resume_tolerances, 'chart', None),
        ('radiometry', 'Calculate sensor radiometry', lambda: w.imaging_job('radiometry'), 'chart', None),
        ('details', 'Design details', lambda: w.reveal_properties('lens', 'Design details'), 'info', None),
        ('materials', 'Glass catalog', lambda: w.open_global('library', 'glass'), 'lens', None),
        ('configurations', 'Edit zoom configurations…', w.configurations, 'configurations', None),
        ('settings', 'Analysis conditions', w.show_analysis_conditions, 'settings', None),
        ('optimize', 'Optimizer', w.optimize, 'optimizer', None),
        ('bridge', 'Blender', lambda: w.open_global('blender'), 'blender', None),
        ('analyze', 'Recalculate ray analysis', w.analyze, 'analysis', 'F5'),
        ('update_analyses', 'Update workspace analyses', w.update_analyses, 'refresh', 'Shift+F5'),
        ('wave', 'Wave optics at one field', w.wave, 'wave', None),
        ('export_wave', 'PSF and MTF tables…', w.export_wave, 'export', None),
        ('show_image', 'Image', w.show_image_mode, 'render', None),
        ('flare', 'Flare', w.open_flare, 'flare', None),
        ('flare_run', 'Recalculate flare', w.compute_flare, 'refresh', None),
        ('fast_mode', 'Fast', w.toggle_fast_mode, 'render', None),
        ('reference_mode', 'Final', w.select_reference_mode, 'render', None),
        ('restart', 'Restart image', w.restart_preview, 'refresh', None),
        ('save_image', 'Save preview image…', w.save_preview_image, 'save', None),
        ('export_image', 'Export image…', w.export_image, 'export', None),
        ('import_scene', 'Import subject…', w.import_scene, 'open', None),
        ('render_settings', 'Render settings', lambda: w.reveal_properties('render'), 'settings', None),
        ('compare', 'Compare designs', w.compare_designs, 'layout', None),
        ('fit_chart', 'Fit focus chart', w.fit_chart, 'fit', None),
        ('reset_layout', 'Reset workspace', w.reset_layout, 'layout', None),
        ('activity', 'Activity', lambda: w.open_global('activity'), 'activity', None),
    ]
    for key, text, fn, glyph, shortcut in definitions:
        c.add(key, text, fn, glyph, shortcut)
    for keys in (('show_image', 'flare'), ('fast_mode', 'reference_mode')):
        group = QActionGroup(w)
        group.setExclusive(True)
        for key in keys:
            c[key].setCheckable(True)
            group.addAction(c[key])
    c['show_image'].setChecked(True)
    c['fast_mode'].setChecked(True)
    for key, label in [('relationships', 'Link parameters'), ('parameter_bounds', 'Set parameter limits'),
                       ('constraint_profiles', 'Set manufacturing limits'), ('tolerance_correlation', 'Set tolerance correlations')]:
        c.add(key, label + '…', lambda k=key: w.edit_engineering(k), 'settings')
    for label, kind in [('Lens element', 'element'), ('Sphere', 'sphere'), ('Plane', 'plane'),
                        ('Asphere', 'asphere'), ('Cylinder', 'cylinder'), ('Stop', 'stop')]:
        c.add('insert_' + kind, 'Insert ' + label.lower(), lambda k=kind: w.construct('insert', k), 'stop' if kind == 'stop' else 'lens')
    for label, name in [('Edit merit function', 'merit_editor'),
                        ('Edit alignment and assemblies', 'alignment'), ('Set manufacturing tolerances', 'tolerance_editor'),
                        ('Set trials and compensators', 'tolerance_run_settings')]:
        c.add(name, label + '…', lambda n=name: w.edit_imaging(n), 'aperture')
    for name, text in [('relative_illumination', 'Relative illumination'), ('polychromatic_spots', 'Polychromatic spot diagrams'),
                       ('ray_fans', 'Ray fans'), ('polychromatic_wave', 'MTF, PSF and encircled energy'),
                       ('through_focus', 'Through focus'), ('system_report', 'System data'), ('constraints', 'Manufacturing checks')]:
        c.add(name, text, lambda n=name: w.show_analysis_report(n), 'chart')
    from .workbenches import tolerances
    c.add('sensitivity', 'Tolerance sensitivity', lambda: tolerances(w, 'Sensitivity'), 'chart')
    c.add('monte_carlo', 'Monte Carlo tolerancing', lambda: tolerances(w, 'Monte Carlo'), 'chart')
    c.add('optimization_report', 'Last optimization report', lambda: w.show_imaging_report('optimization', getattr(w, 'optimization_report', {'status': 'No optimization run yet'})), 'chart')
    c.add('close_tab', 'Close document', lambda: w.documents.close_tab(w.documents.tabs.currentIndex()), 'cancel', 'Ctrl+W')
    c.add('next_tab', 'Next document', lambda: w.documents.cycle(1), 'chevron', 'Ctrl+Tab')
    c.add('previous_tab', 'Previous document', lambda: w.documents.cycle(-1), 'chevron', 'Ctrl+Shift+Tab')
    c['save_image'].setEnabled(False)
    c['undo'].setEnabled(False)
    c['redo'].setEnabled(False)


def insert_menu(w, parent):
    menu = QMenu(parent)
    for key in ('element', 'sphere', 'plane', 'asphere', 'cylinder', 'stop'):
        menu.addAction(w.commands['insert_' + key])
    button = QToolButton(parent)
    button.setText('Insert')
    button.setIcon(icon('lens'))
    button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    button.setPopupMode(QToolButton.InstantPopup)
    button.setMenu(menu)
    button.setToolTip('Insert an optical element or surface')
    button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return button


def section(title):
    """A collapsible Properties section and its form."""
    group = Section(title)
    return group, group.form


def scroll_content(widget):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(widget)
    return scroll


def action_button(w, key):
    return tool(w.commands[key], text=True)


def link_button(w, key, text=None):
    """An editor link: opens the full editor for the values shown above it."""
    action = w.commands[key]
    button = QPushButton((text or action.text().rstrip('…')) + '  ›')
    button.setObjectName('link')
    button.setFlat(True)
    button.setToolTip(action.toolTip())
    button.clicked.connect(action.trigger)

    def follow():
        button.setEnabled(action.isEnabled())
    action.changed.connect(follow)
    follow()
    return button


def make_properties(w):
    """The Properties editor with the lens and selection fields."""
    from .properties import Properties, ElementTab, DesignDetails
    from .controls import integer
    props = w.properties = Properties(w)
    L = props.layouts
    # Surface ---------------------------------------------------------------
    layout = L['surface']
    w.selection_group, form = section('Surface 1')
    w.position = numeric(-1e300, 1e300, adaptive=True)
    w.position.valueChanged.connect(w.edit_position)
    w.position.setToolTip('Move selected surfaces; other surfaces and sensor stay fixed.')
    form.addRow('Position', w.position)
    w.radius = numeric(-1e300, 1e300, adaptive=True)
    w.radius.valueChanged.connect(lambda v: w.edit_surface('radius', v))
    form.addRow('Radius', w.radius)
    w.spacing = numeric(0, 1e300, adaptive=True)
    w.spacing.valueChanged.connect(lambda v: w.edit_surface('thickness', v))
    form.addRow('Following gap', w.spacing)
    w.aperture = numeric(1e-6, 1e300, adaptive=True)
    w.aperture.valueChanged.connect(w.set_aperture)
    form.addRow('Clear radius', w.aperture)
    w.glass = QComboBox()
    w.glass.setEditable(True)
    w.glass.setInsertPolicy(QComboBox.NoInsert)
    from PySide6.QtWidgets import QCompleter
    w.glass.completer().setFilterMode(Qt.MatchContains)
    w.glass.completer().setCompletionMode(QCompleter.PopupCompletion)

    def apply_medium(value):
        if w.glass.findText(value) >= 0:
            w.edit_surface('material', value)
        else:
            w.statusBar().showMessage(f'No medium named "{value}". Choose one from the list.')
            w.glass.setCurrentText(w.p.surfaces[w.lens_view.index].material)
    w.glass.textActivated.connect(apply_medium)
    w.glass.lineEdit().editingFinished.connect(lambda: apply_medium(w.glass.currentText()) if w.glass.currentText() != w.p.surfaces[w.lens_view.index].material else None)
    form.addRow('Medium', w.glass)
    layout.addWidget(w.selection_group)
    from .inspector import extend_surface_inspector
    extend_surface_inspector(w, form, layout)
    w.selection_description = QLabel()
    w.selection_description.setWordWrap(True)
    w.selection_description.setObjectName('details')
    form.addRow(w.selection_description)
    actions, actions_form = section('Surface actions')
    for key in ('aperture', 'coating', 'set_stop'):
        actions_form.addRow(link_button(w, key))
    layout.addWidget(actions)
    layout.addStretch(1)
    # Element ---------------------------------------------------------------
    w.element_tab = ElementTab(w, L['element'])
    # Lens ------------------------------------------------------------------
    layout = L['lens']
    group, form = section('Format and focus')
    w.sensor = numeric(.001, 1e7, ' mm', 4, adaptive=True)
    w.sensor.valueChanged.connect(lambda v: w.edit_attr('sensor_distance', v))
    w.sensor_numbers = {}
    for key, label, low in [('sensor_width', 'Format width', .001), ('sensor_height', 'Format height', .001)]:
        number = numeric(low, 1e6, ' mm', 6, adaptive=True)
        number.valueChanged.connect(lambda value, k=key: w.edit_attr(k, value))
        form.addRow(label, number)
        w.sensor_numbers[key] = number
    w.distance = numeric(.001, 1e12, ' mm', 6, adaptive=True)
    w.distance.valueChanged.connect(lambda v: w.edit_preview('distance', v))
    group.row('Subject distance', w.distance, 'Object plane at Z = -distance from the lens origin. Focus on subject moves the sensor to focus there; the focus distance in the lens strip does both.')
    form.addRow(link_button(w, 'focus'))
    group.row('Sensor gap', w.sensor, 'Nominal spacing from the last surface to the sensor plane, before zoom, focus motion and focus offset.')
    number = numeric(-10000, 1e6, ' mm', 6, adaptive=True)
    number.valueChanged.connect(lambda value: w.edit_attr('sensor_offset', value))
    group.row('Focus offset', number, 'Additional axial sensor shift, added to the sensor gap.')
    w.sensor_numbers['sensor_offset'] = number
    layout.addWidget(group)
    group, form = section('Aperture')
    form.addRow(link_button(w, 'aperture'))
    form.addRow(link_button(w, 'set_stop'))
    layout.addWidget(group)
    group, form = section('Zoom and mechanisms')
    w.zoom = QSlider(Qt.Horizontal)
    w.zoom.setRange(0, 1000)
    w.zoom.valueChanged.connect(w.zoom_changed)
    from .controls import SliderGesture
    w.zoom_gesture = SliderGesture(w, w.zoom)
    zoom_row = QWidget()
    zoom_layout = QHBoxLayout(zoom_row)
    zoom_layout.setContentsMargins(0, 0, 0, 0)
    w.zoom_number = numeric(0, 1, '', step=.001)
    w.zoom_number.valueChanged.connect(lambda value: w.edit_attr('zoom', value))
    zoom_layout.addWidget(w.zoom, 1)
    zoom_layout.addWidget(w.zoom_number)
    form.addRow('Zoom position', zoom_row)
    w.zoom_note = QLabel('This lens has no zoom configuration or zoom-driven motion.')
    w.zoom_note.setObjectName('details')
    w.zoom_note.setWordWrap(True)
    form.addRow(w.zoom_note)
    w.mechanism_controls = QWidget()
    w.mechanism_form = QFormLayout(w.mechanism_controls)
    w.mechanism_form.setContentsMargins(0, 0, 0, 0)
    w.motion_sliders = {}
    w.motion_numbers = {}
    w.motion_values = {}
    form.addRow(w.mechanism_controls)
    w.motion_warning = QLabel()
    w.motion_warning.setWordWrap(True)
    w.motion_warning.setObjectName('warning')
    form.addRow(w.motion_warning)
    for key in ('configurations', 'mechanisms', 'focus_groups', 'barrel'):
        form.addRow(link_button(w, key))
    layout.addWidget(group)
    group, form = section('Relationships')
    for key in ('relationships', 'parameter_bounds', 'dependencies'):
        form.addRow(link_button(w, key))
    layout.addWidget(group)
    group, form = section('Design details')
    w.design_group = group
    w.design_details = DesignDetails(w, group)
    layout.addWidget(group)
    layout.addStretch(1)
    # Render ----------------------------------------------------------------
    layout = L['render']
    group, form = section('Subject')
    w.scene = QComboBox()
    w.scene.addItems(['Focus chart', 'Depth study', 'Bokeh lights'])
    w.scene.currentTextChanged.connect(lambda v: w.edit_preview('scene', v))
    form.addRow('Image scene', w.scene)
    w.chart_controls = QWidget()
    cf = QFormLayout(w.chart_controls)
    cf.setContentsMargins(0, 0, 0, 0)
    w.chart_scale = numeric(.01, 100, ' ×', 3)
    w.chart_scale.valueChanged.connect(lambda v: w.edit_preview('chart_scale', v))
    cf.addRow('Chart scale', w.chart_scale)
    cf.addRow(action_button(w, 'fit_chart'))
    form.addRow(w.chart_controls)
    form.addRow(action_button(w, 'import_scene'))
    layout.addWidget(group)
    w.render_subject_group = group
    w.flare_scene_note = QLabel('Flare settings and reflection paths are in the Flare tab.')
    w.flare_scene_note.setObjectName('details')
    w.flare_scene_note.setWordWrap(True)
    layout.addWidget(w.flare_scene_note)
    w.scene_numbers = {}
    group, form = section('Lighting')
    w.lighting_group = group
    for key, label, high in [('environment_strength', 'Environment', 10.), ('light_intensity', 'Light intensity', 10.)]:
        number = numeric(0, high, '', 4, display=False, step=.05)
        number.valueChanged.connect(lambda v, k=key: w.edit_preview(k, v))
        form.addRow(label, number)
        w.scene_numbers[key] = number
    layout.addWidget(group)
    group, form = section('Imported subject')
    w.subject_group = group
    for key, label, low, high, suffix in [('subject_scale', 'Scale', .001, 1e6, ' ×'), ('subject_x', 'Position X', -1e6, 1e6, ' mm'),
                                          ('subject_y', 'Position Y', -1e6, 1e6, ' mm'), ('subject_rotation_y', 'Rotation', -360, 360, '°')]:
        number = numeric(low, high, suffix, 6)
        number.valueChanged.connect(lambda v, k=key: w.edit_preview(k, v))
        form.addRow(label, number)
        w.scene_numbers[key] = number
    layout.addWidget(group)
    group, form = section('Final sampling')
    w.sampling_group = group
    w.render_samples = integer(1, 100000)
    w.render_samples.setToolTip('Samples accumulated before the Final image is complete.')
    w.render_samples.valueChanged.connect(lambda v: w.edit_preview('render_samples', int(v)))
    form.addRow('Samples', w.render_samples)
    layout.addWidget(group)
    from .render_settings import RenderSection
    w.render_section = RenderSection(w)
    layout.addWidget(w.render_section)
    w.render_scene_layout = layout
    layout.addStretch(1)
    # Flare -----------------------------------------------------------------
    from .flare_panel import FlarePanel
    w.flare_panel = FlarePanel(w)
    L['flare'].addWidget(w.flare_panel)
    L['flare'].addStretch(1)
    # Analysis --------------------------------------------------------------
    from .analysis_panel import AnalysisPanel
    w.analysis_panel = AnalysisPanel(w)
    L['analysis'].addWidget(w.analysis_panel)
    group, form = section('Wave optics at one field')
    w.wave_field = QComboBox()
    w.wave_field.setAccessibleName('Wave optics field angle')
    w.wave_wavelength = QComboBox()
    w.wave_wavelength.setAccessibleName('Wave optics wavelength')
    w.wave_grid = integer(17, 97)
    w.wave_grid.setSingleStep(2)
    w.wave_grid.setValue(31)
    w.wave_grid.setToolTip('Pupil samples per side. A second grid with 16 more samples checks PSF convergence.')
    w.wave_pixels = integer(17, 1025, ' px')
    w.wave_pixels.setValue(65)
    w.wave_pixels.setToolTip('PSF and MTF samples per side.')
    w.wave_pixels.valueChanged.connect(lambda value: w.edit_analysis('wave_pixels', int(value)))
    for label, control in [('Field', w.wave_field), ('Wavelength', w.wave_wavelength), ('Pupil grid', w.wave_grid), ('Image', w.wave_pixels)]:
        form.addRow(label, control)
    buttons = QHBoxLayout()
    buttons.addWidget(action_button(w, 'wave'))
    buttons.addWidget(action_button(w, 'export_wave'))
    buttons.addStretch(1)
    form.addRow(buttons)
    L['analysis'].addWidget(group)
    L['analysis'].addStretch(1)
    # Optimize --------------------------------------------------------------
    group, form = section('Goals and changes')
    for key in ('optimize', 'merit_editor', 'parameter_bounds', 'relationships'):
        form.addRow(link_button(w, key))
    L['optimize'].addWidget(group)
    group, form = section('Constraints')
    form.addRow(link_button(w, 'constraint_profiles'))
    form.addRow(link_button(w, 'constraints', 'Check manufacturing constraints'))
    L['optimize'].addWidget(group)
    group, form = section('Tolerance')
    for key in ('tolerance_workbench', 'tolerance_editor', 'tolerance_correlation', 'tolerance_run_settings', 'alignment'):
        form.addRow(link_button(w, key))
    L['optimize'].addWidget(group)
    L['optimize'].addStretch(1)
    # Physics ---------------------------------------------------------------
    group, form = section('Models')
    w.physics_summary = QLabel()
    w.physics_summary.setObjectName('muted')
    w.physics_summary.setWordWrap(True)
    form.addRow(w.physics_summary)
    form.addRow(link_button(w, 'physical_settings', 'Physical models'))
    form.addRow(link_button(w, 'coating'))
    L['physics'].addWidget(group)
    L['physics'].addStretch(1)
    props.show_tab('element')
    # Inline editors open inside a tab: keep Tab order by area after a tab change.
    props.tabChanged.connect(lambda _key: w.workspaces.order_focus() if hasattr(w, 'workspaces') else None)
    from .kit import align_labels, wrap_button_rows
    for page in props.pages.values():
        align_labels(page)
        wrap_button_rows(page, minimum=2)
    return props


def build_layout_bundle(w, menus):
    from .areas.registry import Bundle
    from .editor_tools import ShapePalette
    bundle = Bundle()
    header = bundle.header_row = bundle.header.layout()
    view_mode = w.layout_mode = QComboBox()
    view_mode.addItems(['YZ', 'XZ', '3D'])
    view_mode.setToolTip('Section YZ, section XZ, or the 3D view')
    view_mode.setAccessibleName('Layout view')
    view_mode.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    view_mode.currentTextChanged.connect(w.lens_view.set_view)
    header.addWidget(view_mode)

    def follow_view(mode):
        if view_mode.currentText() != mode:
            view_mode.blockSignals(True)
            view_mode.setCurrentText(mode)
            view_mode.blockSignals(False)
    w.lens_view.view_changed.connect(follow_view)
    w.layout_tools_slot = header
    body = QWidget()
    content = QVBoxLayout(body)
    content.setContentsMargins(0, 0, 0, 0)
    content.setSpacing(0)
    canvas_row = QHBoxLayout()
    canvas_row.setContentsMargins(0, 0, 0, 0)
    canvas_row.setSpacing(0)
    w.shape_palette = ShapePalette()
    w.shape_palette.inserted.connect(lambda kind: w.construct('insert', kind))
    canvas_row.addWidget(w.shape_palette)
    canvas_row.addWidget(w.lens_view, 1)
    content.addLayout(canvas_row, 1)
    w.editor_guide = QLabel(w.lens_view.shortcut_guide())
    w.editor_guide.setWordWrap(True)
    w.editor_guide.setObjectName('hint')
    w.editor_guide.setContentsMargins(8, 3, 8, 3)
    footer = QHBoxLayout()
    footer.setContentsMargins(4, 1, 4, 1)
    footer.setSpacing(0)
    from PySide6.QtGui import QAction
    from .controls import segmented
    group = QActionGroup(w.lens_view)
    for title, hint in (('Move', 'Drag a letter to move along that axis. Turn off Z lock for X and Y.'),
                        ('Rotate', 'Drag a letter around the dial to rotate about that axis.'),
                        ('Scale', 'Drag the square to resize the whole element.'),
                        ('Hide', 'Hide the 3D handles and keep the keyboard shortcuts.')):
        action = QAction(title, group)
        action.setCheckable(True)
        action.setChecked(title == 'Move')
        action.setToolTip(hint)
        action.triggered.connect(lambda _, mode=title: w.lens_view.set_handle_mode(mode.lower()))
    handles = w.layout_handles = segmented(group.actions(), '3D transform handles')
    handles.setVisible(w.lens_view.view_3d)
    w.lens_view.view_changed.connect(lambda mode: handles.setVisible(mode == '3D'))
    footer.addWidget(handles)
    footer.addWidget(w.editor_guide, 1)
    content.addLayout(footer)
    bundle.body.layout().addWidget(body, 1)
    w.schematic_panel = body
    install_shortcut_hints(w)
    w.layout_bundle = bundle
    return bundle


def finish_layout_header(w, menus):
    """Controls added after preview tools install the view menu and Z lock."""
    c = w.commands
    header = w.layout_bundle.header_row
    header.addWidget(tool(c['fit']))
    from ..runtime import app_settings
    tools = w.layout_tools_toggle = QToolButton()
    tools.setText('Tools')
    tools.setCheckable(True)
    tools.setToolTip('Show the insert tools at the left of the layout')
    visible = app_settings('Editor').value('layout_tools', True, type=bool)
    tools.setChecked(visible)
    w.shape_palette.setVisible(visible)

    def toggle(value):
        w.shape_palette.setVisible(value)
        app_settings('Editor').setValue('layout_tools', value)
    tools.toggled.connect(toggle)
    header.addWidget(tools)
    header.addSpacing(scaled(6))
    header.addWidget(insert_menu(w, w.layout_bundle.header))
    for key in ('duplicate', 'delete'):
        header.addWidget(tool(c[key]))
    # A labelled menu like View and Insert; the area's own ⋯ menu stays the only ⋯ in the header.
    more = QToolButton()
    more.setText('Lens')
    more.setToolButtonStyle(Qt.ToolButtonTextOnly)
    more.setToolTip('Lens commands')
    more.setAccessibleName('Lens commands')
    more.setPopupMode(QToolButton.InstantPopup)
    more.setMenu(menus['Lens'])
    header.addWidget(more)
    header.addStretch(1)


def build_render_bundle(w):
    from ..app import ImageView
    from .editors import RenderBundle
    from .controls import segmented
    c = w.commands
    quality = segmented([c['fast_mode'], c['reference_mode']], 'Image quality')
    header = [quality, None]
    for key in ('restart', 'export_image', 'render_settings'):
        header.append(tool(c[key]))
    compare = w.image_compare = QToolButton()
    compare.setText('Compare')
    compare.setToolTip('Hold the current image and wipe between it and the live image')
    compare.setPopupMode(QToolButton.InstantPopup)
    compare_menu = QMenu(compare)
    compare.setMenu(compare_menu)
    header.append(compare)
    body = QWidget()
    content = QVBoxLayout(body)
    content.setContentsMargins(0, 0, 0, 0)
    content.setSpacing(0)
    from .kit import ProgressStrip
    w.image_progress = ProgressStrip()
    w.image_progress.stop.connect(w.stop_render)
    w.image_progress.stop_button.setToolTip('Stop refining the image; the next edit or Restart image continues')
    content.addWidget(w.image_progress)
    w.preview_image = ImageView()
    w.preview_image.setObjectName('preview_canvas')
    overlays = w.image_overlays = QToolButton()
    overlays.setText('Overlays')
    overlays.setToolTip('Choose preview guides. Press H in the image to hide or restore them.')
    overlays.setPopupMode(QToolButton.InstantPopup)
    overlay_menu = QMenu(overlays)
    overlays.setMenu(overlay_menu)

    def refresh_overlays():
        overlay_menu.clear()
        w.preview_image.add_overlay_actions(overlay_menu)

    overlay_menu.aboutToShow.connect(refresh_overlays)
    w.preview_image.setTextFormat(Qt.PlainText)
    w.preview_image.setWordWrap(True)
    w.preview_image.setMinimumSize(160, 100)
    w.preview_image.shown.connect(lambda: w.resume_hidden_render())
    content.addWidget(w.preview_image, 1)
    w.preview_content = content
    strip = QWidget()
    strip.setObjectName('image_strip')
    inspection_row = QHBoxLayout(strip)
    inspection_row.setContentsMargins(scaled(6), scaled(3), scaled(6), scaled(3))
    inspection_row.setSpacing(scaled(3))

    def compact_button(title, tip, fn):
        control = QToolButton()
        control.setText(title)
        control.setToolTip(tip)
        control.clicked.connect(fn)
        control.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        inspection_row.addWidget(control)
        return control
    compact_button('Fit', 'Fit the image to the view (F)', w.preview_image.fit)
    compact_button('1:1', 'Show image pixels at 1:1 (1)', lambda: w.preview_image.set_zoom(1.))
    inspection_row.addWidget(overlays)
    w.image_exposure = numeric(-32, 32, ' EV', 2, display=True, step=1 / 3, default=0.)
    w.image_exposure.setAccessibleName('Display exposure')
    w.image_exposure.valueChanged.connect(lambda value: w.edit_preview('exposure', value))
    inspection_row.addWidget(w.image_exposure)
    compact_button('Auto', 'Set the display exposure from the brightest part of the image. Raw values and EXR exports are unchanged.', w.auto_exposure)
    from .kit import ElidedLabel
    w.pixel_readout = ElidedLabel('RGB')
    w.pixel_readout.setToolTip('Hover over the image to inspect linear RGB values')
    w.pixel_readout.setObjectName('caption')
    inspection_row.addWidget(w.pixel_readout, 1)
    from .kit import ElidedButton
    w.resolution_summary = ElidedButton()
    w.resolution_summary.setObjectName('link')
    w.resolution_summary.setAccessibleName('Output and preview resolution. Open render settings')
    w.resolution_summary.setProperty('resolution', True)
    w.resolution_summary.setMinimumWidth(scaled(50))
    w.resolution_summary.clicked.connect(lambda: w.reveal_properties('render'))
    inspection_row.addWidget(w.resolution_summary, 2)
    w.preview_inspection_row = inspection_row
    pixel_state = {'last': 0.}

    def show_pixel(sample, state=pixel_state):
        import time
        if sample is None:
            w.pixel_readout.setText('')
            return
        now = time.monotonic()
        if now - state['last'] < 1 / 30:
            return
        state['last'] = now
        text = f'{sample["xy"]} RGB ' + ', '.join(f'{v:.6g}' for v in sample['linear_rgb'])
        w.pixel_readout.setText(text)
        w.pixel_readout.setToolTip(text)
    w.pixel_readout.setWordWrap(False)
    w.pixel_readout.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    w.preview_image.pixelInspected.connect(show_pixel)
    from .preview_tools import tool_strip
    content.addWidget(tool_strip(strip))
    w.preview_status = QLabel('Preparing current design…')
    w.preview_status.setObjectName('caption')
    w.preview_status.setWordWrap(True)
    w.preview_status.setContentsMargins(scaled(10), 0, scaled(10), scaled(5))
    status_row = QHBoxLayout()
    status_row.setContentsMargins(0, 0, scaled(6), scaled(2))
    status_row.addWidget(w.preview_status, 1)
    w.preview_status.setTextFormat(Qt.PlainText)
    w.preview_retry = tool(c['restart'], text=True)
    w.preview_retry.hide()
    status_row.addWidget(w.preview_retry)
    content.addLayout(status_row)
    w.save_image_button = tool(c['save_image'])
    w.save_image_button.setParent(w)
    w.save_image_button.hide()
    pending_candidate = None

    def cancel_comparison():
        nonlocal pending_candidate
        pending_candidate = None
        w.compare_jobs.cancel('candidate_image')

    def hold():
        if w.preview_image.linear is None:
            w.statusBar().showMessage('No image to hold yet.', 4000)
            return
        cancel_comparison()
        w.preview_image.comparison_labels = ('Held', 'Live')
        w.preview_image.set_comparison(w.preview_image.linear)
        w.preview_image.set_split(.5)
        w.statusBar().showMessage('Image held. Compare it with the live image.', 6000)
        sync_compare()

    from ..jobs import Jobs

    def candidate_done(revision, kind, result):
        source, frame = result
        image = frame[0] if isinstance(frame, tuple) else frame
        if revision != w.revision or w.preview_image.linear is None or source is not w.candidate:
            return
        try:
            w.preview_image.comparison_labels = ('Optimizer candidate (Fast)', 'Live')
            import numpy as np
            w.preview_image.set_comparison(np.asarray(image, np.float32))
            w.preview_image.set_split(.5)
        except ValueError as error:
            w.statusBar().showMessage(f'The candidate image could not be compared: {error}', 6000)
        sync_compare()

    def candidate_failed(revision, kind, error):
        w.statusBar().showMessage('The candidate image could not be rendered: ' + str(error), 8000)
        sync_compare()
    w.compare_jobs = Jobs(candidate_done, candidate_failed)
    w.aux_jobs.append(w.compare_jobs)

    def candidate():
        nonlocal pending_candidate
        source = w.candidate
        if source is None or w.closing:
            return
        cancel_comparison()
        if w.preview_image.linear is None:
            if w.render_busy:
                pending_candidate = (w.render_job_id, w.revision, source)
                w.statusBar().showMessage('Waiting for the live image to compare the optimizer candidate.', 6000)
            else:
                w.statusBar().showMessage('Restart the live render, then choose Optimizer candidate again.', 6000)
            return
        from ..session import DocumentSession
        project = source[0].clone()
        project.preview = dict(w.p.preview)
        height, width = w.preview_image.linear.shape[:2]
        snapshot = DocumentSession(project).snapshot(calculation_only=True)
        gpu, scene = w.gpu, w.mesh_scene
        service = w.preview_service

        def work(cancel):
            frame, failed, reason = service.render(snapshot, width, height, 0, cancel, fast=True, gpu=gpu, scene=scene)
            return source, frame
        w.compare_jobs.submit(w.revision, 'candidate_image', work)
        w.statusBar().showMessage('Rendering the Optimizer candidate for comparison.', 4000)

    def live_finished(identity, revision, kind, status, result):
        nonlocal pending_candidate
        if pending_candidate is None or identity != pending_candidate[0]:
            return
        _, requested_revision, source = pending_candidate
        pending_candidate = None
        if w.closing or w.revision != requested_revision or w.candidate is not source:
            return
        if status == 'done' and w.preview_image.linear is not None:
            candidate()
        else:
            w.statusBar().showMessage('The live image did not finish. Restart rendering to compare the candidate.', 6000)

    # Jobs presents the finished live frame before this connection runs.
    w.comparison_connection = w.jobs.signals.terminal.connect(live_finished, Qt.QueuedConnection)

    def release():
        cancel_comparison()
        w.preview_image.set_comparison(None)
        sync_compare()

    def set_mode(mode):
        w.preview_image.set_compare_mode(mode)
        sync_compare()

    def sync_compare():
        held = w.preview_image.comparison is not None
        compare.setText('Comparing' if held else 'Compare')
        compare_menu.clear()
        compare_menu.addAction('Hold current image', hold)
        action = compare_menu.addAction('Optimizer candidate', candidate)
        action.setEnabled(w.candidate is not None)
        action.setToolTip('Render the candidate of the last search with the live image settings' if w.candidate is not None
                          else 'Run a search in the Optimizer to get a candidate.')
        compare_menu.addSeparator()
        for mode, title in (('wipe', 'Wipe'), ('side', 'Side by side')):
            item = compare_menu.addAction(title, lambda m=mode: set_mode(m))
            item.setCheckable(True)
            item.setChecked(w.preview_image.compare_mode == mode)
        compare_menu.addSeparator()
        action = compare_menu.addAction('Stop comparing', release)
        action.setEnabled(held or pending_candidate is not None or 'candidate_image' in w.compare_jobs.active)
    w.preview_image.comparisonDropped.connect(sync_compare)
    # The menu reflects the current candidate and mode each time it opens.
    compare_menu.aboutToShow.connect(sync_compare)
    sync_compare()
    w.preview_panel = body
    w.render_bundle = RenderBundle(w, header, body)
    w.render_header_row = w.render_bundle.header.layout()
    return w.render_bundle


def build_prescription(w):
    prescription = QWidget()
    pr = QVBoxLayout(prescription)
    pr.setContentsMargins(0, 0, 0, 0)
    pr.setSpacing(0)
    from .prescription import PrescriptionView
    w.table = PrescriptionView(w)
    specs = {i: NUMBER for i in (1, 2, 3, 5, 6, 7, 8, 9, 10, *range(12, 20))}
    specs[2] = CellSpec('number', minimum=0)
    specs[3] = CellSpec('number', minimum=.01)
    specs.update({0: CellSpec('enum', ('sphere', 'plane', 'asphere', 'cylinder', 'stop')),
                  4: CellSpec('enum', lambda: tuple(w.p.materials))})
    configure_table(w.table, specs)
    w.table_selection_pending = False

    def select_table_surface(*args):
        if w.loading or w.table_selection_pending:
            return
        w.table_selection_pending = True

        def sync():
            w.table_selection_pending = False
            if w.loading:
                return
            rows = sorted(i.row() for i in w.table.selectionModel().selectedRows())
            if rows:
                active = w.table.currentRow()
                selection = list(rows)
                active = active if active in selection else rows[0]
                if selection == w.lens_view.selection and active == w.lens_view.index and not w.sensor_selected:
                    return
                w.lens_view.selection = selection
                w.select_surface(active)
        QTimer.singleShot(0, sync)
    w.table.selectionModel().currentChanged.connect(select_table_surface)
    w.table.selectionModel().selectionChanged.connect(select_table_surface)
    w.table.cellClicked.connect(select_table_surface)
    w.table.cellDoubleClicked.connect(select_table_surface)
    pr.addWidget(w.table)
    w.prescription_panel = prescription
    return prescription


def install_window_menu(w, menu):
    c = w.commands
    manager = w.workspaces
    workspaces_menu = menu.addMenu('Workspaces')

    def fill_workspaces():
        workspaces_menu.clear()
        for index, name in enumerate(manager.names()):
            action = workspaces_menu.addAction(name, lambda n=name: w.switch_workspace(n))
            action.setCheckable(True)
            action.setChecked(index == manager.index)
            if index < 9:
                # The shortcut belongs to the workspace_N command; the menu only names it.
                action.setText(f'{name}\tCtrl+{index + 1}')
        workspaces_menu.addSeparator()
        workspaces_menu.addAction(c['next_workspace'])
        workspaces_menu.addAction(c['previous_workspace'])
        workspaces_menu.addAction(c['add_workspace'])
    workspaces_menu.aboutToShow.connect(fill_workspaces)
    menu.addAction(c['reset_layout'])
    menu.addAction(c['reset_workspaces'])
    menu.addSeparator()
    area = menu.addMenu('Area')
    for key in ('split_side', 'split_stacked', 'maximise_area', 'pop_out_area', 'close_area', None, 'undo_layout', 'redo_layout'):
        area.addSeparator() if key is None else area.addAction(c[key])
    menu.addSeparator()
    for key in ('library', 'open_history', 'export', 'bridge', 'readability', 'activity', 'help'):
        menu.addAction(c[key])
    menu.addSeparator()
    menu.addAction(c['shortcut_hints'])


def install_workspace_commands(w):
    c = w.commands
    manager = w.workspaces
    for number in range(1, 10):
        def switch(n=number):
            names = manager.names()
            if n <= len(names):
                w.switch_workspace(names[n - 1])
        c.add(f'workspace_{number}', f'Workspace {number}', switch, 'layout', f'Ctrl+{number}')
    # Named commands for the default workspaces, found by command search.
    from .areas.workspaces import DEFAULT_NAMES
    for name in DEFAULT_NAMES:
        c.add('workspace_' + name.lower(), name + ' workspace', lambda n=name: w.switch_workspace(n) if n in manager.names() else None, 'layout')
    c.add('next_workspace', 'Next workspace', lambda: manager.cycle(1), 'chevron', 'Ctrl+PgDown')
    c.add('previous_workspace', 'Previous workspace', lambda: manager.cycle(-1), 'chevron', 'Ctrl+PgUp')
    c.add('add_workspace', 'Duplicate workspace', lambda: manager.add('duplicate'), 'new')
    c.add('reset_workspaces', 'Reset all workspaces', w.reset_all_workspaces, 'refresh')
    c.add('split_side', 'Split side by side', lambda: manager.focused and manager.split(manager.focused, 'h'), 'split_h')
    c.add('split_stacked', 'Split stacked', lambda: manager.focused and manager.split(manager.focused, 'v'), 'split_v')
    c.add('maximise_area', 'Maximise area', lambda: manager.toggle_maximise(), 'maximise', 'Ctrl+Space')
    c.add('pop_out_area', 'Open area in window', lambda: manager.focused and manager.pop_out(manager.focused), 'pop_out')
    c.add('close_area', 'Close area', lambda: manager.focused and manager.close_area(manager.focused), 'close_area')
    c.add('undo_layout', 'Undo layout change', manager.undo_layout, 'undo')
    c.add('redo_layout', 'Redo layout change', manager.redo_layout, 'redo')
    c.add('open_history', 'History', lambda: w.open_global('history'), 'history')
    c.add('fit_image', 'Fit image', lambda: w.preview_image.fit(), 'fit', None)
    # Ctrl+Space works wherever focus is, including text fields of an area.
    c['maximise_area'].setShortcutContext(Qt.ApplicationShortcut)


def build_ui(w):
    from ..schematic import LensView
    w.ui_events = UiEvents(w)
    w.setMinimumSize(800, 560)
    w.sensor_selected = False
    w.lens_view = LensView()
    w.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1] / 'assets' / 'application.svg')))
    w.lens_view.selected.connect(w.select_surface)
    w.lens_view.gesture_started.connect(w.begin_interaction)
    w.lens_view.draft.connect(w.update_draft)
    w.lens_view.committed.connect(w.commit_interaction)
    w.lens_view.cancelled.connect(w.cancel_interaction)
    w.lens_view.message.connect(w.statusBar().showMessage)
    w.lens_view.command.connect(w.construct)
    w.lens_view.sensorSelected.connect(w.select_sensor)
    make_commands(w)
    w.lens_view.command_actions = w.commands
    from .shell import TopBar, LensStrip
    w.top_bar = TopBar(w)
    w.menu_bar = w.top_bar.menu_bar
    w.setMenuWidget(w.top_bar)
    menus = w.menus = {name: w.menu_bar.addMenu('&' + name) for name in MENU_ORDER}
    from .analysis_editor import AnalysisHub
    w.analysis_hub = AnalysisHub(w)

    def follow_field(source):
        if source != 'field':
            return
        rows = (getattr(w, 'analysis_result', None) or {}).get('rows') or []
        index = w.analysis_hub.field_index
        row = rows[index] if 0 <= index < len(rows) else None
        w.lens_view.set_field_overlay(None if row is None else (row['field_deg'], row.get('field_y_deg', 0.) or 0.))
    w.analysis_hub.changed.connect(follow_field)
    build_layout_bundle(w, menus)
    build_render_bundle(w)
    browser_panel = w.browser_panel = QWidget()
    browser_panel.setObjectName('browser_panel')
    bl = QVBoxLayout(browser_panel)
    bl.setContentsMargins(0, 0, 0, 0)
    bl.setSpacing(0)
    w.browser = LensBrowser(w)
    bl.addWidget(w.browser, 1)
    w.examples = QComboBox(browser_panel)
    w.examples.addItems(['Studio singlet', 'Achromatic doublet', 'Double Gauss study', 'Anamorphic study', 'Counterrotating anamorphic study', 'Zoom study'])
    w.examples.hide()
    make_properties(w)
    build_prescription(w)
    w.activity = Activity(w)
    w.statusBar().addPermanentWidget(w.activity)
    from .preview_tools import install
    install(w)
    finish_layout_header(w, menus)
    from .help import install_help_commands
    install_help_commands(w)
    from .editors import register_editors, build_bundles
    register_editors()
    build_bundles(w)
    root = QWidget()
    root.setObjectName('shell_root')
    root.setAttribute(Qt.WA_StyledBackground, True)
    root_layout = QVBoxLayout(root)
    root_layout.setContentsMargins(0, 0, 0, 0)
    root_layout.setSpacing(0)
    w.lens_strip = LensStrip(w)
    root_layout.addWidget(w.lens_strip)
    from .areas.workspaces import WorkspaceManager
    w.workspaces = WorkspaceManager(w, '--smoke' not in sys.argv)
    # A singleton may never be opened in this workspace. Keep its hidden
    # widgets owned even before the first area adopts them.
    for bundle in w.bundles.values():
        for widget in (bundle.header, bundle.body):
            if widget.parent() is None:
                widget.setParent(w.workspaces.parking)
    root_layout.addWidget(w.workspaces.view, 1)
    w.setCentralWidget(root)
    # Kept for the document list; the lens strip switcher is what users see.
    w.document_name = QLabel(w.p.name, w)
    w.document_name.hide()
    w.summary = QLabel(w)
    w.summary.hide()
    w.document_bar = QHBoxLayout()
    install_workspace_commands(w)
    fill_menus(w, menus)
    install_window_menu(w, menus['Window'])
    w.workspaces.listeners.append(w.top_bar.tabs.sync)
    w.workspaces.listeners.append(w.workspaces_changed)
    w.workspaces.startup(getattr(w, 'startup_workspace', None))
    w.top_bar.tabs.rebuild()
    # Fields made after the preview tools (lens strip, editors) get their F1 topics too.
    from .help import attach_help
    attach_help(w)
    from .dialogs import remember_geometry
    from PySide6.QtWidgets import QApplication
    remember_geometry(QApplication.instance())
    w.statusBar().showMessage('Ready', 3000)
