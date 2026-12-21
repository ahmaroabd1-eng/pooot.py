#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os, re, json, time, sqlite3, asyncio, logging, threading, tempfile, random, hashlib, urllib.request
from pathlib import Path
from datetime import datetime, timezone

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Poll
from telegram.error import RetryAfter, TelegramError
from telegram.ext import (Application, CommandHandler, MessageHandler,
                          CallbackQueryHandler, ContextTypes, filters)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0") or 0)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
DATA_DIR = Path(os.getenv("DATA_DIR", Path(__file__).resolve().parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "quizbot.sqlite3"
MAX_Q_PER_MSG = 50
SEND_DELAY = 1.1
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("quizbot")

def now(): return datetime.now(timezone.utc).isoformat()
def today(): return datetime.now(timezone.utc).strftime("%Y-%m-%d")

SCHEMA = r"""
CREATE TABLE IF NOT EXISTS users(
 user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
 joined_at TEXT, last_active TEXT, quizzes INTEGER DEFAULT 0,
 messages INTEGER DEFAULT 0, banned INTEGER DEFAULT 0,
 shuffle INTEGER DEFAULT 0, auto_explain INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, user_id INTEGER, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS ai_cache(k TEXT PRIMARY KEY, v TEXT, exp REAL);
"""
class DB:
    def __init__(self, p):
        self.p=str(p); self.lock=threading.RLock()
        with self.conn() as c: c.executescript(SCHEMA)
    def conn(self):
        c=sqlite3.connect(self.p, timeout=30, check_same_thread=False)
        c.row_factory=sqlite3.Row; c.execute("PRAGMA journal_mode=WAL"); return c
    def q(self, sql, args=(), one=False):
        with self.lock, self.conn() as c:
            rows=c.execute(sql,args).fetchall()
            return (rows[0] if rows else None) if one else rows
    def x(self, sql, args=()):
        with self.lock, self.conn() as c:
            cur=c.execute(sql,args); c.commit(); return cur.lastrowid
DB = DB(DB_PATH)

def gset(k, d=None):
    r=DB.q("SELECT v FROM settings WHERE k=?", (k,), True)
    return r["v"] if r else d
def gset_set(k, v):
    DB.x("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, str(v)))
def ai_ok(): return gset("ai_enabled","1")=="1" and bool(GEMINI_API_KEY)

def log_ev(kind, detail, uid=0):
    DB.x("INSERT INTO logs(ts,user_id,kind,detail) VALUES(?,?,?,?)", (now(), uid, kind, str(detail)[:500]))

def upsert_user(tg):
    uid=tg.id
    row=DB.q("SELECT * FROM users WHERE user_id=?", (uid,), True)
    if not row:
        DB.x("INSERT INTO users(user_id,username,first_name,joined_at,last_active,shuffle,auto_explain) VALUES(?,?,?,?,?,?,?)",
             (uid, tg.username or "", tg.first_name or "", now(), now(), int(gset("default_shuffle","0")), int(gset("default_auto_explain","1"))))
    else:
        DB.x("UPDATE users SET username=?,first_name=?,last_active=? WHERE user_id=?",
             (tg.username or row["username"], tg.first_name or row["first_name"], now(), uid))
    return DB.q("SELECT * FROM users WHERE user_id=?", (uid,), True)

def is_owner(uid): return bool(OWNER_ID and uid == OWNER_ID)

def cache_get(k):
    r=DB.q("SELECT v,exp FROM ai_cache WHERE k=?", (k,), True)
    if r and r["exp"] > time.time(): return r["v"]
    return None
def cache_set(k, v, ttl=86400*30):
    DB.x("INSERT OR REPLACE INTO ai_cache(k,v,exp) VALUES(?,?,?)", (k, v, time.time()+ttl))

# ============ PARSER ============
AR_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
def to_int(s):
    try: return int(str(s).translate(AR_DIG))
    except Exception: return None
def norm(s): return re.sub(r"\s+", " ", (s or "").strip().lower())
def clean_q(s): return re.sub(r"\s+", " ", re.sub(r"[*_#`]+", "", s or "")).strip()
def clean_opt(s): return re.sub(r"\s+", " ", (s or "").strip()).strip(" .،؛:-")

AR_MAP = {"أ":0,"ا":0,"إ":0,"آ":0,"a":0,"ب":1,"b":1,"ج":2,"c":2,"د":3,"d":3,
          "هـ":4,"ه":4,"ة":4,"e":4,"و":5,"f":5,"ز":6,"g":6,"ح":7,"h":7,
          "ط":8,"ي":9,"ى":9,"ك":10,"ل":11,"م":12,"ن":13,"س":14,"ع":15,
          "ف":16,"ص":17,"ق":18,"ر":19,"ش":20,"ت":21,"ث":22,"خ":23,"ذ":24,
          "ض":25,"ظ":26,"غ":27}

ANS_RE = re.compile(r"^(?:ال[إأا]?جاب[ةه]|الجواب|الحل|answer|ans|correct)\s*(?:الصحيحة|الصحيح|هي|هو)?\s*[.:：\-]?\s*(.+)$", re.I)
EXP_RE = re.compile(r"^(?:الشرح|التوضيح|التفسير|السبب|explanation|exp)\s*[.:：\-]?\s*(.+)$", re.I)
Q_RE   = re.compile(r"^(?:[-•*]\s*)?(?:(?:س|سؤال|q)\s*\.?\s*)?([0-9٠-٩]{1,3})\s*[.)\-:：]\s*(.+)$", re.I)
OPT_RE = re.compile(r"^\s*([✅✔✓☑])?\s*(هـ|[أ-يa-eA-E])\s*[.)\-]\s*(.+)$")
INLINE_OPT_RE = re.compile(r"(?:(?<=\s)|^)(هـ|[أ-يa-eA-E])\s*[.)\-]\s*")

def extract_answer(val, options):
    if val is None: return None
    s=str(val).strip()
    s=re.sub(r"^(?:هي|هو|الاختيار|اختيار)\s+", "", s)
    s=s.strip(" .،؛:-_✅✔✓☑*")
    if not s: return None
    if s in AR_MAP:
        idx=AR_MAP[s]; return idx if idx < len(options) else None
    if len(s) > 1 and s[0] in AR_MAP and re.fullmatch(r"[\.\)\-]?[✅✔✓☑*]?", s[1:] or ""):
        idx=AR_MAP[s[0]]; return idx if idx < len(options) else None
    n=to_int(s)
    if n is not None:
        return n-1 if 1 <= n <= len(options) else None
    ns=norm(s)
    for i,opt in enumerate(options):
        no=norm(opt)
        if no and (no==ns or (len(ns)>=3 and (no in ns or ns in no))):
            return i
    return None

def split_inline_options(line):
    ms=list(INLINE_OPT_RE.finditer(line))
    if len(ms)<2: return []
    out=[]
    for i,m in enumerate(ms):
        start=m.end()
        end=ms[i+1].start() if i+1 < len(ms) else len(line)
        txt=clean_opt(line[start:end])
        if txt: out.append((m.group(1), txt))
    return out

def add_option(cur, text, inline_mark=False):
    text=str(text or "")
    marked = inline_mark or bool(re.search(r"[✅✔✓☑]|\(\s*صح\s*\)|صح\s*$", text))
    text=re.sub(r"[✅✔✓☑]|\(\s*صح\s*\)", "", text)
    text=clean_opt(text)
    if not text or len(cur["options"]) >= 10: return
    if marked: cur["inline"]=len(cur["options"])
    cur["options"].append(text)

def parse_questions(text):
    blocks=[]; cur=None
    def finalize(b):
        if not b or not b["q"]: return
        if not (2 <= len(b["options"]) <= 10): return
        ans = b["ans"] if b["ans"] is not None else b["inline"]
        if ans is None or ans < 0 or ans >= len(b["options"]): return
        blocks.append({"q":clean_q(b["q"])[:300],
                       "options":[o[:100] for o in b["options"]],
                       "ans":int(ans),
                       "exp":(b["exp"] or "").strip()[:200]})
    for raw in (text or "").splitlines():
        ln=raw.strip()
        if not ln: continue
        m=ANS_RE.match(ln)
        if m and cur is not None:
            idx=extract_answer(m.group(1), cur["options"])
            if idx is not None: cur["ans"]=idx
            continue
        m=EXP_RE.match(ln)
        if m and cur is not None:
            cur["exp"]=m.group(1).strip(); continue
        parts=split_inline_options(ln)
        if parts and cur is not None:
            for letter,txt in parts: add_option(cur, txt)
            continue
        m=OPT_RE.match(ln)
        if m and cur is not None:
            add_option(cur, m.group(3), inline_mark=bool(m.group(1)))
            continue
        m=Q_RE.match(ln)
        if m:
            if cur is not None and not cur["options"] and not re.search(r"[?؟]\s*$", ln):
                add_option(cur, m.group(2)); continue
            finalize(cur); cur={"q":m.group(2), "options":[], "ans":None, "exp":"", "inline":None}; continue
        txt=re.sub(r"^[-•*]\s*","",ln).strip()
        if cur is None:
            cur={"q":txt, "options":[], "ans":None, "exp":"", "inline":None}; continue
        if cur["options"]:
            if re.search(r"[?؟]\s*$", txt) or cur["ans"] is not None or cur["inline"] is not None:
                finalize(cur); cur={"q":txt, "options":[], "ans":None, "exp":"", "inline":None}
        else:
            if re.search(r"[?؟]\s*$", txt):
                finalize(cur); cur={"q":txt, "options":[], "ans":None, "exp":"", "inline":None}
            else:
                cur["q"] += " " + txt
    finalize(cur)
    return blocks

# ============ AI ============
def gemini_json(system, user, timeout=90):
    if not ai_ok(): return None
    url=f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    payload={"system_instruction":{"parts":[{"text":system}]},
             "contents":[{"role":"user","parts":[{"text":user}]}],
             "generationConfig":{"temperature":0.1,"responseMimeType":"application/json"}}
    try:
        req=urllib.request.Request(url, data=json.dumps(payload).encode(),
                                   headers={"Content-Type":"application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data=json.loads(r.read().decode())
        parts=data.get("candidates",[{}])[0].get("content",{}).get("parts",[])
        raw="".join(p.get("text","") for p in parts).strip()
        raw=re.sub(r"^```(?:json)?|```$","",raw,flags=re.I|re.M).strip()
        return json.loads(raw)
    except Exception as e:
        log.warning("gemini: %s", e); return None

def norm_ai_questions(arr):
    out=[]
    if isinstance(arr, dict):
        arr=arr.get("questions") or arr.get("items") or []
    if not isinstance(arr, list): return out
    for it in arr:
        if not isinstance(it, dict): continue
        q=str(it.get("q") or it.get("question") or "").strip()
        opts=it.get("options") or it.get("choices") or []
        if not q or not isinstance(opts, list): continue
        opts=[str(o).strip() for o in opts if str(o).strip()][:10]
        if len(opts) < 2: continue
        ans=it.get("ans", it.get("answer", it.get("correct", 0)))
        if isinstance(ans, str):
            idx=extract_answer(ans, opts); ans=idx if idx is not None else 0
        try: ans=int(ans)
        except Exception: ans=0
        if ans < 0 or ans >= len(opts): ans=0
        exp=str(it.get("exp") or it.get("explanation") or "").strip()[:200]
        out.append({"q":q[:300], "options":[o[:100] for o in opts], "ans":ans, "exp":exp})
    return out

def ai_parse_questions(text):
    key="parse:"+hashlib.sha256(text[:12000].encode()).hexdigest()
    c=cache_get(key)
    if c:
        try: return norm_ai_questions(json.loads(c))
        except Exception: pass
    sys_p=("حوّل الأسئلة التالية إلى مصفوفة JSON فقط. كل عنصر: "
           '{"q":"نص السؤال","options":["أ","ب","ج","د"],"ans":0,"exp":"شرح قصير"}. '
           "ans رقم الإجابة الصحيحة يبدأ من 0. 2-4 اختيارات. لا تختلق أسئلة غير موجودة. أعد JSON فقط.")
    arr=gemini_json(sys_p, text[:12000])
    qs=norm_ai_questions(arr)
    if qs: cache_set(key, json.dumps(qs, ensure_ascii=False))
    return qs

def fill_explanations(qs):
    if not ai_ok(): return qs
    need=[]; keys={}
    for i,q in enumerate(qs):
        if (q.get("exp") or "").strip(): continue
        k="exp:"+hashlib.sha256((q["q"]+"|"+"|".join(q["options"])+"|"+str(q["ans"])).encode()).hexdigest()
        keys[i]=k
        cv=cache_get(k)
        if cv: qs[i]["exp"]=cv[:200]
        else: need.append((i,q,k))
    if not need: return qs
    payload=[{"q":q["q"], "options":q["options"], "correct":q["options"][q["ans"]]} for _,q,_ in need]
    sys_p=("أعد JSON array من نصوص عربية قصيرة (<=150 حرف) تشرح سبب صحة الإجابة لكل سؤال بالترتيب. "
           "بدون أي نص إضافي. نفس عدد العناصر وبنفس الترتيب.")
    arr=gemini_json(sys_p, json.dumps(payload, ensure_ascii=False))
    if isinstance(arr, list) and len(arr)==len(need):
        for (i,q,k), exp in zip(need, arr):
            txt=str(exp).strip()[:200]
            if txt:
                qs[i]["exp"]=txt; cache_set(k, txt)
    return qs

# ============ MEDIA EXTRACTION ============
def extract_text_file(path):
    p=Path(path); ext=p.suffix.lower(); text=""
    try:
        if ext == ".pdf":
            import fitz
            doc=fitz.open(path); text="\n".join(pg.get_text() for pg in doc[:30]).strip()
            if len(text) < 30:
                try:
                    import pytesseract
                    from PIL import Image
                    import io
                    parts=[]
                    for pg in doc[:5]:
                        pix=pg.get_pixmap(matrix=fitz.Matrix(1.5,1.5), alpha=False)
                        parts.append(pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes("png"))), lang="ara+eng"))
                    if any(x.strip() for x in parts): text="\n".join(parts).strip()
                except Exception:
                    if not text: return "", "الملف PDF صور ومكتبة OCR غير متاحة على السيرفر."
        elif ext in (".jpg",".jpeg",".png",".webp"):
            try:
                import pytesseract
                from PIL import Image
                text=pytesseract.image_to_string(Image.open(path), lang="ara+eng").strip()
            except Exception:
                return "", "قراءة الصور تحتاج OCR (تأكد من تثبيت tesseract على السيرفر)."
        elif ext == ".docx":
            import docx
            d=docx.Document(path)
            parts=[x.text for x in d.paragraphs]
            for t in d.tables:
                for row in t.rows:
                    parts.append(" | ".join(c.text for c in row.cells))
            text="\n".join(parts).strip()
        elif ext in (".xlsx",".xls"):
            import openpyxl
            wb=openpyxl.load_workbook(path, read_only=True, data_only=True)
            rows=[]
            for ws in wb:
                for row in ws.iter_rows(values_only=True):
                    rows.append(" | ".join("" if c is None else str(c) for c in row))
            text="\n".join(rows).strip()
        elif ext in (".txt",".md",".csv"):
            text=p.read_text(errors="ignore").strip()
        else:
            return "", "نوع الملف غير مدعوم. المدعوم: PDF, DOCX, XLSX, صور, TXT."
    except Exception as e:
        return "", "تعذر قراءة الملف: "+str(e)[:150]
    return text, ""

# ============ SEND QUIZZES ============
async def dispatch_quizzes(ctx, chat_id, qs, shuffle):
    prep=[]
    for it in qs:
        q=(it.get("q") or "").strip()[:300] or "سؤال"
        opts=[str(o).strip()[:100] for o in it.get("options",[]) if str(o).strip()][:10]
        if len(opts) < 2: continue
        try: ans=int(it.get("ans",0))
        except Exception: ans=0
        if ans < 0 or ans >= len(opts): ans=0
        exp=(it.get("exp") or "").strip()[:200]
        if shuffle:
            order=list(range(len(opts))); random.shuffle(order)
            opts=[opts[i] for i in order]; ans=order.index(ans)
        prep.append((q, opts, ans, exp))
    sent=failed=0
    for q, opts, ans, exp in prep:
        kwargs=dict(chat_id=chat_id, question=q, options=opts, type=Poll.QUIZ,
                    correct_option_id=ans, is_anonymous=True)
        if exp: kwargs["explanation"]=exp
        ok=False
        for attempt in range(2):
            try:
                await ctx.bot.send_poll(**kwargs); ok=True; break
            except RetryAfter as e:
                await asyncio.sleep(int(e.retry_after)+1)
            except TelegramError as e:
                log.warning("poll err: %s", e)
                if attempt==0: await asyncio.sleep(0.5)
        if ok: sent+=1
        else: failed+=1
        await asyncio.sleep(SEND_DELAY)
    return sent, failed

# ============ TEXTS ============
EXAMPLE = ("1.السلام......؟\nأ. السام.\nب. الكلام\nج. التفاح\nد. السلام\n"
           "الاجابة. د\nالشرح: السلام هو التحية.\n\n"
           "2.ما عاصمة مصر؟\nأ. الإسكندرية\nب. القاهرة\nج. أسوان\nد. طنطا\nالإجابة: ب")

HELP = f"""📖 دليل الاستخدام — بوت الكويزات

1) ابعت الأسئلة كنص:
{EXAMPLE}

قواعد مهمة:
• السؤال يبدأ برقم + نقطة (1.) أو أي سطر ينتهي بـ ؟
• الاختيارات تبدأ بحرف (أ. ب. ج. د.) — أو كلهم في سطر واحد
• الإجابة: سطر يبدأ بـ «الإجابة: د» أو «الإجابة. د» أو ضع ✅ بجانب الاختيار الصحيح
• الشرح اختياري: سطر يبدأ بـ «الشرح: ...»
• أكثر من سؤال في رسالة واحدة = كويزات متتالية

2) صور / PDF / Word / Excel / TXT:
ابعت الملف (أو صورة مع كابشن) فيه نفس الصيغة فوق.
حد أقصى للتحميل 20 ميجا.

3) بدون صيغة منظمة:
لو الذكاء الاصطناعي مفعّل، ابعت النص وهو يحوّله لأسئلة MCQ.

الأوامر:
/help — الدليل ده
/settings — إعداداتك (خلط الاختيارات، الشرح التلقائي)
/mystats — إحصائياتك
/start — إعادة التشغيل
"""

NO_Q = ("❓ معرفتش أستخرج أسئلة. ابعت بالشكل ده:\n\n"
        "1. السؤال؟\nأ. خيار\nب. خيار\nج. خيار\nد. خيار\nالإجابة: ب\n(اختياري) الشرح: ...")

def settings_kb(u):
    sh="مفعّل" if u["shuffle"] else "معطّل"
    ex="مفعّل" if u["auto_explain"] else "معطّل"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🔀 خلط الاختيارات: {sh}", callback_data="set:shuffle")],
        [InlineKeyboardButton(f"💡 شرح تلقائي: {ex}", callback_data="set:explain")],
        [InlineKeyboardButton("📖 دليل الاستخدام", callback_data="set:guide")],
    ])

