"""One QAction per command, shared by every command surface."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QLabel
from .icons import icon


# One plain sentence per command; the shortcut is appended to the tooltip.
DESCRIPTIONS = {
    'new': 'Start a new design from the saved startup file',
    'new_tab': 'Open the saved startup project in a new tab',
    'new_example': 'Choose a built-in lens example to use as a new design',
    'save_startup': 'Use this project and workspace layout for future launches and new designs',
    'load_startup': 'Replace the current project and workspace layout with the saved startup file',
    'reset_startup': 'Restore the factory project and workspace layout now and for future launches',
    'open': 'Choose a project or optical prescription to open',
    'save': 'Save changes to the current project file',
    'save_as': 'Save the project under a new name or in a different folder',
    'portable': 'Save the project and its external files together in one package',
    'library': 'Browse lens designs and reusable shapes',
    'export': 'Open the Export window to choose what to save and its format',
    'undo': 'Undo the last change to the design',
    'redo': 'Reapply the last undone change to the design',
    'cancel': 'Stop calculations running in the background',
    'search': 'Find and run a command by name',
    'duplicate': 'Copy the selected surfaces and place the copies after them',
    'delete': 'Remove the selected surfaces from the prescription',
    'group': 'Give the selected surfaces a shared group name',
    'ungroup': 'Remove group names from the selected surfaces',
    'reorder': 'Choose an insertion marker to move the selected surfaces within the prescription',
    'fit': 'Frame the whole system in the layout',
    'move': 'Move the selected element or assembly in the lens layout',
    'rotate': 'Rotate the selected element or assembly in the lens layout',
    'scale': 'Resize the selected element or assembly, including its internal spacing',
    'focus': 'Move the sensor to focus at the current subject distance',
    'aperture': 'Choose an f-number and add an aperture stop if needed',
    'analyze': 'Trace rays again to update spot diagrams and ray analysis results',
    'wave': 'Calculate the wavefront, PSF and MTF at one field point',
    'flare': 'Preview flare caused by reflections inside the lens',
    'show_image': 'Show the subject image in the preview',
    'reference_mode': 'Accumulate light samples to reduce image noise',
    'flare_run': 'Trace reflected light paths through the current lens',
    'fast_mode': 'Use an approximate image preview while editing',
    'restart': 'Clear the accumulated samples and start the image preview again',
    'save_image': 'Save the latest completed preview with the current desqueeze setting',
    'export_image': 'Render and save a complete Final image at the output resolution',
    'render_settings': 'Set output resolution, preview scale and lighting',
    'import_scene': 'Load a glTF subject into the preview scene',
    'compare': 'Compare the current design with the previous revision or candidate',
    'close_tab': 'Close the current document tab',
    'next_tab': 'Show the next document tab',
    'previous_tab': 'Show the previous document tab',
    'help': 'Search offline help for controls, workflows and optical terms',
    'materials': 'Search, compare and edit optical glass data',
    'settings': 'Set the object, fields, wavelengths and sampling used for analysis',
    'optimize': 'Adjust lens parameters with local least squares or Jitter search',
    'jitter': 'Open the Optimizer with Jitter search selected',
    'bridge': 'Set up the connection to Blender',
    'export_configs': 'Save a ZMX prescription for each zoom configuration, with a configuration table and glass catalog',
    'export_reports': 'Save analysis reports for every zoom configuration',
    'export_wave': 'Save PSF and MTF data from the current wave optics result',
    'save_shape': 'Save the selected surfaces as a reusable shape in the Library',
    'snapshot': 'Name and save a copy of the current design within this project',
    'restore_snapshot': 'Choose a saved snapshot to replace the current design',
    'readability': 'Change application settings and editor preferences',
    'editor_keys': 'Change layout editor keys and snapping settings',
    'insert_element': 'Add a glass element with two surfaces after the selection',
    'insert_sphere': 'Add a spherical surface after the selection',
    'insert_plane': 'Add a flat surface after the selection',
    'insert_asphere': 'Add an asphere after the selection',
    'insert_cylinder': 'Add a cylindrical surface after the selection',
    'insert_stop': 'Add a stop surface after the selection',
    'z_lock': 'Restrict lens movement to the optical axis',
    'set_stop': 'Use the selected surface as the aperture stop',
    'configurations': 'Set group positions for each zoom configuration',
    'focus_groups': 'Choose which surfaces move together when solving focus',
    'mechanisms': 'Link linear and rotary movement across lens assemblies',
    'barrel': 'Set the barrel and baffle geometry used to block stray light',
    'physical_settings': 'Choose physical effects and enter the optical data they require',
    'coating': 'Set how much light the selected surface reflects at each wavelength',
    'details': "Edit the design's source information and notes",
    'fit_chart': 'Resize the focus chart to fit within the sensor frame',
    'queue': 'Prepare render and export jobs and run them in sequence',
    'update_analyses': 'Recalculate the analyses shown in the current workspace',
    'polychromatic_spots': 'Compare ray spots across the selected fields and wavelengths',
    'ray_fans': 'Plot ray intercept errors across the pupil',
    'polychromatic_wave': 'Evaluate image contrast and the distribution of light around a point',
    'through_focus': 'Plot RMS spot radius as the sensor moves through focus',
    'relative_illumination': 'Compare illumination across the image with the center field',
    'system_report': 'Show first-order optical properties, including pupils and cardinal points',
    'constraints': 'Check the design against its manufacturing limits',
    'radiometry': 'Calculate sensor irradiance and, when sensor data is supplied, the expected signal',
    'bokeh': 'Inspect defocused point images at different positions in the frame',
    'focal_surface': 'Find the best sensor focus across the frame',
    'dashboard': 'Review pinned analysis values and compare them with targets',
    'sweeps': 'Vary a parameter over a range and compare the results',
    'analysis_runs': 'Review saved analysis runs with their settings and results',
    'storage': 'Review disk use and archive or restore saved analysis runs',
    'merit_editor': 'Set the optical goals and weights used during optimization',
    'parameter_bounds': 'Fix parameter values or set their allowed ranges for editing and calculations',
    'relationships': 'Set parameter values from expressions or other parameters',
    'constraint_profiles': 'Choose which manufacturing limits to apply to the design',
    'dependencies': 'Inspect parameter links and check manufacturing limits',
    'optimization_report': 'Review the results of the most recent optimization',
    'reference_manifest': 'Record sources and review status for reference lens prescriptions',
    'train_references': 'Build and save a lens shape model from reviewed reference prescriptions',
    'tolerance_workbench': 'Run sensitivity checks and Monte Carlo tolerance trials',
    'tolerance_editor': 'Define the manufacturing deviations and distributions used in tolerance trials',
    'tolerance_correlation': 'Define how manufacturing errors vary together in tolerance trials',
    'tolerance_run_settings': 'Set trial options and the sensor or group adjustments allowed during each trial',
    'alignment': 'Set surface and assembly decenter and tilt, and define which surfaces form rigid assemblies',
    'resume_tolerances': 'Continue Monte Carlo trials from a saved results file',
    'next_workspace': 'Switch to the next workspace in tab order',
    'previous_workspace': 'Switch to the previous workspace in tab order',
    'add_workspace': 'Copy the current workspace and switch to the copy',
    'reset_layout': 'Restore the default layout for the current workspace',
    'reset_workspaces': 'Restore factory workspaces and remove added workspaces',
    'split_side': 'Add a second area to the right of the active area',
    'split_stacked': 'Add a second area below the active area',
    'maximise_area': 'Show the active area at full workspace size or restore its previous size',
    'pop_out_area': 'Move the active area into a separate window',
    'close_area': 'Remove the active area from the workspace',
    'undo_layout': 'Restore the area layout before the last change',
    'redo_layout': 'Reapply the last undone area layout change',
    'open_history': 'Review saved analysis runs and comparisons',
    'activity': 'Review application messages and calculation errors',
    'workflow_guide': 'Open the user guide for a walkthrough of Lens Studio',
    'doctor': 'Run checks on the application files and calculation engines',
    'retry_gpu': 'Clear the saved CPU fallback so GPU checks run at the next launch',
    'export_diagnostics': 'Save a diagnostic archive with installation details and application logs',
}


class Commands:
    def __init__(self, window):
        self.window = window
        self.actions = {}

    def add(self, key, text, fn, glyph='settings', shortcut=None, description=None):
        action = QAction(icon(glyph), text, self.window)
        action.setObjectName('command_' + key)
        description = description or DESCRIPTIONS.get(key) or text.rstrip('…')
        shortcuts = [shortcut] if isinstance(shortcut, str) else list(shortcut or [])
        if shortcuts:
            action.setShortcuts([QKeySequence(value) for value in shortcuts])
            action.setShortcutContext(Qt.WindowShortcut)
        native = action.shortcut().toString(QKeySequence.NativeText)
        action.setToolTip(description + (f' ({native})' if native else ''))
        action.setStatusTip(description)
        action.triggered.connect(lambda checked=False: self.run(fn))
        self.window.addAction(action)
        self.actions[key] = action
        return action

    def run(self, fn):
        # A command acts on the value typed into a field, even before Enter.
        flush = getattr(self.window, 'flush_pending_edit', None)
        if flush is not None:
            flush()
        fn()

    def __getitem__(self, key):
        return self.actions[key]

    def search(self):
        dialog = CommandSearch(self, self.window)
        dialog.open()
        self.window.command_dialog = dialog
        dialog.search.setFocus()


class CommandSearch(QDialog):
    def __init__(self, commands, parent):
        super().__init__(parent)
        self.commands = commands
        self.setWindowTitle('Find a command')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModal)
        self.resize(600, 410)
        row = QVBoxLayout(self)
        row.setContentsMargins(16, 16, 16, 12)
        self.search = QLineEdit()
        self.search.setObjectName('command_search')
        self.search.setPlaceholderText('Search tools, analyses, workspaces…')
        self.search.setAccessibleName('Find a command')
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.setAccessibleName('Matching commands')
        self.list.setObjectName('command_list')
        row.addWidget(self.search)
        row.addWidget(self.list)
        self.instructions = 'Enter to run   ·   ↑ ↓ to select   ·   Escape to close'
        note = self.note = QLabel(self.instructions)
        note.setWordWrap(True)
        note.setObjectName('caption')
        row.addWidget(note)
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.execute)
        self.list.itemActivated.connect(lambda _: self.execute())
        self.list.currentItemChanged.connect(self.describe_command)
        self.filter('')

    def describe_command(self, item, previous):
        self.note.setText(item.toolTip() if item and item.toolTip() else self.instructions)

    def filter(self, value):
        words = value.lower().split()
        self.list.clear()
        for key, action in self.commands.actions.items():
            if key == 'search':
                continue
            text = action.text().replace('&', '')
            if all(word in (text + ' ' + action.toolTip()).lower() for word in words):
                shortcut = action.shortcut().toString(QKeySequence.NativeText)
                item = QListWidgetItem(action.icon(), text + ('     ' + shortcut if shortcut else ''))
                if not action.isEnabled():
                    reason=action.property('disabled_reason') or ('Select an optical surface' if key in ('delete','duplicate','group','coating','set_stop','ungroup','reorder') or key.startswith('insert_') else 'Calculate a current image first' if key=='save_image' else 'No history available' if key in ('undo','redo') else 'Unavailable in the current document state')
                    item.setText(item.text()+' · '+reason);item.setToolTip(reason)
                item.setData(Qt.UserRole, key)
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.note.setText('No matching commands. Try a shorter name or clear the search.')

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            step = -1 if event.key() == Qt.Key_Up else 1
            self.list.setCurrentRow(max(0, min(self.list.count()-1, self.list.currentRow()+step)))
            return
        super().keyPressEvent(event)

    def execute(self):
        item = self.list.currentItem()
        if item:
            action = self.commands[item.data(Qt.UserRole)]
            if not action.isEnabled():
                self.note.setText(item.toolTip())
                return
            self.accept()
            if action.isEnabled():
                action.trigger()
