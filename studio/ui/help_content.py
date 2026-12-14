"""Offline illustrated Help, with fitted images and readable local guide links."""
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal, Qt
from PySide6.QtGui import QDesktopServices, QImage, QPixmap, QTextCursor, QTextDocument
from PySide6.QtWidgets import QDialog, QLabel, QScrollArea, QTextBrowser, QVBoxLayout

VISUAL_ROOT = Path(__file__).resolve().parents[1] / 'assets' / 'help'


class HelpBrowser(QTextBrowser):
    topicRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_document = None
        self.history = []
        self.history_index = -1
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setAccessibleName('Help text and illustrations')
        self.anchorClicked.connect(self.open_link)
        self.image_fit_timer = QTimer(self)
        self.image_fit_timer.setSingleShot(True)
        self.image_fit_timer.timeout.connect(self.fit_images)

    def setHtml(self, text):
        super().setHtml(text)
        self.image_fit_timer.start(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.image_fit_timer.start(0)

    def fit_images(self):
        """Change image layout only; preserve intrinsic aspect ratio and text."""
        document = self.document()
        available = max(1, self.viewport().width() - 2 * document.documentMargin() - 16)
        images = []
        block = document.begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if fragment.isValid() and fragment.charFormat().isImageFormat():
                    fmt = fragment.charFormat().toImageFormat()
                    image = document.resource(QTextDocument.ImageResource, QUrl(fmt.name()))
                    if isinstance(image, QPixmap):
                        image = image.toImage()
                    if isinstance(image, QImage) and not image.isNull():
                        width = min(image.width(), available)
                        height = width * image.height() / image.width()
                        if abs(fmt.width() - width) > .5 or abs(fmt.height() - height) > .5:
                            fmt.setWidth(width)
                            fmt.setHeight(height)
                            images.append((fragment.position(), fragment.length(), fmt))
                iterator += 1
            block = block.next()
        for position, length, fmt in images:
            cursor = QTextCursor(document)
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.KeepAnchor)
            cursor.setCharFormat(fmt)

    def show_markdown(self, path, *, remember=True):
        path = Path(path).resolve()
        text = path.read_text(encoding='utf8')
        self.current_document = path
        if remember:
            self.history = self.history[:self.history_index + 1]
            self.history.append(path)
            self.history_index = len(self.history) - 1
        self.setSearchPaths([str(path.parent)])
        self.document().setBaseUrl(QUrl.fromLocalFile(str(path.parent) + '/'))
        super().setMarkdown(text)
        self.image_fit_timer.start(0)

    def go_back(self):
        if self.history_index > 0:
            self.history_index -= 1
            self.show_markdown(self.history[self.history_index], remember=False)

    def open_link(self, url):
        if url.scheme() == 'help':
            self.topicRequested.emit(url.path())
            return
        if url.fragment() and not url.path():
            self.scrollToAnchor(url.fragment())
            return
        resolved = self.document().baseUrl().resolved(url)
        if resolved.isLocalFile():
            path = Path(resolved.toLocalFile())
            if path.suffix.lower() == '.md' and path.is_file():
                self.show_markdown(path)
                if resolved.fragment():
                    self.scrollToAnchor(resolved.fragment())
                return
            if path.suffix.lower() in ('.png', '.svg', '.jpg', '.jpeg') and path.is_file():
                self.show_visual(path)
                return
        QDesktopServices.openUrl(resolved)

    def show_visual(self, path):
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WA_DontShowOnScreen, self.window().testAttribute(Qt.WA_DontShowOnScreen))
        dialog.setWindowTitle('Illustration · ' + Path(path).stem.replace('-', ' '))
        dialog.resize(1000, 720)
        layout = QVBoxLayout(dialog)
        area = QScrollArea()
        label = QLabel()
        label.setPixmap(pixmap)
        label.setAlignment(Qt.AlignCenter)
        label.setAccessibleName(Path(path).stem.replace('-', ' '))
        area.setWidget(label)
        layout.addWidget(area)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()

