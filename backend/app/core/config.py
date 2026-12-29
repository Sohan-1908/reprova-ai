from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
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

    max_pdf_mb: int = 50
    pdf_parse_timeout_seconds: int = 120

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
