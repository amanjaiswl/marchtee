from datetime import datetime, timezone
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # Postgres. If unset, an embedded Postgres (pgserver) is started in .pgdata/.
    database_url: str | None = None
    pgdata_dir: Path = ROOT / ".pgdata"

    # LLM. Without a key the pipeline falls back to a rule-based "fake" model so
    # the whole app still runs (and that baseline is what the eval compares against).
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    llm_mode: str = "auto"  # auto | gemini | fake
    extract_batch_size: int = 15
    llm_concurrency: int = 4
    # USD per 1M tokens, used only for the cost estimate shown in the UI.
    price_in_per_m: float = 0.30
    price_out_per_m: float = 2.50

    # Detection thresholds.
    min_issues: int = 5
    min_lift: float = 3.0
    max_p_value: float = 1e-4

    # Replies are drafted only for open tickets (the live inbox), not history.
    max_replies_per_run: int = 60

    # "Today" for the synthetic dataset; override for real data.
    as_of: datetime = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

    @property
    def use_gemini(self) -> bool:
        if self.llm_mode == "fake":
            return False
        if self.llm_mode == "gemini":
            return True
        return bool(self.gemini_api_key)


settings = Settings()
