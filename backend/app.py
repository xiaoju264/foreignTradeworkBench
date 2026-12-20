import hashlib
import hmac
import io
import logging
import os
import re
import secrets
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from urllib.parse import quote
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .audit import audit_case
from .domain import FIELDS, ITEM_FIELDS, NUMERIC_ITEM_FIELDS, TOTAL_FIELDS, empty_case
from .intake import extract_file, import_excel_template, ocr_image, pdf_page_image, template_from_layout
from .storage import Conflict, Store
from .templates import builtin_templates, render_sheet
from .workbook import workbook_bytes
from .languages import DOC_TYPES, LANGUAGES

ROOT = Path(__file__).resolve().parents[1]
MAX_FILE = 25 * 1024 * 1024
LOG = logging.getLogger("workbench")


def _validated_case(data):
    if not isinstance(data, dict) or not isinstance(data.get("fields", {}), dict) or not isinstance(data.get("items", []), list):
        raise ValueError("业务资料格式错误")
    if len(data.get("items", [])) > 500:
        raise ValueError("商品明细最多 500 行")
    if any(not isinstance(i, dict) for i in data.get("items", [])):
        raise ValueError("商品明细格式错误")
    if not isinstance(data.get("external_documents", []), list):
        raise ValueError("外部单证格式错误")
    if data.get("language", "en") not in LANGUAGES:
        raise ValueError("单证语言无效")
    for item in data.get("items", []):
        photos = item.get("photos", [])
        if not isinstance(photos, list) or len(photos) > 3 or any(not isinstance(p, dict) or not isinstance(p.get("data"), str) or len(p["data"]) > 6_000_000 for p in photos):
            raise ValueError("每项商品可保存最多三张图片")
    return {**data, "name": str(data.get("name", "新建单证"))[:150]}


def _safe_filename(value):
    return re.sub(r"[^\w\-.\u4e00-\u9fff ]+", "_", str(value)).strip(" ._")[:100] or "document"


