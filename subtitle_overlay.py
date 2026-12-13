import ctypes

import session_log
import session_stats
import subtitle_export
import ui_theme
import os

import psutil
from i18n import t, LANGUAGES
from PyQt6.QtCore import QPoint, QPropertyAnimation, QEasingCurve, QSize, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QCursor, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x20

DEFAULT_STYLE = {
    "preset": "default",
    "bg_color": "#000000",
    "bg_opacity": 240,
    "header_color": "#1a1a2e",
    "header_opacity": 230,
    "border_radius": 8,
    "original_font_family": "Microsoft YaHei",
    "translation_font_family": "Microsoft YaHei",
    "original_font_size": 11,
    "translation_font_size": 14,
    "original_color": "#cccccc",
    "translation_color": "#ffffff",
    "timestamp_color": "#888899",
    "window_opacity": 95,
}

_BASE = DEFAULT_STYLE

STYLE_PRESETS = {
    "default": dict(_BASE),
    "transparent": {
        **_BASE,
        "preset": "transparent",
        "bg_opacity": 120,
        "header_opacity": 120,
        "window_opacity": 70,
    },
    "compact": {
        **_BASE,
        "preset": "compact",
        "original_font_size": 9,
        "translation_font_size": 11,
    },
    "light": {
        **_BASE,
        "preset": "light",
        "bg_color": "#e8e8f0",
        "bg_opacity": 230,
        "header_color": "#c8c8d8",
        "header_opacity": 220,
        "original_color": "#333333",
        "translation_color": "#111111",
        "timestamp_color": "#666688",
    },
    "dracula": {
        **_BASE,
        "preset": "dracula",
        "bg_color": "#282a36",
        "bg_opacity": 235,
        "header_color": "#44475a",
        "header_opacity": 230,
        "original_color": "#f8f8f2",
        "translation_color": "#f8f8f2",
        "timestamp_color": "#6272a4",
    },
    "nord": {
        **_BASE,
        "preset": "nord",
        "bg_color": "#2e3440",
        "bg_opacity": 235,
        "header_color": "#3b4252",
        "header_opacity": 230,
        "original_color": "#d8dee9",
        "translation_color": "#eceff4",
        "timestamp_color": "#4c566a",
    },
    "monokai": {
        **_BASE,
        "preset": "monokai",
        "bg_color": "#272822",
        "bg_opacity": 235,
        "header_color": "#3e3d32",
        "header_opacity": 230,
        "original_color": "#f8f8f2",
        "translation_color": "#f8f8f2",
        "timestamp_color": "#75715e",
    },
    "solarized": {
        **_BASE,
        "preset": "solarized",
        "bg_color": "#002b36",
        "bg_opacity": 235,
        "header_color": "#073642",
        "header_opacity": 230,
        "original_color": "#839496",
        "translation_color": "#eee8d5",
        "timestamp_color": "#586e75",
    },
    "gruvbox": {
        **_BASE,
        "preset": "gruvbox",
        "bg_color": "#282828",
        "bg_opacity": 235,
        "header_color": "#3c3836",
        "header_opacity": 230,
        "original_color": "#ebdbb2",
        "translation_color": "#fbf1c7",
        "timestamp_color": "#928374",
    },
    "tokyo_night": {
        **_BASE,
        "preset": "tokyo_night",
        "bg_color": "#1a1b26",
        "bg_opacity": 235,
        "header_color": "#24283b",
        "header_opacity": 230,
        "original_color": "#a9b1d6",
        "translation_color": "#c0caf5",
        "timestamp_color": "#565f89",
    },
    "catppuccin": {
        **_BASE,
        "preset": "catppuccin",
        "bg_color": "#1e1e2e",
        "bg_opacity": 235,
        "header_color": "#313244",
        "header_opacity": 230,
        "original_color": "#cdd6f4",
        "translation_color": "#cdd6f4",
        "timestamp_color": "#6c7086",
    },
    "one_dark": {
        **_BASE,
        "preset": "one_dark",
        "bg_color": "#282c34",
        "bg_opacity": 235,
        "header_color": "#3e4452",
        "header_opacity": 230,
        "original_color": "#abb2bf",
        "translation_color": "#e5c07b",
        "timestamp_color": "#636d83",
    },
    "everforest": {
        **_BASE,
        "preset": "everforest",
        "bg_color": "#2d353b",
        "bg_opacity": 235,
        "header_color": "#343f44",
        "header_opacity": 230,
        "original_color": "#d3c6aa",
        "translation_color": "#d3c6aa",
        "timestamp_color": "#859289",
    },
    "kanagawa": {
        **_BASE,
        "preset": "kanagawa",
        "bg_color": "#1f1f28",
        "bg_opacity": 235,
        "header_color": "#2a2a37",
        "header_opacity": 230,
        "original_color": "#dcd7ba",
        "translation_color": "#dcd7ba",
        "timestamp_color": "#54546d",
    },
}


def _hex_to_rgba(hex_color: str, opacity: int) -> str:
    hex_color = hex_color.lstrip("#")
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return f"rgba({r},{g},{b},{opacity})"


# Speaker bubble colors: teacher = porcelain blue, me = tea green
SPEAKER_TEACHER_BG = "rgba(46, 90, 172, 78)"
SPEAKER_ME_BG = "rgba(62, 107, 79, 78)"
SPEAKER_TEACHER_CHIP = "#8fb4f0"
SPEAKER_ME_CHIP = "#8fd0a8"


