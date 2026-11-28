import asyncio, logging, random, os
from datetime import datetime
from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import CommandStart, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from telethon import TelegramClient, errors
from telethon.sessions import StringSession
from sqlalchemy import create_engine, Column, Integer, String, Float, Boolean, ForeignKey, DateTime, func
from sqlalchemy.orm import declarative_base, sessionmaker
import phonenumbers, aiohttp
from aiohttp import web

# ═══════════════ CONFIGURATION ═══════════════
BOT_TOKEN = os.getenv("BOT_TOKEN", "9188785007:AAGjL_128y3ai4BTancvfVyQHOW15sJpxBQ")
ADMIN_ID = int(os.getenv("ADMIN_ID", "8927308711"))
API_ID = int(os.getenv("API_ID", "33075048"))
API_HASH = os.getenv("API_HASH", "8c5db3d4dbdc4a13f86ce854c1090081")
TGSHARK_API_KEY = os.getenv("TGSHARK_API_KEY", "tgsharkapi-8Z5ZHsvqdAendbj1RFtYoGtRTSPKoMWOfYif0v2_uw6GLzkmr8zmbw")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///marketplace.db")
HTTP_HOST = "0.0.0.0"
HTTP_PORT = int(os.getenv("PORT", 8080))

# ═══════════════ TRANSLATIONS ═══════════════
TEXTS = {
    "en": {"welcome": "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n――――――――――――――――――――――――\n👋 Hey {name}!\n🆔 `{id}`\n\n💵 Balance: `${balance:.2f}`\n📝 Rank: `VIP1`\n――――――――――――――――――――――――\n🪄 Select an option below 🪄",
           "buy_acc": "📦 Buy Accounts", "sell_acc": "📤 Sell Accounts", "top_up": "💳 Top up", "withdraw": "🏦 Withdrawal",
           "profile": "👑 Profile", "referral": "🤝 Referrals", "api_key": "🔑 API Key", "wishlist": "⭐ Wishlist",
           "daily_bonus": "🎁 Daily Bonus", "history": "📜 History", "support": "🛠️ Support", "language": "🌐 Language",
           "official_channel": "📢 Official Channel", "developer": "🧑‍💻 Developer", "admin_panel": "🛠️ Admin Panel"},
    "hi": {"welcome": "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n――――――――――――――――――――――――\n👋 नमस्ते {name}!\n🆔 `{id}`\n\n💵 बैलेंस: `${balance:.2f}`\n📝 रैंक: `VIP1`\n――――――――――――――――――――――――\n🪄 नीचे से विकल्प चुनें 🪄",
           "buy_acc": "📦 खाते खरीदें", "sell_acc": "📤 खाते बेचें", "top_up": "💳 टॉप अप", "withdraw": "🏦 निकासी",
           "profile": "👑 प्रोफ़ाइल", "referral": "🤝 रेफरल", "api_key": "🔑 एपीआई कुंजी", "wishlist": "⭐ विशलिस्ट",
           "daily_bonus": "🎁 दैनिक बोनस", "history": "📜 इतिहास", "support": "🛠️ सहायता", "language": "🌐 भाषा",
           "official_channel": "📢 आधिकारिक चैनल", "developer": "🧑‍💻 डेवलपर", "admin_panel": "🛠️ एडमिन पैनल"},
    "ru": {"welcome": "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n――――――――――――――――――――――――\n👋 Привет {name}!\n🆔 `{id}`\n\n💵 Баланс: `${balance:.2f}`\n📝 Ранг: `VIP1`\n――――――――――――――――――――――――\n🪄 Выберите опцию ниже 🪄",
           "buy_acc": "📦 Купить аккаунты", "sell_acc": "📤 Продать аккаунты", "top_up": "💳 Пополнить", "withdraw": "🏦 Вывод",
           "profile": "👑 Профиль", "referral": "🤝 Рефералы", "api_key": "🔑 API Ключ", "wishlist": "⭐ Список желаний",
           "daily_bonus": "🎁 Ежедневный бонус", "history": "📜 История", "support": "🛠️ Поддержка", "language": "🌐 Язык",
           "official_channel": "📢 Официальный канал", "developer": "🧑‍💻 Разработчик", "admin_panel": "🛠️ Админ Панель"},
    "ar": {"welcome": "🩸 **BLOODLINE TG ACCOUNT STORE** 🩸\n――――――――――――――――――――――――\n👋 مرحبا {name}!\n🆔 `{id}`\n\n💵 الرصيد: `${balance:.2f}`\n📝 الرتبة: `VIP1`\n――――――――――――――――――――――――\n🪄 اختر خيارًا أدناه 🪄",
           "buy_acc": "📦 شراء حسابات", "sell_acc": "📤 بيع الحسابات", "top_up": "💳 شحن الرصيد", "withdraw": "🏦 سحب",
           "profile": "👑 الملف الشخصي", "referral": "🤝 الإحالات", "api_key": "🔑 مفتاح API", "wishlist": "⭐ قائمة الرغبات",
           "daily_bonus": "🎁 مكافأة يومية", "history": "📜 السجل", "support": "🛠️ الدعم", "language": "🌐 اللغة",
           "official_channel": "📢 القناة الرسمية", "developer": "🧑‍💻 المطور", "admin_panel": "🛠️ لوحة التحكم"}
}