def _download(payload, filename, media_type):
    return Response(payload, media_type=media_type, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


def create_app(data_dir=None, password=None, production=None):
    store = Store(data_dir or os.getenv("WORKBENCH_DATA", ROOT / "local-data"))
    from .native_template import native_template, refresh_watermark
    for previous in store.list_templates():
        if previous.get("visual_layout") and any(a.get("source_artwork") for a in previous.get("images", [])):
            try:
                upgraded = native_template(previous)
                if upgraded.get("native_image_layout"):
                    store.save_template(previous["id"], previous["revision"], upgraded)
            except Exception as exc:
                LOG.warning("Template %s migration: %s", previous["id"], exc)
        elif previous.get("native_image_layout"):
            upgraded = previous
            if "default_language" not in upgraded:
                labels = previous.get("field_labels", {}).values()
                language = "en-zh" if any(re.search(r"[A-Za-z]", v) and re.search(r"[\u4e00-\u9fff]", v) for v in labels) else "en"
                upgraded = {**upgraded, "default_language": language}
            try:
                upgraded = refresh_watermark(upgraded)
                if upgraded != previous:
                    store.save_template(previous["id"], previous["revision"], upgraded)
            except Exception as exc:
                LOG.warning("Template %s watermark migration: %s", previous["id"], exc)
    secret = os.getenv("WORKBENCH_PASSWORD", "") if password is None else password
    production = os.getenv("WORKBENCH_PRODUCTION", "0") == "1" if production is None else production
    if production and (not secret or len(secret) < 12 or secret == "replace-with-a-unique-long-password"):
        raise RuntimeError("正式环境需要至少 12 位的 WORKBENCH_PASSWORD")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(secret.encode(), salt=salt, n=2**14, r=8, p=1) if secret else None
    sessions, attempts, jobs = {}, {}, {}
    lock = Lock()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workbench-intake")
    app = FastAPI(title="外贸单证工作台", docs_url=None if production else "/api/docs", redoc_url=None, openapi_url=None if production else "/api/openapi.json")

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({"detail": str(error)}, 400)

    @app.exception_handler(KeyError)
    async def not_found(request, error):
        return JSONResponse({"detail": "记录不存在"}, 404)

    @app.exception_handler(Conflict)
    async def conflict(request, error):
        return JSONResponse({"detail": str(error)}, 409)

    def authenticated(request):
        if not digest:
            return True
        token = request.cookies.get("workbench_session", "")
        with lock:
            return sessions.get(token, 0) > time.time()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") and path not in {"/api/auth/status", "/api/auth/login", "/api/health"} and not authenticated(request):
            return JSONResponse({"detail": "请先登录"}, 401)
        if production and request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            host = request.headers.get("host", "")
            if origin and origin != f"https://{host}":
                return JSONResponse({"detail": "请求来源不匹配"}, 403)
        return await call_next(request)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        return {"authenticated": authenticated(request), "required": bool(digest)}

    @app.post("/api/auth/login")
    def login(request: Request, body: dict):
        if not digest:
            return {"authenticated": True}
        remote = request.client.host if request.client else "local"
        now = time.time()
        with lock:
            attempts[remote] = [t for t in attempts.get(remote, []) if t > now - 300]
            if len(attempts[remote]) >= 8:
                raise HTTPException(429, "尝试次数过多，请稍后再试")
            attempts[remote].append(now)
        provided = str(body.get("password", ""))[:512]
        candidate = hashlib.scrypt(provided.encode(), salt=salt, n=2**14, r=8, p=1)
        if not hmac.compare_digest(digest, candidate):
            raise HTTPException(401, "密码错误")
        token = secrets.token_urlsafe(32)
        with lock:
            attempts.pop(remote, None)
            sessions[token] = now + 8 * 3600
        response = JSONResponse({"authenticated": True})
        response.set_cookie("workbench_session", token, httponly=True, secure=production, samesite="strict", max_age=8 * 3600)
        return response

    @app.post("/api/auth/logout")
    def logout(request: Request):
        with lock:
            sessions.pop(request.cookies.get("workbench_session", ""), None)
        response = JSONResponse({"authenticated": False})
        response.delete_cookie("workbench_session")
        return response

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"templates": builtin_templates() + store.list_templates(), "fields": FIELDS, "item_fields": ITEM_FIELDS,
                "numeric_item_fields": sorted(NUMERIC_ITEM_FIELDS), "computed_fields": ["item.row_number", "item.amount", "item.photo", *["total."+key for key in sorted(TOTAL_FIELDS)]],
                "empty_case": empty_case(), "languages": LANGUAGES}

    @app.get("/api/cases")
    def cases():
        return store.list_cases()

    @app.post("/api/cases")
    def create_case(body: dict):
        return store.create_case(_validated_case(body))

    @app.get("/api/cases/{identity}")
    def get_case(identity: str):
        return store.get_case(identity)

    @app.put("/api/cases/{identity}")
    def save_case(identity: str, body: dict):
        return store.save_case(identity, int(body.get("revision", 0)), _validated_case(body))

    @app.get("/api/cases/{identity}/versions")
    def versions(identity: str):
        store.get_case(identity)
        return store.list_versions(identity)

    @app.get("/api/templates")
    def templates():
        return builtin_templates() + store.list_templates()

    @app.post("/api/templates")
    def create_template(body: dict):
        return store.create_template(body)

    @app.put("/api/templates/{identity}")
    def save_template(identity: str, body: dict):
        return store.save_template(identity, int(body.get("revision", 0)), body)

    @app.get("/api/templates/trash")
    def trashed_templates():
        return store.list_trashed_templates()

    @app.post("/api/templates/{identity}/trash")
    def trash_template(identity: str, body: dict):
        return store.trash_template(identity, int(body.get("revision", 0)))

    @app.post("/api/templates/{identity}/restore")
    def restore_template(identity: str, body: dict):
        return store.restore_template(identity, int(body.get("revision", 0)))

    @app.post("/api/render")
    def render(body: dict):
        return render_sheet(body["template"], _validated_case(body["case"]))

    @app.post("/api/audits")
    def audit(body: dict):
        return audit_case(_validated_case(body["case"]), body.get("type", "CI"))

    @app.post("/api/exports")
    def export(body: dict):
        case = _validated_case(body["case"])
        templates = body.get("templates", [])
        if not 1 <= len(templates) <= 15:
            raise ValueError("请选择 1 至 15 份单证")
        if not case.get("id"):
            raise Conflict("请先保存业务资料再导出")
        stored_case = store.get_case(case["id"])
        if stored_case != case:
            raise Conflict("业务资料版本已变化，请重新保存当前草稿再导出")
        known_builtin = {t["id"]: t for t in builtin_templates()}
        for template in templates:
            identity = template.get("id")
            if not identity:
                raise Conflict("请先保存模板再导出")
            stored = known_builtin.get(identity) or store.get_template(identity)
            if stored != template:
                raise Conflict("模板版本已变化，请重新选择已保存的模板")
        results = []
        for template in templates:
            if not body.get("draft") and audit_case(case, template["type"])["critical"]:
                if not str(body.get("confirmation", "")).strip():
                    raise HTTPException(422, "存在严重预审异常，请修正、记录确认理由或导出草稿")
            sheet = render_sheet(template, case)
            number = {"QT": "quote_no", "SC": "contract_no", "PL": "packing_list_no"}.get(template["type"], "invoice_no")
            filename = f"{template['type']}_{_safe_filename(case.get('fields', {}).get(number) or case.get('name'))}_{sheet['language']}_{uuid4().hex[:6]}{'_DRAFT' if body.get('draft') else ''}.xlsx"
            payload = workbook_bytes(sheet)
            results.append((template, filename, payload))
        store.record_exports({**case, "export_draft": bool(body.get("draft")), "confirmation": body.get("confirmation", "")}, results)
        if len(results) == 1:
            return _download(results[0][2], results[0][1], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as packed:
            for _, filename, payload in results:
                packed.writestr(filename, payload)
        return _download(archive.getvalue(), f"Documents_{_safe_filename(case.get('name'))}.zip", "application/zip")

    @app.get("/api/history")
    def history():
        records = store.list_exports()
        return {"cases": store.list_cases(), "exports": [{k: v for k, v in r.items() if k not in {"case", "template"}} for r in records]}

    @app.get("/api/files/{identity}")
    def stored_file(identity: str):
        record, path = store.read_file(identity)
        response = FileResponse(path, filename=record["filename"], media_type="application/octet-stream")
        return response

    def worker(job_id, filename, content, purpose, doc_type):
        with lock:
            jobs[job_id]["status"] = "processing"
        try:
            if purpose == "template":
                if filename.lower().endswith(".xlsx"):
                    result = import_excel_template(filename, content, doc_type)
                else:
                    image = pdf_page_image(content) if filename.lower().endswith(".pdf") else content
                    from .image_template import deskew_template_image, image_template
                    image = deskew_template_image(image)
                    blocks, width, height = ocr_image(image)
                    result = image_template(Path(filename).stem, doc_type, image, blocks, width, height)
            else:
                result = extract_file(filename, content)
            with lock:
                jobs[job_id].update(status="completed", result=result, finished=time.time())
        except Exception as error:
            LOG.warning("Intake failed for %s: %s", filename, error)
            with lock:
                jobs[job_id].update(status="failed", error=str(error), finished=time.time())

    @app.post("/api/intake")
    async def intake(file: UploadFile = File(...), purpose: str = Form("data"), doc_type: str = Form("CI")):
        if purpose not in {"data", "template", "external"} or doc_type not in DOC_TYPES:
            raise ValueError("上传用途无效")
        payload = await file.read(MAX_FILE + 1)
        if not payload or len(payload) > MAX_FILE:
            raise ValueError("文件为空或超出 25 MB 限制")
        filename = Path(file.filename or "upload").name
        if Path(filename).suffix.lower() not in {".xlsx", ".docx", ".pdf", ".txt", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}:
            raise ValueError("文件格式不支持")
        job_id = uuid4().hex
        with lock:
            for expired in [key for key, value in jobs.items() if value.get("finished", time.time()) < time.time() - 3600]:
                del jobs[expired]
            if sum(j["status"] in {"queued", "processing"} for j in jobs.values()) > 10:
                raise HTTPException(429, "识别任务繁忙，请稍后再试")
            jobs[job_id] = {"id": job_id, "status": "queued", "filename": filename, "purpose": purpose}
        try:
            identity = store.save_file(filename, purpose, payload)
        except Exception:
            with lock:
                jobs.pop(job_id, None)
            raise
        with lock:
            jobs[job_id]["file_id"] = identity
        executor.submit(worker, job_id, filename, payload, purpose, doc_type)
        return jobs[job_id]

    @app.post("/api/intake/text")
    def text_intake(body: dict):
        content = str(body.get("text", ""))[:200000]
        return extract_file("pasted.txt", content.encode())

    @app.get("/api/jobs/{identity}")
    def job(identity: str):
        with lock:
            if identity not in jobs:
                raise KeyError(identity)
            return dict(jobs[identity])

    dist = ROOT / "frontend" / "dist"
    if (dist / "assets").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/")
    def home():
        if (dist / "index.html").exists():
            return FileResponse(dist / "index.html")
        return Response("工作台前端尚未构建，请执行 pnpm build，或使用 Vite 开发服务。", media_type="text/plain; charset=utf-8")

    return app


app = create_app()
