import hashlib
import math
import re
from threading import Lock
from typing import Any

import numpy as np

from .config import Settings
from .contracts import Fault

STOP = set(
    "a the an and in of is for to are on it who where what why which when how do does did with or".split()
)


def words(s: str) -> list[str]:
    return [w[:128] for w in re.findall(r"[^\W_]+", s.casefold()) if w not in STOP]


def dot(a: list[float], b: list[float]) -> float:
    return max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b, strict=True))))


def hash_features(text: str, size: int) -> list[float]:
    """Signed projection of tokens, adjacent pairs and boundary-aware trigrams."""
    vec = np.zeros(size, dtype=np.float32)
    tokens = words(text)

    def add(feature: str, weight: float) -> None:
        h = int.from_bytes(hashlib.blake2s(feature.encode(), digest_size=8).digest(), "big")
        vec[(h >> 1) % size] += weight if h & 1 else -weight

    for i, term in enumerate(tokens):
        add("w" + term, 1)
        if i:
            add("b" + tokens[i - 1] + " " + term, 0.45)
        padded = "^" + term + "$"
        for j in range(len(term)):
            add("g" + padded[j : j + 3], 0.55 / math.sqrt(len(term)))
    return [float(x) for x in vec / max(float(np.linalg.norm(vec)), 1e-9)]


class Encoder:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.model: Any = None
        self.cross: Any = None
        self.lock = Lock()

    def batch(self, texts: list[str]) -> list[list[float]]:
        if self.cfg.embedding == "hash-v1":
            return [hash_features(t, self.cfg.dimensions) for t in texts]
        with self.lock:
            if self.model is None:
                from sentence_transformers import SentenceTransformer

                self.model = SentenceTransformer(
                    self.cfg.embedding, revision=self.cfg.embedding_revision, device=self.cfg.device
                )
            values = self.model.encode(
                texts,
                batch_size=self.cfg.batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            if values.shape[1] != self.cfg.dimensions:
                raise Fault(409, "Embedding dimension mismatch")
            return [[float(x) for x in v] for v in values]

    def rerank(self, query: str, texts: list[str]) -> list[float]:
        with self.lock:
            if self.cross is None:
                from sentence_transformers import CrossEncoder

                self.cross = CrossEncoder(
                    self.cfg.cross_encoder, revision=self.cfg.cross_revision, device=self.cfg.device
                )
            scores = self.cross.predict(
                [(query, t) for t in texts], batch_size=self.cfg.batch_size, show_progress_bar=False
            )
            return [float(n) for n in scores]
