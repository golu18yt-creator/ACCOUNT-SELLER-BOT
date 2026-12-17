import asyncio
import html
import io
import os
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone

import certifi
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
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
from aiohttp import web
from pymongo import MongoClient, ReturnDocument
from telethon import TelegramClient, functions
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

HTTP_HOST = os.getenv("HOST", "0.0.0.0")
HTTP_PORT = int(os.environ.get("PORT", "8080"))

SUPPORT_OWNER_LINE = "For support contact owner - @Kya_Karoge_Jaanke_Laadle"
MAINTENANCE_NOTICE_TEXT = (
    "bot is under maintenace please come back later for more information dm @Kya_Karoge_Jaanke_Laadle"
)
SERVER_3_COMING_SOON_TEXT = (
    "server 3 will available in next updates stay tuned"
)

EMOJI_CROWN = os.getenv("EMOJI_CROWN", "5429589033940255517")
EMOJI_WARN = os.getenv("EMOJI_WARN", "5445284980978171422")
EMOJI_DEV = os.getenv("EMOJI_DEV", "5370744775148758459")
EMOJI_WALLET = os.getenv("EMOJI_WALLET", "5312374327029601204")
EMOJI_LOCK = os.getenv("EMOJI_LOCK", "5350681865353668443")
EMOJI_BROADCAST = os.getenv("EMOJI_BROADCAST", "5334890567275013478")

