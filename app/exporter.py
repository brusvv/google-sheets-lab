from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


EXPORTER_VERSION = "0.1.0"
ALLOWED_SCRIPT_SUFFIXES = {".gs", ".js", ".html", ".json", ".ts", ".md", ".yaml", ".yml", ".txt"}
EXCLUDED_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "coverage",
}
EXCLUDED_NAMES = {
    ".clasprc.json", "credentials.json", "service-account.json",
}


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        indent=2,
        sort_keys=False,
        default=str,
    ).encode("utf-8")


def column_to_letters(column_number: int) -> str:
    """Convert a 1-based column number to A1 column letters."""
    if column_number < 1:
        raise ValueError("column_number must be >= 1")

    result = ""
    number = column_number
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def cell_a1(row_number: int, column_number: int) -> str:
    """Convert 1-based row and column numbers to an A1 cell reference."""
    if row_number < 1:
        raise ValueError("row_number must be >= 1")
    return f"{column_to_letters(column_number)}{row_number}"


def _safe_slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-._")
    return (slug[:70] or "sheet")


def _iter_cells(sheet: dict[str, Any]):
    for grid in sheet.get("data", []) or []:
        start_row = int(grid.get("startRow", 0))
        start_column = int(grid.get("startColumn", 0))
        for row_offset, row_data in enumerate(grid.get("rowData", []) or []):
            for column_offset, cell in enumerate(row_data.get("values", []) or []):
                yield (
                    start_row + row_offset + 1,
                    start_column + column_offset + 1,
                    cell or {},
                )


