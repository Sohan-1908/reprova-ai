"""Local embedding and reranking models, run on the CPU with ONNX Runtime.

Files are pinned to a revision, downloaded once from Hugging Face and kept in storage/models.
"""

import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.core.config import get_settings

os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

BATCH = 16
MAX_TOKENS = 512


@dataclass(frozen=True)
class ModelFiles:
    repo: str
    revision: str


EMBEDDER = ModelFiles("BAAI/bge-small-en-v1.5", "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a")
RERANKER = ModelFiles(
    "cross-encoder/ms-marco-MiniLM-L6-v2", "233902d25c440f23af6f7d6e94d2946bac0bee0a"
)
# The embedding model was trained with this in front of questions, but not of passages.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def _path(model: ModelFiles, name: str) -> Path:
    from huggingface_hub import hf_hub_download

    folder = get_settings().models_dir / model.repo.replace("/", "--")
    if (folder / name).is_file():  # already here: do not contact Hugging Face
        return folder / name
    return Path(hf_hub_download(model.repo, name, revision=model.revision, local_dir=folder))


def download() -> None:
    """Fetch every model, so that a paper marked ready can be asked about right away."""
    names = ("tokenizer.json", "onnx/model.onnx")
    with ThreadPoolExecutor() as pool:
        for path in [pool.submit(_path, m, n) for m in (EMBEDDER, RERANKER) for n in names]:
            path.result()


@lru_cache
def _load(model: ModelFiles):
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(_path(model, "tokenizer.json")).compile()
    options = ort.SessionOptions()
    options.intra_op_num_threads = max(1, (os.cpu_count() or 2) // 2)
    session = ort.InferenceSession(
        str(_path(model, "onnx/model.onnx")), options, providers=["CPUExecutionProvider"]
    )
    return tokenizer, session, {item.name for item in session.get_inputs()}


def _run(model: ModelFiles, inputs: Sequence[str | tuple[str, str]]) -> np.ndarray:
    from tokenizers import Padding, Truncation

    tokenizer, session, names = _load(model)
    # Similar lengths go together, so that short texts are not padded to the longest one.
    order = sorted(range(len(inputs)), key=lambda i: len("".join(inputs[i])))
    outputs: list[np.ndarray | None] = [None] * len(inputs)
    for start in range(0, len(order), BATCH):
        batch = order[start : start + BATCH]
        encoded = tokenizer.encode_batch(
            [inputs[i] for i in batch], padding=Padding(), truncation=Truncation(MAX_TOKENS)
        )
        feed = {
            "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in encoded], dtype=np.int64),
        }
        result = session.run(None, {k: v for k, v in feed.items() if k in names})[0]
        for row, index in enumerate(batch):
            # The embedder returns a vector per token, of which the first stands for the text.
            outputs[index] = result[row, 0]
    return np.array(outputs)


def _embed(texts: Sequence[str]) -> np.ndarray:
    vectors = _run(EMBEDDER, texts)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def embed_passages(texts: Sequence[str]) -> list[np.ndarray]:
    return list(_embed(texts)) if texts else []


def embed_query(text: str) -> np.ndarray:
    return _embed([QUERY_PREFIX + text])[0]


def rerank(query: str, texts: Sequence[str]) -> list[float]:
    """Relevance of each text to the query. Only the order is meaningful."""
    return [float(s) for s in _run(RERANKER, [(query, t) for t in texts])] if texts else []
