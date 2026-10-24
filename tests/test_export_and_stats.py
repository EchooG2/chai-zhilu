r"""Tests for subtitle_export and session_stats (plain asserts, no pytest).

Run:  .venv\Scripts\python.exe tests\test_export_and_stats.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import subtitle_export as se  # noqa: E402
from session_stats import SessionStats  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  -> {extra}" if extra and not cond else ""))
    if not cond:
        FAILED.append(name)


# ── timestamps ─────────────────────────────────────────────────────────────
check("parse HH:MM:SS", se.parse_timestamp("09:37:53") == 9 * 3600 + 37 * 60 + 53)
check("parse MM:SS", se.parse_timestamp("01:05") == 65.0)
check("parse with ms comma", abs(se.parse_timestamp("00:00:01,250") - 1.25) < 1e-6)
check("parse with ms dot", abs(se.parse_timestamp("00:00:02.500") - 2.5) < 1e-6)
check("parse garbage -> None", se.parse_timestamp("не время") is None)
check("format srt", se.format_time(3723.25, ",") == "01:02:03,250")
check("format vtt", se.format_time(3723.25, ".") == "01:02:03.250")
check("format negative clamps", se.format_time(-5, ",") == "00:00:00,000")

# ── cues ───────────────────────────────────────────────────────────────────
entries = [
    ("09:00:00", "первая фраза", "第一句"),
    ("09:00:05", "вторая фраза", "第二句"),
    ("09:00:06", "третья фраза", ""),          # короткий интервал -> min_duration
]
cues = se.build_cues(entries, min_duration=1.2, max_duration=8.0, tail_duration=3.0)
check("cue count", len(cues) == 3, len(cues))
check("first cue starts at 09:00:00", abs(cues[0].start - 32400) < 1e-6)
check("first cue ends at next start", abs(cues[0].end - 32405) < 1e-6)
check("min duration enforced", abs(cues[2 - 1].end - cues[1].start) >= 1.2)
check("last cue uses tail", abs(cues[2].end - cues[2].start - 3.0) < 1e-6)

long_entries = [("00:00:00", "a", "а"), ("00:00:30", "b", "б")]
lc = se.build_cues(long_entries, max_duration=8.0)
check("max duration clamped", abs((lc[0].end - lc[0].start) - 8.0) < 1e-6)

bad = [("мусор", "x", "икс"), (None, "y", "игрек")]
bc = se.build_cues(bad)
check("invalid timestamps still produce ordered cues", bc[0].start <= bc[1].start)

# ── SRT / VTT ──────────────────────────────────────────────────────────────
# dedicated zero-based cues so the assertions do not depend on the 09:00:00 clock
_z = se.build_cues([("00:00:00", "a", "а"), ("00:00:02", "b", "б")])
_zsrt = se.to_srt(_z)
_zvtt = se.to_vtt(_z)

srt = se.to_srt(cues)
check("srt starts with cue 1", _zsrt.startswith("1\r\n00:00:00,000 --> "), _zsrt[:40])
check("srt has 3 numbered cues", all(f"\r\n{n}\r\n" in srt for n in (1, 2, 3)) or srt.count("-->") == 3)
check("srt is bilingual", "первая фраза" in srt and "第一句" in srt)
check("srt omits empty translation line", "третья фраза" in srt and srt.rstrip().endswith("третья фраза"))
check("srt uses CRLF", "\r\n" in srt)

vtt = se.to_vtt(cues)
check("vtt header", vtt.startswith("WEBVTT"))
check("vtt uses dot separator", "00:00:00.000" in _zvtt and "," not in _zvtt.split("-->")[0].split("\r\n")[-1])

mono = se.to_srt(cues, bilingual=False)
check("mono uses translation when present", "第一句" in mono and "первая фраза" not in mono)
check("mono falls back to original", "третья фраза" in mono)

plain = se.to_plain(entries, "both")
check("plain export keeps timestamps", plain.startswith("[09:00:00] первая фраза"))

# ── session stats ──────────────────────────────────────────────────────────
st = SessionStats(input_price_per_m=2.0, output_price_per_m=8.0)
st.add_tokens(1_000_000, 0)
check("cost input 1M @2", abs(st.cost - 2.0) < 1e-9, st.cost)
st2 = SessionStats(input_price_per_m=2.0, output_price_per_m=8.0)
st2.add_tokens(0, 500_000)
check("cost output 0.5M @8", abs(st2.cost - 4.0) < 1e-9, st2.cost)
check("unknown price -> dash", SessionStats().format_money() == "—")
check("small money has 4 decimals", SessionStats(input_price_per_m=2.0).format_money(0.000123) == "¥0.0001")
check("money has 2 decimals when big", SessionStats().format_money(1.234) == "¥1.23")

st3 = SessionStats()
st3.add_tokens(119, 8)
st3.add_translation()
st3.add_asr()
check("total tokens", st3.total_tokens == 127)
check("tokens formatted below 1k", st3.format_tokens() == "127")
st3.add_tokens(900, 0)
check("tokens formatted as k", st3.format_tokens() == "1k")
check("summary compact contains counts", "ASR 1" in st3.summary(compact=True) and "TL 1" in st3.summary(compact=True))
check("summary full has tokens pair", "1019+8" in st3.summary())

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    sys.exit(1)
print("ALL PASSED")
