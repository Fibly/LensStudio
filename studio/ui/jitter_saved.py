"""Readable recent-run picker, including candidates that still need validation."""
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHeaderView,
                              QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                              QFileDialog)

from ..jitter_saved import load_saved_run, recent_saved_runs
from ..jitter_search import engine_identity


class SavedRunsDialog(QDialog):
    def __init__(self, parent, root):
        super().__init__(parent)
        self.setWindowTitle('Saved Jitter runs')
        self.resize(920, 550)
        self.setMinimumSize(650, 420)
        self.root = root
        self.engine_id = engine_identity()
        self.runs = recent_saved_runs(root)
        self.action = None
        self.selected_run = None
        self.selected_candidate = None
        layout = QVBoxLayout(self)
        note = QLabel('Resume run continues a saved search with its original settings and remaining budget. '
                      'Use candidate as new start opens a separate document where you can prepare a fresh run.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName('Saved Jitter runs')
        self.table.setHorizontalHeaderLabels(['Design', 'Saved', 'Candidate', 'Evaluations', 'Time left'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in ((1, 150), (2, 100), (3, 110), (4, 85)):
            self.table.setColumnWidth(column, width)
        self.table.itemSelectionChanged.connect(self.select_run)
        layout.addWidget(self.table, 1)
        self.candidate_picker = QComboBox()
        self.candidate_picker.setAccessibleName('Saved candidate')
        self.candidate_picker.currentIndexChanged.connect(self.select_candidate)
        layout.addWidget(self.candidate_picker)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.details)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.browse_button = QPushButton('Browse…')
        self.browse_button.clicked.connect(self.browse)
        self.resume_button = QPushButton('Resume run')
        self.resume_button.setToolTip('Restore the original design in a separate document if needed, '
                                      'then continue the same run with its remaining budget.')
        self.resume_button.clicked.connect(lambda: self.choose('resume'))
        self.start_button = QPushButton('Use candidate as new start')
        self.start_button.setToolTip('Open the chosen design and its settings in a new document. '
                                    'Choose a budget, then Start new run. New validation is required.')
        self.start_button.clicked.connect(lambda: self.choose('start'))
        close = QPushButton('Close')
        close.clicked.connect(self.reject)
        from .kit import flow_row
        # Keep every action reachable in compact windows and at larger UI scales.
        for button in (self.browse_button, self.resume_button, self.start_button, close):
            button.setAutoDefault(False)
        layout.addWidget(flow_row(self.browse_button, self.resume_button, self.start_button, close))
        self.populate()

    def populate(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.runs))
        for row, saved in enumerate(self.runs):
            cp = saved.checkpoint
            _, seconds = saved.remaining
            total = saved.request.get('settings', {}).get('evaluations', '-')
            # A finished result has no time left to resume; only paused checkpoints do.
            finished = 'report' in saved.data and saved.data['report'].get('status') != 'cancelled'
            try:
                stamp = datetime.fromtimestamp(saved.path.stat().st_mtime).strftime('%b %d, %H:%M')
            except OSError:
                stamp = '-'
            values = (saved.name, stamp,
                      'Verified' if saved.candidate_options[0]['verified'] else 'Unverified',
                      f'{cp.get("evaluations", 0)} / {total}', 'Finished' if finished else f'{seconds:.1f} s')
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(saved.path))
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        if self.runs:
            self.table.selectRow(0)
            self.select_run()
        else:
            self.details.setText('No saved runs yet. Browse for a checkpoint or exported Jitter results.')
            self.resume_button.setEnabled(False)
            self.start_button.setEnabled(False)

    def select_run(self):
        row = self.table.currentRow()
        if not 0 <= row < len(self.runs):
            return
        self.selected_run = self.runs[row]
        self.candidate_picker.blockSignals(True)
        self.candidate_picker.clear()
        for candidate in self.selected_run.candidate_options:
            text = candidate['label'] + (' · verified' if candidate.get('verified') else ' · unverified')
            if isinstance(candidate.get('merit'), (int, float)):
                text += f' · merit {candidate["merit"]:.6g}'
            self.candidate_picker.addItem(text, candidate)
        self.candidate_picker.blockSignals(False)
        self.select_candidate()
        problem = self.selected_run.resume_problem(self.engine_id)
        self.resume_button.setEnabled(problem is None)
        self.resume_button.setToolTip(problem or 'Continue the saved search and validation with its original settings.')
        for button, primary in ((self.resume_button, problem is None), (self.start_button, problem is not None)):
            button.setDefault(primary)
            button.setObjectName('primary' if primary else '')
            button.style().unpolish(button)
            button.style().polish(button)
        evaluations, seconds = self.selected_run.remaining
        self.details.setText(problem or f'Ready to resume · {evaluations} evaluations and {seconds:.1f} s remaining. '
                             'The original settings are restored. Its starting document opens separately if needed.')

    def select_candidate(self, index=0):
        self.selected_candidate = self.candidate_picker.currentData()
        self.start_button.setEnabled(self.selected_candidate is not None)

    def choose(self, action):
        if self.selected_run is None or action == 'start' and self.selected_candidate is None:
            return
        if action == 'resume' and self.selected_run.resume_problem(self.engine_id):
            return
        self.action = action
        self.accept()

    def add_path(self, path):
        saved = load_saved_run(path)
        self.runs = [saved, *[r for r in self.runs if r.path != saved.path]]
        self.populate()
        self.message.clear()

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open Jitter checkpoint or results',
                                             str(self.root / 'jitter-checkpoints'), 'JSON (*.json)')
        if path:
            try:
                self.add_path(path)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError) as error:
                self.message.setText('Could not open this saved run: ' + str(error))
