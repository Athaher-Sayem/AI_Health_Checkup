"""End-to-end provenance, uncertainty, native/scanned pages and cleanup."""

import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from backend.schemas import report as schema
from backend.services import ocr
from backend.utils import file_handler


@pytest.fixture(autouse=True)
def enable_nlp(monkeypatch):
    from backend.config import get_settings
    monkeypatch.setenv("NLP_EXTRACTION_ENABLED", "true")
    get_settings.cache_clear()


def region(text, confidence=0.98):
    assert hasattr(schema, "TextRegion"), "Source regions are missing"
    return schema.TextRegion(text=text, bbox=(0.05, 0.2, 0.95, 0.3), confidence=confidence)


def image_bytes():
    out = io.BytesIO()
    Image.new("RGB", (1000, 600), "white").save(out, format="PNG")
    return out.getvalue()


def upload_and_analyze(client, payload, filename="report.png"):
    uploaded = client.post("/api/reports/upload", files={"file": (filename, payload)})
    assert uploaded.status_code == 200
    report_id = uploaded.json()["report_id"]
    response = client.post("/api/reports/analyze", json={"report_id": report_id})
    assert response.status_code == 200
    assert not file_handler.temp_path_for(report_id).exists()
    return report_id, response.json()


def test_image_result_carries_bounded_crop_and_reader_metadata(monkeypatch, no_ai):
    line = "Hemoglobin\t10.2\tg/dL\t12-16"
    monkeypatch.setattr(ocr, "read_image", lambda data: ocr.OcrReading(
        text=line, confidence=0.98, text_height_px=20, word_confidence=98,
        engine="rapidocr", regions=(region(line),),
    ))
    with TestClient(app) as client:
        report_id, data = upload_and_analyze(client, image_bytes())
        result = data["results"][0]
        assert data["meta"]["readers"] == ["rapidocr"]
        assert data["meta"]["nlp_status"] == "not_configured"
        assert result["source_confidence"] == 0.98
        assert result["source_bbox"] == [0.05, 0.2, 0.95, 0.3]
        assert result["status"] == "low"
        assert result["source_image"].startswith("data:image/png;base64,")
        crop = Image.open(io.BytesIO(base64.b64decode(result["source_image"].split(",", 1)[1])))
        assert crop.width <= 640 and crop.height <= 160
        assert len(result["source_image"]) < 90_000
        stored = client.get(f"/api/reports/{report_id}").json()
        assert stored["results"][0]["source_image"] == result["source_image"]
        client.delete(f"/api/reports/{report_id}")
        assert client.get(f"/api/reports/{report_id}").status_code == 404


def test_uncertain_reading_is_not_classified_as_normal(monkeypatch, no_ai):
    line = "Hemoglobin\t14\tg/dL\t12-16"
    monkeypatch.setattr(ocr, "read_image", lambda data: ocr.OcrReading(
        text=line, confidence=0.98, text_height_px=20, word_confidence=98,
        engine="rapidocr", regions=(region(line, confidence=0.65),),
    ))
    with TestClient(app) as client:
        _, data = upload_and_analyze(client, image_bytes())
        result = data["results"][0]
        assert result["needs_review"]
        assert result["review_reasons"]
        assert result["status"] == "unknown"
        assert data["counts"]["normal"] == 0
        assert data["meta"]["review_required"] == 1
        assert "14" not in " ".join(data["summary"]["bullets"])


