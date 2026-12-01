"""Gesture regressions for a shallow desktop screenshot selection."""
from types import SimpleNamespace
import unittest

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_assistant.selection_overlay import SelectionOverlay
from tests.test_capture_unified import click_menu_action


class SelectionGestureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        image = QImage(900, 540, QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        screen = SimpleNamespace(geometry=lambda: QRect(0, 0, 900, 540))
        self.overlay = SelectionOverlay(screen, image)
        self.addCleanup(self.overlay.close)
        self.overlay.show()
        self.app.processEvents()
        self.drag(QPoint(160, 120), QPoint(575, 210))
        self.assertEqual(self.overlay.selection_rect().toRect(), QRect(160, 120, 415, 90))

    def drag(self, start, end, *, escape=False):
        # Resolve the same widget a press at this overlay coordinate would target.
        target = self.overlay.childAt(start) or self.overlay
        local_start = target.mapFrom(self.overlay, start)
        QTest.mousePress(target, Qt.MouseButton.LeftButton, pos=local_start)
        QTest.mouseMove(target, target.mapFrom(self.overlay, (start + end) / 2))
        QTest.mouseMove(target, target.mapFrom(self.overlay, end))
        if escape:
            QTest.keyClick(target, Qt.Key.Key_Escape)
        QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=target.mapFrom(self.overlay, end))
        self.app.processEvents()

    def draw(self):
        self.overlay.set_tool('pen')
        self.drag(QPoint(230, 151), QPoint(315, 164))
        self.assertEqual(len(self.overlay.canvas.marks), 1)

    def edit_marks(self):
        action = self.overlay.more_tool_actions['select']
        self.assertIn('编辑已有标注', action.text())
        click_menu_action(self.overlay.more_button, self.overlay.more_menu, action)
        self.assertEqual(self.overlay.tool, 'select')

    def test_default_pointer_drag_moves_unannotated_selection_without_resizing(self):
        region = self.overlay.selection_rect()
        self.drag(QPoint(400, 176), QPoint(424, 192))
        self.assertEqual(self.overlay.selection_rect(), region.translated(24, 16))
        self.assertEqual(self.overlay.canvas.marks, [])

    def test_pen_stroke_inside_border_preserves_selection(self):
        region = self.overlay.selection_rect()
        self.overlay.set_tool('pen')
        self.drag(QPoint(162, 142), QPoint(205, 154))
        self.assertEqual(self.overlay.selection_rect(), region)
        self.assertEqual(len(self.overlay.canvas.marks), 1)

    def test_moving_annotated_region_preserves_local_mark_and_undo(self):
        self.draw()
        region = self.overlay.selection_rect()
        annotated = self.overlay.rendered().copy()
        self.overlay.set_tool('view')
        self.drag(QPoint(400, 176), QPoint(424, 192))
        self.assertEqual(self.overlay.selection_rect(), region.translated(24, 16))
        self.assertEqual(self.overlay.rendered(), annotated)
        self.overlay.canvas.undo()
        self.assertFalse(self.overlay.canvas.marks)

    def test_stray_outside_drag_cannot_replace_annotated_region(self):
        self.draw()
        region = self.overlay.selection_rect()
        annotated = self.overlay.rendered().copy()
        self.drag(QPoint(55, 38), QPoint(125, 92))
        self.assertEqual(self.overlay.selection_rect(), region)
        self.assertEqual(self.overlay.rendered(), annotated)

    def test_escape_during_move_restores_region_without_exiting(self):
        self.draw()
        region = self.overlay.selection_rect()
        annotated = self.overlay.rendered().copy()
        cancelled = []
        self.overlay.cancelled.connect(lambda: cancelled.append(True))
        self.overlay.set_tool('view')
        for start, end in ((QPoint(400, 176), QPoint(460, 192)), (QPoint(575, 210), QPoint(617, 232))):
            with self.subTest(start=start):
                self.drag(start, end, escape=True)
                self.assertFalse(cancelled)
                self.assertEqual(self.overlay.selection_rect(), region)
                self.assertEqual(self.overlay.rendered(), annotated)
                self.assertTrue(self.overlay.actions.isVisible())

    def test_move_gesture_can_start_on_an_existing_stroke(self):
        self.draw()
        region = self.overlay.selection_rect()
        annotated = self.overlay.rendered().copy()
        QTest.keyClick(self.overlay, Qt.Key.Key_V)
        self.assertEqual(self.overlay.tool, 'view')
        self.drag(QPoint(230, 151), QPoint(250, 173))
        self.assertEqual(self.overlay.selection_rect(), region.translated(20, 22))
        self.assertEqual(self.overlay.rendered(), annotated)

    def test_escape_during_second_stroke_preserves_first(self):
        self.draw()
        annotated = self.overlay.rendered().copy()
        cancelled = []
        self.overlay.cancelled.connect(lambda: cancelled.append(True))
        self.drag(QPoint(254, 183), QPoint(313, 170), escape=True)
        self.assertFalse(cancelled)
        self.assertEqual(len(self.overlay.canvas.marks), 1)
        self.assertEqual(self.overlay.rendered(), annotated)

    def test_escape_during_object_edit_rolls_back_without_consuming_undo(self):
        self.draw()
        self.edit_marks()
        region = self.overlay.selection_rect()
        annotated = self.overlay.rendered().copy()
        cancelled = []
        self.overlay.cancelled.connect(lambda: cancelled.append(True))
        self.drag(QPoint(230, 151), QPoint(250, 169), escape=True)
        self.assertEqual(self.overlay.selection_rect(), region)
        self.assertEqual(self.overlay.rendered(), annotated)
        self.assertFalse(cancelled)
        QTest.mouseClick(self.overlay.undo_button, Qt.MouseButton.LeftButton)
        self.assertFalse(self.overlay.canvas.marks)
        QTest.keyClick(self.overlay, Qt.Key.Key_Escape)
        self.assertEqual(cancelled, [True])

    def test_edit_drag_on_stroke_moves_only_object_and_can_redo(self):
        self.draw()
        before = self.overlay.rendered().copy()
        region = self.overlay.selection_rect()
        self.edit_marks()
        self.drag(QPoint(230, 151), QPoint(254, 167))
        self.assertEqual(self.overlay.selection_rect(), region)
        self.assertEqual(len(self.overlay.canvas.marks), 1)
        moved = self.overlay.rendered().copy()
        self.assertNotEqual(moved, before)
        QTest.mouseClick(self.overlay.undo_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.overlay.rendered(), before)
        click_menu_action(self.overlay.more_button, self.overlay.more_menu, self.overlay.redo_action)
        self.assertEqual(self.overlay.rendered(), moved)

    def test_pointer_corner_resize_preserves_existing_annotation(self):
        self.draw()
        before = self.overlay.rendered().copy()
        QTest.keyClick(self.overlay, Qt.Key.Key_V)
        self.drag(QPoint(575, 210), QPoint(617, 232))
        self.assertEqual(self.overlay.selection_rect().toRect(), QRect(160, 120, 457, 112))
        self.assertEqual(self.overlay.rendered().copy(0, 0, before.width(), before.height()), before)

    def test_pointer_outside_drag_preserves_mark_until_explicit_reselection(self):
        self.draw()
        before = self.overlay.rendered().copy()
        region = self.overlay.selection_rect()
        QTest.keyClick(self.overlay, Qt.Key.Key_V)
        self.drag(QPoint(55, 38), QPoint(125, 92))
        self.assertEqual(self.overlay.selection_rect(), region)
        self.assertEqual(self.overlay.rendered(), before)
        self.assertTrue(self.overlay.undo_button.isEnabled())
        self.assertTrue(self.overlay.notice_reselect_button.isVisible())
        QTest.mouseClick(self.overlay.notice_reselect_button, Qt.MouseButton.LeftButton)
        self.assertTrue(self.overlay.selection_rect().isEmpty())
        self.drag(QPoint(55, 38), QPoint(125, 92))
        self.assertEqual(self.overlay.selection_rect().toRect(), QRect(55, 38, 70, 54))
        self.assertEqual(self.overlay.canvas.marks, [])
