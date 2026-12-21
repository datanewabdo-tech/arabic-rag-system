"""Application settings.

All configuration comes from environment variables (optionally a ``.env`` file) and is
validated here with Pydantic Settings. Business logic must read values from
:func:`get_settings` and never hard-code model names, URLs, paths or thresholds.

Settings are grouped; each group reads variables with its own prefix, e.g. ``LLM_MODEL``
or ``EMBEDDING_DEVICE``. Top-level settings have no prefix (``ALLOW_REMOTE_MODELS``).
See ``.env.example`` for every variable with documentation.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_FILE = ".env"


class ModelProvider(StrEnum):
    """Where a model runs.

    ``local``: on-premise (vLLM container, in-process CPU model, or a service on the
    private network). ``remote``: a hosted API reached over the internet; allowed only
    when ``ALLOW_REMOTE_MODELS=true`` and only for synthetic/public data.
    """

    LOCAL = "local"
    REMOTE = "remote"


class Device(StrEnum):
    """Compute device for in-process models."""

    CPU = "cpu"
    CUDA = "cuda"


def _base_config(prefix: str) -> SettingsConfigDict:
    return SettingsConfigDict(
        env_prefix=prefix,
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


def _split_csv(value: object) -> object:
    """Allow list settings to be written as ``a,b,c`` in env files."""
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class _EndpointSettings(BaseSettings):
    """Common fields for a model that may run locally or behind an HTTP endpoint.

    ``base_url`` is required for the ``remote`` provider and for ``local`` models that are
    served over HTTP (e.g. vLLM). In-process local models (CPU embeddings) leave it empty.
    """

    provider: ModelProvider = ModelProvider.LOCAL
    model: str = ""
    base_url: str = ""
    api_key: SecretStr = SecretStr("")
    timeout_s: float = Field(default=60.0, gt=0)
    # Hosted endpoints (free tiers): pacing, backoff on 429/5xx, reasoning budget.
    requests_per_minute: int = Field(default=0, ge=0)  # 0 = no pacing (local vLLM)
    max_retries_429: int = Field(default=5, ge=0)
    max_backoff_s: float = Field(default=60.0, gt=0)
    # Extra output tokens for models that always reason before answering (stripped).
    thinking_tokens: int = Field(default=0, ge=0)
    # Qwen-style chat_template_kwargs; vLLM accepts them, Google's endpoint returns 400.
    send_template_kwargs: bool = True
    disable_thinking: bool = False  # send enable_thinking=false (Qwen3-style models)
    # vLLM repetition penalty for answer generation only (list answers loop without it).
    answer_repetition_penalty: float = Field(default=1.08, ge=1.0, le=2.0)
    # Stop calling after this many consecutive failures (or at once on 401/402/403/quota).
    breaker_failures: int = Field(default=3, ge=1)
    breaker_reset_s: int = Field(default=900, ge=0)

    @model_validator(mode="after")
    def _remote_needs_url(self) -> _EndpointSettings:
        if self.provider is ModelProvider.REMOTE and not self.base_url:
            raise ValueError("provider=remote requires a base_url")
        return self


class LLMSettings(_EndpointSettings):
    """Generation LLM. Always called through the OpenAI-compatible client wrapper."""

    model_config = _base_config("LLM_")

    base_url: str = "http://vllm:8000/v1"
    model: str = "UNSET-choose-in-phase-4"
    max_context_tokens: int = Field(default=8192, gt=0)
    max_output_tokens: int = Field(default=1024, gt=0)
    temperature: float = Field(default=0.1, ge=0.0, le=0.2)
    # Optional: record what is actually being served, so evaluation reports can state it.
    serving_provider_label: str = ""
    quantization_label: str = ""


class EmbeddingSettings(_EndpointSettings):
    """Dense + sparse embedding model (bge-m3 by default)."""

    model_config = _base_config("EMBEDDING_")

    model: str = "BAAI/bge-m3"
    local_path: Path = Path("./models/embedding/bge-m3")
    device: Device = Device.CPU
    batch_size: int = Field(default=16, gt=0)
    max_seq_tokens: int = Field(default=1024, gt=0)


class RerankerSettings(_EndpointSettings):
    """Cross-encoder reranker."""

    model_config = _base_config("RERANKER_")

    model: str = "BAAI/bge-reranker-v2-m3"
    local_path: Path = Path("./models/reranker/bge-reranker-v2-m3")
    device: Device = Device.CPU
    batch_size: int = Field(default=16, gt=0)
    # half precision when the device is cuda (ignored on CPU); halves VRAM and time
    fp16: bool = True


class OCRSettings(_EndpointSettings):
    """Arabic OCR backend (pluggable)."""

    model_config = _base_config("OCR_")

    # tesseract | nuqta | rapidocr. Default chosen by the Phase 2 OCR benchmark.
    backend: Literal["tesseract", "nuqta", "rapidocr"] = "nuqta"
    model: str = "SalahALHaismawi/Nuqta-Arabic-OCR-0.8B"  # for VLM-based OCR backends
    local_path: Path = Path("./models/ocr/nuqta-arabic-ocr-0.8b")
    device: Device = Device.CPU
    render_dpi: int = Field(default=300, ge=72, le=600)
    max_new_tokens: int = Field(default=2048, gt=0)
    max_pixels: int = Field(default=2_400_000, gt=0)  # model-card recommended input size
    dtype: Literal["auto", "bfloat16", "float32"] = "float32"  # precision the CER was measured in
    tesseract_langs: str = "ara+eng"
    tesseract_psm: int = Field(default=6, ge=0, le=13)
    timeout_s: float = Field(default=600.0, gt=0)


class VLMSettings(_EndpointSettings):
    """Vision-language model used to describe charts and diagrams."""

    model_config = _base_config("VLM_")

    model: str = "Qwen/Qwen3-VL-4B-Instruct"
    local_path: Path = Path("./models/vlm/qwen3-vl-4b-instruct")
    dtype: Literal["auto", "bfloat16", "float32"] = "bfloat16"  # 4B fp32 does not fit 15 GB dev RAM
    device: Device = Device.CPU
    enabled: bool = True
    max_new_tokens: int = Field(default=512, gt=0)
    max_pixels: int = Field(default=1_000_000, gt=0)
    # Describe an image when OCR finds fewer words than this (charts, diagrams, photos).
    describe_below_words: int = Field(default=25, ge=0)
    timeout_s: float = Field(default=600.0, gt=0)


class EnrichmentSettings(_EndpointSettings):
    """LLM used at ingestion for chunk context and document summaries (§5.1 step 11, §5.2).

    Development (owner decision, synthetic data only): a hosted OpenAI-compatible API (Hugging
    Face Inference). Production: the local vLLM. Outputs are cached by model + prompt version
    + input hash; failures never stop ingestion (chunks are marked instead).
    """

    model_config = _base_config("ENRICH_")

    enabled: bool = True
    base_url: str = "http://vllm:8000/v1"
    model: str = "UNSET-choose-in-phase-4"
    max_parent_chars: int = Field(default=6000, gt=0)
    max_document_chars: int = Field(default=24000, gt=0)
    section_summary_min_units: int = Field(default=10, ge=1)
    disable_thinking: bool = True  # Qwen3-style chat_template_kwargs


class DatabaseSettings(BaseSettings):
    """PostgreSQL connection."""

    model_config = _base_config("POSTGRES_")

    host: str = "localhost"
    port: int = 5432
    db: str = "rag"
    user: str = "rag"
    password: SecretStr = SecretStr("")

    @property
    def url(self) -> str:
        """SQLAlchemy URL (psycopg 3 driver)."""
        pw = self.password.get_secret_value()
        return f"postgresql+psycopg://{self.user}:{pw}@{self.host}:{self.port}/{self.db}"


class QdrantSettings(BaseSettings):
    """Vector store."""

    model_config = _base_config("QDRANT_")

    url: str = "http://localhost:6333"
    api_key: SecretStr = SecretStr("")
    collection_alias: str = "chunks"
    # Physical collection behind the alias; reembed_all creates a new one and moves the alias.
    collection: str = "chunks_bge-m3_v1"
    bm25_avg_len: float = Field(default=145.0, gt=0)  # avg child-chunk length in tokens


class ChunkingSettings(BaseSettings):
    """Sentence-aware chunking parameters (section 5.2)."""

    model_config = _base_config("CHUNK_")

    target_tokens: int = Field(default=400, gt=0)
    overlap_sentences: int = Field(default=1, ge=0, le=5)
    parent_tokens: int = Field(default=1500, gt=0)

    @model_validator(mode="after")
    def _parent_bigger(self) -> ChunkingSettings:
        if self.parent_tokens < self.target_tokens:
            raise ValueError("CHUNK_PARENT_TOKENS must be >= CHUNK_TARGET_TOKENS")
        return self


class ParsingSettings(BaseSettings):
    """Document parsing and format normalisation (CLAUDE.md §5)."""

    model_config = _base_config("PARSING_")

    libreoffice_bin: str = "soffice"
    libreoffice_timeout_s: int = Field(default=180, gt=0)
    docling_artifacts_path: Path = Path("./models/docling")
    # PDF text layer for Docling: "pypdfium2" (better Arabic ligatures in tests) or
    # "docling_parse". The other one is used as the second extractor.
    pdf_primary_backend: Literal["pypdfium2", "docling_parse"] = "pypdfium2"
    pdf_render_dpi: int = Field(default=200, ge=72, le=600)
    docx_page_mapping: bool = True  # render accepted .docx to PDF to approximate pages
    max_file_mb: int = Field(default=200, gt=0)
    text_paragraph_max_lines: int = Field(default=40, gt=0)


class RenderSettings(BaseSettings):
    """Page images for Office formats (Word, PowerPoint, legacy, OpenDocument).

    They are rendered to PDF with LibreOffice and every chunk is mapped to its page, so
    citations open the page image with the passage highlighted.
    """

    model_config = _base_config("RENDER_")

    office_enabled: bool = True
    dpi: int = Field(default=110, ge=50, le=300)


class QualitySettings(BaseSettings):
    """Extraction quality thresholds (CLAUDE.md §5.1 step 5). Calibrated with CER reports."""

    model_config = _base_config("QUALITY_")

    min_score: float = Field(default=0.75, ge=0.0, le=1.0)
    min_chars_per_page: int = Field(default=30, ge=0)
    # Corrupted Arabic text-layer guard (opt-in): flags dotless/rasm glyphs or
    # split/isolated Arabic tokens that pass the lexical score but are unreadable.
    arabic_corruption_guard: bool = False
    arabic_corruption_min_chars: int = Field(default=80, ge=0)
    arabic_corruption_max_dotless_pct: float = Field(default=2.0, ge=0)
    arabic_corruption_max_persian_pct: float = Field(default=2.0, ge=0)
    arabic_corruption_max_single_token_pct: float = Field(default=30.0, ge=0, le=100)
    arabic_corruption_max_short_token_pct: float = Field(default=45.0, ge=0, le=100)
    arabic_corruption_max_tokens_per_100_chars: float = Field(default=28.0, ge=0)


class RetrievalSettings(BaseSettings):
    """Hybrid retrieval and rerank parameters (section 7)."""

    model_config = _base_config("RETRIEVAL_")

    # candidates fused by RRF and sent to the reranker (rerank cost grows linearly).
    # Phase 3 was measured at 30; 20 is the latency default (GPU_REMEASURE #17).
    candidates: int = Field(default=20, gt=0)
    rerank_top_k: int = Field(default=6, gt=0)
    # Extra passages for list/table/"all cases between years" questions, which need more
    # rows in context than a single-fact lookup. Other routes keep their own top_k.
    list_question_top_k: int = Field(default=12, gt=0)
    # Domain aliases applied to the query before retrieval, JSON, e.g.
    # {"قوة القدس": "فيلق القدس"} when documents use a different name for an entity.
    query_aliases: dict[str, str] = Field(default_factory=dict)
    # Calibrated in Phase 3 on the synthetic eval set (eval/reports/phase3_summary.md):
    # keeps 99/102 answerable questions and drops 12/15 must-refuse ones. Re-calibrate
    # on the GPU server and on real documents (docs/GPU_REMEASURE.md #16).
    rerank_min_score: float = Field(default=0.22, ge=0.0, le=1.0)
    # Further hits (after the best one passed rerank_min_score) are kept down to this score
    # (Phase 4: compare / conflicting-source questions lost their second source at 0.22).
    rerank_keep_score: float = Field(default=0.01, ge=0.0, le=1.0)
    rrf_k: int = Field(default=60, gt=0)
    cross_lingual_expansion: bool = True
    #: Lower acceptance floor for cross-lingual hits only (query language != passage
    #: language) when the translated query ranks the same passage in its top 3.
    #: Measured on the live corpus (2026-12-14): correct Arabic->English table
    #: evidence scores 0.01-0.09 with bge-reranker-v2-m3 while wrong same-language
    #: hits score 0.4-0.99; the single 0.22 gate rejected the correct passages.
    cross_lingual_min_score: float = Field(default=0.05, ge=0.0, le=1.0)
    # needs_review documents are excluded from retrieval unless an operator opts in
    # (their extraction is known to be unreliable).
    include_needs_review: bool = False
    # candidates re-scored against the translated query when the best score is below
    # rerank_min_score (0 disables the rescue)
    cross_lingual_rescore: int = Field(default=10, ge=0)
    verification_enabled: bool = False


class ConcurrencySettings(BaseSettings):
    """Chat concurrency limiter and ingestion throttling."""

    model_config = _base_config("CONCURRENCY_")

    chat_max_inflight: int = Field(default=2, gt=0)
    chat_queue_max: int = Field(default=8, gt=0)
    ingest_pause_when_chat_inflight_over: int = Field(default=2, ge=0)
    night_mode_enabled: bool = False
    night_window: str = "22:00-06:00"


class AuthSettings(BaseSettings):
    """Authentication and password policy."""

    model_config = _base_config("AUTH_")

    jwt_secret: SecretStr = SecretStr("")
    access_token_minutes: int = Field(default=30, gt=0)
    refresh_token_days: int = Field(default=7, gt=0)
    # sign-out after this long without any request (0 disables the idle check)
    idle_timeout_minutes: int = Field(default=30, ge=0)
    # Secure cookies need HTTPS (browsers also accept them on http://localhost). Only turn
    # this off for automated tests over plain HTTP.
    cookie_secure: bool = True
    lockout_threshold: int = Field(default=5, gt=0)
    lockout_minutes: int = Field(default=15, gt=0)
    password_min_length: int = Field(default=12, ge=8)
    password_require_classes: int = Field(default=3, ge=1, le=4)


class Settings(BaseSettings):
    """Root settings object. Obtain via :func:`get_settings`."""

    model_config = _base_config("")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True

    # Data-protection switch: must be true for ANY call to a remote model endpoint.
    allow_remote_models: bool = False
    # Hostnames on the private network that count as local (e.g. an on-prem DNS name).
    local_model_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)

    redis_url: str = "redis://localhost:6379/0"
    storage_root: Path = Path("./data/storage")
    duckdb_path: Path = Path("./data/tables.duckdb")
    prompts_dir: Path = Path(__file__).resolve().parent.parent / "prompts"

    history_turns: int = Field(default=6, ge=0)
    default_document_roles: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["chat_user"]
    )
    digit_style: Literal["western", "arabic_indic"] = "western"
    ui_default_language: Literal["ar", "en"] = "ar"
    # SSB vessel/identifier inventory: rows per answer page and the inline cap.
    ssb_inventory_page_size: int = Field(default=20, gt=0)
    ssb_inventory_max_rows: int = Field(default=200, gt=0)
    # Phase 3.7/3.8 staged behaviour (development candidate defaults, not a
    # production configuration). A mode is enabled only after its gates pass.
    verifier_mode: Literal["off", "observe", "enforce"] = "observe"
    corrective_retrieval_mode: Literal["off", "shadow", "on"] = "shadow"
    #: SSB planner: "fast" = deterministic fast path only (measured better than the
    #: LLM planner on the SSB-25 set), "llm" = fast path + LLM plan fallback, "off".
    ssb_planner_mode: Literal["off", "fast", "llm"] = "fast"
    # Bounded all-vessel proximity discovery (AIS fixes only).
    ssb_proximity_window_hours: float = Field(default=24.0, gt=0)
    ssb_proximity_max_window_hours: float = Field(default=168.0, gt=0)
    ssb_proximity_delta_minutes: float = Field(default=30.0, gt=0)
    ssb_proximity_radius_km: float = Field(default=2.0, gt=0)
    ssb_proximity_max_results: int = Field(default=20, gt=0)
    ssb_proximity_max_candidates: int = Field(default=200_000, gt=0)
    admin_can_view_deleted_history: bool = False
    upload_max_mb: int = Field(default=200, gt=0)
    # which server runs the generation LLM (docker-compose.prod.yml profile of the same
    # name; both answer at http://llm:8000/v1): vllm (default) or llamacpp (GGUF, can
    # offload part of a model to the CPU; CUDA 12 image for older drivers)
    llm_runtime: Literal["vllm", "llamacpp"] = "vllm"
    # "hard": delete removes everything at once. "trash": hidden from search at once,
    # restorable for trash_retention_days, then deleted permanently.
    document_delete_mode: Literal["hard", "trash"] = "hard"
    trash_retention_days: int = Field(default=30, ge=1, le=3650)
    # Browser origins allowed to call the API directly (dev: the Vite server). In
    # production the frontend is served by nginx on the same origin, so this stays empty.
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    llm: LLMSettings = Field(default_factory=LLMSettings)
    enrich: EnrichmentSettings = Field(default_factory=EnrichmentSettings)
    embedding: EmbeddingSettings = Field(default_factory=EmbeddingSettings)
    reranker: RerankerSettings = Field(default_factory=RerankerSettings)
    ocr: OCRSettings = Field(default_factory=OCRSettings)
    vlm: VLMSettings = Field(default_factory=VLMSettings)
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    qdrant: QdrantSettings = Field(default_factory=QdrantSettings)
    parsing: ParsingSettings = Field(default_factory=ParsingSettings)
    render: RenderSettings = Field(default_factory=RenderSettings)
    quality: QualitySettings = Field(default_factory=QualitySettings)
    chunking: ChunkingSettings = Field(default_factory=ChunkingSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    concurrency: ConcurrencySettings = Field(default_factory=ConcurrencySettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)

    @field_validator("local_model_hosts", "default_document_roles", "cors_origins", mode="before")
    @classmethod
    def _csv(cls, value: object) -> object:
        return _split_csv(value)

    def model_endpoints(self) -> dict[str, _EndpointSettings]:
        """All model endpoint groups, keyed by a short name used in logs and errors."""
        return {
            "llm": self.llm,
            "enrich": self.enrich,
            "embedding": self.embedding,
            "reranker": self.reranker,
            "ocr": self.ocr,
            "vlm": self.vlm,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings (cached). Tests call ``get_settings.cache_clear()``."""
    return Settings()
