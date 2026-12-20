"""Bounded HTTP gateway for the live BentoML xPass scoring service."""

from __future__ import annotations

from functools import lru_cache
import json
import math
from urllib.request import Request, urlopen

from prometheus_client import Counter, Histogram

from backend.services.inference_gateway import CircuitBreaker
from data.ingestion.db import resolve_env

XPASS_REQUESTS = Counter("xpass_gateway_requests_total", "xPass gateway requests", ["status"])
XPASS_DURATION = Histogram("xpass_gateway_duration_seconds", "xPass gateway latency")


class XPassUnavailable(RuntimeError):
    """Raised when the xPass BentoML scorer is unavailable or circuit is open."""


class XPassGateway:
    def __init__(self, scorer_url: str, timeout_ms: int = 500, *, expected_alias: str = "champion", clock=None):
        self.scorer_url = scorer_url.rstrip("/")
        self.timeout = timeout_ms / 1000.0
        self.expected_alias = expected_alias
        self.breaker = (
            CircuitBreaker(clock, service_name="xpass_scorer")
            if clock is not None
            else CircuitBreaker(service_name="xpass_scorer")
        )

    def _request(self, path: str, body: dict | None = None) -> dict:
        req = Request(
            self.scorer_url + path,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers={"Content-Type": "application/json"},
            method="POST" if body is not None else "GET",
        )
        with urlopen(req, timeout=self.timeout) as response:
            payload = json.load(response)
        if not isinstance(payload, dict):
            raise ValueError("Unexpected xPass scorer response payload.")
        return payload

    def _validate_alias(self, payload: dict) -> None:
        alias = payload.get("model_alias")
        if self.expected_alias and alias != self.expected_alias:
            raise ValueError(
                f"xPass scorer model alias mismatch: expected {self.expected_alias!r}, got {alias!r}."
            )

    def predict(self, body: dict) -> dict:
        permit = self.breaker.acquire()
        if permit is None:
            XPASS_REQUESTS.labels("circuit_open").inc()
            raise XPassUnavailable("xPass scorer circuit breaker is open.")
        with XPASS_DURATION.time():
            success = False
            try:
                payload = self._request("/v1/predict", body)
                self._validate_alias(payload)
                prob = payload.get("probability")
                if type(prob) not in (int, float) or not math.isfinite(prob) or not (0.0 <= float(prob) <= 1.0):
                    raise ValueError("Invalid xPass probability returned by scorer.")
                success = True
                XPASS_REQUESTS.labels("ok").inc()
                return payload
            except (OSError, ValueError) as exc:
                XPASS_REQUESTS.labels("error").inc()
                raise XPassUnavailable("xPass scorer unavailable.") from exc
            finally:
                self.breaker.finish(permit, success=success)

    def readiness(self) -> dict:
        state = self.breaker.state
        ready = False
        meta: dict = {}
        try:
            payload = self._request("/readyz")
            self._validate_alias(payload)
            ready = state == "closed" and payload.get("status") == "ready"
            meta = payload
        except (OSError, ValueError):
            pass
        return {
            "ready": ready,
            "circuit_breaker": state,
            "model_version": meta.get("model_version"),
            "model_alias": meta.get("model_alias"),
            "mlflow_run_id": meta.get("mlflow_run_id"),
        }


@lru_cache(maxsize=1)
def get_xpass_gateway() -> XPassGateway:
    return XPassGateway(
        resolve_env("XPASS_SCORER_URL", "http://127.0.0.1:3003"),
        int(resolve_env("XPASS_TIMEOUT_MS", "500")),
        expected_alias=resolve_env("XPASS_MODEL_ALIAS", "champion"),
    )
