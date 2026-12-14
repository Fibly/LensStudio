"""Nonblocking job feedback and a bounded, expandable session log."""
import time
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel, QProgressBar, QPlainTextEdit
from .controls import tool

# User-facing names for background job kinds; internal identifiers never reach the UI.
KIND_LABELS = {
    'analysis': 'Ray analysis', 'wave': 'Wave optics', 'imaging_report': 'Imaging report',
    'export': 'Export', 'report-export': 'Export', 'flare': 'Flare', 'flare_fast': 'Flare',
    'flare_refine': 'Flare refinement', 'flare_physical': 'Flare calculation', 'bokeh': 'Bokeh',
    'focal_surface': 'Focal surface', 'motion_diagnostics': 'Motion check', 'comparison': 'Comparison',
    'optimize': 'Optimization', 'jitter': 'Jitter', 'focus_groups': 'Focus groups', 'scene': 'Subject import',
    'reference_training': 'Reference training', 'flare_inspection': 'Path inspection', 'doctor': 'Installation check',
    'batch': 'Batch analysis',
}


def notify_finished(widget, text):
    """Flash the taskbar when a long run ends while Lens Studio is in the background."""
    from PySide6.QtWidgets import QApplication, QWidget
    # Workbenches keep the main window in an attribute named window, so call the Qt method directly.
    if QApplication.activeWindow() is None:
        QApplication.alert(QWidget.window(widget))
    main = widget
    while main is not None and not hasattr(main, 'commands'):
        main = main.parentWidget()
    if main is not None:
        main.statusBar().showMessage(text)


def kind_label(kind):
    from ..jobs import base_kind
    base = base_kind(kind)
    return KIND_LABELS.get(base, base.replace('_', ' ').replace('-', ' ').capitalize())


