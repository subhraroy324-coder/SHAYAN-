#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PROFESSIONAL API SHOP — Telegram Bot + Flask API Management System
Single-file deployment (Railway / Termux / Linux).
"""

import os, sys, json, sqlite3, secrets, hashlib, hmac, time, threading, asyncio, logging, re
from datetime import datetime, timezone, timedelta

import requests
from flask import Flask, request, jsonify

from telegram import Update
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
RAZORPAY_KEY_ID      = os.environ.get("RAZORPAY_KEY_ID", "rzp_live_U4qnvTurDks4j4")
RAZORPAY_KEY_SECRET  = os.environ.get("RAZORPAY_KEY_SECRET", "PJCZLlwKHTpKooF4bQ7lCfUW")
RAZORPAY_WEBHOOK_SEC = os.environ.get("RAZORPAY_WEBHOOK_SECRET", RAZORPAY_KEY_SECRET)
BASE_URL             = os.environ.get("BASE_URL", "https://example.com").rstrip("/")
SUPPORT_USERNAME     = os.environ.get("SUPPORT_USERNAME", "your_support").lstrip("@")
PORT                 = int(os.environ.get("PORT", "8080"))
UPSTREAM_BASE        = os.environ.get("UPSTREAM_BASE", "https://ft-osint-api.duckdns.org/api").rstrip("/")
UPSTREAM_KEY         = os.environ.get("UPSTREAM_KEY", "explorer16")

RESELLER_PRICE_DEFAULT    = float(os.environ.get("RESELLER_PRICE", "119"))
RESELLER_DISCOUNT_DEFAULT = float(os.environ.get("RESELLER_DISCOUNT", "0.20"))
MIN_TOPUP = float(os.environ.get("MIN_TOPUP", "10"))
MAX_TOPUP = float(os.environ.get("MAX_TOPUP", "100000"))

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
    c.execute("PRAGMA foreign_keys=ON")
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
        "reseller_price": str(RESELLER_PRICE_DEFAULT),
        "reseller_discount": str(RESELLER_DISCOUNT_DEFAULT),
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
    try: return float(get_setting("reseller_price", RESELLER_PRICE_DEFAULT))
    except Exception: return RESELLER_PRICE_DEFAULT

def get_reseller_discount():
    try: return float(get_setting("reseller_discount", RESELLER_DISCOUNT_DEFAULT))
    except Exception: return RESELLER_DISCOUNT_DEFAULT

def support_user():
    return get_setting("support_username", SUPPORT_USERNAME).lstrip("@")

def website_url():
    return get_setting("website_url", BASE_URL).rstrip("/")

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
# TELEGRAM SYNC API (used from Flask threads)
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
            (txn_id, chat_id, float(amount_inr), qr.get("id"), "pending", now_iso()))
        return txn_id, qr, None
    except Exception as e:
        return None, None, str(e)

def create_razorpay_link(chat_id, amount_inr):
    amount_paise = int(round(float(amount_inr) * 100))
    txn_id = gen_txn_id("TOPUP")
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
            (txn_id, chat_id, float(amount_inr), link.get("id"), "pending", now_iso()))
        return txn_id, link, None
    except Exception as e:
        return None, None, str(e)

# ============================================================
# FLASK APP
# ============================================================
flask_app = Flask(__name__)

@flask_app.route("/")
def root():
    """Railway healthcheck — must return 200 fast."""
    return jsonify(ok=True, service="apishop", time=now_iso()), 200

@flask_app.route("/health")
def health():
    return jsonify(ok=True, service="apishop", time=now_iso(), db=DB_PATH), 200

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

    if qr_msg_id:
        tg_delete(user_id, qr_msg_id)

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
    log.info(f"Flask API listening on 0.0.0.0:{PORT}")
    flask_app.run(host="0.0.0.0", port=PORT, threaded=True, use_reloader=False)

# alias so "gunicorn app:app" also works if ever needed
app = flask_app

# ============================================================
# TELEGRAM BOT — keyboards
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
    await update.message.reply_text("❌ Cancelled. Back to menu.",
                                    reply_markup=kb_main())

async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    u = update.effective_user
    ensure_user(u.id, u.username or "", u.first_name or "")

    try:
        if data == "main":
            context.user_data.clear()
            await q.edit_message_text(
                "🌟 <b>API Shop — Main Menu</b>\n\nChoose an option:",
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

        # Payment check button (customer side)
        if data.startswith("chkpay_"):
            await handle_check_payment(q, context, data.split("_", 1)[1]); return

        # ==================== ADMIN ====================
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

# ---------------- SHOP ----------------
async def show_shop(q, context):
    apis = db_fetch("SELECT * FROM apis WHERE enabled=1 ORDER BY id ASC")
    if not apis:
        await q.edit_message_text("🛒 <b>API Shop</b>\n\nNo APIs available right now.",
                                  parse_mode="HTML", reply_markup=kb_back())
        return
    rows = [[{"text": f"🔹 {a['name']}", "callback_data": f"api_{a['id']}"}] for a in apis]
    rows.append([{"text": "◀️ Back to Menu", "callback_data": "main"}])
    await q.edit_message_text(
        "🛒 <b>API SHOP</b>\n\nSelect an API to view pricing and purchase:",
        parse_mode="HTML", reply_markup={"inline_keyboard": rows})

async def show_api_detail(q, context, api_id):
    a = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not a:
        await q.edit_message_text("API not found.", reply_markup=kb_back("shop")); return
    user = get_user(q.from_user.id)
    disc = user_discount(user)
    def price_txt(v):
        if v <= 0: return "—"
        if disc > 0:
            return f"~~{fmt_inr(v)}~~ <b>{fmt_inr(v*(1-disc))}</b>"
        return fmt_inr(v)
    text = (
        f"📦 <b>{esc(a['name'])}</b>\n"
        f"<i>{esc(a['description'])}</i>\n\n"
        f"📡 Endpoint: <code>/api/{esc(a['endpoint'])}</code>\n"
        f"✅ Status: <b>Available</b>\n\n"
        f"<b>Choose a subscription plan:</b>"
    )
    rows = [
        [{"text": f"📅 Weekly — {price_txt(a['weekly_price'])}",
          "callback_data": f"plan_{api_id}_weekly"}],
        [{"text": f"📅 Monthly — {price_txt(a['monthly_price'])}",
          "callback_data": f"plan_{api_id}_monthly"}],
        [{"text": f"📅 3 Months — {price_txt(a['three_month_price'])}",
          "callback_data": f"plan_{api_id}_three"}],
        [{"text": f"♾️ Lifetime — {price_txt(a['lifetime_price'])}",
          "callback_data": f"plan_{api_id}_lifetime"}],
        [{"text": "◀️ Back to Shop", "callback_data": "shop"}],
    ]
    await q.edit_message_text(text, parse_mode="HTML",
                              reply_markup={"inline_keyboard": rows})

async def show_plan_summary(q, context, api_id, plan):
    a = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not a:
        await q.edit_message_text("API not found.", reply_markup=kb_back("shop")); return
    base_price = plan_price(a, plan)
    if base_price <= 0:
        await q.edit_message_text(
            "⚠️ This plan is not available for this API.",
            reply_markup=kb_back(f"api_{api_id}")); return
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
        f"💰 Price: <b>{fmt_inr(final)}</b>"
        + (f"  <i>({int(disc*100)}% reseller discount)</i>" if disc > 0 else "")
        + f"\n\n💼 Your Wallet: <b>{fmt_inr(user['wallet_balance'])}</b>\n"
    )
    if float(user["wallet_balance"]) < final:
        text += f"\n⚠️ <b>Insufficient balance.</b> Need {fmt_inr(final - float(user['wallet_balance']))} more."
    rows = []
    if float(user["wallet_balance"]) >= final:
        rows.append([{"text": "✅ Buy Now", "callback_data": f"buy_{api_id}_{plan}"}])
    else:
        rows.append([{"text": "➕ Add Funds", "callback_data": "fund"}])
    rows.append([{"text": "◀️ Back", "callback_data": f"api_{api_id}"}])
    await q.edit_message_text(text, parse_mode="HTML",
                              reply_markup={"inline_keyboard": rows})

async def start_buy_flow(q, context, api_id, plan):
    a = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not a:
        await q.edit_message_text("API not found.", reply_markup=kb_back("shop")); return
    base_price = plan_price(a, plan)
    if base_price <= 0:
        await q.edit_message_text("⚠️ Plan not available.",
                                  reply_markup=kb_back(f"api_{api_id}")); return
    user = get_user(q.from_user.id)
    disc = user_discount(user)
    final = round(base_price * (1 - disc), 2)
    if float(user["wallet_balance"]) < final:
        await q.edit_message_text(
            f"❌ Insufficient balance. You need {fmt_inr(final)}.",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "➕ Add Funds", "callback_data": "fund"}],
                [{"text": "◀️ Back", "callback_data": f"plan_{api_id}_{plan}"}]
            ]})
        return
    context.user_data["buy_state"] = "keyname"
    context.user_data["buy_data"] = {"api_id": api_id, "plan": plan, "price": final}
    await q.edit_message_text(
        "✏️ <b>Step 1/2 — API Key Name</b>\n\n"
        "Please enter a <b>name</b> for your API key (label).\n"
        "Example: <code>Rahul Instagram</code>\n\n"
        "Send /cancel to abort.",
        parse_mode="HTML",
        reply_markup={"inline_keyboard": [
            [{"text": "❌ Cancel", "callback_data": "main"}]]})

# ---------------- PROFILE / ORDERS / WALLET ----------------
async def show_profile(q, context):
    user = get_user(q.from_user.id)
    active = db_one("SELECT COUNT(*) c FROM api_keys WHERE user_id=? AND status='active'",
                    (user["chat_id"],))["c"]
    expired = db_one("SELECT COUNT(*) c FROM api_keys WHERE user_id=? AND status='expired'",
                     (user["chat_id"],))["c"]
    total_orders = db_one("SELECT COUNT(*) c FROM orders WHERE user_id=?",
                          (user["chat_id"],))["c"]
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
    await q.edit_message_text(text, parse_mode="HTML",
                              reply_markup={"inline_keyboard": rows})

async def show_orders(q, context, page=1):
    PAGE = 5
    user_id = q.from_user.id
    total = db_one("SELECT COUNT(*) c FROM orders WHERE user_id=?", (user_id,))["c"]
    if total == 0:
        await q.edit_message_text("📦 No orders yet. Visit API Shop to buy.",
                                  reply_markup=kb_back()); return
    pages = max(1, (total + PAGE - 1) // PAGE)
    page = max(1, min(page, pages))
    offset = (page - 1) * PAGE
    rows_db = db_fetch(
        "SELECT o.*, a.name AS api_name FROM orders o "
        "LEFT JOIN apis a ON a.id=o.api_id "
        "WHERE o.user_id=? ORDER BY o.id DESC LIMIT ? OFFSET ?",
        (user_id, PAGE, offset))
    lines = [f"📦 <b>MY ORDERS</b>  <i>(page {page}/{pages})</i>\n"]
    kb = []
    for r in rows_db:
        lines.append(
            f"• <b>{esc(r['order_ref'])}</b> — {esc(r['api_name'] or 'API')}\n"
            f"   {plan_label(r['plan'])} · {fmt_inr(r['amount'])} · {r['status']}")
        kb.append([{"text": f"🔎 {r['order_ref']}", "callback_data": f"order_{r['id']}"}])
    nav = []
    if page > 1: nav.append({"text": "◀️ Prev", "callback_data": f"orders_{page-1}"})
    if page < pages: nav.append({"text": "Next ▶️", "callback_data": f"orders_{page+1}"})
    if nav: kb.append(nav)
    kb.append([{"text": "◀️ Back to Menu", "callback_data": "main"}])
    await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                              reply_markup={"inline_keyboard": kb})

async def show_order_detail(q, context, order_id):
    r = db_one("SELECT o.*, a.name AS api_name FROM orders o "
               "LEFT JOIN apis a ON a.id=o.api_id WHERE o.id=? AND o.user_id=?",
               (order_id, q.from_user.id))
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
    await q.edit_message_text(text, parse_mode="HTML",
                              reply_markup={"inline_keyboard": rows})

async def show_wallet_txns(q, context, page=1):
    PAGE = 8
    user_id = q.from_user.id
    total = db_one("SELECT COUNT(*) c FROM wallet_transactions WHERE user_id=?",
                   (user_id,))["c"]
    if total == 0:
        await q.edit_message_text("No transactions yet.", reply_markup=kb_back("wallet")); return
    pages = max(1, (total + PAGE - 1) // PAGE)
    page = max(1, min(page, pages))
    rows_db = db_fetch(
        "SELECT * FROM wallet_transactions WHERE user_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
        (user_id, PAGE, (page-1)*PAGE))
    lines = [f"📜 <b>WALLET HISTORY</b>  <i>({page}/{pages})</i>\n"]
    for t in rows_db:
        sign = "➕" if t["amount"] > 0 else "➖"
        lines.append(
            f"{sign} <b>{fmt_inr(abs(t['amount']))}</b> — {esc(t['txn_type'])} "
            f"<i>{t['created_at'][:16]}</i>\n   Bal: {fmt_inr(t['balance_after'])}")
    kb = []
    nav = []
    if page > 1: nav.append({"text": "◀️", "callback_data": f"txns_{page-1}"})
    if page < pages: nav.append({"text": "▶️", "callback_data": f"txns_{page+1}"})
    if nav: kb.append(nav)
    kb.append([{"text": "◀️ Back", "callback_data": "wallet"}])
    await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                              reply_markup={"inline_keyboard": kb})

async def show_active_apis(q, context):
    rows_db = db_fetch(
        "SELECT k.*, a.name AS api_name, a.endpoint FROM api_keys k "
        "LEFT JOIN apis a ON a.id=k.api_id "
        "WHERE k.user_id=? AND k.status='active' ORDER BY k.id DESC",
        (q.from_user.id,))
    if not rows_db:
        await q.edit_message_text("🔑 No active APIs. Buy from API Shop.",
                                  reply_markup=kb_back("profile")); return
    lines = ["🔑 <b>MY ACTIVE APIs</b>\n"]
    for k in rows_db:
        url = f"{website_url()}/api/{k['endpoint']}?key={k['api_key']}"
        exp = k["expires_at"][:19] if k["expires_at"] else "Lifetime"
        lines.append(
            f"\n📦 <b>{esc(k['api_name'] or 'API')}</b>\n"
            f"🏷 Name: {esc(k['key_name'])}\n"
            f"👤 Owner: {esc(k['owner_name'])}\n"
            f"🔑 <code>{k['api_key']}</code>\n"
            f"🔗 <code>{url}</code>\n"
            f"⏰ Expires: {exp}")
    await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                              reply_markup=kb_back("profile"))

async def show_expired_apis(q, context):
    rows_db = db_fetch(
        "SELECT k.*, a.name AS api_name FROM api_keys k "
        "LEFT JOIN apis a ON a.id=k.api_id "
        "WHERE k.user_id=? AND k.status!='active' ORDER BY k.id DESC LIMIT 30",
        (q.from_user.id,))
    if not rows_db:
        await q.edit_message_text("No expired APIs.", reply_markup=kb_back("profile")); return
    lines = ["⏰ <b>EXPIRED / INACTIVE APIs</b>\n"]
    for k in rows_db:
        lines.append(f"\n📦 {esc(k['api_name'] or 'API')} — {esc(k['key_name'])}\n"
                     f"   Key: <code>{k['api_key']}</code> · {k['status']}")
    await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                              reply_markup=kb_back("profile"))

# ---------------- ADD FUNDS ----------------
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
        await q.edit_message_text("✅ Payment already credited to your wallet.",
                                  reply_markup=kb_back())
    elif p["status"] == "pending":
        await q.edit_message_text(
            "⏳ Payment still pending.\n\n"
            "Complete the payment using the QR code.\n"
            "Your wallet is credited <b>automatically</b> once Razorpay confirms.",
            parse_mode="HTML", reply_markup=kb_back())
    else:
        await q.edit_message_text(f"Payment status: {p['status']}",
                                  reply_markup=kb_back())

# ---------------- HOW TO / TUTORIAL / SUPPORT / RESELLER ----------------
async def show_howto(q, context):
    text = (
        "📖 <b>HOW TO PURCHASE</b>\n\n"
        "1️⃣ Go to 🛒 <b>API Shop</b>\n"
        "2️⃣ Select the API you need\n"
        "3️⃣ Choose a subscription plan\n"
        "4️⃣ Click <b>Buy Now</b>\n"
        "5️⃣ Enter a key name and owner name\n"
        "6️⃣ Your API key & URL are generated instantly!\n\n"
        "💡 <i>You need sufficient wallet balance. Use ➕ Add Funds first.</i>\n\n"
        "🎬 Watch the purchase tutorial for a step-by-step demo.")
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": "🎬 Purchase Tutorial", "callback_data": "tutorial"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})

async def show_tutorial(q, context):
    rows = db_fetch("SELECT * FROM tutorial_videos ORDER BY id DESC LIMIT 1")
    if not rows:
        await q.edit_message_text(
            "🎬 <b>Purchase Tutorial</b>\n\n"
            "<i>Purchase tutorial is currently unavailable.</i>",
            parse_mode="HTML", reply_markup=kb_back()); return
    vid = rows[0]
    try:
        await context.bot.send_video(
            chat_id=q.from_user.id,
            video=vid["file_id"],
            caption=esc(vid["caption"] or "How to purchase APIs"),
            parse_mode="HTML")
        await q.edit_message_text("🎬 Tutorial sent above! ☝️", reply_markup=kb_back())
    except Exception as e:
        await q.edit_message_text(f"🎬 Failed to send tutorial: {esc(str(e))}",
                                  reply_markup=kb_back())

async def show_support(q, context):
    sup = support_user()
    text = (
        "🆘 <b>HELP & SUPPORT</b>\n\n"
        f"👤 Support: @{esc(sup)}\n\n"
        "<b>FAQ:</b>\n"
        "• <b>How do I get an API key?</b> Buy any plan from API Shop. Your key is generated automatically.\n"
        "• <b>Payment failed?</b> Contact support with your Transaction ID.\n"
        "• <b>API not working?</b> Check your key & endpoint, then contact support.\n"
        "• <b>Subscription expired?</b> Purchase a new plan from API Shop.\n"
        "• <b>Reseller?</b> Use the Become a Reseller menu.\n")
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": f"👤 Contact @{sup}", "url": f"https://t.me/{sup}"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})

async def show_reseller(q, context):
    price = get_reseller_price()
    disc = int(get_reseller_discount() * 100)
    user = get_user(q.from_user.id)
    if int(user["is_reseller"] or 0):
        text = (
            "🤝 <b>RESELLER PROGRAM</b>\n\n"
            f"✅ You are an active reseller!\n"
            f"🎁 Discount: {disc}% off all API purchases.\n"
            f"💼 Wallet: {fmt_inr(user['wallet_balance'])}")
        await q.edit_message_text(text, parse_mode="HTML", reply_markup={
            "inline_keyboard": [
                [{"text": "🛒 API Shop", "callback_data": "shop"}],
                [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})
        return
    text = (
        "🤝 <b>BECOME A RESELLER</b>\n\n"
        f"💰 One-time fee: <b>{fmt_inr(price)}</b>\n"
        f"🎁 Get {disc}% discount on all API purchases\n"
        f"📈 Sell APIs to your customers\n"
        f"⚡ Instant activation\n\n"
        f"💼 Your wallet: {fmt_inr(user['wallet_balance'])}\n\n"
        "Click below to purchase reseller access (deducted from wallet).")
    if float(user["wallet_balance"]) < price:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup={
            "inline_keyboard": [
                [{"text": "➕ Add Funds", "callback_data": "fund"}],
                [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})
        return
    await q.edit_message_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": f"✅ Buy Reseller Access ({fmt_inr(price)})",
              "callback_data": "reseller_buy"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})

async def start_reseller_purchase(q, context):
    user_id = q.from_user.id
    price = get_reseller_price()
    user = get_user(user_id)
    if int(user["is_reseller"] or 0):
        await q.edit_message_text("You are already a reseller.", reply_markup=kb_back()); return
    ok, new_bal, err = wallet_debit(user_id, price, "reseller_purchase",
                                    "Reseller program registration")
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
        f"🎁 Discount: <b>{disc}%</b> on all API purchases\n\n"
        f"Start buying APIs at discounted prices!",
        parse_mode="HTML",
        reply_markup={"inline_keyboard": [
            [{"text": "🛒 API Shop", "callback_data": "shop"}],
            [{"text": "◀️ Back to Menu", "callback_data": "main"}]]})
    tg_send(ADMIN_ID,
            f"🤝 <b>New Reseller</b>\nUser: <code>{user_id}</code>\nPaid: {fmt_inr(price)}")

# ---------------- MESSAGE HANDLER ----------------
async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg:
        return

    # Video upload for tutorial (admin)
    if msg.video and update.effective_user.id == ADMIN_ID:
        await handle_admin_video(update, context)
        return

    if not msg.text:
        return

    text = msg.text.strip()
    chat_id = msg.chat_id

    if text.startswith("/cancel"):
        context.user_data.clear()
        await msg.reply_text("❌ Cancelled.", reply_markup=kb_main()); return

    # ============ Buy flow ============
    if context.user_data.get("buy_state") == "keyname":
        if len(text) < 2 or len(text) > 60:
            await msg.reply_text("❌ Please enter a valid key name (2-60 chars)."); return
        context.user_data["buy_data"]["key_name"] = text
        context.user_data["buy_state"] = "ownername"
        await msg.reply_text(
            "✅ Key name saved.\n\n"
            "✏️ <b>Step 2/2 — Owner Name</b>\n\n"
            "Please enter the <b>API owner's name</b>:\n"
            "Example: <code>Rahul</code>", parse_mode="HTML")
        return

    if context.user_data.get("buy_state") == "ownername":
        if len(text) < 2 or len(text) > 60:
            await msg.reply_text("❌ Please enter a valid owner name (2-60 chars)."); return
        await complete_purchase(msg, context, text); return

    # ============ Fund flow ============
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

    # ============ Admin states ============
    if update.effective_user.id == ADMIN_ID:
        if await handle_admin_text(update, context, text):
            return

    await msg.reply_text("Use /start to open the main menu.")

async def complete_purchase(msg, context, owner_name):
    u = msg.from_user
    chat_id = u.id
    data = context.user_data.get("buy_data") or {}
    api_id = data.get("api_id")
    plan = data.get("plan")
    price = data.get("price")
    key_name = data.get("key_name")
    if not api_id or not plan or price is None:
        context.user_data.clear()
        await msg.reply_text("Session expired. Please start over.", reply_markup=kb_main()); return

    api = db_one("SELECT * FROM apis WHERE id=? AND enabled=1", (api_id,))
    if not api:
        context.user_data.clear()
        await msg.reply_text("API unavailable.", reply_markup=kb_main()); return

    # Recompute price server-side (safety)
    user = get_user(chat_id)
    disc = user_discount(user)
    expected = round(plan_price(api, plan) * (1 - disc), 2)
    if expected <= 0:
        context.user_data.clear()
        await msg.reply_text("Plan not available.", reply_markup=kb_main()); return
    if abs(expected - float(price)) > 0.01:
        price = expected

    order_ref = gen_txn_id("ORD")
    ok, new_bal, err = wallet_debit(
        chat_id, price, "purchase",
        f"Purchase {api['name']} · {plan_label(plan)}", order_ref)
    if not ok:
        context.user_data.clear()
        await msg.reply_text(f"❌ Payment failed: {esc(err)}", reply_markup=kb_main()); return

    api_key = gen_api_key()
    dur = plan_duration(plan)
    expires_at = (datetime.now(timezone.utc) + dur).isoformat(timespec="seconds") if dur else None

    key_id = db_exec(
        "INSERT INTO api_keys(api_key,user_id,api_id,key_name,owner_name,plan,created_at,expires_at,status) "
        "VALUES(?,?,?,?,?,?,?,?,'active')",
        (api_key, chat_id, api_id, key_name, owner_name, plan, now_iso(), expires_at))
    db_exec(
        "INSERT INTO orders(order_ref,user_id,api_id,api_key_id,plan,amount,payment_method,status,created_at,expires_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (order_ref, chat_id, api_id, key_id, plan, price, "wallet", "completed",
         now_iso(), expires_at))

    url = f"{website_url()}/api/{api['endpoint']}?key={api_key}"
    exp_str = expires_at[:19].replace("T", " ") if expires_at else "Lifetime (Never expires)"
    text = (
        f"🎉 <b>PURCHASE SUCCESSFUL!</b>\n\n"
        f"📦 API: <b>{esc(api['name'])}</b>\n"
        f"📅 Plan: {plan_label(plan)}\n"
        f"👤 Owner: {esc(owner_name)}\n"
        f"🏷 Key Name: {esc(key_name)}\n\n"
        f"🔑 <b>API KEY:</b>\n<code>{api_key}</code>\n\n"
        f"🔗 <b>API URL:</b>\n<code>{url}</code>\n\n"
        f"✅ Status: <b>ACTIVE</b>\n"
        f"📅 Purchased: {now_iso()[:19].replace('T', ' ')}\n"
        f"⏰ Expires: {exp_str}\n\n"
        f"💼 New Balance: {fmt_inr(new_bal)}\n"
        f"🧾 Order: <code>{order_ref}</code>")
    context.user_data.clear()
    await msg.reply_text(text, parse_mode="HTML", reply_markup={
        "inline_keyboard": [
            [{"text": "📦 My Orders", "callback_data": "orders_1"}],
            [{"text": "◀️ Main Menu", "callback_data": "main"}]]})
    tg_send(ADMIN_ID,
            f"🛒 <b>New Purchase</b>\n"
            f"User: <code>{chat_id}</code>\n"
            f"API: {esc(api['name'])}\nPlan: {plan_label(plan)}\n"
            f"Amount: {fmt_inr(price)}\nOrder: <code>{order_ref}</code>")

async def create_and_send_qr(msg, context, amount):
    chat_id = msg.chat_id
    status_msg = await msg.reply_text("⏳ Creating Razorpay QR code...")
    txn_id, qr, err = create_razorpay_qr(chat_id, amount)
    if err:
        txn_id, link, err2 = create_razorpay_link(chat_id, amount)
        if err2:
            await status_msg.edit_text(
                f"❌ Failed to create payment QR.\nError: {esc(err2)}\n"
                f"Please contact support.")
            return
        short_url = link.get("short_url")
        try: await status_msg.delete()
        except Exception: pass
        await msg.reply_text(
            f"💳 <b>Payment Link Created</b>\n\n"
            f"Amount: <b>{fmt_inr(amount)}</b>\n"
            f"Txn ID: <code>{txn_id}</code>\n\n"
            f"Click the button below to pay. Wallet will be credited automatically.",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": f"💳 Pay {fmt_inr(amount)}", "url": short_url}],
                [{"text": "❌ Cancel", "callback_data": "main"}]]})
        return

    image_url = qr.get("image_url")
    caption = (
        f"💳 <b>SCAN & PAY</b>\n\n"
        f"💰 Amount: <b>{fmt_inr(amount)}</b>\n"
        f"🧾 Txn ID: <code>{txn_id}</code>\n\n"
        f"Use any UPI app to scan the QR code.\n"
        f"Your wallet is credited <b>automatically</b> after payment is confirmed.\n\n"
        f"<i>Send /cancel to abort.</i>")
    qr_msg = await msg.reply_photo(
        image_url, caption=caption, parse_mode="HTML",
        reply_markup={"inline_keyboard": [
            [{"text": "🔄 Check Payment", "callback_data": f"chkpay_{txn_id}"}],
            [{"text": "❌ Cancel", "callback_data": "main"}]]})
    db_exec("UPDATE payments SET qr_message_id=? WHERE txn_id=?",
            (qr_msg.message_id, txn_id))
    try: await status_msg.delete()
    except Exception: pass

# ============================================================
# ADMIN PANEL
# ============================================================
def admin_kb():
    return {"inline_keyboard": [
        [{"text": "📊 Statistics", "callback_data": "adm_stats"},
         {"text": "🔌 API Management", "callback_data": "adm_apis"}],
        [{"text": "👥 Customers", "callback_data": "adm_customers"},
         {"text": "📦 Orders", "callback_data": "adm_orders"}],
        [{"text": "🔑 API Keys", "callback_data": "adm_keys"},
         {"text": "💳 Payments", "callback_data": "adm_payments"}],
        [{"text": "💰 Add Funds", "callback_data": "adm_addfunds"},
         {"text": "💸 Deduct Funds", "callback_data": "adm_deductfunds"}],
        [{"text": "🤝 Resellers", "callback_data": "adm_resellers"},
         {"text": "🎬 Tutorial Video", "callback_data": "adm_tutorial"}],
        [{"text": "📢 Broadcast", "callback_data": "adm_broadcast"},
         {"text": "⚙️ Settings", "callback_data": "adm_settings"}],
        [{"text": "📈 Analytics", "callback_data": "adm_analytics"},
         {"text": "🗄️ DB Stats", "callback_data": "adm_dbstats"}],
        [{"text": "◀️ Main Menu", "callback_data": "main"}]]}

async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("⛔ Access denied."); return
    await update.message.reply_text(
        "🛠️ <b>ADMIN PANEL</b>\n\nChoose an option:",
        parse_mode="HTML", reply_markup=admin_kb())

async def handle_admin_callback(q, context, data):
    if data == "adm":
        await q.edit_message_text("🛠️ <b>ADMIN PANEL</b>\n\nChoose an option:",
                                  parse_mode="HTML", reply_markup=admin_kb()); return

    if data == "adm_stats":
        total_users = db_one("SELECT COUNT(*) c FROM users")["c"]
        total_orders = db_one("SELECT COUNT(*) c FROM orders")["c"]
        total_revenue = db_one("SELECT COALESCE(SUM(amount),0) s FROM orders WHERE status='completed'")["s"]
        active_keys = db_one("SELECT COUNT(*) c FROM api_keys WHERE status='active'")["c"]
        expired_keys = db_one("SELECT COUNT(*) c FROM api_keys WHERE status='expired'")["c"]
        resellers = db_one("SELECT COUNT(*) c FROM users WHERE is_reseller=1")["c"]
        total_deposits = db_one("SELECT COALESCE(SUM(amount),0) s FROM wallet_transactions WHERE txn_type='topup'")["s"]
        today = datetime.now(timezone.utc).date().isoformat()
        today_rev = db_one("SELECT COALESCE(SUM(amount),0) s FROM orders WHERE substr(created_at,1,10)=?", (today,))["s"]
        today_orders = db_one("SELECT COUNT(*) c FROM orders WHERE substr(created_at,1,10)=?", (today,))["c"]
        text = (
            "📊 <b>ADMIN DASHBOARD</b>\n\n"
            f"👥 Users: <b>{total_users}</b>\n"
            f"📦 Total Orders: <b>{total_orders}</b>\n"
            f"💰 Total Revenue: <b>{fmt_inr(total_revenue)}</b>\n"
            f"💳 Total Deposits: <b>{fmt_inr(total_deposits)}</b>\n"
            f"🔑 Active Keys: <b>{active_keys}</b>\n"
            f"⏰ Expired Keys: <b>{expired_keys}</b>\n"
            f"🤝 Resellers: <b>{resellers}</b>\n\n"
            f"📅 Today's Revenue: <b>{fmt_inr(today_rev)}</b>\n"
            f"📅 Today's Orders: <b>{today_orders}</b>")
        await q.edit_message_text(text, parse_mode="HTML",
                                  reply_markup={"inline_keyboard": [
                                      [{"text": "◀️ Back", "callback_data": "adm"}]]})
        return

    if data == "adm_apis":
        apis = db_fetch("SELECT * FROM apis ORDER BY id ASC")
        lines = ["🔌 <b>API MANAGEMENT</b>\n"]
        for a in apis:
            lines.append(f"• #{a['id']} <b>{esc(a['name'])}</b> "
                         f"({'enabled' if a['enabled'] else 'disabled'})\n"
                         f"   <code>{esc(a['endpoint'])}</code>")
        kb = [[{"text": "➕ Add New API", "callback_data": "adm_addapi"}]]
        for a in apis:
            kb.append([
                {"text": f"✏️ {a['name']}", "callback_data": f"adm_editapi_{a['id']}"},
                {"text": "🗑️", "callback_data": f"adm_delapi_{a['id']}"}])
        kb.append([{"text": "◀️ Back", "callback_data": "adm"}])
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup={"inline_keyboard": kb})
        return

    if data == "adm_addapi":
        context.user_data["adm_state"] = "addapi_name"
        context.user_data["adm_data"] = {}
        await q.edit_message_text(
            "➕ <b>ADD NEW API — Step 1/9</b>\n\n"
            "Enter API <b>Name</b>:\nExample: Facebook API",
            parse_mode="HTML", reply_markup=kb_back("adm_apis")); return

    if data.startswith("adm_delapi_"):
        api_id = int(data.split("_")[-1])
        api = db_one("SELECT * FROM apis WHERE id=?", (api_id,))
        if not api:
            await q.edit_message_text("Not found.", reply_markup=kb_back("adm_apis")); return
        db_exec("UPDATE apis SET enabled=0 WHERE id=?", (api_id,))
        admin_log("api_disable", f"api_id={api_id} name={api['name']}")
        await q.edit_message_text(
            f"✅ Disabled API <b>{esc(api['name'])}</b>.\n\n"
            f"<i>Purchase records preserved. API hidden from shop.</i>",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "◀️ Back to APIs", "callback_data": "adm_apis"}]]})
        return

    if data.startswith("adm_editapi_"):
        api_id = int(data.split("_")[-1])
        api = db_one("SELECT * FROM apis WHERE id=?", (api_id,))
        if not api:
            await q.edit_message_text("Not found.", reply_markup=kb_back("adm_apis")); return
        text = (
            f"✏️ <b>EDIT: {esc(api['name'])}</b>\n\n"
            f"Endpoint: <code>{esc(api['endpoint'])}</code>\n"
            f"Upstream: <code>{esc(api['upstream_url'])}</code>\n\n"
            f"Weekly: {fmt_inr(api['weekly_price'])}\n"
            f"Monthly: {fmt_inr(api['monthly_price'])}\n"
            f"3-Month: {fmt_inr(api['three_month_price'])}\n"
            f"Lifetime: {fmt_inr(api['lifetime_price'])}\n"
            f"Enabled: {'✅' if api['enabled'] else '❌'}")
        await q.edit_message_text(text, parse_mode="HTML",
                                  reply_markup={"inline_keyboard": [
                                      [{"text": "💰 Edit Prices", "callback_data": f"adm_editprice_{api_id}"}],
                                      [{"text": "🔄 Toggle Enable", "callback_data": f"adm_toggleapi_{api_id}"}],
                                      [{"text": "◀️ Back", "callback_data": "adm_apis"}]]})
        return

    if data.startswith("adm_toggleapi_"):
        api_id = int(data.split("_")[-1])
        api = db_one("SELECT * FROM apis WHERE id=?", (api_id,))
        new = 0 if api["enabled"] else 1
        db_exec("UPDATE apis SET enabled=? WHERE id=?", (new, api_id))
        admin_log("api_toggle", f"api_id={api_id} enabled={new}")
        await q.edit_message_text(
            f"✅ API <b>{esc(api['name'])}</b> now {'ENABLED' if new else 'DISABLED'}.",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "◀️ Back", "callback_data": f"adm_editapi_{api_id}"}]]})
        return

    if data.startswith("adm_editprice_"):
        api_id = int(data.split("_")[-1])
        context.user_data["adm_state"] = "editprice_weekly"
        context.user_data["adm_data"] = {"api_id": api_id}
        await q.edit_message_text(
            "💰 <b>EDIT PRICES — Weekly (Step 1/4)</b>\n\n"
            "Enter weekly price (₹):",
            parse_mode="HTML", reply_markup=kb_back(f"adm_editapi_{api_id}")); return

    if data == "adm_customers":
        users = db_fetch("SELECT * FROM users ORDER BY registered_at DESC LIMIT 20")
        lines = ["👥 <b>RECENT CUSTOMERS</b>\n"]
        for u in users:
            lines.append(f"• <code>{u['chat_id']}</code> "
                         f"@{esc(u['username']) if u['username'] else '—'} "
                         f"· {fmt_inr(u['wallet_balance'])}")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup={"inline_keyboard": [
                                      [{"text": "🔍 Search Customer", "callback_data": "adm_search"}],
                                      [{"text": "◀️ Back", "callback_data": "adm"}]]})
        return

    if data == "adm_search":
        context.user_data["adm_state"] = "search_customer"
        await q.edit_message_text(
            "🔍 <b>SEARCH CUSTOMER</b>\n\n"
            "Enter Telegram chat ID or username:",
            parse_mode="HTML", reply_markup=kb_back("adm_customers")); return

    if data == "adm_orders":
        orders = db_fetch(
            "SELECT o.*, a.name AS api_name FROM orders o "
            "LEFT JOIN apis a ON a.id=o.api_id ORDER BY o.id DESC LIMIT 20")
        lines = ["📦 <b>RECENT ORDERS</b>\n"]
        for o in orders:
            lines.append(f"• {esc(o['order_ref'])} · {esc(o['api_name'] or 'API')}\n"
                         f"   User <code>{o['user_id']}</code> · {fmt_inr(o['amount'])} · {o['status']}")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return

    if data == "adm_keys":
        keys = db_fetch(
            "SELECT k.*, a.name AS api_name FROM api_keys k "
            "LEFT JOIN apis a ON a.id=k.api_id ORDER BY k.id DESC LIMIT 20")
        lines = ["🔑 <b>API KEYS</b>\n"]
        for k in keys:
            lines.append(f"• <code>{k['api_key'][:16]}…</code> · {esc(k['api_name'] or 'API')}\n"
                         f"   User <code>{k['user_id']}</code> · {k['status']} · {k['requests_total']} reqs")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return

    if data == "adm_payments":
        pays = db_fetch("SELECT * FROM payments ORDER BY id DESC LIMIT 20")
        lines = ["💳 <b>RECENT PAYMENTS</b>\n"]
        for p in pays:
            lines.append(f"• {esc(p['txn_id'])} · {fmt_inr(p['amount'])} · {p['status']}\n"
                         f"   User <code>{p['user_id']}</code>")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return

    if data == "adm_addfunds":
        context.user_data["adm_state"] = "addfunds_chatid"
        await q.edit_message_text(
            "💰 <b>ADD CUSTOMER FUNDS — Step 1/2</b>\n\n"
            "Enter customer's Telegram Chat ID:",
            parse_mode="HTML", reply_markup=kb_back("adm")); return

    if data == "adm_deductfunds":
        context.user_data["adm_state"] = "deductfunds_chatid"
        await q.edit_message_text(
            "💸 <b>DEDUCT CUSTOMER FUNDS — Step 1/2</b>\n\n"
            "Enter customer's Telegram Chat ID:",
            parse_mode="HTML", reply_markup=kb_back("adm")); return

    if data == "adm_resellers":
        rs = db_fetch("SELECT u.*, r.paid_amount, r.registered_at AS r_at "
                      "FROM resellers r JOIN users u ON u.chat_id=r.user_id "
                      "ORDER BY r.registered_at DESC LIMIT 20")
        lines = ["🤝 <b>RESELLERS</b>\n"]
        for r in rs:
            lines.append(f"• <code>{r['chat_id']}</code> @{esc(r['username'])} "
                         f"· paid {fmt_inr(r['paid_amount'] or 0)}")
        if not rs: lines.append("No resellers yet.")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup={"inline_keyboard": [
                                      [{"text": f"💰 Set Price (current {fmt_inr(get_reseller_price())})",
                                        "callback_data": "adm_setresprice"}],
                                      [{"text": "◀️ Back", "callback_data": "adm"}]]})
        return

    if data == "adm_setresprice":
        context.user_data["adm_state"] = "set_reseller_price"
        await q.edit_message_text(
            f"💰 Current reseller price: {fmt_inr(get_reseller_price())}\n\n"
            f"Enter new price (₹):",
            parse_mode="HTML", reply_markup=kb_back("adm_resellers")); return

    if data == "adm_tutorial":
        rows = db_fetch("SELECT * FROM tutorial_videos ORDER BY id DESC LIMIT 1")
        current = f"✅ Current video uploaded at {rows[0]['uploaded_at'][:19]}" if rows else "❌ No tutorial uploaded"
        await q.edit_message_text(
            "🎬 <b>TUTORIAL VIDEO MANAGEMENT</b>\n\n"
            f"{current}\n\nChoose an action:",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "📤 Upload New Tutorial", "callback_data": "adm_tutorial_up"}],
                [{"text": "🗑️ Delete Tutorial", "callback_data": "adm_tutorial_del"}],
                [{"text": "◀️ Back", "callback_data": "adm"}]]})
        return

    if data == "adm_tutorial_up":
        context.user_data["adm_state"] = "tutorial_upload"
        await q.edit_message_text(
            "📤 <b>UPLOAD PURCHASE TUTORIAL VIDEO</b>\n\n"
            "Please send the video file (as a Telegram video message).\n\n"
            "Send /cancel to abort.",
            parse_mode="HTML", reply_markup=kb_back("adm_tutorial")); return

    if data == "adm_tutorial_del":
        db_exec("DELETE FROM tutorial_videos")
        admin_log("tutorial_delete")
        await q.edit_message_text(
            "✅ Tutorial video deleted.",
            reply_markup={"inline_keyboard": [
                [{"text": "◀️ Back", "callback_data": "adm_tutorial"}]]})
        return

    if data == "adm_broadcast":
        context.user_data["adm_state"] = "broadcast_text"
        await q.edit_message_text(
            "📢 <b>BROADCAST MESSAGE</b>\n\n"
            "Send the text message you want to broadcast to all users.\n\n"
            "Send /cancel to abort.",
            parse_mode="HTML", reply_markup=kb_back("adm")); return

    if data == "adm_settings":
        await q.edit_message_text(
            "⚙️ <b>SETTINGS</b>\n\n"
            f"Support: @{esc(support_user())}\n"
            f"Website: {esc(website_url())}\n"
            f"Reseller Price: {fmt_inr(get_reseller_price())}\n"
            f"Reseller Discount: {int(get_reseller_discount()*100)}%",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "🆘 Change Support Username", "callback_data": "adm_set_support"}],
                [{"text": "🌐 Change Website URL", "callback_data": "adm_set_website"}],
                [{"text": "◀️ Back", "callback_data": "adm"}]]})
        return

    if data == "adm_set_support":
        context.user_data["adm_state"] = "set_support"
        await q.edit_message_text(
            "Enter new support username (without @):",
            parse_mode="HTML", reply_markup=kb_back("adm_settings")); return

    if data == "adm_set_website":
        context.user_data["adm_state"] = "set_website"
        await q.edit_message_text(
            "Enter new website URL (e.g. https://yourdomain.com):",
            parse_mode="HTML", reply_markup=kb_back("adm_settings")); return

    if data == "adm_analytics":
        usage = db_fetch(
            "SELECT a.name, COUNT(u.id) AS total, "
            "SUM(CASE WHEN u.status='ok' THEN 1 ELSE 0 END) AS ok_count, "
            "SUM(CASE WHEN u.status!='ok' THEN 1 ELSE 0 END) AS fail_count "
            "FROM apis a LEFT JOIN api_usage_logs u ON u.api_id=a.id "
            "GROUP BY a.id ORDER BY total DESC LIMIT 10")
        lines = ["📈 <b>API ANALYTICS</b>\n"]
        for u in usage:
            lines.append(f"• <b>{esc(u['name'])}</b>: {u['total'] or 0} reqs "
                         f"(✅{u['ok_count'] or 0} ❌{u['fail_count'] or 0})")
        await q.edit_message_text("\n".join(lines), parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return

    if data == "adm_dbstats":
        stats = {
            "users": db_one("SELECT COUNT(*) c FROM users")["c"],
            "apis": db_one("SELECT COUNT(*) c FROM apis")["c"],
            "api_keys": db_one("SELECT COUNT(*) c FROM api_keys")["c"],
            "orders": db_one("SELECT COUNT(*) c FROM orders")["c"],
            "payments": db_one("SELECT COUNT(*) c FROM payments")["c"],
            "wtx": db_one("SELECT COUNT(*) c FROM wallet_transactions")["c"],
            "usage_logs": db_one("SELECT COUNT(*) c FROM api_usage_logs")["c"],
        }
        text = "🗄️ <b>DATABASE STATISTICS</b>\n\n" + "\n".join(
            f"• {k}: <b>{v}</b>" for k, v in stats.items())
        await q.edit_message_text(text, parse_mode="HTML",
                                  reply_markup=kb_back("adm")); return

    await q.edit_message_text("Unknown admin option.", reply_markup=kb_back("adm"))

async def handle_admin_text(update, context, text):
    state = context.user_data.get("adm_state")
    if not state:
        return False

    if state.startswith("addapi_"):
        field = state.split("_", 1)[1]
        data = context.user_data.setdefault("adm_data", {})
        if field == "name":
            data["name"] = text[:100]
            context.user_data["adm_state"] = "addapi_desc"
            await update.message.reply_text(
                "➕ <b>Step 2/9 — Description</b>\nEnter short description:",
                parse_mode="HTML"); return True
        if field == "desc":
            data["description"] = text[:300]
            context.user_data["adm_state"] = "addapi_endpoint"
            await update.message.reply_text(
                "➕ <b>Step 3/9 — Endpoint</b>\n"
                "Enter endpoint slug (unique, no spaces):\nExample: <code>facebook</code>",
                parse_mode="HTML"); return True
        if field == "endpoint":
            slug = re.sub(r"[^a-z0-9_-]", "", text.lower())
            if not slug or db_one("SELECT id FROM apis WHERE endpoint=?", (slug,)):
                await update.message.reply_text("❌ Invalid or taken endpoint. Try again:"); return True
            data["endpoint"] = slug
            context.user_data["adm_state"] = "addapi_upstream"
            await update.message.reply_text(
                "➕ <b>Step 4/9 — Upstream URL</b>\n"
                "Enter the full upstream URL (e.g. https://api.example.com/endpoint):",
                parse_mode="HTML"); return True
        if field == "upstream":
            if not text.startswith("http"):
                await update.message.reply_text("❌ Must start with http(s). Try again:"); return True
            data["upstream_url"] = text
            context.user_data["adm_state"] = "addapi_params"
            await update.message.reply_text(
                "➕ <b>Step 5/9 — Params</b>\n"
                "Enter comma-separated parameter names (e.g. <code>number,country</code>):",
                parse_mode="HTML"); return True
        if field == "params":
            data["upstream_params"] = [p.strip() for p in text.split(",") if p.strip()]
            context.user_data["adm_state"] = "addapi_key"
            await update.message.reply_text(
                "➕ <b>Step 6/9 — Upstream API key</b>\n"
                "Enter upstream key (or type <code>skip</code>):",
                parse_mode="HTML"); return True
        if field == "key":
            data["upstream_key"] = "" if text.lower() == "skip" else text
            context.user_data["adm_state"] = "addapi_weekly"
            await update.message.reply_text("➕ <b>Step 7/9 — Weekly price (₹)</b>",
                                            parse_mode="HTML"); return True
        if field == "weekly":
            try: data["weekly_price"] = float(text)
            except: await update.message.reply_text("❌ Enter number:"); return True
            context.user_data["adm_state"] = "addapi_monthly"
            await update.message.reply_text("➕ <b>Step 8/9 — Monthly price (₹)</b>",
                                            parse_mode="HTML"); return True
        if field == "monthly":
            try: data["monthly_price"] = float(text)
            except: await update.message.reply_text("❌ Enter number:"); return True
            context.user_data["adm_state"] = "addapi_three"
            await update.message.reply_text("➕ <b>Step 9a/9 — 3-Month price (₹)</b>",
                                            parse_mode="HTML"); return True
        if field == "three":
            try: data["three_month_price"] = float(text)
            except: await update.message.reply_text("❌ Enter number:"); return True
            context.user_data["adm_state"] = "addapi_lifetime"
            await update.message.reply_text("➕ <b>Step 9b/9 — Lifetime price (₹)</b>",
                                            parse_mode="HTML"); return True
        if field == "lifetime":
            try: data["lifetime_price"] = float(text)
            except: await update.message.reply_text("❌ Enter number:"); return True
            try:
                db_exec(
                    "INSERT INTO apis(name,description,endpoint,upstream_url,upstream_method,"
                    "upstream_params,upstream_key,upstream_key_param,weekly_price,monthly_price,"
                    "three_month_price,lifetime_price,enabled,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
                    (data["name"], data["description"], data["endpoint"],
                     data["upstream_url"], "GET", json.dumps(data.get("upstream_params", [])),
                     data.get("upstream_key", ""), "key",
                     data.get("weekly_price", 0), data.get("monthly_price", 0),
                     data.get("three_month_price", 0), data.get("lifetime_price", 0),
                     now_iso()))
                admin_log("api_add", f"endpoint={data['endpoint']} name={data['name']}")
                await update.message.reply_text(
                    f"✅ <b>API Added!</b>\n\n"
                    f"📦 {esc(data['name'])}\n"
                    f"📡 /api/{esc(data['endpoint'])}\n"
                    f"💰 Weekly: {fmt_inr(data['weekly_price'])}\n"
                    f"💰 Monthly: {fmt_inr(data['monthly_price'])}\n"
                    f"💰 3-Month: {fmt_inr(data['three_month_price'])}\n"
                    f"💰 Lifetime: {fmt_inr(data['lifetime_price'])}",
                    parse_mode="HTML",
                    reply_markup={"inline_keyboard": [
                        [{"text": "🔌 API List", "callback_data": "adm_apis"}],
                        [{"text": "◀️ Admin Panel", "callback_data": "adm"}]]})
            except Exception as e:
                await update.message.reply_text(f"❌ Failed: {esc(str(e))}")
            context.user_data.pop("adm_state", None)
            context.user_data.pop("adm_data", None)
            return True

    if state.startswith("editprice_"):
        field = state.split("_", 1)[1]
        data = context.user_data.setdefault("adm_data", {})
        try: val = float(text)
        except Exception:
            await update.message.reply_text("❌ Enter a number:"); return True
        col = {"weekly": "weekly_price", "monthly": "monthly_price",
               "three": "three_month_price", "lifetime": "lifetime_price"}[field]
        db_exec(f"UPDATE apis SET {col}=? WHERE id=?", (val, data["api_id"]))
        if field == "weekly":
            context.user_data["adm_state"] = "editprice_monthly"
            await update.message.reply_text("Enter monthly price (₹):")
        elif field == "monthly":
            context.user_data["adm_state"] = "editprice_three"
            await update.message.reply_text("Enter 3-month price (₹):")
        elif field == "three":
            context.user_data["adm_state"] = "editprice_lifetime"
            await update.message.reply_text("Enter lifetime price (₹):")
        else:
            await update.message.reply_text(
                "✅ Prices updated.",
                reply_markup={"inline_keyboard": [
                    [{"text": "🔌 API List", "callback_data": "adm_apis"}]]})
            context.user_data.pop("adm_state", None)
            context.user_data.pop("adm_data", None)
        return True

    if state == "search_customer":
        row = db_one("SELECT * FROM users WHERE chat_id=? OR username=?", (text, text))
        if not row:
            await update.message.reply_text("❌ Not found. Try again:"); return True
        active = db_one("SELECT COUNT(*) c FROM api_keys WHERE user_id=? AND status='active'",
                        (row["chat_id"],))["c"]
        await update.message.reply_text(
            f"👤 <b>Customer</b>\n\n"
            f"🆔 <code>{row['chat_id']}</code>\n"
            f"👤 @{esc(row['username'])}\n"
            f"💼 Balance: {fmt_inr(row['wallet_balance'])}\n"
            f"📥 Added: {fmt_inr(row['total_added'])}\n"
            f"📤 Spent: {fmt_inr(row['total_spent'])}\n"
            f"🔑 Active Keys: {active}\n"
            f"🤝 Reseller: {'YES' if row['is_reseller'] else 'No'}",
            parse_mode="HTML", reply_markup=kb_back("adm_customers"))
        context.user_data.pop("adm_state", None)
        return True

    if state == "addfunds_chatid":
        try: chat_id = int(text)
        except: await update.message.reply_text("❌ Invalid chat ID:"); return True
        user = get_user(chat_id)
        if not user:
            await update.message.reply_text("❌ User not found. Try again:"); return True
        context.user_data["adm_data"] = {"chat_id": chat_id}
        context.user_data["adm_state"] = "addfunds_amount"
        await update.message.reply_text(
            f"Customer: <code>{chat_id}</code> @{esc(user['username'])}\n\n"
            f"Enter amount to add (₹):", parse_mode="HTML"); return True

    if state == "addfunds_amount":
        try: amt = float(text)
        except: await update.message.reply_text("❌ Enter number:"); return True
        if amt <= 0:
            await update.message.reply_text("❌ Must be > 0:"); return True
        data = context.user_data["adm_data"]
        ok, new_bal, err = wallet_credit(
            data["chat_id"], amt, "admin_credit",
            f"Admin credit by {ADMIN_ID}")
        if not ok:
            await update.message.reply_text(f"❌ Failed: {err}")
        else:
            admin_log("admin_add_funds", f"chat_id={data['chat_id']} amount={amt}")
            await update.message.reply_text(
                f"✅ <b>FUNDS ADDED SUCCESSFULLY</b>\n\n"
                f"Customer ID: <code>{data['chat_id']}</code>\n"
                f"Amount: {fmt_inr(amt)}\n"
                f"New Balance: {fmt_inr(new_bal)}",
                parse_mode="HTML",
                reply_markup={"inline_keyboard": [
                    [{"text": "◀️ Admin Panel", "callback_data": "adm"}]]})
            tg_send(data["chat_id"],
                    f"💰 <b>Funds Added by Admin</b>\n\n"
                    f"➕ {fmt_inr(amt)}\n"
                    f"💼 New Balance: <b>{fmt_inr(new_bal)}</b>")
        context.user_data.pop("adm_state", None)
        context.user_data.pop("adm_data", None)
        return True

    if state == "deductfunds_chatid":
        try: chat_id = int(text)
        except: await update.message.reply_text("❌ Invalid chat ID:"); return True
        user = get_user(chat_id)
        if not user:
            await update.message.reply_text("❌ User not found. Try again:"); return True
        context.user_data["adm_data"] = {"chat_id": chat_id}
        context.user_data["adm_state"] = "deductfunds_amount"
        await update.message.reply_text(
            f"Customer: <code>{chat_id}</code> @{esc(user['username'])}\n"
            f"Current balance: {fmt_inr(user['wallet_balance'])}\n\n"
            f"Enter amount to deduct (₹):", parse_mode="HTML"); return True

    if state == "deductfunds_amount":
        try: amt = float(text)
        except: await update.message.reply_text("❌ Enter number:"); return True
        if amt <= 0:
            await update.message.reply_text("❌ Must be > 0:"); return True
        data = context.user_data["adm_data"]
        ok, new_bal, err = wallet_debit(
            data["chat_id"], amt, "admin_debit",
            f"Admin debit by {ADMIN_ID}")
        if not ok:
            await update.message.reply_text(f"❌ Failed: {err}")
        else:
            admin_log("admin_deduct_funds", f"chat_id={data['chat_id']} amount={amt}")
            await update.message.reply_text(
                f"✅ <b>FUNDS DEDUCTED</b>\n\n"
                f"Customer ID: <code>{data['chat_id']}</code>\n"
                f"Amount: {fmt_inr(amt)}\n"
                f"New Balance: {fmt_inr(new_bal)}",
                parse_mode="HTML",
                reply_markup={"inline_keyboard": [
                    [{"text": "◀️ Admin Panel", "callback_data": "adm"}]]})
            tg_send(data["chat_id"],
                    f"⚠️ <b>Funds Deducted by Admin</b>\n\n"
                    f"➖ {fmt_inr(amt)}\n"
                    f"💼 New Balance: <b>{fmt_inr(new_bal)}</b>")
        context.user_data.pop("adm_state", None)
        context.user_data.pop("adm_data", None)
        return True

    if state == "set_reseller_price":
        try: val = float(text)
        except: await update.message.reply_text("❌ Enter number:"); return True
        set_setting("reseller_price", str(val))
        admin_log("set_reseller_price", f"price={val}")
        await update.message.reply_text(
            f"✅ Reseller price updated to {fmt_inr(val)}",
            reply_markup={"inline_keyboard": [
                [{"text": "◀️ Resellers", "callback_data": "adm_resellers"}]]})
        context.user_data.pop("adm_state", None)
        return True

    if state == "set_support":
        set_setting("support_username", text.lstrip("@"))
        admin_log("set_support", text)
        await update.message.reply_text(
            f"✅ Support username updated to @{esc(text.lstrip('@'))}",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "◀️ Settings", "callback_data": "adm_settings"}]]})
        context.user_data.pop("adm_state", None)
        return True

    if state == "set_website":
        set_setting("website_url", text.rstrip("/"))
        admin_log("set_website", text)
        await update.message.reply_text(
            f"✅ Website URL updated to {esc(text)}",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "◀️ Settings", "callback_data": "adm_settings"}]]})
        context.user_data.pop("adm_state", None)
        return True

    if state == "broadcast_text":
        users = db_fetch("SELECT chat_id FROM users")
        ok = 0; fail = 0
        await update.message.reply_text(f"📢 Broadcasting to {len(users)} users...")
        for u in users:
            r = tg_send(u["chat_id"], esc(text))
            if r.get("ok"): ok += 1
            else: fail += 1
            time.sleep(0.05)
        admin_log("broadcast", f"ok={ok} fail={fail}")
        await update.message.reply_text(
            f"✅ Broadcast complete.\n✅ Sent: {ok}\n❌ Failed: {fail}",
            reply_markup={"inline_keyboard": [
                [{"text": "◀️ Admin Panel", "callback_data": "adm"}]]})
        context.user_data.pop("adm_state", None)
        return True

    if state == "tutorial_upload":
        await update.message.reply_text(
            "📤 Please send the video file directly (as a video message), not text.")
        return True

    return False

async def handle_admin_video(update, context):
    if update.effective_user.id != ADMIN_ID:
        return
    msg = update.message
    if msg.video:
        file_id = msg.video.file_id
        caption = (msg.caption or "How to purchase APIs").strip()
        db_exec("INSERT INTO tutorial_videos(file_id,caption,uploaded_at) VALUES(?,?,?)",
                (file_id, caption, now_iso()))
        admin_log("tutorial_upload", f"file_id={file_id[:20]}...")
        context.user_data.pop("adm_state", None)
        await msg.reply_text(
            "✅ <b>Tutorial video uploaded successfully!</b>\n\n"
            "Customers will now see this when they click 🎬 Purchase Tutorial.",
            parse_mode="HTML",
            reply_markup={"inline_keyboard": [
                [{"text": "🎬 Tutorial Menu", "callback_data": "adm_tutorial"}],
                [{"text": "◀️ Admin Panel", "callback_data": "adm"}]]})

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
                "WHERE k.status='active' AND k.expires_at IS NOT NULL "
                "AND k.expires_at <= ?", (now.isoformat(timespec="seconds"),))
            for k in rows:
                db_exec("UPDATE api_keys SET status='expired' WHERE id=?", (k["id"],))
                log.info(f"expired: {k['api_key']} ({k['api_name']})")
                try:
                    tg_send(k["user_id"],
                            f"⏰ <b>YOUR API SUBSCRIPTION HAS EXPIRED</b>\n\n"
                            f"📦 API: <b>{esc(k['api_name'] or 'API')}</b>\n"
                            f"🔑 Key: <code>{k['api_key']}</code>\n\n"
                            f"Your subscription is no longer active.\n"
                            f"Please visit the API Shop to purchase another subscription.",
                            reply_markup={"inline_keyboard": [
                                [{"text": "🛒 API Shop", "callback_data": "shop"}],
                                [{"text": "◀️ Main Menu", "callback_data": "main"}]]})
                except Exception as e:
                    log.warning(f"notify failed: {e}")
        except Exception as e:
            log.exception(f"scheduler error: {e}")
        time.sleep(60)

# ============================================================
# MAIN
# ============================================================
def main():
    log.info("=" * 60)
    log.info("PROFESSIONAL API SHOP — BOT + API MANAGEMENT")
    log.info(f"DB: {DB_PATH}")
    log.info(f"Admin: {ADMIN_ID}")
    log.info(f"Base URL: {BASE_URL}")
    log.info(f"Razorpay: {RAZORPAY_KEY_ID[:12]}…")
    log.info(f"PORT: {PORT}")
    log.info("=" * 60)
    init_db()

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

    log.info("Bot starting long-polling...")
    try:
        bot_app.run_polling(drop_pending_updates=True, close_loop=False)
    except Exception as e:
        log.exception(f"Bot polling crashed: {e}")
        # Keep process alive so Flask stays up
        while True:
            time.sleep(60)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log.info("Stopped by user")
