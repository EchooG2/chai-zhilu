"""独立文字翻译窗：粘贴文字 -> 译文，双向（俄<->中），可切换术语解释。

设计约束（重要）
----------------
本窗口与主界面**完全解耦**：main.py 只在设置里打开开关时才 import 本模块。
因此「关掉开关后界面原封不动」是字面成立的——窗口对象根本不会被创建。
翻译在后台线程执行，不占用 GUI 线程，也不触碰字幕流水线。

除了查词本身，本窗口还承担一件对课堂有实际价值的事：把查到的术语
一键写进 glossary.txt，让主翻译通道立刻用上新词。写文件走
``Translator.add_glossary_term``，它会原地刷新共享的术语字典。
"""

import json
import logging
import threading
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from i18n import t
from translator import _TranslationCache, script_language

log = logging.getLogger("LiveTranslate.TextPanel")

MAX_CHARS = 4000
WATCHDOG_MS = 25000
CLIP_MAX_CHARS = 600          # 复制即翻译的上限，超过视为误触（如整篇论文）
TERM_MAX_CHARS = 80           # 术语本只收单词或短语，过长的句子没有术语价值
TERM_MAX_CHARS_TARGET = 120   # 译文侧可以略长（俄语本来就长）

HISTORY_FILE = Path(__file__).parent / "text_panel_history.json"
MAX_HISTORY = 200

# 解释模式：先给译文，再给一句中文说明。说明固定用中文——这个窗口的读者
# 是中文母语的学生，无论译入还是译出，他需要的是中文解释。
EXPLAIN_PROMPT = (
    "You are a terminology assistant for a Chinese student studying software "
    "engineering in Russia. The user pastes a short {source_lang} fragment "
    "(a technical term, a phrase, or one sentence) taken from a lecture slide "
    "or a paper.\n"
    "Answer in exactly two lines:\n"
    "Line 1: the {target_lang} translation only - no quotes, no labels.\n"
    "Line 2: start with '\U0001F4A1 ' and explain in Chinese, in ONE short "
    "sentence, what the key technical term means in this context.\n"
    "No headings, no numbering, no extra commentary."
)

# (标签词条, 源语言, 目标语言)  None 表示按输入内容自动判断
DIRECTIONS = [
    ("text_dir_auto", None, None),
    ("text_dir_ru_zh", "ru", "zh"),
    ("text_dir_zh_ru", "zh", "ru"),
    ("text_dir_zh_en", "zh", "en"),
    ("text_dir_en_zh", "en", "zh"),
]


def _oneline(text, limit):
    """Collapse whitespace and clip, for one-line list entries."""
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _load_history():
    try:
        raw = HISTORY_FILE.read_text("utf-8")
        data = json.loads(raw)
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict) and d.get("in")]
    except FileNotFoundError:
        pass
    except Exception as e:
        log.warning(f"History unreadable, starting empty: {e}")
    return []


def _save_history(items):
    try:
        HISTORY_FILE.write_text(
            json.dumps(items[:MAX_HISTORY], ensure_ascii=False, indent=1), "utf-8"
        )
    except OSError as e:
        log.warning(f"History not saved: {e}")