class Activity(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 4, 0)
        layout.setSpacing(10)
        self.backend = QLabel()
        self.backend.setObjectName('muted')
        self.status = QLabel('Ready')
        self.status.setObjectName('muted')
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        from .theme import scaled
        self.progress.setFixedWidth(scaled(85))
        policy = self.progress.sizePolicy()
        policy.setRetainSizeWhenHidden(False)
        self.progress.setSizePolicy(policy)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        layout.addWidget(self.backend)
        layout.addWidget(self.progress)
        layout.addWidget(self.status)
        # Status line buttons fit the line height instead of being squeezed by it.
        from PySide6.QtCore import QSize
        from .theme import size
        # The status bar keeps a few pixels of its height for its own margins.
        side = size('status.height') - 6
        for key in ('cancel', 'activity'):
            button = tool(window.commands[key])
            button.setIconSize(QSize(scaled(14), scaled(14)))
            button.setFixedSize(side, side)
            button.setObjectName('status_button')
            # Mouse targets in the status line; Edit and Window menus reach the same commands.
            button.setFocusPolicy(Qt.NoFocus)
            layout.addWidget(button)
        self.log_view = QPlainTextEdit(self)
        self.log_view.hide()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(500)
        self.last_entry = None
        self.repeats = 0
        window.statusBar().messageChanged.connect(self.message)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.update_state)
        self.timer.start()
        self.last_backend = None
        self.update_state()

    def message(self, text):
        # Hover status tips and progress ticks are transient; only explicit
        # application messages belong in the log.
        if text and not getattr(self.window, '_transient_status', False):
            self.log(text)

    def log(self, text, level='info'):
        entry = ('Error: ' if level == 'error' else '') + text
        if entry == self.last_entry:
            self.repeats += 1
            block = self.log_view.document().lastBlock()
            cursor = QTextCursor(block)
            cursor.select(QTextCursor.BlockUnderCursor)
            cursor.insertText(('\n' if block.blockNumber() else '') + f'{self.stamp}  {entry} ({self.repeats + 1}x)')
            return
        self.last_entry, self.repeats = entry, 0
        self.stamp = time.strftime('%H:%M:%S')
        self.log_view.appendPlainText(f'{self.stamp}  {entry}')

    def update_state(self):
        w = self.window
        reason = getattr(w, 'backend_reason', '')
        self.backend.setText('CUDA' if w.gpu is not None else 'GPU unavailable')
        explain = ('CUDA renders lens paths and flares. OptiX traces scene geometry.'
                   if w.gpu is not None else 'Rendering requires an NVIDIA GPU. ' + (reason or ''))
        if w.p.analysis.get('backend') == 'cpu':
            explain += '\nOptical analysis uses the CPU.'
        self.backend.setToolTip(explain)
        if reason != self.last_backend:
            if reason:
                self.message('GPU unavailable: ' + reason)
            self.last_backend = reason
        kinds = [kind for kind in w.jobs.active if kind not in ('render', 'draft')]
        if kinds:
            labels = list(dict.fromkeys(kind_label(kind) for kind in kinds))
            self.status.setText(labels[0] + (f' and {len(labels) - 1} more' if len(labels) > 1 else ''))
            self.status.setToolTip('\n'.join(labels))
            self.progress.setRange(0, 0)
        elif w.interacting:
            self.status.setToolTip('')
            self.status.setText('Live draft')
            self.progress.setRange(0, 0)
        elif (w.p.preview['scene'] != 'Flare bench'
              and getattr(w, 'render_error_generation', None) == getattr(w, 'render_generation', 0)):
            self.status.setText('Preview failed')
            self.status.setToolTip(w.preview_status.text())
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        elif w.p.preview['scene'] == 'Flare bench':
            generation=getattr(w,'flare_generation',0)
            failed=getattr(w,'flare_error_generation',None)==generation
            stopped=getattr(w,'flare_stopped_generation',None)==generation
            complete=getattr(w,'flare_complete_generation',None)==generation
            self.status.setToolTip(w.preview_status.text() if failed else '')
            self.status.setText('Preview failed' if failed else 'Stopped' if stopped else 'Ready' if complete else 'Updating flare')
            self.progress.setRange(0,1 if failed or stopped or complete else 0)
            self.progress.setValue(1 if complete else 0)
        elif getattr(w, 'render_stopped_generation', None) == getattr(w, 'render_generation', 0):
            self.status.setText('Stopped')
            self.status.setToolTip(w.preview_status.text())
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        elif self.complete_frame_subject(w):
            generation=getattr(w,'render_generation',0)
            complete=getattr(w,'frame_complete_generation',None)==generation
            stopped=getattr(w,'render_stopped_generation',None)==generation
            self.status.setToolTip('')
            self.status.setText('Ready' if complete else 'Stopped' if stopped else 'Updating image')
            self.progress.setRange(0,1 if complete or stopped else 0)
            self.progress.setValue(1 if complete else 0)
        elif w.fast_mode:
            complete=w.fast_complete_generation==getattr(w,'render_generation',0) and w.sample>0
            self.status.setToolTip('')
            self.status.setText('Ready' if complete else 'Updating image')
            self.progress.setRange(0,1 if complete else 0);self.progress.setValue(1 if complete else 0)
        else:
            from ..render import balanced_sample_budget
            budget = balanced_sample_budget(w.p)
            self.status.setToolTip('')
            self.status.setText('Ready' if w.sample >= budget else f'Final · {w.sample} of {budget} samples')
            self.progress.setRange(0, budget)
            self.progress.setValue(w.sample)
        self.progress.setVisible(self.status.text() not in ('Ready', 'Preview failed', 'Stopped'))
        sync_image_progress(w)
        w.commands['cancel'].setEnabled(bool(w.jobs.active))
        # Layout history counts too, so Ctrl+Z over an area header stays available.
        w.update_undo_actions()
        w.commands['save_image'].setEnabled(w.save_image_button.isEnabled())

    @staticmethod
    def complete_frame_subject(w):
        from ..render_settings import complete_frame_scene
        return complete_frame_scene(w.p)


def sync_image_progress(w):
    """The Image area's own progress: Final refinement with Stop; hidden when idle."""
    strip = getattr(w, 'image_progress', None)
    if strip is None:
        return
    if getattr(w, 'render_paused_hidden', False) or w.fast_mode or w.p.preview['scene'] == 'Flare bench':
        strip.hide()
        return
    from ..render import balanced_sample_budget
    budget = balanced_sample_budget(w.p)
    stopped = getattr(w, 'render_stopped_generation', None) == getattr(w, 'render_generation', 0)
    failed = getattr(w, 'render_error_generation', None) == getattr(w, 'render_generation', 0)
    if stopped or failed or w.sample >= budget:
        strip.hide()
        return
    from ..render_settings import complete_frame_scene
    if complete_frame_scene(w.p):
        if getattr(w,'frame_complete_generation',None)==getattr(w,'render_generation',0):
            strip.hide()
        else:
            strip.set_progress('Final · calculating image…', None, None)
        return
    strip.set_progress(f'Final \u00b7 {w.sample} of {budget} samples', w.sample, budget)
