"""Overlay paint path: mocked drawing context asserts primitives (S5-S7)."""
import unittest

from app.native.overlay_helper import (
    PANEL_STYLE_MASK, STYLE_MASK_NONACTIVATING_PANEL, OverlayState,
    paint_shape, paint_shapes, parse_color,
)


class MockContext:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
        return record

    def names(self):
        return [c[0] for c in self.calls]


def shape(kind, **kw):
    base = {"id": "s1", "type": kind, "x": 10, "y": 20, "width": 100,
            "height": 50, "color": "#FF0000", "bg_color": "transparent",
            "stroke_width": 2.0, "text": "", "font_size": 14.0, "points": []}
    base.update(kw)
    return base


class PaintTests(unittest.TestCase):
    def paint(self, s, height=1000):
        ctx = MockContext()
        paint_shape(ctx, s, height)
        return ctx

    def test_circle_ellipse_2px_semitransparent_fill_y_flipped(self):
        ctx = self.paint(shape("circle"))
        self.assertIn(("set_stroke_color", ((1.0, 0.0, 0.0, 1.0),), {}), ctx.calls)
        self.assertIn(("set_fill_color", ((1.0, 0.0, 0.0, 0.25),), {}), ctx.calls)
        self.assertIn(("set_line_width", (2.0,), {}), ctx.calls)
        # y flipped: 1000-20-50=930
        self.assertIn(("ellipse", ((10.0, 930.0, 100.0, 50.0),), {}), ctx.calls)

    def test_arrow_line_and_arrowhead(self):
        ctx = self.paint(shape("arrow", width=200, height=0))
        self.assertIn("line", ctx.names())
        self.assertIn("polygon", ctx.names())

    def test_rectangle_and_flowchart_shapes_with_labels(self):
        self.assertIn("rect", self.paint(shape("rectangle")).names())
        ctx = self.paint(shape("flowchart_rect", text="Step"))
        self.assertIn("rounded_rect", ctx.names())
        self.assertIn("text", ctx.names())
        ctx = self.paint(shape("flowchart_diamond", text="Ok?"))
        self.assertIn("polygon", ctx.names())
        self.assertIn("text", ctx.names())
        self.assertIn("ellipse", self.paint(shape("flowchart_ellipse")).names())

    def test_freehand_path_and_text_label_font_colour(self):
        ctx = self.paint(shape("freehand", points=[[0, 0], [5, 5], [9, 1]]))
        path = [c for c in ctx.calls if c[0] == "path"][0]
        self.assertEqual(path[1][0], [(0.0, 1000.0), (5.0, 995.0), (9.0, 999.0)])
        ctx = self.paint(shape("text", text="Here", color="#00FF00", font_size=20))
        text = [c for c in ctx.calls if c[0] == "text"][0]
        self.assertEqual(text[2]["font_size"], 20.0)
        self.assertEqual(text[2]["color"], (0.0, 1.0, 0.0, 1.0))

    def test_clear_calls_set_needs_display_and_empties(self):
        view_calls = []

        class View:
            def setNeedsDisplay_(self, flag):
                view_calls.append(flag)

        state = OverlayState(view=View())
        state.draw(shape("circle"))
        state.clear()
        self.assertEqual(state.shapes, {})
        self.assertEqual(view_calls, [True, True])
        ctx = MockContext()
        paint_shapes(ctx, state.shapes, 1000)
        self.assertEqual(ctx.calls, [])

    def test_non_activating_panel_style(self):
        self.assertTrue(PANEL_STYLE_MASK & STYLE_MASK_NONACTIVATING_PANEL)

    def test_parse_color(self):
        self.assertEqual(parse_color("#0000FF"), (0.0, 0.0, 1.0, 1.0))
        self.assertEqual(parse_color("transparent")[3], 0.0)


if __name__ == "__main__":
    unittest.main()
