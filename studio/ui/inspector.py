"""Contextual surface and assembly geometry and precise mechanism authoring."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QComboBox,
    QLabel,
    QSlider,
)
from .controls import numeric
from .kit import Section


def extend_surface_inspector(window, form, layout):
    w = window
    w.surface_form = form
    w.surface_type = QComboBox()
    w.surface_type.addItems(["sphere", "plane", "asphere", "cylinder", "stop"])
    w.surface_type.currentTextChanged.connect(lambda value: w.edit_surface("kind", value))
    form.insertRow(0, "Type", w.surface_type)
    w.conic = numeric(-1e300, 1e300, "", step=.01, default=0.)
    w.conic.valueChanged.connect(lambda value: w.edit_surface("conic", value))
    form.addRow("Conic", w.conic)
    w.cylinder_axis = numeric(-360, 360, "°")
    w.cylinder_axis.valueChanged.connect(lambda value: w.edit_surface("angle", value))
    form.addRow("Cylinder axis", w.cylinder_axis)
    w.coating_stack = QComboBox()
    w.coating_stack.currentTextChanged.connect(lambda value: w.edit_surface("coating", value))
    form.addRow("Coating stack", w.coating_stack)
    w.coating_note = QLabel("Define coating stacks in Properties > Physics > Physical models.")
    w.coating_note.setObjectName("section_note")
    w.coating_note.setWordWrap(True)
    form.addRow(w.coating_note)
    pose = w.pose_group = Section("Pose")
    pose_form = pose.form
    w.pose_numbers = {}
    for key, suffix in [("decenter", " mm"), ("tilt", "°")]:
        for axis, label in enumerate("XYZ"):
            number = numeric(-1e6, 1e6, suffix, default=0.)
            number.setAccessibleName(f"{key.title()} {label}")
            number.valueChanged.connect(lambda value, k=key, a=axis: w.edit_surface_pose(k, a, value))
            pose_form.addRow(f"{key.title()} {label}", number)
            w.pose_numbers[key, axis] = number
    layout.addWidget(pose)
    w.assembly_pose = Section("Assembly pose")
    assembly_form = w.assembly_pose.form
    w.assembly_numbers = {}
    w.active_assembly = None
    for key, suffix in [("decenter", " mm"), ("tilt", "°")]:
        for axis, label in enumerate("XYZ"):
            number = numeric(-1e6, 1e6, suffix)
            number.setAccessibleName(f"Assembly {key} {label}")

            def edit(value, k=key, a=axis):
                if w.loading or not w.active_assembly:
                    return
                from ..parameters import put

                q = w.p.clone()
                put(q, {"assembly": w.active_assembly, "property": k, "axis": a}, value)
                w.guard(lambda: w.commit(q))

            number.valueChanged.connect(edit)
            assembly_form.addRow(f"{key.title()} {label}", number)
            w.assembly_numbers[key, axis] = number
    w.assembly_pose.hide()
    layout.addWidget(w.assembly_pose)
    # A collapsed section holds the coefficients; a checkable group box read as "enable aspheres".
    coefficients = Section("Asphere coefficients", collapsed=True)
    disclosure = w.coefficient_disclosure = coefficients.button
    disclosure.setToolTip("Show A4 to A26 (mm powers)")
    coefficient_form = coefficients.form
    w.coefficient_numbers = {}
    for index in range(12):
        order = 4 + 2 * index
        # Coefficients shrink by roughly three decades per order; the step follows.
        number = numeric(-1e100, 1e100, f" mm^{1 - order}", step=10.0 ** (-(5 + 3 * index)), adaptive=True, default=0.)
        number.setVisible(False)
        number.setAccessibleName(f"Asphere A{order}")
        number.valueChanged.connect(lambda value, i=index: w.edit_coefficient(i, value))
        coefficient_form.addRow(f"A{order}", number)
        w.coefficient_numbers[index] = number

    def toggle(checked):
        for index, number in w.coefficient_numbers.items():
            number.setVisible(checked)
            coefficient_form.labelForField(number).setVisible(checked)

    toggle(False)
    coefficients.toggled.connect(toggle)
    w.coefficient_group = coefficients
    layout.addWidget(coefficients)
    w.linked_parameters = QLabel()
    w.linked_parameters.setWordWrap(True)
    w.linked_parameters.setObjectName("details")
    form.addRow(w.linked_parameters)


def sync_surface_inspector(w, surface, project=None):
    if not hasattr(w, "surface_type"):
        return
    p = w.p if project is None else project
    # Surface fields are disabled while the sensor is selected.
    scope = not getattr(w, "sensor_selected", False)
    w.selection_group.setEnabled(scope)
    w.pose_group.setEnabled(scope)
    w.surface_type.setCurrentText(surface.kind)
    w.conic.setValue(surface.conic)
    w.cylinder_axis.setValue(surface.angle)
    w.cylinder_axis.setEnabled(surface.kind == "cylinder")
    # Fields appear only where they apply.
    w.surface_form.setRowVisible(w.cylinder_axis, surface.kind == "cylinder")
    coatings = bool(p.coatings) or bool(surface.coating)
    w.surface_form.setRowVisible(w.coating_stack, coatings)
    w.surface_form.setRowVisible(w.coating_note, not coatings)
    # The conic shapes spheres and cylinders too, so it is editable for every curved type.
    w.conic.setEnabled(surface.kind in ("sphere", "asphere", "cylinder"))
    names = ["", *p.coatings]
    if surface.coating and surface.coating not in names:
        names.append(surface.coating)
    if [w.coating_stack.itemText(i) for i in range(w.coating_stack.count())] != names:
        w.coating_stack.clear()
        w.coating_stack.addItems(names)
    index = w.coating_stack.findText(surface.coating or "")
    w.coating_stack.setCurrentIndex(max(0, index))
    if surface.coating and surface.coating not in p.coatings:
        w.coating_stack.setToolTip(f"Coating stack {surface.coating} is not defined in this project")
    for (key, axis), number in w.pose_numbers.items():
        number.setValue(getattr(surface, key)[axis])
    w.coefficient_group.setEnabled(scope and surface.kind == "asphere")
    w.coefficient_disclosure.setEnabled(scope and surface.kind == "asphere")
    for index, number in w.coefficient_numbers.items():
        number.setValue(surface.coefficients[index])
    unbounded = getattr(surface, "aperture_unbounded", False)
    w.aperture.setEnabled(not unbounded)
    if w.aperture.property("base_tip") is None:
        w.aperture.setProperty("base_tip", w.aperture.toolTip())
    w.aperture.setProperty("base_tip", "Unbounded imported surface: the clear radius has no effect. Clear the flag in the prescription to edit it." if unbounded else "Clear radius (mm)")
    links = [link for link in p.links if link["target"].get("surface_uid") == surface.uid]
    # Linked targets are read-only; typing into them would be overwritten by the link.
    fields = {"radius": w.radius, "thickness": w.spacing, "aperture": w.aperture, "conic": w.conic, "angle": w.cylinder_axis}
    for (key, axis), number in w.pose_numbers.items():
        fields[f"{key}:{axis}"] = number
    for index, number in w.coefficient_numbers.items():
        fields[f"A{index}"] = number
    linked = {}
    for link in links:
        target = link["target"]
        name = target["property"] + (f":{target.get('axis', 0)}" if target["property"] in ("decenter", "tilt") else "")
        linked[name] = link["expression"]
    for name, field in fields.items():
        if field.property("base_tip") is None:
            field.setProperty("base_tip", field.toolTip())
        field.setReadOnly(name in linked)
        field.setToolTip(f"Linked: {linked[name]}" if name in linked else field.property("base_tip"))
    w.linked_parameters.setText(
        "\n".join(f"{link['target']['property']} = {link['expression']}" for link in links)
        or "No linked parameters on this surface"
    )
    members = {p.surfaces[index].uid for index in w.lens_view.selection if index < len(p.surfaces)}
    assembly = next((a for a in p.assemblies if set(a["surfaces"]) == members), None)
    w.active_assembly = assembly["name"] if assembly else None
    w.assembly_pose.setVisible(assembly is not None)
    if assembly:
        w.selection_group.setTitle("Assembly · " + assembly["name"])
        for (key, axis), number in w.assembly_numbers.items():
            number.setValue(assembly.get(key, [0.0, 0.0, 0.0])[axis])


def rebuild_motion_controls(w, controls):
    while w.mechanism_form.rowCount():
        w.mechanism_form.removeRow(0)
    w.motion_sliders = {}
    w.motion_numbers = {}
    w.motion_values = {}
    for name, control in controls.items():
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        column.addLayout(row)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 1000)
        slider.setAccessibleName(control.get("label", name) + " factor")
        slider.valueChanged.connect(lambda value, n=name: w.motion_changed(n, value))
        from .controls import SliderGesture
        SliderGesture(w, slider)
        number = numeric(0, 1, "")
        number.setMinimumWidth(90)
        number.setAccessibleName(control.get("label", name) + " precise factor")
        number.valueChanged.connect(lambda value, n=name: w.set_motion_factor(n, value))
        row.addWidget(slider, 1)
        row.addWidget(number)
        value_label = QLabel()
        value_label.setWordWrap(True)
        value_label.setObjectName("muted")
        column.addWidget(value_label)
        w.mechanism_form.addRow(control.get("label", name), box)
        w.motion_sliders[name] = slider
        w.motion_numbers[name] = number
        w.motion_values[name] = value_label


def sync_motion_values(w, controls):
    from ..motion import law_value

    for name, control in controls.items():
        slider = w.motion_sliders[name]
        slider.blockSignals(True)
        slider.setValue(round(control["value"] * 1000))
        slider.blockSignals(False)
        number = w.motion_numbers[name]
        number.blockSignals(True)
        number.setValue(control["value"])
        number.blockSignals(False)
        values = []
        for law in w.p.motion.get("laws", []):
            if law["control"] == name:
                values.append(
                    f"{law.get('name', name)}: {law_value(w.p, law):.12g} "
                    + ("deg" if law.get("type") == "rotation" else "mm")
                )
        w.motion_values[name].setText(" · ".join(values) or "Normalized factor")
