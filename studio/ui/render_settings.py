"""Structured, transactional controls for output size, preview scale and image sampling."""
from PySide6.QtCore import Qt
from .dialogs import delete_dialog
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QLabel,
                               QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ..render_settings import (MAX_DIMENSION, MAX_REFERENCE_SAMPLES, output_dimensions,
                               output_long_edge, preview_dimensions, preview_scale, reference_samples,
                               complete_frame_scene)


class RenderSettingsDialog(QDialog):
    def __init__(self, parent, project):
        super().__init__(parent)
        self.source = project.clone()
        self.controls = {}
        self.updating = False
        self.setWindowTitle('Render settings')
        self.setWindowModality(Qt.WindowModal)
        self.resize(520, 600)
        layout = QVBoxLayout(self)
        # Output size, preview scale and image sampling. Flare settings are beside
        # the flare image, and subject and lighting are in the inspector Scene tab.
        output = QWidget()
        output_layout = QVBoxLayout(output)
        layout.addWidget(self.scroll_page(output))
        form = self.group(output_layout, 'Output resolution')
        self.presets = QComboBox()
        self.presets.setToolTip('Pixels on the longer edge of the image; the other edge follows the sensor aspect ratio')
        self.presets.addItem('Custom', None)
        for edge in (1280, 1920, 2560, 3840):
            self.presets.addItem(f'{edge:,} px', edge)
        form.addRow('Resolution preset', self.presets)
        self.output_width = self.spin(16, MAX_DIMENSION)
        self.output_height = self.spin(16, MAX_DIMENSION)
        self.output_width.setAccessibleName('Output width in pixels')
        self.output_height.setAccessibleName('Output height in pixels')
        form.addRow('Width', self.output_width)
        form.addRow('Height', self.output_height)
        form.addRow(self.note('Width and height follow the physical sensor aspect ratio.'))
        form = self.group(output_layout, 'Live preview')
        self.scale = self.spin(1, 100, '%')
        self.scale.setValue(preview_scale(project))
        self.scale.setAccessibleName('Preview scale')
        self.controls['preview_scale'] = self.scale
        form.addRow('Scale', self.scale)
        self.summary = self.note('')
        form.addRow(self.summary)
        form.addRow(self.note('Exports use the full output resolution.'))
        form = self.group(output_layout, 'Reference image')
        self.samples = self.spin(1, MAX_REFERENCE_SAMPLES, '')
        self.samples.setValue(reference_samples(project))
        self.samples.setAccessibleName('Reference samples')
        self.controls['render_samples'] = self.samples
        form.addRow('Samples', self.samples)
        self.sample_note = self.note('')
        form.addRow(self.sample_note)
        if complete_frame_scene(project):
            form.labelForField(self.samples).hide()
            self.samples.hide()
        form = self.group(output_layout, 'GPU rendering')
        form.addRow(self.note('CUDA traces the lens and flares. OptiX accelerates scene intersections on RTX GPUs.'))
        output_layout.addStretch()
        self.initial_values = {key: control.currentData() if isinstance(control, QComboBox) else control.value()
                               for key, control in self.controls.items()}
        self.error = self.note('')
        self.error.setObjectName('render_settings_error')
        layout.addWidget(self.error)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.edge = output_long_edge(project)
        self.output_width.valueChanged.connect(lambda value: self.dimension_changed(value, project.sensor_width))
        self.output_height.valueChanged.connect(lambda value: self.dimension_changed(value, project.sensor_height))
        self.presets.currentIndexChanged.connect(self.choose_preset)
        self.scale.valueChanged.connect(self.update_summary)
        self.samples.valueChanged.connect(self.update_summary)
        self.update_summary()

    @staticmethod
    def scroll_page(widget):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(widget)
        return area

    @staticmethod
    def note(text):
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    @staticmethod
    def group(layout, title):
        from .kit import Section
        group = Section(title)
        layout.addWidget(group)
        return group.form

    @staticmethod
    def spin(minimum, maximum, suffix=' px'):
        control = QSpinBox()
        control.setRange(minimum, maximum)
        control.setSuffix(suffix)
        control.setGroupSeparatorShown(True)
        return control

    def dimension_changed(self, value, sensor_axis):
        if self.updating:
            return
        self.edge = round(value * max(self.source.sensor_width, self.source.sensor_height) / sensor_axis)
        self.update_summary()

    def choose_preset(self):
        if self.updating or self.presets.currentData() is None:
            return
        self.edge = self.presets.currentData()
        self.update_summary()

    def project(self):
        project = self.source.clone()
        project.preview['output_long_edge'] = self.edge
        for key, control in self.controls.items():
            value = control.currentData() if isinstance(control, QComboBox) else control.value()
            if key not in project.preview or value != self.initial_values[key]:
                project.preview[key] = value
        project.validate()
        return project

    def update_summary(self):
        self.updating = True
        try:
            project = self.source.clone()
            project.preview.update(output_long_edge=self.edge, preview_scale=self.scale.value(),
                                   render_samples=self.samples.value())
            width, height = output_dimensions(project)
            pw, ph = preview_dimensions(project)
            self.output_width.setValue(width)
            self.output_height.setValue(height)
            self.presets.setCurrentIndex(max(0, self.presets.findData(self.edge)))
            self.summary.setText(f'Output: {width:,} × {height:,} px\nPreview: {pw:,} × {ph:,} px')
            if complete_frame_scene(project):
                self.sample_note.setText('Fast and Final each render one complete frame across all wavelengths. '
                                         'Final uses more rays to resolve fine detail.')
            else:
                from ..render import balanced_sample_budget
                budget = balanced_sample_budget(project)
                self.sample_note.setText(f'{budget:,} samples complete all {len(project.wavelengths)} wavelengths. '
                                         'Imported subjects use Final quality.')
            self.error.clear()
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(True)
        except ValueError as error:
            self.error.setText(str(error))
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        finally:
            self.updating = False

    def accept(self):
        try:
            self.project()
        except ValueError as error:
            self.error.setText(str(error))
            return
        super().accept()


