"""Render a longitudinal profile with direct access to sampled pairs."""

from bisect import bisect_left
from itertools import pairwise

from qgis.PyQt.QtCore import QPointF, QRectF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from qgis.PyQt.QtWidgets import QWidget

from .data import Export

SERIES = (
    ("Baseline design", "#175b9c", Qt.PenStyle.SolidLine, "baseline", "design_m"),
    ("Option design", "#9a3054", Qt.PenStyle.DashLine, "option", "design_m"),
    ("Baseline ground", "#656d30", Qt.PenStyle.SolidLine, "baseline", "ground_m"),
    ("Option ground", "#0e776c", Qt.PenStyle.DashLine, "option", "ground_m"),
)


class Profile(QWidget):
    """Plot canonical chainage and preserve gaps in the observed ground."""

    sample_chosen = pyqtSignal(int)

    def __init__(self, export: Export) -> None:
        super().__init__()
        self.setMinimumSize(410, 230)
        self.setToolTip("Click a station to select its nearest sample. Scroll to zoom around the pointer.")
        self.stations = [pair.station_m for pair in export.pairs]
        self.series = [[getattr(getattr(pair, role), attr) for pair in export.pairs] for _, _, _, role, attr in SERIES]
        levels = [level for series in self.series for level in series if level is not None]
        margin = max((max(levels) - min(levels)) * 0.1, 0.1)
        self.bottom, self.top = min(levels) - margin, max(levels) + margin
        self.window_start = float(export.metadata["window_start_m"])
        self.window_end = float(export.metadata["window_end_m"])
        self.domain = (
            (self.stations[0], self.stations[-1])
            if len(self.stations) > 1
            else (self.stations[0] - 1, self.stations[0] + 1)
        )
        self.left, self.right = self.domain
        self.selected = None

    def _area(self) -> QRectF:
        return QRectF(68, 42, self.width() - 88, self.height() - 94)

    def _x(self, station: float, area: QRectF) -> float:
        return area.left() + (station - self.left) * area.width() / (self.right - self.left)

    def _y(self, elevation: float, area: QRectF) -> float:
        return area.bottom() - (elevation - self.bottom) * area.height() / (self.top - self.bottom)

    def _station_at(self, x: float, area: QRectF) -> float:
        return self.left + (x - area.left()) * (self.right - self.left) / area.width()

    def select(self, index: int | None) -> None:
        """Display a linked selection, panning the chart when needed."""
        self.selected = index
        if index is not None and not self.left <= self.stations[index] <= self.right:
            self._view(self.stations[index], self.right - self.left, 0.5)
        self.update()

    def reset_view(self) -> None:
        """Restore the full sampled horizontal extent."""
        self.left, self.right = self.domain
        self.update()

    def _view(self, anchor: float, span: float, fraction: float) -> None:
        lower, upper = self.domain
        self.left = max(lower, min(upper - span, anchor - span * fraction))
        self.right = self.left + span
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw sample connectors, observed points and current selection."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#ffffff"))
        area = self._area()
        painter.fillRect(area, QColor("#f0f1f3"))
        left = max(area.left(), self._x(self.window_start, area))
        right = min(area.right(), self._x(self.window_end, area))
        if right > left:
            painter.fillRect(QRectF(left, area.top(), right - left, area.height()), QColor("#ffffff"))
        for index in range(5):
            fraction = index / 4
            x = area.left() + fraction * area.width()
            y = area.bottom() - fraction * area.height()
            painter.setPen(QColor("#d6dce2"))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            painter.setPen(QColor("#263341"))
            station = self.left + fraction * (self.right - self.left)
            elevation = self.bottom + fraction * (self.top - self.bottom)
            painter.drawText(
                QRectF(x - 42, area.bottom() + 5, 84, 18),
                Qt.AlignmentFlag.AlignCenter,
                f"{station:.2f}".rstrip("0").rstrip("."),
            )
            painter.drawText(
                QRectF(1, y - 9, 60, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{elevation:.2f}",
            )
        painter.drawText(QPointF(area.left(), area.top() - 6), "Elevation (m)")
        painter.drawText(
            QRectF(0, area.bottom() + 26, self.width(), 18),
            Qt.AlignmentFlag.AlignCenter,
            "Canonical baseline chainage (m)",
        )
        painter.save()
        painter.setClipRect(area.adjusted(-2, -2, 2, 2))
        for (_, color, style, _, _), levels in zip(SERIES, self.series, strict=True):
            painter.setPen(QPen(QColor(color), 1.8, style))
            points = [
                None if level is None else QPointF(self._x(station, area), self._y(level, area))
                for station, level in zip(self.stations, levels, strict=True)
            ]
            for a, b in pairwise(points):
                if a is not None and b is not None:
                    painter.drawLine(a, b)
            for point in points:
                if point is not None:
                    painter.drawEllipse(point, 2.0, 2.0)
        if self.selected is not None:
            painter.setPen(QPen(QColor("#273745"), 1.0, Qt.PenStyle.DotLine))
            x = self._x(self.stations[self.selected], area)
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
        painter.restore()
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Snap clicks within the chart to the nearest actual sample."""
        area = self._area()
        position = event.position() if hasattr(event, "position") else event.localPos()
        if event.button() != Qt.MouseButton.LeftButton or not area.contains(position):
            return
        station = self._station_at(position.x(), area)
        index = bisect_left(self.stations, station)
        candidates = range(max(0, index - 1), min(len(self.stations), index + 1))
        self.sample_chosen.emit(min(candidates, key=lambda candidate: abs(self.stations[candidate] - station)))

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Zoom horizontally around the mouse position."""
        area = self._area()
        if not area.contains(event.position()) or not event.angleDelta().y():
            event.ignore()
            return
        fraction = (event.position().x() - area.left()) / area.width()
        full = self.domain[1] - self.domain[0]
        factor = 0.8 if event.angleDelta().y() > 0 else 1.25
        span = min(full, max(min(full, 1.0), (self.right - self.left) * factor))
        self._view(self._station_at(event.position().x(), area), span, fraction)
        event.accept()
