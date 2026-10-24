"""Whisper boilerplate-hallucination filter (pure, unit-tested).

Why this exists: Whisper's Russian models memorised the credits/outro of its
training data, so on silence, music, or leaked speaker audio they emit stock
phrases that nobody said:

    Спасибо за просмотр
    Продолжение следует...
    Редактор субтитров А.Семкин Корректор А.Егорова
    Не скупитесь на лайки, репосты и донаты в поддержку «Минцзин» и «Дяньдянь»

The previous filter deliberately ignored them ("teachers really say thanks"), but
that assumption fails for video lectures, so we add a *high-precision* blocklist:
only patterns that essentially never occur in real speech.

Deliberately NOT blocked: «спасибо за внимание», «до свидания» — real speakers do
say these at the end of a class.
"""

from __future__ import annotations

import re

# Each entry: (compiled regex over casefolded text, short reason).
_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"продолжение\s+следует"), "continuation stub (silence)"),
    (re.compile(r"редактор\s+субтитров"), "subtitle-editor credits"),
    (re.compile(r"корректор\s+[а-яё]"), "subtitle-editor credits"),
    (re.compile(r"спасибо\s+за\s+просмотр"), "outro phrase (viewing)"),
    (re.compile(r"не\s+ск[уи]питесь"), "donation pitch"),
    (re.compile(r"ставьте\s+лайк|поставьте\s+лайк"), "like pitch"),
    (re.compile(r"подписывайтесь|подпишитесь"), "subscribe pitch"),
    (re.compile(r"делитесь"), "share pitch"),
    (re.compile(r"поддерживайте\s+(канал|программ|рубл)"), "support pitch"),
    (re.compile(r"минцзин|дяньдянь"), "channel names (hallucinated)"),
    (re.compile(r"до\s+встречи\s+в\s+следующем"), "outro phrase"),
    (re.compile(r"печатайте\s+субтитры"), "subtitle credits"),
    (re.compile(r"субтитры\s+(создавал|делал)"), "subtitle credits"),
]

# Texts longer than this are treated as real speech even if they contain a
# blocked phrase (“спасибо за просмотр” inside a genuine sentence is unlikely,
# but a 200-character lecture sentence must never be dropped by accident).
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
