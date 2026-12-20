import argparse
import io
import json
import os
import shutil
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC=b"TDBACKUP2\0"
TABLES=("records","versions","files","assets","asset_grants","number_sequences","document_numbers","operations","preferences","users","account_setup")


def backup(data_dir,target):
    data_dir,target=Path(data_dir).resolve(),Path(target).resolve()
    if target==data_dir or data_dir in target.parents:
        raise ValueError("备份目录必须位于数据目录之外")
    destination=target/datetime.now(timezone.utc).strftime("workbench-%Y%m%d-%H%M%S-%f")
    destination.mkdir(parents=True)
    with sqlite3.connect(data_dir/"workbench.sqlite3") as source,sqlite3.connect(destination/"workbench.sqlite3") as copy:
        source.backup(copy)
    for folder in ("files","assets"):
        if (data_dir/folder).is_dir(): shutil.copytree(data_dir/folder,destination/folder)
    return destination


def _key(passphrase,salt):
    if not isinstance(passphrase,str) or len(passphrase)<12: raise ValueError("备份密码至少 12 位")
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(passphrase.encode())


def encrypted_backup(store,passphrase):
    salt,nonce=os.urandom(16),os.urandom(12)
    key=_key(passphrase,salt)
    with store.connect() as conn:
        if store.remote: conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        else: conn.execute("BEGIN")
        tables={table:[dict(row) for row in conn.execute(f"SELECT * FROM {table}")] for table in TABLES}
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json",json.dumps({"version":2,"tables":tables},ensure_ascii=False))
        for kind in ("files","assets"):
            for row in tables[kind]: archive.writestr(f"{kind}/{row['id']}",store.blob_bytes(kind,row["id"]))
    return MAGIC+salt+nonce+AESGCM(key).encrypt(nonce,buffer.getvalue(),MAGIC)


def daily_backup(store,passphrase,target=None):
    day=datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename=f"workbench-{day}.tdbackup"
    if store.remote:
        # The bucket is private; retention can be configured in the storage provider.
        store._put_blob("backups",filename,encrypted_backup(store,passphrase))
        return filename
    target=Path(target).resolve()
    data=store.directory.resolve()
    if target==data or data in target.parents:
        raise ValueError("备份目录必须位于数据目录之外")
    target.mkdir(parents=True,exist_ok=True)
    destination=target/filename
    if not destination.exists():
        temporary=target/(filename+".tmp")
        temporary.write_bytes(encrypted_backup(store,passphrase))
        os.replace(temporary,destination)
    return destination


def restore_encrypted(payload,passphrase,destination,database_url=None):
    from .accounts import Accounts
    from .storage import Store
    import hashlib
    from cryptography.exceptions import InvalidTag
    if not payload.startswith(MAGIC): raise ValueError("备份格式无效")
    salt=payload[len(MAGIC):len(MAGIC)+16]
    nonce=payload[len(MAGIC)+16:len(MAGIC)+28]
    try: raw=AESGCM(_key(passphrase,salt)).decrypt(nonce,payload[len(MAGIC)+28:],MAGIC)
    except InvalidTag as exc: raise ValueError("备份密码错误或文件损坏") from exc
    destination=Path(destination)
    if not database_url and destination.exists() and any(destination.iterdir()): raise ValueError("请选择空目录恢复")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        manifest=json.loads(archive.read("manifest.json"))
        tables=manifest["tables"]
        if manifest["version"]!=2 or set(tables)!=set(TABLES): raise ValueError("备份版本不支持")
        for kind in ("files","assets"):
            for row in tables[kind]:
                if not row["id"].isalnum(): raise ValueError("备份文件编号无效")
                data=archive.read(f"{kind}/{row['id']}")
                if hashlib.sha256(data).hexdigest()!=(row["checksum"] if kind=="files" else row["id"]): raise ValueError("备份文件校验失败")
        store=Store(destination,database_url)
        Accounts(store)
        with store.connect() as conn:
            for table in TABLES:
                if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("恢复目标数据库必须为空")
        for kind in ("files","assets"):
            for row in tables[kind]: store._put_blob(kind,row["id"],archive.read(f"{kind}/{row['id']}"))
        with store.connect() as conn:
            for table in TABLES:
                allowed={r["column_name"] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=?",(table,))} if store.remote else {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
                for row in tables[table]:
                    if not set(row)<=allowed: raise ValueError("备份字段无效")
                    keys=list(row)
                    conn.execute(f"INSERT INTO {table}({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",tuple(row[k] for k in keys))
    return "云端数据库及对象存储" if database_url else destination


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="外贸单证工作台备份与恢复")
    parser.add_argument("data_dir")
    parser.add_argument("target")
    parser.add_argument("--encrypted",action="store_true")
    parser.add_argument("--restore",action="store_true")
    parser.add_argument("--cloud",action="store_true",help="使用 DATABASE_URL 和对象存储环境变量恢复至空云端数据库")
    args=parser.parse_args()
    passphrase=os.getenv("WORKBENCH_BACKUP_PASSPHRASE")
    if args.restore:
        if args.cloud and not os.getenv("DATABASE_URL"): raise ValueError("云端恢复需要 DATABASE_URL")
        print(restore_encrypted(Path(args.data_dir).read_bytes(),passphrase,args.target,os.getenv("DATABASE_URL") if args.cloud else None))
    elif args.encrypted:
        from .accounts import Accounts
        from .storage import Store
        store=Store(args.data_dir,os.getenv("DATABASE_URL"))
        Accounts(store)
        target=Path(args.target);target.mkdir(parents=True,exist_ok=True)
        destination=target/datetime.now(timezone.utc).strftime("workbench-%Y%m%d-%H%M%S-%f.tdbackup")
        destination.write_bytes(encrypted_backup(store,passphrase))
        print(destination)
    else: print(backup(args.data_dir,args.target))
