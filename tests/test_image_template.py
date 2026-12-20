import io
import unittest
import zipfile

from PIL import Image, ImageDraw
from openpyxl import load_workbook

from backend.image_template import image_template
from backend.templates import render_sheet
from backend.workbook import workbook_bytes


class ImageTemplateTest(unittest.TestCase):
    def test_borderless_colored_quotation_retains_palette_logo_and_editable_photos(self):
        canvas=Image.new("RGB",(900,510),"white")
        draw=ImageDraw.Draw(canvas)
        draw.rectangle((25,145,875,205),fill="#FFF7E5")
        draw.rectangle((25,220,875,260),fill="#884522")
        draw.rectangle((25,20,85,48),fill="#426F62")
        draw.rectangle((75,280,104,301),fill="#467EA2")
        draw.line((25,320,875,320),fill="#E7E7E7",width=2)
        blocks=[{"text":text,"box":box} for text,box in [
            ("BRAND",[91,23,160,40]),("QUOTATION",[660,20,860,51]),
            ("Example Trading",[25,65,250,85]),("No.QT-123 · 2026-01-01",[650,65,860,86]),
            ("FROM",[31,145,90,160]),("TO",[460,145,490,160]),
            ("Supplier",[31,171,140,187]),("Customer",[460,171,580,187]),
            ("IMG",[65,229,104,249]),("DESCRIPTION",[112,229,255,250]),
            ("QTY",[580,229,620,250]),("PRICE",[680,229,735,250]),("AMOUNT",[785,229,858,250]),
            ("1",[38,280,54,298]),("Ceramic Cup",[115,277,260,297]),
            ("100",[580,278,620,298]),("$5.00",[680,278,740,298]),("$500.00",[785,278,860,298]),
            ("TOTAL: $500.00",[720,382,860,407])]]
        buffer=io.BytesIO();canvas.save(buffer,format="PNG")
        template=image_template("Sample","QT",buffer.getvalue(),blocks,900,510)
        self.assertEqual(template["style_import"],"banded")
        header=next(r for r in template["rows"] if any(c.get("text")=="Description of Goods" for c in r["cells"]))
        self.assertEqual(header["cells"][0]["style"]["fill"],"884522")
        self.assertTrue(template["reference_images"])
        self.assertTrue(template["images"])
        rendered=render_sheet(template,template["sample_case"])
        self.assertEqual(rendered["totals"]["total_amount"],"500.00")
        self.assertEqual(len(rendered["columns"]),len(template["columns"]))
        self.assertEqual(len(rendered["images"]),2)
        result=load_workbook(io.BytesIO(workbook_bytes(rendered)),data_only=True)
        self.assertFalse(result.active.protection.sheet)
        self.assertEqual(len(result.active._images),2)
        self.assertIn(500,[c.value for r in result.active for c in r])

    def test_blank_table_with_branding_produces_fields_and_editable_rows(self):
        canvas = Image.new('RGB', (800, 1000), '#e0edf7')
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((20, 300, 780, 350), fill='#345b85')
        for x in (20, 100, 340, 480, 620, 780):
            draw.line((x, 300, x, 750), fill='black', width=2)
        for y in (300, 350, 450, 550, 650, 750):
            draw.line((20, y, 780, y), fill='black', width=2)
        draw.ellipse((150, 385, 650, 640), outline='#a8bfd5', width=9)
        draw.line((240, 165, 760, 165), fill='black', width=2)
        output = io.BytesIO()
        canvas.save(output, format='PNG')
        blocks = [{'text': text, 'box': box} for text, box in [
            ('PACKING LIST', [310, 20, 600, 65]), ('P/L No.', [30, 130, 180, 164]),
            ('No.', [30, 310, 70, 335]), ('Description of Goods', [110, 310, 330, 335]),
            ('Specification', [350, 310, 470, 335]), ('Total Qty', [490, 310, 600, 335]),
            ('Measurement', [630, 310, 770, 335]), ('Total', [40, 680, 90, 715])]]
        template = image_template('Sample', 'CI', output.getvalue(), blocks, 800, 1000)
        self.assertEqual(template['type'], 'PL')
        self.assertTrue(template['native_image_layout'])
        self.assertTrue(template['reference_images'])
        bound = {c.get('field') for r in template['rows'] for c in r['cells']}
        self.assertIn('packing_list_no', bound)
        self.assertIn('item.specification', bound)
        self.assertIn('item.quantity', bound)
        data = {'fields': {'packing_list_no': 'PL-900'}, 'items': [{'description': 'Widget', 'specification': 'M-2', 'quantity': 120}]}
        sheet = render_sheet(template, data)
        payload = workbook_bytes(sheet)
        book = load_workbook(io.BytesIO(payload))
        values = [c.value for row in book.active for c in row]
        self.assertIn('PL-900', values)
        self.assertIn('M-2', values)
        self.assertIn(120, values)
        self.assertFalse(book.active.protection.sheet)
        self.assertEqual(len(book.active._images), 0)
        self.assertTrue(any(isinstance(c.value, str) and "PACKING LIST" in c.value for r in book.active for c in r))
        if template['images']:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                self.assertIn('legacyDrawingHF', archive.read('xl/worksheets/sheet1.xml').decode())
        more = render_sheet(template, {**data, 'items': data['items'] * 10})
        self.assertGreater(len(more['rows']), len(sheet['rows']))