def settings_text(u):
    return ("⚙️ إعداداتك:\n\n"
            f"🔀 خلط الاختيارات: {'مفعّل ✅' if u['shuffle'] else 'معطّل ❌'}\n"
            f"💡 شرح تلقائي بالذكاء الاصطناعي: {'مفعّل ✅' if u['auto_explain'] else 'معطّل ❌'}\n\n"
            f"🤖 الذكاء الاصطناعي متاح: {'نعم' if ai_ok() else 'لا'}\n"
            f"📊 كويزاتك: {u['quizzes']}\n"
            "اضغط زر للتبديل.")

def adm_home_text():
    total=DB.q("SELECT COUNT(*) n FROM users", (), True)["n"]
    banned=DB.q("SELECT COUNT(*) n FROM users WHERE banned=1", (), True)["n"]
    newt=DB.q("SELECT COUNT(*) n FROM users WHERE joined_at>=?", (today(),), True)["n"]
    act=DB.q("SELECT COUNT(*) n FROM users WHERE last_active>=?", (today(),), True)["n"]
    qz=DB.q("SELECT COALESCE(SUM(quizzes),0) n FROM users", (), True)["n"]
    ms=DB.q("SELECT COALESCE(SUM(messages),0) n FROM users", (), True)["n"]
    return ("👑 لوحة المالك\n\n"
            f"👥 المستخدمون: {total}\n"
            f"🟢 نشطوا اليوم: {act}\n"
            f"🆕 انضموا اليوم: {newt}\n"
            f"🚫 المحظورون: {banned}\n"
            f"🧠 كويزات مرسلة: {qz}\n"
            f"📨 رسائل معالجة: {ms}\n\n"
            f"🤖 الذكاء الاصطناعي: {'مفعّل ✅' if gset('ai_enabled','1')=='1' else 'معطّل ❌'}\n"
            f"🔑 مفتاح Gemini: {'موجود' if GEMINI_API_KEY else 'غير مضبوط'}\n"
            f"⚙️ الموديل: {GEMINI_MODEL}")

