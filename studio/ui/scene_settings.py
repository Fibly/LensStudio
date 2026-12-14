"""Explicit glTF normalization with legacy 400 mm fitted appearance as default."""

from PySide6.QtWidgets import QDialog, QFormLayout, QComboBox, QCheckBox, QLabel, QDialogButtonBox
from .controls import numeric
from .dialogs import delete_dialog


def scene_options(parent, existing=None):
    existing = existing or {}
    dialog = QDialog(parent)
    dialog.setWindowTitle("Subject units and normalization")
    form = QFormLayout(dialog)
    mode = QComboBox()
    mode.addItem("Fit to physical extent", "fit")
    mode.addItem("Preserve source dimensions", "preserve")
    mode.setCurrentIndex(1 if existing.get("mode") == "preserve" else 0)
    form.addRow("Scale policy", mode)
    unit = QComboBox()
    for caption, value in (("mm", "mm"), ("cm", "cm"), ("m", "m"), ("µm", "um")):
        unit.addItem(caption, value)
    # glTF 2.0 stores distances in metres.
    unit.setCurrentIndex(max(unit.findData(existing.get("source_unit", "m")), 0))
    form.addRow("Source unit", unit)
    center = QCheckBox("Center geometry on the subject origin")
    center.setChecked(existing.get("center", True))
    form.addRow(center)
    extent = numeric(0.001, 1e9, " mm")
    extent.setValue(existing.get("extent_mm", 400.0))
    form.addRow("Fitted maximum extent", extent)
    scale = numeric(0.000001, 1e6, "")
    scale.setValue(existing.get("scale", 1.0))
    form.addRow("Additional scale", scale)
    offsets = []
    for axis, value in zip("XYZ", existing.get("translation_mm", [0, 0, 0])):
        spin = numeric(-1e9, 1e9, " mm")
        spin.setValue(value)
        offsets.append(spin)
        form.addRow("Translation " + axis, spin)
    label = QLabel(
        "Existing projects retain centered geometry fitted to 400 mm. Preserved dimensions use the selected source unit."
    )
    label.setWordWrap(True)
    form.addRow(label)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    form.addRow(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    try:
        if not dialog.exec():
            return None
        return {
            "mode": mode.currentData(),
            "source_unit": unit.currentData(),
            "center": center.isChecked(),
            "extent_mm": extent.value(),
            "scale": scale.value(),
            "translation_mm": [v.value() for v in offsets],
        }
    finally:
        delete_dialog(dialog)
