"""Visible units, approximations, unsupported records and configuration review."""

from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QComboBox, QDialogButtonBox
from ..services.import_review import import_review, reviewed_project


class ImportReview(QDialog):
    def __init__(self, parent, result, accept):
        super().__init__(parent)
        self.setWindowTitle("Review imported prescription")
        self.resize(720, 580)
        self.result = result
        self.accept_project = accept
        review = import_review(result)
        layout = QVBoxLayout(self)
        label = QLabel(
            "Lengths: mm · angles: degrees · wavelengths: µm\nReview glass approximations, stop interpretation and unsupported source records before editing. All configurations and the source report are retained."
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        self.choice = QComboBox()
        self.choice.addItems([c["name"] for c in review["configurations"]])
        layout.addWidget(self.choice)
        from .json_tree import JsonTree
        text = JsonTree()
        text.set_data(review, expand=2)
        layout.addWidget(text)
        buttons = QDialogButtonBox(QDialogButtonBox.Open | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Open).setText("Open reviewed configuration")
        layout.addWidget(buttons)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.apply)
        if review["errors"]:
            buttons.button(QDialogButtonBox.Open).setEnabled(False)

    def apply(self):
        self.accept_project(reviewed_project(self.result, self.choice.currentIndex()))
        self.accept()
