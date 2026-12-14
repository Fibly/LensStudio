"""Stable, dimensioned parameter choices shared by workbenches and sweeps."""

from .parameters import get, dimension, reference_key


def parameters(project):
    choices = []

    def add(label, ref):
        try:
            value = get(project, ref)
            quantity = dimension(ref)
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        independent = not any(
            reference_key(link["target"]) == reference_key(ref) for link in project.links
        ) and not any(
            rule.get("fixed") and reference_key(rule) == reference_key(ref)
            for rule in project.parameter_rules
        )
        unit = (
            "mm"
            if quantity == (1, 0)
            else "degrees"
            if quantity == (0, 1)
            else "factor"
            if quantity == (0, 0)
            else "mm^" + str(quantity[0])
        )
        choices.append(
            {"label": label, "reference": ref, "value": value, "dimension": unit, "independent": independent}
        )

    for prop, label in (("sensor_distance", "Sensor gap"), ("sensor_offset", "Focus offset"), ("sensor_width", "Sensor width"),
                        ("sensor_height", "Sensor height"), ("zoom", "Zoom"), ("focus_factor", "Focus factor")):
        add(label, {"property": prop})
    # Coefficients are stored by index; their labels use the polynomial power shown in Properties (A0 is A4).
    names = {"thickness": "following gap", "aperture": "clear radius", **{f"A{i}": f"A{4 + 2 * i}" for i in range(12)}}
    for index, s in enumerate(project.surfaces):
        for prop in ("radius", "thickness", "aperture", "conic", *[f"A{i}" for i in range(12)]):
            add(f"Surface {index + 1} · {names.get(prop, prop)}", {"surface_uid": s.uid, "property": prop})
        for prop in ("decenter", "tilt"):
            for axis in range(3):
                add(
                    f"Surface {index + 1} · {prop} {'XYZ'[axis]}",
                    {"surface_uid": s.uid, "property": prop, "axis": axis},
                )
    for a in project.assemblies:
        for prop in ("decenter", "tilt"):
            for axis in range(3):
                add(
                    f"{a['name']} · {prop} {'XYZ'[axis]}",
                    {"assembly": a["name"], "property": prop, "axis": axis},
                )
    for name in project.materials:
        if name != "Air":
            for prop in ("index", "dispersion"):
                add(f"{name} · {prop} offset", {"material": name, "property": prop})
    for name in project.motion.get("controls", {}):
        add(f"{name} · control factor", {"control": name, "property": "control"})
    return choices
