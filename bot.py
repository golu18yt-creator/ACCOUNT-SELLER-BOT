import asyncio
import logging
import os
import random
from datetime import datetime, timezone

import aiohttp
from aiohttp import web
import certifi
import phonenumbers
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from pymongo import MongoClient, ReturnDocument
from telethon import TelegramClient, errors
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


# ═══════════════ ENGLISH TEXTS ═══════════════
TEXTS = {
    "en": {
        "welcome": (
            "👑 **WELCOME TO AAYU ACCOUNT STORE** 👑\n"
            "══════════════════════════════\n"
            "✨ **Premium Digital Account Marketplace** ✨\n\n"
            "👋 Welcome, **{name}**!\n"
            "🆔 User ID: `{id}`\n"
            "💵 Balance: `₹{balance:.2f}`\n"
            "🏅 Tier: `VIP1`\n\n"
            "⚠️ **Policy:** **NO REFUND AFTER PURCHASE**\n"
            "🧑‍💻 **Bot Developer:** @Kya_Karoge_Jaanke_Laadle\n"
            "══════════════════════════════\n"
            "👇 Choose an option below to get started:"
        ),
        "buy_acc": "📦 Buy Accounts",
        "sell_acc": "📤 Sell Accounts",
        "top_up": "💳 Top up",
        "withdraw": "🏦 Withdrawal",
        "profile": "👑 Profile",
        "referral": "🤝 Referrals",
        "api_key": "🔑 API Key",
        "wishlist": "⭐ Wishlist",
        "daily_bonus": "🎁 Daily Bonus",
        "history": "📜 History",
        "support": "🛠️ Support",
        "language": "🌐 Language",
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
products_col = mongo_db["products"]
stock_col = mongo_db["stock_accounts"]
sell_reqs_col = mongo_db["sell_requests"]
topup_reqs_col = mongo_db["topup_requests"]
withdraw_reqs_col = mongo_db["withdraw_requests"]
transactions_col = mongo_db["transactions"]
ratings_col = mongo_db["ratings"]
settings_col = mongo_db["settings"]


def ensure_mongo_indexes():
    try:
        mongo_client.admin.command("ping")
        users_col.create_index("id", unique=True)
        api_keys_col.create_index("user_id", unique=True)
        force_join_col.create_index("id", unique=True)
        products_col.create_index("id", unique=True)
        stock_col.create_index("id", unique=True)
        sell_reqs_col.create_index("id", unique=True)
        topup_reqs_col.create_index("id", unique=True)
        withdraw_reqs_col.create_index("id", unique=True)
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


def get_user(user_id: int) -> dict:
    user = users_col.find_one({"id": user_id})
    if not user:
        user = {
            "id": user_id,
            "balance": 0.0,
            "is_admin": False,
            "is_banned": False,
            "referrer_id": None,
            "referral_earnings": 0.0,
            "last_bonus_date": None,
            "joined_at": utc_now(),
            "wishlist": "",
            "lang": "en",
        }
        users_col.insert_one(user)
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
    cat_name = product.get("category") or "General"
    country = product.get("country") or "Unknown"
    prod_name = product.get("name") or "Account"
    if remaining_count <= 0:
        alert_text = (
            "🚨 **OUT OF STOCK ALERT!** 🚨\n\n"
            f"📂 **Category:** `{cat_name}`\n"
            f"🌍 **Country:** `{country}`\n"
            f"📦 **Title / Product:** `{prod_name}`\n"
            f"📉 **Available Stock:** `0` accounts left!\n\n"
            "👉 Please add more accounts immediately."
        )
    elif remaining_count <= 2:
        alert_text = (
            "⚠️ **LOW STOCK ALERT!** ⚠️\n\n"
            f"📂 **Category:** `{cat_name}`\n"
            f"🌍 **Country:** `{country}`\n"
            f"📦 **Title / Product:** `{prod_name}`\n"
            f"📉 **Available Stock:** `{remaining_count}` account(s) left!"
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
    actor_line = f"⚡ **By:** `{actor_id}`\n" if actor_id else ""
    body = "\n".join(details)
    msg = (
        f"👑 **AAYU ACCOUNT STORE LOG** 👑\n"
        f"✦ **{title}** ✦\n"
        f"――――――――――――――――――\n"
        f"{actor_line}"
        f"{body}\n"
        f"――――――――――――――――――\n"
        f"🕒 `{stamp}`"
    )
    try:
        await bot.send_message(gc_target, msg)
    except Exception as e:
        print(f"Activity log GC send failed for {gc_target}: {e}", flush=True)


async def broadcast_purchase_log(
    product: dict, phone: str, otp_code: str | None = None, has_2fa: bool = False
):
    bot_info = await bot.get_me()
    bot_uname = (
        f"@{bot_info.username}" if bot_info.username else "@AayuAccountStoreBot"
    )
    masked = mask_phone_number(phone)
    country = product.get("country") or "UNKNOWN"

    if otp_code:
        pw_status = "Set" if has_2fa else "None"
        log_text = (
            "✅ **Account Sold Successfully**\n\n"
            f"➖ **Country:** {country}\n"
            f"➖ **Application:** Telegram\n\n"
            f"➕ **Number:** `{masked}`\n"
            f"➕ **OTP:** `{otp_code}`\n"
            f"➕ **Server:** (1)\n"
            f"➕ **Password:** {pw_status}\n\n"
            f"• {bot_uname}"
        )
    else:
        log_text = (
            "✅ **Account Sold Successfully**\n\n"
            f"➖ **Country:** {country}\n"
            f"➖ **Application:** Telegram\n\n"
            f"➕ **Number:** `{masked}`\n"
            f"➕ **Server:** (1)\n\n"
            f"• {bot_uname}"
        )

    targets = []
    for key in ("logs_channel_id", "logs_group_id"):
        parsed = _parse_chat_target_value(get_setting(key))
        if parsed and parsed not in targets:
            targets.append(parsed)

    for dest in targets:
        try:
            await bot.send_message(dest, log_text)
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


# ═══════════════ BOT & ROUTERS SETUP ═══════════════
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
force_join_router = Router()
dp.include_router(force_join_router)
dp.include_router(router)


class AdminStates(StatesGroup):
    add_prod_name = State()
    add_prod_desc = State()
    add_prod_price = State()
    add_prod_country = State()
    add_stock_new_category = State()
    add_stock_new_country = State()
    add_stock_new_country_price = State()
    add_stock_title = State()
    add_stock_phone = State()
    add_stock_otp = State()
    add_stock_2fa = State()
    set_upi_id = State()
    set_qr_code = State()
    set_welcome_media = State()
    set_official_channel = State()
    set_logs_channel = State()
    set_logs_group = State()
    add_admin_id = State()
    edit_name = State()
    edit_price = State()
    edit_country = State()
    edit_desc = State()
    add_balance = State()
    deduct_balance = State()
    target_user = State()
    bulk_upload = State()
    reply_ticket = State()


class ForceJoinStates(StatesGroup):
    waiting_chat_id = State()
    waiting_invite_link = State()


class UserSellStates(StatesGroup):
    sell_phone = State()
    confirm_sell = State()
    sell_otp = State()
    sell_2fa = State()


class UserTopUpStates(StatesGroup):
    amount_inr = State()
    payment_proof = State()


class UserWithdrawStates(StatesGroup):
    amount = State()
    upi_id = State()


class UserSupportStates(StatesGroup):
    waiting_message = State()


# ═══════════════ DEDICATED FORCE JOIN MODULE (UNLIMITED CHANNELS) ═══════════════
ALLOWED_MEMBER_STATUSES = {"member", "administrator", "creator"}


def parse_force_join_chat_id_input(raw_text: str):
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None, None, "❌ Chat ID or Channel Username cannot be empty."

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
            "❌ Do not send a link here. First send the **Channel Chat ID (`-100...`)** or **Username (`@channel`)**.",
        )

    if cleaned.startswith("-"):
        if cleaned.lstrip("-").isdigit():
            chat_id_int = int(cleaned)
            return chat_id_int, str(chat_id_int), None
        return (
            None,
            None,
            "❌ Please send a valid numeric Chat ID (e.g., `-1001234567890`).",
        )

    username_clean = cleaned.lstrip("@").strip()
    if not username_clean or " " in username_clean:
        return (
            None,
            None,
            "❌ Please send a valid Chat ID (`-100...`) or `@username`.",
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
        "❌ Please send a valid Invite Link (e.g., `https://t.me/+...` or `https://t.me/channel_name`).",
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
            print(f"ForceJoin invalid doc in MongoDB: {ch}", flush=True)
            unjoined.append(ch)
            continue
        try:
            member = await bot.get_chat_member(chat_id=target, user_id=user_id)
            status_val = getattr(member, "status", None)
            if status_val not in ALLOWED_MEMBER_STATUSES:
                print(
                    f"ForceJoin user={user_id} missing channel={target} status={status_val}",
                    flush=True,
                )
                unjoined.append(ch)
        except Exception as e:
            print(
                f"ForceJoin error user={user_id} target={target}: {type(e).__name__}: {e}",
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
        label = (
            ch.get("label")
            or ch.get("username")
            or str(ch.get("chat_id") or f"Channel {idx}")
        ).strip()
        url = (ch.get("link") or "https://t.me/").strip()
        rows.append([
            InlineKeyboardButton(text=f"📢 Join {label} ({idx})", url=url)
        ])
    rows.append([
        InlineKeyboardButton(
            text="✅ I have Joined", callback_data="fj_check_all"
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_force_join_prompt(
    message: Message, user_id: int, user_doc: dict | None = None
):
    if is_owner_or_admin(user_id, user_doc):
        return
    all_channels = list(force_join_col.find({}).sort("id", 1))
    missing = await get_unjoined_channels_for_user(user_id, user_doc)
    buttons = missing if missing else all_channels
    text = (
        "🔒 **Join All Required Channels To Continue**\n\n"
        f"• Total Channels: **{len(all_channels)}**\n"
        f"• Remaining Channels: **{len(missing)}**\n\n"
        "Please join all channels below and click **✅ I have Joined**:"
    )
    await message.answer(text, reply_markup=make_force_join_keyboard(buttons))


@force_join_router.callback_query(F.data == "fj_check_all")
async def fj_check_all_callback(call: CallbackQuery):
    user = get_user(call.from_user.id)
    if is_owner_or_admin(call.from_user.id, user):
        try:
            await call.message.delete()
        except Exception:
            pass
        return await deliver_welcome_menu(call.message, call.from_user, user)

    if user.get("is_banned"):
        return await call.answer("🚫 You are banned.", show_alert=True)

    missing = await get_unjoined_channels_for_user(call.from_user.id, user)
    if missing:
        await call.answer(
            f"❌ You still need to join {len(missing)} channel(s)!",
            show_alert=True,
        )
        try:
            await call.message.edit_reply_markup(
                reply_markup=make_force_join_keyboard(missing)
            )
        except Exception:
            pass
        return

    await call.answer("✅ All channels joined! Starting bot...")
    try:
        await call.message.delete()
    except Exception:
        pass
    await deliver_welcome_menu(call.message, call.from_user, user)


@force_join_router.callback_query(F.data == "admin_force_join")
async def fj_admin_menu(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()

    channels = list(force_join_col.find({}).sort("id", 1))
    lines = [
        f"📢 **Force Join Setup (Active: {len(channels)} | Unlimited)**",
        "",
        "• Step 1: **Channel Chat ID (`-100...`)** or `@username`",
        "• Step 2: **Invite Link** (`https://t.me/...`)",
        "• Owner & Admins bypass Force Join automatically.",
        "",
    ]
    kb = []
    if not channels:
        lines.append("No force-join channels configured yet.")
    else:
        for idx, ch in enumerate(channels, 1):
            label = (
                ch.get("label") or ch.get("username") or str(ch.get("chat_id"))
            )
            cid = ch.get("chat_id") or ch.get("chat_target") or "N/A"
            lines.append(
                f"{idx}. **{label}** (`{cid}`)\n   Link: {ch.get('link', '')}"
            )
            kb.append([
                InlineKeyboardButton(
                    text=f"🗑️ Delete #{idx}", callback_data=f"fj_del_{ch['id']}"
                )
            ])

    kb.append([
        InlineKeyboardButton(
            text="➕ Add Channel (Chat ID -> Link)",
            callback_data="fj_add_start",
        )
    ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")])

    await call.message.edit_text(
        "\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
    )


@force_join_router.callback_query(F.data == "fj_add_start")
async def fj_add_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)

    await state.set_state(ForceJoinStates.waiting_chat_id)
    await call.message.answer(
        "1️⃣ **Send Channel Chat ID First**\n\n"
        "Send the channel **Chat ID** (e.g., `-1001234567890`) or `@username`.\n"
        "⚠️ Do not send an invite link here."
    )
    await call.answer()


@force_join_router.message(ForceJoinStates.waiting_chat_id)
async def fj_step1_chat_id(message: Message, state: FSMContext):
    user = get_user(message.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    chat_target, label, err = parse_force_join_chat_id_input(message.text or "")
    if err:
        return await message.answer(
            f"{err}\n\nPlease send only **Chat ID (`-100...`)** or `@username`:"
        )

    resolved_id = chat_target if isinstance(chat_target, int) else None
    if resolved_id is None and isinstance(chat_target, str):
        try:
            chat_info = await bot.get_chat(chat_target)
            resolved_id = int(chat_info.id)
            if getattr(chat_info, "title", None):
                label = chat_info.title
        except Exception as e:
            print(f"ForceJoin chat lookup warning for {chat_target}: {e}", flush=True)

    await state.update_data(
        fj_chat_target=chat_target,
        fj_resolved_id=resolved_id,
        fj_label=label,
    )
    await state.set_state(ForceJoinStates.waiting_invite_link)
    await message.answer(
        f"✅ Chat ID saved: `{chat_target}`\n\n"
        "2️⃣ **Now Send Channel Invite Link**\n"
        "Example: `https://t.me/+fp8isE1GrSE3OGZl` or `https://t.me/YourChannel`"
    )


@force_join_router.message(ForceJoinStates.waiting_invite_link)
async def fj_step2_invite_link(message: Message, state: FSMContext):
    user = get_user(message.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    invite_url, err = parse_force_join_invite_link_input(message.text or "")
    if err:
        return await message.answer(f"{err}\n\nPlease send a valid **Invite Link**:")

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

    total_ch = force_join_col.count_documents({})
    await send_activity_to_logs_gc(
        "Force Join Channel Added",
        [
            f"📢 **Channel:** {label} (`{chat_target}`)",
            f"🔗 **Link:** {invite_url}",
            f"📊 **Total Active:** `{total_ch}`",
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
        "✅ **Force Join Channel Saved!**\n\n"
        f"• Chat ID / Target: `{chat_target}`\n"
        f"• Invite Link: {invite_url}\n"
        f"• Total Active Channels: **{total_ch} (Unlimited)**",
        reply_markup=kb,
    )


@force_join_router.callback_query(F.data.startswith("fj_del_"))
async def fj_delete_channel(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    fj_id = int(call.data.split("_")[2])
    removed = force_join_col.find_one({"id": fj_id})
    force_join_col.delete_one({"id": fj_id})
    if removed:
        await send_activity_to_logs_gc(
            "Force Join Channel Removed",
            [f"🗑️ **Removed:** {removed.get('label')} (`{removed.get('chat_target')}`)"],
            actor_id=call.from_user.id,
        )
    await call.answer("🗑️ Channel deleted!", show_alert=True)
    await fj_admin_menu(call, state)


# ═══════════════ TELETHON LOGIN ═══════════════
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


# ═══════════════ MENU KEYBOARDS ═══════════════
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
            InlineKeyboardButton(text=t["sell_acc"], callback_data="sell_acc"),
        ],
        [
            InlineKeyboardButton(text=t["top_up"], callback_data="top_up"),
            InlineKeyboardButton(text=t["withdraw"], callback_data="user_withdraw"),
        ],
        [
            InlineKeyboardButton(text=t["profile"], callback_data="user_profile"),
            InlineKeyboardButton(text=t["referral"], callback_data="user_referral"),
        ],
        [
            InlineKeyboardButton(text=t["api_key"], callback_data="api_key"),
            InlineKeyboardButton(text=t["wishlist"], callback_data="user_wishlist"),
        ],
        [
            InlineKeyboardButton(text=t["daily_bonus"], callback_data="daily_bonus"),
            InlineKeyboardButton(text=t["history"], callback_data="user_history"),
        ],
        [
            InlineKeyboardButton(text=t["support"], callback_data="user_support"),
            InlineKeyboardButton(text=t["language"], callback_data="language"),
        ],
        [
            official_btn,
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
                InlineKeyboardButton(text="🏆 Contest", callback_data="admin_contest"),
            ],
            [
                InlineKeyboardButton(
                    text="📦 Manage Products", callback_data="admin_manage_prod"
                ),
                InlineKeyboardButton(
                    text="📥 Manage Stock", callback_data="admin_manage_stock"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="👤 Manage Users", callback_data="admin_manage_users"
                ),
                InlineKeyboardButton(
                    text="📁 Bulk Stock", callback_data="admin_bulk_stock"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📦 Add Product", callback_data="admin_add_prod"
                ),
                InlineKeyboardButton(
                    text="📥 Add Stock", callback_data="admin_add_stock"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="👤 Sell Requests", callback_data="admin_sell_reqs"
                ),
                InlineKeyboardButton(
                    text="💰 Top-up Requests", callback_data="admin_topup_reqs"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="💸 Withdraw Requests", callback_data="admin_withdraw_reqs"
                ),
                InlineKeyboardButton(
                    text="📱 Sold Accounts", callback_data="admin_sold_accs"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📢 Force Join", callback_data="admin_force_join"
                ),
                InlineKeyboardButton(
                    text="📜 Logs Channel / GC", callback_data="admin_logs_setup"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="💳 Set UPI ID", callback_data="admin_set_upi"
                ),
                InlineKeyboardButton(
                    text="🖼️ Set QR Code", callback_data="admin_set_qr"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🎬 Welcome Media", callback_data="admin_welcome_media"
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
    text = t["welcome"].format(
        name=tg_user.first_name,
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


# ═══════════════ START & SELF-BALANCE COMMANDS ═══════════════
@router.message(CommandStart(deep_link=True))
async def start_with_referral(message: Message, command: CommandObject):
    user = get_user(message.from_user.id)
    if user.get("is_banned") and not is_owner_or_admin(user["id"], user):
        return await message.answer("🚫 You are banned.")
    args = command.args
    if args and args.startswith("REF_"):
        try:
            referrer_id = int(args.split("_")[1])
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
    await send_welcome(message)


@router.message(CommandStart())
async def start_cmd(message: Message):
    await send_welcome(message)


@router.message(Command("addbal"))
async def owner_admin_self_add_balance(message: Message, command: CommandObject):
    user = get_user(message.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await message.answer("❌ This command is for Owner and Admins only.")

    raw_arg = (command.args or "").strip()
    try:
        amount = float(raw_arg)
        if amount <= 0:
            return await message.answer("❌ Amount must be greater than 0. Example: `/addbal 500`")
    except Exception:
        return await message.answer("❌ Invalid amount. Example: `/addbal 500`")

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
            f"👤 **Staff:** `{user['id']}`",
            f"💵 **Added:** `₹{amount:.2f}`",
            f"💳 **New Balance:** `₹{new_bal:.2f}`",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer(
        f"✅ **Added `₹{amount:.2f}` to your balance!**\n"
        f"💵 **Updated Balance:** `₹{new_bal:.2f}`"
    )


async def send_welcome(message: Message):
    user = get_user(message.from_user.id)
    if user.get("is_banned") and not is_owner_or_admin(user["id"], user):
        return await message.answer("🚫 You are banned.")
    if not await has_joined_all_force_join_channels(message.from_user.id, user):
        return await show_force_join_prompt(message, message.from_user.id, user)
    await deliver_welcome_menu(message, message.from_user, user)


@router.callback_query(F.data == "menu")
async def menu_cb(call: CallbackQuery):
    user = get_user(call.from_user.id)
    if not await has_joined_all_force_join_channels(call.from_user.id, user):
        return await show_force_join_prompt(
            call.message, call.from_user.id, user
        )
    try:
        await call.message.delete()
    except Exception:
        pass
    await deliver_welcome_menu(call.message, call.from_user, user)


# ═══════════════ USER HANDLERS ═══════════════
@router.callback_query(F.data == "admin_panel")
async def admin_panel_callback(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    await call.message.answer(
        "👑 **AAYU ACCOUNT STORE — Admin Panel** 👑",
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
        return await call.message.answer(f"📢 Official Channel: {cur_url}")
    cur_url = get_setting("official_channel_url") or "Not set"
    await state.set_state(AdminStates.set_official_channel)
    await call.message.answer(
        "📢 **Set New Official Channel**\n\n"
        f"Current Official Channel: `{cur_url}`\n\n"
        "Please send the new Official Channel link or `@username`:"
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
            "❌ Please send a valid channel link (`https://t.me/...`) or `@username`:"
        )
    set_setting("official_channel_url", val)
    await state.clear()
    await send_activity_to_logs_gc(
        "Official Channel Updated",
        [f"📢 **New Official Channel:** {val}"],
        actor_id=message.from_user.id,
    )
    await message.answer(f"✅ Official Channel updated: {val}")


@router.callback_query(F.data == "developer_btn")
async def developer_info(call: CallbackQuery):
    lines = [
        "🧑‍💻 **Bot Developer Info**",
        "",
        "👑 Store: **AAYU ACCOUNT STORE**",
        "📩 Bot Developer: @Kya_Karoge_Jaanke_Laadle",
        "⚠️ Policy: **No Refund After Purchase**",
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
    user = get_user(call.from_user.id)
    lines = [
        "👑 **Profile — AAYU ACCOUNT STORE**",
        "",
        f"ID: `{user['id']}`",
        f"Balance: `₹{float(user.get('balance', 0.0)):.2f}`",
        f"Referral Earnings: `₹{float(user.get('referral_earnings', 0.0)):.2f}`",
        "⚠️ Policy: **No Refund After Purchase**",
    ]
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "daily_bonus")
async def daily_bonus(call: CallbackQuery):
    user = get_user(call.from_user.id)
    now = utc_now()
    last_bonus = parse_dt(user.get("last_bonus_date"))
    if last_bonus and (now - last_bonus).days < 1:
        return await call.answer(
            "⏳ You already claimed today's bonus!", show_alert=True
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
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=REF_{call.from_user.id}"
    user = get_user(call.from_user.id)
    lines = [
        "🤝 **Referral Program**",
        "",
        "Invite friends and earn ₹1.00 per referral!",
        "",
        "🔗 Your Link:",
        f"`{ref_link}`",
        "",
        f"💰 Total Earnings: `₹{float(user.get('referral_earnings', 0.0)):.2f}`",
    ]
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "api_key")
async def show_api_key(call: CallbackQuery):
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
        "🔑 **Your API Key**",
        "",
        f"`{key_val}`",
        "",
        f"📌 Status: {status_val}",
        "",
        "📖 **Documentation:**",
        "Endpoint: `https://api.aayuaccountstore.com/v1/buy`",
        f"Headers: `X-API-Key: {key_val}`",
        "",
        "⚠️ Do not share your API key with anyone.",
    ]
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "language")
async def language_menu(call: CallbackQuery):
    user = get_user(call.from_user.id)
    users_col.update_one({"id": user["id"]}, {"$set": {"lang": "en"}})
    await call.answer("🌐 Bot language is set to English.", show_alert=True)


# --- TOP UP (INR) ---
@router.callback_query(F.data == "top_up")
async def top_up_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "Enter amount in INR you want to deposit (e.g., 100, 500):"
    )
    await state.set_state(UserTopUpStates.amount_inr)


@router.message(UserTopUpStates.amount_inr)
async def process_topup_amount(message: Message, state: FSMContext):
    try:
        inr_amount = float((message.text or "").strip())
        if inr_amount <= 0:
            return await message.answer("❌ Invalid amount. Please enter a number.")
    except ValueError:
        return await message.answer("❌ Invalid amount. Please enter a number.")
    upi_id = get_setting("upi_id")
    qr_code = get_setting("qr_code")
    if not upi_id and not qr_code:
        return await message.answer("❌ Admin hasn't set UPI ID yet.")
    await state.update_data(amount_inr=inr_amount)
    lines = [
        "💳 **Payment Details (INR)**",
        "",
        f"Amount: **₹{inr_amount:.2f} INR**",
        f"You get: **₹{inr_amount:.2f} INR**",
        "",
        f"UPI ID: `{upi_id or 'Not Set'}`",
        "",
        "👉 **Please pay and send the SCREENSHOT or UTR below.**",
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
        "🔔 **New Top-Up Request!**",
        "",
        f"User ID: `{message.from_user.id}`",
        f"Amount: **₹{amount_inr:.2f} INR**",
        f"UTR/Note: `{utr_text}`",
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
        "✅ Request submitted! Admin will verify and add balance soon."
    )
    await state.clear()


# --- WITHDRAW (INR) ---
@router.callback_query(F.data == "user_withdraw")
async def withdraw_start(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    await call.message.answer(
        f"Your Balance: ₹{float(user.get('balance', 0.0)):.2f}\n\n"
        f"Enter amount in INR to withdraw (Min ₹50.00):"
    )
    await state.set_state(UserWithdrawStates.amount)


@router.message(UserWithdrawStates.amount)
async def process_withdraw_amount(message: Message, state: FSMContext):
    try:
        amt = float((message.text or "").strip())
        user = get_user(message.from_user.id)
        if amt < 50.0 or amt > float(user.get("balance", 0.0)):
            return await message.answer(
                "❌ Invalid amount or insufficient balance (Min ₹50.00)."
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
        "🔔 **Withdraw Request**",
        f"User: `{message.from_user.id}`",
        f"Amount: ₹{data['amount']:.2f}",
        f"UPI: `{message.text}`",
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
    await message.answer("✅ Withdrawal request sent to admin.")
    await state.clear()


# --- SELL ACCOUNT (INR) ---
@router.callback_query(F.data == "sell_acc")
async def sell_acc_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "Enter Your Phone Number (with country code, e.g., +919876543210):"
    )
    await state.set_state(UserSellStates.sell_phone)


@router.message(UserSellStates.sell_phone)
async def sell_phone(message: Message, state: FSMContext):
    phone = message.text
    try:
        parsed = phonenumbers.parse(phone, None)
        country = phonenumbers.region_code_for_number(parsed)
        price = PRICE_GUIDE.get(country, 18.0)
    except Exception:
        return await message.answer("❌ Invalid phone number. Use country code.")
    await state.update_data(phone=phone, price=price, country=country)
    lines = [
        f"🌍 Country: {country}",
        f"💰 Our Offer: ₹{price:.2f}",
        "",
        "Do you want to sell?",
    ]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Accept", callback_data="confirm_sell_yes"
                ),
                InlineKeyboardButton(
                    text="❌ Cancel", callback_data="confirm_sell_no"
                ),
            ]
        ]
    )
    await message.answer("\n".join(lines), reply_markup=kb)
    await state.set_state(UserSellStates.confirm_sell)


@router.callback_query(F.data == "confirm_sell_yes")
async def confirm_sell_yes(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await call.message.edit_text("⏳ Sending OTP...")
    try:
        client, phone_code_hash = await start_telethon_login(
            data["phone"], API_ID, API_HASH
        )
        await state.update_data(client=client, phone_code_hash=phone_code_hash)
        await call.message.answer("Enter OTP:")
        await state.set_state(UserSellStates.sell_otp)
    except Exception as e:
        await call.message.answer(f"❌ Error: {e}")
        await state.clear()


@router.callback_query(F.data == "confirm_sell_no")
async def confirm_sell_no(call: CallbackQuery, state: FSMContext):
    await call.message.edit_text("❌ Selling cancelled.")
    await state.clear()


@router.message(UserSellStates.sell_otp)
async def sell_otp(message: Message, state: FSMContext):
    data = await state.get_data()
    client = data["client"]
    try:
        session = await verify_telethon_otp(
            client, data["phone"], message.text, data["phone_code_hash"]
        )
        await setup_new_2fa_and_save(client, data, message, session, state)
    except errors.SessionPasswordNeededError:
        await message.answer("🔐 2FA Detected. Enter current 2FA Password:")
        await state.set_state(UserSellStates.sell_2fa)
    except Exception as e:
        await message.answer(f"❌ Invalid OTP: {e}")


@router.message(UserSellStates.sell_2fa)
async def sell_2fa(message: Message, state: FSMContext):
    data = await state.get_data()
    client = data["client"]
    try:
        await client.sign_in(password=message.text)
        session = client.session.save()
        await setup_new_2fa_and_save(client, data, message, session, state)
    except Exception as e:
        await message.answer(f"❌ Wrong 2FA: {e}")


async def setup_new_2fa_and_save(client, data, message, session, state: FSMContext):
    new_2fa = str(random.randint(100000, 999999))
    try:
        await client.edit_2fa(new_password=new_2fa)
    except Exception:
        pass
    req_id = get_next_id("sell_requests")
    sell_reqs_col.insert_one({
        "id": req_id,
        "user_id": message.from_user.id,
        "phone": data["phone"],
        "session_string": session,
        "price_inr": data["price"],
        "status": "Pending",
    })
    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Approve", callback_data=f"sell_appr_{req_id}"
                ),
                InlineKeyboardButton(
                    text="❌ Reject", callback_data=f"sell_rej_{req_id}"
                ),
            ]
        ]
    )
    sell_lines = [
        "🔔 **Sell Request**",
        f"User: `{message.from_user.id}`",
        f"Phone: `{data['phone']}`",
        f"Price: ₹{data['price']:.2f}",
        f"New 2FA: `{new_2fa}`",
    ]
    await send_to_owner_and_admins("\n".join(sell_lines), reply_markup=admin_kb)
    await message.answer(
        f"✅ Verified! 2FA set to `{new_2fa}`.\n\n"
        f"👉 **Please LOGOUT from your Telegram app now.** "
        f"Wait for admin approval."
    )
    await state.clear()
    await client.disconnect()


# --- BUY ACCOUNT (CATEGORY -> COUNTRY WITH PRICES -> EXACT STOCK LEFT + ALERTS) ---
def _get_prod_price(p: dict) -> float:
    if "price_inr" in p and p["price_inr"] is not None:
        return float(p["price_inr"])
    return float(p.get("price_usd", 0.0))


def _get_prod_category(p: dict) -> str:
    return (p.get("category") or "General Accounts").strip()


def _format_sold_account_message(
    product: dict,
    stock: dict,
    remaining_stock: int,
    latest_otp: str | None,
) -> str:
    acc_title = stock.get("title") or product["name"]
    two_fa = stock.get("password_2fa")
    otp_display = f"`{latest_otp}`" if latest_otp else "`Not received yet`"
    lines = [
        "✅ **Account Sold Successfully**",
        "",
        f"🏷️ Title: **{acc_title}**",
        f"🌍 Country: `{product['country']}`",
        f"📱 Phone Number: `{stock['phone']}`",
    ]
    if two_fa:
        lines.append(f"🔐 2FA Password: `{two_fa}`")
    lines.extend([
        f"🔑 Latest OTP: {otp_display}",
        f"📦 **Available Accounts in Stock:** `{remaining_stock}`",
        "",
        "⚠️ **No Refund After Purchase**",
    ])
    return "\n".join(lines)


@router.callback_query(F.data == "buy_acc")
async def buy_acc_menu(call: CallbackQuery):
    products = list(products_col.find({}))
    if not products:
        return await call.message.answer("❌ No products available.")

    categories = []
    for p in products:
        cat = _get_prod_category(p)
        if cat not in categories:
            categories.append(cat)

    kb = []
    for idx, cat in enumerate(categories):
        kb.append([
            InlineKeyboardButton(
                text=f"📂 {cat}", callback_data=f"buy_cat_{idx}"
            )
        ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="menu")])
    await call.message.answer(
        "🛒 **Select a Category:**",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


@router.callback_query(F.data.startswith("buy_cat_"))
async def buy_category_countries(call: CallbackQuery):
    cat_idx = int(call.data.split("_")[2])
    products = list(products_col.find({}))
    categories = []
    for p in products:
        cat = _get_prod_category(p)
        if cat not in categories:
            categories.append(cat)

    if cat_idx < 0 or cat_idx >= len(categories):
        return await call.answer("❌ Category not found.", show_alert=True)

    selected_cat = categories[cat_idx]
    cat_products = [
        p for p in products if _get_prod_category(p) == selected_cat
    ]
    if not cat_products:
        return await call.message.answer("❌ No countries in this category.")

    price_lines = [f"📂 **{selected_cat} — Country Prices:**", ""]
    kb = []
    for p in cat_products:
        price = _get_prod_price(p)
        country = p.get("country") or "Unknown"
        avail_cnt = stock_col.count_documents(
            {"product_id": p["id"], "status": "Available"}
        )
        price_lines.append(
            f"🌍 **{country}** — `₹{price:.2f}` ({avail_cnt} in stock)"
        )
        kb.append([
            InlineKeyboardButton(
                text=f"🌍 {country} — ₹{price:.2f} ({avail_cnt} left)",
                callback_data=f"view_prod_{p['id']}",
            )
        ])

    kb.append([InlineKeyboardButton(text="🔙 Categories", callback_data="buy_acc")])
    await call.message.edit_text(
        "\n".join(price_lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb)
    )


@router.callback_query(F.data.startswith("view_prod_"))
async def view_product(call: CallbackQuery):
    prod_id = int(call.data.split("_")[2])
    product = products_col.find_one({"id": prod_id})
    if not product:
        return await call.answer("❌ Product not found.", show_alert=True)
    price = _get_prod_price(product)
    desc = product.get("description") or "No description provided."
    avail_cnt = stock_col.count_documents(
        {"product_id": prod_id, "status": "Available"}
    )
    lines = [
        f"📦 **{product['name']}**",
        "",
        f"📂 Category: `{_get_prod_category(product)}`",
        f"🌍 Country: `{product['country']}`",
        f"💵 Price: `₹{price:.2f}`",
        f"📊 Available in Stock: `{avail_cnt}`",
        "",
        "📝 **Description:**",
        desc,
        "",
        "⚠️ **No Refund After Purchase**",
    ]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Confirm Buy", callback_data=f"confirm_buy_{prod_id}"
                ),
                InlineKeyboardButton(text="❌ Cancel", callback_data="buy_acc"),
            ],
            [
                InlineKeyboardButton(
                    text="⭐ Add to Wishlist",
                    callback_data=f"wishlist_add_{prod_id}",
                )
            ],
        ]
    )
    await call.message.edit_text("\n".join(lines), reply_markup=kb)


@router.callback_query(F.data.startswith("confirm_buy_"))
async def confirm_buy(call: CallbackQuery):
    prod_id = int(call.data.split("_")[2])
    product = products_col.find_one({"id": prod_id})
    if not product:
        return await call.answer("❌ Product not found.", show_alert=True)
    price = _get_prod_price(product)
    user = get_user(call.from_user.id)
    if float(user.get("balance", 0.0)) < price:
        return await call.answer(
            f"❌ Insufficient balance! Need ₹{price:.2f}",
            show_alert=True,
        )
    available_stocks = list(
        stock_col.find({"product_id": prod_id, "status": "Available"})
    )
    if not available_stocks:
        await notify_low_or_empty_stock(product, 0)
        return await call.message.answer("😔 Out of stock.")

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
                    text="🔄 Refresh Latest OTP",
                    callback_data=f"get_otp_{stock['id']}",
                )
            ]
        ]
    )
    await call.message.edit_text(sold_text, reply_markup=kb)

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
            f"⭐ **Rate your experience!**\n\n"
            f"You purchased `{acc_title}`. Please rate from 1 to 5 stars:"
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
            "⚠️ **LOW RATING ALERT!**",
            "",
            f"👤 User: `{call.from_user.id}`",
            f"📦 Product: {prod_name}",
            f"⭐ Rating: {score} Star",
        ]
        await send_to_owner_and_admins("\n".join(rate_lines))


