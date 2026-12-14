"""Build the Windows multi-resolution icon from the original vector artwork."""
import io
import os
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt, QBuffer, QIODevice
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication
from PIL import Image

app = QApplication([])
assets = Path(__file__).resolve().parents[1] / 'studio' / 'assets'
renderer = QSvgRenderer(str(assets / 'application.svg'))
if not renderer.isValid():
    raise SystemExit('Invalid application icon SVG')
canvas = QImage(256, 256, QImage.Format_ARGB32)
canvas.fill(Qt.transparent)
painter = QPainter(canvas)
renderer.render(painter)
painter.end()
buffer = QBuffer()
buffer.open(QIODevice.WriteOnly)
canvas.save(buffer, 'PNG')
Image.open(io.BytesIO(bytes(buffer.data()))).save(assets / 'application.ico', sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
print(assets / 'application.ico')
