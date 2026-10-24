"""SRT / VTT export for 茶译路 sessions — pure functions, no Qt, unit-tested.

Why a separate module: the overlay owns Qt widgets, and export logic must be
verifiable without a display. Everything here is a pure function over a list of
(app time, original, translation) entries.

Timestamp semantics: the app records only the *start* of each utterance, so a
cue's end is derived from the next cue's start with sensible clamps — the same
approach subtitle tools use when a source has no end times.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

TS_RE = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?$")


@dataclass
class Cue:
    start: float
    end: float
    original: str = ""
    translation: str = ""

    @property
    def text(self) -> str:
        parts = [p.strip() for p in (self.original, self.translation) if p and p.strip()]
        return "\n".join(parts)


def parse_timestamp(ts: str) -> float | None:
    """'HH:MM:SS', 'MM:SS', 'HH:MM:SS,250', 'HH:MM:SS.250' -> seconds."""
    if not ts:
        return None
    m = TS_RE.match(ts.strip())
    if not m:
        return None
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2))
    seconds = int(m.group(3))
    frac = m.group(4)
    ms = int(frac.ljust(3, "0")) if frac else 0
    return hours * 3600 + minutes * 60 + seconds + ms / 1000.0


def format_time(seconds: float, sep: str = ",") -> str:
    if seconds is None or seconds < 0:
        seconds = 0.0
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{ms:03d}"


def build_cues(
    entries,
    min_duration: float = 1.2,
    max_duration: float = 8.0,
    tail_duration: float = 3.0,
) -> list[Cue]:
    """entries: iterable of (timestamp, original, translation).

    End times are derived from the next start. Missing/invalid timestamps fall
    back to a sequential walk so a broken clock never produces a corrupt file.
    """
    starts: list[float] = []
    last = -1.0  # so a legitimate 00:00:00 first cue is not bumped forward
    for ts, _orig, _trans in entries:
        val = parse_timestamp(ts)
        if val is None:
            val = last + min_duration
        if val <= last:
            val = last + 0.01
        starts.append(val)
        last = val

    cues: list[Cue] = []
    for i, (_ts, orig, trans) in enumerate(entries):
        start = starts[i]
        if i + 1 < len(starts):
            end = starts[i + 1]
        else:
            end = start + tail_duration
        span = end - start
        if span < min_duration:
            end = start + min_duration
        elif span > max_duration:
            end = start + max_duration
        cues.append(Cue(start=start, end=end, original=orig or "", translation=trans or ""))
    return cues


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def to_srt(cues: list[Cue], bilingual: bool = True) -> str:
    out: list[str] = []
    for i, cue in enumerate(cues, start=1):
        if bilingual:
            body_parts = [p for p in (_clean(cue.original), _clean(cue.translation)) if p]
        else:
            body_parts = [p for p in (_clean(cue.translation) or _clean(cue.original),) if p]
        if not body_parts:
            continue
        out.append(str(i))
        out.append(f"{format_time(cue.start, ',')} --> {format_time(cue.end, ',')}")
        out.append("\n".join(body_parts))
        out.append("")
    return "\r\n".join(out)


def to_vtt(cues: list[Cue], bilingual: bool = True) -> str:
    out: list[str] = ["WEBVTT", ""]
    for i, cue in enumerate(cues, start=1):
        if bilingual:
            body_parts = [p for p in (_clean(cue.original), _clean(cue.translation)) if p]
        else:
            body_parts = [p for p in (_clean(cue.translation) or _clean(cue.original),) if p]
        if not body_parts:
            continue
        out.append(str(i))
        out.append(f"{format_time(cue.start, '.')} --> {format_time(cue.end, '.')}")
        out.append("\n".join(body_parts))
        out.append("")
    return "\r\n".join(out)


def to_plain(entries, mode: str = "both") -> str:
    """Same shape as the historical .txt export (kept for compatibility)."""
    lines: list[str] = []
    for ts, orig, trans in entries:
        if mode == "original":
            lines.append(f"[{ts}] {orig}")
        elif mode == "translation":
            if trans:
                lines.append(f"[{ts}] {trans}")
        else:
            lines.append(f"[{ts}] {orig}")
            if trans:
                lines.append(f"        {trans}")
    return "\n".join(lines)
