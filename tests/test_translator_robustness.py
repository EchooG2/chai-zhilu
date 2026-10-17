r"""Regression tests for the translator hardening (no pytest required).

Run:  .venv\Scripts\python.exe tests\test_translator_robustness.py
Exit code 0 = all passed.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import translator as T  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    status = "PASS" if cond else "FAIL"
    print(f"{status}  {name}{('  -> ' + str(extra)) if extra and not cond else ''}")
    if not cond:
        FAILED.append(name)


def make(streaming=False, api_key="sk-test-not-real"):
    return T.Translator(
        api_base="https://api.deepseek.com/v1",
        api_key=api_key,
        model="deepseek-flash",
        target_language="zh",
        streaming=streaming,
    )


# 1. missing key still fails fast (regression guard for the 401 fix)
tr = make(api_key="")
try:
    tr.translate("Привет", "ru")
    check("empty key raises MissingAPIKeyError", False, "no exception")
except T.MissingAPIKeyError:
    check("empty key raises MissingAPIKeyError", True)

# 2. retry policy is applied to the client
client = T.make_openai_client("https://api.deepseek.com/v1", "sk-x")
check(
    "client max_retries follows env default",
    client.max_retries == T._max_retries_default(),
    client.max_retries,
)

# 3. identical text is served from cache (no second API call)
tr = make(streaming=False)
calls = {"n": 0}


def fake_sync(prompt, text):
    calls["n"] += 1
    return "你好"


tr._translate_sync = fake_sync
a = tr.translate("Привет", "ru")
b = tr.translate("Привет", "ru")
check("cache hit avoids a second API call", calls["n"] == 1, calls["n"])
check("cache returns the same text", a == b == "你好")
check("cache_stats counts a hit", tr.cache_stats["hits"] == 1, tr.cache_stats)

# 4. cache key is target-language aware
tr.set_target_language("en")
tr.translate("Привет", "ru")
check("different target language misses", calls["n"] == 2, calls["n"])

# 5. glossary is injected into the prompt
tr2 = make(streaming=False)
tr2._glossary = {"алгоритм": "算法", "база данных": "数据库"}
prompt = tr2._build_system_prompt("ru")
check("glossary appears in prompt", "алгоритм -> 算法" in prompt)
check("glossary header present", "Terminology" in prompt)

# 6. empty glossary leaves the prompt untouched
tr3 = make(streaming=False)
tr3._glossary = {}
check("no glossary means no extra block",
      "Terminology" not in tr3._build_system_prompt("ru"))

# 7. cache can be disabled entirely
os.environ["LIVETRANSLATE_CACHE_SIZE"] = "0"
tr4 = make(streaming=False)
os.environ.pop("LIVETRANSLATE_CACHE_SIZE", None)
tr4._translate_sync = fake_sync
calls["n"] = 0
tr4.translate("Привет", "ru")
tr4.translate("Привет", "ru")
check("cache size 0 disables caching", calls["n"] == 2, calls["n"])

# 8. streaming path also honours the cache
tr5 = make(streaming=False)
tr5._translate_sync = lambda prompt, text: "缓存结果"
first = list(tr5.translate_iter("Тест", "ru"))
second = list(tr5.translate_iter("Тест", "ru"))
check("iter path caches too", second == first == ["缓存结果"], (first, second))

print()
if FAILED:
    print(f"FAILED ({len(FAILED)}): " + ", ".join(FAILED))
    sys.exit(1)
print("ALL PASSED")
