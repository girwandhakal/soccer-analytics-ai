"""Opt-in, fail-open tracing and low-cardinality Prometheus metrics for the analyst graph."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import hashlib
import logging
import os
import re
from time import perf_counter
from typing import Any
from uuid import uuid4

from prometheus_client import Counter, Histogram


logger = logging.getLogger("backend.agents.tracing")

_SECRET_KEY_RE = re.compile(
    r"(?:api[_-]?key|password|passwd|secret|auth(?:orization)?|dsn|credential|bearer|private[_-]?key)",
    re.IGNORECASE,
)
_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"(?:postgres(?:ql)?|redis|rediss|mysql)://[^:\s]+:[^@\s]+@[^\s]+", re.IGNORECASE),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE),
)

_CURRENT_TRACE_ID: ContextVar[str | None] = ContextVar("analyst_trace_id", default=None)

# Optional in-process sink used by tests; kept empty in production.
_CUSTOM_SINK: list[RecordedSpan] = []
_CUSTOM_SINK_ENABLED: bool = False

ANALYST_TURNS_TOTAL = Counter(
    "analyst_turns_total",
    "Total completed analyst turns by intent and status.",
    ["intent", "status"],
)
ANALYST_TURN_DURATION_SECONDS = Histogram(
    "analyst_turn_duration_seconds",
    "End-to-end duration of analyst turns in seconds.",
    ["intent", "status"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 40.0),
)
ANALYST_SQL_VALIDATIONS_TOTAL = Counter(
    "analyst_sql_validations_total",
    "SQLGlot/execution outcomes for generated SQL queries.",
    ["outcome", "reason"],
)
ANALYST_SQL_REPAIRS_TOTAL = Counter(
    "analyst_sql_repairs_total",
    "Total SQL repair attempts triggered after validation or execution errors.",
)
ANALYST_LLM_COST_USD_TOTAL = Counter(
    "analyst_llm_cost_usd_total",
    "Cumulative estimated USD cost for analyst LLM calls.",
    ["model_name"],
)
ANALYST_TOOL_INVOCATIONS_TOTAL = Counter(
    "analyst_tool_invocations_total",
    "Total typed tool invocations by tool name and outcome status.",
    ["tool_name", "status"],
)


@dataclass
class RecordedSpan:
    name: str
    trace_id: str
    as_type: str = "span"
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    error_type: str | None = None
    duration_ms: float = 0.0

    def update(self, *, metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        if metadata:
            self.attributes.update(redact_attributes(metadata))
        if kwargs:
            self.attributes.update(redact_attributes(kwargs))


class _SpanHandle:
    """Thin wrapper that forwards metadata updates to active sinks without raising."""

    def __init__(self, targets: list[Any], trace_id: str) -> None:
        self._targets = targets
        self.trace_id = trace_id

    def update(self, *, metadata: dict[str, Any] | None = None, **kwargs: Any) -> None:
        safe_meta = redact_attributes(metadata) if metadata else None
        safe_kwargs = redact_attributes(kwargs) if kwargs else {}
        for target in self._targets:
            try:
                if isinstance(target, RecordedSpan):
                    target.update(metadata=safe_meta, **safe_kwargs)
                elif hasattr(target, "update"):
                    if safe_meta is not None:
                        target.update(metadata=safe_meta, **safe_kwargs)
                    else:
                        target.update(**safe_kwargs)
                elif hasattr(target, "set_attribute"):
                    merged = {**(safe_meta or {}), **safe_kwargs}
                    for key, value in merged.items():
                        if isinstance(value, (str, int, float, bool)):
                            target.set_attribute(key, value)
                        else:
                            target.set_attribute(key, str(value))
            except Exception as exc:  # pragma: no cover - defensive fail-open
                logger.debug("Ignoring tracing span update error: %s", exc)


def current_trace_id() -> str | None:
    """Return the active trace ID for log correlation, if any."""
    return _CURRENT_TRACE_ID.get()


def trace_log_content_enabled() -> bool:
    return os.getenv("TRACE_LOG_CONTENT", "").strip().lower() in {"1", "true", "yes"}


def _resolve_backend() -> str:
    explicit = os.getenv("ANALYST_TRACING_BACKEND", "").strip().lower()
    if explicit in {"none", "off", "disabled", "false", "0"}:
        return "none"
    if explicit in {"langfuse", "otel", "opentelemetry", "memory"}:
        return "otel" if explicit == "opentelemetry" else explicit
    if os.getenv("ANALYST_TRACING_ENABLED", "").strip().lower() in {"1", "true", "yes"}:
        if os.getenv("LANGFUSE_PUBLIC_KEY") or os.getenv("LANGFUSE_HOST"):
            return "langfuse"
        return "otel"
    return "none"


def _redact_string(value: str) -> str:
    out = value
    for pattern in _SECRET_VALUE_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


def sanitize_user_text(text: str | None, max_len: int = 120) -> str | None:
    """Respect TRACE_LOG_CONTENT policy by hashing/truncating user content by default."""
    if text is None:
        return None
    if trace_log_content_enabled():
        return _redact_string(text)[:2000]
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return f"sha256:{digest} (len={len(text)})"


def redact_attributes(data: dict[str, Any] | None) -> dict[str, Any]:
    """Recursively scrub credentials, tokens, and secret-like keys from span metadata."""
    if not data:
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if _SECRET_KEY_RE.search(str(key)):
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = redact_attributes(value)
        elif isinstance(value, list):
            cleaned[key] = [
                redact_attributes(item)
                if isinstance(item, dict)
                else (_redact_string(item) if isinstance(item, str) else item)
                for item in value
            ]
        elif isinstance(value, str):
            cleaned[key] = _redact_string(value)
        else:
            cleaned[key] = value
    return cleaned


def enable_memory_sink() -> list[RecordedSpan]:
    """Enable an in-process span sink for unit tests and return its live list."""
    global _CUSTOM_SINK, _CUSTOM_SINK_ENABLED
    _CUSTOM_SINK = []
    _CUSTOM_SINK_ENABLED = True
    return _CUSTOM_SINK


def disable_memory_sink() -> None:
    global _CUSTOM_SINK, _CUSTOM_SINK_ENABLED
    _CUSTOM_SINK = []
    _CUSTOM_SINK_ENABLED = False


def classify_sql_error(error_message: str | None) -> str:
    """Map raw SQL/validator errors to a low-cardinality failure category."""
    if not error_message:
        return "none"
    msg = error_message.lower()
    if "syntax error" in msg or "parse" in msg:
        return "parse_error"
    if any(tok in msg for tok in ("forbidden", "not in the approved", "not accessible", "only read-only", "expected exactly 1")):
        return "validation_error"
    if "statement timeout" in msg or "canceling statement" in msg or "timed out" in msg:
        return "timeout"
    if "does not exist" in msg or "column" in msg or "relation" in msg or "binding" in msg:
        return "binding_error"
    if "permission denied" in msg or "read-only transaction" in msg:
        return "permission_error"
    return "db_error"


def record_sql_outcome(outcome: str, reason: str = "none") -> None:
    try:
        ANALYST_SQL_VALIDATIONS_TOTAL.labels(outcome=outcome, reason=reason).inc()
    except Exception:  # pragma: no cover - defensive
        pass


def record_sql_repair() -> None:
    try:
        ANALYST_SQL_REPAIRS_TOTAL.inc()
    except Exception:  # pragma: no cover - defensive
        pass


def record_llm_cost(model_name: str, cost_delta_usd: float) -> None:
    try:
        if cost_delta_usd > 0:
            ANALYST_LLM_COST_USD_TOTAL.labels(model_name=model_name or "unknown").inc(cost_delta_usd)
    except Exception:  # pragma: no cover - defensive
        pass


def record_tool_invocation(tool_name: str, status: str) -> None:
    try:
        ANALYST_TOOL_INVOCATIONS_TOTAL.labels(tool_name=tool_name, status=status).inc()
    except Exception:  # pragma: no cover - defensive
        pass


def record_turn_metrics(intent: str, status: str, duration_s: float) -> None:
    try:
        safe_intent = intent or "unknown"
        safe_status = status or "unknown"
        ANALYST_TURNS_TOTAL.labels(intent=safe_intent, status=safe_status).inc()
        ANALYST_TURN_DURATION_SECONDS.labels(intent=safe_intent, status=safe_status).observe(max(0.0, duration_s))
    except Exception:  # pragma: no cover - defensive
        pass


def _open_langfuse_span(name: str, as_type: str, metadata: dict[str, Any]) -> tuple[Any, Any]:
    from langfuse import get_client

    cm = get_client().start_as_current_observation(name=name, as_type=as_type, metadata=metadata)
    entered = cm.__enter__()
    return cm, entered


def _open_otel_span(name: str, metadata: dict[str, Any]) -> tuple[Any, Any]:
    from opentelemetry import trace

    tracer = trace.get_tracer("soccer_analytics.analyst")
    cm = tracer.start_as_current_span(name)
    entered = cm.__enter__()
    for key, value in metadata.items():
        if isinstance(value, (str, int, float, bool)):
            entered.set_attribute(key, value)
        else:
            entered.set_attribute(key, str(value))
    return cm, entered


@contextmanager
def trace_span(
    name: str,
    *,
    as_type: str = "span",
    metadata: dict[str, Any] | None = None,
    trace_id: str | None = None,
) -> Iterator[_SpanHandle]:
    """Open an opt-in, fail-open span backed by Langfuse, OTel, memory sink, or no-op."""
    active_trace_id = trace_id or _CURRENT_TRACE_ID.get() or uuid4().hex
    token = _CURRENT_TRACE_ID.set(active_trace_id)
    safe_meta = redact_attributes(metadata)
    started = perf_counter()

    backend = _resolve_backend()
    context_managers: list[Any] = []
    targets: list[Any] = []
    mem_span: RecordedSpan | None = None

    if _CUSTOM_SINK_ENABLED:
        mem_span = RecordedSpan(
            name=name,
            trace_id=active_trace_id,
            as_type=as_type,
            attributes=dict(safe_meta),
        )
        _CUSTOM_SINK.append(mem_span)
        targets.append(mem_span)

    if backend == "langfuse":
        try:
            cm, entered = _open_langfuse_span(name, as_type, safe_meta)
            context_managers.append(cm)
            targets.append(entered)
        except Exception as exc:
            logger.debug("Langfuse span '%s' unavailable (fail-open): %s", name, exc)
    elif backend == "otel":
        try:
            cm, entered = _open_otel_span(name, safe_meta)
            context_managers.append(cm)
            targets.append(entered)
        except Exception as exc:
            logger.debug("OTel span '%s' unavailable (fail-open): %s", name, exc)

    handle = _SpanHandle(targets, active_trace_id)
    try:
        yield handle
    except Exception as exc:
        if mem_span is not None:
            mem_span.status = "error"
            mem_span.error_type = type(exc).__name__
        raise
    finally:
        elapsed_ms = (perf_counter() - started) * 1000.0
        if mem_span is not None:
            mem_span.duration_ms = round(elapsed_ms, 3)
        for cm in reversed(context_managers):
            try:
                cm.__exit__(None, None, None)
            except Exception as exc:  # pragma: no cover - defensive fail-open
                logger.debug("Ignoring tracing span exit error for '%s': %s", name, exc)
        _CURRENT_TRACE_ID.reset(token)
