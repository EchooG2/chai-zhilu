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
