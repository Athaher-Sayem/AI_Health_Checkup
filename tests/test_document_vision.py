"""The neural document reader must retain evidence instead of flattening columns."""

import importlib
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from backend.config import Settings, get_settings
from backend.services import ocr


def png():
    output = io.BytesIO()
    Image.new("RGB", (1000, 600), "white").save(output, format="PNG")
    return output.getvalue()


def detection(text, x, y, score=0.98, width=120):
    return ([[x, y], [x + width, y], [x + width, y + 20], [x, y + 20]], text, score)


def output(items):
    return SimpleNamespace(
        boxes=[item[0] for item in items], txts=[item[1] for item in items],
        scores=[item[2] for item in items],
    )


def test_default_reader_is_neural_not_tesseract(monkeypatch):
    monkeypatch.delenv("OCR_ENGINE", raising=False)
    assert Settings(_env_file=None).ocr_engine == "rapidocr"


def test_selected_neural_reader_is_used_even_when_tesseract_is_installed(monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "rapidocr")
    get_settings.cache_clear()
    expected = ocr.OcrReading(text="HCT 45 % 40-50", confidence=0.98, text_height_px=20)
    monkeypatch.setattr(ocr, "_tesseract_binary_present", lambda: True)
    monkeypatch.setattr(ocr, "_rapid_read_image", lambda data: expected, raising=False)
    try:
        assert ocr.read_image(png()) is expected
    finally:
        get_settings.cache_clear()


def vision():
    assert importlib.util.find_spec("backend.services.document_vision"), "Neural document reader is missing"
    return importlib.import_module("backend.services.document_vision")


def test_neural_boxes_rebuild_table_rows_and_preserve_source_regions(monkeypatch):
    reader = vision()
    items = [
        detection("Test", 20, 40), detection("Result", 300, 40),
        detection("Unit", 500, 40), detection("Reference", 700, 40),
        detection("Hemoglobin", 20, 100), detection("10.2", 300, 100),
        detection("g/dL", 500, 100), detection("12-16", 700, 100),
    ]
    monkeypatch.setattr(reader, "_predict", lambda image: output(list(reversed(items))))
    reading = reader.read_image(png())
    assert "Hemoglobin\t10.2\tg/dL\t12-16" in reading.text
    assert reading.engine == "rapidocr"
    assert reading.is_legible
    region = next(region for region in reading.regions if "Hemoglobin" in region.text)
    assert region.bbox == pytest.approx((0.02, 100 / 600, 0.82, 120 / 600))
    assert region.confidence == pytest.approx(0.98)


def test_uncertain_numeric_cell_cannot_be_promoted_to_a_fact(monkeypatch):
    reader = vision()
    items = [
        detection("Test", 20, 40), detection("Result", 300, 40),
        detection("Unit", 500, 40), detection("Reference", 700, 40),
        detection("Hemoglobin", 20, 100), detection("102", 300, 100, score=0.62),
        detection("g/dL", 500, 100), detection("12-16", 700, 100),
    ]
    monkeypatch.setattr(reader, "_predict", lambda image: output(items))
    reading = reader.read_image(png())
    assert "\t102\t" not in reading.text
    assert "Hemoglobin\t?\tg/dL\t12-16" in reading.text
    assert reading.warnings


def test_empty_model_output_is_an_empty_reading_not_an_exception(monkeypatch):
    reader = vision()
    monkeypatch.setattr(reader, "_predict", lambda image: output([]))
    reading = reader.read_image(png())
    assert reading.text == ""
    assert not reading.is_legible


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -1, 2])
def test_invalid_model_scores_fail_closed(monkeypatch, score):
    reader = vision()
    monkeypatch.setattr(reader, "_predict", lambda image: output([detection("Glucose 100 mg/dL 70-110", 20, 100, score)]))
    reading = reader.read_image(png())
    assert not reading.text


@pytest.mark.parametrize("bad_output", [None, SimpleNamespace(boxes=[]), SimpleNamespace(boxes=[], txts=["10.2"], scores=[])])
def test_incomplete_model_output_never_becomes_a_report_fact(monkeypatch, bad_output):
    reader = vision()
    monkeypatch.setattr(reader, "_predict", lambda image: bad_output)
    reading = reader.read_image(png())
    assert reading.text == ""
    assert not reading.is_legible


def test_model_runtime_failure_does_not_echo_input_or_vendor_details(monkeypatch):
    reader = vision()
    def fail(image):
        raise RuntimeError("patient Jane Example at C:/private/report.png")
    monkeypatch.setattr(reader, "_predict", fail)
    with pytest.raises(ocr.OcrUnavailableError) as error:
        reader.read_image(png())
    assert "Jane" not in str(error.value)
    assert "private" not in str(error.value)
