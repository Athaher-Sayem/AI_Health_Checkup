"""NLP may structure source text; it may not create, repair or relocate numbers."""

import importlib
import json

import pytest

from backend.schemas.report import PageText
from backend.services import extractor, validator


@pytest.fixture(autouse=True)
def enable_nlp(monkeypatch):
    from backend.config import get_settings
    monkeypatch.setenv("NLP_EXTRACTION_ENABLED", "true")
    get_settings.cache_clear()


def nlp():
    assert importlib.util.find_spec("backend.services.document_nlp"), "Grounded NLP extractor is missing"
    return importlib.import_module("backend.services.document_nlp")


def page(text):
    return [PageText(page=2, text=text, ocr_used=True)]


def row(**changes):
    result = {"source_id": "2:0", "test_name": "Hemoglobin", "value_text": "10.2", "unit": "g/dL", "reference_text": "12-16"}
    return result | changes


def test_nlp_can_structure_a_labelled_row_without_changing_any_field():
    service = nlp()
    sources = service.build_sources(page("Hemoglobin: result 10.2 g/dL; reference 12-16"))
    results, rejected = service.ground_rows([row()], sources)
    assert rejected == 0
    assert len(results) == 1
    assert results[0].value == 10.2
    assert results[0].source_page == 2
    assert results[0].reference.low == 12
    assert results[0].reference.high == 16
    assert results[0].needs_review
    assert validator.apply_validation(results)[0].status.value == "unknown"


@pytest.mark.parametrize("changes", [
    {"value_text": "102"}, {"reference_text": "13-17"}, {"unit": "mg/dL"},
    {"test_name": "Glucose"}, {"source_id": "99:0"}, {"value_text": "12", "reference_text": "10.2-16"},
    {"status": "normal"},
])
def test_hallucinated_or_swapped_fields_are_rejected(changes):
    service = nlp()
    sources = service.build_sources(page("Hemoglobin\t10.2\tg/dL\t12-16"))
    results, rejected = service.ground_rows([row(**changes)], sources)
    assert results == []
    assert rejected == 1


def test_duplicate_source_ids_are_rejected_instead_of_selecting_one():
    service = nlp()
    sources = service.build_sources(page("Hemoglobin\t10.2\tg/dL\t12-16"))
    results, rejected = service.ground_rows([row(), row()], sources)
    assert results == []
    assert rejected == 2


def test_flat_row_cannot_change_unit_case():
    service = nlp()
    sources = service.build_sources(page("TSH: result 4 mIU/mL; reference 0.4-4.5"))
    results, rejected = service.ground_rows([row(test_name="TSH", value_text="4", unit="MIU/mL", reference_text="0.4-4.5")], sources)
    assert results == []
    assert rejected == 1


def test_lab_row_with_an_extra_unlabelled_identifier_never_enters_prompt():
    service = nlp()
    sources = service.build_sources(page("Hemoglobin 10.2 g/dL 12-16 123456"))
    assert sources == {}


def test_prompts_contain_lab_rows_only_not_patient_details():
    service = nlp()
    sources = service.build_sources(page(
        "Patient Name: Jane Example\nPatient ID 123456\nAge: 42\n"
        "Hemoglobin\t10.2\tg/dL\t12-16\n"
        "Glucose 100 mg/dL 70-110 Patient Jane Example\n"
        "Glucose 100 mg/dL 70-110 Jane Example\n"
        "WBC 5000 /cumm 4000-11000 email: patient@example.com\n"
        "HCT 45 % 40-50 phone 0123456789"
    ))
    prompt = service.build_prompt(sources)
    assert "Hemoglobin" in prompt
    for secret in ["Jane", "123456", "42", "patient@example.com", "0123456789"]:
        assert secret not in prompt
    assert "Do not" in service.SYSTEM_INSTRUCTION


def test_nlp_failure_preserves_deterministic_results(monkeypatch):
    service = nlp()
    from backend.config import get_settings
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setenv("AI_BASE_URL", "https://example.invalid/v1")
    get_settings.cache_clear()
    pages = page("Hemoglobin\t10.2\tg/dL\t12-16")
    baseline = extractor.extract_tests(pages).results
    def fail(*args, **kwargs):
        raise service.gemini_client.GeminiError("provider unavailable")
    monkeypatch.setattr(service.gemini_client, "call_structured", fail, raising=False)
    try:
        outcome = service.extract(pages, baseline)
        assert outcome.results == baseline
        assert outcome.status == "unavailable"
        assert outcome.warnings
    finally:
        get_settings.cache_clear()


def test_nlp_confirmation_does_not_replace_verified_fields(monkeypatch):
    service = nlp()
    from backend.config import get_settings
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setenv("AI_BASE_URL", "https://example.invalid/v1")
    get_settings.cache_clear()
    pages = page("Hemoglobin\t10.2\tg/dL\t12-16")
    baseline = extractor.extract_tests(pages).results
    monkeypatch.setattr(service.gemini_client, "call_structured", lambda *a, **kw: json.dumps({"rows": [row()]}), raising=False)
    try:
        outcome = service.extract(pages, baseline)
        assert outcome.status == "completed"
        assert outcome.results[0].value == baseline[0].value
        assert outcome.results[0].nlp_checked
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize("reply", ['{"rows": []}', 'not JSON', '{"rows": "wrong"}', '{"rows": [], "extra": true}'])
def test_empty_or_malformed_model_output_is_not_reported_as_success(monkeypatch, reply):
    service = nlp()
    from backend.config import get_settings
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setenv("AI_BASE_URL", "https://example.invalid/v1")
    get_settings.cache_clear()
    pages = page("Hemoglobin\t10.2\tg/dL\t12-16")
    baseline = extractor.extract_tests(pages).results
    monkeypatch.setattr(service.gemini_client, "call_structured", lambda *a, **kw: reply, raising=False)
    try:
        outcome = service.extract(pages, baseline)
        assert outcome.results == baseline
        assert outcome.status != "completed"
        assert outcome.warnings
    finally:
        get_settings.cache_clear()
