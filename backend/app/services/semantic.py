"""BGE small zh v1.5 (FlagEmbedding) and Chroma. Only public intent anchors enter Chroma."""

import logging
import os
from functools import lru_cache
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parents[2] / "storage/models/bge"
LOCK = Lock()
INTENTS = {
    "血压": ["我的高压低压各是多少", "量血压的结果", "血压计读数"],
    "空腹血糖": ["早上没吃东西之前测的血糖", "空着肚子测的糖值", "早餐前的血糖记录"],
    "餐后血糖": ["吃完饭之后测的血糖", "饭后两小时糖值"],
    "体重": [
        "上秤称出来多少公斤",
        "最近我有多重",
        "我的体重记录",
        "我现在有多少公斤了",
        "我上次称了多少斤",
        "站在秤上我有多重",
    ],
    "运动": ["我最近去健身房练了什么", "锻炼时做过哪些动作", "上一次力量训练"],
    "报告": ["体检单上有哪些指标", "化验结果", "我的检验单数据"],
    "血脂": ["胆固醇和甘油三酯测量", "血脂检查结果"],
    "饮食": ["我这几天都吃了些什么", "最近记下的三餐", "我的饮食记录"],
}


class Encoder:
    def __init__(self):
        import chromadb
        import onnxruntime as ort
        from chromadb.config import Settings
        from tokenizers import Tokenizer

        self.tok = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
        self.tok.enable_truncation(max_length=128)
        self.tok.enable_padding(pad_id=0, pad_token="[PAD]")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(
            str(ROOT / "encoder.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.client = chromadb.EphemeralClient(
            settings=Settings(anonymized_telemetry=False)
        )
        self.collection = self.client.get_or_create_collection(
            "threehighs_public_v21",
            embedding_function=None,
            metadata={"hnsw:space": "cosine"},
        )
        phrases = [
            (topic, line) for topic, examples in INTENTS.items() for line in examples
        ]
        self.collection.upsert(
            ids=[str(i) for i in range(len(phrases))],
            embeddings=self.encode([p[1] for p in phrases]).tolist(),
            metadatas=[{"topic": p[0]} for p in phrases],
        )

    def encode(self, texts):
        import numpy as np

        tokens = self.tok.encode_batch(texts)
        return self.session.run(
            None,
            {
                "ids": np.asarray([t.ids for t in tokens], dtype=np.int64),
                "mask": np.asarray([t.attention_mask for t in tokens], dtype=np.int64),
            },
        )[0]

    def search(self, text):
        vec = self.encode(["为这个句子生成表示以用于检索相关文章：" + text])[0]
        # No query text or personal evidence is written to the collection.
        hits = self.collection.query(
            query_embeddings=[vec.tolist()],
            n_results=1,
            include=["distances", "metadatas"],
        )
        return vec, hits["metadatas"][0][0]["topic"], 1 - hits["distances"][0][0]


@lru_cache(maxsize=1)
def encoder():
    return Encoder()


def intent(text):
    if (
        os.getenv("ENABLE_SEMANTIC", "1") == "0"
        or not (ROOT / "encoder.onnx").is_file()
    ):
        return None
    try:
        with LOCK:
            return encoder().search(text)
    except Exception as exc:  # noqa: BLE001 - isolate optional native engines
        logging.getLogger(__name__).warning(
            "Semantic lookup unavailable (%s)", type(exc).__name__
        )
        return None


def rerank(vector, rows):
    # Fuse reciprocal ranks. Only already-authorized, lexically relevant rows qualify.
    if len(rows) < 2:
        return rows
    try:
        with LOCK:
            matrix = encoder().encode([row.keywords[:200] for row in rows[:16]])
        order = (matrix @ vector).argsort()[::-1].tolist()
        return [
            rows[i]
            for i in sorted(
                range(len(order)),
                key=lambda i: 1 / (4 + i) + 0.75 / (4 + order.index(i)),
                reverse=True,
            )
        ]
    except Exception:  # noqa: BLE001 - preserve original lexical order
        return rows
