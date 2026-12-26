"""Configuration and .env loading for Knowledge Ark.

The project deliberately uses only the Python standard library.  Settings are
plain dataclasses so that every stage of the pipeline is easy to inspect.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping
from urllib.parse import urlparse

LLM_PROVIDERS = ("extractive", "ollama", "openai_compatible")
EMBEDDING_PROVIDERS = ("hashing", "ollama", "openai_compatible")


def _env_bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or raw == "":
        return default
    return int(raw)


def _env_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw = env.get(key)
    if raw is None or raw == "":
        return default
    return float(raw)


def load_dotenv(path: str | Path = ".env") -> None:
    """Load simple KEY=VALUE lines without overriding real environment values."""

    dotenv_path = Path(path)
    if not dotenv_path.is_file():
        return
    try:
        lines = dotenv_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    """Runtime configuration.  All relative paths are resolved from the CWD."""

    data_dir: Path = Path("data")
    docs_dir: Path = Path("knowledge")

    # Generation provider.  ``extractive`` is a fully offline, citation-only
    # baseline; the other two call an OpenAI-style or Ollama HTTP endpoint.
    llm_provider: str = "extractive"
    llm_model: str = "qwen2.5:7b"
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_api_key: str = ""
    llm_timeout: float = 60.0

    # Embedding provider.  ``hashing`` is a deterministic n-gram baseline that
    # needs no model download; the others delegate to an HTTP service.
    embedding_provider: str = "hashing"
    embedding_model: str = "nomic-embed-text"
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_dimensions: int = 384

    # Retrieval and chunking.
    chunk_size: int = 480
    chunk_overlap: int = 72
    top_k: int = 5
    bm25_weight: float = 0.55
    vector_weight: float = 0.45
    rrf_k: int = 60

    # Agent.
    max_steps: int = 6
    timezone: str = "Asia/Shanghai"
    enable_web_search: bool = False
    search_endpoint: str = ""
    enable_weather: bool = False
    weather_endpoint: str = "https://wttr.in"

    # Question-collection loop.  A repeated question becomes a "hot question"
    # suggestion only when BOTH enough asks and enough different askers exist.
    faq_hot_count: int = 3
    faq_hot_askers: int = 2

    # Local HTTP service.
    host: str = "127.0.0.1"
    port: int = 8765
    max_upload_mb: int = 12

    # Local web login and role permissions.  CLI commands run locally without a
    # login; the web service uses these accounts.  Demo accounts are seeded only
    # when the user table is empty, so changing a password here later does not
    # overwrite an existing account.
    auth_enabled: bool = True
    auth_seed_demo_users: bool = True
    auth_session_hours: int = 168
    demo_admin_password: str = "admin123"
    demo_manager_password: str = "manager123"
    demo_employee_password: str = "employee123"

    def __post_init__(self) -> None:
        object.__setattr__(self, "data_dir", Path(self.data_dir))
        object.__setattr__(self, "docs_dir", Path(self.docs_dir))

        # Accept a friendly alias used in some deployment guides.
        if self.llm_provider == "openai":
            object.__setattr__(self, "llm_provider", "openai_compatible")
        if self.embedding_provider == "openai":
            object.__setattr__(self, "embedding_provider", "openai_compatible")

        if self.llm_provider not in LLM_PROVIDERS:
            raise ValueError(f"不支持的 LLM 提供方：{self.llm_provider}")
        if self.embedding_provider not in EMBEDDING_PROVIDERS:
            raise ValueError(f"不支持的向量提供方：{self.embedding_provider}")
        if self.chunk_size < 80:
            raise ValueError("KA_CHUNK_SIZE 不能小于 80")
        if self.chunk_overlap < 0 or self.chunk_overlap >= self.chunk_size:
            raise ValueError("KA_CHUNK_OVERLAP 必须大于等于 0 且小于 KA_CHUNK_SIZE")
        if self.top_k < 1 or self.top_k > 20:
            raise ValueError("KA_TOP_K 必须在 1 到 20 之间")
        if self.bm25_weight < 0 or self.vector_weight < 0:
            raise ValueError("检索权重不能为负数")
        if self.bm25_weight + self.vector_weight <= 0:
            raise ValueError("BM25 和向量权重不能同时为 0")
        if self.rrf_k < 1:
            raise ValueError("KA_RRF_K 必须大于 0")
        if self.max_steps < 1 or self.max_steps > 20:
            raise ValueError("KA_MAX_STEPS 必须在 1 到 20 之间")
        if self.max_upload_mb < 1:
            raise ValueError("KA_MAX_UPLOAD_MB 必须大于 0")
        if self.faq_hot_count < 1 or self.faq_hot_count > 1000:
            raise ValueError("KA_FAQ_HOT_COUNT 必须在 1 到 1000 之间")
        if self.faq_hot_askers < 1 or self.faq_hot_askers > 1000:
            raise ValueError("KA_FAQ_HOT_ASKERS 必须在 1 到 1000 之间")
        if self.embedding_dimensions < 16:
            raise ValueError("KA_EMBEDDING_DIMENSIONS 不能小于 16")
        if self.auth_session_hours < 1 or self.auth_session_hours > 24 * 90:
            raise ValueError("KA_AUTH_SESSION_HOURS 必须在 1 到 2160 之间")
        for field_name in (
            "demo_admin_password",
            "demo_manager_password",
            "demo_employee_password",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or len(value) < 6:
                raise ValueError(f"{field_name} 至少需要 6 个字符")

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        env_file: str | Path = ".env",
    ) -> "Settings":
        """Build settings from ``KA_*`` variables, optionally after a .env file."""

        if env is None:
            load_dotenv(env_file)
            env = os.environ
        return cls(
            data_dir=Path(env.get("KA_DATA_DIR", "data")),
            docs_dir=Path(env.get("KA_DOCS_DIR", "knowledge")),
            llm_provider=env.get("KA_LLM_PROVIDER", "extractive"),
            llm_model=env.get("KA_LLM_MODEL", "qwen2.5:7b"),
            llm_base_url=env.get("KA_LLM_BASE_URL", "http://127.0.0.1:11434"),
            llm_api_key=env.get("KA_LLM_API_KEY", ""),
            llm_timeout=_env_float(env, "KA_LLM_TIMEOUT", 60.0),
            embedding_provider=env.get("KA_EMBEDDING_PROVIDER", "hashing"),
            embedding_model=env.get("KA_EMBEDDING_MODEL", "nomic-embed-text"),
            embedding_base_url=env.get("KA_EMBEDDING_BASE_URL", ""),
            embedding_api_key=env.get("KA_EMBEDDING_API_KEY", ""),
            embedding_dimensions=_env_int(env, "KA_EMBEDDING_DIMENSIONS", 384),
            chunk_size=_env_int(env, "KA_CHUNK_SIZE", 480),
            chunk_overlap=_env_int(env, "KA_CHUNK_OVERLAP", 72),
            top_k=_env_int(env, "KA_TOP_K", 5),
            bm25_weight=_env_float(env, "KA_BM25_WEIGHT", 0.55),
            vector_weight=_env_float(env, "KA_VECTOR_WEIGHT", 0.45),
            rrf_k=_env_int(env, "KA_RRF_K", 60),
            max_steps=_env_int(env, "KA_MAX_STEPS", 6),
            timezone=env.get("KA_TIMEZONE", "Asia/Shanghai"),
            enable_web_search=_env_bool(env, "KA_ENABLE_WEB_SEARCH", False),
            search_endpoint=env.get("KA_SEARCH_ENDPOINT", ""),
            enable_weather=_env_bool(env, "KA_ENABLE_WEATHER", False),
            weather_endpoint=env.get("KA_WEATHER_ENDPOINT", "https://wttr.in"),
            host=env.get("KA_HOST", "127.0.0.1"),
            port=_env_int(env, "KA_PORT", 8765),
            max_upload_mb=_env_int(env, "KA_MAX_UPLOAD_MB", 12),
            faq_hot_count=_env_int(env, "KA_FAQ_HOT_COUNT", 3),
            faq_hot_askers=_env_int(env, "KA_FAQ_HOT_ASKERS", 2),
            auth_enabled=_env_bool(env, "KA_AUTH_ENABLED", True),
            auth_seed_demo_users=_env_bool(env, "KA_AUTH_SEED_DEMO_USERS", True),
            auth_session_hours=_env_int(env, "KA_AUTH_SESSION_HOURS", 168),
            demo_admin_password=env.get("KA_DEMO_ADMIN_PASSWORD", "admin123"),
            demo_manager_password=env.get("KA_DEMO_MANAGER_PASSWORD", "manager123"),
            demo_employee_password=env.get("KA_DEMO_EMPLOYEE_PASSWORD", "employee123"),
        )

    def with_overrides(self, **changes: object) -> "Settings":
        return replace(self, **changes)

    @property
    def index_file(self) -> Path:
        return self.data_dir / "index.json"

    @property
    def memory_db(self) -> Path:
        return self.data_dir / "memory.sqlite3"

    @property
    def auth_db(self) -> Path:
        return self.data_dir / "auth.sqlite3"

    @property
    def questions_db(self) -> Path:
        return self.data_dir / "questions.sqlite3"

    @property
    def demo_passwords_are_default(self) -> bool:
        return (
            self.demo_admin_password == "admin123"
            and self.demo_manager_password == "manager123"
            and self.demo_employee_password == "employee123"
        )

    @property
    def is_generative(self) -> bool:
        return self.llm_provider != "extractive"

    @property
    def llm_endpoint_is_local(self) -> bool:
        return urlparse(self.llm_base_url).hostname in {"127.0.0.1", "localhost", "::1"}

    @property
    def llm_label(self) -> str:
        if self.llm_provider == "extractive":
            return "离线抽取模式"
        if self.llm_provider == "ollama":
            return f"Ollama · {self.llm_model}"
        if self.llm_endpoint_is_local:
            return f"本地模型 · {self.llm_model}"
        return f"OpenAI 兼容 · {self.llm_model}"

    @property
    def mode_badge(self) -> str:
        if self.llm_provider == "extractive":
            return "LOCAL · EXTRACTIVE"
        if self.llm_provider == "openai_compatible" and self.llm_endpoint_is_local:
            return f"LOCAL MODEL · {self.llm_model.upper()}"
        return f"{self.llm_provider.upper().replace('_', '-')} · {self.llm_model}"

    @property
    def embedding_label(self) -> str:
        if self.embedding_provider == "hashing":
            return f"本地哈希向量 · {self.embedding_dimensions} 维"
        return f"{self.embedding_provider} · {self.embedding_model}"

    @property
    def embedding_signature(self) -> str:
        if self.embedding_provider == "hashing":
            return f"hashing:{self.embedding_dimensions}:v1"
        return f"{self.embedding_provider}:{self.embedding_model}"

    @property
    def resolved_embedding_base_url(self) -> str:
        return self.embedding_base_url or self.llm_base_url

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.docs_dir.mkdir(parents=True, exist_ok=True)
