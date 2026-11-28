from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from googleapiclient.errors import HttpError
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.exporter import build_export_files, create_zip
from app.google_client import GoogleSheetsClient, GOOGLE_SHEET_MIME_TYPE


app = FastAPI(
    title="Google Sheets Lab",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


class ExportRequest(BaseModel):
    spreadsheet_id: str = Field(min_length=10, max_length=160, pattern=r"^[A-Za-z0-9_-]+$")
    include_script_bundle: bool = False


def require_api_token(authorization: str | None = Header(default=None)) -> None:
    settings = get_settings()
    expected = settings.api_token
    if not expected:
        raise HTTPException(status_code=503, detail="LAB_API_TOKEN is not configured.")

    scheme, separator, supplied = (authorization or "").partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not hmac.compare_digest(supplied.strip(), expected)
    ):
        raise HTTPException(
            status_code=401,
            detail="A valid Bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _ensure_export_dir(settings: Settings) -> None:
    settings.export_dir.mkdir(parents=True, exist_ok=True)


def _prune_old_exports(settings: Settings) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.export_retention_days)
    for metadata_path in settings.export_dir.glob("*.json"):
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            created_at = datetime.fromisoformat(metadata["created_at"])
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            if created_at < cutoff:
                export_id = metadata_path.stem
                metadata_path.unlink(missing_ok=True)
                (settings.export_dir / f"{export_id}.zip").unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            continue


def _load_export_metadata(settings: Settings, export_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{32}", export_id):
        raise HTTPException(status_code=404, detail="Export not found.")
    metadata_path = settings.export_dir / f"{export_id}.json"
    if not metadata_path.is_file():
        raise HTTPException(status_code=404, detail="Export not found.")
    try:
        return json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail="Export metadata is unreadable.") from exc


@app.get("/healthz")
def healthcheck() -> dict[str, str]:
    return {"status": "ok", "service": "google-sheets-lab", "version": "0.1.0"}


@app.post("/v1/exports", dependencies=[Depends(require_api_token)])
def create_export(payload: ExportRequest) -> dict[str, Any]:
    settings = get_settings()
    _ensure_export_dir(settings)
    _prune_old_exports(settings)

    if not settings.google_service_account_file.is_file():
        raise HTTPException(
            status_code=503,
            detail="Google service-account key is not mounted in the container.",
        )

    try:
        client = GoogleSheetsClient(settings.google_service_account_file)
        drive_metadata, spreadsheet = client.export_spreadsheet(payload.spreadsheet_id)
        if drive_metadata.get("mimeType") != GOOGLE_SHEET_MIME_TYPE:
            raise ValueError("The supplied file is not a Google Spreadsheet.")

        files = build_export_files(
            drive_metadata=drive_metadata,
            spreadsheet=spreadsheet,
            script_bundle_dir=settings.script_bundle_dir,
            include_script_bundle=payload.include_script_bundle,
        )
        archive_bytes = create_zip(files)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except HttpError as exc:
        status = int(getattr(exc.resp, "status", 502))
        safe_status = status if status in {400, 403, 404, 429} else 502
        raise HTTPException(
            status_code=safe_status,
            detail=(
                f"Google API request failed (HTTP {status}). "
                "Check that the spreadsheet is shared with the service account "
                "and that the Sheets and Drive APIs are enabled."
            ),
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Workbook export failed.") from exc

    if len(archive_bytes) > settings.max_export_bytes:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Export is {len(archive_bytes)} bytes; limit is "
                f"{settings.max_export_bytes} bytes. Export smaller ranges in a future version."
            ),
        )

    export_id = uuid.uuid4().hex
    zip_path = settings.export_dir / f"{export_id}.zip"
    metadata_path = settings.export_dir / f"{export_id}.json"
    checksum = hashlib.sha256(archive_bytes).hexdigest()
    created_at = datetime.now(timezone.utc).isoformat()

    temporary_path = settings.export_dir / f".{export_id}.zip.tmp"
    temporary_path.write_bytes(archive_bytes)
    temporary_path.replace(zip_path)

    metadata = {
        "export_id": export_id,
        "created_at": created_at,
        "spreadsheet_id": payload.spreadsheet_id,
        "spreadsheet_name": drive_metadata.get("name"),
        "zip_size_bytes": len(archive_bytes),
        "sha256": checksum,
        "download_url": f"/v1/exports/{export_id}.zip",
        "include_script_bundle": payload.include_script_bundle,
    }
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return metadata


@app.get("/v1/exports", dependencies=[Depends(require_api_token)])
def list_exports() -> dict[str, Any]:
    settings = get_settings()
    _ensure_export_dir(settings)
    exports: list[dict[str, Any]] = []
    for metadata_path in settings.export_dir.glob("*.json"):
        try:
            exports.append(json.loads(metadata_path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    exports.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    return {"exports": exports}


# Register the ZIP route before the generic export-id route, because both contain
# a path parameter and Starlette evaluates routes in registration order.
@app.get("/v1/exports/{export_id}.zip", dependencies=[Depends(require_api_token)])
def download_export(export_id: str) -> FileResponse:
    settings = get_settings()
    _load_export_metadata(settings, export_id)
    zip_path = settings.export_dir / f"{export_id}.zip"
    if not zip_path.is_file():
        raise HTTPException(status_code=404, detail="Export archive not found.")
    return FileResponse(
        zip_path,
        media_type="application/zip",
        filename=f"google-sheets-export-{export_id}.zip",
    )


@app.get("/v1/exports/{export_id}", dependencies=[Depends(require_api_token)])
def get_export(export_id: str) -> dict[str, Any]:
    return _load_export_metadata(get_settings(), export_id)
