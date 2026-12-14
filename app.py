#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SHAYAN_EXPLORER — FULL API SHOP WEBSITE + ADMIN PANEL + TELEGRAM BOT + API PROXY
Single-file production app for Railway / Linux / Termux.
"""

import os, sys, json, sqlite3, secrets, hashlib, hmac, time, threading, logging, re, io, urllib.parse
from datetime import datetime, timezone, timedelta

import requests
from flask import Flask, request, jsonify, session, redirect, Response, send_file
from werkzeug.security import generate_password_hash, check_password_hash

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

try:
    import razorpay
except ImportError:
    print("[FATAL] Run: pip install razorpay"); sys.exit(1)

# ============================================================
# CONFIG
# ============================================================
BOT_TOKEN            = os.environ.get("BOT_TOKEN", "9215197104:AAF4q7uh_duaFuKquq8lKMkk6WvgR1KCBKk")
ADMIN_ID             = int(os.environ.get("ADMIN_ID", "9248817574"))
ADMIN_USER           = os.environ.get("ADMIN_USER", "vernex")
ADMIN_PASS           = os.environ.get("ADMIN_PASS", "vernex@16vx")
SECRET_KEY           = os.environ.get("SECRET_KEY", "shayan-explorer-secret-key-2025")

RAZORPAY_KEY_ID      = os.environ.get("RAZORPAY_KEY_ID", "rzp_live_U4qnvTurDks4j4")
RAZORPAY_KEY_SECRET  = os.environ.get("RAZORPAY_KEY_SECRET", "PJCZLlwKHTpKooF4bQ7lCfUW")
RAZORPAY_WEBHOOK_SEC = os.environ.get("RAZORPAY_WEBHOOK_SECRET", RAZORPAY_KEY_SECRET)
BASE_URL             = os.environ.get("BASE_URL", "").rstrip("/")
SUPPORT_USERNAME     = os.environ.get("SUPPORT_USERNAME", "asgardx5").lstrip("@")
PORT                 = int(os.environ.get("PORT", "8080"))

UPSTREAM_BASE        = os.environ.get("UPSTREAM_BASE", "https://ft-osint-api.duckdns.org/api").rstrip("/")
UPSTREAM_KEY         = os.environ.get("UPSTREAM_KEY", "explorer16")

RESELLER_PRICE_DEF   = float(os.environ.get("RESELLER_PRICE", "119"))
RESELLER_DISC_DEF    = float(os.environ.get("RESELLER_DISCOUNT", "0.20"))
MIN_TOPUP            = float(os.environ.get("MIN_TOPUP", "10"))
MAX_TOPUP            = float(os.environ.get("MAX_TOPUP", "100000"))

def _resolve_db():
    p = os.environ.get("DB_PATH")
    if p: return p
    if os.path.isdir("/data"): return "/data/apishop.db"
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "apishop.db")

DB_PATH = _resolve_db()
try:
    d = os.path.dirname(DB_PATH)
    if d: os.makedirs(d, exist_ok=True)
except Exception:
    pass

UPLOAD_DIR = "/data" if os.path.isdir("/data") else os.path.dirname(os.path.abspath(__file__))
TUTORIAL_LOCAL_PATH = os.path.join(UPLOAD_DIR, "tutorial.mp4")

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(message)s",
    level=logging.INFO,
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger("apishop")

rzp_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# ============================================================
# DATABASE
# ============================================================
def _connect():
    c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c

def db_exec(sql, args=(), commit=True):
    c = _connect()
    try:
        cur = c.execute(sql, args)
        if commit: c.commit()
        return cur.lastrowid
    finally:
        c.close()

def db_fetch(sql, args=()):
    c = _connect()
    try:
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    finally:
        c.close()

def db_one(sql, args=()):
    rows = db_fetch(sql, args)
    return rows[0] if rows else None

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def parse_iso(s):
    if not s: return None
    try: return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception: return None

def init_db():
    c = _connect()
    try:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            chat_id INTEGER PRIMARY KEY,
            username TEXT DEFAULT '',
            first_name TEXT DEFAULT '',
            registered_at TEXT NOT NULL,
            wallet_balance REAL DEFAULT 0,
            total_added REAL DEFAULT 0,
            total_spent REAL DEFAULT 0,
            is_reseller INTEGER DEFAULT 0,
            reseller_status TEXT DEFAULT 'none',
            reseller_paid_at TEXT
        );
        CREATE TABLE IF NOT EXISTS apis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            endpoint TEXT UNIQUE NOT NULL,
            upstream_url TEXT NOT NULL,
            upstream_method TEXT DEFAULT 'GET',
            upstream_params TEXT DEFAULT '[]',
            upstream_key TEXT DEFAULT '',
            upstream_key_param TEXT DEFAULT 'key',
            weekly_price REAL DEFAULT 0,
            monthly_price REAL DEFAULT 0,
            three_month_price REAL DEFAULT 0,
            lifetime_price REAL DEFAULT 0,
            enabled INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            api_key TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            api_id INTEGER NOT NULL,
            key_name TEXT DEFAULT '',
            owner_name TEXT DEFAULT '',
            plan TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT,
            status TEXT DEFAULT 'active',
            requests_total INTEGER DEFAULT 0,
            requests_ok INTEGER DEFAULT 0,
            requests_fail INTEGER DEFAULT 0,
            last_request_at TEXT
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_ref TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            api_id INTEGER NOT NULL,
            api_key_id INTEGER,
            plan TEXT NOT NULL,
            amount REAL NOT NULL,
            payment_method TEXT DEFAULT 'wallet',
            status TEXT DEFAULT 'completed',
            created_at TEXT NOT NULL,
            expires_at TEXT
        );
        CREATE TABLE IF NOT EXISTS wallet_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            txn_type TEXT NOT NULL,
            amount REAL NOT NULL,
            balance_after REAL NOT NULL,
            status TEXT DEFAULT 'success',
            ref_id TEXT DEFAULT '',
            description TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            txn_id TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            razorpay_qr_id TEXT,
            razorpay_payment_id TEXT,
            razorpay_order_id TEXT,
            qr_message_id INTEGER,
            status TEXT DEFAULT 'pending',
            created_at TEXT NOT NULL,
            completed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS resellers (
            user_id INTEGER PRIMARY KEY,
            status TEXT DEFAULT 'active',
            paid_amount REAL DEFAULT 0,
            registered_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS api_usage_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            api_key_id INTEGER,
            api_id INTEGER,
            endpoint TEXT,
            status TEXT,
            ip TEXT,
            ts TEXT
        );
        CREATE TABLE IF NOT EXISTS tutorial_videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id TEXT NOT NULL,
            caption TEXT DEFAULT '',
            uploaded_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS admin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER,
            action TEXT,
            details TEXT,
            ts TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_apikeys_key ON api_keys(api_key);
        CREATE INDEX IF NOT EXISTS idx_apikeys_user ON api_keys(user_id);
        CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
        CREATE INDEX IF NOT EXISTS idx_wtx_user ON wallet_transactions(user_id);
        CREATE INDEX IF NOT EXISTS idx_pay_txn ON payments(txn_id);
        """)
        # Safe migrations for web login columns
        for col, definition in [
            ("web_username", "TEXT DEFAULT ''"),
            ("web_pass_hash", "TEXT DEFAULT ''"),
            ("login_token", "TEXT DEFAULT ''"),
            ("email", "TEXT DEFAULT ''"),
        ]:
            try:
                c.execute(f"ALTER TABLE users ADD COLUMN {col} {definition}")
            except sqlite3.OperationalError:
                pass
        c.commit()
    finally:
        c.close()
    seed_settings()
    seed_apis()

def get_setting(key, default=""):
    row = db_one("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default

def set_setting(key, value):
    db_exec("INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)))

def seed_settings():
    defaults = {
        "support_username": SUPPORT_USERNAME,
        "website_url": BASE_URL,
        "reseller_price": str(RESELLER_PRICE_DEF),
        "reseller_discount": str(RESELLER_DISC_DEF),
        "min_topup": str(MIN_TOPUP),
        "max_topup": str(MAX_TOPUP),
    }
    for k, v in defaults.items():
        if not db_one("SELECT key FROM settings WHERE key=?", (k,)):
            set_setting(k, v)

def seed_apis():
    if db_one("SELECT id FROM apis LIMIT 1"):
        return
    presets = [
        ("Instagram API",     "Instagram username lookup",        "instagram",  "insta",     ["username"], 100, 300, 800, 2500),
        ("Telegram Info API", "Telegram username → info",         "telegram",   "tg",        ["info"],     120, 350, 900, 3000),
        ("Number Info API",   "Phone number → full details",      "number",     "number",    ["num"],      80,  250, 700, 2000),
        ("Aadhaar Info API",  "Aadhaar details lookup",           "aadhaar",    "aadhar",    ["num"],      120, 350, 900, 3000),
        ("Vehicle Info API",  "Vehicle registration lookup",      "vehicle",    "vehicle",   ["vehicle"],  100, 300, 800, 2500),
        ("PAN Info API",      "PAN card information",             "pan",        "pan",       ["pan"],      100, 300, 800, 2500),
        ("UPI Info API",      "UPI ID / number lookup",           "upi",        "upi",       ["upi"],      80,  250, 700, 2000),
        ("Voter ID API",      "Voter ID details",                 "voter",      "voter",     ["id"],       120, 350, 900, 3000),
        ("IFSC Info API",     "Bank IFSC lookup",                 "ifsc",       "ifsc",      ["ifsc"],     50,  150, 400, 1200),
        ("Pincode API",       "Pincode details",                  "pincode",    "pincode",   ["pin"],      50,  150, 400, 1200),
        ("IP Info API",       "IP address information",           "ip",         "ip",        ["ip"],       40,  120, 300, 1000),
        ("GSTIN → PAN API",   "Convert GSTIN to PAN",             "gstin2pan",  "gstin2pan", ["gstin"],    100, 300, 800, 2500),
        ("FASTag API",        "FASTag details",                   "fastag",     "fastag",    ["vehicle"],  100, 300, 800, 2500),
        ("RC PDF API",        "Download vehicle RC PDF",          "rcpdf",      "rcpdf",     ["vehicle"],  120, 350, 900, 3000),
    ]
    for name, desc, endpoint, path, params, wp, mp, tp, lp in presets:
        db_exec(
            "INSERT INTO apis(name,description,endpoint,upstream_url,upstream_method,"
            "upstream_params,upstream_key,upstream_key_param,weekly_price,monthly_price,"
            "three_month_price,lifetime_price,enabled,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
            (name, desc, endpoint, f"{UPSTREAM_BASE}/{path}", "GET",
             json.dumps(params), UPSTREAM_KEY, "key",
             wp, mp, tp, lp, now_iso())
        )

# ============================================================
# HELPERS
# ============================================================
def gen_api_key():
    return "AK-" + secrets.token_hex(20).upper()

def gen_txn_id(prefix="TXN"):
    return f"{prefix}{int(time.time())}{secrets.token_hex(3).upper()}"

def get_base_url():
    u = get_setting("website_url", BASE_URL).rstrip("/")
    if u and u.startswith("http"):
        return u
    return request.host_url.rstrip("/") if request else ""

def ensure_user(chat_id, username="", first_name=""):
    row = db_one("SELECT * FROM users WHERE chat_id=?", (chat_id,))
    if not row:
        db_exec("INSERT INTO users(chat_id,username,first_name,registered_at) VALUES(?,?,?,?)",
                (chat_id, username or "", first_name or "", now_iso()))
        row = db_one("SELECT * FROM users WHERE chat_id=?", (chat_id,))
    else:
        if username and username != row["username"]:
            db_exec("UPDATE users SET username=?, first_name=? WHERE chat_id=?",
                    (username, first_name or row["first_name"], chat_id))
    return row

def get_user(chat_id):
    return db_one("SELECT * FROM users WHERE chat_id=?", (chat_id,))

def get_reseller_price():
    try: return float(get_setting("reseller_price", RESELLER_PRICE_DEF))
    except Exception: return RESELLER_PRICE_DEF

def get_reseller_discount():
    try: return float(get_setting("reseller_discount", RESELLER_DISC_DEF))
    except Exception: return RESELLER_DISC_DEF

def support_user():
    return get_setting("support_username", SUPPORT_USERNAME).lstrip("@")

def website_url():
    u = get_setting("website_url", BASE_URL).rstrip("/")
    return u if u.startswith("http") else ""

def fmt_inr(x):
    return f"₹{float(x):,.2f}"

def plan_duration(plan):
    if plan == "weekly":   return timedelta(days=7)
    if plan == "monthly":  return timedelta(days=30)
    if plan == "three":    return timedelta(days=90)
    if plan == "lifetime": return None
    return timedelta(days=30)

def plan_label(plan):
    return {"weekly": "Weekly · 7 days", "monthly": "Monthly · 30 days",
            "three": "3 Months · 90 days", "lifetime": "Lifetime"}.get(plan, plan)

def plan_price(api, plan):
    return float({
        "weekly":   api.get("weekly_price", 0),
        "monthly":  api.get("monthly_price", 0),
        "three":    api.get("three_month_price", 0),
        "lifetime": api.get("lifetime_price", 0),
    }.get(plan, 0))

def user_discount(user):
    if user and int(user.get("is_reseller") or 0) == 1:
        return get_reseller_discount()
    return 0.0

def admin_log(action, details=""):
    try:
        db_exec("INSERT INTO admin_logs(admin_id,action,details,ts) VALUES(?,?,?,?)",
                (ADMIN_ID, action, str(details)[:500], now_iso()))
    except Exception:
        pass

def esc(s):
    if s is None: return ""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

# ============================================================
# TELEGRAM SYNC API
# ============================================================
def tg_api(method, **params):
    try:
        r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
                          json=params, timeout=15)
        return r.json()
    except Exception as e:
        log.warning(f"tg_api {method} failed: {e}")
        return {"ok": False, "description": str(e)}

def tg_send(chat_id, text, reply_markup=None):
    p = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
         "disable_web_page_preview": True}
    if reply_markup: p["reply_markup"] = reply_markup
    return tg_api("sendMessage", **p)

def tg_delete(chat_id, message_id):
    try: return tg_api("deleteMessage", chat_id=chat_id, message_id=message_id)
    except Exception: return {"ok": False}

# ============================================================
# WALLET ATOMIC OPERATIONS
# ============================================================
def wallet_credit(user_id, amount, txn_type="topup", description="", ref_id=""):
    amount = round(float(amount), 2)
    if amount <= 0:
        return False, 0, "Invalid amount"
    c = _connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT wallet_balance FROM users WHERE chat_id=?", (user_id,)).fetchone()
        if not row:
            c.rollback(); return False, 0, "User not found"
        old_bal = float(row["wallet_balance"] or 0)
        new_bal = round(old_bal + amount, 2)
        c.execute("UPDATE users SET wallet_balance=?, total_added=COALESCE(total_added,0)+? WHERE chat_id=?",
                  (new_bal, amount if txn_type == "topup" else 0, user_id))
        c.execute("INSERT INTO wallet_transactions(user_id,txn_type,amount,balance_after,status,ref_id,description,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?)",
                  (user_id, txn_type, amount, new_bal, "success", ref_id, description, now_iso()))
        c.commit()
        return True, new_bal, None
    except Exception as e:
        try: c.rollback()
        except Exception: pass
        return False, 0, str(e)
    finally:
        c.close()

def wallet_debit(user_id, amount, txn_type="purchase", description="", ref_id=""):
    amount = round(float(amount), 2)
    if amount <= 0:
        return False, 0, "Invalid amount"
    c = _connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT wallet_balance FROM users WHERE chat_id=?", (user_id,)).fetchone()
        if not row:
            c.rollback(); return False, 0, "User not found"
        old_bal = float(row["wallet_balance"] or 0)
        if old_bal < amount:
            c.rollback(); return False, old_bal, "Insufficient balance"
        new_bal = round(old_bal - amount, 2)
        c.execute("UPDATE users SET wallet_balance=?, total_spent=COALESCE(total_spent,0)+? WHERE chat_id=?",
                  (new_bal, amount, user_id))
        c.execute("INSERT INTO wallet_transactions(user_id,txn_type,amount,balance_after,status,ref_id,description,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?)",
                  (user_id, txn_type, -amount, new_bal, "success", ref_id, description, now_iso()))
        c.commit()
        return True, new_bal, None
    except Exception as e:
        try: c.rollback()
        except Exception: pass
        return False, 0, str(e)
    finally:
        c.close()

