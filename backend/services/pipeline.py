"""End-to-end analysis pipeline.

    read document -> extract text -> extract tests -> validate (Python)
    -> explain (Gemini) -> contradiction check -> summary

The AI stage is optional and additive. If no key is configured, or the call
fails, or the model contradicts the verified facts, the report is still returned
with fully deterministic results and a visible notice.
"""

from __future__ import annotations

import logging

from backend.config import get_settings
from backend.schemas.report import (
    DocumentKind,
    ExtractionMeta,
    PageText,
    ReportRecord,
    ResultStatus,
)
from backend.services import (
    gemini_client,
    medical_explainer,
    ocr,
    pdf_processor,
    report_summary,
    validator,
    document_nlp,
    document_evidence,
)
from backend.services.extractor import extract_tests
from backend.utils.file_handler import TempUpload

logger = logging.getLogger(__name__)

#: After a contradiction we ask the model once more, with the verified status
#: spelled out as non-negotiable. It still cannot change the displayed value.
MAX_REGENERATIONS = 1

_REGENERATION_HINT = (
    "\n\nWarning: the previous response stated an incorrect status. "
    "The supplied 'status' values are already verified and must be copied exactly. "
    "Do not change any numbers or ranges. Write explanations in English only."
)


def _read_document(upload: TempUpload) -> tuple[list[PageText], DocumentKind, list[str]]:
    """Read a PDF or image upload into per-page text."""
    warnings: list[str] = []

    if upload.extension == ".pdf":
        result = pdf_processor.extract_pdf(str(upload.path))
        return result.pages, result.kind, result.warnings

    # Image upload.
    data = upload.path.read_bytes()
    kind = DocumentKind.IMAGE
    reading = None
    try:
        reading = ocr.read_image(data)
        text, confidence = reading.text, reading.confidence
        warnings.extend(reading.warnings)
    except ocr.OcrUnavailableError as exc:
        warnings.append(f"The image text could not be read ({exc}).")
        text, confidence = "", None
    else:
        if (
            reading.text_height_px is not None or reading.word_confidence is not None
        ) and not reading.is_legible:
            # The picture was too small to read. Say so, and do not report
            # what could not be read.
            warnings.append(ocr.LOW_RESOLUTION_WARNING)
            text, confidence = "", None

    if not text.strip():
        warnings.append("No text could be read from the image.")

    page = PageText(page=1, text=text, ocr_used=True, ocr_confidence=confidence,
                    reader=reading.engine if reading else get_settings().ocr_engine,
                    regions=list(reading.regions) if reading and text else [],
                    legible=reading.is_legible if reading else False,
                    text_height_px=reading.text_height_px if reading else None,
                    word_confidence=reading.word_confidence if reading else None,
                    word_count=reading.word_count if reading else None)
    return [page], kind, warnings


def _explain(results, meta: ExtractionMeta):
    """Run the AI explanation stage.

    Returns ``(explanations, validation_report, ai_enabled, ai_error,
    ai_notice)``. A notice says the AI answered but not for every result; an
    error says it could not be used at all.
    """
    if not results:
        return [], medical_explainer.empty_validation(results), False, None, None
    if not get_settings().has_ai_key:
        return (
            [],
            medical_explainer.empty_validation(results, checked=False),
            False,
            "No API key is configured for AI explanations.",
            None,
        )

    # Uncertain readings are visible for review, but not explained as facts.
    results = [result for result in results if not result.needs_review]
    if not results:
        return [], medical_explainer.empty_validation(results), False, None, None
    prompt = medical_explainer.build_user_prompt(results)
    collected: list[str] = []

    for attempt in range(MAX_REGENERATIONS + 1):
        try:
            raw = gemini_client.call_gemini(prompt)
            parsed = medical_explainer.parse_explanations(raw)
        except (gemini_client.GeminiError, medical_explainer.GeminiUnavailableError) as exc:
            return (
                [],
                medical_explainer.empty_validation(results, checked=False),
                True,
                str(exc),
                None,
            )

        messages, contradicted = medical_explainer.detect_contradictions(results, parsed)
        collected.extend(messages)

        if not contradicted:
            blocks = medical_explainer.build_explanation_blocks(results, parsed)
            validation = medical_explainer.empty_validation(results, checked=True)
            validation.contradictions = collected
            validation.repaired = attempt > 0
            return blocks, validation, True, None, _partial_notice(blocks)

        # The model disagreed with our verified status. Keep our value, record
        # the conflict, and try once more with the status made explicit.
        logger.warning("AI explanation contradicted verified results; regenerating")
        if attempt >= MAX_REGENERATIONS:
            # Give up on model prose rather than show something contradicted.
            validation = medical_explainer.empty_validation(results, checked=True)
            validation.contradictions = collected
            validation.repaired = attempt > 0
            return [], validation, True, None, None

        prompt = medical_explainer.build_user_prompt(results) + _REGENERATION_HINT

    return (
        [],
        medical_explainer.empty_validation(results, checked=True),
        True,
        None,
        None,
    )


def _partial_notice(blocks) -> str | None:
    """Say so when the model answered for only some of the results.

    A reply that was cut off still carries the explanations it did finish, so
    it is not an error - but the missing ones must not look explained.
    """
    missing = sum(1 for block in blocks if not block.simple_explanation)
    if not missing:
        return None
    return f"The AI explanation is incomplete: explanations for {missing} test(s) are missing."


def analyze_upload(upload: TempUpload) -> ReportRecord:
    """Run the full pipeline for one uploaded report."""
    pages, kind, warnings = _read_document(upload)

    extraction = extract_tests(pages)
    document_evidence.attach(extraction.results, pages, upload.path, previews=False)
    structured = document_nlp.extract(pages, extraction.results)
    warnings.extend(structured.warnings)
    if not structured.results:
        warnings.extend(extraction.warnings)
    document_evidence.attach(structured.results, pages, upload.path)

    # Deterministic authority for every status.
    results = validator.apply_validation(structured.results)
    counts = validator.count_results(results)
    groups = validator.group_results(results)
    if any(page.ocr_used for page in pages):
        warnings.append(
            "Check the automatically read values, units, and ranges against the original report. "
            "We cannot confirm that every row was read completely."
        )
        if counts.unknown:
            warnings.append(
                "Some values, units, or ranges are uncertain. Their status has not been guessed."
            )

    meta = ExtractionMeta(
        document_kind=kind,
        ocr_used=any(page.ocr_used for page in pages),
        page_count=len(pages),
        extractor=("document-vision" if any(page.reader == "rapidocr" for page in pages) else "deterministic")
        + ("+nlp" if any(result.nlp_checked for result in results) else ""),
        warnings=warnings,
        readers=list(dict.fromkeys(page.reader for page in pages)),
        nlp_status=structured.status,
        review_required=sum(result.needs_review for result in results),
    )

    explanations, validation, ai_enabled, ai_error, ai_notice = _explain(results, meta)

    summary = report_summary.build_summary(results, counts)

    return ReportRecord(
        report_id=upload.report_id,
        filename=upload.filename,
        created_at=_now(),
        meta=meta,
        counts=counts,
        groups=groups,
        results=results,
        summary=summary,
        explanations=explanations,
        validation=validation,
        ai_enabled=ai_enabled,
        ai_error=ai_error,
        ai_notice=ai_notice,
        pages=pages,
    )


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)
