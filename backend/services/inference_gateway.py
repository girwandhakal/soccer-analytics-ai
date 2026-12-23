"""Bounded access to the tactical encoder and its optional Valkey cache."""

from asyncio import to_thread
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import logging
from math import isfinite
from threading import Lock
from time import monotonic
from urllib.request import Request, urlopen

from prometheus_client import Counter, Gauge, Histogram

from data.ingestion.db import resolve_env


logger = logging.getLogger(__name__)
SEARCH_REQUESTS = Counter("tactical_search_requests_total", "Tactical searches", ["mode", "status"])
SEARCH_DURATION = Histogram("tactical_search_duration_seconds", "Tactical search latency", ["stage"])
CACHE_OPS = Counter("valkey_cache_ops_total", "Valkey cache lookups and errors", ["cache_type", "outcome"])
CACHE_ERRORS = Counter("valkey_errors_total", "Valkey operation failures")
BREAKER_STATE = Gauge("inference_circuit_breaker_state", "Inference circuit state", ["service"])
BREAKER_STATE.labels("tactical_encoder").set(0)
# Pre-register xpass_scorer so /metrics exposes both breaker series before the first xPass call.
BREAKER_STATE.labels("xpass_scorer").set(0)

EMBEDDING_DIMENSION = 384
EMBED_TTL_S = 86400
SEARCH_TTL_S = 3600
CACHE_TIMEOUT_S = 0.05
CIRCUIT_COOLDOWN_S = 30
_CACHE_FAILURE = object()


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _embedding(value: object) -> list[float]:
    if not isinstance(value, list) or len(value) != EMBEDDING_DIMENSION:
        raise ValueError("Unexpected tactical embedding dimension.")
    if not all(type(item) in (int, float) and isfinite(item) for item in value) or not any(value):
        raise ValueError("Invalid tactical embedding values.")
    return value


@dataclass(frozen=True)
class EmbeddingResult:
    vector: list[float] | None = None

    @property
    def fts_fallback(self) -> bool:
        return self.vector is None


class CircuitBreaker:
    def __init__(self, clock=monotonic, *, service_name: str = "tactical_encoder"):
        self._clock = clock
        self._service_name = service_name
        self._lock = Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._probing = False
        self._generation = 0
        BREAKER_STATE.labels(self._service_name).set(0)

    @property
    def state(self) -> str:
        with self._lock:
            if self._probing:
                return "half_open"
            return "open" if self._opened_at is not None else "closed"

    def acquire(self) -> int | None:
        with self._lock:
            if self._opened_at is not None:
                if self._probing or self._clock() - self._opened_at < CIRCUIT_COOLDOWN_S:
                    return None
                self._probing = True
                BREAKER_STATE.labels(self._service_name).set(2)
            return self._generation

    def finish(self, generation: int, *, success: bool) -> None:
        with self._lock:
            # A late completion from before the circuit opened cannot close it.
            if generation != self._generation:
                return
            if success:
                self._failures = 0
                if self._probing:
                    self._opened_at = None
                    self._probing = False
                    BREAKER_STATE.labels(self._service_name).set(0)
                return
            self._failures += 1
            if self._failures >= 3:
                self._opened_at = self._clock()
                self._probing = False
                self._generation += 1
                BREAKER_STATE.labels(self._service_name).set(1)


