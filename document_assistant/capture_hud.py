"""Non-intrusive floating HUD pill and rolling anti-loss clipboard capture history."""
from __future__ import annotations

import os
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from threading import RLock
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QImageReader, QImageWriter, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget


class ToastHud(QWidget):
    """Click-through, non-activating frosted capsule notification that never steals focus."""

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._title = ''
        self._subtitle = ''
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)

    def show_message(self, title: str, subtitle: str = '', duration_ms: int = 1200, screen=None):
        self._title = str(title or '').strip()
        self._subtitle = str(subtitle or '').strip()
        if not self._title:
            return
        font_title = QFont('Microsoft YaHei UI')
        font_title.setPixelSize(13)
        font_title.setBold(True)
        from PySide6.QtGui import QFontMetrics
        fm_title = QFontMetrics(font_title)
        text = self._title if not self._subtitle else f'{self._title} · {self._subtitle}'
        if len(text) > 56:
            text = text[:55] + '…'
        self._display_text = text
        width = max(140, min(520, fm_title.horizontalAdvance(text) + 42))
        height = 38
        self.setFixedSize(width, height)

        target_screen = screen
        if target_screen is None:
            pos = QCursor.pos()
            target_screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        if target_screen is not None:
            area = target_screen.availableGeometry()
            x = area.x() + (area.width() - width) // 2
            y = area.bottom() - height - 36
            self.move(x, y)

        self._timer.start(max(400, int(duration_ms)))
        self.show()
        self.raise_()
        self.update()

    def dismiss(self):
        self._timer.stop()
        if self.isVisible():
            self.hide()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)
        p.fillPath(path, QColor(15, 24, 38, 232))
        p.setPen(QPen(QColor(125, 211, 252, 95), 1.0))
        p.drawPath(path)

        # Crisp status indicator dot
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#38bdf8'))
        p.drawEllipse(QPointF(18, rect.center().y()), 4.0, 4.0)

        font = QFont('Microsoft YaHei UI')
        font.setPixelSize(12)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor('#eef6ff'))
        p.drawText(
            rect.adjusted(28, 0, -14, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            getattr(self, '_display_text', self._title),
        )
        p.end()


class CaptureHistory:
    """Rolling cache of copy-only captures stored inside app home, never touching save dir."""

    _legacy_name = re.compile(r'剪贴_[0-9]{8}_[0-9]{6}_[0-9]{3}(?:_[1-9][0-9]{0,2})?\.png')
    _owned_name = re.compile(r'剪贴_[0-9]{8}_[0-9]{6}_[0-9]{3}_([0-9a-f]{32})\.png')
    _marker = 'SnapFlowHistoryId'
    _lock = RLock()

    def __init__(self, home: Path, limit: int = 20):
        self.directory = (Path(home).resolve() / 'history')
        self.limit = max(1, int(limit))

    @classmethod
    def is_legacy(cls, path: Path) -> bool:
        return cls._legacy_name.fullmatch(path.name) is not None

    def _owned(self, path):
        match = self._owned_name.fullmatch(path.name)
        return bool(match and QImageReader(str(path)).text(self._marker) == match[1])

    def _safe_file(self, path):
        return path.parent == self.directory and path.resolve() == path and path.is_file()

    def record(self, image: QImage, now: datetime | None = None) -> Path | None:
        if image is None or image.isNull():
            return None
        try:
            if self.directory.resolve() != self.directory:
                return None
            self.directory.mkdir(parents=True, exist_ok=True)
            record_id = uuid.uuid4().hex
            data = QByteArray()
            buf = QBuffer(data)
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            writer = QImageWriter(buf, b'png')
            writer.setText(self._marker, record_id)
            if not writer.write(image):
                return None
            buf.close()
            payload = bytes(data)
            stamp = (now or datetime.now()).strftime('%Y%m%d_%H%M%S_%f')[:19]
            target = self.directory / f'剪贴_{stamp}_{record_id}.png'
            with self._lock:
                temp = tempfile.NamedTemporaryFile(dir=self.directory, suffix='.tmp', delete=False)
                temporary = Path(temp.name)
                try:
                    with temp:
                        temp.write(payload)
                    if os.name == 'nt':
                        temporary.rename(target)  # Windows refuses an existing destination.
                    else:
                        os.link(temporary, target)
                finally:
                    temporary.unlink(missing_ok=True)
                self._prune(keep=target)
            return target
        except OSError:
            return None

    def _prune(self, keep: Path | None = None):
        items = [item for item in self.entries() if not self.is_legacy(item[2])]
        if keep is not None:
            items.sort(key=lambda item: item[2] == keep, reverse=True)
        for _, _, old_path in items[self.limit:]:
            self.delete(old_path)

    def entries(self, *, report_errors=False):
        if self.directory.is_symlink() or (self.directory.exists() and self.directory.resolve() != self.directory):
            if report_errors:
                raise OSError('剪贴历史目录为符号链接，出于安全原因未执行清理')
            return []
        if not self.directory.is_dir():
            return []
        ranked = []
        try:
            for child in self.directory.iterdir():
                try:
                    if self._safe_file(child) and (self.is_legacy(child) or self._owned(child)):
                        st = child.stat()
                        ranked.append((st.st_mtime_ns, child.name, (st.st_mtime, st.st_size, child)))
                except FileNotFoundError:
                    continue
        except OSError:
            if report_errors:
                raise
            return []
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in ranked]

    def delete(self, path: Path, *, confirmed_legacy=False) -> bool:
        try:
            target = Path(path)
            with self._lock:
                if self._safe_file(target) and (self._owned(target) or (confirmed_legacy and self.is_legacy(target))):
                    target.unlink()
                    return True
        except OSError:
            pass
        return False

    def clear(self) -> int:
        removed = 0
        failed = legacy = 0
        with self._lock:
            for _, _, path in self.entries(report_errors=True):
                if self.is_legacy(path):
                    legacy += 1
                elif self.delete(path):
                    removed += 1
                else:
                    failed += 1
        if failed or legacy:
            details = [f'已移除 {removed} 条历史记录']
            if failed:
                details.append(f'{failed} 条删除失败，请检查文件权限或占用情况')
            if legacy:
                details.append(f'{legacy} 条旧版记录可在历史页逐条确认移除')
            raise OSError('。'.join(details))
        return removed
