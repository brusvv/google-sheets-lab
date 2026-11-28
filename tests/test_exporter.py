from __future__ import annotations

import json
import zipfile
from io import BytesIO

import pytest

from app.exporter import build_export_files, cell_a1, column_to_letters, create_zip


def sample_workbook():
    return {
        "spreadsheetId": "spreadsheet-123456789",
        "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/spreadsheet-123456789/edit",
        "properties": {"title": "Lab fixture", "locale": "ru_RU", "timeZone": "Europe/Moscow"},
        "sheets": [
            {
                "properties": {
                    "sheetId": 101,
                    "title": "Products",
                    "index": 0,
                    "gridProperties": {"rowCount": 20, "columnCount": 13, "frozenRowCount": 1},
                },
                "data": [
                    {
                        "startRow": 1,
                        "startColumn": 0,
                        "rowData": [
                            {
                                "values": [
                                    {"userEnteredValue": {"stringValue": "Mousepad A"}, "formattedValue": "Mousepad A"},
                                    {},
                                    {"userEnteredValue": {"formulaValue": "=J2*K2-L2"},
                                     "effectiveValue": {"numberValue": 1250},
                                     "formattedValue": "1 250,00 ₽",
                                     "userEnteredFormat": {"numberFormat": {"type": "CURRENCY"}}},
                                ]
                            },
                            {
                                "values": [
                                    {"dataValidation": {
                                        "condition": {"type": "TEXT_IS_VALID"},
                                        "strict": True,
                                        "showCustomUi": False,
                                    }},
                                ]
                            },
                        ],
                    }
                ],
            }
        ],
        "namedRanges": [{"name": "ProductsTable", "range": {"sheetId": 101}}],
    }


def test_column_to_letters_and_a1():
    assert column_to_letters(1) == "A"
    assert column_to_letters(26) == "Z"
    assert column_to_letters(27) == "AA"
    assert column_to_letters(703) == "AAA"
    assert cell_a1(3, 2) == "B3"
    with pytest.raises(ValueError):
        column_to_letters(0)


def test_export_indexes_formulas_validations_and_formats():
    files = build_export_files(
        drive_metadata={
            "id": "spreadsheet-123456789",
            "name": "Lab fixture",
            "mimeType": "application/vnd.google-apps.spreadsheet",
            "modifiedTime": "2026-11-28T00:00:00Z",
        },
        spreadsheet=sample_workbook(),
    )

    formula_payload = json.loads(files["formulas/all-formulas.json"])
    assert formula_payload["formula_count"] == 1
    assert formula_payload["formulas"][0]["cell"] == "C2"
    assert formula_payload["formulas"][0]["formula"] == "=J2*K2-L2"
    assert formula_payload["formulas"][0]["effective_value"] == {"numberValue": 1250}

    validation_payload = json.loads(files["validations.json"])
    assert validation_payload["validation_count"] == 1
    assert validation_payload["validations"][0]["cell"] == "A3"

    formatting_payload = json.loads(files["formatting.json"])
    assert formatting_payload["formatted_cell_count"] == 1

    sheet_payload = json.loads(files["sheets/Products-101.json"])
    assert "grid_data" in sheet_payload
    assert sheet_payload["grid_data"][0]["rowData"][0]["values"][2]["userEnteredValue"]["formulaValue"]


def test_zip_contains_manifest_and_sheet_files():
    files = build_export_files(
        drive_metadata={"id": "spreadsheet-123456789", "name": "Lab fixture"},
        spreadsheet=sample_workbook(),
    )
    archive = create_zip(files)

    with zipfile.ZipFile(BytesIO(archive)) as zipped:
        names = set(zipped.namelist())
        assert "manifest.json" in names
        assert "spreadsheet.json" in names
        assert "sheets/Products-101.json" in names
        manifest = json.loads(zipped.read("manifest.json"))
        assert manifest["summary"]["sheet_count"] == 1
        assert manifest["summary"]["formula_count"] == 1


def test_script_bundle_excludes_credentials(tmp_path):
    (tmp_path / "Code.gs").write_text("function hello() {}", encoding="utf-8")
    (tmp_path / ".clasprc.json").write_text("secret", encoding="utf-8")
    (tmp_path / "credentials.json").write_text("secret", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("ignored", encoding="utf-8")

    files = build_export_files(
        drive_metadata={"id": "spreadsheet-123456789", "name": "Lab fixture"},
        spreadsheet=sample_workbook(),
        script_bundle_dir=tmp_path,
        include_script_bundle=True,
    )
    assert "scripts/bundle/Code.gs" in files
    assert "scripts/bundle/.clasprc.json" not in files
    assert "scripts/bundle/credentials.json" not in files
    assert not any("node_modules" in name for name in files)


def test_script_bundle_requested_without_directory_fails():
    with pytest.raises(ValueError):
        build_export_files(
            drive_metadata={"id": "spreadsheet-123456789"},
            spreadsheet=sample_workbook(),
            include_script_bundle=True,
        )
