import importlib.util
import io
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from backend.intake import extract_file, ocr_image, template_from_layout
from backend.templates import render_sheet


@unittest.skipUnless(importlib.util.find_spec("rapidocr"), "OCR optional environment not installed")
class OcrIntegrationTest(unittest.TestCase):
    def test_real_ocr_reads_invoice_and_template_field_is_reusable(self):
        font = next((str(p) for p in [Path("C:/Windows/Fonts/arial.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")] if p.exists()), None)
        if not font:
            self.skipTest("A test font is required")
        canvas = Image.new("RGB", (1100, 390), "white")
        draw = ImageDraw.Draw(canvas)
        text_font = ImageFont.truetype(font, 48)
        for y, text in [(40, "Invoice No.: INV-OCR-007"), (150, "Buyer: Sample Trading"), (260, "Currency: USD")]:
            draw.text((40, y), text, fill="black", font=text_font)
        output = io.BytesIO()
        canvas.save(output, format="PNG")
        payload = output.getvalue()
        result = extract_file("sample.png", payload)
        values = {candidate["field"]: candidate["value"] for candidate in result["candidates"]}
        self.assertEqual(values["invoice_no"], "INV-OCR-007")
        self.assertEqual(values["currency"], "USD")
        template = template_from_layout("Test", "CI", result["blocks"], result["width"])
        rendered = render_sheet(template, {"fields": {"invoice_no": "NEW-888", "buyer_name": "New Buyer", "currency": "EUR"}, "items": []})
        texts = [cell["display"] for row in rendered["rows"] for cell in row["cells"]]
        self.assertTrue(any("NEW-888" in text for text in texts))
        self.assertFalse(any("INV-OCR-007" in text for text in texts))