@router.callback_query(F.data.startswith("get_otp_"))
async def fetch_otp(call: CallbackQuery):
    stock_id = int(call.data.split("_")[2])
    stock = stock_col.find_one({"id": stock_id})
    if not stock:
        return await call.message.answer("❌ Account record not found.")
    await call.answer("⏳ Checking latest OTP...")
    otp = await fetch_otp_from_tgshark(stock["phone"])
    if otp:
        product = products_col.find_one({"id": stock.get("product_id")}) or {
            "country": "INDIA"
        }
        has_2fa = bool(stock.get("password_2fa"))
        await broadcast_purchase_log(
            product, stock["phone"], otp_code=str(otp), has_2fa=has_2fa
        )
        resp = f"🔑 **Latest OTP:** `{otp}`\n"
        if has_2fa:
            resp += f"🔐 **2FA Password:** `{stock['password_2fa']}`"
        await call.message.answer(resp)
    else:
        await call.message.answer(
            "❌ No new OTP received yet. Please wait a few seconds and try again."
        )


@router.callback_query(F.data == "user_history")
async def user_history(call: CallbackQuery):
    txs = list(
        transactions_col.find({"user_id": call.from_user.id})
        .sort("date", -1)
        .limit(10)
    )
    if not txs:
        return await call.message.answer("📜 No transactions yet.")
    lines = ["📜 **Last 10 Transactions**", ""]
    for t in txs:
        dt_obj = parse_dt(t.get("date")) or utc_now()
        dt = dt_obj.strftime("%m-%d %H:%M")
        lines.append(
            f"`{dt}` | {t['type']} | ₹{float(t['amount']):.2f} | {t['status']}"
        )
    await call.message.answer("\n".join(lines))


