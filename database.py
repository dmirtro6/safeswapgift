import sqlite3
import random
import string
from datetime import datetime

DB_PATH = "safeswapgift.db"

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS deals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            gift_name TEXT NOT NULL,
            currency TEXT NOT NULL,
            amount REAL NOT NULL,
            commission REAL NOT NULL,
            seller_payout REAL NOT NULL,
            seller_address TEXT NOT NULL,
            seller_tg_id INTEGER,
            buyer_tg_id INTEGER,
            status TEXT DEFAULT 'waiting_payment',
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()

def generate_code():
    chars = string.ascii_uppercase + string.digits
    suffix = ''.join(random.choices(chars, k=4))
    return f"SSG-{suffix}"

def create_deal(gift_name, currency, amount, seller_address, seller_tg_id):
    commission = round(amount * 0.012, 6)
    seller_payout = round(amount - commission, 6)
    code = generate_code()
    conn = get_conn()
    c = conn.cursor()
    # ensure unique code
    while True:
        try:
            c.execute("""
                INSERT INTO deals (code, gift_name, currency, amount, commission, seller_payout, seller_address, seller_tg_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (code, gift_name, currency, amount, commission, seller_payout, seller_address, seller_tg_id, datetime.now().isoformat()))
            conn.commit()
            break
        except sqlite3.IntegrityError:
            code = generate_code()
    conn.close()
    return code

def get_deal(code):
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT * FROM deals WHERE code = ?", (code.upper(),))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def update_deal_status(code, status, buyer_tg_id=None):
    conn = get_conn()
    c = conn.cursor()
    if buyer_tg_id:
        c.execute("UPDATE deals SET status=?, buyer_tg_id=? WHERE code=?", (status, buyer_tg_id, code))
    else:
        c.execute("UPDATE deals SET status=? WHERE code=?", (status, code))
    conn.commit()
    conn.close()
