import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from database import init_db, create_deal, get_deal, update_deal_status

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup():
    init_db()

# ── Models ──────────────────────────────────────────
class CreateDealRequest(BaseModel):
    gift_name: str
    currency: str        # TON | USDT
    amount: float
    seller_address: str
    seller_tg_id: int | None = None

class StatusUpdateRequest(BaseModel):
    code: str
    status: str
    buyer_tg_id: int | None = None

# ── Routes ──────────────────────────────────────────
@app.post("/api/deals")
def api_create_deal(req: CreateDealRequest):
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
    return {"ok": True, "deal": deal}

@app.get("/api/deals/{code}")
def api_get_deal(code: str):
    deal = get_deal(code)
    if not deal:
        raise HTTPException(404, "Deal not found")
    return {"ok": True, "deal": deal}

@app.post("/api/deals/status")
def api_update_status(req: StatusUpdateRequest):
    deal = get_deal(req.code)
    if not deal:
        raise HTTPException(404, "Deal not found")
    update_deal_status(req.code, req.status, req.buyer_tg_id)
    return {"ok": True}

@app.get("/health")
def health():
    return {"status": "ok"}
