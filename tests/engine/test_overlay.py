"""Tests for overlay drawing."""
import os
import unittest
from unittest.mock import patch

from app.engine.overlay import (
    enabled, OverlayManager, Shape, ShapeType, OverlayStyle,
    create_circle, create_arrow, create_rectangle, create_freehand,
    create_text, create_flowchart_rect, create_flowchart_diamond,
    create_flowchart_ellipse, get_overlay, remove_overlay
)
from app.native.backend import NativeError


class OverlayEnabledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_OVERLAY": "on"}))

    async def test_enabled_true(self):
        self.assertTrue(enabled())

    async def test_enabled_false(self):
        with patch.dict("os.environ", {"SKYDIVE_OVERLAY": "off"}):
            self.assertFalse(enabled())


class ShapeTypeTests(unittest.TestCase):
    def test_all_shapes_defined(self):
        expected = {"circle", "arrow", "rectangle", "freehand", "text",
                    "flowchart_rect", "flowchart_diamond", "flowchart_ellipse"}
        actual = {s.value for s in ShapeType}
        self.assertEqual(actual, expected)


class ShapeCreationTests(unittest.TestCase):
    def test_create_circle(self):
        shape = create_circle(100, 100, 50, "#FF0000", 2.0)
        self.assertEqual(shape.type, ShapeType.CIRCLE)
        self.assertEqual(shape.x, 50)
        self.assertEqual(shape.y, 50)
        self.assertEqual(shape.width, 100)
        self.assertEqual(shape.height, 100)

    def test_create_arrow(self):
        shape = create_arrow(0, 0, 200, 200, "#FF0000", 2.0)
        self.assertEqual(shape.type, ShapeType.ARROW)
        self.assertEqual(shape.x, 0)
        self.assertEqual(shape.y, 0)
        self.assertEqual(shape.width, 200)
        self.assertEqual(shape.height, 200)

    def test_create_rectangle(self):
        shape = create_rectangle(10, 20, 100, 50, "#FF0000", "#00FF00", 2.0)
        self.assertEqual(shape.type, ShapeType.RECTANGLE)
        self.assertEqual(shape.x, 10)
        self.assertEqual(shape.y, 20)
        self.assertEqual(shape.width, 100)
        self.assertEqual(shape.height, 50)
        self.assertEqual(shape.bg_color, "#00FF00")

    def test_create_freehand(self):
        points = [(0, 0), (10, 10), (20, 5), (30, 15)]
        shape = create_freehand(points, "#FF0000", 2.0)
        self.assertEqual(shape.type, ShapeType.FREEHAND)
        self.assertEqual(shape.points, points)

    def test_create_freehand_empty_raises(self):
        with self.assertRaises(ValueError):
            create_freehand([])

    def test_create_text(self):
        shape = create_text(100, 100, "Hello", "#FF0000", "#FFFFFF", 16.0)
        self.assertEqual(shape.type, ShapeType.TEXT)
        self.assertEqual(shape.text, "Hello")
        self.assertEqual(shape.font_size, 16.0)

    def test_create_flowchart_rect(self):
        shape = create_flowchart_rect(0, 0, 100, 50, "Process", "#FF0000", "#FFFFFF", 2.0, 14.0)
        self.assertEqual(shape.type, ShapeType.FLOWCHART_RECT)
        self.assertEqual(shape.text, "Process")

    def test_create_flowchart_diamond(self):
        shape = create_flowchart_diamond(0, 0, 60, "Decision", "#FF0000", "#FFFFFF", 2.0, 14.0)
        self.assertEqual(shape.type, ShapeType.FLOWCHART_DIAMOND)
        self.assertEqual(shape.width, 60)
        self.assertEqual(shape.height, 60)

    def test_create_flowchart_ellipse(self):
        shape = create_flowchart_ellipse(0, 0, 100, 50, "Start", "#FF0000", "#FFFFFF", 2.0, 14.0)
        self.assertEqual(shape.type, ShapeType.FLOWCHART_ELLIPSE)


class OverlayManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", {"SKYDIVE_OVERLAY": "on"}))
        remove_overlay("test")

    async def test_add_remove_shape(self):
        overlay = get_overlay("test")
        shape = create_circle(100, 100, 50)
        overlay.add_shape(shape)
        self.assertEqual(len(overlay.get_shapes()), 1)
        overlay.remove_shape(shape.id)
        self.assertEqual(len(overlay.get_shapes()), 0)

    async def test_clear_all(self):
        overlay = get_overlay("test")
        overlay.add_shape(create_circle(100, 100, 50))
        overlay.add_shape(create_arrow(0, 0, 100, 100))
        self.assertEqual(len(overlay.get_shapes()), 2)
        count = overlay.clear_all()
        self.assertEqual(count, 2)
        self.assertEqual(len(overlay.get_shapes()), 0)

    async def test_style_persistence(self):
        overlay = get_overlay("test")
        style = OverlayStyle(color="#00FF00", bg_color="#0000FF", stroke_width=3.0, font_size=18.0)
        overlay.set_style(style)
        self.assertEqual(overlay.get_style().color, "#00FF00")
        self.assertEqual(overlay.get_style().font_size, 18.0)

    async def test_registry_singleton(self):
        o1 = get_overlay("test")
        o2 = get_overlay("test")
        self.assertIs(o1, o2)

    async def test_remove_overlay(self):
        get_overlay("test")
        remove_overlay("test")
        o = get_overlay("test")
        self.assertEqual(len(o.get_shapes()), 0)


if __name__ == "__main__":
    unittest.main()


class OverlayRendererTests(unittest.TestCase):
    def test_draw_forwarded_with_shape_style_window_and_clear(self):
        from unittest.mock import patch as mpatch
        from app.engine.overlay import OverlayManager, OverlayRenderer, create_circle
        sent = []
        with mpatch.dict("os.environ", {"SKYDIVE_OVERLAY": "on"}):
            mgr = OverlayManager("s1", renderer=OverlayRenderer(sender=sent.append),
                                 target_window=42)
            mgr.add_shape(create_circle(100, 100, 50, color="#00FF00"))
            mgr.clear_all()
        draw = sent[0]
        self.assertEqual(draw["cmd"], "draw")
        self.assertEqual(draw["shape"]["type"], "circle")
        self.assertEqual(draw["shape"]["color"], "#00FF00")
        self.assertEqual(draw["style"]["color"], "#FF0000")
        self.assertEqual(draw["target_window"], 42)
        self.assertEqual(sent[1], {"cmd": "clear"})
