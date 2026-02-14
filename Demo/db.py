import sqlite3
from datetime import datetime
from typing import Optional

# from patho_reqest import calculate_price, create_order_from_pathao

DB_PATH = "inventory.db" 
MERCHANT_STORE_ID=130903

# -------------------------
# DB helpers
# -------------------------
def get_conn():
    conn = sqlite3.connect(DB_PATH) #create inventory.db file 
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn

def now_iso() -> str:
    """Returns current local datetime in ISO 8601 format (YYYY-MM-DDTHH:MM:SS)."""
    return datetime.now().isoformat(timespec="seconds")

# -------------------------
# Schema
# -------------------------
def init_db(silent: bool = False):
    """
    Tables:
      - products
      - product_variants (weight_per_unit mandatory)
      - sales (one row = one SKU transaction)
      - stock_movements (ledger; SALES_* must link to sales_id FK)
    """
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL,
                description TEXT,
                is_active   INTEGER NOT NULL DEFAULT 1,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS product_variants (
                id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id            INTEGER NOT NULL,
                sku                   TEXT NOT NULL UNIQUE,
                size                  TEXT,
                color                 TEXT,
                weight_per_unit       REAL NOT NULL CHECK (weight_per_unit > 0),
                reorder_point_default INTEGER NOT NULL DEFAULT 0,
                is_active             INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE RESTRICT
            );

            -- Sales table (remaining_payment removed)
            CREATE TABLE IF NOT EXISTS sales (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at        TEXT NOT NULL,
                occurred_at       TEXT NOT NULL,

                status TEXT NOT NULL CHECK (
                    status IN ('CREATED','SHIPPED','DELIVERED','CANCELLED','SALE_COMPLETE','SALE_CANCELLED', 'PENDING')
                ),

                consignment_id    TEXT,

                sku               TEXT NOT NULL,
                variant_id        INTEGER NOT NULL,
                qty               INTEGER NOT NULL CHECK (qty > 0),

                name              TEXT NOT NULL,
                address           TEXT NOT NULL,
                phone             TEXT NOT NULL,

                mode_of_payment TEXT NOT NULL CHECK (
                    mode_of_payment IN ('COD','BANK','WALLET','CASH','FONEPAY','OTHER')),

                initial_payment   REAL NOT NULL CHECK (initial_payment >= 0),
                paid_to           TEXT NOT NULL,
                total_amount      REAL NOT NULL CHECK (total_amount >= 0),
                delivery_mode     TEXT NOT NULL DEFAULT 'SELF' CHECK (delivery_mode IN ('SELF','PATHAO', 'INSIDE_CITY')),
                delivered_by      TEXT NULL,
                final_payment     REAL NOT NULL CHECK (final_payment >= 0),

                delivery_fee      REAL,
                cod_fee           REAL,
                discount          REAL,
                promo_discount    REAL,
                additional_charge REAL,

                note              TEXT,

                FOREIGN KEY (variant_id) REFERENCES product_variants(id) ON DELETE RESTRICT
            );

            CREATE INDEX IF NOT EXISTS idx_sales_status_time ON sales(status, occurred_at);
            CREATE INDEX IF NOT EXISTS idx_sales_variant_time ON sales(variant_id, occurred_at);

            -- Stock ledger
            CREATE TABLE IF NOT EXISTS stock_movements (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at TEXT NOT NULL,
                created_at  TEXT NOT NULL,
                variant_id  INTEGER NOT NULL,
                qty_delta   INTEGER NOT NULL,
                batch_cost  REAL,
                reason TEXT NOT NULL CHECK (reason IN ('PURCHASE_IN','RETURN_IN','DAMAGED_OUT','ADJUSTMENT_IN','ADJUSTMENT_OUT','ORDER_RESERVE','ORDER_DELIVERED','SALE_COMPLETE','ORDER_CANCEL','SALE_CANCEL')),

                sales_id    INTEGER,
                note        TEXT,
                created_by  TEXT,

                FOREIGN KEY (variant_id) REFERENCES product_variants(id) ON DELETE RESTRICT,
                FOREIGN KEY (sales_id) REFERENCES sales(id) ON DELETE SET NULL,

                CHECK (
                    -- PURCHASE_IN must increase stock and require batch_cost
                    (reason = 'PURCHASE_IN' AND qty_delta > 0 AND batch_cost IS NOT NULL AND sales_id IS NULL)

                    OR

                    -- ORDER_RESERVE (stock out)
                    (reason IN ('ORDER_RESERVE')
                        AND qty_delta < 0
                        AND sales_id IS NOT NULL
                        AND batch_cost IS NULL)

                     OR

                    -- ORDER DELIVERED (no stock change)
                    (reason = 'ORDER_DELIVERED'
                        AND qty_delta = 0
                        AND sales_id IS NOT NULL
                        AND batch_cost IS NULL)

                    OR
                    --  -- DIRECT SALE (stock out)
                    (reason IN ('SALE_COMPLETE')
                        AND qty_delta < 0
                        AND sales_id IS NOT NULL
                        AND batch_cost IS NULL)


                    OR

                    -- ORDER_CANCEL and SALE_CANCEL must return stock and link to sales_id
                    (reason IN ('ORDER_CANCEL','SALE_CANCEL') 
                        AND qty_delta > 0 
                        AND sales_id IS NOT NULL 
                        AND batch_cost IS NULL)

                    OR

                    -- Other manual adjustments
                    (reason IN ('RETURN_IN','DAMAGED_OUT','ADJUSTMENT_IN','ADJUSTMENT_OUT')
                        AND sales_id IS NULL)
                )
            );

            CREATE INDEX IF NOT EXISTS idx_movements_variant_time ON stock_movements(variant_id, occurred_at);
            CREATE INDEX IF NOT EXISTS idx_movements_sales_id ON stock_movements(sales_id);
            """
        )
    if not silent:
        print(f"DB ready: {DB_PATH}")

def ensure_db():
    init_db(silent=True)
