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


# ── 聊天气泡字号（原实现用 translation_font_size+2 = 38pt，气泡大得离谱）──
CHAT_TRANS_PT = 20
CHAT_META_PT = 13
BUBBLE_RADIUS = 14

# ── 字幕条行数上限：超出就截断加省略号，避免整条被裁掉 ──────────────────
BAR_MAX_TRANS_LINES = 3
BAR_MAX_ORIG_LINES = 2
