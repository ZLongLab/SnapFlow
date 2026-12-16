from unittest.mock import Mock, patch
from PySide6.QtCore import QRectF

import numpy as np
from PySide6.QtGui import QColor, QColorSpace, QImage
from PySide6.QtWidgets import QApplication

from document_assistant.gui import MainWindow
from document_assistant.screen_capture import CaptureController
from document_assistant.windows_hdr import HdrCapture, _rgb_image, scrgb_to_srgb
from document_assistant.long_capture import LongCaptureSession
from document_assistant.video_recording import RegionRecorder
from tests.capture_fixture import TempFixture


class WindowsHdrTests(TempFixture):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_highlight_rolloff_keeps_brightness_order_and_color(self):
        rgb = np.array([[[0, 0, 0], [.35, .35, .35], [3.5, 3.5, 3.5],
                         [5, 5, 5], [7, 7, 7], [10, 10, 10], [6, 2, 1]]])
        mapped = scrgb_to_srgb(rgb, 3.5)[0]
        self.assertEqual(tuple(mapped[0]), (0, 0, 0))
        self.assertEqual(tuple(mapped[1]), (89, 89, 89))
        self.assertTrue(all(a < b for a, b in zip(mapped[2:5, 0], mapped[3:6, 0])))
        self.assertGreater(mapped[-1, 0], mapped[-1, 1])
        self.assertGreater(mapped[-1, 1], mapped[-1, 2])
        self.assertLess(int(mapped[-1, 0]), 255)
        self.assertEqual(tuple(rgb[0, -1]), (6, 2, 1))

    def test_subtle_highlight_changes_do_not_make_the_white_background_jump(self):
        white_levels = []
        for peak in np.linspace(1.0, 1.08, 81):
            rgb = [[[1, 1, 1], [peak, peak, peak], [.35, .35, .35]]]
            white, highlight, midtone = scrgb_to_srgb(rgb, 1)[0, :, 0].astype(int)
            self.assertGreaterEqual(highlight, white)
            self.assertEqual(midtone, 160)
            white_levels.append(white)
        self.assertEqual(white_levels[0], 255)
        self.assertLessEqual(np.abs(np.diff(white_levels)).max(), 1)

    def test_sdr_only_frame_on_hdr_display_preserves_reference_white(self):
        rgb = np.array([[[0, .35, 1.4], [3.5, 3.5, 3.5], [3.5, 0, 0]]], dtype=np.float16)
        expected = [[[0, 89, 170], [255, 255, 255], [255, 0, 0]]]
        np.testing.assert_array_equal(scrgb_to_srgb(rgb, 3.5), expected)

    def test_frozen_hdr_photo_uses_corrected_pixels_for_preview_and_png(self):
        window = MainWindow(self.root)
        controller = CaptureController(window, activate=False)
        self.addCleanup(window.close)
        self.addCleanup(controller.shutdown)
        screen = self.app.primaryScreen()
        width, height, ratio = screen.geometry().width(), screen.geometry().height(), screen.devicePixelRatio()
        width, height = round(width * ratio), round(height * ratio)
        legacy = QImage(width, height, QImage.Format.Format_RGB32)
        legacy.setDevicePixelRatio(ratio)
        legacy.fill(QColor('white'))
        patches = scrgb_to_srgb([[[3.5, 3.5, 3.5], [7, 7, 7]]], 3.5)
        rgb = np.empty((height, width, 3), dtype=np.uint8)
        rgb[:, :width // 2, :] = patches[0, 0]
        rgb[:, width // 2:, :] = patches[0, 1]
        corrected = _rgb_image(rgb, ratio)
        controller.settings['directory'] = str(self.root)
        controller.capturing = True
        self.addCleanup(controller.cancel)
        with patch('document_assistant.screen_capture.grab_hdr_image', return_value=corrected) as grab:
            controller.snapshot([(screen, legacy)])
        grab.assert_called_once_with(screen)
        overlay = controller.overlays[0]
        self.assertEqual(overlay.image, corrected)
        overlay.select_full_screen()
        result = overlay.rendered()
        self.assertEqual(result.pixelColor(20, 30), corrected.pixelColor(20, 30))
        with patch('document_assistant.screen_capture.copy_image') as copy:
            overlay.save()
        png = QImage(str(controller.last_saved))
        self.assertLess(png.pixelColor(width // 4, height // 2).red(),
                        png.pixelColor(width * 3 // 4, height // 2).red())
        self.assertEqual(png.colorSpace(), QColorSpace(QColorSpace.NamedColorSpace.SRgb))
        self.assertEqual(png.convertToFormat(QImage.Format.Format_RGB32),
                         result.convertToFormat(QImage.Format.Format_RGB32))
        self.assertEqual(copy.call_args.args[0], result)

    def test_hdr_acquisition_failure_keeps_snapshot_with_warning(self):
        window = MainWindow(self.root)
        controller = CaptureController(window, activate=False)
        self.addCleanup(window.close)
        self.addCleanup(controller.shutdown)
        screen = self.app.primaryScreen()
        legacy = QImage(screen.geometry().size(), QImage.Format.Format_RGB32)
        legacy.fill(QColor('#cceeff'))
        controller.capturing = True
        self.addCleanup(controller.cancel)
        with patch('document_assistant.screen_capture.grab_hdr_image', side_effect=TimeoutError):
            controller.snapshot([(screen, legacy)])
        overlay = controller.overlays[0]
        self.assertIs(overlay.image, legacy)
        self.assertIn('HDR', overlay.error_text)

    def test_long_capture_starts_with_corrected_overlay_and_keeps_profile(self):
        window = MainWindow(self.root)
        controller = CaptureController(window, activate=False)
        self.addCleanup(window.close)
        self.addCleanup(controller.shutdown)
        screen = self.app.primaryScreen()
        legacy = QImage(screen.geometry().size(), QImage.Format.Format_RGB32)
        legacy.fill(QColor('white'))
        corrected = legacy.copy()
        corrected.fill(QColor(170, 170, 170))
        corrected.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.SRgb))
        controller.capturing = True
        with patch('document_assistant.screen_capture.grab_hdr_image', return_value=corrected):
            controller.snapshot([(screen, legacy)])
        controller.begin_long(screen, QRectF(10, 20, 120, 100))
        session = controller.long_capture
        self.addCleanup(session.cancel)
        session._initialize_stitcher()
        result = session.stitcher.image()
        self.assertEqual(result.pixelColor(0, 0).red(), 170)
        self.assertEqual(result.colorSpace(), corrected.colorSpace())

    def test_hdr_stream_reuses_idle_frame_and_resumes_after_pause(self):
        screen = self.app.primaryScreen()
        capture = HdrCapture()
        self.addCleanup(capture.close)
        region = QRectF(10, 20, 120, 100)
        display = Mock(width=screen.geometry().width(), height=screen.geometry().height())
        first = _rgb_image(np.full((100, 120, 3), 170, dtype=np.uint8), 1)
        second = _rgb_image(np.full((100, 120, 3), 224, dtype=np.uint8), 1)
        display.read.side_effect = [first, None, None, second]
        with patch('document_assistant.windows_hdr._open_display', return_value=display) as opened, \
                patch('document_assistant.windows_hdr.sys') as platform, \
                patch('document_assistant.windows_hdr.QGuiApplication') as gui:
            platform.platform = 'win32'
            gui.platformName.return_value = 'windows'
            images = [capture.grab(screen, region) for _ in range(4)]
        opened.assert_called_once()
        self.assertEqual([im.pixelColor(0, 0).red() for im in images], [170, 170, 170, 224])
        self.assertEqual([c.args[0] for c in display.read.call_args_list], [140, 0, 0, 0])
        self.assertEqual(display.read.call_args.args[1], np.s_[20:120, 10:130])

    def test_video_and_scrolling_use_corrected_pixels_and_close_resources(self):
        screen = self.app.primaryScreen()
        region = QRectF(10, 20, 120, 100)
        corrected = _rgb_image(np.full((100, 120, 3), 224, dtype=np.uint8), 1)
        session = LongCaptureSession(screen, region, 'Enter')
        recorder = RegionRecorder(screen, region, self.root)
        self.addCleanup(session.cancel)
        self.addCleanup(recorder.discard)
        for owner, read, end in ((session, session.frame, session.cancel),
                                 (recorder, recorder.image, recorder.quiesce)):
            owner.hdr = Mock()
            owner.hdr.grab.return_value = corrected
            self.assertEqual(read(), corrected)
            owner.hdr.grab.assert_called_once_with(screen, region)
            end()
            owner.hdr.close.assert_called_once()

    def test_first_frame_timeout_releases_session_instead_of_using_clipped_pixels(self):
        capture = HdrCapture()
        cleanup = Mock()
        capture.cleanup.callback(cleanup)
        capture.display = Mock()
        capture.display.read.return_value = None
        with patch('document_assistant.windows_hdr.sys') as platform, \
                patch('document_assistant.windows_hdr.QGuiApplication') as gui:
            platform.platform = 'win32'
            gui.platformName.return_value = 'windows'
            with self.assertRaises(TimeoutError):
                capture.grab(self.app.primaryScreen())
        cleanup.assert_called_once()
        self.assertIsNone(capture.display)