def complete_purchase_logic(user_id, api_id, plan, key_name, owner_name, payment_method="wallet"):
    """Shared purchase logic for both Web and Bot."""
    api = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not api:
        return False, "API not available", None
    user = get_user(user_id)
    if not user:
        return False, "User not found", None
    base_price = plan_price(api, plan)
    if base_price <= 0:
        return False, "Plan not available", None
    disc = user_discount(user)
    price = round(base_price * (1 - disc), 2)
    if float(user["wallet_balance"] or 0) < price:
        return False, f"Insufficient wallet balance. Need {fmt_inr(price)}", None

    order_ref = gen_txn_id("ORD")
    ok, new_bal, err = wallet_debit(
        user_id, price, "purchase",
        f"Purchase {api['name']} · {plan_label(plan)}", order_ref
    )
    if not ok:
        return False, err or "Payment failed", None

    api_key = gen_api_key()
    dur = plan_duration(plan)
    expires_at = (datetime.now(timezone.utc) + dur).isoformat(timespec="seconds") if dur else None

    key_id = db_exec(
        "INSERT INTO api_keys(api_key,user_id,api_id,key_name,owner_name,plan,created_at,expires_at,status) "
        "VALUES(?,?,?,?,?,?,?,?,'active')",
        (api_key, user_id, api_id, key_name, owner_name, plan, now_iso(), expires_at)
    )
    db_exec(
        "INSERT INTO orders(order_ref,user_id,api_id,api_key_id,plan,amount,payment_method,status,created_at,expires_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (order_ref, user_id, api_id, key_id, plan, price, payment_method, "completed",
         now_iso(), expires_at)
    )

    base = website_url() or get_base_url() or "https://yourdomain.com"
    url = f"{base.rstrip('/')}/api/{api['endpoint']}?key={api_key}"
    result = {
        "order_ref": order_ref,
        "api_id": api_id,
        "api_name": api["name"],
        "endpoint": api["endpoint"],
        "plan": plan,
        "plan_label": plan_label(plan),
        "amount": price,
        "key_name": key_name,
        "owner_name": owner_name,
        "api_key": api_key,
        "api_url": url,
        "expires_at": expires_at,
        "new_balance": new_bal,
        "created_at": now_iso(),
    }
    return True, None, result

# ============================================================
# RAZORPAY
# ============================================================
def verify_razorpay_signature(raw_body, signature):
    if not signature: return False
    expected = hmac.new(RAZORPAY_WEBHOOK_SEC.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)

def create_razorpay_qr(chat_id, amount_inr):
    amount_paise = int(round(float(amount_inr) * 100))
    txn_id = gen_txn_id("TOPUP")
    notes = {"txn_id": txn_id, "chat_id": str(chat_id), "purpose": "wallet_topup"}
    try:
        qr = rzp_client.qrcode.create({
            "type": "upi_qr",
            "name": f"Wallet Topup - {chat_id}",
            "usage": "single_use",
            "fixed_amount": True,
            "payment_amount": amount_paise,
            "description": f"Wallet topup for user {chat_id}",
            "notes": notes,
        })
        db_exec(
            "INSERT INTO payments(txn_id,user_id,amount,razorpay_qr_id,status,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (txn_id, chat_id, float(amount_inr), qr.get("id"), "pending", now_iso())
        )
        return txn_id, qr, None
    except Exception as e:
        log.warning(f"Razorpay QR failed: {e}; trying payment link fallback")
        return create_razorpay_link(chat_id, amount_inr, existing_txn_id=txn_id)

def create_razorpay_link(chat_id, amount_inr, existing_txn_id=None):
    amount_paise = int(round(float(amount_inr) * 100))
    txn_id = existing_txn_id or gen_txn_id("TOPUP")
    notes = {"txn_id": txn_id, "chat_id": str(chat_id), "purpose": "wallet_topup"}
    try:
        link = rzp_client.payment_link.create({
            "amount": amount_paise,
            "currency": "INR",
            "description": f"Wallet topup for user {chat_id}",
            "customer": {"name": f"User {chat_id}"},
            "notify": {"sms": False, "email": False},
            "reminder_enable": False,
            "notes": notes,
        })
        db_exec(
            "INSERT INTO payments(txn_id,user_id,amount,razorpay_qr_id,status,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (txn_id, chat_id, float(amount_inr), link.get("id"), "pending", now_iso())
        )
        return txn_id, link, None
    except Exception as e:
        return None, None, str(e)

# ============================================================
# FLASK WEB + API SERVER
# ============================================================
flask_app = Flask(__name__)
flask_app.secret_key = SECRET_KEY
flask_app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    JSON_SORT_KEYS=False,
    MAX_CONTENT_LENGTH=100 * 1024 * 1024
)

def web_user():
    cid = session.get("user_id")
    if not cid:
        return None
    return get_user(cid)

def web_admin_required(fn):
    def wrapper(*a, **kw):
        if not session.get("is_admin"):
            return jsonify(ok=False, error="Admin login required"), 401
        return fn(*a, **kw)
    return wrapper

@flask_app.route("/health")
def health():
    return jsonify(ok=True, service="apishop", time=now_iso(), db=DB_PATH), 200

@flask_app.route("/")
def index_page():
    return Response(WEB_HTML, content_type="text/html; charset=utf-8")

@flask_app.route("/admin")
def admin_page():
    return Response(WEB_HTML, content_type="text/html; charset=utf-8")

@flask_app.route("/media/tutorial")
def media_tutorial():
    row = db_one("SELECT * FROM tutorial_videos ORDER BY id DESC LIMIT 1")
    if not row:
        return jsonify(ok=False, error="No tutorial"), 404
    fid = row["file_id"]
    if fid.startswith("http://") or fid.startswith("https://"):
        return redirect(fid)
    # If local file exists
    if os.path.exists(TUTORIAL_LOCAL_PATH):
        return send_file(TUTORIAL_LOCAL_PATH, mimetype="video/mp4")
    # Fetch from Telegram file_id
    try:
        r = requests.get(f"https://api.telegram.org/bot{BOT_TOKEN}/getFile",
                         params={"file_id": fid}, timeout=15).json()
        if r.get("ok"):
            file_path = r["result"]["file_path"]
            file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
            resp = requests.get(file_url, stream=True, timeout=30)
            return Response(resp.iter_content(chunk_size=65536),
                            content_type=resp.headers.get("Content-Type", "video/mp4"))
    except Exception as e:
        log.warning(f"media tutorial error: {e}")
    return jsonify(ok=False, error="Tutorial unavailable"), 404

# ---------------- WEB AUTH ----------------
@flask_app.route("/web/api/session")
def web_session():
    u = web_user()
    return jsonify(
        ok=True,
        logged_in=bool(u),
        is_admin=bool(session.get("is_admin")),
        user=public_user(u) if u else None,
        settings=public_settings()
    )

def public_settings():
    return {
        "support_username": support_user(),
        "website_url": website_url() or request.host_url.rstrip("/"),
        "reseller_price": get_reseller_price(),
        "reseller_discount": get_reseller_discount(),
        "min_topup": float(get_setting("min_topup", MIN_TOPUP)),
        "max_topup": float(get_setting("max_topup", MAX_TOPUP)),
        "razorpay_key_id": RAZORPAY_KEY_ID,
        "has_tutorial": bool(db_one("SELECT id FROM tutorial_videos ORDER BY id DESC LIMIT 1")),
    }

def public_user(u):
    if not u: return None
    return {
        "chat_id": u["chat_id"],
        "username": u.get("web_username") or u.get("username") or f"user_{u['chat_id']}",
        "telegram_username": u.get("username") or "",
        "registered_at": u["registered_at"],
        "wallet_balance": round(float(u["wallet_balance"] or 0), 2),
        "total_added": round(float(u["total_added"] or 0), 2),
        "total_spent": round(float(u["total_spent"] or 0), 2),
        "is_reseller": bool(int(u["is_reseller"] or 0)),
        "reseller_status": u.get("reseller_status") or "none",
    }

@flask_app.route("/web/api/register", methods=["POST"])
def web_register():
    d = request.get_json(silent=True) or {}
    username = (d.get("username") or "").strip()
    password = (d.get("password") or "").strip()
    tg_id_raw = str(d.get("telegram_id") or "").strip()
    if len(username) < 3 or len(password) < 4:
        return jsonify(ok=False, error="Username >= 3 chars and password >= 4 chars required"), 400
    if db_one("SELECT chat_id FROM users WHERE lower(web_username)=lower(?) OR lower(username)=lower(?)",
              (username, username)):
        return jsonify(ok=False, error="Username already taken"), 409

    if tg_id_raw:
        try: chat_id = int(tg_id_raw)
        except Exception: return jsonify(ok=False, error="Invalid Telegram ID"), 400
        existing = get_user(chat_id)
        if existing and existing.get("web_pass_hash"):
            return jsonify(ok=False, error="This Telegram ID already has web login"), 409
        if not existing:
            ensure_user(chat_id, username, username)
    else:
        # allocate synthetic negative or high ID for web-only user
        row = db_one("SELECT MAX(chat_id) m FROM users")
        m = row["m"] if row and row["m"] else 100000000
        chat_id = max(100000000, int(m) + 1) if int(m) >= 0 else 100000001
        while get_user(chat_id):
            chat_id += 1
        ensure_user(chat_id, username, username)

    pw_hash = generate_password_hash(password)
    db_exec("UPDATE users SET web_username=?, web_pass_hash=? WHERE chat_id=?",
            (username, pw_hash, chat_id))
    session["user_id"] = chat_id
    return jsonify(ok=True, user=public_user(get_user(chat_id)))

@flask_app.route("/web/api/login", methods=["POST"])
def web_login():
    d = request.get_json(silent=True) or {}
    ident = (d.get("username") or "").strip()
    password = (d.get("password") or "").strip()
    if not ident or not password:
        return jsonify(ok=False, error="Enter username and password"), 400

    # Admin web login
    if ident == ADMIN_USER and password == ADMIN_PASS:
        session["is_admin"] = True
        session["admin_username"] = ident
        admin_id_row = get_user(ADMIN_ID) or ensure_user(ADMIN_ID, ADMIN_USER, "Admin")
        session["user_id"] = ADMIN_ID
        return jsonify(ok=True, is_admin=True, user=public_user(get_user(ADMIN_ID)))

    u = db_one(
        "SELECT * FROM users WHERE lower(web_username)=lower(?) OR lower(username)=lower(?) OR CAST(chat_id AS TEXT)=?",
        (ident, ident, ident)
    )
    if not u or not u.get("web_pass_hash"):
        return jsonify(ok=False, error="Invalid credentials. If you only use Telegram bot, register here with your Chat ID."), 401
    if not check_password_hash(u["web_pass_hash"], password):
        return jsonify(ok=False, error="Invalid username or password"), 401

    session["user_id"] = u["chat_id"]
    return jsonify(ok=True, is_admin=(u["chat_id"] == ADMIN_ID), user=public_user(u))

@flask_app.route("/web/api/logout", methods=["POST"])
def web_logout():
    session.clear()
    return jsonify(ok=True)

# ---------------- WEB SHOP / PROFILE / ORDERS / WALLET ----------------
@flask_app.route("/web/api/shop")
def web_shop():
    u = web_user()
    disc = user_discount(u) if u else 0.0
    apis = db_fetch("SELECT * FROM apis WHERE enabled=1 ORDER BY id ASC")
    out = []
    for a in apis:
        plans = {}
        for p in ("weekly", "monthly", "three", "lifetime"):
            bp = plan_price(a, p)
            fp = round(bp * (1 - disc), 2) if bp > 0 else 0
            plans[p] = {"price": bp, "final": fp}
        out.append({
            "id": a["id"],
            "name": a["name"],
            "description": a["description"],
            "endpoint": a["endpoint"],
            "plans": plans,
        })
    return jsonify(ok=True, apis=out, reseller_discount=disc)

@flask_app.route("/web/api/buy", methods=["POST"])
def web_buy():
    u = web_user()
    if not u:
        return jsonify(ok=False, error="Please login first"), 401
    d = request.get_json(silent=True) or {}
    api_id = d.get("api_id")
    plan = (d.get("plan") or "").strip().lower()
    key_name = (d.get("key_name") or "").strip()
    owner_name = (d.get("owner_name") or "").strip()
    if not api_id or plan not in ("weekly", "monthly", "three", "lifetime"):
        return jsonify(ok=False, error="Select a valid API and plan"), 400
    if len(key_name) < 2 or len(owner_name) < 2:
        return jsonify(ok=False, error="Enter valid API key name and owner name"), 400
    ok, err, res = complete_purchase_logic(
        u["chat_id"], int(api_id), plan, key_name, owner_name, "wallet"
    )
    if not ok:
        return jsonify(ok=False, error=err), 400

    # Also notify on Telegram if real chat_id
    if 0 < int(u["chat_id"]) < 100000000:
        tg_send(u["chat_id"],
                f"🎉 <b>PURCHASE SUCCESSFUL (Web)</b>\n\n"
                f"📦 API: <b>{esc(res['api_name'])}</b>\n"
                f"📅 Plan: {res['plan_label']}\n"
                f"🔑 Key: <code>{res['api_key']}</code>\n"
                f"🔗 URL: <code>{res['api_url']}</code>")
    return jsonify(ok=True, purchase=res, user=public_user(get_user(u["chat_id"])))

@flask_app.route("/web/api/profile")
def web_profile():
    u = web_user()
    if not u:
        return jsonify(ok=False, error="Login required"), 401
    cid = u["chat_id"]
    keys = db_fetch(
        "SELECT k.*, a.name AS api_name, a.endpoint FROM api_keys k "
        "LEFT JOIN apis a ON a.id=k.api_id WHERE k.user_id=? ORDER BY k.id DESC", (cid,)
    )
    orders = db_fetch(
        "SELECT o.*, a.name AS api_name FROM orders o "
        "LEFT JOIN apis a ON a.id=o.api_id WHERE o.user_id=? ORDER BY o.id DESC LIMIT 100", (cid,)
    )
    txns = db_fetch(
        "SELECT * FROM wallet_transactions WHERE user_id=? ORDER BY id DESC LIMIT 100", (cid,)
    )
    base = website_url() or request.host_url.rstrip("/")
    keys_out = []
    for k in keys:
        k2 = dict(k)
        k2["api_url"] = f"{base.rstrip('/')}/api/{k['endpoint']}?key={k['api_key']}"
        keys_out.append(k2)
    return jsonify(ok=True, user=public_user(u), keys=keys_out, orders=orders, txns=txns)

@flask_app.route("/web/api/buy_reseller", methods=["POST"])
def web_buy_reseller():
    u = web_user()
    if not u:
        return jsonify(ok=False, error="Login required"), 401
    if int(u["is_reseller"] or 0):
        return jsonify(ok=False, error="Already a reseller"), 400
    price = get_reseller_price()
    ok, new_bal, err = wallet_debit(u["chat_id"], price, "reseller_purchase",
                                    "Reseller registration")
    if not ok:
        return jsonify(ok=False, error=err), 400
    db_exec("UPDATE users SET is_reseller=1, reseller_status='active', reseller_paid_at=? WHERE chat_id=?",
            (now_iso(), u["chat_id"]))
    db_exec("INSERT INTO resellers(user_id,status,paid_amount,registered_at) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET status='active', paid_amount=excluded.paid_amount",
            (u["chat_id"], "active", price, now_iso()))
    return jsonify(ok=True, user=public_user(get_user(u["chat_id"])))

# ---------------- WEB ADD FUNDS (RAZORPAY QR) ----------------
@flask_app.route("/web/api/fund/create", methods=["POST"])
def web_fund_create():
    u = web_user()
    if not u:
        return jsonify(ok=False, error="Login required"), 401
    d = request.get_json(silent=True) or {}
    try: amt = float(d.get("amount") or 0)
    except Exception: amt = 0
    min_t = float(get_setting("min_topup", MIN_TOPUP))
    max_t = float(get_setting("max_topup", MAX_TOPUP))
    if amt < min_t or amt > max_t:
        return jsonify(ok=False, error=f"Amount must be between {fmt_inr(min_t)} and {fmt_inr(max_t)}"), 400

    txn_id, qr_or_link, err = create_razorpay_qr(u["chat_id"], amt)
    if err or not txn_id:
        return jsonify(ok=False, error=f"Razorpay error: {err}"), 500

    qr_image_url = qr_or_link.get("image_url")
    short_url = qr_or_link.get("short_url")
    return jsonify(
        ok=True,
        txn_id=txn_id,
        amount=amt,
        qr_image_url=qr_image_url,
        payment_url=short_url,
        razorpay_qr_id=qr_or_link.get("id"),
    )