if not MONGO_URI:
    raise RuntimeError(
        "MONGO_URI environment variable is missing! Set it in Render Environment tab."
    )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_plus_phone(phone: str) -> str:
    raw = (phone or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    return f"+{digits}" if digits else (raw or "N/A")


def clean_phone_filename(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"{digits or 'account'}.session"


def build_sqlite_session_bytes(session_string: str) -> bytes | None:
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
            cur.execute("CREATE TABLE version (version INTEGER PRIMARY KEY)")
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
            elif lower.endswith((".txt", ".string", ".session_string")):
                text_data = raw_bytes.decode("utf-8", errors="ignore").strip()
                for line in text_data.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if "," in line:
                        parts = [p.strip() for p in line.split(",")]
                        results.append({
                            "phone": parts[0] or phone_str,
                            "session_string": parts[1] if len(parts) > 1 else "",
                            "title": (
                                parts[3]
                                if len(parts) > 3 and parts[3]
                                else os.path.splitext(fname)[0]
                            ),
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


DEFAULT_WELCOME_TEMPLATE = (
    f"{p_emoji(EMOJI_CROWN, '👑')} <b>WELCOME TO AAYU ACCOUNT STORE</b> {p_emoji(EMOJI_CROWN, '👑')}\n"
    "══════════════════════════════\n"
    "👋 Welcome, <b>{username}</b>!\n"
    "🆔 User ID: <code>{id}</code>\n"
    f"{p_emoji(EMOJI_WALLET, '💵')} Balance: <code>₹{{balance:.2f}}</code>\n\n"
    "✨ <b>Bot Features:</b>\n"
    "• Instant digital account delivery &amp; session export\n"
    "• Quick wallet Top-Up, Withdraw, Redeem Codes &amp; Daily Bonus\n"
    "• Referral rewards, Wishlist &amp; API Key support\n\n"
    "🖥️ <b>Servers Info:</b>\n"
    "• <b>Server 1</b> — Premium and fake tag accounts\n"
    "• <b>Server 2</b> — Good quality accounts\n"
    "• <b>Server 3</b> — Coming in next updates\n\n"
    f"{p_emoji(EMOJI_WARN, '⚠️')} <b>Policy:</b> <b>NO REFUND AFTER PURCHASE</b>\n"
    f"{p_emoji(EMOJI_DEV, '🧑‍💻')} <b>Developer:</b> @Kya_Karoge_Jaanke_Laadle\n"
    "══════════════════════════════\n"
    "👇 Choose an option below to continue:"
)

TEXTS = {
    "en": {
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
force_join_col = mongo_db["force_join_channels"]
servers_col = mongo_db["servers"]
products_col = mongo_db["products"]
stock_col = mongo_db["stock_accounts"]
transactions_col = mongo_db["transactions"]
settings_col = mongo_db["settings"]


def ensure_mongo_indexes():
    try:
        mongo_client.admin.command("ping")
        users_col.create_index("id", unique=True)
        force_join_col.create_index("id", unique=True)
        servers_col.create_index("id", unique=True)
        products_col.create_index("id", unique=True)
        stock_col.create_index("id", unique=True)
        settings_col.create_index("key", unique=True)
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


def get_setting(key, default=None):
    doc = settings_col.find_one({"key": key})
    return doc["value"] if doc and "value" in doc else default


def set_setting(key, value):
    settings_col.update_one(
        {"key": key},
        {"$set": {"key": key, "value": value}},
        upsert=True,
    )


def is_maintenance_enabled() -> bool:
    return bool(get_setting("maintenance_mode", False))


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
            "joined_at": utc_now(),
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
    ]
    admin_cmds = user_cmds + [
        BotCommand(command="start", description="Open Main Menu & Admin Access"),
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
    set_welcome_text = State()
    set_welcome_media = State()
    broadcast_message = State()


async def safe_edit_or_send(
    call: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
):
    msg = call.message
    if not msg:
        return
    if getattr(msg, "text", None) is not None:
        try:
            await msg.edit_text(text, reply_markup=reply_markup)
            return
        except Exception:
            pass
    try:
        await msg.delete()
    except Exception:
        pass
    await msg.answer(text, reply_markup=reply_markup)


async def enforce_maintenance_callback(call: CallbackQuery) -> bool:
    if not is_maintenance_enabled():
        return True
    if call.from_user and is_owner_or_admin(call.from_user.id):
        return True
    try:
        await call.answer(MAINTENANCE_NOTICE_TEXT, show_alert=False)
    except Exception:
        pass
    try:
        if call.message:
            await call.message.answer(MAINTENANCE_NOTICE_TEXT)
    except Exception:
        pass
    return False


# ═══════════════ FORCE JOIN HELPERS ═══════════════
ALLOWED_MEMBER_STATUSES = {"member", "administrator", "creator"}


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
    except Exception:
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
            if getattr(member, "status", None) not in ALLOWED_MEMBER_STATUSES:
                unjoined.append(ch)
        except Exception:
            unjoined.append(ch)
    return unjoined


async def has_joined_all_force_join_channels(
    user_id: int, user_doc: dict | None = None
) -> bool:
    if is_owner_or_admin(user_id, user_doc):
        return True
    return len(await get_unjoined_channels_for_user(user_id, user_doc)) == 0


def make_force_join_keyboard(
    channels: list[dict] | None = None,
) -> InlineKeyboardMarkup:
    ch_list = (
        channels
        if channels is not None
        else list(force_join_col.find({}).sort("id", 1))
    )
    rows = [
        [
            InlineKeyboardButton(
                text=f"📢 Join {idx}", url=(ch.get("link") or "https://t.me/").strip()
            )
        ]
        for idx, ch in enumerate(ch_list, 1)
    ]
    rows.append([
        InlineKeyboardButton(
            text="✅ Verify Membership", callback_data="fj_check_all"
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_force_join_prompt(
    message: Message, user_id: int, user_doc: dict | None = None
):
    if is_owner_or_admin(user_id, user_doc):
        return
    missing = await get_unjoined_channels_for_user(user_id, user_doc)
    if not missing:
        return
    text = (
        f"{p_emoji(EMOJI_LOCK, '🔒')} <b>Membership Verification Required</b>\n\n"
        f"You must join <b>{len(missing)}</b> required channel(s) to use this bot.\n"
        "Tap the buttons and then click <b>Verify Membership</b>:"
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
            with_support_footer("🚫 Your account is banned."), show_alert=True
        )
        return False
    missing = await get_unjoined_channels_for_user(call.from_user.id, user)
    if missing:
        await call.answer(
            "🔒 Join all required channels first and tap Verify Membership.",
            show_alert=True,
        )
        if call.message:
            await show_force_join_prompt(call.message, call.from_user.id, user)
        return False
    return True


@force_join_router.callback_query(F.data == "fj_check_all")
async def fj_check_all_callback(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    user = get_user(call.from_user.id, call.from_user)
    missing = await get_unjoined_channels_for_user(call.from_user.id, user)
    if missing:
        return await call.answer(
            f"❌ {len(missing)} channel(s) still remaining.", show_alert=True
        )
    try:
        await call.message.delete()
    except Exception:
        pass
    await deliver_welcome_menu(call.message, call.from_user, user)


# ═══════════════ KEYBOARDS & WELCOME DELIVERY ═══════════════
def user_main_menu_kb(user_id: int, is_admin: bool = False):
    t = TEXTS["en"]
    official_url = (
        get_setting("official_channel_url") or "https://t.me/+PhI4EUQ5s3pmZTFl"
    )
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
    maint_status = "ON" if is_maintenance_enabled() else "OFF"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📦 Manage Stock", callback_data="admin_manage_stock"),
                InlineKeyboardButton(text="📣 Broadcast", callback_data="admin_broadcast"),
            ],
            [
                InlineKeyboardButton(text="✍️ Set Welcome Text", callback_data="admin_set_welcome_text"),
                InlineKeyboardButton(text="🎬 Welcome Media", callback_data="admin_welcome_media"),
            ],
            [
                InlineKeyboardButton(
                    text=f"🛠️ Maintenance Mode: {maint_status}",
                    callback_data="admin_toggle_maintenance",
                )
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="menu")],
        ]
    )


def _format_user_handle(tg_user, user_doc: dict) -> str:
    uname = getattr(tg_user, "username", None) or user_doc.get("username")
    if uname:
        return f"@{esc(uname)}"
    return esc(getattr(tg_user, "first_name", None) or user_doc.get("name") or "User")


def _render_welcome_caption(tg_user, user_doc: dict) -> str:
    handle_display = _format_user_handle(tg_user, user_doc)
    raw_name = esc(getattr(tg_user, "first_name", None) or user_doc.get("name") or "User")
    bal = float(user_doc.get("balance", 0.0))
    custom_text = get_setting("welcome_custom_text")
    if custom_text:
        try:
            rendered = custom_text.format(
                username=handle_display,
                name=raw_name,
                id=user_doc["id"],
                balance=bal,
            )
            if handle_display not in rendered:
                rendered = f"👋 Welcome, <b>{handle_display}</b>!\n\n{rendered}"
            return rendered
        except Exception:
            return f"👋 Welcome, <b>{handle_display}</b>!\n\n{esc(custom_text)}"

    return DEFAULT_WELCOME_TEMPLATE.format(
        username=handle_display,
        id=user_doc["id"],
        balance=bal,
    )


async def deliver_welcome_menu(message: Message, tg_user, user_doc: dict):
    text = _render_welcome_caption(tg_user, user_doc)
    kb = user_main_menu_kb(user_doc["id"], user_doc.get("is_admin", False))
    media_type = get_setting("welcome_media_type")
    media_file_id = get_setting("welcome_media_file_id")

    if media_type == "video" and media_file_id:
        try:
            await message.answer_video(
                video=media_file_id, caption=text, reply_markup=kb
            )
            return
        except Exception as e:
            print(f"Welcome video send failed: {e}", flush=True)
    elif media_type == "photo" and media_file_id:
        try:
            await message.answer_photo(
                photo=media_file_id, caption=text, reply_markup=kb
            )
            return
        except Exception as e:
            print(f"Welcome photo send failed: {e}", flush=True)

    await message.answer(text, reply_markup=kb)


# ═══════════════ START & MAINTENANCE TOGGLE ═══════════════
@router.message(CommandStart())
async def start_cmd(message: Message):
    user = get_user(message.from_user.id, message.from_user)
    if user.get("is_banned") and not is_owner_or_admin(user["id"], user):
        return await message.answer(with_support_footer("🚫 Your account is banned."))
    if not await has_joined_all_force_join_channels(message.from_user.id, user):
        return await show_force_join_prompt(message, message.from_user.id, user)
    await deliver_welcome_menu(message, message.from_user, user)


@router.callback_query(F.data == "admin_toggle_maintenance")
async def admin_toggle_maintenance_cb(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    new_state = not is_maintenance_enabled()
    set_setting("maintenance_mode", new_state)
    status_label = "ON" if new_state else "OFF"

    await send_activity_to_logs_gc(
        "Maintenance Mode Toggled",
        [f"🛠️ <b>Maintenance Mode:</b> <code>{status_label}</code>"],
        actor_id=call.from_user.id,
    )
    await call.answer(f"🛠️ Maintenance Mode is now {status_label}", show_alert=True)
    try:
        await call.message.edit_reply_markup(reply_markup=admin_panel_kb())
    except Exception:
        pass


@router.callback_query(F.data == "admin_panel")
async def admin_panel_open(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    maint = "ON" if is_maintenance_enabled() else "OFF"
    await safe_edit_or_send(
        call,
        f"🛠️ <b>ADMIN PANEL</b>\n\n"
        f"• Maintenance Mode: <code>{maint}</code>\n"
        "• Select an action below:",
        reply_markup=admin_panel_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "menu")
async def menu_return_cb(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    user = get_user(call.from_user.id, call.from_user)
    try:
        await call.message.delete()
    except Exception:
        pass
    await deliver_welcome_menu(call.message, call.from_user, user)


# ═══════════════ CUSTOM WELCOME TEXT & WELCOME MEDIA ═══════════════
@router.callback_query(F.data == "admin_set_welcome_text")
async def admin_set_welcome_text_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.set_state(AdminStates.set_welcome_text)
    await call.message.answer(
        "✍️ <b>Set Custom Welcome Message Text</b>\n\n"
        "Send your welcome message text now.\n"
        "Supported placeholders: <code>{username}</code>, <code>{name}</code>, <code>{id}</code>, <code>{balance}</code>.\n"
        "Send <code>RESET</code> to restore default welcome text or <code>/cancel</code> to cancel."
    )
    await call.answer()


@router.message(AdminStates.set_welcome_text)
async def admin_set_welcome_text_save(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    raw = (message.text or "").strip()
    if raw == "/cancel":
        await state.clear()
        return await message.answer("❌ Cancelled.", reply_markup=admin_panel_kb())

    if raw.upper() == "RESET":
        set_setting("welcome_custom_text", None)
        await state.clear()
        return await message.answer(
            "✅ Default welcome text restored!", reply_markup=admin_panel_kb()
        )

    if not raw:
        return await message.answer("❌ Text cannot be empty. Send welcome message text:")

    set_setting("welcome_custom_text", raw)
    await state.clear()
    await message.answer(
        "✅ <b>Custom Welcome Text Saved!</b>\n"
        "It will appear with any configured welcome photo/video on /start.",
        reply_markup=admin_panel_kb(),
    )


@router.callback_query(F.data == "admin_welcome_media")
async def admin_welcome_media_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.set_state(AdminStates.set_welcome_media)
    await call.message.answer(
        "🎬 <b>Set Welcome Media</b>\n\n"
        "Send a <b>Photo</b> or <b>Video</b> to attach with your welcome message.\n"
        "Send <code>CLEAR</code> to remove welcome media or <code>/cancel</code> to cancel."
    )
    await call.answer()


@router.message(AdminStates.set_welcome_media)
async def admin_welcome_media_save(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    if message.photo:
        set_setting("welcome_media_type", "photo")
        set_setting("welcome_media_file_id", message.photo[-1].file_id)
        await state.clear()
        return await message.answer(
            "✅ Welcome photo saved!", reply_markup=admin_panel_kb()
        )

    if message.video:
        set_setting("welcome_media_type", "video")
        set_setting("welcome_media_file_id", message.video.file_id)
        await state.clear()
        return await message.answer(
            "✅ Welcome video saved!", reply_markup=admin_panel_kb()
        )

    cmd_txt = (message.text or "").strip().upper()
    if cmd_txt == "CLEAR":
        set_setting("welcome_media_type", None)
        set_setting("welcome_media_file_id", None)
        await state.clear()
        return await message.answer(
            "✅ Welcome media removed!", reply_markup=admin_panel_kb()
        )
    if cmd_txt == "/CANCEL":
        await state.clear()
        return await message.answer("❌ Cancelled.", reply_markup=admin_panel_kb())

    await message.answer("❌ Please send a Photo, Video, <code>CLEAR</code>, or <code>/cancel</code>.")


# ═══════════════ BUY ACCOUNTS -> SERVERS LIST (SERVER 1, SERVER 2, SERVER 3) ═══════════════
def _get_server_choices() -> list[dict]:
    base_servers = [
        {
            "key": "server_1",
            "name": "Server 1",
            "desc": "Premium and fake tag accounts",
            "coming_soon": False,
        },
        {
            "key": "server_2",
            "name": "Server 2",
            "desc": "Good quality accounts",
            "coming_soon": False,
        },
        {
            "key": "server_3",
            "name": "Server 3",
            "desc": "Next update server",
            "coming_soon": True,
        },
    ]
    for doc in servers_col.find({}).sort("id", 1):
        sname = (doc.get("name") or "").strip()
        if not sname:
            continue
        lower = sname.lower()
        if lower in {"server 1", "server 2", "server 3"}:
            continue
        base_servers.append({
            "key": f"srvdoc_{doc['id']}",
            "name": sname,
            "desc": doc.get("warning_text") or "Available server",
            "coming_soon": "3" in lower and "server" in lower,
        })
    return base_servers


@router.callback_query(F.data == "buy_acc")
async def buy_acc_servers_list(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    if not await enforce_live_force_join_callback(call):
        return

    servers = _get_server_choices()
    rows = []
    for srv in servers:
        if srv["coming_soon"]:
            cb = "buy_srv_3"
        elif srv["key"].startswith("srvdoc_"):
            cb = f"buy_srv_doc_{srv['key'].split('_', 1)[1]}"
        else:
            cb = f"buy_{srv['key']}"
        rows.append([
            InlineKeyboardButton(text=f"🖥️ {srv['name']}", callback_data=cb)
        ])
    rows.append([InlineKeyboardButton(text="🔙 Back", callback_data="menu")])

    await safe_edit_or_send(
        call,
        "🛒 <b>Select a Server</b>\n\n"
        "• <b>Server 1</b> — Premium and fake tag accounts\n"
        "• <b>Server 2</b> — Good quality accounts\n"
        "• <b>Server 3</b> — Next update",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.callback_query(F.data == "buy_srv_3")
async def buy_server_3_coming_soon(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    await call.answer(SERVER_3_COMING_SOON_TEXT, show_alert=True)
    await call.message.answer(
        SERVER_3_COMING_SOON_TEXT,
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🔙 Back to Servers", callback_data="buy_acc")]
            ]
        ),
    )


async def _show_products_for_server_label(call: CallbackQuery, server_label: str):
    prods = list(products_col.find({}))
    matching = []
    for p in prods:
        p_srv = (p.get("category") or p.get("server_name") or "").strip().lower()
        if p_srv == server_label.strip().lower():
            avail = stock_col.count_documents(
                {"product_id": p["id"], "status": "Available"}
            )
            if avail > 0:
                matching.append((p, avail))

    if not matching:
        return await safe_edit_or_send(
            call,
            f"🖥️ <b>{esc(server_label)}</b>\n\n"
            "❌ No accounts currently available on this server.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🔙 Back to Servers", callback_data="buy_acc")]
                ]
            ),
        )

    rows = []
    for p, avail in matching:
        price = float(p.get("price_inr", p.get("price_usd", 0.0)))
        rows.append([
            InlineKeyboardButton(
                text=f"🌍 {p.get('country', 'Item')} • ₹{price:.2f} ({avail} left)",
                callback_data=f"buy_prod_{p['id']}",
            )
        ])
    rows.append([InlineKeyboardButton(text="🔙 Back to Servers", callback_data="buy_acc")])

    await safe_edit_or_send(
        call,
        f"🖥️ <b>{esc(server_label)}</b>\n\nSelect an available account option:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data == "buy_server_1")
async def buy_server_1_cb(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    if not await enforce_live_force_join_callback(call):
        return
    await _show_products_for_server_label(call, "Server 1")
    await call.answer()


@router.callback_query(F.data == "buy_server_2")
async def buy_server_2_cb(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    if not await enforce_live_force_join_callback(call):
        return
    await _show_products_for_server_label(call, "Server 2")
    await call.answer()


@router.callback_query(F.data.startswith("buy_srv_doc_"))
async def buy_srv_doc_cb(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    if not await enforce_live_force_join_callback(call):
        return
    srv_id = int(call.data.split("_")[-1])
    doc = servers_col.find_one({"id": srv_id})
    if not doc:
        return await call.answer("❌ Server not found.", show_alert=True)
    sname = (doc.get("name") or "Server").strip()
    if "3" in sname.lower() and "server" in sname.lower():
        return await buy_server_3_coming_soon(call)
    await _show_products_for_server_label(call, sname)
    await call.answer()


@router.callback_query(F.data.startswith("buy_prod_"))
async def buy_prod_card_cb(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    prod_id = int(call.data.split("_")[-1])
    product = products_col.find_one({"id": prod_id})
    if not product:
        return await call.answer("❌ Product not found.", show_alert=True)
    avail = stock_col.count_documents({"product_id": prod_id, "status": "Available"})
    price = float(product.get("price_inr", product.get("price_usd", 0.0)))
    if avail <= 0:
        return await call.answer("❌ Out of stock!", show_alert=True)

    text = (
        f"🖥️ Server: <b>{esc(product.get('category') or 'Server')}</b>\n"
        f"🌍 Country: <code>{esc(product.get('country', 'N/A'))}</code>\n"
        f"💵 Price: <code>₹{price:.2f}</code>\n"
        f"📦 Stock: <code>{avail}</code>\n\n"
        "⚠️ <b>No Refund After Purchase</b>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🛒 Buy Now", callback_data=f"confirm_buy_{prod_id}")],
            [InlineKeyboardButton(text="🔙 Back", callback_data="buy_acc")],
        ]
    )
    await safe_edit_or_send(call, text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("confirm_buy_"))
async def confirm_buy_cb(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    prod_id = int(call.data.split("_")[-1])
    product = products_col.find_one({"id": prod_id})
    if not product:
        return await call.answer("❌ Product not found.", show_alert=True)

    user = get_user(call.from_user.id, call.from_user)
    price = float(product.get("price_inr", product.get("price_usd", 0.0)))
    if float(user.get("balance", 0.0)) < price:
        return await call.answer("❌ Insufficient balance!", show_alert=True)

    stock_item = stock_col.find_one_and_update(
        {"product_id": prod_id, "status": "Available"},
        {"$set": {"status": "Sold", "buyer_id": user["id"], "sold_at": utc_now()}},
        sort=[("id", 1)],
    )
    if not stock_item:
        return await call.answer("❌ Out of stock!", show_alert=True)

    users_col.update_one({"id": user["id"]}, {"$inc": {"balance": -price}})
    log_transaction(user["id"], "Buy Account", -price)
    rem = stock_col.count_documents({"product_id": prod_id, "status": "Available"})

    phone_fmt = format_plus_phone(stock_item.get("phone", ""))
    details = (
        f"✅ <b>Account Purchased</b>\n\n"
        f"🖥️ Server: <b>{esc(product.get('category') or 'Server')}</b>\n"
        f"🌍 Country: <code>{esc(product.get('country', 'N/A'))}</code>\n"
        f"📱 Phone: <code>{esc(phone_fmt)}</code>\n"
    )
    if stock_item.get("password_2fa"):
        details += f"🔐 2FA: <code>{esc(stock_item['password_2fa'])}</code>\n"
    details += f"📦 Remaining Stock: <code>{rem}</code>\n\n⚠️ <b>No Refund After Purchase</b>"

    await call.message.answer(details)
    sess_bytes = build_sqlite_session_bytes(stock_item.get("session_string", ""))
    if sess_bytes:
        await call.message.answer_document(
            BufferedInputFile(sess_bytes, filename=clean_phone_filename(phone_fmt))
        )
    await call.answer("✅ Purchase complete!")


# ═══════════════ MANAGE STOCK: SHOW LISTS LIKE "USA 1 in stock", NUMBERS & DELETE + FORCE LOGOUT ═══════════════
def _group_available_stock_lists() -> list[dict]:
    products = {p["id"]: p for p in products_col.find({})}
    avail_docs = list(stock_col.find({"status": "Available"}).sort("id", 1))

    by_country: dict[str, list[tuple[int, dict]]] = {}
    for st in avail_docs:
        pid = st.get("product_id")
        prod = products.get(pid, {})
        country = (prod.get("country") or st.get("country") or "STOCK").strip().upper()
        by_country.setdefault(country, []).append((pid, st))

    groups = []
    for country, items in by_country.items():
        by_pid: dict[int, list[dict]] = {}
        for pid, st in items:
            by_pid.setdefault(int(pid or 0), []).append(st)

        idx = 1
        for pid, st_list in by_pid.items():
            prod = products.get(pid, {})
            srv_name = (prod.get("category") or prod.get("server_name") or "Server").strip()
            groups.append({
                "key": f"{country}_{pid}",
                "label": f"{country} {idx} in stock",
                "country": country,
                "product_id": pid,
                "server_name": srv_name,
                "count": len(st_list),
            })
            idx += 1
    return groups


@router.callback_query(F.data == "admin_manage_stock")
async def admin_manage_stock_list(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    groups = _group_available_stock_lists()
    if not groups:
        await safe_edit_or_send(
            call,
            "📦 <b>Manage Stock</b>\n\nNo available stock items in list.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🔙 Admin Panel", callback_data="admin_panel")]
                ]
            ),
        )
        return await call.answer()

    rows = [
        [
            InlineKeyboardButton(
                text=f"📦 {g['label']} ({g['count']})",
                callback_data=f"stock_list_{g['country']}_{g['product_id']}",
            )
        ]
        for g in groups
    ]
    rows.append([InlineKeyboardButton(text="🔙 Admin Panel", callback_data="admin_panel")])

    await safe_edit_or_send(
        call,
        "📦 <b>Manage Stock</b>\n\nSelect an in-stock list to view numbers, delete stock, or force logout session:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("stock_list_"))
async def admin_stock_list_detail(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    parts = call.data.split("_")
    country = parts[2]
    pid = int(parts[3])

    items = list(
        stock_col.find({"product_id": pid, "status": "Available"}).sort("id", 1)
    )
    if not items:
        return await admin_manage_stock_list(call)

    lines = [
        f"📋 <b>{esc(country)} Stock Numbers ({len(items)})</b>",
        "",
    ]
    rows = []
    for idx, st in enumerate(items, 1):
        ph = format_plus_phone(st.get("phone", ""))
        lines.append(f"{idx}. <code>{esc(ph)}</code> (ID: <code>{st['id']}</code>)")
        rows.append([
            InlineKeyboardButton(
                text=f"🗑️ Delete {ph}",
                callback_data=f"del_stock_{st['id']}_{country}_{pid}",
            ),
            InlineKeyboardButton(
                text=f"🚪 Force Logout {ph}",
                callback_data=f"force_logout_stock_{st['id']}_{country}_{pid}",
            ),
        ])

    rows.append([
        InlineKeyboardButton(text="🔙 All Stock Lists", callback_data="admin_manage_stock")
    ])

    await safe_edit_or_send(
        call,
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("del_stock_"))
async def admin_delete_stock_item(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    parts = call.data.split("_")
    stock_id = int(parts[2])
    country = parts[3]
    pid = int(parts[4])

    deleted = stock_col.find_one_and_delete({"id": stock_id})
    if deleted:
        await send_activity_to_logs_gc(
            "Stock Deleted",
            [
                f"📱 <b>Number:</b> <code>{esc(format_plus_phone(deleted.get('phone', '')))}</code>",
                f"🌍 <b>Country:</b> <code>{esc(country)}</code>",
            ],
            actor_id=call.from_user.id,
        )
        await call.answer("🗑️ Stock removed!", show_alert=True)
    else:
        await call.answer("❌ Stock not found.", show_alert=True)

    call.data = f"stock_list_{country}_{pid}"
    await admin_stock_list_detail(call)


async def _terminate_session_and_log_out(session_string: str) -> tuple[bool, str]:
    if not session_string:
        return False, "No session string stored for this account."
    client = TelegramClient(StringSession(session_string), int(API_ID), API_HASH)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            return True, "Session was already unauthorized / logged out."
        try:
            auths = await client(functions.account.GetAuthorizationsRequest())
            for a in getattr(auths, "authorizations", []) or []:
                if not getattr(a, "current", False):
                    try:
                        await client(
                            functions.account.ResetAuthorizationRequest(hash=a.hash)
                        )
                    except Exception:
                        pass
        except Exception:
            pass
        await client.log_out()
        return True, "Session terminated and logged out from account."
    except Exception as e:
        return False, f"Logout error: {e}"
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


@router.callback_query(F.data.startswith("force_logout_stock_"))
async def admin_force_logout_stock_session(call: CallbackQuery):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    parts = call.data.split("_")
    stock_id = int(parts[3])
    country = parts[4]
    pid = int(parts[5])

    st_doc = stock_col.find_one({"id": stock_id})
    if not st_doc:
        return await call.answer("❌ Stock record not found.", show_alert=True)

    ok, info = await _terminate_session_and_log_out(st_doc.get("session_string", ""))
    if ok:
        stock_col.delete_one({"id": stock_id})
        await send_activity_to_logs_gc(
            "Session Force Logged Out & Terminated",
            [
                f"📱 <b>Number:</b> <code>{esc(format_plus_phone(st_doc.get('phone', '')))}</code>",
                f"ℹ️ <b>Status:</b> {esc(info)}",
            ],
            actor_id=call.from_user.id,
        )
        await call.answer(f"🚪 {info}", show_alert=True)
    else:
        await call.answer(f"❌ {info}", show_alert=True)

    call.data = f"stock_list_{country}_{pid}"
    await admin_stock_list_detail(call)


# ═══════════════ BROADCAST TO DM USERS ═══════════════
@router.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id, call.from_user)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.set_state(AdminStates.broadcast_message)
    total_dm_users = users_col.count_documents({"dm_active": {"$ne": False}})
    await call.message.answer(
        f"{p_emoji(EMOJI_BROADCAST, '📣')} <b>Broadcast to All DM Users</b>\n\n"
        f"• Active DM Users: <b>{total_dm_users}</b>\n"
        "• Send text, photo, or video now, or <code>/cancel</code> to abort."
    )
    await call.answer()


@router.message(AdminStates.broadcast_message)
async def execute_broadcast_to_dms(message: Message, state: FSMContext):
    user = get_user(message.from_user.id, message.from_user)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    if (message.text or "").strip() == "/cancel":
        await state.clear()
        return await message.answer("❌ Broadcast cancelled.", reply_markup=admin_panel_kb())

    await state.clear()
    recipients = list(users_col.find({"dm_active": {"$ne": False}}, {"id": 1}))
    sent = 0
    failed = 0
    status_msg = await message.answer(f"⏳ <b>Broadcasting to {len(recipients)} user(s)...</b>")

    for doc in recipients:
        uid = doc.get("id")
        if not uid:
            continue
        uid_int = int(uid)
        try:
            if message.photo:
                await bot.send_photo(
                    uid_int, photo=message.photo[-1].file_id, caption=message.caption or None
                )
            elif message.video:
                await bot.send_video(
                    uid_int, video=message.video.file_id, caption=message.caption or None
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
            if "blocked" in err_lower or "deactivated" in err_lower or "chat not found" in err_lower:
                users_col.update_one({"id": uid_int}, {"$set": {"dm_active": False}})
        await asyncio.sleep(0.04)

    await status_msg.edit_text(
        f"✅ <b>Broadcast Complete!</b>\n\n"
        f"• Delivered: <b>{sent}</b>\n"
        f"• Failed: <b>{failed}</b>",
        reply_markup=admin_panel_kb(),
    )


# ═══════════════ CATCH-ALL FOR OTHER MENU BUTTONS DURING MAINTENANCE ═══════════════
@router.callback_query()
async def catch_all_callbacks_maintenance(call: CallbackQuery):
    if not await enforce_maintenance_callback(call):
        return
    await call.answer("ℹ️ Ready.", show_alert=False)


# ═══════════════ OPEN PORT / HEALTH SERVER FOR RENDER ═══════════════
async def _health_handler(request: web.Request) -> web.Response:
    return web.Response(text="OK - Bot is running", status=200)


async def start_http_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host=HTTP_HOST, port=HTTP_PORT)
    await site.start()
    print(f"HTTP server listening on {HTTP_HOST}:{HTTP_PORT}", flush=True)
    return runner


# ═══════════════ STARTUP ═══════════════
async def main():
    ensure_mongo_indexes()
    await sync_bot_commands(bot)
    runner = await start_http_server()
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