def adm_home_kb():
    ai_lbl=f"🤖 الذكاء: {'إيقاف' if gset('ai_enabled','1')=='1' else 'تشغيل'}"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 تحديث", callback_data="adm:home"),
         InlineKeyboardButton("👥 المستخدمون", callback_data="adm:users")],
        [InlineKeyboardButton("🚫 المحظورون", callback_data="adm:banned"),
         InlineKeyboardButton("🧾 السجل", callback_data="adm:logs")],
        [InlineKeyboardButton("📢 إشعار عام", callback_data="adm:broadcast"),
         InlineKeyboardButton("📖 الدليل", callback_data="adm:guide")],
        [InlineKeyboardButton("⛔ حظر مستخدم", callback_data="adm:ban"),
         InlineKeyboardButton("✅ فك حظر", callback_data="adm:unban")],
        [InlineKeyboardButton(ai_lbl, callback_data="adm:ai_toggle"),
         InlineKeyboardButton("⚙️ إعدادات عامة", callback_data="adm:settings")],
    ])

def adm_settings_text():
    return ("⚙️ الإعدادات العامة:\n\n"
            f"🤖 الذكاء الاصطناعي: {'مفعّل ✅' if gset('ai_enabled','1')=='1' else 'معطّل ❌'}\n"
            f"💡 الشرح التلقائي للجدد: {'مفعّل ✅' if gset('default_auto_explain','1')=='1' else 'معطّل ❌'}\n"
            f"🔀 خلط الاختيارات للجدد: {'مفعّل ✅' if gset('default_shuffle','0')=='1' else 'معطّل ❌'}\n\n"
            "ملاحظة: هذه القيم الافتراضية للمستخدمين الجدد فقط، ويمكن لكل مستخدم تغييرها من /settings.")

