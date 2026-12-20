import io
import tempfile
import unittest
from pathlib import Path

import httpx
from openpyxl import load_workbook

from backend.app import create_app


class ApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_trash_endpoints_require_auth_and_leave_builtin_templates_available(self):
        with tempfile.TemporaryDirectory() as directory:
            transport=httpx.ASGITransport(app=create_app(Path(directory), password="test-password"))
            async with httpx.AsyncClient(transport=transport,base_url="http://test") as client:
                self.assertEqual((await client.get("/api/templates/trash")).status_code,401)
                await client.post("/api/auth/login",json={"password":"test-password"})
                builtins=(await client.get("/api/templates")).json()
                saved=(await client.post("/api/templates",json=builtins[0])).json()
                moved=await client.post(f"/api/templates/{saved['id']}/trash",json={"revision":saved["revision"]})
                self.assertEqual(moved.status_code,200)
                self.assertEqual((await client.get("/api/templates")).json(),builtins)
                self.assertEqual((await client.get("/api/templates/trash")).json()[0]["id"],saved["id"])
                restored=await client.post(f"/api/templates/{saved['id']}/restore",json={"revision":moved.json()["revision"]})
                self.assertEqual(restored.status_code,200)
                self.assertEqual((await client.get("/api/templates/trash")).json(),[])

    async def test_authenticated_workbench_can_save_render_export_and_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            transport = httpx.ASGITransport(app=create_app(Path(directory), password="test-password"))
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                self.assertEqual((await client.get("/api/bootstrap")).status_code, 401)
                self.assertEqual((await client.post("/api/auth/login", json={"password": "test-password"})).status_code, 200)
                bootstrap = (await client.get("/api/bootstrap")).json()
                template = next(t for t in bootstrap["templates"] if t["type"] == "CI")
                case = {"name": "Test Order", "fields": {"invoice_no": "I-001", "date": "2026-12-20", "buyer_name": "Buyer", "seller_name": "Seller", "currency": "USD"}, "items": [{"sku": "0007", "description": "Widget", "quantity": 2, "unit_price": "4.75"}]}
                saved = (await client.post("/api/cases", json=case)).json()
                rendered = (await client.post("/api/render", json={"case": saved, "template": template})).json()
                self.assertEqual(rendered["totals"]["total_amount"], "9.50")
                download = await client.post("/api/exports", json={"case": saved, "templates": [template], "draft": False, "confirmation":"已复核商品单位和报关字段"})
                self.assertEqual(download.status_code, 200)
                values = [c.value for r in load_workbook(io.BytesIO(download.content), data_only=True).active for c in r]
                self.assertIn(9.5, values)
                self.assertIn("0007", values)
                self.assertEqual((await client.get(f"/api/cases/{saved['id']}")).json()["name"], "Test Order")
                self.assertEqual(len((await client.get("/api/history")).json()["exports"]), 1)
                edited = {**saved, "fields": {**saved["fields"], "buyer_name": "Unsaved Buyer"}}
                rejected = await client.post("/api/exports", json={"case": edited, "templates": [template], "draft": True})
                self.assertEqual(rejected.status_code, 409)
                changed_template = {**template, "name": "Unconfirmed template edit"}
                result = await client.post("/api/exports", json={"case": saved, "templates": [template, changed_template], "draft": True})
                self.assertEqual(result.status_code, 409)
                self.assertEqual(len((await client.get("/api/history")).json()["exports"]), 1)
