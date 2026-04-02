import asyncio
import logging
from aiogram import Bot, Dispatcher, Router, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.types import Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove, ChatJoinRequest
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder
from aiogram.enums import ParseMode
from aiogram import BaseMiddleware
from typing import Callable, Dict, Any, Awaitable
from aiogram.types import TelegramObject
import os
from dotenv import load_dotenv

from database_async import Database

# Environment variablesni yuklash
load_dotenv()

# Logging sozlamalari
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Bot token va admin ID
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))
SUPER_ADMIN_PASSWORD = os.getenv("SUPER_ADMIN_PASSWORD")

# Database obyekti
db_path = os.getenv("DATABASE_PATH", "gofur.db")
db = Database(db_path)

# Router yaratish
router = Router()

# FSM holatlari
class PromoStates(StatesGroup):
    waiting_for_username = State()
    waiting_for_points = State()
    confirming_request = State()

class AdminStates(StatesGroup):
    waiting_for_new_admin_id = State()
    waiting_for_remove_admin_id = State()
    waiting_for_broadcast_message = State()
    waiting_for_promo_code = State()
    waiting_for_super_password = State()
    waiting_for_channel_forward = State()
    waiting_for_channel_type = State()
    waiting_for_channel_link = State()

# Middlware for subscription checking
class SubscriptionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        user = data.get("event_from_user")
        if not user:
            return await handler(event, data)
            
        user_id = user.id
        
        # Obuna tekshiruvini callback query va message uchun qilamiz
        if isinstance(event, (Message, CallbackQuery)):
            # Agar start yoki check_subs bo'lsa o'tkazib yubormaymiz, faqat check_subs ni maxsus ko'ramiz
            if isinstance(event, CallbackQuery) and event.data == "check_subs":
                return await handler(event, data)
                
            bot: Bot = data.get("bot")
            
            # Adminlar uchun tekshirmaymiz
            if user_id == int(os.getenv("ADMIN_ID")) or await db.is_super_admin(user_id) or await db.is_admin(user_id):
                return await handler(event, data)
                
            channels = await db.get_mandatory_channels()
            if not channels:
                return await handler(event, data)
                
            missing_channels = []
            
            for ch in channels:
                if ch['is_request_based']:
                    has_req = await db.has_join_request(user_id, ch['channel_id'])
                    if has_req: continue
                    
                try:
                    member = await bot.get_chat_member(ch['channel_id'], user_id)
                    if member.status in ['left', 'kicked']:
                        missing_channels.append(ch)
                except Exception as e:
                    pass
                    
            if missing_channels:
                builder = InlineKeyboardBuilder()
                for ch in missing_channels:
                    builder.button(text=ch['title'], url=ch['url'])
                builder.button(text="✅ Obunani tekshirish", callback_data="check_subs")
                builder.adjust(1)
                
                text = "🛑 <b>Botdan foydalanish uchun quyidagi kanallarga obuna bo'lishingiz kerak:</b>"
                if isinstance(event, Message):
                    await event.answer(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
                else:
                    await event.message.answer(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
                    await event.answer()
                return # To'xtatamiz
                
        return await handler(event, data)

# Keyboard yaratuvchilar
def create_main_keyboard(is_admin=False):
    builder = ReplyKeyboardBuilder()
    builder.row(KeyboardButton(text="📊 Mening statistikam"), KeyboardButton(text="🔗 Referral link"))
    builder.row(KeyboardButton(text="🎁 Promo olish"), KeyboardButton(text="📋 So'rovlar tarixi"))
    if is_admin:
        builder.row(KeyboardButton(text="👮 Admin Panel"))
    return builder.as_markup(resize_keyboard=True)

def create_admin_menu():
    builder = InlineKeyboardBuilder()
    builder.button(text="📊 Umumiy Statistika", callback_data="admin_stats")
    builder.button(text="📥 Kutilayotgan so'rovlar", callback_data="pending_requests")
    builder.button(text="👥 Foydalanuvchilar", callback_data="users_list")
    builder.button(text="👮 Admin boshqaruvi", callback_data="manage_admins")
    builder.button(text="📢 Xabar yuborish (Broadcast)", callback_data="broadcast")
    builder.button(text="📢 Majburiy kanallar", callback_data="manage_channels")
    builder.adjust(1)
    return builder.as_markup()

def create_cancel_keyboard():
    builder = ReplyKeyboardBuilder()
    builder.button(text="❌ Bekor qilish")
    return builder.as_markup(resize_keyboard=True)

def create_cancel_inline():
    builder = InlineKeyboardBuilder()
    builder.button(text="❌ Bekor qilish", callback_data="cancel_action")
    return builder.as_markup()

def create_back_button():
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Ortga", callback_data="back_to_main")
    return builder.as_markup()

def create_super_admin_menu():
    builder = InlineKeyboardBuilder()
    builder.button(text="📊 Statistika", callback_data="admin_stats")
    builder.button(text="📥 Kutilayotgan so'rovlar", callback_data="pending_requests")
    builder.button(text="👥 Foydalanuvchilar", callback_data="users_list")
    builder.button(text="👮 Admin boshqaruvi", callback_data="manage_admins")
    builder.button(text="📢 Habar yuborish", callback_data="broadcast")
    builder.button(text="📢 Majburiy kanallar", callback_data="manage_channels")
    builder.adjust(1, 1, 1, 1, 1, 1)
    return builder.as_markup()

# ==================== MAXSUS EVENTLAR ====================
@router.chat_join_request()
async def join_request_handler(update: ChatJoinRequest):
    await db.add_join_request(update.from_user.id, update.chat.id)

@router.callback_query(F.data == "cancel_action", StateFilter("*"))
async def cancel_inline_action(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.delete()
    is_admin = callback.from_user.id == int(os.getenv("ADMIN_ID")) or await db.is_admin(callback.from_user.id)
    await callback.message.answer("❌ Harakat bekor qilindi.", reply_markup=create_main_keyboard(is_admin))
    await callback.answer()

@router.message(F.text == "❌ Bekor qilish", StateFilter("*"))
async def cancel_keyboard_action(message: Message, state: FSMContext):
    await state.clear()
    is_admin = message.from_user.id == int(os.getenv("ADMIN_ID")) or await db.is_admin(message.from_user.id)
    await message.answer("❌ Harakat bekor qilindi.", reply_markup=create_main_keyboard(is_admin))

# ==================== FOYDALANUVCHI HANDLERLARI ====================

@router.callback_query(F.data == "check_subs")
async def process_check_subs(callback: CallbackQuery, bot: Bot):
    # Subscription checking middleware will let this pass. We just reply manually to refresh.
    # To refresh properly, we run a check logic
    user_id = callback.from_user.id
    channels = await db.get_mandatory_channels()
    missing_channels = []
    
    for ch in channels:
        if ch['is_request_based']:
            has_req = await db.has_join_request(user_id, ch['channel_id'])
            if has_req: continue
        try:
            member = await bot.get_chat_member(ch['channel_id'], user_id)
            if member.status in ['left', 'kicked']:
                missing_channels.append(ch)
        except Exception:
            pass
            
    if missing_channels:
        await callback.answer("❌ Hali barcha kanallarga obuna bo'lmadingiz!", show_alert=True)
    else:
        await callback.answer("✅ Rahmat! Obuna tasdiqlandi.", show_alert=True)
        await callback.message.delete()
        is_admin = user_id == int(os.getenv("ADMIN_ID")) or await db.is_admin(user_id)
        first_name = callback.from_user.first_name
        text = f"""💎 <b>Xush kelibsiz, {first_name}!</b>
    
<b>DimerPromoBot</b> orqali Bulldrop platformasi uchun promo kodlar oling.

🚀 <b>Bizning imkoniyatlar:</b>
• 👥 Do'stlarni taklif qiling va ball to'plang
• 🎁 To'plangan ballarni promo kodga almashtiring
• 📊 O'z natijalaringizni kuzatib boring

<i>Tugmalardan birini tanlang 👇</i>"""
        await callback.message.answer(text, reply_markup=create_main_keyboard(is_admin), parse_mode=ParseMode.HTML)

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    user_id = message.from_user.id
    username = message.from_user.username
    first_name = message.from_user.first_name
    last_name = message.from_user.last_name
    
    # Blok tekshiruvi
    if await db.is_user_banned(user_id):
        await message.answer("🚫 Siz botdan foydalana olmaysiz.")
        return
    
    # Referral tekshiruvi
    referrer_id = None
    args = message.text.split()
    if len(args) > 1 and args[1].startswith("REF_"):
        try:
            ref_id = int(args[1].replace("REF_", ""))
            if ref_id != user_id:
                referrer_id = ref_id
        except ValueError:
            pass
    
    is_new = await db.add_user(user_id, username, first_name, last_name, referrer_id)
    
    # Referrerga habar yuborish
    if is_new and referrer_id:
        try:
            ref_text = f"👤 <b>Yangi referral!</b>\n\nSizning havolangiz orqali yangi foydalanuvchi qo'shildi: @{username or 'ID: '+str(user_id)}"
            await message.bot.send_message(referrer_id, ref_text, parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.error(f"Error sending referral notification: {e}")
    
    is_admin = user_id == ADMIN_ID or await db.is_admin(user_id)
    
    text = f"""💎 <b>Xush kelibsiz, {first_name}!</b>
    
<b>DimerPromoBot</b> orqali Bulldrop platformasi uchun promo kodlar oling.

🚀 <b>Bizning imkoniyatlar:</b>
• 👥 Do'stlarni taklif qiling va ball to'plang
• 🎁 To'plangan ballarni promo kodga almashtiring
• 📊 O'z natijalaringizni kuzatib boring

<i>Tugmalardan birini tanlang 👇</i>"""
    
    await message.answer(text, reply_markup=create_main_keyboard(is_admin), parse_mode=ParseMode.HTML)

@router.message(F.text == "📊 Mening statistikam")
async def show_stats_msg(message: Message):
    stats = await db.get_user_stats(message.from_user.id)
    
    text = f"""👤 <b>Sizning statistikangiz:</b>
    
━━━━━━━━━━━━━━
💰 <b>Ballar:</b> <code>{stats['promo_points']}</code>
👥 <b>Chaqirilgan do'stlar:</b> <code>{stats['referrals_count']}</code>
🎮 <b>Bulldrop ID:</b> <code>{stats['bulldrop_username'] or 'Kiritilmagan'}</code>
━━━━━━━━━━━━━━

💡 <i>Ballarni ko'paytirish uchun referral linkni do'stlaringizga yuboring!</i>"""
    
    await message.answer(text, parse_mode=ParseMode.HTML)

@router.message(F.text == "🔗 Referral link")
async def show_referral_link_msg(message: Message):
    user = await db.get_user(message.from_user.id)
    if not user: return
    
    link = f"https://t.me/DimerPromoBot?start={user['referral_code']}"
    
    text = f"""📢 <b>Sizning referral havolangiz:</b>

<code>{link}</code>

🎁 <i>Har bir taklif qilingan do'stingiz uchun <b>1 ball</b> beriladi. To'plangan ballarni promo kodlarga almashtirishingiz mumkin!</i>"""

    await message.answer(text, parse_mode=ParseMode.HTML)

@router.message(F.text == "🎁 Promo olish")
async def start_promo_msg(message: Message, state: FSMContext):
    user = await db.get_user(message.from_user.id)
    
    if not user or not user['bulldrop_username']:
        sent_msg = await message.answer("📝 <b>Bulldrop username</b> kiriting:\n\n(Masalan: <code>@username</code>)")
        await state.set_state(PromoStates.waiting_for_username)
    else:
        builder = InlineKeyboardBuilder()
        builder.button(text="💎 5 ball", callback_data="points_5")
        builder.button(text="💎 10 ball", callback_data="points_10")
        builder.button(text="💎 20 ball", callback_data="points_20")
        builder.button(text="💎 50 ball", callback_data="points_50")
        builder.adjust(2)
        await message.answer("🎯 <b>Qancha ballni promo kodga almashtirmoqchisiz?</b>", reply_markup=builder.as_markup())

@router.message(F.text == "📋 So'rovlar tarixi")
async def show_history_msg(message: Message):
    requests = await db.get_user_requests(message.from_user.id)
    
    if not requests:
        text = "📋 <b>Sizda hali so'rovlar mavjud emas.</b>"
    else:
        text = "📋 <b>Oxirgi so'rovlar tarixi:</b>\n\n"
        for r in requests[:10]:
            status_icon = {"pending": "⏳", "approved": "✅", "rejected": "❌"}.get(r['status'], "❓")
            status_text = {"pending": "Kutilmoqda", "approved": "Tasdiqlangan", "rejected": "Rad etilgan"}.get(r['status'], "Noma'lum")
            text += f"{status_icon} <b>{r['points_requested']} ball</b> | {status_text} | 📅 {r['created_at'][:10]}\n"
    
    await message.answer(text, parse_mode=ParseMode.HTML)

@router.message(F.text == "👮 Admin Panel")
async def cmd_admin_msg(message: Message):
    user_id = message.from_user.id
    if user_id == ADMIN_ID or await db.is_admin(user_id):
        await cmd_admin(message)
    else:
        await message.answer("<b></b>")

@router.message(PromoStates.waiting_for_username)
async def process_username(message: Message, state: FSMContext):
    username = message.text.strip()
    if not username.startswith("@"):
        username = "@" + username
    
    await db.update_bulldrop_username(message.from_user.id, username)
    
    builder = InlineKeyboardBuilder()
    builder.button(text="💎 5 ball", callback_data="points_5")
    builder.button(text="💎 10 ball", callback_data="points_10")
    builder.button(text="💎 20 ball", callback_data="points_20")
    builder.button(text="💎 50 ball", callback_data="points_50")
    builder.adjust(2)
    
    await message.answer(f"✅ <b>Saqlandi!</b>\n\nBulldrop username: <code>{username}</code>\n\n🎯 <b>Qancha ballni almashtirmoqchisiz?</b>", reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await state.clear()

@router.callback_query(F.data.startswith("points_"))
async def confirm_promo(callback: CallbackQuery, state: FSMContext):
    points = int(callback.data.split("_")[1])
    user = await db.get_user(callback.from_user.id)
    
    if user['promo_points'] < points:
        await callback.message.edit_text(
            f"❌ <b>Yetarli ball mavjud emas!</b>\n\n💰 Sizda: <code>{user['promo_points']}</code>\n💎 Kerak: <code>{points}</code>",
            parse_mode=ParseMode.HTML
        )
        await state.clear()
        return
    
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Tasdiqlash", callback_data=f"confirm_{points}")
    builder.button(text="❌ Bekor", callback_data="back_to_main")
    builder.adjust(2)
    
    await callback.message.edit_text(
        f"❓ <b>Tasdiqlaysizmi?</b>\n\n💎 <code>{points}</code> ball orqali promo kod olishni xohlaysizmi?", 
        reply_markup=builder.as_markup(),
        parse_mode=ParseMode.HTML
    )
    await callback.answer()

@router.callback_query(F.data.startswith("confirm_"))
async def submit_promo(callback: CallbackQuery, state: FSMContext):
    points = int(callback.data.split("_")[1])
    user = await db.get_user(callback.from_user.id)
    
    await db.create_promo_request(callback.from_user.id, points, user['bulldrop_username'])
    
    await callback.message.edit_text(
        "✅ <b>So'rov yuborildi!</b>\n\nAdminlar uni qisqa vaqt ichida ko'rib chiqishadi va sizga xabar yuborishadi. ⏳", 
        parse_mode=ParseMode.HTML
    )
    
    # Adminlarga xabar
    try:
        admins = await db.get_all_admins()
        admin_ids = set([a['user_id'] for a in admins] + [ADMIN_ID])
        user_mention = f"@{user['username']}" if user['username'] else f"ID: <code>{user['user_id']}</code>"
        text = f"""🔔 <b>Yangi so'rov!</b>

👤 Foydalanuvchi: {user_mention}
💰 Miqdor: <b>{points} ball</b>
🎮 Bulldrop: <code>{user['bulldrop_username']}</code>

<i>Admin panelga o'tib, so'rovni ko'rib chiqing.</i>"""
        for aid in admin_ids:
            try:
                await callback.bot.send_message(aid, text, parse_mode=ParseMode.HTML)
            except:
                pass
    except:
        pass
    
    await state.clear()
    await callback.answer()

@router.callback_query(F.data == "request_history")
async def show_history(callback: CallbackQuery):
    requests = await db.get_user_requests(callback.from_user.id)
    
    if not requests:
        text = "📋 So'rovlar tarixi bo'sh."
    else:
        text = "📋 <b>So'rovlar tarixi:</b>\n\n"
        for r in requests[:10]:
            status = {"pending": "⏳", "approved": "✅", "rejected": "❌"}.get(r['status'], "❓")
            text += f"{status} {r['points_requested']} ball - {r['created_at'][:10]}\n"
    
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Ortga", callback_data="back_to_main")
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await callback.answer()

@router.callback_query(F.data == "back_to_main")
async def back_to_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.delete()
    # Asosiy menyu matni
    user = await db.get_user(callback.from_user.id)
    is_admin = callback.from_user.id == ADMIN_ID or await db.is_admin(callback.from_user.id)
    await callback.message.answer(f"🏠 <b>Asosiy menyu</b>", reply_markup=create_main_keyboard(is_admin))
    await callback.answer()

# ==================== ADMIN HANDLERLARI ====================

@router.message(Command("admin"))
async def cmd_admin(message: Message):
    user_id = message.from_user.id
    is_admin = user_id == ADMIN_ID or await db.is_admin(user_id)
    
    if not is_admin:
        return
    
    is_super = await db.is_super_admin(user_id)
    menu = create_super_admin_menu() if is_super else create_admin_menu()
    await message.answer("👮 <b>Admin Panel</b>", reply_markup=menu, parse_mode=ParseMode.HTML)

@router.message(Command("super"))
async def cmd_super(message: Message, state: FSMContext):
    await message.answer("🔒 Parolni kiriting:")
    await state.set_state(AdminStates.waiting_for_super_password)

@router.message(AdminStates.waiting_for_super_password)
async def process_super_password(message: Message, state: FSMContext):
    if message.text == SUPER_ADMIN_PASSWORD:
        await db.set_super_admin(message.from_user.id, SUPER_ADMIN_PASSWORD)
        await message.answer("✅ <b>Tabriklaymiz!</b>\n\nSiz endi <b>Super Admin</b> maqomiga egasiz.", reply_markup=create_super_admin_menu())
    else:
        await message.answer("❌ <b>Noto'g'ri parol!</b>")
    await state.clear()

@router.callback_query(F.data == "admin_stats")
async def show_admin_stats(callback: CallbackQuery):
    stats = await db.get_total_stats()
    text = f"""📊 <b>Umumiy statistika:</b>
    
👥 Jami foydalanuvchilar: <b>{stats['total_users']}</b>
💰 Jami to'plangan ballar: <b>{stats['total_points']}</b>
🔗 O'rtacha chaqirilgan do'stlar: <b>{stats.get('avg_referrals', 0)}</b>"""

    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Ortga", callback_data="back_to_admin")
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await callback.answer()

@router.callback_query(F.data == "pending_requests")
async def pending_requests(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id != ADMIN_ID and not await db.is_admin(user_id):
        await callback.answer("❌ Ruxsat yo'q!", show_alert=True)
        return
    
    requests = await db.get_pending_requests()
    
    if not requests:
        builder = InlineKeyboardBuilder()
        builder.button(text="⬅️ Ortga", callback_data="back_to_admin")
        await callback.message.edit_text("📭 <b>Hozircha kutilayotgan so'rovlar yo'q.</b>", reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
        await callback.answer()
        return
    
    req = requests[0]
    text = f"""📥 <b>Yangi so'rov:</b>
    
👤 Foydalanuvchi: @{req['username'] or 'ID: '+str(req['user_id'])}
💰 Miqdor: <b>{req['points_requested']} ball</b>
🎮 Bulldrop: <code>{req['bulldrop_username']}</code>
📅 Sana: <i>{req['created_at']}</i>"""
    
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Tasdiqlash", callback_data=f"approve_{req['id']}")
    builder.button(text="❌ Rad etish", callback_data=f"reject_{req['id']}")
    builder.button(text="⬅️ Ortga", callback_data="back_to_admin")
    builder.adjust(2, 1)
    
    await state.update_data(current_request_user_id=req['user_id'])
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await callback.answer()

@router.callback_query(F.data.startswith("approve_"))
async def approve_request(callback: CallbackQuery, state: FSMContext):
    request_id = int(callback.data.split("_")[1])
    await state.update_data(approving_request_id=request_id)
    await callback.message.edit_text("📝 Promo kod yuboring:", reply_markup=create_cancel_inline())
    await state.set_state(AdminStates.waiting_for_promo_code)
    await callback.answer()

@router.message(AdminStates.waiting_for_promo_code)
async def process_promo_code(message: Message, state: FSMContext):
    data = await state.get_data()
    request_id = data.get('approving_request_id')
    user_id = data.get('current_request_user_id')
    
    if not request_id:
        await message.answer("❌ Xatolik!")
        await state.clear()
        return
    
    promo_code = message.text.strip()
    await db.approve_request(request_id, message.from_user.id, promo_code)
    
    # Foydalanuvchiga xabar
    if user_id:
        try:
            await message.bot.send_message(
                user_id,
                f"🎉 Promo kodingiz:\n\n<code>{promo_code}</code>",
                parse_mode=ParseMode.HTML
            )
        except:
            pass
    
    await message.answer("✅ Tasdiqlandi!", reply_markup=create_admin_menu())
    await state.clear()

@router.callback_query(F.data.startswith("reject_"))
async def reject_request(callback: CallbackQuery, state: FSMContext):
    request_id = int(callback.data.split("_")[1])
    data = await state.get_data()
    user_id = data.get('current_request_user_id')
    
    await db.reject_request(request_id, callback.from_user.id)
    
    if user_id:
        try:
            await callback.bot.send_message(user_id, "❌ So'rovingiz rad etildi.")
        except:
            pass
    
    await callback.message.edit_text("❌ Rad etildi.", reply_markup=create_admin_menu())
    await callback.answer()

@router.callback_query(F.data == "users_list")
async def users_list(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id != ADMIN_ID and not await db.is_admin(user_id):
        await callback.answer("❌ Ruxsat yo'q!", show_alert=True)
        return
    
    users = await db.get_all_users(0, 10)
    
    if not users:
        text = "📭 Foydalanuvchilar yo'q."
    else:
        text = "👥 <b>Foydalanuvchilar:</b>\n\n"
        for i, u in enumerate(users, 1):
            name = u['first_name'] or "Nomsiz"
            uname = u['username'] or "-"
            text += f"{i}. {name} (@{uname}) - {u['promo_points']} ball\n"
    
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ Ortga", callback_data="back_to_admin")
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await callback.answer()

@router.callback_query(F.data == "manage_admins")
async def manage_admins(callback: CallbackQuery):
    user_id = callback.from_user.id
    is_super = await db.is_super_admin(user_id) or user_id == ADMIN_ID
    
    builder = InlineKeyboardBuilder()
    if is_super:
        builder.button(text="➕ Admin qo'shish", callback_data="add_admin")
        builder.button(text="➖ Admin o'chirish", callback_data="remove_admin")
    builder.button(text="📋 Adminlar ro'yxati", callback_data="admins_list")
    builder.button(text="⬅️ Ortga", callback_data="back_to_admin")
    builder.adjust(2, 1, 1)
    
    await callback.message.edit_text("👮 <b>Admin boshqaruvi</b>", reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await callback.answer()

@router.callback_query(F.data == "admins_list")
async def admins_list(callback: CallbackQuery):
    admins = await db.get_all_admins()
    user_id = callback.from_user.id
    is_super = await db.is_super_admin(user_id) or user_id == ADMIN_ID
    
    text = "👮 <b>Adminlar:</b>\n\n"
    if not admins:
        text += "Adminlar yo'q."
    else:
        for a in admins:
            name = a['first_name'] or "Nomsiz"
            text += f"• {name} (@{a['username'] or '-'}) - ID: {a['user_id']}\n"
    
    builder = InlineKeyboardBuilder()
    if is_super:
        builder.button(text="➕ Admin qo'shish", callback_data="add_admin")
        builder.button(text="➖ Admin o'chirish", callback_data="remove_admin")
    builder.button(text="⬅️ Ortga", callback_data="back_to_admin")
    builder.adjust(2, 1)
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await callback.answer()

@router.callback_query(F.data == "add_admin")
async def add_admin_prompt(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    is_super = await db.is_super_admin(user_id) or user_id == ADMIN_ID
    if not is_super:
        await callback.answer("❌ Faqat super admin!", show_alert=True)
        return
    
    await callback.message.edit_text("📝 Admin ID raqamini kiriting:", reply_markup=create_cancel_inline())
    await state.set_state(AdminStates.waiting_for_new_admin_id)
    await callback.answer()

@router.message(AdminStates.waiting_for_new_admin_id)
async def process_add_admin(message: Message, state: FSMContext):
    try:
        user_id = int(message.text.strip())
        await db.add_admin(user_id, message.from_user.id)
        await message.answer(f"✅ {user_id} admin bo'ldi!", reply_markup=create_super_admin_menu())
    except ValueError:
        await message.answer("❌ Noto'g'ri ID!", reply_markup=create_super_admin_menu())
    await state.clear()

@router.callback_query(F.data == "remove_admin")
async def remove_admin_prompt(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    is_super = await db.is_super_admin(user_id) or user_id == ADMIN_ID
    if not is_super:
        await callback.answer("❌ Faqat super admin!", show_alert=True)
        return
    
    await callback.message.edit_text("📝 O'chiriladigan admin ID:", reply_markup=create_cancel_inline())
    await state.set_state(AdminStates.waiting_for_remove_admin_id)
    await callback.answer()

@router.message(AdminStates.waiting_for_remove_admin_id)
async def process_remove_admin(message: Message, state: FSMContext):
    try:
        user_id = int(message.text.strip())
        await db.remove_admin(user_id)
        await message.answer(f"✅ {user_id} o'chirildi!", reply_markup=create_super_admin_menu())
    except ValueError:
        await message.answer("❌ Noto'g'ri ID!", reply_markup=create_super_admin_menu())
    await state.clear()

@router.callback_query(F.data == "broadcast")
async def broadcast_prompt(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id != ADMIN_ID and not await db.is_admin(user_id):
        await callback.answer("❌ Ruxsat yo'q!", show_alert=True)
        return
    
    await callback.message.edit_text("📢 Xabarni kiriting:", reply_markup=create_cancel_inline())
    await state.set_state(AdminStates.waiting_for_broadcast_message)
    await callback.answer()

@router.message(AdminStates.waiting_for_broadcast_message)
async def process_broadcast(message: Message, state: FSMContext):
    users = await db.get_all_users(0, 100000)
    ok, fail = 0, 0
    
    status_msg = await message.answer(f"📢 <b>Xabar yuborish boshlandi...</b>\n\nJami foydalanuvchilar: {len(users)}")
    
    for i, u in enumerate(users):
        try:
            await message.bot.send_message(u['user_id'], message.text, parse_mode=ParseMode.HTML)
            ok += 1
        except:
            fail += 1
            
        if i % 10 == 0:
            try:
                await status_msg.edit_text(f"📢 <b>Yuborilmoqda:</b> {i}/{len(users)}\n✅ Muvaffaqiyatli: {ok}\n❌ Xatolik: {fail}")
            except:
                pass
    
    await message.answer(f"✅ <b>Xabar yuborish yakunlandi!</b>\n\n📊 <b>Natija:</b>\n✅ Yetib bordi: <code>{ok}</code>\n❌ Xatolik: <code>{fail}</code>", reply_markup=create_admin_menu())
    await state.clear()

@router.callback_query(F.data == "back_to_admin")
async def back_to_admin(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    user_id = callback.from_user.id
    is_super = await db.is_super_admin(user_id)
    menu = create_super_admin_menu() if is_super else create_admin_menu()
    await callback.message.edit_text("👮 <b>Admin Panel</b>", reply_markup=menu, parse_mode=ParseMode.HTML)
    await callback.answer()

# ==================== KANALLAR BOSHQARUVI ====================

@router.callback_query(F.data == "manage_channels")
async def manage_channels_menu(callback: CallbackQuery):
    user_id = callback.from_user.id
    if user_id != int(os.getenv("ADMIN_ID")) and not await db.is_admin(user_id):
        await callback.answer("❌ Ruxsat yo'q!", show_alert=True)
        return
        
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Kanal qo'shish", callback_data="add_channel")
    builder.button(text="📋 Kanallar ro'yxati", callback_data="channels_list")
    builder.button(text="⬅️ Ortga", callback_data="back_to_admin")
    builder.adjust(2, 1)
    await callback.message.edit_text("📢 <b>Majburiy kanallar boshqaruvi</b>", reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await callback.answer()

@router.callback_query(F.data == "channels_list")
async def channels_list_menu(callback: CallbackQuery):
    channels = await db.get_mandatory_channels()
    if not channels:
        text = "📭 <b>Majburiy kanallar yo'q.</b>"
        builder = InlineKeyboardBuilder()
        builder.button(text="⬅️ Ortga", callback_data="manage_channels")
        await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
        return
        
    builder = InlineKeyboardBuilder()
    text = "📋 <b>Majburiy kanallar:</b>\n\n"
    for ch in channels:
        req_text = "(Zayavka)" if ch['is_request_based'] else "(Ochiq)"
        text += f"• <a href='{ch['url']}'>{ch['title']}</a> {req_text} - ID: <code>{ch['channel_id']}</code>\n"
        builder.button(text=f"🗑 {ch['title'][:10]}", callback_data=f"del_channel_{ch['channel_id']}")
    
    builder.button(text="⬅️ Ortga", callback_data="manage_channels")
    builder.adjust(2)
    await callback.message.edit_text(text, reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML, disable_web_page_preview=True)

@router.callback_query(F.data.startswith("del_channel_"))
async def del_channel(callback: CallbackQuery):
    ch_id = int(callback.data.replace("del_channel_", ""))
    await db.remove_mandatory_channel(ch_id)
    await callback.answer("✅ Kanal o'chirildi!", show_alert=True)
    await channels_list_menu(callback)

@router.callback_query(F.data == "add_channel")
async def add_channel_start(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text("📝 <b>Kanal qo'shish:</b>\n\nIltimos, botni kanalga admin qiling. So'ngra kanaldan istalgan xabarni shu yerga forward qiling yoki kanal username'ini (masalan, <code>@kanalim</code>) yuboring:", reply_markup=create_cancel_inline())
    await state.set_state(AdminStates.waiting_for_channel_forward)
    await callback.answer()

@router.message(AdminStates.waiting_for_channel_forward)
async def process_channel_forward(message: Message, state: FSMContext, bot: Bot):
    channel_id = None
    title = None
    
    if message.forward_from_chat:
        channel_id = message.forward_from_chat.id
        title = message.forward_from_chat.title
    elif message.text and message.text.startswith("@"):
        try:
            chat = await bot.get_chat(message.text.strip())
            channel_id = chat.id
            title = chat.title or message.text.strip()
        except Exception:
            await message.answer("❌ Kanal topilmadi yoki bot u kanalda admin emas. Manzilni to'g'ri kiritganingizga ishonch hosil qiling va qayta urinib ko'ring:")
            return
    else:
        await message.answer("❌ Noto'g'ri format. Iltimos kanaldan xabar forward qiling yoki <code>@kanal</code> ko'rinishida yuboring:")
        return
        
    await state.update_data(new_channel_id=channel_id, new_channel_title=title)
    
    builder = InlineKeyboardBuilder()
    builder.button(text="Ochiq kanal (Oddiy)", callback_data="ctype_public")
    builder.button(text="Zayavka kanal", callback_data="ctype_request")
    builder.button(text="❌ Bekor qilish", callback_data="cancel_action")
    builder.adjust(1)
    
    await message.answer(f"✅ Kanal aniqlandi: <b>{title}</b>\n\nKanal turini tanlang:", reply_markup=builder.as_markup(), parse_mode=ParseMode.HTML)
    await state.set_state(AdminStates.waiting_for_channel_type)

@router.callback_query(AdminStates.waiting_for_channel_type)
async def process_channel_type(callback: CallbackQuery, state: FSMContext):
    is_request = (callback.data == "ctype_request")
    await state.update_data(new_channel_req=is_request)
    
    await callback.message.edit_text("🔗 Endi kanalning havolasini (linkini) yuboring:\n\nMasalan: <i>https://t.me/kanal_linki</i>", reply_markup=create_cancel_inline())
    await state.set_state(AdminStates.waiting_for_channel_link)
    await callback.answer()

@router.message(AdminStates.waiting_for_channel_link)
async def process_channel_link(message: Message, state: FSMContext):
    url = message.text.strip()
    if not url.startswith("http"):
        await message.answer("❌ Noto'g'ri havola. Iltimos, havola yuboring (http... bilan boshlansin):")
        return
        
    data = await state.get_data()
    channel_id = data.get("new_channel_id")
    title = data.get("new_channel_title")
    is_req = data.get("new_channel_req")
    
    res = await db.add_mandatory_channel(channel_id, title, url, is_req)
    if res:
        await message.answer(f"✅ <b>{title}</b> kanali muvaffaqiyatli qo'shildi!", reply_markup=create_admin_menu())
    else:
        await message.answer("❌ Xatolik yuz berdi.", reply_markup=create_admin_menu())
    await state.clear()

# ==================== BOT ISHGA TUSHIRISH ====================

async def main():
    # Database init
    await db._init_database()
    
    # PythonAnywhere proksi sozlamalari (Bepul akkauntlar uchun)
    proxy_url = os.getenv("http_proxy") or "http://proxy.server:3128"
    session = AiohttpSession(proxy=proxy_url) if os.getenv("PYTHONANYWHERE_DOMAIN") else None

    # Bot yaratish
    bot = Bot(
        token=BOT_TOKEN, 
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    dp = Dispatcher()
    dp.message.middleware(SubscriptionMiddleware())
    dp.callback_query.middleware(SubscriptionMiddleware())
    dp.include_router(router)
    
    logger.info("Bot ishga tushdi!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
