"""Unit tests for opt-in, fail-open analyst tracing and secret redaction."""

from __future__ import annotations

import pytest

from backend.agents import tracing


def test_tracing_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("ANALYST_TRACING_ENABLED", raising=False)
    monkeypatch.delenv("ANALYST_TRACING_BACKEND", raising=False)
    tracing.disable_memory_sink()

    with tracing.trace_span("test_noop", metadata={"step": "plan"}) as span:
        assert span.trace_id
        span.update(metadata={"ok": True})


def test_tracing_records_spans_and_redacts_secrets(monkeypatch):
    monkeypatch.delenv("TRACE_LOG_CONTENT", raising=False)
    spans = tracing.enable_memory_sink()
    try:
        with tracing.trace_span(
            "analyst_turn",
            metadata={
                "turn_id": "t-1",
                "openai_api_key": "sk-supersecret1234567890",
                "database_dsn": "postgresql://user:pass@localhost:5432/db",
                "note": "key sk-abcDEF1234567890 leaked",
                "user_message": tracing.sanitize_user_text("How many goals did Messi score?"),
            },
        ) as root:
            with tracing.trace_span("llm_call", as_type="generation", metadata={"model_name": "gpt-6-luna"}):
                assert tracing.current_trace_id() == root.trace_id

        assert len(spans) == 2
        root_attrs = spans[0].attributes
        assert root_attrs["openai_api_key"] == "[REDACTED]"
        assert root_attrs["database_dsn"] == "[REDACTED]"
        assert "[REDACTED]" in root_attrs["note"]
        assert "sk-abcDEF" not in root_attrs["note"]
        assert root_attrs["user_message"].startswith("sha256:")
        assert spans[1].trace_id == spans[0].trace_id
        assert spans[1].duration_ms >= 0.0
    finally:
        tracing.disable_memory_sink()


def test_tracing_fail_open_when_collector_errors(monkeypatch):
    monkeypatch.setenv("ANALYST_TRACING_ENABLED", "true")
    monkeypatch.setenv("ANALYST_TRACING_BACKEND", "langfuse")

    def _boom(*args, **kwargs):
        raise ConnectionError("collector down")

    monkeypatch.setattr(tracing, "_open_langfuse_span", _boom)

    with tracing.trace_span("resilient_turn", metadata={"turn_id": "t-2"}) as span:
        span.update(metadata={"status": "answered"})
        result = "ok"
    assert result == "ok"


def test_classify_sql_error_categories():
    assert tracing.classify_sql_error("SQL syntax error near FROM") == "parse_error"
    assert tracing.classify_sql_error("Forbidden SQL operation: Drop") == "validation_error"
    assert tracing.classify_sql_error("canceling statement due to statement timeout") == "timeout"
    assert tracing.classify_sql_error('column "foo" does not exist') == "binding_error"
    assert tracing.classify_sql_error("permission denied for schema core") == "permission_error"
    assert tracing.classify_sql_error("unexpected failure") == "db_error"
