"""Frosted capture controls and shared annotation editor styles."""
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame

# Capture overlay. Keep the light editor palette separate.
SELECTION_COLOR = '#59bfff'
CORNER_COLOR = '#9ddeff'
HANDLE_COLOR = '#238cdd'
DOCK_ICON = '#e4edf8'
DOCK_ACCENT = '#92deff'
DOCK_INK = '#092f50'
PIN_ICON = '#ffcf82'
BADGE_FILL = '#ed12243a'
BADGE_EDGE = '#5584c6f5'
ICON_COLOR = '#374151'
ACTIVE_ICON_COLOR = '#4f46e5'
MUTED_ICON_COLOR = '#6b7280'

PANEL_STYLE = '''
QFrame#selectionPanel, QFrame#styleSubBar {
    background:#fafaff;
    border:1px solid rgba(99,102,241,42);
    border-radius:12px;
}
QFrame#selectionPanel[frosted="true"],
QFrame#styleSubBar[frosted="true"] {
    background:transparent;
    border:0;
}
QPushButton {
    font-family:"Microsoft YaHei UI";
    font-size:12px;
    color:#374151;
    background:transparent;
    border:1px solid transparent;
    border-radius:8px;
    padding:4px 8px;
}
QPushButton:hover {
    background:rgba(99,102,241,18);
    color:#1e1b4b;
}
QPushButton:focus {
    border-color:rgba(99,102,241,115);
}
QPushButton:checked {
    color:#4f46e5;
    background:rgba(99,102,241,30);
    border:1px solid transparent;
    font-weight:600;
}
QPushButton:checked:hover {
    background:rgba(99,102,241,42);
}
QPushButton:pressed {
    background:rgba(99,102,241,46);
}
QPushButton:disabled {
    color:#9ca3af;
    background:transparent;
    border-color:transparent;
}
QPushButton#modeMenuButton {
    color:#1e1b4b;
    background:rgba(99,102,241,16);
    border:1px solid rgba(99,102,241,42);
    border-radius:8px;
    padding:0 20px 0 9px;
    font-size:12px;
    font-weight:600;
}
QPushButton#modeMenuButton:hover {
    background:rgba(99,102,241,26);
    border-color:rgba(99,102,241,76);
}
QPushButton#modeMenuButton:pressed, QPushButton#modeMenuButton[menuOpen="true"] {
    background:rgba(99,102,241,34);
    border-color:#6366f1;
    color:#4f46e5;
}
QPushButton#modeMenuButton:disabled {
    color:#9ca3af;
    background:rgba(99,102,241,8);
    border-color:transparent;
}
QPushButton#moreActionsButton {
    color:#374151;
    background:transparent;
    border:1px solid transparent;
    border-radius:8px;
    padding:0;
}
QPushButton#moreActionsButton:hover {
    background:rgba(99,102,241,18);
    color:#1e1b4b;
}
QPushButton#moreActionsButton[activeTool="true"], QPushButton#moreActionsButton[menuOpen="true"] {
    color:#4f46e5;
    background:rgba(99,102,241,30);
}
QPushButton#saveSelection {
    color:#1e1b4b;
    background:rgba(99,102,241,14);
    border:1px solid rgba(99,102,241,54);
    border-radius:8px;
    padding:0 10px;
    font-size:12px;
    font-weight:600;
}
QPushButton#saveSelection:hover {
    background:rgba(99,102,241,26);
    border-color:rgba(99,102,241,105);
    color:#312e81;
}
QPushButton#saveSelection:pressed {
    background:rgba(99,102,241,38);
}
QPushButton#saveSelection:disabled {
    color:#9ca3af;
    background:transparent;
    border-color:transparent;
}
QPushButton#cancelSelection {
    color:#6b7280;
    background:transparent;
    border:1px solid transparent;
    border-radius:8px;
    padding:0;
}
QPushButton#cancelSelection:hover {
    background:rgba(239,68,68,26);
    border-color:rgba(239,68,68,48);
}
QPushButton#cancelSelection:pressed {
    background:rgba(239,68,68,42);
}
QPushButton#confirmSelection {
    color:#ffffff;
    background:qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6366f1, stop:1 #4f46e5);
    border:1px solid rgba(79,70,229,130);
    border-radius:8px;
    padding:0 11px;
    font-weight:600;
}
QPushButton#confirmSelection:hover {
    background:qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #7477f6, stop:1 #5b54eb);
    border-color:rgba(99,102,241,165);
}
QPushButton#confirmSelection:pressed {
    background:#4338ca;
}
QPushButton#skipCountdown {
    color:#ffffff;
    background:qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #10b981, stop:1 #059669);
    border:1px solid rgba(5,150,105,130);
    border-radius:8px;
    padding:0 11px;
    font-weight:600;
}
QPushButton#skipCountdown:hover {
    background:#059669;
}
QPushButton#noticeAction {
    color:#4f46e5;
    background:rgba(99,102,241,16);
    border:1px solid rgba(99,102,241,44);
    border-radius:6px;
    padding:2px 8px;
    font-size:11px;
    font-weight:600;
}
QPushButton#noticeAction:hover {
    background:rgba(99,102,241,28);
    border-color:rgba(99,102,241,85);
}
QPushButton#colorChoice {
    border:1.5px solid rgba(30,27,75,48);
    border-radius:9px;
    padding:0;
}
QPushButton#colorChoice:hover {
    border-color:rgba(79,70,229,150);
}
QPushButton#colorChoice:checked {
    border:2.5px solid #4f46e5;
}
QPushButton#sizePreset {
    background:rgba(99,102,241,10);
    border:1px solid transparent;
    border-radius:6px;
    padding:0;
}
QPushButton#sizePreset:hover {
    background:rgba(99,102,241,22);
}
QPushButton#sizePreset:checked {
    background:rgba(99,102,241,32);
    border-color:transparent;
}
QLabel, QLabel#selectionHint {
    font-family:"Microsoft YaHei UI";
    font-size:12px;
    color:#6b7280;
    background:transparent;
    border:0;
}
QLabel#styleHint {
    font-family:"Microsoft YaHei UI";
    font-size:11px;
    color:#7c8496;
    background:transparent;
    border:0;
}
QSpinBox {
    color:#1e1b4b;
    font-size:12px;
    font-weight:600;
    background:rgba(99,102,241,14);
    border:1px solid rgba(99,102,241,42);
    border-radius:6px;
    padding:1px 4px 1px 6px;
}
QSpinBox:focus {
    border-color:#6366f1;
    background:#ffffff;
}
QSpinBox::up-button, QSpinBox::down-button {
    subcontrol-origin:border;
    width:16px;
    border:0;
    border-left:1px solid rgba(99,102,241,28);
    background:rgba(99,102,241,10);
}
QSpinBox::up-button {
    subcontrol-position:top right;
    border-top-right-radius:5px;
}
QSpinBox::down-button {
    subcontrol-position:bottom right;
    border-bottom-right-radius:5px;
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background:rgba(99,102,241,28);
}
QSpinBox::up-arrow, QSpinBox::down-arrow {
    image:none;
    width:0;
    height:0;
}
QComboBox#captureAudio {
    font-family:"Microsoft YaHei UI";
    font-size:12px;
    color:#1e1b4b;
    background:rgba(99,102,241,14);
    border:1px solid rgba(99,102,241,36);
    border-radius:7px;
    padding:3px 8px;
}
QComboBox#captureAudio:hover {
    background:rgba(99,102,241,24);
}
QComboBox#captureAudio:focus {
    border-color:#6366f1;
}
QComboBox#captureAudio QAbstractItemView {
    background:#ffffff;
    color:#1e1b4b;
    selection-background-color:#eef2ff;
    selection-color:#4f46e5;
    border:1px solid rgba(99,102,241,48);
}
QFrame#selectionDivider {
    background:rgba(99,102,241,34);
    border:0;
}
QToolTip {
    background:#ffffff;
    color:#1e1b4b;
    border:1px solid rgba(99,102,241,56);
    border-radius:6px;
    padding:5px 9px;
}
'''

