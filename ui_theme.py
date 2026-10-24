"""茶译路 UI 主题（design tokens + QSS）

设计参考（同类优秀作品）：
- sokuji（kizuna-ai-lab）字幕模式规范：底部居中、宽度上限、字号 16–48、背景透明度可调、
  双语双色、紧凑模式、闲置 1.5 s 淡出。这里采纳其"字号区间 + 宽度上限 + 双语色"三条。
- 通用字幕可读性：正文 30–34 px、原文 0.6 倍并降饱和度、行距宽松、圆角 16 px、
  1 px 高光描边（代替粗边框）——深色背景上比纯黑底块更"薄"。

本模块只提供常量与 QSS 生成，不改变任何逻辑；subtitle_overlay 导入后即可生效。
"""

# ── 颜色 ────────────────────────────────────────────────────────────────
BG_TOP = "rgba(23, 26, 36, 236)"      # 面板渐变起点（比原来亮一点，避免死黑）
BG_BOTTOM = "rgba(12, 14, 22, 214)"   # 渐变终点
HAIRLINE = "rgba(255, 255, 255, 26)"  # 1px 高光描边
SHADOW_HINT = "rgba(0, 0, 0, 90)"

TRANS_COLOR = "#ffffff"               # 译文：纯白，最高可读性
ORIG_COLOR = "rgba(198, 204, 221, 205)"   # 原文：冷灰 + 降低不透明度
ACCENT = "#7cc4ff"                    # 强调色（语言标识 / 流式提示）
TS_COLOR = "rgba(136, 136, 153, 190)"     # 时间戳

# ── 尺寸 ────────────────────────────────────────────────────────────────
RADIUS = 16
PAD_H = 26
PAD_V = 16
GAP_LINES = 6
MAX_BAR_WIDTH_RATIO = 0.86   # 字幕条最多占窗体宽度的 86%（sokuji: min(70vw,1200px)）

# ── 字号（pt）──────────────────────────────────────────────────────────
# 原实现硬编码 max(38, ...)，900 px 宽度下一句话就占三行；改为区间自适应。
TRANS_PT_MIN = 22
TRANS_PT_MAX = 34
TRANS_PT_DEFAULT = 30

ORIG_PT_MIN = 15
ORIG_PT_MAX = 21
ORIG_PT_DEFAULT = 19


def bar_translation_pt(available_width_px: int, base_size: int = TRANS_PT_DEFAULT) -> int:
    """按可用宽度给译文定字号：窄窗缩到 22，宽窗最多 34。"""
    if available_width_px <= 0:
        return max(TRANS_PT_MIN, min(TRANS_PT_MAX, base_size))
    # 经验值：每 pt 约对应 1.15 px 行高，宽度 >= 900 px 时才用满 34 pt
    scaled = int(base_size * (available_width_px / 900))
    return max(TRANS_PT_MIN, min(TRANS_PT_MAX, scaled))


def bar_original_pt(base_size: int = ORIG_PT_DEFAULT) -> int:
    return max(ORIG_PT_MIN, min(ORIG_PT_MAX, base_size))


# ── QSS ────────────────────────────────────────────────────────────────
BAR_QSS = (
    "background: qlineargradient(x1:0, y1:0, x2:0, y2:1,"
    f" stop:0 {BG_TOP}, stop:1 {BG_BOTTOM});"
    f"border-radius: {RADIUS}px;"
    f"border: 1px solid {HAIRLINE};"
)

CHIP_QSS = (
    f"color: {ACCENT};"
    "background: rgba(124, 196, 255, 26);"
    "border: 1px solid rgba(124, 196, 255, 60);"
    "border-radius: 8px;"
    "padding: 1px 8px;"
    "font-size: 11px;"
)

TRANS_LABEL_QSS = f"color: {TRANS_COLOR}; background: transparent;"
ORIG_LABEL_QSS = f"color: {ORIG_COLOR}; background: transparent;"
TS_LABEL_QSS = f"color: {TS_COLOR}; background: transparent;"