class TextPanel(QWidget):
    """置顶的文字翻译小窗。隐藏时仍然存活，不启用时根本不会存在。"""

    _result_ready = pyqtSignal(int, str, str, float, bool)

    def __init__(self, base_translator, settings=None, on_persist=None):
        super().__init__()
        # base_translator 可以是对象，也可以是返回对象的函数——主程序切模型时
        # 会重建 Translator，用函数取才不会拿到过期实例。
        self._base = base_translator
        self._on_persist = on_persist
        self._seq = 0
        self._busy = False
        self._last_dir = (None, None)
        self._last_mode = "literal"
        self._last_input_text = ""
        self._settings = dict(settings or {})

        self._history = _load_history()
        self._history_open = False
        self._watch_clip = bool(self._settings.get("watch_clip", False))
        self._skip_clip = False
        self._last_clip = ""
        self._pending_clip = ""  # 窗口隐藏期间复制的内容，唤出时再翻

        self.setWindowTitle(t("window_text_panel"))
        # 标志必须在 resize/move 之前定下来：setWindowFlag 会重建窗口句柄，
        # 之后设置的位置和尺寸才不会被重置。
        self.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint, bool(self._settings.get("top", True))
        )
        self.setMinimumSize(380, 300)
        self.resize(
            int(self._settings.get("w", 470) or 470),
            int(self._settings.get("h", 360) or 360),
        )
        self._restore_position()

        self._build_ui()
        self._result_ready.connect(self._on_result)
        self._render_history()
        self._refresh_glossary_btn()

        # 拖动/缩放后延迟保存，避免每次像素变化都写一次 settings.json。
        self._persist_timer = QTimer(self)
        self._persist_timer.setSingleShot(True)
        self._persist_timer.timeout.connect(self._persist)

        if self._watch_clip:
            self._set_clipboard_watch(True)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self._dir_box = QComboBox()
        for key, _, _ in DIRECTIONS:
            self._dir_box.addItem(t(key))
        self._dir_box.setToolTip(t("text_dir_tip"))
        self._mode_box = QComboBox()
        self._mode_box.addItem(t("text_mode_literal"))
        self._mode_box.addItem(t("text_mode_explain"))
        self._mode_box.setToolTip(t("text_mode_tip"))
        self._top_check = QCheckBox(t("text_always_on_top"))
        self._top_check.setChecked(bool(self._settings.get("top", True)))
        self._top_check.toggled.connect(self._on_top_toggled)
        top.addWidget(self._dir_box, 3)
        top.addWidget(self._mode_box, 2)
        top.addWidget(self._top_check, 0)
        root.addLayout(top)

        self._input = QPlainTextEdit()
        self._input.setPlaceholderText(t("text_input_placeholder"))
        self._input.setTabChangesFocus(True)
        self._input.textChanged.connect(self._refresh_glossary_btn)
        root.addWidget(self._input, 3)

        self._output = QPlainTextEdit()
        self._output.setReadOnly(True)
        self._output.setPlaceholderText(t("text_output_placeholder"))
        root.addWidget(self._output, 4)

        row = QHBoxLayout()
        row.setSpacing(6)
        self._go_btn = QPushButton(t("text_btn_translate"))
        self._go_btn.setDefault(True)
        self._go_btn.clicked.connect(self._start_translate)
        self._paste_btn = QPushButton(t("text_btn_paste"))
        self._paste_btn.setToolTip(t("text_tip_paste"))
        self._paste_btn.clicked.connect(self._paste_and_translate)
        self._copy_btn = QPushButton(t("text_btn_copy"))
        self._copy_btn.clicked.connect(self._copy_result)
        self._copy_btn.setEnabled(False)
        self._clear_btn = QPushButton(t("text_btn_clear"))
        self._clear_btn.clicked.connect(self._clear_all)
        row.addWidget(self._go_btn, 2)
        row.addWidget(self._paste_btn, 1)
        row.addWidget(self._copy_btn, 1)
        row.addWidget(self._clear_btn, 1)
        root.addLayout(row)

        foot = QHBoxLayout()
        foot.setSpacing(6)
        self._status = QLabel(t("text_status_idle"))
        self._status.setStyleSheet("color:#888;")
        self._status.setWordWrap(False)
        # 报错信息可能很长，允许被压缩，否则会把整个窗口撑宽
        self._status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._hist_btn = QPushButton(t("text_btn_history"))
        self._hist_btn.setToolTip(t("text_tip_history"))
        self._hist_btn.setMaximumWidth(76)
        self._hist_btn.clicked.connect(self._toggle_history)
        self._glo_btn = QPushButton(t("text_btn_glossary"))
        self._glo_btn.setToolTip(t("text_tip_glossary"))
        self._glo_btn.setMaximumWidth(76)
        self._glo_btn.clicked.connect(self._add_to_glossary)
        foot.addWidget(self._status, 1)
        foot.addWidget(self._hist_btn, 0)
        foot.addWidget(self._glo_btn, 0)
        root.addLayout(foot)

        # --- 历史 / 剪贴板设置（默认折叠，不占地方） ---
        self._hist_wrap = QWidget()
        hl = QVBoxLayout(self._hist_wrap)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(4)
        hrow = QHBoxLayout()
        hrow.setSpacing(6)
        self._watch_cb = QCheckBox(t("text_clip_watch"))
        self._watch_cb.setToolTip(t("text_tip_clip_watch"))
        self._watch_cb.setChecked(self._watch_clip)
        self._watch_cb.toggled.connect(self._set_clipboard_watch)
        self._hist_clear_btn = QPushButton(t("text_history_clear"))
        self._hist_clear_btn.setMaximumWidth(90)
        self._hist_clear_btn.clicked.connect(self._clear_history)
        self._open_glo_btn = QPushButton(t("text_open_glossary"))
        self._open_glo_btn.setToolTip(t("text_tip_open_glossary"))
        self._open_glo_btn.setMaximumWidth(96)
        self._open_glo_btn.clicked.connect(self._open_glossary_file)
        hrow.addWidget(self._watch_cb, 1)
        hrow.addWidget(self._open_glo_btn, 0)
        hrow.addWidget(self._hist_clear_btn, 0)
        hl.addLayout(hrow)
        self._hist_list = QListWidget()
        self._hist_list.setMaximumHeight(130)
        self._hist_list.itemDoubleClicked.connect(self._recall_history)
        hl.addWidget(self._hist_list)
        self._hist_wrap.setVisible(False)
        root.addWidget(self._hist_wrap, 0)

        QShortcut(QKeySequence("Ctrl+Return"), self, self._start_translate)
        QShortcut(QKeySequence("Ctrl+Enter"), self, self._start_translate)
        QShortcut(QKeySequence("Ctrl+Shift+V"), self, self._paste_and_translate)
        QShortcut(QKeySequence("Esc"), self, self.hide)

        self._input.setFocus()

    # ------------------------------------------------------------- geometry
    def _restore_position(self):
        x, y = self._settings.get("x"), self._settings.get("y")
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        if x is None or y is None or not self._is_visible_point(int(x), int(y)):
            x = area.right() - self.width() - 40
            y = area.top() + int(area.height() * 0.25)
        self.move(int(x), int(y))

    @staticmethod
    def _is_visible_point(x, y):
        """Reject saved positions that would land off-screen.

        Every attached screen is checked, not just the primary one: a window
        parked on a second monitor must stay there instead of jumping back.
        """
        for screen in QGuiApplication.screens():
            area = screen.availableGeometry()
            if (area.left() - 50) <= x <= (area.right() - 50) and (
                area.top() - 50
            ) <= y <= (area.bottom() - 50):
                return True
        return False

    def _persist(self):
        if not self._on_persist:
            return
        geo = self.geometry()
        self._settings.update(
            {
                "x": geo.x(),
                "y": geo.y(),
                "w": geo.width(),
                "h": geo.height(),
                "top": self._top_check.isChecked(),
                "watch_clip": bool(self._watch_clip),
            }
        )
        try:
            self._on_persist(dict(self._settings))
        except Exception as e:
            log.warning(f"Text panel geometry not saved: {e}")

    def closeEvent(self, event):
        """X 只是收起，功能还在；真正的关闭由设置里的开关负责。"""
        event.ignore()
        self._persist()
        self.hide()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._persist_timer.start(600)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._persist_timer.start(600)

    def showEvent(self, event):
        super().showEvent(event)
        # 以当前剪贴板为基线：重新打开窗口不该把上次复制的东西再翻一遍
        try:
            self._last_clip = QGuiApplication.clipboard().text().strip()
        except Exception:
            self._last_clip = ""

    def shutdown(self):
        """Called by the main program right before the window is destroyed."""
        self._set_clipboard_watch(False)

    # ---------------------------------------------------------------- input
    def _on_top_toggled(self, on):
        pos = self.pos()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(on))
        self.move(pos)
        self.show()
        self._persist_timer.start(200)

    def _clear_all(self):
        self._seq += 1  # 让在途请求作废
        self._busy = False
        self._go_btn.setEnabled(True)
        self._input.clear()
        self._output.clear()
        self._copy_btn.setEnabled(False)
        self._refresh_glossary_btn()
        self._status.setText(t("text_status_idle"))

    def _copy_result(self):
        txt = self._output.toPlainText().strip()
        if not txt:
            return
        # 复制自己的译文会触发剪贴板监听，必须是防住的，否则会自翻译成环
        self._skip_clip = True
        QTimer.singleShot(400, self._reset_skip_clip)
        QGuiApplication.clipboard().setText(txt)
        self._status.setText(t("text_copied"))

    def _reset_skip_clip(self):
        self._skip_clip = False

    # ---------------------------------------------------------- clipboard
    def _set_clipboard_watch(self, on):
        on = bool(on)
        self._watch_clip = on
        cb = QGuiApplication.clipboard()
        try:
            cb.dataChanged.disconnect(self._on_clipboard_changed)
        except (TypeError, RuntimeError):
            pass
        if on:
            cb.dataChanged.connect(self._on_clipboard_changed)
            if self.isVisible():
                self._last_clip = cb.text().strip()
            self._status.setText(t("text_clip_watch_on"))
        self._persist_timer.start(200)

    def _on_clipboard_changed(self):
        if not self._watch_clip or self._skip_clip:
            return
        try:
            txt = QGuiApplication.clipboard().text().strip()
        except Exception:
            return
        if not txt or txt == self._last_clip:
            return
        self._last_clip = txt
        if len(txt) > CLIP_MAX_CHARS:
            return  # 大段文本不自动处理，避免误触把整篇论文发出去
        if not self.isVisible():
            # 窗口收着的时候不要偷偷烧接口额度：先记下来，等唤出时再翻。
            self._pending_clip = txt
            return
        self._input.setPlainText(txt)
        self._start_translate()

    def _paste_and_translate(self):
        try:
            txt = QGuiApplication.clipboard().text().strip()
        except Exception:
            txt = ""
        if not txt:
            self._status.setText(t("text_need_input"))
            self._input.setFocus()
            return
        self._last_clip = txt
        self._input.setPlainText(txt)
        self._start_translate()

    # ------------------------------------------------------------- history
    def _toggle_history(self):
        self._history_open = not self._history_open
        self._hist_wrap.setVisible(self._history_open)
        if self._history_open:
            self._render_history()

    def _render_history(self):
        self._hist_list.clear()
        if not self._history:
            item = QListWidgetItem(t("text_history_empty"))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self._hist_list.addItem(item)
        else:
            for rec in self._history:
                stamp = ""
                ts = rec.get("ts")
                if ts:
                    try:
                        stamp = time.strftime("%m-%d %H:%M ", time.localtime(ts))
                    except (OSError, ValueError):
                        stamp = ""
                label = (
                    f"{stamp}{_oneline(rec.get('in', ''), 34)}"
                    f"  →  {_oneline(rec.get('out', ''), 34)}"
                )
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, rec)
                item.setToolTip(rec.get("out", ""))
                self._hist_list.addItem(item)
        self._hist_btn.setText(f"{t('text_btn_history')} {len(self._history)}")

    def _clear_history(self):
        self._history = []
        _save_history(self._history)
        self._render_history()
        self._status.setText(t("text_history_cleared"))

    def _recall_history(self, item):
        rec = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(rec, dict):
            return
        self._input.setPlainText(rec.get("in", ""))
        self._output.setPlainText(rec.get("out", ""))
        self._last_dir = (rec.get("s"), rec.get("t"))
        self._last_mode = rec.get("mode", "literal")
        self._copy_btn.setEnabled(bool(rec.get("out")))
        self._refresh_glossary_btn()
        self._status.setText(t("text_history_recalled"))

    def _push_history(self, text, out, src, tgt, mode):
        rec = {
            "in": text,
            "out": out,
            "s": src,
            "t": tgt,
            "mode": mode,
            "ts": int(time.time()),
        }
        # 同一对内容不重复记录，只把它提到最前
        self._history = [
            r
            for r in self._history
            if not (r.get("in") == text and r.get("out") == out)
        ]
        self._history.insert(0, rec)
        del self._history[MAX_HISTORY:]
        _save_history(self._history)
        if self._history_open:
            self._render_history()
        else:
            self._hist_btn.setText(f"{t('text_btn_history')} {len(self._history)}")

    # ------------------------------------------------------------ glossary
    def _refresh_glossary_btn(self):
        if not hasattr(self, "_glo_btn"):
            return  # 构建期 textChanged 可能早于按钮创建
        text = self._input.toPlainText().strip()
        has_out = bool(self._output.toPlainText().strip())
        ok = bool(text) and has_out and len(text) <= TERM_MAX_CHARS
        self._glo_btn.setEnabled(ok)
        try:
            n = len(getattr(self._resolve_base(), "_glossary", {}) or {})
            self._glo_btn.setToolTip(
                f"{t('text_tip_glossary')} ({t('text_glossary_count').format(n=n)})"
            )
        except Exception:
            pass

    def _open_glossary_file(self):
        """在系统默认编辑器里打开 glossary.txt，方便手动改正收错的词。"""
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        from translator import GLOSSARY_FILE

        try:
            if not GLOSSARY_FILE.exists():
                GLOSSARY_FILE.write_text(
                    "# 术语表：每行 `原文 => 译文`，以 # 开头为注释。\n", "utf-8"
                )
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(GLOSSARY_FILE)))
            self._status.setText(t("text_opened_glossary"))
        except Exception as e:
            log.warning(f"Could not open glossary: {e}")
            self._status.setText(f"{t('text_glossary_failed')}: {e}")

    def _resolve_base(self):
        base = self._base() if callable(self._base) else self._base
        return base

    def _add_to_glossary(self):
        text = self._input.toPlainText().strip()
        out = self._output.toPlainText().strip()
        if not text or not out:
            self._status.setText(t("text_glossary_need_pair"))
            return
        if "\n" in text or len(text) > TERM_MAX_CHARS:
            self._status.setText(t("text_glossary_only_word"))
            return
        # 解释模式第二行是 💡 说明，不能收进术语本
        first = out.splitlines()[0].strip() if out.splitlines() else ""
        first = first.lstrip("⚠").strip()
        if not first or first.startswith("\U0001F4A1"):
            self._status.setText(t("text_glossary_need_pair"))
            return
        if len(first) > TERM_MAX_CHARS_TARGET:
            self._status.setText(t("text_glossary_only_word"))
            return
        src, tgt = self._last_dir
        if src == "ru":
            left, right = text, first
        else:
            # 统一存成「俄语 => 中文」，与 glossary.txt 原有习惯一致
            left, right = first, text
        try:
            base = self._resolve_base()
            added = base.add_glossary_term(left, right)
            count = len(getattr(base, "_glossary", {}) or {})
        except Exception as e:
            log.warning(f"Glossary write failed: {e}")
            self._status.setText(f"{t('text_glossary_failed')}: {e}")
            return
        if added:
            self._status.setText(t("text_glossary_added").format(n=count))
        else:
            self._status.setText(t("text_glossary_exists").format(n=count))

    # ----------------------------------------------------------- translate
    def _resolve_direction(self, text):
        """返回 (src, tgt)。手动选择优先，否则按文字脚本推断。

        默认识别规则：西里尔 -> 俄译中；汉字 -> 中译俄；其余 -> 英译中。
        """
        idx = self._dir_box.currentIndex()
        if 0 <= idx < len(DIRECTIONS):
            _, src, tgt = DIRECTIONS[idx]
            if src and tgt:
                return src, tgt
        guess = script_language(text)
        if guess == "ru":
            return "ru", "zh"
        if guess == "zh":
            return "zh", "ru"
        if guess in ("ja", "ko"):
            return guess, "zh"
        return "en", "zh"

    def _start_translate(self):
        if self._busy:
            return
        text = self._input.toPlainText().strip()
        if not text:
            self._status.setText(t("text_need_input"))
            self._input.setFocus()
            return
        if len(text) > MAX_CHARS:
            text = text[:MAX_CHARS]
            self._input.setPlainText(text)
            self._status.setText(t("text_truncated").format(n=MAX_CHARS))

        src, tgt = self._resolve_direction(text)
        mode = "explain" if self._mode_box.currentIndex() == 1 else "literal"

        self._seq += 1
        seq = self._seq
        self._last_dir = (src, tgt)
        self._last_mode = mode
        self._last_input_text = text
        self._busy = True
        self._go_btn.setEnabled(False)
        self._glo_btn.setEnabled(False)
        self._status.setText(t("text_status_working"))
        self._output.clear()
        self._copy_btn.setEnabled(False)

        threading.Thread(
            target=self._worker,
            args=(seq, text, src, tgt, mode),
            name="TextPanelTranslate",
            daemon=True,
        ).start()

        # 看门狗：极端情况下（网络卡死）把按钮放回来，不让窗口假死。
        QTimer.singleShot(WATCHDOG_MS, lambda s=seq: self._on_watchdog(s))

    def _on_watchdog(self, seq):
        if self._busy and seq == self._seq:
            self._busy = False
            self._go_btn.setEnabled(True)
            self._status.setText(t("text_status_timeout"))

    def _worker(self, seq, text, src, tgt, mode):
        started = time.perf_counter()
        error = ""
        result = ""
        cached = False
        try:
            base = self._resolve_base()
            # 课堂主通道可能刚往术语表里加过词，这里顺手续上，避免「加了不生效」
            try:
                base.maybe_reload_glossary()
            except Exception:
                pass
            tl = base.with_target_language(tgt)
            if mode == "explain":
                # 解释模式换提示词，缓存键里不含模式，必须绕开共享缓存，
                # 否则直译和解释会互相串结果。
                tl._system_prompt_template = EXPLAIN_PROMPT
                tl._cache = _TranslationCache(0)
            hits_before = tl._cache.hits
            result = tl.translate(text, src)
            cached = tl._cache.hits > hits_before
        except Exception as e:
            error = str(e) or e.__class__.__name__
            log.warning(f"Text panel translation failed: {error}")
        elapsed = time.perf_counter() - started
        self._result_ready.emit(seq, result or "", error, elapsed, cached)

    def _on_result(self, seq, text, error, elapsed, cached):
        if seq != self._seq:
            return  # 用户已经发起了更新的请求，这条结果作废
        self._busy = False
        self._go_btn.setEnabled(True)
        # 用发起请求时定下的方向，避免用户中途改了输入导致标签串味
        src, tgt = self._last_dir
        if not src:
            src, tgt = self._resolve_direction(self._input.toPlainText())
        head = t("lang_" + src) if self._has_key("lang_" + src) else src
        head += "→" + (t("lang_" + tgt) if self._has_key("lang_" + tgt) else tgt)
        if error:
            self._output.setPlainText(f"⚠ {error}")
            self._copy_btn.setEnabled(False)  # 错误信息复制出去没有意义
            self._refresh_glossary_btn()
            self._status.setText(f"{head} · {t('text_status_failed')}")
            return
        if not text.strip():
            self._output.setPlainText(t("text_empty_result"))
            self._copy_btn.setEnabled(False)
            self._refresh_glossary_btn()
            self._status.setText(f"{head} · {t('text_status_failed')}")
            return
        self._output.setPlainText(text)
        self._copy_btn.setEnabled(True)
        self._refresh_glossary_btn()
        tail = t("text_status_cached") if cached else f"{elapsed:.1f}s"
        self._status.setText(f"{head} · {tail}")
        self._push_history(self._last_input_text, text, src, tgt, self._last_mode)

    @staticmethod
    def _has_key(key):
        return t(key) != key

    # ------------------------------------------------------------- toggle
    def summon(self):
        """从托盘/热键唤出：已显示则收起，否则显示并聚焦输入框。"""
        if self.isVisible():
            self._persist()
            self.hide()
            return
        self.show()
        self.raise_()
        self.activateWindow()
        # 窗口收着时复制过内容的话，这会儿直接给出译文，省一次粘贴。
        # 只有当输入框是空的、或者还停在上一次翻完的原文上时才覆盖——
        # 用户自己敲进去的东西不能被剪贴板顶掉。
        pending = self._pending_clip
        self._pending_clip = ""
        current = self._input.toPlainText().strip()
        if pending and self._watch_clip and (
            not current or current == self._last_input_text
        ):
            self._input.setPlainText(pending)
            self._start_translate()
            return
        self._input.setFocus()
