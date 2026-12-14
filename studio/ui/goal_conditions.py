"""Form for the conditions a Jitter goal applies to and its metric settings.

Replaces the raw JSON editor. Options this form does not show are kept as they
were, so older documents keep every setting."""
import math
from pathlib import Path
from .dialogs import delete_dialog

from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLineEdit, QComboBox,
                               QHBoxLayout, QPushButton, QFileDialog, QDialogButtonBox, QLabel, QWidget)

from ..jitter_registry import GOALS
from .controls import integer, numeric

CORE = ('type', 'target', 'limits', 'relation', 'weight', 'tolerance', 'reduction')
IMAGE_MATCH = ('bokeh_image_mse', 'image_mse', 'flare_image_mse')


def parse_numbers(text, name):
    values = []
    for part in text.replace(';', ',').split(','):
        part = part.strip()
        if not part:
            continue
        if part.lower() in ('inf', 'infinity') and name == 'Subject distances':
            values.append('infinity')
            continue
        try:
            values.append(float(part))
        except ValueError:
            raise ValueError(f'{name}: "{part}" is not a number') from None
    return values


def parse_pairs(text, name):
    pairs = []
    for part in text.split(';'):
        part = part.strip()
        if not part:
            continue
        values = [v for v in part.replace(':', ',').split(',') if v.strip()]
        try:
            pair = [float(v) for v in values]
        except ValueError:
            raise ValueError(f'{name}: "{part}" is not a pair of numbers') from None
        if len(pair) != 2:
            raise ValueError(f'{name}: enter X, Y pairs separated by semicolons')
        pairs.append(pair)
    return pairs


def parse_controls(text):
    controls = {}
    for part in text.split(';'):
        if not part.strip():
            continue
        name, sep, values = part.partition(':')
        if not sep or not name.strip():
            raise ValueError('Controls: enter name: value, value; name: value')
        controls[name.strip()] = [float(v) if _is_number(v) else v.strip() for v in values.split(',') if v.strip()]
    return controls


def _is_number(text):
    try:
        float(text)
    except ValueError:
        return False
    return True


def format_controls(controls):
    return '; '.join(f"{name}: {', '.join(f'{v:.15g}' if isinstance(v, (int, float)) else str(v) for v in values)}" for name, values in (controls or {}).items())


def format_numbers(values):
    return ', '.join('infinity' if v == 'infinity' or (isinstance(v, float) and math.isinf(v)) else f'{v:.15g}' for v in values or [])


def format_pairs(values):
    return '; '.join(f'{x:.15g}, {y:.15g}' for x, y in values or [])