SCROLL_QSS = """
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { width: 6px; background: transparent; margin: 2px; }
QScrollBar::handle:vertical {
    background: rgba(255,255,255,60); border-radius: 3px; min-height: 24px;
}
QScrollBar::handle:vertical:hover { background: rgba(255,255,255,100); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
"""


# ── 聊天气泡字号（随窗口宽度自适应；原实现固定 +2pt 不随窗口变化）──
CHAT_TRANS_PT = 20
CHAT_META_PT = 13
CHAT_TRANS_PT_MIN = 14
CHAT_TRANS_PT_MAX = 34
CHAT_TRANS_PT_REF = 20          # 900px 参考宽度下的译文 pt
CHAT_META_RATIO = 0.62          # 原文/元信息 = 译文的 0.62（比译文小一圈）
CHAT_META_PT_MIN = 9
CHAT_META_PT_MAX = 19
BUBBLE_RADIUS = 14


def chat_pts(window_width_px: int):
    """Scale chat bubble fonts with window width: narrow -> 14pt, wide -> up to 34pt.

    Returns (translation_pt, meta_pt). Meta (original/header) tracks the
    translation at CHAT_META_RATIO, so the original is always a bit smaller
    than the translation but stays readable.
    """
    w = max(360.0, float(window_width_px))
    trans = int(round(CHAT_TRANS_PT_REF * (w / 900.0)))
    trans = max(CHAT_TRANS_PT_MIN, min(CHAT_TRANS_PT_MAX, trans))
    meta = int(round(trans * CHAT_META_RATIO))
    meta = max(CHAT_META_PT_MIN, min(CHAT_META_PT_MAX, meta))
    return trans, meta

# ── 字幕条行数上限：超出就截断加省略号，避免整条被裁掉 ──────────────────
BAR_MAX_TRANS_LINES = 2
BAR_MAX_ORIG_LINES = 1


# ══════════════════════════════════════════════════════════════════════════
# 顶部控制栏 / 按钮（原实现：8pt Consolas + 20px 高 + radius 3，像 2010 年的 UI）
# ══════════════════════════════════════════════════════════════════════════
UI_FONT = "Segoe UI"

HEADER_QSS = (
    "background: qlineargradient(x1:0, y1:0, x2:0, y2:1,"
    " stop:0 rgba(32, 36, 50, 240), stop:1 rgba(18, 21, 30, 224));"
    "border-radius: 14px;"
)

BUTTON_QSS = """
QPushButton {
    background: rgba(255, 255, 255, 16);
    border: 1px solid rgba(255, 255, 255, 34);
    border-radius: 8px;
    color: rgba(214, 222, 238, 235);
    font-size: 11px;
    padding: 0 9px;
}
QPushButton:hover {
    background: rgba(255, 255, 255, 30);
    border-color: rgba(255, 255, 255, 62);
    color: #ffffff;
}
QPushButton:pressed {
    background: rgba(255, 255, 255, 8);
}
QPushButton:disabled {
    color: rgba(160, 168, 184, 120);
    border-color: rgba(255, 255, 255, 16);
}
"""

ACCENT_BUTTON_QSS = """
QPushButton {
    background: rgba(124, 196, 255, 34);
    border: 1px solid rgba(124, 196, 255, 92);
    border-radius: 8px;
    color: #d6ecff;
    font-size: 11px;
    font-weight: 600;
    padding: 0 9px;
}
QPushButton:hover {
    background: rgba(124, 196, 255, 58);
    border-color: rgba(124, 196, 255, 140);
    color: #ffffff;
}
QPushButton:pressed {
    background: rgba(124, 196, 255, 22);
}
"""

