from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = Field(
        default="postgresql+psycopg://rag:rag@postgres:5432/rag",
        validation_alias="DATABASE_URL",
    )
    valkey_url: str = Field(default="redis://valkey:6379/0", validation_alias="VALKEY_URL")
    qdrant_url: str = Field(default="http://qdrant:6333", validation_alias="QDRANT_URL")
    qdrant_collection: str = Field(default="chunks_v1", validation_alias="QDRANT_COLLECTION")
    # LLM: prefer FASTAGG_URL. OLLAMA_HOST is only for --profile ollama (compose service).
    ollama_host: str | None = Field(default=None, validation_alias="OLLAMA_HOST")
    fastagg_url: str | None = Field(default=None, validation_alias="FASTAGG_URL")
    ollama_model: str = Field(default="qwen3:8b", validation_alias="OLLAMA_MODEL")
    capabilities_watch_sec: float = Field(default=20.0, validation_alias="CAPABILITIES_WATCH_SEC")
    session_secret: str = Field(default="change-me-long-random", validation_alias="SESSION_SECRET")
    admin_login: str = Field(default="admin", validation_alias="ADMIN_LOGIN")
    # Default local password; change anytime via UI (/api/auth/change-password).
    admin_password: str = Field(default="admin", min_length=1, validation_alias="ADMIN_PASSWORD")
    data_root: str = Field(default="/var/lib/rag", validation_alias="DATA_ROOT")
    import_inbox: str = Field(default="/var/lib/rag/inbox", validation_alias="IMPORT_INBOX")
    import_inbox_host_hint: str = Field(
        default=r"D:\RAG5060\inbox",
        validation_alias="IMPORT_INBOX_HOST_HINT",
    )
    upload_max_mb: int = Field(default=25, validation_alias="UPLOAD_MAX_MB")
    model_import_max_gb: float = Field(default=20.0, validation_alias="MODEL_IMPORT_MAX_GB")
    embedding_dim: int = Field(default=1024, validation_alias="EMBEDDING_DIM")
    # Explicit overrides only — empty means discover from fastagg roles.
    embedding_url: str | None = Field(default=None, validation_alias="EMBEDDING_URL")
    embedding_device: str | None = Field(default=None, validation_alias="EMBEDDING_DEVICE")
    rerank_url: str | None = Field(default=None, validation_alias="RERANK_URL")
    ollama_context_length: int = Field(default=4096, validation_alias="OLLAMA_CONTEXT_LENGTH")
    # RAG asks the aggregator to keep at least this window. Floor is applied at sync time.
    rag_min_ctx: int = Field(default=16384, validation_alias="RAG_MIN_CTX")
    compose_profile: str = Field(default="core", validation_alias="COMPOSE_PROFILE")
    # Host-published UI port (nginx); used in launcher_hints, not for bind inside container.
    rag_ui_port: int = Field(default=18080, validation_alias="RAG_UI_PORT")
    offline_mode: bool = Field(default=True, validation_alias="OFFLINE_MODE")
    # Connectivity index: after ingestion mark stale; rebuild when true (Q4 / C4 empty-graph fix).
    graph_auto_rebuild: bool = Field(default=True, validation_alias="GRAPH_AUTO_REBUILD")
    # Lexical leg: bm25 (stdlib Okapi-like scan) or legacy fts (Postgres ts_rank).
    lexical_ranker: str = Field(default="bm25", validation_alias="LEXICAL_RANKER")
    # Q1 entity duplicate merge cosine threshold (embedding role); not a code constant policy.
    entity_merge_threshold: float = Field(default=0.86, validation_alias="ENTITY_MERGE_THRESHOLD")
    # Optional GitHub-compatible release JSON URL for in-app updates (local feed for E2E).
    update_feed_url: str | None = Field(default=None, validation_alias="UPDATE_FEED_URL")
    # Selfcheck (Q9): stem cover / answer support. Principle: distinctive stems only;
    # overview skips hard question-cover abort (answer grounding still required).
    selfcheck_question_min_hits: int = Field(default=1, validation_alias="SELFCHECK_QUESTION_MIN_HITS")
    selfcheck_answer_stem_min_ratio: float = Field(
        default=0.25, validation_alias="SELFCHECK_ANSWER_STEM_MIN_RATIO"
    )
    selfcheck_overview_skip_question_cover: bool = Field(
        default=True, validation_alias="SELFCHECK_OVERVIEW_SKIP_QUESTION_COVER"
    )
    # Judge Q-02: fraction of gold key facts required for «correct» ceiling.
    # Principle: ≥2/3 of distinctive gold stems/numbers must appear in the answer.
    judge_gold_completeness_min: float = Field(
        default=0.67, validation_alias="JUDGE_GOLD_COMPLETENESS_MIN"
    )
    # Honest extractive: selected excerpt must cover question stems (not one weak hit).
    # Principle: majority of distinctive stems (≥2/3) and ≥2 hits when the question
    # has ≥2 content stems — otherwise return clean not_found, never a random quote.
    extractive_min_stem_cover: float = Field(
        default=0.67, validation_alias="EXTRACTIVE_MIN_STEM_COVER"
    )
    extractive_min_stem_hits: int = Field(
        default=2, validation_alias="EXTRACTIVE_MIN_STEM_HITS"
    )

    @property
    def database_url_sync(self) -> str:
        url = self.database_url
        return url.replace("postgresql+asyncpg://", "postgresql+psycopg://").replace(
            "postgresql://", "postgresql+psycopg://"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
