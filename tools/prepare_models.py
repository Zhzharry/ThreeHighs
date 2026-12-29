"""Provision immutable upstream model revisions. No patient data or credentials."""

import argparse
import hashlib
import json
import shutil
import urllib.request
from pathlib import Path

MODELS = Path(__file__).resolve().parents[1] / "backend/storage/models"
SOURCES = {
    "bge": (
        "BAAI/bge-small-zh-v1.5",
        "7999e1d3359715c523056ef9478215996d62a620",
        "config.json tokenizer.json vocab.txt special_tokens_map.json tokenizer_config.json model.safetensors README.md",
    ),
    "pp": (
        "PaddlePaddle/SLANet_plus",
        "bae6e5f8c3c4e7da0c0b7639fdf3228fe76184e2",
        "inference.pdiparams inference.json inference.yml config.json README.md",
    ),
}


def export_encoder(path):
    import numpy as np
    import onnxruntime as ort
    import torch
    from transformers import AutoModel

    class Encoder(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.bert = AutoModel.from_pretrained(
                path,
                local_files_only=True,
                attn_implementation="eager",
                use_safetensors=True,
            )

        def forward(self, ids, mask):
            cls = self.bert(input_ids=ids, attention_mask=mask).last_hidden_state[:, 0]
            return torch.nn.functional.normalize(cls, dim=1)

    model = Encoder().eval()
    x = torch.tensor([[101, 100, 102]])
    axes = {k: {0: "batch", 1: "length"} for k in ("ids", "mask")}
    target = path / "encoder.onnx"
    temporary = path / "encoder.part.onnx"
    with torch.no_grad():
        torch.onnx.export(
            model,
            (x, torch.ones_like(x)),
            str(temporary),
            dynamo=False,
            input_names=["ids", "mask"],
            output_names=["vectors"],
            opset_version=17,
            dynamic_axes={**axes, "vectors": {0: "batch"}},
        )
        session = ort.InferenceSession(
            temporary.read_bytes(), providers=["CPUExecutionProvider"]
        )
        ids = x.repeat(2, 2)
        actual = session.run(
            None, {"ids": ids.numpy(), "mask": np.ones_like(ids.numpy())}
        )[0]
        np.testing.assert_allclose(
            actual, model(ids, torch.ones_like(ids)).numpy(), atol=1e-5
        )
    temporary.replace(target)
    print("BGE ONNX verified", actual.shape)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    hashes = json.loads(
        Path(__file__).with_name("model-sources.sha256.json").read_text("utf8")
    )

    def verify(file, key):
        with file.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != hashes[key]:
                raise ValueError(f"Model integrity check failed: {key}")

    for name, (repo, revision, files) in SOURCES.items():
        path = MODELS / name
        path.mkdir(parents=True, exist_ok=True)
        for f in files.split():
            dest = path / f
            if not dest.exists():
                if args.offline:
                    raise FileNotFoundError(dest)
                temp = path / (f + ".part")
                with (
                    urllib.request.urlopen(
                        f"https://huggingface.co/{repo}/resolve/{revision}/{f}",
                        timeout=120,
                    ) as response,
                    temp.open("wb") as writer,
                ):
                    shutil.copyfileobj(response, writer)
                verify(temp, name + "/" + f)
                temp.replace(dest)
            else:
                verify(dest, name + "/" + f)
    export_encoder(MODELS / "bge")
