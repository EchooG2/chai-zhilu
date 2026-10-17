"""Align ASR hotwords with the translation glossary.

hotwords.txt 只有俄语词（喂给 ASR 提升识别率），glossary.txt 需要「源词 => 译词」
（喂给 LLM 保持译名一致）。这个脚本把前者展开成后者的骨架，你只需补齐中文列。

用法：
    python scripts/align_glossary.py            # 打印建议条目
    python scripts/align_glossary.py --write     # 把缺失的条目追加进 glossary.txt（译词留空会被注释掉）

规则：
  - 已存在于 glossary.txt 的词不重复添加
  - 生成的行默认以 "# " 开头（未启用），避免空译词污染 prompt
  - 从 transcripts 里统计每个热词的出现次数，按频次排序 —— 先填高频词最划算
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOTWORDS = ROOT / "hotwords.txt"
GLOSSARY = ROOT / "glossary.txt"
TRANSCRIPTS = ROOT / "transcripts"


def read_terms(path: Path) -> list[str]:
    if not path.exists():
        return []
    out = []
    for raw in path.read_text("utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        out.append(line.casefold())
    return out


def glossary_sources(path: Path) -> set[str]:
    found = set()
    if not path.exists():
        return found
    for raw in path.read_text("utf-8", errors="replace").splitlines():
        line = raw.strip().lstrip("#").strip()
        for sep in ("=>", "\t", "="):
            if sep in line:
                src = line.split(sep, 1)[0].strip().casefold()
                if src:
                    found.add(src)
                break
    return found


def count_usage(terms: list[str]) -> Counter:
    """How often each hotword actually appears in recorded lectures."""
    text = []
    if TRANSCRIPTS.exists():
        for f in sorted(TRANSCRIPTS.glob("*_original.txt")):
            text.append(f.read_text("utf-8", errors="replace").casefold())
    blob = "\n".join(text)
    counter = Counter()
    for term in terms:
        # word-boundary-ish match that still works for Cyrillic
        n = len(re.findall(rf"(?<![а-яё]){re.escape(term)}(?![а-яё])", blob))
        counter[term] = n
    return counter


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="把建议条目追加进 glossary.txt")
    ap.add_argument("--min-hits", type=int, default=0, help="只输出出现次数 >= N 的词")
    a = ap.parse_args()

    terms = read_terms(HOTWORDS)
    if not terms:
        print(f"没有读到热词（{HOTWORDS}）")
        return 1
    have = glossary_sources(GLOSSARY)
    usage = count_usage(terms)

    missing = [t for t in terms if t not in have]
    missing.sort(key=lambda t: (-usage.get(t, 0), t))
    missing = [t for t in missing if usage.get(t, 0) >= a.min_hits]

    print(f"热词 {len(terms)} 个，术语表已有 {len(have)} 个，待补 {len(missing)} 个\n")
    print(f"{'出现次数':>8}  俄语热词 -> 待填中文")
    print("-" * 52)
    for t in missing[:40]:
        print(f"{usage.get(t, 0):>8}  {t} => ")

    if not a.write:
        print("\n（未写入。确认后加 --write，会把上面这些行以注释形式追加到 glossary.txt）")
        return 0

    block = ["", "# ── 由 scripts/align_glossary.py 生成，填好中文后去掉行首的 '# ' 即启用 ──"]
    for t in missing:
        block.append(f"# {t} => ")
    GLOSSARY.write_text(
        GLOSSARY.read_text("utf-8").rstrip("\n") + "\n" + "\n".join(block) + "\n",
        encoding="utf-8",
    )
    print(f"\n已追加 {len(missing)} 行到 {GLOSSARY.name}（全部注释状态，不影响运行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