def test_scan_keeps_real_page_number_and_cropped_evidence(monkeypatch, no_ai):
    import pymupdf
    line = "Hemoglobin\t10.2\tg/dL\t12-16"
    monkeypatch.setattr(ocr, "read_image", lambda data: ocr.OcrReading(
        text=line, confidence=0.98, text_height_px=20, word_confidence=98,
        engine="rapidocr", regions=(region(line),),
    ))
    document = pymupdf.open()
    first = document.new_page()
    first.insert_text((50, 50), "HCT 45 % 40-50")
    second = document.new_page()
    second.insert_image(second.rect, stream=image_bytes())
    data = document.tobytes()
    document.close()
    with TestClient(app) as client:
        _, data = upload_and_analyze(client, data, "mixed.pdf")
        results = {result["test_name"]: result for result in data["results"]}
        assert results["HCT"]["source_page"] == 1
        assert results["Hemoglobin"]["source_page"] == 2
        assert results["Hemoglobin"]["source_image"]
        assert set(data["meta"]["readers"]) == {"native-text", "rapidocr"}


def test_neural_health_is_reported_without_loading_weights(monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "rapidocr")
    from backend.config import get_settings
    get_settings.cache_clear()
    with TestClient(app) as client:
        try:
            data = client.get("/api/health").json()
            assert data["document_reader"] == "rapidocr"
            assert isinstance(data["document_vision_available"], bool)
            assert isinstance(data["nlp_configured"], bool)
        finally:
            get_settings.cache_clear()


def test_misrecognised_unit_does_not_receive_a_range_verdict(monkeypatch, no_ai):
    line = "Hemoglobin\t10.2\t7p/6\t12-16"
    monkeypatch.setattr(ocr, "read_image", lambda data: ocr.OcrReading(
        text=line, confidence=0.98, text_height_px=20, word_confidence=98,
        engine="rapidocr", regions=(region(line),),
    ))
    with TestClient(app) as client:
        _, data = upload_and_analyze(client, image_bytes())
        assert data["results"][0]["needs_review"]
        assert data["results"][0]["status"] == "unknown"


def test_text_reading_shows_neural_reader_and_scores(monkeypatch):
    line = "Hemoglobin\t10.2\tg/dL\t12-16"
    monkeypatch.setattr(ocr, "read_image", lambda data: ocr.OcrReading(
        text=line, confidence=0.98, text_height_px=20, word_confidence=98,
        engine="rapidocr", regions=(region(line),), warnings=("Check the original report.",),
    ))
    with TestClient(app) as client:
        response = client.post("/api/reports/read-text", files={"file": ("report.png", image_bytes())})
        assert response.status_code == 200
        data = response.json()
        assert data["pages"][0]["reader"] == "rapidocr"
        assert data["pages"][0]["median_word_confidence"] == 98
        assert "Check the original report." in data["warnings"]


def test_selectable_header_does_not_hide_a_scanned_report_body(monkeypatch, no_ai):
    import pymupdf
    line = "Hemoglobin\t10.2\tg/dL\t12-16"
    monkeypatch.setattr(ocr, "read_image", lambda data: ocr.OcrReading(
        text=line, confidence=0.98, text_height_px=20, word_confidence=98,
        engine="rapidocr", regions=(region(line),),
    ))
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((50, 30), "Synthetic laboratory report")
    page.insert_image(pymupdf.Rect(0, 80, 595, 750), stream=image_bytes())
    payload = document.tobytes()
    document.close()
    with TestClient(app) as client:
        _, data = upload_and_analyze(client, payload, "header-and-scan.pdf")
        assert data["meta"]["ocr_used"]
        assert data["results"][0]["test_name"] == "Hemoglobin"


def test_scanned_pdf_diagnostics_do_not_claim_unreadable_text_is_legible(monkeypatch):
    import pymupdf
    monkeypatch.setattr(ocr, "read_image", lambda data: ocr.OcrReading(
        text="blurred", confidence=0.2, text_height_px=4, word_confidence=20, engine="rapidocr",
    ))
    document = pymupdf.open()
    page = document.new_page()
    page.insert_image(page.rect, stream=image_bytes())
    payload = document.tobytes()
    document.close()
    with TestClient(app) as client:
        response = client.post("/api/reports/read-text", files={"file": ("blurred.pdf", payload)})
        assert response.status_code == 200
        reading = response.json()["pages"][0]
        assert reading["legible"] is False
        assert reading["median_word_confidence"] == 20
