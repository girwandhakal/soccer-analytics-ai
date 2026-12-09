"""Token usage and estimated USD cost tracking for OpenAI analyst turns."""

from typing import Any

from langchain_core.callbacks import BaseCallbackHandler


# Short-context list prices in USD per 1M tokens: (uncached_input, cached_input, output)
MODEL_RATES_PER_M: dict[str, tuple[float, float, float]] = {
    "gpt-6-luna": (0.10, 0.01, 0.50),
}


def estimate_cost_usd(
    model_name: str,
    input_tokens: int,
    cached_tokens: int,
    output_tokens: int,
) -> float:
    """Compute estimated USD cost from token counts using model list rates."""
    in_rate, cache_rate, out_rate = MODEL_RATES_PER_M.get(
        model_name, MODEL_RATES_PER_M["gpt-6-luna"]
    )
    uncached = max(0, input_tokens - cached_tokens)
    return (uncached * in_rate + cached_tokens * cache_rate + output_tokens * out_rate) / 1_000_000.0


class TokenCostTracker(BaseCallbackHandler):
    """Capture token counts for a single LLM invocation."""

    def __init__(self, model_name: str = "gpt-6-luna") -> None:
        self.model_name = model_name
        self.input_tokens = 0
        self.cached_tokens = 0
        self.output_tokens = 0
        self.reasoning_tokens = 0

    def on_llm_end(self, response: Any, **_kwargs: Any) -> None:
        for gen_list in getattr(response, "generations", []):
            for gen in gen_list:
                msg = getattr(gen, "message", None)
                usage = getattr(msg, "usage_metadata", None) or {}
                if not usage:
                    continue
                self.input_tokens += int(usage.get("input_tokens", 0))
                self.output_tokens += int(usage.get("output_tokens", 0))
                self.cached_tokens += int(
                    (usage.get("input_token_details") or {}).get("cache_read", 0)
                )
                self.reasoning_tokens += int(
                    (usage.get("output_token_details") or {}).get("reasoning", 0)
                )

    def as_dict(self) -> dict[str, Any]:
        cost = estimate_cost_usd(
            self.model_name, self.input_tokens, self.cached_tokens, self.output_tokens
        )
        return {
            "input_tokens": self.input_tokens,
            "cached_tokens": self.cached_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "estimated_cost_usd": cost,
        }