def edit_render_settings(parent, project):
    dialog = RenderSettingsDialog(parent, project)
    try:
        return dialog.project() if dialog.exec() == QDialog.Accepted else None
    finally:
        delete_dialog(dialog)


class RenderSection(QWidget):
    """Output resolution, preview scale and calculation devices in Properties > Render.

    Every change applies at once as one Undo step; width and height follow the
    sensor aspect ratio.
    """
    def __init__(self, window):
        super().__init__()
        from .kit import Section
        self.window = window
        self.updating = False
        layout = QVBoxLayout(self)
        from .theme import scaled
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(scaled(6))
        output = Section('Output')
        self.presets = QComboBox()
        self.presets.setToolTip('Pixels on the longer edge of the image; the other edge follows the sensor aspect ratio')
        self.presets.addItem('Custom', None)
        for edge in (1280, 1920, 2560, 3840):
            self.presets.addItem(f'{edge:,} px', edge)
        output.row('Resolution', self.presets)
        self.output_width = RenderSettingsDialog.spin(16, MAX_DIMENSION)
        self.output_height = RenderSettingsDialog.spin(16, MAX_DIMENSION)
        self.output_width.setAccessibleName('Output width in pixels')
        self.output_height.setAccessibleName('Output height in pixels')
        output.row('Width', self.output_width)
        output.row('Height', self.output_height, 'Width and height follow the sensor aspect ratio.')
        for control in (self.output_width, self.output_height):
            control.setKeyboardTracking(False)
        layout.addWidget(output)
        preview = Section('Preview')
        self.scale = RenderSettingsDialog.spin(1, 100, '%')
        self.scale.setKeyboardTracking(False)
        self.scale.setAccessibleName('Preview scale')
        preview.row('Scale', self.scale, 'Exports use the full output resolution.')
        self.summary = QLabel()
        self.summary.setObjectName('details')
        self.summary.setWordWrap(True)
        preview.add(self.summary)
        layout.addWidget(preview)
        devices = Section('GPU rendering')
        device_note = QLabel('CUDA traces lens paths. OptiX handles scene intersections.')
        device_note.setWordWrap(True)
        devices.add(device_note)
        layout.addWidget(devices)
        self.error = QLabel()
        self.error.setObjectName('error')
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        self.presets.activated.connect(self.choose_preset)
        self.output_width.valueChanged.connect(lambda value: self.dimension_changed(value, 'width'))
        self.output_height.valueChanged.connect(lambda value: self.dimension_changed(value, 'height'))
        self.scale.valueChanged.connect(lambda value: self.edit({'preview_scale': int(value)}))

    def edit(self, values):
        w = self.window
        if self.updating or w.loading:
            return
        p = w.p.clone()
        p.preview.update(values)
        try:
            p.validate()
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            self.sync()
            return
        self.error.hide()
        w.guard(lambda: w.commit(p, ('preview', *sorted(values))))

    def choose_preset(self, index):
        edge = self.presets.itemData(index)
        if edge is not None:
            self.edit({'output_long_edge': int(edge)})

    def dimension_changed(self, value, axis):
        p = self.window.p
        sensor = p.sensor_width if axis == 'width' else p.sensor_height
        edge = round(value * max(p.sensor_width, p.sensor_height) / sensor)
        self.edit({'output_long_edge': int(edge)})

    def sync(self):
        p = self.window.p
        self.updating = True
        try:
            width, height = output_dimensions(p)
            pw, ph = preview_dimensions(p)
            self.output_width.setValue(width)
            self.output_height.setValue(height)
            self.presets.setCurrentIndex(max(0, self.presets.findData(output_long_edge(p))))
            self.scale.setValue(preview_scale(p))
            self.summary.setText(f'Output {width:,} × {height:,} px · preview {pw:,} × {ph:,} px')
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
        finally:
            self.updating = False
