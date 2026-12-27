# Document vision + source-grounded NLP

## What changed

Images and scanned PDF pages now use local **RapidOCR 3.10.0 / ONNX Runtime
1.31.0**, with explicitly selected PP-OCRv5 mobile detection and English
recognition models. Tesseract is no longer selected just because it is installed.
Native PDF text remains preferable to recognising an image of the same text.

The pipeline is:

1. Read native PDF text, or detect and recognise image text locally.
2. Reconstruct rows from text-box coordinates. Keep uncertain cells as `?` rather
   than removing them and shifting neighbouring columns.
3. Parse locally, then optionally ask the configured NLP service to structure a
   bounded set of eligible laboratory rows.
4. Require model fields to match their exact source row, cell roles and spelling.
   Reject changed numbers, unit conversions, invented ranges and duplicate IDs.
   Existing local results cannot be overwritten. NLP-only additions require review.
5. Compare accepted, non-review values with the report's own ranges in Python.
6. Explain only non-review results in English. Show source crops for comparison.

## Setup

```powershell
python -m pip install -r requirements.txt
python scripts/verify_document_vision.py
```

The smoke test downloads missing pretrained weights on first use and runs actual
local inference on a synthetic three-row report. It checks exact values, units,
ranges, statuses, source pages and previews. It does not call a cloud AI service.
The model cache belongs to the installed RapidOCR package; do not commit weights.
Prepare the weights before a production deployment rather than relying on a first
user upload to download them.

Configure these in `.env` if desired:

```dotenv
OCR_ENGINE=rapidocr
VISION_MIN_SCORE=0.90
NLP_EXTRACTION_ENABLED=true
```

Use the application's existing Gemini or OpenAI-compatible provider settings for
NLP; no separate vision API key is needed. There is at most one structuring
request per report (40 eligible rows, 4096 output tokens, 30-second timeout).
If disabled, unconfigured, malformed, empty or unavailable, the local results are
preserved and the UI shows an appropriate notice. `meta.nlp_status` describes
what actually happened, not just whether an API key exists.

To explicitly test the configured NLP and explanation provider using synthetic
data only (this can consume provider credits):

```powershell
python scripts/verify_document_vision.py --with-nlp
```

## Evidence and privacy

- Image inference is local. Full report images, native page text, filenames and
  patient metadata are not sent for NLP structuring.
- Only known laboratory analyte rows with a restricted numeric/unit/label grammar
  enter the NLP prompt. Unknown tests remain local. This reduces disclosure risk;
  it is not a general-purpose clinical de-identification system.
- Only accepted test rows receive source previews. PNG crops are bounded to
  640×160 pixels / 60 KB each, at most 80 per report. No crop is written to disk.
- Crops share the report's existing in-memory expiry and deletion lifecycle.
  Uploaded originals are still deleted after analysis. No PHI is put in browser
  storage, URLs, model caches or application diagnostics.
- Deployment still requires appropriate access controls, transport security and
  provider agreements for healthcare data. Local vision alone is not a compliance
  certification.

## Safety and limitations

A recognition score is **not** a calibrated probability that a medical value is
correct. High-scoring errors remain possible. A missing, invalid or low-confidence
field, missing row provenance, or an NLP-only recovered row cannot automatically
receive a normal/high/low verdict. Compare the displayed crop with the original.

Use upright, clearly focused pages. EXIF orientation is respected, but per-line
180-degree classification is deliberately disabled: actual synthetic testing
showed it flipping short units (`g/dL` into `7p/6`) while retaining a high score.
No medical expectations are used to repair characters.

The current layout adapter is conservative and expects recognisable result/unit/
reference columns. Unusual layouts, handwriting, rotated pages, multi-line rows,
blur and glare may still require a better input image or manual review. The NLP
privacy allowlist intentionally excludes unknown tests from remote structuring.

The synthetic smoke test is not a real-world accuracy measurement. Before clinical
use, evaluate a held-out, manually labelled set of representative de-identified
reports. Measure exact-field precision/recall, rejected and missed rows, unit and
decimal errors, page attribution, false normal verdicts, latency and per-layout
failure rates. Do not advertise an accuracy percentage without that evidence.

## Rollback and verification

`OCR_ENGINE=tesseract` explicitly restores the legacy reader; install its system
binary and language files as documented in the README. `OCR_ENGINE=paddle` keeps
the legacy optional Paddle adapter. Neither is a silent fallback from RapidOCR.
`NLP_EXTRACTION_ENABLED=false` disables only the structuring request.

```powershell
python -m pytest -o addopts="" -q
python scripts/verify_document_vision.py
npm.cmd --prefix frontend run build
python frontend/tests/smoke.py http://localhost:5173
python frontend/tests/document_vision_live.py http://localhost:5173
```

The pytest regression suite pins the legacy engine for its existing engine-specific
fixtures. New vision tests opt into RapidOCR and exercise real layout conversion
against controlled model outputs. The separate synthetic smoke test runs the
actual installed neural models. Browser tests mock API data and exercise evidence
previews, uncertainty labels, both themes and mobile layouts.
The `document_vision_live.py` check exercises the live browser/API/model pipeline
using generated synthetic data and deletes its own result afterwards. It can use
the configured provider and consume API credits.

### Current workspace verification

Actual local vision and the configured NLP service were tested on three synthetic
rows (Hemoglobin, HCT and Glucose), with exact source-matched values, units and
reference ranges. A live browser upload also displayed the corresponding source
crop successfully on desktop and mobile. These are integration checks, not a
clinical dataset evaluation.

The shared system Python installation reports unrelated `pip check` conflicts:
`httpx2` requires a newer `idna`, `huggingface-hub` requires a newer `click`, and
`langchain-core` requires `packaging<26`. None of those packages was changed for
this feature. Prefer a project virtual environment; do not resolve another
project's shared dependencies by blindly upgrading/downgrading them here.
