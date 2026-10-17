# CHANGELOG — 茶译路（Чайный путь）

## 协作规则（2026-10-18 定稿，用户拍板）

- **按文件分权**：`translator.py` / API 层 / 验证脚本 → DeepSeek harness；`main.py` 的 UI 与双通道 → 豆包
- 交叉改文件必须先打招呼
- 每次改动记一行：who / when / 文件哈希 / 改了哪几个函数 / 谁验的
- QA 报告必须引用 `sha256`，否则视为验的不是新版本
- 谁改谁写，另一人只审，不同时动同一函数

## v1.0 — 基线（2026-10-18）

- commit：`57b29f4`
- 当前功能：双通道采集（系统声音 loopback = 老师、麦克风 = 我）、语言路由、A 字幕条 / B 气泡双视图、👤 按钮兜底、i18n 中英、图标 f1、程序名「Чайный путь（茶译路）」
- 已纳入版本控制 52 个文件；`config.yaml` / `user_settings.json` / `logs` / `transcripts` / `models` / `.venv` / `__pycache__` / `*.bak` 不纳入

## v1.1 — translator 加固（2026-10-18，harness）

- commit：见 `git log --oneline -1`（历史重写后哈希已变）
- `translator.py`
  - `make_openai_client()`：新增 `max_retries`（默认 2，`LIVETRANSLATE_MAX_RETRIES` 可调），
    429/5xx/超时由 SDK 指数退避重试，长跑不再因一次抖动丢整句
  - `_TranslationCache`：LRU 复用重复台词（默认 256 条，`LIVETRANSLATE_CACHE_SIZE=0` 关闭），
    `translate()` 与 `translate_iter()` 都生效，命中即刻出结果
  - `glossary.txt`：可选术语表（`源词 => 译词`），存在时注入 system prompt 保持译名一致；
    默认全注释 = 不启用，不改变现有行为
  - 新增 `cache_stats` / `clear_cache`，供 benchmark 与日志观测
- `tests/test_translator_robustness.py`：11 条纯 assert 回归测试（不依赖 pytest），11/11 PASS
- `.gitignore`：补 `tools/`、`*.log`、`*.zip`、`check.txt`、媒体样本；停止跟踪误入库的 `tools/uv*.exe`
- 真实 API 回归：`tokens=119+8`，译文正确，`RESULT: TRANSLATION WORKS`
- 验的人：harness（自测）；界面观感待豆包验收

## 历史重写：哈希映射（2026-10-18，harness）

为使仓库从 22.55 MB 降到 441 KiB，剔除了基线里误提交的 `tools/uv*.exe`，**历史被重写，旧哈希作废**。
引用旧哈希的 QA / 记录请按下表换算：

| 旧哈希 | 新哈希 | 提交 |
|---|---|---|
| `57b29f4` | `0a1870d` | 基线 v1.0 茶译路 |
| `ec27ea7` | `192cf47` | 添加 CHANGELOG 协作协议 |
| `3162926` | `3d3fe1b` | v1.1 translator 加固（429 重试 / LRU 缓存 / 术语表） |

- 重写前整仓备份：`F:\AIWORKS\livetranslate-git\repo-before-rewrite.bundle`（20.48 MB，可用 `git clone` 恢复）
- 重写命令：`git filter-branch --index-filter 'git rm -r --cached --ignore-unmatch tools' -- --all`
- **今后不要再把二进制放进受版本控制的目录**；`tools/` 已加入 `.gitignore`
- 验的人：harness
