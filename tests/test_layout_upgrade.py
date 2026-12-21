import io
import tempfile
import unittest
from pathlib import Path

import httpx
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from PIL import Image, ImageDraw

from backend.app import create_app
from backend.excel_fidelity import can_fill_original_workbook, fill_original_workbook
from backend.image_template import image_template
from backend.intake import (
    extract_spatial_candidates,
    import_excel_template,
    infer_number_style,
    items_from_layout,
    parse_numeric_text,
)
from backend.templates import render_sheet
from backend.workbook import export_workbook, workbook_bytes


class P0ExtractionTest(unittest.TestCase):
    def test_maplewave_quotation_fields_currency_numbers_and_no_false_total_item(self):
        blocks = [
            {"text": "MAPLEWAVE", "score": 0.99, "box": [69, 31, 203, 54], "location": "img"},
            {"text": "QUOTATION", "score": 0.99, "box": [772, 25, 1004, 61], "location": "img"},
            {"text": "Ningbo Maplewave Homeware Co., Ltd.", "score": 0.99, "box": [29, 77, 490, 105], "location": "img"},
            {"text": "No.QT-2026-0816·2026-12-17", "score": 0.99, "box": [717, 69, 1005, 91], "location": "img"},
            {"text": "FROM", "score": 0.99, "box": [44, 153, 100, 176], "location": "img"},
            {"text": "TO", "score": 0.95, "box": [517, 152, 548, 176], "location": "img"},
            {"text": "Ningbo Maplewave Homeware", "score": 0.99, "box": [46, 179, 324, 203], "location": "img"},
            {"text": "Casa Verde Distribución S.L.", "score": 0.99, "box": [519, 179, 782, 201], "location": "img"},
            {"text": "No. 88 Jiangnan Rd, Ningbo, China", "score": 0.98, "box": [44, 204, 359, 230], "location": "img"},
            {"text": "Calle de Alcalá 120, Madrid, Spain", "score": 0.98, "box": [518, 204, 824, 230], "location": "img"},
            {"text": "IMG", "score": 0.99, "box": [86, 271, 129, 292], "location": "img"},
            {"text": "DESCRIPTION", "score": 0.99, "box": [131, 270, 262, 292], "location": "img"},
            {"text": "QTY", "score": 0.99, "box": [684, 268, 732, 295], "location": "img"},
            {"text": "PRICE", "score": 0.99, "box": [774, 268, 839, 294], "location": "img"},
            {"text": "AMOUNT", "score": 0.99, "box": [882, 269, 968, 292], "location": "img"},
            {"text": "1", "score": 0.99, "box": [54, 329, 70, 352], "location": "img"},
            {"text": "Stainless Steel Wok 32cm", "score": 0.98, "box": [134, 316, 391, 343], "location": "img"},
            {"text": "500", "score": 0.99, "box": [685, 326, 731, 354], "location": "img"},
            {"text": "$12.80", "score": 0.99, "box": [772, 327, 843, 353], "location": "img"},
            {"text": "$6,400.00", "score": 0.99, "box": [872, 327, 977, 355], "location": "img"},
            {"text": "304 Stainless", "score": 0.95, "box": [135, 343, 247, 366], "location": "img"},
            {"text": "2", "score": 0.99, "box": [51, 401, 72, 426], "location": "img"},
            {"text": "Ceramic Mug 350ml", "score": 0.99, "box": [134, 388, 336, 417], "location": "img"},
            {"text": "2,000", "score": 0.99, "box": [676, 399, 740, 428], "location": "img"},
            {"text": "$1.65", "score": 0.98, "box": [777, 399, 837, 427], "location": "img"},
            {"text": "$3,300.00", "score": 0.99, "box": [872, 399, 977, 427], "location": "img"},
            {"text": "Reactive Glaze", "score": 0.99, "box": [135, 417, 252, 436], "location": "img"},
            {"text": "3", "score": 0.99, "box": [51, 473, 71, 498], "location": "img"},
            {"text": "Bamboo Cutting Board", "score": 0.99, "box": [133, 461, 362, 490], "location": "img"},
            {"text": "1,000", "score": 0.99, "box": [677, 472, 738, 501], "location": "img"},
            {"text": "$4.20", "score": 0.99, "box": [775, 472, 838, 498], "location": "img"},
            {"text": "$4,200.00", "score": 0.99, "box": [872, 472, 977, 500], "location": "img"},
            {"text": "38x28x1.8 cm", "score": 0.95, "box": [135, 490, 267, 510], "location": "img"},
            {"text": "FOB NINGBO- USD · 3,500 PCS", "score": 0.91, "box": [42, 552, 330, 577], "location": "img"},
            {"text": "TOTAL: $13,900.00", "score": 0.99, "box": [723, 549, 990, 582], "location": "img"},
        ]
        cands, meta = extract_spatial_candidates(blocks, 1037, 606)
        by_field = {c['field']: c['value'] for c in cands}
        self.assertEqual(meta["doc_type"], "QT")
        self.assertEqual(meta["currency"], "USD")
        self.assertEqual(meta["number_style"], "dot")
        self.assertEqual(by_field["quote_no"], "QT-2026-0816")
        self.assertEqual(by_field["date"], "2026-12-17")
        self.assertEqual(by_field["seller_name"], "Ningbo Maplewave Homeware Co., Ltd.")
        self.assertEqual(by_field["buyer_name"], "Casa Verde Distribución S.L.")
        self.assertEqual(by_field["incoterm"], "FOB")
        self.assertEqual(by_field["incoterm_place"], "NINGBO")
        self.assertEqual(by_field["total_amount"], "13900.00")
        items = items_from_layout(blocks, default_unit=meta.get('default_unit'))
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["quantity"], "500")
        self.assertEqual(items[0]["unit_price"], "12.80")
        self.assertEqual(items[0]["amount"], "6400.00")
        self.assertEqual(items[0]["unit"], "PCS")
        self.assertIn("304 Stainless", items[0]["description"])
        self.assertEqual(items[1]["quantity"], "2000")
        self.assertIn("Reactive Glaze", items[1]["description"])
        self.assertNotIn("1 ", items[0]["description"])

    def test_currency_and_european_number_parsing(self):
        num, cur, unit = parse_numeric_text("€1.234,56", style="comma")
        self.assertEqual((num, cur, unit), ("1234.56", "EUR", None))
        num2, cur2, unit2 = parse_numeric_text("500 PCS", style="dot")
        self.assertEqual((num2, cur2, unit2), ("500", None, "PCS"))
        self.assertEqual(infer_number_style(["€1.234,56", "€12,50"]), "comma")


