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


# ── must be dropped: Russian boilerplate ───────────────────────────────────
blocked_ru = [
    "Спасибо за просмотр",
    "Спасибо за просмотр.",
    "спасибо за просмотр новостей. До свидания!",
    "Продолжение следует...",
    "Редактор субтитров А.Семкин Корректор А.Егорова",
    "Ставьте лайки, подписывайтесь, делитесь, поддерживайте каналы «Минцзин» и «Дяньдянь».",
    "Пожалуйста, не скупитесь на лайки, репосты и донаты в поддержку программ «Минцзин» и «Дяньдянь».",
    "Минцзин нуждается в вашей поддержке — подписывайтесь на Минцзин.",
    "На этом всё, спасибо за просмотр, до встречи в следующем видео.",
]
for txt in blocked_ru:
    check(f"drop ru: {txt[:44]}", af.is_boilerplate(txt), af.boilerplate_reason(txt))

# ── must be dropped: Chinese boilerplate (the mic channel's language) ──────
blocked_zh = [
    "感谢观看",
    "谢谢观看",
    "感谢收看",
    "感谢观看 欢迎订阅 转发 打赏支持明镜与点点栏目",
    "欢迎订阅我们的频道",
    "请大家点赞、转发、订阅",
    "打赏支持明镜与点点栏目",
    "字幕由某某字幕组提供",
    "一键三连",
]
for txt in blocked_zh:
    check(f"drop zh: {txt[:44]}", af.is_boilerplate(txt), af.boilerplate_reason(txt))

# ── must be kept: genuine lecture content ─────────────────────────────────
kept = [
    "Спасибо за внимание",
    "На этом все. Спасибо за внимание.",
    "Как уже видите, у нас в LAN A есть два компьютера.",
    "感谢大家的提问，我们继续下一部分",
    "数据包转发需要查路由表",
    "点赞功能的前端实现要考虑并发",
    "这个实验要求你们计算每个子网的 IP 地址",
    "",
]
for txt in kept:
    check(f"keep: {(txt or '<empty>')[:44]}", not af.is_boilerplate(txt),
          af.boilerplate_reason(txt))

# ── length guard ──────────────────────────────────────────────────────────
long_txt = (
    "Прежде чем мы закончим, я хочу сказать, что материалы лабораторной работы "
    "будут опубликованы в чате, спасибо за просмотр ваших отчётов и до встречи "
    "на следующей неделе, когда мы разберём маршрутизацию и маски подсетей."
)
check("long ru sentence with a blocked phrase survives", not af.is_boilerplate(long_txt),
      af.boilerplate_reason(long_txt))

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    sys.exit(1)
print("ALL PASSED")
