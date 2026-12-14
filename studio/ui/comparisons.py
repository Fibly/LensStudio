"""Matched-scale image and optical inspection, with synchronized viewing."""

import numpy as np
from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QSlider
from ..schematic import LensView
from .image_view import ImageView


def show(window, result):
    from ..app import SpotView

    dialog = QDialog(window)
    dialog.setWindowTitle("Compare designs")
    dialog.resize(1200, 850)
    layout = QVBoxLayout(dialog)
    bar = QHBoxLayout()
    layout.addLayout(bar)
    synchronize = QCheckBox("Synchronize image zoom and pan")
    synchronize.setChecked(True)
    bar.addWidget(synchronize)
    wipe = QCheckBox("Comparison wipe")
    bar.addWidget(wipe)
    slider = QSlider(Qt.Horizontal)
    slider.setRange(0, 100)
    slider.setValue(50)
    slider.setAccessibleName("Image comparison wipe position")
    bar.addWidget(slider, 1)
    columns = QHBoxLayout()
    layout.addLayout(columns, 1)
    views = []
    images = []
    common_extent = max(
        [
            np.max(abs(points - points.mean(0)))
            for _, analysis, _ in result
            for points in analysis["spots"]
            if len(points)
        ]
        + [0.001]
    )
    for title, (project, analysis, render) in zip(("Before", "After / candidate"), result):
        column = QVBoxLayout()
        column.addWidget(QLabel(title))
        view = LensView()
        view.read_only = True
        view.set_project(project)
        views.append(view)
        column.addWidget(view)
        spot = SpotView()
        spot.result = analysis
        spot.shared_extent = common_extent
        column.addWidget(spot)
        preview = ImageView()
        preview.set_desqueeze(window.p.preview.get('desqueeze',1.))
        preview.show_array(render, exposure=result[-1][0].preview.get("exposure", 0))
        preview.badge = "8 reference samples · convergence unchecked"
        images.append(preview)
        column.addWidget(preview)
        column.addWidget(QLabel(f"EFL X/Y {analysis['efl_x_mm']:.4g} / {analysis['efl_y_mm']:.4g} mm"))
        columns.addLayout(column)
    for index, image in enumerate(images):
        image.viewChanged.connect(
            lambda state, i=index: images[1 - i].sync_view(state) if synchronize.isChecked() else None
        )
    slider.valueChanged.connect(lambda value: images[0].set_split(value / 100))
    slider.setEnabled(False)
    images[0].comparison_labels = ("Before", "After")
    images[0].splitChanged.connect(lambda split: (slider.blockSignals(True), slider.setValue(round(split * 100)), slider.blockSignals(False)))

    def toggle_wipe(checked):
        images[0].set_comparison(images[1].linear if checked else None)
        slider.setEnabled(checked)
    wipe.toggled.connect(toggle_wipe)

    def select(index):
        for view in views:
            view.index = min(index, len(view.p.surfaces) - 1)
            view.selection = [view.index]
            view.update()

    for view in views:
        view.selected.connect(select)

    def match_scale():
        # Both layouts use the same millimetres per pixel, so sizes compare directly.
        for view in views:
            view.fit_view()
        scale = min(view.view_scale for view in views if view.view_scale)
        for view in views:
            if view.view_scale:
                view.offset = QPointF(view.width() / 2, view.height() / 2) + (view.offset - QPointF(view.width() / 2, view.height() / 2)) * (scale / view.view_scale)
                view.view_scale = scale
                view.auto_fit = False
                view.update()
    QTimer.singleShot(0, match_scale)
    dialog.setAttribute(Qt.WA_DeleteOnClose);dialog.show();window.comparison_dialog=dialog
