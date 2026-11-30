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
from aiogram.filters import CommandObject, CommandStart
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


# ═══════════════ TRANSLATIONS ═══════════════
TEXTS = {
    "en": {
        "welcome": (
            "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n"
            "――――――――――――――――――――――――\n"
            "👋 Hey {name}!\n"
            "🆔 `{id}`\n\n"
            "💵 Balance: `${balance:.2f}`\n"
            "📝 Rank: `VIP1`\n"
            "――――――――――――――――――――――――\n"
            "🪄 Select an option below 🪄"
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
    },
    "hi": {
        "welcome": (
            "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n"
            "――――――――――――――――――――――――\n"
            "👋 नमस्ते {name}!\n"
            "🆔 `{id}`\n\n"
            "💵 बैलेंस: `${balance:.2f}`\n"
            "📝 रैंक: `VIP1`\n"
            "――――――――――――――――――――――――\n"
            "🪄 नीचे से विकल्प चुनें 🪄"
        ),
        "buy_acc": "📦 खाते खरीदें",
        "sell_acc": "📤 खाते बेचें",
        "top_up": "💳 टॉप अप",
        "withdraw": "🏦 निकासी",
        "profile": "👑 प्रोफ़ाइल",
        "referral": "🤝 रेफरल",
        "api_key": "🔑 एपीआई कुंजी",
        "wishlist": "⭐ विशलिस्ट",
        "daily_bonus": "🎁 दैनिक बोनस",
        "history": "📜 इतिहास",
        "support": "🛠️ सहायता",
        "language": "🌐 भाषा",
        "official_channel": "📢 आधिकारिक चैनल",
        "developer": "🧑‍💻 डेवलपर",
        "admin_panel": "🛠️ एडमिन पैनल",
    },
    "ru": {
        "welcome": (
            "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n"
            "――――――――――――――――――――――――\n"
            "👋 Привет {name}!\n"
            "🆔 `{id}`\n\n"
            "💵 Баланс: `${balance:.2f}`\n"
            "📝 Ранг: `VIP1`\n"
            "――――――――――――――――――――――――\n"
            "🪄 Выберите опцию ниже 🪄"
        ),
        "buy_acc": "📦 Купить аккаунты",
        "sell_acc": "📤 Продать аккаунты",
        "top_up": "💳 Пополнить",
        "withdraw": "🏦 Вывод",
        "profile": "👑 Профиль",
        "referral": "🤝 Рефералы",
        "api_key": "🔑 API Ключ",
        "wishlist": "⭐ Список желаний",
        "daily_bonus": "🎁 Ежедневный бонус",
        "history": "📜 История",
        "support": "🛠️ Поддержка",
        "language": "🌐 Язык",
        "official_channel": "📢 Официальный канал",
        "developer": "🧑‍💻 Разработчик",
        "admin_panel": "🛠️ Админ Панель",
    },
    "ar": {
        "welcome": (
            "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n"
            "――――――――――――――――――――――――\n"
            "👋 مرحبا {name}!\n"
            "🆔 `{id}`\n\n"
            "💵 الرصيد: `${balance:.2f}`\n"
            "📝 الرتبة: `VIP1`\n"
            "――――――――――――――――――――――――\n"
            "🪄 اختر خيارًا أدناه 🪄"
        ),
        "buy_acc": "📦 شراء حسابات",
        "sell_acc": "📤 بيع الحسابات",
        "top_up": "💳 شحن الرصيد",
        "withdraw": "🏦 سحب",
        "profile": "👑 الملف الشخصي",
        "referral": "🤝 الإحالات",
        "api_key": "🔑 مفتاح API",
        "wishlist": "⭐ قائمة الرغبات",
        "daily_bonus": "🎁 مكافأة يومية",
        "history": "📜 السجل",
        "support": "🛠️ الدعم",
        "language": "🌐 اللغة",
        "official_channel": "📢 القناة الرسمية",
        "developer": "🧑‍💻 المطور",
        "admin_panel": "🛠️ لوحة التحكم",
    },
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
    "AL": 0.40, "AM": 0.45, "AR": 0.40, "AZ": 0.80, "CA": 0.18,
    "CG": 0.30, "CO": 0.20, "DZ": 0.30, "EG": 0.18, "ET": 0.19,
    "FR": 0.55, "GA": 0.50, "GF": 0.50, "GH": 0.30, "GL": 0.70,
    "HK": 0.35, "ID": 0.20, "IN": 0.16, "JO": 0.50, "KE": 0.22,
    "KG": 0.70, "KR": 1.40, "KZ": 0.50, "LK": 0.30, "LY": 0.35,
    "MA": 0.28, "MG": 0.15, "ML": 0.15, "MM": 0.20, "MN": 0.40,
    "MX": 0.50, "MY": 0.45, "NG": 0.18, "NL": 0.60, "NP": 0.30,
    "PG": 0.25, "PH": 0.20, "PK": 0.20, "PL": 0.38, "SA": 0.60,
    "SN": 0.25, "SY": 0.25, "TH": 0.25, "TR": 0.50, "UA": 1.00,
    "UZ": 0.40, "VE": 0.80, "YE": 0.35, "ZW": 0.20,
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


def is_privileged_user(user_id: int, user_doc: dict | None = None) -> bool:
    if user_id == ADMIN_ID:
        return True
    doc = user_doc if user_doc is not None else users_col.find_one({"id": user_id})
    return bool(doc and doc.get("is_admin"))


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


# ═══════════════ BOT SETUP ═══════════════
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)


class AdminStates(StatesGroup):
    add_prod_name = State()
    add_prod_desc = State()
    add_prod_price = State()
    add_prod_country = State()
    add_stock_phone = State()
    add_stock_otp = State()
    add_stock_2fa = State()
    set_upi_id = State()
    set_qr_code = State()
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
    fj_username = State()
    fj_link = State()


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


# ═══════════════ KEYBOARDS & FORCE JOIN (MONGODB) ═══════════════
ALLOWED_MEMBER_STATUSES = {"member", "administrator", "creator"}


def _normalize_target_from_input(raw_val: str):
    cleaned = (raw_val or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("https://t.me/") or cleaned.startswith("http://t.me/"):
        slug = cleaned.split("t.me/", 1)[1].split("?", 1)[0].strip("/")
        if slug and not slug.startswith("+") and not slug.startswith("joinchat"):
            return f"@{slug.lstrip('@')}"
        return None
    if cleaned.startswith("-100") and cleaned.lstrip("-").isdigit():
        return int(cleaned
