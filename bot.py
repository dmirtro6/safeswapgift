import asyncio
import os
import logging
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    WebAppInfo
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from database import init_db, create_deal, get_deal, update_deal_status

logging.basicConfig(level=logging.INFO)

BOT_TOKEN   = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN")
ADMIN_ID    = int(os.getenv("ADMIN_ID", "8549250111"))
WALLET_ADDR = os.getenv("WALLET_ADDRESS", "UQBmU9p-D5vFhpTNI9LxLHQcXt4Afx0lJ1R5s5kkV4Gi4jt1")
MINI_APP_URL = os.getenv("MINI_APP_URL", "https://safeswapgift.vercel.app")  # ← вставишь после деплоя

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# ── FSM States ──────────────────────────────────────
class SellerStates(StatesGroup):
    gift_name    = State()
    currency     = State()
    amount       = State()
    address      = State()

class SupportStates(StatesGroup):
    waiting_msg = State()

# ── Keyboards ────────────────────────────────────────
def main_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌐 Открыть SafeSwapGift", web_app=WebAppInfo(url=MINI_APP_URL))],
        [InlineKeyboardButton(text="📦 Я продавец",  callback_data="role_seller"),
         InlineKeyboardButton(text="🛒 Я покупатель", callback_data="role_buyer")],
        [InlineKeyboardButton(text="💬 Техподдержка", callback_data="support")],
    ])

def currency_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="TON",  callback_data="cur_TON"),
         InlineKeyboardButton(text="USDT", callback_data="cur_USDT")],
        [InlineKeyboardButton(text="RUB 🔜 Soon", callback_data="cur_soon")],
        [InlineKeyboardButton(text="‹ Отмена", callback_data="cancel")],
    ])

def admin_confirm_kb(code: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить получение оплаты", callback_data=f"admin_confirm_{code}")],
        [InlineKeyboardButton(text="❌ Отклонить сделку",            callback_data=f"admin_reject_{code}")],
    ])

def buyer_received_kb(code: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, подарок получен!",   callback_data=f"gift_received_{code}")],
        [InlineKeyboardButton(text="⚠️ Есть проблема",          callback_data=f"gift_problem_{code}")],
    ])

def cancel_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="‹ Отмена", callback_data="cancel")]
    ])

# ── /start ───────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer(
        "🛡️ <b>SafeSwapGift</b>\n\n"
        "Безопасный обмен Telegram-подарков через гарант.\n"
        "Все сделки автоматизированы — выплаты до 15 минут.\n\n"
        "Выберите вашу роль:",
        parse_mode="HTML",
        reply_markup=main_kb()
    )

# ── SELLER FLOW ───────────────────────────────────────
@dp.callback_query(F.data == "role_seller")
async def seller_start(cb: CallbackQuery, state: FSMContext):
    await cb.message.answer(
        "📦 <b>Создание сделки</b>\n\nШаг 1/4 — Введите название подарка:",
        parse_mode="HTML", reply_markup=cancel_kb()
    )
    await state.set_state(SellerStates.gift_name)
    await cb.answer()

@dp.message(SellerStates.gift_name)
async def seller_gift_name(msg: Message, state: FSMContext):
    await state.update_data(gift_name=msg.text)
    await msg.answer("Шаг 2/4 — Выберите валюту:", reply_markup=currency_kb())
    await state.set_state(SellerStates.currency)

@dp.callback_query(F.data.startswith("cur_"), SellerStates.currency)
async def seller_currency(cb: CallbackQuery, state: FSMContext):
    cur = cb.data.replace("cur_", "")
    if cur == "soon":
        await cb.answer("RUB будет доступен скоро!", show_alert=True)
        return
    await state.update_data(currency=cur)
    await cb.message.answer(f"Шаг 3/4 — Введите сумму в {cur}:", reply_markup=cancel_kb())
    await state.set_state(SellerStates.amount)
    await cb.answer()

