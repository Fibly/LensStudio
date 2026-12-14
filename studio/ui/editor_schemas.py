"""Typed UI descriptions for the existing transactional project editors."""
from .controls import CellSpec, NUMBER, INTEGER
from PySide6.QtCore import Qt


def enumeration(*values, empty=False, captions=()):
    return CellSpec('enum', values, allow_empty=empty, captions=captions)


def schemas(title, headers, parent):
    materials = lambda: tuple(parent.p.materials) if hasattr(parent, 'p') else ()
    groups = lambda: tuple(dict.fromkeys(s.group for s in parent.p.surfaces if s.group)) if hasattr(parent, 'p') else ()
    def value(index, column=0):
        return str(index.siblingAtColumn(column).data(Qt.EditRole) or '')
    if title == 'Glass catalog':
        return {1: enumeration('constant', 'cauchy', 'sellmeier', 'schott'),
                3: CellSpec('number', minimum=.000001), 4: CellSpec('number', minimum=.000001)}
    if title == 'Zoom configurations':
        return {i: CellSpec('number', minimum=0, maximum=1) if i == 1 else NUMBER for i in range(1, len(headers))}
    if title == 'Merit function':
        from ..imaging_editors import OPERANDS
        return {0: enumeration(*OPERANDS.values()),
                1: NUMBER, 2: CellSpec('number', minimum=0), 3: CellSpec('number', minimum=1e-12),
                4: enumeration('equal', 'min', 'max'), 5: NUMBER, 6: enumeration('tangential', 'sagittal','xx','xy','yx','yy')}
    if title == 'Review real-lens references':
        return {3: enumeration('yes', 'no'), 4: enumeration('yes', 'no')}
    if title == 'Alignment and rigid assemblies':
        return {0: enumeration('Surface', 'Assembly'), **{i: NUMBER for i in range(3, len(headers))}}
    if title == 'Manufacturing tolerances':
        return {0: enumeration('radius', 'thickness', 'index', 'dispersion', 'decenter', 'tilt','angle','control','focus_factor', captions=(('focus_factor', 'Focus factor'),)), 1: INTEGER,
                2: CellSpec('enum', materials, allow_empty=True), 3: CellSpec(),
                4: enumeration('0', '1', '2'), 5: NUMBER, 6: NUMBER, 7: enumeration('uniform', 'normal')}
    if title == 'Tolerance trials and compensators':
        def trials(index):
            if index.column() == 0:
                return enumeration('Sensor gap', 'Group position')
            kind = value(index).strip().lower()
            if index.column() == 1:
                return CellSpec('enum', groups, allow_empty=True) if kind == 'group position' else CellSpec(allow_empty=True)
            if index.column() == 4:
                return INTEGER
            return CellSpec('number', allow_empty=True)
        return trials
    # Other engineering forms use numeric columns where their initial values are numeric.
    return None
