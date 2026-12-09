"""Configuración central. Todo se puede sobreescribir con variables ADA_*."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ADA_", env_file=".env", extra="ignore")

    # "mock": sin API keys, agentes deterministas. "anthropic": modelos Claude reales.
    llm_mode: Literal["mock", "anthropic"] = "mock"
    profile: str = ""  # vacío = default_profile de config/models.yaml

    data_dir: Path = ROOT / "data"
    docs_dir: Path = ROOT / "docs" / "datos"
    models_file: Path = ROOT / "config" / "models.yaml"

    # Límites del ejecutor de SQL
    sql_max_rows: int = 500
    sql_timeout_s: float = 10.0
    sql_max_retries: int = 2

    # Presupuesto por pregunta (USD). 0 = usar el de models.yaml
    budget_usd: float = 0.0

    api_token: str = ""  # si se define, la API exige Authorization: Bearer <token>

    @property
    def warehouse_path(self) -> Path:
        return self.data_dir / "warehouse.duckdb"

    @property
    def memory_path(self) -> Path:
        return self.data_dir / "memory.sqlite"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"


@lru_cache
def get_settings() -> Settings:
    return Settings()