@dp.message(SellerStates.amount)
async def seller_amount(msg: Message, state: FSMContext):
    try:
        amount = float(msg.text.replace(",", "."))
        if amount <= 0:
            raise ValueError
    except ValueError:
        await msg.answer("❌ Введите корректную сумму, например: <code>50</code>", parse_mode="HTML")
        return
    data = await state.get_data()
    commission = round(amount * 0.012, 6)
    payout = round(amount - commission, 6)
    await state.update_data(amount=amount)
    await msg.answer(
        f"Шаг 4/4 — Введите ваш {data['currency']}-адрес для выплаты:\n\n"
        f"💡 Сумма: <b>{amount} {data['currency']}</b>\n"
        f"📊 Комиссия (1.2%): <b>{commission} {data['currency']}</b>\n"
        f"💚 Вы получите: <b>{payout} {data['currency']}</b>",
        parse_mode="HTML", reply_markup=cancel_kb()
    )
    await state.set_state(SellerStates.address)

@dp.message(SellerStates.address)
async def seller_address(msg: Message, state: FSMContext):
    address = msg.text.strip()
    data = await state.get_data()

    code = create_deal(
        gift_name=data["gift_name"],
        currency=data["currency"],
        amount=data["amount"],
        seller_address=address,
        seller_tg_id=msg.from_user.id,
    )
    deal = get_deal(code)
    await state.clear()

    await msg.answer(
        f"✅ <b>Сделка создана!</b>\n\n"
        f"🔑 Код сделки: <code>{code}</code>\n\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 Сумма: <b>{deal['amount']} {deal['currency']}</b>\n"
        f"📊 Комиссия: <b>{deal['commission']} {deal['currency']}</b>\n"
        f"💚 Вы получите: <b>{deal['seller_payout']} {deal['currency']}</b>\n\n"
        f"📋 <b>Отправьте покупателю:</b>\n"
        f"Код для сделки в @SafeSwapGiftBot: <code>{code}</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🌐 Открыть в Mini App", web_app=WebAppInfo(url=f"{MINI_APP_URL}?code={code}"))],
            [InlineKeyboardButton(text="🏠 Главная", callback_data="go_home")],
        ])
    )

# ── BUYER FLOW ────────────────────────────────────────
@dp.callback_query(F.data == "role_buyer")
async def buyer_start(cb: CallbackQuery):
    await cb.message.answer(
        "🛒 <b>Введите код сделки</b>\n\nПример: <code>SSG-7K2M</code>",
        parse_mode="HTML", reply_markup=cancel_kb()
    )
    await cb.answer()

@dp.message(F.text.regexp(r"^SSG-[A-Z0-9]{4}$"))
async def buyer_code_entered(msg: Message):
    code = msg.text.upper()
    deal = get_deal(code)
    if not deal:
        await msg.answer("❌ Сделка не найдена. Проверьте код и попробуйте снова.")
        return
    if deal["status"] != "waiting_payment":
        status_map = {
            "paid": "💳 Ожидает подтверждения оплаты",
            "confirmed": "📦 Ожидает передачи подарка",
            "completed": "✅ Сделка завершена",
            "rejected": "❌ Сделка отклонена",
        }
        await msg.answer(f"ℹ️ Статус сделки: {status_map.get(deal['status'], deal['status'])}")
        return

    update_deal_status(code, "viewed_by_buyer", msg.from_user.id)

    await msg.answer(
        f"🔍 <b>Сделка найдена!</b>\n\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 К оплате: <b>{deal['amount']} {deal['currency']}</b>\n"
        f"📊 Включая комиссию: <b>{deal['commission']} {deal['currency']}</b>\n\n"
        f"💳 <b>Адрес для перевода (гарант):</b>\n"
        f"<code>{WALLET_ADDR}</code>\n\n"
        f"⚠️ Переводите точную сумму. После перевода нажмите кнопку ниже.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Деньги переведены", callback_data=f"buyer_paid_{code}")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
        ])
    )