@flask_app.route("/web/api/fund/status/<txn_id>")
def web_fund_status(txn_id):
    u = web_user()
    if not u:
        return jsonify(ok=False, error="Login required"), 401
    p = db_one("SELECT * FROM payments WHERE txn_id=? AND user_id=?", (txn_id, u["chat_id"]))
    if not p:
        return jsonify(ok=False, error="Transaction not found"), 404
    usr = get_user(u["chat_id"])
    return jsonify(
        ok=True,
        txn_id=txn_id,
        status=p["status"],
        amount=p["amount"],
        wallet_balance=round(float(usr["wallet_balance"] or 0), 2)
    )

# ---------------- WEB ADMIN API ----------------
@flask_app.route("/web/api/admin/overview")
@web_admin_required
def adm_overview():
    total_users = db_one("SELECT COUNT(*) c FROM users")["c"]
    total_orders = db_one("SELECT COUNT(*) c FROM orders")["c"]
    total_revenue = db_one("SELECT COALESCE(SUM(amount),0) s FROM orders WHERE status='completed'")["s"]
    active_keys = db_one("SELECT COUNT(*) c FROM api_keys WHERE status='active'")["c"]
    expired_keys = db_one("SELECT COUNT(*) c FROM api_keys WHERE status='expired'")["c"]
    resellers = db_one("SELECT COUNT(*) c FROM users WHERE is_reseller=1")["c"]
    deposits = db_one("SELECT COALESCE(SUM(amount),0) s FROM wallet_transactions WHERE txn_type='topup'")["s"]
    today = datetime.now(timezone.utc).date().isoformat()
    today_rev = db_one("SELECT COALESCE(SUM(amount),0) s FROM orders WHERE substr(created_at,1,10)=?", (today,))["s"]
    today_orders = db_one("SELECT COUNT(*) c FROM orders WHERE substr(created_at,1,10)=?", (today,))["c"]
    return jsonify(
        ok=True,
        total_users=total_users,
        total_orders=total_orders,
        total_revenue=round(float(total_revenue), 2),
        total_deposits=round(float(deposits), 2),
        active_keys=active_keys,
        expired_keys=expired_keys,
        resellers=resellers,
        today_revenue=round(float(today_rev), 2),
        today_orders=today_orders,
    )

@flask_app.route("/web/api/admin/apis", methods=["GET", "POST"])
@web_admin_required
def adm_apis():
    if request.method == "GET":
        return jsonify(ok=True, apis=db_fetch("SELECT * FROM apis ORDER BY id ASC"))
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    endpoint = re.sub(r"[^a-z0-9_-]", "", (d.get("endpoint") or "").lower())
    upstream_url = (d.get("upstream_url") or "").strip()
    if not name or not endpoint or not upstream_url.startswith("http"):
        return jsonify(ok=False, error="Valid name, endpoint slug, and upstream URL required"), 400
    if db_one("SELECT id FROM apis WHERE endpoint=?", (endpoint,)):
        return jsonify(ok=False, error="Endpoint slug already exists"), 409
    params = d.get("upstream_params") or []
    if isinstance(params, str):
        params = [x.strip() for x in params.split(",") if x.strip()]
    api_id = db_exec(
        "INSERT INTO apis(name,description,endpoint,upstream_url,upstream_method,"
        "upstream_params,upstream_key,upstream_key_param,weekly_price,monthly_price,"
        "three_month_price,lifetime_price,enabled,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
        (name, (d.get("description") or "").strip(), endpoint,
         upstream_url, (d.get("upstream_method") or "GET").upper(),
         json.dumps(params), (d.get("upstream_key") or UPSTREAM_KEY).strip(),
         (d.get("upstream_key_param") or "key").strip(),
         float(d.get("weekly_price") or 0), float(d.get("monthly_price") or 0),
         float(d.get("three_month_price") or 0), float(d.get("lifetime_price") or 0),
         now_iso())
    )
    return jsonify(ok=True, id=api_id)

@flask_app.route("/web/api/admin/apis/<int:api_id>", methods=["PATCH", "DELETE"])
@web_admin_required
def adm_api_modify(api_id):
    api = db_one("SELECT * FROM apis WHERE id=?", (api_id,))
    if not api:
        return jsonify(ok=False, error="Not found"), 404
    if request.method == "DELETE":
        db_exec("UPDATE apis SET enabled=0 WHERE id=?", (api_id,))
        return jsonify(ok=True)
    d = request.get_json(silent=True) or {}
    updates = {}
    for k in ("name", "description", "upstream_url", "upstream_method", "upstream_key"):
        if k in d: updates[k] = str(d[k]).strip()
    for k in ("weekly_price", "monthly_price", "three_month_price", "lifetime_price"):
        if k in d: updates[k] = float(d[k] or 0)
    if "enabled" in d: updates["enabled"] = 1 if d["enabled"] else 0
    if "upstream_params" in d:
        p = d["upstream_params"]
        if isinstance(p, str): p = [x.strip() for x in p.split(",") if x.strip()]
        updates["upstream_params"] = json.dumps(p)
    if updates:
        sets = ", ".join(f"{k}=?" for k in updates)
        db_exec(f"UPDATE apis SET {sets} WHERE id=?", tuple(updates.values()) + (api_id,))
    return jsonify(ok=True, api=db_one("SELECT * FROM apis WHERE id=?", (api_id,)))

@flask_app.route("/web/api/admin/customers")
@web_admin_required
def adm_customers():
    q = (request.args.get("q") or "").strip().lower()
    rows = db_fetch("SELECT * FROM users ORDER BY registered_at DESC LIMIT 200")
    if q:
        rows = [r for r in rows if q in str(r["chat_id"]) or q in (r.get("username") or "").lower()
                or q in (r.get("web_username") or "").lower()]
    return jsonify(ok=True, customers=rows)

@flask_app.route("/web/api/admin/funds", methods=["POST"])
@web_admin_required
def adm_funds():
    d = request.get_json(silent=True) or {}
    try: chat_id = int(d.get("chat_id"))
    except Exception: return jsonify(ok=False, error="Invalid Chat ID"), 400
    try: amount = float(d.get("amount"))
    except Exception: return jsonify(ok=False, error="Invalid amount"), 400
    mode = (d.get("mode") or "add").lower()
    if not get_user(chat_id):
        return jsonify(ok=False, error="Customer not found"), 404
    if mode == "add":
        ok, new_bal, err = wallet_credit(chat_id, amount, "admin_credit", f"Admin credit {ADMIN_ID}")
    else:
        ok, new_bal, err = wallet_debit(chat_id, amount, "admin_debit", f"Admin debit {ADMIN_ID}")
    if not ok:
        return jsonify(ok=False, error=err), 400
    if chat_id > 0:
        sign = "➕" if mode == "add" else "➖"
        tg_send(chat_id, f"💰 <b>Wallet Updated by Admin</b>\n{sign} {fmt_inr(amount)}\n💼 Balance: <b>{fmt_inr(new_bal)}</b>")
    return jsonify(ok=True, new_balance=new_bal)

@flask_app.route("/web/api/admin/keys")
@web_admin_required
def adm_keys():
    rows = db_fetch(
        "SELECT k.*, a.name AS api_name, a.endpoint FROM api_keys k "
        "LEFT JOIN apis a ON a.id=k.api_id ORDER BY k.id DESC LIMIT 200"
    )
    return jsonify(ok=True, keys=rows)

@flask_app.route("/web/api/admin/keys/<int:kid>", methods=["PATCH"])
@web_admin_required
def adm_key_update(kid):
    d = request.get_json(silent=True) or {}
    k = db_one("SELECT * FROM api_keys WHERE id=?", (kid,))
    if not k:
        return jsonify(ok=False, error="Key not found"), 404
    if "status" in d and d["status"] in ("active", "revoked", "expired"):
        db_exec("UPDATE api_keys SET status=? WHERE id=?", (d["status"], kid))
    return jsonify(ok=True, key=db_one("SELECT * FROM api_keys WHERE id=?", (kid,)))

@flask_app.route("/web/api/admin/orders")
@web_admin_required
def adm_orders():
    rows = db_fetch(
        "SELECT o.*, a.name AS api_name FROM orders o "
        "LEFT JOIN apis a ON a.id=o.api_id ORDER BY o.id DESC LIMIT 200"
    )
    return jsonify(ok=True, orders=rows)

@flask_app.route("/web/api/admin/tutorial", methods=["GET", "POST", "DELETE"])
@web_admin_required
def adm_tutorial():
    if request.method == "GET":
        rows = db_fetch("SELECT * FROM tutorial_videos ORDER BY id DESC LIMIT 5")
        return jsonify(ok=True, videos=rows,
                       url=f"{request.host_url.rstrip('/')}/media/tutorial")
    if request.method == "DELETE":
        db_exec("DELETE FROM tutorial_videos")
        return jsonify(ok=True)
    # POST: either file upload or URL / file_id
    url_val = (request.form.get("url") or "").strip()
    caption = (request.form.get("caption") or "How to purchase APIs").strip()
    f = request.files.get("video")
    if f:
        f.save(TUTORIAL_LOCAL_PATH)
        file_ref = "local"
        db_exec("INSERT INTO tutorial_videos(file_id,caption,uploaded_at) VALUES(?,?,?)",
                (file_ref, caption, now_iso()))
        return jsonify(ok=True, message="Tutorial video uploaded successfully!", url="/media/tutorial")
    if url_val:
        db_exec("INSERT INTO tutorial_videos(file_id,caption,uploaded_at) VALUES(?,?,?)",
                (url_val, caption, now_iso()))
        return jsonify(ok=True, message="Tutorial saved!", url="/media/tutorial")
    return jsonify(ok=False, error="Upload a video file or provide URL"), 400

@flask_app.route("/web/api/admin/settings", methods=["GET", "POST"])
@web_admin_required
def adm_settings():
    if request.method == "GET":
        return jsonify(ok=True, settings=public_settings())
    d = request.get_json(silent=True) or {}
    if "support_username" in d:
        set_setting("support_username", str(d["support_username"]).strip().lstrip("@"))
    if "website_url" in d:
        set_setting("website_url", str(d["website_url"]).strip().rstrip("/"))
    if "reseller_price" in d:
        set_setting("reseller_price", str(float(d["reseller_price"] or 0)))
    if "reseller_discount" in d:
        set_setting("reseller_discount", str(float(d["reseller_discount"] or 0)))
    return jsonify(ok=True, settings=public_settings())

@flask_app.route("/web/api/admin/broadcast", methods=["POST"])
@web_admin_required
def adm_broadcast():
    d = request.get_json(silent=True) or {}
    text = (d.get("text") or "").strip()
    if not text:
        return jsonify(ok=False, error="Message text required"), 400
    users = db_fetch("SELECT chat_id FROM users WHERE chat_id > 0 AND chat_id < 100000000")
    ok = 0; fail = 0
    for u in users:
        r = tg_send(u["chat_id"], esc(text))
        if r.get("ok"): ok += 1
        else: fail += 1
        time.sleep(0.03)
    return jsonify(ok=True, sent=ok, failed=fail)

# ---------------- RAZORPAY WEBHOOK ----------------
@flask_app.route("/razorpay/webhook", methods=["POST"])
def razorpay_webhook():
    raw = request.get_data()
    sig = request.headers.get("X-Razorpay-Signature", "")
    if not verify_razorpay_signature(raw, sig):
        log.warning("webhook: invalid signature")
        return jsonify(ok=False, error="invalid signature"), 400
    try:
        event = json.loads(raw.decode("utf-8"))
    except Exception:
        return jsonify(ok=False, error="bad json"), 400

    ev_type = event.get("event", "")
    try:
        if ev_type == "payment.captured":
            pe = event["payload"]["payment"]["entity"]
            notes = pe.get("notes") or {}
            txn_id = notes.get("txn_id")
            if txn_id:
                _finalize_topup(txn_id, pe.get("id"), pe.get("order_id"),
                                pe.get("amount", 0) / 100.0)
        elif ev_type == "payment.failed":
            pe = event["payload"]["payment"]["entity"]
            notes = pe.get("notes") or {}
            txn_id = notes.get("txn_id")
            if txn_id:
                db_exec("UPDATE payments SET status='failed' WHERE txn_id=? AND status='pending'",
                        (txn_id,))
        elif ev_type == "qr_code.credited":
            qe = event["payload"]["qr_code"]["entity"]
            notes = qe.get("notes") or {}
            txn_id = notes.get("txn_id")
            if txn_id:
                _finalize_topup(txn_id, qe.get("payment_id"), None,
                                qe.get("amount_paid", 0) / 100.0)
    except Exception as e:
        log.exception(f"webhook processing error: {e}")
        return jsonify(ok=False, error=str(e)), 500
    return jsonify(ok=True), 200

def _finalize_topup(txn_id, rp_payment_id, rp_order_id, paid_amount):
    c = _connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT * FROM payments WHERE txn_id=?", (txn_id,)).fetchone()
        if not row:
            c.rollback(); log.warning(f"payment not found: {txn_id}"); return
        if row["status"] == "completed":
            c.rollback(); log.info(f"payment already completed: {txn_id}"); return
        user_id = row["user_id"]
        amount = float(row["amount"])
        old_bal = float(c.execute("SELECT wallet_balance FROM users WHERE chat_id=?",
                                  (user_id,)).fetchone()[0] or 0)
        new_bal = round(old_bal + amount, 2)
        c.execute("UPDATE users SET wallet_balance=?, total_added=COALESCE(total_added,0)+? WHERE chat_id=?",
                  (new_bal, amount, user_id))
        c.execute("INSERT INTO wallet_transactions(user_id,txn_type,amount,balance_after,status,ref_id,description,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?)",
                  (user_id, "topup", amount, new_bal, "success", rp_payment_id or txn_id,
                   f"Razorpay topup {txn_id}", now_iso()))
        c.execute("UPDATE payments SET status='completed', razorpay_payment_id=?, "
                  "razorpay_order_id=?, completed_at=? WHERE txn_id=?",
                  (rp_payment_id, rp_order_id, now_iso(), txn_id))
        qr_msg_id = row["qr_message_id"]
        c.commit()
    except Exception as e:
        try: c.rollback()
        except Exception: pass
        log.exception(f"finalize_topup error: {e}")
        return
    finally:
        c.close()

    # Delete Telegram QR message if sent via bot
    if qr_msg_id and 0 < user_id < 100000000:
        tg_delete(user_id, qr_msg_id)

    if 0 < user_id < 100000000:
        msg = (
            "✅ <b>PAYMENT SUCCESSFUL!</b>\n\n"
            f"💰 Amount Added: <b>{fmt_inr(amount)}</b>\n"
            f"📊 Previous Balance: {fmt_inr(old_bal)}\n"
            f"💼 Current Balance: <b>{fmt_inr(new_bal)}</b>\n"
            f"🧾 Transaction ID: <code>{rp_payment_id or txn_id}</code>\n\n"
            f"<i>Thank you! Your wallet has been credited.</i>"
        )
        tg_send(user_id, msg,
                reply_markup={"inline_keyboard": [[
                    {"text": "◀️ Back to Menu", "callback_data": "main"}
                ]]})

