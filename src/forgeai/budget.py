"""Count every model attempt and enforce per-run limits."""

from collections.abc import Callable
from dataclasses import dataclass, field
from math import isfinite
from time import monotonic


class BudgetExceeded(RuntimeError):
    """There is insufficient time or token allowance for the next model call."""

    def __init__(self, limit: str):
        self.limit = limit
        super().__init__(f"The run reached its {limit} budget.")


@dataclass(frozen=True)
class Reservation:
    input_tokens: int
    output_tokens: int


@dataclass
class RunBudget:
    seconds: float = 900
    tokens: int = 300_000
    clock: Callable[[], float] = field(default=monotonic, repr=False)
    started: float = field(init=False)
    input_tokens: int = field(default=0, init=False)
    output_tokens: int = field(default=0, init=False)
    calls: int = field(default=0, init=False)
    estimated_calls: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        if not isfinite(self.seconds) or self.seconds <= 0 or self.tokens <= 0:
            raise ValueError("Time and token budgets must be positive.")
        self.started = self.clock()

    @property
    def elapsed(self) -> float:
        return max(0, self.clock() - self.started)

    def check(self) -> float:
        remaining = self.seconds - self.elapsed
        if remaining <= 0:
            raise BudgetExceeded("latency")
        if self.input_tokens + self.output_tokens >= self.tokens:
            raise BudgetExceeded("token")
        return remaining

    def reserve(self, input_max: int, output_max: int) -> Reservation:
        self.check()
        if self.input_tokens + self.output_tokens + input_max + output_max > self.tokens:
            raise BudgetExceeded("token")
        self.input_tokens += input_max
        self.output_tokens += output_max
        self.calls += 1
        self.estimated_calls += 1
        return Reservation(input_max, output_max)

    def reconcile(self, reserved: Reservation, used: tuple[int, int] | None) -> None:
        if used is not None and all(isinstance(value, int) and value >= 0 for value in used):
            self.input_tokens += used[0] - reserved.input_tokens
            self.output_tokens += used[1] - reserved.output_tokens
            self.estimated_calls -= 1

    def summary(self) -> dict[str, int | float]:
        return {
            "seconds_limit": self.seconds,
            "tokens_limit": self.tokens,
            "elapsed_seconds": round(self.elapsed, 3),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "model_calls": self.calls,
            "estimated_calls": self.estimated_calls,
        }
