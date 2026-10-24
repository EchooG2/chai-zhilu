# Проектные модели (UML) — «Чайный путь»

Документ соответствует ЛР № 2 «Проектирование системы».
Диаграммы записаны в нотации **Mermaid**: они отображаются прямо в GitHub и легко конвертируются в PNG (mermaid.live). Исходный код каждой диаграммы — в блоках ниже.

**Содержание**

1. Компонентная диаграмма (архитектура)
2. Диаграмма классов (ядро)
3. Диаграмма последовательности (обработка одной реплики)
4. Диаграмма деятельности (жизненный цикл реплики)
5. Диаграмма развёртывания
6. Модель данных (обоснование отсутствия СУБД) + UI-макеты

---

## 1. Компонентная диаграмма

Разделение на слои: представление (PyQt6), ядро (оркестрация), захват звука, распознавание в отдельном процессе, внешние зависимости.

```mermaid
flowchart TB
    subgraph P["Слой представления (PyQt6)"]
        OV["SubtitleOverlay<br/>накладное окно A/B"]
        SW["SubtitleWindow<br/>отдельное окно"]
        CP["ControlPanel<br/>панель настроек"]
        DG["Dialogs<br/>мастер, модели"]
        LW["LogWindow<br/>логи"]
    end

    subgraph C["Ядро"]
        APP["LiveTranslateApp<br/>оркестратор"]
        VAD1["VADProcessor<br/>канал «лектор»"]
        VAD2["VADProcessor<br/>канал «студент»"]
        TRN["Translator<br/>LLM-клиент + кэш"]
        TW["TranscriptWriter"]
        MM["ModelManager<br/>кэш моделей"]
    end

    subgraph A["Захват звука"]
        LOOP["AudioCapture<br/>WASAPI loopback"]
        MIC["AudioCapture<br/>микрофон"]
    end

    subgraph R["Распознавание (изолированный процесс)"]
        CLI["ASRClient<br/>IPC/таймауты"]
        W1["faster-whisper"]
        W2["FunASR / SenseVoice"]
        W3["Anime-Whisper"]
        W4["Remote ASR (HTTP)"]
    end

    EXT["LLM API<br/>DeepSeek"]
    SF[("Файловое хранилище<br/>config / settings / transcripts / models")]

    LOOP --> APP
    MIC --> APP
    APP --> VAD1
    APP --> VAD2
    VAD1 --> CLI
    VAD2 --> CLI
    CLI --> W1
    CLI --> W2
    CLI --> W3
    CLI --> W4
    APP --> TRN
    TRN --> EXT
    APP --> OV
    APP --> SW
    APP --> TW
    CP --> APP
    DG --> CP
    APP --> LW
    APP --> MM
    SF --- APP
```

**Обоснование решений**
- **Распознавание в отдельном процессе** (`asr_client` ↔ `asr_worker`): нативные библиотеки (CTranslate2/FunASR) накапливают память; изолированный воркер позволяет перезапускать движок без перезапуска UI.
- **Два независимых VAD**: каналы «лектор» и «студент» имеют разную громкость и статистику пауз, общий детектор давал бы ложные склейки.
- **Перевод вынесен в отдельный класс**: провайдер LLM заменяется конфигурацией, ядро не зависит от вендора.

---

## 2. Диаграмма классов (ядро)

