#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Publisher Pro Ultimate — single-file system.
Run:  python Publisher_Pro_Ultimate.py
Install: pip install -r requirements.txt
Env: OWNER_ID, TELEGRAM_API_ID, TELEGRAM_API_HASH, SESSION_ENCRYPTION_KEY,
     GEMINI_API_KEY, AI_PROVIDER, AI_MODEL, PORT, PUBLISHER_HOME, DATABASE_PATH
"""
from __future__ import annotations

import os, sys, re, json, time, uuid, hashlib, sqlite3, asyncio, threading, logging, shutil, mimetypes, urllib.request, urllib.error
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

try:
    from fastapi import FastAPI, Request, HTTPException
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
    import uvicorn
    FASTAPI_OK = True
except Exception:
    FASTAPI_OK = False

try:
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    from telethon.errors import SessionPasswordNeededError, FloodWaitError
    TELETHON_OK = True
except Exception:
    TELETHON_OK = False

try:
    from cryptography.fernet import Fernet
    CRYPTO_OK = True
except Exception:
    CRYPTO_OK = False

try:
    from PIL import Image
    import imagehash
    PIL_OK = True
except Exception:
    PIL_OK = False

try:
    import pytesseract
    OCR_OK = True
except Exception:
    OCR_OK = False

try:
    import fitz
    PDF_OK = True
except Exception:
    PDF_OK = False

try:
    import docx
    DOCX_OK = True
except Exception:
    DOCX_OK = False

try:
    import openpyxl
    XLSX_OK = True
except Exception:
    XLSX_OK = False

APP_NAME = "Publisher Pro Ultimate"
BASE = Path(os.getenv("PUBLISHER_HOME", Path(__file__).resolve().parent / "publisher_data"))
FILES = BASE / "files"
BACKUPS = BASE / "backups"
FILES.mkdir(parents=True, exist_ok=True)
BACKUPS.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.getenv("DATABASE_PATH", BASE / "publisher.sqlite3"))

OWNER_ID = int(os.getenv("OWNER_ID", "1") or 1)
TELEGRAM_API_ID = int(os.getenv("TELEGRAM_API_ID", "0") or 0)
TELEGRAM_API_HASH = os.getenv("TELEGRAM_API_HASH", "").strip()
SESSION_ENCRYPTION_KEY = os.getenv("SESSION_ENCRYPTION_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
AI_PROVIDER = os.getenv("AI_PROVIDER", "gemini").strip()
AI_MODEL = os.getenv("AI_MODEL", "gemini-2.5-flash").strip()
PORT = int(os.getenv("PORT", "8000") or 8000)

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("publisher-pro")

REQUIREMENTS = """fastapi
uvicorn[standard]
telethon
cryptography
pillow
pytesseract
PyMuPDF
python-docx
openpyxl
imagehash
"""

def now() -> str:
    return datetime.now(timezone.utc).isoformat()

def ts() -> float:
    return time.time()

def jd(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))

def pj(x: str, default: Any = None) -> Any:
    try:
        return json.loads(x) if x else (default if default is not None else {})
    except Exception:
        return default if default is not None else {}

def safe_name(s: str) -> str:
    return re.sub(r"[^\w.\-]+", "_", str(s), flags=re.UNICODE)[:120] or "file"

def sha_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()

def sha_text(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8", "ignore")).hexdigest()

def norm_text(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"https?://\S+", "", s)
    s = re.sub(r"[^\w\u0600-\u06FF]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

def extract_title(text: str, fallback: str = "") -> str:
    for line in (text or "").splitlines():
        line = re.sub(r"https?://\S+", "", line).strip(" -_#*")
        if len(line) >= 4:
            return line[:160]
    return fallback[:160]

SUBJECTS = ["تاريخ", "رياضيات", "فيزياء", "كيمياء", "أحياء", "عربي", "لغة عربية", "إنجليزي", "لغة إنجليزية", "جغرافيا", "فلسفة", "منطق", "اقتصاد", "إحصاء", "حاسوب", "علوم"]

def detect_subject(text: str) -> str:
    low = (text or "").lower()
    for s in SUBJECTS:
        if s in low:
            return s
    return ""

SCHEMA = r"""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, role TEXT NOT NULL DEFAULT 'user', status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admins(user_id INTEGER PRIMARY KEY, permissions TEXT DEFAULT '{}', granted_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS subscriptions(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, package TEXT DEFAULT 'basic', status TEXT DEFAULT 'active', starts_at TEXT, expires_at TEXT, price INTEGER DEFAULT 50, created_at TEXT);
CREATE TABLE IF NOT EXISTS activation_codes(code TEXT PRIMARY KEY, package TEXT DEFAULT 'pro', max_uses INTEGER DEFAULT 1, used_count INTEGER DEFAULT 0, expires_at TEXT, features TEXT DEFAULT '{}', created_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS activation_uses(id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL, user_id INTEGER NOT NULL, used_at TEXT);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL, description TEXT DEFAULT '', account_id INTEGER, status TEXT DEFAULT 'active', autopilot TEXT DEFAULT 'auto', created_at TEXT, FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS telegram_accounts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, phone TEXT NOT NULL, api_id INTEGER, api_hash TEXT, label TEXT, status TEXT DEFAULT 'pending', last_error TEXT, created_at TEXT, FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS telegram_sessions(account_id INTEGER PRIMARY KEY, session_blob TEXT NOT NULL, updated_at TEXT, FOREIGN KEY(account_id) REFERENCES telegram_accounts(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, account_id INTEGER, title TEXT, chat_id TEXT NOT NULL, username TEXT, source_type TEXT DEFAULT 'channel', category TEXT DEFAULT '', priority INTEGER DEFAULT 0, status TEXT DEFAULT 'active', last_message_id INTEGER DEFAULT 0, last_scan TEXT, created_at TEXT, UNIQUE(project_id, chat_id), FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS destinations(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, account_id INTEGER, title TEXT, chat_id TEXT NOT NULL, username TEXT, caption_mode TEXT DEFAULT 'keep', caption_prefix TEXT DEFAULT '', caption_suffix TEXT DEFAULT '', template_id INTEGER, daily_limit INTEGER DEFAULT 0, min_interval INTEGER DEFAULT 0, last_sent REAL DEFAULT 0, status TEXT DEFAULT 'active', created_at TEXT, UNIQUE(project_id, chat_id), FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS relations(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, source_id INTEGER NOT NULL, destination_id INTEGER NOT NULL, template_id INTEGER, allow_words TEXT DEFAULT '', deny_words TEXT DEFAULT '', media_types TEXT DEFAULT 'all', priority INTEGER DEFAULT 0, min_interval INTEGER DEFAULT 0, dedup INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1, created_at TEXT, UNIQUE(source_id, destination_id), FOREIGN KEY(source_id) REFERENCES sources(id), FOREIGN KEY(destination_id) REFERENCES destinations(id));
CREATE TABLE IF NOT EXISTS templates(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT, body TEXT, created_at TEXT, FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS template_vars(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT NOT NULL, value TEXT, UNIQUE(project_id, name));
CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT, conditions TEXT DEFAULT '{}', action TEXT, enabled INTEGER DEFAULT 1, created_at TEXT);
CREATE TABLE IF NOT EXISTS routing_rules(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT, conditions TEXT DEFAULT '{}', destination_id INTEGER, priority INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS content(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, source_id INTEGER, source_message_id TEXT, text TEXT DEFAULT '', file_path TEXT, media_type TEXT DEFAULT 'text', sha256 TEXT, phash TEXT, metadata TEXT DEFAULT '{}', state TEXT DEFAULT 'imported', created_at TEXT, UNIQUE(source_id, source_message_id));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, content_id INTEGER NOT NULL, relation_id INTEGER, destination_id INTEGER NOT NULL, status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, scheduled_at REAL DEFAULT 0, last_error TEXT, idempotency_key TEXT UNIQUE, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS published(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, content_id INTEGER, destination_id INTEGER, telegram_message_id TEXT, status TEXT DEFAULT 'sent', published_at TEXT, UNIQUE(content_id, destination_id));
CREATE TABLE IF NOT EXISTS duplicates(id INTEGER PRIMARY KEY AUTOINCREMENT, destination_id INTEGER NOT NULL, fingerprint TEXT NOT NULL, content_id INTEGER, created_at TEXT, UNIQUE(destination_id, fingerprint));
CREATE TABLE IF NOT EXISTS scheduled_posts(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, destination_id INTEGER NOT NULL, text TEXT DEFAULT '', file_path TEXT, media_type TEXT DEFAULT 'text', run_at REAL NOT NULL, recurrence TEXT DEFAULT 'once', interval_value INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1, last_run REAL, created_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS ai_cache(cache_key TEXT PRIMARY KEY, response TEXT, expires_at REAL, created_at TEXT);
CREATE TABLE IF NOT EXISTS ai_usage(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, provider TEXT, model TEXT, tokens INTEGER DEFAULT 0, cost REAL DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, message TEXT, read_at TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS activity_logs(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, action TEXT, details TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS backups(id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, size INTEGER, created_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS settings(user_id INTEGER, key TEXT, value TEXT, PRIMARY KEY(user_id, key));
CREATE INDEX IF NOT EXISTS idx_tasks_queue ON tasks(status, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_content_project ON content(project_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_published_dest ON published(destination_id, published_at);
CREATE INDEX IF NOT EXISTS idx_sources_project ON sources(project_id, status);
CREATE INDEX IF NOT EXISTS idx_dest_project ON destinations(project_id, status);
"""

class Store:
    def __init__(self, path=DB_PATH):
        self.path = str(path)
        self.lock = threading.RLock()
        with self.conn() as c:
            c.executescript(SCHEMA)
    def conn(self):
        c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
        return c
    def q(self, sql, args=(), one=False):
        with self.lock, self.conn() as c:
            cur = c.execute(sql, args)
            rows = cur.fetchall()
            if one:
                return rows[0] if rows else None
            return rows
    def x(self, sql, args=()):
        with self.lock, self.conn() as c:
            cur = c.execute(sql, args)
            c.commit()
            return cur.lastrowid
    def rc(self, sql, args=()):
        with self.lock, self.conn() as c:
            cur = c.execute(sql, args)
            c.commit()
            return cur.rowcount

DB = Store()
DB.x("INSERT OR IGNORE INTO users(id,username,first_name,role,status,created_at) VALUES(?,?,?,?,?,?)", (OWNER_ID, "owner", "Owner", "owner", "active", now()))

def get_setting(uid, key, default=None):
    r = DB.q("SELECT value FROM settings WHERE user_id=? AND key=?", (uid, key), True)
    return r["value"] if r else default

def set_setting(uid, key, value):
    DB.x("INSERT OR REPLACE INTO settings(user_id,key,value) VALUES(?,?,?)", (uid, key, str(value)))

def log_activity(uid, action, details=""):
    DB.x("INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (uid, action, str(details)[:3000], now()))

def notify(uid, kind, message):
    DB.x("INSERT INTO notifications(user_id,kind,message,created_at) VALUES(?,?,?,?)", (uid, kind, message, now()))

def ensure_user(uid, username="", first_name=""):
    row = DB.q("SELECT * FROM users WHERE id=?", (uid,), True)
    if not row:
        role = "owner" if uid == OWNER_ID else "user"
        DB.x("INSERT INTO users(id,username,first_name,role,status,created_at) VALUES(?,?,?,?,?,?)", (uid, username, first_name, role, "active", now()))
        log_activity(uid, "user_joined")
    else:
        if username or first_name:
            DB.x("UPDATE users SET username=?,first_name=? WHERE id=?", (username or row["username"], first_name or row["first_name"], uid))
    return DB.q("SELECT * FROM users WHERE id=?", (uid,), True)

def is_owner(uid):
    if uid == OWNER_ID:
        return True
    r = DB.q("SELECT role FROM users WHERE id=?", (uid,), True)
    return bool(r and r["role"] == "owner")

def is_admin(uid):
    if is_owner(uid):
        return True
    r = DB.q("SELECT role FROM users WHERE id=?", (uid,), True)
    if r and r["role"] == "admin":
        return True
    return bool(DB.q("SELECT 1 FROM admins WHERE user_id=?", (uid,), True))

def active_subscription(uid):
    return DB.q("SELECT * FROM subscriptions WHERE user_id=? AND status='active' AND (expires_at IS NULL OR expires_at>?) ORDER BY id DESC LIMIT 1", (uid, now()), True)

def user_allowed(uid):
    u = DB.q("SELECT status FROM users WHERE id=?", (uid,), True)
    if not u or u["status"] != "active":
        return False
    if is_owner(uid):
        return True
    required = get_setting(0, "subscription_required", "0") == "1"
    if not required:
        return True
    return bool(active_subscription(uid))

def redeem_code(uid, code):
    row = DB.q("SELECT * FROM activation_codes WHERE code=?", (code.strip().upper(),), True)
    if not row:
        raise ValueError("كود التفعيل غير صحيح")
    if row["expires_at"] and row["expires_at"] < now():
        raise ValueError("انتهت صلاحية الكود")
    if row["used_count"] >= row["max_uses"]:
        raise ValueError("تم استهلاك الكود")
    DB.x("UPDATE activation_codes SET used_count=used_count+1 WHERE code=?", (row["code"],))
    DB.x("INSERT INTO activation_uses(code,user_id,used_at) VALUES(?,?,?)", (row["code"], uid, now()))
    expires = row["expires_at"] or (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    DB.x("INSERT INTO subscriptions(user_id,package,status,starts_at,expires_at,price,created_at) VALUES(?,?,?,?,?,?,?)", (uid, row["package"], "active", now(), expires, int(get_setting(0, "price", "50")), now()))
    notify(uid, "subscription", "تم تفعيل الاشتراك")
    log_activity(uid, "activation_code_used", row["code"])

_FERNET = None
def fernet():
    global _FERNET
    if _FERNET is not None:
        return _FERNET
    if not CRYPTO_OK:
        raise RuntimeError("ثبت cryptography لتشفير الجلسات")
    key = SESSION_ENCRYPTION_KEY
    if not key:
        key_file = BASE / "session.key"
        if key_file.exists():
            key = key_file.read_text().strip()
        else:
            key = Fernet.generate_key().decode()
            key_file.write_text(key)
            try:
                os.chmod(key_file, 0o600)
            except Exception:
                pass
    _FERNET = Fernet(key.encode() if isinstance(key, str) else key)
    return _FERNET

def enc_text(s):
    return fernet().encrypt((s or "").encode("utf-8")).decode()

def dec_text(s):
    return fernet().decrypt((s or "").encode("utf-8")).decode()

class TelegramManager:
    def __init__(self):
        self.clients = {}
        self.pending = {}
        self.lock = asyncio.Lock()
    def _chat_ref(self, chat):
        chat = str(chat or "").strip()
        if re.fullmatch(r"-?\d+", chat):
            return int(chat)
        return chat.lstrip("@")
    async def client(self, account, allow_unauth=False):
        if not TELETHON_OK:
            raise RuntimeError("ثبت telethon أولًا")
        aid = int(account["id"])
        async with self.lock:
            c = self.clients.get(aid)
            if c and c.is_connected():
                return c
            sess = DB.q("SELECT session_blob FROM telegram_sessions WHERE account_id=?", (aid,), True)
            session = StringSession(dec_text(sess["session_blob"])) if sess else StringSession()
            api_id = int(account["api_id"] or TELEGRAM_API_ID)
            api_hash = account["api_hash"] or TELEGRAM_API_HASH
            if not api_id or not api_hash:
                raise RuntimeError("API ID / API Hash غير مضبوطين")
            c = TelegramClient(session, api_id, api_hash)
            await c.connect()
            if not allow_unauth and not await c.is_user_authorized():
                raise RuntimeError("الحساب غير مسجل الدخول")
            self.clients[aid] = c
            return c
    async def send_code(self, aid):
        acc = DB.q("SELECT * FROM telegram_accounts WHERE id=?", (aid,), True)
        if not acc:
            raise ValueError("الحساب غير موجود")
        c = await self.client(acc, allow_unauth=True)
        sent = await c.send_code_request(acc["phone"])
        self.pending[aid] = sent.phone_code_hash
        DB.x("UPDATE telegram_accounts SET status='code_sent',last_error=NULL WHERE id=?", (aid,))
        return {"ok": True, "message": "تم إرسال كود التحقق"}
    async def verify(self, aid, code, password=None):
        acc = DB.q("SELECT * FROM telegram_accounts WHERE id=?", (aid,), True)
        if not acc:
            raise ValueError("الحساب غير موجود")
        c = await self.client(acc, allow_unauth=True)
        phone_hash = self.pending.get(aid)
        if not phone_hash:
            raise ValueError("أرسل كود التحقق أولًا")
        try:
            await c.sign_in(phone=acc["phone"], code=code, phone_code_hash=phone_hash)
        except SessionPasswordNeededError:
            if not password:
                raise ValueError("الحساب محمي بكلمة مرور 2FA")
            await c.sign_in(password=password)
        me = await c.get_me()
        blob = enc_text(c.session.save())
        DB.x("INSERT OR REPLACE INTO telegram_sessions(account_id,session_blob,updated_at) VALUES(?,?,?)", (aid, blob, now()))
        label = " ".join(x for x in [getattr(me, "first_name", ""), getattr(me, "last_name", "")] if x).strip()
        DB.x("UPDATE telegram_accounts SET status='active',label=?,last_error=NULL WHERE id=?", (label or acc["label"], aid))
        DB.x("INSERT OR IGNORE INTO users(id,username,first_name,role,status,created_at) VALUES(?,?,?,?,?,?)", (aid, "", "", "user", "active", now()))
        self.pending.pop(aid, None)
        return {"ok": True, "user_id": getattr(me, "id", None), "username": getattr(me, "username", None), "name": label}
    async def logout(self, aid):
        c = self.clients.pop(aid, None)
        if c:
            try:
                await c.log_out()
            except Exception:
                try:
                    await c.disconnect()
                except Exception:
                    pass
        DB.x("DELETE FROM telegram_sessions WHERE account_id=?", (aid,))
        DB.x("UPDATE telegram_accounts SET status='disconnected' WHERE id=?", (aid,))
        return {"ok": True}
    async def dialogs(self, aid):
        acc = DB.q("SELECT * FROM telegram_accounts WHERE id=?", (aid,), True)
        c = await self.client(acc)
        out = []
        async for d in c.iter_dialogs(limit=300):
            if not (d.is_channel or d.is_group):
                continue
            ent = d.entity
            out.append({"id": d.id, "title": d.name or getattr(ent, "title", ""), "username": getattr(ent, "username", None), "type": "channel" if d.is_channel else "group"})
        return out
    async def send(self, aid, chat, text, file_path=None):
        acc = DB.q("SELECT * FROM telegram_accounts WHERE id=?", (aid,), True)
        if not acc:
            raise RuntimeError("حساب الإرسال غير موجود")
        c = await self.client(acc)
        entity = await c.get_entity(self._chat_ref(chat))
        if file_path and Path(file_path).exists():
            msg = await c.send_file(entity, file_path, caption=(text or "")[:1024])
        else:
            msg = await c.send_message(entity, (text or "")[:4096])
        return getattr(msg, "id", 0)

TM = TelegramManager()

def guess_ext(msg):
    if getattr(msg, "photo", None):
        return ".jpg"
    if getattr(msg, "video", None):
        return ".mp4"
    if getattr(msg, "audio", None):
        return ".mp3"
    if getattr(msg, "voice", None):
        return ".ogg"
    if getattr(msg, "document", None):
        name = getattr(msg.file, "name", None) if getattr(msg, "file", None) else None
        if name:
            return Path(name).suffix or ".bin"
        mime = getattr(msg.file, "mime_type", None) if getattr(msg, "file", None) else None
        return mimetypes.guess_extension(mime or "") or ".bin"
    return ".bin"

def media_type_from_path(path):
    ext = Path(path).suffix.lower()
    if ext in (".jpg", ".jpeg", ".png", ".webp"):
        return "photo"
    if ext in (".mp4", ".mov", ".mkv", ".webm"):
        return "video"
    if ext in (".mp3", ".ogg", ".wav", ".m4a"):
        return "audio"
    if ext in (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt"):
        return "document"
    return "document"

def analyze_file(path):
    p = Path(path)
    out = {"title": "", "subject": "", "grade": "", "term": "", "file_type": p.suffix.lower().lstrip("."), "file_name": p.name, "pages": None, "text": "", "summary": ""}
    ext = p.suffix.lower()
    text = ""
    try:
        if ext == ".pdf" and PDF_OK:
            doc = fitz.open(path)
            out["pages"] = len(doc)
            chunks = []
            for page in doc[:min(len(doc), 40)]:
                chunks.append(page.get_text())
            text = "\n".join(chunks).strip()
            if len(text) < 40 and OCR_OK and PIL_OK:
                import io
                ocr_parts = []
                for page in doc[:min(len(doc), 10)]:
                    pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                    img = Image.open(io.BytesIO(pix.tobytes("png")))
                    ocr_parts.append(pytesseract.image_to_string(img, lang="ara+eng"))
                text = "\n".join(ocr_parts).strip()
        elif ext in (".jpg", ".jpeg", ".png", ".webp") and OCR_OK and PIL_OK:
            text = pytesseract.image_to_string(Image.open(path), lang="ara+eng")
        elif ext == ".docx" and DOCX_OK:
            text = "\n".join(x.text for x in docx.Document(path).paragraphs)
        elif ext == ".xlsx" and XLSX_OK:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            rows = []
            for ws in wb:
                for row in ws.iter_rows(values_only=True):
                    rows.append(" | ".join("" if c is None else str(c) for c in row))
            text = "\n".join(rows)
        elif ext in (".txt", ".md", ".csv"):
            text = p.read_text(errors="ignore")
    except Exception as e:
        out["error"] = str(e)[:400]
    out["text"] = (text or "")[:60000]
    out["summary"] = re.sub(r"\s+", " ", out["text"])[:600]
    out["title"] = extract_title(out["text"], p.stem)
    out["subject"] = detect_subject(out["text"])
    m = re.search(r"(الصف|صف)\s*([^\n]{2,30})", out["text"])
    if m:
        out["grade"] = m.group(0)[:60]
    m = re.search(r"(الترم|الفصل الدراسي)\s*([^\n]{1,20})", out["text"])
    if m:
        out["term"] = m.group(0)[:60]
    return out

def phash_file(path):
    if not (PIL_OK and path and Path(path).exists()):
        return ""
    ext = Path(path).suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        return ""
    try:
        return str(imagehash.phash(Image.open(path)))
    except Exception:
        return ""

def content_fingerprint(content):
    base = content["sha256"] or sha_text(content["text"] or "")
    ph = content["phash"] or ""
    return f"{base}|ph:{ph}" if ph else base

def analyze_content(text, meta, content=None):
    d = dict(meta or {})
    if not d.get("title"):
        d["title"] = extract_title(text, d.get("file_name", ""))
    if not d.get("subject"):
        d["subject"] = detect_subject(text + " " + d.get("title", ""))
    return d

def template_vars(content, source=None, dest=None):
    meta = pj(content["metadata"], {}) if content else {}
    text = content["text"] if content else ""
    title = meta.get("title") or extract_title(text, meta.get("file_name", ""))
    subject = meta.get("subject") or detect_subject(text + " " + title)
    file_name = meta.get("file_name") or (Path(content["file_path"]).name if content and content["file_path"] else "")
    file_type = meta.get("file_type") or (Path(file_name).suffix.lstrip(".") if file_name else "")
    dt = datetime.now()
    variables = {
        "#العنوان": title,
        "#المادة": subject,
        "#الصف": meta.get("grade", ""),
        "#الترم": meta.get("term", ""),
        "#نوع_الملف": file_type,
        "#اسم_الملف": file_name,
        "#المصدر": source["title"] if source else "",
        "#التاريخ": dt.strftime("%Y-%m-%d"),
        "#اليوم": dt.strftime("%A"),
        "#الرابط": meta.get("url", ""),
        "#رقم_المنشور": str(content["source_message_id"]) if content else "",
        "#ملخص": meta.get("summary", ""),
    }
    project_id = content["project_id"] if content else None
    if project_id:
        for r in DB.q("SELECT name,value FROM template_vars WHERE project_id=?", (project_id,)):
            variables["#" + r["name"].lstrip("#")] = r["value"] or ""
    return variables

def render_template(body, content, source=None, dest=None):
    out = body or ""
    variables = template_vars(content, source, dest)
    for k in sorted(variables, key=len, reverse=True):
        out = out.replace(k, str(variables[k] or ""))
    return out

def build_caption(dest, content, relation=None, source=None):
    original = content["text"] or ""
    mode = (dest["caption_mode"] or "keep").lower()
    template_id = relation["template_id"] if relation and relation["template_id"] else dest["template_id"]
    body = ""
    if template_id:
        t = DB.q("SELECT body FROM templates WHERE id=?", (template_id,), True)
        body = t["body"] if t else ""
    if mode == "media":
        return ""
    if mode == "replace":
        caption = render_template(body, content, source, dest) if body else original
    elif mode == "edit":
        caption = re.sub(r"[ \t]+", " ", original).strip()
    else:
        caption = original
    prefix = dest["caption_prefix"] or ""
    suffix = dest["caption_suffix"] or ""
    if prefix:
        caption = prefix + "\n" + caption
    if suffix:
        caption = caption + "\n" + suffix
    return caption.strip()

def filter_ok(relation, text, media_type):
    low = (text or "").lower()
    allow = [w.strip().lower() for w in (relation["allow_words"] or "").split(",") if w.strip()]
    deny = [w.strip().lower() for w in (relation["deny_words"] or "").split(",") if w.strip()]
    if allow and not any(w in low for w in allow):
        return False
    if any(w in low for w in deny):
        return False
    mt = (relation["media_types"] or "all").strip().lower()
    if mt != "all":
        allowed = [x.strip() for x in mt.split(",") if x.strip()]
        if media_type not in allowed:
            return False
    return True

def is_duplicate(dest_id, fp):
    return bool(DB.q("SELECT 1 FROM duplicates WHERE destination_id=? AND fingerprint=?", (dest_id, fp), True))

async def process_task(task_id):
    t = DB.q("SELECT * FROM tasks WHERE id=?", (task_id,), True)
    if not t or t["status"] not in ("pending", "retry"):
        return
    claimed = DB.rc("UPDATE tasks SET status='processing',attempts=attempts+1,updated_at=? WHERE id=? AND status IN ('pending','retry')", (now(), task_id))
    if claimed != 1:
        return
    content = DB.q("SELECT * FROM content WHERE id=?", (t["content_id"],), True)
    dest = DB.q("SELECT * FROM destinations WHERE id=?", (t["destination_id"],), True)
    relation = DB.q("SELECT * FROM relations WHERE id=?", (t["relation_id"],), True) if t["relation_id"] else None
    source = DB.q("SELECT * FROM sources WHERE id=?", (content["source_id"],), True) if content and content["source_id"] else None
    project = DB.q("SELECT * FROM projects WHERE id=?", (t["project_id"],), True)
    if not content or not dest or not project:
        DB.x("UPDATE tasks SET status='failed',last_error=?,updated_at=? WHERE id=?", ("بيانات ناقصة", now(), task_id))
        return
    if dest["status"] != "active":
        DB.x("UPDATE tasks SET status='paused',updated_at=? WHERE id=?", (now(), task_id))
        return
    if project["autopilot"] == "manual":
        DB.x("UPDATE tasks SET status='review',updated_at=? WHERE id=?", (now(), task_id))
        return
    dl = int(dest["daily_limit"] or 0)
    if dl:
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        n = DB.q("SELECT COUNT(*) n FROM published WHERE destination_id=? AND published_at>=?", (dest["id"], since), True)["n"]
        if n >= dl:
            DB.x("UPDATE tasks SET scheduled_at=?,updated_at=? WHERE id=?", (ts() + 300, now(), task_id))
            return
    interval = max(int(dest["min_interval"] or 0), int(relation["min_interval"] or 0) if relation else 0)
    if interval:
        since_last = ts() - float(dest["last_sent"] or 0)
        if since_last < interval:
            DB.x("UPDATE tasks SET scheduled_at=?,updated_at=? WHERE id=?", (ts() + int(interval - since_last) + 1, now(), task_id))
            return
    account_id = dest["account_id"] or project["account_id"]
    if not account_id:
        DB.x("UPDATE tasks SET status='retry',scheduled_at=?,last_error=?,updated_at=? WHERE id=?", (ts() + 60, "لا يوجد حساب تيليجرام", now(), task_id))
        return
    try:
        caption = build_caption(dest, content, relation, source)
        file_path = content["file_path"]
        if not caption and not file_path:
            raise RuntimeError("المحتوى فارغ")
        mid = await TM.send(int(account_id), dest["chat_id"], caption, file_path)
        DB.x("INSERT OR IGNORE INTO published(task_id,content_id,destination_id,telegram_message_id,status,published_at) VALUES(?,?,?,?,?,?)", (task_id, content["id"], dest["id"], str(mid), "sent", now()))
        DB.x("INSERT OR IGNORE INTO duplicates(destination_id,fingerprint,content_id,created_at) VALUES(?,?,?,?)", (dest["id"], content_fingerprint(content), content["id"], now()))
        DB.x("UPDATE tasks SET status='sent',last_error=NULL,updated_at=? WHERE id=?", (now(), task_id))
        DB.x("UPDATE destinations SET last_sent=? WHERE id=?", (ts(), dest["id"]))
        if project:
            notify(project["user_id"], "published", f"تم النشر في {dest['title']}")
    except FloodWaitError as e:
        wait = int(getattr(e, "seconds", 30)) + 1
        DB.x("UPDATE tasks SET status='retry',scheduled_at=?,last_error=?,updated_at=? WHERE id=?", (ts() + wait, f"FloodWait {wait}s", now(), task_id))
    except Exception as e:
        attempts = int(t["attempts"] or 0) + 1
        status = "failed" if attempts >= 5 else "retry"
        wait = min(300, 2 ** attempts)
        DB.x("UPDATE tasks SET status=?,scheduled_at=?,last_error=?,updated_at=? WHERE id=?", (status, ts() + wait, str(e)[:1000], now(), task_id))
        log.exception("task %s failed: %s", task_id, e)
        if project:
            notify(project["user_id"], "publish_error", f"تعذر النشر: {str(e)[:200]}")

async def worker_loop():
    while True:
        try:
            row = DB.q("SELECT id FROM tasks WHERE status IN ('pending','retry') AND scheduled_at<=? ORDER BY id LIMIT 1", (ts(),), True)
            if row:
                await process_task(int(row["id"]))
            else:
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            break
        except Exception:
            log.exception("worker loop")
            await asyncio.sleep(3)

def source_chat_ref(s):
    chat = s["chat_id"] or s["username"] or ""
    chat = str(chat).strip()
    if re.fullmatch(r"-?\d+", chat):
        return int(chat)
    return chat.lstrip("@")

def _fingerprints(content):
    fps = []
    s = content["sha256"] or sha_text(content["text"] or "")
    if s:
        fps.append("sha:" + s)
    nt = norm_text(content["text"] or "")
    if len(nt) >= 20:
        fps.append("txt:" + sha_text(nt))
    if content["phash"]:
        fps.append("ph:" + content["phash"])
    meta = pj(content["metadata"], {})
    fn = (meta.get("file_name") or "").lower()
    if fn:
        fps.append("fn:" + fn)
    return fps

def _eval_project_rules(pid, text, media_type, source_id):
    out = {"exclude": False, "review": False, "priority": 0}
    low = (text or "").lower()
    for r in DB.q("SELECT * FROM rules WHERE project_id=? AND enabled=1", (pid,)):
        c = pj(r["conditions"], {})
        kws = c.get("keywords") or []
        mts = c.get("media_types") or []
        srcs = c.get("source_ids") or []
        if kws and not any(str(w).lower() in low for w in kws):
            continue
        if mts and media_type not in mts:
            continue
        if srcs and int(source_id) not in [int(x) for x in srcs]:
            continue
        act = (r["action"] or "").lower()
        if act == "exclude":
            out["exclude"] = True
        elif act == "review":
            out["review"] = True
        elif act == "priority_high":
            out["priority"] += 10
        elif act == "priority_low":
            out["priority"] -= 10
    return out

def _routing_destinations(pid, text, meta, media_type):
    out = []
    low = (text or "").lower()
    subj = (meta.get("subject") or "").lower()
    for r in DB.q("SELECT * FROM routing_rules WHERE project_id=? AND enabled=1 ORDER BY priority DESC, id ASC", (pid,)):
        c = pj(r["conditions"], {})
        kws = c.get("keywords") or []
        subjects = c.get("subjects") or []
        mts = c.get("media_types") or []
        if kws and not any(str(w).lower() in low for w in kws):
            continue
        if subjects and not any(str(s).lower() in subj for s in subjects):
            continue
        if mts and media_type not in mts:
            continue
        if r["destination_id"]:
            out.append(int(r["destination_id"]))
    return out

def ingest_message(source, message_id, text, file_path=None, media_type="text"):
    old = DB.q("SELECT id FROM content WHERE source_id=? AND source_message_id=?", (source["id"], str(message_id)), True)
    if old:
        return old["id"]
    digest = sha_file(file_path) if file_path and Path(file_path).exists() else sha_text(text)
    ph = phash_file(file_path) if file_path else ""
    meta = {}
    if file_path and Path(file_path).exists():
        meta.update(analyze_file(file_path))
        if not text:
            text = meta.get("text", "")
    meta = analyze_content(text, meta)
    meta["file_type"] = meta.get("file_type") or (Path(file_path).suffix.lstrip(".") if file_path else "")
    meta["file_name"] = meta.get("file_name") or (Path(file_path).name if file_path else "")
    rule_res = _eval_project_rules(source["project_id"], text, media_type, source["id"])
    if rule_res["exclude"]:
        return None
    cid = DB.x("INSERT INTO content(project_id,source_id,source_message_id,text,file_path,media_type,sha256,phash,metadata,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)", (source["project_id"], source["id"], str(message_id), text or "", file_path, media_type, digest, ph, jd(meta), now()))
    content = DB.q("SELECT * FROM content WHERE id=?", (cid,), True)
    fps = _fingerprints(content)

    def dup(dest_id):
        for f in fps:
            if DB.q("SELECT 1 FROM duplicates WHERE destination_id=? AND fingerprint=?", (dest_id, f), True):
                return True
        return False

    def add_task(dest_id, relation_id, status="pending"):
        if dup(dest_id):
            return
        if DB.q("SELECT 1 FROM published WHERE content_id=? AND destination_id=?", (cid, dest_id), True):
            return
        key = f"{cid}:{dest_id}"
        DB.x("INSERT OR IGNORE INTO tasks(project_id,content_id,relation_id,destination_id,status,scheduled_at,idempotency_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)", (source["project_id"], cid, relation_id, dest_id, status, ts(), key, now(), now()))

    st = "review" if rule_res["review"] else "pending"
    rels = DB.q("SELECT * FROM relations WHERE source_id=? AND enabled=1", (source["id"],))
    for rel in rels:
        if not filter_ok(rel, text, media_type):
            continue
        if int(rel["dedup"] or 1) and dup(rel["destination_id"]):
            continue
        add_task(rel["destination_id"], rel["id"], st)
    for did in _routing_destinations(source["project_id"], text, meta, media_type):
        d = DB.q("SELECT id FROM destinations WHERE id=? AND project_id=? AND status='active'", (did, source["project_id"]), True)
        if d:
            add_task(did, None, st)
    log_activity(source["project_id"], "content_ingested", cid)
    return cid

async def monitor_once():
    rows = DB.q("SELECT s.*, p.account_id AS project_account, p.status AS project_status FROM sources s JOIN projects p ON p.id=s.project_id WHERE s.status='active' AND p.status='active'")
    for s in rows:
        account_id = s["account_id"] or s["project_account"]
        if not account_id:
            continue
        acc = DB.q("SELECT * FROM telegram_accounts WHERE id=?", (account_id,), True)
        if not acc or acc["status"] != "active":
            continue
        try:
            c = await TM.client(acc)
            entity = await c.get_entity(source_chat_ref(s))
            last = int(s["last_message_id"] or 0)
            if last == 0:
                latest = None
                async for m in c.iter_messages(entity, limit=1):
                    latest = m
                if latest:
                    DB.x("UPDATE sources SET last_message_id=?,last_scan=? WHERE id=?", (latest.id, now(), s["id"]))
                continue
            count = 0
            async for m in c.iter_messages(entity, min_id=last, limit=30, reverse=True):
                text = m.message or ""
                path = None
                mt = "text"
                if m.media:
                    ext = guess_ext(m)
                    path = str(FILES / f"{s['id']}_{m.id}_{uuid.uuid4().hex[:6]}{ext}")
                    try:
                        await c.download_media(m, file=path)
                    except Exception:
                        path = None
                    if path:
                        mt = media_type_from_path(path)
                ingest_message(s, m.id, text, path, mt)
                DB.x("UPDATE sources SET last_message_id=?,last_scan=? WHERE id=?", (m.id, now(), s["id"]))
                count += 1
            if count == 0:
                DB.x("UPDATE sources SET last_scan=? WHERE id=?", (now(), s["id"]))
        except FloodWaitError as e:
            await asyncio.sleep(int(getattr(e, "seconds", 30)) + 1)
        except Exception as e:
            DB.x("UPDATE sources SET last_scan=? WHERE id=?", (now(), s["id"]))
            log.warning("source %s scan error: %s", s["id"], e)

async def monitor_loop():
    while True:
        try:
            await monitor_once()
        except asyncio.CancelledError:
            break
        except Exception:
            log.exception("monitor loop")
        await asyncio.sleep(25)

def finish_schedule(row, success=True):
    rec = row["recurrence"] or "once"
    if not success or rec == "once":
        DB.x("UPDATE scheduled_posts SET enabled=0,last_run=? WHERE id=?", (ts(), row["id"]))
        return
    if rec == "interval":
        delta = max(60, int(row["interval_value"] or 1) * 60)
    else:
        delta = {"daily": 86400, "weekly": 604800, "monthly": 2592000}.get(rec, 86400)
    nxt = max(ts(), float(row["run_at"] or ts())) + delta
    DB.x("UPDATE scheduled_posts SET run_at=?,last_run=? WHERE id=?", (nxt, ts(), row["id"]))

async def schedule_loop():
    while True:
        try:
            due = DB.q("SELECT * FROM scheduled_posts WHERE enabled=1 AND run_at<=? ORDER BY run_at LIMIT 20", (ts(),))
            for item in due:
                dest = DB.q("SELECT * FROM destinations WHERE id=?", (item["destination_id"],), True)
                proj = DB.q("SELECT * FROM projects WHERE id=?", (item["project_id"],), True)
                if not dest or not proj or dest["status"] != "active":
                    finish_schedule(item, False)
                    continue
                aid = dest["account_id"] or proj["account_id"]
                try:
                    if not aid:
                        raise RuntimeError("لا يوجد حساب")
                    await TM.send(int(aid), dest["chat_id"], item["text"] or "", item["file_path"])
                    finish_schedule(item, True)
                    notify(proj["user_id"], "scheduled_sent", f"تم تنفيذ الموعد #{item['id']}")
                except Exception as e:
                    notify(proj["user_id"], "scheduled_error", str(e)[:300])
                    finish_schedule(item, False)
        except asyncio.CancelledError:
            break
        except Exception:
            log.exception("schedule loop")
        await asyncio.sleep(5)

def ai_complete(prompt, system="أنت مساعد عربي دقيق لتحليل المحتوى التعليمي.", user_id=None):
    provider = (get_setting(user_id, "ai_provider", AI_PROVIDER) if user_id else AI_PROVIDER) or "gemini"
    if (get_setting(user_id, "ai_enabled", "1") if user_id else "1") == "0":
        return ""
    key = (get_setting(user_id, "gemini_api_key", "") if user_id else "") or GEMINI_API_KEY
    openai_key = (get_setting(user_id, "openai_api_key", "") if user_id else "") or os.getenv("OPENAI_API_KEY", "")
    model = (get_setting(user_id, "ai_model", AI_MODEL) if user_id else AI_MODEL) or AI_MODEL
    if provider == "gemini" and not key:
        return ""
    if provider in ("openai", "compatible") and not openai_key:
        return ""
    cache_key = hashlib.sha256((provider + "|" + model + "|" + system + "|" + prompt).encode()).hexdigest()
    cached = DB.q("SELECT response FROM ai_cache WHERE cache_key=? AND expires_at>?", (cache_key, ts()), True)
    if cached:
        return cached["response"]
    answer = ""
    try:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
            payload = {"system_instruction": {"parts": [{"text": system}]}, "contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2}}
            req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            answer = "".join(p.get("text", "") for p in parts).strip()
        else:
            base = (get_setting(user_id, "ai_base_url", "") if user_id else "") or os.getenv("AI_BASE_URL", "https://api.openai.com/v1/chat/completions")
            payload = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}], "temperature": 0.2}
            req = urllib.request.Request(base, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json", "Authorization": "Bearer " + openai_key}, method="POST")
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            answer = data["choices"][0]["message"]["content"].strip()
        if answer:
            DB.x("INSERT OR REPLACE INTO ai_cache(cache_key,response,expires_at,created_at) VALUES(?,?,?,?)", (cache_key, answer, ts() + 3600, now()))
            tokens = max(1, (len(prompt) + len(answer)) // 4)
            DB.x("INSERT INTO ai_usage(user_id,provider,model,tokens,cost,created_at) VALUES(?,?,?,?,?,?)", (user_id, provider, model, tokens, 0, now()))
        return answer
    except Exception as e:
        log.warning("AI error: %s", e)
        return ""

if FASTAPI_OK:
    app = FastAPI(title=APP_NAME)
    _STARTED = False

    @app.on_event("startup")
    async def startup_event():
        global _STARTED
        if _STARTED:
            return
        _STARTED = True
        DB.x("UPDATE tasks SET status='retry',updated_at=? WHERE status='processing'", (now(),))
        asyncio.create_task(worker_loop())
        asyncio.create_task(monitor_loop())
        asyncio.create_task(schedule_loop())

    def uid_from(request: Request) -> int:
        raw = request.headers.get("x-user-id") or request.query_params.get("uid") or str(OWNER_ID)
        try:
            uid = int(raw)
        except Exception:
            uid = OWNER_ID
        ensure_user(uid)
        path = request.url.path
        if path.startswith(("/api/me", "/api/activate", "/api/settings", "/api/owner")) or path == "/":
            return uid
        if is_owner(uid):
            return uid
        u = DB.q("SELECT status FROM users WHERE id=?", (uid,), True)
        if u and u["status"] == "banned":
            raise HTTPException(403, "الحساب محظور")
        if get_setting(0, "subscription_required", "0") == "1" and not active_subscription(uid):
            raise HTTPException(402, "يلزم اشتراك نشط. فعّل كود التفعيل من الإعدادات.")
        return uid

    def require_owner(uid):
        if not is_owner(uid):
            raise HTTPException(status_code=403, detail="للمالك فقط")

    def require_account(uid, aid):
        row = DB.q("SELECT * FROM telegram_accounts WHERE id=?", (aid,), True)
        if not row or (row["user_id"] != uid and not is_owner(uid)):
            raise HTTPException(status_code=404, detail="الحساب غير موجود")
        return row

    def require_project(uid, pid):
        row = DB.q("SELECT * FROM projects WHERE id=?", (pid,), True)
        if not row or (row["user_id"] != uid and not is_owner(uid)):
            raise HTTPException(status_code=404, detail="المشروع غير موجود")
        return row

    def active_project_id(uid):
        val = get_setting(uid, "active_project", "")
        if val:
            try:
                return int(val)
            except Exception:
                pass
        row = DB.q("SELECT id FROM projects WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid,), True)
        return int(row["id"]) if row else None

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return HTML.replace("__OWNER__", str(OWNER_ID))

    @app.get("/api/me")
    async def api_me(request: Request):
        uid = uid_from(request)
        u = ensure_user(uid)
        return {"uid": uid, "user": dict(u), "owner": is_owner(uid), "admin": is_admin(uid), "subscription": dict(active_subscription(uid)) if active_subscription(uid) else None}

    @app.get("/api/dashboard")
    async def api_dashboard(request: Request):
        uid = uid_from(request)
        projects = DB.q("SELECT id FROM projects WHERE user_id=?", (uid,))
        pids = [r["id"] for r in projects]
        def count(table, extra="", args=()):
            if not pids:
                return 0
            ph = ",".join("?" for _ in pids)
            q = f"SELECT COUNT(*) n FROM {table} WHERE project_id IN ({ph}) {extra}"
            return DB.q(q, tuple(pids) + args, True)["n"]
        stats = {
            "accounts": DB.q("SELECT COUNT(*) n FROM telegram_accounts WHERE user_id=?", (uid,), True)["n"],
            "projects": len(pids),
            "sources": count("sources"),
            "destinations": count("destinations"),
            "content": count("content"),
            "tasks_pending": count("tasks", "AND status IN ('pending','retry','processing')"),
            "published": count("published"),
            "failed": count("tasks", "AND status='failed'"),
            "notifications": DB.q("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read_at IS NULL", (uid,), True)["n"],
        }
        recent = [dict(r) for r in DB.q("SELECT action,details,created_at FROM activity_logs WHERE user_id=? ORDER BY id DESC LIMIT 10", (uid,))]
        return {"stats": stats, "recent": recent}

    @app.get("/api/accounts")
    async def api_accounts(request: Request):
        uid = uid_from(request)
        if is_owner(uid):
            rows = DB.q("SELECT * FROM telegram_accounts ORDER BY id DESC")
        else:
            rows = DB.q("SELECT * FROM telegram_accounts WHERE user_id=? ORDER BY id DESC", (uid,))
        return [dict(r) for r in rows]

    @app.post("/api/accounts")
async def api_add_account(request: Request):
    uid = uid_from(request)
    data = await body(request)
    phone = str(data.get("phone", "")).strip()
    if not phone:
        raise HTTPException(400, "رقم الهاتف مطلوب")
    api_id = int(data.get("api_id") or TELEGRAM_API_ID or 0)
    api_hash = data.get("api_hash") or TELEGRAM_API_HASH
    if not api_id or not api_hash:
        raise HTTPException(400, "API ID / API Hash مطلوبان")
    aid = DB.x("INSERT INTO telegram_accounts(user_id,phone,api_id,api_hash,label,status,created_at) VALUES(?,?,?,?,?,?,?)", (uid, phone, api_id, api_hash, data.get("label", ""), "pending", now()))
    return {"id": aid}

@app.post("/api/accounts/{aid}/send_code")
async def api_send_code(aid: int, request: Request):
    uid = uid_from(request)
    require_account(uid, aid)
    try:
        return await TM.send_code(aid)
    except Exception as e:
        DB.x("UPDATE telegram_accounts SET last_error=? WHERE id=?", (str(e)[:500], aid))
        raise HTTPException(400, str(e))

@app.post("/api/accounts/{aid}/verify")
async def api_verify(aid: int, request: Request):
    uid = uid_from(request)
    require_account(uid, aid)
    data = await body(request)
    try:
        return await TM.verify(aid, str(data.get("code", "")).strip(), data.get("password") or None)
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/accounts/{aid}/logout")
async def api_logout(aid: int, request: Request):
    uid = uid_from(request)
    require_account(uid, aid)
    return await TM.logout(aid)

@app.get("/api/accounts/{aid}/dialogs")
async def api_dialogs(aid: int, request: Request):
    uid = uid_from(request)
    require_account(uid, aid)
    try:
        return await TM.dialogs(aid)
    except Exception as e:
        raise HTTPException(400, str(e))

@app.get("/api/projects")
async def api_projects(request: Request):
    uid = uid_from(request)
    rows = DB.q("SELECT * FROM projects WHERE user_id=? ORDER BY id DESC", (uid,)) if not is_owner(uid) else DB.q("SELECT * FROM projects ORDER BY id DESC")
    return [dict(r) for r in rows]

@app.post("/api/projects")
async def api_add_project(request: Request):
    uid = uid_from(request)
    data = await body(request)
    name = str(data.get("name", "")).strip()
    if not name:
        raise HTTPException(400, "اسم المشروع مطلوب")
    pid = DB.x("INSERT INTO projects(user_id,name,description,account_id,created_at) VALUES(?,?,?,?,?)", (uid, name, data.get("description", ""), data.get("account_id") or None, now()))
    set_setting(uid, "active_project", pid)
    log_activity(uid, "project_created", pid)
    return {"id": pid}

@app.post("/api/projects/{pid}/select")
async def api_select_project(pid: int, request: Request):
    uid = uid_from(request)
    require_project(uid, pid)
    set_setting(uid, "active_project", pid)
    return {"ok": True}

@app.get("/api/sources")
async def api_sources(request: Request):
    uid = uid_from(request)
    pid = request.query_params.get("project_id") or active_project_id(uid)
    rows = DB.q("SELECT * FROM sources WHERE project_id=? ORDER BY id DESC", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.post("/api/sources")
async def api_add_source(request: Request):
    uid = uid_from(request)
    data = await body(request)
    pid = int(data.get("project_id") or active_project_id(uid) or 0)
    if not pid:
        raise HTTPException(400, "اختر مشروعًا")
    require_project(uid, pid)
    chat = str(data.get("chat_id", "")).strip()
    if not chat:
        raise HTTPException(400, "معرف القناة مطلوب")
    sid = DB.x("INSERT OR IGNORE INTO sources(project_id,account_id,title,chat_id,username,category,priority,created_at) VALUES(?,?,?,?,?,?,?,?)", (pid, data.get("account_id") or None, data.get("title") or chat, chat, chat.lstrip("@"), data.get("category", ""), int(data.get("priority") or 0), now()))
    return {"id": sid}

@app.get("/api/sources/{sid}/recent")
async def api_source_recent(sid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM sources WHERE id=?", (sid,), True)
    if not row:
        raise HTTPException(404, "المصدر غير موجود")
    require_project(uid, row["project_id"])
    rows = DB.q("SELECT id,text,media_type,created_at FROM content WHERE source_id=? ORDER BY id DESC LIMIT 20", (sid,))
    return [dict(r) for r in rows]

@app.post("/api/sources/{sid}/toggle")
async def api_toggle_source(sid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM sources WHERE id=?", (sid,), True)
    if not row:
        raise HTTPException(404, "المصدر غير موجود")
    require_project(uid, row["project_id"])
    new = "paused" if row["status"] == "active" else "active"
    DB.x("UPDATE sources SET status=? WHERE id=?", (new, sid))
    return {"status": new}

@app.delete("/api/sources/{sid}")
async def api_delete_source(sid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM sources WHERE id=?", (sid,), True)
    if not row:
        raise HTTPException(404, "المصدر غير موجود")
    require_project(uid, row["project_id"])
    DB.x("DELETE FROM relations WHERE source_id=?", (sid,))
    DB.x("DELETE FROM sources WHERE id=?", (sid,))
    return {"ok": True}

@app.get("/api/destinations")
async def api_destinations(request: Request):
    uid = uid_from(request)
    pid = request.query_params.get("project_id") or active_project_id(uid)
    rows = DB.q("SELECT * FROM destinations WHERE project_id=? ORDER BY id DESC", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.post("/api/destinations")
async def api_add_destination(request: Request):
    uid = uid_from(request)
    data = await body(request)
    pid = int(data.get("project_id") or active_project_id(uid) or 0)
    if not pid:
        raise HTTPException(400, "اختر مشروعًا")
    require_project(uid, pid)
    chat = str(data.get("chat_id", "")).strip()
    if not chat:
        raise HTTPException(400, "معرف الوجهة مطلوب")
    did = DB.x("INSERT OR IGNORE INTO destinations(project_id,account_id,title,chat_id,username,caption_mode,caption_prefix,caption_suffix,template_id,daily_limit,min_interval,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (pid, data.get("account_id") or None, data.get("title") or chat, chat, chat.lstrip("@"), data.get("caption_mode", "keep"), data.get("caption_prefix", ""), data.get("caption_suffix", ""), data.get("template_id") or None, int(data.get("daily_limit") or 0), int(data.get("min_interval") or 0), now()))
    return {"id": did}

@app.post("/api/destinations/{did}/toggle")
async def api_toggle_destination(did: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM destinations WHERE id=?", (did,), True)
    if not row:
        raise HTTPException(404, "الوجهة غير موجودة")
    require_project(uid, row["project_id"])
    new = "paused" if row["status"] == "active" else "active"
    DB.x("UPDATE destinations SET status=? WHERE id=?", (new, did))
    return {"status": new}

@app.delete("/api/destinations/{did}")
async def api_delete_destination(did: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM destinations WHERE id=?", (did,), True)
    if not row:
        raise HTTPException(404, "الوجهة غير موجودة")
    require_project(uid, row["project_id"])
    DB.x("DELETE FROM relations WHERE destination_id=?", (did,))
    DB.x("DELETE FROM destinations WHERE id=?", (did,))
    return {"ok": True}

@app.get("/api/relations")
async def api_relations(request: Request):
    uid = uid_from(request)
    pid = request.query_params.get("project_id") or active_project_id(uid)
    rows = DB.q("SELECT r.*, s.title AS source_title, d.title AS destination_title, d.caption_mode, d.chat_id AS destination_chat FROM relations r JOIN sources s ON s.id=r.source_id JOIN destinations d ON d.id=r.destination_id WHERE r.project_id=? ORDER BY r.id DESC", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.post("/api/relations")
async def api_add_relation(request: Request):
    uid = uid_from(request)
    data = await body(request)
    sid = int(data.get("source_id") or 0)
    did = int(data.get("destination_id") or 0)
    s = DB.q("SELECT * FROM sources WHERE id=?", (sid,), True)
    d = DB.q("SELECT * FROM destinations WHERE id=?", (did,), True)
    if not s or not d:
        raise HTTPException(400, "المصدر أو الوجهة غير موجود")
    require_project(uid, s["project_id"])
    if s["project_id"] != d["project_id"]:
        raise HTTPException(400, "المصدر والوجهة من مشروعين مختلفين")
    rid = DB.x("INSERT OR IGNORE INTO relations(project_id,source_id,destination_id,template_id,allow_words,deny_words,media_types,priority,min_interval,dedup,enabled,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (s["project_id"], sid, did, data.get("template_id") or None, data.get("allow_words", ""), data.get("deny_words", ""), data.get("media_types", "all"), int(data.get("priority") or 0), int(data.get("min_interval") or 0), int(data.get("dedup", 1)), 1, now()))
    return {"id": rid}

@app.delete("/api/relations/{rid}")
async def api_delete_relation(rid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM relations WHERE id=?", (rid,), True)
    if not row:
        raise HTTPException(404, "العلاقة غير موجودة")
    require_project(uid, row["project_id"])
    DB.x("DELETE FROM relations WHERE id=?", (rid,))
    return {"ok": True}

@app.get("/api/templates")
async def api_templates(request: Request):
    uid = uid_from(request)
    pid = request.query_params.get("project_id") or active_project_id(uid)
    rows = DB.q("SELECT * FROM templates WHERE project_id=? ORDER BY id DESC", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.post("/api/templates")
async def api_add_template(request: Request):
    uid = uid_from(request)
    data = await body(request)
    pid = int(data.get("project_id") or active_project_id(uid) or 0)
    if not pid:
        raise HTTPException(400, "اختر مشروعًا")
    require_project(uid, pid)
    tid = DB.x("INSERT INTO templates(project_id,name,body,created_at) VALUES(?,?,?,?)", (pid, data.get("name", "قالب"), data.get("body", ""), now()))
    return {"id": tid}

@app.get("/api/template_vars")
async def api_tv_list(request: Request):
    uid = uid_from(request)
    pid = request.query_params.get("project_id") or active_project_id(uid)
    return [dict(r) for r in DB.q("SELECT * FROM template_vars WHERE project_id=?", (pid,))] if pid else []

@app.post("/api/template_vars")
async def api_tv_add(request: Request):
    uid = uid_from(request)
    data = await body(request)
    pid = int(data.get("project_id") or active_project_id(uid) or 0)
    if not pid:
        raise HTTPException(400, "اختر مشروعًا")
    require_project(uid, pid)
    name = str(data.get("name", "")).strip().lstrip("#")
    if not name:
        raise HTTPException(400, "اسم المتغير مطلوب")
    DB.x("INSERT OR REPLACE INTO template_vars(project_id,name,value) VALUES(?,?,?)", (pid, name, data.get("value", "")))
    return {"ok": True}

@app.delete("/api/template_vars/{vid}")
async def api_tv_del(vid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM template_vars WHERE id=?", (vid,), True)
    if not row:
        raise HTTPException(404, "غير موجود")
    require_project(uid, row["project_id"])
    DB.x("DELETE FROM template_vars WHERE id=?", (vid,))
    return {"ok": True}

@app.get("/api/rules")
async def api_rules_list(request: Request):
    uid = uid_from(request)
    pid = active_project_id(uid)
    return [dict(r) for r in DB.q("SELECT * FROM rules WHERE project_id=? ORDER BY id DESC", (pid,))] if pid else []

@app.post("/api/rules")
async def api_rules_add(request: Request):
    uid = uid_from(request)
    data = await body(request)
    pid = int(data.get("project_id") or active_project_id(uid) or 0)
    if not pid:
        raise HTTPException(400, "اختر مشروعًا")
    require_project(uid, pid)
    action = str(data.get("action", "")).lower()
    if action not in ("include", "exclude", "review", "priority_high", "priority_low"):
        raise HTTPException(400, "إجراء غير مدعوم")
    cond = {"keywords": [w.strip() for w in str(data.get("keywords", "")).split(",") if w.strip()], "media_types": [w.strip() for w in str(data.get("media_types", "")).split(",") if w.strip()], "source_ids": [int(x) for x in data.get("source_ids", []) if str(x).isdigit()]}
    rid = DB.x("INSERT INTO rules(project_id,name,conditions,action,enabled,created_at) VALUES(?,?,?,?,1,?)", (pid, data.get("name", "قاعدة"), jd(cond), action, now()))
    return {"id": rid}

@app.delete("/api/rules/{rid}")
async def api_rules_del(rid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM rules WHERE id=?", (rid,), True)
    if not row:
        raise HTTPException(404, "غير موجود")
    require_project(uid, row["project_id"])
    DB.x("DELETE FROM rules WHERE id=?", (rid,))
    return {"ok": True}

@app.get("/api/routing_rules")
async def api_rr_list(request: Request):
    uid = uid_from(request)
    pid = active_project_id(uid)
    rows = DB.q("SELECT rr.*, d.title AS destination_title FROM routing_rules rr LEFT JOIN destinations d ON d.id=rr.destination_id WHERE rr.project_id=? ORDER BY rr.priority DESC, rr.id DESC", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.post("/api/routing_rules")
async def api_rr_add(request: Request):
    uid = uid_from(request)
    data = await body(request)
    pid = int(data.get("project_id") or active_project_id(uid) or 0)
    did = int(data.get("destination_id") or 0)
    if not pid or not did:
        raise HTTPException(400, "المشروع والوجهة مطلوبان")
    require_project(uid, pid)
    d = DB.q("SELECT id FROM destinations WHERE id=? AND project_id=?", (did, pid), True)
    if not d:
        raise HTTPException(400, "الوجهة غير موجودة")
    cond = {"keywords": [w.strip() for w in str(data.get("keywords", "")).split(",") if w.strip()], "subjects": [w.strip() for w in str(data.get("subjects", "")).split(",") if w.strip()], "media_types": [w.strip() for w in str(data.get("media_types", "")).split(",") if w.strip()]}
    rid = DB.x("INSERT INTO routing_rules(project_id,name,conditions,destination_id,priority,enabled) VALUES(?,?,?,?,?,1)", (pid, data.get("name", "توجيه"), jd(cond), did, int(data.get("priority") or 0)))
    return {"id": rid}

@app.delete("/api/routing_rules/{rid}")
async def api_rr_del(rid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT * FROM routing_rules WHERE id=?", (rid,), True)
    if not row:
        raise HTTPException(404, "غير موجود")
    require_project(uid, row["project_id"])
    DB.x("DELETE FROM routing_rules WHERE id=?", (rid,))
    return {"ok": True}

@app.get("/api/queue")
async def api_queue(request: Request):
    uid = uid_from(request)
    pid = active_project_id(uid)
    rows = DB.q("SELECT t.*, c.text, c.file_path, d.title AS destination_title, d.chat_id FROM tasks t JOIN content c ON c.id=t.content_id JOIN destinations d ON d.id=t.destination_id WHERE t.project_id=? ORDER BY t.id DESC LIMIT 100", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.post("/api/tasks/{tid}/retry")
async def api_retry_task(tid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT t.*, p.user_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", (tid,), True)
    if not row or (row["user_id"] != uid and not is_owner(uid)):
        raise HTTPException(404, "المهمة غير موجودة")
    DB.x("UPDATE tasks SET status='pending',attempts=0,scheduled_at=?,last_error=NULL,updated_at=? WHERE id=?", (ts(), now(), tid))
    return {"ok": True}

@app.post("/api/tasks/{tid}/approve")
async def api_task_approve(tid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT t.*, p.user_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", (tid,), True)
    if not row or (row["user_id"] != uid and not is_owner(uid)):
        raise HTTPException(404, "المهمة غير موجودة")
    DB.x("UPDATE tasks SET status='pending',scheduled_at=?,updated_at=? WHERE id=?", (ts(), now(), tid))
    return {"ok": True}

@app.post("/api/tasks/{tid}/reject")
async def api_task_reject(tid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT t.*, p.user_id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.id=?", (tid,), True)
    if not row or (row["user_id"] != uid and not is_owner(uid)):
        raise HTTPException(404, "المهمة غير موجودة")
    DB.x("UPDATE tasks SET status='cancelled',last_error='rejected by user',updated_at=? WHERE id=?", (now(), tid))
    return {"ok": True}

@app.get("/api/published")
async def api_published(request: Request):
    uid = uid_from(request)
    pid = active_project_id(uid)
    rows = DB.q("SELECT p.*, d.title AS destination_title, c.text FROM published p JOIN destinations d ON d.id=p.destination_id JOIN content c ON c.id=p.content_id WHERE d.project_id=? ORDER BY p.id DESC LIMIT 100", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.get("/api/content")
async def api_content(request: Request):
    uid = uid_from(request)
    pid = active_project_id(uid)
    rows = DB.q("SELECT * FROM content WHERE project_id=? ORDER BY id DESC LIMIT 100", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.get("/api/schedules")
async def api_schedules(request: Request):
    uid = uid_from(request)
    pid = active_project_id(uid)
    rows = DB.q("SELECT sp.*, d.title AS destination_title FROM scheduled_posts sp JOIN destinations d ON d.id=sp.destination_id WHERE sp.project_id=? ORDER BY sp.id DESC LIMIT 100", (pid,)) if pid else []
    return [dict(r) for r in rows]

@app.post("/api/schedules")
async def api_add_schedule(request: Request):
    uid = uid_from(request)
    data = await body(request)
    pid = int(data.get("project_id") or active_project_id(uid) or 0)
    did = int(data.get("destination_id") or 0)
    if not pid or not did:
        raise HTTPException(400, "المشروع والوجهة مطلوبان")
    require_project(uid, pid)
    dest = DB.q("SELECT * FROM destinations WHERE id=? AND project_id=?", (did, pid), True)
    if not dest:
        raise HTTPException(400, "الوجهة غير موجودة")
    minutes = int(data.get("minutes") or 1)
    run_at = ts() + max(1, minutes) * 60
    sid = DB.x("INSERT INTO scheduled_posts(project_id,destination_id,text,run_at,recurrence,interval_value,enabled,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)", (pid, did, data.get("text", ""), run_at, data.get("recurrence", "once"), int(data.get("interval_value") or 1), 1, uid, now()))
    return {"id": sid, "run_at": run_at}

@app.delete("/api/schedules/{sid}")
async def api_cancel_schedule(sid: int, request: Request):
    uid = uid_from(request)
    row = DB.q("SELECT sp.*, p.user_id FROM scheduled_posts sp JOIN projects p ON p.id=sp.project_id WHERE sp.id=?", (sid,), True)
    if not row or (row["user_id"] != uid and not is_owner(uid)):
        raise HTTPException(404, "الموعد غير موجود")
    DB.x("UPDATE scheduled_posts SET enabled=0 WHERE id=?", (sid,))
    return {"ok": True}

@app.get("/api/stats")
async def api_stats(request: Request):
    uid = uid_from(request)
    pid = active_project_id(uid)
    if not pid:
        return {}
    out = {}
    for name, table in [("المصادر", "sources"), ("الوجهات", "destinations"), ("المحتوى", "content"), ("المهام", "tasks"), ("المنشور", "published")]:
        out[name] = DB.q(f"SELECT COUNT(*) n FROM {table} WHERE project_id=?", (pid,), True)["n"]
    out["حالات المهام"] = [dict(r) for r in DB.q("SELECT status,COUNT(*) n FROM tasks WHERE project_id=? GROUP BY status", (pid,))]
    out["أكثر الوجهات"] = [dict(r) for r in DB.q("SELECT d.title,COUNT(*) n FROM published p JOIN destinations d ON d.id=p.destination_id WHERE d.project_id=? GROUP BY d.id ORDER BY n DESC LIMIT 10", (pid,))]
    return out

@app.get("/api/reports")
async def api_reports(request: Request, days: int = 7):
    uid = uid_from(request)
    pid = active_project_id(uid)
    if not pid:
        return {"days": [], "top_sources": [], "top_destinations": []}
    out = []
    for i in range(days - 1, -1, -1):
        day = (datetime.now(timezone.utc) - timedelta(days=i)).strftime("%Y-%m-%d")
        start, end = day + "T00:00:00", day + "T23:59:59"
        out.append({"day": day, "content": DB.q("SELECT COUNT(*) n FROM content WHERE project_id=? AND created_at>=? AND created_at<=?", (pid, start, end), True)["n"], "published": DB.q("SELECT COUNT(*) n FROM published p JOIN destinations d ON d.id=p.destination_id WHERE d.project_id=? AND p.published_at>=? AND p.published_at<=?", (pid, start, end), True)["n"], "failed": DB.q("SELECT COUNT(*) n FROM tasks WHERE project_id=? AND status='failed' AND updated_at>=? AND updated_at<=?", (pid, start, end), True)["n"]})
    top_src = [dict(r) for r in DB.q("SELECT s.title, COUNT(c.id) n FROM content c JOIN sources s ON s.id=c.source_id WHERE c.project_id=? GROUP BY s.id ORDER BY n DESC LIMIT 5", (pid,))]
    top_dst = [dict(r) for r in DB.q("SELECT d.title, COUNT(p.id) n FROM published p JOIN destinations d ON d.id=p.destination_id WHERE d.project_id=? GROUP BY d.id ORDER BY n DESC LIMIT 5", (pid,))]
    return {"days": out, "top_sources": top_src, "top_destinations": top_dst}

@app.get("/api/health")
async def api_health(request: Request):
    uid_from(request)
    return {"ok": True, "db": DB_PATH.exists(), "tasks_pending": DB.q("SELECT COUNT(*) n FROM tasks WHERE status IN ('pending','retry')", (), True)["n"], "tasks_review": DB.q("SELECT COUNT(*) n FROM tasks WHERE status='review'", (), True)["n"], "tasks_failed": DB.q("SELECT COUNT(*) n FROM tasks WHERE status='failed'", (), True)["n"], "accounts_active": DB.q("SELECT COUNT(*) n FROM telegram_accounts WHERE status='active'", (), True)["n"]}

@app.get("/api/backups")
async def api_backups(request: Request):
    uid_from(request)
    return [dict(r) for r in DB.q("SELECT * FROM backups ORDER BY id DESC LIMIT 30")]

@app.post("/api/backups")
async def api_backup_create(request: Request):
    uid = uid_from(request)
    target = BACKUPS / f"publisher_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}.sqlite3"
    with DB.conn() as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    bid = DB.x("INSERT INTO backups(path,size,created_by,created_at) VALUES(?,?,?,?)", (str(target), target.stat().st_size, uid, now()))
    return {"id": bid, "path": str(target)}

@app.get("/api/backups/{bid}/download")
async def api_backup_download(bid: int, request: Request):
    uid_from(request)
    row = DB.q("SELECT * FROM backups WHERE id=?", (bid,), True)
    if not row or not Path(row["path"]).exists():
        raise HTTPException(404, "النسخة غير موجودة")
    return FileResponse(row["path"], filename=Path(row["path"]).name)

@app.get("/api/ai/usage")
async def api_ai_usage(request: Request):
    uid = uid_from(request)
    rows = DB.q("SELECT substr(created_at,1,10) day, COUNT(*) calls, COALESCE(SUM(tokens),0) tokens FROM ai_usage WHERE user_id=? GROUP BY day ORDER BY day DESC LIMIT 30", (uid,))
    return [dict(r) for r in rows]

@app.get("/api/notifications")
async def api_notifications(request: Request):
    uid = uid_from(request)
    rows = DB.q("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50", (uid,))
    return [dict(r) for r in rows]

@app.post("/api/notifications/read")
async def api_read_notifications(request: Request):
    uid = uid_from(request)
    DB.x("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", (now(), uid))
    return {"ok": True}

@app.get("/api/settings")
async def api_get_settings(request: Request):
    uid = uid_from(request)
    keys = ["ai_provider", "ai_model", "gemini_api_key", "openai_api_key", "ai_base_url", "ai_enabled"]
    out = {k: get_setting(uid, k, "") for k in keys}
    out["active_project"] = active_project_id(uid)
    out["subscription"] = dict(active_subscription(uid)) if active_subscription(uid) else None
    out["owner"] = is_owner(uid)
    return out

@app.post("/api/settings")
async def api_save_settings(request: Request):
    uid = uid_from(request)
    data = await body(request)
    for k in ["ai_provider", "ai_model", "gemini_api_key", "openai_api_key", "ai_base_url", "ai_enabled"]:
        if k in data:
            set_setting(uid, k, data[k])
    return {"ok": True}

@app.post("/api/activate")
async def api_activate(request: Request):
    uid = uid_from(request)
    data = await body(request)
    try:
        redeem_code(uid, str(data.get("code", "")))
        return {"ok": True}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/ai/ask")
async def api_ai_ask(request: Request):
    uid = uid_from(request)
    data = await body(request)
    answer = await asyncio.to_thread(ai_complete, str(data.get("prompt", "")), "أنت مساعد عربي دقيق.", uid)
    return {"answer": answer}

@app.post("/api/ai/classify")
async def api_ai_classify(request: Request):
    uid = uid_from(request)
    data = await body(request)
    text = str(data.get("text", ""))
    prompt = "استخرج JSON فقط بالمفاتيح title,subject,grade,term,summary من النص التالي:\n" + text[:8000]
    answer = await asyncio.to_thread(ai_complete, prompt, "أعد JSON فقط بدون أي نص إضافي.", uid)
    meta = {}
    try:
        meta = json.loads(re.sub(r"^```(?:json)?|```$", "", answer.strip(), flags=re.I | re.M))
    except Exception:
        meta = {"title": extract_title(text), "subject": detect_subject(text), "summary": text[:300]}
    return {"metadata": meta}

@app.get("/api/owner/overview")
async def api_owner_overview(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    return {"users": DB.q("SELECT COUNT(*) n FROM users", (), True)["n"], "active_users": DB.q("SELECT COUNT(*) n FROM users WHERE status='active'", (), True)["n"], "projects": DB.q("SELECT COUNT(*) n FROM projects", (), True)["n"], "sources": DB.q("SELECT COUNT(*) n FROM sources", (), True)["n"], "destinations": DB.q("SELECT COUNT(*) n FROM destinations", (), True)["n"], "tasks": DB.q("SELECT COUNT(*) n FROM tasks", (), True)["n"], "ai_today": DB.q("SELECT COALESCE(SUM(tokens),0) n FROM ai_usage WHERE created_at>=?", ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),), True)["n"], "price": get_setting(0, "price", "50"), "maintenance": get_setting(0, "maintenance_mode", "off"), "subscription_required": get_setting(0, "subscription_required", "0")}

@app.get("/api/owner/users")
async def api_owner_users(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    return [dict(r) for r in DB.q("SELECT * FROM users ORDER BY created_at DESC LIMIT 200")]

@app.post("/api/owner/users/{target}/status")
async def api_owner_user_status(target: int, request: Request):
    uid = uid_from(request)
    require_owner(uid)
    data = await body(request)
    status = data.get("status", "active")
    if status not in ("active", "paused", "banned"):
        raise HTTPException(400, "حالة غير صالحة")
    DB.x("UPDATE users SET status=? WHERE id=?", (status, target))
    notify(target, "account_status", f"حالة حسابك: {status}")
    return {"ok": True}

@app.get("/api/owner/codes")
async def api_owner_codes(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    return [dict(r) for r in DB.q("SELECT * FROM activation_codes ORDER BY created_at DESC LIMIT 100")]

@app.post("/api/owner/codes")
async def api_owner_create_code(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    data = await body(request)
    uses = max(1, int(data.get("uses") or 1))
    days = max(1, int(data.get("days") or 30))
    package = data.get("package", "pro")
    code = "PP-" + uuid.uuid4().hex[:10].upper()
    expires = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    DB.x("INSERT INTO activation_codes(code,package,max_uses,used_count,expires_at,features,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)", (code, package, uses, 0, expires, jd(data.get("features", {})), uid, now()))
    return {"code": code, "expires_at": expires}

@app.post("/api/owner/subscriptions")
async def api_owner_subscription(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    data = await body(request)
    target = int(data.get("user_id") or 0)
    days = max(1, int(data.get("days") or 30))
    if not target:
        raise HTTPException(400, "user_id مطلوب")
    expires = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
    DB.x("INSERT INTO subscriptions(user_id,package,status,starts_at,expires_at,price,created_at) VALUES(?,?,?,?,?,?,?)", (target, data.get("package", "pro"), "active", now(), expires, int(get_setting(0, "price", "50")), now()))
    notify(target, "subscription", f"تم تمديد اشتراكك {days} يوم")
    return {"ok": True}

@app.get("/api/owner/admins")
async def api_admins_list(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    return [dict(r) for r in DB.q("SELECT a.*, u.username FROM admins a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.created_at DESC")]

@app.post("/api/owner/admins")
async def api_owner_admin(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    data = await body(request)
    target = int(data.get("user_id") or 0)
    if not target:
        raise HTTPException(400, "user_id مطلوب")
    DB.x("INSERT OR REPLACE INTO admins(user_id,permissions,granted_by,created_at) VALUES(?,?,?,?)", (target, jd(data.get("permissions", {})), uid, now()))
    DB.x("UPDATE users SET role='admin' WHERE id=?", (target,))
    return {"ok": True}

@app.delete("/api/owner/admins/{target}")
async def api_admins_del(target: int, request: Request):
    uid = uid_from(request)
    require_owner(uid)
    DB.x("DELETE FROM admins WHERE user_id=?", (target,))
    DB.x("UPDATE users SET role='user' WHERE id=? AND role='admin'", (target,))
    return {"ok": True}

@app.post("/api/owner/maintenance")
async def api_owner_maintenance(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    data = await body(request)
    set_setting(0, "maintenance_mode", "on" if data.get("on") else "off")
    return {"ok": True}

@app.post("/api/owner/broadcast")
async def api_owner_broadcast(request: Request):
    uid = uid_from(request)
    require_owner(uid)
    data = await body(request)
    message = str(data.get("message", ""))
    target = data.get("user_id")
    if target:
        notify(int(target), "broadcast", message)
    else:
        for u in DB.q("SELECT id FROM users"):
            notify(u["id"], "broadcast", message)
    return {"ok": True}

else:
    app = None
