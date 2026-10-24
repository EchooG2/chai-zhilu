r"""Tests for asr_filter (plain asserts).  Run: python tests\test_asr_filter.py"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import asr_filter as af  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  -> {extra}" if extra and not cond else ""))
    if not cond:
        FAILED.append(name)


# ── must be dropped ────────────────────────────────────────────────────────
blocked = [
    "Спасибо за просмотр",
    "Спасибо за просмотр.",
    "Спасибо за просмотр, до встречи!",
    "спасибо за просмотр новостей. До свидания!",
    "Продолжение следует...",
    "Продолжение следует",
    "Редактор субтитров А.Семкин Корректор А.Егорова",
    "и т.д. Редактор субтитров А.Семкин Корректор А.Егорова",
    "Ставьте лайки, подписывайтесь, делитесь, поддерживайте каналы «Минцзин» и «Дяньдянь».",
    "Пожалуйста, не скупитесь на лайки, репосты и донаты в поддержку программ «Минцзин» и «Дяньдянь».",
    "Минцзин нуждается в вашей поддержке — подписывайтесь на Минцзин.",
    "Печатайте субтитры, не забудьте подписаться.",
    "На этом всё, спасибо за просмотр, до встречи в следующем видео.",
]
for txt in blocked:
    check(f"drop: {txt[:48]}", af.is_boilerplate(txt), af.boilerplate_reason(txt))

# ── must be kept (real speech) ─────────────────────────────────────────────
kept = [
    "Спасибо за внимание",
    "Спасибо за внимание, до свидания.",
    "На этом все. Спасибо за внимание.",
    "Как уже видите, у нас в LAN A есть два компьютера.",
    "Сегодняшний эпизод называется «Введение в сети»",   # long/substantive
    "И ваша задача на этой лаборатории состоит в том, чтобы рассчитать IP-адреса для каждого компьютера в каждой сети, а затем проверить результат на практике.",
    "",
]
for txt in kept:
    check(f"keep: {(txt or '<empty>')[:48]}", not af.is_boilerplate(txt),
          af.boilerplate_reason(txt))

# ── length guard: a long genuine sentence containing a blocked word survives ─
long_txt = (
    "Прежде чем мы закончим, я хочу сказать, что материалы лабораторной работы "
    "будут опубликованы в чате, спасибо за просмотр ваших отчётов и до встречи "
    "на следующей неделе, когда мы разберём маршрутизацию и маски подсетей."
)
check("long sentence with a blocked phrase survives",
      not af.is_boilerplate(long_txt), af.boilerplate_reason(long_txt))

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    sys.exit(1)
print("ALL PASSED")
