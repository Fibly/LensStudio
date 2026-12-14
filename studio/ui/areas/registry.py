"""Editor types that areas can show.

An editor type builds a Bundle: a header widget for the area header and a
body widget for the area content. Singleton editors build one bundle per main
window and move it to the area that shows it; other areas of that type show a
placeholder. Instance editors build a bundle per area.
"""
from dataclasses import dataclass, field
from typing import Callable, Optional
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout


GROUPS = ('Lens', 'Image', 'Measure', 'Improve')


class Bundle:
    """Header and body of an editor. Subclasses override the state hooks."""
    def __init__(self, header=None, body=None):
        self.header = header if header is not None else QWidget()
        self.body = body if body is not None else QWidget()
        if self.header.layout() is None:
            row = QHBoxLayout(self.header)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
        if self.body.layout() is None:
            column = QVBoxLayout(self.body)
            column.setContentsMargins(0, 0, 0, 0)
        self.area = None

    # State saved with the workspace for this area.
    def save_state(self):
        return {}

    def restore_state(self, state):
        pass

    def shown(self, area):
        """The bundle is now in `area`, which is visible."""
        self.area = area

    def hidden(self):
        self.area = None

    def release(self):
        """An instance bundle's area was removed; stop its work."""

    def status(self):
        """(text, kind) for the area header badge: kind is updating, stale or failed."""
        return '', ''


@dataclass
class EditorType:
    key: str
    title: str
    icon: str
    group: str
    build: Callable  # build(window) for singletons, build(window, state) for instances
    singleton: bool = True
    description: str = ''
    # Optional per-area controls placed before the bundle header: area_controls(window, area) -> QWidget
    area_controls: Optional[Callable] = None
    # Which singleton bundle an area shows, from its state (for editors with several bodies).
    bundle_key: Optional[Callable] = None
    order: int = 0
    keys: tuple = field(default_factory=tuple)

    def content_key(self, state):
        return self.bundle_key(state) if self.bundle_key else self.key


REGISTRY = {}


def register(editor):
    REGISTRY[editor.key] = editor
    return editor


def ordered():
    return sorted(REGISTRY.values(), key=lambda e: (GROUPS.index(e.group) if e.group in GROUPS else 9, e.order, e.title))
