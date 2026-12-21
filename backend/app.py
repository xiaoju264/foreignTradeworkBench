import hashlib
import io
import hmac
import json
import logging
import os
import re
import secrets
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Event, Thread
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, Response, RedirectResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from .accounts import Accounts
from .audit import audit_case
from .domain import CONTRACT_FIELDS, FIELDS, ITEM_FIELDS, NUMERIC_ITEM_FIELDS, TOTAL_FIELDS, NUMBER_FIELDS, NUMBER_STYLES, document_number, empty_case
from .intake import extract_file, extract_from_image_blocks, import_excel_template, ocr_image, pdf_page_image
from .storage import Conflict, Store
from .templates import builtin_templates, render_sheet
from .workbook import export_workbook, workbook_bytes
from .languages import DOC_TYPES, LANGUAGES
from .upload_security import MAX_FILE, ALLOWED, validate_upload

ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("workbench")


def _validated_case(data):
    if not isinstance(data, dict) or not isinstance(data.get("fields", {}), dict) or not isinstance(data.get("items", []), list):
        raise ValueError("业务资料格式错误")
    if len(data.get("items", [])) > 500:
        raise ValueError("商品明细最多 500 行")
    if data.get("language", "en") not in LANGUAGES or data.get("number_style", "auto") not in NUMBER_STYLES:
        raise ValueError("单证语言或数字格式无效")
    settings = data.get("document_settings", {})
    if not isinstance(settings, dict) or any(k not in DOC_TYPES or not isinstance(v, dict) or v.get("language", "en") not in LANGUAGES for k,v in settings.items()):
        raise ValueError("单证设置无效")
    external = data.get("external_documents", [])
    if not isinstance(external,list) or len(external)>50 or any(not isinstance(d,dict) or not isinstance(d.get("fields",{}),dict) or not isinstance(d.get("items",[]),list) or len(d.get("items",[]))>500 or any(not isinstance(i,dict) for i in d.get("items",[])) for d in external):
        raise ValueError("外部单证格式错误")
    for item in data.get("items", []):
        if not isinstance(item,dict): raise ValueError("商品明细格式错误")
        photos=item.get("photos", [])
        if not isinstance(photos,list) or len(photos)>3:
            raise ValueError("每项商品可保存最多三张图片")
        for p in photos:
            if not isinstance(p,dict) or not all(isinstance(p.get(k),(int,float)) and 0<p[k]<=10000 for k in ("width","height")) or not (isinstance(p.get("data"),str) and len(p["data"])<=6_000_000 or re.fullmatch(r"[a-f0-9]{64}",str(p.get("asset_id","")))):
                raise ValueError("商品图片格式无效")
    return {**data, "name": str(data.get("name", "新建单证"))[:150]}


def _safe_filename(value):
    return re.sub(r"[^\w\-.\u4e00-\u9fff ]+", "_", str(value)).strip(" ._")[:100] or "document"