class GoalConditions(QDialog):
    def __init__(self, parent, goal):
        super().__init__(parent)
        self.goal = goal
        kind = goal['type']
        info = GOALS.get(kind, {'label': kind, 'family': ''})
        self.setWindowTitle('Goal conditions')
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(info['label']))
        selector = goal.get('selector', {})

        from .kit import Section
        group = Section('Applies to')
        form = group.form
        hint = 'Leave empty to use every condition in the Conditions tab.'
        self.selector = {}
        for key, label, text, placeholder in [
                ('fields', 'Fields (°)', format_pairs(selector.get('fields')), 'X, Y; X, Y'),
                ('wavelengths', 'Wavelengths (µm)', format_numbers(selector.get('wavelengths')), 'All'),
                ('distances', 'Subject distances (mm)', format_numbers(selector.get('distances')), 'All, or infinity'),
                ('zooms', 'Zoom positions', format_numbers(selector.get('zooms')), 'All'),
                ('source_directions', 'Light directions', format_pairs(selector.get('source_directions')), 'X, Y; X, Y')]:
            edit = QLineEdit(text)
            edit.setPlaceholderText(placeholder)
            edit.setToolTip(hint)
            form.addRow(label, edit)
            self.selector[key] = edit
        layout.addWidget(group)

        self.options = {}
        family = info['family']
        group = Section('Metric settings')
        form = group.form
        if kind == 'mtf':
            self.options['frequency'] = numeric(.1, 1e4, ' cycles/mm', 4)
            self.options['frequency'].setValue(float(goal.get('frequency', 30.)))
            form.addRow('Frequency', self.options['frequency'])
            axis = QComboBox()
            axis.addItem('Tangential', 'tangential')
            axis.addItem('Sagittal', 'sagittal')
            axis.setCurrentIndex(max(0, axis.findData(goal.get('axis', 'tangential'))))
            self.options['axis'] = axis
            form.addRow('Direction', axis)
        if family == 'wave' or kind == 'bokeh_image_mse':
            self.options['pixels'] = integer(16, 1024)
            self.options['pixels'].setValue(int(goal.get('pixels', 65 if family == 'wave' else 64)))
            form.addRow('Pupil samples' if family == 'wave' else 'Image pixels', self.options['pixels'])
        if kind == 'bokeh_encircled_energy':
            self.options['radius_mm'] = numeric(1e-6, 1e3, ' mm', 6)
            self.options['radius_mm'].setValue(float(goal.get('radius_mm', .05)))
            form.addRow('Radius', self.options['radius_mm'])
        if kind == 'bokeh_image_mse':
            bounds = goal.get('bounds_mm') or []
            self.options['bounds_mm'] = QLineEdit(format_numbers(bounds))
            self.options['bounds_mm'].setPlaceholderText('X min, X max, Y min, Y max')
            form.addRow('Image bounds (mm)', self.options['bounds_mm'])
        if family == 'flare' or kind == 'image_mse':
            for key, label, default in [('width', 'Image width (px)', 128), ('height', 'Image height (px)', 72)]:
                self.options[key] = integer(8, 4096)
                self.options[key].setValue(int(goal.get(key, default)))
                form.addRow(label, self.options[key])
        if kind == 'image_mse':
            self.options['samples'] = integer(1, 100000)
            self.options['samples'].setValue(int(goal.get('samples', 48)))
            form.addRow('Samples', self.options['samples'])
        if family == 'flare' and kind != 'flare_image_mse':
            path = goal.get('path')
            self.options['path'] = QLineEdit(' · '.join(str(v + 1) for v in path) if path else '')
            self.options['path'].setPlaceholderText('All reflection paths')
            self.options['path'].setToolTip('Surface numbers of one reflection path, as listed under Properties > Flare, for example 4 · 2.')
            form.addRow('Reflection path', self.options['path'])
        if kind in IMAGE_MATCH:
            spectral = QComboBox()
            spectral.addItem('All selected wavelengths', 'polychromatic')
            spectral.addItem('One wavelength per condition', 'monochromatic')
            spectral.setCurrentIndex(max(0, spectral.findData(goal.get('spectral_mode', 'polychromatic'))))
            self.options['spectral_mode'] = spectral
            form.addRow('Spectrum', spectral)
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            self.options['reference_image'] = QLineEdit(goal.get('reference_image', ''))
            self.options['reference_image'].setPlaceholderText('Raw linear .npy image')
            browse = QPushButton('Browse…')
            browse.clicked.connect(self.browse)
            line.addWidget(self.options['reference_image'], 1)
            line.addWidget(browse)
            form.addRow('Reference image', row)
        if kind == 'tolerance_robustness':
            self.options['trials'] = integer(4, 10000)
            self.options['trials'].setValue(int(goal.get('trials', 8)))
            form.addRow('Trials', self.options['trials'])
            form.addRow('', QLabel('Perturbations use the tolerance variables of the design.'))
        if form.rowCount():
            layout.addWidget(group)

        self.message = QLabel()
        self.message.setObjectName('error')
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.result_goal = None

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Reference image', self.options['reference_image'].text(), 'NumPy array (*.npy)')
        if path:
            self.options['reference_image'].setText(path)

    def collect(self):
        goal = {k: v for k, v in self.goal.items() if k != 'selector'}
        selector = {k: v for k, v in self.goal.get('selector', {}).items() if k not in self.selector}
        names = {'fields': 'Fields', 'wavelengths': 'Wavelengths', 'distances': 'Subject distances', 'zooms': 'Zoom positions', 'source_directions': 'Light directions'}
        for key, edit in self.selector.items():
            text = edit.text().strip()
            if text:
                selector[key] = (parse_pairs if key in ('fields', 'source_directions') else parse_numbers)(text, names[key])
        if selector:
            goal['selector'] = selector
        for key, control in self.options.items():
            if isinstance(control, QComboBox):
                goal[key] = control.currentData()
            elif isinstance(control, QLineEdit):
                text = control.text().strip()
                if key == 'path':
                    if text:
                        try:
                            goal[key] = [int(v) - 1 for v in text.replace('·', ',').split(',') if v.strip()]
                        except ValueError:
                            raise ValueError('Reflection path: enter surface numbers such as 4 · 2') from None
                    else:
                        goal.pop(key, None)
                elif key == 'bounds_mm':
                    bounds = parse_numbers(text, 'Image bounds')
                    if len(bounds) != 4:
                        raise ValueError('Image bounds: enter X min, X max, Y min, Y max')
                    goal[key] = bounds
                elif key == 'reference_image':
                    if text and Path(text).suffix.lower() != '.npy':
                        raise ValueError('Reference image must be a raw linear .npy file')
                    if text != self.goal.get('reference_image', ''):
                        goal.pop('reference_sha256', None)
                    goal[key] = text
            else:
                value = control.value()
                goal[key] = int(value) if key in ('pixels', 'width', 'height', 'samples', 'trials') else float(value)
        return goal

    def accept(self):
        try:
            self.result_goal = self.collect()
        except ValueError as error:
            self.message.setText(str(error))
            self.message.show()
            return
        super().accept()


def edit_goal(parent, goal):
    """Return the edited goal, or None when the form was cancelled."""
    dialog = GoalConditions(parent, goal)
    try:
        return dialog.result_goal if dialog.exec() == QDialog.Accepted else None
    finally:
        delete_dialog(dialog)
