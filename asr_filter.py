"""Whisper boilerplate-hallucination filter (pure, unit-tested).

Why: Whisper's models memorised subtitle credits and outro lines from training
data, so on silence, noise floor, music or leaked speaker audio they emit stock
phrases nobody said. Observed in this app on BOTH channels:

    teacher (ru):  Спасибо за просмотр · Продолжение следует... ·
                   Редактор субтитров А.Семкин Корректор А.Егорова ·
                   Не скупитесь на лайки, репосты и донаты … «Минцзин» и «Дяньдянь»
    me (zh):       感谢观看 · 谢谢观看 · 感谢收看 ·
                   感谢观看 欢迎订阅 转发 打赏支持明镜与点点栏目

Note the same hallucination exists in both languages — that is why the Russian-only
blocklist let the Chinese originals through and they reappeared translated.

Deliberately NOT blocked: «спасибо за внимание», «感谢大家的提问», 数据包转发 —
ordinary lecture phrases. Chinese patterns therefore require *pitch context*
(e.g. 点赞 together with 转发/订阅/打赏), never a bare word.
"""

from __future__ import annotations

import re

_PATTERNS: list[tuple[re.Pattern, str]] = [
    # ── Russian ────────────────────────────────────────────────────────────
    (re.compile(r"продолжение\s+следует"), "continuation stub (ru)"),
    (re.compile(r"редактор\s+субтитров"), "subtitle credits (ru)"),
    (re.compile(r"корректор\s+[а-яё]"), "subtitle credits (ru)"),
    (re.compile(r"спасибо\s+за\s+просмотр"), "outro phrase (ru)"),
    (re.compile(r"не\s+ск[уи]питесь"), "donation pitch (ru)"),
    (re.compile(r"ставьте\s+лайк|поставьте\s+лайк"), "like pitch (ru)"),
    (re.compile(r"подписывайтесь|подпишитесь"), "subscribe pitch (ru)"),
    (re.compile(r"поддерживайте\s+(канал|программ|рубл)"), "support pitch (ru)"),
    (re.compile(r"минцзин|дяньдянь"), "channel names (ru)"),
    (re.compile(r"до\s+встречи\s+в\s+следующем"), "outro phrase (ru)"),
    (re.compile(r"печатайте\s+субтитры|субтитры\s+(создавал|делал)"), "subtitle credits (ru)"),

    # ── Chinese (the mic channel's language) ──────────────────────────────
    (re.compile(r"感谢(观看|收看)"), "outro phrase (zh)"),
    (re.compile(r"谢谢(观看|收看)"), "outro phrase (zh)"),
    (re.compile(r"欢迎订阅|请订阅|订阅频道|关注频道|订阅我们"), "subscribe pitch (zh)"),
    (re.compile(r"点赞.{0,8}(转发|订阅|打赏)|(转发|订阅|关注).{0,8}点赞"), "engagement pitch (zh)"),
    (re.compile(r"打赏"), "donation pitch (zh)"),
    (re.compile(r"明镜|点点栏目|栏目支持"), "channel names (zh)"),
    (re.compile(r"字幕由.{0,12}提供|字幕制作|提供字幕|字幕翻译"), "subtitle credits (zh)"),
    (re.compile(r"不吝点赞|请大家点赞|一键三连"), "like pitch (zh)"),
]

# Only short texts are eligible: a 200-character lecture sentence must never be
# dropped just because it happens to contain a blocked word.
MAX_BLOCKED_LEN = 160


def boilerplate_reason(text: str) -> str:
    """Return a reason string if `text` is a known Whisper boilerplate, else ""."""
    t = " ".join((text or "").split()).casefold()
    if not t:
        return ""
    if len(t) > MAX_BLOCKED_LEN:
        return ""
    for rx, reason in _PATTERNS:
        if rx.search(t):
            return reason
    return ""


def is_boilerplate(text: str) -> bool:
    return bool(boilerplate_reason(text))