class P1LayoutFidelityTest(unittest.TestCase):
    def _make_ruled_doc(self, header_fill, title, doc_label, custom_label, headers):
        canvas = Image.new("RGB", (840, 960), "white")
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((30, 290, 810, 340), fill=header_fill)
        step = (810 - 30) // len(headers)
        xs = [30 + i * step for i in range(len(headers))] + [810]
        for x in xs:
            draw.line((x, 290, x, 700), fill="black", width=2)
        for y in (290, 340, 460, 580, 700):
            draw.line((30, y, 810, y), fill="black", width=2)
        draw.line((220, 150, 520, 150), fill="black", width=2)
        draw.line((220, 210, 520, 210), fill="black", width=2)
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        blocks = [
            {"text": title, "box": [260, 25, 580, 68]},
            {"text": doc_label, "box": [40, 120, 200, 148]},
            {"text": custom_label, "box": [40, 180, 200, 208]},
            {"text": "TOTAL", "box": [45, 620, 120, 650]},
        ]
        for idx, h in enumerate(headers):
            blocks.append({"text": h, "box": [xs[idx] + 8, 304, xs[idx + 1] - 8, 328]})
        return buf.getvalue(), blocks

    def test_distinct_company_forms_keep_their_own_colors_labels_and_grid(self):
        img_a, blk_a = self._make_ruled_doc("#1B365D", "PACKING LIST", "P/L No.:", "Container Ref:", ["No.", "Description", "Total Qty", "N.W.", "CBM"])
        img_b, blk_b = self._make_ruled_doc("#1F5E3B", "COMMERCIAL INVOICE", "Invoice No.:", "L/C Number:", ["Description", "Qty", "Unit Price", "Amount"])
        tmpl_a = image_template("CompanyA", "PL", img_a, blk_a, 840, 960)
        tmpl_b = image_template("CompanyB", "CI", img_b, blk_b, 840, 960)
        self.assertEqual(tmpl_a["style_import"], "grid-reconstructed")
        self.assertEqual(tmpl_b["style_import"], "grid-reconstructed")
        self.assertEqual(tmpl_a["type"], "PL")
        self.assertEqual(tmpl_b["type"], "CI")
        hdr_a = next(r for r in tmpl_a['rows'] if any('Description' in c.get('text', '') for c in r['cells']))
        hdr_b = next(r for r in tmpl_b['rows'] if any('Description' in c.get('text', '') for c in r['cells']))
        self.assertEqual(hdr_a["cells"][0]["style"]["fill"], "1B365D")
        self.assertEqual(hdr_b["cells"][0]["style"]["fill"], "1F5E3B")
        fields_a = {c.get('field') for r in tmpl_a['rows'] for c in r['cells'] if c.get('field')}
        fields_b = {c.get('field') for r in tmpl_b['rows'] for c in r['cells'] if c.get('field')}
        self.assertIn("custom_container_ref", fields_a)
        self.assertIn("custom_l_c_number", fields_b)
        self.assertNotEqual(len(hdr_a["cells"]), len(hdr_b["cells"]))


