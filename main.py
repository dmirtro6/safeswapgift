import asyncio
import os
import logging
import threading
import httpx
import uvicorn

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

from database import init_db, create_deal, get_deal, update_deal_status

logging.basicConfig(level=logging.INFO)

BOT_TOKEN    = os.getenv("BOT_TOKEN", "")
ADMIN_ID     = int(os.getenv("ADMIN_ID", "8549250111"))
WALLET_ADDR  = os.getenv("WALLET_ADDRESS", "UQBmU9p-D5vFhpTNI9LxLHQcXt4Afx0lJ1R5s5kkV4Gi4jt1")
MINI_APP_URL = os.getenv("MINI_APP_URL", "https://safeswapgift-miniapp.vercel.app")

bot = Bot(token=BOT_TOKEN)
dp  = Dispatcher(storage=MemoryStorage())

# ══════════════════════════════════════════
#  FASTAPI
# ══════════════════════════════════════════
api = FastAPI()
api.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

@api.on_event("startup")
def startup():
    init_db()

async def tg_send(chat_id: int, text: str, markup: dict = None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if markup:
        payload["reply_markup"] = markup
    async with httpx.AsyncClient() as client:
        await client.post(url, json=payload, timeout=10)

class CreateDealRequest(BaseModel):
    gift_name: str
    currency: str
    amount: float
    seller_address: str
    seller_tg_id: int | None = None

class StatusUpdateRequest(BaseModel):
    code: str
    status: str
    buyer_tg_id: int | None = None
    buyer_username: str | None = None

@api.post("/api/deals")
async def api_create_deal(req: CreateDealRequest):
    if req.currency not in ("TON", "USDT"):
        raise HTTPException(400, "Invalid currency")
    if req.amount <= 0:
        raise HTTPException(400, "Amount must be positive")
    code = create_deal(
        gift_name=req.gift_name,
        currency=req.currency,
        amount=req.amount,
        seller_address=req.seller_address,
        seller_tg_id=req.seller_tg_id,
    )
    deal = get_deal(code)
    await tg_send(
        ADMIN_ID,
        f"📦 <b>Новая сделка создана</b>\n\n"
        f"🔑 Код: <code>{code}</code>\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 Сумма: <b>{deal['amount']} {deal['currency']}</b>\n"
        f"📬 Адрес продавца: <code>{deal['seller_address']}</code>"
    )
    return {"ok": True, "deal": deal}

@api.get("/api/deals/{code}")
def api_get_deal(code: str):
    deal = get_deal(code)
    if not deal:
        raise HTTPException(404, "Deal not found")
    return {"ok": True, "deal": deal}

@api.post("/api/deals/status")
async def api_update_status(req: StatusUpdateRequest):
    deal = get_deal(req.code)
    if not deal:
        raise HTTPException(404, "Deal not found")

    update_deal_status(req.code, req.status, req.buyer_tg_id)

    if req.status == "paid":
        buyer_info = f"@{req.buyer_username}" if req.buyer_username else (
            f"tg_id: {req.buyer_tg_id}" if req.buyer_tg_id else "из Mini App"
        )
        await tg_send(
            ADMIN_ID,
            f"🔔 <b>Покупатель сообщает об оплате!</b>\n\n"
            f"🔑 Сделка: <code>{req.code}</code>\n"
            f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
            f"💰 Сумма: <b>{deal['amount']} {deal['currency']}</b>\n"
            f"👤 Покупатель: {buyer_info}\n\n"
            f"Проверьте поступление на кошелёк:\n"
            f"<code>{WALLET_ADDR}</code>",
            markup={
                "inline_keyboard": [
                    [{"text": "✅ Подтвердить получение оплаты", "callback_data": f"admin_confirm_{req.code}"}],
                    [{"text": "❌ Отклонить сделку", "callback_data": f"admin_reject_{req.code}"}]
                ]
            }
        )

    elif req.status == "completed":
        await tg_send(
            ADMIN_ID,
            f"💸 <b>Выплатить продавцу!</b>\n\n"
            f"🔑 Сделка: <code>{req.code}</code>\n"
            f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
            f"💰 К выплате: <b>{deal['seller_payout']} {deal['currency']}</b>\n"
            f"📬 Адрес:\n<code>{deal['seller_address']}</code>\n\n"
            f"✅ Покупатель подтвердил получение подарка."
        )
        if deal["seller_tg_id"]:
            await tg_send(
                deal["seller_tg_id"],
                f"🎉 <b>Покупатель подтвердил получение!</b>\n\n"
                f"Сделка: <code>{req.code}</code>\n"
                f"💚 Выплата <b>{deal['seller_payout']} {deal['currency']}</b> отправляется на ваш адрес."
            )

    return {"ok": True}

@api.get("/health")
def health():
    return {"status": "ok"}

# ══════════════════════════════════════════
#  BOT FSM
# ══════════════════════════════════════════
class SellerStates(StatesGroup):
    gift_name = State()
    currency  = State()
    amount    = State()
    address   = State()

class SupportStates(StatesGroup):
    waiting_msg = State()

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

def cancel_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="‹ Отмена", callback_data="cancel")]
    ])

