from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    api_token: str
    google_service_account_file: Path
    export_dir: Path
    max_export_bytes: int
    export_retention_days: int
    script_bundle_dir: Path
    host: str
    port: int


def get_settings() -> Settings:
    """Load runtime configuration from environment variables."""
    return Settings(
        api_token=os.getenv("LAB_API_TOKEN", "").strip(),
        google_service_account_file=Path(
            os.getenv(
                "GOOGLE_SERVICE_ACCOUNT_FILE",
                "/run/secrets/google-service-account.json",
            )
        ),
        export_dir=Path(os.getenv("EXPORT_DIR", "/data/exports")),
        max_export_bytes=max(1, int(os.getenv("MAX_EXPORT_BYTES", "104857600"))),
        export_retention_days=max(1, int(os.getenv("EXPORT_RETENTION_DAYS", "7"))),
        script_bundle_dir=Path(os.getenv("SCRIPT_BUNDLE_DIR", "/data/script-bundle")),
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
    )
