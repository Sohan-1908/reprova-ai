from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="REPROVA_", env_file=REPO_ROOT / ".env", extra="ignore"
    )

    database_url: str = "postgresql+psycopg://reprova:reprova@localhost:5432/reprova"
    worker_poll_seconds: float = 1.0
    job_lease_seconds: int = 60
    storage_dir: Path = REPO_ROOT / "storage"
    models_dir: Path = REPO_ROOT / "storage" / "models"

    # Any server with an OpenAI-style chat API and JSON schema output, such as a local Ollama.
    llm_base_url: str = "https://api.groq.com/openai/v1"
    groq_api_key: SecretStr | None = None  # only ever sent to Groq
    llm_model: str = "openai/gpt-oss-120b"
    llm_small_model: str = "openai/gpt-oss-20b"  # rewrites follow-up questions
    # Largest request, counting the prompt and the reserved answer. Groq's free plan allows 8,000.
    llm_request_tokens: int = 8000

    max_pdf_mb: int = 50
    pdf_parse_timeout_seconds: int = 120

    max_dataset_mb: int = 200  # all files of one dataset together

    # Upper bounds for any run, whatever its plan asks for.
    sandbox_max_cpus: float = 4
    sandbox_max_memory_mb: int = 4096
    sandbox_max_timeout_seconds: int = 3600

    @field_validator("database_url")
    @classmethod
    def use_psycopg3(cls, value: str) -> str:
        """Accept a plain postgresql:// URL, which SQLAlchemy may map to another driver."""
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
