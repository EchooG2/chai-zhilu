"""全局热键：隐藏/显示字幕悬浮窗（Windows RegisterHotKey，无第三方依赖）。

实现说明：
- 一个独立的 daemon 线程内调用 RegisterHotKey(hwnd=None) 并跑 GetMessage 循环，
  WM_HOTKEY 直接投递到该线程的消息队列（这是最可靠的方式——Qt 的
  nativeEventFilter 不转发无窗口的线程消息，也不保证转发隐藏窗口的消息）。
- 命中热键时从辅助线程发射 activated 信号；GlobalHotkey 是主线程创建的
  QObject，Qt 自动以 QueuedConnection 把槽函数切回主线程执行（UI 安全）。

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
import threading
import time
from ctypes import wintypes

from PyQt6.QtCore import QObject, pyqtSignal

log = logging.getLogger("LiveTranslate.Hotkey")

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008

# VK 字母键码是大写 ASCII（A=0x41…Z=0x5A）；查表键名统一小写。
_VK = {chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)}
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


class GlobalHotkey(QObject):
    """注册一个系统级热键，按下时发射 activated 信号（槽在主线程执行）。"""

    activated = pyqtSignal()

    def __init__(self, combo="ctrl+alt+h", hotkey_id=0x1A2B, parent=None):
        super().__init__(parent)
        self._combo = combo or "ctrl+alt+h"
        self._parsed = parse_hotkey(self._combo)
        self._id = int(hotkey_id)
        self._registered = False
        self._thread = None
        self._stop = threading.Event()
        self._user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None

    @property
    def registered(self):
        return self._registered

    def register(self, app=None):
        """启动热键线程；成功返回 True。app 参数仅为兼容调用签名，可省略。"""
        if self._parsed is None:
            log.warning("Hotkey disabled: invalid combo (use e.g. 'ctrl+alt+h')")
            return False
        if self._user32 is None:
            log.warning("Hotkey disabled: not on Windows")
            return False

        mods, vk = self._parsed
        ready = threading.Event()
        result = {"ok": False}

        def run():
            # RegisterHotKey 必须与消息泵在同一线程；hwnd=None 时
            # WM_HOTKEY 投递到该线程消息队列。
            result["ok"] = bool(self._user32.RegisterHotKey(None, self._id, mods, vk))
            ready.set()
            if not result["ok"]:
                return
            msg = _MSG()
            # PeekMessage 轮询（PM_REMOVE=1）；比阻塞式 GetMessage 更不容易被
            # 进程内其他消息泵影响。
            while not self._stop.is_set():
                while self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    if msg.message == WM_HOTKEY and msg.wParam == self._id:
                        log.info("Global hotkey triggered -> toggle overlay visibility")
                        # 跨线程 emit：接收者（本对象）在主线程，槽自动排队到主线程执行。
                        self.activated.emit()
                time.sleep(0.03)
            self._user32.UnregisterHotKey(None, self._id)

        t = threading.Thread(target=run, name="GlobalHotkey", daemon=True)
        t.start()
        ready.wait(timeout=2.0)

        if not result["ok"]:
            log.warning(f"RegisterHotKey failed (occupied?): {format_hotkey(self._combo)}")
            return False

        self._thread = t
        self._registered = True
        log.info(f"Global hotkey registered: {format_hotkey(self._combo)}")
        return True

    def unregister(self):
        """注销热键并结束消息循环（幂等）。"""
        if not self._registered:
            return
        self._registered = False
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
        self._thread = None