```mermaid
classDiagram
    class LiveTranslateApp {
        -Translator _translator
        -VADProcessor _vad
        -VADProcessor _vad_me
        -SubtitleOverlay _overlay
        -ASRClient _asr
        -TranscriptWriter _transcript
        -bool _running
        +start()
        +stop()
        +pause()
        +resume()
        -_capture_loop()
        -_asr_loop()
        -_handle_audio_chunk(chunk, vad, source)
        -_enqueue_asr(seg_type, segment, source)
        -_resolve_speaker(source, lang, text)
        -_translate_async(msg_id, text, lang)
        -_translate_error_text(err)
        -_on_view_mode(mode)
    }

    class Translator {
        -OpenAI _client
        -_TranslationCache _cache
        -dict _glossary
        -bool _api_key_configured
        -int _timeout
        +translate(text, lang)
        +translate_iter(text, lang)
        +cache_stats() dict
        +clear_cache()
        +set_target_language(lang)
        +with_target_language(lang) Translator
        +_ensure_api_key()
        +_build_system_prompt(lang)
        +_build_request_kwargs(prompt, text, stream)
    }

    class _TranslationCache {
        -int _maxsize
        -OrderedDict _data
        +get(key)
        +put(key, value)
        +stats() dict
        +clear()
    }

    class VADProcessor {
        -float threshold
        -float min_speech
        -float max_speech
        +process(chunk) segment
        +flush() segment
        +update_settings(settings)
    }

    class AudioCapture {
        -int sample_rate
        +start()
        +stop()
        +read() ndarray
    }

    class ASRClient {
        +transcribe(segment) dict
        +status
        +restart()
    }

    class SubtitleOverlay {
        -str view_mode
        +add_message(msg_id, ts, original, lang, ms, speaker)
        +update_streaming(msg_id, text)
        +update_translation(msg_id, text, ms)
        +set_view_mode(mode)
        +apply_style(style)
    }

    class TranscriptWriter {
        +write_original(msg_id, text)
        +write_translation(msg_id, text)
        +finalize_no_translation(msg_id)
    }

    class ControlPanel {
        +get_settings() dict
        +get_active_model() dict
        +apply_settings()
    }

    LiveTranslateApp --> Translator : использует
    LiveTranslateApp --> VADProcessor : 2 экземпляра
    LiveTranslateApp --> AudioCapture : 2 канала
    LiveTranslateApp --> ASRClient : через воркер
    LiveTranslateApp --> SubtitleOverlay : обновляет
    LiveTranslateApp --> TranscriptWriter : пишет
    LiveTranslateApp --> ControlPanel : настройки
    Translator --> _TranslationCache : содержит
```

---

## 3. Диаграмма последовательности — обработка одной реплики

Ключевой сценарий: звук лектора → VAD → ASR → перевод → субтитры.

```mermaid
sequenceDiagram
    autonumber
    participant OS as Система (WASAPI loopback)
    participant CAP as AudioCapture
    participant VAD as VADProcessor (лектор)
    participant APP as LiveTranslateApp
    participant ASR as ASR-воркер
    participant TR as Translator
    participant API as LLM API
    participant OV as SubtitleOverlay
    participant TW as TranscriptWriter

    OS->>CAP: аудиопоток 32 мс × n
    CAP->>VAD: chunk (float32)
    VAD->>VAD: детекция речи + накопление
    VAD-->>APP: segment (речь завершена)
    APP->>ASR: transcribe(segment)
    ASR-->>APP: {text, language, asr_ms}
    APP->>APP: _resolve_speaker() → teacher/me
    APP->>OV: add_message(msg_id, оригинал)
    APP->>TW: write_original()
    APP->>TR: translate_iter(text, lang)
    TR->>TR: _ensure_api_key()
    alt попадание в кэш
        TR-->>APP: готовый перевод (≈0 мс)
    else промах
        TR->>API: chat.completions (stream)
        API-->>TR: реплики потока
        TR-->>APP: частичный перевод
        APP->>OV: update_streaming()
    end
    TR-->>APP: финальный перевод
    APP->>OV: update_translation(+латентность)
    APP->>TW: write_translation()
```

---

## 4. Диаграмма деятельности — жизненный цикл реплики

```mermaid
flowchart TD
    S([Старт приложения]) --> A[Захват 2 каналов]
    A --> B{Речь обнаружена?}
    B -- нет --> A
    B -- да --> C[Накопление сегмента]
    C --> D{Пауза ≥ порога<br/>или длина ≥ 8 с?}
    D -- нет --> C
    D -- да --> E[Отправка в ASR]
    E --> F{Текст распознан?}
    F -- пусто/ошибка --> A
    F -- да --> G[Определение говорящего]
    G --> H{Язык источника<br/>== целевой?}
    H -- да, лектор --> I[Показать оригинал<br/>без перевода]
    H -- нет --> J{Есть ключ API?}
    J -- нет --> K[Короткое сообщение<br/>«не настроен ключ»]
    J -- да --> L{Есть в кэше?}
    L -- да --> M[Мгновенный вывод]
    L -- нет --> N[Запрос к LLM<br/>с повторами 429/5xx]
    N --> O{Успех?}
    O -- нет --> P[Короткий текст ошибки<br/>в субтитре]
    O -- да --> Q[Потоковый вывод<br/>+ запись транскрипта]
    N -.таймаут.-> P
    M --> R([Ожидание следующей фразы])
    Q --> R
    I --> R
    K --> R
    P --> R
    R --> A
```