def adm_settings_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🤖 الذكاء: {'إيقاف' if gset('ai_enabled','1')=='1' else 'تشغيل'}", callback_data="adm:ai_toggle")],
        [InlineKeyboardButton(f"💡 شرح الجدد: {'إيقاف' if gset('default_auto_explain','1')=='1' else 'تشغيل'}", callback_data="adm:g_explain")],
        [InlineKeyboardButton(f"🔀 خلط الجدد: {'إيقاف' if gset('default_shuffle','0')=='1' else 'تشغيل'}", callback_data="adm:g_shuffle")],
        [InlineKeyboardButton("⬅️ رجوع", callback_data="adm:home")],
    ])

# ============ HANDLERS ============
async def blocked_msg(msg): await msg.reply_text("⛔ حسابك محظور من استخدام البوت.")

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u=upsert_user(update.effective_user)
    if u["banned"]: return await blocked_msg(update.message)
    await update.message.reply_text(HELP[:4000])

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_start(update, ctx)

async def cmd_settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u=upsert_user(update.effective_user)
    if u["banned"]: return await blocked_msg(update.message)
    await update.message.reply_text(settings_text(u), reply_markup=settings_kb(u))

async def cmd_mystats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u=upsert_user(update.effective_user)
    if u["banned"]: return await blocked_msg(update.message)
    await update.message.reply_text(
        f"📊 إحصائياتك:\n👤 {u['first_name'] or ''}\n"
        f"🧠 كويزات مرسلة: {u['quizzes']}\n📨 رسائل معالجة: {u['messages']}\n"
        f"📅 انضممت: {u['joined_at'][:10]}")

