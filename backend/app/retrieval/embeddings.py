"""Dense embeddings with BAAI/bge-m3 (MIT): CLS pooling + L2 normalisation, as specified by
the model authors. Local (transformers, CPU by default) or a remote OpenAI-compatible
embeddings endpoint (guarded by ALLOW_REMOTE_MODELS)."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any, Protocol

from app.core.model_access import assert_endpoint_allowed
from app.core.settings import ModelProvider, Settings


class Embedder(Protocol):
    """Turns texts into unit-length vectors."""

    name: str
    dim: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed texts (documents or queries: bge-m3 uses no instruction prefix)."""
        ...

    def count_tokens(self, text: str) -> int:
        """Tokens as the embedding model sees them (used for chunk sizing)."""
        ...


def _require_local_model(path: Any, *, label: str) -> str:
    """Return a validated local model directory path, or raise a clear error."""
    from pathlib import Path

    p = Path(str(path)).expanduser()
    raw = str(path).strip()
    if not raw:
        raise RuntimeError(
            f"{label} local model path is empty. Set the corresponding *_LOCAL_PATH to the "
            f"directory containing the model files (mounted read-only in Docker)."
        )
    if not p.is_dir():
        raise RuntimeError(
            f"{label} local model path does not exist or is not a directory: {p}. "
            f"Ensure the model is present and the Docker volume mount is correct "
            f"(expected a local folder with model files; this path is not downloaded at runtime)."
        )
    return str(p)


class LocalBGEM3:
    """bge-m3 via transformers from a local path (never downloads)."""

    dim = 1024

    def __init__(self, settings: Settings) -> None:
        """Lazy model load; tokenizer loads immediately (cheap) for token counting."""
        from transformers import AutoTokenizer

        cfg = settings.embedding
        self.settings = settings
        self.name = f"bge-m3@{cfg.device.value}"
        model_path = _require_local_model(cfg.local_path, label="Embedding (bge-m3)")
        tok_cls: Any = AutoTokenizer
        self.tokenizer = tok_cls.from_pretrained(model_path, local_files_only=True)
        self._model_path = model_path
        self._model: Any = None
        self._lock = threading.Lock()

    def count_tokens(self, text: str) -> int:
        """Token count without special tokens."""
        return len(self.tokenizer(text, add_special_tokens=False)["input_ids"])

    def _load(self) -> Any:
        import torch
        from transformers import AutoModel

        cfg = self.settings.embedding
        model_cls: Any = AutoModel
        model = model_cls.from_pretrained(self._model_path, local_files_only=True)
        model = model.to(cfg.device.value)
        if cfg.device.value == "cuda":
            model = model.half()
        return model.eval(), torch

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Batched CLS embeddings, L2-normalised."""
        cfg = self.settings.embedding
        with self._lock:
            if self._model is None:
                self._model = self._load()
            model, torch = self._model
            out: list[list[float]] = []
            for i in range(0, len(texts), cfg.batch_size):
                batch = self.tokenizer(
                    list(texts[i : i + cfg.batch_size]),
                    padding=True,
                    truncation=True,
                    max_length=cfg.max_seq_tokens,
                    return_tensors="pt",
                ).to(cfg.device.value)
                with torch.inference_mode():
                    cls = model(**batch).last_hidden_state[:, 0]
                    vecs = torch.nn.functional.normalize(cls, dim=-1)
                out += vecs.float().cpu().tolist()
            return out


class RemoteEmbedder:
    """OpenAI-compatible ``/embeddings`` endpoint (e.g. a hosted bge-m3)."""

    dim = 1024

    def __init__(self, settings: Settings, tokenizer: Any) -> None:
        """Remote calls; token counting still uses the local tokenizer files."""
        from openai import OpenAI

        cfg = settings.embedding
        assert_endpoint_allowed("embedding", cfg.provider, cfg.base_url, settings)
        self.settings, self.tokenizer = settings, tokenizer
        self.name = f"remote:{cfg.model}"
        self._client = OpenAI(
            base_url=cfg.base_url,
            api_key=cfg.api_key.get_secret_value() or "key-supplied-by-network-proxy",
            timeout=cfg.timeout_s,
        )

    def count_tokens(self, text: str) -> int:
        """Token count without special tokens."""
        return len(self.tokenizer(text, add_special_tokens=False)["input_ids"])

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed via the endpoint (re-checks the remote guard)."""
        cfg = self.settings.embedding
        assert_endpoint_allowed("embedding", cfg.provider, cfg.base_url, self.settings)
        resp = self._client.embeddings.create(model=cfg.model, input=list(texts))
        return [d.embedding for d in resp.data]


def build_embedder(settings: Settings) -> Embedder:
    """Embedder selected by ``EMBEDDING_PROVIDER``."""
    local = LocalBGEM3(settings)
    if settings.embedding.provider is ModelProvider.REMOTE or settings.embedding.base_url:
        return RemoteEmbedder(settings, local.tokenizer)
    return local