@dp.callback_query(F.data.startswith("buyer_paid_"))
async def buyer_paid(cb: CallbackQuery):
    code = cb.data.replace("buyer_paid_", "")
    deal = get_deal(code)
    if not deal:
        await cb.answer("Сделка не найдена", show_alert=True)
        return

    update_deal_status(code, "paid", cb.from_user.id)

    await cb.message.edit_text(
        "⏳ <b>Ожидайте подтверждения</b>\n\nАдминистратор проверяет поступление средств. Обычно это занимает несколько минут.",
        parse_mode="HTML"
    )

    # Notify admin
    seller_info = f"tg_id: {deal['seller_tg_id']}" if deal['seller_tg_id'] else "неизвестен"
    buyer_info  = f"@{cb.from_user.username}" if cb.from_user.username else f"tg_id: {cb.from_user.id}"

    await bot.send_message(
        ADMIN_ID,
        f"🔔 <b>Новая оплата!</b>\n\n"
        f"🔑 Сделка: <code>{code}</code>\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 Сумма: <b>{deal['amount']} {deal['currency']}</b>\n"
        f"👤 Покупатель: {buyer_info}\n"
        f"👤 Продавец: {seller_info}\n\n"
        f"Подтвердите получение средств на кошелёк:\n<code>{WALLET_ADDR}</code>",
        parse_mode="HTML",
        reply_markup=admin_confirm_kb(code)
    )
    await cb.answer()

