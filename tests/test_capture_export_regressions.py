import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QMimeData, QRect, QRectF, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from document_assistant import screen_capture
from document_assistant.long_capture import LongCaptureSession
from document_assistant.long_stitch import VerticalStitcher
from document_assistant.video_ui import VideoPreview
from tests.test_long_capture import make_page


class CaptureExportRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = QImage(96, 96, QImage.Format.Format_RGB32)
        self.image.fill(QColor('blue'))

    def test_image_checks_pixels_and_accepts_equivalent_format(self):
        stale = self.image.copy()
        stale.fill(QColor('red'))
        same = self.image.convertToFormat(QImage.Format.Format_RGBA8888)
        clipboard = Mock()
        clipboard.image.side_effect = [stale, same]
        with patch.object(QApplication, 'clipboard', return_value=clipboard):
            screen_capture.copy_image(self.image)
            self.assertEqual(clipboard.setImage.call_count, 2)
            clipboard.image.side_effect = None
            clipboard.image.return_value = stale
            with self.assertRaises(OSError):
                screen_capture.copy_image(self.image)

    def test_file_requires_exactly_the_requested_url(self):
        target = self.root / 'new.mp4'
        target.touch()
        expected = QUrl.fromLocalFile(str(target))
        old = QUrl.fromLocalFile(str(self.root / 'old.mp4'))
        remote = QUrl('https://example.invalid/new.mp4')
        query = QUrl(expected)
        query.setQuery('old=1')
        fragment = QUrl(expected)
        fragment.setFragment('old')
        responses = []
        for urls in ([old], [remote], [expected, old], [query], [fragment], [expected]):
            mime = QMimeData()
            mime.setUrls(urls)
            responses.append(mime)
        clipboard = Mock()
        clipboard.mimeData.side_effect = responses[:3] + responses[-1:]
        with patch.object(QApplication, 'clipboard', return_value=clipboard):
            screen_capture.copy_file_to_clipboard(target)
            self.assertEqual(clipboard.setMimeData.call_count, 4)
            clipboard.mimeData.side_effect = None
            for invalid in responses[:-1]:
                with self.subTest(urls=invalid.urls()), self.assertRaises(OSError):
                    clipboard.mimeData.return_value = invalid
                    screen_capture.copy_file_to_clipboard(target)

    def test_low_alpha_pixels_that_share_a_premultiplied_value_are_distinct(self):
        wanted = QImage(1, 1, QImage.Format.Format_ARGB32)
        wanted.setPixel(0, 0, 0x01000001)
        stale = wanted.copy()
        stale.setPixel(0, 0, 0x01000002)
        clipboard = Mock()
        clipboard.image.return_value = stale
        with patch.object(QApplication, 'clipboard', return_value=clipboard), self.assertRaises(OSError):
            screen_capture.copy_image(wanted)

    def video_preview(self):
        source = self.root / 'sample.mp4'
        source.write_bytes(b'synthetic' * 64)
        directory = self.root / 'saved'
        controller = SimpleNamespace(settings={'directory': str(directory)}, notify=Mock())
        preview = VideoPreview(source, controller)
        self.addCleanup(preview.release_player)
        preview.show()
        return preview, source, directory, controller

    def test_video_copy_retry_reuses_saved_file(self):
        preview, source, directory, controller = self.video_preview()
        with patch.object(screen_capture, 'copy_file_to_clipboard', side_effect=[OSError('busy'), None]) as copy_file:
            preview.save()
            self.assertTrue(preview.isVisible())
            self.assertIn('busy', preview.error.text())
            self.assertEqual(controller.last_video.read_bytes(), source.read_bytes())
            preview.save()
        self.assertFalse(preview.isVisible())
        self.assertEqual(list(directory.iterdir()), [controller.last_video])
        self.assertEqual(copy_file.call_args_list[0], copy_file.call_args_list[1])

    def test_video_retry_stays_with_original_export_if_it_was_moved(self):
        preview, source, directory, controller = self.video_preview()
        with patch.object(screen_capture, 'copy_file_to_clipboard', side_effect=OSError('busy')):
            preview.save_button.click()
        original = preview.saved_path
        moved = original.rename(self.root / 'moved.mp4')
        preview.save_button.click()
        self.assertTrue(preview.isVisible())
        self.assertEqual(preview.saved_path, original)
        self.assertEqual(list(directory.iterdir()), [])
        self.assertEqual(source.read_bytes(), moved.read_bytes())
        controller.notify.assert_not_called()
        moved.rename(original)
        preview.save_button.click()
        self.assertFalse(preview.isVisible())
        self.assertEqual(list(directory.iterdir()), [original])
        controller.notify.assert_called_once()

    def test_video_save_ignores_a_reentrant_shortcut_during_clipboard_retry(self):
        preview, _, directory, controller = self.video_preview()
        clipboard = Mock()
        clipboard.mimeData.side_effect = lambda: (
            clipboard.setMimeData.call_args.args[0] if clipboard.mimeData.call_count > 1 else None
        )
        with patch.object(QApplication, 'clipboard', return_value=clipboard):
            with patch.object(QApplication, 'processEvents', side_effect=preview.save):
                preview.save_button.click()
        self.assertFalse(preview.isVisible())
        self.assertEqual(list(directory.iterdir()), [controller.last_video])
        controller.notify.assert_called_once()

    def test_diagnostics_work_without_source_and_rollback_partial_writes(self):
        page = make_page()
        current = [page.copy(0, 0, 900, 900)]
        screen = SimpleNamespace(geometry=lambda: QRect(0, 0, 900, 900),
                                 availableGeometry=lambda: QRect(0, 0, 1100, 1200))
        session = LongCaptureSession(screen, QRectF(0, 0, 900, 900), 'Alt+S', grabber=lambda: current[0])
        self.addCleanup(session.cancel)
        session.diagnostic_home = self.root
        with patch('document_assistant.long_capture.CaptureKeys'):
            session.start()
        session.timer.stop()
        for offset in (120, 1500, 240, 2000):
            current[0] = page.copy(0, offset, 900, 900)
            session.poll()
        self.assertFalse((self.root / 'capture-diagnostics').exists())
        failure = session.diagnostic_failure
        expected_images = {
            'reference.png': page.copy(0, 120, 900, 900),
            'first-failed.png': page.copy(0, 1500, 900, 900),
            'latest-reference.png': page.copy(0, 240, 900, 900),
            'latest-failed.png': current[0],
            'captured.png': session.stitcher.image(),
        }
        for suffix in ('.py', '.pyc'):
            with self.subTest(module_suffix=suffix):
                with patch('document_assistant.long_stitch.__file__', str(self.root / ('long_stitch' + suffix))):
                    session.controls.diagnostic_button.click()
                bundle = session.diagnostic_path
                report = json.loads((bundle / 'report.json').read_text(encoding='utf-8'))
                self.assertIsNone(report['source_sha256'])
                self.assertRegex(report['loaded_code_sha256'], r'^[a-f0-9]{64}$')
                self.assertEqual(report['first_failure']['status'], 'no_overlap')
                self.assertEqual(report['latest_failure']['status'], 'no_overlap')
                self.assertEqual(report['recent_results'], list(session.trace))
                self.assertEqual(report['current_capture']['height'], expected_images['captured.png'].height())
                self.assertTrue(report['context'])
                context_images = {}
                for entry, sample in zip(report['context'], failure['context'], strict=True):
                    self.assertEqual(entry['status'], sample['event']['status'])
                    context_images[entry['file']] = sample['image']
                images = {**expected_images, **context_images}
                self.assertEqual({file.name for file in bundle.iterdir()}, {*images, 'report.json'})
                for name, image in images.items():
                    self.assertEqual(QImage(str(bundle / name)), image, name)
                self.assertEqual(VerticalStitcher(images['reference.png']).append(images['first-failed.png']).status,
                                 'no_overlap')

        previous = set(bundle.parent.iterdir())
        previous_report = (bundle / 'report.json').read_bytes()
        real_save = QImage.save
        real_write_text = Path.write_text

        def fail_after_writing_image(image, path, *args):
            result = real_save(image, path, *args)
            return result and not path.endswith('first-failed.png')

        def fail_after_writing_report(path, data, **kwargs):
            real_write_text(path, data[:32], **kwargs)
            raise OSError('disk full')

        for failure_patch, error in (
            (patch.object(QImage, 'save', fail_after_writing_image), 'first-failed.png'),
            (patch.object(Path, 'write_text', fail_after_writing_report), 'disk full'),
            (patch.object(Path, 'rename', side_effect=OSError('commit blocked')), 'commit blocked'),
        ):
            with self.subTest(error=error), failure_patch:
                session.controls.diagnostic_button.click()
                self.assertIn(error, session.controls.diagnostic_hint.toolTip())
                self.assertIn('保存失败', session.controls.diagnostic_hint.text())
                self.assertEqual(set(bundle.parent.iterdir()), previous)
                self.assertEqual(session.diagnostic_path, bundle)
                self.assertEqual((bundle / 'report.json').read_bytes(), previous_report)
        session.controls.diagnostic_button.click()
        self.assertEqual(set(bundle.parent.iterdir()), previous | {session.diagnostic_path})
        self.assertTrue((session.diagnostic_path / 'report.json').is_file())
        self.assertFalse(session.done)
