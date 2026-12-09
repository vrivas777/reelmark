"""A single annotation stroke (pen, line, arrow, shape, text)."""

from dataclasses import dataclass, field
from typing import List, Tuple

from reelmark.constants import DEFAULT_ANNOTATION_COLOR


@dataclass
class Stroke:
    """One drawn mark, in normalized image coordinates."""

    tool: str = "Brush"
    color: str = DEFAULT_ANNOTATION_COLOR
    width: float = 0.004  # fraction of the image width
    points: List[Tuple[float, float]] = field(default_factory=list)
    text: str = ""

    def bounds(self) -> Tuple[float, float, float, float]:
        if not self.points:
            return (0.0, 0.0, 0.0, 0.0)
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        return (min(xs), min(ys), max(xs), max(ys))

    def hits(self, x: float, y: float, radius: float) -> bool:
        """True when (x, y) is within `radius` of the stroke."""
        if self.tool == "Text":
            left, top, right, bottom = self.bounds()
            return (left - radius) <= x <= (right + 0.12) and (top - 0.05) <= y <= (bottom + radius)
        if len(self.points) == 1:
            point = self.points[0]
            return (point[0] - x) ** 2 + (point[1] - y) ** 2 <= radius * radius

        if self.tool in ("Rectangle", "Ellipse"):
            left, top, right, bottom = self.bounds()
            near_x = (left - radius) <= x <= (right + radius)
            near_y = (top - radius) <= y <= (bottom + radius)
            on_edge = (
                abs(x - left) <= radius
                or abs(x - right) <= radius
                or abs(y - top) <= radius
                or abs(y - bottom) <= radius
            )
            return near_x and near_y and on_edge

        for index in range(len(self.points) - 1):
            if _distance_to_segment(x, y, self.points[index], self.points[index + 1]) <= radius:
                return True
        return False

    def to_dict(self) -> dict:
        return {
            "tool": self.tool,
            "color": self.color,
            "width": self.width,
            "points": [list(point) for point in self.points],
            "text": self.text,
        }

    @staticmethod
    def from_dict(data: dict) -> "Stroke":
        return Stroke(
            tool=data.get("tool", "Brush"),
            color=data.get("color", DEFAULT_ANNOTATION_COLOR),
            width=float(data.get("width", 0.004)),
            points=[tuple(point) for point in data.get("points", [])],
            text=data.get("text", ""),
        )


def _distance_to_segment(x: float, y: float, start, end) -> float:
    """Shortest distance from a point to a line segment."""
    x1, y1 = start
    x2, y2 = end
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    px, py = x1 + t * dx, y1 + t * dy
    return ((x - px) ** 2 + (y - py) ** 2) ** 0.5
