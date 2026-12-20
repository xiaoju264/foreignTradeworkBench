import io
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from backend.storage import Store, Conflict
from backend.intake import extract_file, import_excel_template, field_candidates, template_from_layout, items_from_layout
from backend.audit import audit_case
from backend.templates import builtin_templates


class ServiceTest(unittest.TestCase):
    def test_template_trash_can_restore_without_losing_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory))
            original=store.create_template(builtin_templates()[0])
            trashed=store.trash_template(original["id"],original["revision"])
            self.assertEqual(store.list_templates(),[])
            self.assertEqual(store.list_trashed_templates()[0]["id"],original["id"])
            with self.assertRaises(KeyError):
                store.get_template(original["id"])
            with self.assertRaises(Conflict):
                store.restore_template(original["id"],original["revision"])
            restored=store.restore_template(trashed["id"],trashed["revision"])
            self.assertEqual(restored["revision"],3)
            self.assertEqual(restored["rows"],original["rows"])
            self.assertEqual(store.list_trashed_templates(),[])
            self.assertEqual(len(store.list_versions(original["id"])),3)

    def test_stale_save_cannot_replace_saved_business(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            record = store.create_case({"name": "Order A", "fields": {"buyer_name": "ABC"}, "items": []})
            next_record = store.save_case(record["id"], record["revision"], {**record, "name": "Order B"})
            with self.assertRaises(Conflict):
                store.save_case(record["id"], record["revision"], {**record, "name": "stale"})
            self.assertEqual(store.get_case(record["id"])["name"], "Order B")
            self.assertEqual(next_record["revision"], 2)

    def test_excel_raw_data_maps_labeled_fields_and_product_rows(self):
        book = Workbook()
        ws = book.active
        ws.append(["Commercial Invoice"])
        ws.append(["Invoice No.", "INV-001"])
        ws.append(["Buyer", "ABC Co."])
        ws.append(["Item No.", "Description", "Quantity", "Unit Price"])
        ws.append(["00012", "Widget", 20, 3.5])
        ws.append(["TOTAL", None, 20, 70])
        output = io.BytesIO()
        book.save(output)
        result = extract_file("invoice.xlsx", output.getvalue())
        values = {c["field"]: c["value"] for c in result["candidates"]}
        self.assertEqual(values["invoice_no"], "INV-001")
        self.assertEqual(values["buyer_name"], "ABC Co.")
        self.assertEqual(result["items"][0]["sku"], "00012")
        self.assertEqual(len(result["items"]), 1)

    def test_excel_template_retains_merged_header(self):
        book = Workbook()
        ws = book.active
        ws.merge_cells("A1:D1")
        ws["A1"] = "INVOICE"
        ws["A2"] = "Buyer"
        ws["B2"] = "Sample"
        output = io.BytesIO()
        book.save(output)
        template = import_excel_template("layout.xlsx", output.getvalue(), "CI")
        self.assertEqual(template["rows"][0]["cells"][0]["span"], 4)
        self.assertEqual(template["rows"][1]["cells"][1]["field"], "buyer_name")

    def test_blank_excel_template_maps_dynamic_items_and_custom_columns(self):
        from openpyxl.styles import Border, Side
        from backend.templates import render_sheet
        book=Workbook(); ws=book.active
        ws.append(["Item No.","Description","Qty","Packages","N.W. (kg)","G.W. (kg)","CBM","Origin","Material"])
        for ri in (2,3):
            for ci in range(1,10):
                ws.cell(ri,ci).border=Border(bottom=Side(style="thin",color="CBD5E1"))
        ws.cell(4,1,"TOTAL")
        output=io.BytesIO();book.save(output)
        template=import_excel_template("blank.xlsx",output.getvalue(),"PL")
        detail=next(row for row in template["rows"] if row.get("repeat"))
        self.assertEqual(detail["min_repeat"],2)
        fields={c.get("field") for c in detail["cells"]}
        self.assertTrue({"item.packages","item.net_weight","item.gross_weight","item.cbm","item.origin","item.custom_material"}.issubset(fields))
        self.assertEqual(detail["cells"][0]["style"]["border_bottom"],"CBD5E1")
        self.assertNotIn("border",detail["cells"][0]["style"])
        sheet=render_sheet(template,{"fields":{},"items":[{"description":"Widget","quantity":1,"packages":2,"custom_material":"Bamboo"}]*3})
        self.assertEqual(len([row for row in sheet["rows"] if row.get("repeat")]),3)
        self.assertTrue(any(c.get("field")=="total.total_packages" and c["value"]==6 for row in sheet["rows"] for c in row["cells"]))

    def test_text_candidates_have_original_evidence(self):
        candidates = field_candidates([{"text": "Invoice No.: INV-002", "location": "page 1"}, {"text": "Currency: USD", "location": "page 1"}])
        self.assertEqual(candidates[0]["value"], "INV-002")
        self.assertIn("Invoice No.", candidates[0]["source_text"])

    def test_layout_reconstruction_produces_editable_grid(self):
        result = template_from_layout("Photo", "CI", [{"text": "Invoice No.", "box": [10, 12, 120, 30]}, {"text": "INV1", "box": [150, 12, 205, 30]}, {"text": "Widget", "box": [10, 45, 100, 65]}], 280)
        self.assertEqual(result["rows"][0]["cells"][1]["field"], "invoice_no")
        self.assertEqual(len(result["rows"]), 2)

    def test_photo_inline_fields_are_replaceable(self):
        result = template_from_layout("Photo", "CI", [{"text": "Invoice No.: OLD-123", "box": [10, 12, 220, 35]}], 280)
        item = result["rows"][0]["cells"][0]
        self.assertEqual(item["field"], "invoice_no")
        self.assertEqual(item["prefix"], "Invoice No.: ")

    def test_spatial_item_mapping_does_not_shift_missing_cells(self):
        def b(text, x, y):
            return {"text": text, "box": [x, y, x + 40, y + 20]}
        blocks = [b("SKU", 10, 0), b("Description", 200, 0), b("Qty", 400, 0), b("Unit Price", 600, 0), b("Widget", 200, 40), b("12", 400, 40), b("2.50", 600, 40)]
        self.assertEqual(items_from_layout(blocks), [{"description": "Widget", "quantity": "12", "unit_price": "2.50"}])

    def test_imported_invoice_binds_amount_and_keeps_remarks(self):
        book = Workbook()
        ws = book.active
        ws.append(["Item No.", "Description", "Qty", "Unit Price", "Amount"])
        ws.append(["SAMPLE", "Widget", 2, 5, 10])
        ws.append(["Freight", None, None, None, 0])
        ws.append(["TOTAL", None, None, None, 10])
        ws.append(["Remarks", "Keep this footer"])
        output = io.BytesIO(); book.save(output)
        template = import_excel_template("sample.xlsx", output.getvalue(), "CI")
        fields = [c.get("field") for r in template["rows"] for c in r["cells"]]
        texts = [c.get("text") for r in template["rows"] for c in r["cells"]]
        self.assertIn("item.amount", fields)
        self.assertIn("Freight", texts)
        self.assertIn("Remarks", texts)
        self.assertIn("notes", fields)
        self.assertIn("total.total_amount", fields)

    def test_audit_detects_weight_and_external_currency_conflict(self):
        case = {"fields": {"invoice_no": "I1", "seller_name": "Seller", "buyer_name": "Buyer", "currency": "USD"}, "items": [{"description": "A", "quantity": 3, "unit_price": 5, "net_weight": 2, "gross_weight": 1}], "external_documents": [{"name": "B/L draft", "fields": {"currency": "EUR"}}]}
        result = audit_case(case, "CI")
        fields = {item["field"] for item in result["findings"]}
        self.assertIn("gross_weight", fields)
        self.assertIn("currency", fields)


if __name__ == "__main__":
    unittest.main()
