import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from document_assistant import screen_capture
from document_assistant.capture_hud import CaptureHistory
from document_assistant.gui import GalleryCard, MainWindow, ThumbnailCanvas
from document_assistant.settings_dialog import SettingsDialog


class GalleryStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.history = CaptureHistory(self.home)
        self.image = QImage(12, 8, QImage.Format.Format_RGB32)
        self.image.fill(0xff234567)

    def window(self):
        w = MainWindow(self.home)
        self.addCleanup(w.close)
        return w

    def _card_by_name(self, window: MainWindow, filename: str) -> GalleryCard:
        for card in window._gallery_cards:
            thumb = card.findChild(ThumbnailCanvas)
            if thumb is not None and thumb.path.name == filename:
                return card
        self.fail(f'Card for {filename} not found')

    def test_disappearing_image_during_refresh_keeps_other_cards(self):
        directory = self.home / 'gallery'
        directory.mkdir()
        for name in ('keep.png', 'changing.png'):
            self.assertTrue(self.image.save(str(directory / name)))
        (self.home / 'screenshot.json').write_text(json.dumps({'directory': str(directory)}), encoding='utf-8')
        window = self.window()
        disappearing = directory / 'changing.png'
        real_stat = Path.stat
        def stat(path, *args, **kwargs):
            if path == disappearing:
                raise PermissionError('file is being moved')
            return real_stat(path, *args, **kwargs)
        with patch.object(Path, 'stat', stat):
            window.refresh_recent()
        self.assertEqual(window.recent_count.text(), '最近 1 项')
        self._card_by_name(window, 'keep.png')

    def test_switching_gallery_filters_clears_previous_spacer_rows(self):
        directory = self.home / 'gallery'
        directory.mkdir()
        for index in range(5):
            self.assertTrue(self.image.save(str(directory / f'{index}.png')))
        (directory / 'sample.mp4').touch()
        (self.home / 'screenshot.json').write_text(json.dumps({'directory': str(directory)}), encoding='utf-8')
        window = self.window()
        for kind, spacer in [('video', 1), ('all', 2), ('history', None)]:
            window.set_gallery_filter(kind)
            layout = window.gallery_layout
            self.assertEqual([r for r in range(layout.rowCount()) if layout.rowStretch(r)],
                             [spacer] if spacer is not None else [])

    def test_every_card_action_receives_the_corresponding_path(self):
        for name, legacy_tab, methods in [
            ('img.png', False, ['copy_recent_image', 'pin_recent_image', 'beautify_recent_image', 'edit_recent_image']),
            ('hist.png', True, ['copy_recent_image', 'pin_recent_image', 'beautify_recent_image', 'save_history_image']),
            ('clip.mp4', False, ['open_path', 'copy_recent_file', 'open_path']),
        ]:
            path = self.home / name
            handlers = Mock()
            card = GalleryCard(path, 123, 10, False, handlers, is_history=legacy_tab)
            buttons = card.findChildren(QPushButton, 'cardAction')
            self.assertEqual(len(buttons), len(methods))
            for button, method in zip(buttons, methods):
                handlers.reset_mock()
                button.click()
                expected = path.parent if button.text() == '所在目录' else path
                getattr(handlers, method).assert_called_once_with(expected)

    def test_real_button_clicks_on_temp_files_cover_all_eleven_gallery_paths(self):
        directory = self.home / 'gallery'
        directory.mkdir()
        (self.home / 'screenshot.json').write_text(json.dumps({'directory': str(directory)}), encoding='utf-8')
        jpg_path = directory / 'shot.jpg'
        self.assertTrue(self.image.save(str(jpg_path), 'JPG', 95))
        mp4_path = directory / 'clip.mp4'
        mp4_path.write_bytes(b'synthetic-mp4')
        hist_path = self.history.record(self.image)
        self.assertIsNotNone(hist_path)

        w = self.window()
        pinned, beautified, edited = [], [], []
        w.capture_controller = SimpleNamespace(
            settings={'hotkey': 'Alt+S', 'directory': str(directory), 'save_copy_history': True},
            pin_image=lambda img: pinned.append(img.size()),
            beautify_image=lambda img: beautified.append(img.size()),
            edit_image=lambda img: edited.append(img.size()),
            last_saved=None,
            tray=None,
            exiting=True,
            shutdown=lambda: None,
        )

        # 1) Regular JPEG card: 复制 / 贴图 / 美化 / 标注 (4 buttons)
        w.set_gallery_filter('image')
        jpg_card = self._card_by_name(w, 'shot.jpg')
        jpg_buttons = {b.text(): b for b in jpg_card.findChildren(QPushButton, 'cardAction')}
        self.assertEqual(set(jpg_buttons), {'复制', '贴图', '美化', '标注'})
        QTest.mouseClick(jpg_buttons['复制'], Qt.MouseButton.LeftButton)
        self.assertEqual(self.app.clipboard().image().size(), self.image.size())
        self.assertIn('shot.jpg', w.statusBar().currentMessage())
        QTest.mouseClick(jpg_buttons['贴图'], Qt.MouseButton.LeftButton)
        QTest.mouseClick(jpg_buttons['美化'], Qt.MouseButton.LeftButton)
        QTest.mouseClick(jpg_buttons['标注'], Qt.MouseButton.LeftButton)
        self.assertEqual(pinned, [self.image.size()])
        self.assertEqual(beautified, [self.image.size()])
        self.assertEqual(edited, [self.image.size()])

        # 2) History card: 复制 / 贴图 / 美化 / 保存 (4 buttons)
        w.set_gallery_filter('history')
        hist_card = self._card_by_name(w, hist_path.name)
        hist_buttons = {b.text(): b for b in hist_card.findChildren(QPushButton, 'cardAction')}
        self.assertEqual(set(hist_buttons), {'复制', '贴图', '美化', '保存'})
        QTest.mouseClick(hist_buttons['复制'], Qt.MouseButton.LeftButton)
        self.assertEqual(self.app.clipboard().image().size(), self.image.size())
        self.assertIn(hist_path.name, w.statusBar().currentMessage())
        QTest.mouseClick(hist_buttons['贴图'], Qt.MouseButton.LeftButton)
        QTest.mouseClick(hist_buttons['美化'], Qt.MouseButton.LeftButton)
        self.assertEqual(len(pinned), 2)
        self.assertEqual(len(beautified), 2)
        before_pngs = set(directory.glob('*.png'))
        QTest.mouseClick(hist_buttons['保存'], Qt.MouseButton.LeftButton)
        after_pngs = set(directory.glob('*.png'))
        created_pngs = after_pngs - before_pngs
        self.assertEqual(len(created_pngs), 1)
        saved_png = next(iter(created_pngs))
        self.assertEqual(QImage(str(saved_png)).size(), self.image.size())
        self.assertIn('已保存到', w.statusBar().currentMessage())

        # 3) Video card: 播放 / 复制文件 / 所在目录 (3 buttons)
        w.set_gallery_filter('video')
        vid_card = self._card_by_name(w, 'clip.mp4')
        vid_buttons = {b.text(): b for b in vid_card.findChildren(QPushButton, 'cardAction')}
        self.assertEqual(set(vid_buttons), {'播放', '复制文件', '所在目录'})
        opened_urls = []
        with patch.object(QDesktopServices, 'openUrl', side_effect=lambda url: (opened_urls.append(url), True)[1]):
            QTest.mouseClick(vid_buttons['播放'], Qt.MouseButton.LeftButton)
            QTest.mouseClick(vid_buttons['所在目录'], Qt.MouseButton.LeftButton)
        self.assertEqual(
            opened_urls,
            [QUrl.fromLocalFile(str(mp4_path.resolve())), QUrl.fromLocalFile(str(directory.resolve()))],
        )
        copied_files = []
        with patch.object(screen_capture, 'copy_file_to_clipboard', side_effect=copied_files.append, create=True):
            QTest.mouseClick(vid_buttons['复制文件'], Qt.MouseButton.LeftButton)
        self.assertEqual(copied_files, [mp4_path])
        self.assertIn('clip.mp4', w.statusBar().currentMessage())

    def test_filters_include_exported_jpegs_and_all_twenty_history_items(self):
        directory = self.home / 'gallery'
        directory.mkdir()
        (self.home / 'screenshot.json').write_text(json.dumps({'directory': str(directory)}), encoding='utf-8')
        for ext in ['png', 'JPG', 'jpeg']:
            self.assertTrue(self.image.save(str(directory / ('pic.' + ext))))
        (directory / 'clip.mp4').touch()
        w = self.window()
        for group, count in [('all', 4), ('image', 3), ('video', 1)]:
            w.set_gallery_filter(group)
            self.assertEqual(len(w._gallery_cards), count)
        w.set_gallery_filter('image')
        for name in ('pic.png', 'pic.JPG', 'pic.jpeg'):
            thumb = self._card_by_name(w, name).findChild(ThumbnailCanvas)
            self.assertIsNotNone(thumb.pixmap)
            self.assertFalse(thumb.pixmap.isNull())
            self.assertEqual(thumb.dims_text, '12×8')
        # Unreadable JPEG renders safely offscreen without crashing.
        corrupt = directory / 'broken.jpg'
        corrupt.write_bytes(b'not-a-jpeg')
        corrupt_thumb = ThumbnailCanvas(corrupt, False, 10, False)
        corrupt_thumb.resize(220, 148)
        self.assertFalse(corrupt_thumb.grab().isNull())

        for _ in range(20):
            self.assertIsNotNone(self.history.record(self.image))
        w.set_gallery_filter('history')
        self.assertEqual(len(w._gallery_cards), 20)
        self.assertEqual(w.recent_count.text(), '最近 20 项')

    def test_prune_never_deletes_newly_recorded_item_on_tied_mtime(self):
        history = CaptureHistory(self.home, limit=2)
        first = history.record(self.image)
        second = history.record(self.image)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        tied_ns = 1_700_000_000_000_000_000
        os.utime(first, ns=(tied_ns, tied_ns))
        os.utime(second, ns=(tied_ns, tied_ns))
        original_rename = Path.rename

        def rename_with_tied_mtime(src, dst):
            result = original_rename(src, dst)
            os.utime(dst, ns=(tied_ns, tied_ns))
            return result

        with patch.object(Path, 'rename', rename_with_tied_mtime):
            newest = history.record(self.image)
        self.assertIsNotNone(newest)
        self.assertTrue(newest.exists())
        remaining = [entry[2] for entry in history.entries()]
        self.assertEqual(len(remaining), 2)
        self.assertIn(newest, remaining)

    def test_prune_and_clear_preserve_manual_legacy_and_replaced_files(self):
        history = CaptureHistory(self.home, limit=2)
        history.directory.mkdir()
        manual = history.directory / '截图_20261129_120000.png'
        custom_manual = history.directory / 'notes.png'
        legacy = history.directory / '剪贴_20261129_120000_123.png'
        replaced = history.record(self.image)
        for p in (manual, custom_manual, legacy, replaced):
            self.assertTrue(self.image.save(str(p)))
        manual_bytes = manual.read_bytes()
        for _ in range(3):
            self.assertIsNotNone(history.record(self.image))
        self.assertEqual(len(history.entries()), 3)  # Two owned and one visible legacy record.
        self.assertFalse(history.delete(manual))
        self.assertFalse(history.delete(custom_manual))
        self.assertFalse(history.delete(replaced))
        with self.assertRaisesRegex(OSError, '2 条历史记录.*1 条旧版'):
            history.clear()
        for p in (manual, custom_manual, legacy, replaced):
            self.assertEqual(p.read_bytes(), manual_bytes)
        w = self.window()
        w.set_gallery_filter('history')
        legacy_card = self._card_by_name(w, legacy.name)
        del_btn = legacy_card.findChild(QPushButton, 'cardDelete')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Cancel):
            del_btn.click()
        self.assertTrue(legacy.exists())
        legacy_card = self._card_by_name(w, legacy.name)
        del_btn = legacy_card.findChild(QPushButton, 'cardDelete')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            del_btn.click()
        self.assertFalse(legacy.exists())
        self.assertIn('已移除历史记录', w.statusBar().currentMessage())
        for p in (manual, custom_manual, replaced):
            self.assertEqual(p.read_bytes(), manual_bytes)

    def test_concurrent_writes_with_identical_timestamps_are_distinct_and_complete(self):
        now = datetime(2026, 11, 29, 12)
        with ThreadPoolExecutor(max_workers=4) as workers:
            paths = list(workers.map(lambda _: self.history.record(self.image, now), range(8)))
        self.assertEqual(len(set(paths)), 8)
        self.assertEqual({entry[2] for entry in self.history.entries()}, set(paths))
        for path in paths:
            self.assertEqual(QImage(str(path)).size(), self.image.size())
        self.assertFalse(list(self.history.directory.glob('*.tmp')))

    def test_partial_or_failed_deletions_show_the_actual_outcome(self):
        protected = self.history.record(self.image)
        removable = self.history.record(self.image)
        legacy = self.history.directory / '剪贴_20261129_120001_456.png'
        manual = self.history.directory / 'manual_keep.png'
        self.assertTrue(self.image.save(str(legacy)))
        self.assertTrue(self.image.save(str(manual)))
        manual_bytes = manual.read_bytes()

        w = self.window()
        w.set_gallery_filter('history')
        dialog = SettingsDialog(w)
        self.addCleanup(dialog.close)
        clear_btn = next(b for b in dialog.findChildren(QPushButton) if b.text() == '清空')
        original_unlink = Path.unlink

        def unlink(path, *args, **kwargs):
            if path in (protected, legacy):
                raise PermissionError('locked')
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, 'unlink', unlink):
            # 1) Clicking real trash button on locked owned history item shows failure feedback.
            protected_del = self._card_by_name(w, protected.name).findChild(QPushButton, 'cardDelete')
            protected_del.click()
            self.assertIn('移除失败', w.statusBar().currentMessage())
            self.assertTrue(protected.exists())

            # 2) Confirming legacy deletion when file is locked also shows failure feedback.
            legacy_del = self._card_by_name(w, legacy.name).findChild(QPushButton, 'cardDelete')
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
                legacy_del.click()
            self.assertIn('移除失败', w.statusBar().currentMessage())
            self.assertTrue(legacy.exists())

            # 3) Clicking real 清空 button in SettingsDialog removes only unlocked owned item and reports partial outcome.
            clear_btn.click()
            self.assertIn('已移除 1 条', dialog.status.text())
            self.assertIn('1 条删除失败', dialog.status.text())
            self.assertIn('1 条旧版记录', dialog.status.text())
        self.assertFalse(removable.exists())
        self.assertEqual({entry[2] for entry in self.history.entries()}, {protected, legacy})
        self.assertEqual(manual.read_bytes(), manual_bytes)
        self.assertEqual(len(w._gallery_cards), 2)


if __name__ == '__main__':
    unittest.main()
