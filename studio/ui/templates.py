"""New from example: choose a built-in example in a dialog instead of a picker in the browser."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from .controls import dialog_heading
from .dialogs import delete_dialog


def choose_template(window):
    from ..model import example
    names = [window.examples.itemText(i) for i in range(window.examples.count())]
    dialog = QDialog(window)
    dialog.setWindowTitle('New from example')
    dialog.resize(440, 438)
    layout = QVBoxLayout(dialog)
    dialog_heading(layout, 'New from example', 'Start with Studio singlet to see how one element bends light. Choose a study below and select Create.')
    purposes = {
        'Studio singlet': 'Change the focus or curvature',
        'Achromatic doublet': 'Compare focus across colors',
        'Double Gauss study': 'Explore a multi-element lens',
        'Anamorphic study': 'Inspect image squeeze',
        'Counterrotating anamorphic study': 'Explore linked rotation',
        'Zoom study': 'Change focal length',
    }
    choices = QListWidget()
    choices.setAccessibleName('Examples')
    for name in names:
        try:
            surfaces = len(example(name).surfaces)
            detail = ' · '.join(filter(None, (f'{surfaces} surfaces', purposes.get(name))))
        except Exception:
            detail = ''
        item = QListWidgetItem(name + (f'\n{detail}' if detail else ''))
        item.setData(Qt.UserRole, name)
        choices.addItem(item)
    current = names.index(window.examples.currentText()) if window.examples.currentText() in names else 0
    choices.setCurrentRow(current)
    layout.addWidget(choices, 1)
    note = QLabel('Create replaces this tab. To keep the current design open, choose File > Open new tab first. Validate examples before production use.')
    note.setObjectName('section_note')
    note.setWordWrap(True)
    layout.addWidget(note)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText('Create')
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    choices.itemDoubleClicked.connect(lambda _item: dialog.accept())
    layout.addWidget(buttons)
    try:
        if dialog.exec() and choices.currentItem() is not None:
            window.examples.setCurrentText(choices.currentItem().data(Qt.UserRole))
            window.new_from_example()
    finally:
        delete_dialog(dialog)