async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.pop("adm_pending", None)
    await update.message.reply_text("تم الإلغاء.")

async def cmd_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u=upsert_user(update.effective_user)
    if u["banned"]: return await blocked_msg(update.message)
    if not is_owner(u["user_id"]):
        return await update.message.reply_text("⛔ هذا الأمر للمالك فقط.")
    ctx.user_data.pop("adm_pending", None)
    await update.message.reply_text(adm_home_text(), reply_markup=adm_home_kb())

async def cmd_ban(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id): return
    args=ctx.args
    if not args or not args[0].isdigit():
        return await update.message.reply_text("الاستخدام: /ban <user_id>")
    tid=int(args[0])
    if tid == OWNER_ID: return await update.message.reply_text("لا يمكن حظر المالك.")
    upsert_user(type("U",(),{"id":tid,"username":"","first_name":""})())
    DB.x("UPDATE users SET banned=1 WHERE user_id=?", (tid,))
    log_ev("ban", f"target={tid}", update.effective_user.id)
    await update.message.reply_text(f"⛔ تم حظر {tid}.")

async def cmd_unban(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id): return
    args=ctx.args
    if not args or not args[0].isdigit():
        return await update.message.reply_text("الاستخدام: /unban <user_id>")
    tid=int(args[0])
    DB.x("UPDATE users SET banned=0 WHERE user_id=?", (tid,))
    log_ev("unban", f"target={tid}", update.effective_user.id)
    await update.message.reply_text(f"✅ تم فك الحظر عن {tid}.")