# ── ADMIN: Confirm payment ─────────────────────────────
@dp.callback_query(F.data.startswith("admin_confirm_"))
async def admin_confirm(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("⛔ Нет доступа", show_alert=True)
        return
    code = cb.data.replace("admin_confirm_", "")
    deal = get_deal(code)
    if not deal:
        await cb.answer("Сделка не найдена", show_alert=True)
        return

    update_deal_status(code, "confirmed")
    await cb.message.edit_text(
        cb.message.text + "\n\n✅ <b>Оплата подтверждена</b>",
        parse_mode="HTML"
    )

    # Notify seller to send gift
    if deal["seller_tg_id"]:
        await bot.send_message(
            deal["seller_tg_id"],
            f"✅ <b>Оплата подтверждена!</b>\n\n"
            f"Сделка: <code>{code}</code>\n"
            f"🎁 Пожалуйста, отправьте подарок <b>{deal['gift_name']}</b> покупателю напрямую в Telegram.\n\n"
            f"После передачи подарка покупатель подтвердит получение, и вы получите выплату.",
            parse_mode="HTML"
        )

    # Notify buyer
    if deal["buyer_tg_id"]:
        await bot.send_message(
            deal["buyer_tg_id"],
            f"✅ <b>Оплата подтверждена!</b>\n\n"
            f"Сделка: <code>{code}</code>\n"
            f"Продавец скоро отправит вам подарок <b>{deal['gift_name']}</b>.\n\n"
            f"Как только получите — нажмите кнопку:",
            parse_mode="HTML",
            reply_markup=buyer_received_kb(code)
        )
    await cb.answer("✅ Оплата подтверждена!")

@dp.callback_query(F.data.startswith("admin_reject_"))
async def admin_reject(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("⛔ Нет доступа", show_alert=True)
        return
    code = cb.data.replace("admin_reject_", "")
    deal = get_deal(code)
    update_deal_status(code, "rejected")
    await cb.message.edit_text(cb.message.text + "\n\n❌ <b>Сделка отклонена</b>", parse_mode="HTML")
    if deal and deal["buyer_tg_id"]:
        await bot.send_message(
            deal["buyer_tg_id"],
            f"❌ Сделка <code>{code}</code> отклонена администратором. "
            f"Если вы уже перевели деньги — напишите в техподдержку.",
            parse_mode="HTML"
        )
    await cb.answer("❌ Сделка отклонена")

# ── BUYER: Confirm gift received ──────────────────────
@dp.callback_query(F.data.startswith("gift_received_"))
async def gift_received(cb: CallbackQuery):
    code = cb.data.replace("gift_received_", "")
    deal = get_deal(code)
    if not deal:
        await cb.answer("Сделка не найдена", show_alert=True)
        return

    update_deal_status(code, "completed")
    await cb.message.edit_text(
        f"🎉 <b>Сделка завершена!</b>\n\nСпасибо за использование SafeSwapGift!\n"
        f"Код: <code>{code}</code>",
        parse_mode="HTML"
    )

    # Notify admin to payout seller
    await bot.send_message(
        ADMIN_ID,
        f"💸 <b>Выплатить продавцу!</b>\n\n"
        f"🔑 Сделка: <code>{code}</code>\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 Сумма к выплате: <b>{deal['seller_payout']} {deal['currency']}</b>\n"
        f"📬 Адрес продавца:\n<code>{deal['seller_address']}</code>\n\n"
        f"✅ Покупатель подтвердил получение подарка.",
        parse_mode="HTML"
    )

    # Notify seller
    if deal["seller_tg_id"]:
        await bot.send_message(
            deal["seller_tg_id"],
            f"🎉 <b>Покупатель подтвердил получение подарка!</b>\n\n"
            f"Сделка: <code>{code}</code>\n"
            f"💚 Выплата <b>{deal['seller_payout']} {deal['currency']}</b> отправляется на ваш адрес.",
            parse_mode="HTML"
        )
    await cb.answer("🎉 Сделка завершена!")

@dp.callback_query(F.data.startswith("gift_problem_"))
async def gift_problem(cb: CallbackQuery):
    code = cb.data.replace("gift_problem_", "")
    await cb.message.answer(
        f"⚠️ Обращение по сделке <code>{code}</code> отправлено в техподдержку. "
        f"Ответим в течение 5 минут.",
        parse_mode="HTML"
    )
    await bot.send_message(
        ADMIN_ID,
        f"⚠️ <b>Проблема со сделкой!</b>\n\n"
        f"🔑 Код: <code>{code}</code>\n"
        f"👤 Покупатель: @{cb.from_user.username or cb.from_user.id}\n\n"
        f"Покупатель сообщает о проблеме с получением подарка.",
        parse_mode="HTML"
    )
    await cb.answer()

# ── SUPPORT ──────────────────────────────────────────
@dp.callback_query(F.data == "support")
async def support_start(cb: CallbackQuery, state: FSMContext):
    await cb.message.answer(
        "💬 <b>Техподдержка</b>\n\nНапишите ваш вопрос — ответим в течение 5 минут.",
        parse_mode="HTML", reply_markup=cancel_kb()
    )
    await state.set_state(SupportStates.waiting_msg)
    await cb.answer()

@dp.message(SupportStates.waiting_msg)
async def support_msg(msg: Message, state: FSMContext):
    username = f"@{msg.from_user.username}" if msg.from_user.username else f"tg_id: {msg.from_user.id}"
    name = msg.from_user.full_name
    await bot.send_message(
        ADMIN_ID,
        f"📩 <b>Новое обращение в поддержку</b>\n\n"
        f"👤 Имя: {name}\n"
        f"🔗 Username: {username}\n\n"
        f"💬 Сообщение:\n{msg.text}",
        parse_mode="HTML"
    )
    await msg.answer(
        "✅ <b>Сообщение отправлено!</b>\n\nМы ответим вам лично в Telegram в течение ~5 минут.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Главная", callback_data="go_home")]
        ])
    )
    await state.clear()

# ── Utils ─────────────────────────────────────────────
@dp.callback_query(F.data == "cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.answer("Отменено. Возвращаю на главную.", reply_markup=main_kb())
    await cb.answer()

@dp.callback_query(F.data == "go_home")
async def go_home(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.answer(
        "🛡️ <b>SafeSwapGift</b> — главное меню:",
        parse_mode="HTML", reply_markup=main_kb()
    )
    await cb.answer()

# ── Run ───────────────────────────────────────────────
async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
