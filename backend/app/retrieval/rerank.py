"""Cross-encoder reranking with BAAI/bge-reranker-v2-m3 (Apache-2.0), CPU by default.

Scores are ``sigmoid(logit)`` in [0, 1], so the minimum-relevance threshold
(``RETRIEVAL_RERANK_MIN_SCORE``) is comparable across queries.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any, Protocol

from app.core.settings import Settings


class Reranker(Protocol):
    """Scores (query, passage) pairs."""

    name: str

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """Relevance of each passage to ``query`` in [0, 1]."""
        ...


class LocalReranker:
    """bge-reranker-v2-m3 via transformers from a local path (never downloads)."""

    def __init__(self, settings: Settings, max_length: int = 512) -> None:
        """Lazy model load (first call)."""
        self.settings, self.max_length = settings, max_length
        self.name = f"bge-reranker-v2-m3@{settings.reranker.device.value}"
        self._model: Any = None
        self._lock = threading.Lock()

    def _load(self) -> Any:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        from app.retrieval.embeddings import _require_local_model

        cfg = self.settings.reranker
        model_path = _require_local_model(cfg.local_path, label="Reranker (bge-reranker-v2-m3)")
        tok_cls: Any = AutoTokenizer
        model_cls: Any = AutoModelForSequenceClassification
        tok = tok_cls.from_pretrained(model_path, local_files_only=True)
        model = model_cls.from_pretrained(model_path, local_files_only=True)
        model = model.to(cfg.device.value)
        if cfg.fp16 and cfg.device.value == "cuda":
            model = model.half()
        return tok, model.eval(), torch

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """Batched sigmoid scores."""
        if not passages:
            return []
        cfg = self.settings.reranker
        with self._lock:
            if self._model is None:
                self._model = self._load()
            tok, model, torch = self._model
            out: list[float] = []
            for i in range(0, len(passages), cfg.batch_size):
                batch = list(passages[i : i + cfg.batch_size])
                enc = tok(
                    [query] * len(batch),
                    batch,
                    padding=True,
                    truncation="only_second",
                    max_length=self.max_length,
                    return_tensors="pt",
                ).to(cfg.device.value)
                with torch.inference_mode():
                    logits = model(**enc).logits.view(-1).float()
                out += torch.sigmoid(logits).cpu().tolist()
            return out