@router.callback_query(F.data == "user_support")
async def support_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "📩 **Support Ticket**\n\n"
        "Please type your problem or query. Admin will reply shortly:"
    )
    await state.set_state(UserSupportStates.waiting_message)


@router.message(UserSupportStates.waiting_message)
async def support_send(message: Message, state: FSMContext):
    await state.clear()
    ticket_id = random.randint(1000, 9999)
    sup_lines = [
        f"🎫 **New Support Ticket #{ticket_id}**",
        "",
        f"👤 User: {message.from_user.first_name} (`{message.from_user.id}`)",
        f"📝 Message: {message.text}",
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
        f"✅ Ticket #{ticket_id} submitted! Admin will reply soon."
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
            data["reply_to"], f"📩 **Support Reply:**\n\n{message.text}"
        )
        await message.answer("✅ Reply sent!")
    except Exception as e:
        await message.answer(f"❌ Error: {e}")
    await state.clear()


@router.callback_query(F.data.startswith("wishlist_add_"))
async def add_to_wishlist(call: CallbackQuery):
    prod_id = call.data.split("_")[2]
    user = get_user(call.from_user.id)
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
    user = get_user(call.from_user.id)
    if not user.get("wishlist"):
        return await call.message.answer("⭐ Your wishlist is empty.")
    lines = ["⭐ **Your Wishlist**", ""]
    for pid in user["wishlist"].split(","):
        if pid.isdigit():
            p = products_col.find_one({"id": int(pid)})
            if p:
                lines.append(f"📦 {p['name']} - ₹{_get_prod_price(p):.2f}")
    await call.message.answer("\n".join(lines))


