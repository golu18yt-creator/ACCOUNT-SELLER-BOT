import asyncio
import html
import io
import logging
import os
import random
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone

import aiohttp
from aiohttp import web
import certifi
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from pymongo import MongoClient, ReturnDocument
from telethon import TelegramClient, errors
from telethon.crypto import AuthKey
from telethon.sessions import StringSession

# ═══════════════ CONFIGURATION ═══════════════
BOT_TOKEN = os.getenv(
    "BOT_TOKEN", "9188785007:AAGjL_128y3ai4BTancvfVyQHOW15sJpxBQ"
)
ADMIN_ID = int(os.getenv("ADMIN_ID", "8927308711"))
API_ID = int(os.getenv("API_ID", "33075048"))
API_HASH = os.getenv("API_HASH", "8c5db3d4dbdc4a13f86ce854c1090081")
TGSHARK_API_KEY = os.getenv(
    "TGSHARK_API_KEY",
    "tgsharkapi-8Z5ZHsvqdAendbj1RFtYoGtRTSPKoMWOfYif0v2_uw6GLzkmr8zmbw",
)
MONGO_URI = os.getenv("MONGO_URI", "")
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "bloodline_store")
HTTP_HOST = "0.0.0.0"
HTTP_PORT = int(os.environ.get("PORT", "8080"))

SUPPORT_OWNER_LINE = "For support contact owner - @kya_karoge_Jaanke_Laadle"

# Telegram Premium Custom Emoji IDs (override via env if needed)
EMOJI_CROWN = os.getenv("EMOJI_CROWN", "5429589033940255517")
EMOJI_SPARKLES = os.getenv("EMOJI_SPARKLES", "5235969593280200698")
EMOJI_WARN = os.getenv("EMOJI_WARN", "5445284980978171422")
EMOJI_DEV = os.getenv("EMOJI_DEV", "5370744775148758459")
EMOJI_WALLET = os.getenv("EMOJI_WALLET", "5312374327029601204")
EMOJI_LOCK = os.getenv("EMOJI_LOCK", "5350681865353668443")
EMOJI_BROADCAST = os.getenv("EMOJI_BROADCAST", "5334890567275013478")
EMOJI_TROPHY = os.getenv("EMOJI_TROPHY", "5235779504691079072")

if not MONGO_URI:
    raise RuntimeError(
        "MONGO_URI environment variable is missing! Set it in Render Environment tab."
    )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_dt(val):
    if not val:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc)
    if isinstance(val, str):
        try:
            dt = datetime.fromisoformat(val)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None
    return None


def mask_phone_number(phone: str) -> str:
    raw = (phone or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) >= 8:
        prefix = digits[:6]
        suffix = digits[-2:]
        return f"+{prefix}****{suffix}"
    if len(digits) >= 4:
        return f"+{digits[:2]}****{digits[-2:]}"
    return raw or "N/A"