class P2ExcelFidelityAndWorkflowTest(unittest.IsolatedAsyncioTestCase):
    def _make_rich_xlsx(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "CustomInvoice"
        ws.oddHeader.center.text = "CONFIDENTIAL"
        ws.merge_cells("A1:E1")
        ws["A1"] = "COMMERCIAL INVOICE"
        ws["A1"].font = Font(name="Calibri", size=18, bold=True, color="1F4E78")
        ws["A2"] = "Invoice No."
        ws["B2"] = "OLD-001"
        ws["D2"] = "Buyer"
        ws["E2"] = "Old Buyer"
        headers = ["Item No.", "Description", "Qty", "Unit Price", "Amount"]
        for ci, h in enumerate(headers, 1):
            c = ws.cell(4, ci, h)
            c.fill = PatternFill("solid", fgColor="1F4E78")
            c.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        # Two blank template detail rows (rows 5-6) with custom fill and border
        for ri in (5, 6):
            ws.row_dimensions[ri].height = 24
            for ci in range(1, 6):
                c = ws.cell(ri, ci, None)
                c.fill = PatternFill("solid", fgColor="F2F6FC")
                c.border = Border(bottom=Side(style="thin", color="8FAADC"))
        ws.cell(7, 1, "TOTAL")
        ws.cell(7, 5, "=SUM(E5:E6)")
        for ci in range(1, 6):
            ws.cell(7, ci).border = Border(top=Side(style="medium", color="1F4E78"), bottom=Side(style="double", color="1F4E78"))
            ws.cell(7, ci).fill = PatternFill("solid", fgColor="D9E1F2")
        ws.merge_cells("A9:E9")
        ws["A9"] = "Authorized Signature / Footer"
        notes = wb.create_sheet("Notes")
        notes["A1"] = "Keep extra reference sheet"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_inplace_openpyxl_export_preserves_sheets_headers_borders_and_shifts_merges(self):
        raw_xlsx = self._make_rich_xlsx()
        template = import_excel_template("rich.xlsx", raw_xlsx, "CI", source_file_id="fid-1")
        self.assertTrue(can_fill_original_workbook(template, raw_xlsx))
        case = {
            "fields": {"ci_no": "CI-2026-99", "buyer_name": "Nordic Import AB", "currency": "USD"},
            "items": [{"sku": f"SKU-{i}", "description": f"Product {i}", "quantity": 10, "unit": "PCS", "unit_price": 5.5} for i in range(1, 6)],
        }
        sheet = render_sheet(template, case)
        exported = export_workbook(sheet, template=template, original_xlsx_bytes=raw_xlsx)
        wb = load_workbook(io.BytesIO(exported), data_only=False)
        self.assertEqual(wb.sheetnames, ["CustomInvoice", "Notes"])
        self.assertEqual(wb["Notes"]["A1"].value, "Keep extra reference sheet")
        ws = wb["CustomInvoice"]
        self.assertEqual(ws.oddHeader.center.text, "CONFIDENTIAL")
        self.assertEqual(ws["B2"].value, "CI-2026-99")
        self.assertEqual(ws["E2"].value, "Nordic Import AB")
        # 5 items expanded rows 5..9 (delta=+3), so TOTAL moved from row 7 -> row 10, merged footer from A9:E9 -> A12:E12
        self.assertEqual(ws["B9"].value, "Product 5")
        self.assertEqual(ws["E5"].data_type, "f")
        self.assertEqual(ws["E10"].data_type, "f")
        self.assertIn("E9", ws["E10"].value)
        self.assertEqual(ws["E10"].border.bottom.style, "double")
        self.assertIn("A12:E12", [str(r) for r in ws.merged_cells.ranges])
        self.assertEqual(ws["A12"].value, "Authorized Signature / Footer")
        # Draft mode inserts top banner and preserves original workbook fidelity
        draft_sheet = render_sheet(template, case, draft=True)
        draft_xlsx = export_workbook(draft_sheet, template=template, original_xlsx_bytes=raw_xlsx)
        dwb = load_workbook(io.BytesIO(draft_xlsx))
        self.assertEqual(dwb.sheetnames, ["CustomInvoice", "Notes"])
        self.assertEqual(dwb["CustomInvoice"]["A1"].value, "DRAFT / 草稿")
        self.assertIn("A13:E13", [str(r) for r in dwb["CustomInvoice"].merged_cells.ranges])

    async def test_api_document_clone_mode_and_excel_fidelity_export(self):
        raw_xlsx = self._make_rich_xlsx()
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(Path(directory), password="test-password-123")
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                self.assertEqual((await client.post("/api/auth/login", json={"password": "test-password-123"})).status_code, 200)
                # 1. Test purpose='document' (按原件生成单证) on .xlsx
                res = await client.post("/api/intake", files={"file": ("rich.xlsx", raw_xlsx)}, data={"purpose": "document", "doc_type": "CI"})
                self.assertEqual(res.status_code, 200)
                job = res.json()
                while job["status"] in {"queued", "processing"}:
                    job = (await client.get(f"/api/jobs/{job['id']}")).json()
                self.assertEqual(job["status"], "completed")
                payload = job["result"]
                self.assertIn("template", payload)
                self.assertIn("candidates", payload)
                self.assertTrue(payload["template"].get("source_xlsx_file_id"))
                # 2. Save the reconstructed template and export with 4 items via /api/exports
                saved_t = (await client.post("/api/templates", json=payload["template"])).json()
                case_body = {
                    "name": "Fidelity Export Test",
                    "fields": {"ci_no": "CI-777", "seller_name": "Seller", "buyer_name": "Buyer", "currency": "USD", "date": "2026-12-21"},
                    "items": [{"sku": f"S{i}", "description": f"Item {i}", "quantity": 2, "unit": "PCS", "unit_price": 10} for i in range(4)],
                    "external_documents": [],
                }
                saved_c = (await client.post("/api/cases", json=case_body)).json()
                exp = await client.post("/api/exports", json={"case": saved_c, "templates": [saved_t], "draft": False, "confirmation": "ok"})
                self.assertEqual(exp.status_code, 200, exp.text[:200] if exp.status_code != 200 else '')
                wb = load_workbook(io.BytesIO(exp.content))
                self.assertEqual(wb.sheetnames, ["CustomInvoice", "Notes"])
                self.assertEqual(wb["CustomInvoice"]["B2"].value, "CI-777")
                self.assertEqual(wb["CustomInvoice"]["E9"].border.bottom.style, "double")


if __name__ == "__main__":
    unittest.main()
