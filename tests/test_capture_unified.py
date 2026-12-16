import unittest
from types import SimpleNamespace
from PySide6.QtCore import QPoint,QPointF,QRect,QRectF,QSize,Qt
from PySide6.QtGui import QColor,QImage
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_assistant.long_stitch import VerticalStitcher
from document_assistant.selection_overlay import SelectionOverlay
from tests.test_long_capture import make_page


def click_menu_action(button, menu, action):
    """Use the visible Qt popup and its hit area to reach the action."""
    assert button.isVisible() and button.isEnabled()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    try:
        assert menu.isVisible() and action.isVisible() and action.isEnabled(), action.text()
        region = menu.actionGeometry(action)
        assert not region.isEmpty() and menu.rect().contains(region), action.text()
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=region.center())
        QApplication.processEvents()
        assert not menu.isVisible(), action.text()
    finally:
        menu.close()


def choose_capture_mode(overlay, mode):
    click_menu_action(overlay.mode_button, overlay.mode_menu, overlay.mode_actions[mode])
    assert overlay.mode == mode


class BidirectionalStitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);cls.page=make_page()

    def frame(self,y):return self.page.copy(0,y,900,900)

    def test_upward_capture_prepends_content_in_document_order(self):
        stitcher=VerticalStitcher(self.frame(2400))
        for y in (1660,920,180):
            result=stitcher.append(self.frame(y))
            self.assertEqual((result.status,result.added),('prepended',740))
        self.assertEqual(stitcher.image(),self.page.copy(0,180,900,3120))

    def test_reversals_inside_covered_content_do_not_duplicate(self):
        stitcher=VerticalStitcher(self.frame(1600))
        expected=[(1900,'appended',300),(1750,'covered',0),(1400,'prepended',200),
                  (1700,'covered',0),(2000,'appended',100),(1600,'covered',0),(1200,'prepended',200)]
        for y,status,added in expected:
            with self.subTest(y=y):
                result=stitcher.append(self.frame(y))
                self.assertEqual((result.status,result.added),(status,added))
        self.assertEqual(stitcher.image(),self.page.copy(0,1200,900,1700))

    def test_upward_gap_and_top_size_limit_preserve_existing_capture(self):
        stitcher=VerticalStitcher(self.frame(2400),max_height=1100)
        original=stitcher.image()
        self.assertEqual(stitcher.append(self.frame(400)).status,'no_overlap')
        self.assertEqual(stitcher.append(self.frame(2100)).status,'limit')
        self.assertEqual(stitcher.image(),original)
        self.assertEqual(stitcher.append(self.frame(2300)).added,100)


class UnifiedCaptureToolbarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def overlay(self,width=948,height=650):
        image=QImage(width,height,QImage.Format.Format_RGB32);image.fill(QColor('#203b52'))
        screen=SimpleNamespace(geometry=lambda:QRect(0,0,width,height))
        overlay=SelectionOverlay(screen,image);overlay.show();self.app.processEvents()
        self.addCleanup(overlay.close);self.addCleanup(overlay.deleteLater)
        return overlay

    def select(self,overlay,a=QPoint(90,120),b=QPoint(800,430)):
        overlay.begin_drag(QPointF(a));overlay.end_drag(QPointF(b));self.app.processEvents()

    def test_mode_picker_is_inside_bottom_panel_before_and_after_selection(self):
        overlay=self.overlay()
        self.assertTrue(overlay.mode_button.isVisible())
        self.assertGreater(overlay.actions.y(), overlay.height() // 2)
        self.assertEqual(set(overlay.mode_actions), {'photo', 'long', 'video'})
        self.assertEqual([action.text() for action in overlay.mode_menu.actions()], ['截图', '长截图', '录屏'])
        self.assertEqual([action.text() for action in overlay.mode_menu.actions() if action.isChecked()], ['截图'])
        self.assertTrue(overlay.confirm_button.isHidden())
        self.assertTrue(overlay.save_button.isHidden())
        self.select(overlay)
        self.assertTrue(overlay.actions.isAncestorOf(overlay.mode_button))
        self.assertGreater(overlay.actions.y(), overlay.selection_rect().bottom())
        self.assertEqual(overlay.confirm_button.accessibleName(), '复制')
        self.assertIn('保存', overlay.save_button.accessibleName())
        actions = [overlay.save_button, overlay.pin_button, overlay.cancel_button, overlay.confirm_button]
        self.assertTrue(all(b.isVisible() and not b.icon().isNull() for b in actions))
        self.assertTrue(all(a.geometry().right() < b.x() for a, b in zip(actions, actions[1:])))
        choose_capture_mode(overlay, 'video')
        self.assertEqual(overlay.mode_button.text(), '录屏')
        self.assertTrue(overlay.mode_actions['video'].isChecked())
        self.assertTrue(overlay.video_audio_combo.isVisible())
        self.assertTrue(overlay.save_button.isHidden())
        self.assertTrue(overlay.pin_button.isHidden())

    def test_mode_switching_keeps_selection_and_annotations_and_audio_option(self):
        overlay=self.overlay();self.select(overlay);selection=overlay.selection_rect()
        overlay.canvas.marks=[('rectangle',QPointF(20,20),QPointF(90,90),'','#e34f45')]
        image=overlay.rendered().copy()
        for mode in ('long','video','photo'):
            overlay.set_mode(mode) # Controller synchronization must not submit.
            self.assertEqual(overlay.selection_rect(),selection)
            self.assertEqual(overlay.mode,mode)
            if mode=='video':self.assertTrue(overlay.video_audio_combo.isVisible())
        self.assertEqual(overlay.rendered(),image)

    def test_all_controls_stay_reachable_on_narrow_screens_and_at_edges(self):
        for width in (640,800,948,1280):
            with self.subTest(width=width):
                overlay=self.overlay(width)
                for a, b in ((QPoint(30, 110), QPoint(width - 30, 350)),
                             (QPoint(30, 440), QPoint(width - 30, 630)),
                             (QPoint(2, 2), QPoint(417, 92)),
                             (QPoint(width - 417, 2), QPoint(width - 2, 92)),
                             (QPoint(2, 558), QPoint(417, 648)),
                             (QPoint(width - 417, 558), QPoint(width - 2, 648))):
                    overlay.reset_selection()
                    self.select(overlay, a, b)
                    self.assertEqual(overlay.selection_rect(), QRectF(QPointF(a), QPointF(b)))
                    for mode in ('photo','long','video'):
                        overlay.set_mode(mode)
                        for tool in (('view','mask','text') if mode=='photo' else ('view',)):
                            if mode=='photo':overlay.set_tool(tool)
                            overlay.position_actions();self.app.processEvents()
                            self.assertTrue(overlay.rect().contains(overlay.actions.geometry()))
                            self.assertFalse(QRectF(overlay.actions.geometry()).intersects(overlay.selection_rect()))
                            controls = [overlay.mode_button, overlay.cancel_button, overlay.confirm_button]
                            if mode == 'photo':
                                controls.extend([*overlay.tool_buttons.values(), overlay.more_button,
                                                 overlay.undo_button, overlay.save_button, overlay.pin_button])
                            if mode == 'video':
                                controls.append(overlay.video_audio_combo)
                            for control in controls:
                                self.assertTrue(control.isVisible())
                                point = control.mapTo(overlay.actions, QPoint())
                                self.assertTrue(overlay.actions.rect().contains(QRect(point, control.size())),
                                                (width, mode, tool, control.objectName(), point))
                overlay.close()

    def test_copy_save_shortcuts_and_more_actions_emit_the_exact_crop(self):
        overlay = self.overlay(640, 650)
        self.select(overlay, QPoint(215, 555), QPoint(630, 645))
        results = []
        for name, signal in (('copy', overlay.selected), ('save', overlay.save_selected),
                             ('save_as', overlay.save_as_selected), ('pin', overlay.pin_selected),
                             ('beautify', overlay.beautify_selected)):
            signal.connect(lambda image, key=name: results.append((key, image)))
        expected = overlay.rendered()
        self.assertEqual(expected.size(), QSize(415, 90))
        for button, action in ((overlay.confirm_button, 'copy'), (overlay.save_button, 'save'),
                               (overlay.pin_button, 'pin')):
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            self.assertEqual(results, [(action, expected)])
            results.clear()
        ctrl = Qt.KeyboardModifier.ControlModifier
        for key, modifier, action in ((Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, 'copy'),
                                       (Qt.Key.Key_S, ctrl, 'save'),
                                       (Qt.Key.Key_S, ctrl | Qt.KeyboardModifier.ShiftModifier, 'save_as'),
                                       (Qt.Key.Key_P, ctrl, 'pin')):
            overlay.activateWindow()
            overlay.setFocus()
            self.app.processEvents()
            QTest.keyClick(QApplication.focusWidget() or overlay, key, modifier)
            self.assertEqual(results, [(action, expected)])
            results.clear()
        for item, action in ((overlay.save_as_action, 'save_as'), (overlay.pin_action, 'pin'),
                             (overlay.beautify_action, 'beautify')):
            click_menu_action(overlay.more_button, overlay.more_menu, item)
            self.assertEqual(results, [(action, expected)])
            results.clear()
        for tool in ('highlighter', 'step'):
            click_menu_action(overlay.more_button, overlay.more_menu, overlay.more_tool_actions[tool])
            self.assertEqual(overlay.tool, tool)
            self.assertEqual(results, [])


if __name__=='__main__':unittest.main()