def _script_bundle_files(script_bundle_dir: Path) -> dict[str, bytes]:
    if not script_bundle_dir.exists():
        raise FileNotFoundError(
            f"Script bundle directory does not exist: {script_bundle_dir}"
        )
    if not script_bundle_dir.is_dir():
        raise ValueError("SCRIPT_BUNDLE_DIR must point to a directory.")

    result: dict[str, bytes] = {}
    for path in sorted(script_bundle_dir.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(script_bundle_dir)
        if any(part in EXCLUDED_DIRS for part in relative.parts):
            continue
        if path.name.lower() in EXCLUDED_NAMES:
            continue
        lowered = path.name.lower()
        if any(secret_word in lowered for secret_word in ("token", "secret", "credential", "private-key")):
            continue
        if path.suffix.lower() not in ALLOWED_SCRIPT_SUFFIXES:
            continue
        if path.stat().st_size > 2_000_000:
            continue
        archive_path = Path("scripts") / "bundle" / relative
        result[archive_path.as_posix()] = path.read_bytes()
    return result


def build_export_files(
    drive_metadata: dict[str, Any],
    spreadsheet: dict[str, Any],
    exported_at: datetime | None = None,
    script_bundle_dir: Path | None = None,
    include_script_bundle: bool = False,
) -> dict[str, bytes]:
    """Build the logical files that are written into a workbook export ZIP."""
    timestamp = exported_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    sheets = spreadsheet.get("sheets", []) or []
    files: dict[str, bytes] = {}
    formulas: list[dict[str, Any]] = []
    validations: list[dict[str, Any]] = []
    formatting: list[dict[str, Any]] = []
    sheet_summaries: list[dict[str, Any]] = []

    for sheet_index, sheet in enumerate(sheets):
        properties = sheet.get("properties", {}) or {}
        title = str(properties.get("title", f"Sheet {sheet_index + 1}"))
        sheet_id = properties.get("sheetId", sheet_index)
        sheet_file = f"sheets/{_safe_slug(title)}-{sheet_id}.json"
        grid_data = sheet.get("data", []) or []

        sheet_payload = {
            key: value for key, value in sheet.items() if key != "data"
        }
        sheet_payload["grid_data"] = grid_data
        files[sheet_file] = _json_bytes(sheet_payload)

        formula_count = 0
        validation_count = 0
        formatted_cell_count = 0

        for row_number, column_number, cell in _iter_cells(sheet):
            cell_ref = cell_a1(row_number, column_number)
            entered_value = cell.get("userEnteredValue", {}) or {}
            formula = entered_value.get("formulaValue")
            if formula is not None:
                formula_count += 1
                formulas.append({
                    "sheet": title,
                    "sheet_id": sheet_id,
                    "cell": cell_ref,
                    "formula": formula,
                    "effective_value": cell.get("effectiveValue"),
                    "formatted_value": cell.get("formattedValue"),
                })

            rule = cell.get("dataValidation")
            if rule is not None:
                validation_count += 1
                validations.append({
                    "sheet": title,
                    "sheet_id": sheet_id,
                    "cell": cell_ref,
                    "rule": rule,
                })

            entered_format = cell.get("userEnteredFormat")
            effective_format = cell.get("effectiveFormat")
            if entered_format is not None or effective_format is not None:
                formatted_cell_count += 1
                formatting.append({
                    "sheet": title,
                    "sheet_id": sheet_id,
                    "cell": cell_ref,
                    "user_entered_format": entered_format,
                    "effective_format": effective_format,
                })

        sheet_summaries.append({
            "title": title,
            "sheet_id": sheet_id,
            "sheet_file": sheet_file,
            "formula_count": formula_count,
            "validation_count": validation_count,
            "formatted_cell_count": formatted_cell_count,
        })

    spreadsheet_metadata = {
        key: value
        for key, value in spreadsheet.items()
        if key not in {"sheets"}
    }

    files["spreadsheet.json"] = _json_bytes(spreadsheet_metadata)
    files["formulas/all-formulas.json"] = _json_bytes({
        "formula_count": len(formulas),
        "formulas": formulas,
    })
    files["validations.json"] = _json_bytes({
        "validation_count": len(validations),
        "validations": validations,
    })
    files["formatting.json"] = _json_bytes({
        "formatted_cell_count": len(formatting),
        "cells": formatting,
    })
    files["scripts/README.md"] = (
        "Apps Script source is not fetched from Google in this MVP. "
        "To include source files, run clasp pull into the configured "
        "SCRIPT_BUNDLE_DIR and request include_script_bundle=true. "
        "Authentication files and token material are excluded.\n"
    ).encode("utf-8")
    files["README.txt"] = (
        "Google Sheets Lab workbook export\n"
        "Raw sheet grid data is preserved in sheets/*.json.\n"
        "Formula, validation and formatting indexes are convenience views.\n"
        "The export is read-only and does not contain Google credentials.\n"
    ).encode("utf-8")

    script_files_included = False
    if include_script_bundle:
        if script_bundle_dir is None:
            raise ValueError("Script bundle inclusion was requested but no directory is configured.")
        bundle = _script_bundle_files(script_bundle_dir)
        files.update(bundle)
        script_files_included = bool(bundle)

    manifest = {
        "schema_version": "1.0.0",
        "exporter": {
            "name": "Google Sheets Lab",
            "version": EXPORTER_VERSION,
        },
        "exported_at": timestamp.astimezone(timezone.utc).isoformat(),
        "source": {
            "spreadsheet_id": drive_metadata.get("id") or spreadsheet.get("spreadsheetId"),
            "name": drive_metadata.get("name") or spreadsheet.get("properties", {}).get("title"),
            "mime_type": drive_metadata.get("mimeType"),
            "modified_time": drive_metadata.get("modifiedTime"),
            "url": drive_metadata.get("webViewLink") or spreadsheet.get("spreadsheetUrl"),
        },
        "summary": {
            "sheet_count": len(sheets),
            "formula_count": len(formulas),
            "validation_count": len(validations),
            "formatted_cell_count": len(formatting),
            "script_bundle_requested": include_script_bundle,
            "script_bundle_included": script_files_included,
            "sheets": sheet_summaries,
        },
        "limitations": [
            "This export is a read-only snapshot, not a live connection.",
            "Apps Script source is included only when a local clasp checkout is mounted.",
            "This MVP does not clone spreadsheets, run Apps Script, or write to Production.",
            "Grid data is exported as returned by the Sheets API; API cell payloads are not recalculated locally.",
        ],
    }
    files["manifest.json"] = _json_bytes(manifest)
    return files


def create_zip(files: dict[str, bytes]) -> bytes:
    """Create a ZIP archive from export file contents."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(files):
            archive.writestr(path, files[path])
    return buffer.getvalue()
