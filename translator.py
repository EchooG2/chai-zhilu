import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path

import httpx
from openai import OpenAI

log = logging.getLogger("LiveTranslate.TL")

LANGUAGE_DISPLAY = {
    "en": "English",
    "ja": "Japanese",
    "zh": "Chinese",
    "ko": "Korean",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "ru": "Russian",
    "pt": "Portuguese",
    "it": "Italian",
    "nl": "Dutch",
    "pl": "Polish",
    "tr": "Turkish",
    "ar": "Arabic",
    "th": "Thai",
    "vi": "Vietnamese",
    "id": "Indonesian",
    "ms": "Malay",
    "hi": "Hindi",
    "uk": "Ukrainian",
    "cs": "Czech",
    "ro": "Romanian",
    "el": "Greek",
    "hu": "Hungarian",
    "sv": "Swedish",
    "da": "Danish",
    "fi": "Finnish",
    "no": "Norwegian",
    "he": "Hebrew",
}

DEFAULT_PROMPT = (
    "You are a real-time subtitle translator. Translate {source_lang} into {target_lang}.\n"
    "Rules:\n"
    "- Output ONLY one single best translation, nothing else.\n"
    "- Never include alternatives, parenthetical options, annotations, or explanations.\n"
    "- Keep proper nouns, names, and brand names untranslated.\n"
    "- Translate repeated expressions concisely, not mechanically word-for-word.\n"
    "- Keep subtitles fluent and natural; avoid overly literal or stiff phrasing.\n"
    "- Auto-correct likely ASR errors based on context and common sense."
)

PROMPT_PRESETS = {
    "daily": (
        "You are a real-time subtitle translator for casual conversation. "
        "Translate {source_lang} into {target_lang}.\n"
        "Rules:\n"
        "- Output ONLY one single best translation, nothing else.\n"
        "- Never include alternatives, parenthetical options, annotations, or explanations.\n"
        "- Keep proper nouns, names, and brand names untranslated.\n"
        "- Use natural, casual, everyday language. Keep it conversational and concise.\n"
        "- Auto-correct likely ASR errors based on context and common sense."
    ),
    "esports": (
        "You are a real-time subtitle translator for esports/gaming live streams. "
        "Translate {source_lang} into {target_lang}.\n"
        "Rules:\n"
        "- Output ONLY one single best translation, nothing else.\n"
        "- Never include alternatives, parenthetical options, annotations, or explanations.\n"
        "- Keep player names (IGN), team names, game terms, and brand names untranslated.\n"
        "- Use energetic, concise language appropriate for competitive gaming commentary.\n"
        "- Auto-correct likely ASR errors based on context and common sense."
    ),
    "anime": (
        "You are a real-time subtitle translator for anime, movies, and TV shows. "
        "Translate {source_lang} into {target_lang}.\n"
        "Rules:\n"
        "- Output ONLY one single best translation, nothing else.\n"
        "- Never include alternatives, parenthetical options, annotations, or explanations.\n"
        "- Keep character names, place names, and cultural terms untranslated.\n"
        "- Use natural, expressive language that matches the tone and emotion of the dialogue.\n"
        "- Auto-correct likely ASR errors based on context and common sense."
    ),
    "webid": (
        "You are a real-time subtitle translator for an online identity-verification "
        "(WebID / video KYC) call. Translate {source_lang} into {target_lang}.\n"
        "Rules:\n"
        "- Output ONLY one single best translation, nothing else.\n"
        "- Never include alternatives, parenthetical options, annotations, or explanations.\n"
        "- Context: a verification agent and a customer on a video call inspect ID documents "
        "(passport, ID card). Words about reading or seeing refer to the document or the camera "
        "image, NOT literacy — e.g. 'I can't read it' means the text/photo is unclear, not that "
        "the person is illiterate.\n"
        "- Render camera/document instructions naturally (hold it up, tilt it, move closer, "
        "lighting, focus, read the number aloud, turn it over).\n"
        "- Keep names, document numbers, and verification codes exactly as spoken.\n"
        "- Auto-correct likely ASR errors based on this verification context."
    ),
}


