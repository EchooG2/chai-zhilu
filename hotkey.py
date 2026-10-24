"""全局热键：隐藏/显示字幕悬浮窗（Windows RegisterHotKey，无第三方依赖）。

用法（main.py，QApplication 就绪后、app.exec 之前）：
    from hotkey import GlobalHotkey, format_hotkey

    gh = GlobalHotkey(settings.get("hotkey_hide", "ctrl+alt+h"))
    if gh.register(app):
        gh.activated.connect(on_toggle_overlay)
        overlay.set_hotkey_label(format_hotkey(combo))

热键格式：小写 + 号分隔，如 "ctrl+alt+h"、"ctrl+shift+f5"。
支持修饰键：ctrl / alt / shift / win；主键：字母、数字、f1-f12、space、esc、enter、tab。
注册失败（被其他程序占用）只记日志，不影响程序运行。
"""

import ctypes
import logging
from ctypes import wintypes

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, pyqtSignal

log = logging.getLogger("LiveTranslate.Hotkey")

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008

_VK = {chr(c): c for c in range(ord("a"), ord("z") + 1)}
_VK.update({str(d): 0x30 + d for d in range(10)})
_VK.update({f"f{i}": 0x6F + i for i in range(1, 13)})
_VK["space"] = 0x20
_VK["esc"] = 0x1B
_VK["enter"] = 0x0D
_VK["tab"] = 0x09

_MOD = {"ctrl": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


def parse_hotkey(combo):
    """'ctrl+alt+h' -> (modifiers, vk)；非法返回 None。"""
    parts = [p.strip().lower() for p in (combo or "").split("+") if p.strip()]
    if not parts:
        return None
    key = parts[-1]
    vk = _VK.get(key)
    if vk is None:
        return None
    mods = 0
    for m in parts[:-1]:
        bit = _MOD.get(m)
        if bit is None:
            return None
        mods |= bit
    return mods, vk


def format_hotkey(combo):
    """'ctrl+alt+h' -> 'Ctrl+Alt+H'（用于 UI 提示）。"""
    parsed = parse_hotkey(combo)
    if parsed is None:
        return (combo or "").strip()
    mods, vk = parsed
    names = []
    if mods & MOD_CONTROL:
        names.append("Ctrl")
    if mods & MOD_ALT:
        names.append("Alt")
    if mods & MOD_SHIFT:
        names.append("Shift")
    if mods & MOD_WIN:
        names.append("Win")
    for k, v in _VK.items():
        if v == vk:
            names.append(k[0].upper() + k[1:] if len(k) > 1 else k.upper())
            break
    return "+".join(names)


class GlobalHotkey(QObject, QAbstractNativeEventFilter):
    """注册一个系统级热键，按下时发射 activated 信号。"""

    activated = pyqtSignal()

    def __init__(self, combo="ctrl+alt+h", hotkey_id=0x1A2B, parent=None):
        super().__init__(parent)
        self._combo = combo or "ctrl+alt+h"
        self._parsed = parse_hotkey(self._combo)
        self._id = int(hotkey_id)
        self._registered = False
        self._user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None

    @property
    def registered(self):
        return self._registered

    def register(self, app):
        """在 QApplication 主线程调用；成功返回 True。"""
        if self._parsed is None:
            log.warning("Hotkey disabled: invalid combo (use e.g. 'ctrl+alt+h')")
            return False
        if self._user32 is None:
            log.warning("Hotkey disabled: not on Windows")
            return False
        mods, vk = self._parsed
        if not bool(self._user32.RegisterHotKey(None, self._id, mods, vk)):
            log.warning(f"RegisterHotKey failed (occupied?): {format_hotkey(self._parsed)}")
            return False
        app.installNativeEventFilter(self)
        self._registered = True
        log.info(f"Global hotkey registered: {format_hotkey(self._combo)}")
        return True

    def unregister(self):
        if self._registered and self._user32 is not None:
            self._user32.UnregisterHotKey(None, self._id)
            self._registered = False

    def nativeEventFilter(self, event_type, message):
        if not self._registered:
            return False, 0
        try:
            if event_type not in ("windows_generic_MSG", b"windows_generic_MSG"):
                return False, 0
            msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
            if msg.message == WM_HOTKEY and msg.wParam == self._id:
                log.info("Global hotkey triggered -> toggle overlay visibility")
                self.activated.emit()
                return True, 0
        except Exception as e:  # 任何解析异常都不应拖垮事件循环
            log.debug(f"nativeEventFilter error: {e}")
        return False, 0
