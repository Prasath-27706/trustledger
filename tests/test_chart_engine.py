import pytest
import math

class ViewportModel:
    def __init__(self):
        self.center_bar = 0.0
        self.center_price = 1.0850
        self.pixels_per_bar = 16.0
        self.pixels_per_price = 10000.0
        self.chart_width = 800
        self.chart_height = 450
        self.right_axis_width = 70
        self.bottom_axis_height = 25

    @property
    def plot_width(self):
        return self.chart_width - self.right_axis_width

    @property
    def plot_height(self):
        return self.chart_height - self.bottom_axis_height

    def bar_to_x(self, bar_index: float) -> float:
        center_x = self.plot_width / 2.0
        return center_x + (bar_index - self.center_bar) * self.pixels_per_bar

    def x_to_bar(self, x: float) -> float:
        center_x = self.plot_width / 2.0
        return self.center_bar + (x - center_x) / self.pixels_per_bar

    def price_to_y(self, price: float) -> float:
        center_y = self.plot_height / 2.0
        return center_y - (price - self.center_price) * self.pixels_per_price

    def y_to_price(self, y: float) -> float:
        center_y = self.plot_height / 2.0
        return self.center_price - (y - center_y) / self.pixels_per_price

    def screen_to_chart(self, x: float, y: float) -> tuple[float, float]:
        return self.x_to_bar(x), self.y_to_price(y)

    def chart_to_screen(self, bar: float, price: float) -> tuple[float, float]:
        return self.bar_to_x(bar), self.price_to_y(price)

    def get_visible_range(self) -> tuple[float, float]:
        start_bar = self.x_to_bar(0)
        end_bar = self.x_to_bar(self.plot_width)
        return start_bar, end_bar

    def autoscale_y(self, visible_candles: list) -> None:
        if not visible_candles:
            return
        highs = [c["high"] for c in visible_candles]
        lows = [c["low"] for c in visible_candles]
        min_p = min(lows)
        max_p = max(highs)
        
        price_range = max_p - min_p if max_p != min_p else 0.0020
        padding = price_range * 0.10
        adjusted_min = min_p - padding
        adjusted_max = max_p + padding

        self.center_price = (adjusted_min + adjusted_max) / 2.0
        self.pixels_per_price = self.plot_height / (adjusted_max - adjusted_min)


# Core Test Cases
def test_coordinate_transforms():
    vp = ViewportModel()
    
    # Test roundtrip X mapping
    bar = 15.5
    x = vp.bar_to_x(bar)
    assert math.isclose(vp.x_to_bar(x), bar)

    # Test roundtrip Y mapping
    price = 1.0862
    y = vp.price_to_y(price)
    assert math.isclose(vp.y_to_price(y), price)

    # Test tuple conversion
    bar2, price2 = vp.screen_to_chart(x, y)
    assert math.isclose(bar2, bar)
    assert math.isclose(price2, price)


def test_horizontal_zoom_anchoring():
    vp = ViewportModel()
    mouseX = 300.0

    # 1. Capture anchored bar before zoom
    bar_anchor = vp.x_to_bar(mouseX)

    # 2. Modify horizontal zoom
    zoom_factor = 1.2
    vp.pixels_per_bar *= zoom_factor

    # 3. Apply anchored zoom repositioning math
    center_x = vp.plot_width / 2.0
    vp.center_bar = bar_anchor - (mouseX - center_x) / vp.pixels_per_bar

    # 4. Check that the same bar index maps to the exact same mouse pixel position
    assert math.isclose(vp.bar_to_x(bar_anchor), mouseX)


def test_vertical_zoom_anchoring():
    vp = ViewportModel()
    mouseY = 200.0

    # 1. Capture anchored price before zoom
    price_anchor = vp.y_to_price(mouseY)

    # 2. Modify vertical zoom
    zoom_factor = 0.8
    vp.pixels_per_price *= zoom_factor

    # 3. Apply anchored zoom repositioning math
    center_y = vp.plot_height / 2.0
    vp.center_price = price_anchor - (center_y - mouseY) / vp.pixels_per_price

    # 4. Check that the same price maps to the exact same mouse pixel position
    assert math.isclose(vp.price_to_y(price_anchor), mouseY)


def test_visible_range_calculations():
    vp = ViewportModel()
    vp.center_bar = 50.0
    vp.pixels_per_bar = 10.0 # 730 plot width

    start, end = vp.get_visible_range()
    
    # Left edge index = 50 - 365 / 10 = 13.5
    assert math.isclose(start, 13.5)
    # Right edge index = 50 + 365 / 10 = 86.5
    assert math.isclose(end, 86.5)


def test_autoscale_y():
    vp = ViewportModel()
    candles = [
        {"high": 1.0900, "low": 1.0800},
        {"high": 1.0950, "low": 1.0850},
    ]

    vp.autoscale_y(candles)
    
    # Combined range: high = 1.0950, low = 1.0800
    # Range = 0.0150
    # Padding (10%) = 0.0015
    # Adjusted range: min = 1.0785, max = 1.0965
    # Center = (1.0785 + 1.0965)/2 = 1.0875
    assert math.isclose(vp.center_price, 1.0875)
    
    # Pixels per price = plot_height (425) / adjusted range (0.0180)
    expected_ppp = 425.0 / 0.0180
    assert math.isclose(vp.pixels_per_price, expected_ppp)
