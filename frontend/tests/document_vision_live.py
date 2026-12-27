"""Browser + live API + actual neural models, using synthetic data only.

Requires both development servers. This uses the configured NLP provider and may
consume credits; it never uploads a real patient report. Deletes its own result.
"""

import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.verify_document_vision import synthetic_report


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5173"
    screenshots = Path(tempfile.gettempdir()) / "opencode" / "english-ui"
    screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.add_init_script("localStorage.setItem('theme', 'light')")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        report_ids = []
        def capture_upload(response):
            if response.url.endswith("/api/reports/upload") and response.ok:
                report_ids.append(response.json()["report_id"])
        page.on("response", capture_upload)
        try:
            page.goto(base)
            page.wait_for_load_state("networkidle")
            page.locator("input[type=file]").set_input_files({
                "name": "synthetic.png", "mimeType": "image/png", "buffer": synthetic_report(),
            })
            expect(page.get_by_role("heading", name="Report results", exact=True)).to_be_visible(timeout=240_000)
            expect(page.get_by_text("Local document vision", exact=True)).to_be_visible()
            for name in ["Hemoglobin", "HCT", "Glucose"]:
                expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()
            expect(page.get_by_text("10.2 g/dL", exact=True)).to_be_visible()
            expect(page.get_by_text("45 %", exact=True)).to_be_visible()
            expect(page.get_by_text("150 mg/dL", exact=True)).to_be_visible()
            assert page.locator(".test-card").count() == 3
            page.get_by_text("Compare with source image", exact=True).first.click()
            image = page.locator(".source-preview img").first
            expect(image).to_be_visible()
            assert image.evaluate("image => image.complete && image.naturalWidth > 1")
            for width, label in [(1440, "desktop"), (390, "mobile")]:
                page.set_viewport_size({"width": width, "height": 1000})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
                page.screenshot(path=str(screenshots / f"document-vision-live-{label}.png"), full_page=True, animations="disabled")
            page.get_by_role("button", name="Delete report", exact=True).click()
            expect(page.get_by_role("heading", name="Report deleted", exact=True)).to_be_visible()
            assert not errors, errors
            print("PASS: live browser upload, local neural vision, exact synthetic values, source preview, mobile layout and deletion.")
        finally:
            for report_id in report_ids:
                page.request.delete(f"{base}/api/reports/{report_id}")
            browser.close()


if __name__ == "__main__":
    main()