class InferenceGateway:
    def __init__(self, encoder_url: str, timeout_ms: int, model_version: str, *, cache=None, clock=monotonic):
        self.encoder_url = encoder_url.rstrip("/")
        self.timeout = timeout_ms / 1000
        self.model_version = model_version
        self.cache = cache
        self.breaker = CircuitBreaker(clock)

    def _cache_call(self, method: str, cache_type: str, *args, **kwargs):
        if self.cache is None:
            return None
        try:
            return getattr(self.cache, method)(*args, **kwargs)
        except Exception:
            # Cache transport and decoding are optional at this service boundary.
            CACHE_OPS.labels(cache_type, "error").inc()
            CACHE_ERRORS.inc()
            return _CACHE_FAILURE

    def cache_get(self, key: str, cache_type: str, decode):
        with SEARCH_DURATION.labels("cache_lookup").time():
            raw = self._cache_call("get", cache_type, key)
            if raw is _CACHE_FAILURE:
                return None
            try:
                value = decode(json.loads(raw)) if raw is not None else None
            except (ValueError, TypeError):
                CACHE_OPS.labels(cache_type, "error").inc()
                CACHE_ERRORS.inc()
                return None
            CACHE_OPS.labels(cache_type, "hit" if raw is not None else "miss").inc()
            return value

    def cache_search_key(self, dataset_revision: str, canonical_request_json: str) -> str:
        return f"seq_search:{dataset_revision}:{self.model_version}:{_digest(canonical_request_json)}"

    def cache_search(self, key: str, payload: dict) -> None:
        self._cache_call("set", "search", key, json.dumps(payload), ex=SEARCH_TTL_S)

    def _encoder_request(self, path: str, body: dict | None = None) -> dict:
        request = Request(
            self.encoder_url + path,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with urlopen(request, timeout=self.timeout) as response:
            payload = json.load(response)
        if not isinstance(payload, dict) or payload.get("model_version") != self.model_version:
            raise ValueError("Tactical encoder model version mismatch.")
        return payload

    def embed(self, text: str, *, is_query: bool = True) -> EmbeddingResult:
        text = text.strip()
        if not 1 <= len(text) <= 2048:
            raise ValueError("Tactical embedding text must contain 1 to 2048 characters.")
        key = f"embed:{self.model_version}:{str(is_query).lower()}:{_digest(text.lower())}"
        cached = self.cache_get(key, "embedding", _embedding)
        if cached is not None:
            return EmbeddingResult(cached)
        permit = self.breaker.acquire()
        if permit is None:
            return EmbeddingResult()

        with SEARCH_DURATION.labels("bentoml_embed").time():
            success = False
            try:
                payload = self._encoder_request(
                    "/v1/embed", {"texts": [text], "is_query": is_query, "normalize": True},
                )
                vectors = payload.get("embeddings")
                if payload.get("dimension") != EMBEDDING_DIMENSION or not isinstance(vectors, list) or len(vectors) != 1:
                    raise ValueError("Unexpected tactical encoder response shape.")
                vector = _embedding(vectors[0])
                success = True
            except (OSError, ValueError):
                return EmbeddingResult()
            finally:
                self.breaker.finish(permit, success=success)

        self._cache_call("set", "embedding", key, json.dumps(vector), ex=EMBED_TTL_S)
        return EmbeddingResult(vector)

    async def embed_async(self, text: str, *, is_query: bool = True) -> EmbeddingResult:
        return await to_thread(self.embed, text, is_query=is_query)

    def readiness(self) -> dict:
        state = self.breaker.state
        ready = False
        try:
            ready = state == "closed" and self._encoder_request("/readyz").get("status") == "ready"
        except (OSError, ValueError):
            pass
        return {
            "valkey": self._cache_call("ping", "readiness") is True,
            "bentoml": ready,
            "circuit_breaker": state,
            "model_version": self.model_version,
        }


@lru_cache(maxsize=1)
def get_inference_gateway() -> InferenceGateway:
    cache = None
    url = resolve_env("VALKEY_URL")
    if url:
        try:
            from redis import Redis
            from redis.backoff import NoBackoff
            from redis.retry import Retry

            cache = Redis.from_url(
                url, socket_connect_timeout=CACHE_TIMEOUT_S, socket_timeout=CACHE_TIMEOUT_S,
                retry=Retry(NoBackoff(), 0),
            )
        except (ImportError, ValueError):
            logger.warning("Valkey cache is unavailable. Check the Redis client and VALKEY_URL.")
    return InferenceGateway(
        resolve_env("BENTOML_ENCODER_URL", "http://127.0.0.1:3001"),
        int(resolve_env("BENTOML_TIMEOUT_MS", "500")),
        resolve_env("TACTICAL_EMBED_MODEL_VERSION", "bge-small-en-v1.5-onnx-v1"),
        cache=cache,
    )
