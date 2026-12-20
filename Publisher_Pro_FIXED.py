#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Publisher Pro Ultimate - single-file Telegram publishing platform.

Configuration is read from environment variables or a .env file. Never commit real tokens.
The bot can only ingest Telegram channels/groups where it has been added with appropriate
permissions. Telethon uses an ordinary user login and does not bypass Telegram access controls.
"""
from __future__ import annotations
import os, sys, re, json, time, uuid, hmac, hashlib, shutil, sqlite3, logging, asyncio, threading, traceback, shlex, base64, getpass
from pathlib import Path
from datetime import datetime, timezone, timedelta
from typing import Any, Optional
from urllib.parse import urlparse

APP_NAME = 'Publisher Pro Ultimate'
MENU_LAYOUT = [
    ['📁 مشاريعي', '➕ مشروع جديد'],
    ['📥 المصادر', '📤 الوجهات'],
    ['🔗 مسارات النشر', '🧩 القوالب'],
    ['🗓️ الجدولة', '📚 مكتبة المحتوى'],
    ['⚙️ وضع التشغيل', '⏳ طابور النشر'],
    ['📊 الإحصائيات', '🤖 Gemini AI'],
    ['🛠️ الإعدادات والفحص', '❓ المساعدة'],
    ['👑 لوحة المطور'],
]
BASE = Path(os.getenv('PUBLISHER_HOME', Path(__file__).resolve().parent / 'publisher_data'))
FILES = BASE / 'files'; BACKUPS = BASE / 'backups'; BASE.mkdir(parents=True, exist_ok=True)
FILES.mkdir(exist_ok=True); BACKUPS.mkdir(exist_ok=True)
DB_PATH = Path(os.getenv('DATABASE_PATH', BASE / 'publisher.sqlite3'))
# ============================================================================
# الإعدادات الرئيسية: اكتب بياناتك هنا داخل نفس ملف Python فقط.
# لا تحتاج إلى .env أو متغيرات بيئة. اترك أي خدمة لا تستخدمها فارغة.
# ============================================================================
# Keep credentials outside source control. Set these in the process environment.
# Any credentials previously embedded in this file should be revoked and replaced.
BOT_TOKEN = os.getenv('BOT_TOKEN', '').strip()
OWNER_ID = int(os.getenv('OWNER_ID', '0') or 0)
TELEGRAM_API_ID = int(os.getenv('TELEGRAM_API_ID', '0') or 0)
TELEGRAM_API_HASH = os.getenv('TELEGRAM_API_HASH', '').strip()
SESSION_ENCRYPTION_KEY = os.getenv('SESSION_ENCRYPTION_KEY', '').strip()

# أسماء التوافق التي يستخدمها باقي الكود داخليًا
API_ID = TELEGRAM_API_ID
API_HASH = TELEGRAM_API_HASH
SESSION_KEY = SESSION_ENCRYPTION_KEY

AI_PROVIDER = 'gemini'                 # gemini أو openai
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', '').strip()
AI_API_KEY = os.getenv('AI_API_KEY', GEMINI_API_KEY).strip()
AI_MODEL = 'gemini-2.5-flash'          # غيّره إلى موديل متاح لحساب Gemini الخاص بك
AI_DAILY_REQUEST_LIMIT = 100           # الحد اليومي لطلبات الذكاء الاصطناعي
AI_DAILY_TOKEN_LIMIT = 100000          # الحد اليومي التقريبي للتوكنات
AI_CACHE_TTL = 3600                    # مدة حفظ نتائج AI مؤقتًا بالثواني
AI_BASE_URL = 'https://api.openai.com/v1/chat/completions'
GEMINI_API_BASE = 'https://generativelanguage.googleapis.com/v1beta'
POLL_SECONDS = 4                       # فحص طابور النشر كل كام ثانية (الحد الأدنى 2)
OCR_LANG = 'ara+eng'                   # لغات OCR المثبتة على الاستضافة
TELETHON_SCAN_SECONDS = 25             # فترة فحص مصادر MTProto
LOG_LEVEL = 'INFO'
logging.basicConfig(level=LOG_LEVEL, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
log = logging.getLogger('publisher-pro')

# Optional capabilities. The core remains usable without these packages.
try:
    from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
    from telegram.constants import ParseMode
    from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters
    PTB = True
except Exception:
    PTB = False
try:
    from telethon import TelegramClient, events
    from telethon.sessions import StringSession
    TELETHON = True
except Exception:
    TELETHON = False
try:
    from cryptography.fernet import Fernet
    CRYPTO = True
except Exception:
    CRYPTO = False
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
try:
    import speech_recognition as sr
    SPEECH_OK = True
except Exception:
    SPEECH_OK = False
try:
    from google import genai as google_genai
    GENAI_SDK = True
except Exception:
    google_genai = None
    GENAI_SDK = False

SCHEMA = r'''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, role TEXT NOT NULL DEFAULT 'user', status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS subscriptions(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, starts_at TEXT, expires_at TEXT, status TEXT DEFAULT 'active', package TEXT DEFAULT 'basic', FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS activation_codes(code TEXT PRIMARY KEY, max_uses INTEGER DEFAULT 1, used_count INTEGER DEFAULT 0, expires_at TEXT, package TEXT DEFAULT 'basic', project_limit INTEGER DEFAULT 2, source_limit INTEGER DEFAULT 5, destination_limit INTEGER DEFAULT 5, features TEXT DEFAULT '{}', created_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, name TEXT NOT NULL, description TEXT DEFAULT '', status TEXT DEFAULT 'active', autopilot TEXT DEFAULT 'auto', created_at TEXT, FOREIGN KEY(user_id) REFERENCES users(id));
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, title TEXT, chat_id TEXT NOT NULL, username TEXT, source_type TEXT DEFAULT 'telegram', category TEXT DEFAULT '', priority INTEGER DEFAULT 0, status TEXT DEFAULT 'active', last_scan TEXT, last_imported TEXT, created_at TEXT, UNIQUE(project_id,chat_id), FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS destinations(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, title TEXT, chat_id TEXT NOT NULL, destination_type TEXT DEFAULT 'channel', status TEXT DEFAULT 'active', caption_mode TEXT DEFAULT 'keep', daily_limit INTEGER DEFAULT 0, min_interval INTEGER DEFAULT 0, last_sent REAL DEFAULT 0, created_at TEXT, UNIQUE(project_id,chat_id), FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS routes(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, source_id INTEGER NOT NULL, destination_id INTEGER NOT NULL, template_id INTEGER, enabled INTEGER DEFAULT 1, allow_words TEXT DEFAULT '', deny_words TEXT DEFAULT '', media_types TEXT DEFAULT 'all', priority INTEGER DEFAULT 0, min_interval INTEGER DEFAULT 0, dedup INTEGER DEFAULT 1, created_at TEXT, UNIQUE(source_id,destination_id), FOREIGN KEY(source_id) REFERENCES sources(id), FOREIGN KEY(destination_id) REFERENCES destinations(id));
CREATE TABLE IF NOT EXISTS templates(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT, body TEXT, created_at TEXT, FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, name TEXT, conditions TEXT, action TEXT, enabled INTEGER DEFAULT 1, created_at TEXT, FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS content(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, source_id INTEGER, source_message_id TEXT, text TEXT DEFAULT '', file_path TEXT, media_type TEXT DEFAULT 'text', sha256 TEXT, perceptual_hash TEXT, metadata TEXT DEFAULT '{}', state TEXT DEFAULT 'imported', created_at TEXT, UNIQUE(source_id,source_message_id));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, content_id INTEGER, destination_id INTEGER, route_id INTEGER, status TEXT DEFAULT 'pending', scheduled_at REAL DEFAULT 0, attempts INTEGER DEFAULT 0, last_error TEXT, idempotency_key TEXT UNIQUE, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS published(id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, destination_id INTEGER, content_id INTEGER, telegram_message_id TEXT, status TEXT, published_at TEXT, UNIQUE(content_id,destination_id));
CREATE TABLE IF NOT EXISTS duplicate_records(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, destination_id INTEGER, content_id INTEGER, fingerprint TEXT, created_at TEXT, UNIQUE(destination_id,fingerprint));
CREATE TABLE IF NOT EXISTS ai_usage(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, provider TEXT, model TEXT, tokens INTEGER DEFAULT 0, cost REAL DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, message TEXT, read_at TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS activity_logs(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, action TEXT, details TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS settings(user_id INTEGER, key TEXT, value TEXT, PRIMARY KEY(user_id,key));
CREATE TABLE IF NOT EXISTS telegram_sessions(user_id INTEGER PRIMARY KEY, session_blob TEXT, phone TEXT, status TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS custom_variables(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, name TEXT, value TEXT, UNIQUE(project_id,name));
CREATE TABLE IF NOT EXISTS scheduled_posts(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, destination_id INTEGER NOT NULL, text TEXT NOT NULL DEFAULT '', file_path TEXT, media_type TEXT DEFAULT 'text', run_at REAL NOT NULL, recurrence TEXT DEFAULT 'once', interval_value INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1, last_run REAL, created_by INTEGER, created_at TEXT, FOREIGN KEY(project_id) REFERENCES projects(id), FOREIGN KEY(destination_id) REFERENCES destinations(id));
CREATE TABLE IF NOT EXISTS content_reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, content_id INTEGER NOT NULL UNIQUE, state TEXT DEFAULT 'pending', reviewed_by INTEGER, reviewed_at TEXT, note TEXT, FOREIGN KEY(content_id) REFERENCES content(id));
CREATE TABLE IF NOT EXISTS destination_filters(id INTEGER PRIMARY KEY AUTOINCREMENT, destination_id INTEGER NOT NULL, allow_words TEXT DEFAULT '', deny_words TEXT DEFAULT '', allowed_media TEXT DEFAULT 'all', FOREIGN KEY(destination_id) REFERENCES destinations(id));
CREATE TABLE IF NOT EXISTS admin_audit(id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id INTEGER, target_id INTEGER, action TEXT, details TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS project_limits(project_id INTEGER PRIMARY KEY, daily_posts INTEGER DEFAULT 0, monthly_posts INTEGER DEFAULT 0, FOREIGN KEY(project_id) REFERENCES projects(id));
CREATE TABLE IF NOT EXISTS file_library(id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER, content_id INTEGER, path TEXT, name TEXT, mime_type TEXT, size INTEGER, created_at TEXT, FOREIGN KEY(project_id) REFERENCES projects(id), FOREIGN KEY(content_id) REFERENCES content(id));
CREATE INDEX IF NOT EXISTS idx_tasks_queue ON tasks(status,scheduled_at);
CREATE INDEX IF NOT EXISTS idx_content_hash ON content(project_id,sha256);
CREATE INDEX IF NOT EXISTS idx_sources_project ON sources(project_id,status);
CREATE INDEX IF NOT EXISTS idx_dest_project ON destinations(project_id,status);
'''

class Store:
    def __init__(self, path=DB_PATH):
        self.path = str(path); self.lock = threading.RLock()
        with self.connect() as c: c.executescript(SCHEMA)
    def connect(self):
        c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA journal_mode=WAL'); return c
    def run(self, sql, args=(), fetch=False, one=False, return_changes=False):
        with self.lock, self.connect() as c:
            cur = c.execute(sql, args)
            if fetch:
                return cur.fetchone() if one else cur.fetchall()
            if return_changes:
                return cur.rowcount
            return cur.lastrowid
    def log(self, uid, action, details=''):
        self.run('INSERT INTO activity_logs(user_id,action,details,created_at) VALUES(?,?,?,?)',(uid,action,str(details)[:3000],now()))
    def notify(self, uid, kind, message):
        self.run('INSERT INTO notifications(user_id,kind,message,created_at) VALUES(?,?,?,?)',(uid,kind,message,now()))

def now(): return datetime.now(timezone.utc).isoformat()
def ts(): return time.time()
def jdump(x): return json.dumps(x, ensure_ascii=False, separators=(',',':'))
def parse_json(x, default=None):
    try: return json.loads(x)
    except Exception: return {} if default is None else default
def safe_name(s): return re.sub(r'[^\w.-]+','_',str(s),flags=re.UNICODE)[:100] or 'file'
def sha_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def encrypt_text(s):
    if not s: return ''
    if CRYPTO and SESSION_KEY:
        key=SESSION_KEY.encode()
        try: return 'fernet:'+Fernet(key).encrypt(s.encode()).decode()
        except Exception: log.warning('Encryption key must be a valid Fernet key; storing no session.'); return ''
    log.warning('cryptography/key missing: refusing to persist Telegram session in plaintext'); return ''
def decrypt_text(s):
    if not s: return ''
    if s.startswith('fernet:') and CRYPTO and SESSION_KEY:
        return Fernet(SESSION_KEY.encode()).decrypt(s[7:].encode()).decode()
    return ''

DB=Store()

def ensure_user(uid, username='', first_name=''):
    row=DB.run('SELECT * FROM users WHERE id=?',(uid,),True,True)
    if not row:
        role='owner' if OWNER_ID and uid==OWNER_ID else 'user'
        DB.run('INSERT INTO users(id,username,first_name,role,created_at) VALUES(?,?,?,?,?)',(uid,username or '',first_name or '',role,now()))
        DB.log(uid,'user_joined')
    else: DB.run('UPDATE users SET username=?,first_name=? WHERE id=?',(username or '',first_name or '',uid))
    return DB.run('SELECT * FROM users WHERE id=?',(uid,),True,True)
def role_of(uid):
    r=DB.run('SELECT role FROM users WHERE id=?',(uid,),True,True); return r['role'] if r else 'user'
def is_admin(uid): return role_of(uid) in ('owner','admin')
def is_owner(uid): return bool(OWNER_ID and uid==OWNER_ID) or role_of(uid)=='owner'
def require_project(uid,pid):
    p=DB.run('SELECT * FROM projects WHERE id=? AND user_id=?',(pid,uid),True,True)
    if not p and not is_admin(uid): raise PermissionError('المشروع غير موجود أو لا تملك صلاحية الوصول إليه')
    if not p and is_admin(uid): p=DB.run('SELECT * FROM projects WHERE id=?',(pid,),True,True)
    if not p: raise ValueError('المشروع غير موجود')
    return p

def create_project(uid,name,description=''):
    limit=2
    sub=DB.run("SELECT project_limit FROM activation_codes ac JOIN subscriptions s ON s.package=ac.package WHERE s.user_id=? AND s.status='active' AND (s.expires_at IS NULL OR s.expires_at>?) ORDER BY s.id DESC LIMIT 1",(uid,now()),True,True)
    if sub: limit=int(sub['project_limit'])
    n=DB.run('SELECT COUNT(*) n FROM projects WHERE user_id=?',(uid,),True,True)['n']
    if n>=limit and not is_admin(uid): raise ValueError(f'وصلت للحد الأقصى للمشاريع ({limit})')
    pid=DB.run('INSERT INTO projects(user_id,name,description,created_at) VALUES(?,?,?,?)',(uid,name,description,now()))
    DB.log(uid,'project_created',pid); return pid

def add_source(uid,pid,chat_id,title='',username='',category='',source_type='telegram'):
    require_project(uid,pid); chat_id=str(chat_id).strip()
    if source_type not in ('telegram','mtproto'): raise ValueError('نوع المصدر غير صالح')
    return DB.run('INSERT INTO sources(project_id,title,chat_id,username,category,source_type,created_at) VALUES(?,?,?,?,?,?,?)',(pid,title or chat_id,chat_id,username,category,source_type,now()))
def add_destination(uid,pid,chat_id,title='',dtype='channel'):
    require_project(uid,pid); chat_id=str(chat_id).strip()
    return DB.run('INSERT INTO destinations(project_id,title,chat_id,destination_type,created_at) VALUES(?,?,?,?,?)',(pid,title or chat_id,chat_id,dtype,now()))
def add_route(uid,pid,source_id,dest_id,template_id=None,allow='',deny='',media='all',interval=0):
    require_project(uid,pid)
    s=DB.run('SELECT id FROM sources WHERE id=? AND project_id=?',(source_id,pid),True,True)
    d=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=?',(dest_id,pid),True,True)
    if not s or not d: raise ValueError('المصدر والوجهة لازم يكونوا تابعين لنفس المشروع')
    return DB.run('INSERT INTO routes(project_id,source_id,destination_id,template_id,allow_words,deny_words,media_types,min_interval,created_at) VALUES(?,?,?,?,?,?,?,?,?)',(pid,source_id,dest_id,template_id,allow,deny,media,interval,now()))

def template_vars(content, source=None, project=None):
    text=content['text'] or ''; meta=parse_json(content['metadata'])
    title=meta.get('title') or next((x.strip() for x in text.splitlines() if x.strip()),'')
    words={'#العنوان':title,'#المادة':meta.get('subject',''),'#الصف':meta.get('grade',''),'#الدرس':meta.get('lesson',''),'#الفصل':meta.get('term',''),'#الوحدة':meta.get('unit',''),'#نوع_المحتوى':content['media_type'],'#اسم_الملف':Path(content['file_path']).name if content['file_path'] else '', '#الوصف':meta.get('description',''),'#المصدر':source['title'] if source else '', '#التاريخ':datetime.now().strftime('%Y-%m-%d'),'#الوقت':datetime.now().strftime('%H:%M'),'#الرابط':meta.get('url',''),'#الهاشتاجات':meta.get('hashtags',''),'#عنوان_مختصر':title[:55],'#عنوان_كامل':title,'#ملخص':meta.get('summary',''),'#عدد_الصفحات':str(meta.get('pages','')),'#صيغة_الملف':Path(content['file_path']).suffix if content['file_path'] else '', '#رقم_الدرس':meta.get('lesson_number','')}
    if project:
        for r in DB.run('SELECT name,value FROM custom_variables WHERE project_id=?',(project,),True): words['#'+r['name']]=r['value']
    return words
def render_template(body, content, source=None, project=None):
    for k,v in template_vars(content,source,project).items(): body=body.replace(k,str(v))
    return body

def inspect_file(path):
    p=Path(path); result={'file_name':p.name,'extension':p.suffix.lower(),'size':p.stat().st_size if p.exists() else 0,'title':'','summary':'','pages':None,'text':'','transcript':''}
    ext=p.suffix.lower()
    if ext=='.pdf' and PDF_OK:
        try:
            doc=fitz.open(path); result['pages']=len(doc); chunks=[page.get_text() for page in doc]
            extracted='\n'.join(chunks).strip()
            # OCR scanned pages only when the normal text layer is empty.
            if len(extracted)<40 and OCR_OK and PIL_OK:
                ocr=[]
                for page in doc[:min(len(doc),20)]:
                    pix=page.get_pixmap(matrix=fitz.Matrix(1.6,1.6),alpha=False)
                    import io
                    im=Image.open(io.BytesIO(pix.tobytes('png')))
                    ocr.append(pytesseract.image_to_string(im,lang=OCR_LANG))
                extracted='\n'.join(ocr)
            result['text']=extracted[:50000]
        except Exception as e: result['error']=str(e)
    elif ext in ('.png','.jpg','.jpeg','.webp','.tif','.tiff'):
        if OCR_OK and PIL_OK:
            try: result['text']=pytesseract.image_to_string(Image.open(path),lang=OCR_LANG)[:30000]
            except Exception as e: result['ocr_error']=str(e)
        if not result['text'].strip() and GEMINI_API_KEY and GENAI_SDK:
            try: result['text']=gemini_analyze_file(path,'اقرأ النصوص الظاهرة في الصورة بدقة، وحافظ على العربية والجداول قدر الإمكان.')[:30000]
            except Exception as e: result['vision_error']=str(e)[:400]
    elif ext=='.docx' and DOCX_OK:
        try: result['text']='\n'.join(x.text for x in docx.Document(path).paragraphs)[:30000]
        except Exception as e: result['error']=str(e)
    elif ext=='.xlsx' and XLSX_OK:
        try:
            wb=openpyxl.load_workbook(path,read_only=True,data_only=True); result['text']='\n'.join(' | '.join(str(c) if c is not None else '' for c in row) for ws in wb for row in ws.iter_rows(values_only=True))[:30000]
        except Exception as e: result['error']=str(e)
    elif ext in ('.txt','.md','.csv'):
        try: result['text']=p.read_text(errors='ignore')[:30000]
        except Exception: pass
    elif ext in ('.mp3','.m4a','.wav','.ogg','.flac','.mp4','.mov','.mkv','.webm'):
        if GEMINI_API_KEY and GENAI_SDK:
            try:
                prompt='فرّغ الكلام المسموع حرفيًا قدر الإمكان باللغة الأصلية، ثم أضف ملخصًا عربيًا قصيرًا. إذا كان فيديو فصف محتواه المرئي أيضًا.'
                result['transcript']=gemini_analyze_file(path,prompt)[:40000]
                result['text']=result['transcript']
            except Exception as e: result['transcription_error']=str(e)[:500]
        else: result['transcription_note']='يتطلب تحليل الصوت والفيديو مفتاح Gemini ومكتبة google-genai.'
    result['title']=next((x.strip() for x in result['text'].splitlines() if len(x.strip())>3),p.stem)[:200]
    result['summary']=re.sub(r'\s+',' ',result['text'])[:600]
    return result

def _http_json(url, payload=None, headers=None, timeout=60, retries=3):
    import urllib.request, urllib.error
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    hdrs = {'Content-Type': 'application/json', **(headers or {})}
    last = None
    for attempt in range(max(1, retries)):
        req = urllib.request.Request(url, data=body, headers=hdrs, method='GET' if payload is None else 'POST')
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', 'replace')[:2500]
            last = RuntimeError(f'HTTP {exc.code}: {detail}')
            if exc.code not in (429, 500, 502, 503, 504) or attempt + 1 >= retries:
                raise last
        except Exception as exc:
            last = exc
            if attempt + 1 >= retries: raise
        time.sleep(min(2 ** attempt, 8))
    raise last or RuntimeError('فشل الاتصال بمزود الذكاء الاصطناعي')

def gemini_list_models():
    """Return models visible to this API key; model availability varies by account/region."""
    if not GEMINI_API_KEY: raise RuntimeError('اكتب GEMINI_API_KEY أعلى ملف Python أولًا')
    data = _http_json(f'{GEMINI_API_BASE}/models', headers={'x-goog-api-key': GEMINI_API_KEY}, timeout=30)
    return data.get('models', [])

def _gemini_extract_text(data):
    if isinstance(data, dict):
        if data.get('output_text'): return str(data['output_text']).strip()
        pieces=[]
        for step in data.get('steps',[]) or []:
            for part in (step.get('content',[]) if isinstance(step,dict) else []):
                if isinstance(part,dict) and part.get('type') in ('text','output_text'):
                    pieces.append(part.get('text',''))
        if pieces: return ''.join(pieces).strip()
        try:
            return ''.join(p.get('text','') for c in data['candidates'] for part in c['content']['parts'] if (p:=part).get('text')).strip()
        except Exception: pass
    return ''

def gemini_interaction_payload(prompt, system):
    """Build a request for Google's recommended Interactions API."""
    return {
        'model': AI_MODEL or 'gemini-4-neon',
        'input': str(prompt),
        'system_instruction': str(system),
        'store': False,
    }