# ---------------- API PROXY / VALIDATION ENGINE ----------------
@flask_app.route("/api/<path:endpoint>", methods=["GET", "POST"])
def api_proxy(endpoint):
    endpoint = endpoint.strip("/").split("/")[0]
    api = db_one("SELECT * FROM apis WHERE endpoint=?", (endpoint,))
    if not api:
        return jsonify(ok=False, error="endpoint not found"), 404
    if int(api.get("enabled") or 0) != 1:
        return jsonify(ok=False, error="API disabled"), 503

    key_val = (request.args.get("key") or "").strip()
    if not key_val and request.is_json:
        key_val = str((request.get_json(silent=True) or {}).get("key") or "").strip()
    if not key_val and request.form:
        key_val = str(request.form.get("key") or "").strip()
    if not key_val:
        return jsonify(ok=False, error="API key required"), 401

    key_row = db_one("SELECT * FROM api_keys WHERE api_key=?", (key_val,))
    if not key_row:
        return jsonify(ok=False, error="Invalid API key"), 401
    if int(key_row.get("api_id") or 0) != int(api["id"]):
        return jsonify(ok=False, error="Key not valid for this endpoint"), 403
    if key_row["status"] != "active":
        return jsonify(ok=False, error="API key is revoked or inactive"), 403
    exp = parse_iso(key_row["expires_at"])
    if exp and datetime.now(timezone.utc) >= exp:
        return jsonify(ok=False, error="API key expired"), 403

    upstream_params = {}
    try:
        declared = json.loads(api.get("upstream_params") or "[]")
    except Exception:
        declared = []
    for p in declared:
        v = request.args.get(p) or (request.form.get(p) if request.form else None)
        if v is None and request.is_json:
            v = (request.get_json(silent=True) or {}).get(p)
        if v is not None:
            upstream_params[p] = v
    for k, v in request.args.items():
        if k != "key" and k not in upstream_params:
            upstream_params[k] = v
    upstream_params[api.get("upstream_key_param") or "key"] = api.get("upstream_key") or ""

    try:
        if (api.get("upstream_method") or "GET").upper() == "POST":
            resp = requests.post(api["upstream_url"], data=upstream_params, timeout=40)
        else:
            resp = requests.get(api["upstream_url"], params=upstream_params, timeout=40)
        status_code = resp.status_code
        try:
            data = resp.json()
        except Exception:
            data = {"ok": True, "raw": resp.text[:5000]}
        is_ok = 200 <= status_code < 300
    except requests.Timeout:
        db_exec("UPDATE api_keys SET requests_total=requests_total+1, "
                "requests_fail=requests_fail+1, last_request_at=? WHERE id=?",
                (now_iso(), key_row["id"]))
        db_exec("INSERT INTO api_usage_logs(api_key_id,api_id,endpoint,status,ip,ts) "
                "VALUES(?,?,?,?,?,?)",
                (key_row["id"], api["id"], endpoint, "timeout",
                 request.headers.get("X-Forwarded-For", request.remote_addr or ""), now_iso()))
        return jsonify(ok=False, error="upstream timeout"), 504
    except Exception as e:
        db_exec("UPDATE api_keys SET requests_total=requests_total+1, "
                "requests_fail=requests_fail+1, last_request_at=? WHERE id=?",
                (now_iso(), key_row["id"]))
        return jsonify(ok=False, error=f"upstream error: {e}"), 502

    if is_ok:
        db_exec("UPDATE api_keys SET requests_total=requests_total+1, "
                "requests_ok=requests_ok+1, last_request_at=? WHERE id=?",
                (now_iso(), key_row["id"]))
    else:
        db_exec("UPDATE api_keys SET requests_total=requests_total+1, "
                "requests_fail=requests_fail+1, last_request_at=? WHERE id=?",
                (now_iso(), key_row["id"]))
    db_exec("INSERT INTO api_usage_logs(api_key_id,api_id,endpoint,status,ip,ts) "
            "VALUES(?,?,?,?,?,?)",
            (key_row["id"], api["id"], endpoint,
             "ok" if is_ok else f"http_{status_code}",
             request.headers.get("X-Forwarded-For", request.remote_addr or ""), now_iso()))

    return jsonify(data), status_code

def run_flask():
    log.info(f"Website & API listening on 0.0.0.0:{PORT}")
    flask_app.run(host="0.0.0.0", port=PORT, threaded=True, use_reloader=False)

app = flask_app

# ============================================================
# TELEGRAM BOT
# ============================================================
MAIN_KB = {
    "inline_keyboard": [
        [{"text": "🛒 API Shop", "callback_data": "shop"}],
        [{"text": "👤 My Profile", "callback_data": "profile"},
         {"text": "📦 My Orders", "callback_data": "orders_1"}],
        [{"text": "💰 My Wallet", "callback_data": "wallet"},
         {"text": "➕ Add Funds", "callback_data": "fund"}],
        [{"text": "📖 How to Purchase", "callback_data": "howto"},
         {"text": "🎬 Purchase Tutorial", "callback_data": "tutorial"}],
        [{"text": "🆘 Help & Support", "callback_data": "support"},
         {"text": "🤝 Become a Reseller", "callback_data": "reseller"}],
    ]
}

def kb_back(cb="main"):
    return {"inline_keyboard": [[{"text": "◀️ Back", "callback_data": cb}]]}

def kb_main():
    return MAIN_KB

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    ensure_user(u.id, u.username or "", u.first_name or "")
    context.user_data.clear()
    text = (
        "🌟 <b>Welcome to API Shop</b> 🌟\n\n"
        "Buy premium API access instantly from your wallet.\n"
        "Browse the shop, pick a subscription plan, and get your API key automatically.\n\n"
        "Use the menu below to get started 👇"
    )
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=kb_main())

async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("❌ Cancelled. Back to menu.", reply_markup=kb_main())

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    u = update.effective_user
    ensure_user(u.id, u.username or "", u.first_name or "")

    try:
        if data == "main":
            context.user_data.clear()
            await q.edit_message_text("🌟 <b>API Shop — Main Menu</b>\n\nChoose an option:",
                                      parse_mode="HTML", reply_markup=kb_main())
            return
        if data == "shop":
            await show_shop(q, context); return
        if data.startswith("api_"):
            await show_api_detail(q, context, int(data.split("_", 1)[1])); return
        if data.startswith("plan_"):
            _, api_id, plan = data.split("_", 2)
            await show_plan_summary(q, context, int(api_id), plan); return
        if data.startswith("buy_"):
            _, api_id, plan = data.split("_", 2)
            await start_buy_flow(q, context, int(api_id), plan); return
        if data == "profile":
            await show_profile(q, context); return
        if data.startswith("orders_"):
            await show_orders(q, context, int(data.split("_")[1])); return
        if data.startswith("order_"):
            await show_order_detail(q, context, int(data.split("_", 1)[1])); return
        if data == "wallet":
            await show_wallet(q, context); return
        if data.startswith("txns_"):
            await show_wallet_txns(q, context, int(data.split("_")[1])); return
        if data == "active_apis":
            await show_active_apis(q, context); return
        if data == "expired_apis":
            await show_expired_apis(q, context); return
        if data == "fund":
            await start_fund_flow(q, context); return
        if data == "howto":
            await show_howto(q, context); return
        if data == "tutorial":
            await show_tutorial(q, context); return
        if data == "support":
            await show_support(q, context); return
        if data == "reseller":
            await show_reseller(q, context); return
        if data == "reseller_buy":
            await start_reseller_purchase(q, context); return
        if data.startswith("chkpay_"):
            await handle_check_payment(q, context, data.split("_", 1)[1]); return
        if data.startswith("adm"):
            if u.id != ADMIN_ID:
                await q.edit_message_text("⛔ Access denied. Admin only.")
                return
            await handle_admin_callback(q, context, data); return
        await q.edit_message_text("Unknown option.", reply_markup=kb_back())
    except Exception as e:
        log.exception(f"callback error: {e}")
        try:
            await q.edit_message_text(f"⚠️ Error: {esc(str(e))}", reply_markup=kb_back())
        except Exception:
            pass

async def show_shop(q, context):
    apis = db_fetch("SELECT * FROM apis WHERE enabled=1 ORDER BY id ASC")
    if not apis:
        await q.edit_message_text("🛒 <b>API Shop</b>\n\nNo APIs available right now.",
                                  parse_mode="HTML", reply_markup=kb_back()); return
    rows = [[{"text": f"🔹 {a['name']}", "callback_data": f"api_{a['id']}"}] for a in apis]
    rows.append([{"text": "◀️ Back to Menu", "callback_data": "main"}])
    await q.edit_message_text("🛒 <b>API SHOP</b>\n\nSelect an API to view pricing and purchase:",
                              parse_mode="HTML", reply_markup={"inline_keyboard": rows})

async def show_api_detail(q, context, api_id):
    a = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not a:
        await q.edit_message_text("API not found.", reply_markup=kb_back("shop")); return
    user = get_user(q.from_user.id)
    disc = user_discount(user)
    def price_txt(v):
        if v <= 0: return "—"
        if disc > 0: return f"~~{fmt_inr(v)}~~ <b>{fmt_inr(v*(1-disc))}</b>"
        return fmt_inr(v)
    text = (
        f"📦 <b>{esc(a['name'])}</b>\n"
        f"<i>{esc(a['description'])}</i>\n\n"
        f"📡 Endpoint: <code>/api/{esc(a['endpoint'])}</code>\n"
        f"✅ Status: <b>Available</b>\n\n"
        f"<b>Choose a subscription plan:</b>"
    )
    rows = [
        [{"text": f"📅 Weekly — {price_txt(a['weekly_price'])}", "callback_data": f"plan_{api_id}_weekly"}],
        [{"text": f"📅 Monthly — {price_txt(a['monthly_price'])}", "callback_data": f"plan_{api_id}_monthly"}],
        [{"text": f"📅 3 Months — {price_txt(a['three_month_price'])}", "callback_data": f"plan_{api_id}_three"}],
        [{"text": f"♾️ Lifetime — {price_txt(a['lifetime_price'])}", "callback_data": f"plan_{api_id}_lifetime"}],
        [{"text": "◀️ Back to Shop", "callback_data": "shop"}],
    ]
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={"inline_keyboard": rows})

async def show_plan_summary(q, context, api_id, plan):
    a = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not a:
        await q.edit_message_text("API not found.", reply_markup=kb_back("shop")); return
    base_price = plan_price(a, plan)
    if base_price <= 0:
        await q.edit_message_text("⚠️ Plan not available.", reply_markup=kb_back(f"api_{api_id}")); return
    user = get_user(q.from_user.id)
    disc = user_discount(user)
    final = round(base_price * (1 - disc), 2)
    dur = plan_duration(plan)
    dur_str = "Permanent (Lifetime)" if dur is None else f"{dur.days} days"
    text = (
        f"🛒 <b>ORDER SUMMARY</b>\n\n"
        f"📦 API: <b>{esc(a['name'])}</b>\n"
        f"📅 Plan: <b>{plan_label(plan)}</b>\n"
        f"⏱ Duration: {dur_str}\n"
        f"💰 Price: <b>{fmt_inr(final)}</b>\n\n"
        f"💼 Your Wallet: <b>{fmt_inr(user['wallet_balance'])}</b>\n"
    )
    if float(user["wallet_balance"]) < final:
        text += f"\n⚠️ <b>Insufficient balance.</b> Need {fmt_inr(final - float(user['wallet_balance']))} more."
    rows = []
    if float(user["wallet_balance"]) >= final:
        rows.append([{"text": "✅ Buy Now", "callback_data": f"buy_{api_id}_{plan}"}])
    else:
        rows.append([{"text": "➕ Add Funds", "callback_data": "fund"}])
    rows.append([{"text": "◀️ Back", "callback_data": f"api_{api_id}"}])
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={"inline_keyboard": rows})

async def start_buy_flow(q, context, api_id, plan):
    a = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not a:
        await q.edit_message_text("API not found.", reply_markup=kb_back("shop")); return
    base_price = plan_price(a, plan)
    if base_price <= 0:
        await q.edit_message_text("⚠️ Plan not available.", reply_markup=kb_back(f"api_{api_id}")); return
    user = get_user(q.from_user.id)
    disc = user_discount(user)
    final = round(base_price * (1 - disc), 2)
    if float(user["wallet_balance"]) < final:
        await q.edit_message_text(
            f"❌ Insufficient balance. You need {fmt_inr(final)}.",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "➕ Add Funds", "callback_data": "fund"}],
                [{"text": "◀️ Back", "callback_data": f"plan_{api_id}_{plan}"}]]})
        return
    context.user_data["buy_state"] = "keyname"
    context.user_data["buy_data"] = {"api_id": api_id, "plan": plan, "price": final}
    await q.edit_message_text(
        "✏️ <b>Step 1/2 — API Key Name</b>\n\n"
        "Please enter a <b>name</b> for your API key (label).\n"
        "Example: <code>Rahul Instagram</code>\n\n"
        "Send /cancel to abort.",
        parse_mode="HTML",
        reply_markup={"inline_keyboard": [[{"text": "❌ Cancel", "callback_data": "main"}]]})

async def show_profile(q, context):
    user = get_user(q.from_user.id)
    active = db_one("SELECT COUNT(*) c FROM api_keys WHERE user_id=? AND status='active'", (user["chat_id"],))["c"]
    expired = db_one("SELECT COUNT(*) c FROM api_keys WHERE user_id=? AND status='expired'", (user["chat_id"],))["c"]
    total_orders = db_one("SELECT COUNT(*) c FROM orders WHERE user_id=?", (user["chat_id"],))["c"]
    text = (
        "👤 <b>MY PROFILE</b>\n\n"
        f"🆔 User ID: <code>{user['chat_id']}</code>\n"
        f"👤 Username: @{esc(user['username']) if user['username'] else '—'}\n"
        f"📅 Registered: {user['registered_at'][:10]}\n\n"
        f"💼 Wallet Balance: <b>{fmt_inr(user['wallet_balance'])}</b>\n"
        f"📥 Total Added: {fmt_inr(user['total_added'])}\n"
        f"📤 Total Spent: {fmt_inr(user['total_spent'])}\n\n"
        f"📦 Total Orders: <b>{total_orders}</b>\n"
        f"✅ Active APIs: <b>{active}</b>\n"
        f"⏰ Expired APIs: <b>{expired}</b>\n\n"
        f"🤝 Reseller: <b>{'YES ✅' if int(user['is_reseller'] or 0) else 'No'}</b>"
    )
    rows = [
        [{"text": "🔑 My Active APIs", "callback_data": "active_apis"},
         {"text": "⏰ Expired APIs", "callback_data": "expired_apis"}],
        [{"text": "📜 Wallet History", "callback_data": "txns_1"}],
        [{"text": "◀️ Back to Menu", "callback_data": "main"}],
    ]
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={"inline_keyboard": rows})

async def show_orders(q, context, page=1):
    PAGE = 5
    user_id = q.from_user.id
    total = db_one("SELECT COUNT(*) c FROM orders WHERE user_id=?", (user_id,))["c"]
    if total == 0:
        await q.edit_message_text("📦 No orders yet. Visit API Shop to buy.", reply_markup=kb_back()); return
    pages = max(1, (total + PAGE - 1) // PAGE)
    page = max(1, min(page, pages))
    rows_db = db_fetch(
        "SELECT o.*, a.name AS api_name FROM orders o LEFT JOIN apis a ON a.id=o.api_id "
        "WHERE o.user_id=? ORDER BY o.id DESC LIMIT ? OFFSET ?",
        (user_id, PAGE, (page - 1) * PAGE))
    lines = [f"📦 <b>MY ORDERS</b>  <i>(page {page}/{pages})</i>\n"]
    kb = []
    for r in rows_db:
        lines.append(f"• <b>{esc(r['order_ref'])}</b> — {esc(r['api_name'] or 'API')}\n"
                     f"   {plan_label(r['plan'])} · {fmt_inr(r['amount'])} · {r['status']}")
        kb.append([{"text": f"🔎 {r['order_ref']}", "callback_data": f"order_{r['id']}"}])
    nav = []
    if page > 1: nav.append({"text": "◀️ Prev", "callback_data": f"orders_{page-1}"})
    if page < pages: nav.append({"text": "Next ▶️", "callback_data": f"orders_{page+1}"})
    if nav: kb.append(nav)
    kb.append([{"text": "◀️ Back to Menu", "callback_data": "main"}])
    await q.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup={"inline_keyboard": kb})

async def show_order_detail(q, context, order_id):
    r = db_one("SELECT o.*, a.name AS api_name FROM orders o LEFT JOIN apis a ON a.id=o.api_id "
               "WHERE o.id=? AND o.user_id=?", (order_id, q.from_user.id))
    if not r:
        await q.edit_message_text("Order not found.", reply_markup=kb_back("orders_1")); return
    key_row = db_one("SELECT api_key FROM api_keys WHERE id=?", (r["api_key_id"],)) if r["api_key_id"] else None
    text = (
        f"🧾 <b>ORDER {esc(r['order_ref'])}</b>\n\n"
        f"📦 API: {esc(r['api_name'] or 'API')}\n"
        f"📅 Plan: {plan_label(r['plan'])}\n"
        f"💰 Amount: {fmt_inr(r['amount'])}\n"
        f"💳 Payment: {esc(r['payment_method'])}\n"
        f"📅 Purchased: {r['created_at'][:19]}\n"
        + (f"⏰ Expires: {r['expires_at'][:19]}\n" if r['expires_at'] else "♾️ Lifetime\n")
        + f"✅ Status: <b>{esc(r['status'])}</b>\n\n"
        + (f"🔑 Key: <code>{esc(key_row['api_key'])}</code>" if key_row else "")
    )
    await q.edit_message_text(text, parse_mode="HTML", reply_markup=kb_back("orders_1"))

async def show_wallet(q, context):
    user = get_user(q.from_user.id)
    text = (
        "💰 <b>MY WALLET</b>\n\n"
        f"💼 Balance: <b>{fmt_inr(user['wallet_balance'])}</b>\n"
        f"📥 Total Added: {fmt_inr(user['total_added'])}\n"
        f"📤 Total Spent: {fmt_inr(user['total_spent'])}\n")
    rows = [
        [{"text": "📜 Transaction History", "callback_data": "txns_1"}],
        [{"text": "➕ Add Funds", "callback_data": "fund"}],
        [{"text": "◀️ Back to Menu", "callback_data": "main"}],
    ]
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={"inline_keyboard": rows})

