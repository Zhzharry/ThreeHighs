"""Isolated PaddleOCR SLANet_plus CPU worker. Input is a page crop over stdin only."""

import json
import os
import sys
from pathlib import Path


def infer(image):
    import numpy as np
    import paddle.inference as pi
    import yaml

    root = Path(__file__).resolve().parents[2] / "storage/models/pp"
    os.chdir(root)  # child process only; Paddle on Windows requires ASCII model paths
    config = pi.Config("inference.json", "inference.pdiparams")
    config.disable_gpu()
    config.disable_mkldnn()
    config.disable_glog_info()
    config.set_cpu_math_library_num_threads(2)
    engine = pi.create_predictor(config)
    vocab = yaml.safe_load((root / "inference.yml").read_text("utf8"))["PostProcess"][
        "character_dict"
    ]
    if "<td></td>" not in vocab:
        vocab.append("<td></td>")
    if "<td>" in vocab:
        vocab.remove("<td>")
    vocab = ["sos", *vocab, "eos"]
    # PaddleOCR table resize -> BGR normalization -> bottom/right zero padding.
    scale = 488 / max(image.size)
    w, h = [max(1, int(v * scale)) for v in image.size]
    rgb = np.asarray(image.resize((w, h))).astype("float32")
    x = np.zeros((488, 488, 3), dtype="float32")
    x[:h, :w] = (rgb[:, :, ::-1] / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    engine.get_input_handle(engine.get_input_names()[0]).copy_from_cpu(
        x.transpose(2, 0, 1)[None].copy()
    )
    engine.run()
    outputs = [
        engine.get_output_handle(n).copy_to_cpu()[0] for n in engine.get_output_names()
    ]
    coords = next(a for a in outputs if a.shape[-1] == 8)
    probs = next(a for a in outputs if a.shape[-1] == len(vocab))
    rows = []
    for box, p in zip(coords, probs):
        tag = vocab[p.argmax()]
        if tag == "eos":
            break
        if tag == "<tr>":
            rows.append([])
        if tag.startswith("<td") and rows:
            # SLANet_plus uses normalized coordinates in the padded image.
            rows[-1].append([round(float(v), 5) for v in box])
    return rows


if __name__ == "__main__":
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(sys.stdin.buffer.read())) as image:
        print(json.dumps(infer(image.convert("RGB"))))