async def do_broadcast(ctx, text, owner_id):
    rows=DB.q("SELECT user_id FROM users WHERE banned=0")
    ok=fail=0
    for r in rows:
        try:
            await ctx.bot.send_message(r["user_id"], text)
            ok+=1
        except RetryAfter as e:
            await asyncio.sleep(int(e.retry_after)+1)
            try:
                await ctx.bot.send_message(r["user_id"], text); ok+=1
            except Exception: fail+=1
        except Exception:
            fail+=1
        await asyncio.sleep(0.06)
    log_ev("broadcast", f"ok={ok} fail={fail}", owner_id)
    return ok, fail

async def cmd_broadcast(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id): return
    text=" ".join(ctx.args).strip()
    if not text:
        ctx.user_data["adm_pending"]="broadcast"
        return await update.message.reply_text("📢 ابعت نص الإشعار الآن (أو /cancel).")
    st=await update.message.reply_text("📢 جاري الإرسال...")
    ok,fail=await do_broadcast(ctx, text, update.effective_user.id)
    try: await st.edit_text(f"✅ تم الإرسال: {ok}\n⚠️ فشل: {fail}")
    except Exception: pass

async def handle_admin_input(update, ctx, text):
    action=ctx.user_data.pop("adm_pending", None)
    msg=update.message; uid=update.effective_user.id
    if text.strip().lower() in ("cancel","الغاء","إلغاء"):
        return await msg.reply_text("تم الإلغاء.")
    if action == "broadcast":
        st=await msg.reply_text("📢 جاري الإرسال...")
        ok,fail=await do_broadcast(ctx, text[:4000], uid)
        try: await st.edit_text(f"✅ تم الإرسال: {ok}\n⚠️ فشل: {fail}")
        except Exception: pass
    elif action in ("ban","unban"):
        tid=to_int(re.sub(r"\D","", text))
        if not tid:
            return await msg.reply_text("❌ ابعت رقم ID صالح.")
        if tid == OWNER_ID:
            return await msg.reply_text("لا يمكن تعديل المالك.")
        row=DB.q("SELECT user_id FROM users WHERE user_id=?", (tid,), True)
        if not row:
            DB.x("INSERT OR IGNORE INTO users(user_id,username,first_name,joined_at,last_active) VALUES(?,?,?,?,?)",
                 (tid, "", "", now(), now()))
        val=1 if action=="ban" else 0
        DB.x("UPDATE users SET banned=? WHERE user_id=?", (val, tid))
        log_ev(action, f"target={tid}", uid)
        await msg.reply_text(("⛔ تم الحظر." if val else "✅ تم فك الحظر.") + f" ({tid})")