MENU_STYLE = '''
QMenu#captureMenu {
    font-family:"Microsoft YaHei UI";
    font-size:12px;
    color:#e4edf8;
    background:#14263d;
    border:1px solid #405b79;
    border-radius:10px;
    padding:5px;
}
QMenu#captureMenu::item {
    padding:6px 14px 6px 10px;
    border-radius:6px;
    margin:1px 0;
}
QMenu#captureMenu::item:selected {
    background:#284d70;
    color:#ffffff;
}
QMenu#captureMenu::item:disabled {
    color:#9ca3af;
    background:transparent;
}
QMenu#captureMenu::separator {
    height:1px;
    background:rgba(182,216,248,48);
    margin:4px 8px;
}
QMenu#captureMenu::indicator {
    width:14px;
    height:14px;
    margin-left:4px;
}
'''


DOCK_STYLE = '''
QFrame#selectionPanel, QFrame#annotationOptions { background:transparent; border:0; }
QPushButton {
    background:transparent; border:1px solid transparent; border-radius:9px; padding:0;
    color:#eaf4ff; font:12px "Microsoft YaHei UI";
}
QPushButton:focus { border-color:rgba(169,218,255,90); }
QPushButton:hover, QPushButton[menuOpen="true"] { background:rgba(207,234,255,32); }
QPushButton:checked, QPushButton[activeTool="true"] {
    background:rgba(67,172,255,48); border-color:rgba(126,210,255,76);
}
QPushButton:pressed { background:rgba(146,210,255,56); }
QPushButton#pinSelection:hover { background:rgba(255,196,99,38); }
QPushButton#cancelSelection:hover { background:#c24756; }
QPushButton#confirmSelection {
    color:#092f50; font-weight:600; border-color:rgba(218,248,255,152);
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a4edff,stop:1 #65b5ff);
}
QPushButton#confirmSelection:hover { background:#a7e6ff; }
QPushButton#confirmSelection:pressed { background:#60aeed; }
QPushButton#modeMenuButton { padding:0 21px 0 8px; font-weight:600; }
QPushButton#modeMenuButton:focus { border-color:transparent; color:#a4e3ff; }
QPushButton#modeMenuButton:hover { background:rgba(203,229,255,32); }
QPushButton#skipCountdown { padding:0 8px; background:#246098; }
QPushButton:disabled, QPushButton#confirmSelection:disabled {
    color:#a4b4c8; background:transparent; border-color:transparent;
}
QFrame#selectionDivider { background:rgba(182,216,248,55); border:0; }
QLabel { color:#dae8fa; font:12px "Microsoft YaHei UI"; background:transparent; }
QLabel#styleHint { color:#bfcee1; font-size:11px; }
QPushButton#colorChoice { border:1px solid rgba(255,255,255,100); border-radius:8px; }
QPushButton#colorChoice:hover { border-color:white; }
QPushButton#colorChoice:checked { border:2px solid #98ddff; }
QSpinBox {
    background:rgba(208,231,255,30); color:#f2f7ff; border:0; border-radius:6px;
    font:600 12px "Segoe UI"; padding:0 4px 0 5px;
}
QSpinBox::up-button, QSpinBox::down-button { width:16px; border:0; background:transparent; }
QSpinBox::up-arrow, QSpinBox::down-arrow { image:none; width:0; height:0; }
QLabel#selectionHint { color:#d3e3f5; background:transparent; font:12px "Microsoft YaHei UI"; }
QComboBox#captureAudio {
    background:#344d68; color:#f0f6ff; border:0; border-radius:7px; padding:3px 8px;
}
QComboBox#captureAudio QAbstractItemView {
    background:#192c44; color:#f0f6ff; selection-background-color:#315a7c;
}
QToolTip { color:white; background:#192c44; padding:5px 8px; border:1px solid #455e78; }
'''