# ═══════════════ DATABASE SETUP ═══════════════
Base = declarative_base()
engine = create_engine(DATABASE_URL, echo=False)
SessionLocal = sessionmaker(bind=engine)
db = SessionLocal()

PRICE_GUIDE = {"AL": 0.40, "AM": 0.45, "AR": 0.40, "AZ": 0.80, "CA": 0.18, "CG": 0.30, "CO": 0.20, "DZ": 0.30, "EG": 0.18, "ET": 0.19, "FR": 0.55, "GA": 0.50, "GF": 0.50, "GH": 0.30, "GL": 0.70, "HK": 0.35, "ID": 0.20, "IN": 0.16, "JO": 0.50, "KE": 0.22, "KG": 0.70, "KR": 1.40, "KZ": 0.50, "LK": 0.30, "LY": 0.35, "MA": 0.28, "MG": 0.15, "ML": 0.15, "MM": 0.20, "MN": 0.40, "MX": 0.50, "MY": 0.45, "NG": 0.18, "NL": 0.60, "NP": 0.30, "PG": 0.25, "PH": 0.20, "PK": 0.20, "PL": 0.38, "SA": 0.60, "SN": 0.25, "SY": 0.25, "TH": 0.25, "TR": 0.50, "UA": 1.00, "UZ": 0.40, "VE": 0.80, "YE": 0.35, "ZW": 0.20}

class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    balance = Column(Float, default=0.0)
    is_admin = Column(Boolean, default=False)
    is_banned = Column(Boolean, default=False)
    referrer_id = Column(Integer, nullable=True)
    referral_earnings = Column(Float, default=0.0)
    last_bonus_date = Column(DateTime, nullable=True)
    joined_at = Column(DateTime, default=datetime.utcnow)
    wishlist = Column(String, default="")
    lang = Column(String, default="en")

class ApiKey(Base):
    __tablename__ = 'api_keys'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, unique=True)
    api_key = Column(String, unique=True)
    status = Column(String, default="Active")
    created_at = Column(DateTime, default=datetime.utcnow)

class ForceJoinChannel(Base):
    __tablename__ = 'force_join_channels'
    id = Column(Integer, primary_key=True)
    username = Column(String)
    link = Column(String)

class Product(Base):
    __tablename__ = 'products'
    id = Column(Integer, primary_key=True)
    name = Column(String)
    country = Column(String)
    price_usd = Column(Float, default=0.0)
    description = Column(String, nullable=True)

class StockAccount(Base):
    __tablename__ = 'stock_accounts'
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey('products.id'))
    phone = Column(String)
    session_string = Column(String)
    password_2fa = Column(String, nullable=True)
    status = Column(String, default="Available")

class SellRequest(Base):
    __tablename__ = 'sell_requests'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    phone = Column(String)
    session_string = Column(String)
    price_usd = Column(Float)
    status = Column(String, default="Pending")

class TopUpRequest(Base):
    __tablename__ = 'topup_requests'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    amount_inr = Column(Float)
    amount_usd = Column(Float)
    utr = Column(String, nullable=True)
    screenshot_file_id = Column(String, nullable=True)
    status = Column(String, default="Pending")

class WithdrawRequest(Base):
    __tablename__ = 'withdraw_requests'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    amount_usd = Column(Float)
    upi_id = Column(String)
    status = Column(String, default="Pending")

