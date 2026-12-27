"""Actual local-model smoke test using a synthetic, manually specified report.

Run from the repository root: python scripts/verify_document_vision.py
No patient data, cloud inference, or report files are used or persisted.
The first run may download the pinned pretrained PP-OCR weights.
"""

import os
import sys
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf as fitz
from fastapi.testclient import TestClient

from backend.config import get_settings
from backend.main import app


def synthetic_report():
    document = fitz.open()
    page = document.new_page(width=1000, height=650)
    page.insert_text((50, 50), "Synthetic laboratory report", fontsize=24)
    rows = [
        ("Test", "Result", "Unit", "Reference"),
        ("Hemoglobin", "10.2", "g/dL", "12-16"),
        ("HCT", "45", "%", "40-50"),
        ("Glucose", "150", "mg/dL", "70-110"),
    ]
    for index, row in enumerate(rows):
        for x, text in zip((50, 400, 580, 760), row):
            page.insert_text((x, 120 + index * 65), text, fontsize=20)
    payload = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False).tobytes("png")
    document.close()
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-nlp", action="store_true", help="Use the configured provider with synthetic rows only (may consume credits)")
    args = parser.parse_args()
    os.environ["OCR_ENGINE"] = "rapidocr"
    os.environ["NLP_EXTRACTION_ENABLED"] = "true"
    if not args.with_nlp:
        os.environ["GEMINI_API_KEY"] = ""
        os.environ["AI_API_KEY"] = ""
        os.environ["AI_BASE_URL"] = ""
    get_settings.cache_clear()
    if args.with_nlp and not get_settings().has_ai_key:
        raise RuntimeError("Configure an AI provider before using --with-nlp.")
    with TestClient(app) as client:
        upload = client.post("/api/reports/upload", files={"file": ("synthetic.png", synthetic_report(), "image/png")})
        upload.raise_for_status()
        report_id = upload.json()["report_id"]
        try:
            response = client.post("/api/reports/analyze", json={"report_id": report_id})
            response.raise_for_status()
            data = response.json()
            rows = {row["test_name"]: row for row in data["results"]}
            expected = {
                "Hemoglobin": (10.2, "g/dL", 12, 16, "low"),
                "HCT": (45, "%", 40, 50, "normal"),
                "Glucose": (150, "mg/dL", 70, 110, "high"),
            }
            assert set(rows) == set(expected), (list(rows), data["meta"]["warnings"])
            for name, wanted in expected.items():
                row = rows[name]
                actual = (row["value"], row["unit"], row["reference"]["low"], row["reference"]["high"], row["status"])
                assert actual == wanted, (name, actual, wanted)
                assert row["source_image"] and row["source_page"] == 1
            assert data["meta"]["readers"] == ["rapidocr"]
            assert data["meta"]["review_required"] == 0
            if args.with_nlp:
                assert data["meta"]["nlp_status"] == "completed", data["meta"]["warnings"]
                assert all(row["nlp_checked"] for row in rows.values())
                print("PASS: configured NLP provider structured all 3 synthetic rows and every field matched its source.")
            print("PASS: actual local document vision read 3/3 synthetic rows with exact values, units, ranges, statuses and source crops.")
            print("This is a synthetic smoke test, not a medical-accuracy benchmark.")
        finally:
            client.delete(f"/api/reports/{report_id}")


if __name__ == "__main__":
    main()
