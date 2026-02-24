import os
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from database import init_db, create_deal, get_deal, update_deal_status

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BOT_TOKEN   = os.getenv("BOT_TOKEN", "")
ADMIN_ID    = int(os.getenv("ADMIN_ID", "8549250111"))
WALLET_ADDR = os.getenv("WALLET_ADDRESS", "UQBmU9p-D5vFhpTNI9LxLHQcXt4Afx0lJ1R5s5kkV4Gi4jt1")

@app.on_event("startup")
def startup():
    init_db()

async def tg_send(chat_id: int, text: str, reply_markup: dict = None):
    if not BOT_TOKEN:
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if reply_markup:
        payload["reply_markup"] = reply_markup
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

@app.post("/api/deals")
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

@app.get("/api/deals/{code}")
def api_get_deal(code: str):
    deal = get_deal(code)
    if not deal:
        raise HTTPException(404, "Deal not found")
    return {"ok": True, "deal": deal}

@app.post("/api/deals/status")
async def api_update_status(req: StatusUpdateRequest):
    deal = get_deal(req.code)
    if not deal:
        raise HTTPException(404, "Deal not found")

    update_deal_status(req.code, req.status, req.buyer_tg_id)

    if req.status == "paid":
        buyer_info = f"@{req.buyer_username}" if req.buyer_username else (
            f"tg_id: {req.buyer_tg_id}" if req.buyer_tg_id else "неизвестен (Mini App)"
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
            reply_markup={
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
            f"📬 Адрес продавца:\n<code>{deal['seller_address']}</code>\n\n"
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

@app.get("/health")
def health():
    return {"status": "ok"}