def admin_confirm_kb(code):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить получение оплаты", callback_data=f"admin_confirm_{code}")],
        [InlineKeyboardButton(text="❌ Отклонить сделку", callback_data=f"admin_reject_{code}")],
    ])

def buyer_received_kb(code):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, подарок получен!", callback_data=f"gift_received_{code}")],
        [InlineKeyboardButton(text="⚠️ Есть проблема",       callback_data=f"gift_problem_{code}")],
    ])

@dp.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer(
        "🛡️ <b>SafeSwapGift</b>\n\nБезопасный обмен Telegram-подарков через гарант.\nВсе сделки автоматизированы — выплаты до 15 минут.\n\nВыберите вашу роль:",
        parse_mode="HTML", reply_markup=main_kb()
    )

@dp.callback_query(F.data == "role_seller")
async def seller_start(cb: CallbackQuery, state: FSMContext):
    await cb.message.answer("📦 <b>Создание сделки</b>\n\nШаг 1/4 — Введите название подарка:", parse_mode="HTML", reply_markup=cancel_kb())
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
        if amount <= 0: raise ValueError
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
    data = await state.get_data()
    code = create_deal(
        gift_name=data["gift_name"], currency=data["currency"],
        amount=data["amount"], seller_address=msg.text.strip(),
        seller_tg_id=msg.from_user.id,
    )
    deal = get_deal(code)
    await state.clear()
    await msg.answer(
        f"✅ <b>Сделка создана!</b>\n\n"
        f"🔑 Код сделки: <code>{code}</code>\n\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 Сумма: <b>{deal['amount']} {deal['currency']}</b>\n"
        f"💚 Вы получите: <b>{deal['seller_payout']} {deal['currency']}</b>\n\n"
        f"📋 Отправьте покупателю код: <code>{code}</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Главная", callback_data="go_home")]
        ])
    )

@dp.callback_query(F.data == "role_buyer")
async def buyer_start(cb: CallbackQuery):
    await cb.message.answer("🛒 <b>Введите код сделки</b>\n\nПример: <code>SSG-7K2M</code>", parse_mode="HTML", reply_markup=cancel_kb())
    await cb.answer()