class Transaction(Base):
    __tablename__ = 'transactions'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    type = Column(String)
    amount = Column(Float)
    status = Column(String)
    date = Column(DateTime, default=datetime.utcnow)

class Rating(Base):
    __tablename__ = 'ratings'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer)
    product_id = Column(Integer)
    score = Column(Integer)
    date = Column(DateTime, default=datetime.utcnow)

class Setting(Base):
    __tablename__ = 'settings'
    key = Column(String, primary_key=True)
    value = Column(String)

Base.metadata.create_all(engine)

# ═══════════════ HELPERS ═══════════════
def get_setting(key, default=None):
    s = db.query(Setting).filter(Setting.key == key).first()
    return s.value if s else default

def set_setting(key, value):
    s = db.query(Setting).filter(Setting.key == key).first()
    if s:
        s.value = value
    else:
        db.add(Setting(key=key, value=value))
    db.commit()

def get_user(user_id):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        user = User(id=user_id, balance=0.0)
        db.add(user)
        db.commit()
    return user

def log_transaction(user_id, t_type, amount, status="Completed"):
    db.add(Transaction(user_id=user_id, type=t_type, amount=amount, status=status))
    db.commit()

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
                    return data.get("otp") or data.get("code") or data.get("message")
                return None
    except Exception as e:
        print(f"TG-Shark API Error: {e}", flush=True)
        return None

# ═══════════════ KEYBOARDS ═══════════════
async def is_user_joined(user_id):
    channels = db.query(ForceJoinChannel).all()
    if not channels:
        return True
    for ch in channels:
        try:
            member = await bot.get_chat_member(chat_id=f"@{ch.username}", user_id=user_id)
            if member.status not in ["member", "administrator", "creator"]:
                return False
        except Exception:
            pass
    return True

