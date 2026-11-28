from __future__ import annotations

from pathlib import Path
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
]
GOOGLE_SHEET_MIME_TYPE = "application/vnd.google-apps.spreadsheet"


class GoogleSheetsClient:
    """Small read-only wrapper around the Google Sheets and Drive APIs."""

    def __init__(self, credentials_file: Path) -> None:
        if not credentials_file.is_file():
            raise FileNotFoundError(
                f"Google service-account key not found: {credentials_file}"
            )

        credentials = service_account.Credentials.from_service_account_file(
            str(credentials_file),
            scopes=SCOPES,
        )
        self._sheets = build(
            "sheets", "v4", credentials=credentials, cache_discovery=False
        )
        self._drive = build(
            "drive", "v3", credentials=credentials, cache_discovery=False
        )

    def export_spreadsheet(self, spreadsheet_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return Drive metadata and the complete Sheets API response with grid data."""
        drive_metadata = (
            self._drive.files()
            .get(
                fileId=spreadsheet_id,
                fields="id,name,mimeType,modifiedTime,webViewLink",
                supportsAllDrives=True,
            )
            .execute()
        )
        if drive_metadata.get("mimeType") != GOOGLE_SHEET_MIME_TYPE:
            raise ValueError("The supplied file ID does not refer to a Google Spreadsheet.")

        spreadsheet = (
            self._sheets.spreadsheets()
            .get(spreadsheetId=spreadsheet_id, includeGridData=True)
            .execute()
        )
        return drive_metadata, spreadsheet