@dp.message(F.text.regexp(r"^SSG-[A-Z0-9]{4}$"))
async def buyer_code_entered(msg: Message):
    code = msg.text.upper()
    deal = get_deal(code)
    if not deal:
        await msg.answer("❌ Сделка не найдена.")
        return
    await msg.answer(
        f"🔍 <b>Сделка найдена!</b>\n\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 К оплате: <b>{deal['amount']} {deal['currency']}</b>\n\n"
        f"💳 <b>Адрес гаранта:</b>\n<code>{WALLET_ADDR}</code>",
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
    await cb.message.edit_text("⏳ <b>Ожидайте подтверждения</b>\n\nАдминистратор проверяет поступление средств.", parse_mode="HTML")
    buyer_info = f"@{cb.from_user.username}" if cb.from_user.username else f"tg_id: {cb.from_user.id}"
    await bot.send_message(
        ADMIN_ID,
        f"🔔 <b>Новая оплата!</b>\n\n"
        f"🔑 Сделка: <code>{code}</code>\n"
        f"🎁 Подарок: <b>{deal['gift_name']}</b>\n"
        f"💰 Сумма: <b>{deal['amount']} {deal['currency']}</b>\n"
        f"👤 Покупатель: {buyer_info}\n\n"
        f"Кошелёк гаранта:\n<code>{WALLET_ADDR}</code>",
        parse_mode="HTML", reply_markup=admin_confirm_kb(code)
    )
    await cb.answer()

@dp.callback_query(F.data.startswith("admin_confirm_"))
async def admin_confirm(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("⛔ Нет доступа", show_alert=True)
        return
    code = cb.data.replace("admin_confirm_", "")
    deal = get_deal(code)
    update_deal_status(code, "confirmed")
    await cb.message.edit_text(cb.message.text + "\n\n✅ <b>Оплата подтверждена</b>", parse_mode="HTML")
    if deal["seller_tg_id"]:
        await bot.send_message(deal["seller_tg_id"],
            f"✅ <b>Оплата подтверждена!</b>\n\nСделка: <code>{code}</code>\nОтправьте подарок <b>{deal['gift_name']}</b> покупателю в Telegram.",
            parse_mode="HTML")
    if deal["buyer_tg_id"]:
        await bot.send_message(deal["buyer_tg_id"],
            f"✅ <b>Оплата подтверждена!</b>\n\nСделка: <code>{code}</code>\nПродавец скоро отправит вам подарок.",
            parse_mode="HTML", reply_markup=buyer_received_kb(code))
    await cb.answer("✅ Подтверждено!")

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
        await bot.send_message(deal["buyer_tg_id"], f"❌ Сделка <code>{code}</code> отклонена. Напишите в поддержку.", parse_mode="HTML")
    await cb.answer("❌ Отклонено")

@dp.callback_query(F.data.startswith("gift_received_"))
async def gift_received(cb: CallbackQuery):
    code = cb.data.replace("gift_received_", "")
    deal = get_deal(code)
    update_deal_status(code, "completed")
    await cb.message.edit_text(f"🎉 <b>Сделка завершена!</b>\n\nКод: <code>{code}</code>", parse_mode="HTML")
    await bot.send_message(ADMIN_ID,
        f"💸 <b>Выплатить продавцу!</b>\n\n🔑 Сделка: <code>{code}</code>\n"
        f"💰 К выплате: <b>{deal['seller_payout']} {deal['currency']}</b>\n"
        f"📬 Адрес:\n<code>{deal['seller_address']}</code>", parse_mode="HTML")
    if deal["seller_tg_id"]:
        await bot.send_message(deal["seller_tg_id"],
            f"🎉 <b>Покупатель подтвердил получение!</b>\n\nВыплата <b>{deal['seller_payout']} {deal['currency']}</b> отправляется на ваш адрес.",
            parse_mode="HTML")
    await cb.answer("🎉 Завершено!")

@dp.callback_query(F.data.startswith("gift_problem_"))
async def gift_problem(cb: CallbackQuery):
    code = cb.data.replace("gift_problem_", "")
    await bot.send_message(ADMIN_ID, f"⚠️ <b>Проблема со сделкой!</b>\n\n🔑 Код: <code>{code}</code>\n👤 Покупатель: @{cb.from_user.username or cb.from_user.id}", parse_mode="HTML")
    await cb.message.answer("⚠️ Обращение отправлено в поддержку. Ответим в течение 5 минут.")
    await cb.answer()

@dp.callback_query(F.data == "support")
async def support_start(cb: CallbackQuery, state: FSMContext):
    await cb.message.answer("💬 <b>Техподдержка</b>\n\nНапишите ваш вопрос:", parse_mode="HTML", reply_markup=cancel_kb())
    await state.set_state(SupportStates.waiting_msg)
    await cb.answer()

@dp.message(SupportStates.waiting_msg)
async def support_msg(msg: Message, state: FSMContext):
    username = f"@{msg.from_user.username}" if msg.from_user.username else f"tg_id: {msg.from_user.id}"
    await bot.send_message(ADMIN_ID,
        f"📩 <b>Обращение в поддержку</b>\n\n👤 {msg.from_user.full_name}\n🔗 {username}\n\n💬 {msg.text}",
        parse_mode="HTML")
    await msg.answer("✅ Сообщение отправлено! Ответим в течение ~5 минут.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Главная", callback_data="go_home")]]))
    await state.clear()

@dp.callback_query(F.data == "cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.answer("Отменено.", reply_markup=main_kb())
    await cb.answer()

@dp.callback_query(F.data == "go_home")
async def go_home(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.answer("🛡️ <b>SafeSwapGift</b> — главное меню:", parse_mode="HTML", reply_markup=main_kb())
    await cb.answer()

# ══════════════════════════════════════════
#  ЗАПУСК ВМЕСТЕ
# ══════════════════════════════════════════
async def run_bot():
    await dp.start_polling(bot)

async def run_api():
    config = uvicorn.Config(api, host="0.0.0.0", port=int(os.getenv("PORT", 8080)), log_level="info")
    server = uvicorn.Server(config)
    await server.serve()

async def main():
    init_db()
    await asyncio.gather(run_bot(), run_api())

if __name__ == "__main__":
    asyncio.run(main())
