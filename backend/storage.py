import base64
import hashlib
import io
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from uuid import uuid4

from PIL import Image
from .domain import NUMBER_FIELDS, document_number
from .templates import validate_template


class Conflict(Exception):
    pass


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PostgresConnection:
    """Small DB-API adapter for the SQL subset shared by local and hosted storage."""
    def __init__(self, conn):
        self.conn=conn

    def execute(self, query, args=()):
        return self.conn.execute(query.replace("?", "%s"),args)

    def executemany(self,query,args):
        with self.conn.cursor() as cur:
            return cur.executemany(query.replace("?","%s"),args)

    def executescript(self, script):
        for query in script.split(";"):
            if query.strip():
                self.execute(query)


class Store:
    def __init__(self, directory, database_url=None):
        self.remote=bool(database_url)
        self.database_url=database_url
        self.directory=Path(directory)
        self.db=None if self.remote else self.directory/"workbench.sqlite3"
        self.bucket=os.getenv("WORKBENCH_S3_BUCKET","")
        self.s3=None
        if self.remote:
            if not self.bucket:
                raise RuntimeError("云端模式需要私有对象存储 WORKBENCH_S3_BUCKET")
            import boto3
            from botocore.config import Config
            self.s3=boto3.client("s3",endpoint_url=os.getenv("WORKBENCH_S3_ENDPOINT") or None,
                region_name=os.getenv("WORKBENCH_S3_REGION","auto"),
                aws_access_key_id=os.getenv("WORKBENCH_S3_ACCESS_KEY"),
                aws_secret_access_key=os.getenv("WORKBENCH_S3_SECRET_KEY"),
                config=Config(signature_version="s3v4",s3={"addressing_style":"path"}))
        else:
            self.directory.mkdir(parents=True,exist_ok=True)
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS records (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, revision INTEGER NOT NULL,
                    updated TEXT NOT NULL, payload TEXT NOT NULL, owner_id TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS versions (
                    id TEXT, revision INTEGER, updated TEXT, payload TEXT,
                    PRIMARY KEY (id, revision)
                );
                CREATE TABLE IF NOT EXISTS files (
                    id TEXT PRIMARY KEY, filename TEXT NOT NULL, purpose TEXT NOT NULL,
                    checksum TEXT NOT NULL, created TEXT NOT NULL, owner_id TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS assets (id TEXT PRIMARY KEY, size INTEGER NOT NULL, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS asset_grants (asset_id TEXT NOT NULL, owner_id TEXT NOT NULL, PRIMARY KEY(asset_id,owner_id));
                CREATE TABLE IF NOT EXISTS number_sequences (doc_type TEXT, year TEXT, value INTEGER NOT NULL, PRIMARY KEY(doc_type,year));
                CREATE TABLE IF NOT EXISTS document_numbers (doc_type TEXT, number TEXT, case_id TEXT NOT NULL, PRIMARY KEY(doc_type,number));
                CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, created TEXT NOT NULL, result TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS preferences (owner_id TEXT NOT NULL, name TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(owner_id,name));
                CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, status TEXT NOT NULL, updated TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS records_kind ON records(kind, updated);
                CREATE INDEX IF NOT EXISTS operations_created ON operations(created)
            """)
            for table in ("records","files"):
                if self.remote:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS owner_id TEXT NOT NULL DEFAULT ''")
                elif "owner_id" not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN owner_id TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def connect(self):
        if self.remote:
            import psycopg
            from psycopg.rows import dict_row
            with psycopg.connect(self.database_url,row_factory=dict_row,connect_timeout=10) as conn:
                yield PostgresConnection(conn)
        else:
            conn=sqlite3.connect(self.db,timeout=15)
            conn.row_factory=sqlite3.Row
            try:
                with conn:
                    yield conn
            finally:
                conn.close()

    def _object(self,record):
        if record is None:
            raise KeyError("记录不存在")
        result={**json.loads(record["payload"]),"id":record["id"],"revision":record["revision"],"updated":record["updated"]}
        return result

    def owner(self,kind,identity):
        with self.connect() as conn:
            record=conn.execute("SELECT owner_id FROM records WHERE id=? AND kind=?",(identity,kind)).fetchone()
            if record is None:
                raise KeyError("记录不存在")
            return record["owner_id"]

    def file_owner(self,identity):
        with self.connect() as conn:
            record=conn.execute("SELECT owner_id FROM files WHERE id=?",(identity,)).fetchone()
            if record is None:
                raise KeyError("文件不存在")
            return record["owner_id"]

    def claim_legacy(self,owner):
        with self.connect() as conn:
            conn.execute("UPDATE records SET owner_id=? WHERE owner_id=''",(owner,))
            conn.execute("UPDATE files SET owner_id=? WHERE owner_id=''",(owner,))
            conn.execute("UPDATE preferences SET owner_id=? WHERE owner_id=''",(owner,))
            conn.execute("UPDATE jobs SET owner_id=? WHERE owner_id=''",(owner,))
            conn.execute("INSERT INTO asset_grants SELECT asset_id,? FROM asset_grants WHERE owner_id='' ON CONFLICT DO NOTHING",(owner,))

    def log(self,actor,action,target="",result="ok"):
        with self.connect() as conn:
            conn.execute("INSERT INTO operations VALUES (?,?,?,?,?,?)",(uuid4().hex,actor,action,str(target)[:150],timestamp(),result))

    def list_operations(self,limit=200):
        with self.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM operations ORDER BY created DESC LIMIT ?",(min(500,limit),))]

    def _put_blob(self,kind,identity,payload):
        if self.remote:
            self.s3.put_object(Bucket=self.bucket,Key=f"{kind}/{identity}",Body=payload)
        else:
            folder=self.directory/kind
            folder.mkdir(exist_ok=True)
            (folder/identity).write_bytes(payload)

    def _delete_blob(self,kind,identity):
        if self.remote:
            self.s3.delete_object(Bucket=self.bucket,Key=f"{kind}/{identity}")
        else:
            (self.directory/kind/identity).unlink(missing_ok=True)

    def blob_bytes(self,kind,identity):
        if self.remote:
            with self.s3.get_object(Bucket=self.bucket,Key=f"{kind}/{identity}")["Body"] as body:
                return body.read()
        return (self.directory/kind/identity).read_bytes()

    def signed_url(self,kind,identity,method="get_object",expires=300,filename=None,size=None):
        if not self.remote:
            raise ValueError("仅云端对象存储支持签名地址")
        params={"Bucket":self.bucket,"Key":f"{kind}/{identity}"}
        if size is not None and method=="put_object": params["ContentLength"]=size
        if filename and method=="get_object":
            from urllib.parse import quote
            params["ResponseContentDisposition"]="attachment; filename*=UTF-8''"+quote(filename)
        return self.s3.generate_presigned_url(method,Params=params,ExpiresIn=expires)

    def asset_allowed(self,identity,owner):
        with self.connect() as conn:
            return conn.execute("SELECT 1 FROM asset_grants WHERE asset_id=? AND owner_id=?",(identity,owner)).fetchone() is not None

    def _asset(self,data,owner):
        try:
            raw=base64.b64decode(data,validate=True)
            if not raw or len(raw)>8*1024*1024:
                raise ValueError("图片大小超出限制")
            with Image.open(io.BytesIO(raw)) as image:
                if image.width*image.height>30_000_000 or image.format not in {"PNG","JPEG","GIF","WEBP","BMP","TIFF"}:
                    raise ValueError("图片像素或格式超出限制")
                image.verify()
        except (OSError,ValueError,Image.DecompressionBombError) as exc:
            raise ValueError("无效图片数据") from exc
        identity=hashlib.sha256(raw).hexdigest()
        with self.connect() as conn:
            exists=conn.execute("SELECT 1 FROM assets WHERE id=?",(identity,)).fetchone()
            if not exists:
                self._put_blob("assets",identity,raw)
                conn.execute("INSERT INTO assets VALUES (?,?,?) ON CONFLICT DO NOTHING",(identity,len(raw),timestamp()))
            conn.execute("INSERT INTO asset_grants VALUES (?,?) ON CONFLICT DO NOTHING",(identity,owner))
        return identity

    def compact(self,obj,owner="",allow_all=False):
        if isinstance(obj,list):
            return [self.compact(item,owner,allow_all) for item in obj]
        if not isinstance(obj,dict):
            return obj
        if isinstance(obj.get("data"),str) and "width" in obj and "height" in obj:
            ref=self._asset(obj["data"],owner)
            return {**{k:self.compact(v,owner,allow_all) for k,v in obj.items() if k not in {"data","asset_id"}},"asset_id":ref}
        if "asset_id" in obj and "width" in obj and "height" in obj:
            ref=str(obj["asset_id"])
            if not self.asset_allowed(ref,owner):
                if not allow_all:
                    raise ValueError("图片资料不可访问")
                with self.connect() as conn:
                    if not conn.execute("SELECT 1 FROM assets WHERE id=?",(ref,)).fetchone():
                        raise ValueError("图片资料不存在")
                    conn.execute("INSERT INTO asset_grants VALUES (?,?) ON CONFLICT DO NOTHING",(ref,owner))
        return {k:self.compact(v,owner,allow_all) for k,v in obj.items()}

    def validate_assets(self,obj,owner,allow_all=False):
        if isinstance(obj,list):
            for item in obj:self.validate_assets(item,owner,allow_all)
        elif isinstance(obj,dict):
            if "asset_id" in obj and "width" in obj and "height" in obj:
                ref=str(obj["asset_id"])
                if not re.fullmatch(r"[a-f0-9]{64}",ref):
                    raise ValueError("图片编号格式错误")
                with self.connect() as conn:
                    if not conn.execute("SELECT 1 FROM assets WHERE id=?",(ref,)).fetchone():
                        raise ValueError("图片资料不存在")
                if not allow_all and not self.asset_allowed(ref,owner):
                    raise ValueError("图片资料不可访问")
            for value in obj.values():self.validate_assets(value,owner,allow_all)

    def hydrate(self,obj):
        if isinstance(obj,list):
            return [self.hydrate(item) for item in obj]
        if not isinstance(obj,dict):
            return obj
        result={k:self.hydrate(v) for k,v in obj.items()}
        if "asset_id" in result and "width" in result and "height" in result and not result.get("data"):
            result["data"]=base64.b64encode(self.blob_bytes("assets",result["asset_id"])).decode()
        return result

    def _payload(self,obj,owner="",allow_all=False):
        return json.dumps(self.compact({k:v for k,v in obj.items() if k not in {"id","revision","updated"}},owner,allow_all),ensure_ascii=False)

    def _create(self,kind,obj,owner="",allow_all=False):
        identity,now=uuid4().hex,timestamp()
        payload=self._payload(obj,owner,allow_all)
        with self.connect() as conn:
            conn.execute("INSERT INTO records (id,kind,revision,updated,payload,owner_id) VALUES (?,?,?,?,?,?)",(identity,kind,1,now,payload,owner))
            conn.execute("INSERT INTO versions VALUES (?,?,?,?)",(identity,1,now,payload))
        return self._get(kind,identity)

    def _get(self,kind,identity):
        with self.connect() as conn:
            return self._object(conn.execute("SELECT * FROM records WHERE kind=? AND id=?",(kind,identity)).fetchone())

    def _save(self,kind,identity,revision,obj,owner=None,allow_all=False):
        owner=self.owner(kind,identity) if owner is None else owner
        payload=self._payload(obj,owner,allow_all)
        now=timestamp()
        with self.connect() as conn:
            cursor=conn.execute("UPDATE records SET revision=revision+1,updated=?,payload=? WHERE id=? AND kind=? AND revision=?",(now,payload,identity,kind,revision))
            if cursor.rowcount!=1:
                raise Conflict("记录已更新，请重新打开后再保存")
            conn.execute("INSERT INTO versions VALUES (?,?,?,?)",(identity,revision+1,now,payload))
        return self._get(kind,identity)

    def _list(self,kind,owner=None):
        with self.connect() as conn:
            query="SELECT * FROM records WHERE kind=?"
            args=[kind]
            if owner is not None:
                query+=" AND owner_id=?";args.append(owner)
            return [self._object(row) for row in conn.execute(query+" ORDER BY updated DESC",args)]

    def create_case(self,obj,owner="",allow_all=False):
        return self._create("case",obj,owner,allow_all)

    def get_case(self,identity):
        return self._get("case",identity)

    def save_case(self,identity,revision,obj,allow_all=False):
        return self._save("case",identity,revision,obj,allow_all=allow_all)

    def list_cases(self,owner=None):
        return self._list("case",owner)

    def create_template(self,obj,owner="",allow_all=False):
        return self._create("template",{**validate_template(obj),"builtin":False},owner,allow_all)

    def save_template(self,identity,revision,obj,allow_all=False):
        return self._save("template",identity,revision,{**validate_template(obj),"builtin":False},allow_all=allow_all)

    def list_templates(self,owner=None):
        return self._list("template",owner)

    def get_template(self,identity):
        return self._get("template",identity)

    def _move_record(self,identity,revision,source,destination):
        now=timestamp()
        with self.connect() as conn:
            cursor=conn.execute("UPDATE records SET kind=?,revision=revision+1,updated=? WHERE kind=? AND id=? AND revision=?",(destination,now,source,identity,revision))
            if cursor.rowcount!=1:
                raise Conflict("记录状态已变化，请刷新")
            conn.execute("INSERT INTO versions(id,revision,updated,payload) SELECT id,revision,updated,payload FROM records WHERE id=?",(identity,))
            return self._object(conn.execute("SELECT * FROM records WHERE id=? AND kind=?",(identity,destination)).fetchone())

    def trash_template(self,identity,revision):
        return self._move_record(identity,revision,"template","template_trash")

    def restore_template(self,identity,revision):
        return self._move_record(identity,revision,"template_trash","template")

    def list_trashed_templates(self,owner=None):
        return self._list("template_trash",owner)

    def trash_case(self,identity,revision):
        return self._move_record(identity,revision,"case","case_trash")

    def restore_case(self,identity,revision):
        return self._move_record(identity,revision,"case_trash","case")

    def list_trashed_cases(self,owner=None):
        return self._list("case_trash",owner)

    def list_versions(self,identity):
        with self.connect() as conn:
            return [self._object(row) for row in conn.execute("SELECT id,revision,updated,payload FROM versions WHERE id=? ORDER BY revision DESC",(identity,))]

    def restore_case_version(self,identity,revision,source_revision):
        with self.connect() as conn:
            saved=conn.execute("SELECT id,revision,updated,payload FROM versions WHERE id=? AND revision=?",(identity,source_revision)).fetchone()
        return self.save_case(identity,revision,self._object(saved),allow_all=True)

    def _reserve_number(self,conn,doc_type,number,case_id):
        if not number:
            raise ValueError("正式单证必须有编号")
        cursor=conn.execute("INSERT INTO document_numbers VALUES (?,?,?) ON CONFLICT DO NOTHING",(doc_type,number,case_id))
        if cursor.rowcount==0:
            owner=conn.execute("SELECT case_id FROM document_numbers WHERE doc_type=? AND number=?",(doc_type,number)).fetchone()
            if not owner or owner["case_id"]!=case_id:
                raise Conflict(f"{doc_type} 编号 {number} 已用于其他业务，请更换编号")

    def assign_number(self,identity,revision,doc_type):
        if doc_type not in NUMBER_FIELDS:
            raise ValueError("单证类型无效")
        current=self.get_case(identity)
        if current["revision"]!=revision:
            raise Conflict("业务资料已修改，请刷新")
        if document_number(current,doc_type):
            return current
        owner=self.owner("case",identity)
        year=datetime.now().strftime("%Y")
        now=timestamp()
        with self.connect() as conn:
            while True:
                seq=conn.execute("INSERT INTO number_sequences(doc_type,year,value) VALUES (?,?,1) ON CONFLICT(doc_type,year) DO UPDATE SET value=number_sequences.value+1 RETURNING value",(doc_type,year)).fetchone()["value"]
                number=f"{doc_type}-{year}-{seq:05d}"
                if not conn.execute("SELECT 1 FROM document_numbers WHERE doc_type=? AND number=?",(doc_type,number)).fetchone():
                    break
            current["fields"]={**current.get("fields",{}),NUMBER_FIELDS[doc_type]:number}
            payload=json.dumps({k:v for k,v in current.items() if k not in {"id","revision","updated"}},ensure_ascii=False)
            cursor=conn.execute("UPDATE records SET revision=revision+1,updated=?,payload=? WHERE kind='case' AND id=? AND revision=?",(now,payload,identity,revision))
            if cursor.rowcount!=1:
                raise Conflict("业务资料已修改，请刷新")
            self._reserve_number(conn,doc_type,number,identity)
            conn.execute("INSERT INTO versions VALUES (?,?,?,?)",(identity,revision+1,now,payload))
        return self.get_case(identity)

    def save_file(self,filename,purpose,payload,owner="",identity=None):
        identity=identity or uuid4().hex
        checksum=hashlib.sha256(payload).hexdigest()
        self._put_blob("files",identity,payload)
        try:
            with self.connect() as conn:
                conn.execute("INSERT INTO files(id,filename,purpose,checksum,created,owner_id) VALUES (?,?,?,?,?,?)",(identity,Path(filename).name,purpose,checksum,timestamp(),owner))
        except Exception:
            self._delete_blob("files",identity)
            raise
        return identity

    def read_file(self,identity):
        with self.connect() as conn:
            record=conn.execute("SELECT * FROM files WHERE id=?",(identity,)).fetchone()
            if record is None:
                raise KeyError("文件不存在")
        return dict(record),None if self.remote else self.directory/"files"/identity

    def record_export(self,case,template,filename,payload,owner=""):
        self.record_exports(case,[(template,filename,payload)],owner)

    def record_exports(self,case,entries,owner="",actor="local",export_checks=None):
        files,records,paths=[],[],[]
        now=timestamp()
        try:
            for template,filename,payload in entries:
                identity,record_id=uuid4().hex,uuid4().hex
                paths.append(identity)
                self._put_blob("files",identity,payload)
                checksum=hashlib.sha256(payload).hexdigest()
                files.append((identity,Path(filename).name,"export",checksum,now,owner))
                snapshot={"name":filename,"file_id":identity,"case":case,"template":template,"case_id":case.get("id"),
                    "case_revision":case.get("revision"),"type":template["type"],"number":document_number(case,template["type"]),
                    "status":"draft" if case.get("export_draft") else "issued","operator":actor,"checksum":checksum,
                    "confirmation":case.get("confirmation",""),"audit":(export_checks or {}).get(template["type"])}
                records.append((record_id,"export",1,now,self._payload(snapshot,owner,True),owner))
            with self.connect() as conn:
                if case.get("id"):
                    if not self.remote: conn.execute('BEGIN IMMEDIATE')
                    query="SELECT revision FROM records WHERE kind='case' AND id=?"+(" FOR UPDATE" if self.remote else "")
                    row=conn.execute(query,(case["id"],)).fetchone()
                    if not row or case.get("revision")!=row["revision"]:
                        raise Conflict("业务资料版本已变化，请重新导出")
                    if not case.get("export_draft"):
                        for template,_,_ in entries:self._reserve_number(conn,template["type"],document_number(case,template["type"]),case["id"])
                conn.executemany("INSERT INTO files(id,filename,purpose,checksum,created,owner_id) VALUES (?,?,?,?,?,?)",files)
                conn.executemany("INSERT INTO records(id,kind,revision,updated,payload,owner_id) VALUES (?,?,?,?,?,?)",records)
                conn.executemany("INSERT INTO versions VALUES (?,?,?,?)",[(r[0],r[2],r[3],r[4]) for r in records])
        except Exception:
            for identity in paths:self._delete_blob("files",identity)
            raise

    def list_exports(self,owner=None):
        return self._list("export",owner)

    def get_export(self,identity):
        return self._get("export",identity)

    def latest_issued(self,case_id,doc_type=None):
        return next((r for r in self.list_exports() if (r.get("case_id") or r.get("case",{}).get("id"))==case_id and
            (doc_type is None or (r.get("type") or r.get("template",{}).get("type"))==doc_type) and r.get("status","draft" if r.get("case",{}).get("export_draft") else "issued")=="issued"),None)

    def create_job(self,job,owner):
        with self.connect() as conn:
            conn.execute("INSERT INTO jobs VALUES (?,?,?,?,?)",(job["id"],owner,job["status"],timestamp(),json.dumps(job,ensure_ascii=False)))

    def update_job(self,job_id,changes):
        with self.connect() as conn:
            row=conn.execute("SELECT payload FROM jobs WHERE id=?",(job_id,)).fetchone()
            if not row:return
            data={**json.loads(row["payload"]),**changes}
            conn.execute("UPDATE jobs SET status=?,updated=?,payload=? WHERE id=?",(data["status"],timestamp(),json.dumps(data,ensure_ascii=False),job_id))

    def get_job(self,job_id):
        with self.connect() as conn:
            row=conn.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
            if not row:raise KeyError("识别任务不存在")
            return row["owner_id"],{**json.loads(row["payload"]),"status":row["status"]}

    def active_jobs(self,owner):
        cutoff=(datetime.now(timezone.utc)-timedelta(minutes=20)).isoformat(timespec="seconds")
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) AS n FROM jobs WHERE owner_id=? AND status IN ('queued','processing','awaiting-upload') AND updated>?",(owner,cutoff)).fetchone()["n"]

    def claim_job(self,identity):
        with self.connect() as conn:
            return conn.execute("UPDATE jobs SET status='processing',updated=? WHERE id=? AND status='awaiting-upload'",(timestamp(),identity)).rowcount==1

    def migrate_legacy_images(self):
        # Each revision is updated in place without changing record identity or revision.
        with self.connect() as conn:
            records=[dict(r) for r in conn.execute("SELECT id,owner_id,payload FROM records WHERE payload LIKE '%\"data\"%'")]
            versions=[dict(r) for r in conn.execute("SELECT v.id,v.revision,r.owner_id,v.payload FROM versions v JOIN records r ON r.id=v.id WHERE v.payload LIKE '%\"data\"%'")]
        for table,entries in (("records",records),("versions",versions)):
            for entry in entries:
                try:
                    original=json.loads(entry["payload"])
                    packed=self.compact(original,entry["owner_id"],True)
                    if packed==original:continue
                    payload=json.dumps(packed,ensure_ascii=False)
                    with self.connect() as conn:
                        if table=="records":
                            conn.execute("UPDATE records SET payload=? WHERE id=? AND payload=?",(payload,entry["id"],entry["payload"]))
                        else:
                            conn.execute("UPDATE versions SET payload=? WHERE id=? AND revision=? AND payload=?",(payload,entry["id"],entry["revision"],entry["payload"]))
                except ValueError:
                    # Retain legacy artwork that cannot be validated rather than discarding it.
                    continue
