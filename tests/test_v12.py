import base64
import io
import tempfile
import unittest
from pathlib import Path

import httpx
from openpyxl import load_workbook
from PIL import Image

from backend.accounts import Accounts
from backend.app import create_app
from backend.audit import audit_case
from backend.backup import encrypted_backup,restore_encrypted
from backend.domain import decimal_value,totals
from backend.storage import Store
from backend.templates import builtin_templates,render_sheet
from backend.upload_security import validate_upload
from backend.workbook import workbook_bytes


def sample():
    return {"name":"V1.2 regression","fields":{"ci_no":"","pi_no":"","date":"2026-12-20","seller_name":"Exporter","buyer_name":"Buyer","currency":"USD"},"items":[{"description":"Widget","sku":"A","quantity":"2","unit_price":"5.125","unit":"PCS","hs_code":"123456","origin":"China"}],"external_documents":[]}


class PrecisionAndBackupTest(unittest.TestCase):
    def test_precision_and_units(self):
        self.assertEqual(str(decimal_value("1.234,56")),"1234.56")
        self.assertEqual(str(decimal_value("1,5")),"1.5")
        with self.assertRaises(ValueError): decimal_value("1,234")
        self.assertEqual(str(decimal_value("1,234","dot")),"1234")
        self.assertEqual(str(decimal_value("1,234","comma")),"1.234")
        case=sample()
        case["fields"]["currency"]="JPY"
        case["items"].append({"sku":"B","description":"Second","quantity":3,"unit":"BOX","unit_price":2.5})
        total=totals(case)
        self.assertIsNone(total["total_quantity"])
        self.assertIsNone(total["total_packages"])
        self.assertEqual(str(total["total_amount"]),"18")
        case["fields"]["ci_no"]="CI-TEST"
        case["document_settings"]={"CI":{"language":"es"},"PI":{"language":"fr"}}
        template=next(t for t in builtin_templates() if t["type"]=="CI")
        result=render_sheet(template,case,draft=True)
        self.assertEqual(result["language"],"es")
        self.assertEqual(result["quantity_groups"],{"PCS":"2","BOX":"3"})
        book=load_workbook(io.BytesIO(workbook_bytes(result)),data_only=True)
        self.assertEqual(book.active["A1"].value,"DRAFT / 草稿")
        case["external_documents"]=[{"name":"CI other","type":"CI","fields":{},"items":[{"sku":"A","description":"Widget","quantity":4,"unit":"PCS"}]}]
        self.assertTrue(any(f["field"]=="quantity" and f["severity"]=="critical" and "商品" in f["source"] for f in audit_case(case,"CI")["findings"]))
    def test_encrypted_backup_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/"original")
            accounts=Accounts(store)
            user=accounts.create("admin","example-password","Admin",first=True)
            case=store.create_case(sample(),user["id"])
            payload=encrypted_backup(store,"my-backup-password")
            self.assertNotIn(b"Exporter",payload)
            with self.assertRaises(ValueError): restore_encrypted(payload,"wrong-password-123",Path(folder)/"wrong")
            restored=Store(restore_encrypted(payload,"my-backup-password",Path(folder)/"restored"))
            self.assertEqual(restored.get_case(case["id"]),case)
            self.assertEqual(Accounts(restored).get(user["id"])["username"],"admin")
    def test_upload_signature(self):
        with self.assertRaises(ValueError): validate_upload("fake.xlsx",b"not a spreadsheet")
        with self.assertRaises(ValueError): validate_upload("fake.png",b"not an image")


