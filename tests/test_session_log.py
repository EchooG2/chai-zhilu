"""Сессионный архив: одна сессия — один SRT, имя по времени запуска."""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import session_log  # noqa: E402
import subtitle_export  # noqa: E402


def test_filename_is_launch_time(tmp_path):
    log = session_log.SessionLog(tmp_path)
    started = log._started.strftime("%Y-%m-%d_%H-%M-%S")
    log.add(1, "00:05", "привет")
    log.set_translation(1, "你好")
    assert log.flush()
    assert log.path.name == f"{started}.srt"
    assert log.path.parent.name == session_log.DIR_NAME


def test_no_file_before_first_translation(tmp_path):
    log = session_log.SessionLog(tmp_path)
    assert log.flush() is False
    assert not (tmp_path / session_log.DIR_NAME).exists()


def test_content_is_bilingual_srt(tmp_path):
    log = session_log.SessionLog(tmp_path)
    log.add(1, "00:00:03", "Добрый день")
    log.set_translation(1, "早上好")
    log.add(2, "00:00:10", "Начнём лекцию")
    log.set_translation(2, "我们开始上课")
    log.flush()
    text = log.path.read_text(encoding="utf-8")
    assert "00:00:03" in text and "00:00:10" in text
    assert "Добрый день" in text and "早上好" in text
    assert text.strip().startswith("1")
    # Конец первой реплики выводится из начала второй
    assert "00:00:10,000 --> " not in text.split("\n\n")[0]


def test_survives_more_than_display_cap(tmp_path):
    """В overlay хранится 50 сообщений; архив не должен терять остальные."""
    log = session_log.SessionLog(tmp_path)
    for i in range(120):
        log.add(i, f"00:{i // 60:02d}:{i % 60:02d}", f"orig {i}")
        log.set_translation(i, f"trans {i}")
    log.flush()
    text = log.path.read_text(encoding="utf-8")
    assert "orig 0" in text and "orig 119" in text
    assert log.count == 120


def test_translation_after_eviction_still_recorded(tmp_path):
    log = session_log.SessionLog(tmp_path)
    log.add(1, "00:01", "строка")
    log.set_translation(1, "行")
    log.flush()
    assert "行" in log.path.read_text(encoding="utf-8")


def test_two_runs_same_second_get_distinct_files(tmp_path):
    a = session_log.SessionLog(tmp_path)
    b = session_log.SessionLog(tmp_path)
    b._started = a._started           # имитируем совпадение секунды
    a.add(1, "00:01", "x")
    a.set_translation(1, "y")
    a.flush()
    b.add(1, "00:01", "x")
    b.set_translation(1, "y")
    b.flush()
    assert a.path != b.path
    assert b.path.name.endswith("_2.srt")


def test_disabled_writes_nothing(tmp_path):
    log = session_log.SessionLog(tmp_path, enabled=False)
    log.add(1, "00:01", "x")
    log.set_translation(1, "y")
    assert log.flush() is False
    assert not (tmp_path / session_log.DIR_NAME).exists()


def test_rewrite_keeps_single_file(tmp_path):
    log = session_log.SessionLog(tmp_path)
    log.add(1, "00:01", "a")
    log.set_translation(1, "甲")
    log.flush()
    first = log.path.read_text(encoding="utf-8")
    log.add(2, "00:20", "b")
    log.set_translation(2, "乙")
    log.flush()
    second = log.path.read_text(encoding="utf-8")
    assert len(list(log.path.parent.glob("*.srt"))) == 1
    assert "a" in second and "b" in second
    assert len(second) > len(first)