def _download(payload, filename, media_type):
    return Response(payload, media_type=media_type, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


def create_app(data_dir=None, password=None, production=None, guest_access=None):
    production = (os.getenv("WORKBENCH_PRODUCTION", "0") == "1" or bool(os.getenv("VERCEL"))) if production is None else production
    # Disable mandatory login for the temporary hosted release. Set this
    # environment variable to 1 to restore the original sign-in requirement.
    if guest_access is None:
        guest_access=production and os.getenv("WORKBENCH_REQUIRE_LOGIN","0")!="1"
    database_url = os.getenv("DATABASE_URL") if data_dir is None else None
    if os.getenv("VERCEL") and not database_url:
        raise RuntimeError("Vercel 需要持久化 DATABASE_URL")
    store = Store(data_dir or os.getenv("WORKBENCH_DATA", ROOT / "local-data"), database_url)
    if not store.remote:
        from .native_template import native_template, refresh_watermark
        for previous in store.list_templates():
            try:
                hydrated=store.hydrate(previous)
                upgraded=hydrated
                if previous.get("visual_layout") and any(a.get("source_artwork") for a in previous.get("images",[])):
                    upgraded=native_template(hydrated)
                elif previous.get("native_image_layout"):
                    if "default_language" not in upgraded:
                        upgraded={**upgraded,"default_language":"en-zh" if any(re.search(r"[A-Za-z]",v) and re.search(r"[\u4e00-\u9fff]",v) for v in previous.get("field_labels",{}).values()) else "en"}
                    upgraded=refresh_watermark(upgraded)
                if upgraded!=hydrated:
                    store.save_template(previous["id"],previous["revision"],upgraded,True)
            except Exception:
                LOG.warning("Template migration failed: %s", previous["id"])
        store.migrate_legacy_images()
    accounts=Accounts(store)
    secret=os.getenv("WORKBENCH_PASSWORD","") if password is None else password
    if not accounts.enabled():
        if secret and secret!="replace-with-a-unique-long-password":
            try: accounts.create(os.getenv("WORKBENCH_USERNAME","admin"),secret,"管理员",first=True)
            except Conflict: pass
        elif production and not guest_access:
            raise RuntimeError("正式环境需要至少 12 位的初始 WORKBENCH_PASSWORD")
    executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="workbench-intake")
    backup_secret=os.getenv("WORKBENCH_BACKUP_PASSPHRASE","")
    backup_target=os.getenv("WORKBENCH_BACKUP_DIR","")
    auto_backup=bool(len(backup_secret)>=12 and (store.remote and os.getenv("CRON_SECRET") or not store.remote and backup_target))
    stop_backup=Event()

    def backup_loop():
        from .backup import daily_backup
        while not stop_backup.is_set():
            try:
                daily_backup(store,backup_secret,backup_target)
            except Exception:
                LOG.exception("Automatic backup failed")
            stop_backup.wait(3600)

    @asynccontextmanager
    async def lifespan(app):
        if auto_backup and not store.remote:
            Thread(target=backup_loop,daemon=True,name="workbench-backup").start()
        try:
            yield
        finally:
            stop_backup.set()
            executor.shutdown(wait=False)

    app=FastAPI(title="外贸单证工作台 V1.2.2",docs_url=None if production else "/api/docs",redoc_url=None,openapi_url=None if production else "/api/openapi.json",lifespan=lifespan)

    @app.exception_handler(ValueError)
    async def value_error(request,error):
        return JSONResponse({"detail":str(error)},400)
    @app.exception_handler(KeyError)
    async def not_found(request,error):
        return JSONResponse({"detail":"记录不存在"},404)
    @app.exception_handler(Conflict)
    async def conflict(request,error):
        return JSONResponse({"detail":str(error)},409)

    def user(request):
        return request.state.user
    def owner(request):
        return user(request)["id"]
    def actor(request):
        return user(request)["username"]
    def all_access(request):
        return user(request)["role"] in {"admin","reviewer"}
    def scope(request):
        return None if all_access(request) else owner(request)
    def admin(request):
        if user(request)["role"]!="admin": raise HTTPException(403,"需要管理员权限")
    def require_account(request):
        if not owner(request) or user(request)["role"]=="guest":
            raise HTTPException(403,"请先登录访问账号")
    def authorize(request,kind,identity,write=False):
        record_owner=store.owner(kind,identity)
        if record_owner!=owner(request) and (not all_access(request) or write and user(request)["role"]!="admin"):
            raise HTTPException(403,"无权操作该记录")
        return record_owner
    def check_refs(request,obj):
        store.validate_assets(obj,owner(request),all_access(request))
    def cookie_response(account):
        response=JSONResponse({"authenticated":True,"user":account,"required":True})
        response.set_cookie("workbench_session",accounts.issue(account),httponly=True,secure=production,samesite="strict",max_age=8*3600)
        return response
    def logged(request,action,target=""):
        store.log(actor(request),action,target)

    @app.middleware("http")
    async def guard(request:Request,call_next):
        path=request.url.path
        account_available=accounts.enabled()
        loopback=request.client and request.client.host in {"127.0.0.1","::1","localhost","testclient"}
        account=accounts.resolve(request.cookies.get("workbench_session","")) if account_available else None
        new_guest_token=None
        if account:
            request.state.user=account
        elif guest_access and path.startswith("/api/") and path not in {"/api/health","/api/maintenance/backup"}:
            # A random HttpOnly browser token maps to its own private workspace.
            # Existing account records and other visitors' records stay scoped.
            token=request.cookies.get("workbench_guest","")
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}",token):
                token=secrets.token_urlsafe(32)
                new_guest_token=token
            identity="guest:"+hashlib.sha256(token.encode()).hexdigest()
            request.state.user={"id":identity,"username":"visitor","display_name":"临时访客","role":"guest","active":True,"mfa_enabled":False}
        elif loopback and not production and not account_available:
            request.state.user={"id":"","username":"local","display_name":"本机","role":"admin","mfa_enabled":False}
        else:
            request.state.user=None
        request.state.account_available=account_available
        request.state.required=account_available and (not guest_access or bool(account))
        if path.startswith("/api/") and path not in {"/api/auth/status","/api/auth/login","/api/auth/setup","/api/health","/api/maintenance/backup"} and not user(request):
            return JSONResponse({"detail":"请先登录"},401)
        if path.startswith("/api/") and request.method not in {"GET","HEAD","OPTIONS"}:
            origin=request.headers.get("origin")
            host=request.headers.get("host","")
            expected=f"{'https' if production else request.url.scheme}://{host}"
            if origin and origin!=expected:
                return JSONResponse({"detail":"请求来源不匹配"},403)
        response=await call_next(request)
        if new_guest_token:
            response.set_cookie("workbench_guest",new_guest_token,httponly=True,secure=production,samesite="strict",max_age=30*24*3600)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        if production: response.headers["Strict-Transport-Security"]="max-age=31536000"
        if path.startswith("/api/"): response.headers["Cache-Control"]="no-store"
        return response

    @app.get("/api/health")
    def health():
        return {"status":"ok","version":"1.2.2"}
    @app.get("/api/auth/status")
    def auth_status(request:Request):
        return {"authenticated":bool(user(request)),"required":request.state.required,"can_setup":not production and not request.state.account_available and not guest_access,
                "user":user(request),"production":production,"auto_backup":auto_backup,"guest_access":bool(guest_access),
                "guest":bool(user(request) and user(request)["role"]=="guest"),"login_available":request.state.account_available}
    @app.post("/api/auth/setup")
    def setup(request:Request,body:dict):
        if production or accounts.enabled() or request.client.host not in {"127.0.0.1","::1","localhost","testclient"}:
            raise HTTPException(403,"管理员账号已设置或当前环境不可初始化")
        account=accounts.create(body.get("username","admin"),body.get("password"),body.get("display_name","管理员"),first=True)
        store.log(account["username"],"account.setup")
        return cookie_response(account)
    @app.post("/api/auth/login")
    def login(request:Request,body:dict):
        if not accounts.enabled() and not production and user(request): return {"authenticated":True}
        account,error=accounts.authenticate(body.get("username","admin"),body.get("password"),body.get("code"),request.client.host if request.client else "local")
        if error=="mfa": return {"authenticated":False,"mfa_required":True}
        if error=="limited": raise HTTPException(429,"尝试次数过多，请稍后再试")
        if error:
            store.log("anonymous","account.login","", "failed")
            raise HTTPException(401,"账号、密码或验证码错误")
        store.log(account["username"],"account.login")
        return cookie_response(account)
    @app.post("/api/auth/logout")
    def logout(request:Request):
        accounts.logout(request.cookies.get("workbench_session",""))
        response=JSONResponse({"authenticated":False})
        response.delete_cookie("workbench_session")
        return response
    @app.post("/api/auth/change-password")
    def change_password(request:Request,body:dict):
        require_account(request)
        accounts.change_password(owner(request),str(body.get("old_password","")),body.get("password"))
        logged(request,"account.password")
        return cookie_response(accounts.get(owner(request)))
    @app.post("/api/auth/mfa/start")
    def start_mfa(request:Request):
        require_account(request)
        return accounts.start_mfa(user(request))
    @app.post("/api/auth/mfa/enable")
    def enable_mfa(request:Request,body:dict):
        require_account(request)
        result=accounts.enable_mfa(user(request),body.get("code"))
        logged(request,"account.mfa.enable")
        return result
    @app.post("/api/auth/mfa/disable")
    def disable_mfa(request:Request,body:dict):
        require_account(request)
        accounts.disable_mfa(user(request),str(body.get("password","")),str(body.get("code","")))
        logged(request,"account.mfa.disable")
        return {"ok":True}
    @app.get("/api/users")
    def users(request:Request):
        admin(request);return accounts.list_users()
    @app.post("/api/users")
    def create_user(request:Request,body:dict):
        admin(request)
        if not owner(request): raise ValueError("请先设置访问账号")
        account=accounts.create(body.get("username"),body.get("password"),body.get("display_name"),body.get("role","staff"))
        logged(request,"account.create",account["id"])
        return account
    @app.put("/api/users/{identity}")
    def edit_user(request:Request,identity:str,body:dict):
        admin(request)
        account=accounts.edit_user(identity,body,owner(request))
        logged(request,"account.edit",identity)
        return account
    @app.get("/api/operations")
    def operations(request:Request):
        admin(request);return store.list_operations()

    @app.get("/api/preferences/{name}")
    def preference(request:Request,name:str):
        if not re.fullmatch(r"contract-(?:en|zh|es|fr|ru|ar)",name): raise ValueError("无效设置")
        with store.connect() as conn:
            row=conn.execute("SELECT payload FROM preferences WHERE owner_id=? AND name=?",(owner(request),name)).fetchone()
        return {"value":json.loads(row["payload"]) if row else None}

    @app.put("/api/preferences/{name}")
    def save_preference(request:Request,name:str,body:dict):
        if not re.fullmatch(r"contract-(?:en|zh|es|fr|ru|ar)",name): raise ValueError("无效设置")
        value=body.get("value")
        if not isinstance(value,dict) or set(value)-CONTRACT_FIELDS or any(not isinstance(v,str) or len(v)>20000 for v in value.values()): raise ValueError("常用条款格式无效")
        with store.connect() as conn:
            conn.execute("INSERT INTO preferences VALUES (?,?,?) ON CONFLICT(owner_id,name) DO UPDATE SET payload=excluded.payload",(owner(request),name,json.dumps(value,ensure_ascii=False)))
        return {"ok":True}

    @app.get("/api/bootstrap")
    def bootstrap(request:Request):
        return {"templates":builtin_templates()+store.list_templates(scope(request)),"fields":FIELDS,"item_fields":ITEM_FIELDS,
                "numeric_item_fields":sorted(NUMERIC_ITEM_FIELDS),"computed_fields":["item.row_number","item.amount","item.photo",*["total."+key for key in sorted(TOTAL_FIELDS)]],
                "empty_case":empty_case(),"languages":LANGUAGES,"cloud":store.remote,"number_fields":NUMBER_FIELDS}

    @app.get("/api/cases")
    def cases(request:Request):
        return store.list_cases(scope(request))
    @app.post("/api/cases")
    def create_case(request:Request,body:dict):
        result=store.create_case(_validated_case(body),owner(request),all_access(request));logged(request,"case.create",result["id"]);return result
    @app.get("/api/cases/trash")
    def case_trash(request:Request):
        return store.list_trashed_cases(scope(request))
    @app.get("/api/cases/{identity}")
    def get_case(request:Request,identity:str):
        authorize(request,"case",identity);return store.get_case(identity)
    @app.put("/api/cases/{identity}")
    def save_case(request:Request,identity:str,body:dict):
        authorize(request,"case",identity,True);result=store.save_case(identity,int(body.get("revision",0)),_validated_case(body),all_access(request));logged(request,"case.save",identity);return result
    @app.get("/api/cases/{identity}/versions")
    def versions(request:Request,identity:str):
        authorize(request,"case",identity);return store.list_versions(identity)
    @app.post("/api/cases/{identity}/number")
    def number(request:Request,identity:str,body:dict):
        authorize(request,"case",identity,True);result=store.assign_number(identity,int(body.get("revision",0)),body.get("type"));logged(request,"case.number",identity);return result
    @app.post("/api/cases/{identity}/restore-version")
    def restore_version(request:Request,identity:str,body:dict):
        authorize(request,"case",identity,True);result=store.restore_case_version(identity,int(body.get("revision",0)),int(body.get("source_revision",0)));logged(request,"case.restore-version",identity);return result
    @app.post("/api/cases/{identity}/trash")
    def trash_case(request:Request,identity:str,body:dict):
        authorize(request,"case",identity,True);result=store.trash_case(identity,int(body.get("revision",0)));logged(request,"case.trash",identity);return result
    @app.post("/api/cases/{identity}/restore")
    def restore_case(request:Request,identity:str,body:dict):
        authorize(request,"case_trash",identity,True);result=store.restore_case(identity,int(body.get("revision",0)));logged(request,"case.restore",identity);return result

    @app.get("/api/templates")
    def templates(request:Request):
        return builtin_templates()+store.list_templates(scope(request))
    @app.post("/api/templates")
    def create_template(request:Request,body:dict):
        result=store.create_template(body,owner(request),all_access(request));logged(request,"template.create",result["id"]);return result
    @app.put("/api/templates/{identity}")
    def save_template(request:Request,identity:str,body:dict):
        authorize(request,"template",identity,True);result=store.save_template(identity,int(body.get("revision",0)),body,all_access(request));logged(request,"template.save",identity);return result
    @app.get("/api/templates/trash")
    def trashed_templates(request:Request):
        return store.list_trashed_templates(scope(request))
    @app.post("/api/templates/{identity}/trash")
    def trash_template(request:Request,identity:str,body:dict):
        authorize(request,"template",identity,True);result=store.trash_template(identity,int(body.get("revision",0)));logged(request,"template.trash",identity);return result
    @app.post("/api/templates/{identity}/restore")
    def restore_template(request:Request,identity:str,body:dict):
        authorize(request,"template_trash",identity,True);result=store.restore_template(identity,int(body.get("revision",0)));logged(request,"template.restore",identity);return result

    def audit_for(case,doc_type,template=None):
        previous=store.latest_issued(case["id"]) if case.get("id") else None
        return audit_case(case,doc_type,template,(previous or {}).get("case"))
    @app.post("/api/render")
    def render(request:Request,body:dict):
        case=_validated_case(body["case"]);check_refs(request,case);check_refs(request,body["template"])
        return store.compact(render_sheet(store.hydrate(body["template"]),store.hydrate(case)),owner(request),all_access(request))
    @app.post("/api/audits")
    def audit(request:Request,body:dict):
        case=_validated_case(body["case"])
        if case.get("id"): authorize(request,"case",case["id"])
        return audit_for(case,body.get("type","CI"),body.get("template"))

    @app.post("/api/exports")
    def export(request:Request,body:dict):
        case=_validated_case(body["case"])
        templates=body.get("templates",[])
        if not 1<=len(templates)<=15: raise ValueError("请选择 1 至 15 份单证")
        if not case.get("id"): raise Conflict("请先保存业务资料再导出")
        case_owner=authorize(request,"case",case["id"])
        case=store.compact(case,owner(request),all_access(request))
        if store.get_case(case["id"])!=case: raise Conflict("业务资料版本已变化，请重新保存当前草稿再导出")
        known_builtin={t["id"]:t for t in builtin_templates()}
        for template in templates:
            identity=template.get("id")
            if not identity: raise Conflict("请先保存模板再导出")
            stored=known_builtin.get(identity)
            if stored is None:
                authorize(request,"template",identity);stored=store.get_template(identity)
            if stored!=store.compact(template,owner(request),all_access(request)):
                raise Conflict("模板版本已变化，请重新选择已保存的模板")
        draft=bool(body.get("draft"))
        confirmation=str(body.get("confirmation","")).strip()[:1000]
        checks={t["type"]:audit_for(case,t["type"],t) for t in templates}
        for check in checks.values():
            if not draft and check["critical"] and user(request)["role"]=="staff":
                raise HTTPException(422,"严重异常须由管理员或审核员确认")
            if not draft and (check["critical"] or check["warning"]) and not confirmation:
                raise HTTPException(422,"存在预审异常，请修正、记录确认理由或导出草稿")
        results=[]
        for template in templates:
            hydrated_template=store.hydrate(template)
            sheet=render_sheet(hydrated_template,store.hydrate(case),draft=draft)
            original_xlsx=None
            src_fid=hydrated_template.get("source_xlsx_file_id")
            if src_fid:
                try:
                    if all_access(request) or store.file_owner(src_fid)==owner(request):
                        original_xlsx=store.blob_bytes("files",src_fid)
                except Exception:
                    original_xlsx=None
            filename=f"{template['type']}_{_safe_filename(document_number(case,template['type']) or case['name'])}_{sheet['language']}_{uuid4().hex[:6]}{'_DRAFT' if draft else ''}.xlsx"
            results.append((template,filename,export_workbook(sheet,template=hydrated_template,original_xlsx_bytes=original_xlsx)))
        store.record_exports({**case,"export_draft":draft,"confirmation":confirmation},results,case_owner,actor(request),checks)
        logged(request,"export.draft" if draft else "export.issued",case["id"])
        if len(results)==1:
            _,filename,payload=results[0];media="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            archive=io.BytesIO()
            with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as packed:
                for _,filename,payload in results: packed.writestr(filename,payload)
            filename=f"Documents_{_safe_filename(case['name'])}.zip";payload=archive.getvalue();media="application/zip"
        if store.remote:
            identity=store.save_file(filename,"download",payload,owner(request))
            return {"download_url":store.signed_url("files",identity,filename=filename),"filename":filename}
        return _download(payload,filename,media)

    @app.get("/api/history")
    def history(request:Request):
        records=store.list_exports(scope(request))
        return {"cases":store.list_cases(scope(request)),"exports":[{k:v for k,v in r.items() if k not in {"case","template","audit"}} for r in records]}
    @app.get("/api/exports/{identity}")
    def export_record(request:Request,identity:str):
        authorize(request,"export",identity);return store.get_export(identity)
    @app.get("/api/files/{identity}")
    def stored_file(request:Request,identity:str):
        if store.file_owner(identity)!=owner(request) and not all_access(request): raise HTTPException(403,"无权访问文件")
        record,path=store.read_file(identity)
        if store.remote: return RedirectResponse(store.signed_url("files",identity,filename=record["filename"]))
        return FileResponse(path,filename=record["filename"],media_type="application/octet-stream")
    @app.post("/api/assets")
    def create_asset(request:Request,body:dict):
        if not isinstance(body.get("data"),str) or not all(isinstance(body.get(k),(int,float)) and 0<body[k]<=10000 for k in ("width","height")): raise ValueError("图片格式无效")
        return store.compact({k:body[k] for k in ("data","width","height")},owner(request))
    @app.get("/api/assets/{identity}")
    def asset(request:Request,identity:str):
        if not re.fullmatch(r"[a-f0-9]{64}",identity): raise KeyError(identity)
        if not all_access(request) and not store.asset_allowed(identity,owner(request)): raise HTTPException(403,"无权访问图片")
        with store.connect() as conn:
            if not conn.execute("SELECT 1 FROM assets WHERE id=?",(identity,)).fetchone(): raise KeyError(identity)
        if store.remote: return RedirectResponse(store.signed_url("assets",identity))
        raw=store.blob_bytes("assets",identity)
        with Image.open(io.BytesIO(raw)) as im: media=Image.MIME.get(im.format,"application/octet-stream")
        return Response(raw,media_type=media)

    def worker(job_id,filename,content,purpose,doc_type,account,file_id=None):
        store.update_job(job_id,{"status":"processing"})
        try:
            if purpose=="template":
                if filename.lower().endswith(".xlsx"):
                    result=import_excel_template(filename,content,doc_type,source_file_id=file_id)
                else:
                    image=pdf_page_image(content) if filename.lower().endswith(".pdf") else content
                    from .image_template import deskew_template_image,image_template
                    image=deskew_template_image(image)
                    blocks,width,height=ocr_image(image)
                    result=image_template(Path(filename).stem,doc_type,image,blocks,width,height)
            elif purpose=="document":
                if filename.lower().endswith(".xlsx"):
                    extracted=extract_file(filename,content)
                    inferred_type=extracted.get("inferred_doc_type") or doc_type
                    tmpl=import_excel_template(filename,content,inferred_type,source_file_id=file_id)
                    result={**extracted,"template":tmpl}
                else:
                    image=pdf_page_image(content) if filename.lower().endswith(".pdf") else content
                    from .image_template import deskew_template_image,image_template
                    image=deskew_template_image(image)
                    blocks,width,height=ocr_image(image)
                    extracted=extract_from_image_blocks(image,blocks,width,height)
                    inferred_type=extracted.get("inferred_doc_type") or doc_type
                    tmpl=image_template(Path(filename).stem,inferred_type,image,blocks,width,height)
                    result={**extracted,"template":tmpl}
            else:
                result=extract_file(filename,content)
            store.update_job(job_id,{"status":"completed","result":store.compact(result,account)})
        except Exception as error:
            LOG.warning("Intake failed: %s",type(error).__name__)
            store.update_job(job_id,{"status":"failed","error":"文件识别失败，请检查格式或更换清晰的文件。"})
    def verify_intake(filename,purpose,doc_type):
        if purpose not in {"data","template","external","document"} or doc_type not in DOC_TYPES: raise ValueError("上传用途无效")
        suffix=Path(filename).suffix.lower()
        if suffix not in ALLOWED or purpose in {"template","document"} and suffix in {".docx",".txt"}: raise ValueError("文件格式不支持")
    def submit(request,filename,payload,purpose,doc_type,job_id=None):
        verify_intake(filename,purpose,doc_type);validate_upload(filename,payload)
        if not job_id and store.active_jobs(owner(request))>=10: raise HTTPException(429,"识别任务繁忙，请稍后再试")
        identity=store.save_file(filename,purpose,payload,owner(request))
        job={"id":job_id or uuid4().hex,"status":"queued","filename":filename,"purpose":purpose,"doc_type":doc_type,"file_id":identity}
        if job_id: store.update_job(job_id,job)
        else: store.create_job(job,owner(request))
        logged(request,"intake.upload",identity)
        args=(job["id"],filename,payload,purpose,doc_type,owner(request),identity)
        if store.remote: worker(*args)
        else: executor.submit(worker,*args)
        return store.get_job(job["id"])[1]
    @app.post("/api/intake")
    async def intake(request:Request,file:UploadFile=File(...),purpose:str=Form("data"),doc_type:str=Form("CI")):
        return submit(request,Path(file.filename or "upload").name,await file.read(MAX_FILE+1),purpose,doc_type)
    @app.post("/api/intake/prepare")
    def prepare(request:Request,body:dict):
        if not store.remote: raise ValueError("本地模式使用普通上传")
        filename=Path(str(body.get("filename",""))).name
        purpose=body.get("purpose","data");doc_type=body.get("doc_type","CI")
        verify_intake(filename,purpose,doc_type)
        size=int(body.get("size",0))
        if not 0<size<=MAX_FILE: raise ValueError("文件超出 25 MB 限制")
        if store.active_jobs(owner(request))>=10: raise HTTPException(429,"识别任务繁忙，请稍后再试")
        identity=uuid4().hex
        store.create_job({"id":identity,"status":"awaiting-upload","filename":filename,"purpose":purpose,"doc_type":doc_type},owner(request))
        return {"id":identity,"upload_url":store.signed_url("incoming",identity,"put_object",300,size=size)}
    @app.post("/api/intake/complete")
    def complete(request:Request,body:dict):
        identity=body["id"];job_owner,job=store.get_job(identity)
        if job_owner!=owner(request): raise HTTPException(403,"无权操作该任务")
        if job["status"]!="awaiting-upload": return job
        size=store.s3.head_object(Bucket=store.bucket,Key=f"incoming/{identity}")["ContentLength"]
        if not 0<size<=MAX_FILE:
            store._delete_blob("incoming",identity);raise ValueError("上传文件超出限制")
        if not store.claim_job(identity): return store.get_job(identity)[1]
        try:
            return submit(request,job["filename"],store.blob_bytes("incoming",identity),job["purpose"],job["doc_type"],identity)
        except Exception:
            store.update_job(identity,{"status":"failed","error":"文件上传验证失败"})
            raise
        finally: store._delete_blob("incoming",identity)
    @app.post("/api/intake/text")
    def text_intake(body:dict):
        return extract_file("pasted.txt",str(body.get("text",""))[:200000].encode())
    @app.get("/api/jobs/{identity}")
    def job(request:Request,identity:str):
        job_owner,result=store.get_job(identity)
        if job_owner!=owner(request) and not all_access(request): raise HTTPException(403,"无权访问识别任务")
        return result

    @app.get("/api/maintenance/backup")
    def scheduled_backup(request:Request):
        secret=os.getenv("CRON_SECRET","")
        if not store.remote or not auto_backup or not secret or not hmac.compare_digest(request.headers.get("authorization",""),"Bearer "+secret):
            raise HTTPException(403,"计划备份未配置或认证失败")
        from .backup import daily_backup
        name=daily_backup(store,backup_secret)
        store.log("scheduler","backup.daily",name)
        return {"ok":True}

    @app.post("/api/backup")
    def backup(request:Request,body:dict):
        admin(request)
        from .backup import encrypted_backup
        filename=f"workbench-{uuid4().hex[:12]}.tdbackup"
        payload=encrypted_backup(store,body.get("passphrase"))
        logged(request,"backup.create")
        if store.remote:
            identity=store.save_file(filename,"backup",payload,owner(request))
            return {"download_url":store.signed_url("files",identity,filename=filename),"filename":filename}
        return _download(payload,filename,"application/octet-stream")

    dist=ROOT/"frontend"/"dist"
    if (dist/"assets").exists(): app.mount("/assets",StaticFiles(directory=dist/"assets"),name="assets")
    @app.get("/")
    def home():
        if (dist/"index.html").exists(): return FileResponse(dist/"index.html")
        return Response("工作台前端尚未构建，请执行 pnpm build，或使用 Vite 开发服务。",media_type="text/plain; charset=utf-8")
    return app


app=create_app()