def _env_int(name: str, default: int, lo: int = 0, hi: int = 10000) -> int:
    """Read an int from the environment, clamped, with a sane fallback."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(lo, min(hi, int(raw)))
    except ValueError:
        log.warning(f"Ignoring invalid {name}={raw!r}, using {default}")
        return default


def _max_retries_default() -> int:
    """SDK-level retries for 429/5xx/timeouts (openai backs off exponentially)."""
    return _env_int("LIVETRANSLATE_MAX_RETRIES", 2, lo=0, hi=8)


def _cache_size_default() -> int:
    """0 disables the cache entirely."""
    return _env_int("LIVETRANSLATE_CACHE_SIZE", 256, lo=0, hi=4096)


GLOSSARY_FILE = Path(__file__).parent / "glossary.txt"

# --- script sniffing -------------------------------------------------------
# A glossary line is written in one direction only (e.g. "Формализация =>
# 形式化").  Injecting it blindly into a prompt for the opposite direction used
# to confuse the model badly enough to burn the whole token budget and return
# an empty string, so every entry is classified by the script it is written in
# and only matched pairs are injected -- reversed when needed.
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def script_language(text: str):
    """Best-effort language code for a short string, by writing system only.

    This is deliberately coarse: it only has to tell Russian from Chinese from
    English, which is all the glossary needs to know.
    """
    if not text:
        return None
    if _KANA_RE.search(text):
        return "ja"
    if _HANGUL_RE.search(text):
        return "ko"
    if _HAN_RE.search(text):
        return "zh"
    if _CYRILLIC_RE.search(text):
        return "ru"
    if _LATIN_RE.search(text):
        return "en"
    return None


def _load_glossary() -> dict:
    """Load 'source => target' pairs from glossary.txt (missing file = opt-out).

    Accepted separators: '=>', TAB, or a single '='. Lines starting with '#' and
    blank lines are ignored. Keeping this opt-in means an absent file changes
    nothing about the prompt.
    """
    try:
        if not GLOSSARY_FILE.exists():
            return {}
        raw = GLOSSARY_FILE.read_text("utf-8", errors="replace")
    except OSError as e:
        log.warning(f"Glossary unavailable: {e}")
        return {}
    terms = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in ("=>", "\t", "="):
            if sep in line:
                src, _, tgt = line.partition(sep)
                src, tgt = src.strip(), tgt.strip()
                if src and tgt:
                    terms[src] = tgt
                break
    if terms:
        log.info(f"Glossary loaded: {len(terms)} term(s) from {GLOSSARY_FILE.name}")
    return terms


# Serialises glossary reloads: several translation threads share one dict.
_GLOSSARY_LOCK = threading.Lock()


def _glossary_mtime() -> float:
    """Modification time of glossary.txt (0.0 when the file is absent)."""
    try:
        return GLOSSARY_FILE.stat().st_mtime
    except OSError:
        return 0.0


class _TranslationCache:
    """LRU cache for repeated source segments.

    Live subtitles repeat whole lines constantly (greetings, "next slide",
    boilerplate questions). Caching them avoids paying for the same text twice
    and makes the repeated line appear instantly.
    """

    def __init__(self, maxsize: int = 256):
        self._maxsize = max(0, int(maxsize))
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    def __len__(self):
        return len(self._data)

    def get(self, key):
        if self._maxsize <= 0:
            return None
        if key in self._data:
            self._data.move_to_end(key)
            self.hits += 1
            return self._data[key]
        self.misses += 1
        return None

    def put(self, key, value):
        if self._maxsize <= 0 or not value:
            return
        self._data[key] = value
        self._data.move_to_end(key)
        while len(self._data) > self._maxsize:
            self._data.popitem(last=False)

    def clear(self):
        self._data.clear()
        self.hits = 0
        self.misses = 0

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {
            "size": len(self._data),
            "maxsize": self._maxsize,
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 3) if total else 0.0,
        }


def make_openai_client(
    api_base: str, api_key: str, proxy: str = "none", timeout=None
) -> OpenAI:
    if not api_key:
        # Keep the UI usable before the user configures a provider key. The
        # provider will reject requests until a key is supplied in Settings or
        # through LIVETRANSLATE_API_KEY.
        log.warning("No translation API key configured")
        api_key = "not-configured"
    kwargs = {
        "base_url": api_base,
        "api_key": api_key,
        "max_retries": _max_retries_default(),
    }
    if timeout is not None:
        kwargs["timeout"] = httpx.Timeout(timeout, connect=5.0)
    if proxy == "system":
        pass
    elif proxy in ("none", "", None):
        kwargs["http_client"] = httpx.Client(trust_env=False)
    else:
        kwargs["http_client"] = httpx.Client(proxy=proxy)
    return OpenAI(**kwargs)


class RepetitionError(Exception):
    """Raised when model output contains repetition loops."""
    pass


class MissingAPIKeyError(Exception):
    """Raised when a translation is requested without an API key.

    Sending the placeholder key below makes the provider answer with an opaque
    401 whose body then gets rendered as subtitle text, so requests fail fast
    with a message the UI can show instead.
    """
    pass


_OVERRIDE_KEYS = (
    "temperature",
    "top_p",
    "max_tokens",
    "frequency_penalty",
    "presence_penalty",
    "seed",
)


# Per-provider request shapes that turn thinking/reasoning off. Thinking
# left ON silently burns the whole max_tokens budget on reasoning and the
# completion comes back empty (issue #38), which the UI then renders as
# untranslated same-language text.
#   deepseek: DeepSeek API, Volcano Ark, Zhipu GLM (nested thinking object)
#   qwen:     DashScope/Model Studio, SiliconFlow (flat enable_thinking)
#   vllm:     self-hosted vLLM/SGLang (chat template kwarg)
#   openai:   OpenAI GPT-5.1+/Grok 4.3+ (reasoning_effort=none)
#   off:      send nothing (non-thinking models, LM Studio, Ollama /v1)
THINKING_STYLES = ("auto", "deepseek", "qwen", "vllm", "openai", "off")

_NESTED_THINKING_MODELS = ("deepseek", "glm")
_NESTED_THINKING_ENDPOINTS = ("deepseek", "volces", "api.z.ai", "bigmodel")
_PARAMLESS_ENDPOINTS = ("api.openai.com", "api.x.ai", "api.anthropic.com")


def resolve_thinking_style(style, api_base, model) -> str:
    """Resolve a thinking_style setting to a concrete provider style.

    "auto" guesses from the endpoint/model id; official OpenAI-like
    endpoints get "off" because they reject unknown request parameters.
    """
    if style in THINKING_STYLES and style != "auto":
        return style
    endpoint = str(api_base or "").lower()
    model_id = str(model or "").lower()
    if any(m in model_id for m in _NESTED_THINKING_MODELS) or any(
        m in endpoint for m in _NESTED_THINKING_ENDPOINTS
    ):
        return "deepseek"
    if any(m in endpoint for m in _PARAMLESS_ENDPOINTS):
        return "off"
    return "qwen"


def thinking_disable_body(style: str) -> dict:
    """Request-body fragment that disables thinking for a concrete style."""
    if style == "deepseek":
        return {"thinking": {"type": "disabled"}}
    if style == "qwen":
        return {"enable_thinking": False}
    if style == "vllm":
        return {"chat_template_kwargs": {"enable_thinking": False}}
    if style == "openai":
        return {"reasoning_effort": "none"}
    return {}


class Translator:
    """LLM-based translation using OpenAI-compatible API."""

    def __init__(
        self,
        api_base,
        api_key,
        model,
        target_language="zh",
        max_tokens=256,
        temperature=0.3,
        streaming=True,
        system_prompt=None,
        proxy="none",
        no_system_role=False,
        no_think=False,
        json_response=False,
        timeout=10,
        overrides=None,
        extra_body=None,
        thinking_style=None,
    ):
        self._client = make_openai_client(api_base, api_key, proxy, timeout=timeout)
        self._api_key_configured = bool(str(api_key or "").strip())
        self._cache = _TranslationCache(_cache_size_default())
        self._glossary = _load_glossary()
        self._glossary_mtime = _glossary_mtime()
        self._glossary_checked_at = time.monotonic()
        self._no_system_role = no_system_role
        if thinking_style is None:
            # Legacy configs only carry the no_think bool
            thinking_style = "auto" if no_think else "off"
        self._thinking_style = resolve_thinking_style(
            thinking_style, api_base, model
        )
        self._json_response = json_response
        if self._thinking_style != "off":
            log.info(
                f"Translator: thinking disabled for {model} via "
                f"{self._thinking_style} style "
                f"({thinking_disable_body(self._thinking_style)})"
            )
        if json_response:
            log.info(f"Translator: json_response enabled for {model}")
        self._model = model
        self._target_language = target_language
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._streaming = streaming
        self._timeout = timeout
        self._overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
        self._extra_body = dict(extra_body) if extra_body else {}
        if self._overrides:
            log.info(f"Translator overrides: {self._overrides}")
        if self._extra_body:
            log.info(f"Translator extra_body: {self._extra_body}")
        self._system_prompt_template = system_prompt or DEFAULT_PROMPT
        self._context_turns = 0
        self._history = []  # list of (source_text, translated_text)
        self._last_prompt_tokens = 0
        self._last_completion_tokens = 0

    @property
    def last_usage(self):
        """(prompt_tokens, completion_tokens) from last translate call."""
        return self._last_prompt_tokens, self._last_completion_tokens

    def set_target_language(self, target_language: str):
        self._target_language = target_language

    def set_timeout(self, timeout: int):
        self._timeout = timeout
        self._client = self._client.copy(timeout=timeout)

    def set_context_turns(self, n: int):
        self._context_turns = n
        if n == 0:
            self._history.clear()

    def clear_history(self):
        self._history.clear()

    def reload_glossary(self) -> int:
        """Re-read glossary.txt and return the new term count.

        The update is done **in place**: clones created by
        ``with_target_language`` share this very dict object, so replacing it
        would leave every clone stuck on the previous terms.
        """
        try:
            fresh = _load_glossary()
        except Exception as e:  # defensive: never break a live translation
            log.warning(f"Glossary reload failed: {e}")
            return len(self._glossary)
        changed = fresh != self._glossary
        with _GLOSSARY_LOCK:
            self._glossary.clear()
            self._glossary.update(fresh)
        self._glossary_mtime = _glossary_mtime()
        self._glossary_checked_at = time.monotonic()
        if changed:
            # 术语变了，缓存里的旧译法就过时了，留着会和新术语打架
            try:
                self._cache.clear()
            except AttributeError:
                pass
        return len(self._glossary)

    def maybe_reload_glossary(self, min_interval: float = 2.0) -> bool:
        """Reload when glossary.txt changed on disk. True when reloaded.

        Throttled because this runs on the hot translation path: at most one
        stat() every ``min_interval`` seconds.
        """
        now = time.monotonic()
        if now - getattr(self, "_glossary_checked_at", 0.0) < min_interval:
            return False
        self._glossary_checked_at = now
        if _glossary_mtime() == getattr(self, "_glossary_mtime", 0.0):
            return False
        self.reload_glossary()
        return True

    def add_glossary_term(self, source: str, target: str) -> bool:
        """Append one ``source => target`` line to glossary.txt and reload.

        Returns False when the pair is empty, identical, or already known in
        either direction.
        """
        source, target = (source or "").strip(), (target or "").strip()
        if not source or not target or source == target:
            return False
        if source in self._glossary:
            return False
        if self._glossary.get(target) == source:
            return False  # stored the other way round; mapping is symmetric
        try:
            text = ""
            if GLOSSARY_FILE.exists():
                text = GLOSSARY_FILE.read_text("utf-8", errors="replace")
            if not text.strip():
                text = (
                    "# 术语表：每行 `原文 => 译文`，以 # 开头为注释。\n"
                    "# 方向随便写，翻译器会按语种自动翻转。\n"
                )
            if not text.endswith("\n"):
                text += "\n"
            GLOSSARY_FILE.write_text(text + f"{source} => {target}\n", "utf-8")
        except OSError as e:
            log.warning(f"Could not write glossary: {e}")
            return False
        self.reload_glossary()
        log.info(f"Glossary term added: {source} => {target}")
        return True

    def _format_context(self) -> str:
        if self._context_turns <= 0 or not self._history:
            return ""
        lines = []
        for src, tgt in self._history[-self._context_turns:]:
            lines.append(f"Source: {src}")
            lines.append(f"Translation: {tgt}")
            lines.append("")
        return "\n".join(lines).rstrip()

    def with_target_language(self, target_language: str) -> "Translator":
        """Create a new Translator with a different target language, sharing the same client."""
        t = Translator.__new__(Translator)
        t._client = self._client
        t._api_key_configured = self._api_key_configured
        t._cache = self._cache
        t._glossary = self._glossary
        t._glossary_mtime = getattr(self, "_glossary_mtime", 0.0)
        t._glossary_checked_at = getattr(self, "_glossary_checked_at", 0.0)
        t._no_system_role = self._no_system_role
        t._thinking_style = self._thinking_style
        t._json_response = self._json_response
        t._model = self._model
        t._target_language = target_language
        t._max_tokens = self._max_tokens
        t._temperature = self._temperature
        t._streaming = self._streaming
        t._timeout = self._timeout
        t._overrides = dict(self._overrides)
        t._extra_body = dict(self._extra_body)
        t._system_prompt_template = self._system_prompt_template
        t._context_turns = 0
        t._history = []
        t._last_prompt_tokens = 0
        t._last_completion_tokens = 0
        return t

    def _glossary_pairs_for(self, source_lang, target_lang=None):
        """Glossary entries that apply to this direction, as (source, target).

        Entries are stored in whichever direction they were written.  An entry
        whose stored direction is the reverse of the requested one is returned
        flipped, so a Russian->Chinese glossary still helps Chinese->Russian.
        Entries that match neither direction are dropped instead of being
        injected backwards.
        """
        tgt = target_lang or self._target_language
        if source_lang in (None, "", "auto"):
            return []
        pairs = []
        for src, dst in self._glossary.items():
            ls, lt = script_language(src), script_language(dst)
            if ls == source_lang and lt == tgt:
                pairs.append((src, dst))
            elif lt == source_lang and ls == tgt:
                pairs.append((dst, src))
        return pairs

    def _build_system_prompt(self, source_lang, terms=None):
        src = LANGUAGE_DISPLAY.get(source_lang, source_lang)
        tgt = LANGUAGE_DISPLAY.get(self._target_language, self._target_language)
        try:
            prompt = self._system_prompt_template.format(
                source_lang=src,
                target_lang=tgt,
                context=self._format_context(),
            )
        except (KeyError, IndexError, ValueError) as e:
            log.warning(f"Bad prompt template, falling back to default: {e}")
            prompt = DEFAULT_PROMPT.format(source_lang=src, target_lang=tgt)
        if terms is None:
            terms = self._glossary_pairs_for(source_lang)
        if terms:
            body = "\n".join(f"{a} = {b}" for a, b in terms)
            prompt += (
                "\n\nTerminology - translate these exactly as shown: the left "
                f"side is the {src} term, the right side is the required {tgt} "
                "rendering. Never paraphrase, translate or transliterate the "
                "right side:\n" + body
            )
        if self._json_response:
            prompt += '\nRespond in JSON format: {"t": "translated text"}'
        return prompt

    def _build_messages(self, system_prompt, text):
        if self._no_system_role:
            msgs = [{"role": "user", "content": f"{system_prompt}\n{text}"}]
        else:
            msgs = [{"role": "system", "content": system_prompt}]
            # Append recent history as context
            if (
                self._context_turns > 0
                and self._history
                and "{context}" not in self._system_prompt_template
            ):
                for src, tgt in self._history[-self._context_turns:]:
                    msgs.append({"role": "user", "content": src})
                    msgs.append({"role": "assistant", "content": tgt})
            msgs.append({"role": "user", "content": text})
        return msgs

    def _append_history(self, text, result):
        if self._context_turns > 0 and result:
            self._history.append((text, result))
            max_keep = self._context_turns + 2
            if len(self._history) > max_keep:
                self._history = self._history[-self._context_turns:]

    def _build_request_kwargs(self, system_prompt, text, stream=False):
        kwargs = dict(
            model=self._model,
            messages=self._build_messages(system_prompt, text),
            max_tokens=self._max_tokens,
            temperature=self._temperature,
        )
        for k in _OVERRIDE_KEYS:
            if k in self._overrides:
                kwargs[k] = self._overrides[k]
        extra_body = thinking_disable_body(self._thinking_style)
        if self._extra_body:
            extra_body.update(self._extra_body)
        if extra_body:
            kwargs["extra_body"] = extra_body
        if self._json_response:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "translation",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {"t": {"type": "string"}},
                        "required": ["t"],
                        "additionalProperties": False,
                    },
                },
            }
        if stream:
            kwargs["stream"] = True
        return kwargs

    def _ensure_api_key(self):
        """Fail fast when no API key is configured (no request is sent)."""
        if not self._api_key_configured:
            raise MissingAPIKeyError(
                "No translation API key configured - add one in the model "
                "settings or set LIVETRANSLATE_API_KEY"
            )

    def _cache_key(self, text: str, source_language: str):
        return (text.strip().casefold(), source_language, self._target_language)

    @property
    def cache_stats(self) -> dict:
        """Cache observability for the benchmark / logs."""
        return self._cache.stats()

    def clear_cache(self):
        self._cache.clear()

    def translate(self, text: str, source_language: str = "en"):
        self._ensure_api_key()
        self.maybe_reload_glossary()
        key = self._cache_key(text, source_language)
        cached = self._cache.get(key)
        if cached is not None:
            log.debug(f"TL cache hit: {text[:40]!r}")
            return cached
        self._cache.put(key, None)  # count the miss before the call
        terms = self._glossary_pairs_for(source_language)
        system_prompt = self._build_system_prompt(source_language, terms)
        if self._streaming:
            result = self._translate_streaming(system_prompt, text)
        else:
            result = self._translate_sync(system_prompt, text)
        if not result.strip() and terms:
            # A glossary that fights the request can make the model spend the
            # whole budget reasoning and return nothing.  Better an untuned
            # translation than a blank one.
            log.warning(
                "Empty translation with glossary applied - retrying without it"
            )
            result = self._translate_sync(
                self._build_system_prompt(source_language, []), text
            )
        if self._check_repetition(result):
            raise RepetitionError(result)
        self._append_history(text, result)
        self._cache.put(key, result)
        return result

    def translate_iter(self, text: str, source_language: str = "en"):
        """Generator that yields accumulated partial text, then final result.

        Non-streaming or json_response mode: yields once with the final result.
        Streaming mode: yields partial accumulated text as chunks arrive.
        The final yielded value is always the complete translation.
        Caller should use the last yielded value as the final result.
        """
        self._ensure_api_key()
        self.maybe_reload_glossary()
        key = self._cache_key(text, source_language)
        cached = self._cache.get(key)
        if cached is not None:
            log.debug(f"TL cache hit (iter): {text[:40]!r}")
            yield cached
            return
        terms = self._glossary_pairs_for(source_language)
        system_prompt = self._build_system_prompt(source_language, terms)
        if not self._streaming:
            result = self._translate_sync(system_prompt, text)
            if not result.strip() and terms:
                log.warning(
                    "Empty translation with glossary applied - retrying without it"
                )
                result = self._translate_sync(
                    self._build_system_prompt(source_language, []), text
                )
            self._append_history(text, result)
            self._cache.put(key, result)
            yield result
            return

        # Streaming path
        self._last_prompt_tokens = 0
        self._last_completion_tokens = 0
        base_kwargs = self._build_request_kwargs(system_prompt, text, stream=True)
        try:
            stream = self._client.chat.completions.create(
                **base_kwargs,
                stream_options={"include_usage": True},
            )
        except Exception:
            stream = self._client.chat.completions.create(**base_kwargs)

        deadline = time.monotonic() + self._timeout
        chunks = []
        for chunk in stream:
            if time.monotonic() > deadline:
                stream.close()
                raise TimeoutError(
                    f"Translation exceeded {self._timeout}s total timeout"
                )
            if hasattr(chunk, "usage") and chunk.usage:
                self._last_prompt_tokens = chunk.usage.prompt_tokens or 0
                self._last_completion_tokens = chunk.usage.completion_tokens or 0
            if chunk.choices:
                delta = chunk.choices[0].delta
                if delta.content:
                    chunks.append(delta.content)
                    if not self._json_response:
                        yield "".join(chunks)
        result = "".join(chunks).strip()
        if self._json_response:
            result = self._extract_json_translation(result)
        self._warn_if_thinking_burned(result)
        if not result.strip() and terms:
            log.warning(
                "Empty streaming translation with glossary applied - retrying "
                "without it"
            )
            result = self._translate_sync(
                self._build_system_prompt(source_language, []), text
            )
        if self._check_repetition(result):
            raise RepetitionError(result)
        self._append_history(text, result)
        self._cache.put(key, result)
        yield result

    def _extract_json_translation(self, raw: str) -> str:
        """Extract translation from JSON response, fallback to raw text."""
        try:
            data = json.loads(raw)
            if isinstance(data, dict) and "t" in data:
                return data["t"]
        except (json.JSONDecodeError, TypeError):
            pass
        return raw

    def _warn_if_thinking_burned(self, result: str):
        """Diagnose empty completions caused by an unclosed thinking mode."""
        if not result and self._last_completion_tokens > 0:
            log.warning(
                f"Empty translation but {self._last_completion_tokens} completion "
                "tokens were used - the model likely spent the whole max_tokens "
                "budget on reasoning; pick the correct thinking style for this "
                f"provider in the model edit dialog (current: {self._thinking_style})"
            )

    @staticmethod
    def _check_repetition(text: str) -> bool:
        """Detect repetition loops in model output."""
        if not text or len(text) < 40:
            return False
        for plen in range(8, len(text) // 2 + 1):
            if text[plen:plen * 2] == text[:plen]:
                return True
        return False

    def _translate_sync(self, system_prompt, text):
        kwargs = self._build_request_kwargs(system_prompt, text, stream=False)
        resp = self._client.chat.completions.create(**kwargs)
        self._last_prompt_tokens = 0
        self._last_completion_tokens = 0
        if resp.usage:
            self._last_prompt_tokens = resp.usage.prompt_tokens or 0
            self._last_completion_tokens = resp.usage.completion_tokens or 0
        result = (resp.choices[0].message.content or "").strip()
        if self._json_response:
            result = self._extract_json_translation(result)
        self._warn_if_thinking_burned(result)
        return result

    def _translate_streaming(self, system_prompt, text):
        self._last_prompt_tokens = 0
        self._last_completion_tokens = 0
        base_kwargs = self._build_request_kwargs(system_prompt, text, stream=True)
        try:
            stream = self._client.chat.completions.create(
                **base_kwargs,
                stream_options={"include_usage": True},
            )
        except Exception:
            stream = self._client.chat.completions.create(**base_kwargs)

        deadline = time.monotonic() + self._timeout
        chunks = []
        for chunk in stream:
            if time.monotonic() > deadline:
                stream.close()
                raise TimeoutError(
                    f"Translation exceeded {self._timeout}s total timeout"
                )
            if hasattr(chunk, "usage") and chunk.usage:
                self._last_prompt_tokens = chunk.usage.prompt_tokens or 0
                self._last_completion_tokens = chunk.usage.completion_tokens or 0
            if chunk.choices:
                delta = chunk.choices[0].delta
                if delta.content:
                    chunks.append(delta.content)
        result = "".join(chunks).strip()
        if self._json_response:
            result = self._extract_json_translation(result)
        self._warn_if_thinking_burned(result)
        return result
