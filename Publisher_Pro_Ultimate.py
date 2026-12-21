#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import os, sys, re, json, time, uuid, hashlib, sqlite3, asyncio, threading, logging, mimetypes, urllib.request
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

try:
    from fastapi import FastAPI, Request, HTTPException
    from fastapi.responses import HTMLResponse, FileResponse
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
AI_MODEL = os.getenv("AI_MODEL", "gemini-2.5-flash").strip()
PORT = int(os.getenv("PORT", "8000") or 8000)

logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("publisher")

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

def sha_text(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8", "ignore")).hexdigest()

def sha_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()

def extract_title(text: str, fallback: str = "") -> str:
    for line in (text or "").splitlines():
        line = re.sub(r"https?://\S+", "", line).strip(" -_#*")
        if len(line) >= 4:
            return line[:160]
    return fallback[:160]

SCHEMA = r"""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, role TEXT DEFAULT 'user', status TEXT DEFAULT 'active', created_at TEXT);
CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, phone TEXT, api_id INTEGER, api_hash TEXT, label TEXT, status TEXT DEFAULT 'pending', last_error TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS sessions(account_id INTEGER PRIMARY KEY, blob TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT, description TEXT DEFAULT '', account_id INTEGER, status TEXT DEFAULT 'active', autopilot TEXT DEFAULT 'auto', created_at TEXT);
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, account_id INTEGER, title TEXT, chat_id TEXT, category TEXT DEFAULT '', status TEXT DEFAULT 'active', last_message_id INTEGER DEFAULT 0, last_scan TEXT, created_at TEXT, UNIQUE(project_id, chat_id));
CREATE TABLE IF NOT EXISTS destinations(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, account_id INTEGER, title TEXT, chat_id TEXT, caption_mode TEXT DEFAULT 'keep', prefix TEXT DEFAULT '', suffix TEXT DEFAULT '', template_id INTEGER, daily_limit INTEGER DEFAULT 0, min_interval INTEGER DEFAULT 0, last_sent REAL DEFAULT 0, status TEXT DEFAULT 'active', created_at TEXT, UNIQUE(project_id, chat_id));
CREATE TABLE IF NOT EXISTS relations(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, source_id INTEGER, destination_id INTEGER, template_id INTEGER, allow_words TEXT DEFAULT '', deny_words TEXT DEFAULT '', media_types TEXT DEFAULT 'all', min_interval INTEGER DEFAULT 0, dedup INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1, created_at TEXT, UNIQUE(source_id, destination_id));
CREATE TABLE IF NOT EXISTS templates(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, name TEXT, body TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS content(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, source_id INTEGER, msg_id TEXT, text TEXT DEFAULT '', file_path TEXT, media_type TEXT DEFAULT 'text', sha TEXT, meta TEXT DEFAULT '{}', created_at TEXT, UNIQUE(source_id, msg_id));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, content_id INTEGER, relation_id INTEGER, destination_id INTEGER, status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, scheduled_at REAL DEFAULT 0, last_error TEXT, key TEXT UNIQUE, updated_at TEXT);
CREATE TABLE IF NOT EXISTS published(id INTEGER PRIMARY KEY AUTOINCREMENT, content_id INTEGER, destination_id INTEGER, msg_id TEXT, published_at TEXT, UNIQUE(content_id, destination_id));
CREATE TABLE IF NOT EXISTS duplicates(id INTEGER PRIMARY KEY AUTOINCREMENT, destination_id INTEGER, fp TEXT, created_at TEXT, UNIQUE(destination_id, fp));
CREATE TABLE IF NOT EXISTS scheduled(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, destination_id INTEGER, text TEXT DEFAULT '', run_at REAL, recurrence TEXT DEFAULT 'once', enabled INTEGER DEFAULT 1, created_at TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS codes(code TEXT PRIMARY KEY, package TEXT, max_uses INTEGER, used INTEGER DEFAULT 0, expires_at TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS subs(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, package TEXT, status TEXT, starts_at TEXT, expires_at TEXT);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, message TEXT, read INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, action TEXT, details TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS ai_usage(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, tokens INTEGER, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_tasks ON tasks(status, scheduled_at);
"""

class Store:
    def __init__(self):
        self.lock = threading.RLock()
        with self.conn() as c:
            c.executescript(SCHEMA)
    def conn(self):
        c = sqlite3.connect(str(DB_PATH), timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
        return c
    def q(self, sql, args=(), one=False):
        with self.lock, self.conn() as c:
            rows = c.execute(sql, args).fetchall()
            return (rows[0] if rows else None) if one else rows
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

def setting(k, default=None):
    r = DB.q("SELECT v FROM settings WHERE k=?", (k,), True)
    return r["v"] if r else default

def set_setting(k, v):
    DB.x("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, str(v)))

def log_act(uid, action, details=""):
    DB.x("INSERT INTO logs(user_id,action,details,created_at) VALUES(?,?,?,?)", (uid, action, str(details)[:2000], now()))

def notify(uid, kind, message):
    DB.x("INSERT INTO notifications(user_id,kind,message,created_at) VALUES(?,?,?,?)", (uid, kind, message, now()))

def ensure_user(uid, username="", first_name=""):
    row = DB.q("SELECT * FROM users WHERE id=?", (uid,), True)
    if not row:
        role = "owner" if uid == OWNER_ID else "user"
        DB.x("INSERT INTO users(id,username,first_name,role,status,created_at) VALUES(?,?,?,?,?,?)", (uid, username, first_name, role, "active", now()))
    return DB.q("SELECT * FROM users WHERE id=?", (uid,), True)

def is_owner(uid):
    return uid == OWNER_ID or bool((DB.q("SELECT role FROM users WHERE id=?", (uid,), True) or {}).get("role") == "owner")

_F = None
def fernet():
    global _F
    if _F:
        return _F
    key = SESSION_ENCRYPTION_KEY
    if not key:
        kf = BASE / "session.key"
        if kf.exists():
            key = kf.read_text().strip()
        else:
            key = Fernet.generate_key().decode()
            kf.write_text(key)
    _F = Fernet(key.encode() if isinstance(key, str) else key)
    return _F

def enc(s):
    return fernet().encrypt((s or "").encode()).decode()

def dec(s):
    return fernet().decrypt((s or "").encode()).decode()

class TM:
    def __init__(self):
        self.clients = {}
        self.pending = {}
    def ref(self, chat):
        chat = str(chat or "").strip()
        return int(chat) if re.fullmatch(r"-?\d+", chat) else chat.lstrip("@")
    async def client(self, acc, allow_unauth=False):
        aid = int(acc["id"])
        c = self.clients.get(aid)
        if c and c.is_connected():
            return c
        row = DB.q("SELECT blob FROM sessions WHERE account_id=?", (aid,), True)
        sess = StringSession(dec(row["blob"])) if row else StringSession()
        api_id = int(acc["api_id"] or TELEGRAM_API_ID)
        api_hash = acc["api_hash"] or TELEGRAM_API_HASH
        if not api_id or not api_hash:
            raise RuntimeError("API ID/HASH missing")
        c = TelegramClient(sess, api_id, api_hash)
        await c.connect()
        if not allow_unauth and not await c.is_user_authorized():
            raise RuntimeError("not logged in")
        self.clients[aid] = c
        return c
    async def send_code(self, aid):
        acc = DB.q("SELECT * FROM accounts WHERE id=?", (aid,), True)
        c = await self.client(acc, True)
        sent = await c.send_code_request(acc["phone"])
        self.pending[aid] = sent.phone_code_hash
        DB.x("UPDATE accounts SET status='code_sent' WHERE id=?", (aid,))
        return {"ok": True}
    async def verify(self, aid, code, password=None):
        acc = DB.q("SELECT * FROM accounts WHERE id=?", (aid,), True)
        c = await self.client(acc, True)
        ph = self.pending.get(aid)
        if not ph:
            raise ValueError("send code first")
        try:
            await c.sign_in(phone=acc["phone"], code=code, phone_code_hash=ph)
        except SessionPasswordNeededError:
            if not password:
                raise ValueError("2FA password required")
            await c.sign_in(password=password)
        me = await c.get_me()
        DB.x("INSERT OR REPLACE INTO sessions(account_id,blob,updated_at) VALUES(?,?,?)", (aid, enc(c.session.save()), now()))
        label = " ".join(x for x in [getattr(me, "first_name", ""), getattr(me, "last_name", "")] if x).strip()
        DB.x("UPDATE accounts SET status='active',label=? WHERE id=?", (label or acc["label"], aid))
        self.pending.pop(aid, None)
        return {"ok": True, "name": label}
    async def logout(self, aid):
        c = self.clients.pop(aid, None)
        if c:
            try:
                await c.log_out()
            except Exception:
                pass
        DB.x("DELETE FROM sessions WHERE account_id=?", (aid,))
        DB.x("UPDATE accounts SET status='disconnected' WHERE id=?", (aid,))
        return {"ok": True}
    async def dialogs(self, aid):
        acc = DB.q("SELECT * FROM accounts WHERE id=?", (aid,), True)
        c = await self.client(acc)
        out = []
        async for d in c.iter_dialogs(limit=200):
            if d.is_channel or d.is_group:
                out.append({"id": d.id, "title": d.name, "username": getattr(d.entity, "username", None), "type": "channel" if d.is_channel else "group"})
        return out
    async def send(self, aid, chat, text, path=None):
        acc = DB.q("SELECT * FROM accounts WHERE id=?", (aid,), True)
        c = await self.client(acc)
        ent = await c.get_entity(self.ref(chat))
        if path and Path(path).exists():
            msg = await c.send_file(ent, path, caption=(text or "")[:1024])
        else:
            msg = await c.send_message(ent, (text or "")[:4096])
        return getattr(msg, "id", 0)

TMGR = TM()

def template_vars(content, source=None):
    meta = pj(content["meta"], {})
    title = meta.get("title") or extract_title(content["text"] or "", meta.get("file_name", ""))
    dt = datetime.now()
    v = {
        "#العنوان": title,
        "#المادة": meta.get("subject", ""),
        "#الصف": meta.get("grade", ""),
        "#الترم": meta.get("term", ""),
        "#نوع_الملف": meta.get("file_type", ""),
        "#اسم_الملف": meta.get("file_name", ""),
        "#المصدر": source["title"] if source else "",
        "#التاريخ": dt.strftime("%Y-%m-%d"),
        "#اليوم": dt.strftime("%A"),
        "#رقم_المنشور": str(content["msg_id"] or ""),
        "#ملخص": meta.get("summary", ""),
    }
    return v

def render(body, content, source=None):
    out = body or ""
    for k, val in template_vars(content, source).items():
        out = out.replace(k, str(val or ""))
    return out

def build_caption(dest, content, rel, source):
    mode = (dest["caption_mode"] or "keep").lower()
    tpl_id = (rel["template_id"] if rel and rel["template_id"] else dest["template_id"])
    body = ""
    if tpl_id:
        t = DB.q("SELECT body FROM templates WHERE id=?", (tpl_id,), True)
        body = t["body"] if t else ""
    orig = content["text"] or ""
    if mode == "media":
        return ""
    if mode == "replace":
        cap = render(body, content, source) if body else orig
    elif mode == "edit":
        cap = re.sub(r"[ \t]+", " ", orig).strip()
    else:
        cap = orig
    if dest["prefix"]:
        cap = dest["prefix"] + "\n" + cap
    if dest["suffix"]:
        cap = cap + "\n" + dest["suffix"]
    return cap.strip()

def analyze_text(text, file_path=None):
    meta = {}
    if file_path and Path(file_path).exists():
        p = Path(file_path)
        meta["file_name"] = p.name
        meta["file_type"] = p.suffix.lstrip(".")
        txt = ""
        try:
            if p.suffix.lower() == ".pdf" and PDF_OK:
                doc = fitz.open(file_path)
                meta["pages"] = len(doc)
                txt = "\n".join(pg.get_text() for pg in doc[:20])
            elif p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and OCR_OK and PIL_OK:
                txt = pytesseract.image_to_string(Image.open(file_path), lang="ara+eng")
            elif p.suffix.lower() in (".txt", ".md", ".csv"):
                txt = p.read_text(errors="ignore")
        except Exception as e:
            meta["error"] = str(e)[:200]
        if txt and not text:
            text = txt
        meta["summary"] = re.sub(r"\s+", " ", txt)[:400]
    meta["title"] = extract_title(text or "", meta.get("file_name", ""))
    return text or "", meta

def filter_ok(rel, text, media_type):
    low = (text or "").lower()
    allow = [w.strip().lower() for w in (rel["allow_words"] or "").split(",") if w.strip()]
    deny = [w.strip().lower() for w in (rel["deny_words"] or "").split(",") if w.strip()]
    if allow and not any(w in low for w in allow):
        return False
    if any(w in low for w in deny):
        return False
    mt = (rel["media_types"] or "all").strip().lower()
    if mt != "all" and media_type not in [x.strip() for x in mt.split(",") if x.strip()]:
        return False
    return True

def ingest(source, msg_id, text, file_path=None, media_type="text"):
    old = DB.q("SELECT id FROM content WHERE source_id=? AND msg_id=?", (source["id"], str(msg_id)), True)
    if old:
        return old["id"]
    text, meta = analyze_text(text, file_path)
    digest = sha_file(file_path) if file_path and Path(file_path).exists() else sha_text(text)
    cid = DB.x("INSERT INTO content(project_id,source_id,msg_id,text,file_path,media_type,sha,meta,created_at) VALUES(?,?,?,?,?,?,?,?,?)", (source["project_id"], source["id"], str(msg_id), text, file_path, media_type, digest, jd(meta), now()))
    content = DB.q("SELECT * FROM content WHERE id=?", (cid,), True)
    fps = ["sha:" + digest]
    if text and len(text) >= 20:
        fps.append("txt:" + sha_text(re.sub(r"\s+", " ", text.lower())))
    if file_path and PIL_OK:
        try:
            if Path(file_path).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                fps.append("ph:" + str(imagehash.phash(Image.open(file_path))))
        except Exception:
            pass
    rels = DB.q("SELECT * FROM relations WHERE source_id=? AND enabled=1", (source["id"],))
    for rel in rels:
        if not filter_ok(rel, text, media_type):
            continue
        dup = False
        if int(rel["dedup"] or 1):
            for f in fps:
                if DB.q("SELECT 1 FROM duplicates WHERE destination_id=? AND fp=?", (rel["destination_id"], f), True):
                    dup = True
                    break
        if dup:
            continue
        if DB.q("SELECT 1 FROM published WHERE content_id=? AND destination_id=?", (cid, rel["destination_id"]), True):
            continue
        DB.x("INSERT OR IGNORE INTO tasks(project_id,content_id,relation_id,destination_id,status,scheduled_at,key,updated_at) VALUES(?,?,?,?,?,?,?,?)", (source["project_id"], cid, rel["id"], rel["destination_id"], "pending", ts(), f"{cid}:{rel['destination_id']}", now()))
    log_act(source["project_id"], "ingested", cid)
    return cid

async def process_task(tid):
    t = DB.q("SELECT * FROM tasks WHERE id=?", (tid,), True)
    if not t or t["status"] not in ("pending", "retry"):
        return
    if DB.rc("UPDATE tasks SET status='processing',attempts=attempts+1,updated_at=? WHERE id=? AND status IN ('pending','retry')", (now(), tid)) != 1:
        return
    content = DB.q("SELECT * FROM content WHERE id=?", (t["content_id"],), True)
    dest = DB.q("SELECT * FROM destinations WHERE id=?", (t["destination_id"],), True)
    rel = DB.q("SELECT * FROM relations WHERE id=?", (t["relation_id"],), True) if t["relation_id"] else None
    source = DB.q("SELECT * FROM sources WHERE id=?", (content["source_id"],), True) if content and content["source_id"] else None
    proj = DB.q("SELECT * FROM projects WHERE id=?", (t["project_id"],), True)
    if not content or not dest or not proj or dest["status"] != "active":
        DB.x("UPDATE tasks SET status='failed',last_error=?,updated_at=? WHERE id=?", ("missing data or dest paused", now(), tid))
        return
    if proj["autopilot"] == "manual":
        DB.x("UPDATE tasks SET status='review',updated_at=? WHERE id=?", (now(), tid))
        return
    aid = dest["account_id"] or proj["account_id"]
    if not aid:
        DB.x("UPDATE tasks SET status='retry',scheduled_at=?,last_error=?,updated_at=? WHERE id=?", (ts() + 60, "no account", now(), tid))
        return
    try:
        cap = build_caption(dest, content, rel, source)
        mid = await TMGR.send(int(aid), dest["chat_id"], cap, content["file_path"])
        DB.x("INSERT OR IGNORE INTO published(content_id,destination_id,msg_id,published_at) VALUES(?,?,?,?)", (content["id"], dest["id"], str(mid), now()))
        for f in ["sha:" + (content["sha"] or ""), "txt:" + sha_text(re.sub(r"\s+", " ", (content["text"] or "").lower()))]:
            DB.x("INSERT OR IGNORE INTO duplicates(destination_id,fp,created_at) VALUES(?,?,?)", (dest["id"], f, now()))
        DB.x("UPDATE tasks SET status='sent',last_error=NULL,updated_at=? WHERE id=?", (now(), tid))
        DB.x("UPDATE destinations SET last_sent=? WHERE id=?", (ts(), dest["id"]))
        notify(proj["user_id"], "published", "تم النشر في " + dest["title"])
    except FloodWaitError as e:
        wait = int(getattr(e, "seconds", 30)) + 1
        DB.x("UPDATE tasks SET status='retry',scheduled_at=?,last_error=?,updated_at=? WHERE id=?", (ts() + wait, f"FloodWait {wait}s", now(), tid))
    except Exception as e:
        attempts = int(t["attempts"] or 0) + 1
        status = "failed" if attempts >= 5 else "retry"
        DB.x("UPDATE tasks SET status=?,scheduled_at=?,last_error=?,updated_at=? WHERE id=?", (status, ts() + min(300, 2 ** attempts), str(e)[:500], now(), tid))

async def worker_loop():
    while True:
        try:
            row = DB.q("SELECT id FROM tasks WHERE status IN ('pending','retry') AND scheduled_at<=? ORDER BY id LIMIT 1", (ts(),), True)
            if row:
                await process_task(int(row["id"]))
            else:
                await asyncio.sleep(2)
        except Exception as e:
            log.warning("worker: %s", e)
            await asyncio.sleep(3)

async def monitor_loop():
    while True:
        try:
            rows = DB.q("SELECT s.*, p.account_id AS pacc FROM sources s JOIN projects p ON p.id=s.project_id WHERE s.status='active' AND p.status='active'")
            for s in rows:
                aid = s["account_id"] or s["pacc"]
                if not aid:
                    continue
                acc = DB.q("SELECT * FROM accounts WHERE id=?", (aid,), True)
                if not acc or acc["status"] != "active":
                    continue
                try:
                    c = await TMGR.client(acc)
                    ent = await c.get_entity(TMGR.ref(s["chat_id"]))
                    last = int(s["last_message_id"] or 0)
                    async for m in c.iter_messages(ent, min_id=last, limit=20, reverse=True):
                        path = None
                        mt = "text"
                        if m.media:
                            ext = ".jpg" if getattr(m, "photo", None) else ".mp4" if getattr(m, "video", None) else ".bin"
                            path = str(FILES / f"{s['id']}_{m.id}{ext}")
                            try:
                                await c.download_media(m, file=path)
                            except Exception:
                                path = None
                            if path:
                                mt = "photo" if ext == ".jpg" else "video"
                        ingest(s, m.id, m.message or "", path, mt)
                        DB.x("UPDATE sources SET last_message_id=?,last_scan=? WHERE id=?", (m.id, now(), s["id"]))
                except Exception as e:
                    log.warning("source %s: %s", s["id"], e)
        except Exception as e:
            log.warning("monitor: %s", e)
        await asyncio.sleep(25)

async def schedule_loop():
    while True:
        try:
            for item in DB.q("SELECT * FROM scheduled WHERE enabled=1 AND run_at<=?", (ts(),)):
                dest = DB.q("SELECT * FROM destinations WHERE id=?", (item["destination_id"],), True)
                proj = DB.q("SELECT * FROM projects WHERE id=?", (item["project_id"],), True)
                if not dest or not proj:
                    DB.x("UPDATE scheduled SET enabled=0 WHERE id=?", (item["id"],))
                    continue
                aid = dest["account_id"] or proj["account_id"]
                try:
                    await TMGR.send(int(aid), dest["chat_id"], item["text"])
                    if item["recurrence"] == "once":
                        DB.x("UPDATE scheduled SET enabled=0 WHERE id=?", (item["id"],))
                    else:
                        delta = {"daily": 86400, "weekly": 604800}.get(item["recurrence"], 86400)
                        DB.x("UPDATE scheduled SET run_at=? WHERE id=?", (ts() + delta, item["id"]))
                except Exception as e:
                    DB.x("UPDATE scheduled SET enabled=0 WHERE id=?", (item["id"],))
                    notify(proj["user_id"], "schedule_error", str(e)[:200])
        except Exception as e:
            log.warning("schedule: %s", e)
        await asyncio.sleep(5)

def ai_complete(prompt):
    if not GEMINI_API_KEY:
        return ""
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{AI_MODEL}:generateContent?key={GEMINI_API_KEY}"
        payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode())
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        out = "".join(p.get("text", "") for p in parts).strip()
        if out:
            DB.x("INSERT INTO ai_usage(user_id,tokens,created_at) VALUES(?,?,?)", (OWNER_ID, max(1, (len(prompt) + len(out)) // 4), now()))
        return out
    except Exception as e:
        log.warning("ai: %s", e)
        return ""

if FASTAPI_OK:
    app = FastAPI()
    STARTED = False

    @app.on_event("startup")
    async def on_start():
        global STARTED
        if STARTED:
            return
        STARTED = True
        DB.x("UPDATE tasks SET status='retry',updated_at=? WHERE status='processing'", (now(),))
        asyncio.create_task(worker_loop())
        asyncio.create_task(monitor_loop())
        asyncio.create_task(schedule_loop())

    def uid_of(req: Request) -> int:
        raw = req.headers.get("x-user-id") or req.query_params.get("uid") or str(OWNER_ID)
        try:
            uid = int(raw)
        except Exception:
            uid = OWNER_ID
        ensure_user(uid)
        return uid

    def need_owner(uid):
        if not is_owner(uid):
            raise HTTPException(403, "owner only")

    def need_project(uid, pid):
        row = DB.q("SELECT * FROM projects WHERE id=?", (pid,), True)
        if not row or (row["user_id"] != uid and not is_owner(uid)):
            raise HTTPException(404, "project not found")
        return row

    def active_pid(uid):
        r = DB.q("SELECT id FROM projects WHERE user_id=? ORDER BY id DESC LIMIT 1", (uid,), True)
        return r["id"] if r else None

    async def req_json(req: Request) -> dict:
        try:
            d = await req.json()
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return HTML.replace("__OWNER__", str(OWNER_ID))

    @app.get("/api/me")
    async def me(req: Request):
        uid = uid_of(req)
        return {"uid": uid, "owner": is_owner(uid)}

    @app.get("/api/dashboard")
    async def dashboard(req: Request):
        uid = uid_of(req)
        pids = [r["id"] for r in DB.q("SELECT id FROM projects WHERE user_id=?", (uid,))]
        cnt = lambda t: DB.q(f"SELECT COUNT(*) n FROM {t} WHERE project_id IN ({','.join('?' * len(pids))})", tuple(pids), True)["n"] if pids else 0
        return {
            "accounts": DB.q("SELECT COUNT(*) n FROM accounts WHERE user_id=?", (uid,), True)["n"],
            "projects": len(pids),
            "sources": cnt("sources"),
            "destinations": cnt("destinations"),
            "content": cnt("content"),
            "tasks": cnt("tasks"),
        }

    @app.get("/api/accounts")
    async def accounts(req: Request):
        uid = uid_of(req)
        rows = DB.q("SELECT * FROM accounts") if is_owner(uid) else DB.q("SELECT * FROM accounts WHERE user_id=?", (uid,))
        return [dict(r) for r in rows]

    @app.post("/api/accounts")
    async def add_account(req: Request):
        uid = uid_of(req)
        d = await req_json(req)
        phone = str(d.get("phone", "")).strip()
        if not phone:
            raise HTTPException(400, "phone required")
        aid = DB.x("INSERT INTO accounts(user_id,phone,api_id,api_hash,label,status,created_at) VALUES(?,?,?,?,?,?,?)", (uid, phone, int(d.get("api_id") or TELEGRAM_API_ID or 0), d.get("api_hash") or TELEGRAM_API_HASH, d.get("label", ""), "pending", now()))
        return {"id": aid}

    @app.post("/api/accounts/{aid}/send_code")
    async def acc_send(aid: int, req: Request):
        uid_of(req)
        try:
            return await TMGR.send_code(aid)
        except Exception as e:
            raise HTTPException(400, str(e))

    @app.post("/api/accounts/{aid}/verify")
    async def acc_verify(aid: int, req: Request):
        uid_of(req)
        d = await req_json(req)
        try:
            return await TMGR.verify(aid, str(d.get("code", "")).strip(), d.get("password") or None)
        except Exception as e:
            raise HTTPException(400, str(e))

    @app.post("/api/accounts/{aid}/logout")
    async def acc_logout(aid: int, req: Request):
        uid_of(req)
        return await TMGR.logout(aid)

    @app.get("/api/accounts/{aid}/dialogs")
    async def acc_dialogs(aid: int, req: Request):
        uid_of(req)
        try:
            return await TMGR.dialogs(aid)
        except Exception as e:
            raise HTTPException(400, str(e))

    @app.get("/api/projects")
    async def projects(req: Request):
        uid = uid_of(req)
        rows = DB.q("SELECT * FROM projects") if is_owner(uid) else DB.q("SELECT * FROM projects WHERE user_id=?", (uid,))
        return [dict(r) for r in rows]

    @app.post("/api/projects")
    async def add_project(req: Request):
        uid = uid_of(req)
        d = await req_json(req)
        name = str(d.get("name", "")).strip()
        if not name:
            raise HTTPException(400, "name required")
        pid = DB.x("INSERT INTO projects(user_id,name,description,account_id,created_at) VALUES(?,?,?,?,?)", (uid, name, d.get("description", ""), d.get("account_id") or None, now()))
        return {"id": pid}

    @app.get("/api/sources")
    async def sources(req: Request):
        uid = uid_of(req)
        pid = req.query_params.get("project_id") or active_pid(uid)
        return [dict(r) for r in DB.q("SELECT * FROM sources WHERE project_id=?", (pid,))] if pid else []

    @app.post("/api/sources")
    async def add_source(req: Request):
        uid = uid_of(req)
        d = await req_json(req)
        pid = int(d.get("project_id") or active_pid(uid) or 0)
        chat = str(d.get("chat_id", "")).strip()
        if not pid or not chat:
            raise HTTPException(400, "project_id/chat_id required")
        need_project(uid, pid)
        sid = DB.x("INSERT OR IGNORE INTO sources(project_id,account_id,title,chat_id,category,created_at) VALUES(?,?,?,?,?,?)", (pid, d.get("account_id") or None, d.get("title") or chat, chat, d.get("category", ""), now()))
        return {"id": sid}

    @app.post("/api/sources/{sid}/toggle")
    async def toggle_source(sid: int, req: Request):
        uid_of(req)
        row = DB.q("SELECT * FROM sources WHERE id=?", (sid,), True)
        if not row:
            raise HTTPException(404, "not found")
        new = "paused" if row["status"] == "active" else "active"
        DB.x("UPDATE sources SET status=? WHERE id=?", (new, sid))
        return {"status": new}

    @app.delete("/api/sources/{sid}")
    async def del_source(sid: int, req: Request):
        uid_of(req)
        DB.x("DELETE FROM relations WHERE source_id=?", (sid,))
        DB.x("DELETE FROM sources WHERE id=?", (sid,))
        return {"ok": True}

    @app.get("/api/destinations")
    async def dests(req: Request):
        uid = uid_of(req)
        pid = req.query_params.get("project_id") or active_pid(uid)
        return [dict(r) for r in DB.q("SELECT * FROM destinations WHERE project_id=?", (pid,))] if pid else []

    @app.post("/api/destinations")
    async def add_dest(req: Request):
        uid = uid_of(req)
        d = await req_json(req)
        pid = int(d.get("project_id") or active_pid(uid) or 0)
        chat = str(d.get("chat_id", "")).strip()
        if not pid or not chat:
            raise HTTPException(400, "project_id/chat_id required")
        need_project(uid, pid)
        did = DB.x("INSERT OR IGNORE INTO destinations(project_id,account_id,title,chat_id,caption_mode,prefix,suffix,template_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)", (pid, d.get("account_id") or None, d.get("title") or chat, chat, d.get("caption_mode", "keep"), d.get("prefix", ""), d.get("suffix", ""), d.get("template_id") or None, now()))
        return {"id": did}

    @app.post("/api/destinations/{did}/toggle")
    async def toggle_dest(did: int, req: Request):
        uid_of(req)
        row = DB.q("SELECT * FROM destinations WHERE id=?", (did,), True)
        if not row:
            raise HTTPException(404, "not found")
        new = "paused" if row["status"] == "active" else "active"
        DB.x("UPDATE destinations SET status=? WHERE id=?", (new, did))
        return {"status": new}

    @app.delete("/api/destinations/{did}")
    async def del_dest(did: int, req: Request):
        uid_of(req)
        DB.x("DELETE FROM relations WHERE destination_id=?", (did,))
        DB.x("DELETE FROM destinations WHERE id=?", (did,))
        return {"ok": True}

    @app.get("/api/relations")
    async def relations(req: Request):
        uid = uid_of(req)
        pid = req.query_params.get("project_id") or active_pid(uid)
        rows = DB.q("SELECT r.*, s.title st, d.title dt FROM relations r JOIN sources s ON s.id=r.source_id JOIN destinations d ON d.id=r.destination_id WHERE r.project_id=?", (pid,)) if pid else []
        return [dict(r) for r in rows]

    @app.post("/api/relations")
    async def add_relation(req: Request):
        uid = uid_of(req)
        d = await req_json(req)
        sid = int(d.get("source_id") or 0)
        did = int(d.get("destination_id") or 0)
        s = DB.q("SELECT * FROM sources WHERE id=?", (sid,), True)
        dst = DB.q("SELECT * FROM destinations WHERE id=?", (did,), True)
        if not s or not dst:
            raise HTTPException(400, "source/dest required")
        need_project(uid, s["project_id"])
        rid = DB.x("INSERT OR IGNORE INTO relations(project_id,source_id,destination_id,template_id,allow_words,deny_words,media_types,dedup,enabled,created_at) VALUES(?,?,?,?,?,?,?,?,1,?)", (s["project_id"], sid, did, d.get("template_id") or None, d.get("allow_words", ""), d.get("deny_words", ""), d.get("media_types", "all"), int(d.get("dedup", 1)), now()))
        return {"id": rid}

    @app.delete("/api/relations/{rid}")
    async def del_relation(rid: int, req: Request):
        uid_of(req)
        DB.x("DELETE FROM relations WHERE id=?", (rid,))
        return {"ok": True}

    @app.get("/api/templates")
    async def templates(req: Request):
        uid = uid_of(req)
        pid = req.query_params.get("project_id") or active_pid(uid)
        return [dict(r) for r in DB.q("SELECT * FROM templates WHERE project_id=?", (pid,))] if pid else []

    @app.post("/api/templates")
    async def add_template(req: Request):
        uid = uid_of(req)
        d = await req_json(req)
        pid = int(d.get("project_id") or active_pid(uid) or 0)
        if not pid:
            raise HTTPException(400, "project required")
        need_project(uid, pid)
        tid = DB.x("INSERT INTO templates(project_id,name,body,created_at) VALUES(?,?,?,?)", (pid, d.get("name", "قالب"), d.get("body", ""), now()))
        return {"id": tid}

    @app.get("/api/queue")
    async def queue(req: Request):
        uid = uid_of(req)
        pid = active_pid(uid)
        rows = DB.q("SELECT t.*, c.text, d.title dt FROM tasks t JOIN content c ON c.id=t.content_id JOIN destinations d ON d.id=t.destination_id WHERE t.project_id=? ORDER BY t.id DESC LIMIT 100", (pid,)) if pid else []
        return [dict(r) for r in rows]

    @app.post("/api/tasks/{tid}/retry")
    async def retry_task(tid: int, req: Request):
        uid_of(req)
        DB.x("UPDATE tasks SET status='pending',attempts=0,scheduled_at=?,last_error=NULL,updated_at=? WHERE id=?", (ts(), now(), tid))
        return {"ok": True}

    @app.get("/api/schedules")
    async def schedules(req: Request):
        uid = uid_of(req)
        pid = active_pid(uid)
        rows = DB.q("SELECT sp.*, d.title dt FROM scheduled sp JOIN destinations d ON d.id=sp.destination_id WHERE sp.project_id=?", (pid,)) if pid else []
        return [dict(r) for r in rows]

    @app.post("/api/schedules")
    async def add_schedule(req: Request):
        uid = uid_of(req)
        d = await req_json(req)
        pid = int(d.get("project_id") or active_pid(uid) or 0)
        did = int(d.get("destination_id") or 0)
        if not pid or not did:
            raise HTTPException(400, "project/dest required")
        minutes = int(d.get("minutes") or 5)
        sid = DB.x("INSERT INTO scheduled(project_id,destination_id,text,run_at,recurrence,enabled,created_at) VALUES(?,?,?,?,?,1,?)", (pid, did, d.get("text", ""), ts() + minutes * 60, d.get("recurrence", "once"), now()))
        return {"id": sid}

    @app.delete("/api/schedules/{sid}")
    async def del_schedule(sid: int, req: Request):
        uid_of(req)
        DB.x("UPDATE scheduled SET enabled=0 WHERE id=?", (sid,))
        return {"ok": True}

    @app.post("/api/ai/ask")
    async def ai_ask(req: Request):
        d = await req_json(req)
        ans = await asyncio.to_thread(ai_complete, str(d.get("prompt", "")))
        return {"answer": ans}

    @app.get("/api/settings")
    async def get_settings(req: Request):
        uid = uid_of(req)
        return {"owner": is_owner(uid), "gemini_configured": bool(GEMINI_API_KEY), "model": AI_MODEL}

    @app.get("/api/owner/overview")
    async def owner_overview(req: Request):
        uid = uid_of(req)
        need_owner(uid)
        return {
            "users": DB.q("SELECT COUNT(*) n FROM users", (), True)["n"],
            "projects": DB.q("SELECT COUNT(*) n FROM projects", (), True)["n"],
            "sources": DB.q("SELECT COUNT(*) n FROM sources", (), True)["n"],
            "destinations": DB.q("SELECT COUNT(*) n FROM destinations", (), True)["n"],
            "tasks": DB.q("SELECT COUNT(*) n FROM tasks", (), True)["n"],
        }

    @app.get("/api/owner/codes")
    async def owner_codes(req: Request):
        uid = uid_of(req)
        need_owner(uid)
        return [dict(r) for r in DB.q("SELECT * FROM codes ORDER BY created_at DESC LIMIT 100")]

    @app.post("/api/owner/codes")
    async def owner_create_code(req: Request):
        uid = uid_of(req)
        need_owner(uid)
        d = await req_json(req)
        uses = max(1, int(d.get("uses") or 1))
        days = max(1, int(d.get("days") or 30))
        code = "PP-" + uuid.uuid4().hex[:8].upper()
        DB.x("INSERT INTO codes(code,package,max_uses,used,expires_at,created_at) VALUES(?,?,?,?,?,?)", (code, d.get("package", "pro"), uses, 0, (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(), now()))
        return {"code": code}

else:
    app = None

HTML = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Publisher Pro</title><style>
body{margin:0;background:#0f1115;color:#e8e8e8;font-family:Tahoma,sans-serif}#app{display:flex;min-height:100vh}
aside{width:220px;background:#12151b;padding:12px;border-left:1px solid #2a2f3a}aside h1{font-size:15px;color:#4f8cff}
.nav{display:block;width:100%;text-align:right;background:transparent;border:0;color:#9aa0a6;padding:8px;border-radius:8px;cursor:pointer;margin:2px 0}
.nav:hover{background:#1f2430;color:#fff}main{flex:1;padding:14px}.card{background:#181b22;border:1px solid #2a2f3a;border-radius:10px;padding:12px;margin-bottom:10px}
input,select,textarea{width:100%;box-sizing:border-box;background:#0d1015;color:#e8e8e8;border:1px solid #2a2f3a;border-radius:6px;padding:8px;margin:4px 0}
button{background:#4f8cff;color:#fff;border:0;border-radius:6px;padding:7px 12px;cursor:pointer;margin:3px 2px}button.red{background:#ff5c5c}
.row{display:flex;gap:8px;flex-wrap:wrap}.row>*{flex:1;min-width:140px}.item{border-bottom:1px solid #2a2f3a;padding:8px 0}.muted{color:#9aa0a6;font-size:12px}
@media(max-width:700px){#app{display:block}aside{width:auto}main{max-width:100%}}
</style></head><body><div id="app"><aside><h1>Publisher Pro</h1>
<button class="nav" onclick="go('dashboard')">لوحة المعلومات</button>
<button class="nav" onclick="go('accounts')">حسابات تيليجرام</button>
<button class="nav" onclick="go('projects')">المشاريع</button>
<button class="nav" onclick="go('sources')">المصادر</button>
<button class="nav" onclick="go('destinations')">الوجهات</button>
<button class="nav" onclick="go('relations')">الربط</button>
<button class="nav" onclick="go('templates')">القوالب</button>
<button class="nav" onclick="go('queue')">الطابور</button>
<button class="nav" onclick="go('schedules')">الجدولة</button>
<button class="nav" onclick="go('ai')">الذكاء الاصطناعي</button>
<button class="nav" onclick="go('owner')">لوحة المالك</button>
</aside><main><div id="view"></div></main></div><script>
let uid=localStorage.getItem('pp_uid')||'__OWNER__';
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
async function api(p,m='GET',d=null){const o={method:m,headers:{'X-User-Id':uid}};if(d){o.headers['Content-Type']='application/json';o.body=JSON.stringify(d)}const r=await fetch(p,o);const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.detail||'error');return j}
function view(h){document.getElementById('view').innerHTML=h}
const R={};
R.dashboard=async()=>{const d=await api('/api/dashboard');view('<div class="card"><h3>لوحة المعلومات</h3>'+Object.entries(d).map(([k,v])=>`<div class="item">${esc(k)}: <b>${esc(v)}</b></div>`).join('')+'</div>')};
R.accounts=async()=>{const rows=await api('/api/accounts');view(`<div class="card"><h3>إضافة حساب</h3><div class="row"><input id="a_phone" placeholder="رقم الهاتف"><input id="a_id" placeholder="API ID"><input id="a_hash" placeholder="API HASH"></div><button onclick="addAcc()">إضافة</button></div><div class="card"><h3>الحسابات</h3>${rows.map(a=>`<div class="item"><b>#${a.id}</b> ${esc(a.label||a.phone)} [${esc(a.status)}]<div>${a.status==='code_sent'?`<input id="c_${a.id}" placeholder="الكود"><input id="p_${a.id}" placeholder="2FA"><button onclick="ver(${a.id})">تأكيد</button>`:''}<button onclick="send(${a.id})">إرسال كود</button><button class="red" onclick="out(${a.id})">فصل</button></div></div>`).join('')||'لا يوجد'}</div>`)}
async function addAcc(){try{await api('/api/accounts','POST',{phone:a_phone.value,api_id:a_id.value,api_hash:a_hash.value});go('accounts')}catch(e){alert(e.message)}}
async function send(id){try{await api(`/api/accounts/${id}/send_code`,'POST',{});go('accounts')}catch(e){alert(e.message)}}
async function ver(id){try{await api(`/api/accounts/${id}/verify`,'POST',{code:document.getElementById('c_'+id).value,password:document.getElementById('p_'+id).value});go('accounts')}catch(e){alert(e.message)}}
async function out(id){try{await api(`/api/accounts/${id}/logout`,'POST',{});go('accounts')}catch(e){alert(e.message)}}
R.projects=async()=>{const rows=await api('/api/projects');view(`<div class="card"><h3>مشروع جديد</h3><input id="pn" placeholder="الاسم"><button onclick="addP()">إنشاء</button></div><div class="card"><h3>المشاريع</h3>${rows.map(p=>`<div class="item">#${p.id} ${esc(p.name)}</div>`).join('')||'لا يوجد'}</div>`)}
async function addP(){try{await api('/api/projects','POST',{name:pn.value});go('projects')}catch(e){alert(e.message)}}
R.sources=async()=>{const [r,p,a]=await Promise.all([api('/api/sources'),api('/api/projects'),api('/api/accounts')]);view(`<div class="card"><h3>إضافة مصدر</h3><select id="sp">${p.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select><input id="sc" placeholder="@channel أو -100..."><input id="st" placeholder="الاسم"><button onclick="addS()">إضافة</button></div><div class="card"><h3>المصادر</h3>${r.map(s=>`<div class="item">#${s.id} ${esc(s.title)} [${esc(s.status)}] <button onclick="togS(${s.id})">تبديل</button><button class="red" onclick="delS(${s.id})">حذف</button></div>`).join('')||'لا يوجد'}</div>`)}
async function addS(){try{await api('/api/sources','POST',{project_id:sp.value,chat_id:sc.value,title:st.value});go('sources')}catch(e){alert(e.message)}}
async function togS(id){try{await api(`/api/sources/${id}/toggle`,'POST',{});go('sources')}catch(e){alert(e.message)}}
async function delS(id){try{await api(`/api/sources/${id}`,'DELETE');go('sources')}catch(e){alert(e.message)}}
R.destinations=async()=>{const [r,p,t]=await Promise.all([api('/api/destinations'),api('/api/projects'),api('/api/templates')]);view(`<div class="card"><h3>إضافة وجهة</h3><select id="dp">${p.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select><input id="dc" placeholder="@channel أو -100..."><input id="dt" placeholder="الاسم"><select id="dm"><option value="keep">احتفاظ+نص</option><option value="replace">قالب</option><option value="media">وسائط فقط</option></select><select id="dtpl"><option value="">بدون قالب</option>${t.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select><button onclick="addD()">إضافة</button></div><div class="card"><h3>الوجهات</h3>${r.map(d=>`<div class="item">#${d.id} ${esc(d.title)} [${esc(d.status)}] <button onclick="togD(${d.id})">تبديل</button><button class="red" onclick="delD(${d.id})">حذف</button></div>`).join('')||'لا يوجد'}</div>`)}
async function addD(){try{await api('/api/destinations','POST',{project_id:dp.value,chat_id:dc.value,title:dt.value,caption_mode:dm.value,template_id:dtpl.value||null});go('destinations')}catch(e){alert(e.message)}}
async function togD(id){try{await api(`/api/destinations/${id}/toggle`,'POST',{});go('destinations')}catch(e){alert(e.message)}}
async function delD(id){try{await api(`/api/destinations/${id}`,'DELETE');go('destinations')}catch(e){alert(e.message)}}
R.relations=async()=>{const [r,s,d]=await Promise.all([api('/api/relations'),api('/api/sources'),api('/api/destinations')]);view(`<div class="card"><h3>ربط مصدر بوجهة</h3><select id="rs">${s.map(x=>`<option value="${x.id}">${esc(x.title)}</option>`).join('')}</select><select id="rd">${d.map(x=>`<option value="${x.id}">${esc(x.title)}</option>`).join('')}</select><button onclick="addRel()">ربط</button></div><div class="card"><h3>العلاقات</h3>${r.map(x=>`<div class="item">#${x.id} ${esc(x.st)} ← ${esc(x.dt)} <button class="red" onclick="delRel(${x.id})">حذف</button></div>`).join('')||'لا يوجد'}</div>`)}
async function addRel(){try{await api('/api/relations','POST',{source_id:rs.value,destination_id:rd.value});go('relations')}catch(e){alert(e.message)}}
async function delRel(id){try{await api(`/api/relations/${id}`,'DELETE');go('relations')}catch(e){alert(e.message)}}
R.templates=async()=>{const rows=await api('/api/templates');view(`<div class="card"><h3>قالب جديد</h3><input id="tn" placeholder="الاسم"><textarea id="tb" placeholder="#العنوان&#10;المادة: #المادة"></textarea><button onclick="addT()">حفظ</button></div><div class="card"><h3>القوالب</h3>${rows.map(t=>`<div class="item">#${t.id} ${esc(t.name)}<div class="muted">${esc(t.body)}</div></div>`).join('')||'لا يوجد'}</div>`)}
async function addT(){try{await api('/api/templates','POST',{name:tn.value,body:tb.value});go('templates')}catch(e){alert(e.message)}}
R.queue=async()=>{const rows=await api('/api/queue');view('<div class="card"><h3>الطابور</h3>'+rows.map(t=>`<div class="item">#${t.id} ${esc(t.dt)} [${esc(t.status)}] <button onclick="retry(${t.id})">إعادة</button></div>`).join('')+'</div>')}
async function retry(id){try{await api(`/api/tasks/${id}/retry`,'POST',{});go('queue')}catch(e){alert(e.message)}}
R.schedules=async()=>{const [r,d]=await Promise.all([api('/api/schedules'),api('/api/destinations')]);view(`<div class="card"><h3>جدولة</h3><select id="sd">${d.map(x=>`<option value="${x.id}">${esc(x.title)}</option>`).join('')}</select><input id="sm" type="number" value="10" placeholder="دقائق"><textarea id="sx" placeholder="النص"></textarea><button onclick="addSc()">جدولة</button></div><div class="card">${r.map(x=>`<div class="item">#${x.id} ${esc(x.dt)} - ${new Date(x.run_at*1000).toLocaleString('ar-EG')} <button class="red" onclick="delSc(${x.id})">إلغاء</button></div>`).join('')||''}</div>`)}
async function addSc(){try{await api('/api/schedules','POST',{destination_id:sd.value,minutes:sm.value,text:sx.value});go('schedules')}catch(e){alert(e.message)}}
async function delSc(id){try{await api(`/api/schedules/${id}`,'DELETE');go('schedules')}catch(e){alert(e.message)}}
R.ai=async()=>{view('<div class="card"><h3>اسأل Gemini</h3><textarea id="aq"></textarea><button onclick="ask()">إرسال</button><div id="aa" class="muted"></div></div>')}
async function ask(){try{const r=await api('/api/ai/ask','POST',{prompt:aq.value});aa.textContent=r.answer||'لا رد'}catch(e){alert(e.message)}}
R.owner=async()=>{const [o,c]=await Promise.all([api('/api/owner/overview'),api('/api/owner/codes')]);view(`<div class="card"><h3>لوحة المالك</h3>${Object.entries(o).map(([k,v])=>`<div class="item">${k}: ${v}</div>`).join('')}</div><div class="card"><h3>إنشاء كود</h3><input id="cu" type="number" value="1"><input id="cd" type="number" value="30"><button onclick="mkCode()">إنشاء</button></div><div class="car
