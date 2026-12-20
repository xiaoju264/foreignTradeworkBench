import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .templates import validate_template


class Conflict(Exception):
    pass


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db = self.directory / "workbench.sqlite3"
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS records (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, revision INTEGER NOT NULL,
                    updated TEXT NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS versions (
                    id TEXT, revision INTEGER, updated TEXT, payload TEXT,
                    PRIMARY KEY (id, revision)
                );
                CREATE TABLE IF NOT EXISTS files (
                    id TEXT PRIMARY KEY, filename TEXT NOT NULL, purpose TEXT NOT NULL,
                    checksum TEXT NOT NULL, created TEXT NOT NULL
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS records_kind ON records(kind, updated)")

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _object(self, record):
        if record is None:
            raise KeyError("记录不存在")
        return {**json.loads(record["payload"]), "id": record["id"], "revision": record["revision"], "updated": record["updated"]}

    def _create(self, kind, obj):
        identity, now = uuid4().hex, timestamp()
        payload = json.dumps({k: v for k, v in obj.items() if k not in {"id", "revision", "updated"}}, ensure_ascii=False)
        with self.connect() as conn:
            conn.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?)", (identity, kind, 1, now, payload))
            conn.execute("INSERT INTO versions VALUES (?, ?, ?, ?)", (identity, 1, now, payload))
        return self._get(kind, identity)

    def _get(self, kind, identity):
        with self.connect() as conn:
            return self._object(conn.execute("SELECT * FROM records WHERE kind=? AND id=?", (kind, identity)).fetchone())

    def _save(self, kind, identity, revision, obj):
        payload = json.dumps({k: v for k, v in obj.items() if k not in {"id", "revision", "updated"}}, ensure_ascii=False)
        now = timestamp()
        with self.connect() as conn:
            cursor = conn.execute("UPDATE records SET revision=revision+1, updated=?, payload=? WHERE id=? AND kind=? AND revision=?", (now, payload, identity, kind, revision))
            if cursor.rowcount != 1:
                raise Conflict("记录已更新，请重新打开后再保存")
            conn.execute("INSERT INTO versions VALUES (?, ?, ?, ?)", (identity, revision + 1, now, payload))
        return self._get(kind, identity)

    def _list(self, kind):
        with self.connect() as conn:
            return [self._object(row) for row in conn.execute("SELECT * FROM records WHERE kind=? ORDER BY updated DESC", (kind,))]

    def create_case(self, obj):
        return self._create("case", obj)

    def get_case(self, identity):
        return self._get("case", identity)

    def save_case(self, identity, revision, obj):
        return self._save("case", identity, revision, obj)

    def list_cases(self):
        return self._list("case")

    def create_template(self, obj):
        return self._create("template", {**validate_template(obj), "builtin": False})

    def save_template(self, identity, revision, obj):
        return self._save("template", identity, revision, {**validate_template(obj), "builtin": False})

    def list_templates(self):
        return self._list("template")

    def get_template(self, identity):
        return self._get("template", identity)

    def _move_template(self, identity, revision, source, destination):
        """Move a template between active use and the recycle bin, preserving all revisions."""
        now = timestamp()
        with self.connect() as conn:
            cursor = conn.execute(
                "UPDATE records SET kind=?, revision=revision+1, updated=? WHERE kind=? AND id=? AND revision=?",
                (destination, now, source, identity, revision),
            )
            if cursor.rowcount != 1:
                raise Conflict("模板状态已变化，请刷新模板库")
            conn.execute(
                "INSERT INTO versions (id, revision, updated, payload) SELECT id, revision, updated, payload FROM records WHERE id=?",
                (identity,),
            )
            return self._object(conn.execute("SELECT * FROM records WHERE id=? AND kind=?", (identity, destination)).fetchone())

    def trash_template(self, identity, revision):
        return self._move_template(identity, revision, "template", "template_trash")

    def restore_template(self, identity, revision):
        return self._move_template(identity, revision, "template_trash", "template")

    def list_trashed_templates(self):
        return self._list("template_trash")

    def list_versions(self, identity):
        with self.connect() as conn:
            return [self._object(row) for row in conn.execute("SELECT id, revision, updated, payload FROM versions WHERE id=? ORDER BY revision DESC", (identity,))]

    def save_file(self, filename, purpose, payload):
        identity = uuid4().hex
        folder = self.directory / "files"
        folder.mkdir(exist_ok=True)
        checksum = hashlib.sha256(payload).hexdigest()
        (folder / identity).write_bytes(payload)
        with self.connect() as conn:
            conn.execute("INSERT INTO files VALUES (?, ?, ?, ?, ?)", (identity, Path(filename).name, purpose, checksum, timestamp()))
        return identity

    def read_file(self, identity):
        with self.connect() as conn:
            record = conn.execute("SELECT * FROM files WHERE id=?", (identity,)).fetchone()
            if record is None:
                raise KeyError("文件不存在")
        return dict(record), self.directory / "files" / record["id"]

    def record_export(self, case, template, filename, payload):
        self.record_exports(case, [(template, filename, payload)])

    def record_exports(self, case, entries):
        folder = self.directory / "files"
        folder.mkdir(exist_ok=True)
        files, records, paths = [], [], []
        now = timestamp()
        try:
            for template, filename, payload in entries:
                identity, record_id = uuid4().hex, uuid4().hex
                target = folder / identity
                paths.append(target)
                target.write_bytes(payload)
                files.append((identity, Path(filename).name, "export", hashlib.sha256(payload).hexdigest(), now))
                snapshot = json.dumps({"name": filename, "file_id": identity, "case": case, "template": template}, ensure_ascii=False)
                records.append((record_id, "export", 1, now, snapshot))
            with self.connect() as conn:
                conn.executemany("INSERT INTO files VALUES (?, ?, ?, ?, ?)", files)
                conn.executemany("INSERT INTO records VALUES (?, ?, ?, ?, ?)", records)
                conn.executemany("INSERT INTO versions VALUES (?, ?, ?, ?)", [(r[0], r[2], r[3], r[4]) for r in records])
        except Exception:
            for target in paths:
                target.unlink(missing_ok=True)
            raise

    def list_exports(self):
        return self._list("export")
