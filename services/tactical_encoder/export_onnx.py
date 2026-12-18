"""Export the pinned BGE encoder with dynamic batch and token axes."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
MODEL_VERSION = "bge-small-en-v1.5-onnx-v1"
DIMENSION = 384
MAX_TOKENS = 512
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
INPUT_NAMES = ("input_ids", "attention_mask", "token_type_ids")
DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "artifacts"


def sha256(path: Path) -> str:
    with path.open("rb") as artifact:
        return file_digest(artifact, "sha256").hexdigest()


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
        "sha256": {path.name: sha256(path) for path in sorted([*files, onnx_path])},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL_DIR)
    export_model(parser.parse_args().output)