async def show_wallet_txns(q, context, page=1):
    PAGE = 8
    user_id = q.from_user.id
    total = db_one("SELECT COUNT(*) c FROM wallet_transactions WHERE user_id=?", (user_id,))["c"]
    if total == 0:
        await q.edit_message_text("No transactions yet.", reply_markup=kb_back("wallet")); return
    pages = max(1, (total + PAGE - 1) // PAGE)
    page = max(1, min(page, pages))
    rows_db = db_fetch(
        "SELECT * FROM wallet_transactions WHERE user_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
        (user_id, PAGE, (page - 1) * PAGE))
    lines = [f"📜 <b>WALLET HISTORY</b>  <i>({page}/{pages})</i>\n"]
    for t in rows_db:
        sign = "➕" if t["amount"] > 0 else "➖"
        lines.append(f"{sign} <b>{fmt_inr(abs(t['amount']))}</b> — {esc(t['txn_type'])} "
                     f"<i>{t['created_at'][:16]}</i>\n   Bal: {fmt_inr(t['balance_after'])}")
    kb = []
    nav = []
    if page > 1: nav.append({"text": "◀️", "callback_data": f"txns_{page-1}"})
    if page < pages: nav.append({"text": "▶️", "callback_data": f"txns_{page+1}"})
    if nav: kb.append(nav)
    kb.append([{"text": "◀️ Back", "callback_data": "wallet"}])
    await q.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup={"inline_keyboard": kb})

async def show_active_apis(q, context):
    rows_db = db_fetch(
        "SELECT k.*, a.name AS api_name, a.endpoint FROM api_keys k "
        "LEFT JOIN apis a ON a.id=k.api_id WHERE k.user_id=? AND k.status='active' ORDER BY k.id DESC",
        (q.from_user.id,))
    if not rows_db:
        await q.edit_message_text("🔑 No active APIs. Buy from API Shop.", reply_markup=kb_back("profile")); return
    base = website_url() or "https://yourdomain.com"
    lines = ["🔑 <b>MY ACTIVE APIs</b>\n"]
    for k in rows_db:
        url = f"{base.rstrip('/')}/api/{k['endpoint']}?key={k['api_key']}"
        exp = k["expires_at"][:19] if k["expires_at"] else "Lifetime"
        lines.append(
            f"\n📦 <b>{esc(k['api_name'] or 'API')}</b>\n"
            f"🏷 Name: {esc(k['key_name'])}\n"
            f"👤 Owner: {esc(k['owner_name'])}\n"
            f"🔑 <code>{k['api_key']}</code>\n"
            f"🔗 <code>{url}</code>\n"
            f"⏰ Expires: {exp}")
    await q.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_back("profile"))

async def show_expired_apis(q, context):
    rows_db = db_fetch(
        "SELECT k.*, a.name AS api_name FROM api_keys k LEFT JOIN apis a ON a.id=k.api_id "
        "WHERE k.user_id=? AND k.status!='active' ORDER BY k.id DESC LIMIT 30",
        (q.from_user.id,))
    if not rows_db:
        await q.edit_message_text("No expired APIs.", reply_markup=kb_back("profile")); return
    lines = ["⏰ <b>EXPIRED / INACTIVE APIs</b>\n"]
    for k in rows_db:
        lines.append(f"\n📦 {esc(k['api_name'] or 'API')} — {esc(k['key_name'])}\n"
                     f"   Key: <code>{k['api_key']}</code> · {k['status']}")
    await q.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_back("profile"))

async def start_fund_flow(q, context):
    min_t = float(get_setting("min_topup", MIN_TOPUP))
    max_t = float(get_setting("max_topup", MAX_TOPUP))
    context.user_data["fund_state"] = "amount"
    await q.edit_message_text(
        "➕ <b>ADD FUNDS</b>\n\n"
        f"Please enter the amount you want to add (₹).\n"
        f"Minimum: {fmt_inr(min_t)} · Maximum: {fmt_inr(max_t)}\n\n"
        f"You will receive a Razorpay QR code to complete payment.\n"
        f"Send /cancel to abort.",
        parse_mode="HTML",
        reply_markup={"inline_keyboard": [[{"text": "❌ Cancel", "callback_data": "main"}]]})

async def handle_check_payment(q, context, txn_id):
    p = db_one("SELECT * FROM payments WHERE txn_id=?", (txn_id,))
    if not p:
        await q.edit_message_text("Payment not found.", reply_markup=kb_back()); return
    if p["status"] == "completed":
        await q.edit_message_text("✅ Payment already credited to your wallet.", reply_markup=kb_back())
    elif p["status"] == "pending":
        await q.edit_message_text("⏳ Payment pending. Complete QR payment; wallet credits automatically.",
                                  reply_markup=kb_back())
    else:
        await q.edit_message_text(f"Payment status: {p['status']}", reply_markup=kb_back())

async def show_howto(q, context):
    text = (
        "📖 <b>HOW TO PURCHASE</b>\n\n"
        "1️⃣ Go to 🛒 <b>API Shop</b>\n"
        "2️⃣ Select the API you need\n"
        "3️⃣ Choose a subscription plan\n"
        "4️⃣ Click <b>Buy Now</b>\n"
        "5️⃣ Enter a key name and owner name\n"
        "6️⃣ Your API key & URL are generated instantly!\n\n"
        "🎬 Watch the purchase tutorial for a step-by-step demo.")
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": "🎬 Purchase Tutorial", "callback_data": "tutorial"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})

async def show_tutorial(q, context):
    rows = db_fetch("SELECT * FROM tutorial_videos ORDER BY id DESC LIMIT 1")
    if not rows:
        await q.edit_message_text("🎬 <b>Purchase Tutorial</b>\n\n<i>Purchase tutorial is currently unavailable.</i>",
                                  parse_mode="HTML", reply_markup=kb_back()); return
    vid = rows[0]
    fid = vid["file_id"]
    base = website_url()
    try:
        if fid == "local" and base:
            video_ref = f"{base.rstrip('/')}/media/tutorial"
        elif fid.startswith("http"):
            video_ref = fid
        else:
            video_ref = fid
        await context.bot.send_video(
            chat_id=q.from_user.id,
            video=video_ref,
            caption=esc(vid["caption"] or "How to purchase APIs"),
            parse_mode="HTML")
        await q.edit_message_text("🎬 Tutorial sent above! ☝️", reply_markup=kb_back())
    except Exception as e:
        await q.edit_message_text(f"🎬 Failed to send tutorial: {esc(str(e))}", reply_markup=kb_back())

async def show_support(q, context):
    sup = support_user()
    text = (
        "🆘 <b>HELP & SUPPORT</b>\n\n"
        f"👤 Support: @{esc(sup)}\n\n"
        "<b>FAQ:</b>\n"
        "• <b>How do I get an API key?</b> Buy any plan from API Shop.\n"
        "• <b>Payment failed?</b> Contact support with your Transaction ID.\n"
        "• <b>API not working?</b> Check your key & endpoint.\n"
        "• <b>Subscription expired?</b> Purchase a new plan from API Shop.")
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": f"👤 Contact @{sup}", "url": f"https://t.me/{sup}"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})

async def show_reseller(q, context):
    price = get_reseller_price()
    disc = int(get_reseller_discount() * 100)
    user = get_user(q.from_user.id)
    if int(user["is_reseller"] or 0):
        await q.edit_message_text(
            "🤝 <b>RESELLER PROGRAM</b>\n\n"
            f"✅ You are an active reseller!\n"
            f"🎁 Discount: {disc}% off all API purchases.\n"
            f"💼 Wallet: {fmt_inr(user['wallet_balance'])}",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "🛒 API Shop", "callback_data": "shop"}],
                [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})
        return
    text = (
        "🤝 <b>BECOME A RESELLER</b>\n\n"
        f"💰 One-time fee: <b>{fmt_inr(price)}</b>\n"
        f"🎁 Get {disc}% discount on all API purchases\n"
        f"💼 Your wallet: {fmt_inr(user['wallet_balance'])}\n")
    if float(user["wallet_balance"]) < price:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup={
            "inline_keyboard": [
                [{"text": "➕ Add Funds", "callback_data": "fund"}],
                [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})
        return
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": f"✅ Buy Reseller Access ({fmt_inr(price)})", "callback_data": "reseller_buy"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})

async def start_reseller_purchase(q, context):
    user_id = q.from_user.id
    price = get_reseller_price()
    user = get_user(user_id)
    if int(user["is_reseller"] or 0):
        await q.edit_message_text("You are already a reseller.", reply_markup=kb_back()); return
    ok, new_bal, err = wallet_debit(user_id, price, "reseller_purchase", "Reseller registration")
    if not ok:
        await q.edit_message_text(f"❌ {esc(err)}", reply_markup=kb_back()); return
    db_exec("UPDATE users SET is_reseller=1, reseller_status='active', reseller_paid_at=? WHERE chat_id=?",
            (now_iso(), user_id))
    db_exec("INSERT INTO resellers(user_id,status,paid_amount,registered_at) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET status='active', paid_amount=excluded.paid_amount",
            (user_id, "active", price, now_iso()))
    disc = int(get_reseller_discount() * 100)
    await q.edit_message_text(
        f"✅ <b>WELCOME TO RESELLER PROGRAM!</b>\n\n"
        f"💼 New wallet balance: {fmt_inr(new_bal)}\n"
        f"🎁 Discount: <b>{disc}%</b> on all API purchases",
        parse_mode="HTML",
        reply_markup={"inline_keyboard": [
            [{"text": "🛒 API Shop", "callback_data": "shop"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})

async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg: return
    if msg.video and update.effective_user.id == ADMIN_ID:
        await handle_admin_video(update, context); return
    if not msg.text: return
    text = msg.text.strip()
    if text.startswith("/cancel"):
        context.user_data.clear()
        await msg.reply_text("❌ Cancelled.", reply_markup=kb_main()); return

    if context.user_data.get("buy_state") == "keyname":
        if len(text) < 2 or len(text) > 60:
            await msg.reply_text("❌ Please enter a valid key name (2-60 chars)."); return
        context.user_data["buy_data"]["key_name"] = text
        context.user_data["buy_state"] = "ownername"
        await msg.reply_text("✏️ <b>Step 2/2 — Owner Name</b>\n\nEnter the API owner's name:",
                             parse_mode="HTML"); return

    if context.user_data.get("buy_state") == "ownername":
        if len(text) < 2 or len(text) > 60:
            await msg.reply_text("❌ Please enter a valid owner name (2-60 chars)."); return
        await complete_purchase_bot(msg, context, text); return

    if context.user_data.get("fund_state") == "amount":
        try: amt = float(text)
        except Exception:
            await msg.reply_text("❌ Please enter a number, e.g. 500"); return
        min_t = float(get_setting("min_topup", MIN_TOPUP))
        max_t = float(get_setting("max_topup", MAX_TOPUP))
        if amt < min_t or amt > max_t:
            await msg.reply_text(f"❌ Amount must be between {fmt_inr(min_t)} and {fmt_inr(max_t)}."); return
        context.user_data.pop("fund_state", None)
        await create_and_send_qr(msg, context, amt); return

    if update.effective_user.id == ADMIN_ID and await handle_admin_text(update, context, text):
        return

    await msg.reply_text("Use /start to open the main menu.")

async def complete_purchase_bot(msg, context, owner_name):
    chat_id = msg.from_user.id
    data = context.user_data.get("buy_data") or {}
    api_id = data.get("api_id")
    plan = data.get("plan")
    key_name = data.get("key_name")
    if not api_id or not plan:
        context.user_data.clear()
        await msg.reply_text("Session expired. Please start over.", reply_markup=kb_main()); return

    ok, err, res = complete_purchase_logic(chat_id, int(api_id), plan, key_name, owner_name, "wallet")
    context.user_data.clear()
    if not ok:
        await msg.reply_text(f"❌ {esc(err)}", reply_markup=kb_main()); return

    exp_str = res["expires_at"][:19].replace("T", " ") if res["expires_at"] else "Lifetime (Never expires)"
    text = (
        f"🎉 <b>PURCHASE SUCCESSFUL!</b>\n\n"
        f"📦 API: <b>{esc(res['api_name'])}</b>\n"
        f"📅 Plan: {res['plan_label']}\n"
        f"👤 Owner: {esc(owner_name)}\n"
        f"🏷 Key Name: {esc(key_name)}\n\n"
        f"🔑 <b>API KEY:</b>\n<code>{res['api_key']}</code>\n\n"
        f"🔗 <b>API URL:</b>\n<code>{res['api_url']}</code>\n\n"
        f"✅ Status: <b>ACTIVE</b>\n"
        f"⏰ Expires: {exp_str}\n"
        f"💼 New Balance: {fmt_inr(res['new_balance'])}\n"
        f"🧾 Order: <code>{res['order_ref']}</code>")
    await msg.reply_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": "📦 My Orders", "callback_data": "orders_1"}],
            [{"text": "◀️ Main Menu", "callback_data": "main"}]]})
    tg_send(ADMIN_ID,
            f"🛒 <b>New Purchase</b>\nUser: <code>{chat_id}</code>\n"
            f"API: {esc(res['api_name'])}\nPlan: {res['plan_label']}\n"
            f"Amount: {fmt_inr(res['amount'])}\nOrder: <code>{res['order_ref']}</code>")

async def create_and_send_qr(msg, context, amount):
    chat_id = msg.chat_id
    status_msg = await msg.reply_text("⏳ Creating Razorpay QR code...")
    txn_id, qr, err = create_razorpay_qr(chat_id, amount)
    if err or not txn_id:
        await status_msg.edit_text(f"❌ Failed to create payment QR.\nError: {esc(str(err))}")
        return
    image_url = qr.get("image_url")
    short_url = qr.get("short_url")
    if image_url:
        caption = (
            f"💳 <b>SCAN & PAY</b>\n\n"
            f"💰 Amount: <b>{fmt_inr(amount)}</b>\n"
            f"🧾 Txn ID: <code>{txn_id}</code>\n\n"
            f"Wallet credits <b>automatically</b> after payment.")
        qr_msg = await msg.reply_photo(
            image_url, caption=caption, parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "🔄 Check Payment", "callback_data": f"chkpay_{txn_id}"}],
                [{"text": "❌ Cancel", "callback_data": "main"}]]})
        db_exec("UPDATE payments SET qr_message_id=? WHERE txn_id=?", (qr_msg.message_id, txn_id))
        try: await status_msg.delete()
        except Exception: pass
    else:
        try: await status_msg.delete()
        except Exception: pass
        await msg.reply_text(
            f"💳 <b>Payment Link Created</b>\n\nAmount: <b>{fmt_inr(amount)}</b>\nTxn: <code>{txn_id}</code>",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": f"💳 Pay {fmt_inr(amount)}", "url": short_url}],
                [{"text": "❌ Cancel", "callback_data": "main"}]]})

# ---------------- BOT ADMIN ----------------
def admin_kb():
    return {"inline_keyboard": [
        [{"text": "📊 Statistics", "callback_data": "adm_stats"},
         {"text": "🔌 API Management", "callback_data": "adm_apis"}],
        [{"text": "👥 Customers", "callback_data": "adm_customers"},
         {"text": "📦 Orders", "callback_data": "adm_orders"}],
        [{"text": "💰 Add Funds", "callback_data": "adm_addfunds"},
         {"text": "💸 Deduct Funds", "callback_data": "adm_deductfunds"}],
        [{"text": "🎬 Tutorial Video", "callback_data": "adm_tutorial"},
         {"text": "📢 Broadcast", "callback_data": "adm_broadcast"}],
        [{"text": "◀️ Main Menu", "callback_data": "main"}]]}

async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Access denied."); return
    await update.message.reply_text("🛠️ <b>ADMIN PANEL</b>\n\nChoose an option:",
                                    parse_mode="HTML", reply_markup=admin_kb())