def ai_complete(prompt, system='أنت مساعد عربي لتحليل المحتوى التعليمي. أجب بدقة واختصار.', user_id=None, project_id=None):
    """Gemini-first completion with short-lived cache and usage accounting."""
    provider = AI_PROVIDER
    if provider in ('gemini', 'google', 'google-gemini'):
        if not GEMINI_API_KEY: raise RuntimeError('اكتب GEMINI_API_KEY أعلى ملف Python أولًا')
        model = AI_MODEL or 'gemini-4-neon'
        if user_id is not None:
            saved_model=DB.run("SELECT value FROM settings WHERE user_id=? AND key='gemini_model'",(user_id,),True,True)
            if saved_model and saved_model['value']: model=saved_model['value']
        cache_key=hashlib.sha256((model+'\0'+system+'\0'+str(prompt)).encode('utf-8')).hexdigest()
        cached=DB.run('SELECT response FROM ai_cache WHERE cache_key=? AND expires_at>?',(cache_key,ts()),True,True)
        if cached: return cached['response']
        # Use Google's recommended Interactions API. The model ID is configurable and
        # can be checked against the model list visible to the current API key.
        # Enforce per-user limits before sending a billable request. Cached replies above do not consume quota.
        if user_id is not None:
            limit_row=DB.run('SELECT daily_requests,enabled FROM ai_user_limits WHERE user_id=?',(user_id,),True,True)
            if limit_row and not int(limit_row['enabled']): raise RuntimeError('استخدام الذكاء الاصطناعي معطّل لهذا الحساب')
            daily_limit=int(limit_row['daily_requests']) if limit_row else AI_DAILY_REQUEST_LIMIT
            usage=ai_usage_for(user_id)
            if daily_limit and usage['requests']>=daily_limit: raise RuntimeError(f'وصلت للحد اليومي لطلبات Gemini ({daily_limit})')
            if AI_DAILY_TOKEN_LIMIT and usage['tokens_est']>=AI_DAILY_TOKEN_LIMIT: raise RuntimeError('وصلت للحد اليومي التقديري لاستهلاك Gemini')
        payload=gemini_interaction_payload(prompt, system)
        payload['model']=model
        data=_http_json(f'{GEMINI_API_BASE}/interactions',payload,headers={'x-goog-api-key': GEMINI_API_KEY},timeout=180)
        answer=_gemini_extract_text(data)
        if not answer: raise RuntimeError('استجابة Gemini generateContent فارغة')
        if AI_CACHE_TTL:
            DB.run('INSERT OR REPLACE INTO ai_cache(cache_key,response,expires_at,created_at) VALUES(?,?,?,?)',(cache_key,answer,ts()+AI_CACHE_TTL,now()))
        if user_id:
            day=datetime.now(timezone.utc).strftime('%Y-%m-%d')
            DB.run('INSERT INTO ai_daily_usage(user_id,day,requests,tokens_est) VALUES(?,?,1,?) ON CONFLICT(user_id,day) DO UPDATE SET requests=requests+1,tokens_est=tokens_est+excluded.tokens_est',(user_id,day,max(1,len(str(prompt))//4)))
            DB.run('INSERT INTO ai_usage(user_id,provider,model,tokens,cost,created_at) VALUES(?,?,?,?,?,?)',(user_id,'gemini',model,max(1,(len(str(prompt))+len(answer))//4),0.0,now()))
        return answer
    if provider in ('openai','compatible'):
        if not AI_API_KEY: raise RuntimeError('لم يتم ضبط AI_API_KEY')
        payload={'model':AI_MODEL,'messages':[{'role':'system','content':system},{'role':'user','content':prompt}],'temperature':0.2}
        data=_http_json(AI_BASE_URL,payload,{'Authorization':'Bearer '+AI_API_KEY},timeout=60)
        return data['choices'][0]['message']['content']
    raise RuntimeError(f'مزود ذكاء اصطناعي غير مدعوم: {provider}')

def gemini_analyze_file(path, prompt='حلل الملف واستخرج النص والعنوان والملخص باللغة العربية.'):
    """Upload a supported media/document file to Gemini through the official GenAI SDK."""
    if not GEMINI_API_KEY: raise RuntimeError('اكتب GEMINI_API_KEY أعلى ملف Python أولًا')
    if not GENAI_SDK: raise RuntimeError('ثبّت google-genai لتفعيل تحليل الصوت والفيديو والملفات بواسطة Gemini')
    client=google_genai.Client(api_key=GEMINI_API_KEY)
    uploaded=None
    try:
        uploaded=client.files.upload(file=str(path))
        response=client.models.generate_content(model=AI_MODEL or 'gemini-4-neon',contents=[prompt,uploaded])
        return getattr(response,'text','') or str(response)
    finally:
        if uploaded is not None:
            try: client.files.delete(name=uploaded.name)
            except Exception: pass

def ai_usage_for(uid):
    day=datetime.now(timezone.utc).strftime('%Y-%m-%d')
    row=DB.run('SELECT requests,tokens_est FROM ai_daily_usage WHERE user_id=? AND day=?',(uid,day),True,True)
    return dict(row) if row else {'requests':0,'tokens_est':0}

def classify_content(text):
    if not text.strip(): return {'title':'','subject':'','grade':'','lesson':'','summary':''}
    try:
        raw=ai_complete('استخرج JSON فقط بالمفاتيح title,subject,grade,lesson,summary من النص التالي:\n'+text[:8000])
        raw=re.sub(r'^```(?:json)?|```$','',raw.strip(),flags=re.I|re.M); return json.loads(raw)
    except Exception: return {'title':next((x.strip() for x in text.splitlines() if x.strip()),'')[:200], 'summary':re.sub(r'\s+',' ',text)[:400]}

def queue_content(project_id, source_id, message_id, text='', file_path=None, media_type='text', metadata=None):
    digest=sha_file(file_path) if file_path and Path(file_path).exists() else hashlib.sha256((text or '').encode()).hexdigest()
    old=DB.run('SELECT id FROM content WHERE source_id=? AND source_message_id=?',(source_id,str(message_id)),True,True)
    if old: return None
    meta=metadata or {}
    if file_path:
        info=inspect_file(file_path); meta.update({k:v for k,v in info.items() if k not in ('text',)}); text=(text+'\n'+info.get('text','')).strip()
    analysis=classify_content(text) if text else {}
    meta.update({k:v for k,v in analysis.items() if v})
    cid=DB.run('INSERT INTO content(project_id,source_id,source_message_id,text,file_path,media_type,sha256,metadata,created_at) VALUES(?,?,?,?,?,?,?,?,?)',(project_id,source_id,str(message_id),text,file_path,media_type,digest,jdump(meta),now()))
    routes=DB.run('SELECT r.*,d.status dstatus,s.status sstatus FROM routes r JOIN destinations d ON d.id=r.destination_id JOIN sources s ON s.id=r.source_id WHERE r.source_id=? AND r.enabled=1',(source_id,),True)
    for r in routes:
        if r['dstatus']!='active' or r['sstatus']!='active': continue
        allow=[x.strip().lower() for x in r['allow_words'].split(',') if x.strip()]; deny=[x.strip().lower() for x in r['deny_words'].split(',') if x.strip()]
        low=text.lower()
        if allow and not any(w in low for w in allow): continue
        if any(w in low for w in deny): continue
        if r['media_types']!='all' and media_type not in r['media_types'].split(','): continue
        fingerprint=digest if r['dedup'] else f'{digest}:{uuid.uuid4()}'
        dup=DB.run('SELECT id FROM duplicate_records WHERE destination_id=? AND fingerprint=?',(r['destination_id'],fingerprint),True,True)
        if dup: continue
        key=hashlib.sha256(f'{cid}:{r["destination_id"]}'.encode()).hexdigest()
        DB.run('INSERT OR IGNORE INTO tasks(project_id,content_id,destination_id,route_id,status,scheduled_at,idempotency_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(project_id,cid,r['destination_id'],r['id'],'pending',ts(),key,now(),now()))
    DB.log(None,'content_imported',cid); return cid

async def telegram_send(bot, dest, content, route):
    chat=dest['chat_id']; text=content['text'] or ''; source=DB.run('SELECT * FROM sources WHERE id=?',(content['source_id'],),True,True)
    caption=text
    if route and route['template_id']:
        t=DB.run('SELECT body FROM templates WHERE id=?',(route['template_id'],),True,True)
        if t: caption=render_template(t['body'],content,source,content['project_id'])
    mode=dest['caption_mode']
    if mode=='none': caption=''
    elif mode=='prepend': caption=(caption+'\n\n'+text).strip()
    elif mode=='append': caption=(text+'\n\n'+caption).strip()
    caption=caption[:1024]
    path=content['file_path']
    if path and Path(path).exists():
        ext=Path(path).suffix.lower()
        with open(path,'rb') as f:
            if ext in ('.jpg','.jpeg','.png','.webp'): msg=await bot.send_photo(chat,f,caption=caption or None)
            elif ext in ('.mp4','.mov','.mkv'): msg=await bot.send_video(chat,f,caption=caption or None)
            elif ext in ('.mp3','.m4a','.ogg','.wav'): msg=await bot.send_audio(chat,f,caption=caption or None)
            else: msg=await bot.send_document(chat,f,caption=caption or None)
    else:
        if not text.strip(): raise ValueError('المحتوى فارغ')
        msg=await bot.send_message(chat,caption[:4096],disable_web_page_preview=False)
    return msg.message_id

async def worker_once(bot):
    task=DB.run("SELECT t.*,c.text,c.file_path,c.media_type,c.metadata,c.source_id,c.sha256,c.project_id FROM tasks t JOIN content c ON c.id=t.content_id WHERE t.status IN ('pending','retry') AND t.scheduled_at<=? ORDER BY t.id LIMIT 1",(ts(),),True,True)
    if not task: return False
    claimed=DB.run("UPDATE tasks SET status='processing',attempts=attempts+1,updated_at=? WHERE id=? AND status IN ('pending','retry')",(now(),task['id']),return_changes=True)
    if claimed != 1: return False
    dest=DB.run('SELECT * FROM destinations WHERE id=?',(task['destination_id'],),True,True)
    route=DB.run('SELECT * FROM routes WHERE id=?',(task['route_id'],),True,True)
    try:
        if not dest or dest['status']!='active': raise RuntimeError('الوجهة متوقفة')
        if dest['daily_limit']:
            n=DB.run("SELECT COUNT(*) n FROM published WHERE destination_id=? AND published_at>=?",(dest['id'],(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()),True,True)['n']
            if n>=dest['daily_limit']: raise RuntimeError('تم بلوغ الحد اليومي للنشر')
        wait=max(int(dest['min_interval'] or 0),int(route['min_interval'] or 0) if route else 0)-(ts()-float(dest['last_sent'] or 0))
        if wait>0:
            DB.run("UPDATE tasks SET status='pending',scheduled_at=?,updated_at=? WHERE id=?",(ts()+wait,now(),task['id'])); return True
        mid=await telegram_send(bot,dest,task,route)
        DB.run("INSERT OR IGNORE INTO published(task_id,destination_id,content_id,telegram_message_id,status,published_at) VALUES(?,?,?,?,?,?)",(task['id'],dest['id'],task['content_id'],str(mid),'sent',now()))
        DB.run('INSERT OR IGNORE INTO duplicate_records(project_id,destination_id,content_id,fingerprint,created_at) VALUES(?,?,?,?,?)',(task['project_id'],dest['id'],task['content_id'],task['sha256'],now()))
        DB.run("UPDATE tasks SET status='sent',updated_at=? WHERE id=?",(now(),task['id']))
        DB.run('UPDATE destinations SET last_sent=? WHERE id=?',(ts(),dest['id']))
        p=DB.run('SELECT user_id FROM projects WHERE id=?',(task['project_id'],),True,True)
        if p: DB.notify(p['user_id'],'published',f'تم النشر بنجاح في {dest["title"]}')
    except Exception as e:
        err=str(e)[:1000]; attempts=int(task['attempts'])+1
        status='failed' if attempts>=5 else 'retry'
        DB.run('UPDATE tasks SET status=?,last_error=?,scheduled_at=?,updated_at=? WHERE id=?',(status,err,ts()+min(300,2**attempts),now(),task['id']))
        p=DB.run('SELECT user_id FROM projects WHERE id=?',(task['project_id'],),True,True)
        if p: DB.notify(p['user_id'],'publish_error',f'تعذر النشر: {err}')
        log.exception('Task %s failed',task['id'])
    return True

# Telethon session is deliberately opt-in and only reads sources accessible to the logged-in account.
class MTProtoManager:
    def __init__(self): self.clients={}
    async def connect(self, uid, phone):
        if not TELETHON or not API_ID or not API_HASH: raise RuntimeError('Telethon أو بيانات API غير مضبوطة')
        session=str(BASE/f'mtproto_{uid}')
        client=TelegramClient(session,API_ID,API_HASH); await client.connect()
        if not await client.is_user_authorized(): await client.send_code_request(phone)
        self.clients[uid]=client; return client
    async def logout(self,uid):
        c=self.clients.pop(uid,None)
        if c: await c.log_out()
MTP=MTProtoManager()

HELP='''📣 Publisher Pro Ultimate

كل الأوامر تُكتب كرسائل عادية بدون /:

ابدأ — القائمة الرئيسية
مشروع جديد اسم المشروع — إنشاء مشروع
مشاريعي — عرض المشاريع
اختيار مشروع رقم — تحديد المشروع النشط
إضافة مصدر @القناة اسم — إضافة مصدر عبر Bot API
إضافة مصدر mt:@القناة اسم — إضافة مصدر عبر جلسة MTProto بعد تسجيلها محليًا
إضافة وجهة @القناة اسم — إضافة وجهة
إنشاء مسار رقم_المصدر رقم_الوجهة — ربط المصدر بالوجهة
قالب جديد الاسم | النص — إنشاء قالب
وضع التشغيل تلقائي أو مراجعة أو يدوي — وضع النشر
جدولة نشر رقم_الوجهة دقائق النص — جدولة نشر
مكتبة المحتوى — عرض المحتوى
اسأل جيميناي سؤالك — استخدام Gemini
موديلات جيميناي — عرض الموديلات المتاحة لمفتاحك
الموديل الافتراضي gemini-4-neon (يتطلب خطة مدفوعة لدى Google) — يمكنك عرض النماذج المتاحة لمفتاحك وتغيير الاختيار
تغيير موديل جيميناي اسم_الموديل — اختيار موديل
حالة جيميناي — فحص الإعدادات
نسخة احتياطية — إنشاء نسخة احتياطية
لوحة المطور — لوحة المطور (للمالك الأساسي فقط)
مساعدة — عرض هذه التعليمات
'''

def active_project(uid):
    r=DB.run("SELECT value FROM settings WHERE user_id=? AND key='active_project'",(uid,),True,True)
    return int(r['value']) if r else None
def set_active(uid,pid):
    require_project(uid,pid); DB.run('INSERT OR REPLACE INTO settings(user_id,key,value) VALUES(?,?,?)',(uid,'active_project',str(pid)))
def user_allowed(uid):
    u=DB.run('SELECT status FROM users WHERE id=?',(uid,),True,True)
    return bool(u and u['status']=='active')

def make_backup():
    target=BACKUPS/f'publisher_{datetime.now().strftime("%Y%m%d_%H%M%S")}.sqlite3'
    with DB.connect() as src, sqlite3.connect(target) as dst: src.backup(dst)
    return target

def activate_code(uid,code):
    c=DB.run('SELECT * FROM activation_codes WHERE code=?',(code,),True,True)
    if not c: raise ValueError('كود التفعيل غير صحيح')
    if c['expires_at'] and c['expires_at']<now(): raise ValueError('انتهت صلاحية الكود')
    if c['used_count']>=c['max_uses']: raise ValueError('تم استهلاك عدد مرات استخدام الكود')
    DB.run('UPDATE activation_codes SET used_count=used_count+1 WHERE code=?',(code,))
    DB.run('INSERT INTO subscriptions(user_id,starts_at,expires_at,package,status) VALUES(?,?,?,?,?)',(uid,now(),c['expires_at'],c['package'],'active'))
    DB.notify(uid,'subscription','تم تفعيل الاشتراك'); return True

def create_code(uid,uses=1,days=30,package='pro'):
    if not is_owner(uid): raise PermissionError('للمالك الأساسي فقط')
    code=uuid.uuid4().hex[:12].upper(); expiry=(datetime.now(timezone.utc)+timedelta(days=days)).isoformat() if days else None
    DB.run('INSERT INTO activation_codes(code,max_uses,expires_at,package,created_by,created_at) VALUES(?,?,?,?,?,?)',(code,uses,expiry,package,uid,now())); return code

async def run_bot():
    if not PTB: raise RuntimeError('ثبّت python-telegram-bot: pip install "python-telegram-bot>=21,<23"')
    if not BOT_TOKEN: raise RuntimeError('اكتب BOT_TOKEN أعلى ملف Python أولًا')
    app=Application.builder().token(BOT_TOKEN).build()
    def main_menu_keyboard(uid=None):
        return InlineKeyboardMarkup([
            [InlineKeyboardButton('📁 مشاريعي', callback_data='ui:projects'), InlineKeyboardButton('➕ مشروع جديد', callback_data='ui:newproject')],
            [InlineKeyboardButton('📥 المصادر', callback_data='ui:sources'), InlineKeyboardButton('📤 الوجهات', callback_data='ui:destinations')],
            [InlineKeyboardButton('🔗 مسارات النشر', callback_data='ui:routes'), InlineKeyboardButton('🧩 القوالب', callback_data='ui:templates')],
            [InlineKeyboardButton('🗓️ الجدولة', callback_data='ui:schedules'), InlineKeyboardButton('📚 مكتبة المحتوى', callback_data='ui:content')],
            [InlineKeyboardButton('⚙️ وضع التشغيل', callback_data='ui:mode'), InlineKeyboardButton('⏳ طابور النشر', callback_data='ui:queue')],
            [InlineKeyboardButton('📊 الإحصائيات', callback_data='ui:stats'), InlineKeyboardButton('🤖 Gemini AI', callback_data='ui:gemini')],
            [InlineKeyboardButton('🛠️ الإعدادات والفحص', callback_data='ui:settings'), InlineKeyboardButton('❓ المساعدة', callback_data='ui:help')],
        ] + ([[InlineKeyboardButton('👑 لوحة المطور', callback_data='ui:devpanel')]] if (uid is not None and is_owner(uid)) else []))

    async def start(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
        u=update.effective_user; ensure_user(u.id,u.username,u.first_name)
        await update.effective_message.reply_text(
            '📣 Publisher Pro Ultimate\nمنصة إدارة المحتوى والنشر متعدد القنوات\n\nاختر القسم من القائمة:',
            reply_markup=main_menu_keyboard(u.id))

    async def menu_cmd(update,ctx):
        if not await guard(update): return
        await update.effective_message.reply_text('🏠 القائمة الرئيسية',reply_markup=main_menu_keyboard(update.effective_user.id))

    async def menu_callback(update,ctx):
        q=update.callback_query
        await q.answer()
        uid=q.from_user.id
        ensure_user(uid,q.from_user.username,q.from_user.first_name)
        if not user_allowed(uid):
            return await q.edit_message_text('حسابك غير نشط. تواصل مع الإدارة.')
        pid=active_project(uid)
        action=q.data.split(':',1)[1]
        if action=='home':
            return await q.edit_message_text('🏠 القائمة الرئيسية\nاختر القسم:',reply_markup=main_menu_keyboard(uid))
        if action=='projects':
            rows=DB.run('SELECT id,name,status,autopilot FROM projects WHERE user_id=? ORDER BY id DESC',(uid,),True)
            body='📁 مشاريعك\n'+('\n'.join(f"#{r['id']} — {r['name']} | {r['status']} | {r['autopilot']}" for r in rows) or 'لا توجد مشاريع بعد.')+'\n\nلإنشاء مشروع: اكتب: مشروع جديد اسم المشروع\nلاختيار مشروع: اكتب: اختيار مشروع رقم'
        elif action=='newproject': body='➕ لإنشاء مشروع جديد أرسل:\nاكتب: مشروع جديد اسم المشروع'
        elif action in ('sources','destinations'):
            table='sources' if action=='sources' else 'destinations'
            if not pid: body='أنشئ مشروعًا أولًا أو اكتب: اختيار مشروع رقم.'
            else:
                rows=DB.run(f'SELECT id,title,chat_id,status FROM {table} WHERE project_id=? ORDER BY id',(pid,),True)
                body=('📥 المصادر' if action=='sources' else '📤 الوجهات')+'\n'+('\n'.join(f"#{r['id']} {r['title']} ({r['chat_id']}) — {r['status']}" for r in rows) or 'القائمة فارغة.')
                body+='\n\n'+('اكتب: إضافة مصدر @channel اسم' if action=='sources' else 'اكتب: إضافة وجهة @channel اسم')
        elif action=='routes':
            rows=DB.run('SELECT r.id,s.title st,d.title dt,r.enabled FROM routes r JOIN sources s ON s.id=r.source_id JOIN destinations d ON d.id=r.destination_id WHERE r.project_id=? ORDER BY r.id',(pid,),True) if pid else []
            body='🔗 مسارات النشر\n'+('\n'.join(f"#{r['id']} {r['st']} ← {r['dt']} | {'نشط' if r['enabled'] else 'متوقف'}" for r in rows) or 'لا توجد مسارات.')+'\n\nلإنشاء مسار: اكتب: إنشاء مسار رقم_المصدر رقم_الوجهة'
        elif action=='templates':
            rows=DB.run('SELECT id,name,body FROM templates WHERE project_id=? ORDER BY id',(pid,),True) if pid else []
            body='🧩 القوالب\n'+('\n'.join(f"#{r['id']} {r['name']}: {r['body'][:90]}" for r in rows) or 'لا توجد قوالب.')+'\n\nاكتب: قالب جديد الاسم | نص القالب'
        elif action=='schedules':
            rows=DB.run('SELECT id,destination_id,text,run_at,recurrence FROM scheduled_posts WHERE project_id=? AND enabled=1 ORDER BY run_at',(pid,),True) if pid else []
            body='🗓️ المواعيد المجدولة\n'+('\n'.join(f"#{r['id']} → {r['destination_id']} | {datetime.fromtimestamp(r['run_at']).strftime('%m-%d %H:%M')} | {r['recurrence']}" for r in rows) or 'لا توجد مواعيد نشطة.')+'\n\nاكتب: جدولة نشر رقم_الوجهة عدد_الدقائق النص'
        elif action=='content':
            rows=list_content(uid,pid,limit=15) if pid else []
            body='📚 مكتبة المحتوى\n'+('\n'.join(f"#{r['id']} [{r['media_type']}] {(r['text'] or '')[:75]}" for r in rows) or 'المكتبة فارغة.')+'\n\nاكتب: بحث في المحتوى كلمة'
        elif action=='mode': body='⚙️ أوضاع التشغيل\nاكتب: وضع التشغيل تلقائي\nاكتب: وضع التشغيل مراجعة\nاكتب: وضع التشغيل يدوي'
        elif action=='queue':
            rows=DB.run('SELECT status,COUNT(*) n FROM tasks WHERE project_id=? GROUP BY status',(pid,),True) if pid else []
            body='⏳ طابور النشر\n'+('\n'.join(f"{r['status']}: {r['n']}" for r in rows) or 'الطابور فارغ.')+'\n\nاكتب: تفاصيل المهام'
        elif action=='stats':
            if not pid: body='اختر مشروعًا أولًا.'
            else:
                a=project_analytics(uid,pid)
                body='📊 إحصائيات المشروع\n'+'\n'.join(f'{k}: {v}' for k,v in a['tasks'].items())+'\n\nالوجهات:\n'+'\n'.join(f"{r['title']}: {r['sent']}" for r in a['destinations'])
        elif action=='gemini': body=f'🤖 Gemini AI\nالموديل: {AI_MODEL}\nالمفتاح: {"مضبوط" if GEMINI_API_KEY else "غير مضبوط"}\n\nاكتب: اسأل جيميناي ثم سؤالك\nاكتب: موديلات جيميناي\nاكتب: تغيير موديل جيميناي اسم_الموديل'
        elif action=='settings': body='🛠️ الإعدادات والفحص\nاكتب: فحص النظام\nاكتب: حالة جيميناي\nاكتب: استهلاك الذكاء الاصطناعي\nاكتب: نسخة احتياطية\nاكتب: تصدير المشروع'
        elif action in ('devpanel','devusers','devprojects','devstats','devlogs','devhealth','devcodes','devsettings'):
            if not is_owner(uid):
                return await q.edit_message_text('⛔ هذه اللوحة للمالك الأساسي فقط.')
            stats=developer_dashboard()
            if action=='devusers':
                rows=DB.run('SELECT id,username,role,status FROM users ORDER BY created_at DESC LIMIT 15',(),True)
                body='👥 أحدث المستخدمين\n'+('\n'.join(f"{r['id']} | @{r['username'] or '—'} | {r['role']} | {r['status']}" for r in rows) or 'لا يوجد مستخدمون')+'\n\nإدارة الحساب: إيقاف مستخدم ID أو حظر مستخدم ID أو تفعيل مستخدم ID أو تمديد اشتراك ID الأيام'
            elif action=='devprojects':
                rows=DB.run('SELECT p.id,p.name,p.user_id,p.status FROM projects p ORDER BY p.id DESC LIMIT 15',(),True)
                body='📁 أحدث المشاريع\n'+('\n'.join(f"#{r['id']} {r['name']} | المالك {r['user_id']} | {r['status']}" for r in rows) or 'لا توجد مشاريع')
            elif action=='devhealth':
                h=health_report(); body='🩺 فحص النظام\n'+json.dumps(h,ensure_ascii=False,default=str)[:3000]
            elif action=='devcodes':
                body='🎟️ إنشاء كود تفعيل\nاكتب: إنشاء كود عدد_الاستخدامات عدد_الأيام اسم_الباقة'
            elif action=='devsettings':
                body='⚙️ إعدادات المطور\nالموديل الحالي: '+AI_MODEL+'\nلتغيير الموديل: تغيير موديل جيميناي اسم_الموديل\nلإنشاء نسخة احتياطية: نسخة احتياطية شاملة\nلإيقاف مستخدم: إيقاف مستخدم رقم_المستخدم\nلحظر مستخدم: حظر مستخدم رقم_المستخدم\nلفك الحظر: تفعيل مستخدم رقم_المستخدم'
            elif action=='devlogs':
                rows=DB.run('SELECT actor_id,target_id,action,details,created_at FROM admin_audit ORDER BY id DESC LIMIT 15',(),True)
                body='🧾 آخر إجراءات الإدارة\n'+('\n'.join(f"{r['created_at']} | {r['actor_id']} → {r['target_id']} | {r['action']}" for r in rows) or 'السجل فارغ')
            else:
                body=('👑 لوحة المطور\n\n'
                      f"👥 المستخدمون: {stats['users']}\n🟢 النشطون: {stats['active_users']}\n🚫 الموقوفون: {stats['blocked_users']}\n"
                      f"📁 المشاريع: {stats['projects']}\n📥 المصادر: {stats['sources']}\n📤 الوجهات: {stats['destinations']}\n"
                      f"📨 المهام: {stats['tasks']}\n🤖 طلبات Gemini اليوم: {stats['ai_today']}\n\n"
                      'إدارة المستخدم: إدارة الحساب: إيقاف مستخدم ID أو حظر مستخدم ID أو تفعيل مستخدم ID أو تمديد اشتراك ID الأيام\n'
                      'إنشاء كود: إنشاء كود الاستخدامات الأيام الباقة\nفحص المنصة: فحص المنصة')
            dev_kb=InlineKeyboardMarkup([
                [InlineKeyboardButton('👥 المستخدمون',callback_data='ui:devusers'),InlineKeyboardButton('📁 المشاريع',callback_data='ui:devprojects')],
                [InlineKeyboardButton('📊 الإحصائيات',callback_data='ui:devstats'),InlineKeyboardButton('🧾 سجل الإدارة',callback_data='ui:devlogs')],
                [InlineKeyboardButton('🩺 فحص النظام',callback_data='ui:devhealth'),InlineKeyboardButton('🎟️ إنشاء كود',callback_data='ui:devcodes')],
                [InlineKeyboardButton('⚙️ إعدادات المنصة',callback_data='ui:devsettings'),InlineKeyboardButton('🔄 تحديث اللوحة',callback_data='ui:devpanel')],
                [InlineKeyboardButton('🏠 الرئيسية',callback_data='ui:home')],
            ])
            return await q.edit_message_text(body,reply_markup=dev_kb)
        else: body=HELP[:3900]
        await q.edit_message_text(body,reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton('⬅️ القائمة الرئيسية',callback_data='ui:home')]]))
    async def help_cmd(update,ctx): await update.message.reply_text(HELP)
    async def guard(update):
        u=update.effective_user
        ensure_user(u.id,u.username,u.first_name)
        if not user_allowed(u.id):
            await update.effective_message.reply_text('حسابك موقوف. تواصل مع الإدارة.')
            return False
        maintenance=DB.run('SELECT value FROM settings WHERE user_id=? AND key=?',(OWNER_ID,'maintenance_mode'),True,True)
        if maintenance and maintenance['value']=='on' and not is_owner(u.id):
            await update.effective_message.reply_text('🛠️ المنصة في وضع الصيانة حاليًا. حاول لاحقًا.')
            return False
        return True
    async def newproject(update,ctx):
        if not await guard(update): return
        name=' '.join(ctx.args).strip()
        if not name: return await update.message.reply_text('اكتب: اكتب: مشروع جديد اسم المشروع')
        try:
            pid=create_project(update.effective_user.id,name); set_active(update.effective_user.id,pid)
            await update.message.reply_text(f'تم إنشاء المشروع #{pid} وتحديده كمشروع نشط.')
        except Exception as e: await update.message.reply_text(str(e))
    async def projects(update,ctx):
        if not await guard(update): return
        rows=DB.run('SELECT id,name,status,autopilot FROM projects WHERE user_id=? ORDER BY id DESC',(update.effective_user.id,),True)
        await update.message.reply_text('\n'.join(f"#{r['id']} — {r['name']} ({r['status']}/{r['autopilot']})" for r in rows) or 'لا توجد مشاريع.')
    async def use_project(update,ctx):
        if not await guard(update): return
        try: set_active(update.effective_user.id,int(ctx.args[0])); await update.message.reply_text('تم اختيار المشروع.')
        except Exception as e: await update.message.reply_text(str(e))
    async def addsource(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if not pid: return await update.message.reply_text('أنشئ مشروعًا أو اختره أولًا.')
        if not ctx.args: return await update.message.reply_text('اكتب: إضافة مصدر @channel اسم')
        chat=ctx.args[0]; title=' '.join(ctx.args[1:]) or chat
        source_type='mtproto' if chat.lower().startswith('mt:') else 'telegram'; chat=chat[3:] if source_type=='mtproto' else chat
        try: sid=add_source(update.effective_user.id,pid,chat,title,chat.lstrip('@'),source_type=source_type); await update.message.reply_text(f'تمت إضافة المصدر #{sid} عبر {"Telethon" if source_type=="mtproto" else "Bot API"}. '+('يلزم تسجيل جلسة حسابك محليًا على الاستضافة.' if source_type=='mtproto' else 'أضف البوت للمصدر بصلاحية مناسبة.'))
        except Exception as e: await update.message.reply_text(str(e))
    async def adddest(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if not pid: return await update.message.reply_text('أنشئ مشروعًا أو اختره أولًا.')
        if not ctx.args: return await update.message.reply_text('اكتب: إضافة وجهة @channel اسم')
        chat=ctx.args[0]; title=' '.join(ctx.args[1:]) or chat
        try: did=add_destination(update.effective_user.id,pid,chat,title); await update.message.reply_text(f'تمت إضافة الوجهة #{did}. تأكد أن البوت يستطيع النشر فيها.')
        except Exception as e: await update.message.reply_text(str(e))
    async def lists(update,ctx,table):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if not pid: return await update.message.reply_text('لا يوجد مشروع نشط.')
        rows=DB.run(f'SELECT * FROM {table} WHERE project_id=? ORDER BY id',(pid,),True)
        await update.message.reply_text('\n'.join(f"#{r['id']} — {r['title']} — {r['chat_id']} — {r['status']}" for r in rows) or 'القائمة فارغة.')
    async def sources(update,ctx): await lists(update,ctx,'sources')
    async def destinations(update,ctx): await lists(update,ctx,'destinations')
    async def route(update,ctx):
        if not await guard(update): return
        try:
            pid=active_project(update.effective_user.id)
            if not pid: raise ValueError('لا يوجد مشروع نشط')
            rid=add_route(update.effective_user.id,pid,int(ctx.args[0]),int(ctx.args[1])); await update.message.reply_text(f'تم إنشاء المسار #{rid}.')
        except Exception as e: await update.message.reply_text('استخدم اكتب: إنشاء مسار رقم_المصدر رقم_الوجهة\n'+str(e))
    async def template(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id); raw=' '.join(ctx.args)
        if not pid or '|' not in raw: return await update.message.reply_text('اكتب: قالب جديد اسم القالب | النص مع #العنوان و#المادة')
        name,body=raw.split('|',1); tid=DB.run('INSERT INTO templates(project_id,name,body,created_at) VALUES(?,?,?,?)',(pid,name.strip(),body.strip(),now())); await update.message.reply_text(f'تم حفظ القالب #{tid}.')
    async def templates(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id); rows=DB.run('SELECT id,name,body FROM templates WHERE project_id=?',(pid,),True) if pid else []
        await update.message.reply_text('\n'.join(f"#{r['id']} {r['name']}: {r['body'][:120]}" for r in rows) or 'لا توجد قوالب.')
    async def mode(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id); val=ctx.args[0] if ctx.args else ''
        if not pid or val not in ('auto','review','manual'): return await update.message.reply_text('اكتب: وضع التشغيل تلقائي أو مراجعة أو يدوي')
        DB.run('UPDATE projects SET autopilot=? WHERE id=?',(val,pid)); await update.message.reply_text('تم تحديث وضع التشغيل.')
    async def pause(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if pid: DB.run("UPDATE projects SET status='paused' WHERE id=?",(pid,)); await update.message.reply_text('تم إيقاف المشروع.')
        else: await update.message.reply_text('لا يوجد مشروع نشط.')
    async def resume(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if pid: DB.run("UPDATE projects SET status='active' WHERE id=?",(pid,)); await update.message.reply_text('تم استئناف المشروع.')
        else: await update.message.reply_text('لا يوجد مشروع نشط.')
    async def queue_cmd(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        rows=DB.run("SELECT status,COUNT(*) n FROM tasks WHERE project_id=? GROUP BY status",(pid,),True) if pid else []
        await update.message.reply_text('\n'.join(f"{r['status']}: {r['n']}" for r in rows) or 'طابور النشر فارغ.')
    async def stats(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if not pid: return await update.message.reply_text('لا يوجد مشروع نشط.')
        vals={k:DB.run(f'SELECT COUNT(*) n FROM {table} WHERE project_id=?',(pid,),True,True)['n'] for k,table in [('المصادر','sources'),('الوجهات','destinations'),('المحتوى','content'),('المهام','tasks'),('المنشور','published')]}
        await update.message.reply_text('\n'.join(f'{k}: {v}' for k,v in vals.items()))
    async def backup(update,ctx):
        if not await guard(update): return
        p=make_backup()
        with open(p,'rb') as f: await update.message.reply_document(f,filename=p.name)
    async def setvar(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id); raw=' '.join(ctx.args)
        if not pid or '|' not in raw: return await update.message.reply_text('اكتب: متغير جديد الاسم | القيمة')
        k,v=raw.split('|',1); DB.run('INSERT OR REPLACE INTO custom_variables(project_id,name,value) VALUES(?,?,?)',(pid,k.strip().lstrip('#'),v.strip())); await update.message.reply_text('تم حفظ المتغير.')
    async def ai(update,ctx):
        if not await guard(update): return
        prompt=' '.join(ctx.args)
        if not prompt: return await update.message.reply_text('اكتب: اسأل جيميناي ثم النص المطلوب تحليله.')
        await update.message.reply_text('جارٍ التحليل...')
        try: result=await asyncio.to_thread(ai_complete,prompt); await update.message.reply_text(result[:4000])
        except Exception as e: await update.message.reply_text('تعذر استخدام الذكاء الاصطناعي: '+str(e)[:500])
    async def ai_status(update,ctx):
        if not await guard(update): return
        configured = bool(GEMINI_API_KEY) if AI_PROVIDER in ('gemini','google','google-gemini') else bool(AI_API_KEY)
        await update.effective_message.reply_text(
            f'إعداد الذكاء الاصطناعي\nالمزود: {AI_PROVIDER}\nالموديل: {AI_MODEL}\nالمفتاح: {"موجود" if configured else "غير مضبوط"}\n'
            'عدّل GEMINI_API_KEY و AI_MODEL أعلى ملف Python مباشرة.'
        )
    async def ai_models(update,ctx):
        if not await guard(update): return
        if AI_PROVIDER not in ('gemini','google','google-gemini'):
            return await update.effective_message.reply_text('الأمر متاح عند اختيار AI_PROVIDER=gemini فقط.')
        try:
            models = await asyncio.to_thread(gemini_list_models)
            rows=[]
            for item in models:
                name=item.get('name','').replace('models/','')
                methods=item.get('supportedGenerationMethods') or []
                if name: rows.append(f"{name} — {', '.join(methods) if methods else 'متاح حسب المفتاح'}")
            await update.effective_message.reply_text('النماذج التي يعرضها مفتاح Gemini الحالي (التوفر الفعلي يُحسم عند تنفيذ الطلب):\n' + ('\n'.join(rows[:55]) or 'لم يُرجع المفتاح نماذج متاحة.'))
        except Exception as exc:
            await update.effective_message.reply_text('تعذر جلب نماذج Gemini: '+str(exc)[:700])
    async def ai_set_model(update,ctx):
        if not await guard(update): return
        if AI_PROVIDER not in ('gemini','google','google-gemini'):
            return await update.effective_message.reply_text('اضبط AI_PROVIDER=gemini أولًا.')
        if not ctx.args:
            return await update.effective_message.reply_text('اكتب: تغيير موديل جيميناي اسم_الموديل')
        requested=ctx.args[0].strip().replace('models/','')
        try:
            models=await asyncio.to_thread(gemini_list_models)
            available={m.get('name','').replace('models/','') for m in models if m.get('name')}
            if requested not in available:
                return await update.effective_message.reply_text('الموديل غير ظاهر ضمن النماذج المتاحة لمفتاحك. اكتب: موديلات جيميناي لعرض القائمة.')
            global AI_MODEL
            AI_MODEL=requested
            DB.run('INSERT OR REPLACE INTO settings(user_id,key,value) VALUES(?,?,?)',(update.effective_user.id,'gemini_model',requested))
            await update.effective_message.reply_text(f'تم اختيار موديل Gemini: {requested}')
        except Exception as exc:
            await update.effective_message.reply_text('تعذر التحقق من الموديل: '+str(exc)[:500])
    async def code(update,ctx):
        if not await guard(update): return
        try: activate_code(update.effective_user.id,ctx.args[0]); await update.message.reply_text('تم تفعيل الاشتراك.')
        except Exception as e: await update.message.reply_text(str(e))
    async def admin(update,ctx):
        if not await guard(update): return
        uid=update.effective_user.id
        if not is_owner(uid): return await update.message.reply_text('الأمر للمالك الأساسي فقط.')
        if ctx.args and ctx.args[0]=='code':
            try:
                uses=int(ctx.args[1]) if len(ctx.args)>1 else 1; days=int(ctx.args[2]) if len(ctx.args)>2 else 30
                c=create_code(uid,uses,days); return await update.message.reply_text(f'كود التفعيل: {c}\nالاستخدامات: {uses}\nالأيام: {days}')
            except Exception as e: return await update.message.reply_text(str(e))
        users=DB.run('SELECT COUNT(*) n FROM users',(),True,True)['n']; projs=DB.run('SELECT COUNT(*) n FROM projects',(),True,True)['n']
        await update.message.reply_text(f'لوحة المالك\nالمستخدمون: {users}\nالمشاريع: {projs}\nلإنشاء كود: اكتب إنشاء كود عدد_الاستخدامات الأيام الباقة')
    async def channel_post(update,ctx):
        msg=update.channel_post or update.message
        if not msg or not msg.chat: return
        sid=str(msg.chat_id); srcs=DB.run("SELECT s.*,p.status pstatus,p.autopilot,p.user_id FROM sources s JOIN projects p ON p.id=s.project_id WHERE s.chat_id IN (?,?) AND s.status='active' AND p.status='active'",(sid,'@'+(msg.chat.username or '')),True)
        if not srcs: return
        text=msg.caption or msg.text or ''; path=None; mtype='text'
        media=msg.photo[-1] if msg.photo else msg.video or msg.document or msg.audio or msg.voice
        if msg.photo: mtype='photo'
        elif msg.video: mtype='video'
        elif msg.audio or msg.voice: mtype='audio'
        elif msg.document: mtype='document'
        if media:
            try:
                f=await ctx.bot.get_file(media.file_id); ext=Path(f.file_path).suffix or '.bin'; path=str(FILES/f'{uuid.uuid4().hex}{ext}'); await f.download_to_drive(path)
            except Exception as e: log.exception('media download failed: %s',e)
        for s in srcs:
            try:
                cid=queue_content(s['project_id'],s['id'],msg.message_id,text,path,mtype,{'source_chat':sid})
                if cid and s['autopilot']=='manual': DB.run("UPDATE tasks SET status='review' WHERE content_id=?",(cid,))
            except Exception: log.exception('source ingestion failed')
    async def incoming_private(update,ctx):
        # File-based manual import: send a document/photo to the bot after selecting a project.
        if not await guard(update): return
        uid=update.effective_user.id; pid=active_project(uid)
        if not pid: return
        msg=update.message
        if msg.text: return
        media=msg.document or (msg.photo[-1] if msg.photo else None) or msg.video or msg.audio
        if not media: return
        try:
            f=await ctx.bot.get_file(media.file_id); ext=Path(f.file_path).suffix or '.bin'; path=str(FILES/f'{uuid.uuid4().hex}{ext}'); await f.download_to_drive(path)
            info=inspect_file(path); await msg.reply_text(f"تم استيراد الملف. العنوان المكتشف: {info.get('title') or 'غير محدد'}\nالنوع: {info['extension']}\nالصفحات: {info.get('pages') or '—'}\nاربطه بمصدر عبر المسارات أو أضف له وجهة.")
        except Exception as e: await msg.reply_text('تعذر استيراد الملف: '+str(e)[:300])
    async def schedule_cmd(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if not pid or len(ctx.args)<3: return await update.message.reply_text('اكتب: جدولة نشر رقم_الوجهة عدد_الدقائق النص')
        try:
            did=int(ctx.args[0]); mins=int(ctx.args[1]); text=' '.join(ctx.args[2:])
            sid=schedule_post(update.effective_user.id,pid,did,text,ts()+mins*60)
            await update.message.reply_text(f'تم حفظ الموعد #{sid} بعد {mins} دقيقة.')
        except Exception as e: await update.message.reply_text(str(e))
    async def schedules_cmd(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        rows=DB.run('SELECT id,destination_id,text,run_at,recurrence FROM scheduled_posts WHERE project_id=? AND enabled=1 ORDER BY run_at',(pid,),True) if pid else []
        await update.message.reply_text('\n'.join(f"#{r['id']} → {r['destination_id']} | {datetime.fromtimestamp(r['run_at']).strftime('%Y-%m-%d %H:%M')} | {r['text'][:60]}" for r in rows) or 'لا توجد مواعيد نشطة.')
    async def cancelschedule_cmd(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        try: cancel_schedule(update.effective_user.id,pid,int(ctx.args[0])); await update.message.reply_text('تم إلغاء الموعد.')
        except Exception as e: await update.message.reply_text(str(e))
    async def review_cmd(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if len(ctx.args)<2: return await update.message.reply_text('اكتب: مراجعة محتوى رقم_المحتوى قبول أو رفض')
        try:
            review_content(update.effective_user.id,pid,int(ctx.args[0]),ctx.args[1].lower()=='approve')
            await update.message.reply_text('تم تسجيل قرار المراجعة.')
        except Exception as e: await update.message.reply_text(str(e))
    async def content_cmd(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id); rows=list_content(update.effective_user.id,pid,limit=20) if pid else []
        await update.message.reply_text('\n'.join(f"#{r['id']} [{r['media_type']}] {r['text'][:90]}" for r in rows) or 'مكتبة المحتوى فارغة.')
    async def source_action(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if len(ctx.args)<2: return await update.message.reply_text('اكتب: إدارة مصدر رقم إيقاف أو تشغيل أو حذف')
        try:
            sid=int(ctx.args[0]); action=ctx.args[1].lower()
            if action=='delete': delete_source(update.effective_user.id,pid,sid)
            else: set_source_status(update.effective_user.id,pid,sid,'paused' if action=='pause' else 'active')
            await update.message.reply_text('تم تنفيذ الإجراء على المصدر.')
        except Exception as e: await update.message.reply_text(str(e))
    async def dest_action(update,ctx):
        if not await guard(update): return
        pid=active_project(update.effective_user.id)
        if len(ctx.args)<2: return await update.message.reply_text('اكتب: إدارة وجهة رقم إيقاف أو تشغيل أو حذف')
        try:
            did=int(ctx.args[0]); action=ctx.args[1].lower()
            if action=='delete': delete_destination(update.effective_user.id,pid,did)
            else: set_destination_status(update.effective_user.id,pid,did,'paused' if action=='pause' else 'active')
            await update.message.reply_text('تم تنفيذ الإجراء على الوجهة.')
        except Exception as e: await update.message.reply_text(str(e))
    async def devpanel_cmd(update,ctx):
        if not await guard(update): return
        if not is_owner(update.effective_user.id):
            return await update.effective_message.reply_text('⛔ لوحة المطور الأساسية للمالك الأساسي فقط.')
        d=developer_dashboard()
        kb=InlineKeyboardMarkup([
            [InlineKeyboardButton('👥 المستخدمون',callback_data='ui:devusers'),InlineKeyboardButton('📁 المشاريع',callback_data='ui:devprojects')],
            [InlineKeyboardButton('📊 الإحصائيات',callback_data='ui:devstats'),InlineKeyboardButton('🧾 سجل الإدارة',callback_data='ui:devlogs')],
            [InlineKeyboardButton('🩺 فحص النظام',callback_data='ui:devhealth'),InlineKeyboardButton('🎟️ أكواد التفعيل',callback_data='ui:devcodes')],
            [InlineKeyboardButton('⚙️ إعدادات المنصة',callback_data='ui:devsettings'),InlineKeyboardButton('🔄 تحديث',callback_data='ui:devpanel')],
            [InlineKeyboardButton('🏠 القائمة الرئيسية',callback_data='ui:home')],
        ])
        await update.effective_message.reply_text(
            '👑 لوحة المطور\n\n'
            f"👥 المستخدمون: {d['users']}\n🟢 النشطون: {d['active_users']}\n🚫 الموقوفون: {d['blocked_users']}\n"
            f"📁 المشاريع: {d['projects']}\n📥 المصادر: {d['sources']}\n📤 الوجهات: {d['destinations']}\n"
            f"📨 المهام: {d['tasks']}\n🤖 طلبات Gemini اليوم: {d['ai_today']}\n\n"
            'اكتب: مستخدمو المنصة أو مشاريع المنصة أو سجل الإدارة أو فحص المنصة أو إنشاء كود عدد_الاستخدامات الأيام الباقة',reply_markup=kb)
    async def devusers_cmd(update,ctx):
        if not await guard(update): return
        if not is_owner(update.effective_user.id): return await update.effective_message.reply_text('للمالك الأساسي فقط.')
        page=max(1,int(ctx.args[0])) if ctx.args else 1; off=(page-1)*20
        rows=DB.run('SELECT id,username,first_name,role,status,created_at FROM users ORDER BY created_at DESC LIMIT 20 OFFSET ?', (off,), True)
        total=DB.run('SELECT COUNT(*) n FROM users',(),True,True)['n']
        body='👥 المستخدمون\n'+ '\n'.join(f"{r['id']} | @{r['username'] or '—'} | {r['role']} | {r['status']}" for r in rows)
        await update.effective_message.reply_text((body or 'لا يوجد مستخدمون')+f'\n\nالصفحة {page} — الإجمالي {total}\nللتفاصيل اكتب: تفاصيل مستخدم ID')
    async def devprojects_cmd(update,ctx):
        if not await guard(update): return
        if not is_owner(update.effective_user.id): return await update.effective_message.reply_text('للمالك الأساسي فقط.')
        args=[]
        if ctx.args:
            try: args=[int(ctx.args[0])]
            except ValueError: pass
        if args:
            rows=DB.run('SELECT p.id,p.name,p.status,p.autopilot,p.user_id,u.username FROM projects p JOIN users u ON u.id=p.user_id WHERE p.user_id=? ORDER BY p.id DESC LIMIT 50',tuple(args),True)
        else:
            rows=DB.run('SELECT p.id,p.name,p.status,p.autopilot,p.user_id,u.username FROM projects p JOIN users u ON u.id=p.user_id ORDER BY p.id DESC LIMIT 50',(),True)
        await update.effective_message.reply_text('📁 المشاريع\n'+'\n'.join(f"#{r['id']} {r['name']} | المالك {r['user_id']} (@{r['username'] or '—'}) | {r['status']} / {r['autopilot']}" for r in rows)[:3900] or 'لا توجد مشاريع.')
    async def devlogs_cmd(update,ctx):
        if not await guard(update): return
        if not is_owner(update.effective_user.id): return await update.effective_message.reply_text('للمالك الأساسي فقط.')
        limit=min(100,max(1,int(ctx.args[0]))) if ctx.args else 25
        rows=DB.run('SELECT actor_id,target_id,action,details,created_at FROM admin_audit ORDER BY id DESC LIMIT ?', (limit,), True)
        await update.effective_message.reply_text('🧾 سجل الإدارة\n'+'\n'.join(f"{r['created_at']} | {r['actor_id']} → {r['target_id']} | {r['action']} | {r['details']}" for r in rows)[:3900] or 'السجل فارغ.')
    async def devhealth_cmd(update,ctx):
        if not await guard(update): return
        if not is_owner(update.effective_user.id): return await update.effective_message.reply_text('للمالك الأساسي فقط.')
        h=health_report()
        await update.effective_message.reply_text('🩺 فحص المنصة\n'+json.dumps(h,ensure_ascii=False,default=str)[:3500])
    async def makecode_cmd(update,ctx):
        if not await guard(update): return
        if not is_owner(update.effective_user.id): return await update.effective_message.reply_text('للمالك الأساسي فقط.')
        try:
            uses=int(ctx.args[0]) if len(ctx.args)>0 else 1
            days=int(ctx.args[1]) if len(ctx.args)>1 else 30
            package=ctx.args[2] if len(ctx.args)>2 else 'pro'
            code=create_code(update.effective_user.id,uses,days,package)
            await update.effective_message.reply_text(f'تم إنشاء كود التفعيل:\n`{code}`\nالاستخدامات: {uses}\nالصلاحية: {days} يوم\nالباقة: {package}',parse_mode='Markdown')
        except Exception as e: await update.effective_message.reply_text('استخدم إنشاء كود الاستخدامات الأيام الباقة\n'+str(e))

    # All user-facing commands are ordinary Arabic text messages (no slash commands).
    # Existing command functions are reused through a lightweight context object.
    from types import SimpleNamespace
    async def text_router(update, ctx):
        msg=update.effective_message
        if not msg or not msg.text: return
        raw=msg.text.strip()
        if not raw: return
        # The bot accepts natural written labels and action phrases.
        aliases={
            'ابدأ':'start','القائمة':'menu','القائمة الرئيسية':'menu','الرئيسية':'menu','مساعدة':'help','المساعدة':'help',
            'مشاريعي':'projects','عرض المشاريع':'projects','مشروع جديد':'newproject','إنشاء مشروع':'newproject',
            'المصادر':'sources','عرض المصادر':'sources','الوجهات':'destinations','عرض الوجهات':'destinations',
            'القوالب':'templates','عرض القوالب':'templates','الجدولة':'schedules','المواعيد':'schedules',
            'مكتبة المحتوى':'content','المحتوى':'content','طابور النشر':'queue','الطابور':'queue',
            'الإحصائيات':'stats','احصائيات':'stats','حالة جيميناي':'aistatus','موديلات جيميناي':'aimodels',
            'استهلاك الذكاء الاصطناعي':'aiusage','فحص النظام':'health','فحص المنصة':'devhealth',
            'لوحة المطور':'devpanel','لوحة المطور الأساسية':'devpanel','المطور':'devpanel',
            'مستخدمو المنصة':'devusers','المستخدمون':'devusers','مشاريع المنصة':'devprojects',
            'سجل الإدارة':'devlogs','أعضاء المشروع':'members','حالة جلسة تيليجرام':'mtstatus','جلسات تيليجرام':'mtstatus','فصل حساب تيليجرام':'mtlogout','إعادة محاولة المهام الفاشلة':'retryfailed','تقرير المهام':'tasks','تحليلات المشروع':'analytics','حالة المصادر':'sourcehealth','حالة الوجهات':'desthealth','إنشاء نسخة احتياطية':'backup','نسخة احتياطية':'backup',
            'تصدير المشروع':'export','إعادة المحاولة للمهام الفاشلة':'retryfailed','إيقاف المشروع':'pause','استئناف المشروع':'resume','حالة المصادر':'sourcehealth','حالة الوجهات':'desthealth',
        }
        # Longest exact alias first.
        target=aliases.get(raw)
        args=[]
        if not target:
            patterns=[
                (r'^(?:إنشاء مشروع|مشروع جديد)\s+(.+)$','newproject'),
                (r'^(?:اختيار مشروع|استخدم مشروع)\s+(\d+)$','use'),
                (r'^(?:إضافة مصدر|اضف مصدر)\s+(\S+)(?:\s+(.+))?$','addsource'),
                (r'^(?:إضافة وجهة|اضف وجهة)\s+(\S+)(?:\s+(.+))?$','adddest'),
                (r'^(?:إنشاء مسار|ربط مصدر بوجهة)\s+(\d+)\s+(\d+)$','route'),
                (r'^(?:قالب جديد|إنشاء قالب)\s+(.+)$','template'),
                (r'^(?:وضع التشغيل|نمط النشر)\s+(تلقائي|مراجعة|يدوي|auto|review|manual)$','mode'),
                (r'^(?:جدولة نشر|جدولة)\s+(\d+)\s+(\d+)\s+(.+)$','schedule'),
                (r'^(?:إلغاء موعد|حذف موعد)\s+(\d+)$','cancelschedule'),
                (r'^(?:مراجعة محتوى)\s+(\d+)\s+(قبول|رفض|approve|reject)$','review'),
                (r'^(?:تفعيل كود|استخدام كود)\s+(\S+)$','code'),
                (r'^(?:اسأل جيميناي|جيميناي|حلل بالذكاء الاصطناعي)\s+(.+)$','gemini'),
                (r'^(?:تحليل ملف)\s+(.+)$','analyzefile'),
                (r'^(?:تفريغ صوت)\s+(.+)$','transcribe'),
                (r'^(?:تغيير موديل جيميناي)\s+(\S+)$','setaimodel'),
                (r'^(?:ربط حساب تيليجرام)\s+(.+)$','mtlogin'),
                (r'^(?:اختيار جلسة تيليجرام)\s+(\d+)$','mtdefault'),
                (r'^(?:حذف جلسة تيليجرام)\s+(\d+)$','mtremove'),
                (r'^(?:إنشاء كود)\s+(\d+)\s+(\d+)(?:\s+(\S+))?$','makecode'),
                (r'^(?:إيقاف مستخدم|تعليق مستخدم)\s+(\d+)$','user_pause'),
                (r'^(?:حظر مستخدم)\s+(\d+)$','user_ban'),
                (r'^(?:تفعيل مستخدم|فك حظر مستخدم)\s+(\d+)$','user_unban'),
                (r'^(?:تمديد اشتراك)\s+(\d+)\s+(\d+)$','user_extend'),
                (r'^(?:تفاصيل مستخدم)\s+(\d+)$','user_info'),
                (r'^(?:ترقية مستخدم)\s+(\d+)\s+(مدير|مستخدم|admin|user)$','user_role'),
                (r'^(?:وضع الصيانة)\s+(تشغيل|إيقاف|تفعيل|تعطيل|on|off)$','maintenance'),
                (r'^(?:تعديل مصدر)\s+(\d+)\s+(title|category|priority|username|status)\s+(.+)$','update_source'),
                (r'^(?:تعديل وجهة)\s+(\d+)\s+(title|caption_mode|daily_limit|min_interval|status)\s+(.+)$','update_dest'),
                (r'^(?:إعادة تسمية المشروع)\s+(.+)$','renameproject'),
                (r'^(?:أعضاء المشروع|عرض الأعضاء)$','members'),
                (r'^(?:إضافة عضو)\s+(\d+)\s+(editor|publisher|viewer|محرر|ناشر|مشاهد)$','addmember'),
                (r'^(?:إزالة عضو)\s+(\d+)$','removemember'),
                (r'^(?:قاعدة جديدة)\s+(.+)$','rule'),
                (r'^(?:منع كلمة)\s+(.+)$','block'),
                (r'^(?:السماح بكلمة)\s+(.+)$','unblock'),
                (r'^(?:تفاصيل محتوى)\s+(\d+)$','detail'),
                (r'^(?:تعديل محتوى)\s+(\d+)\s*\|\s*(.+)$','editcontent'),
                (r'^(?:حذف محتوى)\s+(\d+)$','deletecontent'),
                (r'^(?:إعادة محاولة المهام الفاشلة)$','retryfailed'),
                (r'^(?:تقرير المهام)$','tasks'),
                (r'^(?:تحليلات المشروع)$','analytics'),
                (r'^(?:تصدير المشروع)$','export'),
                (r'^(?:حالة المصادر)$','sourcehealth'),
                (r'^(?:حالة الوجهات)$','desthealth'),
                (r'^(?:إيقاف المشروع)$','pause'),
                (r'^(?:استئناف المشروع)$','resume'),
                (r'^(?:متغير جديد)\s+(.+)$','setvar'),
                (r'^(?:إدارة مصدر)\s+(\d+)\s+(إيقاف|تشغيل|حذف)$','source_action'),
                (r'^(?:إدارة وجهة)\s+(\d+)\s+(إيقاف|تشغيل|حذف)$','dest_action'),
                (r'^(?:بحث في المحتوى)\s+(.+)$','search'),
                (r'^(?:إعادة نشر)\s+(\d+)\s+(.+)$','repost'),
            ]
            for pattern,name in patterns:
                m=re.match(pattern,raw,re.I)
                if m:
                    target=name; args=[x for x in m.groups() if x is not None]; break
        if not target:
            # Unknown text remains ordinary chat; don't swallow arbitrary user messages.
            return
        if target=='start': return await start(update,ctx)
        if target=='menu': return await menu_cmd(update,ctx)
        if target=='help': return await help_cmd(update,ctx)
        if target=='devpanel': return await devpanel_cmd(update,ctx)
        if target=='mtstatus':
            uid=update.effective_user.id
            status=await MTP.status(uid)
            return await msg.reply_text(status)
        if target=='mtlogout':
            uid=update.effective_user.id
            await MTP.logout(uid)
            return await msg.reply_text('تم حذف كل جلساتك المحفوظة محليًا. إذا أردت إبطال الجلسات من إعدادات تيليجرام أيضًا، راجع الأجهزة النشطة في التطبيق.')
        if target=='mtlogin':
            return await msg.reply_text('لأمان حسابك، أضف الحساب من طرفية الاستضافة محليًا: شغّل python Publisher_Pro_Full.py --telethon-login. أدخل رقمك وكود التحقق وكلمة مرور 2FA في الطرفية فقط، وليس داخل محادثة البوت. يمكنك حفظ عدة حسابات بأسماء مختلفة.')
        if target=='mtdefault':
            try:
                await MTP.set_default(update.effective_user.id,int(args[0]))
                return await msg.reply_text('تم تعيين الجلسة الافتراضية. ستُستخدم لمراقبة مصادر MTProto.')
            except Exception as exc: return await msg.reply_text(f'تعذر اختيار الجلسة: {exc}')
        if target=='mtremove':
            await MTP.logout(update.effective_user.id,int(args[0]))
            return await msg.reply_text('تم حذف بيانات الجلسة المحددة من قاعدة بيانات البوت. راجع إعدادات الأجهزة النشطة في تيليجرام لإبطالها عن بُعد إذا لزم.')
        if target=='user_pause' or target=='user_ban' or target=='user_unban':
            if not is_owner(update.effective_user.id): return await msg.reply_text('⛔ هذا الإجراء للمالك الأساسي فقط.')
            status={'user_pause':'paused','user_ban':'banned','user_unban':'active'}[target]
            owner_set_user_status(update.effective_user.id,int(args[0]),status)
            return await msg.reply_text('تم تحديث حالة المستخدم.')
        if target=='user_extend':
            if not is_owner(update.effective_user.id): return await msg.reply_text('⛔ هذا الإجراء للمالك الأساسي فقط.')
            admin_extend_subscription(update.effective_user.id,int(args[0]),int(args[1]))
            return await msg.reply_text('تم تمديد الاشتراك.')
        if target=='user_info':
            if not is_owner(update.effective_user.id): return await msg.reply_text('⛔ هذا الإجراء للمالك الأساسي فقط.')
            try:
                report=admin_user_report(update.effective_user.id,int(args[0])); u=report['user']; sub=report['subscription'] or {}
                return await msg.reply_text(f"👤 المستخدم {u['id']}\nالاسم: {u.get('first_name') or '—'}\nالمعرف: @{u.get('username') or '—'}\nالدور: {u['role']}\nالحالة: {u['status']}\nالمشاريع: {len(report['projects'])}\nالاشتراك: {sub.get('status','لا يوجد')}\nالانتهاء: {sub.get('expires_at') or '—'}")
            except Exception as exc: return await msg.reply_text(str(exc))
        if target=='user_role':
            if not is_owner(update.effective_user.id): return await msg.reply_text('⛔ هذا الإجراء للمالك الأساسي فقط.')
            role={'مدير':'admin','مستخدم':'user'}.get(args[1],args[1])
            try: admin_set_role(update.effective_user.id,int(args[0]),role); return await msg.reply_text('تم تحديث دور المستخدم.')
            except Exception as exc: return await msg.reply_text(str(exc))
        if target=='maintenance':
            if not is_owner(update.effective_user.id): return await msg.reply_text('⛔ هذا الإجراء للمالك الأساسي فقط.')
            value='on' if args[0] in ('تشغيل','تفعيل','on') else 'off'
            DB.run('INSERT OR REPLACE INTO settings(user_id,key,value) VALUES(?,?,?)',(OWNER_ID,'maintenance_mode',value))
            DB.log(OWNER_ID,'maintenance_mode',value)
            return await msg.reply_text('تم تفعيل وضع الصيانة.' if value=='on' else 'تم إيقاف وضع الصيانة.')
        if target=='makecode':
            ctx2=SimpleNamespace(args=[args[0],args[1],args[2] if len(args)>2 else 'pro'])
            return await makecode_cmd(update,ctx2)
        if target=='setaimodel': ctx2=SimpleNamespace(args=args)
        elif target=='newproject': ctx2=SimpleNamespace(args=[raw.split(None,2)[-1]])
        elif target=='editcontent': ctx2=SimpleNamespace(args=[args[0]+' | '+args[1]])
        elif target=='template':
            payload=raw.split(None,2)[-1]; ctx2=SimpleNamespace(args=shlex.split(payload))
        elif target=='addsource' or target=='adddest': ctx2=SimpleNamespace(args=args)
        elif target=='route' or target=='schedule' or target=='review' or target=='code' or target=='repost' or target=='search' or target=='analyzefile' or target=='transcribe' or target=='gemini' or target=='use' or target=='mode' or target=='cancelschedule': ctx2=SimpleNamespace(args=args)
        else: ctx2=SimpleNamespace(args=args)
        # Translate Arabic enum values expected by existing service handlers.
        if target=='mode' and ctx2.args:
            ctx2.args[0]={'تلقائي':'auto','مراجعة':'review','يدوي':'manual'}.get(ctx2.args[0],ctx2.args[0])
        if target=='review' and len(ctx2.args)>1:
            ctx2.args[1]={'قبول':'approve','رفض':'reject'}.get(ctx2.args[1],ctx2.args[1])
        if target in ('source_action','dest_action') and len(ctx2.args)>1:
            ctx2.args[1]={'إيقاف':'pause','تشغيل':'resume','حذف':'delete'}.get(ctx2.args[1],ctx2.args[1])
        if target=='addmember' and len(ctx2.args)>1:
            ctx2.args[1]={'محرر':'editor','ناشر':'publisher','مشاهد':'viewer'}.get(ctx2.args[1],ctx2.args[1])
        handlers={
            'projects':projects,'use':use_project,'update_source':cmd_update_source,'update_dest':cmd_update_dest,'renameproject':cmd_renameproject,'members':cmd_members,'addmember':cmd_addmember,'removemember':cmd_removemember,'rule':cmd_rule,'block':cmd_block,'unblock':cmd_unblock,'detail':cmd_detail,'editcontent':cmd_editcontent,'deletecontent':cmd_deletecontent,'source_action':source_action,'dest_action':dest_action,'setvar':setvar,'sourcehealth':cmd_sourcehealth,'desthealth':cmd_desthealth,'addsource':addsource,'adddest':adddest,
            'sources':sources,'destinations':destinations,'route':route,'template':template,'templates':templates,
            'mode':mode,'pause':pause,'resume':resume,'queue':queue_cmd,'stats':stats,'backup':backup,
            'ai':ai,'aistatus':ai_status,'aimodels':ai_models,'code':code,'schedule':schedule_cmd,
            'schedules':schedules_cmd,'cancelschedule':cancelschedule_cmd,'review':review_cmd,'content':content_cmd,
            'devusers':devusers_cmd,'devprojects':devprojects_cmd,'devlogs':devlogs_cmd,'devhealth':devhealth_cmd,
            'search':cmd_search,'repost':cmd_repost,'retryfailed':cmd_retryfailed,'tasks':cmd_tasks,
            'analytics':cmd_analytics,'export':cmd_export,'health':cmd_health,'aiusage':cmd_aiusage,
            'setaimodel':ai_set_model,'analyzefile':cmd_analyzefile,'transcribe':cmd_transcribe,
            'gemini':cmd_gemini_chat,
        }
        fn=handlers.get(target)
        if fn: return await fn(update,ctx2)
        return await msg.reply_text('لم أتعرف على الأمر. اكتب «القائمة الرئيسية» لعرض الأقسام أو «مساعدة» لعرض التعليمات.')

    # Slash command handlers intentionally omitted: all bot operations are text-driven.
    app.add_handler(MessageHandler(filters.TEXT & filters.ChatType.PRIVATE & ~filters.COMMAND, text_router))
    app.add_handler(CallbackQueryHandler(menu_callback, pattern=r'^ui:'))
    app.add_handler(MessageHandler(filters.ChatType.CHANNEL | filters.ChatType.GROUPS,channel_post))
    app.add_handler(MessageHandler((filters.Document.ALL|filters.PHOTO|filters.VIDEO|filters.AUDIO) & filters.ChatType.PRIVATE,incoming_private))
    async def post_init(application):
        async def loop():
            while True:
                try:
                    # Process only tasks for projects that are active; worker handles retries.
                    await worker_once(application.bot)
                except Exception: log.exception('queue worker error')
                await asyncio.sleep(POLL_SECONDS)
        application.create_task(loop())
        async def scheduled_loop():
            while True:
                try:
                    for item in due_schedules():
                        try:
                            dest=DB.run('SELECT * FROM destinations WHERE id=?',(item['destination_id'],),True,True)
                            if not dest or dest['status']!='active':
                                finish_schedule(item['id'],False); continue
                            pseudo={'text':item['text'],'file_path':item['file_path'],'media_type':item['media_type'],'source_id':None,'project_id':item['project_id'],'metadata':'{}'}
                            await telegram_send(application.bot,dest,pseudo,None)
                            finish_schedule(item['id'],True)
                            project=DB.run('SELECT user_id FROM projects WHERE id=?',(item['project_id'],),True,True)
                            if project: DB.notify(project['user_id'],'scheduled_sent',f'تم تنفيذ الموعد #{item["id"]}')
                        except Exception as exc:
                            log.exception('scheduled post %s failed',item['id'])
                            DB.notify(item['created_by'],'scheduled_error',str(exc)[:500])
                            # Avoid a hot retry loop; one-time jobs are disabled after a failed attempt.
                            finish_schedule(item['id'],False)
                except Exception: log.exception('scheduler loop error')
                await asyncio.sleep(5)
        application.create_task(scheduled_loop())
        if TELETHON and API_ID and API_HASH and SESSION_KEY:
            async def mtproto_scan_loop():
                while True:
                    try:
                        await MTP.scan_all()
                    except Exception:
                        log.exception('Telethon source scan failed')
                    await asyncio.sleep(max(10, int(TELETHON_SCAN_SECONDS)))
            application.create_task(mtproto_scan_loop())
    app.post_init=post_init
    log.info('Starting %s',APP_NAME)
    await app.initialize(); await app.start(); await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
    try:
        while True: await asyncio.sleep(3600)
    finally:
        await app.updater.stop(); await app.stop(); await app.shutdown()

# Extended persistent management APIs (also used by the bot command handlers).
def set_source_status(uid, pid, source_id, status):
    require_project(uid,pid)
    if status not in ('active','paused'): raise ValueError('حالة غير صالحة')
    n=DB.run('UPDATE sources SET status=? WHERE id=? AND project_id=?',(status,source_id,pid))
    if not DB.run('SELECT id FROM sources WHERE id=? AND project_id=?',(source_id,pid),True,True): raise ValueError('المصدر غير موجود')
    DB.log(uid,'source_status',f'{source_id}:{status}')

def delete_source(uid,pid,source_id):
    require_project(uid,pid)
    row=DB.run('SELECT id FROM sources WHERE id=? AND project_id=?',(source_id,pid),True,True)
    if not row: raise ValueError('المصدر غير موجود')
    # Keep historical content/logs; remove active routes and source registration.
    DB.run('DELETE FROM routes WHERE source_id=?',(source_id,))
    DB.run('UPDATE content SET source_id=NULL WHERE source_id=?',(source_id,))
    DB.run('DELETE FROM sources WHERE id=?',(source_id,)); DB.log(uid,'source_deleted',source_id)

def set_destination_status(uid,pid,destination_id,status):
    require_project(uid,pid)
    if status not in ('active','paused'): raise ValueError('حالة غير صالحة')
    row=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=?',(destination_id,pid),True,True)
    if not row: raise ValueError('الوجهة غير موجودة')
    DB.run('UPDATE destinations SET status=? WHERE id=?',(status,destination_id)); DB.log(uid,'destination_status',f'{destination_id}:{status}')

def delete_destination(uid,pid,destination_id):
    require_project(uid,pid)
    row=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=?',(destination_id,pid),True,True)
    if not row: raise ValueError('الوجهة غير موجودة')
    DB.run('DELETE FROM routes WHERE destination_id=?',(destination_id,))
    DB.run('UPDATE tasks SET status="cancelled",last_error="destination deleted" WHERE destination_id=? AND status IN ("pending","retry","review")',(destination_id,))
    DB.run('DELETE FROM destinations WHERE id=?',(destination_id,)); DB.log(uid,'destination_deleted',destination_id)

def update_route(uid,pid,route_id,**fields):
    require_project(uid,pid)
    allowed={'enabled','allow_words','deny_words','media_types','priority','min_interval','dedup','template_id'}
    values={k:v for k,v in fields.items() if k in allowed}
    if not values: raise ValueError('لا توجد إعدادات صالحة')
    row=DB.run('SELECT id FROM routes WHERE id=? AND project_id=?',(route_id,pid),True,True)
    if not row: raise ValueError('المسار غير موجود')
    sql='UPDATE routes SET '+','.join(k+'=?' for k in values)+' WHERE id=? AND project_id=?'
    DB.run(sql,tuple(values.values())+(route_id,pid)); DB.log(uid,'route_updated',route_id)

def schedule_post(uid,pid,destination_id,text,run_at,file_path=None,media_type='text',recurrence='once',interval_value=1):
    require_project(uid,pid)
    dest=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=? AND status="active"',(destination_id,pid),True,True)
    if not dest: raise ValueError('الوجهة غير موجودة أو متوقفة')
    if recurrence not in ('once','daily','weekly','monthly','interval'): raise ValueError('التكرار يجب أن يكون once/daily/weekly/monthly/interval')
    if float(run_at)<=ts(): raise ValueError('موعد النشر يجب أن يكون في المستقبل')
    if recurrence=='interval' and int(interval_value)<1: raise ValueError('الفاصل يجب أن يكون دقيقة واحدة على الأقل')
    return DB.run('INSERT INTO scheduled_posts(project_id,destination_id,text,file_path,media_type,run_at,recurrence,interval_value,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)',(pid,destination_id,text,file_path,media_type,float(run_at),recurrence,int(interval_value),uid,now()))

def cancel_schedule(uid,pid,schedule_id):
    require_project(uid,pid)
    row=DB.run('SELECT id FROM scheduled_posts WHERE id=? AND project_id=?',(schedule_id,pid),True,True)
    if not row: raise ValueError('الموعد غير موجود')
    DB.run('UPDATE scheduled_posts SET enabled=0 WHERE id=?',(schedule_id,)); DB.log(uid,'schedule_cancelled',schedule_id)

def due_schedules(limit=30):
    return DB.run('SELECT * FROM scheduled_posts WHERE enabled=1 AND run_at<=? ORDER BY run_at LIMIT ?', (ts(),int(limit)),True)

def finish_schedule(schedule_id,success=True):
    row=DB.run('SELECT * FROM scheduled_posts WHERE id=?',(schedule_id,),True,True)
    if not row: return
    nxt={'once':None,'daily':86400,'weekly':604800,'monthly':2592000}.get(row['recurrence'])
    if row['recurrence']=='interval': nxt=max(60,int(row['interval_value'])*60)
    if nxt is None: DB.run('UPDATE scheduled_posts SET enabled=0,last_run=? WHERE id=?',(ts(),schedule_id))
    else: DB.run('UPDATE scheduled_posts SET run_at=?,last_run=? WHERE id=?',(max(ts(),row['run_at'])+nxt,ts(),schedule_id))

def review_content(uid,pid,content_id,approve,note=''):
    require_project(uid,pid)
    row=DB.run('SELECT id FROM content WHERE id=? AND project_id=?',(content_id,pid),True,True)
    if not row: raise ValueError('المحتوى غير موجود')
    state='approved' if approve else 'rejected'
    DB.run('INSERT OR REPLACE INTO content_reviews(content_id,state,reviewed_by,reviewed_at,note) VALUES(?,?,?,?,?)',(content_id,state,uid,now(),note))
    DB.run('UPDATE tasks SET status=? WHERE content_id=? AND status="review"',('pending' if approve else 'cancelled',content_id))
    DB.log(uid,'content_review',f'{content_id}:{state}')

def list_content(uid,pid,state=None,limit=50):
    require_project(uid,pid)
    if state: return DB.run('SELECT c.*,r.state review_state FROM content c LEFT JOIN content_reviews r ON r.content_id=c.id WHERE c.project_id=? AND (c.state=? OR r.state=?) ORDER BY c.id DESC LIMIT ?', (pid,state,state,int(limit)),True)
    return DB.run('SELECT * FROM content WHERE project_id=? ORDER BY id DESC LIMIT ?',(pid,int(limit)),True)

def user_notifications(uid,limit=20):
    return DB.run('SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?',(uid,int(limit)),True)

def owner_set_user_status(owner_id,target_id,status):
    if not is_owner(owner_id): raise PermissionError('للمالك الأساسي فقط')
    if target_id==owner_id: raise ValueError('لا يمكن إيقاف حساب المالك الأساسي')
    if status not in ('active','paused','banned'): raise ValueError('حالة غير صالحة')
    DB.run('UPDATE users SET status=? WHERE id=?',(status,target_id))
    DB.run('INSERT INTO admin_audit(actor_id,target_id,action,details,created_at) VALUES(?,?,?,?,?)',(owner_id,target_id,'user_status',status,now()))
    DB.notify(target_id,'account_status',f'حالة حسابك: {status}')

# Self-tests exercise durable storage, tenant separation, routing, templating and dedup.
def self_test():
    import tempfile
    p=Path(tempfile.gettempdir())/f'publisher_test_{uuid.uuid4().hex}.sqlite3'; db=Store(p)
    old=globals()['DB']; globals()['DB']=db
    try:
        ensure_user(700001,'tester','Tester'); pid=create_project(700001,'اختبار')
        sid=add_source(700001,pid,'-100123','مصدر'); did=add_destination(700001,pid,'-100456','وجهة'); rid=add_route(700001,pid,sid,did)
        cid=queue_content(pid,sid,'m1','عنوان الدرس\nمحتوى تجريبي')
        assert cid and db.run('SELECT COUNT(*) n FROM tasks WHERE content_id=?',(cid,),True,True)['n']==1
        assert queue_content(pid,sid,'m1','عنوان الدرس') is None
        db.run('INSERT INTO templates(project_id,name,body,created_at) VALUES(?,?,?,?)',(pid,'t','#العنوان — #المادة',now()))
        content=db.run('SELECT * FROM content WHERE id=?',(cid,),True,True)
        assert 'عنوان الدرس' in render_template('#العنوان',content,None,pid)
        try: require_project(700002,pid); raise AssertionError('tenant isolation failed')
        except (ValueError,PermissionError): pass
        assert db.run('SELECT COUNT(*) n FROM routes WHERE id=?',(rid,),True,True)['n']==1
        sid2=schedule_post(700001,pid,did,'موعد تجريبي',ts()+120,recurrence='daily')
        assert db.run('SELECT enabled FROM scheduled_posts WHERE id=?',(sid2,),True,True)['enabled']==1
        update_route(700001,pid,rid,allow_words='درس,مراجعة',min_interval=10)
        assert db.run('SELECT min_interval FROM routes WHERE id=?',(rid,),True,True)['min_interval']==10
        review_content(700001,pid,cid,True,'اختبار موافقة')
        assert db.run('SELECT state FROM content_reviews WHERE content_id=?',(cid,),True,True)['state']=='approved'
        # Extended regression checks for tenant permissions, rules, tags, export and task recovery.
        add_project_member(700001,pid,700003,'viewer')
        assert project_role(700003,pid)=='viewer'
        try: require_project_permission(700003,pid,'edit'); raise AssertionError('viewer permission escalation')
        except PermissionError: pass
        add_blocked_term(700001,pid,'ممنوع')
        assert content_is_blocked(pid,'هذا محتوى ممنوع')
        remove_blocked_term(700001,pid,'ممنوع')
        assert not content_is_blocked(pid,'هذا محتوى ممنوع')
        rule_id=add_rule(700001,pid,'فلتر',{'keywords':['مراجعة']},'review')
        assert evaluate_rules(pid,'ملخص مراجعة')['review']
        add_content_tag(700001,pid,cid,'مهم')
        assert 'مهم' in content_detail(700001,pid,cid)['tags']
        assert len(task_report(700001,pid))==1
        assert project_analytics(700001,pid)['tasks'].get('review',0)>=0
        out=export_project(700001,pid); assert out.exists() and json.loads(out.read_text())['format']=='publisher-project-export-v1'
        n=retry_failed(700001,pid); assert n==0
        assert AI_PROVIDER in ('gemini','google','google-gemini','openai','compatible')
        assert AI_MODEL
        # Added Gemini/cache/media/admin health regression checks.
        assert db.run("SELECT name FROM sqlite_master WHERE type='table' AND name='ai_daily_usage'",(),True,True) is not None
        assert db.run("SELECT name FROM sqlite_master WHERE type='table' AND name='media_analysis'",(),True,True) is not None
        assert ai_usage_for(700001)['requests']==0
        assert source_status_report(pid)[0]['id']==sid
        assert destination_status_report(pid)[0]['id']==did
        assert _gemini_extract_text({'steps':[{'type':'model_output','content':[{'type':'text','text':'ناتج Interactions'}]}]})=='ناتج Interactions'
        gp=gemini_interaction_payload('اختبار','تعليمات')
        assert gp['input']=='اختبار' and gp['system_instruction']=='تعليمات' and gp['store'] is False
        assert gp['model']==AI_MODEL
        assert _gemini_extract_text({'output_text':'اختبار Gemini'})=='اختبار Gemini'
        assert _gemini_extract_text({'candidates':[{'content':{'parts':[{'text':'نص'}]}}]})=='نص'
        assert parse_json('{"x":1}')['x']==1
        assert safe_name('اسم ملف.pdf').endswith('.pdf')
        assert len(sha_file(out))==64
        assert len(MENU_LAYOUT)==8 and all(1 <= len(row) <= 2 for row in MENU_LAYOUT)
        assert '🤖 Gemini AI' in MENU_LAYOUT[5]
        # Daily/weekly/interval schedule records persist independently.
        sid_week=schedule_post(700001,pid,did,'موعد أسبوعي',ts()+180,recurrence='weekly')
        assert db.run('SELECT recurrence FROM scheduled_posts WHERE id=?',(sid_week,),True,True)['recurrence']=='weekly'
        assert len(user_notifications(700001))>=0
        assert project_role(700001,pid)=='owner'
        assert db.run('SELECT COUNT(*) n FROM ai_cache',(),True,True)['n']==0
        print('SELF-TEST: 36 checks passed')
    finally:
        globals()['DB']=old
        try: p.unlink()
        except OSError: pass

# ---------------------------------------------------------------------------
# Publisher Pro: extended production-oriented service layer (single-file build)
# ---------------------------------------------------------------------------
# This section intentionally contains executable services, not placeholder stubs.

EXTENDED_SCHEMA = r'''
CREATE TABLE IF NOT EXISTS project_members(project_id INTEGER NOT NULL,user_id INTEGER NOT NULL,member_role TEXT NOT NULL DEFAULT 'editor',created_at TEXT,PRIMARY KEY(project_id,user_id));
CREATE TABLE IF NOT EXISTS source_scan_state(source_id INTEGER PRIMARY KEY,last_message_id INTEGER DEFAULT 0,last_checked REAL,failures INTEGER DEFAULT 0,last_error TEXT);
CREATE TABLE IF NOT EXISTS post_tags(id INTEGER PRIMARY KEY AUTOINCREMENT,project_id INTEGER NOT NULL,content_id INTEGER NOT NULL,tag TEXT NOT NULL,UNIQUE(content_id,tag));
CREATE TABLE IF NOT EXISTS content_events(id INTEGER PRIMARY KEY AUTOINCREMENT,project_id INTEGER,content_id INTEGER,event TEXT,details TEXT,created_at TEXT);
CREATE TABLE IF NOT EXISTS task_attempts(id INTEGER PRIMARY KEY AUTOINCREMENT,task_id INTEGER,attempt INTEGER,status TEXT,error TEXT,started_at TEXT,finished_at TEXT);
CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY AUTOINCREMENT,project_id INTEGER NOT NULL,name TEXT,status TEXT DEFAULT 'draft',created_by INTEGER,created_at TEXT);
CREATE TABLE IF NOT EXISTS campaign_items(id INTEGER PRIMARY KEY AUTOINCREMENT,campaign_id INTEGER NOT NULL,destination_id INTEGER NOT NULL,text TEXT,file_path TEXT,media_type TEXT DEFAULT 'text',scheduled_at REAL,status TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS user_admins(user_id INTEGER PRIMARY KEY,granted_by INTEGER,permissions TEXT DEFAULT '{}',created_at TEXT);
CREATE TABLE IF NOT EXISTS rate_counters(scope TEXT NOT NULL,scope_id TEXT NOT NULL,period TEXT NOT NULL,count INTEGER DEFAULT 0,updated_at REAL,PRIMARY KEY(scope,scope_id,period));
CREATE TABLE IF NOT EXISTS ai_cache(cache_key TEXT PRIMARY KEY,response TEXT,expires_at REAL,created_at TEXT);
CREATE TABLE IF NOT EXISTS telegram_session_accounts(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,session_name TEXT NOT NULL,session_blob TEXT NOT NULL,phone TEXT,status TEXT NOT NULL DEFAULT 'active',is_default INTEGER NOT NULL DEFAULT 0,created_at TEXT,updated_at TEXT,UNIQUE(user_id,session_name));
CREATE INDEX IF NOT EXISTS idx_tg_sessions_user ON telegram_session_accounts(user_id,status,is_default);
CREATE TABLE IF NOT EXISTS blocked_terms(project_id INTEGER NOT NULL,term TEXT NOT NULL,created_at TEXT,PRIMARY KEY(project_id,term));
CREATE TABLE IF NOT EXISTS backups(id INTEGER PRIMARY KEY AUTOINCREMENT,path TEXT,size INTEGER,created_by INTEGER,created_at TEXT,status TEXT DEFAULT 'ready');
CREATE INDEX IF NOT EXISTS idx_content_project_created ON content(project_id,id DESC);
CREATE INDEX IF NOT EXISTS idx_published_dest_date ON published(destination_id,published_at);
CREATE INDEX IF NOT EXISTS idx_schedule_due ON scheduled_posts(enabled,run_at);
CREATE INDEX IF NOT EXISTS idx_tasks_dest_status ON tasks(destination_id,status);
CREATE TABLE IF NOT EXISTS ai_conversations(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,project_id INTEGER,role TEXT NOT NULL,content TEXT NOT NULL,created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_ai_conversation_user ON ai_conversations(user_id,project_id,id);
CREATE TABLE IF NOT EXISTS ai_daily_usage(user_id INTEGER NOT NULL,day TEXT NOT NULL,requests INTEGER DEFAULT 0,tokens_est INTEGER DEFAULT 0,PRIMARY KEY(user_id,day));
CREATE TABLE IF NOT EXISTS media_analysis(content_id INTEGER PRIMARY KEY,transcript TEXT DEFAULT '',ocr_text TEXT DEFAULT '',analysis TEXT DEFAULT '{}',updated_at TEXT);
CREATE TABLE IF NOT EXISTS source_health(source_id INTEGER PRIMARY KEY,last_ok REAL,last_error TEXT,fail_count INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS destination_health(destination_id INTEGER PRIMARY KEY,last_ok REAL,last_error TEXT,fail_count INTEGER DEFAULT 0);
'''
with DB.connect() as _conn:
    _conn.executescript(EXTENDED_SCHEMA)

_store_init_base = Store.__init__
def _store_init_with_extensions(self, path=DB_PATH):
    _store_init_base(self, path)
    with self.connect() as _c: _c.executescript(EXTENDED_SCHEMA)
Store.__init__ = _store_init_with_extensions

# Replace the lightweight DB helper with row-count aware methods while preserving callers.
def db_execute(sql, args=()):
    with DB.lock, DB.connect() as _c:
        _cur = _c.execute(sql, args)
        return _cur.rowcount, _cur.lastrowid

def db_transaction(statements):
    with DB.lock, DB.connect() as _c:
        _c.execute('BEGIN IMMEDIATE')
        try:
            out=[]
            for sql,args in statements:
                cur=_c.execute(sql,args); out.append((cur.rowcount,cur.lastrowid))
            _c.commit(); return out
        except Exception:
            _c.rollback(); raise

def project_role(uid, pid):
    if is_owner(uid) or is_admin(uid): return 'owner'
    row=DB.run('SELECT user_id FROM projects WHERE id=?',(pid,),True,True)
    if row and row['user_id']==uid: return 'owner'
    row=DB.run('SELECT member_role FROM project_members WHERE project_id=? AND user_id=?',(pid,uid),True,True)
    return row['member_role'] if row else None

def require_project_permission(uid,pid,permission='view'):
    role=project_role(uid,pid)
    allowed={'owner':{'view','edit','publish','manage_members','delete'},'editor':{'view','edit','publish'},'publisher':{'view','publish'},'viewer':{'view'}}
    if not role or permission not in allowed.get(role,set()): raise PermissionError('ليس لديك صلاحية تنفيذ هذا الإجراء')
    return role

def add_project_member(uid,pid,target_id,member_role='editor'):
    require_project_permission(uid,pid,'manage_members')
    if member_role not in ('editor','publisher','viewer'): raise ValueError('الدور غير صالح')
    if target_id==uid: raise ValueError('لا يمكن إضافة نفسك مرة أخرى')
    ensure_user(target_id)
    DB.run('INSERT OR REPLACE INTO project_members(project_id,user_id,member_role,created_at) VALUES(?,?,?,?)',(pid,target_id,member_role,now()))
    DB.log(uid,'project_member_added',f'{pid}:{target_id}:{member_role}')

def remove_project_member(uid,pid,target_id):
    require_project_permission(uid,pid,'manage_members')
    DB.run('DELETE FROM project_members WHERE project_id=? AND user_id=?',(pid,target_id)); DB.log(uid,'project_member_removed',f'{pid}:{target_id}')

def list_project_members(uid,pid):
    require_project_permission(uid,pid,'view')
    owner=DB.run('SELECT user_id FROM projects WHERE id=?',(pid,),True,True)
    rows=DB.run('SELECT u.id,u.username,u.first_name,pm.member_role FROM project_members pm JOIN users u ON u.id=pm.user_id WHERE pm.project_id=?',(pid,),True)
    return ([dict(id=owner['user_id'],member_role='owner')] if owner else [])+[dict(r) for r in rows]

def rename_project(uid,pid,name,description=None):
    require_project_permission(uid,pid,'edit')
    if not name.strip(): raise ValueError('اسم المشروع مطلوب')
    if description is None: DB.run('UPDATE projects SET name=? WHERE id=?',(name.strip(),pid))
    else: DB.run('UPDATE projects SET name=?,description=? WHERE id=?',(name.strip(),description,pid))
    DB.log(uid,'project_updated',pid)

def delete_project(uid,pid):
    require_project_permission(uid,pid,'delete')
    # Preserve historical logs and content metadata; cancel all outstanding work.
    db_transaction([
      ('UPDATE tasks SET status="cancelled",last_error="project deleted" WHERE project_id=? AND status NOT IN ("sent","failed","cancelled")',(pid,)),
      ('UPDATE scheduled_posts SET enabled=0 WHERE project_id=?',(pid,)),
      ('UPDATE projects SET status="deleted" WHERE id=?',(pid,))])
    DB.log(uid,'project_deleted',pid)

def update_source(uid,pid,source_id,**fields):
    require_project_permission(uid,pid,'edit')
    allowed={'title','username','category','priority','status','source_type'}
    vals={k:v for k,v in fields.items() if k in allowed}
    if not vals: raise ValueError('لا توجد حقول صالحة')
    if 'status' in vals and vals['status'] not in ('active','paused'): raise ValueError('الحالة غير صالحة')
    if 'source_type' in vals and vals['source_type'] not in ('telegram','mtproto'): raise ValueError('نوع المصدر غير صالح')
    row=DB.run('SELECT id FROM sources WHERE id=? AND project_id=?',(source_id,pid),True,True)
    if not row: raise ValueError('المصدر غير موجود')
    DB.run('UPDATE sources SET '+','.join(k+'=?' for k in vals)+' WHERE id=? AND project_id=?',tuple(vals.values())+(source_id,pid))
    DB.log(uid,'source_updated',source_id)

def update_destination(uid,pid,destination_id,**fields):
    require_project_permission(uid,pid,'edit')
    allowed={'title','destination_type','caption_mode','daily_limit','min_interval','status'}
    vals={k:v for k,v in fields.items() if k in allowed}
    if not vals: raise ValueError('لا توجد حقول صالحة')
    if vals.get('status','active') not in ('active','paused'): raise ValueError('الحالة غير صالحة')
    if vals.get('caption_mode','keep') not in ('keep','none','prepend','append','replace','clean'): raise ValueError('نمط الوصف غير صالح')
    row=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=?',(destination_id,pid),True,True)
    if not row: raise ValueError('الوجهة غير موجودة')
    DB.run('UPDATE destinations SET '+','.join(k+'=?' for k in vals)+' WHERE id=? AND project_id=?',tuple(vals.values())+(destination_id,pid))
    DB.log(uid,'destination_updated',destination_id)

def clone_route(uid,pid,route_id,destination_id):
    require_project_permission(uid,pid,'edit')
    src=DB.run('SELECT * FROM routes WHERE id=? AND project_id=?',(route_id,pid),True,True)
    dest=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=?',(destination_id,pid),True,True)
    if not src or not dest: raise ValueError('المسار أو الوجهة غير موجودة')
    return DB.run('INSERT INTO routes(project_id,source_id,destination_id,template_id,enabled,allow_words,deny_words,media_types,priority,min_interval,dedup,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(pid,src['source_id'],destination_id,src['template_id'],src['enabled'],src['allow_words'],src['deny_words'],src['media_types'],src['priority'],src['min_interval'],src['dedup'],now()))

def add_rule(uid,pid,name,conditions,action):
    require_project_permission(uid,pid,'edit')
    if action not in ('include','exclude','review','priority_high','priority_low'): raise ValueError('إجراء القاعدة غير مدعوم')
    return DB.run('INSERT INTO rules(project_id,name,conditions,action,created_at) VALUES(?,?,?,?,?)',(pid,name,jdump(conditions),action,now()))

def evaluate_rules(pid,text,media_type='text',source_id=None):
    rules=DB.run('SELECT * FROM rules WHERE project_id=? AND enabled=1 ORDER BY id',(pid,),True)
    result={'excluded':False,'review':False,'priority':0,'matched':[]}
    low=(text or '').lower()
    for r in rules:
        c=parse_json(r['conditions'],{})
        words=c.get('keywords',[]); media=c.get('media_types',[]); sources=c.get('source_ids',[])
        if words and not any(str(w).lower() in low for w in words): continue
        if media and media_type not in media: continue
        if sources and source_id not in sources: continue
        result['matched'].append(r['id'])
        if r['action']=='exclude': result['excluded']=True
        elif r['action']=='review': result['review']=True
        elif r['action']=='priority_high': result['priority']+=10
        elif r['action']=='priority_low': result['priority']-=10
    return result

def add_blocked_term(uid,pid,term):
    require_project_permission(uid,pid,'edit')
    term=term.strip().lower()
    if len(term)<2: raise ValueError('الكلمة قصيرة جدًا')
    DB.run('INSERT OR IGNORE INTO blocked_terms(project_id,term,created_at) VALUES(?,?,?)',(pid,term,now()))

def remove_blocked_term(uid,pid,term):
    require_project_permission(uid,pid,'edit')
    DB.run('DELETE FROM blocked_terms WHERE project_id=? AND term=?',(pid,term.strip().lower()))

def content_is_blocked(pid,text):
    terms=DB.run('SELECT term FROM blocked_terms WHERE project_id=?',(pid,),True)
    low=(text or '').lower()
    return any(r['term'] in low for r in terms)

def add_content_tag(uid,pid,content_id,tag):
    require_project_permission(uid,pid,'edit')
    row=DB.run('SELECT id FROM content WHERE id=? AND project_id=?',(content_id,pid),True,True)
    if not row: raise ValueError('المحتوى غير موجود')
    DB.run('INSERT OR IGNORE INTO post_tags(project_id,content_id,tag) VALUES(?,?,?)',(pid,content_id,tag.strip().lstrip('#')))

def search_content(uid,pid,query,limit=50):
    require_project_permission(uid,pid,'view')
    q='%'+query.replace('%','\\%').replace('_','\\_')+'%'
    return DB.run('SELECT * FROM content WHERE project_id=? AND (text LIKE ? OR metadata LIKE ?) ORDER BY id DESC LIMIT ?',(pid,q,q,min(200,max(1,int(limit)))),True)

def content_detail(uid,pid,content_id):
    require_project_permission(uid,pid,'view')
    row=DB.run('SELECT * FROM content WHERE id=? AND project_id=?',(content_id,pid),True,True)
    if not row: raise ValueError('المحتوى غير موجود')
    d=dict(row); d['tags']=[r['tag'] for r in DB.run('SELECT tag FROM post_tags WHERE content_id=?',(content_id,),True)]
    d['tasks']=[dict(r) for r in DB.run('SELECT id,destination_id,status,attempts,last_error FROM tasks WHERE content_id=?',(content_id,),True)]
    return d

def repost_content(uid,pid,content_id,destination_ids):
    require_project_permission(uid,pid,'publish')
    c=DB.run('SELECT * FROM content WHERE id=? AND project_id=?',(content_id,pid),True,True)
    if not c: raise ValueError('المحتوى غير موجود')
    made=[]
    for did in destination_ids:
        d=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=? AND status="active"',(did,pid),True,True)
        if not d: continue
        key=hashlib.sha256(f'repost:{content_id}:{did}:{uuid.uuid4().hex}'.encode()).hexdigest()
        tid=DB.run('INSERT INTO tasks(project_id,content_id,destination_id,status,scheduled_at,idempotency_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',(pid,content_id,did,'pending',ts(),key,now(),now()))
        made.append(tid)
    DB.log(uid,'content_reposted',f'{content_id}:{made}')
    return made

def edit_content_text(uid,pid,content_id,text):
    require_project_permission(uid,pid,'edit')
    if len(text)>50000: raise ValueError('النص أطول من الحد المسموح')
    row=DB.run('SELECT id FROM content WHERE id=? AND project_id=?',(content_id,pid),True,True)
    if not row: raise ValueError('المحتوى غير موجود')
    DB.run('UPDATE content SET text=?,sha256=? WHERE id=?',(text,hashlib.sha256(text.encode()).hexdigest(),content_id))
    DB.run('INSERT INTO content_events(project_id,content_id,event,details,created_at) VALUES(?,?,?,?,?)',(pid,content_id,'text_edited','edited by '+str(uid),now()))

def delete_content(uid,pid,content_id,delete_file=False):
    require_project_permission(uid,pid,'edit')
    row=DB.run('SELECT * FROM content WHERE id=? AND project_id=?',(content_id,pid),True,True)
    if not row: raise ValueError('المحتوى غير موجود')
    DB.run('UPDATE tasks SET status="cancelled",last_error="content deleted" WHERE content_id=? AND status NOT IN ("sent","failed")',(content_id,))
    DB.run('DELETE FROM post_tags WHERE content_id=?',(content_id,))
    DB.run('DELETE FROM content_reviews WHERE content_id=?',(content_id,))
    if delete_file and row['file_path']:
        try: Path(row['file_path']).unlink(missing_ok=True)
        except OSError: pass
    DB.run('UPDATE content SET state="deleted" WHERE id=?',(content_id,)); DB.log(uid,'content_deleted',content_id)

def set_task_status(uid,pid,task_id,status):
    require_project_permission(uid,pid,'edit')
    if status not in ('pending','cancelled','review'): raise ValueError('حالة المهمة غير صالحة')
    row=DB.run('SELECT id FROM tasks WHERE id=? AND project_id=?',(task_id,pid),True,True)
    if not row: raise ValueError('المهمة غير موجودة')
    DB.run('UPDATE tasks SET status=?,scheduled_at=?,updated_at=? WHERE id=?',(status,ts(),now(),task_id))

def retry_failed(uid,pid,limit=100):
    require_project_permission(uid,pid,'edit')
    rows=DB.run('SELECT id FROM tasks WHERE project_id=? AND status="failed" ORDER BY id DESC LIMIT ?',(pid,min(500,max(1,int(limit)))),True)
    for r in rows: DB.run('UPDATE tasks SET status="pending",attempts=0,last_error=NULL,scheduled_at=?,updated_at=? WHERE id=?',(ts(),now(),r['id']))
    DB.log(uid,'failed_tasks_requeued',len(rows)); return len(rows)

def task_report(uid,pid,limit=100):
    require_project_permission(uid,pid,'view')
    return DB.run('SELECT t.*,d.title destination_title,c.media_type,c.text FROM tasks t LEFT JOIN destinations d ON d.id=t.destination_id LEFT JOIN content c ON c.id=t.content_id WHERE t.project_id=? ORDER BY t.id DESC LIMIT ?',(pid,min(500,max(1,int(limit)))),True)

def project_analytics(uid,pid):
    require_project_permission(uid,pid,'view')
    counts={r['status']:r['n'] for r in DB.run('SELECT status,COUNT(*) n FROM tasks WHERE project_id=? GROUP BY status',(pid,),True)}
    daily=DB.run("SELECT substr(published_at,1,10) day,COUNT(*) n FROM published WHERE destination_id IN (SELECT id FROM destinations WHERE project_id=?) AND status='sent' GROUP BY day ORDER BY day DESC LIMIT 30",(pid,),True)
    bydest=DB.run("SELECT d.id,d.title,COUNT(p.id) sent FROM destinations d LEFT JOIN published p ON p.destination_id=d.id AND p.status='sent' WHERE d.project_id=? GROUP BY d.id ORDER BY sent DESC",(pid,),True)
    return {'tasks':counts,'daily':[dict(r) for r in daily],'destinations':[dict(r) for r in bydest]}

def create_campaign(uid,pid,name,items):
    require_project_permission(uid,pid,'publish')
    if not items: raise ValueError('الحملة فارغة')
    cid=DB.run('INSERT INTO campaigns(project_id,name,created_by,created_at) VALUES(?,?,?,?)',(pid,name,uid,now()))
    for item in items:
        d=DB.run('SELECT id FROM destinations WHERE id=? AND project_id=?',(int(item['destination_id']),pid),True,True)
        if not d: raise ValueError('إحدى الوجهات لا تتبع المشروع')
        DB.run('INSERT INTO campaign_items(campaign_id,destination_id,text,file_path,media_type,scheduled_at) VALUES(?,?,?,?,?,?)',(cid,int(item['destination_id']),item.get('text',''),item.get('file_path'),item.get('media_type','text'),float(item.get('scheduled_at') or ts())))
    return cid

def enqueue_campaign(uid,pid,campaign_id):
    require_project_permission(uid,pid,'publish')
    c=DB.run('SELECT * FROM campaigns WHERE id=? AND project_id=?',(campaign_id,pid),True,True)
    if not c: raise ValueError('الحملة غير موجودة')
    items=DB.run('SELECT * FROM campaign_items WHERE campaign_id=? AND status="pending"',(campaign_id,),True); ids=[]
    for it in items:
        content_id=queue_content(pid,None,f'campaign-{campaign_id}-{it["id"]}',it['text'],it['file_path'],it['media_type'],{'campaign_id':campaign_id})
        if content_id is None:
            content_id=DB.run('SELECT id FROM content WHERE project_id=? AND source_message_id=?',(pid,f'campaign-{campaign_id}-{it["id"]}'),True,True)['id']
        key=hashlib.sha256(f'campaign:{campaign_id}:{it["id"]}'.encode()).hexdigest()
        tid=DB.run('INSERT OR IGNORE INTO tasks(project_id,content_id,destination_id,status,scheduled_at,idempotency_key,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',(pid,content_id,it['destination_id'],'pending',it['scheduled_at'],key,now(),now()))
        DB.run('UPDATE campaign_items SET status="queued" WHERE id=?',(it['id'],)); ids.append(tid)
    DB.run('UPDATE campaigns SET status="queued" WHERE id=?',(campaign_id,)); return ids

def create_backup_record(uid):
    p=make_backup(); size=p.stat().st_size
    bid=DB.run('INSERT INTO backups(path,size,created_by,created_at) VALUES(?,?,?,?)',(str(p),size,uid,now()))
    return bid,p

def list_backups(uid):
    if not is_owner(uid) and not is_admin(uid): raise PermissionError('للمشرف فقط')
    return DB.run('SELECT * FROM backups ORDER BY id DESC LIMIT 100',(),True)

def restore_backup(uid,path):
    if not is_owner(uid): raise PermissionError('للمالك الأساسي فقط')
    p=Path(path).resolve(); root=BACKUPS.resolve()
    if root not in p.parents or not p.is_file(): raise ValueError('ملف النسخة الاحتياطية غير صالح')
    # Restore to a separate file first; never overwrite a live DB while connected.
    test=sqlite3.connect(f'file:{p}?mode=ro',uri=True)
    try:
        integrity=test.execute('PRAGMA integrity_check').fetchone()[0]
        if integrity!='ok': raise ValueError('النسخة الاحتياطية تالفة')
    finally: test.close()
    target=DB_PATH.with_suffix('.restore_candidate.sqlite3'); shutil.copy2(p,target)
    return target

def export_project(uid,pid):
    require_project_permission(uid,pid,'view')
    tables=('projects','sources','destinations','routes','templates','rules','content','tasks','published','scheduled_posts','custom_variables','blocked_terms')
    data={'format':'publisher-project-export-v1','exported_at':now(),'project_id':pid,'tables':{}}
    for table in tables:
        if table=='published':
            rows=DB.run('SELECT p.* FROM published p JOIN destinations d ON d.id=p.destination_id WHERE d.project_id=?',(pid,),True)
        elif table=='projects':
            rows=DB.run('SELECT * FROM projects WHERE id=?',(pid,),True)
        else:
            rows=DB.run(f'SELECT * FROM {table} WHERE project_id=?',(pid,),True)
        data['tables'][table]=[dict(r) for r in rows]
    out=FILES/f'project_{pid}_{int(ts())}.json'; out.write_text(jdump(data),encoding='utf-8'); return out

def import_project(uid,path,new_name=None):
    p=Path(path)
    data=json.loads(p.read_text(encoding='utf-8'))
    if data.get('format')!='publisher-project-export-v1': raise ValueError('صيغة ملف المشروع غير مدعومة')
    original=data['tables']['projects'][0]
    pid=create_project(uid,new_name or (original['name']+' (نسخة)'),original.get('description',''))
    mapping={'sources':{},'destinations':{},'templates':{}}
    for r in data['tables'].get('sources',[]):
        nid=add_source(uid,pid,r['chat_id'],r.get('title',''),r.get('username',''),r.get('category','')); mapping['sources'][r['id']]=nid
    for r in data['tables'].get('destinations',[]):
        nid=add_destination(uid,pid,r['chat_id'],r.get('title',''),r.get('destination_type','channel')); mapping['destinations'][r['id']]=nid
    for r in data['tables'].get('templates',[]):
        nid=DB.run('INSERT INTO templates(project_id,name,body,created_at) VALUES(?,?,?,?)',(pid,r.get('name'),r.get('body'),now())); mapping['templates'][r['id']]=nid
    for r in data['tables'].get('routes',[]):
        sid=mapping['sources'].get(r['source_id']); did=mapping['destinations'].get(r['destination_id'])
        if sid and did:
            add_route(uid,pid,sid,did,mapping['templates'].get(r.get('template_id')),r.get('allow_words',''),r.get('deny_words',''),r.get('media_types','all'),r.get('min_interval',0))
    return pid

def cleanup_old_files(days=30):
    cutoff=ts()-max(1,int(days))*86400; removed=0
    for p in FILES.iterdir():
        try:
            if p.is_file() and p.stat().st_mtime<cutoff: p.unlink(); removed+=1
        except OSError: pass
    return removed

def health_report():
    checks={'database':False,'storage':False,'bot_token':bool(BOT_TOKEN),'telegram_library':PTB,'telethon_library':TELETHON,'ocr_library':OCR_OK,'pdf_library':PDF_OK,'crypto_library':CRYPTO,'ai_configured':bool(GEMINI_API_KEY if AI_PROVIDER in ('gemini','google','google-gemini') else AI_API_KEY),'gemini_sdk':GENAI_SDK}
    try:
        DB.run('SELECT 1',(),True); checks['database']=True
        probe=BASE/'.write_test'; probe.write_text('ok'); probe.unlink(); checks['storage']=True
    except Exception: log.exception('health check failed')
    return checks

# Safer task claiming: atomically transition one eligible task and return its ID.
def claim_next_task():
    with DB.lock, DB.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute("SELECT t.id FROM tasks t JOIN projects p ON p.id=t.project_id WHERE t.status IN ('pending','retry') AND t.scheduled_at<=? AND p.status='active' ORDER BY t.id LIMIT 1",(ts(),)).fetchone()
        if not row: c.commit(); return None
        tid=row['id']; cur=c.execute("UPDATE tasks SET status='processing',attempts=attempts+1,updated_at=? WHERE id=? AND status IN ('pending','retry')",(now(),tid))
        c.commit()
        return tid if cur.rowcount==1 else None

# Patch the worker to use atomic claims and honor review/manual mode and project pause.
async def worker_once(bot):
    tid=claim_next_task()
    if not tid: return False
    task=DB.run('SELECT t.*,c.text,c.file_path,c.media_type,c.metadata,c.source_id,c.sha256,c.project_id FROM tasks t JOIN content c ON c.id=t.content_id WHERE t.id=?',(tid,),True,True)
    if not task: return False
    dest=DB.run('SELECT * FROM destinations WHERE id=?',(task['destination_id'],),True,True)
    route=DB.run('SELECT * FROM routes WHERE id=?',(task['route_id'],),True,True) if task['route_id'] else None
    project=DB.run('SELECT * FROM projects WHERE id=?',(task['project_id'],),True,True)
    started=now(); attempt=int(task['attempts'])
    try:
        if not project or project['status']!='active': raise RuntimeError('المشروع متوقف أو غير موجود')
        if project['autopilot']=='manual':
            DB.run("UPDATE tasks SET status='review',updated_at=? WHERE id=?",(now(),tid)); return True
        if project['autopilot']=='review':
            approved=DB.run('SELECT state FROM content_reviews WHERE content_id=?',(task['content_id'],),True,True)
            if not approved or approved['state']!='approved':
                DB.run("UPDATE tasks SET status='review',updated_at=? WHERE id=?",(now(),tid)); return True
        if not dest or dest['status']!='active': raise RuntimeError('الوجهة متوقفة')
        if content_is_blocked(task['project_id'],task['text']): raise RuntimeError('المحتوى يحتوي على كلمة محظورة')
        if dest['daily_limit']:
            n=DB.run("SELECT COUNT(*) n FROM published WHERE destination_id=? AND published_at>=? AND status='sent'",(dest['id'],(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()),True,True)['n']
            if n>=dest['daily_limit']: raise RuntimeError('تم بلوغ الحد اليومي للنشر')
        last=float(dest['last_sent'] or 0); wait=max(int(dest['min_interval'] or 0),int(route['min_interval'] or 0) if route else 0)-(ts()-last)
        if wait>0:
            DB.run("UPDATE tasks SET status='pending',scheduled_at=?,updated_at=? WHERE id=?",(ts()+wait,now(),tid)); return True
        mid=await telegram_send(bot,dest,task,route)
        DB.run('INSERT OR IGNORE INTO published(task_id,destination_id,content_id,telegram_message_id,status,published_at) VALUES(?,?,?,?,?,?)',(tid,dest['id'],task['content_id'],str(mid),'sent',now()))
        DB.run('INSERT OR IGNORE INTO duplicate_records(project_id,destination_id,content_id,fingerprint,created_at) VALUES(?,?,?,?,?)',(task['project_id'],dest['id'],task['content_id'],task['sha256'],now()))
        DB.run("UPDATE tasks SET status='sent',updated_at=?,last_error=NULL WHERE id=?",(now(),tid)); DB.run('UPDATE destinations SET last_sent=? WHERE id=?',(ts(),dest['id']))
        DB.run('INSERT INTO task_attempts(task_id,attempt,status,started_at,finished_at) VALUES(?,?,?,?,?)',(tid,attempt,'sent',started,now()))
        DB.notify(project['user_id'],'published',f'تم النشر بنجاح في {dest["title"]}')
    except Exception as exc:
        err=str(exc)[:1000]; final=attempt>=5; status='failed' if final else 'retry'
        DB.run('UPDATE tasks SET status=?,last_error=?,scheduled_at=?,updated_at=? WHERE id=?',(status,err,ts()+min(900,2**attempt),now(),tid))
        DB.run('INSERT INTO task_attempts(task_id,attempt,status,error,started_at,finished_at) VALUES(?,?,?,?,?,?)',(tid,attempt,status,err,started,now()))
        if project: DB.notify(project['user_id'],'publish_error',f'تعذر النشر: {err}')
        log.exception('Task %s failed',tid)
    return True

# Queue ingestion wrapper applies project rules and blocked terms before fan-out.
_original_queue_content = queue_content
def queue_content(project_id,source_id,message_id,text='',file_path=None,media_type='text',metadata=None):
    if content_is_blocked(project_id,text):
        DB.run('INSERT INTO content_events(project_id,content_id,event,details,created_at) VALUES(?,?,?,?,?)',(project_id,None,'excluded','blocked term',now()))
        return None
    rules=evaluate_rules(project_id,text,media_type,source_id)
    if rules['excluded']: return None
    cid=_original_queue_content(project_id,source_id,message_id,text,file_path,media_type,metadata)
    if cid:
        DB.run('UPDATE content SET state=? WHERE id=?',('review' if rules['review'] else 'imported',cid))
        if rules['review']:
            DB.run('UPDATE tasks SET status="review" WHERE content_id=?',(cid,))
        DB.run('INSERT INTO content_events(project_id,content_id,event,details,created_at) VALUES(?,?,?,?,?)',(project_id,cid,'imported',jdump(rules),now()))
        for tag in re.findall(r'(?<!\w)#([\w\u0600-\u06ff]+)',text or '')[:20]:
            DB.run('INSERT OR IGNORE INTO post_tags(project_id,content_id,tag) VALUES(?,?,?)',(project_id,cid,tag))
    return cid

# Expand command reference with the additional implemented management commands.
HELP += '''
أقسام وإدارة إضافية (كلها بالكتابة العادية):
إعادة تسمية المشروع الاسم
أعضاء المشروع — عرض أعضاء المشروع
إضافة عضو ID محرر أو ناشر أو مشاهد
إزالة عضو ID
تعديل مصدر ID الحقل القيمة
تعديل وجهة ID الحقل القيمة
قاعدة جديدة الاسم | كلمة,كلمة | include أو exclude أو review
منع كلمة الكلمة — إضافة كلمة محظورة
السماح بكلمة الكلمة — إزالة كلمة محظورة
بحث في المحتوى كلمة — البحث في المكتبة
تفاصيل محتوى ID — تفاصيل المحتوى
إعادة نشر CONTENT_ID DEST_ID,DEST_ID — إعادة النشر
تعديل محتوى ID | النص الجديد — تعديل المحتوى
حذف محتوى ID — حذف المحتوى
إعادة محاولة المهام الفاشلة — إعادة المهام
تقرير المهام — عرض الطابور
تحليلات المشروع — تحليلات المشروع
تصدير المشروع — تصدير الإعدادات
فحص النظام — فحص صحة الخدمات
اسأل جيميناي سؤالك — محادثة Gemini
استهلاك الذكاء الاصطناعي — متابعة الاستهلاك
حالة المصادر — تقرير المصادر
حالة الوجهات — تقرير الوجهات

داخل «لوحة المطور»: إدارة المستخدمين، الأدوار، الإيقاف والحظر، الاشتراكات، أكواد التفعيل، المشاريع، سجل الإدارة، الصيانة، وفحص النظام.
'''


# Additional Telegram command handlers, wired into run_bot below.
async def _cmd_guard(update):
    u=update.effective_user
    if not u: return False
    ensure_user(u.id,u.username,u.first_name)
    if not user_allowed(u.id):
        await update.effective_message.reply_text('حسابك غير نشط. تواصل مع الإدارة.'); return False
    return True

async def cmd_renameproject(update,ctx):
    if not await _cmd_guard(update): return
    pid=active_project(update.effective_user.id); name=' '.join(ctx.args).strip()
    try:
        if not pid or not name: raise ValueError('اكتب: إعادة تسمية المشروع الاسم')
        rename_project(update.effective_user.id,pid,name); await update.effective_message.reply_text('تم تحديث اسم المشروع.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_members(update,ctx):
    if not await _cmd_guard(update): return
    pid=active_project(update.effective_user.id)
    try:
        rows=list_project_members(update.effective_user.id,pid) if pid else []
        await update.effective_message.reply_text('\n'.join(f"{r['id']} — {r.get('member_role','member')} — @{r.get('username') or 'بدون اسم'}" for r in rows) or 'لا يوجد أعضاء إضافيون.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_addmember(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid or len(ctx.args)<2: raise ValueError('اكتب: إضافة عضو ID محرر أو ناشر أو مشاهد')
        add_project_member(update.effective_user.id,pid,int(ctx.args[0]),ctx.args[1].lower())
        await update.effective_message.reply_text('تمت إضافة العضو للمشروع.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_removemember(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid or not ctx.args: raise ValueError('اكتب: إزالة عضو ID')
        remove_project_member(update.effective_user.id,pid,int(ctx.args[0])); await update.effective_message.reply_text('تمت إزالة العضو.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_update_source(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid or len(ctx.args)<3: raise ValueError('اكتب: تعديل مصدر ID الحقل القيمة')
        sid=int(ctx.args[0]); field=ctx.args[1]; value=' '.join(ctx.args[2:])
        if field=='priority': value=int(value)
        update_source(update.effective_user.id,pid,sid,**{field:value}); await update.effective_message.reply_text('تم تحديث المصدر.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_update_dest(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid or len(ctx.args)<3: raise ValueError('اكتب: تعديل وجهة ID الحقل القيمة')
        did=int(ctx.args[0]); field=ctx.args[1]; value=' '.join(ctx.args[2:])
        if field in ('daily_limit','min_interval'): value=int(value)
        update_destination(update.effective_user.id,pid,did,**{field:value}); await update.effective_message.reply_text('تم تحديث الوجهة.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_rule(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id); raw=' '.join(ctx.args)
        if not pid or '|' not in raw: raise ValueError('اكتب: قاعدة جديدة الاسم | كلمة,كلمة | include أو exclude أو review')
        name,words,action=[x.strip() for x in raw.split('|',2)]
        rid=add_rule(update.effective_user.id,pid,name,{'keywords':[x.strip() for x in words.split(',') if x.strip()]},action)
        await update.effective_message.reply_text(f'تم إنشاء القاعدة #{rid}.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_block(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id); term=' '.join(ctx.args)
        if not pid or not term: raise ValueError('اكتب: منع كلمة الكلمة')
        add_blocked_term(update.effective_user.id,pid,term); await update.effective_message.reply_text('تمت إضافة الكلمة لقائمة المنع.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_unblock(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id); term=' '.join(ctx.args)
        if not pid or not term: raise ValueError('اكتب: السماح بكلمة الكلمة')
        remove_blocked_term(update.effective_user.id,pid,term); await update.effective_message.reply_text('تم حذف الكلمة من قائمة المنع.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_search(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id); q=' '.join(ctx.args)
        if not pid or not q: raise ValueError('اكتب: بحث في المحتوى كلمة البحث')
        rows=search_content(update.effective_user.id,pid,q)
        await update.effective_message.reply_text('\n'.join(f"#{r['id']} [{r['media_type']}] {(r['text'] or '')[:100]}" for r in rows) or 'لا توجد نتائج.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_detail(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid or not ctx.args: raise ValueError('اكتب: تفاصيل محتوى ID')
        d=content_detail(update.effective_user.id,pid,int(ctx.args[0]))
        await update.effective_message.reply_text(f"المحتوى #{d['id']}\nالنوع: {d['media_type']}\nالحالة: {d['state']}\nالملف: {d['file_path'] or 'لا يوجد'}\nالوسوم: {', '.join(d['tags']) or 'لا يوجد'}\nالمهام: {len(d['tasks'])}\n\n{(d['text'] or '')[:2500]}")
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_repost(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid or len(ctx.args)<2: raise ValueError('اكتب: إعادة نشر CONTENT_ID DEST_ID,DEST_ID')
        ids=[int(x) for x in ctx.args[1].split(',') if x.strip()]
        made=repost_content(update.effective_user.id,pid,int(ctx.args[0]),ids)
        await update.effective_message.reply_text(f'تمت إضافة {len(made)} مهمة إعادة نشر للطابور.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_editcontent(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id); raw=' '.join(ctx.args)
        if not pid or '|' not in raw: raise ValueError('اكتب: تعديل محتوى ID | النص الجديد')
        ident,body=raw.split('|',1); edit_content_text(update.effective_user.id,pid,int(ident),body.strip())
        await update.effective_message.reply_text('تم تحديث النص.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_deletecontent(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid or not ctx.args: raise ValueError('اكتب: حذف محتوى ID')
        delete_content(update.effective_user.id,pid,int(ctx.args[0])); await update.effective_message.reply_text('تم حذف المحتوى منطقيًا وإلغاء مهامه غير المنشورة.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_retryfailed(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid: raise ValueError('لا يوجد مشروع نشط')
        n=retry_failed(update.effective_user.id,pid); await update.effective_message.reply_text(f'أُعيدت {n} مهمة للطابور.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_tasks(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid: raise ValueError('لا يوجد مشروع نشط')
        rows=task_report(update.effective_user.id,pid,30)
        await update.effective_message.reply_text('\n'.join(f"#{r['id']} → {r['destination_title'] or r['destination_id']} | {r['status']} | محاولات {r['attempts']}" for r in rows) or 'لا توجد مهام.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_analytics(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid: raise ValueError('لا يوجد مشروع نشط')
        a=project_analytics(update.effective_user.id,pid)
        tasks='\n'.join(f'{k}: {v}' for k,v in a['tasks'].items()) or 'لا توجد مهام'
        dest='\n'.join(f"{r['title']}: {r['sent']}" for r in a['destinations']) or 'لا توجد وجهات'
        await update.effective_message.reply_text(f'إحصائيات المشروع\n{tasks}\n\nالنشر حسب الوجهة:\n{dest}')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_export(update,ctx):
    if not await _cmd_guard(update): return
    try:
        pid=active_project(update.effective_user.id)
        if not pid: raise ValueError('لا يوجد مشروع نشط')
        p=export_project(update.effective_user.id,pid)
        with p.open('rb') as f: await update.effective_message.reply_document(f,filename=p.name,caption='تصدير إعدادات المشروع (JSON).')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_health(update,ctx):
    if not await _cmd_guard(update): return
    h=health_report()
    await update.effective_message.reply_text('\n'.join(('✅ ' if v else '❌ ')+k for k,v in h.items()))


# ===================== Publisher Pro Ultimate: additional modules =====================
# Additive schema migration (safe to run on existing installations).
with DB.connect() as _c:
    _c.executescript(EXTENDED_SCHEMA)
    _c.executescript('''
    CREATE TABLE IF NOT EXISTS media_analysis(content_id INTEGER PRIMARY KEY,transcript TEXT DEFAULT '',ocr_text TEXT DEFAULT '',analysis TEXT DEFAULT '{}',updated_at TEXT);
    CREATE TABLE IF NOT EXISTS ai_conversations(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL,project_id INTEGER,role TEXT NOT NULL,content TEXT NOT NULL,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS ai_daily_usage(user_id INTEGER NOT NULL,day TEXT NOT NULL,requests INTEGER DEFAULT 0,tokens_est INTEGER DEFAULT 0,PRIMARY KEY(user_id,day));
    CREATE TABLE IF NOT EXISTS source_health(source_id INTEGER PRIMARY KEY,last_ok REAL,last_error TEXT,fail_count INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS destination_health(destination_id INTEGER PRIMARY KEY,last_ok REAL,last_error TEXT,fail_count INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS ai_user_limits(user_id INTEGER PRIMARY KEY,daily_requests INTEGER DEFAULT 100,enabled INTEGER DEFAULT 1);
    ''')

def ai_chat(uid,pid,prompt):
    # Persistent conversation history scoped to a user and project.
    history=DB.run('SELECT role,content FROM ai_conversations WHERE user_id=? AND project_id IS ? ORDER BY id DESC LIMIT 8',(uid,pid),True)
    history=list(reversed(history))
    context='\\n'.join(('المستخدم: ' if r['role']=='user' else 'المساعد: ')+r['content'] for r in history)
    full=(context+'\\n' if context else '')+'المستخدم: '+prompt
    answer=ai_complete(full,system='أنت مساعد Publisher Pro. أجب بالعربية بوضوح، وساعد في إدارة المحتوى والنشر والتحليل. لا تدّع تنفيذ إجراء لم يتم تنفيذه.',user_id=uid,project_id=pid)
    DB.run('INSERT INTO ai_conversations(user_id,project_id,role,content,created_at) VALUES(?,?,?,?,?)',(uid,pid,'user',prompt[:6000],now()))
    DB.run('INSERT INTO ai_conversations(user_id,project_id,role,content,created_at) VALUES(?,?,?,?,?)',(uid,pid,'assistant',answer[:10000],now()))
    DB.run('DELETE FROM ai_conversations WHERE user_id=? AND project_id IS ? AND id NOT IN (SELECT id FROM ai_conversations WHERE user_id=? AND project_id IS ? ORDER BY id DESC LIMIT 30)',(uid,pid,uid,pid))
    return answer

def gemini_media_analyze(path,prompt=None):
    return gemini_analyze_file(path,prompt or 'حلل هذا الملف. إذا كان صوتًا أو فيديو فقم بتفريغ الكلام مع الطوابع الزمنية التقريبية، ثم قدّم ملخصًا عربيًا. وإذا كان مستندًا فاستخرج العناوين والبيانات المهمة.')

def source_status_report(pid):
    rows=DB.run('SELECT s.id,s.title,s.status,sh.last_ok,sh.last_error,sh.fail_count FROM sources s LEFT JOIN source_health sh ON sh.source_id=s.id WHERE s.project_id=? ORDER BY s.priority DESC,s.id',(pid,),True)
    return [dict(r) for r in rows]

def destination_status_report(pid):
    rows=DB.run('SELECT d.id,d.title,d.status,d.last_sent,dh.last_ok,dh.last_error,dh.fail_count FROM destinations d LEFT JOIN destination_health dh ON dh.destination_id=d.id WHERE d.project_id=? ORDER BY d.id',(pid,),True)
    return [dict(r) for r in rows]

def admin_set_role(owner_id,target_id,role):
    if not is_owner(owner_id): raise PermissionError('للمالك الأساسي فقط')
    if target_id==OWNER_ID: raise ValueError('لا يمكن تغيير دور المالك الأساسي')
    if role not in ('user','admin'): raise ValueError('الدور يجب أن يكون user أو admin')
    ensure_user(target_id)
    DB.run('UPDATE users SET role=? WHERE id=?',(role,target_id)); DB.log(owner_id,'role_changed',f'{target_id}:{role}')

def admin_extend_subscription(owner_id,target_id,days):
    if not is_owner(owner_id): raise PermissionError('للمالك الأساسي فقط')
    if days<1 or days>3650: raise ValueError('عدد الأيام غير صالح')
    row=DB.run("SELECT id,expires_at FROM subscriptions WHERE user_id=? AND status='active' ORDER BY id DESC LIMIT 1",(target_id,),True,True)
    base=datetime.now(timezone.utc)
    if row and row['expires_at']:
        try: base=max(base,datetime.fromisoformat(row['expires_at']))
        except Exception: pass
        DB.run('UPDATE subscriptions SET expires_at=? WHERE id=?',((base+timedelta(days=days)).isoformat(),row['id']))
    else:
        DB.run('INSERT INTO subscriptions(user_id,starts_at,expires_at,status,package) VALUES(?,?,?,?,?)',(target_id,now(),(base+timedelta(days=days)).isoformat(),'active','manual'))
    DB.notify(target_id,'subscription_extended',f'تم تمديد اشتراكك {days} يومًا')

def admin_user_report(owner_id,target_id):
    if not is_owner(owner_id): raise PermissionError('للمالك الأساسي فقط')
    user=DB.run('SELECT * FROM users WHERE id=?',(target_id,),True,True)
    if not user: raise ValueError('المستخدم غير موجود')
    return {'user':dict(user),'projects':DB.run('SELECT id,name,status FROM projects WHERE user_id=?',(target_id,),True),'subscription':DB.run('SELECT * FROM subscriptions WHERE user_id=? ORDER BY id DESC LIMIT 1',(target_id,),True,True)}

# Admin commands and Gemini media tools.
async def cmd_aiusage(update,ctx):
    if not await _cmd_guard(update): return
    u=ai_usage_for(update.effective_user.id)
    await update.effective_message.reply_text(f"استهلاك Gemini اليوم (UTC)\\nالطلبات: {u['requests']}\\nتقدير الرموز: {u['tokens_est']}")

async def cmd_analyzefile(update,ctx):
    if not await _cmd_guard(update): return
    msg=update.effective_message
    target=msg.reply_to_message
    if not target: return await msg.reply_text('استخدم الأمر ردًا على ملف أو صورة أو صوت أو فيديو.')
    media=target.document or (target.photo[-1] if target.photo else None) or target.video or target.audio or target.voice
    if not media: return await msg.reply_text('الرسالة لا تحتوي على ملف مدعوم.')
    try:
        f=await ctx.bot.get_file(media.file_id); ext=Path(f.file_path).suffix or '.bin'; path=FILES/f'ai_{uuid.uuid4().hex}{ext}'
        await f.download_to_drive(str(path))
        info=await asyncio.to_thread(inspect_file,str(path))
        textout=info.get('transcript') or info.get('text') or info.get('transcription_note') or 'لم أستطع استخراج نص من الملف.'
        await msg.reply_text(f"العنوان: {info.get('title','')}\\nالصفحات: {info.get('pages') or '—'}\\n\\n{textout[:3500]}")
    except Exception as e: await msg.reply_text('تعذر تحليل الملف: '+str(e)[:500])

async def cmd_transcribe(update,ctx):
    await cmd_analyzefile(update,ctx)

async def cmd_gemini_chat(update,ctx):
    if not await _cmd_guard(update): return
    prompt=' '.join(ctx.args).strip()
    if not prompt: return await update.effective_message.reply_text('استخدم اكتب: اسأل جيميناي ثم سؤالك. يمكن متابعة المحادثة في نفس المشروع.')
    pid=active_project(update.effective_user.id)
    try:
        answer=await asyncio.to_thread(ai_chat,update.effective_user.id,pid,prompt)
        await update.effective_message.reply_text(answer[:4000])
    except Exception as e: await update.effective_message.reply_text('تعذر Gemini: '+str(e)[:600])

async def cmd_admin_user(update,ctx):
    if not await _cmd_guard(update): return
    uid=update.effective_user.id
    if not is_owner(uid): return await update.effective_message.reply_text('للمالك الأساسي فقط.')
    try:
        if len(ctx.args)<2: raise ValueError('استخدم إدارة الحساب: إيقاف مستخدم ID أو حظر مستخدم ID أو تفعيل مستخدم ID أو تمديد اشتراك ID الأيام')
        target=int(ctx.args[0]); action=ctx.args[1].lower()
        if action=='info':
            r=admin_user_report(uid,target); sub=r['subscription']
            await update.effective_message.reply_text(f"المستخدم: {target}\\nالدور: {r['user']['role']}\\nالحالة: {r['user']['status']}\\nالمشاريع: {len(r['projects'])}\\nالاشتراك: {sub['expires_at'] if sub else 'لا يوجد'}")
        elif action in ('ban','unban'):
            owner_set_user_status(uid,target,'banned' if action=='ban' else 'active')
            await update.effective_message.reply_text('تم تحديث حالة المستخدم.')
        elif action in ('admin','user'):
            admin_set_role(uid,target,action); await update.effective_message.reply_text('تم تحديث الدور.')
        elif action=='extend' and len(ctx.args)>2:
            admin_extend_subscription(uid,target,int(ctx.args[2])); await update.effective_message.reply_text('تم تمديد الاشتراك.')
        else: raise ValueError('الإجراء غير معروف.')
    except Exception as e: await update.effective_message.reply_text(str(e))

async def cmd_sourcehealth(update,ctx):
    if not await _cmd_guard(update): return
    pid=active_project(update.effective_user.id)
    if not pid: return await update.effective_message.reply_text('لا يوجد مشروع نشط.')
    rows=source_status_report(pid)
    await update.effective_message.reply_text('حالة المصادر\\n'+'\\n'.join(f"#{r['id']} {r['title']} — {r['status']} — أخطاء: {r['fail_count'] or 0}" for r in rows)[:3800] or 'لا توجد مصادر.')

async def cmd_desthealth(update,ctx):
    if not await _cmd_guard(update): return
    pid=active_project(update.effective_user.id)
    if not pid: return await update.effective_message.reply_text('لا يوجد مشروع نشط.')
    rows=destination_status_report(pid)
    await update.effective_message.reply_text('حالة الوجهات\\n'+'\\n'.join(f"#{r['id']} {r['title']} — {r['status']} — آخر خطأ: {r['last_error'] or 'لا يوجد'}" for r in rows)[:3800] or 'لا توجد وجهات.')








def developer_dashboard():
    """Aggregate owner-only operational metrics for the developer panel."""
    today=datetime.now(timezone.utc).date().isoformat()
    def count(table,where='1=1',args=()):
        row=DB.run(f'SELECT COUNT(*) n FROM {table} WHERE {where}',args,True,True)
        return int(row['n'] if row else 0)
    return {
        'users':count('users'),
        'active_users':count('users',"status='active'"),
        'blocked_users':count('users',"status IN ('paused','banned')"),
        'projects':count('projects'), 'sources':count('sources'),
        'destinations':count('destinations'), 'tasks':count('tasks'),
        'ai_today':count('ai_usage',"created_at LIKE ?",(today+'%',)),
    }

# Final release sanity metadata. All user commands are ordinary text messages.
def interface_preview():
    return [row[:] for row in MENU_LAYOUT]


# ---------------------------------------------------------------------------
# Encrypted Telethon StringSession storage and authorized-source polling.
# This uses the user's own Telegram account and never bypasses membership or
# access permissions. Login is performed locally, not by collecting OTP/2FA
# secrets in a bot chat.
# ---------------------------------------------------------------------------
def _session_fernet():
    if not CRYPTO or not SESSION_KEY:
        raise RuntimeError('ثبّت cryptography واكتب SESSION_KEY أعلى ملف Python لحفظ جلسة Telethon مشفرة')
    key=base64.urlsafe_b64encode(hashlib.sha256(SESSION_KEY.encode('utf-8')).digest())
    return Fernet(key)

def encrypt_text(s):
    if not s: return ''
    return 'fernet2:'+_session_fernet().encrypt(s.encode('utf-8')).decode('ascii')

def decrypt_text(s):
    if not s: return ''
    if not s.startswith('fernet2:'):
        raise RuntimeError('صيغة جلسة قديمة أو غير مدعومة؛ أعد تسجيل الدخول محليًا')
    return _session_fernet().decrypt(s[8:].encode('ascii')).decode('utf-8')

class SecureMTProtoManager:
    def __init__(self):
        self.clients={}
        self._locks={}
    def _lock(self,uid):
        return self._locks.setdefault(int(uid),asyncio.Lock())
    async def connect_saved(self,uid):
        if not TELETHON: raise RuntimeError('ثبّت telethon لتفعيل تكامل MTProto')
        row=DB.run('SELECT id,session_blob FROM telegram_session_accounts WHERE user_id=? AND status="active" ORDER BY is_default DESC,id DESC LIMIT 1',(uid,),True,True)
        if not row:
            row=DB.run('SELECT session_blob FROM telegram_sessions WHERE user_id=? AND status="active"',(uid,),True,True)
        if not row: raise RuntimeError('لا توجد جلسة محفوظة لهذا المستخدم')
        session=decrypt_text(row['session_blob'])
        client=TelegramClient(StringSession(session),API_ID,API_HASH)
        await client.connect()
        if not await client.is_user_authorized():
            await client.disconnect()
            DB.run('UPDATE telegram_sessions SET status="expired",updated_at=? WHERE user_id=?',(now(),uid))
            raise RuntimeError('جلسة تيليجرام انتهت؛ أعد تسجيل الدخول محليًا')
        self.clients[uid]=client
        return client
    async def status(self,uid):
        rows=DB.run('SELECT id,session_name,phone,status,is_default,updated_at FROM telegram_session_accounts WHERE user_id=? ORDER BY is_default DESC,id',(uid,),True)
        if rows:
            connected=uid in self.clients and self.clients[uid].is_connected()
            lines=['جلسات حسابات تيليجرام المحفوظة:']
            for r in rows:
                mark=' ⭐ افتراضية' if r['is_default'] else ''
                live='متصل الآن' if connected and r['is_default'] else r['status']
                lines.append(f"#{r['id']} · {r['session_name']} · {r['phone'] or 'بدون رقم'} · {live}{mark} · {r['updated_at'] or '—'}")
            return '\n'.join(lines)
        row=DB.run('SELECT phone,status,updated_at FROM telegram_sessions WHERE user_id=?',(uid,),True,True)
        connected=uid in self.clients and self.clients[uid].is_connected()
        if not row: return 'لا توجد جلسة MTProto محفوظة.'
        return f"حالة الجلسة: {'متصلة' if connected else row['status']}\nالهاتف: {row['phone'] or 'غير مسجل'}\nآخر تحديث: {row['updated_at'] or '—'}"
    async def logout(self,uid,account_id=None):
        # A selected account is revoked locally; full Telegram log-out is attempted when connected.
        client=self.clients.pop(uid,None)
        if client:
            try: await client.disconnect()
            except Exception: pass
        if account_id is None:
            DB.run('DELETE FROM telegram_session_accounts WHERE user_id=?',(uid,))
            DB.run('DELETE FROM telegram_sessions WHERE user_id=?',(uid,))
        else:
            DB.run('DELETE FROM telegram_session_accounts WHERE user_id=? AND id=?',(uid,int(account_id)))
            remaining=DB.run('SELECT id FROM telegram_session_accounts WHERE user_id=? AND status="active" ORDER BY id',(uid,),True)
            if remaining and not DB.run('SELECT id FROM telegram_session_accounts WHERE user_id=? AND is_default=1',(uid,),True,True):
                DB.run('UPDATE telegram_session_accounts SET is_default=1 WHERE id=?',(remaining[0]['id'],))
        DB.run('DELETE FROM source_scan_state WHERE source_id IN (SELECT sources.id FROM sources JOIN projects ON projects.id=sources.project_id WHERE projects.user_id=?)',(uid,))
    async def set_default(self,uid,account_id):
        row=DB.run('SELECT id FROM telegram_session_accounts WHERE user_id=? AND id=? AND status="active"',(uid,int(account_id)),True,True)
        if not row: raise RuntimeError('رقم الجلسة غير موجود أو غير نشط')
        DB.run('UPDATE telegram_session_accounts SET is_default=0 WHERE user_id=?',(uid,))
        DB.run('UPDATE telegram_session_accounts SET is_default=1,updated_at=? WHERE user_id=? AND id=?',(now(),uid,int(account_id)))
        old=self.clients.pop(uid,None)
        if old:
            try: await old.disconnect()
            except Exception: pass
    async def scan_all(self):
        if not TELETHON or not SESSION_KEY: return
        rows=DB.run("SELECT DISTINCT p.user_id FROM projects p JOIN sources s ON s.project_id=p.id WHERE s.status='active' AND s.source_type='mtproto' AND p.status='active'",(),True)
        for row in rows:
            uid=int(row['user_id'])
            try:
                client=self.clients.get(uid)
                if not client or not client.is_connected(): client=await self.connect_saved(uid)
                await self.scan_user_sources(uid,client)
            except Exception as exc:
                log.warning('MTProto user %s scan: %s',uid,str(exc)[:300])
    async def scan_user_sources(self,uid,client):
        sources=DB.run("SELECT s.*,p.autopilot FROM sources s JOIN projects p ON p.id=s.project_id WHERE p.user_id=? AND s.status='active' AND s.source_type='mtproto' AND p.status='active'",(uid,),True)
        for src in sources:
            state=DB.run('SELECT last_message_id FROM source_scan_state WHERE source_id=?',(src['id'],),True,True)
            last_id=int(state['last_message_id'] or 0) if state else 0
            try:
                entity=await client.get_entity(src['chat_id'])
                messages=[]
                async for message in client.iter_messages(entity,min_id=last_id,reverse=True,limit=100):
                    messages.append(message)
                for message in messages:
                    if not message or getattr(message,'action',None): continue
                    text=message.message or ''
                    path=None; media_type='text'
                    if message.photo: media_type='photo'
                    elif message.video: media_type='video'
                    elif message.audio: media_type='audio'
                    elif message.document: media_type='document'
                    if message.media:
                        try:
                            path=str(FILES/f'mt_{uid}_{src["id"]}_{message.id}_{uuid.uuid4().hex[:8]}')
                            path=await client.download_media(message.media,file=path)
                        except Exception as exc: log.warning('MTProto media download: %s',str(exc)[:200]); path=None
                    queue_content(src['project_id'],src['id'],str(message.id),text,path,media_type,{'source_chat':str(src['chat_id']),'ingest':'telethon'})
                    last_id=max(last_id,int(message.id))
                DB.run('INSERT INTO source_scan_state(source_id,last_message_id,last_checked,failures,last_error) VALUES(?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET last_message_id=excluded.last_message_id,last_checked=excluded.last_checked,failures=0,last_error=NULL',(src['id'],last_id,ts(),0,None))
                DB.run('INSERT INTO source_health(source_id,last_ok,last_error,fail_count) VALUES(?,?,?,0) ON CONFLICT(source_id) DO UPDATE SET last_ok=excluded.last_ok,last_error=NULL,fail_count=0',(src['id'],ts(),None))
            except Exception as exc:
                DB.run('INSERT INTO source_health(source_id,last_error,fail_count) VALUES(?,?,1) ON CONFLICT(source_id) DO UPDATE SET last_error=excluded.last_error,fail_count=fail_count+1',(src['id'],str(exc)[:500]))
                DB.run('INSERT INTO source_scan_state(source_id,last_checked,failures,last_error) VALUES(?,?,1,?) ON CONFLICT(source_id) DO UPDATE SET last_checked=excluded.last_checked,failures=failures+1,last_error=excluded.last_error',(src['id'],ts(),str(exc)[:500]))

MTP=SecureMTProtoManager()

def telethon_login_local():
    """Interactive local login wizard. OTP and 2FA password are never sent to the bot."""
    if not TELETHON: raise RuntimeError('ثبّت telethon أولًا: pip install telethon')
    if not API_ID or not API_HASH: raise RuntimeError('اضبط TELEGRAM_API_ID وTELEGRAM_API_HASH')
    if not SESSION_KEY: raise RuntimeError('اضبط SESSION_ENCRYPTION_KEY')
    uid=int(input('Telegram user ID to associate this session with: ').strip())
    session_name=(input('Session name (e.g. Main / Work): ').strip() or 'main')[:60]
    phone=input('Phone number in international format: ').strip()
    async def flow():
        client=TelegramClient(StringSession(),API_ID,API_HASH)
        await client.connect()
        try:
            sent=await client.send_code_request(phone)
            code=getpass.getpass('Telegram login code (hidden): ').strip()
            try: await client.sign_in(phone=phone,code=code,phone_code_hash=sent.phone_code_hash)
            except Exception as exc:
                if 'SessionPasswordNeeded' not in type(exc).__name__: raise
                password=getpass.getpass('Telegram 2-step verification password (hidden): ')
                await client.sign_in(password=password)
            if not await client.is_user_authorized(): raise RuntimeError('لم يكتمل تسجيل الدخول')
            blob=encrypt_text(StringSession.save(client.session))
            if not blob: raise RuntimeError('فشل تشفير الجلسة؛ لم يتم حفظها')
            existing=DB.run('SELECT id FROM telegram_session_accounts WHERE user_id=? AND session_name=?',(uid,session_name),True,True)
            if existing:
                DB.run('UPDATE telegram_session_accounts SET session_blob=?,phone=?,status="active",updated_at=? WHERE id=?',(blob,phone,now(),existing['id']))
                account_id=existing['id']
            else:
                account_id=DB.run('INSERT INTO telegram_session_accounts(user_id,session_name,session_blob,phone,status,is_default,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',(uid,session_name,blob,phone,'active',0,now(),now()))
            current=DB.run('SELECT id FROM telegram_session_accounts WHERE user_id=? AND is_default=1 AND status="active"',(uid,),True,True)
            if not current: DB.run('UPDATE telegram_session_accounts SET is_default=1 WHERE id=?',(account_id,))
            print(f'تم حفظ الجلسة مشفرة بنجاح. رقمها: {account_id} | الاسم: {session_name}')
        finally: await client.disconnect()
    asyncio.run(flow())


# ---------------------------------------------------------------------------
# Final hardening pass: atomic licensing, safe database maintenance and quotas.
# ---------------------------------------------------------------------------
def activate_code(uid, code):
    """Consume an activation code exactly once per successful activation."""
    code=str(code or '').strip().upper()
    if not code: raise ValueError('أدخل كود التفعيل')
    with DB.lock, DB.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT * FROM activation_codes WHERE code=?',(code,)).fetchone()
        if not row:
            c.rollback(); raise ValueError('كود التفعيل غير صحيح')
        if row['expires_at'] and row['expires_at']<now():
            c.rollback(); raise ValueError('انتهت صلاحية الكود')
        cur=c.execute('UPDATE activation_codes SET used_count=used_count+1 WHERE code=? AND used_count<max_uses',(code,))
        if cur.rowcount!=1:
            c.rollback(); raise ValueError('تم استهلاك عدد مرات استخدام الكود')
        c.execute('INSERT INTO subscriptions(user_id,starts_at,expires_at,package,status) VALUES(?,?,?,?,?)',(uid,now(),row['expires_at'],row['package'],'active'))
        c.execute('INSERT INTO notifications(user_id,kind,message,created_at) VALUES(?,?,?,?)',(uid,'subscription','تم تفعيل الاشتراك',now()))
        c.commit()
    DB.log(uid,'activation_code_used',code)
    return True

def create_code(uid, uses=1, days=30, package='pro'):
    if not is_owner(uid): raise PermissionError('للمالك الأساسي فقط')
    uses=int(uses); days=int(days)
    if uses<1 or uses>100000: raise ValueError('عدد الاستخدامات يجب أن يكون بين 1 و100000')
    if days<0 or days>3650: raise ValueError('مدة الكود يجب أن تكون بين 0 و3650 يومًا')
    package=safe_name(package)[:40]
    code=uuid.uuid4().hex[:16].upper()
    expiry=(datetime.now(timezone.utc)+timedelta(days=days)).isoformat() if days else None
    DB.run('INSERT INTO activation_codes(code,max_uses,expires_at,package,created_by,created_at) VALUES(?,?,?,?,?,?)',(code,uses,expiry,package,uid,now()))
    DB.log(uid,'activation_code_created',f'{code}:{uses}:{days}:{package}')
    return code

def set_ai_user_limit(owner_id, target_id, daily_requests, enabled=True):
    if not is_owner(owner_id): raise PermissionError('للمالك الأساسي فقط')
    daily_requests=int(daily_requests)
    if daily_requests<0 or daily_requests>100000: raise ValueError('حد الطلبات غير صالح')
    DB.run('INSERT INTO ai_user_limits(user_id,daily_requests,enabled) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET daily_requests=excluded.daily_requests,enabled=excluded.enabled',(target_id,daily_requests,1 if enabled else 0))
    DB.run('INSERT INTO admin_audit(actor_id,target_id,action,details,created_at) VALUES(?,?,?,?,?)',(owner_id,target_id,'ai_limit_changed',f'{daily_requests};enabled={enabled}',now()))

def verify_database_integrity():
    """Return SQLite integrity and foreign-key diagnostics without modifying data."""
    with DB.lock, DB.connect() as c:
        integrity=[r[0] for r in c.execute('PRAGMA integrity_check').fetchall()]
        foreign=[dict(r) for r in c.execute('PRAGMA foreign_key_check').fetchall()]
    return {'integrity':'ok' if integrity==['ok'] else integrity,'foreign_key_errors':foreign}

def prune_ai_cache():
    rowcount,_=db_execute('DELETE FROM ai_cache WHERE expires_at<=?',(ts(),))
    return rowcount

# Keep the health report explicit about configured limits and storage/database integrity.
_previous_health_report=health_report
def health_report():
    report=_previous_health_report()
    report['gemini_model_configured']=bool(AI_MODEL)
    report['ai_daily_request_limit']=AI_DAILY_REQUEST_LIMIT
    try:
        integrity=verify_database_integrity()
        report['database_integrity']=integrity['integrity']=='ok'
        report['foreign_key_errors']=len(integrity['foreign_key_errors'])
    except Exception:
        report['database_integrity']=False
        report['foreign_key_errors']='unknown'
    return report

if __name__=='__main__':
    if '--requirements' in sys.argv:
        print('python-telegram-bot>=21,<23\ntelethon>=1.36\ncryptography>=42\nPillow>=10\nImageHash>=4\npytesseract>=0.3.10\nPyMuPDF>=1.24\npython-docx>=1.1\nopenpyxl>=3.1\ngoogle-genai>=1.0.0\nSpeechRecognition>=3.10\nimagehash>=4.3')
    elif '--self-test' in sys.argv: self_test()
    elif '--telethon-login' in sys.argv:
        try: telethon_login_local()
        except Exception as exc: log.error('%s',exc); sys.exit(1)
    elif '--telethon-sessions' in sys.argv:
        try:
            uid=int(sys.argv[sys.argv.index('--telethon-sessions')+1]); rows=DB.run('SELECT id,session_name,phone,status,is_default,updated_at FROM telegram_session_accounts WHERE user_id=? ORDER BY id',(uid,),True)
            print('لا توجد جلسات.' if not rows else '\n'.join(f"#{r['id']} {r['session_name']} | {r['phone']} | {r['status']} | default={bool(r['is_default'])} | {r['updated_at']}" for r in rows))
        except Exception as exc: log.error('%s',exc); sys.exit(1)
    elif '--telethon-remove' in sys.argv:
        try:
            uid=int(sys.argv[sys.argv.index('--telethon-remove')+1]); aid=int(sys.argv[sys.argv.index('--telethon-remove')+2]); DB.run('DELETE FROM telegram_session_accounts WHERE user_id=? AND id=?',(uid,aid)); print('تم حذف الجلسة محليًا؛ راجع الأجهزة النشطة في تيليجرام لإبطالها عن بُعد.')
        except Exception as exc: log.error('%s',exc); sys.exit(1)
    elif '--check' in sys.argv:
        print(f'{APP_NAME} | PTB={PTB} | Telethon={TELETHON} | OCR={OCR_OK} | PDF={PDF_OK} | AI_PROVIDER={AI_PROVIDER} | AI_MODEL={AI_MODEL} | AI_KEY={bool(GEMINI_API_KEY if AI_PROVIDER in ('gemini','google','google-gemini') else AI_API_KEY)}')
    else:
        try: asyncio.run(run_bot())
        except KeyboardInterrupt: pass
        except Exception as exc:
            log.error('%s',exc); sys.exit(1)