async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg=update.message; tg=update.effective_user
    u=upsert_user(tg)
    if u["banned"]: return await blocked_msg(msg)
    text=msg.text or ""
    if is_owner(u["user_id"]) and ctx.user_data.get("adm_pending"):
        return await handle_admin_input(update, ctx, text)
    qs=parse_questions(text); used_ai=False
    if not qs and ai_ok():
        qs=await asyncio.to_thread(ai_parse_questions, text); used_ai=bool(qs)
    if not qs: return await msg.reply_text(NO_Q)
    if len(qs) > MAX_Q_PER_MSG: qs=qs[:MAX_Q_PER_MSG]
    if u["auto_explain"] and ai_ok():
        await asyncio.to_thread(fill_explanations, qs)
    st=await msg.reply_text(f"🔎 تم العثور على {len(qs)} سؤال — جاري إرسال الكويزات...")
    sent,failed=await dispatch_quizzes(ctx, msg.chat_id, qs, bool(u["shuffle"]))
    DB.x("UPDATE users SET quizzes=quizzes+?, messages=messages+1 WHERE user_id=?", (sent, u["user_id"]))
    log_ev("quizzes", f"sent={sent} fail={failed} ai={used_ai}", u["user_id"])
    summary=f"✅ تم إرسال {sent} كويز." + (f"\n⚠️ فشل: {failed}" if failed else "")
    if used_ai: summary += "\n🤖 تم التحليل بالذكاء الاصطناعي."
    try: await st.edit_text(summary)
    except Exception: pass

async def on_media(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg=update.message; tg=update.effective_user
    u=upsert_user(tg)
    if u["banned"]: return await blocked_msg(msg)
    if is_owner(u["user_id"]) and ctx.user_data.get("adm_pending"):
        return await msg.reply_text("ابعت نص فقط الآن أو /cancel.")
    tg_file=None; ext=".bin"
    if msg.photo:
        tg_file=await msg.photo[-1].get_file(); ext=".jpg"
    elif msg.document:
        tg_file=await msg.document.get_file()
        ext=(Path(msg.document.file_name or "").suffix or ".bin").lower()
    if not tg_file: return
    if (tg_file.file_size or 0) > 20*1024*1024:
        return await msg.reply_text("❌ الملف أكبر من 20 ميجا.")
    st=await msg.reply_text("📥 جاري قراءة الملف واستخراج النص...")
    tmp=tempfile.NamedTemporaryFile(delete=False, suffix=ext, dir=str(DATA_DIR)); tmp.close()
    try:
        await tg_file.download_to_drive(tmp.name)
        text, note=await asyncio.to_thread(extract_text_file, tmp.name)
    finally:
        try: os.unlink(tmp.name)
        except Exception: pass
    caption=msg.caption or ""
    combined=(caption+"\n"+text).strip()
    if not combined:
        try: await st.edit_text(note or "❌ الملف لا يحتوي نصًا مقروءًا.")
        except Exception: pass
        return
    qs=parse_questions(combined); used_ai=False
    if not qs and ai_ok():
        qs=await asyncio.to_thread(ai_parse_questions, combined); used_ai=bool(qs)
    if not qs:
        try: await st.edit_text("❌ لم أجد أسئلة في الملف.\n"+NO_Q[:300])
        except Exception: pass
        return
    if len(qs) > MAX_Q_PER_MSG: qs=qs[:MAX_Q_PER_MSG]
    if u["auto_explain"] and ai_ok():
        await asyncio.to_thread(fill_explanations, qs)
    try: await st.edit_text(f"🔎 تم استخراج {len(qs)} سؤال — جاري الإرسال...")
    except Exception: pass
    sent,failed=await dispatch_quizzes(ctx, msg.chat_id, qs, bool(u["shuffle"]))
    DB.x("UPDATE users SET quizzes=quizzes+?, messages=messages+1 WHERE user_id=?", (sent, u["user_id"]))
    log_ev("quizzes_media", f"sent={sent} fail={failed} ai={used_ai}", u["user_id"])
    summary=f"✅ تم إرسال {sent} كويز." + (f"\n⚠️ فشل: {failed}" if failed else "")
    if used_ai: summary += "\n🤖 تم التحليل بالذكاء الاصطناعي."
    try: await st.edit_text(summary)
    except Exception: pass

async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q=update.callback_query; await q.answer()
    tg=q.from_user
    u=upsert_user(tg)
    if u["banned"]:
        return await q.edit_message_text("⛔ حسابك محظور.")
    data=q.data or ""
    if data.startswith("set:"):
        act=data.split(":",1)[1]
        if act == "shuffle":
            DB.x("UPDATE users SET shuffle=1-shuffle WHERE user_id=?", (u["user_id"],))
        elif act == "explain":
            DB.x("UPDATE users SET auto_explain=1-auto_explain WHERE user_id=?", (u["user_id"],))
        elif act == "guide":
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="set:back")]])
            return await q.edit_message_text(HELP[:4000], reply_markup=kb)
        u=DB.q("SELECT * FROM users WHERE user_id=?", (u["user_id"],), True)
        return await q.edit_message_text(settings_text(u), reply_markup=settings_kb(u))
    if data.startswith("adm:"):
        if not is_owner(u["user_id"]):
            return await q.edit_message_text("⛔ للمالك فقط.")
        act=data.split(":",1)[1]
        if act == "home":
            ctx.user_data.pop("adm_pending", None)
            return await q.edit_message_text(adm_home_text(), reply_markup=adm_home_kb())
        if act == "users":
            rows=DB.q("SELECT * FROM users ORDER BY last_active DESC LIMIT 25")
            txt="👥 آخر 25 مستخدمًا:\n\n" + "\n".join(
                f"#{r['user_id']} @{r['username'] or '—'} — كويزات: {r['quizzes']} — {'🚫 محظور' if r['banned'] else '✅'}"
                for r in rows)
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="adm:home")]])
            return await q.edit_message_text(txt[:3900], reply_markup=kb)
        if act == "banned":
            rows=DB.q("SELECT * FROM users WHERE banned=1 ORDER BY last_active DESC LIMIT 25")
            txt="🚫 المحظورون:\n\n" + ("\n".join(f"#{r['user_id']} @{r['username'] or '—'}" for r in rows) or "لا يوجد")
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="adm:home")]])
            return await q.edit_message_text(txt[:3900], reply_markup=kb)
        if act == "logs":
            rows=DB.q("SELECT * FROM logs ORDER BY id DESC LIMIT 15")
            txt="🧾 آخر الأحداث:\n\n" + "\n".join(f"{r['ts'][5:16]} | {r['kind']} | {r['detail'][:60]}" for r in rows)
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="adm:home")]])
            return await q.edit_message_text(txt[:3900], reply_markup=kb)
        if act == "guide":
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ رجوع", callback_data="adm:home")]])
            return await q.edit_message_text(HELP[:4000], reply_markup=kb)
        if act == "settings":
            return await q.edit_message_text(adm_settings_text(), reply_markup=adm_settings_kb())
        if act == "ai_toggle":
            gset_set("ai_enabled", "0" if gset("ai_enabled","1")=="1" else "1")
            return await q.edit_message_text(adm_home_text(), reply_markup=adm_home_kb())
        if act == "g_explain":
            gset_set("default_auto_explain", "0" if gset("default_auto_explain","1")=="1" else "1")
            return await q.edit_message_text(adm_settings_text(), reply_markup=adm_settings_kb())
        if act == "g_shuffle":
            gset_set("default_shuffle", "0" if gset("default_shuffle","0")=="1" else "1")
            return await q.edit_message_text(adm_settings_text(), reply_markup=adm_settings_kb())
        if act == "broadcast":
            ctx.user_data["adm_pending"]="broadcast"
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("إلغاء", callback_data="adm:home")]])
            return await q.edit_message_text("📢 ابعت نص الإشعار الآن في رسالة نصية.", reply_markup=kb)
        if act == "ban":
            ctx.user_data["adm_pending"]="ban"
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("إلغاء", callback_data="adm:home")]])
            return await q.edit_message_text("⛔ ابعت ID المستخدم المراد حظره.", reply_markup=kb)
        if act == "unban":
            ctx.user_data["adm_pending"]="unban"
            kb=InlineKeyboardMarkup([[InlineKeyboardButton("إلغاء", callback_data="adm:home")]])
            return await q.edit_message_text("✅ ابعت ID المستخدم لفك الحظر.", reply_markup=kb)