class CaptureGlassPanel(QFrame):
    """Sample the frozen screen behind each toolbar or message."""

    def __init__(self, overlay, parent=None, *, radius: int = 12, object_name: str = 'selectionPanel'):
        super().__init__(parent if parent is not None else overlay)
        self._overlay = overlay
        self._radius = int(radius)
        self.setObjectName(object_name)
        self.setProperty('frosted', True)
        self._dark_dock = object_name in ('selectionPanel', 'annotationOptions')
        self.setStyleSheet(DOCK_STYLE if self._dark_dock else PANEL_STYLE)

    def paintEvent(self, event):
        overlay = self._overlay
        image = overlay.image
        key = (image.cacheKey(), overlay.width(), overlay.height())
        if getattr(overlay, '_capture_frost_key', None) != key:
            # One low-resolution blur cache per frozen screenshot, shared by all capsules.
            overlay._capture_frost = image.scaled(
                max(1, overlay.width() // 20),
                max(1, overlay.height() // 20),
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            overlay._capture_frost_key = key
        frost = overlay._capture_frost
        origin = self.mapTo(overlay, QPoint(0, 0))
        sx = frost.width() / max(1, overlay.width())
        sy = frost.height() / max(1, overlay.height())
        r = float(self._radius)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()), r, r)
        painter.setClipPath(shape)
        painter.drawImage(
            QRectF(self.rect()),
            frost,
            QRectF(origin.x() * sx, origin.y() * sy, self.width() * sx, self.height() * sy),
        )
        if self._dark_dock:
            glass = QLinearGradient(0, 0, self.width() * .35, self.height() * 2)
            glass.setColorAt(0, QColor(31, 54, 82, 222))
            glass.setColorAt(1, QColor(13, 29, 52, 227))
            painter.fillRect(self.rect(), glass)
            rim = QLinearGradient(0, 0, 0, self.height())
            rim.setColorAt(0, QColor(210, 240, 255, 105))
            rim.setColorAt(1, QColor(142, 195, 247, 35))
            painter.setPen(QPen(rim, 1))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), r, r)
            painter.end()
            return
        # Airy mist-white glass veil (soft lavender cool tint, crisp readability on any wallpaper)
        painter.fillRect(self.rect(), QColor(250, 250, 255, 238))
        # Subtle pearlescent top sheen
        shine = QLinearGradient(0, 0, 0, self.height())
        shine.setColorAt(0.0, QColor(255, 255, 255, 175))
        shine.setColorAt(0.5, QColor(255, 255, 255, 35))
        shine.setColorAt(1.0, QColor(236, 237, 254, 42))
        painter.fillRect(self.rect(), shine)
        # Soft iris hairline rim + crisp white inner top highlight
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(99, 102, 241, 44), 1.0))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), r, r)
        painter.setPen(QPen(QColor(255, 255, 255, 215), 1.0))
        painter.drawLine(int(r), 1, max(int(r), self.width() - int(r)), 1)
        painter.end()


def paint_panel_shadows(painter, panels, overlay=None):
    """Paint airy ambient drop shadows independently beneath each visible capsule."""
    painter.setPen(Qt.PenStyle.NoPen)
    for panel in panels:
        if panel is None or not panel.isVisible():
            continue
        if overlay is not None:
            origin = panel.mapTo(overlay, QPoint(0, 0))
            rect = QRectF(origin.x(), origin.y(), panel.width(), panel.height()).translated(0, 4)
        else:
            rect = QRectF(panel.geometry()).translated(0, 4)
        radius = float(getattr(panel, '_radius', 12))
        for spread, alpha in ((10, 4), (7, 5), (4, 7), (2, 9), (0, 12)):
            painter.setBrush(QColor(4, 16, 36, alpha))
            painter.drawRoundedRect(
                rect.adjusted(-spread, -spread, spread, spread),
                radius + spread * 0.65,
                radius + spread * 0.65,
            )
