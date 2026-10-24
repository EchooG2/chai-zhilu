"""Session counters and cost estimate for 茶译路 — pure, unit-tested.

The overlay used to build its stats string inline with an ad-hoc cost formula.
Keeping it here means the numbers shown on screen can be asserted in tests.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SessionStats:
    asr_count: int = 0
    translate_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    # price per 1M tokens in the provider's currency (0 = unknown)
    input_price_per_m: float = 0.0
    output_price_per_m: float = 0.0
    currency: str = "¥"

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def cost(self) -> float:
        return (
            self.prompt_tokens / 1_000_000 * self.input_price_per_m
            + self.completion_tokens / 1_000_000 * self.output_price_per_m
        )

    def add_tokens(self, prompt: int, completion: int) -> None:
        self.prompt_tokens += max(0, int(prompt or 0))
        self.completion_tokens += max(0, int(completion or 0))

    def add_translation(self) -> None:
        self.translate_count += 1

    def add_asr(self) -> None:
        self.asr_count += 1

    def format_money(self, value: float | None = None) -> str:
        v = self.cost if value is None else value
        if v <= 0:
            return "—"
        if v < 0.01:
            return f"{self.currency}{v:.4f}"
        return f"{self.currency}{v:.2f}"

    def format_tokens(self) -> str:
        """"1.2k" style once past four digits, exact otherwise."""
        n = self.total_tokens
        return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)

    def summary(self, compact: bool = False) -> str:
        if compact:
            return (
                f"ASR {self.asr_count} · TL {self.translate_count} · "
                f"{self.format_tokens()} tok"
            )
        return (
            f"ASR {self.asr_count} | TL {self.translate_count} | "
            f"Tok {self.prompt_tokens}+{self.completion_tokens} | "
            f"{self.format_money()}"
        )
