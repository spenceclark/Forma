"""Typed configuration loaded from the repository's .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Model providers (build time only; never needed by the runtime).
    nvidia_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    forma_builder_model: str = "claude-opus-5-5"
    forma_ui_model: str = "claude-opus-5-5"

    # Auto Ontology deployment (rendered into vendor/auto-ontology/.env).
    ao_auth_secret: SecretStr | None = None
    ao_postgres_password: SecretStr | None = None
    ao_admin_password: SecretStr | None = None
    ao_pgadmin_password: SecretStr | None = None

    # Auto Ontology API.
    ao_base_url: str = "http://localhost:3000"
    ao_api_token: SecretStr | None = None

    # Business database.
    wwi_db_host: str = "localhost"
    wwi_db_port: int = 5433
    wwi_db_name: str = "wideworldimporters"
    wwi_db_admin_password: SecretStr | None = None
    wwi_ao_reader_password: SecretStr | None = None
    wwi_runtime_password: SecretStr | None = None

    # Forma app.
    forma_api_port: int = 8100
    forma_library_path: Path = Path("var/library.db")

    def wwi_conninfo(self, role: str, password: SecretStr | None) -> str:
        """libpq connection string for a role on the business database."""
        secret = password.get_secret_value() if password else ""
        return (
            f"host={self.wwi_db_host} port={self.wwi_db_port} dbname={self.wwi_db_name} "
            f"user={role} password={secret}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
