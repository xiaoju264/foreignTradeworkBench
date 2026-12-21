import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.app import create_app


class GuestAccessTest(unittest.IsolatedAsyncioTestCase):
    async def test_temporary_guest_workspace_does_not_expose_other_data(self):
        with tempfile.TemporaryDirectory() as directory:
            app=create_app(Path(directory),password="administrator-password",production=True,guest_access=True)
            transport=httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport,base_url="https://test") as administrator:
                self.assertEqual((await administrator.post("/api/auth/login",json={"password":"administrator-password"})).status_code,200)
                private=(await administrator.post("/api/cases",json={"name":"Private account record","fields":{},"items":[]})).json()
                async with httpx.AsyncClient(transport=transport,base_url="https://test") as first:
                    status=await first.get("/api/auth/status")
                    self.assertEqual(status.status_code,200)
                    self.assertTrue(status.json()["authenticated"])
                    self.assertFalse(status.json()["required"])
                    self.assertTrue(status.json()["guest"])
                    cookies=status.headers.get("set-cookie","").lower()
                    self.assertIn("httponly",cookies)
                    self.assertIn("secure",cookies)
                    self.assertEqual((await first.get("/api/bootstrap")).status_code,200)
                    self.assertEqual((await first.get("/api/cases")).json(),[])
                    self.assertEqual((await first.get("/api/cases/"+private["id"])).status_code,403)
                    guest=(await first.post("/api/cases",json={"name":"Guest draft","fields":{},"items":[]})).json()
                    self.assertEqual((await first.get("/api/cases/"+guest["id"])).status_code,200)
                    self.assertEqual((await first.get("/api/users")).status_code,403)
                    self.assertEqual((await first.get("/api/operations")).status_code,403)
                    self.assertEqual((await first.post("/api/auth/mfa/start")).status_code,403)
                    self.assertEqual((await first.post("/api/backup",json={"passphrase":"guest-password"})).status_code,403)
                    async with httpx.AsyncClient(transport=transport,base_url="https://test") as second:
                        self.assertEqual((await second.get("/api/cases")).json(),[])
                        self.assertEqual((await second.get("/api/cases/"+guest["id"])).status_code,403)
                        self.assertEqual((await second.get("/api/cases/"+private["id"])).status_code,403)
                    self.assertEqual((await first.get("/api/history")).json()["cases"][0]["id"],guest["id"])
                    # The same browser can optionally sign in to the original administrator account.
                    self.assertEqual((await first.post("/api/auth/login",json={"password":"administrator-password"})).status_code,200)
                    signed_in=(await first.get("/api/auth/status")).json()
                    self.assertFalse(signed_in["guest"])
                    self.assertEqual(signed_in["user"]["role"],"admin")
                    self.assertEqual((await first.get("/api/cases/"+private["id"])).status_code,200)

    async def test_hosted_default_can_run_without_initial_password(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ):
                os.environ.pop("WORKBENCH_REQUIRE_LOGIN",None)
                app=create_app(Path(directory),password="",production=True)
            transport=httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport,base_url="https://test") as client:
                status=(await client.get("/api/auth/status")).json()
                self.assertTrue(status["guest"])
                self.assertFalse(status["login_available"])
                self.assertEqual((await client.get("/api/bootstrap")).status_code,200)

    async def test_explicit_required_login_restores_original_behavior(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ,{"WORKBENCH_REQUIRE_LOGIN":"1"}):
                app=create_app(Path(directory),password="administrator-password",production=True)
            transport=httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport,base_url="https://test") as client:
                self.assertFalse((await client.get("/api/auth/status")).json()["authenticated"])
                self.assertEqual((await client.get("/api/bootstrap")).status_code,401)
                self.assertEqual((await client.post("/api/auth/login",json={"password":"administrator-password"})).status_code,200)
                self.assertEqual((await client.get("/api/bootstrap")).status_code,200)