async def unknown_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("أمر غير معروف. اكتب /help.")

async def on_error(update, ctx):
    log.exception("handler error: %s", ctx.error)

async def post_init(app):
    try:
        await app.bot.set_my_commands([
            ("start","بدء التشغيل والدليل"),
            ("help","دليل الاستخدام"),
            ("settings","الإعدادات"),
            ("mystats","إحصائياتي"),
            ("admin","لوحة المالك"),
        ])
    except Exception: pass

def main():
    if not BOT_TOKEN:
        raise SystemExit("ضع BOT_TOKEN في متغيرات البيئة")
    app=(Application.builder().token(BOT_TOKEN).post_init(post_init).build())
    app.add_handler(CommandHandler(["start"], cmd_start))
    app.add_handler(CommandHandler(["help"], cmd_help))
    app.add_handler(CommandHandler(["settings"], cmd_settings))
    app.add_handler(CommandHandler(["mystats"], cmd_mystats))
    app.add_handler(CommandHandler(["admin"], cmd_admin))
    app.add_handler(CommandHandler(["cancel"], cmd_cancel))
    app.add_handler(CommandHandler(["ban"], cmd_ban))
    app.add_handler(CommandHandler(["unban"], cmd_unban))
    app.add_handler(CommandHandler(["broadcast"], cmd_broadcast))
    app.add_handler(CallbackQueryHandler(on_callback, pattern=r"^(set|adm):"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL, on_media))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_cmd))
    app.add_error_handler(on_error)
    log.info("starting quiz bot")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
