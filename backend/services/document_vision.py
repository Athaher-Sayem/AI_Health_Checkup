"""Local PP-OCR document vision, retaining geometry and recognition evidence.

The pretrained models detect text and recognise characters. EXIF orientation,
layout reconstruction and uncertainty decisions are deterministic.
No image or OCR text is transmitted to a remote inference service.
"""

from __future__ import annotations

import importlib.util
import io
import math
import threading
from dataclasses import dataclass
from functools import lru_cache
from statistics import median

from PIL import Image, ImageOps

from backend.config import get_settings
from backend.schemas.report import TextRegion
from backend.services.ocr_layout import has_table_header, table_text

_INFERENCE_LOCK = threading.Lock()
MAX_DETECTIONS = 20_000


def is_available() -> bool:
    return all(importlib.util.find_spec(name) is not None for name in ("rapidocr", "onnxruntime"))


@lru_cache(maxsize=1)
def _engine():
    from rapidocr import RapidOCR, LangRec, ModelType, OCRVersion
    # Fix model versions/language rather than inheriting changing library defaults.
    return RapidOCR(params={
        "Global.log_level": "error", "Global.text_score": 0.0,
        # Per-crop 180-degree classification incorrectly flips short lab units
        # (g/dL -> 7p/6) even on upright reports. Keep EXIF orientation only.
        "Global.use_cls": False,
        "Global.max_side_len": 2400,
        "Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
        "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE, "Rec.lang_type": LangRec.EN,
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    })


def _predict(image: Image.Image):
    import numpy as np
    # RapidOCR's array input is BGR. Protect its mutable pipeline between requests.
    with _INFERENCE_LOCK:
        return _engine()(np.asarray(image)[:, :, ::-1].copy())


@dataclass(frozen=True)
class _Token:
    text: str
    score: float
    left: float
    top: float
    right: float
    bottom: float

    @property
    def cy(self):
        return (self.top + self.bottom) / 2


def _tokens(output, width: int, height: int) -> list[_Token]:
    boxes, texts, scores = (getattr(output, name, None) for name in ("boxes", "txts", "scores"))
    if boxes is None or texts is None or scores is None:
        return []
    if len(boxes) != len(texts) or len(texts) != len(scores) or len(texts) > MAX_DETECTIONS:
        return []
    tokens = []
    for box, text, score in zip(boxes, texts, scores):
        try:
            score = float(score)
            coordinates = [(float(point[0]), float(point[1])) for point in box]
            if len(coordinates) != 4 or not math.isfinite(score) or not 0 <= score <= 1:
                continue
            if not all(math.isfinite(value) for point in coordinates for value in point):
                continue
            left, right = min(p[0] for p in coordinates), max(p[0] for p in coordinates)
            top, bottom = min(p[1] for p in coordinates), max(p[1] for p in coordinates)
            left, top, right, bottom = max(0, left), max(0, top), min(width, right), min(height, bottom)
            text = " ".join(str(text).split())
            if not text or len(text) > 2000 or left >= right or top >= bottom:
                continue
            tokens.append(_Token(text, score, left, top, right, bottom))
        except (TypeError, ValueError, IndexError):
            continue
    return tokens


def _rows(tokens: list[_Token]) -> list[list[_Token]]:
    rows: list[list[_Token]] = []
    for token in sorted(tokens, key=lambda item: (item.cy, item.left)):
        if rows:
            previous = rows[-1]
            tolerance = min(token.bottom - token.top, median(t.bottom - t.top for t in previous)) * 0.5
            if abs(token.cy - median(t.cy for t in previous)) <= tolerance:
                previous.append(token)
                continue
        rows.append([token])
    return [sorted(row, key=lambda token: token.left) for row in rows]


def _reading(output, width: int, height: int, original_scale: float):
    from backend.services.ocr import OcrReading
    tokens = _tokens(output, width, height)
    if not tokens:
        return OcrReading("", None, None, engine="rapidocr")
    threshold = get_settings().vision_min_score
    # Keep uncertain tokens in the layout so deleting a cell cannot shift a column.
    data = {
        "text": [token.text for token in tokens],
        "left": [t.left for t in tokens], "top": [t.top for t in tokens],
        "width": [t.right - t.left for t in tokens], "height": [t.bottom - t.top for t in tokens],
        "conf": [100 * t.score if t.score >= threshold else 0 for t in tokens],
    }
    table = table_text(data)
    grouped = _rows(tokens)
    regions = []
    if table is not None or has_table_header(data):
        text = table or ""
        for line in text.splitlines():
            name = line.split("\t")[0].casefold()
            matching = [row for row in grouped if " ".join(t.text for t in row).casefold().startswith(name + " ")]
            if len(matching) == 1:
                regions.append(_region(line, matching[0], width, height))
    else:
        # Without column anchors, do not invent tab-separated cell ownership.
        for row in grouped:
            line = " ".join(t.text if t.score >= threshold else "?" for t in row)
            regions.append(_region(line, row, width, height))
        text = "\n".join(region.text for region in regions)
    warnings = ()
    if any(t.score < threshold for t in tokens):
        warnings = ("Some text was uncertain and was replaced with ?. Check these readings against the source image.",)
    return OcrReading(
        text=text, confidence=median(t.score for t in tokens),
        text_height_px=median(t.bottom - t.top for t in tokens) / original_scale,
        word_confidence=100 * median(t.score for t in tokens), word_count=len(tokens),
        engine="rapidocr", regions=tuple(regions), warnings=warnings,
    )


def _region(text, row, width, height) -> TextRegion:
    return TextRegion(text=text, confidence=min(t.score for t in row), bbox=(
        min(t.left for t in row) / width, min(t.top for t in row) / height,
        max(t.right for t in row) / width, max(t.bottom for t in row) / height,
    ))


def read_image(data: bytes):
    from backend.services.ocr import OcrUnavailableError
    with Image.open(io.BytesIO(data)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    scale = min(1.0, 2400 / max(image.size))
    if scale < 1:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    try:
        output = _predict(image)
    except Exception:
        # Runtime/provider errors may contain paths or input details. Never echo them.
        raise OcrUnavailableError(
            "Local document vision could not start. Install requirements.txt and prepare the RapidOCR models (see README)."
        ) from None
    return _reading(output, image.width, image.height, scale)