class ChatMessage(QFrame):
    """Chat bubble message: original (collapsible) + async translation.

    speaker="teacher" (porcelain blue, left) or "me" (tea green, right).
    Click a bubble to collapse it to the translation only.
    """

    _current_style = DEFAULT_STYLE
    _compact_mode = False
    # Responsive font sizes (pt), driven by the overlay window width.
    _zoom_trans_pt = ui_theme.CHAT_TRANS_PT
    _zoom_meta_pt = ui_theme.CHAT_META_PT

    @classmethod
    def set_zoom(cls, trans_pt: int, meta_pt: int):
        cls._zoom_trans_pt = int(trans_pt)
        cls._zoom_meta_pt = int(meta_pt)

    def __init__(
        self,
        msg_id: int,
        timestamp: str,
        original: str,
        source_lang: str,
        asr_ms: float,
        speaker: str = "teacher",
        parent=None,
    ):
        super().__init__(parent)
        self.msg_id = msg_id
        self.speaker = speaker
        self._original = original
        self._translated = ""
        self._timestamp = timestamp
        self._source_lang = source_lang
        self._asr_ms = asr_ms
        self._translate_ms = 0.0
        self._collapsed = False

        self.setObjectName("chat_bubble")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(10, 6, 10, 6)
        self._layout.setSpacing(2)

        s = self._current_style
        self._header_label = QLabel(self._build_header_html(s))
        self._header_label.setFont(
            QFont(s["original_font_family"], self._zoom_meta_pt)
        )
        self._header_label.setTextFormat(Qt.TextFormat.RichText)
        self._header_label.setWordWrap(True)
        self._header_label.setStyleSheet("background: transparent;")
        self._layout.addWidget(self._header_label)

        self._trans_label = QLabel(
            f'<span style="color:#999; font-style:italic;">{t("translating")}</span>'
        )
        self._trans_label.setFont(
            QFont(s["translation_font_family"], self._zoom_trans_pt)
        )
        self._trans_label.setTextFormat(Qt.TextFormat.RichText)
        self._trans_label.setWordWrap(True)
        self._trans_label.setStyleSheet("background: transparent;")
        self._layout.addWidget(self._trans_label)

        self.setToolTip(t("bubble_hint"))
        self._apply_bubble_style()

    def _speaker_chip(self):
        if self.speaker == "me":
            color = SPEAKER_ME_CHIP
            label = f"👤 {t('speaker_me')}"
        else:
            color = SPEAKER_TEACHER_CHIP
            label = f"👨‍🏫 {t('speaker_teacher')}"
        return f'<span style="color:{color}; font-weight:bold;">{label}</span>'

    def _build_header_html(self, s):
        chip = self._speaker_chip()
        meta = self._zoom_meta_pt
        if self._compact_mode:
            return (
                f'{chip} '
                f'<span style="color:{s["original_color"]};">{_escape(self._original)}</span>'
            )
        return (
            f'<span style="color:{s["timestamp_color"]}; font-size:{max(7, meta - 3)}pt;">{_escape(self._timestamp)}</span> '
            f'{chip} '
            f'<span style="color:{s["original_color"]}; font-size:{meta}pt;">{_escape(self._original)}</span>'
        )

    def _apply_bubble_style(self):
        bg = SPEAKER_ME_BG if self.speaker == "me" else SPEAKER_TEACHER_BG
        self.setStyleSheet(
            f"QFrame#chat_bubble {{ background: {bg}; border-radius: 14px; "
            f"border: 1px solid rgba(255,255,255,22); }}"
        )

    def mousePressEvent(self, event):
        # Click to collapse/expand: collapse shows translation only
        self._collapsed = not self._collapsed
        self._header_label.setVisible(not self._collapsed)
        event.accept()

    def update_streaming(self, partial_text: str):
        """Update translation label with partial streaming text (throttled)."""
        self._pending_streaming = partial_text
        if not hasattr(self, "_streaming_timer"):
            self._streaming_timer = QTimer()
            self._streaming_timer.setSingleShot(True)
            self._streaming_timer.setInterval(50)
            self._streaming_timer.timeout.connect(self._flush_streaming)
        if not self._streaming_timer.isActive():
            self._flush_streaming()
            self._streaming_timer.start()

    def _flush_streaming(self):
        text = getattr(self, "_pending_streaming", None)
        if text is None:
            return
        self._pending_streaming = None
        s = self._current_style
        pt = self._zoom_meta_pt if self._compact_mode else self._zoom_trans_pt
        self._trans_label.setText(
            f'<span style="color:{s["translation_color"]}; font-size:{pt}pt;">&gt; {_escape(text)}</span>'
        )

    def set_translation(self, translated: str, translate_ms: float):
        self._translated = translated or ""
        self._translate_ms = translate_ms
        # Stop streaming throttle if active
        if hasattr(self, "_streaming_timer"):
            self._streaming_timer.stop()
            self._pending_streaming = None
        s = self._current_style
        if translated:
            if self._compact_mode:
                self._trans_label.setText(
                    f'<span style="color:{s["translation_color"]}; font-size:{self._zoom_meta_pt}pt;">&gt; {_escape(translated)}</span>'
                )
            else:
                self._trans_label.setText(
                    f'<span style="color:{s["translation_color"]}; font-weight:bold; font-size:{self._zoom_trans_pt}pt;">{_escape(translated)}</span>'
                )
        else:
            self._trans_label.setText(
                f'<span style="color:#aaa; font-style:italic; font-size:{self._zoom_meta_pt}pt;">&gt; {t("same_language")}</span>'
            )

    def apply_style(self, s: dict):
        self._header_label.setText(self._build_header_html(s))
        self._header_label.setFont(
            QFont(s["original_font_family"], self._zoom_meta_pt)
        )
        self._trans_label.setFont(
            QFont(s["translation_font_family"], self._zoom_trans_pt)
        )
        if self._translated:
            if self._compact_mode:
                self._trans_label.setText(
                    f'<span style="color:{s["translation_color"]}; font-size:{self._zoom_meta_pt}pt;">&gt; {_escape(self._translated)}</span>'
                )
            else:
                self._trans_label.setText(
                    f'<span style="color:{s["translation_color"]}; font-weight:600; font-size:{self._zoom_trans_pt}pt;">{_escape(self._translated)}</span>'
                )
        self._apply_bubble_style()

    def apply_zoom(self):
        """Re-render fonts after the overlay window was resized."""
        s = self._current_style
        self._header_label.setText(self._build_header_html(s))
        self._header_label.setFont(
            QFont(s["original_font_family"], self._zoom_meta_pt)
        )
        self._trans_label.setFont(
            QFont(s["translation_font_family"], self._zoom_trans_pt)
        )
        if self._translated:
            self.set_translation(self._translated, self._translate_ms)
        self.updateGeometry()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu { background: #2a2a3a; color: #ddd; border: 1px solid #555; }
            QMenu::item:selected { background: #444; }
            QMenu::separator { height: 1px; background: #555; margin: 4px 0; }
        """)
        copy_orig = menu.addAction(t("copy_original"))
        copy_trans = menu.addAction(t("copy_translation"))
        copy_all = menu.addAction(t("copy_all"))
        menu.addSeparator()
        export_menu = menu.addMenu(t("export_menu"))
        export_orig = export_menu.addAction(t("export_original"))
        export_trans = export_menu.addAction(t("export_translation"))
        export_both = export_menu.addAction(t("export_all"))
        export_menu.addSeparator()
        export_srt = export_menu.addAction("SRT (.srt)")
        export_vtt = export_menu.addAction("VTT (.vtt)")
        menu.addSeparator()
        clear_list = menu.addAction(t("clear_list"))
        action = menu.exec(event.globalPos())
        if action == copy_orig:
            QApplication.clipboard().setText(self._original)
        elif action == copy_trans:
            QApplication.clipboard().setText(self._translated)
        elif action == copy_all:
            QApplication.clipboard().setText(f"{self._original}\n{self._translated}")
        elif action == clear_list:
            overlay = self.window()
            if hasattr(overlay, '_on_clear'):
                overlay._on_clear()
        elif action in (export_orig, export_trans, export_both, export_srt, export_vtt):
            mode = {
                export_orig: "original",
                export_trans: "translation",
                export_both: "both",
                export_srt: "srt",
                export_vtt: "vtt",
            }[action]
            overlay = self.window()
            if hasattr(overlay, "export_messages"):
                overlay.export_messages(mode, parent=self)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_BTN_CSS = """
    QPushButton {
        background: rgba(255,255,255,20);
        border: 1px solid rgba(255,255,255,40);
        border-radius: 3px;
        color: #aaa;
        font-size: 11px;
        padding: 0 6px;
    }
    QPushButton:hover {
        background: rgba(255,255,255,40);
        color: #ddd;
    }
"""

_BAR_CSS_TPL = """
    QProgressBar {{
        background: rgba(255,255,255,15);
        border: 1px solid rgba(255,255,255,30);
        border-radius: 3px;
        text-align: center;
        font-size: 8pt;
        color: #aaa;
    }}
    QProgressBar::chunk {{
        background: {color};
        border-radius: 2px;
    }}
"""


class MonitorBar(QWidget):
    """Compact system monitor displayed in the overlay."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet("background: transparent;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(2)

        row1 = QHBoxLayout()
        row1.setSpacing(6)

        # MIC bar (hidden when mic is disabled)
        self._mic_lbl = QLabel("MIC")
        self._mic_lbl.setFixedWidth(26)
        self._mic_lbl.setFont(QFont("Consolas", 8))
        self._mic_lbl.setStyleSheet("color: #888; background: transparent;")
        self._mic_lbl.setVisible(False)
        row1.addWidget(self._mic_lbl)

        self._mic_bar = QProgressBar()
        self._mic_bar.setRange(0, 100)
        self._mic_bar.setFixedHeight(14)
        self._mic_bar.setTextVisible(True)
        self._mic_bar.setFormat("%v%")
        self._mic_bar.setStyleSheet(_BAR_CSS_TPL.format(color="#c586c0"))
        self._mic_bar.setVisible(False)
        row1.addWidget(self._mic_bar)

        rms_lbl = QLabel("RMS:")
        rms_lbl.setFixedWidth(26)
        rms_lbl.setFont(QFont("Consolas", 8))
        rms_lbl.setStyleSheet("color: #888; background: transparent;")
        row1.addWidget(rms_lbl)

        self._rms_bar = QProgressBar()
        self._rms_bar.setRange(0, 100)
        self._rms_bar.setFixedHeight(14)
        self._rms_bar.setTextVisible(True)
        self._rms_bar.setFormat("%v%")
        self._rms_bar.setStyleSheet(_BAR_CSS_TPL.format(color="#4ec9b0"))
        row1.addWidget(self._rms_bar)

        vad_lbl = QLabel("VAD:")
        vad_lbl.setFixedWidth(26)
        vad_lbl.setFont(QFont("Consolas", 8))
        vad_lbl.setStyleSheet("color: #888; background: transparent;")
        row1.addWidget(vad_lbl)

        self._vad_bar = QProgressBar()
        self._vad_bar.setRange(0, 100)
        self._vad_bar.setFixedHeight(14)
        self._vad_bar.setTextVisible(True)
        self._vad_bar.setFormat("%v%")
        self._vad_bar.setStyleSheet(_BAR_CSS_TPL.format(color="#dcdcaa"))
        row1.addWidget(self._vad_bar)

        layout.addLayout(row1)

        self._stats_label = QLabel()
        self._stats_label.setFont(QFont("Consolas", 8))
        self._stats_label.setStyleSheet("color: #888; background: transparent;")
        self._stats_label.setTextFormat(Qt.TextFormat.RichText)
        self._stats_label.setWordWrap(True)
        layout.addWidget(self._stats_label)

        self._proc = psutil.Process(os.getpid())
        self._proc.cpu_percent(interval=None)  # Prime the counter
        self._cpu = 0
        self._ram_mb = 0.0
        self._gpu_text = "N/A"
        self._asr_device = ""
        self._asr_count = 0
        self._tl_count = 0
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._cost = 0.0

        self._sys_timer = QTimer(self)
        self._sys_timer.timeout.connect(self._update_system)
        self._sys_timer.start(1000)
        self._update_system()
        self._refresh_stats()

    def update_audio(self, rms: float, vad: float, mic_rms=None):
        self._rms_bar.setValue(min(100, int(rms * 500)))
        self._vad_bar.setValue(min(100, int(vad * 100)))
        mic_active = mic_rms is not None
        if self._mic_lbl.isVisible() != mic_active:
            self._mic_lbl.setVisible(mic_active)
            self._mic_bar.setVisible(mic_active)
        if mic_active:
            self._mic_bar.setValue(min(100, int(mic_rms * 500)))

    def update_asr_device(self, device: str):
        self._asr_device = device
        self._refresh_stats()

    def update_pipeline_stats(
        self, asr_count, tl_count, prompt_tokens, completion_tokens, cost=0.0
    ):
        self._asr_count = asr_count
        self._tl_count = tl_count
        self._prompt_tokens = prompt_tokens
        self._completion_tokens = completion_tokens
        self._cost = cost
        self._refresh_stats()

    def _update_system(self):
        try:
            self._cpu = int(self._proc.cpu_percent(interval=None) / os.cpu_count())
            self._ram_mb = self._proc.memory_info().rss / 1024 / 1024
        except Exception:
            pass
        try:
            import torch

            if torch.cuda.is_available():
                alloc = torch.cuda.memory_allocated() / 1024 / 1024
                self._gpu_text = f"{alloc:.0f}MB"
            else:
                self._gpu_text = "N/A"
        except Exception:
            self._gpu_text = "N/A"
        self._refresh_stats()

    def _refresh_stats(self):
        st = session_stats.SessionStats(
            asr_count=self._asr_count,
            translate_count=self._tl_count,
            prompt_tokens=self._prompt_tokens,
            completion_tokens=self._completion_tokens,
        )
        tokens_str = st.format_tokens()
        dev_str = ""
        if self._asr_device:
            dev_color = "#4ec9b0" if "cuda" in self._asr_device.lower() else "#dcdcaa"
            dev_str = (
                f'<span style="color:{dev_color};">{self._asr_device}</span> '
                f'<span style="color:#555;">|</span> '
            )
        cost_str = ""
        if self._cost > 0:
            from i18n import get_lang
            symbol = "¥" if get_lang() == "zh" else "$"
            cost_str = f' <span style="color:#fa5;">{symbol}{self._cost:.4f}</span>'
        self._stats_label.setText(
            f"{dev_str}"
            f'<span style="color:#6cf;">CPU</span> {self._cpu}% '
            f'<span style="color:#6cf;">RAM</span> {self._ram_mb:.0f}MB '
            f'<span style="color:#6cf;">GPU</span> {self._gpu_text} '
            f'<span style="color:#555;">|</span> '
            f'<span style="color:#8b8;">ASR</span> {self._asr_count} '
            f'<span style="color:#db8;">TL</span> {self._tl_count} '
            f'<span style="color:#c9c;">Tok</span> {tokens_str} '
            f'<span style="color:#666;">({self._prompt_tokens}\u2191{self._completion_tokens}\u2193)</span>'
            f'{cost_str}'
        )


class _DragArea(QWidget):
    """Small draggable area (title + grip)."""

    drag_finished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self._drag_pos = None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = (
                event.globalPosition().toPoint()
                - self.window().frameGeometry().topLeft()
            )

    def mouseMoveEvent(self, event):
        if self._drag_pos and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        if self._drag_pos:
            self._drag_pos = None
            self.drag_finished.emit()


_COMBO_CSS = """
    QComboBox {
        background: rgba(255,255,255,20);
        border: 1px solid rgba(255,255,255,40);
        border-radius: 3px;
        color: #aaa;
        font-size: 11px;
        padding: 0 4px;
    }
    QComboBox:hover { background: rgba(255,255,255,40); color: #ddd; }
    QComboBox::drop-down { border: none; width: 14px; }
    QComboBox::down-arrow { image: none; border: none; }
    QComboBox QAbstractItemView {
        background: #2a2a3a; color: #ccc; selection-background-color: #444;
    }
"""

_CHECK_CSS = (
    "QCheckBox { color: #888; background: transparent; spacing: 3px; }"
    "QCheckBox::indicator { width: 12px; height: 12px; }"
)


class DragHandle(QWidget):
    """Top bar: row1=title+buttons, row2=checkboxes+combos."""

    settings_clicked = pyqtSignal()
    subtitle_clicked = pyqtSignal()
    click_through_toggled = pyqtSignal(bool)
    topmost_toggled = pyqtSignal(bool)
    auto_scroll_toggled = pyqtSignal(bool)
    taskbar_toggled = pyqtSignal(bool)
    target_language_changed = pyqtSignal(str)
    source_language_changed = pyqtSignal(str)
    model_changed = pyqtSignal(int)
    start_clicked = pyqtSignal()
    stop_clicked = pyqtSignal()
    clear_clicked = pyqtSignal()
    hide_clicked = pyqtSignal()
    quit_clicked = pyqtSignal()
    mode_changed = pyqtSignal(str)  # "full" or "compact"
    position_changed = pyqtSignal()
    view_mode_toggled = pyqtSignal(str)  # "bar" (lecture) | "chat" (defense)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode = "full"
        self.setFixedHeight(66)
        self.setStyleSheet(ui_theme.HEADER_QSS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 2, 8, 2)
        outer.setSpacing(2)

        # Row 1: drag title + action buttons
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(3)

        drag = _DragArea()
        drag.drag_finished.connect(self.position_changed)
        drag.setStyleSheet("background: transparent;")
        drag_layout = QHBoxLayout(drag)
        drag_layout.setContentsMargins(0, 0, 4, 0)
        drag_layout.setSpacing(6)

        title = QLabel("\u2630  LiveTranslate")
        title.setFont(QFont(ui_theme.UI_FONT, 10, QFont.Weight.DemiBold))
        title.setStyleSheet(
            f"color: {ui_theme.ACCENT}; background: transparent;"
        )
        drag_layout.addWidget(title)
        drag_layout.addStretch()
        row1.addWidget(drag, 1)

        def _btn(text, tip=None):
            b = QPushButton(text)
            b.setFixedHeight(22)
            b.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            b.setFont(QFont(ui_theme.UI_FONT, 9))
            b.setStyleSheet(ui_theme.BUTTON_QSS)
            if tip:
                b.setToolTip(tip)
            return b

        hide_btn = _btn(t("hide"))
        hide_btn.clicked.connect(self.hide_clicked.emit)
        row1.addWidget(hide_btn)
        self._hide_btn = hide_btn
        self._hotkey_label = ""

        self._subtitle_btn = _btn(t("subtitle"))
        self._subtitle_btn.clicked.connect(self.subtitle_clicked.emit)
        row1.addWidget(self._subtitle_btn)

        # A/B view toggle: lecture subtitle bar <-> defense chat bubbles
        self._view_btn = _btn(t("view_bar"))
        self._view_btn.setToolTip(t("view_mode_tip"))
        self._view_btn.clicked.connect(self._toggle_view)
        self._view_btn.setStyleSheet(ui_theme.ACCENT_BUTTON_QSS)
        row1.addWidget(self._view_btn)

        self._running = False
        self._start_stop_btn = _btn(t("paused"))
        self._start_stop_btn.clicked.connect(self._on_start_stop)
        row1.addWidget(self._start_stop_btn)

        self._clear_btn = _btn(t("clear"))
        self._clear_btn.clicked.connect(self.clear_clicked.emit)
        row1.addWidget(self._clear_btn)

        # Mode toggle button
        self._mode_btn = _btn(t("mode_full"))
        self._mode_btn.clicked.connect(self._toggle_mode)
        row1.addWidget(self._mode_btn)

        settings_btn = _btn(t("settings"))
        settings_btn.clicked.connect(self.settings_clicked.emit)
        row1.addWidget(settings_btn)

        quit_btn = _btn(t("quit"))
        quit_btn.setStyleSheet(
            _BTN_CSS.replace("rgba(255,255,255,20)", "rgba(200,60,60,40)").replace(
                "rgba(255,255,255,40)", "rgba(200,60,60,80)"
            )
        )
        quit_btn.clicked.connect(self.quit_clicked.emit)
        row1.addWidget(quit_btn)

        outer.addLayout(row1)

        # Row 2 area: checkboxes (row 2a) + model/lang combos (row 2b)
        self._row2_widget = QWidget()
        self._row2_widget.setStyleSheet("background: transparent;")
        row2_outer = QVBoxLayout(self._row2_widget)
        row2_outer.setContentsMargins(0, 0, 0, 0)
        row2_outer.setSpacing(2)

        # Row 2a: checkboxes
        row2a = QHBoxLayout()
        row2a.setContentsMargins(0, 0, 0, 0)
        row2a.setSpacing(6)

        self._ct_check = QCheckBox(t("click_through"))
        self._ct_check.setFont(QFont("Consolas", 8))
        self._ct_check.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._ct_check.setStyleSheet(_CHECK_CSS)
        self._ct_check.toggled.connect(self.click_through_toggled.emit)
        row2a.addWidget(self._ct_check)

        self._topmost_check = QCheckBox(t("top_most"))
        self._topmost_check.setFont(QFont("Consolas", 8))
        self._topmost_check.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._topmost_check.setStyleSheet(_CHECK_CSS)
        self._topmost_check.setChecked(True)
        self._topmost_check.toggled.connect(self.topmost_toggled.emit)
        row2a.addWidget(self._topmost_check)

        self._auto_scroll = QCheckBox(t("auto_scroll"))
        self._auto_scroll.setFont(QFont("Consolas", 8))
        self._auto_scroll.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._auto_scroll.setStyleSheet(_CHECK_CSS)
        self._auto_scroll.setChecked(True)
        self._auto_scroll.toggled.connect(self.auto_scroll_toggled.emit)
        row2a.addWidget(self._auto_scroll)

        self._taskbar_check = QCheckBox(t("taskbar"))
        self._taskbar_check.setFont(QFont("Consolas", 8))
        self._taskbar_check.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._taskbar_check.setStyleSheet(_CHECK_CSS)
        self._taskbar_check.setChecked(False)
        self._taskbar_check.toggled.connect(self.taskbar_toggled.emit)
        row2a.addWidget(self._taskbar_check)

        row2a.addStretch()
        row2_outer.addLayout(row2a)

        # Row 2b: model + source language + target language combos (stretch to fill)
        row2b = QHBoxLayout()
        row2b.setContentsMargins(0, 0, 0, 0)
        row2b.setSpacing(4)

        _lbl_css = "color: #888; background: transparent;"
        _lbl_font = QFont("Consolas", 8)
        _combo_font = QFont("Consolas", 8)

        model_lbl = QLabel(t("model_label"))
        model_lbl.setFont(_lbl_font)
        model_lbl.setStyleSheet(_lbl_css)
        row2b.addWidget(model_lbl)

        self._model_combo = QComboBox()
        self._model_combo.setFixedHeight(18)
        self._model_combo.setFont(_combo_font)
        self._model_combo.setStyleSheet(_COMBO_CSS)
        self._model_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._model_combo.currentIndexChanged.connect(self.model_changed.emit)
        row2b.addWidget(self._model_combo, 3)

        src_lbl = QLabel(t("source_label"))
        src_lbl.setFont(_lbl_font)
        src_lbl.setStyleSheet(_lbl_css)
        row2b.addWidget(src_lbl)

        self._source_lang = QComboBox()
        self._source_lang.setFixedHeight(18)
        self._source_lang.setFont(_combo_font)
        self._source_lang.setStyleSheet(_COMBO_CSS)
        self._source_lang.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        for code, native in LANGUAGES:
            label = t("asr_lang_auto") if code == "auto" else native
            self._source_lang.addItem(f"{code} - {label}", code)
        self._source_lang.currentIndexChanged.connect(
            lambda idx: self.source_language_changed.emit(
                self._source_lang.currentData() or "auto"
            )
        )
        row2b.addWidget(self._source_lang, 2)

        tgt_lbl = QLabel(t("target_label"))
        tgt_lbl.setFont(_lbl_font)
        tgt_lbl.setStyleSheet(_lbl_css)
        row2b.addWidget(tgt_lbl)

        self._target_lang = QComboBox()
        self._target_lang.setFixedHeight(18)
        self._target_lang.setFont(_combo_font)
        self._target_lang.setStyleSheet(_COMBO_CSS)
        self._target_lang.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        for code, native in LANGUAGES:
            if code == "auto":
                continue
            self._target_lang.addItem(f"{code} - {native}", code)
        self._target_lang.currentIndexChanged.connect(
            lambda idx: self.target_language_changed.emit(
                self._target_lang.currentData() or "zh"
            )
        )
        row2b.addWidget(self._target_lang, 2)

        row2_outer.addLayout(row2b)

        outer.addWidget(self._row2_widget)

    def _on_start_stop(self):
        if self._running:
            self.stop_clicked.emit()
        else:
            self.start_clicked.emit()

    _PAUSED_CSS = _BTN_CSS.replace(
        "rgba(255,255,255,20)", "rgba(220,180,60,50)"
    ).replace("color: #aaa", "color: #ddb")

    def set_target_language(self, lang: str):
        idx = self._target_lang.findData(lang)
        if idx >= 0:
            self._target_lang.blockSignals(True)
            self._target_lang.setCurrentIndex(idx)
            self._target_lang.blockSignals(False)

    def set_source_language(self, lang: str):
        idx = self._source_lang.findData(lang)
        if idx >= 0:
            self._source_lang.blockSignals(True)
            self._source_lang.setCurrentIndex(idx)
            self._source_lang.blockSignals(False)

    def set_models(self, models: list, active_index: int = 0):
        self._model_combo.blockSignals(True)
        self._model_combo.clear()
        for m in models:
            self._model_combo.addItem(m.get("name", m.get("model", "?")))
        if 0 <= active_index < self._model_combo.count():
            self._model_combo.setCurrentIndex(active_index)
        self._model_combo.blockSignals(False)

    @property
    def auto_scroll(self) -> bool:
        return self._auto_scroll.isChecked()

    def set_running(self, running: bool):
        self._running = running
        if running:
            self._start_stop_btn.setText(t("running"))
            self._start_stop_btn.setStyleSheet(_BTN_CSS)
        else:
            self._start_stop_btn.setText(t("paused"))
            self._start_stop_btn.setStyleSheet(self._PAUSED_CSS)

    def _toggle_mode(self):
        new_mode = "compact" if self._mode == "full" else "full"
        self._apply_mode(new_mode)
        self.mode_changed.emit(new_mode)

    def set_hotkey_label(self, label: str):
        """Show the global hide hotkey in the hide button tooltip."""
        self._hotkey_label = label or ""
        if hasattr(self, "_hide_btn"):
            self._hide_btn.setToolTip(
                f"{t('hide')}  ({self._hotkey_label})" if self._hotkey_label else t("hide")
            )

    def _toggle_view(self):
        # Current view label shows the *target* mode; flip it.
        if self._view_btn.text() == t("view_bar"):
            self.view_mode_toggled.emit("bar")
        else:
            self.view_mode_toggled.emit("chat")

    def set_view_label(self, mode: str):
        self._view_btn.setText(t("view_chat") if mode == "bar" else t("view_bar"))

    def _apply_mode(self, mode: str):
        self._mode = mode
        compact = mode == "compact"
        self._row2_widget.setVisible(not compact)
        self._clear_btn.setVisible(not compact)
        self._subtitle_btn.setVisible(not compact)
        self._mode_btn.setText(t("mode_compact") if compact else t("mode_full"))
        self.setFixedHeight(24 if compact else 62)

    def set_mode(self, mode: str):
        if mode != self._mode:
            self._apply_mode(mode)

    def set_subtitle_checked(self, checked: bool):
        self._subtitle_btn.setStyleSheet(
            _BTN_CSS.replace("rgba(255,255,255,20)", "rgba(80,180,80,40)").replace(
                "rgba(255,255,255,40)", "rgba(80,180,80,80)"
            ) if checked else _BTN_CSS
        )


class SubtitleOverlay(QWidget):
    """Chat-style overlay window for displaying live transcription."""

    add_message_signal = pyqtSignal(int, str, str, str, float, str)
    update_translation_signal = pyqtSignal(int, str, float)
    update_streaming_signal = pyqtSignal(int, str)
    clear_signal = pyqtSignal()
    # Monitor signals (thread-safe)
    update_monitor_signal = pyqtSignal(float, float, object)
    update_stats_signal = pyqtSignal(int, int, int, int, float)
    update_asr_device_signal = pyqtSignal(str)

    settings_requested = pyqtSignal()
    target_language_changed = pyqtSignal(str)
    source_language_changed = pyqtSignal(str)
    model_switch_requested = pyqtSignal(int)
    start_requested = pyqtSignal()
    stop_requested = pyqtSignal()
    hide_requested = pyqtSignal()
    quit_requested = pyqtSignal()
    subtitle_toggled = pyqtSignal()
    mode_changed = pyqtSignal(str)  # "full" or "compact"
    position_changed = pyqtSignal()
    view_mode_changed = pyqtSignal(str)  # "bar" | "chat" (from handle toggle)

    def __init__(self, config):
        super().__init__()
        self._config = config
        self._messages = {}
        self._max_messages = 50

        # Session archive: one SRT per program run, independent of the
        # 50-message display cap above, so nothing scrolls out of reach.
        cfg = config or {}
        self._session_log = session_log.SessionLog(
            os.path.dirname(os.path.abspath(__file__)),
            enabled=bool(cfg.get("session_log", True)),
        )
        self._session_timer = QTimer(self)
        self._session_timer.setInterval(4000)
        self._session_timer.timeout.connect(self._session_log.flush)
        self._session_timer.start()
        _app = QApplication.instance()
        if _app is not None:
            _app.aboutToQuit.connect(self._session_log.close)
        self._click_through = False
        self._height_before_compact = None
        self._mode_anim = None
        # NOTE: must match _setup_ui(), which starts with the scroll list
        # visible and the lecture bar hidden. A "bar" default here made
        # set_view_mode("bar") a no-op, so the bar never rendered on launch.
        self._view_mode = "chat"  # "chat" (bubbles) | "bar" (lecture subtitle bar)
        self._pos_save_timer = QTimer(self)
        self._pos_save_timer.setSingleShot(True)
        self._pos_save_timer.setInterval(500)
        self._pos_save_timer.timeout.connect(lambda: self.position_changed.emit())
        self._last_saved_geo = None
        # Responsive chat font scaling: re-render bubbles shortly after a resize.
        self._chat_zoom = ui_theme.chat_pts(620)
        ChatMessage.set_zoom(*self._chat_zoom)
        self._chat_zoom_timer = QTimer(self)
        self._chat_zoom_timer.setSingleShot(True)
        self._chat_zoom_timer.setInterval(120)
        self._chat_zoom_timer.timeout.connect(self._apply_chat_zoom)
        self._setup_ui()
        self._setup_idle_fade()

        self.add_message_signal.connect(self._on_add_message)
        self.update_translation_signal.connect(self._on_update_translation)
        self.update_streaming_signal.connect(self._on_update_streaming)
        self.clear_signal.connect(self._on_clear)
        self.update_monitor_signal.connect(self._on_update_monitor)
        self.update_stats_signal.connect(self._on_update_stats)
        self.update_asr_device_signal.connect(self._on_update_asr_device)

    def _setup_ui(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setWindowTitle("Чайный путь（茶译路）")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        screen = QApplication.primaryScreen()
        geo = screen.availableGeometry()
        width = 620
        height = 500
        x = geo.right() - width - 20
        y = geo.bottom() - height - 60
        self.setGeometry(x, y, width, height)
        self.setMinimumSize(480, 200)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self._container = QWidget()
        self._container.setStyleSheet(
            "background-color: rgba(15, 15, 25, 205); border-radius: 14px;"
            "border: 1px solid rgba(255,255,255,26);"
        )

        container_layout = QVBoxLayout(self._container)
        container_layout.setContentsMargins(4, 4, 4, 4)
        container_layout.setSpacing(0)

        # Drag handle
        self._handle = DragHandle()
        self._handle.settings_clicked.connect(self.settings_requested.emit)
        self._handle.subtitle_clicked.connect(self.subtitle_toggled.emit)
        self._handle.click_through_toggled.connect(self._set_click_through)
        self._handle.topmost_toggled.connect(self._set_topmost)
        self._handle.taskbar_toggled.connect(self._set_taskbar)
        self._handle.target_language_changed.connect(self.target_language_changed.emit)
        self._handle.source_language_changed.connect(self.source_language_changed.emit)
        self._handle.model_changed.connect(self.model_switch_requested.emit)
        self._handle.start_clicked.connect(self.start_requested.emit)
        self._handle.stop_clicked.connect(self.stop_requested.emit)
        self._handle.hide_clicked.connect(self.hide_requested.emit)
        self._handle.clear_clicked.connect(self._on_clear)
        self._handle.quit_clicked.connect(self.quit_requested.emit)
        self._handle.mode_changed.connect(self._on_mode_changed)
        self._handle.position_changed.connect(self.position_changed)
        self._handle.view_mode_toggled.connect(self._on_handle_view_toggle)
        container_layout.addWidget(self._handle)

        # Monitor bar (collapsible)
        self._monitor = MonitorBar()
        container_layout.addWidget(self._monitor)

        # Scroll area
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setStyleSheet("""
            QScrollArea { border: none; background: transparent; }
            QScrollBar:vertical {
                width: 6px; background: transparent;
            }
            QScrollBar::handle:vertical {
                background: rgba(255,255,255,60); border-radius: 3px;
                min-height: 20px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)

        self._msg_container = QWidget()
        self._msg_container.setStyleSheet("background: transparent;")
        self._msg_layout = QVBoxLayout(self._msg_container)
        self._msg_layout.setContentsMargins(0, 0, 0, 0)
        self._msg_layout.setSpacing(2)
        self._msg_layout.addStretch()

        self._scroll.setWidget(self._msg_container)
        container_layout.addWidget(self._scroll)

        # Lecture subtitle bar view (A mode): big translation + small original
        self._subtitle_bar = QWidget()
        self._subtitle_bar.setStyleSheet(ui_theme.BAR_QSS)
        bar_layout = QVBoxLayout(self._subtitle_bar)
        bar_layout.setContentsMargins(ui_theme.PAD_H, ui_theme.PAD_V, ui_theme.PAD_H, ui_theme.PAD_V)
        bar_layout.setSpacing(ui_theme.GAP_LINES)
        self._bar_trans_label = QLabel(t("bar_placeholder"))
        self._bar_trans_label.setFont(
            QFont("Microsoft YaHei", ui_theme.TRANS_PT_DEFAULT, QFont.Weight.DemiBold)
        )
        self._bar_trans_label.setStyleSheet(ui_theme.TRANS_LABEL_QSS)
        self._bar_trans_label.setWordWrap(True)
        self._bar_trans_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar_layout.addWidget(self._bar_trans_label)
        separator = QFrame()
        separator.setFixedHeight(1)
        separator.setStyleSheet("background: rgba(255,255,255,18); border: none;")
        bar_layout.addWidget(separator)
        self._bar_orig_label = QLabel("")
        self._bar_orig_label.setFont(QFont("Microsoft YaHei", ui_theme.ORIG_PT_DEFAULT))
        self._bar_orig_label.setStyleSheet(ui_theme.ORIG_LABEL_QSS)
        self._bar_orig_label.setWordWrap(True)
        self._bar_orig_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar_layout.addWidget(self._bar_orig_label)
        bar_layout.addStretch(1)
        self._subtitle_bar.setVisible(False)
        container_layout.addWidget(self._subtitle_bar)

        grip_row = QHBoxLayout()
        grip_row.addStretch()
        self._grip = QSizeGrip(self)
        self._grip.setFixedSize(16, 16)
        self._grip.setStyleSheet("background: transparent;")
        grip_row.addWidget(self._grip)
        container_layout.addLayout(grip_row)

        main_layout.addWidget(self._container)

        self._ct_timer = QTimer(self)
        self._ct_timer.timeout.connect(self._check_click_through)
        self._ct_timer.start(50)

    def _schedule_pos_save(self):
        if not self.isVisible():
            return
        geo = (self.x(), self.y(), self.width(), self.height())
        if geo != self._last_saved_geo:
            self._last_saved_geo = geo
            self._pos_save_timer.start()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._schedule_pos_save()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout_bar_width()
        # Debounce bubble font rescaling while dragging a window edge.
        if getattr(self, "_view_mode", "chat") == "chat":
            self._chat_zoom_timer.start()
        self._schedule_pos_save()

    def _apply_chat_zoom(self):
        """Resize bubble fonts to the current window width (chat mode)."""
        trans, meta = ui_theme.chat_pts(self.width())
        if (trans, meta) == self._chat_zoom:
            return
        self._chat_zoom = (trans, meta)
        ChatMessage.set_zoom(trans, meta)
        for msg in self._messages.values():
            msg.apply_zoom()

    def set_running(self, running: bool):
        self._handle.set_running(running)

    def set_hotkey_label(self, label: str):
        self._handle.set_hotkey_label(label)

    def _set_topmost(self, enabled: bool):
        flags = self.windowFlags()
        if enabled:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()

    def _set_taskbar(self, enabled: bool):
        flags = self.windowFlags()
        if enabled:
            flags &= ~Qt.WindowType.Tool
        else:
            flags |= Qt.WindowType.Tool
        self.setWindowFlags(flags)
        self.show()

    def _set_click_through(self, enabled: bool):
        self._click_through = enabled
        if not enabled:
            hwnd = int(self.winId())
            style = ctypes.windll.user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
            if style & _WS_EX_TRANSPARENT:
                ctypes.windll.user32.SetWindowLongW(
                    hwnd, _GWL_EXSTYLE, style & ~_WS_EX_TRANSPARENT
                )

    def _check_click_through(self):
        if not self._click_through:
            return
        cursor = QCursor.pos()
        local = self.mapFromGlobal(cursor)
        hwnd = int(self.winId())
        style = ctypes.windll.user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)

        scroll_top = self._scroll.mapTo(self, QPoint(0, 0)).y()
        in_header = 0 <= local.x() <= self.width() and 0 <= local.y() < scroll_top

        if in_header:
            if style & _WS_EX_TRANSPARENT:
                ctypes.windll.user32.SetWindowLongW(
                    hwnd, _GWL_EXSTYLE, style & ~_WS_EX_TRANSPARENT
                )
        else:
            if not (style & _WS_EX_TRANSPARENT):
                ctypes.windll.user32.SetWindowLongW(
                    hwnd, _GWL_EXSTYLE, style | _WS_EX_TRANSPARENT
                )

    def _on_mode_changed(self, mode: str):
        compact = mode == "compact"
        self._monitor.setVisible(not compact)
        ChatMessage._compact_mode = compact
        s = ChatMessage._current_style
        for msg in self._messages.values():
            msg.apply_style(s)
        self.mode_changed.emit(mode)

        # Animate window height
        if self._mode_anim and self._mode_anim.state() != QPropertyAnimation.State.Stopped:
            self._mode_anim.stop()

        if compact:
            self._height_before_compact = self.height()
            target_h = self.minimumHeight()
        else:
            target_h = self._height_before_compact or 500

        actual_h = self.frameGeometry().height()
        if abs(actual_h - target_h) < 10:
            self.resize(self.width(), target_h)
        else:
            anim = QPropertyAnimation(self, b"size")
            anim.setDuration(200)
            anim.setStartValue(QSize(self.width(), actual_h))
            anim.setEndValue(QSize(self.width(), target_h))
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._mode_anim = anim
            anim.start()

    def set_mode(self, mode: str):
        self._handle.set_mode(mode)

    def set_subtitle_checked(self, checked: bool):
        self._handle.set_subtitle_checked(checked)

    @pyqtSlot(float, float, object)
    def _on_update_monitor(self, rms: float, vad_conf: float, mic_rms):
        self._monitor.update_audio(rms, vad_conf, mic_rms)

    @pyqtSlot(int, int, int, int, float)
    def _on_update_stats(self, asr_count, tl_count, prompt_tokens, completion_tokens, cost):
        self._monitor.update_pipeline_stats(
            asr_count, tl_count, prompt_tokens, completion_tokens, cost
        )

    @pyqtSlot(str)
    def _on_update_asr_device(self, device: str):
        self._monitor.update_asr_device(device)

    def _bar_available_width(self) -> int:
        """Usable text width inside the lecture bar (without paddings)."""
        max_w = max(320, int(self.width() * ui_theme.MAX_BAR_WIDTH_RATIO))
        return max(160, max_w - 2 * ui_theme.PAD_H)

    def _fit_bar_text(self, text: str, max_lines: int, label=None) -> str:
        """Trim to `max_lines` with an ellipsis so the bar can never clip text.

        Char-count estimate (QFontMetrics.boundingRect reported unreliable wrap
        heights here); verified visually on the screenshot harness.
        """
        if not text:
            return text
        from PyQt6.QtGui import QFontMetrics

        fm = QFontMetrics((label or self._bar_trans_label).font())
        per_char = max(6, fm.averageCharWidth())
        per_line = max(6, self._bar_available_width() // per_char)
        limit = per_line * max(1, max_lines)
        if len(text) <= limit:
            return text
        return text[: max(1, limit - 1)].rstrip() + "…"

    def _sync_bar(self, msg):
        """Live-update the lecture subtitle bar from a teacher message."""
        if self._view_mode != "bar" or getattr(msg, "speaker", "teacher") != "teacher":
            return
        if msg._translated:
            trans, orig = self._fit_bar_content(
                msg._translated, msg._original or ""
            )
            self._bar_trans_label.setText(_escape(trans))
            self._bar_orig_label.setText(_escape(orig))
        else:
            trans, _ = self._fit_bar_content(msg._original or "", "")
            self._bar_trans_label.setText(
                _escape(trans) or t("bar_placeholder")
            )
            self._bar_orig_label.setText("")

    def _refresh_bar(self):
        # Show the latest teacher message (lecture mode)
        for msg_id in sorted(self._messages.keys(), reverse=True):
            msg = self._messages[msg_id]
            if getattr(msg, "speaker", "teacher") == "teacher":
                self._sync_bar(msg)
                return
        self._bar_trans_label.setText(t("bar_placeholder"))
        self._bar_orig_label.setText("")

    def _on_handle_view_toggle(self, mode: str):
        self.set_view_mode(mode)
        self.view_mode_changed.emit(mode)

    def set_view_mode(self, mode: str):
        if mode == self._view_mode:
            return
        self._view_mode = mode
        bar = mode == "bar"
        self._scroll.setVisible(not bar)
        self._subtitle_bar.setVisible(bar)
        self._relayout_bar_width()
        container_layout = self._container.layout()
        if container_layout is not None:
            container_layout.activate()
        if hasattr(self, "_handle"):
            self._handle.set_view_label(mode)
        if bar:
            self._refresh_bar()
        else:
            self._scroll_to_bottom()

    @pyqtSlot(int, str, str, str, float, str)
    def _on_add_message(self, msg_id, timestamp, original, source_lang, asr_ms, speaker):
        msg = ChatMessage(
            msg_id, timestamp, original, source_lang, asr_ms, speaker=speaker
        )
        self._messages[msg_id] = msg
        self._session_log.add(msg_id, timestamp, original)
        self._kick_idle()

        # Speaker alignment: teacher left, me right
        row = QHBoxLayout()
        row.setSpacing(0)
        if speaker == "me":
            row.setContentsMargins(0, 0, 8, 0)
            row.addStretch(1)
            row.addWidget(msg, 4)
        else:
            row.setContentsMargins(8, 0, 0, 0)
            row.addWidget(msg, 4)
            row.addStretch(1)
        wrapper = QWidget()
        wrapper.setLayout(row)
        msg._row_widget = wrapper
        self._msg_layout.addWidget(wrapper)

        if len(self._messages) > self._max_messages:
            oldest_id = min(self._messages.keys())
            old_msg = self._messages.pop(oldest_id)
            row_widget = getattr(old_msg, "_row_widget", old_msg)
            self._msg_layout.removeWidget(row_widget)
            row_widget.deleteLater()
            old_msg.deleteLater()

        self._sync_bar(msg)
        QTimer.singleShot(50, self._scroll_to_bottom)

    @pyqtSlot(int, str, float)
    def _on_update_translation(self, msg_id, translated, translate_ms):
        # Log first: the widget may already be gone (50-message cap), but the
        # archive keeps every message of the session.
        self._session_log.set_translation(msg_id, translated)
        msg = self._messages.get(msg_id)
        if msg:
            msg.set_translation(translated, translate_ms)
            self._sync_bar(msg)
            QTimer.singleShot(50, self._scroll_to_bottom)

    def _on_update_streaming(self, msg_id, partial_text):
        msg = self._messages.get(msg_id)
        if msg:
            msg.update_streaming(partial_text)
            self._sync_bar(msg)

    @pyqtSlot()
    def _on_clear(self):
        for msg in self._messages.values():
            row_widget = getattr(msg, "_row_widget", msg)
            self._msg_layout.removeWidget(row_widget)
            row_widget.deleteLater()
            msg.deleteLater()
        self._messages.clear()
        self._refresh_bar()

    def _scroll_to_bottom(self):
        if not self._handle.auto_scroll:
            return
        sb = self._scroll.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _apply_bar_typography(self, s: dict):
        """Bar fonts scale with width instead of a fixed 38 pt floor."""
        width = max(self.width(), 480)
        trans_pt = ui_theme.bar_translation_pt(
            int(width * ui_theme.MAX_BAR_WIDTH_RATIO) - 2 * ui_theme.PAD_H,
            base_size=ui_theme.TRANS_PT_DEFAULT,
        )
        self._bar_trans_label.setFont(
            QFont(s["translation_font_family"], trans_pt, QFont.Weight.DemiBold)
        )
        self._bar_orig_label.setFont(
            QFont(s["original_font_family"], ui_theme.bar_original_pt())
        )

    def _setup_idle_fade(self):
        """Dim the overlay when no new subtitle arrives, restore on activity."""
        self._base_opacity = 0.92
        self._idle_seconds = 20
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.timeout.connect(self._dim_when_idle)
        self._kick_idle()

    def _kick_idle(self):
        """Called on every new subtitle: restore opacity and restart the timer."""
        if not hasattr(self, "_idle_timer"):
            return
        self.setWindowOpacity(getattr(self, "_base_opacity", 0.92))
        self._idle_timer.start(int(getattr(self, "_idle_seconds", 20) * 1000))

    def _dim_when_idle(self):
        base = getattr(self, "_base_opacity", 0.92)
        self.setWindowOpacity(min(base, 0.22))

    def enterEvent(self, event):
        self._kick_idle()
        super().enterEvent(event)

    def _measure_height(self, text: str, font, width: int) -> int:
        """真实像素高度（boundingRect 返回像素，不是行数）。"""
        from PyQt6.QtCore import QRect
        from PyQt6.QtCore import Qt as _Qt
        from PyQt6.QtGui import QFontMetrics

        fm = QFontMetrics(font)
        flags = int(_Qt.TextFlag.TextWordWrap.value)
        rect = fm.boundingRect(QRect(0, 0, max(80, width), 100000), flags, text or " ")
        return rect.height()

    def _bar_budget_height(self) -> int:
        bar_h = max(96, int(self.height() * ui_theme.BAR_HEIGHT_RATIO))
        return max(70, bar_h - 2 * ui_theme.PAD_V - ui_theme.GAP_LINES
                   - ui_theme.BAR_BOTTOM_SLACK)

    def _fit_bar_content(self, trans_text: str, orig_text: str):
        """逐级缩字号直到放得下；仍放不下就先牺牲原文、最后才截断译文。"""
        avail_w = self._bar_available_width()
        budget = self._bar_budget_height()
        fam_t = self._bar_trans_label.font().family()
        fam_o = self._bar_orig_label.font().family()

        # 1) 双语都放得下
        for pt in range(ui_theme.TRANS_PT_MAX, ui_theme.TRANS_PT_MIN - 1, -1):
            ft = QFont(fam_t, pt, QFont.Weight.DemiBold)
            o_pt = max(ui_theme.ORIG_PT_MIN, int(round(pt * 0.62)))
            fo = QFont(fam_o, o_pt)
            h_t = self._measure_height(trans_text, ft, avail_w)
            h_o = self._measure_height(orig_text, fo, avail_w) if orig_text else 0
            if h_t + h_o + ui_theme.GAP_LINES <= budget:
                self._bar_trans_label.setFont(ft)
                self._bar_orig_label.setFont(fo)
                return trans_text, orig_text

        # 2) 放弃原文行，保住译文
        for pt in range(ui_theme.TRANS_PT_MAX, ui_theme.TRANS_PT_MIN - 1, -1):
            ft = QFont(fam_t, pt, QFont.Weight.DemiBold)
            if self._measure_height(trans_text, ft, avail_w) + ui_theme.GAP_LINES <= budget:
                self._bar_trans_label.setFont(ft)
                self._bar_orig_label.setFont(QFont(fam_o, ui_theme.ORIG_PT_MIN))
                return trans_text, ""

        # 3) 最小字号 + 二分截断译文
        ft = QFont(fam_t, ui_theme.TRANS_PT_MIN, QFont.Weight.DemiBold)
        self._bar_trans_label.setFont(ft)
        self._bar_orig_label.setFont(QFont(fam_o, ui_theme.ORIG_PT_MIN))
        lo, hi = 0, len(trans_text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self._measure_height(trans_text[:mid].rstrip() + "…", ft, avail_w) <= budget:
                lo = mid
            else:
                hi = mid - 1
        return ((trans_text[:lo].rstrip() + "…") if lo else "…"), ""

    def _relayout_bar_width(self):
        """Bar geometry: capped width, deterministic height, centred, refit text."""
        if not hasattr(self, "_subtitle_bar"):
            return
        if getattr(self, "_relayout_busy", False):
            return
        self._relayout_busy = True
        try:
            max_w = max(320, int(self.width() * ui_theme.MAX_BAR_WIDTH_RATIO))
            # setFixedWidth, not setMaximumWidth: the layout used to give the bar
            # only ~490 px while _bar_available_width() assumed 722 px, so text
            # wrapped into more lines than the fitter predicted and got clipped.
            self._subtitle_bar.setFixedWidth(max_w)
            self._subtitle_bar.setFixedHeight(
                max(96, int(self.height() * ui_theme.BAR_HEIGHT_RATIO))
            )
            layout = self._container.layout()
            if layout is not None:
                layout.setAlignment(
                    self._subtitle_bar, Qt.AlignmentFlag.AlignHCenter
                )
            if getattr(self, "_view_mode", "") == "bar":
                self._refresh_bar()
        finally:
            self._relayout_busy = False

    def apply_style(self, style: dict):
        s = {**DEFAULT_STYLE, **style}
        # Migrate old single font_family to split fields
        if "font_family" in s and "original_font_family" not in style:
            s["original_font_family"] = s["font_family"]
            s["translation_font_family"] = s["font_family"]
        # Container background
        bg_rgba = _hex_to_rgba(s["bg_color"], s["bg_opacity"])
        self._container.setStyleSheet(
            f"background-color: {bg_rgba}; border-radius: {s['border_radius']}px;"
        )
        # Header background
        hdr_rgba = _hex_to_rgba(s["header_color"], s["header_opacity"])
        self._handle.setStyleSheet(f"background: {hdr_rgba}; border-radius: 4px;")
        # Window opacity (idle fade uses this as its baseline)
        self._base_opacity = s["window_opacity"] / 100.0
        self._kick_idle()
        # Update all existing messages
        ChatMessage._current_style = s
        for msg in self._messages.values():
            msg.apply_style(s)
        # Lecture bar typography: responsive to the window width (see ui_theme)
        self._apply_bar_typography(s)

    def export_messages(self, mode: str, parent=None):
        """Export captured messages to a .txt file.

        mode: "original" | "translation" | "both"
        """
        if not self._messages:
            QMessageBox.information(parent or self, "LiveTranslate", t("export_empty"))
            return

        from datetime import datetime
        suffix = {
            "original": "original",
            "translation": "translation",
            "both": "all",
            "srt": "subtitles",
            "vtt": "subtitles",
        }.get(mode, "all")
        ext = {"srt": "srt", "vtt": "vtt"}.get(mode, "txt")
        default_name = (
            f"livetrans_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{suffix}.{ext}"
        )
        path, _ = QFileDialog.getSaveFileName(
            parent or self,
            t("export_dialog_title"),
            default_name,
            f"*.{ext}" if ext != "txt" else t("export_filter"),
        )
        if not path:
            return

        entries = [
            (
                self._messages[mid]._timestamp,
                self._messages[mid]._original or "",
                self._messages[mid]._translated or "",
            )
            for mid in sorted(self._messages.keys())
        ]
        if mode in ("srt", "vtt"):
            cues = subtitle_export.build_cues(entries)
            body = (
                subtitle_export.to_srt(cues)
                if mode == "srt"
                else subtitle_export.to_vtt(cues)
            )
        else:
            body = subtitle_export.to_plain(entries, mode)

        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(body if body.endswith("\n") else body + "\n")
        except OSError as e:
            QMessageBox.critical(
                parent or self,
                "LiveTranslate",
                t("export_failed").format(error=str(e)),
            )

    # Thread-safe public API
    def add_message(self, msg_id, timestamp, original, source_lang, asr_ms, speaker="teacher"):
        self.add_message_signal.emit(
            msg_id, timestamp, original, source_lang, asr_ms, speaker
        )

    def update_translation(self, msg_id, translated, translate_ms):
        self.update_translation_signal.emit(msg_id, translated, translate_ms)

    def update_streaming(self, msg_id, partial_text):
        self.update_streaming_signal.emit(msg_id, partial_text)

    def update_monitor(self, rms, vad_conf, mic_rms=None):
        self.update_monitor_signal.emit(rms, vad_conf, mic_rms)

    def update_stats(self, asr_count, tl_count, prompt_tokens, completion_tokens, cost=0.0):
        self.update_stats_signal.emit(
            asr_count, tl_count, prompt_tokens, completion_tokens, cost
        )

    def update_asr_device(self, device: str):
        self.update_asr_device_signal.emit(device)

    def set_target_language(self, lang: str):
        self._handle.set_target_language(lang)

    def set_source_language(self, lang: str):
        self._handle.set_source_language(lang)

    def set_models(self, models: list, active_index: int = 0):
        self._handle.set_models(models, active_index)

    def clear(self):
        self.clear_signal.emit()