async def handle_admin_callback(q, context, data):
    if data == "adm":
        await q.edit_message_text("🛠️ <b>ADMIN PANEL</b>\n\nChoose an option:",
                                  parse_mode="HTML", reply_markup=admin_kb()); return
    if data == "adm_stats":
        ov = {
            "users": db_one("SELECT COUNT(*) c FROM users")["c"],
            "orders": db_one("SELECT COUNT(*) c FROM orders")["c"],
            "rev": db_one("SELECT COALESCE(SUM(amount),0) s FROM orders WHERE status='completed'")["s"],
            "active": db_one("SELECT COUNT(*) c FROM api_keys WHERE status='active'")["c"],
            "expired": db_one("SELECT COUNT(*) c FROM api_keys WHERE status='expired'")["c"],
            "resellers": db_one("SELECT COUNT(*) c FROM users WHERE is_reseller=1")["c"],
        }
        await q.edit_message_text(
            "📊 <b>ADMIN DASHBOARD</b>\n\n"
            f"👥 Users: <b>{ov['users']}</b>\n"
            f"📦 Orders: <b>{ov['orders']}</b>\n"
            f"💰 Revenue: <b>{fmt_inr(ov['rev'])}</b>\n"
            f"🔑 Active Keys: <b>{ov['active']}</b>\n"
            f"⏰ Expired Keys: <b>{ov['expired']}</b>\n"
            f"🤝 Resellers: <b>{ov['resellers']}</b>",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [[{"text": "◀️ Back", "callback_data": "adm"}]]}); return
    if data == "adm_addfunds":
        context.user_data["adm_state"] = "addfunds_chatid"
        await q.edit_message_text("💰 Enter customer's Telegram Chat ID:", parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return
    if data == "adm_deductfunds":
        context.user_data["adm_state"] = "deductfunds_chatid"
        await q.edit_message_text("💸 Enter customer's Telegram Chat ID:", parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return
    if data == "adm_tutorial":
        context.user_data["adm_state"] = "tutorial_upload"
        await q.edit_message_text("🎬 Send the tutorial video file now (or /cancel):",
                                  parse_mode="HTML", reply_markup=kb_back("adm")); return
    if data == "adm_broadcast":
        context.user_data["adm_state"] = "broadcast_text"
        await q.edit_message_text("📢 Send broadcast text message:", parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return
    if data == "adm_apis":
        apis = db_fetch("SELECT * FROM apis ORDER BY id ASC")
        lines = ["🔌 <b>APIs</b>\n"] + [f"• #{a['id']} {esc(a['name'])} (<code>{a['endpoint']}</code>)" for a in apis]
        lines.append("\nManage APIs from Web Admin Panel.")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_back("adm")); return
    if data == "adm_customers":
        users = db_fetch("SELECT * FROM users ORDER BY registered_at DESC LIMIT 15")
        lines = ["👥 <b>Recent Customers</b>\n"] + [
            f"• <code>{u['chat_id']}</code> @{esc(u['username'])} · {fmt_inr(u['wallet_balance'])}" for u in users]
        await q.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_back("adm")); return
    if data == "adm_orders":
        orders = db_fetch("SELECT o.*, a.name AS api_name FROM orders o LEFT JOIN apis a ON a.id=o.api_id ORDER BY o.id DESC LIMIT 15")
        lines = ["📦 <b>Recent Orders</b>\n"] + [
            f"• {esc(o['order_ref'])} · {esc(o['api_name'] or 'API')} · {fmt_inr(o['amount'])}" for o in orders]
        await q.edit_message_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_back("adm")); return
    await q.edit_message_text("Unknown admin option.", reply_markup=kb_back("adm"))

async def handle_admin_text(update, context, text):
    state = context.user_data.get("adm_state")
    if not state: return False
    if state == "addfunds_chatid":
        try: cid = int(text)
        except: await update.message.reply_text("❌ Invalid chat ID:"); return True
        if not get_user(cid): await update.message.reply_text("❌ User not found. Try again:"); return True
        context.user_data["adm_data"] = {"chat_id": cid}
        context.user_data["adm_state"] = "addfunds_amount"
        await update.message.reply_text("Enter amount to add (₹):"); return True
    if state == "addfunds_amount":
        try: amt = float(text)
        except: await update.message.reply_text("❌ Enter number:"); return True
        cid = context.user_data["adm_data"]["chat_id"]
        ok, new_bal, err = wallet_credit(cid, amt, "admin_credit", f"Admin credit {ADMIN_ID}")
        context.user_data.pop("adm_state", None)
        if ok:
            await update.message.reply_text(f"✅ Added {fmt_inr(amt)} to <code>{cid}</code>.\nNew balance: {fmt_inr(new_bal)}",
                                            parse_mode="HTML")
            tg_send(cid, f"💰 <b>Funds Added by Admin</b>\n➕ {fmt_inr(amt)}\n💼 Balance: <b>{fmt_inr(new_bal)}</b>")
        else:
            await update.message.reply_text(f"❌ {err}")
        return True
    if state == "deductfunds_chatid":
        try: cid = int(text)
        except: await update.message.reply_text("❌ Invalid chat ID:"); return True
        if not get_user(cid): await update.message.reply_text("❌ User not found. Try again:"); return True
        context.user_data["adm_data"] = {"chat_id": cid}
        context.user_data["adm_state"] = "deductfunds_amount"
        await update.message.reply_text("Enter amount to deduct (₹):"); return True
    if state == "deductfunds_amount":
        try: amt = float(text)
        except: await update.message.reply_text("❌ Enter number:"); return True
        cid = context.user_data["adm_data"]["chat_id"]
        ok, new_bal, err = wallet_debit(cid, amt, "admin_debit", f"Admin debit {ADMIN_ID}")
        context.user_data.pop("adm_state", None)
        if ok:
            await update.message.reply_text(f"✅ Deducted {fmt_inr(amt)} from <code>{cid}</code>.\nNew balance: {fmt_inr(new_bal)}",
                                            parse_mode="HTML")
            tg_send(cid, f"⚠️ <b>Funds Deducted by Admin</b>\n➖ {fmt_inr(amt)}\n💼 Balance: <b>{fmt_inr(new_bal)}</b>")
        else:
            await update.message.reply_text(f"❌ {err}")
        return True
    if state == "broadcast_text":
        users = db_fetch("SELECT chat_id FROM users WHERE chat_id > 0 AND chat_id < 100000000")
        ok = 0
        for u in users:
            if tg_send(u["chat_id"], esc(text)).get("ok"): ok += 1
            time.sleep(0.04)
        context.user_data.pop("adm_state", None)
        await update.message.reply_text(f"✅ Broadcast sent to {ok} users."); return True
    if state == "tutorial_upload":
        await update.message.reply_text("Please send a video message, or upload via Web Admin Panel.")
        return True
    return False

async def handle_admin_video(update, context):
    if update.effective_user.id != ADMIN_ID: return
    msg = update.message
    if msg.video:
        db_exec("INSERT INTO tutorial_videos(file_id,caption,uploaded_at) VALUES(?,?,?)",
                (msg.video.file_id, msg.caption or "How to purchase APIs", now_iso()))
        context.user_data.pop("adm_state", None)
        await msg.reply_text("✅ Tutorial video uploaded successfully!")

# ============================================================
# EXPIRATION SCHEDULER
# ============================================================
def expiration_loop():
    log.info("Expiration scheduler started")
    while True:
        try:
            now = datetime.now(timezone.utc)
            rows = db_fetch(
                "SELECT k.*, a.name AS api_name FROM api_keys k "
                "LEFT JOIN apis a ON a.id=k.api_id "
                "WHERE k.status='active' AND k.expires_at IS NOT NULL AND k.expires_at <= ?",
                (now.isoformat(timespec="seconds"),))
            for k in rows:
                db_exec("UPDATE api_keys SET status='expired' WHERE id=?", (k["id"],))
                if 0 < int(k["user_id"]) < 100000000:
                    tg_send(k["user_id"],
                            f"⏰ <b>YOUR API SUBSCRIPTION HAS EXPIRED</b>\n\n"
                            f"📦 API: <b>{esc(k['api_name'] or 'API')}</b>\n"
                            f"🔑 Key: <code>{k['api_key']}</code>\n\n"
                            f"Visit API Shop to renew.",
                            reply_markup={"inline_keyboard": [
                                [{"text": "🛒 API Shop", "callback_data": "shop"}]]})
        except Exception as e:
            log.exception(f"scheduler error: {e}")
        time.sleep(30)

