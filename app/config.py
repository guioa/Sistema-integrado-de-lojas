import sys
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _base_dir() -> Path:
    """Pasta do executável quando empacotado; diretório atual em desenvolvimento."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


BASE_DIR = _base_dir()


class Settings(BaseSettings):
    """Configuração carregada de .env (prefixo SIL_)."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        env_prefix="SIL_",
        extra="ignore",
    )

    database_url: str = "sqlite:///data/precos.db"
    cep: str = "01310-100"

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    discrepancy_pct: float = 15.0
    historical_drop_pct: float = 20.0
    alert_cooldown_hours: int = 24

    collect_interval_hours: int = 6
    request_timeout: float = 20.0
    fuzzy_threshold: int = 90
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    ml_access_token: str = ""
    ml_client_id: str = ""
    ml_client_secret: str = ""
    ml_refresh_token: str = ""

    imported_stores: str = "aliexpress,shopee"
    import_tax_pct: float = 60.0
    icms_pct: float = 17.0

    @property
    def imported_store_set(self) -> set[str]:
        return {store.strip().lower() for store in self.imported_stores.split(",") if store.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
