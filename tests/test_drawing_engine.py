import pytest
import math
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

# Mock definitions replicating JS Drawing Engine behaviors for mathematical testing

class DrawingStyle:
    def __init__(self, color: str = "#2962ff", width: int = 2):
        self.color = color
        self.width = width
        self.line_style = "solid"
        self.opacity = 1.0
        self.font = "12px monospace"
        self.fill_color = "rgba(41, 98, 255, 0.1)"

class DrawingMetadata:
    def __init__(self):
        self.created_at = 123456789
        self.modified_at = 123456789
        self.visible = True
        self.locked = False
        self.z_index = 0
        self.group_id = None

class MockDrawing:
    def __init__(self, tool_type: str):
        self.id = "mock_id"
        self.type = tool_type
        self.style = DrawingStyle()
        self.metadata = DrawingMetadata()
        self.start_bar = 0.0
        self.start_price = 0.0
        self.end_bar = 0.0
        self.end_price = 0.0
        self.is_selected = False

    def initialize(self, bar: float, price: float):
        self.start_bar = bar
        self.start_price = price
        self.end_bar = bar
        self.end_price = price

    def move(self, delta_bar: float, delta_price: float):
        if self.metadata.locked:
            return
        self.start_bar += delta_bar
        self.start_price += delta_price
        self.end_bar += delta_bar
        self.end_price += delta_price

    def resize(self, handle_id: str, bar: float, price: float):
        if self.metadata.locked:
            return
        if handle_id == "start":
            self.start_bar = bar
            self.start_price = price
        elif handle_id == "end":
            self.end_bar = bar
            self.end_price = price

    def serialize(self) -> dict:
        return {
            "id": self.id,
            "type": self.type,
            "start_bar": self.start_bar,
            "start_price": self.start_price,
            "end_bar": self.end_bar,
            "end_price": self.end_price,
            "metadata_locked": self.metadata.locked
        }

    def deserialize(self, data: dict):
        self.id = data["id"]
        self.type = data["type"]
        self.start_bar = data["start_bar"]
        self.start_price = data["start_price"]
        self.end_bar = data["end_bar"]
        self.end_price = data["end_price"]
        self.metadata.locked = data["metadata_locked"]


# HitTesting Point-to-Segment Math Verification
def hit_test_trendline(px, py, x1, y1, x2, y2, threshold=6.0) -> bool:
    l2 = (x2 - x1)**2 + (y2 - y1)**2
    if l2 == 0:
        return math.sqrt((px - x1)**2 + (py - y1)**2) < threshold
    t = ((px - x1) * (x2 - x1) + (py - y1) * (y2 - y1)) / l2
    t = max(0.0, min(1.0, t))
    proj_x = x1 + t * (x2 - x1)
    proj_y = y1 + t * (y2 - y1)
    dist = math.sqrt((px - proj_x)**2 + (py - proj_y)**2)
    return dist < threshold


# Snapping logic calculation
def snap_coordinate(bar_index: float, price: float, bars: list, snapping_enabled=True) -> tuple[int, float]:
    if not snapping_enabled or not bars:
        return int(round(bar_index)), price
    idx = max(0, min(len(bars) - 1, int(round(bar_index))))
    bar = bars[idx]
    candidates = [bar["open"], bar["high"], bar["low"], bar["close"]]
    closest_price = min(candidates, key=lambda c: abs(price - c))
    return idx, closest_price


# Undo/Redo commands simulations
class AddDrawingCommand:
    def __init__(self, drawings_list, drawing):
        self.drawings = drawings_list
        self.drawing = drawing
    def execute(self):
        self.drawings.append(self.drawing)
    def undo(self):
        self.drawings.remove(self.drawing)


# --- UNIT TESTS ---

def test_hit_testing_math():
    # Linear Segment: (100, 100) -> (200, 200)
    x1, y1 = 100.0, 100.0
    x2, y2 = 200.0, 200.0

    # Point directly on the line
    assert hit_test_trendline(150.0, 150.0, x1, y1, x2, y2) is True
    
    # Point close to the line (within threshold 6px)
    assert hit_test_trendline(150.0, 153.0, x1, y1, x2, y2) is True

    # Point far from the line
    assert hit_test_trendline(150.0, 180.0, x1, y1, x2, y2) is False


def test_snapping_engine():
    bars = [
        {"open": 1.0810, "high": 1.0850, "low": 1.0800, "close": 1.0820},
        {"open": 1.0820, "high": 1.0890, "low": 1.0810, "close": 1.0860}
    ]

    # Closest to low (1.0800) of first bar
    idx, snapped_p = snap_coordinate(0.2, 1.0803, bars)
    assert idx == 0
    assert snapped_p == 1.0800

    # Closest to high (1.0890) of second bar
    idx2, snapped_p2 = snap_coordinate(0.9, 1.0885, bars)
    assert idx2 == 1
    assert snapped_p2 == 1.0890


def test_command_stack_undo_redo():
    drawings = []
    stack_undo = []
    
    # Create and add
    d = MockDrawing("trendline")
    cmd = AddDrawingCommand(drawings, d)
    
    # Execute command
    cmd.execute()
    stack_undo.append(cmd)
    assert len(drawings) == 1
    assert drawings[0] == d

    # Undo command
    undo_cmd = stack_undo.pop()
    undo_cmd.undo()
    assert len(drawings) == 0


def test_drawing_serialization_and_cloning():
    d = MockDrawing("rectangle")
    d.initialize(10, 1.0850)
    d.resize("end", 20, 1.0860)
    d.metadata.locked = True

    # Serialize
    payload = d.serialize()
    assert payload["type"] == "rectangle"
    assert payload["start_bar"] == 10
    assert payload["end_price"] == 1.0860
    assert payload["metadata_locked"] is True

    # Clone via deserialize
    clone = MockDrawing(payload["type"])
    clone.deserialize(payload)
    assert clone.start_bar == 10
    assert clone.end_price == 1.0860
    assert clone.metadata.locked is True


def test_styling_and_metadata_availability():
    d = MockDrawing("text")
    assert hasattr(d.style, "color")
    assert hasattr(d.style, "width")
    assert hasattr(d.style, "opacity")
    assert hasattr(d.style, "fill_color")
    
    assert hasattr(d.metadata, "created_at")
    assert hasattr(d.metadata, "z_index")
    assert hasattr(d.metadata, "locked")