class V12ApiTest(unittest.IsolatedAsyncioTestCase):
    async def test_number_version_roles_and_asset(self):
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(Path(directory),password="test-password")
            transport=httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport,base_url="http://test") as client:
                self.assertEqual((await client.post("/api/auth/login",json={"password":"test-password"})).status_code,200)
                case=(await client.post("/api/cases",json=sample())).json()
                ci=(await client.post(f"/api/cases/{case['id']}/number",json={"revision":case["revision"],"type":"CI"})).json()
                pi=(await client.post(f"/api/cases/{case['id']}/number",json={"revision":ci["revision"],"type":"PI"})).json()
                self.assertTrue(pi["fields"]["ci_no"].startswith("CI-"))
                self.assertTrue(pi["fields"]["pi_no"].startswith("PI-"))
                template=next(t for t in (await client.get("/api/templates")).json() if t["type"]=="CI")
                draft=await client.post("/api/exports",json={"case":pi,"templates":[template],"draft":True})
                self.assertEqual(draft.status_code,200)
                self.assertEqual(load_workbook(io.BytesIO(draft.content)).active["A1"].value,"DRAFT / 草稿")
                issued=await client.post("/api/exports",json={"case":pi,"templates":[template],"confirmation":"verified"})
                self.assertEqual(issued.status_code,200,issued.text[:200] if issued.status_code!=200 else "")
                duplicate=sample();duplicate["fields"]["ci_no"]=ci["fields"]["ci_no"]
                duplicate=(await client.post("/api/cases",json=duplicate)).json()
                rejected=await client.post("/api/exports",json={"case":duplicate,"templates":[template],"confirmation":"verified"})
                self.assertEqual(rejected.status_code,409)
                restored=(await client.post(f"/api/cases/{case['id']}/restore-version",json={"revision":pi["revision"],"source_revision":ci["revision"]})).json()
                self.assertGreater(restored["revision"],pi["revision"])
                self.assertEqual(restored["fields"]["pi_no"],"")
                image=io.BytesIO();Image.new("RGB",(32,32),"red").save(image,format="PNG")
                photo={"width":32,"height":32,"data":base64.b64encode(image.getvalue()).decode()}
                ref=(await client.post("/api/assets",json=photo)).json()
                self.assertIn("asset_id",ref);self.assertNotIn("data",ref)
                self.assertEqual((await client.get("/api/assets/"+ref["asset_id"])).content,image.getvalue())
                self.assertEqual((await client.post("/api/users",json={"username":"staff","password":"staff-password","role":"staff"})).status_code,200)
                session_cookie=client.cookies.get("workbench_session")
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(Path(directory),password="test-password")),base_url="http://test",cookies={"workbench_session":session_cookie}) as restarted:
                    self.assertEqual((await restarted.get("/api/cases")).status_code,200)
                await client.post("/api/auth/logout",json={})
                await client.post("/api/auth/login",json={"username":"staff","password":"staff-password"})
                self.assertEqual((await client.get("/api/cases")).json(),[])
                self.assertEqual((await client.get(f"/api/cases/{case['id']}")).status_code,403)
                self.assertEqual((await client.get("/api/assets/"+ref["asset_id"])).status_code,403)
                self.assertEqual((await client.get("/api/operations")).status_code,403)
                self.assertEqual((await client.post("/api/intake",files={"file":("bad.xlsx",b"bad")})).status_code,400)

    async def test_mfa_and_origin_guard(self):
        import time
        from backend.accounts import _totp
        with tempfile.TemporaryDirectory() as directory:
            transport=httpx.ASGITransport(app=create_app(Path(directory),password="test-password",production=True,guest_access=False))
            async with httpx.AsyncClient(transport=transport,base_url="https://test") as client:
                self.assertEqual((await client.post("/api/auth/login",json={"password":"test-password"},headers={"Origin":"https://wrong"})).status_code,403)
                self.assertEqual((await client.post("/api/auth/login",json={"password":"test-password"})).status_code,200)
                setup=(await client.post("/api/auth/mfa/start")).json()
                code=_totp(setup["secret"],int(time.time()//30))
                enabled=await client.post("/api/auth/mfa/enable",json={"code":code})
                self.assertEqual(enabled.status_code,200)
                recovery=enabled.json()["recovery_codes"][0]
                await client.post("/api/auth/logout",json={})
                login=await client.post("/api/auth/login",json={"password":"test-password"})
                self.assertTrue(login.json()["mfa_required"])
                self.assertEqual((await client.get("/api/cases")).status_code,401)
                self.assertEqual((await client.post("/api/auth/login",json={"password":"test-password","code":recovery})).status_code,200)
                await client.post("/api/auth/logout",json={})
                self.assertEqual((await client.post("/api/auth/login",json={"password":"test-password","code":recovery})).status_code,401)
