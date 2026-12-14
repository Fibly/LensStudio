"""One Optimize window: local least squares and Jitter search as methods of the
same task, instead of two unrelated windows."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QTabWidget, QVBoxLayout

METHODS = ('Local least squares', 'Jitter search')


class OptimizeWindow(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.document_id = window.session.identity
        self.setWindowTitle('Optimize')
        self.setModal(False)
        self.resize(1080, 820)
        self.setMinimumSize(680, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setAccessibleName('Optimization method')
        layout.addWidget(self.tabs)
        self.pages = {}
        for method in METHODS:
            self.tabs.addTab(QDialog(), method)  # placeholder until the method is first opened
        # A tab change while the window is retired or emptied (index -1) builds nothing.
        self.tabs.currentChanged.connect(lambda index: self.page(METHODS[index]) if 0 <= index < len(METHODS) and self.isEnabled() else None)

    def page(self, method):
        if method not in self.pages:
            if method == 'Jitter search':
                from .jitter import JitterWorkbench
                page = JitterWorkbench(self.window)
            else:
                from .workbenches import StudyWorkbench
                page = StudyWorkbench(self.window)
            # The workbench becomes a page of this window rather than its own window.
            page.setWindowFlags(Qt.Widget)
            page.setMinimumWidth(0)
            page.setWindowTitle(method)  # the page heading names the method
            # Escape inside a page closes the Optimize window instead of hiding the page; embedded in
            # an area, the Optimizer stays open.
            page.rejected.connect(lambda p=page: (p.show(), self.reject() if self.isWindow() else None))
            # Pages built later fit a narrow area as the first one did.
            from .kit import allow_narrow, wrap_button_rows
            wrap_button_rows(page)
            allow_narrow(page)
            index = METHODS.index(method)
            self.tabs.blockSignals(True)
            placeholder = self.tabs.widget(index)
            self.tabs.removeTab(index)
            self.tabs.insertTab(index, page, method)
            if placeholder is not None:
                placeholder.deleteLater()
            self.tabs.setCurrentIndex(index)
            self.tabs.blockSignals(False)
            self.pages[method] = page
        return self.pages[method]

    def open_method(self, method, embedded=False):
        self.setMinimumWidth(0 if embedded else 680)
        page = self.page(method)
        self.tabs.setCurrentIndex(METHODS.index(method))
        page.show()
        if not embedded:
            self.show()
            self.raise_()
            self.activateWindow()
        return page


def show(window, method):
    current = getattr(window, 'optimize_window', None)
    if current is None or current.document_id != window.session.identity:
        if current is not None:
            current.close()
        current = window.optimize_window = OptimizeWindow(window)
    page = current.open_method(method)
    window.optimization_workbench = current.pages.get('Local least squares')
    window.jitter_workbench = current.pages.get('Jitter search')
    return page
