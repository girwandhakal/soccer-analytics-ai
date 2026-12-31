"""Export the pinned BGE encoder with dynamic batch and token axes."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil
import tempfile

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
MODEL_VERSION = "bge-small-en-v1.5-onnx-v1"
INT8_MODEL_VERSION = "bge-small-en-v1.5-onnx-int8-v1"
SUPPORTED_MODEL_VERSIONS = (MODEL_VERSION, INT8_MODEL_VERSION)
DIMENSION = 384
MAX_TOKENS = 512
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
INPUT_NAMES = ("input_ids", "attention_mask", "token_type_ids")
DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "artifacts"


def sha256(path: Path) -> str:
    with path.open("rb") as artifact:
        return file_digest(artifact, "sha256").hexdigest()


def verify_manifest(directory: Path, expected_version: str | None = None) -> dict:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (
        manifest.get("model_name") != MODEL_NAME
        or manifest.get("model_revision") != MODEL_REVISION
        or manifest.get("dimension") != DIMENSION
        or "model.onnx" not in manifest.get("sha256", {})
    ):
        raise ValueError("Unexpected encoder model manifest")
    if expected_version is not None and manifest.get("model_version") != expected_version:
        raise ValueError(
            f"Encoder manifest version {manifest.get('model_version')!r} != {expected_version!r}"
        )
    if manifest.get("model_version") not in SUPPORTED_MODEL_VERSIONS:
        raise ValueError(f"Unsupported encoder model version: {manifest.get('model_version')!r}")
    for filename, digest in manifest["sha256"].items():
        if sha256(directory / filename) != digest:
            raise ValueError(f"Encoder artifact checksum mismatch: {filename}")
    return manifest


def export_model(output: Path) -> None:
    import torch
    from transformers import AutoModel, AutoTokenizer

    class ClsEncoder(torch.nn.Module):
        def __init__(self, model):
            super().__init__()
            self.model = model

        def forward(self, input_ids, attention_mask, token_type_ids):
            return self.model(input_ids, attention_mask, token_type_ids).last_hidden_state[:, 0]

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, revision=MODEL_REVISION)
    model = AutoModel.from_pretrained(
        MODEL_NAME, revision=MODEL_REVISION, attn_implementation="eager"
    ).eval()
    tokens = tokenizer(["a through ball", "a fast break down the wing"], padding=True, return_tensors="pt")
    output.mkdir(parents=True, exist_ok=True)
    files = [Path(name) for name in tokenizer.save_pretrained(output) if Path(name).is_file()]
    onnx_path = output / "model.onnx"
    with torch.inference_mode():
        torch.onnx.export(
            ClsEncoder(model).eval(),
            tuple(tokens[name] for name in INPUT_NAMES),
            onnx_path,
            input_names=list(INPUT_NAMES),
            output_names=["embeddings"],
            dynamic_axes={
                **{name: {0: "batch", 1: "tokens"} for name in INPUT_NAMES},
                "embeddings": {0: "batch"},
            },
            opset_version=17,
            dynamo=False,
        )
    manifest = {
        "model_name": MODEL_NAME,
        "model_revision": MODEL_REVISION,
        "model_version": MODEL_VERSION,
        "dimension": DIMENSION,
        "quantization": "fp32",
        "sha256": {path.name: sha256(path) for path in sorted([*files, onnx_path])},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def quantize_model(fp32_dir: Path, output: Path) -> None:
    from onnxruntime.quantization import QuantType, quantize_dynamic

    fp32_manifest = verify_manifest(fp32_dir, expected_version=MODEL_VERSION)
    output.mkdir(parents=True, exist_ok=True)

    copied_files: list[Path] = []
    for filename in sorted(fp32_manifest["sha256"]):
        if filename == "model.onnx":
            continue
        dst = output / filename
        shutil.copy2(fp32_dir / filename, dst)
        copied_files.append(dst)

    onnx_path = output / "model.onnx"
    quantize_dynamic(
        model_input=str(fp32_dir / "model.onnx"),
        model_output=str(onnx_path),
        weight_type=QuantType.QInt8,
    )
    manifest = {
        "model_name": MODEL_NAME,
        "model_revision": MODEL_REVISION,
        "model_version": INT8_MODEL_VERSION,
        "dimension": DIMENSION,
        "quantization": "dynamic_int8",
        "sha256": {path.name: sha256(path) for path in sorted([*copied_files, onnx_path])},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--quantize", choices=("none", "int8"), default="none")
    parser.add_argument(
        "--fp32-dir",
        type=Path,
        help="Optional existing verified FP32 export directory to quantize without re-exporting",
    )
    args = parser.parse_args()
    if args.quantize == "none":
        export_model(args.output)
    elif args.fp32_dir is not None:
        quantize_model(args.fp32_dir, args.output)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            fp32_tmp = Path(tmp)
            export_model(fp32_tmp)
            quantize_model(fp32_tmp, args.output)
