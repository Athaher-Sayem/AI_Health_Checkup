"""Attach local source evidence before uploaded bytes are deleted.

Only accepted result rows get a crop. Crops are limited in dimensions and bytes,
kept in the existing expiring in-memory result, and never written to disk.
"""

from __future__ import annotations

import base64
import io
import math
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageOps

from backend.config import get_settings
from backend.schemas.report import PageText, TestResult

MAX_CROPS = 80
MAX_CROP_BYTES = 60_000


def attach(results: list[TestResult], pages: list[PageText], path: Path, *, previews: bool = True) -> None:
    page_map = {page.page: page for page in pages}
    candidates = []
    for result in results:
        page = page_map.get(result.source_page)
        if page is None or not page.ocr_used:
            continue
        if result.extraction_method == "deterministic":
            result.extraction_method = "document-vision" if page.reader == "rapidocr" else page.reader
        matching = [region for region in page.regions if region.text.strip() == result.raw_line.strip()]
        if len(matching) != 1:
            if page.reader == "rapidocr":
                result.needs_review = True
                _reason(result, "The exact source row could not be located uniquely. Check the original report.")
            continue
        region = matching[0]
        result.source_bbox = region.bbox
        result.source_confidence = region.confidence
        if region.confidence < get_settings().vision_min_score or "?" in result.raw_line:
            result.needs_review = True
            _reason(result, "The source row contains uncertain text. Check each value, unit and reference range.")
        cells = result.raw_line.split("\t")
        if len(cells) == 4 and cells[2].strip() and result.unit is None:
            result.needs_review = True
            _reason(result, "The printed unit could not be recognised reliably. Verify the scale before comparing values.")
        candidates.append(result)
    if not candidates or not previews:
        return
    try:
        if path.suffix.lower() == ".pdf":
            with fitz.open(str(path)) as document:
                for page_number in sorted({result.source_page for result in candidates[:MAX_CROPS]}):
                    page = document.load_page(page_number - 1)
                    zoom = min(2.0, 2400 / max(page.rect.width, page.rect.height))
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                    with Image.open(io.BytesIO(pixmap.tobytes("png"))) as image:
                        _attach_crops(image, [r for r in candidates[:MAX_CROPS] if r.source_page == page_number])
        else:
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
            _attach_crops(image, candidates[:MAX_CROPS])
    except (OSError, ValueError, RuntimeError):
        # A preview failure must not erase the parsed report or expose file paths.
        for result in candidates:
            _reason(result, "Source preview is unavailable. Compare with your original report.")


def _reason(result: TestResult, message: str):
    if message not in result.review_reasons:
        result.review_reasons.append(message)


def _attach_crops(image: Image.Image, results: list[TestResult]):
    for result in results:
        left, top, right, bottom = result.source_bbox
        if not all(math.isfinite(value) and 0 <= value <= 1 for value in (left, top, right, bottom)):
            continue
        if left >= right or top >= bottom:
            continue
        box = (math.floor(left * image.width), math.floor(top * image.height),
               math.ceil(right * image.width), math.ceil(bottom * image.height))
        with image.crop(box) as crop:
            crop.thumbnail((640, 160), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            crop.convert("RGB").save(output, format="PNG")
            payload = output.getvalue()
        if len(payload) <= MAX_CROP_BYTES:
            result.source_image = "data:image/png;base64," + base64.b64encode(payload).decode("ascii")
