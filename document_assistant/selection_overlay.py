"""Select, annotate and copy a screenshot in one native screen overlay."""
import copy
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal, QSize
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QPainter, QPen, QPixmap, QFont, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QWidget,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QFrame,
    QButtonGroup,
    QLabel,
    QMenu,
    QSizePolicy,
    QSpinBox,
    QComboBox,
)
from .capture_pixels import crop_selection, pixel_scale, selection_pixels
from .capture_icons import line_icon
from .inline_capture import InlineAnnotationCanvas
from .capture_tools import COLOR_CHOICES, COLORS, normalize_tools
from .video_audio import normalize_audio_mode, audio_label

from .capture_material import (
    CaptureGlassPanel,
    MENU_STYLE,
    SELECTION_COLOR,
    CORNER_COLOR,
    HANDLE_COLOR,
    DOCK_ICON,
    DOCK_ACCENT,
    DOCK_INK,
    PIN_ICON,
    BADGE_FILL,
    BADGE_EDGE,
    MUTED_ICON_COLOR,
    paint_panel_shadows,
)

_SIZE_PRESETS = {
    'width': (2, 4, 8),
    'size': (16, 24, 36),
    'brush': (10, 20, 34),
}

_MODES = (
    ('photo', '截图', 'capture', '框选标注，复制或保存图片'),
    ('long', '长截图', 'scroll', '框选区域内滚动，自动拼接长图'),
    ('video', '录屏', 'video', '录制选区为 MP4 视频'),
)

_MODE_META = {key: (label, icon, desc) for key, label, icon, desc in _MODES}

_PRIMARY_ACTION_TEXT = {
    'photo': '复制',
    'long': '开始长截图',
    'video': '开始录屏',
}

_OVERFLOW_TOOL_LABELS = {
    'select': '编辑已有标注',
    'highlighter': '荧光笔',
    'step': '序号标注',
}

_TOOL_STATUS_LABELS = {
    'view': '移动/调整',
    'select': '编辑已有标注',
    'rectangle': '矩形标注',
    'arrow': '箭头标注',
    'pen': '画笔标注',
    'highlighter': '荧光笔',
    'text': '文字标注',
    'step': '序号标注',
    'mask': '马赛克',
}


class SizeDotButton(QPushButton):
    """Compact circular size preset dot (S / M / L) for 1-click stroke sizing."""

    def __init__(self, radius, tooltip, parent=None):
        super().__init__('', parent)
        self._radius = radius
        self.setObjectName('sizePreset')
        self.setCheckable(True)
        self.setFixedSize(24, 24)
        self.setToolTip(tooltip)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(DOCK_ACCENT if self.isChecked() else DOCK_ICON))
        p.drawEllipse(QPointF(self.width() / 2, self.height() / 2), self._radius, self._radius)
        p.end()