def get_join_keyboard():
    channels = db.query(ForceJoinChannel).all()
    kb = []
    for ch in channels:
        kb.append([InlineKeyboardButton(text=f"📢 Join {ch.username}", url=ch.link, style="primary")])
    kb.append([InlineKeyboardButton(text="✅ I have Joined", callback_data="check_join", style="success")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

def user_main_menu_kb(user_id, is_admin=False, lang="en"):
    t = TEXTS.get(lang, TEXTS["en"])
    kb = [
        [InlineKeyboardButton(text=t["buy_acc"], callback_data="buy_acc", style="primary"), InlineKeyboardButton(text=t["sell_acc"], callback_data="sell_acc", style="success")],
        [InlineKeyboardButton(text=t["top_up"], callback_data="top_up", style="primary"), InlineKeyboardButton(text=t["withdraw"], callback_data="user_withdraw", style="danger")],
        [InlineKeyboardButton(text=t["profile"], callback_data="user_profile", style="primary"), InlineKeyboardButton(text=t["referral"], callback_data="user_referral", style="success")],
        [InlineKeyboardButton(text=t["api_key"], callback_data="api_key", style="primary"), InlineKeyboardButton(text=t["wishlist"], callback_data="user_wishlist", style="primary")],
        [InlineKeyboardButton(text=t["daily_bonus"], callback_data="daily_bonus", style="success"), InlineKeyboardButton(text=t["history"], callback_data="user_history", style="primary")],
        [InlineKeyboardButton(text=t["support"], callback_data="user_support", style="primary"), InlineKeyboardButton(text=t["language"], callback_data="language", style="primary")],
        [InlineKeyboardButton(text=t["official_channel"], url="https://t.me/+PhI4EUQ5s3pmZTFl", style="primary"), InlineKeyboardButton(text=t["developer"], callback_data="developer_btn", style="primary")]
    ]
    if user_id == ADMIN_ID or is_admin:
        kb.append([InlineKeyboardButton(text=t["admin_panel"], callback_data="admin_panel", style="danger")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

def admin_panel_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Stats", callback_data="admin_stats", style="primary"), InlineKeyboardButton(text="🏆 Contest", callback_data="admin_contest", style="primary")],
        [InlineKeyboardButton(text="📦 Manage Products", callback_data="admin_manage_prod", style="primary"), InlineKeyboardButton(text="📥 Manage Stock", callback_data="admin_manage_stock", style="primary")],
        [InlineKeyboardButton(text="👤 Manage Users", callback_data="admin_manage_users", style="primary"), InlineKeyboardButton(text="📁 Bulk Stock", callback_data="admin_bulk_stock", style="primary")],
        [InlineKeyboardButton(text="📦 Add Product", callback_data="admin_add_prod", style="success"), InlineKeyboardButton(text="📥 Add Stock", callback_data="admin_add_stock", style="success")],
        [InlineKeyboardButton(text="👤 Sell Requests", callback_data="admin_sell_reqs", style="primary"), InlineKeyboardButton(text="💰 Top-up Requests", callback_data="admin_topup_reqs", style="primary")],
        [InlineKeyboardButton(text="💸 Withdraw Requests", callback_data="admin_withdraw_reqs", style="danger"), InlineKeyboardButton(text="📱 Sold Accounts", callback_data="admin_sold_accs", style="danger")],
        [InlineKeyboardButton(text="📢 Force Join", callback_data="admin_force_join", style="danger"), InlineKeyboardButton(text="💳 Set UPI ID", callback_data="admin_set_upi", style="primary")],
        [InlineKeyboardButton(text="🖼️ Set QR Code", callback_data="admin_set_qr", style="primary"), InlineKeyboardButton(text="➕ Add Admin", callback_data="admin_add_admin", style="success")],
        [InlineKeyboardButton(text="🔙 Back", callback_data="menu", style="danger")]
    ])

# ═══════════════ START HANDLER ═══════════════
@router.message(CommandStart(deep_link=True))
async def start_with_referral(message: Message, command: CommandObject):
    user = get_user(message.from_user.id)
    if user.is_banned:
        return await message.answer("🚫 You are banned.")
    args = command.args
    if args and args.startswith("REF_"):
        referrer_id = int(args.split("_")[1])
        if user.referrer_id is None and referrer_id != message.from_user.id:
            user.referrer_id = referrer_id
            db.commit()
            await message.answer("🎉 Referral link applied!")
    await send_welcome(message)

@router.message(CommandStart())
async def start_cmd(message: Message):
    await send_welcome(message)

async def send_welcome(message: Message):
    user = get_user(message.from_user.id)
    if user.is_banned:
        return await message.answer("🚫 You are banned.")
    if not await is_user_joined(message.from_user.id):
        return await message.answer("⚠️ **Bot use karne ke liye pehle hamare Official Channels join karein!**", reply_markup=get_join_keyboard())
    t = TEXTS.get(user.lang, TEXTS["en"])
    text = t["welcome"].format(name=message.from_user.first_name, id=user.id, balance=user.balance)
    await message.answer(text, reply_markup=user_main_menu_kb(user.id, user.is_admin, user.lang))

@router.callback_query(F.data == "check_join")
async def check_join_cb(call: CallbackQuery):
    if await is_user_joined(call.from_user.id):
        await call.message.delete()
        user = get_user(call.from_user.id)
        t = TEXTS.get(user.lang, TEXTS["en"])
        text = t["welcome"].format(name=call.from_user.first_name, id=user.id, balance=user.balance)
        await call.message.answer(text, reply_markup=user_main_menu_kb(user.id, user.is_admin, user.lang))
    else:
        await call.answer("❌ Aapne abhi tak saare channels join nahi kiye!", show_alert=True)

@router.callback_query(F.data == "menu")
async def menu_cb(call: CallbackQuery):
    await call.message.delete()
    user = get_user(call.from_user.id)
    t = TEXTS.get(user.lang, TEXTS["en"])
    text = t["welcome"].format(name=call.from_user.first_name, id=user.id, balance=user.balance)
    await call.message.answer(text, reply_markup=user_main_menu_kb(user.id, user.is_admin, user.lang))

# ═══════════════ USER HANDLERS ═══════════════
@router.callback_query(F.data == "admin_panel")
async def admin_panel_callback(call: CallbackQuery):
    user = get_user(call.from_user.id)
    if user.id != ADMIN_ID and not user.is_admin:
        return await call.answer("❌ Access Denied!", show_alert=True)
    await call.message.edit_text("🩸 **Bloodline Admin Panel** 🩸", reply_markup=admin_panel_kb())

@router.callback_query(F.data == "developer_btn")
async def developer_info(call: CallbackQuery):
    text = "🧑‍💻 **Developer Info**\n\n👤 Name: Rudra\n📩 Telegram: @RudraBhagwanHun\n\n💬 Kisi bhi query ya support ke liye contact karein."
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="💬 Contact Developer", url="https