# ============================================================
# FULL WEBSITE HTML / CSS / JS
# ============================================================
WEB_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SHAYAN_EXPLORER · API SHOP & DASHBOARD</title>
<style>
:root{--bg:#03060d;--card:#0b1424;--line:rgba(0,229,255,.18);--cyan:#00e5ff;--violet:#8b5cf6;--green:#22e08a;--red:#ff4d6d;--amber:#ffb020;--txt:#e6f0ff;--mut:#7b93b5}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:radial-gradient(900px 600px at 15% 0%,rgba(0,229,255,.14),transparent 60%),radial-gradient(800px 600px at 90% 100%,rgba(139,92,246,.16),transparent 60%),var(--bg);color:var(--txt);min-height:100vh;padding-bottom:70px}
a{color:var(--cyan);text-decoration:none}
.topbar{position:sticky;top:0;z-index:100;display:flex;align-items:center;gap:12px;padding:12px 18px;background:rgba(4,9,18,.92);backdrop-filter:blur(12px);border-bottom:1px solid var(--line);flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px;font-weight:900;letter-spacing:1.5px;font-size:14px}
.logo{width:36px;height:36px;border-radius:10px;display:grid;place-items:center;background:linear-gradient(135deg,#00e5ff,#8b5cf6);color:#02121a;font-weight:900}
.nav{display:flex;gap:8px;flex-wrap:wrap;margin-left:auto;align-items:center}
.nbtn{padding:8px 13px;border-radius:10px;border:1px solid var(--line);background:rgba(0,229,255,.07);color:var(--txt);font-size:12px;font-weight:700;cursor:pointer}
.nbtn:hover,.nbtn.active{background:rgba(0,229,255,.2);border-color:var(--cyan)}
.btn{padding:10px 16px;border-radius:11px;border:1px solid rgba(0,229,255,.35);background:linear-gradient(135deg,rgba(0,229,255,.22),rgba(59,130,246,.18));color:#fff;font-size:12.5px;font-weight:800;cursor:pointer;letter-spacing:.5px}
.btn:hover{filter:brightness(1.15)}
.btn.green{border-color:rgba(34,224,138,.5);background:rgba(34,224,138,.18);color:#b6ffdc}
.btn.red{border-color:rgba(255,77,109,.5);background:rgba(255,77,109,.16);color:#ffc2cc}
.btn.ghost{background:transparent;border-color:var(--line);color:var(--mut)}
.btn.sm{padding:6px 10px;font-size:11px}
.wrap{max-width:1180px;margin:0 auto;padding:20px 16px}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fill,minmax(260px,1fr))}
.g4{grid-template-columns:repeat(auto-fit,minmax(180px,1fr))}
.card{background:linear-gradient(160deg,rgba(13,24,42,.94),rgba(6,12,24,.92));border:1px solid var(--line);border-radius:16px;padding:18px;box-shadow:0 18px 40px -26px rgba(0,229,255,.6)}
.card h3{font-size:11px;letter-spacing:1.8px;color:var(--mut);text-transform:uppercase;margin-bottom:8px}
.big{font-size:26px;font-weight:900;color:#fff}
.mut{color:var(--mut);font-size:12px;line-height:1.5}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:11.5px;color:#8ce8ff;word-break:break-all}
.panel{background:rgba(8,16,30,.92);border:1px solid var(--line);border-radius:16px;padding:18px;margin-top:16px}
.panel-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px}
.panel-head h2{font-size:13px;letter-spacing:2px;color:#eaf6ff}
.panel-head .sp{flex:1}
input,select,textarea{width:100%;padding:11px 12px;border-radius:10px;background:#030812;border:1px solid rgba(0,229,255,.22);color:var(--txt);font-size:13px;margin-top:6px;font-family:inherit}
label{display:block;font-size:11px;color:var(--mut);margin-top:10px;font-weight:700;text-transform:uppercase;letter-spacing:1px}
.badge{display:inline-block;padding:4px 9px;border-radius:999px;font-size:10px;font-weight:800;text-transform:uppercase}
.ok{background:rgba(34,224,138,.15);color:var(--green);border:1px solid rgba(34,224,138,.4)}
.warn{background:rgba(255,176,32,.15);color:var(--amber);border:1px solid rgba(255,176,32,.4)}
.err{background:rgba(255,77,109,.15);color:var(--red);border:1px solid rgba(255,77,109,.4)}
.tbl{width:100%;border-collapse:collapse;font-size:12.5px;overflow-x:auto;display:block}
.tbl th,.tbl td{padding:10px;border-bottom:1px solid rgba(0,229,255,.09);text-align:left;white-space:nowrap}
.tbl th{color:var(--mut);font-size:10px;text-transform:uppercase;letter-spacing:1.2px}
.modal{position:fixed;inset:0;z-index:300;display:none;align-items:center;justify-content:center;padding:16px;background:rgba(2,6,14,.82);backdrop-filter:blur(6px)}
.modal.show{display:flex}
.mbox{width:100%;max-width:520px;max-height:90vh;overflow-y:auto;background:#0a1424;border:1px solid rgba(0,229,255,.35);border-radius:18px;padding:22px;box-shadow:0 30px 80px -20px rgba(0,229,255,.7)}
.mbox h2{font-size:16px;margin-bottom:10px}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:10px}
@media(max-width:640px){.row2{grid-template-columns:1fr}}
.plan-box{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-top:12px}
.plan{padding:12px;border-radius:12px;border:1px solid var(--line);background:rgba(0,229,255,.05);cursor:pointer;text-align:center}
.plan:hover,.plan.sel{border-color:var(--cyan);background:rgba(0,229,255,.16)}
.plan .pname{font-size:11px;color:var(--mut);font-weight:700}
.plan .pprice{font-size:17px;font-weight:900;color:#fff;margin-top:4px}
#toasts{position:fixed;top:14px;right:14px;z-index:999;display:flex;flex-direction:column;gap:8px;max-width:320px}
.toast{padding:12px 15px;border-radius:12px;background:#0b172a;border:1px solid var(--cyan);font-size:12.5px;font-weight:600}
.toast.bad{border-color:var(--red);color:#ffc2cc}
.toast.good{border-color:var(--green);color:#b6ffdc}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}
.tab{padding:8px 12px;border-radius:9px;border:1px solid var(--line);background:transparent;color:var(--mut);cursor:pointer;font-size:12px;font-weight:700}
.tab.active{background:rgba(0,229,255,.18);color:#fff;border-color:var(--cyan)}
.hidden{display:none!important}
</style>
</head>
<body>
<div id="toasts"></div>

<header class="topbar">
  <div class="brand"><div class="logo">SE</div><div>SHAYAN_EXPLORER<small style="display:block;font-size:9px;color:var(--mut)">API SHOP & CONTROL</small></div></div>
  <nav class="nav">
    <button class="nbtn active" onclick="go('shop')">🛒 API Shop</button>
    <button class="nbtn" onclick="go('tutorial')">🎬 How to Buy</button>
    <button class="nbtn" onclick="go('profile')">👤 My Dashboard</button>
    <button class="nbtn" onclick="openFundModal()">➕ Add Funds</button>
    <button class="nbtn" onclick="go('support')">🆘 Support</button>
    <button class="nbtn" id="adminNavBtn" style="display:none" onclick="go('admin')">🛠️ Admin</button>
    <button class="nbtn" id="authBtn" onclick="openAuthModal()">🔑 Login / Register</button>
  </nav>
</header>

<div class="wrap">
  <!-- SHOP VIEW -->
  <section id="view-shop">
    <div class="panel" style="margin-top:0">
      <div class="panel-head">
        <h2>🛒 API SHOP</h2>
        <div class="sp"></div>
        <span class="badge ok" id="walletBadge">Wallet: Login to view</span>
      </div>
      <p class="mut">Choose an API, pick Weekly / Monthly / 3 Months / Lifetime, and get your API Key + URL automatically.</p>
      <div class="grid" id="shopGrid" style="margin-top:14px">Loading APIs...</div>
    </div>
  </section>

  <!-- TUTORIAL VIEW -->
  <section id="view-tutorial" class="hidden">
    <div class="panel" style="margin-top:0">
      <div class="panel-head"><h2>🎬 HOW TO PURCHASE</h2></div>
      <ol class="mut" style="padding-left:20px;line-height:2">
        <li>Click <b>Login / Register</b> and create an account (or link your Telegram Chat ID).</li>
        <li>Click <b>➕ Add Funds</b>, enter amount, scan Razorpay QR to top up wallet instantly.</li>
        <li>Go to <b>🛒 API Shop</b>, select API & subscription plan.</li>
        <li>Enter your preferred <b>API Key Name</b> and <b>Owner Name</b>.</li>
        <li>Click <b>Buy Now</b> — your API Key and ready-to-use API URL are generated immediately.</li>
      </ol>
      <div id="tutorialBox" style="margin-top:16px"></div>
    </div>
  </section>

  <!-- PROFILE VIEW -->
  <section id="view-profile" class="hidden">
    <div class="panel" style="margin-top:0">
      <div class="panel-head"><h2>👤 MY PROFILE & WALLET</h2><div class="sp"></div>
        <button class="btn sm" onclick="openFundModal()">➕ Add Funds</button>
        <button class="btn sm ghost" onclick="loadProfile()">🔄 Refresh</button>
      </div>
      <div id="profileContent" class="mut">Please login to view dashboard.</div>
    </div>
    <div class="panel">
      <div class="panel-head"><h2>🔑 MY API KEYS</h2></div>
      <div id="keysContent" class="tbl"></div>
    </div>
    <div class="panel">
      <div class="panel-head"><h2>📦 MY ORDERS</h2></div>
      <div id="ordersContent" class="tbl"></div>
    </div>
    <div class="panel">
      <div class="panel-head"><h2>📜 WALLET TRANSACTIONS</h2></div>
      <div id="txnsContent" class="tbl"></div>
    </div>
  </section>

  <!-- SUPPORT + RESELLER -->
  <section id="view-support" class="hidden">
    <div class="panel" style="margin-top:0">
      <div class="panel-head"><h2>🆘 HELP & SUPPORT</h2></div>
      <p class="mut" id="supportText">Loading...</p>
    </div>
    <div class="panel">
      <div class="panel-head"><h2>🤝 BECOME A RESELLER</h2></div>
      <div id="resellerBox" class="mut">Loading...</div>
    </div>
  </section>

  <!-- ADMIN VIEW -->
  <section id="view-admin" class="hidden">
    <div class="panel" style="margin-top:0">
      <div class="panel-head"><h2>🛠️ WEB ADMIN PANEL</h2><div class="sp"></div>
        <button class="btn sm ghost" onclick="loadAdminAll()">🔄 Refresh</button>
      </div>
      <div class="tabs">
        <button class="tab active" onclick="adminTab('overview',this)">📊 Overview</button>
        <button class="tab" onclick="adminTab('apis',this)">🔌 APIs</button>
        <button class="tab" onclick="adminTab('customers',this)">👥 Customers</button>
        <button class="tab" onclick="adminTab('keys',this)">🔑 Keys</button>
        <button class="tab" onclick="adminTab('tutorial',this)">🎬 Tutorial Video</button>
        <button class="tab" onclick="adminTab('settings',this)">⚙️ Settings</button>
        <button class="tab" onclick="adminTab('broadcast',this)">📢 Broadcast</button>
      </div>

      <div id="adm-overview" class="adm-pane">
        <div class="grid g4" id="admStatsGrid">Loading...</div>
      </div>

      <div id="adm-apis" class="adm-pane hidden">
        <div class="row2">
          <div>
            <h3 style="font-size:12px;color:var(--cyan)">ADD NEW API</h3>
            <label>Name</label><input id="naName" placeholder="Facebook API">
            <label>Description</label><input id="naDesc" placeholder="Short description">
            <label>Endpoint Slug</label><input id="naEnd" placeholder="facebook">
            <label>Upstream URL</label><input id="naUp" placeholder="https://api.example.com/facebook">
            <label>Upstream Params (comma separated)</label><input id="naParams" placeholder="username">
            <div class="row2">
              <div><label>Weekly ₹</label><input id="naW" type="number" value="100"></div>
              <div><label>Monthly ₹</label><input id="naM" type="number" value="300"></div>
            </div>
            <div class="row2">
              <div><label>3-Month ₹</label><input id="naT" type="number" value="800"></div>
              <div><label>Lifetime ₹</label><input id="naL" type="number" value="2500"></div>
            </div>
            <button class="btn" style="margin-top:12px" onclick="addNewApi()">➕ ADD API</button>
          </div>
          <div>
            <h3 style="font-size:12px;color:var(--cyan)">EXISTING APIs</h3>
            <div id="admApisList" style="margin-top:8px"></div>
          </div>
        </div>
      </div>

      <div id="adm-customers" class="adm-pane hidden">
        <div class="row2">
          <div class="card">
            <h3>💰 Add / Deduct Funds (by Chat ID)</h3>
            <label>Customer Telegram / Web ID</label><input id="afChatId" placeholder="9248817574">
            <label>Amount (₹)</label><input id="afAmount" type="number" placeholder="100">
            <div style="display:flex;gap:8px;margin-top:12px">
              <button class="btn green" onclick="adminFund('add')">➕ Add Funds</button>
              <button class="btn red" onclick="adminFund('deduct')">➖ Deduct Funds</button>
            </div>
          </div>
          <div class="card">
            <h3>🔍 Search Customer</h3>
            <input id="custSearch" placeholder="Chat ID or username" oninput="loadAdmCustomers()">
          </div>
        </div>
        <div id="admCustList" class="tbl" style="margin-top:12px"></div>
      </div>

      <div id="adm-keys" class="adm-pane hidden">
        <div id="admKeysList" class="tbl">Loading...</div>
      </div>

      <div id="adm-tutorial" class="adm-pane hidden">
        <h3 style="font-size:12px;color:var(--cyan)">🎬 UPLOAD PURCHASE TUTORIAL VIDEO</h3>
        <p class="mut">Upload a video file or paste a video URL / Telegram file_id.</p>
        <label>Upload Video File</label><input type="file" id="tutFile" accept="video/*">
        <label>Or Video URL / Telegram file_id</label><input id="tutUrl" placeholder="https://... or telegram file_id">
        <label>Caption</label><input id="tutCap" placeholder="How to purchase APIs">
        <div style="display:flex;gap:10px;margin-top:12px">
          <button class="btn" onclick="uploadTutorial()">📤 Upload Tutorial</button>
          <button class="btn red" onclick="deleteTutorial()">🗑️ Delete Tutorial</button>
        </div>
        <div id="tutStatus" class="mut" style="margin-top:10px"></div>
      </div>

      <div id="adm-settings" class="adm-pane hidden">
        <div class="row2">
          <div><label>Support Username</label><input id="setSup"></div>
          <div><label>Website / Base URL</label><input id="setUrl"></div>
        </div>
        <div class="row2">
          <div><label>Reseller Price (₹)</label><input id="setResP" type="number"></div>
          <div><label>Reseller Discount (0.20 = 20%)</label><input id="setResD" type="number" step="0.01"></div>
        </div>
        <button class="btn" style="margin-top:14px" onclick="saveAdminSettings()">💾 Save Settings</button>
      </div>

      <div id="adm-broadcast" class="adm-pane hidden">
        <label>Broadcast Text Message to all Telegram Bot Users</label>
        <textarea id="bcText" rows="4" placeholder="Your announcement..."></textarea>
        <button class="btn" style="margin-top:12px" onclick="sendBroadcast()">📢 Send Broadcast</button>
      </div>
    </div>
  </section>
</div>

<!-- AUTH MODAL -->
<div class="modal" id="authModal">
  <div class="mbox">
    <h2 id="authTitle">🔑 Login / Register</h2>
    <div class="tabs">
      <button class="tab active" id="tabLogin" onclick="authMode('login')">Login</button>
      <button class="tab" id="tabReg" onclick="authMode('register')">Register</button>
    </div>
    <div id="loginFields">
      <label>Username / Telegram Chat ID</label>
      <input id="liUser" placeholder="vernex or 9248817574">
      <label>Password</label>
      <input id="liPass" type="password" placeholder="Password">
      <button class="btn" style="width:100%;margin-top:14px" onclick="doLogin()">LOGIN</button>
    </div>
    <div id="regFields" class="hidden">
      <label>Choose Username</label>
      <input id="reUser" placeholder="your_username">
      <label>Choose Password</label>
      <input id="rePass" type="password" placeholder="Min 4 chars">
      <label>Telegram Chat ID (optional — links your bot wallet)</label>
      <input id="reTg" placeholder="e.g. 9248817574">
      <button class="btn green" style="width:100%;margin-top:14px" onclick="doRegister()">CREATE ACCOUNT</button>
    </div>
    <button class="btn ghost" style="width:100%;margin-top:10px" onclick="closeModal('authModal')">CLOSE</button>
  </div>
</div>

<!-- PLAN / BUY MODAL -->
<div class="modal" id="buyModal">
  <div class="mbox">
    <h2 id="buyApiName">API</h2>
    <p class="mut" id="buyApiDesc"></p>
    <div class="plan-box" id="buyPlanBox"></div>
    <div id="buyDetails" class="hidden" style="margin-top:14px">
      <div class="card" style="padding:12px">
        <div class="mut" id="buySummaryText"></div>
      </div>
      <label>API Key Name (label)</label>
      <input id="buyKeyName" placeholder="Rahul Instagram">
      <label>API Owner Name</label>
      <input id="buyOwnerName" placeholder="Rahul">
      <button class="btn green" style="width:100%;margin-top:14px" onclick="confirmBuy()">✅ BUY NOW (Wallet)</button>
    </div>
    <div id="buyResult" class="hidden" style="margin-top:14px"></div>
    <button class="btn ghost" style="width:100%;margin-top:10px" onclick="closeModal('buyModal')">CLOSE</button>
  </div>
</div>

<!-- ADD FUNDS / RAZORPAY QR MODAL -->
<div class="modal" id="fundModal">
  <div class="mbox">
    <h2>➕ ADD FUNDS</h2>
    <div id="fundStep1">
      <p class="mut">Enter custom amount in INR. Razorpay QR code will be generated within a second.</p>
      <label>Amount (₹)</label>
      <input id="fundAmount" type="number" placeholder="e.g. 500">
      <button class="btn" style="width:100%;margin-top:14px" onclick="createFundQR()">⚡ GENERATE RAZORPAY QR</button>
    </div>
    <div id="fundStep2" class="hidden">
      <h3 style="font-size:13px;color:var(--cyan)">💳 SCAN & PAY RAZORPAY QR</h3>
      <div id="qrBox" style="text-align:center;margin:12px 0"></div>
      <p class="mut" id="fundTxnText"></p>
      <p class="mut" id="fundPollText" style="margin-top:8px">⏳ Waiting for payment confirmation...</p>
    </div>
    <div id="fundSuccess" class="hidden">
      <h3 style="color:var(--green);font-size:18px">🎉 Congratulations!</h3>
      <p class="mut" style="margin-top:8px">Your fund is added successfully!</p>
      <div id="fundSuccessDetails" class="card" style="margin-top:10px"></div>
    </div>
    <button class="btn ghost" style="width:100%;margin-top:12px" onclick="closeFundModal()">CLOSE</button>
  </div>
</div>

<script>
let ME = null;
let IS_ADMIN = false;
let SETTINGS = {};
let SHOP_APIS = [];
let CURRENT_API = null;
let SELECTED_PLAN = null;
let POLL_TIMER = null;

function toast(msg, type='good'){
  const d = document.createElement('div');
  d.className = 'toast ' + (type==='bad'?'bad':type==='good'?'good':'');
  d.textContent = msg;
  document.getElementById('toasts').appendChild(d);
  setTimeout(()=>d.remove(), 3200);
}
async function api(url, method='GET', body=null){
  const opt = {method, credentials:'same-origin', headers:{}};
  if(body instanceof FormData){ opt.body = body; }
  else if(body){ opt.headers['Content-Type']='application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  let j; try{ j = await r.json(); }catch(e){ j = {ok:false,error:'Bad response'}; }
  if(!r.ok && j.ok!==false) j.ok = false;
  return j;
}
function openModal(id){ document.getElementById(id).classList.add('show'); }
function closeModal(id){ document.getElementById(id).classList.remove('show'); }

function go(view){
  ['shop','tutorial','profile','support','admin'].forEach(v=>{
    document.getElementById('view-'+v).classList.toggle('hidden', v!==view);
  });
  document.querySelectorAll('.nav .nbtn').forEach(b=>b.classList.remove('active'));
  if(view==='profile') loadProfile();
  if(view==='admin') loadAdminAll();
}

async function bootstrap(){
  const s = await api('/web/api/session');
  if(s.ok){
    ME = s.user;
    IS_ADMIN = s.is_admin;
    SETTINGS = s.settings || {};
    document.getElementById('adminNavBtn').style.display = IS_ADMIN ? '' : 'none';
    document.getElementById('authBtn').textContent = ME ? '🚪 Logout' : '🔑 Login / Register';
    document.getElementById('authBtn').onclick = ME ? doLogout : openAuthModal;
    document.getElementById('walletBadge').textContent = ME ? ('Wallet: ₹'+Number(ME.wallet_balance).toFixed(2)) : 'Login to buy';
  }
  renderSupport();
  loadShop();
  loadTutorial();
}

async function doLogout(){
  await api('/web/api/logout','POST',{});
  ME=null; IS_ADMIN=false;
  toast('Logged out');
  bootstrap();
  go('shop');
}

function openAuthModal(){ openModal('authModal'); }
function authMode(m){
  document.getElementById('tabLogin').classList.toggle('active', m==='login');
  document.getElementById('tabReg').classList.toggle('active', m==='register');
  document.getElementById('loginFields').classList.toggle('hidden', m!=='login');
  document.getElementById('regFields').classList.toggle('hidden', m!=='register');
}
async function doLogin(){
  const username = document.getElementById('liUser').value.trim();
  const password = document.getElementById('liPass').value.trim();
  const r = await api('/web/api/login','POST',{username,password});
  if(!r.ok){ toast(r.error||'Login failed','bad'); return; }
  toast('Welcome back!');
  closeModal('authModal');
  bootstrap();
  if(r.is_admin) go('admin');
}
async function doRegister(){
  const username = document.getElementById('reUser').value.trim();
  const password = document.getElementById('rePass').value.trim();
  const telegram_id = document.getElementById('reTg').value.trim();
  const r = await api('/web/api/register','POST',{username,password,telegram_id});
  if(!r.ok){ toast(r.error||'Registration failed','bad'); return; }
  toast('Account created!');
  closeModal('authModal');
  bootstrap();
}

async function loadShop(){
  const r = await api('/web/api/shop');
  if(!r.ok) return;
  SHOP_APIS = r.apis || [];
  const g = document.getElementById('shopGrid');
  if(!SHOP_APIS.length){ g.innerHTML = '<div class="mut">No APIs available.</div>'; return; }
  g.innerHTML = SHOP_APIS.map(a=>{
    const p = a.plans;
    return `<div class="card">
      <h3>API ENDPOINT: /api/${a.endpoint}</h3>
      <div style="font-size:17px;font-weight:900;margin-bottom:6px">${a.name}</div>
      <div class="mut" style="margin-bottom:10px">${a.description || ''}</div>
      <div class="mut">Weekly: <b>₹${p.weekly.final}</b> · Monthly: <b>₹${p.monthly.final}</b></div>
      <div class="mut">3 Months: <b>₹${p.three.final}</b> · Lifetime: <b>₹${p.lifetime.final}</b></div>
      <button class="btn" style="width:100%;margin-top:12px" onclick="openBuy(${a.id})">🛒 View & Buy</button>
    </div>`;
  }).join('');
}

function openBuy(apiId){
  if(!ME){ toast('Please login first','bad'); openAuthModal(); return; }
  const a = SHOP_APIS.find(x=>x.id===apiId);
  if(!a) return;
  CURRENT_API = a; SELECTED_PLAN = null;
  document.getElementById('buyApiName').textContent = a.name;
  document.getElementById('buyApiDesc').textContent = a.description || '';
  document.getElementById('buyDetails').classList.add('hidden');
  document.getElementById('buyResult').classList.add('hidden');
  const labels = {weekly:'Weekly (7d)', monthly:'Monthly (30d)', three:'3 Months (90d)', lifetime:'Lifetime'};
  document.getElementById('buyPlanBox').innerHTML = ['weekly','monthly','three','lifetime'].map(k=>{
    const pl = a.plans[k];
    return `<div class="plan" id="plan_${k}" onclick="selectPlan('${k}')">
      <div class="pname">${labels[k]}</div>
      <div class="pprice">₹${pl.final}</div>
    </div>`;
  }).join('');
  openModal('buyModal');
}

function selectPlan(plan){
  SELECTED_PLAN = plan;
  ['weekly','monthly','three','lifetime'].forEach(k=>{
    document.getElementById('plan_'+k).classList.toggle('sel', k===plan);
  });
  const pl = CURRENT_API.plans[plan];
  const dur = {weekly:'7 days', monthly:'30 days', three:'90 days', lifetime:'Permanent'}[plan];
  document.getElementById('buySummaryText').innerHTML =
    `Selected: <b>${CURRENT_API.name}</b><br>Plan: <b>${plan.toUpperCase()} (${dur})</b><br>Price: <b>₹${pl.final}</b> · Your Wallet: <b>₹${ME.wallet_balance}</b>`;
  document.getElementById('buyDetails').classList.remove('hidden');
}

async function confirmBuy(){
  const key_name = document.getElementById('buyKeyName').value.trim();
  const owner_name = document.getElementById('buyOwnerName').value.trim();
  if(!key_name || !owner_name){ toast('Enter key name and owner name','bad'); return; }
  const r = await api('/web/api/buy','POST',{api_id: CURRENT_API.id, plan: SELECTED_PLAN, key_name, owner_name});
  if(!r.ok){ toast(r.error||'Purchase failed','bad'); return; }
  const p = r.purchase;
  ME = r.user;
  document.getElementById('walletBadge').textContent = 'Wallet: ₹'+Number(ME.wallet_balance).toFixed(2);
  document.getElementById('buyDetails').classList.add('hidden');
  const res = document.getElementById('buyResult');
  res.classList.remove('hidden');
  res.innerHTML = `<div class="card" style="border-color:var(--green)">
    <h3 style="color:var(--green)">🎉 PURCHASE SUCCESSFUL!</h3>
    <div class="mut" style="line-height:1.8">
      API: <b>${p.api_name}</b><br>
      Plan: <b>${p.plan_label}</b><br>
      Owner: <b>${p.owner_name}</b><br>
      Key Name: <b>${p.key_name}</b><br><br>
      API KEY:<br><span class="mono">${p.api_key}</span><br><br>
      API URL:<br><span class="mono">${p.api_url}</span><br><br>
      Expires: ${p.expires_at || 'Lifetime'}
    </div>
  </div>`;
  toast('Purchase successful!');
}

async function loadProfile(){
  if(!ME){ document.getElementById('profileContent').innerHTML = 'Please login to view profile.'; return; }
  const r = await api('/web/api/profile');
  if(!r.ok) return;
  ME = r.user;
  document.getElementById('walletBadge').textContent = 'Wallet: ₹'+Number(ME.wallet_balance).toFixed(2);
  document.getElementById('profileContent').innerHTML = `
    <div class="grid g4">
      <div class="card"><h3>Balance</h3><div class="big">₹${ME.wallet_balance}</div></div>
      <div class="card"><h3>Total Added</h3><div class="big">₹${ME.total_added}</div></div>
      <div class="card"><h3>Total Spent</h3><div class="big">₹${ME.total_spent}</div></div>
      <div class="card"><h3>Reseller</h3><div class="big">${ME.is_reseller?'YES':'NO'}</div></div>
    </div>
    <p class="mut" style="margin-top:8px">User ID: ${ME.chat_id} · Username: ${ME.username}</p>`;

  document.getElementById('keysContent').innerHTML = r.keys.length ? `<table class="tbl"><thead><tr>
    <th>API</th><th>Name</th><th>Owner</th><th>Key</th><th>URL</th><th>Status</th><th>Expires</th>
  </tr></thead><tbody>${r.keys.map(k=>`<tr>
    <td>${k.api_name||''}</td><td>${k.key_name||''}</td><td>${k.owner_name||''}</td>
    <td class="mono">${k.api_key}</td><td class="mono">${k.api_url}</td>
    <td><span class="badge ${k.status==='active'?'ok':'warn'}">${k.status}</span></td>
    <td>${k.expires_at||'Lifetime'}</td>
  </tr>`).join('')}</tbody></table>` : '<div class="mut">No API keys yet.</div>';

  document.getElementById('ordersContent').innerHTML = r.orders.length ? `<table class="tbl"><thead><tr>
    <th>Order</th><th>API</th><th>Plan</th><th>Amount</th><th>Status</th><th>Date</th>
  </tr></thead><tbody>${r.orders.map(o=>`<tr>
    <td>${o.order_ref}</td><td>${o.api_name||''}</td><td>${o.plan}</td>
    <td>₹${o.amount}</td><td>${o.status}</td><td>${o.created_at.slice(0,19)}</td>
  </tr>`).join('')}</tbody></table>` : '<div class="mut">No orders yet.</div>';

  document.getElementById('txnsContent').innerHTML = r.txns.length ? `<table class="tbl"><thead><tr>
    <th>Type</th><th>Amount</th><th>Balance After</th><th>Description</th><th>Date</th>
  </tr></thead><tbody>${r.txns.map(t=>`<tr>
    <td>${t.txn_type}</td><td>₹${t.amount}</td><td>₹${t.balance_after}</td>
    <td>${t.description||''}</td><td>${t.created_at.slice(0,19)}</td>
  </tr>`).join('')}</tbody></table>` : '<div class="mut">No transactions yet.</div>';
}

async function loadTutorial(){
  const s = await api('/web/api/session');
  const box = document.getElementById('tutorialBox');
  if(s.ok && s.settings && s.settings.has_tutorial){
    box.innerHTML = `<video controls style="width:100%;max-height:420px;border-radius:12px;border:1px solid var(--line)" src="/media/tutorial"></video>`;
  } else {
    box.innerHTML = '<div class="mut">🎬 Purchase tutorial is currently unavailable.</div>';
  }
}

async function renderSupport(){
  const s = await api('/web/api/session');
  if(!s.ok) return;
  SETTINGS = s.settings;
  const sup = SETTINGS.support_username || 'asgardx5';
  document.getElementById('supportText').innerHTML =
    `Support Telegram: <a href="https://t.me/${sup}" target="_blank">@${sup}</a><br>
     Payment issue? Contact support with Transaction ID.`;
  document.getElementById('resellerBox').innerHTML = `
    <p>Reseller Price: <b>₹${SETTINGS.reseller_price}</b> · Discount: <b>${Math.round((SETTINGS.reseller_discount||0)*100)}%</b></p>
    <button class="btn" style="margin-top:10px" onclick="buyReseller()">🤝 Become a Reseller</button>`;
}

async function buyReseller(){
  if(!ME){ toast('Login first','bad'); openAuthModal(); return; }
  const r = await api('/web/api/buy_reseller','POST',{});
  if(!r.ok){ toast(r.error||'Failed','bad'); return; }
  toast('You are now a Reseller!');
  bootstrap();
}

function openFundModal(){
  if(!ME){ toast('Please login first','bad'); openAuthModal(); return; }
  document.getElementById('fundStep1').classList.remove('hidden');
  document.getElementById('fundStep2').classList.add('hidden');
  document.getElementById('fundSuccess').classList.add('hidden');
  openModal('fundModal');
}
function closeFundModal(){
  if(POLL_TIMER) clearInterval(POLL_TIMER);
  closeModal('fundModal');
  bootstrap();
}

async function createFundQR(){
  const amt = parseFloat(document.getElementById('fundAmount').value);
  if(!amt || amt <= 0){ toast('Enter valid amount','bad'); return; }
  const r = await api('/web/api/fund/create','POST',{amount: amt});
  if(!r.ok){ toast(r.error||'QR creation failed','bad'); return; }
  document.getElementById('fundStep1').classList.add('hidden');
  document.getElementById('fundStep2').classList.remove('hidden');
  const qrBox = document.getElementById('qrBox');
  if(r.qr_image_url){
    qrBox.innerHTML = `<img src="${r.qr_image_url}" style="max-width:260px;border-radius:12px;background:#fff;padding:8px">`;
  } else if(r.payment_url){
    qrBox.innerHTML = `<a class="btn" href="${r.payment_url}" target="_blank">💳 OPEN RAZORPAY PAYMENT PAGE</a>`;
  }
  document.getElementById('fundTxnText').textContent = `Txn ID: ${r.txn_id} · Amount: ₹${r.amount}`;

  if(POLL_TIMER) clearInterval(POLL_TIMER);
  POLL_TIMER = setInterval(async ()=>{
    const st = await api('/web/api/fund/status/' + r.txn_id);
    if(st.ok && st.status === 'completed'){
      clearInterval(POLL_TIMER);
      document.getElementById('fundStep2').classList.add('hidden');
      document.getElementById('fundSuccess').classList.remove('hidden');
      document.getElementById('fundSuccessDetails').innerHTML =
        `<b>Amount Added:</b> ₹${st.amount}<br><b>Current Wallet Balance:</b> ₹${st.wallet_balance}<br><b>Txn:</b> ${st.txn_id}`;
      toast('Payment successful! Wallet credited.');
      if(ME) ME.wallet_balance = st.wallet_balance;
    }
  }, 2000);
}

/* ---------------- ADMIN WEB FUNCTIONS ---------------- */
function adminTab(id, btn){
  document.querySelectorAll('#view-admin .tab').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('.adm-pane').forEach(p=>p.classList.add('hidden'));
  document.getElementById('adm-'+id).classList.remove('hidden');
  if(id==='customers') loadAdmCustomers();
  if(id==='keys') loadAdmKeys();
  if(id==='apis') loadAdmApis();
  if(id==='settings') loadAdmSettings();
  if(id==='tutorial') loadAdmTutorial();
}

async function loadAdminAll(){
  if(!IS_ADMIN) return;
  const ov = await api('/web/api/admin/overview');
  if(ov.ok){
    document.getElementById('admStatsGrid').innerHTML = `
      <div class="card"><h3>Total Users</h3><div class="big">${ov.total_users}</div></div>
      <div class="card"><h3>Total Orders</h3><div class="big">${ov.total_orders}</div></div>
      <div class="card"><h3>Total Revenue</h3><div class="big">₹${ov.total_revenue}</div></div>
      <div class="card"><h3>Total Deposits</h3><div class="big">₹${ov.total_deposits}</div></div>
      <div class="card"><h3>Active Keys</h3><div class="big">${ov.active_keys}</div></div>
      <div class="card"><h3>Expired Keys</h3><div class="big">${ov.expired_keys}</div></div>
      <div class="card"><h3>Resellers</h3><div class="big">${ov.resellers}</div></div>
      <div class="card"><h3>Today Revenue</h3><div class="big">₹${ov.today_revenue}</div></div>`;
  }
  loadAdmApis();
}

async function loadAdmApis(){
  const r = await api('/web/api/admin/apis');
  if(!r.ok) return;
  document.getElementById('admApisList').innerHTML = r.apis.map(a=>`
    <div class="card" style="padding:10px;margin-bottom:8px">
      <b>#${a.id} ${a.name}</b> (<span class="mono">${a.endpoint}</span>)
      <div class="mut">W:₹${a.weekly_price} · M:₹${a.monthly_price} · 3M:₹${a.three_month_price} · L:₹${a.lifetime_price}</div>
      <button class="btn sm red" style="margin-top:6px" onclick="delApi(${a.id})">Disable / Delete</button>
    </div>`).join('');
}
async function addNewApi(){
  const body = {
    name: document.getElementById('naName').value.trim(),
    description: document.getElementById('naDesc').value.trim(),
    endpoint: document.getElementById('naEnd').value.trim(),
    upstream_url: document.getElementById('naUp').value.trim(),
    upstream_params: document.getElementById('naParams').value.trim(),
    weekly_price: parseFloat(document.getElementById('naW').value||0),
    monthly_price: parseFloat(document.getElementById('naM').value||0),
    three_month_price: parseFloat(document.getElementById('naT').value||0),
    lifetime_price: parseFloat(document.getElementById('naL').value||0),
  };
  const r = await api('/web/api/admin/apis','POST',body);
  if(!r.ok){ toast(r.error||'Failed','bad'); return; }
  toast('API added!'); loadAdmApis(); loadShop();
}
async function delApi(id){
  const r = await api('/web/api/admin/apis/'+id,'DELETE');
  if(r.ok){ toast('API disabled'); loadAdmApis(); loadShop(); }
}

async function loadAdmCustomers(){
  const q = document.getElementById('custSearch').value.trim();
  const r = await api('/web/api/admin/customers?q='+encodeURIComponent(q));
  if(!r.ok) return;
  document.getElementById('admCustList').innerHTML = `<table class="tbl"><thead><tr>
    <th>ID</th><th>Username</th><th>Wallet</th><th>Added</th><th>Spent</th><th>Reseller</th>
  </tr></thead><tbody>${r.customers.map(c=>`<tr>
    <td>${c.chat_id}</td><td>${c.web_username||c.username||''}</td>
    <td>₹${c.wallet_balance}</td><td>₹${c.total_added}</td><td>₹${c.total_spent}</td>
    <td>${c.is_reseller?'YES':'NO'}</td>
  </tr>`).join('')}</tbody></table>`;
}
async function adminFund(mode){
  const chat_id = document.getElementById('afChatId').value.trim();
  const amount = parseFloat(document.getElementById('afAmount').value);
  const r = await api('/web/api/admin/funds','POST',{chat_id, amount, mode});
  if(!r.ok){ toast(r.error||'Failed','bad'); return; }
  toast('Wallet updated! New balance: ₹'+r.new_balance);
  loadAdmCustomers();
}

async function loadAdmKeys(){
  const r = await api('/web/api/admin/keys');
  if(!r.ok) return;
  document.getElementById('admKeysList').innerHTML = `<table class="tbl"><thead><tr>
    <th>ID</th><th>Key</th><th>API</th><th>User</th><th>Status</th><th>Reqs</th><th>Action</th>
  </tr></thead><tbody>${r.keys.map(k=>`<tr>
    <td>${k.id}</td><td class="mono">${k.api_key}</td><td>${k.api_name||''}</td>
    <td>${k.user_id}</td><td>${k.status}</td><td>${k.requests_total}</td>
    <td><button class="btn sm red" onclick="revokeKey(${k.id})">Revoke</button></td>
  </tr>`).join('')}</tbody></table>`;
}
async function revokeKey(id){
  const r = await api('/web/api/admin/keys/'+id,'PATCH',{status:'revoked'});
  if(r.ok){ toast('Key revoked'); loadAdmKeys(); }
}

async function uploadTutorial(){
  const fd = new FormData();
  const f = document.getElementById('tutFile').files[0];
  if(f) fd.append('video', f);
  fd.append('url', document.getElementById('tutUrl').value.trim());
  fd.append('caption', document.getElementById('tutCap').value.trim());
  const r = await api('/web/api/admin/tutorial','POST',fd);
  if(!r.ok){ toast(r.error||'Upload failed','bad'); return; }
  toast('Tutorial video uploaded successfully!');
  document.getElementById('tutStatus').textContent = r.message;
  loadTutorial();
}
async function deleteTutorial(){
  const r = await api('/web/api/admin/tutorial','DELETE');
  if(r.ok){ toast('Tutorial deleted'); loadTutorial(); }
}
async function loadAdmTutorial(){
  const r = await api('/web/api/admin/tutorial');
  if(r.ok) document.getElementById('tutStatus').textContent = r.videos.length ? 'Tutorial active' : 'No tutorial uploaded';
}
async function loadAdmSettings(){
  const r = await api('/web/api/admin/settings');
  if(!r.ok) return;
  document.getElementById('setSup').value = r.settings.support_username;
  document.getElementById('setUrl').value = r.settings.website_url;
  document.getElementById('setResP').value = r.settings.reseller_price;
  document.getElementById('setResD').value = r.settings.reseller_discount;
}
async function saveAdminSettings(){
  const r = await api('/web/api/admin/settings','POST',{
    support_username: document.getElementById('setSup').value.trim(),
    website_url: document.getElementById('setUrl').value.trim(),
    reseller_price: parseFloat(document.getElementById('setResP').value||0),
    reseller_discount: parseFloat(document.getElementById('setResD').value||0)
  });
  if(r.ok){ toast('Settings saved!'); bootstrap(); }
}
async function sendBroadcast(){
  const text = document.getElementById('bcText').value.trim();
  const r = await api('/web/api/admin/broadcast','POST',{text});
  if(!r.ok){ toast(r.error||'Failed','bad'); return; }
  toast(`Broadcast sent: ${r.sent} ok, ${r.failed} failed`);
}

bootstrap();
</script>
</body>
</html>"""

# ============================================================
# MAIN
# ============================================================
def main():
    log.info("=" * 60)
    log.info("SHAYAN_EXPLORER — WEBSITE + ADMIN + TELEGRAM BOT")
    log.info(f"DB: {DB_PATH}")
    log.info(f"Admin ID: {ADMIN_ID}")
    log.info(f"Port: {PORT}")
    log.info("=" * 60)
    init_db()

    # Start Flask website + API first so Railway healthcheck succeeds immediately
    threading.Thread(target=run_flask, daemon=True).start()
    threading.Thread(target=expiration_loop, daemon=True).start()
    time.sleep(1)

    bot_app = Application.builder().token(BOT_TOKEN).build()
    bot_app.add_handler(CommandHandler("start", start_cmd))
    bot_app.add_handler(CommandHandler("cancel", cmd_cancel))
    bot_app.add_handler(CommandHandler("admin", admin_cmd))
    bot_app.add_handler(CallbackQueryHandler(on_callback))
    bot_app.add_handler(MessageHandler(
        (filters.TEXT & ~filters.COMMAND) | filters.VIDEO | filters.CAPTION,
        on_message))

    log.info("Telegram Bot polling started...")
    try:
        bot_app.run_polling(drop_pending_updates=True, close_loop=False)
    except Exception as e:
        log.exception(f"Bot polling error: {e}")
        while True:
            time.sleep(60)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log.info("Stopped")