class CleanSpinBox(QSpinBox):
    """QSpinBox with crisp antialiased vector chevrons matching mist-white glass."""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(self.palette().text().color(), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx = self.width() - 8.5
        mid = self.height() / 2.0
        uy = mid * 0.52
        p.drawLine(QPointF(cx - 2.6, uy + 1.4), QPointF(cx, uy - 1.3))
        p.drawLine(QPointF(cx, uy - 1.3), QPointF(cx + 2.6, uy + 1.4))
        dy = mid + mid * 0.48
        p.drawLine(QPointF(cx - 2.6, dy - 1.4), QPointF(cx, dy + 1.3))
        p.drawLine(QPointF(cx, dy + 1.3), QPointF(cx + 2.6, dy - 1.4))
        p.end()


class ModeMenuButton(QPushButton):
    """Named mode dropdown trigger with a crisp antialiased chevron."""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = MUTED_ICON_COLOR if not self.isEnabled() else (DOCK_ACCENT if self.property('menuOpen') else DOCK_ICON)
        p.setPen(QPen(QColor(color), 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx = self.width() - 10.5
        cy = self.height() / 2.0 + 0.5
        p.drawLine(QPointF(cx - 3.0, cy - 1.6), QPointF(cx, cy + 1.6))
        p.drawLine(QPointF(cx, cy + 1.6), QPointF(cx + 3.0, cy - 1.6))
        p.end()


class MoreActionsButton(QPushButton):
    """Compact three-dot overflow trigger for secondary tools and actions."""

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if not self.isEnabled():
            color = MUTED_ICON_COLOR
        elif self.property('activeTool') or self.property('menuOpen'):
            color = DOCK_ACCENT
        else:
            color = DOCK_ICON
        p.setBrush(QColor(color))
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        for dx in (-5.2, 0.0, 5.2):
            p.drawEllipse(QPointF(cx + dx, cy), 1.55, 1.55)
        p.end()


class SelectionOverlay(QWidget):
    selected = Signal(object)
    save_selected = Signal(object)
    save_as_selected = Signal(object)
    pin_selected = Signal(object)
    beautify_selected = Signal(object)
    color_picked = Signal(str)
    video_selected = Signal(object)
    long_selected = Signal(object)
    mode_changed = Signal(str)
    video_audio_changed = Signal(str)
    skip_countdown_requested = Signal()
    cancelled = Signal()
    preferences_changed = Signal(object)

    def __init__(self, screen, image, preferences=None, window_rects=None):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool,
        )
        self.screen_ref, self.image = screen, image
        self.window_rects = [QRectF(r) for r in (window_rects or [])]
        self.hovered_window = None
        self._click_candidate_window = None
        self._drag_moved = False
        self.color_format = 'hex'

        self.start = self.end = None
        self.drag = None
        self.origin = None
        self.press = None
        self.hover_pos = None
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setWindowTitle('SnapFlow · 框选截图')
        self.setGeometry(screen.geometry())
        self._pixmap_cache_key = None
        self._bright_pixmap = None
        self._dimmed_pixmap = None
        self._last_dynamic_dirty = QRect()
        self._badge_font = QFont('Microsoft YaHei UI')
        self._badge_font.setPixelSize(12)
        self._win_badge_font = QFont('Microsoft YaHei UI')
        self._win_badge_font.setPixelSize(11)
        self.mode = 'photo'
        self.stop_key = 'Alt+S'
        self.selection_locked = False
        self.long_submitted = False
        self.video_audio_mode = 'silent'
        self.copy_history_enabled = True
        self.canvas = None
        self.crop_origin = None
        self.tool = 'view'
        self.error_text = ''
        self._notice_text = ''
        self._notice_can_switch_move = False
        self._notice_can_reselect = False
        self.saved_path = self.saved_image = None
        self.tool_preferences = normalize_tools(preferences)
        self._compact_wrapped = False
        self._dock_above = False

        # Single floating dock hosting the unified primary toolbar + optional error pill + style sub-bar
        self.actions = QWidget(self)
        self.actions.setObjectName('captureDock')
        self.actions.setStyleSheet('QWidget#captureDock { background:transparent; border:0; }')
        self.actions.setCursor(Qt.CursorShape.ArrowCursor)
        self.toolbar_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.actions)
        self.toolbar_layout.setContentsMargins(0, 0, 0, 0)
        self.toolbar_layout.setSpacing(6)

        self.primary_capsule = CaptureGlassPanel(self, self.actions, radius=14, object_name='selectionPanel')
        self.primary_capsule.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.primary_rows_layout = QVBoxLayout(self.primary_capsule)
        self.primary_rows_layout.setContentsMargins(7, 5, 7, 5)
        self.primary_rows_layout.setSpacing(4)

        self.action_layout = QHBoxLayout()
        self.action_layout.setContentsMargins(0, 0, 0, 0)
        self.action_layout.setSpacing(3)
        self.primary_rows_layout.addLayout(self.action_layout)

        self.compact_commit_row = QHBoxLayout()
        self.compact_commit_row.setContentsMargins(0, 0, 0, 0)
        self.compact_commit_row.setSpacing(4)
        self.primary_rows_layout.addLayout(self.compact_commit_row)

        self.toolbar_layout.addWidget(self.primary_capsule, 0, Qt.AlignmentFlag.AlignRight)

        # 1) Named mode dropdown menu inside the toolbar (replaces separate side mode bar)
        self.mode_button = ModeMenuButton('截图', self.primary_capsule)
        self.mode_button.setObjectName('modeMenuButton')
        self.mode_button.setFixedHeight(30)
        self.mode_button.setIcon(line_icon('capture', DOCK_ICON))
        self.mode_button.setIconSize(QSize(15, 15))
        self.mode_button.setAccessibleName('切换模式')
        self.mode_button.setToolTip('切换模式：截图 / 长截图 / 录屏')
        self.mode_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_button.clicked.connect(self._open_mode_menu)
        self.action_layout.addWidget(self.mode_button)

        self.mode_menu = self._make_menu()
        self.mode_menu.aboutToHide.connect(lambda: self._set_menu_open(self.mode_button, False))
        self.mode_action_group = QActionGroup(self)
        self.mode_action_group.setExclusive(True)
        self.mode_actions = {}
        for key, label, icon_name, desc in _MODES:
            action = QAction(line_icon(icon_name, DOCK_ICON), label, self.mode_menu)
            action.setCheckable(True)
            action.setToolTip(desc)
            action.triggered.connect(lambda _=False, value=key: self.set_mode(value, True))
            self.mode_action_group.addAction(action)
            self.mode_menu.addAction(action)
            self.mode_actions[key] = action
        self.mode_actions['photo'].setChecked(True)

        # Video audio selector (shown inline when mode == 'video')
        self.video_audio_combo = QComboBox(self.primary_capsule)
        self.video_audio_combo.setObjectName('captureAudio')
        self.video_audio_combo.addItem('无声', 'silent')
        self.video_audio_combo.addItem('有声（电脑声音）', 'system')
        self.video_audio_combo.setAccessibleName('录屏声音')
        self.video_audio_combo.setToolTip('有声：录入默认播放设备的电脑声音，不录麦克风；无声：只录画面')
        self.video_audio_combo.setFixedHeight(30)
        self.video_audio_combo.setMinimumWidth(104)
        self.video_audio_combo.currentIndexChanged.connect(
            lambda: self.set_video_audio_mode(self.video_audio_combo.currentData(), True)
        )
        self.action_layout.addWidget(self.video_audio_combo)
        self.video_audio_combo.hide()

        # Pre-selection hint (shown only before a selection is drawn)
        self.preselect_divider = QFrame(self.primary_capsule)
        self.preselect_divider.setObjectName('selectionDivider')
        self.preselect_divider.setFixedSize(1, 16)
        self.action_layout.addWidget(self.preselect_divider)

        self.hint_label = QLabel(self.primary_capsule)
        self.hint_label.setObjectName('selectionHint')
        self.action_layout.addWidget(self.hint_label)

        # 2) Common annotation tools (kept directly visible in photo mode)
        self.photo_controls = []
        self.mode_divider = QFrame(self.primary_capsule)
        self.mode_divider.setObjectName('selectionDivider')
        self.mode_divider.setFixedSize(1, 16)
        self.action_layout.addWidget(self.mode_divider)
        self.photo_controls.append(self.mode_divider)

        self.tool_buttons = {}
        self._tool_icon_names = {}
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(False)
        for key, title, icon in [
            ('view', '移动/调整选区 (V) · 拖拽选区或四边调整（不误动笔迹）', 'cursor'),
            ('rectangle', '矩形标注 (R) · 再次点击切回移动/调整', 'rectangle'),
            ('arrow', '箭头标注 (A) · 再次点击切回移动/调整', 'arrow'),
            ('pen', '画笔标注 (B / P) · 再次点击切回移动/调整', 'pen'),
            ('mask', '马赛克 (M) · 再次点击切回移动/调整', 'mask'),
            ('text', '文字标注 (T) · 再次点击切回移动/调整', 'text'),
        ]:
            button = QPushButton(self.primary_capsule)
            button.setFixedSize(28, 28)
            button.setCheckable(True)
            button.setToolTip(title)
            button.setAccessibleName(title)
            button.setIcon(line_icon(icon, DOCK_ICON))
            button.setIconSize(QSize(22, 22))
            button.clicked.connect(lambda _=False, value=key: self._toggle_tool(value))
            self.tool_group.addButton(button)
            self.tool_buttons[key] = button
            self._tool_icon_names[key] = icon
            self.action_layout.addWidget(button)
            self.photo_controls.append(button)
        self.tool_buttons['view'].setChecked(True)

        self.tool_divider = QFrame(self.primary_capsule)
        self.tool_divider.setObjectName('selectionDivider')
        self.tool_divider.setFixedSize(1, 16)
        self.action_layout.addWidget(self.tool_divider)
        self.photo_controls.append(self.tool_divider)

        self.undo_button = QPushButton(self.primary_capsule)
        self.undo_button.setFixedSize(28, 28)
        self.undo_button.setIcon(line_icon('undo', DOCK_ICON))
        self.undo_button.setIconSize(QSize(21, 21))
        self.undo_button.setToolTip('撤销 · Ctrl+Z')
        self.undo_button.setAccessibleName('撤销')
        self.undo_button.clicked.connect(self.undo)
        self.action_layout.addWidget(self.undo_button)
        self.photo_controls.append(self.undo_button)

        # 3) Overflow menu tucking away secondary tools & lower-frequency actions
        self.more_button = MoreActionsButton(self.primary_capsule)
        self.more_button.setObjectName('moreActionsButton')
        self.more_button.setFixedSize(28, 28)
        self.more_button.setAccessibleName('更多操作')
        self.more_button.setToolTip('更多标注与操作（荧光笔 / 序号 / 贴图 / 美化 / 另存为）')
        self.more_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_button.clicked.connect(self._open_more_menu)
        self.action_layout.insertWidget(self.action_layout.indexOf(self.undo_button), self.more_button)
        self.photo_controls.append(self.more_button)

        self.more_menu = self._make_menu()
        self.more_menu.aboutToHide.connect(lambda: self._set_menu_open(self.more_button, False))
        self.more_tool_actions = {}
        for key, label, icon_name in [
            ('select', '编辑已有标注', 'cursor'),
            ('highlighter', '荧光笔 (H)', 'highlighter'),
            ('step', '序号标注 (N)', 'step'),
        ]:
            action = QAction(line_icon(icon_name, DOCK_ICON), label, self.more_menu)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, value=key: self.set_tool(value))
            self.more_menu.addAction(action)
            self.more_tool_actions[key] = action
        self.edit_marks_action = self.more_tool_actions['select']
        self.more_menu.addSeparator()

        self.redo_action = QAction(line_icon('redo', DOCK_ICON), '重做 (Ctrl+Y)', self.more_menu)
        self.redo_action.setEnabled(False)
        self.redo_action.triggered.connect(lambda _=False: self.redo())
        self.more_menu.addAction(self.redo_action)

        self.reselect_action = QAction(line_icon('capture', DOCK_ICON), '重新框选', self.more_menu)
        self.reselect_action.triggered.connect(lambda _=False: self.reset_selection())
        self.more_menu.addAction(self.reselect_action)
        self.more_menu.addSeparator()

        self.pin_action = QAction(line_icon('pin', PIN_ICON), '贴到屏幕 (F / Ctrl+P)', self.more_menu)
        self.pin_action.triggered.connect(lambda _=False: self.pin())
        self.more_menu.addAction(self.pin_action)

        self.beautify_action = QAction(line_icon('sparkle', DOCK_ICON), '美化套壳', self.more_menu)
        self.beautify_action.triggered.connect(lambda _=False: self.beautify())
        self.more_menu.addAction(self.beautify_action)

        self.save_as_action = QAction(line_icon('save', DOCK_ICON), '另存为… (Ctrl+Shift+S)', self.more_menu)
        self.save_as_action.triggered.connect(lambda _=False: self.save_as())
        self.more_menu.addAction(self.save_as_action)

        # 4) Clearly distinguishable Save / Copy / Cancel action cluster
        self.confirm_divider = QFrame(self.primary_capsule)
        self.confirm_divider.setObjectName('selectionDivider')
        self.confirm_divider.setFixedSize(1, 16)
        self.action_layout.addWidget(self.confirm_divider)

        self.save_button = QPushButton(self.primary_capsule)
        self.save_button.setObjectName('saveSelection')
        self.save_button.setFixedHeight(30)
        self.save_button.setIcon(line_icon('download', DOCK_ICON))
        self.save_button.setIconSize(QSize(21, 21))
        self.save_button.setToolTip('保存 PNG 并复制 (Ctrl+S) · Ctrl+Shift+S 另存为')
        self.save_button.setAccessibleName('保存图片')
        self.save_label = '保存'
        self.save_button.clicked.connect(self.save)
        self.action_layout.addWidget(self.save_button)
        self.photo_controls.append(self.save_button)

        self.pin_button = QPushButton(self.primary_capsule)
        self.pin_button.setObjectName('pinSelection')
        self.pin_button.setIcon(line_icon('pin', PIN_ICON))
        self.pin_button.setIconSize(QSize(22, 22))
        self.pin_button.setAccessibleName('钉到桌面')
        self.pin_button.setToolTip('钉到桌面 (F / Ctrl+P) · 置顶后滚轮缩放')
        self.pin_button.clicked.connect(self.pin)
        self.action_layout.addWidget(self.pin_button)
        self.photo_controls.append(self.pin_button)

        self.skip_countdown_button = QPushButton('立即开始', self.primary_capsule)
        self.skip_countdown_button.setObjectName('skipCountdown')
        self.skip_countdown_button.setFixedHeight(30)
        self.skip_countdown_button.setIcon(line_icon('fast_forward', '#ffffff'))
        self.skip_countdown_button.setIconSize(QSize(14, 14))
        self.skip_countdown_button.setToolTip('跳过倒计时立即开始录屏')
        self.skip_countdown_button.clicked.connect(self.skip_countdown_requested.emit)
        self.skip_countdown_button.hide()
        self.action_layout.addWidget(self.skip_countdown_button)

        self.confirm_button = QPushButton(_PRIMARY_ACTION_TEXT['photo'], self.primary_capsule)
        self.confirm_button.setObjectName('confirmSelection')
        self.confirm_button.setFixedHeight(30)
        self.confirm_button.setIcon(line_icon('copy', '#ffffff'))
        self.confirm_button.setIconSize(QSize(14, 14))
        self.confirm_button.setToolTip(self._photo_copy_tooltip())
        self.confirm_button.clicked.connect(lambda: self.confirm())

        cancel = QPushButton(self.primary_capsule)
        cancel.setObjectName('cancelSelection')
        cancel.setFixedSize(28, 28)
        cancel.setIcon(line_icon('close', DOCK_ICON))
        cancel.setIconSize(QSize(24, 24))
        self.cancel_button = cancel
        cancel.setToolTip('取消 · Esc')
        cancel.setAccessibleName('取消截图')
        cancel.clicked.connect(self.cancelled.emit)
        self.action_layout.addWidget(cancel)
        self.action_layout.addWidget(self.confirm_button)
        for button in self.primary_capsule.findChildren(QPushButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)

        self._commit_widgets = (
            self.save_button,
            self.pin_button,
            self.skip_countdown_button,
            self.cancel_button,
            self.confirm_button,
        )
        self._align_row(self.action_layout)

        # Compact inline error/guard pill inside dock when an error or gesture guard occurs after selection
        self.error_banner = CaptureGlassPanel(self, self.actions, radius=9, object_name='styleSubBar')
        self.error_banner.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        err_layout = QHBoxLayout(self.error_banner)
        err_layout.setContentsMargins(10, 4, 8, 4)
        err_layout.setSpacing(6)
        self.error_banner_label = QLabel('', self.error_banner)
        self.error_banner_label.setStyleSheet('color:#dc2626;font-size:12px;font-weight:500;')
        err_layout.addWidget(self.error_banner_label)
        self.notice_move_button = QPushButton('切回移动', self.error_banner)
        self.notice_move_button.setObjectName('noticeAction')
        self.notice_move_button.setFixedHeight(22)
        self.notice_move_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notice_move_button.clicked.connect(lambda _=False: self.set_tool('view'))
        self.notice_move_button.hide()
        err_layout.addWidget(self.notice_move_button)
        self.notice_reselect_button = QPushButton('重新框选', self.error_banner)
        self.notice_reselect_button.setObjectName('noticeAction')
        self.notice_reselect_button.setFixedHeight(22)
        self.notice_reselect_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notice_reselect_button.clicked.connect(lambda _=False: self.reset_selection())
        self.notice_reselect_button.hide()
        err_layout.addWidget(self.notice_reselect_button)
        self.error_banner.hide()
        self.toolbar_layout.addWidget(self.error_banner, 0, Qt.AlignmentFlag.AlignRight)

        # Row 2: Independent floating secondary style sub-capsule (keeps Row 1 width rock-solid)
        self.style_bar = CaptureGlassPanel(self, self.actions, radius=12, object_name='annotationOptions')
        self.style_bar.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        style_row = QHBoxLayout(self.style_bar)
        style_row.setContentsMargins(10, 5, 10, 5)
        style_row.setSpacing(6)

        self.size_preset_group = QButtonGroup(self)
        self.size_preset_buttons = []
        for idx, (radius, label) in enumerate([(2.4, '细'), (4.2, '中'), (6.0, '粗')]):
            dot = SizeDotButton(radius, f'快速粗细：{label}（也可用滚轮或 [ ] 微调）', self.style_bar)
            dot.clicked.connect(lambda _=False, i=idx: self._apply_size_preset(i))
            self.size_preset_group.addButton(dot, idx)
            self.size_preset_buttons.append(dot)
            style_row.addWidget(dot)

        self.style_groups = []
        self.option_groups = {}
        for title, attr, minimum, maximum, value in [
            ('线宽', 'width_spin', 1, 16, 3),
            ('字号', 'size_spin', 12, 64, 22),
            ('笔刷', 'brush_spin', 4, 64, 12),
            ('颗粒', 'block_spin', 2, 32, 6),
        ]:
            group = QWidget(self.style_bar)
            row = QHBoxLayout(group)
            row.setContentsMargins(2, 0, 0, 0)
            row.setSpacing(4)
            group.setFixedHeight(26)
            caption = QLabel(title)
            row.addWidget(caption)
            spin = CleanSpinBox()
            spin.setRange(minimum, maximum)
            spin.setValue(value)
            spin.setFixedSize(54, 24)
            spin.setAccessibleName(title)
            row.addWidget(spin)
            style_row.addWidget(group)
            setattr(self, attr, spin)
            self.style_groups.append((caption, title, spin))
            self.option_groups[attr] = group
        self.width_spin.valueChanged.connect(lambda value: self.change_style(width=value))
        self.width_spin.setToolTip('画笔、矩形或箭头的线宽（滚轮或 [ ] 快捷微调）')
        self.size_spin.valueChanged.connect(lambda value: self.change_style(size=value))
        self.brush_spin.valueChanged.connect(lambda value: self.change_style(brush=value))
        self.block_spin.valueChanged.connect(lambda value: self.change_style(block=value))
        self.brush_spin.setToolTip('马赛克涂抹范围的直径')
        self.block_spin.setToolTip('马赛克像素块的大小')

        self.style_color_divider = QFrame(self.style_bar)
        self.style_color_divider.setObjectName('selectionDivider')
        self.style_color_divider.setFixedSize(1, 16)
        style_row.addWidget(self.style_color_divider)

        self.color_group = QButtonGroup(self)
        self.color_buttons = []
        for color, title in COLOR_CHOICES:
            button = QPushButton(self.style_bar)
            button.setObjectName('colorChoice')
            button.setFixedSize(18, 18)
            button.setCheckable(True)
            button.setStyleSheet(f'QPushButton#colorChoice {{ background:{color}; }}')
            button.setToolTip(title)
            button.setAccessibleName(title)
            button.clicked.connect(lambda checked=False, value=color: self.change_style(color=value))
            self.color_group.addButton(button)
            self.color_buttons.append(button)
            style_row.addWidget(button)
        self.color_buttons[0].setChecked(True)
        style_row.addSpacing(4)
        self.style_hint = QLabel('滚轮调粗细 · 右键返回', self.style_bar)
        self.style_hint.setObjectName('styleHint')
        style_row.addWidget(self.style_hint)

        self.style_bar.hide()
        self.toolbar_layout.addWidget(self.style_bar, 0, Qt.AlignmentFlag.AlignRight)

        for key, handler in [
            ('Return', lambda: self.confirm(True)),
            ('Enter', lambda: self.confirm(True)),
            ('Escape', self.handle_escape),
            ('Ctrl+Z', self.undo),
            ('Ctrl+Y', self.redo),
            ('Ctrl+S', self.save),
            ('Ctrl+Shift+S', self.save_as),
            ('Ctrl+P', self.pin),
            ('Ctrl+A', self.select_full_screen),
        ]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(handler)
        self.shortcuts = self.findChildren(QShortcut)
        self.actions.hide()
        self._sync_primary_action()
        self.refresh_options()
        self.refresh_toolbar()
        self.position_actions()

    def _make_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setObjectName('captureMenu')
        menu.setWindowFlags(
            menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
        )
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.setStyleSheet(MENU_STYLE)
        return menu

    @staticmethod
    def _align_row(layout):
        for index in range(layout.count()):
            widget = layout.itemAt(index).widget()
            if widget is not None:
                layout.setAlignment(widget, Qt.AlignmentFlag.AlignVCenter)

    def _set_menu_open(self, button: QPushButton, is_open: bool):
        button.setProperty('menuOpen', bool(is_open))
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _popup_menu(self, button: QPushButton, menu: QMenu):
        if self.selection_locked or not button.isEnabled():
            return
        self._set_menu_open(button, True)
        menu.adjustSize()
        size = menu.sizeHint()
        below = button.mapToGlobal(QPoint(0, button.height() + 4))
        above = button.mapToGlobal(QPoint(0, -size.height() - 4))
        bounds = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
        x = max(bounds.left() + 8, min(bounds.right() - size.width() - 8, below.x()))
        if below.y() + size.height() <= bounds.bottom() - 8:
            y = below.y()
        elif above.y() >= bounds.top() + 8:
            y = above.y()
        else:
            y = max(bounds.top() + 8, bounds.bottom() - size.height() - 8)
        menu.popup(QPoint(x, y))

    def _open_mode_menu(self):
        self._popup_menu(self.mode_button, self.mode_menu)

    def _open_more_menu(self):
        self._popup_menu(self.more_button, self.more_menu)

    def _toggle_tool(self, tool):
        if tool == 'view':
            self.set_tool('view')
            return
        self.set_tool('view' if self.tool == tool else tool)

    def _has_annotations(self) -> bool:
        return bool(self.canvas and (self.canvas.marks or self.canvas.text_editor is not None))

    def clear_notice(self):
        if not self._notice_text:
            return
        self._notice_text = ''
        self._notice_can_switch_move = False
        self._notice_can_reselect = False
        if self.actions.isVisible():
            self.position_actions()

    def _show_guard_notice(self, text: str, *, can_switch_move: bool = False, can_reselect: bool = True):
        self._notice_text = text
        self._notice_can_switch_move = bool(can_switch_move)
        self._notice_can_reselect = bool(can_reselect)
        if self.actions.isVisible():
            self.position_actions()

    def _active_size_key(self):
        kind = self.effective_tool()
        if kind in ('pen', 'highlighter', 'rectangle', 'arrow'):
            return 'width'
        if kind in ('text', 'step'):
            return 'size'
        if kind == 'mask':
            return 'brush'
        return None

    def _apply_size_preset(self, index):
        key = self._active_size_key()
        if key not in _SIZE_PRESETS:
            return
        value = _SIZE_PRESETS[key][max(0, min(2, index))]
        self.change_style(**{key: value})

    def adjust_active_size(self, delta_step):
        key = self._active_size_key()
        if key is None:
            return False
        attr = {'width': 'width_spin', 'size': 'size_spin', 'brush': 'brush_spin'}[key]
        spin = getattr(self, attr)
        step = 2 if key in ('size', 'brush') else 1
        target = max(spin.minimum(), min(spin.maximum(), spin.value() + delta_step * step))
        if target != spin.value():
            spin.setValue(target)
        return True

    def set_copy_history_enabled(self, enabled: bool):
        self.copy_history_enabled = bool(enabled)
        if self.mode == 'photo':
            self.confirm_button.setToolTip(self._photo_copy_tooltip())

    def _photo_copy_tooltip(self):
        if self.copy_history_enabled:
            return '复制到剪贴板并暂存至本机剪贴历史（可在设置中关闭） · Enter 或选区内双击'
        return '仅复制到剪贴板，不写入磁盘文件 · Enter 或选区内双击'

    def _sync_primary_action(self):
        if self.selection_locked:
            return
        photo = self.mode == 'photo'
        self.confirm_button.setAccessibleName(_PRIMARY_ACTION_TEXT[self.mode])
        self.confirm_button.setText('' if photo else _PRIMARY_ACTION_TEXT[self.mode])
        self.confirm_button.setToolTip(
            '开始' + audio_label(self.video_audio_mode) + '录屏'
            if self.mode == 'video'
            else '框选区域内上下滚动，自动拼接并去重'
            if self.mode == 'long'
            else self._photo_copy_tooltip()
        )
        icon_name = 'video' if self.mode == 'video' else 'scroll' if self.mode == 'long' else 'check'
        self.confirm_button.setIcon(line_icon(icon_name, DOCK_INK))
        self.confirm_button.setIconSize(QSize(25, 25) if photo else QSize(18, 18))
        self.confirm_button.setFixedSize(38 if photo else self.confirm_button.sizeHint().width() + 14, 36)

    def _refresh_tool_icons(self):
        for key, button in self.tool_buttons.items():
            icon_name = self._tool_icon_names.get(key)
            if icon_name:
                button.setIcon(line_icon(icon_name, DOCK_ACCENT if button.isChecked() else DOCK_ICON))
                button.setIconSize(QSize(22, 22))
        overflow_active = self.tool in _OVERFLOW_TOOL_LABELS
        self.more_button.setProperty('activeTool', overflow_active)
        self.more_button.style().unpolish(self.more_button)
        self.more_button.style().polish(self.more_button)
        if overflow_active:
            self.more_button.setToolTip(f'更多标注与操作（当前：{_OVERFLOW_TOOL_LABELS[self.tool]} · 右键返回指针）')
        else:
            self.more_button.setToolTip('更多标注与操作（编辑已有标注 / 荧光笔 / 序号 / 贴图 / 美化 / 另存为）')
        self.more_button.update()

    def _refresh_mode_button(self):
        label, icon_name, desc = _MODE_META[self.mode]
        self.mode_button.setText(label)
        self.mode_button.setIcon(line_icon(icon_name, DOCK_ICON if self.mode_button.isEnabled() else MUTED_ICON_COLOR))
        self.mode_button.setIconSize(QSize(15, 15))
        self.mode_button.setToolTip(f'当前模式：{label}（{desc}）· 点击切换')
        for key, action in self.mode_actions.items():
            action.setChecked(key == self.mode)
            _, m_icon, _ = _MODE_META[key]
            action.setIcon(line_icon(m_icon, DOCK_ACCENT if key == self.mode else DOCK_ICON))

    def refresh_toolbar(self):
        if not hasattr(self, 'hint_label'):
            return
        hint = '悬停单击选窗口，拖拽自由框选 · Esc 取消'
        if self.mode == 'video':
            hint = audio_label(self.video_audio_mode) + ' · ' + self.stop_key + ' 停止'
        elif self.mode == 'long':
            hint = '框选正文后自动开始，直接上下滚动'
        if self.selection_locked:
            hint = '区域已锁定 · Esc 取消'
        if self.error_text:
            hint = self.error_text
        self.hint_label.setStyleSheet('color:#dc2626;font-weight:500;' if self.error_text else '')
        self.hint_label.setToolTip('拖动选取区域；拖动四边调整大小，内部移动，双击复制。' + hint)
        reserve = 260 if self.mode == 'video' else 150
        width = max(60, min(320, self.width() - reserve))
        self.hint_label.setText(self.hint_label.fontMetrics().elidedText(hint, Qt.TextElideMode.ElideRight, width))
        self.hint_label.setMaximumWidth(width)
        self._refresh_mode_button()
        self._refresh_tool_icons()
        if hasattr(self, 'confirm_button'):
            if self.mode == 'photo' and not self.selection_locked:
                self.confirm_button.setToolTip(self._photo_copy_tooltip())
            self.position_actions()

    def set_video_audio_mode(self, mode, announce=False):
        if self.selection_locked:
            return
        self.video_audio_mode = normalize_audio_mode(mode)
        blocked = self.video_audio_combo.blockSignals(True)
        self.video_audio_combo.setCurrentIndex(1 if self.video_audio_mode == 'system' else 0)
        self.video_audio_combo.blockSignals(blocked)
        self.refresh_toolbar()
        if self.mode == 'video' and not self.selection_locked:
            self.confirm_button.setToolTip('开始' + audio_label(self.video_audio_mode) + '录屏')
        if announce:
            self.video_audio_changed.emit(self.video_audio_mode)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.refresh_toolbar()
        if hasattr(self, 'actions') and self.actions.isVisible():
            self.position_actions()

    def set_mode(self, mode, announce=False):
        if self.selection_locked:
            return
        if mode not in _MODE_META:
            return
        self.mode = mode
        self.error_text = ''
        self.video_audio_combo.setVisible(mode == 'video')
        if self.canvas:
            self.canvas.finish_text()
            self.canvas.setVisible(mode == 'photo')
        self._sync_primary_action()
        self.refresh_options()
        self.refresh_toolbar()
        if self.actions.isVisible():
            self.position_actions()
        self.update()
        if announce:
            self.mode_changed.emit(mode)
            if mode == 'long' and self.start is not None:
                self.confirm()

    def lock_selection(self, show_skip=False):
        self.selection_locked = True
        self.drag = None
        self.mode_menu.close()
        self.more_menu.close()
        self.mode_button.setEnabled(False)
        self.video_audio_combo.setEnabled(False)
        self.confirm_button.setEnabled(False)
        self.skip_countdown_button.setVisible(bool(show_skip))
        for widget in self.photo_controls:
            widget.setEnabled(False)
        if self.canvas:
            self.canvas.setEnabled(False)
        self.style_bar.hide()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.refresh_toolbar()
        self.update()

    def selection_rect(self):
        return QRectF(self.start, self.end).normalized() if self.start is not None else QRectF()

    def handles(self):
        r = self.selection_rect()
        x, y = r.center().x(), r.center().y()
        return {
            'nw': r.topLeft(), 'n': QPointF(x, r.top()), 'ne': r.topRight(), 'e': QPointF(r.right(), y),
            'se': r.bottomRight(), 's': QPointF(x, r.bottom()), 'sw': r.bottomLeft(), 'w': QPointF(r.left(), y),
        }

    def hit_test_selection(self, point, edge_margin=7):
        """Return corner/edge/move hit target for full 4-edge + 4-corner resizing."""
        if self.start is None:
            return None
        r = self.selection_rect()
        for key in ('nw', 'ne', 'sw', 'se'):
            h = self.handles()[key]
            if max(abs(point.x() - h.x()), abs(point.y() - h.y())) <= 10:
                return key
        for key in ('n', 's', 'w', 'e'):
            h = self.handles()[key]
            if (h - point).manhattanLength() <= 10:
                return key
        if r.left() - edge_margin <= point.x() <= r.right() + edge_margin:
            if abs(point.y() - r.top()) <= edge_margin:
                return 'n'
            if abs(point.y() - r.bottom()) <= edge_margin:
                return 's'
        if r.top() - edge_margin <= point.y() <= r.bottom() + edge_margin:
            if abs(point.x() - r.left()) <= edge_margin:
                return 'w'
            if abs(point.x() - r.right()) <= edge_margin:
                return 'e'
        if r.contains(point):
            return 'move'
        return None

    @staticmethod
    def cursor_for_hit(hit):
        if hit in ('nw', 'se'):
            return Qt.CursorShape.SizeFDiagCursor
        if hit in ('ne', 'sw'):
            return Qt.CursorShape.SizeBDiagCursor
        if hit in ('n', 's'):
            return Qt.CursorShape.SizeVerCursor
        if hit in ('w', 'e'):
            return Qt.CursorShape.SizeHorCursor
        if hit == 'move':
            return Qt.CursorShape.SizeAllCursor
        return Qt.CursorShape.CrossCursor

    def _set_compact_wrapped(self, wrapped: bool):
        wrapped = bool(wrapped)
        if self._compact_wrapped == wrapped:
            return
        self._compact_wrapped = wrapped
        while self.compact_commit_row.count():
            self.compact_commit_row.takeAt(0)
        for widget in self._commit_widgets:
            self.action_layout.removeWidget(widget)
        if wrapped:
            self.compact_commit_row.addStretch(1)
            for widget in self._commit_widgets:
                self.compact_commit_row.addWidget(widget)
            self._align_row(self.compact_commit_row)
        else:
            for widget in self._commit_widgets:
                self.action_layout.addWidget(widget)
            self._align_row(self.action_layout)
        self.primary_rows_layout.invalidate()

    def _apply_density(self, compact: bool, available: int):
        icon_w = 28 if compact else 38
        for button in (*self.tool_buttons.values(), self.undo_button, self.more_button,
                       self.save_button, self.pin_button, self.cancel_button):
            button.setFixedSize(icon_w, 36)
        for button in self.color_buttons:
            button.setFixedSize(16 if compact else 18, 16 if compact else 18)
        for caption, title, spin in self.style_groups:
            caption.setText(title[0] if compact else title)
            spin.setFixedWidth(44 if compact else 54)
        self.style_hint.setVisible(not compact and available >= 760)
        self.action_layout.setSpacing(2 if compact else 4)
        self.primary_rows_layout.setContentsMargins(6 if compact else 7, 5, 6 if compact else 7, 5)

    def _measure_primary_width(self):
        self.action_layout.invalidate()
        self.compact_commit_row.invalidate()
        self.primary_rows_layout.invalidate()
        self.primary_rows_layout.activate()
        return self.primary_capsule.sizeHint().width()

    def position_actions(self):
        if not hasattr(self, 'confirm_button'):
            return
        prev_actions = self.actions.geometry() if self.actions.isVisible() else QRect()
        r = self.selection_rect()
        selected = self.start is not None
        margin = 8
        available = max(1, self.width() - margin * 2)

        if not selected:
            self._set_compact_wrapped(False)
            self._dock_above = False
            self.toolbar_layout.setDirection(QBoxLayout.Direction.TopToBottom)
            self.primary_capsule.setVisible(True)
            self.mode_button.setVisible(True)
            self.video_audio_combo.setVisible(self.mode == 'video')
            show_hint = available >= 220
            self.preselect_divider.setVisible(show_hint)
            self.hint_label.setVisible(show_hint)
            for widget in self.photo_controls:
                widget.setVisible(False)
            self.confirm_divider.setVisible(False)
            self.skip_countdown_button.setVisible(False)
            self.confirm_button.setVisible(False)
            self.cancel_button.setVisible(False)
            self.error_banner.hide()
            self.style_bar.hide()
            self.primary_rows_layout.setContentsMargins(7, 5, 7, 5)
            self.action_layout.setSpacing(5)
            self.primary_rows_layout.invalidate()
            self.primary_capsule.adjustSize()
            self.toolbar_layout.invalidate()
            ah = self.toolbar_layout.sizeHint()
            aw = min(available, ah.width())
            ah_px = ah.height()
            self.actions.resize(aw, ah_px)
            self.toolbar_layout.activate()
            self.actions.move(max(margin, (self.width() - aw) // 2), max(margin, self.height() - ah_px - 22))
            self.actions.show()
            self.actions.raise_()
            dirty_shadow = self.actions.geometry().adjusted(-16, -16, 16, 22)
            if not prev_actions.isEmpty():
                dirty_shadow = dirty_shadow.united(prev_actions.adjusted(-16, -16, 16, 22))
            self.update(dirty_shadow.intersected(self.rect()))
            return

        # Selected state: unified single dock (never overwrites confirm_button text!)
        self.primary_capsule.setVisible(True)
        self.mode_button.setVisible(True)
        self.video_audio_combo.setVisible(self.mode == 'video')
        self.preselect_divider.setVisible(False)
        self.hint_label.setVisible(False)
        photo = self.mode == 'photo'
        for widget in self.photo_controls:
            widget.setVisible(photo)
        self.confirm_button.setVisible(True)
        self.cancel_button.setVisible(True)

        # Tier 1: normal single-row; Tier 2: compact single-row; Tier 3: clean two-row wrap for ultra-narrow screens
        self._set_compact_wrapped(False)
        self.confirm_divider.setVisible(True)
        self._apply_density(compact=False, available=available)
        if self._measure_primary_width() > available:
            self._apply_density(compact=True, available=available)
            if self._measure_primary_width() > available:
                self.confirm_divider.setVisible(False)
                self._set_compact_wrapped(True)
                self._measure_primary_width()

        if self.error_text:
            self.error_banner_label.setStyleSheet('color:#dc2626;font-size:12px;font-weight:500;')
            self.error_banner_label.setText(self.error_text)
            self.notice_move_button.hide()
            self.notice_reselect_button.hide()
            self.error_banner.show()
        elif self._notice_text:
            self.error_banner_label.setStyleSheet('color:#3730a3;font-size:12px;font-weight:500;')
            self.error_banner_label.setText(self._notice_text)
            self.notice_move_button.setVisible(self._notice_can_switch_move)
            self.notice_reselect_button.setVisible(self._notice_can_reselect)
            self.error_banner.show()
        else:
            self.notice_move_button.hide()
            self.notice_reselect_button.hide()
            self.error_banner.hide()

        self.primary_capsule.adjustSize()
        self.style_bar.adjustSize()
        if self.style_bar.isVisible() and self.style_bar.sizeHint().width() > available:
            self._apply_density(compact=True, available=available)
            self.style_bar.adjustSize()

        self.toolbar_layout.invalidate()
        ah = self.toolbar_layout.sizeHint()
        aw = min(available, ah.width())
        ah_px = ah.height()

        # Vertical placement: below selection -> above selection -> inset inside selection (fullscreen)
        below_y = int(r.bottom()) + 10
        above_y = int(r.top()) - ah_px - 10
        inset = False
        if below_y + ah_px <= self.height() - margin:
            ay = below_y
            self._dock_above = False
        elif above_y >= margin:
            ay = above_y
            self._dock_above = True
        else:
            inset = True
            self._dock_above = False
            ay = max(margin, min(self.height() - ah_px - margin, int(r.bottom()) - ah_px - 12))

        self.toolbar_layout.setDirection(
            QBoxLayout.Direction.BottomToTop if self._dock_above else QBoxLayout.Direction.TopToBottom
        )

        # Horizontal placement: align right edge flush with selection right edge, clamped inside screen
        if inset:
            target_right = min(self.width() - margin, int(r.right()) - 12)
            ax = max(margin, min(self.width() - aw - margin, target_right - aw))
        else:
            ax = max(margin, min(self.width() - aw - margin, int(r.right()) - aw))

        # Align secondary pills with whichever edge keeps them nicely tucked under primary_capsule
        align = Qt.AlignmentFlag.AlignLeft if ax <= margin + 2 and int(r.right()) < aw else Qt.AlignmentFlag.AlignRight
        self.toolbar_layout.setAlignment(self.primary_capsule, align)
        self.toolbar_layout.setAlignment(self.error_banner, align)
        self.toolbar_layout.setAlignment(self.style_bar, align)

        self.actions.resize(aw, ah_px)
        self.toolbar_layout.activate()
        self.actions.move(ax, ay)
        self.actions.show()
        self.actions.raise_()

        dirty_shadow = self.actions.geometry().adjusted(-16, -16, 16, 22)
        if not prev_actions.isEmpty():
            dirty_shadow = dirty_shadow.united(prev_actions.adjusted(-16, -16, 16, 22))
        self.update(dirty_shadow.intersected(self.rect()))

    def show_error(self, text):
        self.error_text = text
        self._notice_text = ''
        self._notice_can_switch_move = False
        self._notice_can_reselect = False
        self.refresh_toolbar()
        self.hint_label.setToolTip(text)

    def set_tool(self, tool):
        self.tool = tool
        self._notice_text = ''
        self._notice_can_switch_move = False
        self._notice_can_reselect = False
        for key, button in self.tool_buttons.items():
            blocked = button.blockSignals(True)
            button.setChecked(key == tool)
            button.blockSignals(blocked)
        for key, action in self.more_tool_actions.items():
            action.setChecked(key == tool)
        self._refresh_tool_icons()
        if self.canvas:
            self.canvas.set_tool(tool)
        self.refresh_options()
        self.update()

    def change_style(self, **style):
        kind = self.effective_tool()
        if kind in self.tool_preferences:
            self.tool_preferences[kind].update({k: v for k, v in style.items() if k in self.tool_preferences[kind]})
        if self.canvas:
            self.canvas.apply_style(**style)
        self.preferences_changed.emit(copy.deepcopy(self.tool_preferences))
        self.refresh_options()

    def effective_tool(self):
        if self.tool in ('view', 'select') and self.canvas and self.canvas.selected_index is not None:
            return self.canvas.marks[self.canvas.selected_index][0]
        return self.tool

    def refresh_options(self):
        if not hasattr(self, 'block_spin'):
            return
        kind = self.effective_tool()
        photo = self.mode == 'photo' and self.start is not None
        for widget in self.photo_controls:
            widget.setVisible(photo)

        has_colors = kind in ('pen', 'highlighter', 'rectangle', 'arrow', 'text', 'step')
        has_style = photo and not self.selection_locked and kind in (
            'pen', 'highlighter', 'rectangle', 'arrow', 'text', 'step', 'mask'
        )
        self.style_bar.setVisible(has_style)
        self.style_color_divider.setVisible(has_style and has_colors)
        for button in self.color_buttons:
            button.setVisible(has_style and has_colors)
        visible = {
            'width_spin': kind in ('pen', 'highlighter', 'rectangle', 'arrow'),
            'size_spin': kind in ('text', 'step'),
            'brush_spin': kind == 'mask',
            'block_spin': kind == 'mask',
        }
        for attr, group in self.option_groups.items():
            group.setVisible(has_style and visible[attr])

        values = dict(self.tool_preferences.get(kind, {}))
        if self.canvas and self.canvas.selected_index is not None:
            from .capture_markup import style_of
            mark = self.canvas.marks[self.canvas.selected_index]
            values.update(style_of(mark))
            values['color'] = mark[4]
            if kind == 'mask':
                values['brush'] = values.get('brush', values.get('width', 3) * 4)

        for key, attr in [('width', 'width_spin'), ('size', 'size_spin'), ('brush', 'brush_spin'), ('block', 'block_spin')]:
            if key in values:
                spin = getattr(self, attr)
                blocked = spin.blockSignals(True)
                spin.setValue(values[key])
                spin.blockSignals(blocked)

        size_key = self._active_size_key()
        if size_key in _SIZE_PRESETS:
            current_val = values.get(size_key, _SIZE_PRESETS[size_key][0])
            nearest = min(range(3), key=lambda i: abs(_SIZE_PRESETS[size_key][i] - current_val))
            for i, dot in enumerate(self.size_preset_buttons):
                dot.setVisible(has_style)
                dot.setChecked(i == nearest)
        else:
            for dot in self.size_preset_buttons:
                dot.setVisible(False)

        color = values.get('color', '#e34f45')
        for button, choice in zip(self.color_buttons, COLORS):
            button.setChecked(choice == color)
        if self.canvas:
            self.canvas.color = color
            self.canvas.line_width = self.width_spin.value()
            self.canvas.text_size = self.size_spin.value()
            self.canvas.brush_size = self.brush_spin.value()
            self.canvas.mosaic_block = self.block_spin.value()
            self.canvas.update()
        if self.actions.isVisible():
            self.position_actions()

    def undo(self):
        if self.canvas:
            if self.canvas.text_editor is not None:
                self.canvas.text_editor.undo()
            else:
                self.canvas.undo()

    def redo(self):
        if self.canvas:
            if self.canvas.text_editor is not None:
                self.canvas.text_editor.redo()
            else:
                self.canvas.redo()

    def reset_selection(self):
        """Return to pre-selection state so user can re-box without restarting capture."""
        if self.selection_locked:
            return
        self.mode_menu.close()
        self.more_menu.close()
        if self.canvas:
            self.canvas.set_drag_hidden(False)
            self.canvas.cancel_text()
            self.canvas.hide()
            self.canvas.marks = []
            self.canvas.history = []
            self.canvas.future = []
            self.canvas.selected_index = None
        self.start = self.end = None
        self.drag = None
        self.error_text = ''
        self.set_tool('view')
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.refresh_toolbar()
        self.position_actions()
        self.update()

    def select_full_screen(self):
        if self.selection_locked:
            return
        if self.canvas and self.canvas.text_editor is not None:
            self.canvas.text_editor.selectAll()
            return
        r = QRectF(self.rect())
        if r.width() < 2 or r.height() < 2:
            return
        self.start, self.end = r.topLeft(), r.bottomRight()
        self.hovered_window = None
        self.refresh_canvas(reset=True)
        self.refresh_toolbar()
        self.position_actions()
        self.update()

    def handle_escape(self):
        if self.mode_menu.isVisible():
            self.mode_menu.close()
            return
        if self.more_menu.isVisible():
            self.more_menu.close()
            return
        if self.drag is not None and self.origin is not None and not self.origin.isEmpty():
            self.start, self.end = self.origin.topLeft(), self.origin.bottomRight()
            self.drag = None
            self._drag_moved = False
            if self.canvas:
                self.canvas.set_drag_hidden(False)
            self.position_actions()
            self.update()
            return
        if self.canvas and self.canvas.text_editor is not None:
            self.canvas.cancel_text()
            self.setFocus()
            return
        if self.canvas and self.canvas.cancel_active_gesture():
            return
        self.cancelled.emit()

    def handle_right_click(self):
        """Tiered backout: cancel text -> exit drawing tool -> clear selection -> exit capture."""
        if self.selection_locked:
            self.cancelled.emit()
            return
        if self.mode_menu.isVisible():
            self.mode_menu.close()
            return
        if self.more_menu.isVisible():
            self.more_menu.close()
            return
        if self.canvas and self.canvas.text_editor is not None:
            self.canvas.cancel_text()
            self.setFocus()
            return
        if self.start is not None:
            if self.mode == 'photo' and self.tool != 'view':
                self.set_tool('view')
                return
            self.reset_selection()
            return
        self.cancelled.emit()

    def refresh_canvas(self, reset=False, *, preserve_local_marks=False):
        image = crop_selection(self.image, self.selection_rect(), self.size())
        r = self.selection_rect()
        sx, sy = pixel_scale(self.image, self.size())
        origin = QPointF(selection_pixels(self.image, r, self.size()).topLeft())
        previous = self.canvas
        if previous is None:
            self.canvas = InlineAnnotationCanvas(image, self)
            self.canvas.changed.connect(self.update_annotation_controls)
            self.canvas.selection_changed.connect(self.update_annotation_controls)
        else:
            previous.finish_text()
            delta = (self.crop_origin - origin) if self.crop_origin is not None else QPointF()

            def shifted(marks):
                result = []
                for old in marks:
                    mark = list(copy.deepcopy(old))
                    mark[1] += delta
                    mark[2] += delta
                    result.append(tuple(mark))
                return result

            if reset:
                previous.marks = []
                previous.history = []
                previous.future = []
            elif not preserve_local_marks:
                previous.marks = shifted(previous.marks)
                previous.history = [shifted(m) for m in previous.history]
                previous.future = [shifted(m) for m in previous.future]
            previous.image = image
            previous.cached_image = previous.cached_marks = previous.cached_pixmap = previous._drag_base_pixmap = None
            previous.selected_index = None
        self.crop_origin = origin
        self.canvas.setGeometry(r.toRect())
        self.canvas.pixel_mapping = (sx, sy, origin.x() / sx - self.canvas.x(), origin.y() / sy - self.canvas.y())
        self.canvas.set_tool(self.tool)
        self.canvas.setVisible(self.mode == 'photo')
        self.canvas.update()
        self.update_annotation_controls()
        self.actions.raise_()

    def update_annotation_controls(self):
        if self.canvas:
            self.canvas._sync_mouse_passthrough()
        self.undo_button.setEnabled(bool(self.canvas and self.canvas.history) and not self.selection_locked)
        self.redo_action.setEnabled(bool(self.canvas and self.canvas.future) and not self.selection_locked)
        self.refresh_options()

    def _window_at(self, pos):
        if pos is None or not self.window_rects:
            return None
        for rect in self.window_rects:
            if rect.contains(pos):
                return rect
        return None

    def _ensure_pixmaps(self):
        key = (self.image.cacheKey(), self.image.width(), self.image.height())
        if self._pixmap_cache_key == key and self._bright_pixmap is not None and self._dimmed_pixmap is not None:
            return
        src = self.image.convertToFormat(self.image.Format.Format_ARGB32_Premultiplied) if self.image.format() not in (
            self.image.Format.Format_RGB32,
            self.image.Format.Format_ARGB32_Premultiplied,
        ) else self.image
        self._bright_pixmap = QPixmap.fromImage(src)
        self._bright_pixmap.setDevicePixelRatio(1.0)
        dimmed = src.copy()
        dp = QPainter(dimmed)
        dp.fillRect(dimmed.rect(), QColor(7, 15, 26, 112))
        dp.end()
        self._dimmed_pixmap = QPixmap.fromImage(dimmed)
        self._dimmed_pixmap.setDevicePixelRatio(1.0)
        self._pixmap_cache_key = key

    def _dynamic_dirty_rect(self):
        bounds = QRect()
        if self.start is not None:
            r = self.selection_rect().toAlignedRect()
            right_pad = max(24, 190 - r.width())
            bounds = r.adjusted(-24, -56, right_pad, 24)
        else:
            if self.hovered_window is not None:
                bounds = bounds.united(self.hovered_window.toAlignedRect().adjusted(-20, -48, 240, 20))
            if self.hover_pos is not None:
                px, py = int(self.hover_pos.x()), int(self.hover_pos.y())
                bounds = bounds.united(QRect(px - 175, py - 185, 350, 370))
        return bounds.intersected(self.rect())

    def _update_dynamic(self):
        current = self._dynamic_dirty_rect()
        dirty = self._last_dynamic_dirty.united(current).intersected(self.rect())
        self._last_dynamic_dirty = current
        if not dirty.isEmpty():
            self.update(dirty)

    def paintEvent(self, event):
        self._ensure_pixmaps()
        sx, sy = pixel_scale(self.image, self.size())
        clip_rect = event.rect().intersected(self.rect())
        if clip_rect.isEmpty():
            return
        p = QPainter(self)
        p.setClipRect(clip_rect)
        dim_src = QRectF(clip_rect.x() * sx, clip_rect.y() * sy, clip_rect.width() * sx, clip_rect.height() * sy)
        p.drawPixmap(QRectF(clip_rect), self._dimmed_pixmap, dim_src)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self.start is None and self.hovered_window is not None:
            hr = self.hovered_window.intersected(QRectF(self.rect()))
            if hr.width() >= 4 and hr.height() >= 4:
                vis = hr.intersected(QRectF(clip_rect))
                if not vis.isEmpty():
                    vis_src = QRectF(vis.x() * sx, vis.y() * sy, vis.width() * sx, vis.height() * sy)
                    p.drawPixmap(vis, self._bright_pixmap, vis_src)
                p.setPen(QPen(QColor(SELECTION_COLOR), 2.0))
                p.setBrush(QColor(89, 191, 255, 18))
                p.drawRect(hr)
                p.setFont(self._win_badge_font)
                pixels = selection_pixels(self.image, hr, self.size())
                tag = f'{pixels.width()} × {pixels.height()} px · 单击选中窗口'
                tw = p.fontMetrics().horizontalAdvance(tag) + 22
                bx = max(8, min(self.width() - tw - 8, hr.left() + 8))
                by = max(8, hr.top() - 32 if hr.top() >= 40 else hr.top() + 8)
                badge = QRectF(bx, by, tw, 24)
                p.setPen(QPen(QColor(BADGE_EDGE), 1))
                p.setBrush(QColor(BADGE_FILL))
                p.drawRoundedRect(badge, 7, 7)
                p.setPen(QColor(DOCK_ICON))
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, tag)

        if self.start is not None:
            r = self.selection_rect()
            vis = r.intersected(QRectF(clip_rect))
            if not vis.isEmpty():
                vis_src = QRectF(vis.x() * sx, vis.y() * sy, vis.width() * sx, vis.height() * sy)
                p.drawPixmap(vis, self._bright_pixmap, vis_src)
            if (
                self.drag == 'move'
                and self.canvas is not None
                and self.canvas._drag_hidden
                and self.canvas.marks
                and r.width() >= 2
                and r.height() >= 2
            ):
                from .capture_markup import draw_annotation
                p.save()
                p.setClipRect(r)
                p.translate(r.topLeft())
                p.scale(r.width() / max(1, self.canvas.image.width()), r.height() / max(1, self.canvas.image.height()))
                for mark in self.canvas.marks:
                    draw_annotation(
                        p,
                        mark,
                        self.canvas.image.size(),
                        self.canvas.mosaic_source() if mark[0] == 'mask' else None,
                    )
                p.restore()
            adjusting = self.mode != 'photo' or self.tool == 'view'
            border_pen = QPen(QColor(SELECTION_COLOR), 1.5 if adjusting else 1.25)
            if not adjusting:
                border_pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(border_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            if adjusting:
                corner = min(14, r.width() / 3, r.height() / 3)
                p.setPen(QPen(QColor(CORNER_COLOR), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for point, dx, dy in [
                    (r.topLeft(), 1, 1), (r.topRight(), -1, 1), (r.bottomLeft(), 1, -1), (r.bottomRight(), -1, -1)
                ]:
                    p.drawLine(point, point + QPointF(dx * corner, 0))
                    p.drawLine(point, point + QPointF(0, dy * corner))
                p.setPen(QPen(QColor(HANDLE_COLOR), 1.4))
                p.setBrush(QColor('#ffffff'))
                for point in self.handles().values():
                    p.drawEllipse(point, 3.5, 3.5)
            p.setFont(self._badge_font)
            pixels = selection_pixels(self.image, r, self.size()) if r.width() >= 2 and r.height() >= 2 else None
            pixel_width = pixels.width() if pixels else 0
            pixel_height = pixels.height() if pixels else 0
            status = _TOOL_STATUS_LABELS.get(self.tool, '移动/调整') if self.mode == 'photo' else ''
            text = f'{pixel_width} × {pixel_height} px · {status}' if status else f'{pixel_width} × {pixel_height} px'
            badge_width = p.fontMetrics().horizontalAdvance(text) + 22
            badge_height = 25
            actions_rect = QRectF(self.actions.geometry()) if self.actions.isVisible() else QRectF()
            candidates = [
                QRectF(max(8, min(self.width() - badge_width - 8, r.left())), r.top() - 34, badge_width, badge_height),
                QRectF(r.right() + 10, max(8, min(self.height() - badge_height - 8, r.top())), badge_width, badge_height),
                QRectF(r.left() - badge_width - 10, max(8, min(self.height() - badge_height - 8, r.top())), badge_width, badge_height),
                QRectF(max(8, min(self.width() - badge_width - 8, r.left())), r.bottom() + 10, badge_width, badge_height),
            ]
            if not actions_rect.isEmpty():
                candidates.append(
                    QRectF(
                        max(8, min(self.width() - badge_width - 8, actions_rect.left())),
                        actions_rect.top() - badge_height - 6,
                        badge_width,
                        badge_height,
                    )
                )
            bounds = QRectF(8, 8, max(1, self.width() - 16), max(1, self.height() - 16))
            badge = None
            for cand in candidates:
                if bounds.contains(cand) and not cand.intersects(r) and (actions_rect.isEmpty() or not cand.intersects(actions_rect)):
                    badge = cand
                    break
            if badge is None:
                bx = max(8, min(self.width() - badge_width - 8, r.left()))
                by = max(8, min(self.height() - badge_height - 8, r.top() - 34))
                badge = QRectF(bx, by, badge_width, badge_height)
            p.setPen(QPen(QColor(BADGE_EDGE), 1))
            p.setBrush(QColor(BADGE_FILL))
            p.drawRoundedRect(badge, 7, 7)
            p.setPen(QColor(DOCK_ICON))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)

        paint_panel_shadows(p, (self.primary_capsule, self.style_bar, self.error_banner), self)
        if (
            self.start is None
            and self.hover_pos is not None
            and not (self.actions.isVisible() and self.actions.geometry().contains(self.hover_pos.toPoint()))
        ):
            self._paint_eyedropper(p, self.hover_pos)
        p.end()

    def sample_color(self, pos=None):
        point = pos if pos is not None else self.hover_pos
        if point is None or self.image.isNull():
            return None
        sx, sy = pixel_scale(self.image, self.size())
        px = max(0, min(self.image.width() - 1, int(point.x() * sx)))
        py = max(0, min(self.image.height() - 1, int(point.y() * sy)))
        return self.image.pixelColor(px, py)

    def format_color(self, color):
        if self.color_format == 'rgb':
            return f'rgb({color.red()}, {color.green()}, {color.blue()})'
        return color.name(QColor.NameFormat.HexRgb).upper()

    def _paint_eyedropper(self, p, pos):
        sx, sy = pixel_scale(self.image, self.size())
        px = max(0, min(self.image.width() - 1, int(pos.x() * sx)))
        py = max(0, min(self.image.height() - 1, int(pos.y() * sy)))
        color = self.image.pixelColor(px, py)
        color_text = self.format_color(color)

        box_w, box_h = 136, 148
        x = pos.x() + 18
        y = pos.y() + 18
        if x + box_w > self.width() - 8:
            x = pos.x() - box_w - 14
        if y + box_h > self.height() - 8:
            y = pos.y() - box_h - 14
        x = max(8, x)
        y = max(8, y)

        box = QRectF(x, y, box_w, box_h)
        p.setPen(QPen(QColor(BADGE_EDGE), 1))
        p.setBrush(QColor(BADGE_FILL))
        p.drawRoundedRect(box, 10, 10)

        cell = 14
        grid_x = x + (box_w - cell * 7) / 2
        grid_y = y + 9
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                sx_i = max(0, min(self.image.width() - 1, px + dx))
                sy_i = max(0, min(self.image.height() - 1, py + dy))
                p.setPen(QPen(QColor(30, 27, 75, 24), 0.5))
                p.setBrush(self.image.pixelColor(sx_i, sy_i))
                p.drawRect(QRectF(grid_x + (dx + 3) * cell, grid_y + (dy + 3) * cell, cell, cell))

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(SELECTION_COLOR), 1.8))
        p.drawRect(QRectF(grid_x + 3 * cell, grid_y + 3 * cell, cell, cell))

        p.setPen(QPen(QColor(30, 27, 75, 45), 1))
        p.setBrush(color)
        p.drawEllipse(QPointF(x + 15, grid_y + cell * 7 + 14), 5.5, 5.5)

        font = QFont('Microsoft YaHei UI')
        font.setPixelSize(10 if self.color_format == 'rgb' else 11)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(DOCK_ICON))
        p.drawText(QRectF(x + 25, grid_y + cell * 7 + 5, box_w - 30, 18), Qt.AlignmentFlag.AlignVCenter, color_text)

        font.setBold(False)
        font.setPixelSize(9)
        p.setFont(font)
        p.setPen(QColor('#c4d5eb'))
        p.drawText(QRectF(x + 6, grid_y + cell * 7 + 24, box_w - 12, 15), Qt.AlignmentFlag.AlignCenter, 'C 复制 · Shift 切格式')

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.handle_right_click()
            return
        if self.selection_locked:
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.begin_drag(event.position())

    def mouseDoubleClickEvent(self, event):
        if self.selection_locked or event.button() != Qt.MouseButton.LeftButton:
            return
        if self.start is not None and self.selection_rect().contains(event.position()) and self.tool == 'view':
            self.drag = None
            self.confirm()

    def begin_drag(self, point):
        if self.selection_locked:
            return
        self.mode_menu.close()
        self.more_menu.close()
        self._click_candidate_window = self._window_at(point) if self.start is None else None
        self.hover_pos = None
        self.hovered_window = None
        self._drag_moved = False
        if self.canvas:
            self.canvas.finish_text()
        self.press = point
        self.origin = self.selection_rect()
        if self.start is not None:
            if self.mode == 'photo' and self.tool != 'view':
                self.drag = None
                label = _TOOL_STATUS_LABELS.get(self.tool, '标注')
                self._show_guard_notice(
                    f'当前为{label}模式 · 点「切回移动」或按 V 调整选区',
                    can_switch_move=True,
                    can_reselect=True,
                )
                return
            hit = self.hit_test_selection(point)
            if hit is None and self._has_annotations():
                self.drag = None
                self._show_guard_notice(
                    '已有标注，已阻止误拖清空 · 可点击「重新框选」或「撤销」',
                    can_switch_move=False,
                    can_reselect=True,
                )
                return
            self.drag = hit if hit is not None else 'new'
        else:
            self.drag = 'new'
        self.clear_notice()
        if self.drag == 'new':
            self.start = self.end = point
            if self.canvas:
                self.canvas.hide()
            self.actions.hide()
            self._last_dynamic_dirty = self._dynamic_dirty_rect()
            self.update()
        else:
            self._last_dynamic_dirty = self._dynamic_dirty_rect()

    def mouseMoveEvent(self, event):
        if self.selection_locked:
            return
        if self.drag is None:
            if self.start is None:
                self.hover_pos = event.position()
                self.hovered_window = self._window_at(self.hover_pos)
                self.setCursor(Qt.CursorShape.CrossCursor)
                self._update_dynamic()
            else:
                if self.hover_pos is not None:
                    self.hover_pos = None
                    self._update_dynamic()
                if self.mode == 'photo' and self.tool != 'view':
                    self.setCursor(Qt.CursorShape.ArrowCursor)
                else:
                    hit = self.hit_test_selection(event.position())
                    if hit is None and self._has_annotations():
                        self.setCursor(Qt.CursorShape.ArrowCursor)
                    else:
                        self.setCursor(self.cursor_for_hit(hit))
            return
        self.move_drag(event.position())

    def leaveEvent(self, event):
        if self.hover_pos is not None or self.hovered_window is not None:
            self.hover_pos = None
            self.hovered_window = None
            self._update_dynamic()
        super().leaveEvent(event)

    def move_drag(self, position):
        if self.selection_locked or self.drag is None:
            return
        point = QPointF(max(0, min(self.width(), position.x())), max(0, min(self.height(), position.y())))
        if not self._drag_moved and self.press is not None and (point - self.press).manhattanLength() >= 2:
            self._drag_moved = True
            if self.canvas:
                self.canvas.set_drag_hidden(True)
            if self.actions.isVisible():
                shadow_rect = self.actions.geometry().adjusted(-16, -16, 16, 22)
                self.actions.hide()
                self.update(shadow_rect.intersected(self.rect()))
        if self.drag == 'new':
            self.end = point
        else:
            r = QRectF(self.origin)
            if self.drag == 'move':
                delta = point - self.press
                delta = QPointF(
                    max(-r.left(), min(self.width() - r.right(), delta.x())),
                    max(-r.top(), min(self.height() - r.bottom(), delta.y())),
                )
                r.translate(delta)
            else:
                if 'w' in self.drag:
                    r.setLeft(min(point.x(), r.right() - 2))
                if 'e' in self.drag:
                    r.setRight(max(point.x(), r.left() + 2))
                if 'n' in self.drag:
                    r.setTop(min(point.y(), r.bottom() - 2))
                if 's' in self.drag:
                    r.setBottom(max(point.y(), r.top() + 2))
            self.start, self.end = r.topLeft(), r.bottomRight()
        self._update_dynamic()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.drag is None:
            return
        self.end_drag(event.position())

    def end_drag(self, point):
        if self.drag is None:
            return
        drag_kind = self.drag
        reset = drag_kind == 'new'
        self.move_drag(point)
        was_moved = self._drag_moved
        self.drag = None
        if self.canvas:
            self.canvas.set_drag_hidden(False)
        r = self.selection_rect()
        if reset and r.width() < 4 and r.height() < 4 and self._click_candidate_window is not None:
            r = self._click_candidate_window.intersected(QRectF(self.rect()))
            self._click_candidate_window = None
        if r.width() < 2 or r.height() < 2:
            self.start = self.end = None
            self.refresh_options()
            self.position_actions()
            self.update()
            return
        r = QRectF(r.toAlignedRect()).intersected(QRectF(self.rect()))
        self.start, self.end = r.topLeft(), r.bottomRight()
        if not reset and not was_moved and self.canvas is not None and self.canvas.isVisible():
            self._update_dynamic()
            return
        self.refresh_canvas(reset, preserve_local_marks=(drag_kind == 'move'))
        self.refresh_toolbar()
        self.position_actions()
        self.update()
        if self.mode == 'long':
            self.confirm()

    def rendered(self):
        if self.canvas:
            self.canvas.finish_text()
            return self.canvas.rendered()
        return crop_selection(self.image, self.selection_rect(), self.size())

    def save(self):
        if self.mode == 'photo' and not self.selection_locked and self.start is not None:
            self.save_selected.emit(self.rendered())

    def save_as(self):
        if self.mode == 'photo' and not self.selection_locked and self.start is not None:
            self.save_as_selected.emit(self.rendered())

    def pin(self):
        if self.mode == 'photo' and not self.selection_locked and self.start is not None:
            try:
                image = self.rendered()
            except ValueError:
                return
            self.pin_selected.emit(image)

    def beautify(self):
        if self.mode == 'photo' and not self.selection_locked and self.start is not None:
            try:
                image = self.rendered()
            except ValueError:
                return
            self.beautify_selected.emit(image)

    def confirm(self, keyboard=False):
        if self.selection_locked:
            return
        if self.start is None:
            return
        if self.mode == 'video':
            if self.selection_rect().width() >= 2 and self.selection_rect().height() >= 2:
                self.video_selected.emit(self.selection_rect())
            return
        if self.mode == 'long':
            if self.long_submitted:
                return
            if self.selection_rect().width() >= 80 and self.selection_rect().height() >= 80:
                self.long_submitted = True
                self.lock_selection()
                self.long_selected.emit(self.selection_rect())
            else:
                self.show_error('长截图请框选至少 80 × 80 的正文区域')
            return
        if keyboard and self.canvas and self.canvas.text_editor is not None:
            self.canvas.finish_text()
            self.setFocus()
            return
        try:
            image = self.rendered()
        except ValueError:
            return
        self.selected.emit(image)

    def _nudge_selection(self, dx, dy):
        r = self.selection_rect()
        nx = max(-r.left(), min(self.width() - r.right(), dx))
        ny = max(-r.top(), min(self.height() - r.bottom(), dy))
        if nx == 0 and ny == 0:
            return
        r.translate(nx, ny)
        self.start, self.end = r.topLeft(), r.bottomRight()
        self.refresh_canvas(reset=False, preserve_local_marks=True)
        self.position_actions()
        self.update()

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_Escape:
            self.handle_escape()
            return
        if self.canvas and self.canvas.text_editor is not None:
            super().keyPressEvent(event)
            return

        if self.start is None:
            if key == Qt.Key.Key_Shift:
                self.color_format = 'rgb' if self.color_format == 'hex' else 'hex'
                self.update()
                return
            if key == Qt.Key.Key_C and not (mods & Qt.KeyboardModifier.ControlModifier):
                pos = self.hover_pos
                if pos is None:
                    local = QPointF(self.mapFromGlobal(QCursor.pos()))
                    if QRectF(self.rect()).contains(local):
                        pos = local
                color = self.sample_color(pos)
                if color is not None:
                    formatted = self.format_color(color)
                    QApplication.clipboard().setText(formatted)
                    self.color_picked.emit(formatted)
                return
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
                step = 10 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1
                dx = (-step if key == Qt.Key.Key_Left else step if key == Qt.Key.Key_Right else 0)
                dy = (-step if key == Qt.Key.Key_Up else step if key == Qt.Key.Key_Down else 0)
                QCursor.setPos(QCursor.pos() + QPoint(dx, dy))
                local = QPointF(self.mapFromGlobal(QCursor.pos()))
                if QRectF(self.rect()).contains(local):
                    self.hover_pos = local
                    self.hovered_window = self._window_at(local)
                    self.update()
                return

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.confirm(True)
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.canvas:
            self.canvas.delete_selected()
            return
        if key == Qt.Key.Key_C and (mods & Qt.KeyboardModifier.ControlModifier) and self.start is not None:
            self.confirm(True)
            return

        if self.start is not None and not self.selection_locked:
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
                step = 10 if (mods & Qt.KeyboardModifier.ShiftModifier) else 1
                dx = (-step if key == Qt.Key.Key_Left else step if key == Qt.Key.Key_Right else 0)
                dy = (-step if key == Qt.Key.Key_Up else step if key == Qt.Key.Key_Down else 0)
                self._nudge_selection(dx, dy)
                return
            if self.mode == 'photo' and not (mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
                tool_keys = {
                    Qt.Key.Key_V: 'view',
                    Qt.Key.Key_B: 'pen',
                    Qt.Key.Key_P: 'pen',
                    Qt.Key.Key_H: 'highlighter',
                    Qt.Key.Key_R: 'rectangle',
                    Qt.Key.Key_A: 'arrow',
                    Qt.Key.Key_T: 'text',
                    Qt.Key.Key_N: 'step',
                    Qt.Key.Key_S: 'step',
                    Qt.Key.Key_M: 'mask',
                }
                if key in tool_keys:
                    self.set_tool(tool_keys[key])
                    return
                if key == Qt.Key.Key_F:
                    self.pin()
                    return
                if key == Qt.Key.Key_BracketLeft:
                    self.adjust_active_size(-1)
                    return
                if key == Qt.Key.Key_BracketRight:
                    self.adjust_active_size(1)
                    return
        super().keyPressEvent(event)
