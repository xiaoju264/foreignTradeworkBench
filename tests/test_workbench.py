import io
import unittest
import base64
from decimal import Decimal

from openpyxl import load_workbook
from PIL import Image

from backend.domain import ITEM_FIELDS, totals
from backend.templates import builtin_templates, render_sheet, cell, row
from backend.workbook import workbook_bytes
from backend.languages import LANGUAGES


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        self.case = {"fields": {"invoice_no": "00017", "buyer_name": "ABC Trading", "currency": "USD", "seller_name": "Exporter"}, "items": [{"sku": "00001", "description": "Widget", "quantity": "3", "unit": "PCS", "unit_price": "2.35", "packages": "1", "net_weight": "1.2", "gross_weight": "1.4", "cbm": "0.2"}, {"sku": "00002", "description": "Adapter", "quantity": "2", "unit": "PCS", "unit_price": "10.05", "packages": "2"}]}

    def test_decimal_total_uses_item_prices(self):
        result = totals(self.case)
        self.assertEqual(result["total_amount"], Decimal("27.15"))
        self.assertEqual(result["total_quantity"], Decimal("5"))
        self.assertEqual(result["total_packages"], Decimal("3"))

    def test_logistics_and_origin_values_follow_items_across_documents(self):
        expected={"packages":7,"net_weight":12.3,"gross_weight":14.5,"cbm":0.42}
        item={**self.case["items"][0],**expected,"origin":"Vietnam"}
        case={**self.case,"items":[item,{**item,"sku":"SECOND","packages":2}]}
        templates={t["type"]:t for t in builtin_templates()}
        packing=render_sheet(templates["PL"],case)
        detail=[r for r in packing["rows"] if r.get("repeat")]
        self.assertEqual(len(detail),2)
        self.assertEqual({c["field"][5:]:c["value"] for c in detail[0]["cells"] if c["field"][5:] in expected},expected)
        self.assertEqual([c["style"] for c in detail[0]["cells"]],[c["style"] for c in detail[1]["cells"]])
        self.assertEqual(packing["totals"]["total_packages"],"9")
        self.assertEqual(packing["totals"]["total_net_weight"],"24.6")
        self.assertEqual(packing["totals"]["total_gross_weight"],"29.0")
        self.assertEqual(packing["totals"]["total_cbm"],"0.84")
        invoice=render_sheet(templates["CI"],case)
        self.assertTrue(any(c.get("field")=="item.origin" and c["value"]=="Vietnam" for r in invoice["rows"] for c in r["cells"]))
        self.assertEqual(invoice["item_amounts"],["7.05","7.05"])
        values=[c.value for r in load_workbook(io.BytesIO(workbook_bytes(packing)),data_only=True).active for c in r]
        self.assertIn(0.84,values)
        self.assertIn("Vietnam",[c.value for r in load_workbook(io.BytesIO(workbook_bytes(invoice))).active for c in r])
        fields={key for key,*_ in ITEM_FIELDS}
        self.assertTrue({"packages","net_weight","gross_weight","cbm","origin","carton_no","packing","qty_per_carton","carton_size"}.issubset(fields))

    def test_custom_document_and_product_fields_render_without_static_registry(self):
        template={"name":"Custom","type":"CUSTOM","columns":[100,100],"rows":[
            row([cell(0,"Vessel"),cell(1,field="custom_vessel")]),
            row([cell(0,"Description"),cell(1,"Material")]),
            row([cell(0,field="item.description"),cell(1,field="item.custom_material")],repeat=True),
            row([cell(0,"Manual total"),cell(1,field="total.custom_total")])]}
        case={"fields":{"custom_vessel":"VESSEL-TEST","total.custom_total":"Custom total value"},"items":[{"description":"Widget","custom_material":"Steel"},{"description":"Adapter","custom_material":"Aluminum"}]}
        sheet=render_sheet(template,case)
        values=[c.value for r in load_workbook(io.BytesIO(workbook_bytes(sheet))).active for c in r]
        for value in ("VESSEL-TEST","Steel","Aluminum","Custom total value"):
            self.assertIn(value,values)

    def test_excel_uses_expanded_rows_and_preserves_number_identifiers(self):
        template = next(t for t in builtin_templates() if t["type"] == "CI")
        rendered = render_sheet(template, self.case)
        payload = workbook_bytes(rendered)
        book = load_workbook(io.BytesIO(payload), data_only=True)
        cells = [c for row in book.active for c in row if c.value is not None]
        self.assertIn("00017", [c.value for c in cells])
        self.assertIn("00001", [c.value for c in cells])
        self.assertIn("00002", [c.value for c in cells])
        self.assertTrue(any(c.value == 27.15 and c.data_type == 'n' for c in cells))
        formulas = load_workbook(io.BytesIO(payload)).active
        self.assertTrue(any(c.data_type == "f" and "ROUND" in c.value for row in formulas for c in row))
        self.assertEqual(str(book.active.page_setup.paperSize), str(book.active.PAPERSIZE_A4))

    def test_dynamic_items_do_not_move_totals_into_detail_rows(self):
        template = next(t for t in builtin_templates() if t["type"] == "PL")
        self.case["items"] = [{"sku": str(i), "description": f"Product {i}", "quantity": 1} for i in range(30)]
        rendered = render_sheet(template, self.case)
        rows = rendered["rows"]
        last_detail = next(i for i, row in enumerate(rows) if any(c.get("value") == "Product 29" for c in row["cells"]))
        total = next(i for i, row in enumerate(rows) if any(c.get("value") == "TOTAL" for c in row["cells"]))
        self.assertLess(last_detail, total)

    def test_unit_price_retains_precision(self):
        self.case["items"] = [{"sku": "A", "description": "Item", "quantity": "1000", "unit_price": "0.004"}]
        template = next(t for t in builtin_templates() if t["type"] == "CI")
        rendered = render_sheet(template, self.case)
        price_cell = next(c for row in rendered["rows"] for c in row["cells"] if c.get("field") == "item.unit_price")
        self.assertEqual(price_cell["display"], "0.004")
        self.assertEqual(rendered["totals"]["total_amount"], "4.00")

    def test_seven_languages_keep_values_and_support_rtl(self):
        from backend.languages import translate
        for template in builtin_templates():
            for language in LANGUAGES:
                result = render_sheet(template, {**self.case, "language": language})
                book = load_workbook(io.BytesIO(workbook_bytes(result)), data_only=True)
                values = [c.value for row in book.active for c in row]
                self.assertIn("00001", values)
                self.assertIn(3, values)
                self.assertIn(translate("Description of Goods", language), values)
                self.assertEqual(bool(book.active.sheet_view.rightToLeft), language == "ar")

    def test_product_photo_and_rich_text_use_separate_cells(self):
        buffer = io.BytesIO()
        Image.new("RGB", (90, 60), "#c3cbd8").save(buffer, format="PNG")
        item = {**self.case["items"][0], "photos": [{"data": base64.b64encode(buffer.getvalue()).decode(), "width": 90, "height": 60}],
                "description_parts": {"en": [{"text": "Widget", "bold": True}, {"text": "\nModel A", "italic": True}]}}
        template = next(t for t in builtin_templates() if t["type"] == "QT")
        result = render_sheet(template, {**self.case, "items": [item]})
        book = load_workbook(io.BytesIO(workbook_bytes(result)), rich_text=True)
        sheet = book.active
        value = next(c for row in sheet for c in row if str(c.value) == "Widget\nModel A")
        self.assertEqual(len(sheet._images), 1)
        self.assertNotEqual(sheet._images[0].anchor._from.col+1, value.column)
        self.assertFalse(sheet.protection.sheet)

    def test_party_fields_have_readable_bound_areas(self):
        from backend.templates import validate_template
        for template in builtin_templates():
            validate_template(template)
            for field in ("buyer_name", "buyer_address", "seller_name", "seller_address", "notes"):
                binding = next(c for r in template["rows"] for c in r["cells"] if c.get("field")==field)
                width=sum(template["columns"][binding["col"]:binding["col"]+binding["span"]])
                self.assertGreaterEqual(width, 140, (template["id"],field))

    def test_builtin_document_forms_and_print_variants(self):
        templates=builtin_templates()
        self.assertEqual(len(templates),10)
        self.assertEqual(len({t["id"] for t in templates}),10)
        essential={
            "QT":{"validity","lead_time","item.moq","item.price_tiers","item.specification"},
            "PI":{"beneficiary_name","bank_name","bank_account","swift_code","pi_no","validity"},
            "SC":{"contract_no","quality_terms","packing_terms","delivery_terms","inspection_terms","documents_terms",
                  "breach_terms","force_majeure_terms","governing_law","dispute_terms","contract_terms"},
            "CI":{"ci_no","consignee_address","seller_tax_id","importer_tax_id","item.hs_code","item.origin","item.net_weight","total.total_amount"},
            "PL":{"ci_no","packing_list_no","item.carton_no","item.packing","item.qty_per_carton","item.carton_size",
                  "item.packages","item.net_weight","item.gross_weight","item.cbm","total.total_packages"},
        }
        for template in templates:
            fields={c.get("field") for r in template["rows"] for c in r["cells"]}
            self.assertTrue(essential[template["type"]].issubset(fields),template["id"])
            self.assertEqual(template["page"]["orientation"],"landscape" if template["type"]=="PL" else "portrait")
            if template["type"]=="PL":
                self.assertNotIn("item.unit_price",fields)
                self.assertNotIn("item.amount",fields)
            book=load_workbook(io.BytesIO(workbook_bytes(render_sheet(template,self.case))))
            if template["type"]!="SC":
                self.assertIsNotNone(book.active.print_title_rows)

    def test_long_contract_terms_and_invoice_reference_survive_export(self):
        case={**self.case,"fields":{**self.case["fields"],"ci_no":"CI-007","packing_list_no":"PL-009",
                                    "bank_account":"000123","contract_terms":("A long agreed condition regarding the goods. "*150)}}
        templates={t["type"]:t for t in builtin_templates()}
        contract=render_sheet(templates["SC"],case)
        chunks=[c["value"] for r in contract["rows"] for c in r["cells"] if c.get("field")=="contract_terms"]
        self.assertGreater(len(chunks),1)
        self.assertEqual("".join(chunks),case["fields"]["contract_terms"])
        packing=render_sheet(templates["PL"],case)
        values=[c.value for r in load_workbook(io.BytesIO(workbook_bytes(packing)),data_only=True).active for c in r]
        self.assertIn("CI-007",values)
        self.assertIn("PL-009",values)
        invoice=render_sheet(templates["PI"],case)
        values=[c.value for r in load_workbook(io.BytesIO(workbook_bytes(invoice)),data_only=True).active for c in r]
        self.assertIn("000123",values)



if __name__ == "__main__":
    unittest.main()
