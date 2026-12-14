"""Inspect a validated parameter graph with native selectable Qt scene items."""

import json
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsRectItem
from ..parameters import reference_key, get
from ..parameter_catalog import parameters
from .theme import COLORS


class DependencyGraph(QGraphicsView):
    def __init__(self, project):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setAccessibleName("Parameter dependency graph")
        self.setAccessibleDescription(
            "Independent inputs connect to expression targets from left to right. Select a node for its full reference and value. Control wheel zooms. The Relationships table provides keyboard-accessible data."
        )
        self.set_project(project)

    def set_project(self, project):
        scene = self.scene()
        scene.clear()
        nodes = {}
        edges = []
        targets = {reference_key(link["target"]): link for link in project.links}
        labels = {reference_key(p["reference"]): p["label"] for p in parameters(project)}

        def add(ref):
            nodes.setdefault(reference_key(ref), ref)

        for link in project.links:
            add(link["target"])
            for name, ref in link.get("inputs", {}).items():
                add(ref)
                edges.append((reference_key(ref), reference_key(link["target"]), name))
        if not nodes:
            scene.addText(
                "No linked parameters. Add expressions in Optimize → Parameter links."
            )
            return
        levels = {}

        def depth(key):
            if key not in levels:
                levels[key] = max([depth(source) + 1 for source, target, _ in edges if target == key] + [0])
            return levels[key]

        for key in nodes:
            depth(key)
        counts = {}
        positions = {}
        for key, ref in nodes.items():
            level = levels[key]
            row = counts.get(level, 0)
            counts[level] = row + 1
            positions[key] = QPointF(level * 330, row * 130)
            rect = QGraphicsRectItem(QRectF(0, 0, 265, 88))
            rect.setPos(positions[key])
            rect.setBrush(QColor(COLORS["surface.area"]))
            rect.setPen(QPen(QColor(COLORS["accent"] if key not in targets else COLORS["state.stale"]), 1.5))
            rect.setFlag(QGraphicsRectItem.ItemIsSelectable)
            value = get(project, ref)
            label = labels.get(key, json.dumps(ref))
            rect.setToolTip(
                json.dumps(
                    {
                        "reference": ref,
                        "value": value,
                        "expression": targets[key]["expression"] if key in targets else "Independent",
                    },
                    indent=2,
                )
            )
            scene.addItem(rect)
            text = scene.addText(label + f"\n{value:.12g}")
            text.setDefaultTextColor(QColor(COLORS["text.primary"]))
            text.setTextWidth(250)
            text.setPos(positions[key] + QPointF(6, 4))
            text.setParentItem(rect)
            text.setPos(6, 4)
        for source, target, name in edges:
            start = positions[source] + QPointF(265, 44)
            end = positions[target] + QPointF(0, 44)
            scene.addLine(start.x(), start.y(), end.x(), end.y(), QPen(QColor(COLORS["text.secondary"]), 1.5))
            scene.addPolygon(
                QPolygonF([end, end + QPointF(-9, -5), end + QPointF(-9, 5)]),
                QPen(QColor(COLORS["text.secondary"])),
                QColor(COLORS["text.secondary"]),
            )
            text = scene.addText(name)
            text.setDefaultTextColor(QColor(COLORS["text.secondary"]))
            text.setPos((start + end) * 0.5)
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-20, -20, 20, 20))
        self.fit_graph()

    def fit_graph(self):
        self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.scale(1.15 ** (event.angleDelta().y() / 120), 1.15 ** (event.angleDelta().y() / 120))
            event.accept()
        else:
            super().wheelEvent(event)
