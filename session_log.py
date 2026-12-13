"""Session log — one SRT file per program run, named by the launch time.

Why a separate module: the overlay owns Qt widgets, and this logic must be
verifiable without a display. Everything here is plain Python over a list of
(start, original, translation) rows; formatting is delegated to subtitle_export.

Design notes
------------
* One file per run: `sessions/YYYY-MM-DD_HH-MM-SS.srt`. The start time is
  captured at construction, so the name reflects when the user launched the app,
  not when the first subtitle happened to arrive.
* The file is rewritten in full on every flush (atomic: tmp + os.replace).
  Rewriting keeps cue end-times correct, because an end time can only be derived
  once the next cue's start is known. Rows are small; a 90-minute lecture is a
  few hundred entries, so a full rewrite costs microseconds.
* Nothing is lost to the overlay's 50-message display cap: this log keeps an
  unbounded list of its own.
* If nothing was translated, no file is created — an empty session should not
  leave junk behind.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import subtitle_export

DIR_NAME = "sessions"


class SessionLog:
    """Накопитель одной сессии: пишет SRT на каждое обновление (с задержкой)."""

    def __init__(self, base_dir: str | Path, enabled: bool = True):
        self.enabled = bool(enabled)
        self._dir = Path(base_dir) / DIR_NAME
        self._started = datetime.now()
        self._rows: list[list[str]] = []   # [timestamp, original, translation]
        self._index: dict[int, int] = {}   # msg_id -> row index
        self._path: Path | None = None
        self._dirty = False
        self._writes = 0

    # ---------------------------------------------------------------- состояние
    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def count(self) -> int:
        return len(self._rows)

    # ---------------------------------------------------------------- данные
    def add(self, msg_id: int, timestamp: str, original: str) -> None:
        """Новая реплика: перевод придёт позже отдельным вызовом."""
        if not self.enabled or msg_id in self._index:
            return
        self._index[msg_id] = len(self._rows)
        self._rows.append([timestamp or "", original or "", ""])
        self._dirty = True

    def set_translation(self, msg_id: int, translated: str) -> None:
        if not self.enabled:
            return
        idx = self._index.get(msg_id)
        if idx is None:
            return
        self._rows[idx][2] = translated or ""
        self._dirty = True

    # ---------------------------------------------------------------- запись
    def target_path(self) -> Path:
        """Путь файла сессии; при совпадении имени добавляется суффикс."""
        if self._path is not None:
            return self._path
        stamp = self._started.strftime("%Y-%m-%d_%H-%M-%S")
        self._dir.mkdir(parents=True, exist_ok=True)
        path = self._dir / f"{stamp}.srt"
        n = 2
        while path.exists():
            path = self._dir / f"{stamp}_{n}.srt"
            n += 1
        self._path = path
        return path

    def flush(self) -> bool:
        """Полная перезапись файла. True, если файл действительно обновлён."""
        if not self.enabled or not self._dirty or not self._rows:
            return False
        entries = [tuple(row) for row in self._rows]
        cues = subtitle_export.build_cues(entries)
        body = subtitle_export.to_srt(cues, bilingual=True)
        path = self.target_path()
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text(body if body.endswith("\n") else body + "\n",
                           encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            # Диск занят/недоступен — не роняем приложение из-за лога.
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return False
        self._dirty = False
        self._writes += 1
        return True

    def close(self) -> None:
        self.flush()