# ── 字幕条像素预算 ────────────────────────────────────────────────────────
BAR_HEIGHT_RATIO = 0.62   # 字幕条最多占用窗口高度的比例
BAR_BOTTOM_SLACK = 4   # 给圆角/描边留一点余量


# ══════════════════════════════════════════════════════════════════════════
# 控制面板 / 对话框（深色卡片风，与原生的浅色控件混搭问题一次解决）
# ══════════════════════════════════════════════════════════════════════════
PANEL_QSS = """
QWidget { background: #14171f; color: #d7dce8; font-size: 12px; }
QTabWidget::pane {
    border: 1px solid rgba(255,255,255,26);
    border-radius: 12px;
    background: #181c26;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: #8d97ad;
    padding: 7px 14px;
    margin-right: 2px;
    border: 1px solid transparent;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
}
QTabBar::tab:selected {
    background: #222835;
    color: #eaf2ff;
    border-color: rgba(255,255,255,26);
    border-bottom-color: #222835;
}
QTabBar::tab:hover:!selected { color: #c6d2e6; }

QGroupBox {
    border: 1px solid rgba(255,255,255,22);
    border-radius: 10px;
    margin-top: 12px;
    padding: 10px 8px 8px 8px;
    background: #1a1f2a;
    font-weight: 600;
    color: #cfd8ea;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #7cc4ff;
}

QPushButton {
    background: rgba(255,255,255,16);
    border: 1px solid rgba(255,255,255,34);
    border-radius: 8px;
    padding: 5px 12px;
    color: #d7dce8;
}
QPushButton:hover { background: rgba(255,255,255,30); border-color: rgba(255,255,255,62); }
QPushButton:pressed { background: rgba(255,255,255,8); }
QPushButton:default {
    background: rgba(124,196,255,40);
    border-color: rgba(124,196,255,110);
    color: #eaf6ff;
    font-weight: 600;
}
QPushButton:disabled { color: #6b7488; border-color: rgba(255,255,255,16); }

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    background: #11141b;
    border: 1px solid rgba(255,255,255,30);
    border-radius: 7px;
    padding: 4px 8px;
    selection-background-color: #2f6fb3;
}
QComboBox:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    border-color: rgba(255,255,255,54);
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #7cc4ff;
}
QComboBox::drop-down { border: none; width: 18px; }
QComboBox QAbstractItemView {
    background: #171b24;
    border: 1px solid rgba(255,255,255,30);
    selection-background-color: #2a3446;
    outline: none;
}

QCheckBox, QRadioButton { spacing: 7px; color: #c6d0e2; }
QCheckBox::indicator, QRadioButton::indicator { width: 15px; height: 15px; }
QCheckBox::indicator:unchecked, QRadioButton::indicator:unchecked {
    border: 1px solid rgba(255,255,255,60);
    background: #11141b;
    border-radius: 4px;
}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: #7cc4ff;
    border: 1px solid #7cc4ff;
    border-radius: 4px;
}
QRadioButton::indicator { border-radius: 8px; }

QLabel { background: transparent; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { width: 8px; background: transparent; margin: 2px; }
QScrollBar::handle:vertical {
    background: rgba(255,255,255,52); border-radius: 4px; min-height: 26px;
}
QScrollBar::handle:vertical:hover { background: rgba(255,255,255,90); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }

QListWidget, QTableWidget, QPlainTextEdit, QTextEdit {
    background: #11141b;
    border: 1px solid rgba(255,255,255,24);
    border-radius: 8px;
    selection-background-color: #2a3446;
}
QProgressBar {
    background: #11141b;
    border: 1px solid rgba(255,255,255,22);
    border-radius: 6px;
    text-align: center;
    color: #aab4c6;
    font-size: 10px;
}
QProgressBar::chunk { background: #7cc4ff; border-radius: 5px; }
QToolTip {
    background: #1b2130;
    color: #e7eefb;
    border: 1px solid rgba(255,255,255,40);
    padding: 4px 6px;
}
"""
