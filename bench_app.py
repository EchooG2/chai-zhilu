"""End-to-end benchmark for 茶译路 — the numbers a defence actually needs.

Unlike benchmark.py (which measures raw provider TTFT per model), this runs the
**app's real path**: user_settings.json -> Translator -> translate_iter, so the
figures include prompt building, glossary, cache and streaming.

Usage (from the project root, with the app venv):

    .venv\\Scripts\\python.exe bench_app.py                  # 12 real sentences
    .venv\\Scripts\\python.exe bench_app.py --limit 30       # more samples
    .venv\\Scripts\\python.exe bench_app.py --json report.json
    .venv\\Scripts\\python.exe bench_app.py --repeat-cache   # prove cache speedup

Exit code 0 = benchmark ran; 1 = no API key / all calls failed.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from translator import Translator  # noqa: E402

TS = re.compile(r"^\[\d{2}:\d{2}:\d{2}\]\s*")


def load_settings() -> tuple[dict, dict]:
    settings = json.loads((ROOT / "user_settings.json").read_text("utf-8"))
    config = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))
    return settings, config


def build_translator(settings: dict, config: dict) -> tuple[Translator, dict]:
    model = settings["models"][settings.get("active_model", 0)]
    tr = Translator(
        api_base=model["api_base"],
        api_key=model.get("api_key") or os.environ.get("LIVETRANSLATE_API_KEY", ""),
        model=model["model"],
        target_language=settings.get("target_language", "zh"),
        max_tokens=config["translation"]["max_tokens"],
        temperature=config["translation"]["temperature"],
        streaming=model.get("streaming", True),
        system_prompt=settings.get("system_prompt"),
        proxy=model.get("proxy", "none"),
        no_system_role=model.get("no_system_role", False),
        no_think=model.get("no_think", True),
        thinking_style=model.get("thinking_style"),
        json_response=model.get("json_response", False),
        timeout=settings.get("timeout", 10),
        overrides=model.get("overrides"),
        extra_body=model.get("extra_body"),
    )
    return tr, model


def sample_sentences(limit: int, seed: int = 42) -> list[str]:
    """Pull real Russian lines out of the recorded lecture transcripts."""
    pool: list[str] = []
    for f in sorted((ROOT / "transcripts").glob("*_original.txt")):
        for raw in f.read_text("utf-8", errors="replace").splitlines():
            if not raw.strip() or raw.startswith("#"):
                continue
            s = TS.sub("", raw.strip())
            s = re.sub(r"\s+", " ", s).strip()
            if len(s) >= 8 and re.search(r"[\u0400-\u04FF]", s):
                pool.append(s)
    if not pool:
        return ["Здравствуйте, сегодня мы будем изучать математический анализ."]
    rng = random.Random(seed)
    rng.shuffle(pool)
    out, seen = [], set()
    for s in pool:
        k = s.casefold()
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def pct(values: list[float], p: float) -> float:
    """Nearest-rank percentile; p in 0..100."""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, int(round(p / 100 * (len(ordered) - 1)))))
    return ordered[idx]


def run(limit: int, repeat_cache: bool, out_json: str | None) -> int:
    settings, config = load_settings()
    tr, model = build_translator(settings, config)

    if not str(model.get("api_key") or "").strip() and not os.environ.get(
        "LIVETRANSLATE_API_KEY"
    ):
        print("FAIL: 没有配置 API 密钥，基准无法运行（先在界面里填 key）")
        return 1

    sentences = sample_sentences(limit)
    print(f"模型     : {model['name']} / {model['model']}")
    print(f"目标语言 : {settings.get('target_language')}   超时: {settings.get('timeout')}s")
    print(f"样本     : {len(sentences)} 句俄语（来自 transcripts，seed=42）")
    print()

    ttfts: list[float] = []
    totals: list[float] = []
    errors: list[str] = []
    results: list[dict] = []

    for i, src in enumerate(sentences, 1):
        t0 = time.perf_counter()
        ttft = None
        final = None
        try:
            for partial in tr.translate_iter(src, "ru"):
                if ttft is None:
                    ttft = (time.perf_counter() - t0) * 1000
                final = partial
            total = (time.perf_counter() - t0) * 1000
            ttfts.append(ttft or total)
            totals.append(total)
            results.append(
                {"source": src, "translation": final, "ttft_ms": round(ttft or total, 1),
                 "total_ms": round(total, 1)}
            )
            print(f"  [{i:2}/{len(sentences)}] TTFT {ttft or total:6.0f}ms  total {total:6.0f}ms  {str(final)[:40]}")
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e).splitlines()[0][:110]}"
            errors.append(msg)
            print(f"  [{i:2}/{len(sentences)}] FAIL  {msg}")

    stats = tr.cache_stats
    prompt_tokens, completion_tokens = tr.last_usage

    summary = {
        "model": model["model"],
        "target_language": settings.get("target_language"),
        "timeout_s": settings.get("timeout"),
        "samples": len(sentences),
        "ok": len(totals),
        "failed": len(errors),
        "ttft_ms": {
            "p50": round(pct(ttfts, 50), 1),
            "p95": round(pct(ttfts, 95), 1),
            "mean": round(statistics.mean(ttfts), 1) if ttfts else 0,
            "max": round(max(ttfts), 1) if ttfts else 0,
        },
        "total_ms": {
            "p50": round(pct(totals, 50), 1),
            "p95": round(pct(totals, 95), 1),
            "mean": round(statistics.mean(totals), 1) if totals else 0,
            "max": round(max(totals), 1) if totals else 0,
        },
        "cache": stats,
        "last_call_tokens": {"prompt": prompt_tokens, "completion": completion_tokens},
        "errors": errors[:5],
        "results": results,
    }

    print()
    print("=" * 64)
    print(f"首字延迟 TTFT : p50 {summary['ttft_ms']['p50']:.0f}ms   p95 {summary['ttft_ms']['p95']:.0f}ms   mean {summary['ttft_ms']['mean']:.0f}ms")
    print(f"整句耗时      : p50 {summary['total_ms']['p50']:.0f}ms   p95 {summary['total_ms']['p95']:.0f}ms   mean {summary['total_ms']['mean']:.0f}ms")
    print(f"缓存          : 命中 {stats['hits']} / 未命中 {stats['misses']}  命中率 {stats['hit_rate'] * 100:.0f}%")
    print(f"成功/失败     : {len(totals)} / {len(errors)}")
    print("=" * 64)

    if repeat_cache:
        print()
        print("缓存加速验证（先清空缓存，同一句连跑两次：第 1 次走网络，第 2 次应 ≈0ms）")
        src = sentences[0]
        tr.clear_cache()
        for attempt in (1, 2):
            t0 = time.perf_counter()
            got = None
            for partial in tr.translate_iter(src, "ru"):
                got = partial
            print(
                f"  第 {attempt} 次: {(time.perf_counter() - t0) * 1000:7.1f}ms  ->  {str(got)[:40]}"
            )
        print(f"  （清空后）缓存: 命中 {tr.cache_stats['hits']} / 未命中 {tr.cache_stats['misses']}")
        summary["cache_repeat_check"] = tr.cache_stats

    if out_json:
        Path(out_json).write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nJSON 报告已写入: {out_json}")

    return 0 if totals else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="茶译路端到端基准")
    ap.add_argument("--limit", type=int, default=12, help="样本句数（默认 12）")
    ap.add_argument("--repeat-cache", action="store_true", help="额外验证缓存加速")
    ap.add_argument("--json", dest="out_json", default=None, help="把结果写成 JSON")
    a = ap.parse_args()
    return run(a.limit, a.repeat_cache, a.out_json)


if __name__ == "__main__":
    sys.exit(main())
