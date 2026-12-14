"""The Lens Studio icon set: SVG files drawn on 16 and 20 px grids, coloured from the theme.

Each icon is drawn by an icon engine at the exact device size requested, so it stays sharp at
every interface and display scale. Strokes take the `icon` token; disabled icons take
`text.muted`, so high contrast reaches the icons too.

From 18 logical px the 20 px grid is used: `name.20.svg` when the icon has one, otherwise the
16 px drawing with its stroke reduced so lines stay 1.5 px wide.
"""
import re
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt, QByteArray, QRectF, QSize
from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

FOLDER = Path(__file__).resolve().parents[1] / 'assets' / 'icons'
_COLOUR = re.compile(r'(stroke|fill)="#[0-9a-fA-F]{6}"')
_STROKE = re.compile(r'stroke-width="([0-9.]+)"')


def source(name, grid=16):
    if grid == 20 and (FOLDER / (name + '.20.svg')).exists():
        return (FOLDER / (name + '.20.svg')).read_text(encoding='utf8')
    text = (FOLDER / (name + '.svg')).read_text(encoding='utf8')
    if grid == 20:
        # Drawn at 20 px, a 16 px icon keeps 1.5 px lines.
        text = _STROKE.sub(lambda m: f'stroke-width="{float(m.group(1)) * 16 / 20:g}"', text)
    return text


def tinted(name, colour, grid=16):
    return _COLOUR.sub(lambda m: f'{m.group(1)}="{colour}"', source(name, grid))


def grid_for(size):
    """The grid an icon is drawn on at a logical size."""
    return 20 if min(size.width(), size.height()) >= 18 else 16


class SvgIconEngine(QIconEngine):
    def __init__(self, name):
        super().__init__()
        self.name = name

    def renderer(self, mode, size=None, state=QIcon.Off):
        from .theme import TOKENS
        if size is None:
            size = QSize(16, 16)
        if mode == QIcon.Disabled:
            colour = TOKENS['text.muted']
        elif state == QIcon.On:
            colour = TOKENS['accent']
        else:
            colour = TOKENS.get('icon', TOKENS['text.secondary'])
        return _renderer(self.name, colour, grid_for(size))

    def paint(self, painter, rect, mode, state):
        self.renderer(mode, rect.size(), state).render(painter, QRectF(rect))

    def pixmap(self, size, mode, state):
        return self.scaledPixmap(size, mode, state, 1.)

    def scaledPixmap(self, size, mode, state, scale):
        pixmap = QPixmap(QSize(max(1, round(size.width() * scale)), max(1, round(size.height() * scale))))
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        self.renderer(mode, size, state).render(painter, QRectF(pixmap.rect()))
        painter.end()
        pixmap.setDevicePixelRatio(scale)
        return pixmap

    def actualSize(self, size, mode, state):
        return size

    def clone(self):
        return SvgIconEngine(self.name)

    def key(self):
        return 'lensstudio-svg'


@lru_cache(maxsize=512)
def _renderer(name, colour, grid=16):
    return QSvgRenderer(QByteArray(tinted(name, colour, grid).encode('utf8')))


@lru_cache(maxsize=128)
def icon(name):
    return QIcon(SvgIconEngine(name))


def refresh():
    """Drop cached renderers after a contrast change; icons repaint with the new colours."""
    _renderer.cache_clear()