def format_plus_phone(phone: str) -> str:
    raw = (phone or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    return f"+{digits}" if digits else (raw or "N/A")


def clean_phone_filename(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"{digits or 'account'}.session"


def build_sqlite_session_bytes(session_string: str) -> bytes | None:
    """Converts a Telethon StringSession into a standard SQLite .session file byte blob."""
    if not session_string:
        return None
    try:
        mem_client = TelegramClient(
            StringSession(session_string), int(API_ID), API_HASH
        )
        dc_id = mem_client.session.dc_id
        server_address = mem_client.session.server_address
        port = mem_client.session.port
        auth_key = mem_client.session.auth_key
        if not dc_id or not server_address or not auth_key:
            return None

        fd, tmp_path = tempfile.mkstemp(suffix=".session")
        os.close(fd)
        try:
            conn = sqlite3.connect(tmp_path)
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE sessions (
                    dc_id INTEGER PRIMARY KEY,
                    server_address TEXT,
                    port INTEGER,
                    auth_key BLOB,
                    takeout_id INTEGER
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE entities (
                    id INTEGER PRIMARY KEY,
                    hash INTEGER NOT NULL,
                    username TEXT,
                    phone INTEGER,
                    name TEXT,
                    date INTEGER
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE sent_files (
                    md5_digest BLOB,
                    file_size INTEGER,
                    type INTEGER,
                    name TEXT,
                    id INTEGER,
                    hash INTEGER,
                    PRIMARY KEY (md5_digest, file_size, type)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE update_state (
                    id INTEGER PRIMARY KEY,
                    pts INTEGER,
                    qts INTEGER,
                    date INTEGER,
                    seq INTEGER
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE version (
                    version INTEGER PRIMARY KEY
                )
                """
            )
            cur.execute("INSERT INTO version VALUES (7)")
            cur.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                (dc_id, server_address, port, auth_key.key, None),
            )
            conn.commit()
            conn.close()
            with open(tmp_path, "rb") as f:
                return f.read()
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
    except Exception as e:
        print(f"SQLite .session build failed: {e}", flush=True)
        return None


def extract_session_from_sqlite_bytes(sqlite_bytes: bytes) -> str | None:
    """Extracts a Telethon StringSession from a SQLite .session file byte blob."""
    if not sqlite_bytes:
        return None
    fd, tmp_path = tempfile.mkstemp(suffix=".session")
    os.close(fd)
    try:
        with open(tmp_path, "wb") as f:
            f.write(sqlite_bytes)
        conn = sqlite3.connect(tmp_path)
        cur = conn.cursor()
        row = cur.execute(
            "SELECT dc_id, server_address, port, auth_key FROM sessions LIMIT 1"
        ).fetchone()
        conn.close()
        if not row or not row[0] or not row[1] or not row[2] or not row[3]:
            return None
        sess = StringSession()
        sess.set_dc(int(row[0]), str(row[1]), int(row[2]))
        sess.auth_key = AuthKey(data=bytes(row[3]))
        return sess.save()
    except Exception as e:
        print(f"SQLite .session extract failed: {e}", flush=True)
        return None
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def extract_sessions_from_zip_bytes(zip_bytes: bytes) -> list[dict]:
    """Parses uploaded session ZIP file and returns list of {phone, session_string, title}."""
    results = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            fname = os.path.basename(info.filename)
            lower = fname.lower()
            raw_bytes = zf.read(info.filename)
            phone_guess = "".join(
                ch for ch in os.path.splitext(fname)[0] if ch.isdigit()
            )
            phone_str = (
                f"+{phone_guess}"
                if phone_guess
                else os.path.splitext(fname)[0]
            )

            if lower.endswith(".session"):
                s_str = extract_session_from_sqlite_bytes(raw_bytes)
                if s_str:
                    results.append({
                        "phone": phone_str,
                        "session_string": s_str,
                        "title": os.path.splitext(fname)[0],
                    })
            elif (
                lower.endswith(".txt")
                or lower.endswith(".string")
                or lower.endswith(".session_string")
            ):
                text_data = raw_bytes.decode("utf-8", errors="ignore").strip()
                for line in text_data.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if "," in line:
                        parts = [p.strip() for p in line.split(",")]
                        p_val = parts[0] or phone_str
                        s_val = parts[1] if len(parts) > 1 else ""
                        t_val = (
                            parts[3]
                            if len(parts) > 3 and parts[3]
                            else os.path.splitext(fname)[0]
                        )
                        if s_val:
                            results.append({
                                "phone": p_val,
                                "session_string": s_val,
                                "title": t_val,
                            })
                    else:
                        results.append({
                            "phone": phone_str,
                            "session_string": line,
                            "title": os.path.splitext(fname)[0],
                        })
    return results


def p_emoji(emoji_id: str, fallback: str) -> str:
    if emoji_id:
        return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>'
    return fallback


def esc(val) -> str:
    return html.escape(str(val or ""))


def with_support_footer(msg: str) -> str:
    if SUPPORT_OWNER_LINE.lower() in (msg or "").lower():
        return msg
    return f"{msg}\n\n{SUPPORT_OWNER_LINE}"


# ═══════════════ ENGLISH TEXTS & PREMIUM WELCOME ═══════════════
TEXTS = {
    "en": {
        "welcome": (
            f"{p_emoji(EMOJI_CROWN, '👑')} <b>WELCOME TO AAYU ACCOUNT STORE</b> {p_emoji(EMOJI_CROWN, '👑')}\n"
            "══════════════════════════════\n"
            f"{p_emoji(EMOJI_SPARKLES, '✨')} <b>Premium Digital Account Marketplace</b> {p_emoji(EMOJI_SPARKLES, '✨')}\n\n"
            f"👋 Welcome, <b>{ '{name}' }</b>!\n"
            f"🆔 User ID: <code>{ '{id}' }</code>\n"
            f"{p_emoji(EMOJI_WALLET, '💵')} Balance: <code>₹{ '{balance:.2f}' }</code>\n"
            "🏅 Tier: <code>VIP1</code>\n\n"
            f"{p_emoji(EMOJI_WARN, '⚠️')} <b>Policy:</b> <b>NO REFUND AFTER PURCHASE</b>\n"
            f"{p_emoji(EMOJI_DEV, '🧑‍💻')} <b>Bot Developer:</b> @Kya_Karoge_Jaanke_Laadle\n"
            "══════════════════════════════\n"
            "👇 Choose an option below to continue:"
        ),
        "buy_acc": "📦 Buy Accounts",
        "top_up": "💳 Top Up",
        "withdraw": "🏦 Withdraw",
        "profile": "👑 Profile",
        "referral": "🤝 Referrals",
        "api_key": "🔑 API Key",
        "wishlist": "⭐ Wishlist",
        "daily_bonus": "🎁 Daily Bonus",
        "history": "📜 History",
        "support": "🛠️ Support",
        "redeem_code": "🎟️ Redeem Code",
        "official_channel": "📢 Official Channel",
        "developer": "🧑‍💻 Developer",
        "admin_panel": "🛠️ Admin Panel",
    }
}

# ═══════════════ MONGODB SETUP ═══════════════
mongo_client = MongoClient(
    MONGO_URI,
    tls=True,
    tlsCAFile=certifi.where(),
    serverSelectionTimeoutMS=20000,
    connectTimeoutMS=20000,
)
mongo_db = mongo_client[MONGO_DB_NAME]

counters_col = mongo_db["counters"]
users_col = mongo_db["users"]
api_keys_col = mongo_db["api_keys"]
force_join_col = mongo_db["force_join_channels"]
servers_col = mongo_db["servers"]
products_col = mongo_db["products"]
stock_col = mongo_db["stock_accounts"]
topup_reqs_col = mongo_db["topup_requests"]
withdraw_reqs_col = mongo_db["withdraw_requests"]
transactions_col = mongo_db["transactions"]
ratings_col = mongo_db["ratings"]
settings_col = mongo_db["settings"]
redeem_codes_col = mongo_db["redeem_codes"]


def ensure_mongo_indexes():
    try:
        mongo_client.admin.command("ping")
        users_col.create_index("id", unique=True)
        api_keys_col.create_index("user_id", unique=True)
        force_join_col.create_index("id", unique=True)
        servers_col.create_index("id", unique=True)
        products_col.create_index("id", unique=True)
        stock_col.create_index("id", unique=True)
        topup_reqs_col.create_index("id", unique=True)
        withdraw_reqs_col.create_index("id", unique=True)
        settings_col.create_index("key", unique=True)
        redeem_codes_col.create_index("code", unique=True)
        print("MongoDB connected and indexes ready!", flush=True)
    except Exception as e:
        print(f"MongoDB startup check warning: {e}", flush=True)


def get_next_id(sequence_name: str) -> int:
    doc = counters_col.find_one_and_update(
        {"_id": sequence_name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return int(doc["seq"])


PRICE_GUIDE = {
    "AL": 35.0, "AM": 40.0, "AR": 35.0, "AZ": 65.0, "CA": 18.0,
    "CG": 25.0, "CO": 18.0, "DZ": 25.0, "EG": 16.0, "ET": 16.0,
    "FR": 45.0, "GA": 42.0, "GF": 42.0, "GH": 25.0, "GL": 58.0,
    "HK": 30.0, "ID": 18.0, "IN": 15.0, "JO": 42.0, "KE": 20.0,
    "KG": 58.0, "KR": 115.0, "KZ": 42.0, "LK": 25.0, "LY": 30.0,
    "MA": 24.0, "MG": 14.0, "ML": 14.0, "MM": 18.0, "MN": 35.0,
    "MX": 42.0, "MY": 38.0, "NG": 16.0, "NL": 50.0, "NP": 25.0,
    "PG": 22.0, "PH": 18.0, "PK": 18.0, "PL": 32.0, "SA": 50.0,
    "SN": 22.0, "SY": 22.0, "TH": 22.0, "TR": 42.0, "UA": 80.0,
    "UZ": 35.0, "VE": 65.0, "YE": 30.0, "ZW": 18.0,
}


# ═══════════════ HELPERS ═══════════════
def get_setting(key, default=None):
    doc = settings_col.find_one({"key": key})
    return doc["value"] if doc and "value" in doc else default


def set_setting(key, value):
    settings_col.update_one(
        {"key": key},
        {"$set": {"key": key, "value": value}},
        upsert=True,
    )


def get_user(user_id: int, tg_user=None) -> dict:
    user = users_col.find_one({"id": user_id})
    profile_updates = {"dm_active": True}
    if tg_user is not None:
        full_name = " ".join(
            part
            for part in [
                getattr(tg_user, "first_name", None),
                getattr(tg_user, "last_name", None),
            ]
            if part
        ).strip()
        if full_name:
            profile_updates["name"] = full_name
        uname = getattr(tg_user, "username", None)
        if uname:
            profile_updates["username"] = uname

    if not user:
        user = {
            "id": user_id,
            "name": profile_updates.get("name") or f"User {user_id}",
            "username": profile_updates.get("username"),
            "balance": 0.0,
            "is_admin": False,
            "is_banned": False,
            "dm_active": True,
            "referrer_id": None,
            "referral_earnings": 0.0,
            "last_bonus_date": None,
            "joined_at": utc_now(),
            "wishlist": "",
            "lang": "en",
        }
        users_col.insert_one(user)
    else:
        users_col.update_one({"id": user_id}, {"$set": profile_updates})
        user.update(profile_updates)
    return user


def is_owner_or_admin(user_id: int, user_doc: dict | None = None) -> bool:
    if user_id == ADMIN_ID:
        return True
    doc = user_doc if user_doc is not None else users_col.find_one({"id": user_id})
    return bool(doc and doc.get("is_admin"))


def get_all_owner_and_admin_ids() -> list[int]:
    ids = {ADMIN_ID}
    for doc in users_col.find({"is_admin": True}, {"id": 1}):
        if doc.get("id"):
            ids.add(int(doc["id"]))
    return list(ids)


async def sync_bot_commands(bot_instance: Bot):
    user_cmds = [
        BotCommand(command="start", description="Open Main Menu"),
        BotCommand(command="balance", description="Check Wallet Balance"),
        BotCommand(command="id", description="Check Your Telegram ID"),
        BotCommand(command="redeem", description="Redeem Voucher / Promo Code"),
        BotCommand(command="help", description="Customer Support & Commands"),
    ]
    admin_cmds = user_cmds + [
        BotCommand(command="setadmin", description="Promote user to Admin"),
        BotCommand(command="deladmin", description="Remove Admin access"),
        BotCommand(command="admins", description="List all Admins"),
        BotCommand(command="givebal", description="Add balance to user"),
        BotCommand(command="dedbal", description="Deduct balance from user"),
        BotCommand(command="addbal", description="Add balance to own wallet"),
        BotCommand(command="addcode", description="Create redeem voucher code"),
    ]
    try:
        await bot_instance.set_my_commands(
            user_cmds, scope=BotCommandScopeDefault()
        )
        for aid in get_all_owner_and_admin_ids():
            try:
                await bot_instance.set_my_commands(
                    admin_cmds, scope=BotCommandScopeChat(chat_id=int(aid))
                )
            except Exception:
                pass
    except Exception as e:
        print(f"set_my_commands warning: {e}", flush=True)


async def send_to_owner_and_admins(
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    photo_file_id: str | None = None,
):
    for uid in get_all_owner_and_admin_ids():
        try:
            if photo_file_id:
                await bot.send_photo(
                    uid,
                    photo=photo_file_id,
                    caption=text,
                    reply_markup=reply_markup,
                )
            else:
                await bot.send_message(uid, text, reply_markup=reply_markup)
        except Exception as e:
            print(f"Send to owner/admin {uid} failed: {e}", flush=True)


async def notify_low_or_empty_stock(product: dict, remaining_count: int):
    server_name = product.get("category") or "Server"
    country = product.get("country") or "Unknown"
    prod_name = product.get("name") or "Account"
    if remaining_count <= 0:
        alert_text = with_support_footer(
            "🚨 <b>OUT OF STOCK ALERT</b> 🚨\n\n"
            f"🖥️ <b>Server:</b> <code>{esc(server_name)}</code>\n"
            f"🌍 <b>Country:</b> <code>{esc(country)}</code>\n"
            f"📦 <b>Account Group:</b> <code>{esc(prod_name)}</code>\n"
            "📉 <b>Available Stock:</b> <code>0</code> accounts left!\n\n"
            "👉 Please add more accounts immediately."
        )
    elif remaining_count <= 2:
        alert_text = (
            "⚠️ <b>LOW STOCK ALERT</b> ⚠️\n\n"
            f"🖥️ <b>Server:</b> <code>{esc(server_name)}</code>\n"
            f"🌍 <b>Country:</b> <code>{esc(country)}</code>\n"
            f"📦 <b>Account Group:</b> <code>{esc(prod_name)}</code>\n"
            f"📉 <b>Available Stock:</b> <code>{remaining_count}</code> account(s) left!"
        )
    else:
        return
    await send_to_owner_and_admins(alert_text)


def _parse_chat_target_value(raw_val):
    if isinstance(raw_val, int):
        return raw_val
    cleaned = str(raw_val or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("-") and cleaned.lstrip("-").isdigit():
        return int(cleaned)
    return f"@{cleaned.lstrip('@')}"


async def send_activity_to_logs_gc(
    title: str, details: list[str], actor_id: int | None = None
):
    gc_target = _parse_chat_target_value(get_setting("logs_group_id"))
    if not gc_target:
        return
    stamp = utc_now().strftime("%d %b %Y • %H:%M UTC")
    actor_line = f"⚡ <b>By:</b> <code>{actor_id}</code>\n" if actor_id else ""
    body = "\n".join(details)
    msg = (
        f"{p_emoji(EMOJI_CROWN, '👑')} <b>AAYU ACCOUNT STORE LOG</b> {p_emoji(EMOJI_CROWN, '👑')}\n"
        f"✦ <b>{esc(title)}</b> ✦\n"
        "――――――――――――――――――\n"
        f"{actor_line}"
        f"{body}\n"
        "――――――――――――――――――\n"
        f"🕒 <code>{stamp}</code>"
    )
    try:
        await bot.send_message(gc_target, msg)
    except Exception as e:
        print(f"Activity log GC send failed for {gc_target}: {e}", flush=True)


async def broadcast_purchase_log(
    product: dict, phone: str, otp_code: str | None = None, has_2fa: bool = False
):
    bot_info = await bot.get_me()
    bot_uname = bot_info.username or "AayuAccountStoreBot"
    masked = mask_phone_number(phone)
    country = (product.get("country") or "UNKNOWN").strip()
    server_label = product.get("category") or "Server"
    prod_id = product.get("id")

    if otp_code:
        pw_status = "Set" if has_2fa else "None"
        log_text = (
            "✅ <b>New Number Purchase Successful</b>\n\n"
            f"➖ <b>Country:</b> {esc(country)}\n"
            "➖ <b>Application:</b> Telegram\n\n"
            f"➕ <b>Number:</b> <code>{esc(masked)}</code>\n"
            f"➕ <b>OTP:</b> <code>{esc(otp_code)}</code>\n"
            f"➕ <b>Server:</b> {esc(server_label)}\n"
            f"➕ <b>Password:</b> {pw_status}\n\n"
            f"• @{esc(bot_uname)}"
        )
    else:
        log_text = (
            "✅ <b>New Number Purchase Successful</b>\n\n"
            f"➖ <b>Country:</b> {esc(country)}\n"
            "➖ <b>Application:</b> Telegram\n\n"
            f"➕ <b>Number:</b> <code>{esc(masked)}</code>\n"
            f"➕ <b>Server:</b> {esc(server_label)}\n\n"
            f"• @{esc(bot_uname)}"
        )

    buy_now_kb = None
    if prod_id and bot_info.username:
        buy_now_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=f"🛒 Buy {country.upper()} Now",
                        url=f"https://t.me/{bot_info.username}?start=BUY_{prod_id}",
                    )
                ]
            ]
        )

    targets = []
    for key in ("logs_channel_id", "logs_group_id"):
        parsed = _parse_chat_target_value(get_setting(key))
        if parsed and parsed not in targets:
            targets.append(parsed)

    for dest in targets:
        try:
            await bot.send_message(dest, log_text, reply_markup=buy_now_kb)
        except Exception as e:
            print(f"Purchase log send failed for {dest}: {e}", flush=True)


def log_transaction(
    user_id: int, t_type: str, amount: float, status: str = "Completed"
):
    transactions_col.insert_one({
        "id": get_next_id("transactions"),
        "user_id": user_id,
        "type": t_type,
        "amount": float(amount),
        "status": status,
        "date": utc_now(),
    })


async def redeem_code_for_user(user_id: int, code_raw: str) -> tuple[bool, str]:
    cleaned_code = (code_raw or "").strip().upper()
    if not cleaned_code:
        return False, with_support_footer("❌ Please enter a valid redeem code.")

    doc = redeem_codes_col.find_one({"code": cleaned_code})
    if not doc:
        return False, with_support_footer("❌ Invalid or expired redeem code.")

    max_uses = int(doc.get("max_uses", 1))
    used_by = list(doc.get("used_by") or [])
    if user_id in used_by:
        return False, with_support_footer("❌ You have already redeemed this code.")
    if len(used_by) >= max_uses:
        return False, with_support_footer(
            "❌ This redeem code has reached its usage limit."
        )

    amount = float(doc.get("amount", 0.0))
    redeem_codes_col.update_one(
        {"code": cleaned_code}, {"$push": {"used_by": user_id}}
    )
    updated = users_col.find_one_and_update(
        {"id": user_id},
        {"$inc": {"balance": amount}},
        return_document=ReturnDocument.AFTER,
    )
    new_bal = float((updated or {}).get("balance", 0.0))
    log_transaction(user_id, f"Redeem ({cleaned_code})", amount)
    await send_activity_to_logs_gc(
        "Redeem Code Claimed",
        [
            f"👤 <b>User ID:</b> <code>{user_id}</code>",
            f"🎟️ <b>Code:</b> <code>{esc(cleaned_code)}</code>",
            f"💵 <b>Credited:</b> <code>₹{amount:.2f}</code>",
            f"💳 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>",
        ],
        actor_id=user_id,
    )
    return True, (
        f"🎉 <b>Redeem Code Applied!</b>\n\n"
        f"• Code: <code>{esc(cleaned_code)}</code>\n"
        f"• Amount Credited: <b>₹{amount:.2f}</b>\n"
        f"• Updated Balance: <code>₹{new_bal:.2f}</code>"
    )


# ═══════════════ BOT & ROUTERS SETUP ═══════════════
bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
force_join_router = Router()
dp.include_router(force_join_router)
dp.include_router(router)


class AdminStates(StatesGroup):
    add_server_name = State()
    add_server_ask_warning = State()
    add_server_warning_text = State()
    edit_server_warning_text = State()
    add_stock_new_country = State()
    add_stock_new_country_price = State()
    add_stock_title = State()
    add_stock_phone = State()
    add_stock_otp = State()
    add_stock_2fa = State()
    add_stock_zip_file = State()
    set_upi_id = State()
    set_qr_code = State()
    set_welcome_media = State()
    set_official_channel = State()
    set_logs_channel = State()
    set_logs_group = State()
    add_admin_id = State()
    edit_desc = State()
    add_balance = State()
    deduct_balance = State()
    target_user = State()
    bulk_upload = State()
    reply_ticket = State()
    broadcast_message = State()
    viewing_top_buyers = State()
    create_code_amount = State()
    create_code_name = State()
    create_code_max_uses = State()


class ForceJoinStates(StatesGroup):
    waiting_chat_id = State()
    waiting_invite_link = State()


class UserTopUpStates(StatesGroup):
    amount_inr = State()
    payment_proof = State()


class UserWithdrawStates(StatesGroup):
    amount = State()
    upi_id = State()


class UserSupportStates(StatesGroup):
    waiting_message = State()


class UserRedeemStates(StatesGroup):
    waiting_code = State()


# ═══════════════ STRICT FORCE JOIN MODULE (JOIN 1, JOIN 2, JOIN 3 + VERIFY MEMBERSHIP) ═══════════════
ALLOWED_MEMBER_STATUSES = {"member", "administrator", "creator"}


def parse_force_join_chat_id_input(raw_text: str):
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None, None, "❌ Channel ID or Username cannot be empty."

    lowered = cleaned.lower()
    if (
        "t.me/" in lowered
        or "telegram.me/" in lowered
        or "http://" in lowered
        or "https://" in lowered
        or cleaned.startswith("+")
    ):
        return (
            None,
            None,
            "❌ Do not send an invite link here. First send the <b>Channel ID (<code>-100...</code>)</b> or <b>Username (<code>@channel</code>)</b>.",
        )

    if cleaned.startswith("-"):
        if cleaned.lstrip("-").isdigit():
            chat_id_int = int(cleaned)
            return chat_id_int, str(chat_id_int), None
        return (
            None,
            None,
            "❌ Please send a valid numeric Channel ID (e.g., <code>-1001234567890</code>).",
        )

    username_clean = cleaned.lstrip("@").strip()
    if not username_clean or " " in username_clean:
        return (
            None,
            None,
            "❌ Please send a valid Channel ID (<code>-100...</code>) or <code>@username</code>.",
        )

    return f"@{username_clean}", f"@{username_clean}", None


def parse_force_join_invite_link_input(raw_link: str):
    cleaned = (raw_link or "").strip()
    if cleaned.startswith("https://") or cleaned.startswith("http://"):
        return cleaned, None
    if cleaned.startswith("t.me/") or cleaned.startswith("telegram.me/"):
        return f"https://{cleaned}", None
    if cleaned.startswith("@") and len(cleaned) > 1:
        return f"https://t.me/{cleaned.lstrip('@')}", None
    return (
        None,
        "❌ Please send a valid Invite Link (e.g., <code>https://t.me/+...</code> or <code>https://t.me/channel_name</code>).",
    )


async def _resolve_fj_target(ch: dict):
    if isinstance(ch.get("chat_id"), int):
        return ch["chat_id"]
    raw_target = (ch.get("chat_target") or ch.get("username") or "").strip()
    if not raw_target:
        return None
    if raw_target.startswith("-") and raw_target.lstrip("-").isdigit():
        resolved = int(raw_target)
        if ch.get("_id"):
            force_join_col.update_one(
                {"_id": ch["_id"]}, {"$set": {"chat_id": resolved}}
            )
        return resolved
    uname = f"@{raw_target.lstrip('@')}"
    try:
        chat = await bot.get_chat(uname)
        resolved = int(chat.id)
        if ch.get("_id"):
            force_join_col.update_one(
                {"_id": ch["_id"]}, {"$set": {"chat_id": resolved}}
            )
        return resolved
    except Exception as e:
        print(f"ForceJoin resolve failed for {uname}: {e}", flush=True)
        return uname


async def get_unjoined_channels_for_user(
    user_id: int, user_doc: dict | None = None
) -> list[dict]:
    if is_owner_or_admin(user_id, user_doc):
        return []

    channels = list(force_join_col.find({}).sort("id", 1))
    if not channels:
        return []

    unjoined = []
    for ch in channels:
        target = await _resolve_fj_target(ch)
        if not target:
            unjoined.append(ch)
            continue
        try:
            member = await bot.get_chat_member(chat_id=target, user_id=user_id)
            status_val = getattr(member, "status", None)
            if status_val not in ALLOWED_MEMBER_STATUSES:
                unjoined.append(ch)
        except Exception as e:
            print(
                f"ForceJoin check error user={user_id} target={target}: {type(e).__name__}: {e}",
                flush=True,
            )
            unjoined.append(ch)
    return unjoined


async def has_joined_all_force_join_channels(
    user_id: int, user_doc: dict | None = None
) -> bool:
    if is_owner_or_admin(user_id, user_doc):
        return True
    missing = await get_unjoined_channels_for_user(user_id, user_doc)
    return len(missing) == 0


def make_force_join_keyboard(
    channels: list[dict] | None = None,
) -> InlineKeyboardMarkup:
    ch_list = (
        channels
        if channels is not None
        else list(force_join_col.find({}).sort("id", 1))
    )
    rows = []
    for idx, ch in enumerate(ch_list, 1):
        url = (ch.get("link") or "https://t.me/").strip()
        rows.append([
            InlineKeyboardButton(text=f"📢 Join {idx}", url=url)
        ])
    rows.append([
        InlineKeyboardButton(
            text="✅ Verify Membership", callback_data="fj_check_all"
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_force_join_prompt(
    message: Message,
    user_id: int,
    user_doc: dict | None = None,
    popup_reason: str | None = None,
):
    if is_owner_or_admin(user_id, user_doc):
        return
    missing = await get_unjoined_channels_for_user(user_id, user_doc)
    if not missing:
        return
    reason_line = (
        f"⚠️ <b>Alert:</b> {esc(popup_reason)}\n\n" if popup_reason else ""
    )
    text = (
        f"{p_emoji(EMOJI_LOCK, '🔒')} <b>Membership Verification Required</b>\n\n"
        f"{reason_line}"
        f"You must join <b>{len(missing)}</b> required channel(s) to use this bot.\n"
        "Tap the buttons in sequence and then click <b>Verify Membership</b>:"
    )
    await message.answer(text, reply_markup=make_force_join_keyboard(missing))


async def enforce_live_force_join_callback(call: CallbackQuery) -> bool:
    if call.data == "fj_check_all":
        return True
    if not call.from_user:
        return True
    user = get_user(call.from_user.id, call.from_user)
    if is_owner_or_admin(call.from_user.id, user):
        return True
    if user.get("is_banned"):
        await call.answer(
            with_support_footer("🚫 Your account is banned."),
            show_alert=True,
        )
        return False

    missing = await get_unjoined_channels_for_user(call.from_user.id, user)
    if missing:
        await call.answer(
            "🔒 You left or haven't joined required channel(s). Join again and tap Verify Membership.",
            show_alert=True,
        )
        try:
            await show_force_join_prompt(
                call.message,
                call.from_user.id,
                user,
                popup_reason="You left a required channel. Join it again to continue.",
            )
        except Exception:
            pass
        return False
    return True


async def enforce_live_force_join_message(message: Message) -> bool:
    if not message.from_user:
        return True
    user = get_user(message.from_user.id, message.from_user)
    if is_owner_or_admin(message.from_user.id, user):
        return True
    if user.get("is_banned"):
        await message.answer(with_support_footer("🚫 Your account is banned."))
        return False

    missing = await get_unjoined_channels_for_user(message.from_user.id, user)
    if missing:
        await show_force_join_prompt(
            message,
            message.from_user.id,
            user,
            popup_reason="You left a required channel. Join it again to continue.",
        )
        return False
    return True


@force_join_router.callback_query(F.data == "fj_check_all")
async def fj_check_all_callback(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if is_owner_or_admin(call.from_user.id, user):
        try:
            await call.message.delete()
        except Exception:
            pass
        return await deliver_welcome_menu(call.message, call.from_user, user)

    if user.get("is_banned"):
        return await call.answer(
            with_support_footer("🚫 Your account is banned."), show_alert=True
        )

    missing = await get_unjoined_channels_for_user(call.from_user.id, user)
    if missing:
        await call.answer(
            f"❌ Membership not verified yet. {len(missing)} channel(s) remaining.",
            show_alert=True,
        )
        try:
            await call.message.edit_reply_markup(
                reply_markup=make_force_join_keyboard(missing)
            )
        except Exception:
            pass
        return

    await call.answer("✅ Membership verified! Starting bot...", show_alert=False)
    try:
        await call.message.delete()
    except Exception:
        pass
    await deliver_welcome_menu(call.message, call.from_user, user)


@force_join_router.callback_query(F.data == "admin_force_join")
async def fj_admin_menu(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()

    channels = list(force_join_col.find({}).sort("id", 1))
    lines = [
        f"📢 <b>Force Join Setup (Active: {len(channels)})</b>",
        "",
        "• Users see sequential buttons: <b>Join 1</b>, <b>Join 2</b>, <b>Join 3</b>...",
        "• Channel/Group IDs are never shown to users.",
        "• Strict check prompts again if any channel is left.",
        "",
    ]
    kb = []
    if not channels:
        lines.append("No force-join channels configured yet.")
    else:
        for idx, ch in enumerate(channels, 1):
            lines.append(
                f"<b>Join {idx}:</b> {esc(ch.get('link', ''))}"
            )
            kb.append([
                InlineKeyboardButton(
                    text=f"🗑️ Remove Join {idx}",
                    callback_data=f"fj_del_{ch['id']}",
                )
            ])

    kb.append([
        InlineKeyboardButton(
            text="➕ Add Channel",
            callback_data="fj_add_start",
        )
    ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")])

    await call.message.edit_text(
        "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
    )


@force_join_router.callback_query(F.data == "fj_add_start")
async def fj_add_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    await state.set_state(ForceJoinStates.waiting_chat_id)
    await call.message.answer(
        "1️⃣ <b>Send Channel ID or Username</b>\n\n"
        "Send <code>-1001234567890</code> or <code>@channel_username</code>.\n"
        "⚠️ Do not send an invite link here."
    )
    await call.answer()


@force_join_router.message(ForceJoinStates.waiting_chat_id)
async def fj_step1_chat_id(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    chat_target, label, err = parse_force_join_chat_id_input(message.text or "")
    if err:
        return await message.answer(
            f"{err}\n\nSend <b>Channel ID (<code>-100...</code>)</b> or <code>@username</code>:"
        )

    resolved_id = chat_target if isinstance(chat_target, int) else None
    if resolved_id is None and isinstance(chat_target, str):
        try:
            chat_info = await bot.get_chat(chat_target)
            resolved_id = int(chat_info.id)
            if getattr(chat_info, "title", None):
                label = chat_info.title
        except Exception as e:
            print(
                f"ForceJoin lookup warning for {chat_target}: {e}", flush=True
            )

    await state.update_data(
        fj_chat_target=chat_target,
        fj_resolved_id=resolved_id,
        fj_label=label,
    )
    await state.set_state(ForceJoinStates.waiting_invite_link)
    await message.answer(
        "✅ Channel target saved.\n\n"
        "2️⃣ <b>Now Send Channel Invite Link</b>\n"
        "Example: <code>https://t.me/+fp8isE1GrSE3OGZl</code> or <code>https://t.me/YourChannel</code>"
    )


async def _notify_users_of_new_force_join_channel(new_channel: dict):
    target = await _resolve_fj_target(new_channel)
    if not target:
        return
    admin_ids = set(get_all_owner_and_admin_ids())
    cursor = users_col.find(
        {
            "id": {"$nin": list(admin_ids)},
            "is_banned": {"$ne": True},
            "dm_active": {"$ne": False},
        },
        {"id": 1},
    )
    total_count = force_join_col.count_documents({})
    for doc in cursor:
        uid = doc.get("id")
        if not uid:
            continue
        try:
            member = await bot.get_chat_member(chat_id=target, user_id=int(uid))
            if getattr(member, "status", None) in ALLOWED_MEMBER_STATUSES:
                continue
        except Exception:
            pass
        try:
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text=f"📢 Join {total_count}",
                            url=new_channel.get("link") or "https://t.me/",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="✅ Verify Membership",
                            callback_data="fj_check_all",
                        )
                    ],
                ]
            )
            await bot.send_message(
                int(uid),
                f"{p_emoji(EMOJI_LOCK, '🔒')} <b>New Required Channel Added</b>\n\n"
                "Join the channel below and tap <b>Verify Membership</b> to continue.",
                reply_markup=kb,
            )
            await asyncio.sleep(0.05)
        except Exception as e:
            if "blocked" in str(e).lower() or "deactivated" in str(e).lower():
                users_col.update_one(
                    {"id": int(uid)}, {"$set": {"dm_active": False}}
                )


@force_join_router.message(ForceJoinStates.waiting_invite_link)
async def fj_step2_invite_link(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    invite_url, err = parse_force_join_invite_link_input(message.text or "")
    if err:
        return await message.answer(
            f"{err}\n\nPlease send a valid <b>Invite Link</b>:"
        )

    data = await state.get_data()
    chat_target = data.get("fj_chat_target")
    resolved_id = data.get("fj_resolved_id")
    label = data.get("fj_label") or str(chat_target)

    doc = {
        "id": get_next_id("force_join_channels"),
        "chat_target": chat_target,
        "username": label.lstrip("@")
        if isinstance(chat_target, str)
        else str(chat_target),
        "label": label,
        "link": invite_url,
        "created_at": utc_now(),
    }
    if isinstance(resolved_id, int):
        doc["chat_id"] = resolved_id

    force_join_col.insert_one(doc)
    await state.clear()
    asyncio.create_task(_notify_users_of_new_force_join_channel(doc))

    total_ch = force_join_col.count_documents({})
    await send_activity_to_logs_gc(
        "Force Join Channel Added",
        [
            f"📢 <b>Sequence Slot:</b> <code>Join {total_ch}</code>",
            f"🔗 <b>Link:</b> {esc(invite_url)}",
            f"📊 <b>Total Active:</b> <code>{total_ch}</code>",
        ],
        actor_id=message.from_user.id,
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Add Another Channel", callback_data="fj_add_start"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📢 Force Join List", callback_data="admin_force_join"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔙 Admin Panel", callback_data="admin_panel"
                )
            ],
        ]
    )
    await message.answer(
        "✅ <b>Force Join Channel Saved!</b>\n\n"
        f"• Sequence Button: <b>Join {total_ch}</b>\n"
        f"• Invite Link: {esc(invite_url)}\n"
        f"• Total Active Channels: <b>{total_ch}</b>",
        reply_markup=kb,
    )


@force_join_router.callback_query(F.data.startswith("fj_del_"))
async def fj_delete_channel(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    fj_id = int(call.data.split("_")[2])
    force_join_col.delete_one({"id": fj_id})
    await send_activity_to_logs_gc(
        "Force Join Channel Removed",
        [f"🗑️ <b>Removed Channel ID:</b> <code>{fj_id}</code>"],
        actor_id=call.from_user.id,
    )
    await call.answer("🗑️ Channel removed!", show_alert=True)
    await fj_admin_menu(call, state)


# ═══════════════ TELETHON & OTP HELPERS ═══════════════
async def start_telethon_login(phone, api_id, api_hash):
    client = TelegramClient(StringSession(), int(api_id), api_hash)
    await client.connect()
    try:
        sent_code = await client.send_code_request(phone)
        return client, sent_code.phone_code_hash
    except Exception as e:
        await client.disconnect()
        raise e


async def verify_telethon_otp(client, phone, otp, phone_code_hash):
    await client.sign_in(phone, code=otp, phone_code_hash=phone_code_hash)
    return client.session.save()


async def verify_telethon_2fa(client, password):
    await client.sign_in(password=password)
    return client.session.save()


async def fetch_otp_from_tgshark(phone):
    url = "https://tgsharkapi.store/api/v1/get_otp"
    params = {"api_key": TGSHARK_API_KEY, "phone": phone}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=15) as response:
                if response.status == 200:
                    data = await response.json()
                    return (
                        data.get("otp")
                        or data.get("code")
                        or data.get("message")
                    )
                return None
    except Exception as e:
        print(f"TG-Shark API Error: {e}", flush=True)
        return None


# ═══════════════ SERVER & STOCK HELPERS ═══════════════
def get_all_servers() -> list[dict]:
    return list(servers_col.find({}).sort("id", 1))


def _get_prod_price(p: dict) -> float:
    if "price_inr" in p and p["price_inr"] is not None:
        return float(p["price_inr"])
    return float(p.get("price_usd", 0.0))


def _get_prod_server_name(p: dict) -> str:
    return (p.get("category") or p.get("server_name") or "").strip()


def _format_session_file_caption(product: dict, stock: dict) -> str:
    formatted_phone = format_plus_phone(stock.get("phone", ""))
    country = (product.get("country") or stock.get("country") or "UNKNOWN").upper()
    server_name = _get_prod_server_name(product)
    return (
        "📱 <b>Telethon Session File</b>\n"
        f"🖥️ <b>Server:</b> <code>{esc(server_name)}</code>\n"
        f"📞 <b>Number:</b> <code>{esc(formatted_phone)}</code>\n"
        f"🌍 <b>Country:</b> <i>{esc(country)}</i>\n"
        "⚡ <i>Universal SQLite format compatible with Telethon, Pyrogram &amp; Telegram session loaders.</i>"
    )


def _format_sold_account_message(
    product: dict,
    stock: dict,
    remaining_stock: int,
    latest_otp: str | None,
) -> str:
    acc_title = stock.get("title") or product["name"]
    two_fa = stock.get("password_2fa")
    server_name = _get_prod_server_name(product)
    otp_display = (
        f"<code>{esc(latest_otp)}</code>"
        if latest_otp
        else f"<code>Not received yet</code>\n{SUPPORT_OWNER_LINE}"
    )
    lines = [
        "✅ <b>Order Completed</b>",
        "",
        f"🖥️ Server: <b>{esc(server_name)}</b>",
        f"🏷️ Title: <b>{esc(acc_title)}</b>",
        f"🌍 Country: <code>{esc(product['country'])}</code>",
        f"📱 Phone Number: <code>{esc(format_plus_phone(stock['phone']))}</code>",
    ]
    if two_fa:
        lines.append(f"🔐 2FA Password: <code>{esc(two_fa)}</code>")
    lines.extend([
        f"🔑 Latest OTP: {otp_display}",
        f"📦 <b>Available Accounts in Stock:</b> <code>{remaining_stock}</code>",
        "",
        "⚠️ <b>No Refund After Purchase</b>",
    ])
    return "\n".join(lines)


# ═══════════════ PREMIUM MENU KEYBOARDS (ENGLISH) ═══════════════
def user_main_menu_kb(user_id, is_admin=False, lang="en"):
    t = TEXTS["en"]
    official_url = (
        get_setting("official_channel_url") or "https://t.me/+PhI4EUQ5s3pmZTFl"
    )
    if user_id == ADMIN_ID:
        official_btn = InlineKeyboardButton(
            text=t["official_channel"], callback_data="owner_set_official_channel"
        )
    else:
        official_btn = InlineKeyboardButton(
            text=t["official_channel"], url=official_url
        )

    kb = [
        [
            InlineKeyboardButton(text=t["buy_acc"], callback_data="buy_acc"),
            InlineKeyboardButton(text=t["top_up"], callback_data="top_up"),
        ],
        [
            InlineKeyboardButton(text=t["withdraw"], callback_data="user_withdraw"),
            InlineKeyboardButton(text=t["profile"], callback_data="user_profile"),
        ],
        [
            InlineKeyboardButton(text=t["referral"], callback_data="user_referral"),
            InlineKeyboardButton(text=t["api_key"], callback_data="api_key"),
        ],
        [
            InlineKeyboardButton(text=t["wishlist"], callback_data="user_wishlist"),
            InlineKeyboardButton(text=t["daily_bonus"], callback_data="daily_bonus"),
        ],
        [
            InlineKeyboardButton(text=t["history"], callback_data="user_history"),
            InlineKeyboardButton(text=t["support"], callback_data="user_support"),
        ],
        [
            InlineKeyboardButton(text=t["redeem_code"], callback_data="user_redeem_code"),
            official_btn,
        ],
        [
            InlineKeyboardButton(text=t["developer"], callback_data="developer_btn"),
        ],
    ]
    if is_owner_or_admin(user_id, {"is_admin": is_admin}):
        kb.append([
            InlineKeyboardButton(text=t["admin_panel"], callback_data="admin_panel")
        ])
    return InlineKeyboardMarkup(inline_keyboard=kb)


def admin_panel_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Stats", callback_data="admin_stats"),
                InlineKeyboardButton(text="📣 Broadcast", callback_data="admin_broadcast"),
            ],
            [
                InlineKeyboardButton(text="🏅 Top Buyers", callback_data="admin_top_buyers"),
                InlineKeyboardButton(text="🏆 Contest", callback_data="admin_contest"),
            ],
            [
                InlineKeyboardButton(
                    text="➕ Add Server", callback_data="admin_add_server"
                ),
                InlineKeyboardButton(
                    text="🖥️ Manage Servers", callback_data="admin_manage_servers"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📥 Add Stock", callback_data="admin_add_stock"
                ),
                InlineKeyboardButton(
                    text="📁 Bulk Stock", callback_data="admin_bulk_stock"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📦 Manage Stock", callback_data="admin_manage_stock"
                ),
                InlineKeyboardButton(
                    text="👤 Manage Users", callback_data="admin_manage_users"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="💰 Top-up Requests", callback_data="admin_topup_reqs"
                ),
                InlineKeyboardButton(
                    text="💸 Withdraw Requests", callback_data="admin_withdraw_reqs"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📱 Sold Accounts", callback_data="admin_sold_accs"
                ),
                InlineKeyboardButton(
                    text="📢 Force Join", callback_data="admin_force_join"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📜 Logs Channel / GC", callback_data="admin_logs_setup"
                ),
                InlineKeyboardButton(
                    text="💳 Set UPI ID", callback_data="admin_set_upi"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🖼️ Set QR Code", callback_data="admin_set_qr"
                ),
                InlineKeyboardButton(
                    text="🎬 Welcome Media", callback_data="admin_welcome_media"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🎟️ Create Redeem Code", callback_data="admin_create_code"
                ),
                InlineKeyboardButton(
                    text="➕ Add Admin", callback_data="admin_add_admin"
                ),
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="menu")],
        ]
    )


async def deliver_welcome_menu(message: Message, tg_user, user_doc: dict):
    t = TEXTS["en"]
    safe_name = esc(tg_user.first_name or "User")
    text = t["welcome"].format(
        name=safe_name,
        id=user_doc["id"],
        balance=float(user_doc.get("balance", 0.0)),
    )
    kb = user_main_menu_kb(
        user_doc["id"],
        user_doc.get("is_admin", False),
        "en",
    )
    media_type = get_setting("welcome_media_type")
    media_file_id = get_setting("welcome_media_file_id")

    if media_type == "video" and media_file_id:
        try:
            await message.answer_video(
                video=media_file_id,
                caption=text,
                reply_markup=kb,
            )
            return
        except Exception as e:
            print(f"Welcome video send failed: {e}", flush=True)
    elif media_type == "photo" and media_file_id:
        try:
            await message.answer_photo(
                photo=media_file_id,
                caption=text,
                reply_markup=kb,
            )
            return
        except Exception as e:
            print(f"Welcome photo send failed: {e}", flush=True)

    await message.answer(text, reply_markup=kb)


# ═══════════════ START, DEEP-LINKS, SLASH COMMANDS & BACKSLASH MENU (\) ═══════════════
async def _open_product_card_for_user(
    bot_instance: Bot,
    chat_id: int,
    user_id: int,
    prod_id: int,
    edit_message: Message | None = None,
):
    product = products_col.find_one({"id": prod_id})
    if not product:
        err_text = with_support_footer(
            "❌ Account option not found or out of stock."
        )
        if edit_message:
            await edit_message.answer(err_text)
        else:
            await bot_instance.send_message(chat_id, err_text)
        return

    avail_cnt = stock_col.count_documents(
        {"product_id": prod_id, "status": "Available"}
    )
    price = _get_prod_price(product)
    country = product.get("country") or "Unknown"
    server_name = _get_prod_server_name(product) or "Server"

    if avail_cnt <= 0:
        out_msg = with_support_footer(
            "❌ <b>Out of Stock</b>\n\n"
            f"🖥️ Server: <b>{esc(server_name)}</b>\n"
            f"🌍 Country: <code>{esc(country)}</code>\n"
            f"💵 Price: <code>₹{price:.2f}</code>\n"
            "📦 Stock: <code>0</code>"
        )
        if edit_message:
            await edit_message.answer(out_msg)
        else:
            await bot_instance.send_message(chat_id, out_msg)
        return

    lines = [
        f"🖥️ Server: <b>{esc(server_name)}</b>",
        f"🌍 Country: <code>{esc(country)}</code>",
        f"💵 Price: <code>₹{price:.2f}</code>",
        f"📦 Stock: <code>{avail_cnt}</code>",
        "",
        "⚠️ <b>No Refund After Purchase</b>",
    ]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🛒 Buy Now", callback_data=f"confirm_buy_{prod_id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="⭐ Add to Wishlist",
                    callback_data=f"wishlist_add_{prod_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Cancel", callback_data="buy_acc"
                ),
            ],
        ]
    )
    text = "\n".join(lines)
    if edit_message:
        await edit_message.edit_text(text, reply_markup=kb)
    else:
        await bot_instance.send_message(chat_id, text, reply_markup=kb)


@router.message(CommandStart(deep_link=True))
async def start_with_deep_link(message: Message, command: CommandObject):
    user = get_user(message.from_user.id, message.from_user)
    if user.get("is_banned") and not is_owner_or_admin(user["id"], user):
        return await message.answer(
            with_support_footer("🚫 Your account is banned.")
        )

    args = (command.args or "").strip()
    if args.startswith("REF_"):
        try:
            referrer_id = int(args.split("_", 1)[1])
            if (
                user.get("referrer_id") is None
                and referrer_id != message.from_user.id
            ):
                users_col.update_one(
                    {"id": user["id"]}, {"$set": {"referrer_id": referrer_id}}
                )
                await message.answer("🎉 Referral link applied!")
        except ValueError:
            pass

    if not await has_joined_all_force_join_channels(message.from_user.id, user):
        return await show_force_join_prompt(message, message.from_user.id, user)

    if args.startswith("BUY_"):
        try:
            prod_id = int(args.split("_", 1)[1])
            await _open_product_card_for_user(
                bot, message.chat.id, message.from_user.id, prod_id
            )
            return
        except ValueError:
            pass

    await deliver_welcome_menu(message, message.from_user, user)


@router.message(CommandStart())
async def start_cmd(message: Message):
    await send_welcome(message)


@router.message(Command("balance"))
async def cmd_balance(message: Message):
    if not await enforce_live_force_join_message(message):
        return
    user = get_user(message.from_user.id, message.from_user)
    bal = float(user.get("balance", 0.0))
    await message.answer(
        f"💰 <b>Wallet Balance</b>\n\n"
        f"🆔 User ID: <code>{user['id']}</code>\n"
        f"💵 Balance: <code>₹{bal:.2f}</code>"
    )


@router.message(Command("id"))
async def cmd_telegram_id(message: Message):
    u = message.from_user
    uname = f"@{esc(u.username)}" if u and u.username else "N/A"
    await message.answer(
        f"🆔 <b>Your Telegram Details</b>\n\n"
        f"• Name: <b>{esc(u.first_name if u else 'User')}</b>\n"
        f"• Username: <code>{uname}</code>\n"
        f"• Telegram ID: <code>{u.id}</code>"
    )


@router.callback_query(F.data == "user_redeem_code")
async def user_redeem_prompt(call: CallbackQuery, state: FSMContext):
    if not await enforce_live_force_join_callback(call):
        return
    await state.set_state(UserRedeemStates.waiting_code)
    await call.message.answer(
        "🎟️ <b>Redeem Code</b>\n\n"
        "Send your redeem code now to claim balance (or send <code>/cancel</code> to stop):"
    )
    await call.answer()


@router.message(UserRedeemStates.waiting_code, Command("cancel"))
async def user_redeem_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Redeem cancelled.")


@router.message(UserRedeemStates.waiting_code)
async def user_redeem_submit(message: Message, state: FSMContext):
    if not await enforce_live_force_join_message(message):
        return
    get_user(message.from_user.id, message.from_user)
    ok, reply_text = await redeem_code_for_user(
        message.from_user.id, message.text or ""
    )
    if ok:
        await state.clear()
    await message.answer(reply_text)


@router.message(Command("redeem"))
async def cmd_redeem_code(message: Message, command: CommandObject):
    if not await enforce_live_force_join_message(message):
        return
    code_raw = (command.args or "").strip().upper()
    if not code_raw:
        return await message.answer(
            "🎟️ <b>Redeem Voucher / Promo Code</b>\n\n"
            "Usage: <code>/redeem YOUR_CODE</code>"
        )

    get_user(message.from_user.id, message.from_user)
    _, reply_text = await redeem_code_for_user(message.from_user.id, code_raw)
    await message.answer(reply_text)


@router.callback_query(F.data == "admin_create_code")
async def admin_create_code_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    await state.set_state(AdminStates.create_code_amount)
    await call.message.answer(
        "🎟️ <b>Create Redeem Code</b>\n\n"
        "Step 1/3: Enter <b>Amount in INR (₹)</b> for this code (e.g., <code>25</code>, <code>50</code>, <code>100</code>):"
    )
    await call.answer()


@router.message(AdminStates.create_code_amount)
async def admin_create_code_amount_step(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return
    try:
        amt = float((message.text or "").strip())
        if amt <= 0:
            return await message.answer(
                "❌ Amount must be greater than 0. Enter amount in ₹:"
            )
    except ValueError:
        return await message.answer(
            "❌ Invalid number. Enter amount in ₹ (e.g., <code>50</code>):"
        )

    await state.update_data(code_amount=amt)
    await state.set_state(AdminStates.create_code_name)
    await message.answer(
        f"✅ Amount set: <b>₹{amt:.2f}</b>\n\n"
        "Step 2/3: Send a <b>Code Name</b> (e.g., <code>AAYU50</code>) or send <code>AUTO</code> to generate one:"
    )


@router.message(AdminStates.create_code_name)
async def admin_create_code_name_step(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return
    raw = (message.text or "").strip().upper()
    if not raw or " " in raw:
        return await message.answer(
            "❌ Code cannot be empty or contain spaces. Send code name or <code>AUTO</code>:"
        )
    code_str = (
        f"AAYU{random.randint(10000, 99999)}" if raw == "AUTO" else raw
    )
    await state.update_data(code_name=code_str)
    await state.set_state(AdminStates.create_code_max_uses)
    await message.answer(
        f"✅ Code: <code>{esc(code_str)}</code>\n\n"
        "Step 3/3: How many users can redeem this code? Send <b>Max Uses</b> (e.g., <code>1</code> or <code>10</code>):"
    )


@router.message(AdminStates.create_code_max_uses)
async def admin_create_code_finish(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return
    try:
        max_uses = int((message.text or "").strip())
        if max_uses <= 0:
            return await message.answer(
                "❌ Max uses must be at least 1. Enter a number:"
            )
    except ValueError:
        return await message.answer(
            "❌ Invalid number. Enter max uses (e.g., <code>1</code>):"
        )

    data = await state.get_data()
    amt = float(data["code_amount"])
    code_str = str(data["code_name"]).upper()
    redeem_codes_col.update_one(
        {"code": code_str},
        {
            "$set": {
                "code": code_str,
                "amount": amt,
                "max_uses": max_uses,
                "created_at": utc_now(),
            },
            "$setOnInsert": {"used_by": []},
        },
        upsert=True,
    )
    await state.clear()
    await send_activity_to_logs_gc(
        "Redeem Code Created",
        [
            f"🎟️ <b>Code:</b> <code>{esc(code_str)}</code>",
            f"💵 <b>Amount:</b> <code>₹{amt:.2f}</code>",
            f"👥 <b>Max Uses:</b> <code>{max_uses}</code>",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer(
        f"✅ <b>Redeem Code Created!</b>\n\n"
        f"• Code: <code>{esc(code_str)}</code>\n"
        f"• Amount: <b>₹{amt:.2f}</b>\n"
        f"• Max Uses: <b>{max_uses}</b>\n\n"
        f"Users can redeem with <code>/redeem {esc(code_str)}</code> or <b>🎟️ Redeem Code</b> button.",
        reply_markup=admin_panel_kb(),
    )


@router.message(Command("addcode"))
async def cmd_add_redeem_code(message: Message, command: CommandObject):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ Access Denied! Admin or Owner only.")

    parts = (command.args or "").strip().split()
    if len(parts) < 2:
        return await message.answer(
            "❌ Usage: <code>/addcode CODE AMOUNT [MAX_USES]</code>\n"
            "Example: <code>/addcode AAYU50 50 10</code>"
        )
    code_str = parts[0].upper()
    try:
        amt = float(parts[1])
        max_uses = int(parts[2]) if len(parts) >= 3 else 1
        if amt <= 0 or max_uses <= 0:
            return await message.answer("❌ Amount and max uses must be positive.")
    except ValueError:
        return await message.answer("❌ Invalid amount or max uses.")

    redeem_codes_col.update_one(
        {"code": code_str},
        {
            "$set": {
                "code": code_str,
                "amount": amt,
                "max_uses": max_uses,
                "created_at": utc_now(),
            },
            "$setOnInsert": {"used_by": []},
        },
        upsert=True,
    )
    await message.answer(
        f"✅ Redeem Code Created!\n\n"
        f"• Code: <code>{esc(code_str)}</code>\n"
        f"• Value: <b>₹{amt:.2f}</b>\n"
        f"• Max Uses: <b>{max_uses}</b>"
    )


@router.message(Command("help"))
async def cmd_help(message: Message):
    await backslash_commands_list(message)


@router.message(F.text.in_({"\\", "/commands"}))
async def backslash_commands_list(message: Message):
    user = get_user(message.from_user.id, message.from_user)
    if user.get("is_banned") and not is_owner_or_admin(user["id"], user):
        return await message.answer(
            with_support_footer("🚫 Your account is banned.")
        )

    lines = [
        f"{p_emoji(EMOJI_CROWN, '👑')} <b>ALL BOT COMMANDS</b> {p_emoji(EMOJI_CROWN, '👑')}",
        "══════════════════════════════",
        "👤 <b>User Commands:</b>",
        "• <code>/start</code> — 🚀 Open Main Menu",
        "• <code>/balance</code> — 💰 Check Wallet Balance",
        "• <code>/id</code> — 🆔 Check Your Telegram ID",
        "• <code>/redeem &lt;CODE&gt;</code> — 🎟️ Redeem Voucher / Promo Code",
        "• <code>/help</code> — 💬 Customer Support & Commands",
        "• <code>\\</code> — Show all commands",
        "• <code>/cancel</code> — Cancel current input/action",
    ]
    if is_owner_or_admin(user["id"], user):
        lines.extend([
            "",
            "🛠️ <b>Admin & Owner Commands:</b>",
            "• <code>/setadmin &lt;user_id&gt;</code> — Promote user to Admin",
            "• <code>/deladmin &lt;user_id&gt;</code> — Remove Admin access",
            "• <code>/admins</code> — List all Admins",
            "• <code>/givebal &lt;user_id&gt; &lt;amount&gt;</code> — Add balance to user",
            "• <code>/dedbal &lt;user_id&gt; &lt;amount&gt;</code> — Deduct balance from user",
            "• <code>/addbal &lt;amount&gt;</code> — Add balance to your own account",
            "• <code>/addcode &lt;CODE&gt; &lt;AMOUNT&gt; [MAX_USES]</code> — Create redeem code",
        ])
    lines.append("══════════════════════════════")
    await message.answer("\n".join(lines))


@router.message(Command("setadmin"))
async def cmd_set_admin(message: Message, command: CommandObject):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ Access Denied! Admin or Owner only.")

    raw_arg = (command.args or "").strip()
    if not raw_arg.lstrip("-").isdigit():
        return await message.answer(
            "❌ Usage: <code>/setadmin &lt;user_id&gt;</code>\nExample: <code>/setadmin 123456789</code>"
        )
    target_id = int(raw_arg)
    target_user = get_user(target_id)
    users_col.update_one({"id": target_id}, {"$set": {"is_admin": True}})
    await sync_bot_commands(bot)
    await send_activity_to_logs_gc(
        "Admin Added via Command",
        [
            f"👑 <b>New Admin:</b> <b>{esc(target_user.get('name'))}</b> (<code>{target_id}</code>)",
        ],
        actor_id=message.from_user.id,
    )
    try:
        await bot.send_message(
            target_id,
            "👑 <b>Congratulations!</b> You have been promoted to Bot Admin.",
        )
    except Exception:
        pass
    await message.answer(
        f"✅ User <b>{esc(target_user.get('name'))}</b> (<code>{target_id}</code>) is now an <b>Admin</b>!"
    )


@router.message(Command("deladmin"))
async def cmd_del_admin(message: Message, command: CommandObject):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ Access Denied! Admin or Owner only.")

    raw_arg = (command.args or "").strip()
    if not raw_arg.lstrip("-").isdigit():
        return await message.answer(
            "❌ Usage: <code>/deladmin &lt;user_id&gt;</code>\nExample: <code>/deladmin 123456789</code>"
        )
    target_id = int(raw_arg)
    if target_id == ADMIN_ID:
        return await message.answer("❌ Owner role cannot be removed.")

    users_col.update_one({"id": target_id}, {"$set": {"is_admin": False}})
    await send_activity_to_logs_gc(
        "Admin Removed via Command",
        [f"🗑️ <b>Removed Admin ID:</b> <code>{target_id}</code>"],
        actor_id=message.from_user.id,
    )
    await message.answer(f"✅ Admin access removed from <code>{target_id}</code>.")


@router.message(Command("admins"))
async def cmd_list_admins(message: Message):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ Access Denied! Admin or Owner only.")

    admin_ids = get_all_owner_and_admin_ids()
    lines = ["🛡️ <b>Bot Admins & Owner</b>", ""]
    for idx, aid in enumerate(admin_ids, 1):
        role = "Owner" if aid == ADMIN_ID else "Admin"
        u_doc = users_col.find_one({"id": aid}) or {}
        name_val = u_doc.get("name") or f"User {aid}"
        uname_val = f"@{u_doc['username']}" if u_doc.get("username") else "N/A"
        lines.append(
            f"{idx}. <b>{esc(name_val)}</b> ({role})\n"
            f"   🆔 <code>{aid}</code> • Handle: <code>{esc(uname_val)}</code>"
        )
    await message.answer("\n".join(lines))


@router.message(Command("givebal"))
async def cmd_give_balance(message: Message, command: CommandObject):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ Access Denied! Admin or Owner only.")

    parts = (command.args or "").strip().split()
    if len(parts) != 2 or not parts[0].lstrip("-").isdigit():
        return await message.answer(
            "❌ Usage: <code>/givebal &lt;user_id&gt; &lt;amount&gt;</code>\nExample: <code>/givebal 123456789 250</code>"
        )
    target_id = int(parts[0])
    try:
        amount = float(parts[1])
        if amount <= 0:
            return await message.answer("❌ Amount must be greater than 0.")
    except ValueError:
        return await message.answer("❌ Invalid amount.")

    get_user(target_id)
    updated = users_col.find_one_and_update(
        {"id": target_id},
        {"$inc": {"balance": amount}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    new_bal = float(updated.get("balance", 0.0))
    log_transaction(target_id, "Admin Add", amount)
    await send_activity_to_logs_gc(
        "Balance Added via Command",
        [
            f"👤 <b>User ID:</b> <code>{target_id}</code>",
            f"➕ <b>Added:</b> <code>₹{amount:.2f}</code>",
            f"💳 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>",
        ],
        actor_id=message.from_user.id,
    )
    try:
        await bot.send_message(
            target_id,
            f"🎁 <b>₹{amount:.2f}</b> has been added to your balance!\n💵 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>",
        )
    except Exception:
        pass
    await message.answer(
        f"✅ Added <code>₹{amount:.2f}</code> to <code>{target_id}</code>.\n"
        f"💵 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>"
    )


@router.message(Command("dedbal"))
async def cmd_deduct_balance(message: Message, command: CommandObject):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ Access Denied! Admin or Owner only.")

    parts = (command.args or "").strip().split()
    if len(parts) != 2 or not parts[0].lstrip("-").isdigit():
        return await message.answer(
            "❌ Usage: <code>/dedbal &lt;user_id&gt; &lt;amount&gt;</code>\nExample: <code>/dedbal 123456789 100</code>"
        )
    target_id = int(parts[0])
    try:
        amount = float(parts[1])
        if amount <= 0:
            return await message.answer("❌ Amount must be greater than 0.")
    except ValueError:
        return await message.answer("❌ Invalid amount.")

    target_doc = get_user(target_id)
    new_bal = max(0.0, float(target_doc.get("balance", 0.0)) - amount)
    users_col.update_one({"id": target_id}, {"$set": {"balance": new_bal}})
    log_transaction(target_id, "Admin Deduct", -amount)
    await send_activity_to_logs_gc(
        "Balance Deducted via Command",
        [
            f"👤 <b>User ID:</b> <code>{target_id}</code>",
            f"➖ <b>Deducted:</b> <code>₹{amount:.2f}</code>",
            f"💳 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>",
        ],
        actor_id=message.from_user.id,
    )
    try:
        await bot.send_message(
            target_id,
            f"📉 <b>₹{amount:.2f}</b> has been deducted from your balance.\n💵 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>",
        )
    except Exception:
        pass
    await message.answer(
        f"✅ Deducted <code>₹{amount:.2f}</code> from <code>{target_id}</code>.\n"
        f"💵 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>"
    )


@router.message(Command("addbal"))
async def owner_admin_self_add_balance(message: Message, command: CommandObject):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ This command is for Owner and Admins only.")

    raw_arg = (command.args or "").strip()
    try:
        amount = float(raw_arg)
        if amount <= 0:
            return await message.answer(
                "❌ Amount must be greater than 0. Example: <code>/addbal 500</code>"
            )
    except Exception:
        return await message.answer(
            "❌ Invalid amount. Example: <code>/addbal 500</code>"
        )

    updated = users_col.find_one_and_update(
        {"id": user["id"]},
        {"$inc": {"balance": amount}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    new_bal = float(updated.get("balance", 0.0))
    log_transaction(user["id"], "Self Add Balance", amount)
    await send_activity_to_logs_gc(
        "Self Balance Added",
        [
            f"👤 <b>Staff:</b> <code>{user['id']}</code>",
            f"💵 <b>Added:</b> <code>₹{amount:.2f}</code>",
            f"💳 <b>New Balance:</b> <code>₹{new_bal:.2f}</code>",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer(
        f"✅ <b>Added <code>₹{amount:.2f}</code> to your balance!</b>\n"
        f"💵 <b>Updated Balance:</b> <code>₹{new_bal:.2f}</code>"
    )


async def send_welcome(message: Message):
    user = get_user(message.from_user.id, message.from_user)
    if user.get("is_banned") and not is_owner_or_admin(user["id"], user):
        return await message.answer(
            with_support_footer("🚫 Your account is banned.")
        )
    if not await has_joined_all_force_join_channels(message.from_user.id, user):
        return await show_force_join_prompt(message, message.from_user.id, user)
    await deliver_welcome_menu(message, message.from_user, user)


@router.callback_query(F.data == "menu")
async def menu_cb(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    user = get_user(call.from_user.id, call.from_user)
    try:
        await call.message.delete()
    except Exception:
        pass
    await deliver_welcome_menu(call.message, call.from_user, user)


# ═══════════════ BROADCAST MODULE (ADMIN PANEL -> ALL DM USERS) ═══════════════
@router.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.set_state(AdminStates.broadcast_message)
    total_dm_users = users_col.count_documents({"dm_active": {"$ne": False}})
    await call.message.answer(
        f"{p_emoji(EMOJI_BROADCAST, '📣')} <b>Broadcast to All DM Users</b>\n\n"
        f"• Active DM Users in Database: <b>{total_dm_users}</b>\n"
        "• Send any <b>text message</b>, <b>photo</b>, or <b>MP4 video</b> now.\n"
        "• Send <code>/cancel</code> to abort broadcast."
    )
    await call.answer()


@router.message(AdminStates.broadcast_message, Command("cancel"))
async def cancel_broadcast(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "❌ Broadcast cancelled.", reply_markup=admin_panel_kb()
    )


@router.message(AdminStates.broadcast_message)
async def execute_broadcast_to_dms(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    await state.clear()
    recipients = list(
        users_col.find({"dm_active": {"$ne": False}}, {"id": 1})
    )
    total = len(recipients)
    sent = 0
    failed = 0

    status_msg = await message.answer(
        f"⏳ <b>Broadcasting to {total} DM user(s)...</b>"
    )

    for doc in recipients:
        uid = doc.get("id")
        if not uid:
            continue
        uid_int = int(uid)
        try:
            if message.photo:
                await bot.send_photo(
                    uid_int,
                    photo=message.photo[-1].file_id,
                    caption=message.caption or None,
                )
            elif message.video:
                await bot.send_video(
                    uid_int,
                    video=message.video.file_id,
                    caption=message.caption or None,
                )
            elif message.text:
                await bot.send_message(uid_int, message.text)
            else:
                await bot.copy_message(
                    chat_id=uid_int,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                )
            sent += 1
        except Exception as e:
            failed += 1
            err_lower = str(e).lower()
            if (
                "blocked" in err_lower
                or "deactivated" in err_lower
                or "chat not found" in err_lower
            ):
                users_col.update_one(
                    {"id": uid_int}, {"$set": {"dm_active": False}}
                )
        await asyncio.sleep(0.04)

    await send_activity_to_logs_gc(
        "DM Broadcast Completed",
        [
            f"👥 <b>Total Targets:</b> <code>{total}</code>",
            f"✅ <b>Delivered:</b> <code>{sent}</code>",
            f"❌ <b>Failed / Blocked:</b> <code>{failed}</code>",
        ],
        actor_id=message.from_user.id,
    )
    await status_msg.edit_text(
        f"✅ <b>Broadcast Complete!</b>\n\n"
        f"• Total DM Users: <b>{total}</b>\n"
        f"• Delivered: <b>{sent}</b>\n"
        f"• Failed / Blocked: <b>{failed}</b>",
        reply_markup=admin_panel_kb(),
    )


# ═══════════════ LIVE TOP BUYERS MODULE (ADMIN PANEL + AUTO REFRESH) ═══════════════
async def _build_top_buyers_payload() -> tuple[str, InlineKeyboardMarkup]:
    pipeline = [
        {"$match": {"type": "Buy Account"}},
        {
            "$group": {
                "_id": "$user_id",
                "purchases": {"$sum": 1},
                "spent": {"$sum": {"$abs": "$amount"}},
            }
        },
        {"$sort": {"purchases": -1, "spent": -1}},
        {"$limit": 10},
    ]
    rows = list(transactions_col.aggregate(pipeline))
    stamp = utc_now().strftime("%H:%M:%S UTC")

    lines = [
        f"{p_emoji(EMOJI_TROPHY, '🏅')} <b>LIVE TOP BUYERS LEADERBOARD</b> {p_emoji(EMOJI_TROPHY, '🏅')}",
        f"🔄 <b>Auto-Refresh:</b> Every 15s • Last Sync: <code>{stamp}</code>",
        "",
    ]

    if not rows:
        lines.append("No purchases recorded yet.")
    else:
        medals = ["🥇", "🥈", "🥉"]
        for idx, item in enumerate(rows):
            uid = int(item["_id"])
            purchases = int(item.get("purchases", 0))
            spent = float(item.get("spent", 0.0))
            u_doc = users_col.find_one({"id": uid}) or {}
            display_name = u_doc.get("name")
            uname = u_doc.get("username")
            if not display_name:
                try:
                    chat_obj = await bot.get_chat(uid)
                    display_name = " ".join(
                        p
                        for p in [
                            getattr(chat_obj, "first_name", None),
                            getattr(chat_obj, "last_name", None),
                        ]
                        if p
                    ).strip() or f"User {uid}"
                    uname = uname or getattr(chat_obj, "username", None)
                except Exception:
                    display_name = f"User {uid}"

            handle_str = f" (@{esc(uname)})" if uname else ""
            badge = medals[idx] if idx < 3 else f"#{idx + 1}"
            lines.append(
                f"{badge} <b>{esc(display_name)}</b>{handle_str}\n"
                f"   🆔 <code>{uid}</code> • 📦 <b>{purchases}</b> bought • 💵 <b>₹{spent:.2f}</b>"
            )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Refresh Now", callback_data="top_buyers_refresh"
                ),
                InlineKeyboardButton(
                    text="🔙 Admin Panel", callback_data="admin_panel"
                ),
            ]
        ]
    )
    return "\n".join(lines), kb


async def _auto_refresh_top_buyers_loop(
    chat_id: int, message_id: int, state: FSMContext
):
    for _ in range(20):
        await asyncio.sleep(15)
        try:
            cur_state = await state.get_state()
            if cur_state != AdminStates.viewing_top_buyers.state:
                break
            text, kb = await _build_top_buyers_payload()
            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup=kb,
            )
        except Exception:
            break


@router.callback_query(F.data == "admin_top_buyers")
async def admin_top_buyers_open(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    await state.set_state(AdminStates.viewing_top_buyers)
    text, kb = await _build_top_buyers_payload()
    sent = await call.message.answer(text, reply_markup=kb)
    await call.answer("🏅 Live Top Buyers loaded (auto-refreshing)")
    asyncio.create_task(
        _auto_refresh_top_buyers_loop(sent.chat.id, sent.message_id, state)
    )


@router.callback_query(F.data == "top_buyers_refresh")
async def top_buyers_refresh_now(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    await state.set_state(AdminStates.viewing_top_buyers)
    text, kb = await _build_top_buyers_payload()
    try:
        await call.message.edit_text(text, reply_markup=kb)
        await call.answer("🔄 Refreshed live Top Buyers")
    except Exception:
        await call.answer("✅ Already up to date")


# ═══════════════ SERVER MANAGEMENT & DISCLAIMER WARNING (ADMIN + USER) ═══════════════
@router.callback_query(F.data == "admin_add_server")
async def admin_add_server_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    await state.set_state(AdminStates.add_server_name)
    await call.message.answer(
        "🖥️ <b>Add New Server</b>\n\n"
        "Enter the Server Name (e.g., <code>Server 1</code>, <code>Server 2</code>, <code>Server 3</code>):"
    )
    await call.answer()


@router.message(AdminStates.add_server_name)
async def admin_add_server_name_step(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return
    server_name = (message.text or "").strip()
    if not server_name:
        return await message.answer("❌ Server name cannot be empty. Enter a server name:")

    await state.update_data(new_server_name=server_name)
    await state.set_state(AdminStates.add_server_ask_warning)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⚠️ Yes, Set Disclaimer / Warning",
                    callback_data="srv_warn_yes",
                ),
                InlineKeyboardButton(
                    text="✅ No Warning",
                    callback_data="srv_warn_no",
                ),
            ]
        ]
    )
    await message.answer(
        f"🖥️ Server Name: <b>{esc(server_name)}</b>\n\n"
        "Do you want to set a <b>Disclaimer / Warning</b> message for this server?",
        reply_markup=kb,
    )


@router.callback_query(AdminStates.add_server_ask_warning, F.data == "srv_warn_yes")
async def admin_add_server_warning_prompt(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.set_state(AdminStates.add_server_warning_text)
    await call.message.answer(
        "⚠️ <b>Enter Disclaimer / Warning Message</b>\n\n"
        "Send the warning message that users must agree to before viewing accounts on this server:"
    )
    await call.answer()


@router.message(AdminStates.add_server_warning_text)
async def admin_add_server_warning_save(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return
    warning_msg = (message.text or "").strip()
    if not warning_msg:
        return await message.answer("❌ Warning message cannot be empty. Send warning text:")

    data = await state.get_data()
    server_name = data.get("new_server_name") or "Server"
    srv_id = get_next_id("servers")
    servers_col.insert_one({
        "id": srv_id,
        "name": server_name,
        "warning_enabled": True,
        "warning_text": warning_msg,
        "created_at": utc_now(),
    })
    await state.clear()
    await send_activity_to_logs_gc(
        "Server Added With Warning",
        [
            f"🖥️ <b>Server:</b> <code>{esc(server_name)}</code>",
            "⚠️ <b>Disclaimer:</b> <code>Enabled</code>",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer(
        f"✅ <b>Server Created With Disclaimer!</b>\n\n"
        f"• Server: <b>{esc(server_name)}</b>\n"
        f"• Disclaimer: {esc(warning_msg)}",
        reply_markup=admin_panel_kb(),
    )


@router.callback_query(AdminStates.add_server_ask_warning, F.data == "srv_warn_no")
async def admin_add_server_no_warning(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return await call.answer("❌ Access Denied!", show_alert=True)

    data = await state.get_data()
    server_name = data.get("new_server_name") or "Server"
    srv_id = get_next_id("servers")
    servers_col.insert_one({
        "id": srv_id,
        "name": server_name,
        "warning_enabled": False,
        "warning_text": "",
        "created_at": utc_now(),
    })
    await state.clear()
    await send_activity_to_logs_gc(
        "Server Added",
        [
            f"🖥️ <b>Server:</b> <code>{esc(server_name)}</code>",
            "🛡️ <b>Disclaimer:</b> <code>None</code>",
        ],
        actor_id=call.from_user.id,
    )
    await call.message.answer(
        f"✅ <b>Server Created!</b>\n\n• Server: <b>{esc(server_name)}</b>",
        reply_markup=admin_panel_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "admin_manage_servers")
async def admin_manage_servers_menu(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()

    servers = get_all_servers()
    lines = [
        f"🖥️ <b>Manage Servers (Active: {len(servers)})</b>",
        "",
        "• Add, remove, or set/remove disclaimer warnings on any server.",
        "",
    ]
    kb = []
    if not servers:
        lines.append("No servers configured yet (Default: 0).")
    else:
        for s in servers:
            warn_badge = "⚠️ Warning ON" if s.get("warning_enabled") else "No Warning"
            lines.append(
                f"• <b>{esc(s['name'])}</b> — <code>{warn_badge}</code>"
            )
            kb.append([
                InlineKeyboardButton(
                    text=f"⚙️ {s['name']}",
                    callback_data=f"srv_cfg_{s['id']}",
                ),
                InlineKeyboardButton(
                    text="🗑️ Delete",
                    callback_data=f"srv_del_{s['id']}",
                ),
            ])

    kb.append([
        InlineKeyboardButton(
            text="➕ Add Server", callback_data="admin_add_server"
        )
    ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")])
    await call.message.answer(
        "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
    )
    await call.answer()


@router.callback_query(F.data.startswith("srv_cfg_"))
async def srv_configure_menu(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    srv_id = int(call.data.split("_")[2])
    srv = servers_col.find_one({"id": srv_id})
    if not srv:
        return await call.answer("❌ Server not found.", show_alert=True)

    has_warn = bool(srv.get("warning_enabled")) and bool(
        (srv.get("warning_text") or "").strip()
    )
    warn_preview = (
        esc(srv.get("warning_text") or "") if has_warn else "<i>None set</i>"
    )
    text = (
        f"🖥️ <b>Server: {esc(srv['name'])}</b>\n\n"
        f"• Disclaimer Status: <b>{'Enabled' if has_warn else 'Disabled'}</b>\n"
        f"• Disclaimer Message:\n{warn_preview}"
    )
    kb = [
        [
            InlineKeyboardButton(
                text="⚠️ Set / Edit Warning",
                callback_data=f"srv_setwarn_{srv_id}",
            )
        ]
    ]
    if has_warn:
        kb.append([
            InlineKeyboardButton(
                text="🚫 Remove Warning",
                callback_data=f"srv_rmwarn_{srv_id}",
            )
        ])
    kb.append([
        InlineKeyboardButton(
            text="🗑️ Delete Server", callback_data=f"srv_del_{srv_id}"
        )
    ])
    kb.append([
        InlineKeyboardButton(
            text="🔙 Back", callback_data="admin_manage_servers"
        )
    ])
    await call.message.answer(
        text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
    )
    await call.answer()


@router.callback_query(F.data.startswith("srv_setwarn_"))
async def srv_set_warning_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    srv_id = int(call.data.split("_")[2])
    await state.update_data(edit_srv_id=srv_id)
    await state.set_state(AdminStates.edit_server_warning_text)
    await call.message.answer(
        "⚠️ <b>Send New Disclaimer / Warning Message</b>\n\n"
        "Enter the warning text for this server:"
    )
    await call.answer()


@router.message(AdminStates.edit_server_warning_text)
async def srv_set_warning_save(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    warn_text = (message.text or "").strip()
    if not warn_text:
        return await message.answer("❌ Warning message cannot be empty.")

    data = await state.get_data()
    srv_id = int(data["edit_srv_id"])
    servers_col.update_one(
        {"id": srv_id},
        {"$set": {"warning_enabled": True, "warning_text": warn_text}},
    )
    await state.clear()
    await send_activity_to_logs_gc(
        "Server Disclaimer Updated",
        [f"🖥️ <b>Server ID:</b> <code>{srv_id}</code>", "⚠️ <b>Status:</b> <code>Enabled</code>"],
        actor_id=message.from_user.id,
    )
    await message.answer(
        "✅ Server disclaimer warning saved!",
        reply_markup=admin_panel_kb(),
    )


@router.callback_query(F.data.startswith("srv_rmwarn_"))
async def srv_remove_warning(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    srv_id = int(call.data.split("_")[2])
    servers_col.update_one(
        {"id": srv_id},
        {"$set": {"warning_enabled": False, "warning_text": ""}},
    )
    await send_activity_to_logs_gc(
        "Server Disclaimer Removed",
        [f"🖥️ <b>Server ID:</b> <code>{srv_id}</code>", "🛡️ <b>Status:</b> <code>Removed</code>"],
        actor_id=call.from_user.id,
    )
    await call.answer("✅ Disclaimer warning removed!", show_alert=True)
    await call.message.answer(
        "✅ Disclaimer warning removed from server.",
        reply_markup=admin_panel_kb(),
    )


@router.callback_query(F.data.startswith("srv_del_"))
async def srv_delete_server(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    srv_id = int(call.data.split("_")[2])
    srv = servers_col.find_one({"id": srv_id})
    servers_col.delete_one({"id": srv_id})
    await send_activity_to_logs_gc(
        "Server Deleted",
        [f"🗑️ <b>Server:</b> <code>{esc(srv.get('name') if srv else srv_id)}</code>"],
        actor_id=call.from_user.id,
    )
    await call.answer("🗑️ Server deleted!", show_alert=True)
    await admin_manage_servers_menu(call, state)


# ═══════════════ USER HANDLERS ═══════════════
@router.callback_query(F.data == "admin_panel")
async def admin_panel_callback(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    await call.message.answer(
        f"{p_emoji(EMOJI_CROWN, '👑')} <b>AAYU ACCOUNT STORE — Admin Panel</b> {p_emoji(EMOJI_CROWN, '👑')}",
        reply_markup=admin_panel_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "owner_set_official_channel")
async def owner_set_official_channel(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != ADMIN_ID:
        cur_url = (
            get_setting("official_channel_url")
            or "https://t.me/+PhI4EUQ5s3pmZTFl"
        )
        return await call.message.answer(f"📢 Official Channel: {esc(cur_url)}")
    cur_url = get_setting("official_channel_url") or "Not set"
    await state.set_state(AdminStates.set_official_channel)
    await call.message.answer(
        "📢 <b>Set New Official Channel</b>\n\n"
        f"Current Official Channel: <code>{esc(cur_url)}</code>\n\n"
        "Send the new Official Channel link or <code>@username</code>:"
    )
    await call.answer()


@router.message(AdminStates.set_official_channel)
async def save_official_channel(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        await state.clear()
        return
    raw = (message.text or "").strip()
    if raw.startswith("https://") or raw.startswith("http://"):
        val = raw
    elif raw.startswith("t.me/") or raw.startswith("telegram.me/"):
        val = f"https://{raw}"
    elif raw.startswith("@") and len(raw) > 1:
        val = f"https://t.me/{raw.lstrip('@')}"
    else:
        return await message.answer(
            "❌ Please send a valid channel link (<code>https://t.me/...</code>) or <code>@username</code>:"
        )
    set_setting("official_channel_url", val)
    await state.clear()
    await send_activity_to_logs_gc(
        "Official Channel Updated",
        [f"📢 <b>New Official Channel:</b> {esc(val)}"],
        actor_id=message.from_user.id,
    )
    await message.answer(f"✅ Official Channel updated: {esc(val)}")


@router.callback_query(F.data == "developer_btn")
async def developer_info(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    lines = [
        f"{p_emoji(EMOJI_DEV, '🧑‍💻')} <b>Bot Developer Info</b>",
        "",
        f"{p_emoji(EMOJI_CROWN, '👑')} Store: <b>AAYU ACCOUNT STORE</b>",
        "📩 Bot Developer: @Kya_Karoge_Jaanke_Laadle",
        f"{p_emoji(EMOJI_WARN, '⚠️')} Policy: <b>No Refund After Purchase</b>",
    ]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💬 Contact Developer",
                    url="https://t.me/Kya_Karoge_Jaanke_Laadle",
                )
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="menu")],
        ]
    )
    await call.message.answer("\n".join(lines), reply_markup=kb)


@router.callback_query(F.data == "user_profile")
async def user_profile(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    user = get_user(call.from_user.id, call.from_user)
    lines = [
        f"{p_emoji(EMOJI_CROWN, '👑')} <b>Profile — AAYU ACCOUNT STORE</b>",
        "",
        f"🆔 ID: <code>{user['id']}</code>",
        f"💵 Balance: <code>₹{float(user.get('balance', 0.0)):.2f}</code>",
        f"🤝 Referral Earnings: <code>₹{float(user.get('referral_earnings', 0.0)):.2f}</code>",
        f"{p_emoji(EMOJI_WARN, '⚠️')} Policy: <b>No Refund After Purchase</b>",
    ]
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "daily_bonus")
async def daily_bonus(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    user = get_user(call.from_user.id, call.from_user)
    now = utc_now()
    last_bonus = parse_dt(user.get("last_bonus_date"))
    if last_bonus and (now - last_bonus).days < 1:
        return await call.answer(
            "⏳ You have already claimed today's bonus!", show_alert=True
        )
    bonus = 1.00
    users_col.update_one(
        {"id": user["id"]},
        {"$inc": {"balance": bonus}, "$set": {"last_bonus_date": now}},
    )
    log_transaction(user["id"], "Daily Bonus", bonus)
    await call.message.answer(f"🎁 You claimed ₹{bonus:.2f} Daily Bonus!")


@router.callback_query(F.data == "user_referral")
async def user_referral(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=REF_{call.from_user.id}"
    user = get_user(call.from_user.id, call.from_user)
    lines = [
        "🤝 <b>Referral Program</b>",
        "",
        "Invite friends and earn ₹1.00 per referral!",
        "",
        "🔗 Your Referral Link:",
        f"<code>{esc(ref_link)}</code>",
        "",
        f"💰 Total Earnings: <code>₹{float(user.get('referral_earnings', 0.0)):.2f}</code>",
    ]
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "api_key")
async def show_api_key(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    user_id = call.from_user.id
    api_key_obj = api_keys_col.find_one({"user_id": user_id})
    if not api_key_obj:
        new_key = (
            f"AAYU-{random.randint(1000, 9999)}-{random.randint(1000, 9999)}"
        )
        api_key_obj = {
            "id": get_next_id("api_keys"),
            "user_id": user_id,
            "api_key": new_key,
            "status": "Active",
            "created_at": utc_now(),
        }
        api_keys_col.insert_one(api_key_obj)

    key_val = api_key_obj["api_key"]
    status_val = api_key_obj["status"]
    lines = [
        "🔑 <b>Your API Key</b>",
        "",
        f"<code>{esc(key_val)}</code>",
        "",
        f"📌 Status: <b>{esc(status_val)}</b>",
        "",
        "📖 <b>Documentation:</b>",
        "Endpoint: <code>https://api.aayuaccountstore.com/v1/buy</code>",
        f"Headers: <code>X-API-Key: {esc(key_val)}</code>",
        "",
        "⚠️ Keep your API key private.",
    ]
    await call.message.answer("\n".join(lines))


# --- TOP UP (INR) ---
@router.callback_query(F.data == "top_up")
async def top_up_start(call: CallbackQuery, state: FSMContext):
    if not await enforce_live_force_join_callback(call):
        return
    await call.message.answer(
        "Enter the amount in INR you want to deposit (e.g., 100, 500):"
    )
    await state.set_state(UserTopUpStates.amount_inr)


@router.message(UserTopUpStates.amount_inr)
async def process_topup_amount(message: Message, state: FSMContext):
    if not await enforce_live_force_join_message(message):
        return
    try:
        inr_amount = float((message.text or "").strip())
        if inr_amount <= 0:
            return await message.answer("❌ Invalid amount. Enter a positive number.")
    except ValueError:
        return await message.answer("❌ Invalid amount. Enter a positive number.")
    upi_id = get_setting("upi_id")
    qr_code = get_setting("qr_code")
    if not upi_id and not qr_code:
        return await message.answer(
            with_support_footer("❌ Payment details are not configured yet.")
        )
    await state.update_data(amount_inr=inr_amount)
    lines = [
        "💳 <b>Payment Details (INR)</b>",
        "",
        f"Amount: <b>₹{inr_amount:.2f} INR</b>",
        f"Credited Balance: <b>₹{inr_amount:.2f} INR</b>",
        "",
        f"UPI ID: <code>{esc(upi_id or 'Not Set')}</code>",
        "",
        "👉 <b>Pay and send the payment screenshot or UTR below.</b>",
    ]
    text = "\n".join(lines)
    if qr_code:
        await message.answer_photo(photo=qr_code, caption=text)
    else:
        await message.answer(text)
    await state.set_state(UserTopUpStates.payment_proof)


@router.message(UserTopUpStates.payment_proof)
async def process_payment_proof(message: Message, state: FSMContext):
    data = await state.get_data()
    screenshot_file_id = message.photo[-1].file_id if message.photo else None
    utr_text = (message.caption if message.photo else message.text) or "No UTR"
    amount_inr = float(data["amount_inr"])
    req_id = get_next_id("topup_requests")
    topup_reqs_col.insert_one({
        "id": req_id,
        "user_id": message.from_user.id,
        "amount_inr": amount_inr,
        "utr": utr_text,
        "screenshot_file_id": screenshot_file_id,
        "status": "Pending",
    })
    admin_lines = [
        "🔔 <b>New Top-Up Request</b>",
        "",
        f"User ID: <code>{message.from_user.id}</code>",
        f"Amount: <b>₹{amount_inr:.2f} INR</b>",
        f"UTR / Note: <code>{esc(utr_text)}</code>",
    ]
    admin_text = "\n".join(admin_lines)
    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Approve", callback_data=f"topup_appr_{req_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Reject", callback_data=f"topup_rej_{req_id}"
                ),
            ]
        ]
    )
    await send_to_owner_and_admins(
        admin_text,
        reply_markup=admin_kb,
        photo_file_id=screenshot_file_id,
    )
    await message.answer(
        "✅ Top-up request submitted! Admin will verify and credit your balance soon."
    )
    await state.clear()


# --- WITHDRAW (INR) ---
@router.callback_query(F.data == "user_withdraw")
async def withdraw_start(call: CallbackQuery, state: FSMContext):
    if not await enforce_live_force_join_callback(call):
        return
    user = get_user(call.from_user.id, call.from_user)
    await call.message.answer(
        f"Your Balance: ₹{float(user.get('balance', 0.0)):.2f}\n\n"
        "Enter amount in INR to withdraw (Minimum ₹50.00):"
    )
    await state.set_state(UserWithdrawStates.amount)


@router.message(UserWithdrawStates.amount)
async def process_withdraw_amount(message: Message, state: FSMContext):
    try:
        amt = float((message.text or "").strip())
        user = get_user(message.from_user.id, message.from_user)
        if amt < 50.0 or amt > float(user.get("balance", 0.0)):
            return await message.answer(
                "❌ Invalid amount or insufficient balance (Minimum ₹50.00)."
            )
        await state.update_data(amount=amt)
        await message.answer("Enter your UPI ID:")
        await state.set_state(UserWithdrawStates.upi_id)
    except ValueError:
        await message.answer("❌ Invalid number.")


@router.message(UserWithdrawStates.upi_id)
async def process_withdraw_upi(message: Message, state: FSMContext):
    data = await state.get_data()
    req_id = get_next_id("withdraw_requests")
    withdraw_reqs_col.insert_one({
        "id": req_id,
        "user_id": message.from_user.id,
        "amount_inr": data["amount"],
        "upi_id": message.text,
        "status": "Pending",
    })
    wd_lines = [
        "🔔 <b>Withdrawal Request</b>",
        f"User: <code>{message.from_user.id}</code>",
        f"Amount: ₹{data['amount']:.2f}",
        f"UPI: <code>{esc(message.text)}</code>",
    ]
    await send_to_owner_and_admins(
        "\n".join(wd_lines),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ Approve", callback_data=f"wd_appr_{req_id}"
                    ),
                    InlineKeyboardButton(
                        text="❌ Reject", callback_data=f"wd_rej_{req_id}"
                    ),
                ]
            ]
        ),
    )
    await message.answer("✅ Withdrawal request submitted for admin review.")
    await state.clear()


# ═══════════════ BUY ACCOUNTS FLOW (SERVERS -> DISCLAIMER -> ACCOUNTS/PRICE/STOCK) ═══════════════
@router.callback_query(F.data == "buy_acc")
async def buy_acc_menu(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return

    servers = get_all_servers()
    if not servers:
        return await call.message.answer(
            with_support_footer(
                "🖥️ <b>No Servers Available (Default: 0)</b>\n\n"
                "No servers are active right now."
            )
        )

    kb = []
    for srv in servers:
        warn_tag = " ⚠️" if srv.get("warning_enabled") else ""
        kb.append([
            InlineKeyboardButton(
                text=f"🖥️ {srv['name']}{warn_tag}",
                callback_data=f"open_srv_{srv['id']}",
            )
        ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="menu")])
    await call.message.answer(
        "🖥️ <b>Select a Server:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


async def _show_server_accounts_list(
    call: CallbackQuery, srv: dict, edit_existing: bool = True
):
    server_name = srv["name"]
    srv_id = srv["id"]
    server_products = list(products_col.find({"category": server_name}))
    if not server_products:
        msg = with_support_footer(
            f"🖥️ <b>{esc(server_name)}</b>\n\n❌ No accounts or countries available on this server yet."
        )
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔙 Servers", callback_data="buy_acc")]
            ]
        )
        if edit_existing:
            await call.message.edit_text(msg, reply_markup=kb)
        else:
            await call.message.answer(msg, reply_markup=kb)
        return

    lines = [f"🖥️ <b>{esc(server_name)} — Available Accounts:</b>", ""]
    kb = []
    for p in server_products:
        price = _get_prod_price(p)
        country = p.get("country") or "Unknown"
        avail_cnt = stock_col.count_documents(
            {"product_id": p["id"], "status": "Available"}
        )
        lines.append(
            f"🌍 <b>{esc(country)}</b> — Price: <code>₹{price:.2f}</code> • Stock: <code>{avail_cnt}</code>"
        )
        kb.append([
            InlineKeyboardButton(
                text=f"🌍 {country} — ₹{price:.2f} ({avail_cnt} in stock)",
                callback_data=f"view_prod_{p['id']}",
            )
        ])

    kb.append([InlineKeyboardButton(text="🔙 Servers", callback_data="buy_acc")])
    text = "\n".join(lines)
    if edit_existing:
        await call.message.edit_text(
            text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
        )
    else:
        await call.message.answer(
            text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
        )


@router.callback_query(F.data.startswith("open_srv_"))
async def open_server_handler(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return

    srv_id = int(call.data.split("_")[2])
    srv = servers_col.find_one({"id": srv_id})
    if not srv:
        return await call.answer(
            with_support_footer("❌ Server not found."), show_alert=True
        )

    warn_text = (srv.get("warning_text") or "").strip()
    if srv.get("warning_enabled") and warn_text:
        disc_lines = [
            f"⚠️ <b>DISCLAIMER / WARNING — {esc(srv['name'])}</b>",
            "",
            esc(warn_text),
            "",
            "Do you agree to this warning and policy?",
        ]
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="✅ Agree", callback_data=f"srv_agree_{srv_id}"
                    ),
                    InlineKeyboardButton(
                        text="❌ Decline", callback_data=f"srv_decline_{srv_id}"
                    ),
                ]
            ]
        )
        await call.message.edit_text("\n".join(disc_lines), reply_markup=kb)
        return

    await _show_server_accounts_list(call, srv, edit_existing=True)


@router.callback_query(F.data.startswith("srv_agree_"))
async def server_disclaimer_agree(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return

    srv_id = int(call.data.split("_")[2])
    srv = servers_col.find_one({"id": srv_id})
    if not srv:
        return await call.answer("❌ Server not found.", show_alert=True)

    await _show_server_accounts_list(call, srv, edit_existing=True)


@router.callback_query(F.data.startswith("srv_decline_"))
async def server_disclaimer_decline(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if is_owner_or_admin(call.from_user.id, user):
        return await call.answer(
            "⚠️ Disclaimer declined (Admin/Owner stays in panel).",
            show_alert=True,
        )

    await call.answer("❌ Disclaimer declined. Returning to home menu.")
    try:
        await call.message.delete()
    except Exception:
        pass
    await deliver_welcome_menu(call.message, call.from_user, user)


@router.callback_query(F.data.startswith("view_prod_"))
async def view_product(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    prod_id = int(call.data.split("_")[2])
    await _open_product_card_for_user(
        bot,
        call.message.chat.id,
        call.from_user.id,
        prod_id,
        edit_message=call.message,
    )


@router.callback_query(F.data.startswith("confirm_buy_"))
async def confirm_buy(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    prod_id = int(call.data.split("_")[2])
    product = products_col.find_one({"id": prod_id})
    if not product:
        return await call.answer(
            with_support_footer("❌ Account option not found."),
            show_alert=True,
        )
    price = _get_prod_price(product)
    user = get_user(call.from_user.id, call.from_user)
    if float(user.get("balance", 0.0)) < price:
        return await call.answer(
            f"❌ Insufficient balance! Need ₹{price:.2f}.",
            show_alert=True,
        )
    available_stocks = list(
        stock_col.find({"product_id": prod_id, "status": "Available"})
    )
    if not available_stocks:
        await notify_low_or_empty_stock(product, 0)
        return await call.message.answer(
            with_support_footer("❌ Out of stock.")
        )

    stock = random.choice(available_stocks)
    users_col.update_one({"id": user["id"]}, {"$inc": {"balance": -price}})
    stock_col.update_one({"id": stock["id"]}, {"$set": {"status": "Sold"}})
    log_transaction(user["id"], "Buy Account", -price)

    remaining_stock = stock_col.count_documents(
        {"product_id": prod_id, "status": "Available"}
    )
    await notify_low_or_empty_stock(product, remaining_stock)

    latest_otp = await fetch_otp_from_tgshark(stock["phone"])
    has_2fa = bool(stock.get("password_2fa"))
    await broadcast_purchase_log(
        product,
        stock["phone"],
        otp_code=str(latest_otp) if latest_otp else None,
        has_2fa=has_2fa,
    )

    sold_text = _format_sold_account_message(
        product=product,
        stock=stock,
        remaining_stock=remaining_stock,
        latest_otp=str(latest_otp) if latest_otp else None,
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Receive OTP Again",
                    callback_data=f"get_otp_{stock['id']}",
                )
            ]
        ]
    )
    await call.message.edit_text(sold_text, reply_markup=kb)

    session_bytes = build_sqlite_session_bytes(stock.get("session_string") or "")
    if session_bytes:
        file_name = clean_phone_filename(stock.get("phone") or "")
        await bot.send_document(
            call.from_user.id,
            document=BufferedInputFile(session_bytes, filename=file_name),
            caption=_format_session_file_caption(product, stock),
        )

    acc_title = stock.get("title") or product["name"]
    rating_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="1 ⭐", callback_data=f"rate_1_{product['id']}"
                ),
                InlineKeyboardButton(
                    text="2 ⭐", callback_data=f"rate_2_{product['id']}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="3 ⭐", callback_data=f"rate_3_{product['id']}"
                ),
                InlineKeyboardButton(
                    text="4 ⭐", callback_data=f"rate_4_{product['id']}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="5 ⭐", callback_data=f"rate_5_{product['id']}"
                )
            ],
        ]
    )
    await bot.send_message(
        call.from_user.id,
        (
            "⭐ <b>Rate your experience!</b>\n\n"
            f"You purchased <code>{esc(acc_title)}</code>. Rate from 1 to 5 stars:"
        ),
        reply_markup=rating_kb,
    )


@router.callback_query(F.data.startswith("rate_"))
async def save_rating(call: CallbackQuery):
    parts = call.data.split("_")
    score = int(parts[1])
    prod_id = int(parts[2])
    ratings_col.insert_one({
        "id": get_next_id("ratings"),
        "user_id": call.from_user.id,
        "product_id": prod_id,
        "score": score,
        "date": utc_now(),
    })
    await call.message.edit_text(f"✅ Thank you! You rated {score} ⭐.")
    if score <= 2:
        product = products_col.find_one({"id": prod_id})
        prod_name = product["name"] if product else "Unknown"
        rate_lines = [
            "⚠️ <b>LOW RATING ALERT</b>",
            "",
            f"👤 User: <code>{call.from_user.id}</code>",
            f"📦 Product: {esc(prod_name)}",
            f"⭐ Rating: {score} Star",
        ]
        await send_to_owner_and_admins("\n".join(rate_lines))


@router.callback_query(F.data.startswith("get_otp_"))
async def fetch_otp(call: CallbackQuery):
    stock_id = int(call.data.split("_")[2])
    stock = stock_col.find_one({"id": stock_id})
    if not stock:
        return await call.message.answer(
            with_support_footer("❌ Account record not found.")
        )
    await call.answer("⏳ Checking latest OTP...")
    otp = await fetch_otp_from_tgshark(stock["phone"])
    if otp:
        product = products_col.find_one({"id": stock.get("product_id")}) or {
            "country": "INDIA",
            "category": "Server",
        }
        has_2fa = bool(stock.get("password_2fa"))
        await broadcast_purchase_log(
            product, stock["phone"], otp_code=str(otp), has_2fa=has_2fa
        )
        resp = f"🔑 <b>Latest OTP:</b> <code>{esc(otp)}</code>\n"
        if has_2fa:
            resp += f"🔐 <b>2FA Password:</b> <code>{esc(stock['password_2fa'])}</code>"
        await call.message.answer(resp)
    else:
        await call.message.answer(
            with_support_footer(
                "❌ OTP not received yet. Please wait a few seconds and try again."
            )
        )


@router.callback_query(F.data == "user_history")
async def user_history(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    txs = list(
        transactions_col.find({"user_id": call.from_user.id})
        .sort("date", -1)
        .limit(10)
    )
    if not txs:
        return await call.message.answer("📜 No transactions found.")
    lines = ["📜 <b>Last 10 Transactions</b>", ""]
    for t in txs:
        dt_obj = parse_dt(t.get("date")) or utc_now()
        dt = dt_obj.strftime("%m-%d %H:%M")
        lines.append(
            f"<code>{dt}</code> | {esc(t['type'])} | ₹{float(t['amount']):.2f} | {esc(t['status'])}"
        )
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "user_support")
async def support_start(call: CallbackQuery, state: FSMContext):
    if not await enforce_live_force_join_callback(call):
        return
    await call.message.answer(
        f"📩 <b>Support Ticket</b>\n\n"
        "Describe your issue or question below. Admin will reply shortly.\n\n"
        f"{SUPPORT_OWNER_LINE}"
    )
    await state.set_state(UserSupportStates.waiting_message)


@router.message(UserSupportStates.waiting_message)
async def support_send(message: Message, state: FSMContext):
    await state.clear()
    ticket_id = random.randint(1000, 9999)
    sup_lines = [
        f"🎫 <b>New Support Ticket #{ticket_id}</b>",
        "",
        f"👤 User: {esc(message.from_user.first_name)} (<code>{message.from_user.id}</code>)",
        f"📝 Message: {esc(message.text)}",
    ]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💬 Reply",
                    callback_data=f"reply_ticket_{message.from_user.id}",
                )
            ]
        ]
    )
    await send_to_owner_and_admins("\n".join(sup_lines), reply_markup=kb)
    await message.answer(
        f"✅ Ticket #{ticket_id} submitted! Admin will reply soon.\n\n{SUPPORT_OWNER_LINE}"
    )


@router.callback_query(F.data.startswith("reply_ticket_"))
async def admin_reply_ticket(call: CallbackQuery, state: FSMContext):
    await state.update_data(reply_to=int(call.data.split("_")[2]))
    await call.message.answer("✍️ Write your reply to the user:")
    await state.set_state(AdminStates.reply_ticket)


@router.message(AdminStates.reply_ticket)
async def send_ticket_reply(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        await bot.send_message(
            data["reply_to"], f"📩 <b>Support Reply:</b>\n\n{esc(message.text)}"
        )
        await message.answer("✅ Reply sent!")
    except Exception as e:
        await message.answer(f"❌ Error: {esc(e)}")
    await state.clear()


@router.callback_query(F.data.startswith("wishlist_add_"))
async def add_to_wishlist(call: CallbackQuery):
    prod_id = call.data.split("_")[2]
    user = get_user(call.from_user.id, call.from_user)
    wl = [x for x in (user.get("wishlist") or "").split(",") if x]
    if prod_id not in wl:
        wl.append(prod_id)
        users_col.update_one(
            {"id": user["id"]}, {"$set": {"wishlist": ",".join(wl)}}
        )
        await call.answer("⭐ Added to wishlist!", show_alert=True)
    else:
        await call.answer("Already in your wishlist!", show_alert=True)


@router.callback_query(F.data == "user_wishlist")
async def show_wishlist(call: CallbackQuery):
    if not await enforce_live_force_join_callback(call):
        return
    user = get_user(call.from_user.id, call.from_user)
    if not user.get("wishlist"):
        return await call.message.answer("⭐ Your wishlist is empty.")
    lines = ["⭐ <b>Your Wishlist</b>", ""]
    for pid in user["wishlist"].split(","):
        if pid.isdigit():
            p = products_col.find_one({"id": int(pid)})
            if p:
                lines.append(f"📦 {esc(p['name'])} - ₹{_get_prod_price(p):.2f}")
    await call.message.answer("\n".join(lines))


# ═══════════════ ADMIN HANDLERS ═══════════════
@router.callback_query(F.data == "admin_back")
async def admin_back(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.answer(
        f"{p_emoji(EMOJI_CROWN, '👑')} <b>AAYU ACCOUNT STORE — Admin Panel</b> {p_emoji(EMOJI_CROWN, '👑')}",
        reply_markup=admin_panel_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "admin_stats")
async def admin_stats(call: CallbackQuery):
    total_users = users_col.count_documents({})
    active_dm_users = users_col.count_documents({"dm_active": {"$ne": False}})
    total_servers = servers_col.count_documents({})
    bal_agg = list(
        users_col.aggregate(
            [{"$group": {"_id": None, "total": {"$sum": "$balance"}}}]
        )
    )
    total_balance = float(bal_agg[0]["total"]) if bal_agg else 0.0
    total_sold = stock_col.count_documents({"status": "Sold"})
    pending_topups = topup_reqs_col.count_documents({"status": "Pending"})
    pending_wd = withdraw_reqs_col.count_documents({"status": "Pending"})
    stat_lines = [
        "📊 <b>Bot Statistics</b>",
        "",
        f"👥 Total Users: <code>{total_users}</code>",
        f"💬 Active DM Users: <code>{active_dm_users}</code>",
        f"🖥️ Total Servers: <code>{total_servers}</code>",
        f"💰 Balance in System: <code>₹{total_balance:.2f}</code>",
        f"📦 Accounts Sold: <code>{total_sold}</code>",
        f"⏳ Pending Top-ups: <code>{pending_topups}</code>",
        f"⏳ Pending Withdrawals: <code>{pending_wd}</code>",
    ]
    await call.message.answer("\n".join(stat_lines))


# --- LOGS CHANNEL & LOGS GC MANAGER ---
@router.callback_query(F.data == "admin_logs_setup")
async def admin_logs_setup(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    logs_ch = get_setting("logs_channel_id") or "Not Set"
    logs_gc = get_setting("logs_group_id") or "Not Set"
    text = (
        "📜 <b>Logs Channel & Logs GC Manager</b>\n\n"
        f"📢 <b>Purchase Logs Channel:</b> <code>{esc(logs_ch)}</code>\n"
        f"👥 <b>Activity & Purchase Logs GC:</b> <code>{esc(logs_gc)}</code>\n\n"
        "• Purchase logs are sent to both Channel and GC.\n"
        "• Admin activity logs are sent to Logs GC."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📢 Set Logs Channel", callback_data="set_logs_ch_btn"
                ),
                InlineKeyboardButton(
                    text="👥 Set Logs GC", callback_data="set_logs_gc_btn"
                ),
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")],
        ]
    )
    await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "set_logs_ch_btn")
async def set_logs_ch_btn(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.set_logs_channel)
    await call.message.answer(
        "📢 <b>Send Logs Channel ID or @username</b>\n"
        "Example: <code>-1001234567890</code> or <code>@YourLogsChannel</code>"
    )
    await call.answer()


@router.message(AdminStates.set_logs_channel)
async def save_logs_channel(message: Message, state: FSMContext):
    val = (message.text or "").strip()
    if not val:
        return await message.answer(
            "❌ Cannot be empty. Send Channel ID or <code>@username</code>:"
        )
    set_setting("logs_channel_id", val)
    await state.clear()
    await send_activity_to_logs_gc(
        "Logs Channel Configured",
        [f"📢 <b>Logs Channel:</b> <code>{esc(val)}</code>"],
        actor_id=message.from_user.id,
    )
    await message.answer(f"✅ Logs Channel set to: <code>{esc(val)}</code>")


@router.callback_query(F.data == "set_logs_gc_btn")
async def set_logs_gc_btn(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.set_logs_group)
    await call.message.answer(
        "👥 <b>Send Logs Group (GC) ID or @username</b>\n"
        "Example: <code>-1009876543210</code> or <code>@YourLogsGroup</code>"
    )
    await call.answer()


@router.message(AdminStates.set_logs_group)
async def save_logs_group(message: Message, state: FSMContext):
    val = (message.text or "").strip()
    if not val:
        return await message.answer(
            "❌ Cannot be empty. Send Group ID or <code>@username</code>:"
        )
    set_setting("logs_group_id", val)
    await state.clear()
    await send_activity_to_logs_gc(
        "Logs GC Connected",
        [
            f"👥 <b>Logs GC Target:</b> <code>{esc(val)}</code>",
            "✨ All activity & purchase logs active!",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer(f"✅ Logs GC set to: <code>{esc(val)}</code>")


# --- ADD STOCK (SERVER -> COUNTRY -> TITLE -> PHONE LOGIN OR SESSION ZIP FILE) ---
@router.callback_query(F.data == "admin_add_stock")
async def add_stock_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    servers = get_all_servers()
    if not servers:
        return await call.message.answer(
            "❌ No servers found. Create a server first using <b>➕ Add Server</b>.",
            reply_markup=admin_panel_kb(),
        )

    kb = []
    for s in servers:
        kb.append([
            InlineKeyboardButton(
                text=f"🖥️ {s['name']}", callback_data=f"st_srv_{s['id']}"
            )
        ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")])
    await call.message.answer(
        "🖥️ <b>Select Server to Add Stock:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )
    await call.answer()


@router.callback_query(F.data.startswith("st_srv_"))
async def st_select_server(call: CallbackQuery, state: FSMContext):
    srv_id = int(call.data.split("_")[2])
    srv = servers_col.find_one({"id": srv_id})
    if not srv:
        return await call.answer("❌ Server not found.", show_alert=True)
    cat_name = srv["name"]
    cat_prods = list(products_col.find({"category": cat_name}))
    await state.update_data(st_category=cat_name, st_cat_prods=cat_prods)
    kb = []
    for p in cat_prods:
        c_name = p.get("country") or "Unknown"
        p_inr = _get_prod_price(p)
        kb.append([
            InlineKeyboardButton(
                text=f"🌍 {c_name} (₹{p_inr:.2f})",
                callback_data=f"st_prod_{p['id']}",
            )
        ])
    kb.append([
        InlineKeyboardButton(
            text="➕ Add Country (Code / Name)", callback_data="st_add_country"
        )
    ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")])
    await call.message.answer(
        f"🖥️ <b>Server:</b> <code>{esc(cat_name)}</code>\n"
        "Select an existing country or add a new country (e.g., <code>India</code> or <code>IN</code>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )
    await call.answer()


@router.callback_query(F.data == "st_add_country")
async def st_add_country_prompt(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "Enter Country Name or Code (e.g., <code>India</code> or <code>IN</code>):"
    )
    await state.set_state(AdminStates.add_stock_new_country)
    await call.answer()


@router.message(AdminStates.add_stock_new_country)
async def st_add_country_save(message: Message, state: FSMContext):
    raw_country = (message.text or "").strip()
    if not raw_country:
        return await message.answer("❌ Country name or code cannot be empty.")
    code_upper = raw_country.upper()
    default_price = PRICE_GUIDE.get(code_upper, 25.0)
    await state.update_data(
        st_country=raw_country, st_default_price=default_price
    )
    await message.answer(
        f"Enter Price in INR for <b>{esc(raw_country)}</b> (Suggested: <code>₹{default_price:.2f}</code>):"
    )
    await state.set_state(AdminStates.add_stock_new_country_price)


@router.message(AdminStates.add_stock_new_country_price)
async def st_country_price_save(message: Message, state: FSMContext):
    try:
        price_inr = float((message.text or "").strip())
        if price_inr <= 0:
            return await message.answer("❌ Price must be greater than 0.")
    except Exception:
        return await message.answer("❌ Invalid price.")

    data = await state.get_data()
    cat_name = data.get("st_category") or "Server"
    country_name = data.get("st_country") or "Unknown"
    prod_id = get_next_id("products")
    products_col.insert_one({
        "id": prod_id,
        "name": f"{country_name} Account",
        "category": cat_name,
        "country": country_name,
        "price_inr": price_inr,
        "description": f"{cat_name} - {country_name}",
    })
    await state.update_data(product_id=prod_id, st_country=country_name)
    await _ask_stock_login_method(message, state, country_name, price_inr)


@router.callback_query(F.data.startswith("st_prod_"))
async def st_select_existing_country(call: CallbackQuery, state: FSMContext):
    prod_id = int(call.data.split("_")[2])
    prod = products_col.find_one({"id": prod_id})
    if not prod:
        return await call.answer("❌ Country not found.", show_alert=True)
    price = _get_prod_price(prod)
    country_name = prod.get("country") or "Unknown"
    await state.update_data(product_id=prod_id, st_country=country_name)
    await _ask_stock_login_method(call.message, state, country_name, price)
    await call.answer()


async def _ask_stock_login_method(
    message: Message, state: FSMContext, country_name: str, price_inr: float
):
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📱 Login via Phone Number",
                    callback_data="st_method_phone",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📦 Upload Session ZIP File",
                    callback_data="st_method_zip",
                )
            ],
        ]
    )
    await message.answer(
        f"🌍 <b>{esc(country_name)}</b> — Price: <code>₹{price_inr:.2f}</code>\n\n"
        "Choose how you want to add accounts:",
        reply_markup=kb,
    )


@router.callback_query(F.data == "st_method_phone")
async def st_method_phone_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.add_stock_title)
    await call.message.answer(
        "Enter a <b>Title</b> above the account (e.g., <code>Fresh Account</code>):"
    )
    await call.answer()


@router.callback_query(F.data == "st_method_zip")
async def st_method_zip_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.add_stock_zip_file)
    await call.message.answer(
        "📦 <b>Upload Session ZIP File</b>\n\n"
        "Send a <code>.zip</code> file containing Telethon/Pyrogram <code>.session</code> files or string session files."
    )
    await call.answer()


@router.message(AdminStates.add_stock_zip_file, F.document)
async def st_process_zip_upload(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    fname = (message.document.file_name or "").lower()
    if not fname.endswith(".zip"):
        return await message.answer("❌ Please send a valid <code>.zip</code> file.")

    file = await bot.get_file(message.document.file_id)
    downloaded = await bot.download_file(file.file_path)
    zip_bytes = downloaded.read()

    data = await state.get_data()
    prod_id = int(data["product_id"])
    srv_name = data.get("st_category") or "Server"
    country_name = data.get("st_country") or "Unknown"

    try:
        parsed_sessions = extract_sessions_from_zip_bytes(zip_bytes)
    except Exception as e:
        return await message.answer(
            with_support_footer(f"❌ Failed to read ZIP file: <code>{esc(e)}</code>")
        )

    if not parsed_sessions:
        return await message.answer(
            with_support_footer(
                "❌ No valid Telethon/Pyrogram sessions found inside the ZIP file."
            )
        )

    added_count = 0
    for item in parsed_sessions:
        stock_col.insert_one({
            "id": get_next_id("stock_accounts"),
            "product_id": prod_id,
            "category": srv_name,
            "country": country_name,
            "title": item.get("title") or f"{country_name} Account",
            "phone": item.get("phone") or "Unknown",
            "session_string": item["session_string"],
            "password_2fa": None,
            "status": "Available",
        })
        added_count += 1

    await state.clear()
    await send_activity_to_logs_gc(
        "Session ZIP Accounts Added",
        [
            f"🖥️ <b>Server:</b> <code>{esc(srv_name)}</code>",
            f"🌍 <b>Country:</b> <code>{esc(country_name)}</code>",
            f"📦 <b>Accounts Added:</b> <code>{added_count}</code>",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer(
        f"✅ <b>Session ZIP Processed!</b>\n\n"
        f"• Server: <b>{esc(srv_name)}</b>\n"
        f"• Country: <b>{esc(country_name)}</b>\n"
        f"• Accounts Added: <b>{added_count}</b>",
        reply_markup=admin_panel_kb(),
    )


@router.message(AdminStates.add_stock_zip_file)
async def st_zip_invalid_input(message: Message):
    await message.answer("❌ Please send a <code>.zip</code> file.")


@router.message(AdminStates.add_stock_title)
async def add_stock_title_save(message: Message, state: FSMContext):
    acc_title = (message.text or "").strip()
    if not acc_title:
        return await message.answer("❌ Title cannot be empty.")
    await state.update_data(stock_title=acc_title)
    await message.answer("Enter Phone Number (with country code):")
    await state.set_state(AdminStates.add_stock_phone)


@router.message(AdminStates.add_stock_phone)
async def add_stock_send_otp(message: Message, state: FSMContext):
    phone = message.text
    await state.update_data(phone=phone)
    await message.answer("⏳ Sending OTP...")
    try:
        client, phone_code_hash = await start_telethon_login(
            phone, API_ID, API_HASH
        )
        await state.update_data(client=client, phone_code_hash=phone_code_hash)
        await message.answer("Enter OTP:")
        await state.set_state(AdminStates.add_stock_otp)
    except Exception as e:
        await message.answer(with_support_footer(f"❌ Error: {esc(e)}"))
        await state.clear()


@router.message(AdminStates.add_stock_otp)
async def add_stock_verify_otp(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        session = await verify_telethon_otp(
            data["client"], data["phone"], message.text, data["phone_code_hash"]
        )
        title_val = data.get("stock_title") or "Account"
        stock_col.insert_one({
            "id": get_next_id("stock_accounts"),
            "product_id": data["product_id"],
            "category": data.get("st_category") or "Server",
            "country": data.get("st_country") or "Unknown",
            "title": title_val,
            "phone": data["phone"],
            "session_string": session,
            "password_2fa": None,
            "status": "Available",
        })
        await send_activity_to_logs_gc(
            "Stock Account Added",
            [
                f"🏷️ <b>Title:</b> <code>{esc(title_val)}</code>",
                f"🖥️ <b>Server:</b> <code>{esc(data.get('st_category') or 'Server')}</code>",
                f"🌍 <b>Country:</b> <code>{esc(data.get('st_country') or 'Unknown')}</code>",
                f"📱 <b>Number:</b> <code>{esc(mask_phone_number(data['phone']))}</code>",
            ],
            actor_id=message.from_user.id,
        )
        await message.answer("✅ Stock added!")
        await state.clear()
        await data["client"].disconnect()
    except errors.SessionPasswordNeededError:
        await message.answer("🔐 Enter 2FA Password:")
        await state.set_state(AdminStates.add_stock_2fa)
    except Exception as e:
        await message.answer(with_support_footer(f"❌ Error: {esc(e)}"))


@router.message(AdminStates.add_stock_2fa)
async def add_stock_verify_2fa(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        session = await verify_telethon_2fa(data["client"], message.text)
        title_val = data.get("stock_title") or "Account"
        stock_col.insert_one({
            "id": get_next_id("stock_accounts"),
            "product_id": data["product_id"],
            "category": data.get("st_category") or "Server",
            "country": data.get("st_country") or "Unknown",
            "title": title_val,
            "phone": data["phone"],
            "session_string": session,
            "password_2fa": message.text,
            "status": "Available",
        })
        await send_activity_to_logs_gc(
            "Stock Account Added (2FA)",
            [
                f"🏷️ <b>Title:</b> <code>{esc(title_val)}</code>",
                f"🖥️ <b>Server:</b> <code>{esc(data.get('st_category') or 'Server')}</code>",
                f"🌍 <b>Country:</b> <code>{esc(data.get('st_country') or 'Unknown')}</code>",
                f"📱 <b>Number:</b> <code>{esc(mask_phone_number(data['phone']))}</code>",
            ],
            actor_id=message.from_user.id,
        )
        await message.answer("✅ Stock with 2FA added!")
        await state.clear()
        await data["client"].disconnect()
    except Exception as e:
        await message.answer(with_support_footer(f"❌ Error: {esc(e)}"))


# --- BULK STOCK UPLOAD ---
@router.callback_query(F.data == "admin_bulk_stock")
async def bulk_stock_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "📁 <b>Bulk Stock Upload</b>\n\n"
        "Send a <code>.txt</code> file with one entry per line in this format:\n"
        "<code>phone,session_string,2fa_password,title</code>"
    )
    await state.set_state(AdminStates.bulk_upload)


@router.message(AdminStates.bulk_upload, F.document)
async def process_bulk_upload(message: Message, state: FSMContext):
    if not message.document.file_name.endswith(".txt"):
        return await message.answer("❌ Only .txt files are allowed!")
    file = await bot.get_file(message.document.file_id)
    downloaded = await bot.download_file(file.file_path)
    content = downloaded.read().decode("utf-8")
    added = 0
    failed = 0
    for line in content.strip().split("\n"):
        parts = line.split(",")
        if len(parts) >= 2:
            phone = parts[0].strip()
            session = parts[1].strip()
            two_fa = (
                parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
            )
            title_val = (
                parts[3].strip()
                if len(parts) > 3 and parts[3].strip()
                else "Account"
            )
            stock_col.insert_one({
                "id": get_next_id("stock_accounts"),
                "product_id": 1,
                "title": title_val,
                "phone": phone,
                "session_string": session,
                "password_2fa": two_fa,
                "status": "Available",
            })
            added += 1
        else:
            failed += 1
    await send_activity_to_logs_gc(
        "Bulk Stock Uploaded",
        [
            f"➕ <b>Added:</b> <code>{added}</code>",
            f"❌ <b>Failed:</b> <code>{failed}</code>",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer(
        f"✅ <b>Bulk Upload Complete!</b>\n\n➕ Added: {added}\n❌ Failed: {failed}"
    )
    await state.clear()


# --- MANAGE STOCK ---
@router.callback_query(F.data == "admin_manage_stock")
async def manage_stock_list(call: CallbackQuery):
    prods = list(products_col.find({}))
    kb = []
    for p in prods:
        cnt = stock_col.count_documents(
            {"product_id": p["id"], "status": "Available"}
        )
        srv_lbl = _get_prod_server_name(p)
        kb.append([
            InlineKeyboardButton(
                text=f"{srv_lbl} • {p['country']} ({cnt} in stock)",
                callback_data=f"mng_stock_{p['id']}",
            )
        ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_back")])
    await call.message.answer(
        "Select account group to view stock:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


@router.callback_query(F.data.startswith("mng_stock_"))
async def view_stock(call: CallbackQuery):
    pid = int(call.data.split("_")[2])
    stocks = list(
        stock_col.find({"product_id": pid, "status": "Available"}).limit(10)
    )
    if not stocks:
        return await call.message.answer("❌ No stock.")
    kb = [
        [
            InlineKeyboardButton(
                text=f"🗑️ {s['phone']}", callback_data=f"del_stock_{s['id']}"
            )
        ]
        for s in stocks
    ]
    kb.append([
        InlineKeyboardButton(text="🔙 Back", callback_data="admin_manage_stock")
    ])
    await call.message.answer(
        "Click to delete:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


@router.callback_query(F.data.startswith("del_stock_"))
async def del_stock(call: CallbackQuery):
    sid = int(call.data.split("_")[2])
    st = stock_col.find_one({"id": sid})
    stock_col.delete_one({"id": sid})
    await send_activity_to_logs_gc(
        "Stock Item Deleted",
        [
            f"🗑️ <b>Number:</b> <code>{esc(mask_phone_number(st.get('phone')) if st else sid)}</code>"
        ],
        actor_id=call.from_user.id,
    )
    await call.message.answer("🗑️ Stock deleted!")


# --- MANAGE USERS (INR) ---
@router.callback_query(F.data == "admin_manage_users")
async def manage_users_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Enter User's Telegram ID:")
    await state.set_state(AdminStates.target_user)


@router.message(AdminStates.target_user)
async def show_user_profile(message: Message, state: FSMContext):
    try:
        uid = int(message.text)
    except Exception:
        return await message.answer("❌ Invalid ID.")
    user = get_user(uid)
    await state.update_data(target_uid=uid)
    usr_lines = [
        "👤 <b>User Profile</b>",
        f"ID: <code>{user['id']}</code>",
        f"Balance: <code>₹{float(user.get('balance', 0.0)):.2f}</code>",
        f"Banned: <code>{user.get('is_banned', False)}</code>",
    ]
    kb = [
        [
            InlineKeyboardButton(text="➕ Add Balance", callback_data="usr_add_bal"),
            InlineKeyboardButton(
                text="➖ Deduct Balance", callback_data="usr_ded_bal"
            ),
        ],
        [
            InlineKeyboardButton(text="🚫 Ban", callback_data="usr_ban"),
            InlineKeyboardButton(text="✅ Unban", callback_data="usr_unban"),
        ],
        [InlineKeyboardButton(text="🔙 Back", callback_data="admin_back")],
    ]
    await message.answer(
        "\n".join(usr_lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
    )


@router.callback_query(F.data == "usr_ban")
async def ban_user(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    uid = data["target_uid"]
    users_col.update_one({"id": uid}, {"$set": {"is_banned": True}})
    await send_activity_to_logs_gc(
        "User Banned",
        [f"🚫 <b>User ID:</b> <code>{uid}</code>"],
        actor_id=call.from_user.id,
    )
    await call.message.answer("🚫 User Banned!")
    await bot.send_message(uid, with_support_footer("🚫 You have been banned."))


@router.callback_query(F.data == "usr_unban")
async def unban_user(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    uid = data["target_uid"]
    users_col.update_one({"id": uid}, {"$set": {"is_banned": False}})
    await send_activity_to_logs_gc(
        "User Unbanned",
        [f"✅ <b>User ID:</b> <code>{uid}</code>"],
        actor_id=call.from_user.id,
    )
    await call.message.answer("✅ User Unbanned!")
    await bot.send_message(uid, "✅ You have been unbanned.")


@router.callback_query(F.data == "usr_add_bal")
async def add_bal_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Enter amount in INR to ADD:")
    await state.set_state(AdminStates.add_balance)


@router.message(AdminStates.add_balance)
async def save_add_bal(message: Message, state: FSMContext):
    data = await state.get_data()
    uid = data["target_uid"]
    get_user(uid)
    try:
        amt = float((message.text or "").strip())
        users_col.update_one({"id": uid}, {"$inc": {"balance": amt}})
        log_transaction(uid, "Admin Add", amt)
        await send_activity_to_logs_gc(
            "User Balance Added",
            [
                f"👤 <b>User ID:</b> <code>{uid}</code>",
                f"➕ <b>Amount:</b> <code>₹{amt:.2f}</code>",
            ],
            actor_id=message.from_user.id,
        )
        await message.answer(f"✅ Added ₹{amt:.2f}.")
        await bot.send_message(
            uid, f"🎁 Admin added ₹{amt:.2f} to your balance!"
        )
    except Exception:
        await message.answer("❌ Invalid amount.")
    await state.clear()


@router.callback_query(F.data == "usr_ded_bal")
async def ded_bal_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Enter amount in INR to DEDUCT:")
    await state.set_state(AdminStates.deduct_balance)


@router.message(AdminStates.deduct_balance)
async def save_ded_bal(message: Message, state: FSMContext):
    data = await state.get_data()
    uid = data["target_uid"]
    user = get_user(uid)
    try:
        amt = float((message.text or "").strip())
        new_bal = max(0.0, float(user.get("balance", 0.0)) - amt)
        users_col.update_one({"id": uid}, {"$set": {"balance": new_bal}})
        log_transaction(uid, "Admin Deduct", -amt)
        await send_activity_to_logs_gc(
            "User Balance Deducted",
            [
                f"👤 <b>User ID:</b> <code>{uid}</code>",
                f"➖ <b>Amount:</b> <code>₹{amt:.2f}</code>",
            ],
            actor_id=message.from_user.id,
        )
        await message.answer(f"✅ Deducted ₹{amt:.2f}.")
    except Exception:
        await message.answer("❌ Invalid amount.")
    await state.clear()


@router.callback_query(F.data.startswith("topup_appr_"))
async def approve_topup(call: CallbackQuery):
    req_id = int(call.data.split("_")[2])
    req = topup_reqs_col.find_one({"id": req_id})
    if req and req.get("status") == "Pending":
        amount_inr = float(req.get("amount_inr") or 0.0)
        topup_reqs_col.update_one(
            {"id": req_id}, {"$set": {"status": "Approved"}}
        )
        get_user(req["user_id"])
        users_col.update_one(
            {"id": req["user_id"]}, {"$inc": {"balance": amount_inr}}
        )
        log_transaction(req["user_id"], "TopUp", amount_inr)
        await send_activity_to_logs_gc(
            "Payment Approved",
            [
                f"👤 <b>User ID:</b> <code>{req['user_id']}</code>",
                f"💵 <b>Amount:</b> <code>₹{amount_inr:.2f}</code>",
                f"🧾 <b>UTR:</b> <code>{esc(req.get('utr') or 'N/A')}</code>",
            ],
            actor_id=call.from_user.id,
        )
        try:
            await call.message.edit_text(f"✅ Approved! Added ₹{amount_inr:.2f}.")
        except Exception:
            await call.message.answer(f"✅ Approved! Added ₹{amount_inr:.2f}.")
        await bot.send_message(
            req["user_id"],
            f"🎉 Top-up approved! ₹{amount_inr:.2f} added.",
        )


@router.callback_query(F.data.startswith("topup_rej_"))
async def reject_topup(call: CallbackQuery):
    req_id = int(call.data.split("_")[2])
    req = topup_reqs_col.find_one({"id": req_id})
    if req:
        topup_reqs_col.update_one(
            {"id": req_id}, {"$set": {"status": "Rejected"}}
        )
        await send_activity_to_logs_gc(
            "Payment Rejected",
            [
                f"👤 <b>User ID:</b> <code>{req['user_id']}</code>",
                f"💵 <b>Amount:</b> <code>₹{float(req.get('amount_inr') or 0.0):.2f}</code>",
            ],
            actor_id=call.from_user.id,
        )
        try:
            await call.message.edit_text("❌ Rejected.")
        except Exception:
            await call.message.answer("❌ Rejected.")
        await bot.send_message(
            req["user_id"], with_support_footer("😔 Top-up rejected.")
        )


@router.callback_query(F.data.startswith("wd_appr_"))
async def approve_wd(call: CallbackQuery):
    req_id = int(call.data.split("_")[2])
    req = withdraw_reqs_col.find_one({"id": req_id})
    if req and req.get("status") == "Pending":
        amt_inr = float(req.get("amount_inr") or req.get("amount_usd") or 0.0)
        withdraw_reqs_col.update_one(
            {"id": req_id}, {"$set": {"status": "Approved"}}
        )
        get_user(req["user_id"])
        users_col.update_one(
            {"id": req["user_id"]}, {"$inc": {"balance": -amt_inr}}
        )
        log_transaction(req["user_id"], "Withdraw", -amt_inr)
        await send_activity_to_logs_gc(
            "Withdrawal Approved",
            [
                f"👤 <b>User ID:</b> <code>{req['user_id']}</code>",
                f"💸 <b>Amount:</b> <code>₹{amt_inr:.2f}</code>",
            ],
            actor_id=call.from_user.id,
        )
        await call.message.edit_text("✅ Withdrawal Approved.")
        await bot.send_message(
            req["user_id"],
            (
                f"✅ Withdrawal of ₹{amt_inr:.2f} approved! "
                "Admin will pay to your UPI soon."
            ),
        )


@router.callback_query(F.data.startswith("wd_rej_"))
async def reject_wd(call: CallbackQuery):
    req_id = int(call.data.split("_")[2])
    req = withdraw_reqs_col.find_one({"id": req_id})
    if req and req.get("status") == "Pending":
        withdraw_reqs_col.update_one(
            {"id": req_id}, {"$set": {"status": "Rejected"}}
        )
        await send_activity_to_logs_gc(
            "Withdrawal Rejected",
            [
                f"👤 <b>User ID:</b> <code>{req['user_id']}</code>",
                f"📋 <b>Req ID:</b> <code>#{req_id}</code>",
            ],
            actor_id=call.from_user.id,
        )
        await call.message.edit_text("❌ Withdrawal Rejected.")
        await bot.send_message(
            req["user_id"],
            with_support_footer("😔 Your withdrawal was rejected."),
        )


# --- SET UPI ID (SHOW PREVIOUS + OPTION TO ADD NEW) ---
@router.callback_query(F.data == "admin_set_upi")
async def set_upi_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    cur_upi = get_setting("upi_id")
    msg = (
        f"💳 <b>Saved UPI ID:</b> <code>{esc(cur_upi)}</code>\n\nClick below to add a new UPI ID:"
        if cur_upi
        else "💳 <b>Saved UPI ID:</b> <code>Not set</code>\n\nClick below to add a new UPI ID:"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Add New UPI ID", callback_data="admin_new_upi_input"
                )
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")],
        ]
    )
    await call.message.answer(msg, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "admin_new_upi_input")
async def new_upi_input(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Enter new UPI ID:")
    await state.set_state(AdminStates.set_upi_id)
    await call.answer()


@router.message(AdminStates.set_upi_id)
async def save_upi(message: Message, state: FSMContext):
    upi_val = (message.text or "").strip()
    set_setting("upi_id", upi_val)
    await send_activity_to_logs_gc(
        "UPI ID Updated",
        [f"💳 <b>New UPI:</b> <code>{esc(upi_val)}</code>"],
        actor_id=message.from_user.id,
    )
    await message.answer("✅ UPI ID Updated!")
    await state.clear()


# --- SET QR CODE (SHOW PREVIOUS IMAGE + OPTION TO ADD NEW) ---
@router.callback_query(F.data == "admin_set_qr")
async def set_qr_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    cur_qr = get_setting("qr_code")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Add New QR Code", callback_data="admin_new_qr_input"
                )
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")],
        ]
    )
    if cur_qr:
        await call.message.answer_photo(
            photo=cur_qr,
            caption="🖼️ <b>Saved QR Code</b>\n\nClick below to add a new QR Code:",
            reply_markup=kb,
        )
    else:
        await call.message.answer(
            "🖼️ <b>Saved QR Code:</b> <code>Not set</code>\n\nClick below to add a new QR Code:",
            reply_markup=kb,
        )
    await call.answer()


@router.callback_query(F.data == "admin_new_qr_input")
async def new_qr_input(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Send the QR Code Image:")
    await state.set_state(AdminStates.set_qr_code)
    await call.answer()


@router.message(AdminStates.set_qr_code, F.photo)
async def save_qr(message: Message, state: FSMContext):
    set_setting("qr_code", message.photo[-1].file_id)
    await send_activity_to_logs_gc(
        "QR Code Updated",
        ["🖼️ <b>Status:</b> <code>New QR Code Saved</code>"],
        actor_id=message.from_user.id,
    )
    await message.answer("✅ QR Code Updated!")
    await state.clear()


# --- WELCOME MEDIA SETTER (MP4 VIDEO OR PHOTO) ---
@router.callback_query(F.data == "admin_welcome_media")
async def admin_welcome_media_menu(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()

    media_type = get_setting("welcome_media_type")
    media_file_id = get_setting("welcome_media_file_id")
    status_str = (
        f"<code>{esc(media_type.upper())}</code>"
        if (media_type and media_file_id)
        else "<code>None (Text Only)</code>"
    )

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎬 Set MP4 Video / Photo",
                    callback_data="welcome_media_upload",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗑️ Remove Media (Text Only)",
                    callback_data="welcome_media_clear",
                )
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")],
        ]
    )

    intro_text = (
        "🎬 <b>Welcome Message Media Settings</b>\n\n"
        f"• Current Media: {status_str}\n"
        "• Send an <b>MP4 Video</b> or <b>Photo</b> to show with the welcome message.\n"
        "• Developer credit (<code>@Kya_Karoge_Jaanke_Laadle</code>) and No Refund rule remain active."
    )

    if media_type == "video" and media_file_id:
        await call.message.answer_video(
            video=media_file_id,
            caption=intro_text,
            reply_markup=kb,
        )
    elif media_type == "photo" and media_file_id:
        await call.message.answer_photo(
            photo=media_file_id,
            caption=intro_text,
            reply_markup=kb,
        )
    else:
        await call.message.answer(intro_text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "welcome_media_upload")
async def welcome_media_upload_prompt(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.set_state(AdminStates.set_welcome_media)
    await call.message.answer(
        "🎬 <b>Send Your Welcome MP4 Video or Photo Now</b>\n\n"
        "Send an <b>MP4 video</b> or <b>photo</b> to set it as the welcome screen media."
    )
    await call.answer()


@router.message(AdminStates.set_welcome_media, F.video)
async def save_welcome_video(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    file_id = message.video.file_id
    set_setting("welcome_media_type", "video")
    set_setting("welcome_media_file_id", file_id)
    await state.clear()

    await send_activity_to_logs_gc(
        "Welcome MP4 Video Updated",
        [
            "🎬 <b>Type:</b> <code>MP4 VIDEO</code>",
            "✅ <b>Welcome Screen:</b> <code>Active</code>",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer_video(
        video=file_id,
        caption="✅ <b>Welcome MP4 Video Saved!</b> It will now appear with <code>/start</code>.",
    )


@router.message(AdminStates.set_welcome_media, F.photo)
async def save_welcome_photo(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    file_id = message.photo[-1].file_id
    set_setting("welcome_media_type", "photo")
    set_setting("welcome_media_file_id", file_id)
    await state.clear()

    await send_activity_to_logs_gc(
        "Welcome Photo Updated",
        [
            "🖼️ <b>Type:</b> <code>PHOTO</code>",
            "✅ <b>Welcome Screen:</b> <code>Active</code>",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer_photo(
        photo=file_id,
        caption="✅ <b>Welcome Photo Saved!</b> It will now appear with <code>/start</code>.",
    )


@router.message(AdminStates.set_welcome_media)
async def invalid_welcome_media(message: Message):
    await message.answer("❌ Send a valid <b>MP4 Video</b> or <b>Photo</b>.")


@router.callback_query(F.data == "welcome_media_clear")
async def clear_welcome_media(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    set_setting("welcome_media_type", None)
    set_setting("welcome_media_file_id", None)
    await state.clear()
    await send_activity_to_logs_gc(
        "Welcome Media Cleared",
        ["📝 <b>Mode:</b> <code>Text Only</code>"],
        actor_id=call.from_user.id,
    )
    await call.answer("🗑️ Welcome media removed!", show_alert=True)
    await call.message.answer(
        "✅ Welcome media removed. Bot will send text welcome message."
    )


@router.callback_query(F.data == "admin_sold_accs")
async def list_sold_accounts(call: CallbackQuery):
    accs = list(stock_col.find({"status": "Sold"}).limit(10))
    if not accs:
        return await call.message.answer("❌ No sold accounts.")
    kb = [
        [
            InlineKeyboardButton(
                text=f"📱 {a['phone']}", callback_data=f"admin_otp_{a['id']}"
            )
        ]
        for a in accs
    ]
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_back")])
    await call.message.answer(
        "Select number to fetch OTP:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


@router.callback_query(F.data.startswith("admin_otp_"))
async def admin_fetch_otp(call: CallbackQuery):
    acc = stock_col.find_one({"id": int(call.data.split("_")[2])})
    if not acc:
        return await call.message.answer("❌ Account not found.")
    await call.message.answer(
        f"⏳ Fetching OTP for <code>{esc(acc['phone'])}</code>..."
    )
    otp = await fetch_otp_from_tgshark(acc["phone"])
    if otp:
        resp = f"✅ <b>OTP:</b> <code>{esc(otp)}</code>\n"
        if acc.get("password_2fa"):
            resp += f"🔐 <b>2FA:</b> <code>{esc(acc['password_2fa'])}</code>"
        await call.message.answer(resp)
    else:
        await call.message.answer(
            with_support_footer("❌ No OTP found. Wait a bit and try again.")
        )


# --- ADD ADMIN (SHOW PAST ADMINS DETAILS + NEW OPTION) ---
@router.callback_query(F.data == "admin_add_admin")
async def add_admin_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    admin_ids = get_all_owner_and_admin_ids()
    lines = ["🛡️ <b>Current Admins List</b>", ""]
    for idx, aid in enumerate(admin_ids, 1):
        role = "Owner" if aid == ADMIN_ID else "Admin"
        name_str = f"User {aid}"
        uname_str = "N/A"
        try:
            chat_obj = await bot.get_chat(aid)
            full_name = " ".join(
                part
                for part in [
                    getattr(chat_obj, "first_name", None),
                    getattr(chat_obj, "last_name", None),
                ]
                if part
            )
            if full_name:
                name_str = full_name
            if getattr(chat_obj, "username", None):
                uname_str = f"@{chat_obj.username}"
        except Exception:
            pass
        lines.append(
            f"{idx}. <b>{esc(name_str)}</b> ({role})\n"
            f"   • User ID: <code>{aid}</code>\n"
            f"   • Username: <code>{esc(uname_str)}</code>"
        )

    lines.append("\nDo you want to add a new admin?")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ Add New Admin", callback_data="admin_new_admin_input"
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ No / Back", callback_data="admin_panel"
                )
            ],
        ]
    )
    await call.message.answer("\n".join(lines), reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "admin_new_admin_input")
async def new_admin_input(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Enter Telegram User ID to promote to Admin:")
    await state.set_state(AdminStates.add_admin_id)
    await call.answer()


@router.message(AdminStates.add_admin_id)
async def save_admin(message: Message, state: FSMContext):
    try:
        uid = int((message.text or "").strip())
        get_user(uid)
        users_col.update_one({"id": uid}, {"$set": {"is_admin": True}})
        await sync_bot_commands(bot)
        await send_activity_to_logs_gc(
            "New Admin Promoted",
            [
                f"👑 <b>New Admin ID:</b> <code>{uid}</code>",
                "🛡️ <b>Role:</b> <code>Admin</code>",
            ],
            actor_id=message.from_user.id,
        )
        await message.answer(f"✅ User <code>{uid}</code> is now Admin!")
    except Exception:
        await message.answer("❌ Invalid ID.")
    await state.clear()


@router.callback_query(F.data == "admin_contest")
async def contest_menu(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return
    contest_start = get_setting("contest_start_time")
    status = "🟢 ACTIVE" if contest_start else "🔴 INACTIVE"
    cnt_lines = [
        "🏆 <b>Referral Contest</b>",
        "",
        f"Status: {status}",
        "",
        "1. <b>Start Contest:</b> Start a new referral contest.",
        "2. <b>Leaderboard:</b> View top referrers.",
        "3. <b>End Contest:</b> End contest and list winners.",
    ]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="▶️ Start Contest", callback_data="contest_start"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📊 Leaderboard", callback_data="contest_leaderboard"
                )
            ],
            [
                InlineKeyboardButton(
                    text="⏹️ End Contest", callback_data="contest_end"
                )
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")],
        ]
    )
    await call.message.answer("\n".join(cnt_lines), reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "contest_start")
async def start_contest(call: CallbackQuery):
    set_setting("contest_start_time", utc_now().isoformat())
    await send_activity_to_logs_gc(
        "Referral Contest Started",
        ["🏆 <b>Status:</b> <code>ACTIVE</code>"],
        actor_id=call.from_user.id,
    )
    await call.answer("✅ Contest started!", show_alert=True)


@router.callback_query(F.data == "contest_end")
async def end_contest(call: CallbackQuery):
    start_time_str = get_setting("contest_start_time")
    start_time = parse_dt(start_time_str)
    if not start_time:
        return await call.answer(
            "❌ No active contest running!", show_alert=True
        )
    pipeline = [
        {
            "$match": {
                "joined_at": {"$gte": start_time},
                "referrer_id": {"$ne": None},
            }
        },
        {"$group": {"_id": "$referrer_id", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 5},
    ]
    top_referrers = list(users_col.aggregate(pipeline))
    set_setting("contest_start_time", "")
    await send_activity_to_logs_gc(
        "Referral Contest Ended",
        [f"🏅 <b>Top Referrers Found:</b> <code>{len(top_referrers)}</code>"],
        actor_id=call.from_user.id,
    )
    if not top_referrers:
        return await call.message.answer(
            "🏆 <b>Contest Ended!</b>\n\nNo referrals recorded.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🔙 Back", callback_data="admin_contest"
                        )
                    ]
                ]
            ),
        )
    win_lines = ["🏆 <b>Contest Winners (Top 5)</b> 🏆", ""]
    for i, item in enumerate(top_referrers, 1):
        uid = item["_id"]
        count = item["count"]
        user_obj = get_user(uid)
        win_lines.append(
            f"{i}. 👤 <code>{uid}</code> — <b>{count} Referrals</b> "
            f"(Balance: ₹{float(user_obj.get('balance', 0.0)):.2f})"
        )
    win_lines.append(
        "\n🎁 <b>Reward winners manually via balance management.</b>"
    )
    await call.message.answer(
        "\n".join(win_lines),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="🔙 Back", callback_data="admin_contest"
                    )
                ]
            ]
        ),
    )


@router.callback_query(F.data == "contest_leaderboard")
async def contest_leaderboard(call: CallbackQuery):
    start_time_str = get_setting("contest_start_time")
    parsed_start = parse_dt(start_time_str)
    if parsed_start:
        start_time = parsed_start
        lb_lines = ["📊 <b>Live Contest Leaderboard</b>", ""]
    else:
        start_time = datetime.min.replace(tzinfo=timezone.utc)
        lb_lines = ["📊 <b>All-Time Leaderboard</b>", ""]
    pipeline = [
        {
            "$match": {
                "joined_at": {"$gte": start_time},
                "referrer_id": {"$ne": None},
            }
        },
        {"$group": {"_id": "$referrer_id", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 10},
    ]
    top_referrers = list(users_col.aggregate(pipeline))
    if not top_referrers:
        return await call.message.answer(
            "📊 No data available.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🔙 Back", callback_data="admin_contest"
                        )
                    ]
                ]
            ),
        )
    for i, item in enumerate(top_referrers, 1):
        lb_lines.append(
            f"{i}. 👤 <code>{item['_id']}</code> — <b>{item['count']} Referrals</b>"
        )
    await call.message.answer(
        "\n".join(lb_lines),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="🔙 Back", callback_data="admin_contest"
                    )
                ]
            ]
        ),
    )


@router.callback_query()
async def unhandled_callback_fallback(call: CallbackQuery):
    await call.answer(
        with_support_footer(
            "This menu may be outdated. Send /start or try again."
        ),
        show_alert=False,
    )


# ═══════════════ HTTP SERVER (RENDER PORT DETECTION) ═══════════════
async def handle_hello(request: web.Request) -> web.Response:
    return web.Response(text="OK - Render port working")


async def handle_status(request: web.Request) -> web.Response:
    try:
        total_users = users_col.count_documents({})
        available_stock = stock_col.count_documents({"status": "Available"})
        total_servers = servers_col.count_documents({})
        db_state = "mongodb"
    except Exception:
        total_users = 0
        available_stock = 0
        total_servers = 0
        db_state = "degraded"
    return web.json_response({
        "status": "running",
        "database": db_state,
        "users": total_users,
        "servers": total_servers,
        "available_stock": available_stock,
    })


async def start_http_server():
    app = web.Application()
    app.router.add_get("/", handle_hello)
    app.router.add_get("/health", handle_hello)
    app.router.add_get("/status", handle_status)

    port = int(os.environ.get("PORT", str(HTTP_PORT)))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, HTTP_HOST, port)
    await site.start()
    print(f"HTTP server running on http://{HTTP_HOST}:{port}", flush=True)
    return runner


# ═══════════════ MAIN ═══════════════
async def main():
    logging.basicConfig(level=logging.INFO)
    runner = await start_http_server()
    try:
        ensure_mongo_indexes()
        await sync_bot_commands(bot)
        print("AAYU ACCOUNT STORE is starting...", flush=True)
        while True:
            try:
                await dp.start_polling(bot)
                break
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(
                    f"Polling interrupted, retrying in 5s: {e}", flush=True
                )
                await asyncio.sleep(5)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
