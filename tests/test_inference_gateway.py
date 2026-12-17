"""Exercise the tactical encoder and cache boundaries without live services."""

import io
import json
from unittest.mock import Mock

from backend.services import inference_gateway as gateway_module
from backend.services.inference_gateway import InferenceGateway


VECTOR = [1.0] + [0.0] * 383


def test_embedding_cache_hit_skips_encoder(monkeypatch):
    cache = Mock()
    cache.get.return_value = json.dumps(VECTOR)
    encoder = Mock()
    monkeypatch.setattr(gateway_module, "urlopen", encoder)
    gateway = InferenceGateway("http://encoder:3001", 500, "test-v1", cache=cache)
    assert gateway.embed("  COUNTER  ").vector == VECTOR
    key = cache.get.call_args.args[0]
    assert key.startswith("embed:test-v1:true:")
    assert len(key.rsplit(":", 1)[1]) == 64
    encoder.assert_not_called()


def test_cache_outage_uses_encoder_with_contract(monkeypatch):
    cache = Mock()
    cache.get.side_effect = cache.set.side_effect = OSError("Valkey unavailable")
    payload = {"embeddings": [VECTOR], "dimension": 384, "model_version": "test-v1"}
    encoder = Mock(return_value=io.BytesIO(json.dumps(payload).encode()))
    monkeypatch.setattr(gateway_module, "urlopen", encoder)
    gateway = InferenceGateway("http://encoder:3001", 500, "test-v1", cache=cache)
    assert gateway.embed(" counter ").vector == VECTOR
    request = encoder.call_args.args[0]
    assert request.full_url == "http://encoder:3001/v1/embed"
    assert json.loads(request.data) == {"texts": ["counter"], "normalize": True, "is_query": True}
    assert encoder.call_args.kwargs["timeout"] == 0.5
    assert cache.set.call_args.kwargs["ex"] == 86400


def test_timeouts_open_circuit_then_half_open_probe_closes_it(monkeypatch):
    now = [0.0]
    gateway = InferenceGateway("http://encoder:3001", 500, "test-v1", clock=lambda: now[0])
    encoder = Mock(side_effect=TimeoutError)
    monkeypatch.setattr(gateway, "_encoder_request", encoder)
    for _ in range(3):
        assert gateway.embed("counter").fts_fallback
    assert gateway.breaker.state == "open"

    now[0] = 29.99
    assert gateway.embed("counter").fts_fallback
    assert encoder.call_count == 3

    def recover(*_args):
        assert gateway.breaker.state == "half_open"
        assert gateway.embed("parallel query").fts_fallback
        return {"dimension": 384, "embeddings": [VECTOR]}

    encoder.side_effect = recover
    now[0] = 30.0
    assert gateway.embed("counter").vector == VECTOR
    assert gateway.breaker.state == "closed"
    assert encoder.call_count == 4


def test_wrong_model_version_falls_back_without_caching(monkeypatch):
    cache = Mock()
    cache.get.return_value = None
    payload = {"embeddings": [VECTOR], "dimension": 384, "model_version": "old-v1"}
    monkeypatch.setattr(gateway_module, "urlopen", Mock(return_value=io.BytesIO(json.dumps(payload).encode())))
    gateway = InferenceGateway("http://encoder:3001", 500, "test-v1", cache=cache)
    assert gateway.embed("counter").fts_fallback
    cache.set.assert_not_called()
