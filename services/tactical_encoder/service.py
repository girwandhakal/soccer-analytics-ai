"""BentoML HTTP API and shared offline ONNX inference for tactical narratives."""

import json
import os
from pathlib import Path
from time import perf_counter
from typing import Annotated

from aiohttp import ClientError
import bentoml
from bentoml import metrics
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

if __package__:
    from . import export_onnx as model
else:
    import export_onnx as model


BATCH_SIZE = 32
requests = metrics.Counter("tactical_encoder_requests_total", "Embedding HTTP requests")
batch_size = metrics.Histogram(
    "tactical_encoder_batch_size", "Texts per ONNX call", buckets=(1, 2, 4, 8, 16, 24, 32)
)
inference_time = metrics.Histogram(
    "tactical_encoder_inference_seconds", "Tokenization and ONNX inference time"
)


def normalize_embeddings(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def configured_model_version() -> str:
    version = os.environ.get("TACTICAL_EMBED_MODEL_VERSION", model.MODEL_VERSION)
    if version not in model.SUPPORTED_MODEL_VERSIONS:
        raise ValueError(
            f"Configured encoder version {version!r} is not in {model.SUPPORTED_MODEL_VERSIONS}"
        )
    return version


class OnnxEncoder:
    def __init__(self, directory: Path, expected_version: str | None = None):
        import onnxruntime as ort
        from transformers import AutoTokenizer

        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        manifest_version = manifest.get("model_version")
        if (
            manifest["model_name"] != model.MODEL_NAME
            or manifest["model_revision"] != model.MODEL_REVISION
            or manifest_version not in model.SUPPORTED_MODEL_VERSIONS
            or (expected_version is not None and manifest_version != expected_version)
            or manifest["dimension"] != model.DIMENSION
            or "model.onnx" not in manifest["sha256"]
        ):
            raise ValueError("Unexpected encoder model manifest")
        for filename, digest in manifest["sha256"].items():
            if model.sha256(directory / filename) != digest:
                raise ValueError(f"Encoder artifact checksum mismatch: {filename}")

        self.version = manifest_version
        self.tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        self.session = ort.InferenceSession(
            str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )

    def encode(self, texts: list[str]) -> np.ndarray:
        tokens = self.tokenizer(
            texts, padding=True, truncation=True, max_length=model.MAX_TOKENS, return_tensors="np"
        )
        return self.session.run(
            ["embeddings"], {name: tokens[name] for name in model.INPUT_NAMES}
        )[0]


class EmbedRequest(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    texts: list[Annotated[str, StringConstraints(min_length=1, max_length=2048)]] = Field(
        min_length=1, max_length=64
    )
    is_query: bool = Field(default=False, strict=True)
    normalize: bool = Field(default=True, strict=True)


class EmbedResponse(BaseModel):
    embeddings: list[list[float]]
    dimension: int = model.DIMENSION
    model_name: str = model.MODEL_NAME
    model_version: str = model.MODEL_VERSION
    elapsed_ms: float


class JsonProbes(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        if request.method == "GET" and request.url.path == "/healthz" and response.status_code == 200:
            return JSONResponse({"status": "ok"})
        if request.method == "GET" and request.url.path == "/readyz":
            # Preserve BentoML's readiness status and expose the encoder version to clients.
            if response.status_code == 200:
                return JSONResponse({"status": "ready", "model_version": configured_model_version()})
            return JSONResponse({"status": "warming_up"}, status_code=response.status_code)
        return response


@bentoml.service(name="tactical-encoder-model")
class EncoderModel:
    def __init__(self):
        directory = Path(os.environ.get("TACTICAL_MODEL_DIR", model.DEFAULT_MODEL_DIR))
        expected = configured_model_version()
        self.encoder = OnnxEncoder(directory, expected_version=expected)
        warmup = self.encoder.encode(["tactical encoder warmup"])
        if warmup.shape != (1, model.DIMENSION) or not np.isfinite(warmup).all():
            raise ValueError("Encoder warmup returned invalid embeddings")

    @bentoml.api
    async def version(self) -> str:
        return self.encoder.version

    @bentoml.api(batchable=True, max_batch_size=32, max_latency_ms=40)
    def encode(self, texts: list[str]) -> list[list[float]]:
        return self._infer(texts)

    @bentoml.api
    def encode_batch(self, texts: list[str]) -> list[list[float]]:
        return self._infer(texts)

    def _infer(self, texts: list[str]) -> list[list[float]]:
        batch_size.observe(len(texts))
        with inference_time.time():
            return self.encoder.encode(texts).tolist()


@bentoml.service(name="tactical-encoder")
class TacticalEncoder:
    encoder = bentoml.depends(EncoderModel)

    def __init__(self):
        self.model_version = configured_model_version()

    async def __is_ready__(self) -> bool:
        try:
            return await self.encoder.to_async.version() == self.model_version
        except (bentoml.exceptions.BentoMLException, ClientError, OSError):
            return False

    @bentoml.api(route="/v1/embed", input_spec=EmbedRequest)
    async def embed(self, texts: list[str], is_query: bool = False, normalize: bool = True) -> EmbedResponse:
        requests.inc()
        started = perf_counter()
        if is_query:
            texts = [model.QUERY_PREFIX + text for text in texts]

        if len(texts) == 1:
            embeddings = await self.encoder.to_async.encode(texts)
        else:
            # Pre-batched requests use the same kernel without the online queue deadline.
            embeddings = []
            for offset in range(0, len(texts), BATCH_SIZE):
                embeddings.extend(await self.encoder.to_async.encode_batch(texts[offset:offset + BATCH_SIZE]))
        vectors = np.asarray(embeddings, dtype=np.float32)
        if normalize:
            vectors = normalize_embeddings(vectors)
        return EmbedResponse(
            embeddings=vectors.tolist(),
            model_version=self.model_version,
            elapsed_ms=(perf_counter() - started) * 1000,
        )


TacticalEncoder.add_asgi_middleware(JsonProbes)
