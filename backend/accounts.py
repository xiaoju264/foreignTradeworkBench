"""Persistent account, role, session, rate-limit and TOTP controls."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import struct
import time
from urllib.parse import quote
from uuid import uuid4

from .storage import Conflict, timestamp

ROLES={"admin","staff","reviewer"}


def password_hash(password):
    salt=secrets.token_bytes(16)
    digest=hashlib.scrypt(password.encode(),salt=salt,n=2**14,r=8,p=1)
    return salt.hex()+":"+digest.hex()


def check_password(password,encoded):
    try:
        salt,target=encoded.split(":")
        digest=hashlib.scrypt(password[:512].encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex()
        return hmac.compare_digest(digest,target)
    except (ValueError,TypeError):
        return False


def _validate_password(password):
    if not isinstance(password,str) or not 12<=len(password)<=128:
        raise ValueError("密码长度须为 12–128 位")


def _username(value):
    name=str(value or "").strip().casefold()
    if not re.fullmatch(r"[a-z0-9_.@-]{3,80}",name):
        raise ValueError("账号使用 3–80 位英文、数字或邮箱字符")
    return name


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _totp(secret,step):
    key=base64.b32decode(secret+"="*((8-len(secret)%8)%8))
    digest=hmac.new(key,struct.pack(">Q",step),hashlib.sha1).digest()
    point=digest[-1]&15
    value=(struct.unpack(">I",digest[point:point+4])[0]&0x7fffffff)%1_000_000
    return f"{value:06d}"


class Accounts:
    def __init__(self,store):
        self.store=store
        self.fake_hash=password_hash(secrets.token_urlsafe(18))
        with store.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL, role TEXT NOT NULL,
                    password_hash TEXT NOT NULL, active INTEGER NOT NULL, totp_secret TEXT, pending_secret TEXT, recovery TEXT NOT NULL DEFAULT '[]',
                    last_totp INTEGER NOT NULL DEFAULT -1, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS user_sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL, created TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS login_limits (identity TEXT PRIMARY KEY, attempts INTEGER NOT NULL, started DOUBLE PRECISION NOT NULL)
                ; CREATE TABLE IF NOT EXISTS account_setup (id TEXT PRIMARY KEY)
            """)

    def enabled(self):
        with self.store.connect() as conn:
            return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    @staticmethod
    def public(row):
        return {k:row[k] for k in ("id","username","display_name","role","created")}|{"active":bool(row["active"]),"mfa_enabled":bool(row["totp_secret"])}

    def get(self,identity):
        with self.store.connect() as conn:
            row=conn.execute("SELECT * FROM users WHERE id=?",(identity,)).fetchone()
            if not row:raise KeyError("账号不存在")
            return self.public(row)

    def create(self,username,password,display_name,role="staff",first=False):
        username=_username(username)
        _validate_password(password)
        if role not in ROLES:raise ValueError("角色无效")
        if first and self.enabled():
            raise Conflict("管理员账号已存在")
        identity=uuid4().hex
        with self.store.connect() as conn:
            if first:
                gate=conn.execute("INSERT INTO account_setup VALUES ('initial') ON CONFLICT DO NOTHING")
                if gate.rowcount!=1 or conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                    raise Conflict("管理员账号已存在")
            if conn.execute("SELECT 1 FROM users WHERE username=?",(username,)).fetchone():
                raise Conflict("账号已存在")
            # The unique administrator login name and transaction prevent duplicate setup.
            conn.execute("INSERT INTO users(id,username,display_name,role,password_hash,active,created) VALUES (?,?,?,?,?,?,?)",
                (identity,username,str(display_name or username)[:80],"admin" if first else role,password_hash(password),1,timestamp()))
        if first:self.store.claim_legacy(identity)
        return self.get(identity)

    def list_users(self):
        with self.store.connect() as conn:
            return [self.public(row) for row in conn.execute("SELECT * FROM users ORDER BY created")]

    def authenticate(self,username,password,code,remote):
        try:username=_username(username)
        except ValueError:username="invalid"
        now=time.time()
        keys=[_digest("ip:"+remote),_digest("account:"+username)]
        with self.store.connect() as conn:
            attempts=[]
            for key in keys:
                entry=conn.execute("""INSERT INTO login_limits(identity,attempts,started) VALUES (?,1,?)
                    ON CONFLICT(identity) DO UPDATE SET attempts=CASE WHEN login_limits.started<? THEN 1 ELSE login_limits.attempts+1 END,
                    started=CASE WHEN login_limits.started<? THEN excluded.started ELSE login_limits.started END
                    RETURNING attempts""",(key,now,now-300,now-300)).fetchone()
                attempts.append(entry["attempts"])
            if any(count>8 for count in attempts):
                return None,"limited"
            row=conn.execute("SELECT * FROM users WHERE username=?",(username,)).fetchone()
        valid=check_password(str(password or ""),row["password_hash"] if row else self.fake_hash)
        if not row or not valid or not row["active"]:
            return None,"invalid"
        if row["totp_secret"] and not code:
            return None,"mfa"
        if row["totp_secret"] and not self.verify_second_factor(row,str(code)):
            return None,"invalid"
        with self.store.connect() as conn:
            for key in keys:conn.execute("DELETE FROM login_limits WHERE identity=?",(key,))
            conn.execute("DELETE FROM user_sessions WHERE expires<?",(now,))
        return self.public(row),None

    def verify_second_factor(self,row,code):
        step=int(time.time()//30)
        if re.fullmatch(r"\d{6}",code):
            accepted=next((n for n in (step-1,step,step+1) if hmac.compare_digest(_totp(row["totp_secret"],n),code)),None)
            if accepted is not None:
                with self.store.connect() as conn:
                    return conn.execute("UPDATE users SET last_totp=? WHERE id=? AND last_totp<?",(accepted,row["id"],accepted)).rowcount==1
        digest=_digest(code.strip().upper().replace("-",""))
        recovery=json.loads(row["recovery"])
        if digest in recovery:
            updated=json.dumps([c for c in recovery if c!=digest])
            with self.store.connect() as conn:
                return conn.execute("UPDATE users SET recovery=? WHERE id=? AND recovery=?",(updated,row["id"],row["recovery"])).rowcount==1
        return False

    def issue(self,user):
        token=secrets.token_urlsafe(32)
        with self.store.connect() as conn:
            conn.execute("INSERT INTO user_sessions VALUES (?,?,?,?)",(_digest(token),user["id"],time.time()+8*3600,timestamp()))
        return token

    def resolve(self,token):
        if not token:return None
        with self.store.connect() as conn:
            row=conn.execute("SELECT u.* FROM users u JOIN user_sessions s ON u.id=s.user_id WHERE s.token=? AND s.expires>? AND u.active=1",(_digest(token),time.time())).fetchone()
            return self.public(row) if row else None

    def logout(self,token):
        if token:
            with self.store.connect() as conn:conn.execute("DELETE FROM user_sessions WHERE token=?",(_digest(token),))

    def change_password(self,identity,old,new):
        _validate_password(new)
        with self.store.connect() as conn:
            row=conn.execute("SELECT password_hash FROM users WHERE id=?",(identity,)).fetchone()
            if not row or not check_password(str(old),row["password_hash"]):raise ValueError("原密码错误")
            conn.execute("UPDATE users SET password_hash=? WHERE id=?",(password_hash(new),identity))
            conn.execute("DELETE FROM user_sessions WHERE user_id=?",(identity,))

    def edit_user(self,identity,body,actor):
        current=self.get(identity)
        if identity==actor and (body.get("active") is False or body.get("role","admin")!="admin"):
            raise ValueError("管理员不能禁用或降级自己的账号")
        role=body.get("role",current["role"])
        if role not in ROLES:raise ValueError("角色无效")
        active=bool(body.get("active",current["active"]))
        with self.store.connect() as conn:
            if current["role"]=="admin" and (role!="admin" or not active):
                count=conn.execute("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND active=1").fetchone()["n"]
                if count<=1:raise ValueError("必须保留至少一个有效管理员")
            conn.execute("UPDATE users SET display_name=?,role=?,active=? WHERE id=?",(str(body.get("display_name",current["display_name"]))[:80],role,int(active),identity))
            if body.get("password"):
                _validate_password(body["password"])
                conn.execute("UPDATE users SET password_hash=? WHERE id=?",(password_hash(body["password"]),identity))
            conn.execute("DELETE FROM user_sessions WHERE user_id=?",(identity,))
        return self.get(identity)

    def start_mfa(self,user):
        with self.store.connect() as conn:
            row=conn.execute("SELECT totp_secret FROM users WHERE id=?",(user["id"],)).fetchone()
            if row["totp_secret"]:raise Conflict("已启用双因素认证")
            secret=base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
            conn.execute("UPDATE users SET pending_secret=? WHERE id=?",(secret,user["id"]))
        label=quote("TradeWorkbench:"+user["username"])
        return {"secret":secret,"uri":f"otpauth://totp/{label}?secret={secret}&issuer=TradeWorkbench&digits=6&period=30"}

    def enable_mfa(self,user,code):
        with self.store.connect() as conn:
            row=conn.execute("SELECT pending_secret FROM users WHERE id=?",(user["id"],)).fetchone()
            secret=row["pending_secret"]
            step=int(time.time()//30)
            accepted=next((n for n in (step-1,step,step+1) if secret and hmac.compare_digest(_totp(secret,n),str(code))),None)
            if accepted is None:raise ValueError("验证码错误")
            codes=[secrets.token_hex(6).upper() for _ in range(8)]
            conn.execute("UPDATE users SET totp_secret=?,pending_secret=NULL,recovery=?,last_totp=? WHERE id=?",(secret,json.dumps([_digest(c) for c in codes]),accepted,user["id"]))
        return {"recovery_codes":codes}

    def disable_mfa(self,user,password,code):
        with self.store.connect() as conn:
            row=conn.execute("SELECT * FROM users WHERE id=?",(user["id"],)).fetchone()
        if not check_password(password,row["password_hash"]):raise ValueError("密码错误")
        if row["totp_secret"] and not self.verify_second_factor(row,code):raise ValueError("验证码或恢复码错误")
        with self.store.connect() as conn:
            conn.execute("UPDATE users SET totp_secret=NULL,pending_secret=NULL,recovery='[]',last_totp=-1 WHERE id=?",(user["id"],))