# ═══════════════ ADMIN HANDLERS ═══════════════
@router.callback_query(F.data == "admin_back")
async def admin_back(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.answer(
        "👑 **AAYU ACCOUNT STORE — Admin Panel** 👑",
        reply_markup=admin_panel_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "admin_stats")
async def admin_stats(call: CallbackQuery):
    total_users = users_col.count_documents({})
    bal_agg = list(
        users_col.aggregate(
            [{"$group": {"_id": None, "total": {"$sum": "$balance"}}}]
        )
    )
    total_balance = float(bal_agg[0]["total"]) if bal_agg else 0.0
    total_sold = stock_col.count_documents({"status": "Sold"})
    pending_sells = sell_reqs_col.count_documents({"status": "Pending"})
    pending_topups = topup_reqs_col.count_documents({"status": "Pending"})
    pending_wd = withdraw_reqs_col.count_documents({"status": "Pending"})
    stat_lines = [
        "📊 **Bot Statistics**",
        "",
        f"👥 Users: `{total_users}`",
        f"💰 Balance in System: `₹{total_balance:.2f}`",
        f"📦 Accounts Sold: `{total_sold}`",
        f"⏳ Pending Sells: `{pending_sells}`",
        f"⏳ Pending Top-ups: `{pending_topups}`",
        f"⏳ Pending Withdrawals: `{pending_wd}`",
    ]
    await call.message.answer("\n".join(stat_lines))


# --- LOGS CHANNEL & LOGS GC MANAGER ---
@router.callback_query(F.data == "admin_logs_setup")
async def admin_logs_setup(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()
    logs_ch = get_setting("logs_channel_id") or "Not Set"
    logs_gc = get_setting("logs_group_id") or "Not Set"
    text = (
        "📜 **Logs Channel & Logs GC Manager**\n\n"
        f"📢 **Purchase Logs Channel:** `{logs_ch}`\n"
        f"👥 **Activity & Purchase Logs GC:** `{logs_gc}`\n\n"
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
        "📢 **Send Logs Channel ID or @username**\n"
        "Example: `-1001234567890` or `@YourLogsChannel`"
    )
    await call.answer()


@router.message(AdminStates.set_logs_channel)
async def save_logs_channel(message: Message, state: FSMContext):
    val = (message.text or "").strip()
    if not val:
        return await message.answer("❌ Cannot be empty. Send Channel ID or `@username`:")
    set_setting("logs_channel_id", val)
    await state.clear()
    await send_activity_to_logs_gc(
        "Logs Channel Configured",
        [f"📢 **Logs Channel:** `{val}`"],
        actor_id=message.from_user.id,
    )
    await message.answer(f"✅ Logs Channel set to: `{val}`")


@router.callback_query(F.data == "set_logs_gc_btn")
async def set_logs_gc_btn(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.set_logs_group)
    await call.message.answer(
        "👥 **Send Logs Group (GC) ID or @username**\n"
        "Example: `-1009876543210` or `@YourLogsGroup`"
    )
    await call.answer()


@router.message(AdminStates.set_logs_group)
async def save_logs_group(message: Message, state: FSMContext):
    val = (message.text or "").strip()
    if not val:
        return await message.answer("❌ Cannot be empty. Send Group ID or `@username`:")
    set_setting("logs_group_id", val)
    await state.clear()
    await send_activity_to_logs_gc(
        "Logs GC Connected",
        [f"👥 **Logs GC Target:** `{val}`", "✨ All activity & purchase logs active!"],
        actor_id=message.from_user.id,
    )
    await message.answer(f"✅ Logs GC set to: `{val}`")


# --- ADD PRODUCT (INR) ---
@router.callback_query(F.data == "admin_add_prod")
async def add_prod_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Enter Product Name:")
    await state.set_state(AdminStates.add_prod_name)


@router.message(AdminStates.add_prod_name)
async def add_prod_name(message: Message, state: FSMContext):
    await state.update_data(prod_name=message.text)
    await message.answer("Enter Product Description:")
    await state.set_state(AdminStates.add_prod_desc)


@router.message(AdminStates.add_prod_desc)
async def add_prod_desc(message: Message, state: FSMContext):
    await state.update_data(prod_desc=message.text)
    await message.answer("Enter Price in INR (e.g., 25, 50):")
    await state.set_state(AdminStates.add_prod_price)


@router.message(AdminStates.add_prod_price)
async def add_prod_price(message: Message, state: FSMContext):
    try:
        price_inr = float((message.text or "").strip())
    except Exception:
        return await message.answer("❌ Invalid price.")
    await state.update_data(price_inr=price_inr)
    await message.answer("Enter Country Name:")
    await state.set_state(AdminStates.add_prod_country)


@router.message(AdminStates.add_prod_country)
async def add_prod_country(message: Message, state: FSMContext):
    data = await state.get_data()
    prod_name = data["prod_name"]
    country = (message.text or "").strip()
    price_inr = float(data["price_inr"])
    products_col.insert_one({
        "id": get_next_id("products"),
        "name": prod_name,
        "category": "Fresh Accounts",
        "country": country,
        "price_inr": price_inr,
        "description": data.get("prod_desc"),
    })
    await send_activity_to_logs_gc(
        "New Product Added",
        [
            f"📦 **Product:** `{prod_name}`",
            f"🌍 **Country:** `{country}`",
            f"💵 **Price:** `₹{price_inr:.2f}`",
        ],
        actor_id=message.from_user.id,
    )
    await message.answer("✅ Product added!")
    await state.clear()


# --- ADD STOCK (CATEGORY -> COUNTRY -> TITLE -> ACCOUNT) ---
@router.callback_query(F.data == "admin_add_stock")
async def add_stock_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    products = list(products_col.find({}))
    categories = []
    for p in products:
        cat = _get_prod_category(p)
        if cat not in categories:
            categories.append(cat)
    if "Fresh Accounts" not in categories:
        categories.insert(0, "Fresh Accounts")

    await state.update_data(stock_categories=categories)
    kb = []
    for idx, cat in enumerate(categories):
        kb.append([
            InlineKeyboardButton(
                text=f"📂 {cat}", callback_data=f"st_cat_{idx}"
            )
        ])
    kb.append([
        InlineKeyboardButton(
            text="➕ Create New Category", callback_data="st_new_cat"
        )
    ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")])
    await call.message.answer(
        "📂 **Select or Create a Category** (e.g., `Fresh Accounts`):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )
    await call.answer()


@router.callback_query(F.data == "st_new_cat")
async def st_new_cat_prompt(call: CallbackQuery, state: FSMContext):
    await call.message.answer("Enter New Category Name (e.g., `Fresh Accounts`):")
    await state.set_state(AdminStates.add_stock_new_category)
    await call.answer()


@router.message(AdminStates.add_stock_new_category)
async def st_new_cat_save(message: Message, state: FSMContext):
    cat_name = (message.text or "").strip()
    if not cat_name:
        return await message.answer("❌ Category name cannot be empty.")
    await _show_countries_for_category(message, state, cat_name)


@router.callback_query(F.data.startswith("st_cat_"))
async def st_select_existing_cat(call: CallbackQuery, state: FSMContext):
    cat_idx = int(call.data.split("_")[2])
    data = await state.get_data()
    categories = data.get("stock_categories") or ["Fresh Accounts"]
    if cat_idx < 0 or cat_idx >= len(categories):
        return await call.answer("❌ Invalid category.", show_alert=True)
    cat_name = categories[cat_idx]
    await _show_countries_for_category(call.message, state, cat_name)
    await call.answer()


async def _show_countries_for_category(
    message: Message, state: FSMContext, cat_name: str
):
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
    await message.answer(
        f"📂 **Category:** `{cat_name}`\n"
        "Select an existing country or add a new country (e.g., `Colombia` or `CO`):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


@router.callback_query(F.data == "st_add_country")
async def st_add_country_prompt(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "Enter Country Name or Code (e.g., `Colombia` or `CO`):"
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
        f"Enter Price in INR for **{raw_country}** (Suggested: `₹{default_price:.2f}`):"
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
    cat_name = data.get("st_category") or "Fresh Accounts"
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
    await message.answer(
        f"✅ Country **{country_name}** added under `{cat_name}` (`₹{price_inr:.2f}`).\n\n"
        "Enter a **Title** above the account (e.g., `Fresh Colombia TG`):"
    )
    await state.set_state(AdminStates.add_stock_title)


@router.callback_query(F.data.startswith("st_prod_"))
async def st_select_existing_country(call: CallbackQuery, state: FSMContext):
    prod_id = int(call.data.split("_")[2])
    prod = products_col.find_one({"id": prod_id})
    if not prod:
        return await call.answer("❌ Country product not found.", show_alert=True)
    await state.update_data(
        product_id=prod_id, st_country=prod.get("country") or "Unknown"
    )
    await call.message.answer(
        f"🌍 Selected **{prod.get('country')}**.\n\n"
        "Enter a **Title** above the account (e.g., `Fresh Account`):"
    )
    await state.set_state(AdminStates.add_stock_title)
    await call.answer()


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
        await message.answer(f"❌ Error: {e}")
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
            "category": data.get("st_category") or "Fresh Accounts",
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
                f"🏷️ **Title:** `{title_val}`",
                f"📂 **Category:** `{data.get('st_category') or 'Fresh Accounts'}`",
                f"🌍 **Country:** `{data.get('st_country') or 'Unknown'}`",
                f"📱 **Number:** `{mask_phone_number(data['phone'])}`",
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
        await message.answer(f"❌ Error: {e}")


@router.message(AdminStates.add_stock_2fa)
async def add_stock_verify_2fa(message: Message, state: FSMContext):
    data = await state.get_data()
    try:
        session = await verify_telethon_2fa(data["client"], message.text)
        title_val = data.get("stock_title") or "Account"
        stock_col.insert_one({
            "id": get_next_id("stock_accounts"),
            "product_id": data["product_id"],
            "category": data.get("st_category") or "Fresh Accounts",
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
                f"🏷️ **Title:** `{title_val}`",
                f"📂 **Category:** `{data.get('st_category') or 'Fresh Accounts'}`",
                f"🌍 **Country:** `{data.get('st_country') or 'Unknown'}`",
                f"📱 **Number:** `{mask_phone_number(data['phone'])}`",
            ],
            actor_id=message.from_user.id,
        )
        await message.answer("✅ Stock with 2FA added!")
        await state.clear()
        await data["client"].disconnect()
    except Exception as e:
        await message.answer(f"❌ Error: {e}")


# --- BULK STOCK UPLOAD ---
@router.callback_query(F.data == "admin_bulk_stock")
async def bulk_stock_start(call: CallbackQuery, state: FSMContext):
    await call.message.answer(
        "📁 **Bulk Stock Upload**\n\n"
        "Send a `.txt` file with one entry per line in this format:\n"
        "`phone,session_string,2fa_password,title`"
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
            two_fa = parts[2].strip() if len(parts) > 2 and parts[2].strip() else None
            title_val = parts[3].strip() if len(parts) > 3 and parts[3].strip() else "Account"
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
        [f"➕ **Added:** `{added}`", f"❌ **Failed:** `{failed}`"],
        actor_id=message.from_user.id,
    )
    await message.answer(
        f"✅ **Bulk Upload Complete!**\n\n➕ Added: {added}\n❌ Failed: {failed}"
    )
    await state.clear()


# --- MANAGE PRODUCTS ---
@router.callback_query(F.data == "admin_manage_prod")
async def manage_prod_list(call: CallbackQuery):
    prods = list(products_col.find({}))
    if not prods:
        return await call.message.answer("❌ No products.")
    kb = [
        [
            InlineKeyboardButton(
                text=f"{p['name']} (₹{_get_prod_price(p):.2f})",
                callback_data=f"mng_prod_{p['id']}",
            )
        ]
        for p in prods
    ]
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_back")])
    await call.message.answer(
        "Manage Products:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


@router.callback_query(F.data.startswith("mng_prod_"))
async def manage_prod_options(call: CallbackQuery):
    pid = int(call.data.split("_")[2])
    kb = [
        [
            InlineKeyboardButton(text="✏️ Name", callback_data=f"edit_pname_{pid}"),
            InlineKeyboardButton(
                text="💵 Price", callback_data=f"edit_pprice_{pid}"
            ),
        ],
        [
            InlineKeyboardButton(
                text="🌍 Country", callback_data=f"edit_pcountry_{pid}"
            ),
            InlineKeyboardButton(
                text="📝 Description", callback_data=f"edit_pdesc_{pid}"
            ),
        ],
        [InlineKeyboardButton(text="🗑️ Delete", callback_data=f"del_prod_{pid}")],
        [
            InlineKeyboardButton(
                text="🔙 Back", callback_data="admin_manage_prod"
            )
        ],
    ]
    await call.message.edit_text(
        f"Managing Product ID: `{pid}`",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )


@router.callback_query(F.data.startswith("edit_pdesc_"))
async def edit_pdesc(call: CallbackQuery, state: FSMContext):
    await state.update_data(prod_id=int(call.data.split("_")[2]))
    await call.message.answer("Enter new Description:")
    await state.set_state(AdminStates.edit_desc)


@router.message(AdminStates.edit_desc)
async def save_pdesc(message: Message, state: FSMContext):
    data = await state.get_data()
    products_col.update_one(
        {"id": data["prod_id"]}, {"$set": {"description": message.text}}
    )
    await send_activity_to_logs_gc(
        "Product Description Updated",
        [f"📦 **Product ID:** `{data['prod_id']}`"],
        actor_id=message.from_user.id,
    )
    await message.answer("✅ Description Updated!")
    await state.clear()


@router.callback_query(F.data.startswith("del_prod_"))
async def del_prod(call: CallbackQuery):
    pid = int(call.data.split("_")[2])
    prod = products_col.find_one({"id": pid})
    stock_col.delete_many({"product_id": pid})
    products_col.delete_one({"id": pid})
    await send_activity_to_logs_gc(
        "Product Deleted",
        [f"🗑️ **Product:** `{prod.get('name') if prod else pid}` (`#{pid}`)"],
        actor_id=call.from_user.id,
    )
    await call.message.answer("🗑️ Deleted!")


# --- MANAGE STOCK ---
@router.callback_query(F.data == "admin_manage_stock")
async def manage_stock_list(call: CallbackQuery):
    prods = list(products_col.find({}))
    kb = []
    for p in prods:
        cnt = stock_col.count_documents(
            {"product_id": p["id"], "status": "Available"}
        )
        kb.append([
            InlineKeyboardButton(
                text=f"{p['name']} ({cnt} in stock)",
                callback_data=f"mng_stock_{p['id']}",
            )
        ])
    kb.append([InlineKeyboardButton(text="🔙 Back", callback_data="admin_back")])
    await call.message.answer(
        "Select product to view stock:",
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
        [f"🗑️ **Number:** `{mask_phone_number(st.get('phone')) if st else sid}`"],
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
        "👤 **User Profile**",
        f"ID: `{user['id']}`",
        f"Balance: `₹{float(user.get('balance', 0.0)):.2f}`",
        f"Banned: `{user.get('is_banned', False)}`",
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
        [f"🚫 **User ID:** `{uid}`"],
        actor_id=call.from_user.id,
    )
    await call.message.answer("🚫 User Banned!")
    await bot.send_message(uid, "🚫 You have been banned.")


@router.callback_query(F.data == "usr_unban")
async def unban_user(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    uid = data["target_uid"]
    users_col.update_one({"id": uid}, {"$set": {"is_banned": False}})
    await send_activity_to_logs_gc(
        "User Unbanned",
        [f"✅ **User ID:** `{uid}`"],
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
            [f"👤 **User ID:** `{uid}`", f"➕ **Amount:** `₹{amt:.2f}`"],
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
            [f"👤 **User ID:** `{uid}`", f"➖ **Amount:** `₹{amt:.2f}`"],
            actor_id=message.from_user.id,
        )
        await message.answer(f"✅ Deducted ₹{amt:.2f}.")
    except Exception:
        await message.answer("❌ Invalid amount.")
    await state.clear()


@router.callback_query(F.data.startswith("sell_appr_"))
async def approve_sell(call: CallbackQuery):
    req_id = int(call.data.split("_")[2])
    req = sell_reqs_col.find_one({"id": req_id})
    if req and req.get("status") == "Pending":
        price_inr = float(req.get("price_inr") or req.get("price_usd") or 0.0)
        sell_reqs_col.update_one(
            {"id": req_id}, {"$set": {"status": "Approved"}}
        )
        get_user(req["user_id"])
        users_col.update_one(
            {"id": req["user_id"]}, {"$inc": {"balance": price_inr}}
        )
        log_transaction(req["user_id"], "Sell Account", price_inr)
        stock_col.insert_one({
            "id": get_next_id("stock_accounts"),
            "product_id": 1,
            "phone": req["phone"],
            "session_string": req["session_string"],
            "password_2fa": None,
            "status": "Available",
        })
        await send_activity_to_logs_gc(
            "Sell Request Approved",
            [
                f"👤 **Seller:** `{req['user_id']}`",
                f"📱 **Number:** `{mask_phone_number(req['phone'])}`",
                f"💵 **Payout:** `₹{price_inr:.2f}`",
            ],
            actor_id=call.from_user.id,
        )
        await call.message.edit_text("✅ Approved & Added to Stock.")
        await bot.send_message(
            req["user_id"],
            f"🎉 Account approved! ₹{price_inr:.2f} added to balance.",
        )


@router.callback_query(F.data.startswith("sell_rej_"))
async def reject_sell(call: CallbackQuery):
    req_id = int(call.data.split("_")[2])
    req = sell_reqs_col.find_one({"id": req_id})
    if req:
        sell_reqs_col.update_one(
            {"id": req_id}, {"$set": {"status": "Rejected"}}
        )
        await send_activity_to_logs_gc(
            "Sell Request Rejected",
            [f"👤 **Seller:** `{req['user_id']}`", f"📋 **Req ID:** `#{req_id}`"],
            actor_id=call.from_user.id,
        )
        await call.message.edit_text("❌ Rejected.")
        await bot.send_message(req["user_id"], "😔 Your account was rejected.")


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
                f"👤 **User ID:** `{req['user_id']}`",
                f"💵 **Amount:** `₹{amount_inr:.2f}`",
                f"🧾 **UTR:** `{req.get('utr') or 'N/A'}`",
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
                f"👤 **User ID:** `{req['user_id']}`",
                f"💵 **Amount:** `₹{float(req.get('amount_inr') or 0.0):.2f}`",
            ],
            actor_id=call.from_user.id,
        )
        try:
            await call.message.edit_text("❌ Rejected.")
        except Exception:
            await call.message.answer("❌ Rejected.")
        await bot.send_message(req["user_id"], "😔 Top-up rejected.")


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
            [f"👤 **User ID:** `{req['user_id']}`", f"💸 **Amount:** `₹{amt_inr:.2f}`"],
            actor_id=call.from_user.id,
        )
        await call.message.edit_text("✅ Withdrawal Approved.")
        await bot.send_message(
            req["user_id"],
            (
                f"✅ Withdrawal of ₹{amt_inr:.2f} approved! "
                f"Admin will pay to your UPI soon."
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
            [f"👤 **User ID:** `{req['user_id']}`", f"📋 **Req ID:** `#{req_id}`"],
            actor_id=call.from_user.id,
        )
        await call.message.edit_text("❌ Withdrawal Rejected.")
        await bot.send_message(req["user_id"], "😔 Your withdrawal was rejected.")


# --- SET UPI ID (SHOW PREVIOUS + OPTION TO ADD NEW) ---
@router.callback_query(F.data == "admin_set_upi")
async def set_upi_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    cur_upi = get_setting("upi_id")
    msg = (
        f"💳 **Saved UPI ID:** `{cur_upi}`\n\nClick below to add a new UPI ID:"
        if cur_upi
        else "💳 **Saved UPI ID:** `Not set`\n\nClick below to add a new UPI ID:"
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
        [f"💳 **New UPI:** `{upi_val}`"],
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
            caption="🖼️ **Saved QR Code**\n\nClick below to add a new QR Code:",
            reply_markup=kb,
        )
    else:
        await call.message.answer(
            "🖼️ **Saved QR Code:** `Not set`\n\nClick below to add a new QR Code:",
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
        ["🖼️ **Status:** `New QR Code Saved`"],
        actor_id=message.from_user.id,
    )
    await message.answer("✅ QR Code Updated!")
    await state.clear()


# --- WELCOME MEDIA SETTER (MP4 VIDEO OR PHOTO) ---
@router.callback_query(F.data == "admin_welcome_media")
async def admin_welcome_media_menu(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.clear()

    media_type = get_setting("welcome_media_type")
    media_file_id = get_setting("welcome_media_file_id")
    status_str = f"`{media_type.upper()}`" if (media_type and media_file_id) else "`None (Text Only)`"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎬 Set MP4 Video / Photo", callback_data="welcome_media_upload"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗑️ Remove Media (Text Only)", callback_data="welcome_media_clear"
                )
            ],
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin_panel")],
        ]
    )

    intro_text = (
        "🎬 **Welcome Message Media Settings**\n\n"
        f"• Current Media: {status_str}\n"
        "• Send an **MP4 Video** or **Photo** to show with the welcome message.\n"
        "• Developer credit (`@Kya_Karoge_Jaanke_Laadle`) & No Refund rule stay active."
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
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    await state.set_state(AdminStates.set_welcome_media)
    await call.message.answer(
        "🎬 **Send Your Welcome MP4 Video or Photo Now**\n\n"
        "Bas apni **MP4 video** (ya pic) yahan bhej de — bot use welcome message ke saath set kar dega."
    )
    await call.answer()


@router.message(AdminStates.set_welcome_media, F.video)
async def save_welcome_video(message: Message, state: FSMContext):
    user = get_user(message.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    file_id = message.video.file_id
    set_setting("welcome_media_type", "video")
    set_setting("welcome_media_file_id", file_id)
    await state.clear()

    await send_activity_to_logs_gc(
        "Welcome MP4 Video Updated",
        ["🎬 **Type:** `MP4 VIDEO`", "✅ **Welcome Screen:** `Active`"],
        actor_id=message.from_user.id,
    )
    await message.answer_video(
        video=file_id,
        caption="✅ **Welcome MP4 Video Set!** Ab `/start` par yeh video welcome message ke saath aayegi.",
    )


@router.message(AdminStates.set_welcome_media, F.photo)
async def save_welcome_photo(message: Message, state: FSMContext):
    user = get_user(message.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        await state.clear()
        return

    file_id = message.photo[-1].file_id
    set_setting("welcome_media_type", "photo")
    set_setting("welcome_media_file_id", file_id)
    await state.clear()

    await send_activity_to_logs_gc(
        "Welcome Photo Updated",
        ["🖼️ **Type:** `PHOTO`", "✅ **Welcome Screen:** `Active`"],
        actor_id=message.from_user.id,
    )
    await message.answer_photo(
        photo=file_id,
        caption="✅ **Welcome Photo Set!** Ab `/start` par yeh photo welcome message ke saath aayegi.",
    )


@router.message(AdminStates.set_welcome_media)
async def invalid_welcome_media(message: Message):
    await message.answer(
        "❌ Please send a valid **MP4 Video** or **Photo** (as video/photo, not an unsupported file)."
    )


@router.callback_query(F.data == "welcome_media_clear")
async def clear_welcome_media(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return await call.answer("❌ Access Denied!", show_alert=True)
    set_setting("welcome_media_type", None)
    set_setting("welcome_media_file_id", None)
    await state.clear()
    await send_activity_to_logs_gc(
        "Welcome Media Cleared",
        ["📝 **Mode:** `Text Only`"],
        actor_id=call.from_user.id,
    )
    await call.answer("🗑️ Welcome media removed!", show_alert=True)
    await call.message.answer("✅ Welcome media removed. Bot will now send text welcome message.")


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
    await call.message.answer(f"⏳ Fetching OTP for `{acc['phone']}`...")
    otp = await fetch_otp_from_tgshark(acc["phone"])
    if otp:
        resp = f"✅ **OTP:** `{otp}`\n"
        if acc.get("password_2fa"):
            resp += f"🔐 **2FA:** `{acc['password_2fa']}`"
        await call.message.answer(resp)
    else:
        await call.message.answer(
            "❌ No OTP found. Wait a bit and try again."
        )


# --- ADD ADMIN (SHOW PAST ADMINS DETAILS + NEW OPTION) ---
@router.callback_query(F.data == "admin_add_admin")
async def add_admin_start(call: CallbackQuery, state: FSMContext):
    await state.clear()
    admin_ids = get_all_owner_and_admin_ids()
    lines = ["🛡️ **Current Admins List**", ""]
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
            f"{idx}. **{name_str}** ({role})\n"
            f"   • User ID: `{aid}`\n"
            f"   • Username: `{uname_str}`"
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
        await send_activity_to_logs_gc(
            "New Admin Promoted",
            [f"👑 **New Admin ID:** `{uid}`", "🛡️ **Role:** `Admin`"],
            actor_id=message.from_user.id,
        )
        await message.answer(f"✅ User `{uid}` is now Admin!")
    except Exception:
        await message.answer("❌ Invalid ID.")
    await state.clear()


@router.callback_query(F.data == "admin_contest")
async def contest_menu(call: CallbackQuery):
    user = get_user(call.from_user.id)
    if not is_owner_or_admin(user["id"], user):
        return
    contest_start = get_setting("contest_start_time")
    status = "🟢 ACTIVE" if contest_start else "🔴 INACTIVE"
    cnt_lines = [
        "🏆 **Referral Contest**",
        "",
        f"Status: {status}",
        "",
        "1. **Start Contest:** Start a new referral contest.",
        "2. **Leaderboard:** View top referrers.",
        "3. **End Contest:** End contest and list winners.",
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
        ["🏆 **Status:** `ACTIVE`"],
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
        [f"🏅 **Top Referrers Found:** `{len(top_referrers)}`"],
        actor_id=call.from_user.id,
    )
    if not top_referrers:
        return await call.message.answer(
            "🏆 **Contest Ended!**\n\nNo referrals recorded.",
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
    win_lines = ["🏆 **Contest Winners (Top 5)** 🏆", ""]
    for i, item in enumerate(top_referrers, 1):
        uid = item["_id"]
        count = item["count"]
        user_obj = get_user(uid)
        win_lines.append(
            f"{i}. 👤 `{uid}` — **{count} Referrals** "
            f"(Balance: ₹{float(user_obj.get('balance', 0.0)):.2f})"
        )
    win_lines.append(
        "\n🎁 **You can now reward winners manually via balance management.**"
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
        lb_lines = ["📊 **Live Contest Leaderboard**", ""]
    else:
        start_time = datetime.min.replace(tzinfo=timezone.utc)
        lb_lines = ["📊 **All-Time Leaderboard**", ""]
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
            f"{i}. 👤 `{item['_id']}` — **{item['count']} Referrals**"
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
        "This menu may be outdated—please send /start or try again.",
        show_alert=False,
    )


# ═══════════════ HTTP SERVER (RENDER PORT DETECTION) ═══════════════
async def handle_hello(request: web.Request) -> web.Response:
    return web.Response(text="OK - Render port working")


async def handle_status(request: web.Request) -> web.Response:
    try:
        total_users = users_col.count_documents({})
        available_stock = stock_col.count_documents({"status": "Available"})
        db_state = "mongodb"
    except Exception:
        total_users = 0
        available_stock = 0
        db_state = "degraded"
    return web.json_response({
        "status": "running",
        "database": db_state,
        "users": total_users,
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