---

## 5. Диаграмма развёртывания

```mermaid
flowchart LR
    subgraph PC["Рабочая станция Windows 10/11 x64"]
        subgraph APP["Процесс приложения (Python 3.12 + PyQt6)"]
            UI["GUI + оверлей"]
            CORE["Ядро: VAD, оркестрация, кэш"]
        end
        subgraph WK["Процесс ASR-воркера"]
            W["faster-whisper / FunASR"]
        end
        MODELS[("models/<br/>веса ≈ 2.9 ГБ")]
        FILES[("config.yaml / user_settings.json<br/>transcripts/ / logs/")]
        GPU["GPU NVIDIA (CUDA 12.6)<br/>опционально"]
    end
    subgraph NET["Внешние сервисы"]
        LLM["LLM API (DeepSeek)<br/>HTTPS"]
    end

    UI <--> CORE
    CORE <--> W
    W --> MODELS
    CORE --> FILES
    W --> GPU
    CORE --> LLM
```

---

## 6. Модель данных

### 6.1. Почему нет ER-диаграммы в классическом виде

ПП — **однопользовательское настольное приложение**; структурированные данные ограничены настройками и текстовыми транскриптами, конкурентного доступа нет. Введение СУБД добавило бы администрирование сервера и 100–300 МБ памяти без функциональной выгоды (обоснование — раздел 5.2 ТЗ).

### 6.2. Логическая структура хранения

```mermaid
erDiagram
    SETTINGS ||--o{ MODEL_ENTRY : "содержит до N"
    SETTINGS ||--|| STYLE : "описывает"
    SETTINGS ||--o{ TARGET_LANGUAGE : "выбирает"
    SESSION ||--o{ TRANSCRIPT_LINE : "фиксирует"
    TRANSCRIPT_LINE }o--|| SPEAKER : "имеет"

    SETTINGS {
        string asr_engine
        string asr_device
        int timeout_s
        string system_prompt
    }
    MODEL_ENTRY {
        string name
        string api_base
        string model
        string api_key "локально, не в git"
    }
    STYLE {
        string preset
        int font_size
        string color
    }
    SESSION {
        datetime started_at
        string original_file
        string translation_file
    }
    TRANSCRIPT_LINE {
        int msg_id
        datetime ts
        string original_text
        string translated_text
        int asr_ms
        int translate_ms
    }
    SPEAKER {
        string code "teacher / me"
    }
```

*Замечание:* эта диаграмма отражает **логическую** структуру файлового хранилища (JSON/YAML/текст), а не физические таблицы. При переходе на SQLite (FR-23, P3) она напрямую превращается в физическую схему.

### 6.3. UI-макеты

| Экран | Состав |
|---|---|
| **Оверлей, режим A «полоса»** | строка оригинала (серый, 24 px) над строкой перевода (белый, 36 px, обводка 2 px); индикатор языка и латентности |
| **Оверлей, режим B «диалог»** | список пузырей: слева — лектор, справа — студент; время и «кто говорит» |
| **Панель управления** | вкладки: VAD/ASR · Перевод · Стиль · Субтитры · Бенчмарк · Кэш моделей · Логи |
| **Мастер первого запуска** | выбор источника моделей → скачивание → ввод ключа API |
| **Окно субтитров** | отдельное окно с двумя языками, независимое от оверлея |

Макеты реализованы в коде: `subtitle_overlay.py` (режимы A/B), `control_panel.py` (вкладки), `dialogs.py` (мастер), `subtitle_window.py` (второе окно).

---

## 7. Соответствие этапам ЛР № 2

| Требование ЛР № 2 | Где закрыто |
|---|---|
| Модели из требований ТЗ | разделы 1, 2, 3 (компоненты, классы, последовательность) |
| Диаграммы последовательности для ключевых сценариев | раздел 3 |
| Диаграммы деятельности / бизнес-процесс | раздел 4 |
| Проектирование интерфейсов (UI-макеты) | раздел 6.3 |
| Проектирование БД | раздел 6 (обоснование файлового хранения + логическая модель) |
| Архитектура ПО | разделы 1, 5 |
