# Document vision + NLP implementation plan

**Goal:** Replace the default Tesseract image reader with local pretrained document vision, add source-grounded NLP structuring, and show uncertain readings and source crops in English.

**Architecture:** RapidOCR 3.10.0 + ONNX Runtime 1.31.0 run PP-OCR locally. Native PDF text remains the preferred source. A bounded, text-only NLP request uses the existing configured provider; identifiers and whole pages are excluded. Python verifies every proposed field against the same source row before deterministic range comparison. Missing services never manufacture data.

**Approved scope:** User requested “build this, use document vision + NLP” after agreeing to source snippets, uncertainty warnings, and deterministic validation. No custom model training or accuracy guarantee.

## Constraints and acceptance
- Images never go to a cloud service. Only allowlisted laboratory rows may enter NLP prompts.
- Preserve numbers, units, ranges, original page numbers and source coordinates. Reject additions, swapped columns, changed decimals and duplicate source IDs.
- Low-confidence readings and NLP-only recovered rows require review and cannot receive a normal/high/low classification automatically.
- Model failures keep deterministic results and expose an English fallback notice.
- Retain existing upload validation, temporary-file deletion and in-memory expiry. Source crops are bounded PNGs, never saved to disk.
- Test native PDFs, images, scanned/mixed PDFs, missing models, malformed NLP JSON, privacy, uncertainty, and responsive evidence display.
- Recognition scores are not accuracy probabilities. No medical-accuracy claim without a labelled held-out dataset.

## Implementation slices
1. **Local vision:** Add `document_vision.py`, source-region schemas and explicit `OCR_ENGINE` routing. Pin dependencies. Verify model output conversion, row layout, coordinates and low-confidence masking with tests before implementation.
2. **Grounded NLP:** Add `document_nlp.py` and a separate system/schema option to the existing AI client. Test privacy filters, exact source-field checks, hallucination rejection, duplicate handling and offline/provider-failure fallback before implementation.
3. **Evidence and integration:** Carry reader/regions through image and PDF reading. Attach bounded source crops and review reasons, then run deterministic validation. Expose reader/NLP state in health and analysis responses. Test API cleanup and no key behavior.
4. **English UI and verification:** Show reader/NLP state, source crops and review warnings without treating recognition scores as medical certainty. Extend browser smoke tests. Run all regression tests, production build, browser flows and an actual local-model synthetic-report smoke test.

## Evaluation and rollback
Use synthetic, manually specified reports for the first actual-model smoke test. Compare exact fields and page attribution, not just test count. Real-world accuracy remains unmeasured until the user supplies representative de-identified reports and corrected labels. `OCR_ENGINE=tesseract` restores the legacy reader explicitly; `NLP_EXTRACTION_ENABLED=false` disables the extra text-structuring request.
