from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

from flask import Flask, jsonify, redirect, render_template, request

from patho_reqest import calculate_price, city_info, create_order_from_pathao, zone_info
from req import compute_stock, ensure_db, get_variant_by_sku, now_iso

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "inventory.db")

app = Flask(__name__, template_folder="templates", static_folder="static")


# -----------------------------
# DB helpers
# -----------------------------
def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def iso_now() -> str:
    # stored as text; consistent lexicographic ordering for SQLite
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_dt(dt_str: str) -> str:
    """
    Accepts:
      - 'YYYY-MM-DDTHH:MM' (from datetime-local input)
      - 'YYYY-MM-DD HH:MM:SS'
      - 'YYYY-MM-DD HH:MM'
    Returns:
      - 'YYYY-MM-DD HH:MM:SS'
    """
    s = (dt_str or "").strip()
    if not s:
        raise ValueError("occurred_at is required")

    # datetime-local: 2026-01-24T14:30
    if "T" in s and len(s) == 16:
        dt = datetime.strptime(s, "%Y-%m-%dT%H:%M")
        return dt.strftime("%Y-%m-%d %H:%M:%S")

    # maybe 'YYYY-MM-DD HH:MM'
    if len(s) == 16 and " " in s:
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M")
        return dt.strftime("%Y-%m-%d %H:%M:%S")

    # already with seconds
    if len(s) == 19 and " " in s:
        # validate format
        dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        return dt.strftime("%Y-%m-%d %H:%M:%S")

    raise ValueError("Invalid datetime format. Use datetime-local or 'YYYY-MM-DD HH:MM:SS'.")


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

                status            TEXT NOT NULL,
                consignment_id    TEXT,

                sku               TEXT NOT NULL,
                variant_id        INTEGER NOT NULL,
                qty               INTEGER NOT NULL CHECK (qty > 0),

                name              TEXT NOT NULL,
                address           TEXT NOT NULL,
                phone             TEXT NOT NULL,

                mode_of_payment   TEXT NOT NULL,
                initial_payment   REAL NOT NULL CHECK (initial_payment >= 0),
                paid_to           TEXT NOT NULL,
                total_amount      REAL NOT NULL CHECK (total_amount >= 0),
                delivered_by      TEXT NOT NULL,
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
                reason      TEXT NOT NULL,
                sales_id    INTEGER,
                note        TEXT,
                created_by  TEXT,

                FOREIGN KEY (variant_id) REFERENCES product_variants(id) ON DELETE RESTRICT,
                FOREIGN KEY (sales_id) REFERENCES sales(id) ON DELETE SET NULL,

                CHECK (
                    (reason = 'PURCHASE_IN' AND qty_delta > 0 AND batch_cost IS NOT NULL AND sales_id IS NULL)
                    OR
                    (reason IN ('SALES_AUTO','SALES_MANUAL') AND qty_delta < 0 AND sales_id IS NOT NULL AND batch_cost IS NULL)
                    OR
                    (reason NOT IN ('PURCHASE_IN', 'SALES_AUTO', 'SALES_MANUAL'))
                )
            );

            CREATE INDEX IF NOT EXISTS idx_movements_variant_time ON stock_movements(variant_id, occurred_at);
            CREATE INDEX IF NOT EXISTS idx_movements_sales_id ON stock_movements(sales_id);
            """
        )
    if not silent:
        print(f"DB ready: {DB_PATH}")


def json_error(msg: str, status: int = 400):
    return jsonify({"error": msg}), status


def fetch_one(conn: sqlite3.Connection, sql: str, params: Tuple[Any, ...] = ()) -> Optional[sqlite3.Row]:
    cur = conn.execute(sql, params)
    return cur.fetchone()


def fetch_all(conn: sqlite3.Connection, sql: str, params: Tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    cur = conn.execute(sql, params)
    return cur.fetchall()


# -----------------------------
# HTML Pages
# -----------------------------
@app.get("/")
def home():
    return render_template("dashboard.html")


@app.get("/dashboard")
def page_dashboard():
    return render_template("dashboard.html")


@app.get("/products")
def page_products():
    return render_template("products.html")

@app.get("/create_order")
def create_order():
    with get_conn() as conn:
        products = conn.execute("SELECT id, name FROM products ORDER BY name").fetchall()
    return render_template("order_create.html", mode="order", products=products)

@app.get("/create_sales")
def create_sales():
    with get_conn() as conn:
        products = conn.execute("SELECT id, name FROM products ORDER BY name").fetchall()
    print('-----------------------',products[2]['name'])    
    return render_template("order_create.html", mode="sale",products=products)
@app.get("/add_stock")
def add_stock(msg=None):
    with get_conn() as conn:
        products = conn.execute("SELECT id, name FROM products ORDER BY name").fetchall()
        print(products)
    return render_template(
        "change_stock.html",
        products=products,
        error=None,
        success=msg,
        form={}
    )
@app.get("/api/products/<int:product_id>/sizes")
def api_sizes(product_id: int):
    ensure_db()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT size, weight_per_unit "
            "FROM product_variants WHERE product_id=? ORDER BY size",
            (product_id,)
        ).fetchall()

    return jsonify({
        "variants": [
            {"size": r["size"], "weight": r["weight_per_unit"]}
            for r in rows
            if r["size"] is not None and r["weight_per_unit"] is not None
        ]
    })

@app.get("/api/products/<int:product_id>/weights")
def api_weights(product_id: int):
    size = (request.args.get("size") or "").strip()
    ensure_db()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT weight_per_unit FROM product_variants WHERE product_id=? AND size=? ORDER BY weight_per_unit",
            (product_id, size)
        ).fetchall()
    return jsonify({"weights": [r["weight_per_unit"] for r in rows if r["weight_per_unit"] is not None]})

@app.get("/api/variant/resolve")
def api_variant_resolve():
    product_id = (request.args.get("product_id") or "").strip()
    size = (request.args.get("size") or "").strip()
    weight = (request.args.get("weight") or "").strip()

    ensure_db()
    with get_conn() as conn:
        v = resolve_variant(conn, int(product_id), size, weight)
        if not v:
            return jsonify({"found": False})
        current = compute_stock(conn, int(v["id"]))
        return jsonify({
            "found": True,
            "sku": v["sku"],
            "is_active": bool(v["is_active"]),
            "current_stock": current
        })
@app.post("/stock/adjust")
def stock_adjust():
    ensure_db()

    product_id = (request.form.get("product_id") or "").strip()
    size = (request.form.get("size") or "").strip()
    weight = (request.form.get("weight") or "").strip()

    qty_delta_raw = (request.form.get("qty_delta") or "").strip()
    reason = (request.form.get("reason") or "").strip().upper()
    batch_cost_raw = (request.form.get("batch_cost") or "").strip()

    occurred_at = (request.form.get("occurred_at") or "").strip() or now_iso()
    note = (request.form.get("note") or "").strip() or None
    created_by = (request.form.get("created_by") or "").strip() or None

    form = {
        "product_id": product_id, "size": size, "weight": weight,
        "qty_delta": qty_delta_raw, "reason": reason, "batch_cost": batch_cost_raw,
        "occurred_at": (request.form.get("occurred_at") or "").strip(),
        "note": (request.form.get("note") or "").strip(),
        "created_by": (request.form.get("created_by") or "").strip(),
    }

    # parse qty
    try:
        qty_delta = int(qty_delta_raw)
    except Exception:
        return _render_stock_error("qty_delta must be an integer.", form)

    allowed = {"PURCHASE_IN", "RETURN_IN", "DAMAGED_OUT", "ADJUSTMENT_IN", "ADJUSTMENT_OUT"}
    if reason not in allowed:
        return _render_stock_error("Invalid reason.", form)

    if reason in ("SALES_AUTO", "SALES_MANUAL"):
        return _render_stock_error("Denied: SALES_* must be created through Sales menu.", form)

    if not product_id or not size or not weight:
        return _render_stock_error("Select product, size, and weight.", form)

    with get_conn() as conn:
        v = resolve_variant(conn, int(product_id), size, weight)
        if not v:
            return _render_stock_error("Variant not found for selected product/size/weight.", form)

        if v["is_active"] == 0:
            current = compute_stock(conn, int(v["id"]))
            return _render_stock_error("SKU is inactive.", form)

        current = compute_stock(conn, int(v["id"]))

        batch_cost = None
        if reason == "PURCHASE_IN":
            if qty_delta <= 0:
                print("here")
                return _render_stock_error("Denied: PURCHASE_IN must be positive qty_delta.", form)
            try:
                batch_cost = float(batch_cost_raw)
            except Exception:
                return _render_stock_error("Batch cost is required for PURCHASE_IN.", form)
            if batch_cost <= 0:
                return _render_stock_error("Denied: batch cost must be > 0.", form)

        if current + qty_delta < 0:
            return _render_stock_error("Denied: stock cannot go negative.", form)

        conn.execute(
            """
            INSERT INTO stock_movements
            (occurred_at, created_at, variant_id, qty_delta, batch_cost, reason, sales_id, note, created_by)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (occurred_at, now_iso(), int(v["id"]), qty_delta, batch_cost, reason, note, created_by),
        )

    # redirect: you can redirect to /stock (or /stock?product_id=...) but not essential
    return add_stock("STOCK RECORDED")

def _render_stock_error(msg: str, form: dict, variant=None, current_stock=None):
    with get_conn() as conn:
        products = conn.execute("SELECT id, name FROM products ORDER BY name").fetchall()
    return render_template(
        "change_stock.html",
        products=products,
        error=msg,
        success=None,
        form=form,
    )

def resolve_variant(conn, product_id: int, size: str, weight: str):
    # Adjust field names if your schema differs.
    return conn.execute(
        """
        SELECT id, sku, is_active
        FROM product_variants
        WHERE product_id=? AND size=? AND weight_per_unit=?
        LIMIT 1
        """,
        (product_id, size, weight)
    ).fetchone()

    # return render_template("change_stock.html")
@app.post("/api/order_quote")
def price_calculator():
    data = request.get_json(silent=True) or {}
    data['merchant_store_id']=130903
    # data['merchant_store_id']=351063
    data['delivery_type']=48
    data['item_type']=2
    data['item_wt']=data['weight_per_unit']*data['qty']
    price=calculate_price(data)
    print(price['data'])
    return price['data']

@app.get("/stock")
def page_stock():
    return render_template("stock.html")


@app.get("/sales")
def page_sales():
    return render_template("sales.html")


# -----------------------------
# API: Products
# -----------------------------
@app.get("/api/products")
def api_products_list():
    with get_conn() as conn:
        rows = fetch_all(
            conn,
            """
            SELECT id, name, description, is_active, created_at
            FROM products
            ORDER BY id DESC
            """
        )
    return jsonify({"products": [dict(r) for r in rows]})


@app.post("/api/products")
def api_products_create():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    description = (data.get("description") or "").strip() or None

    if not name:
        return json_error("Product name is required.")

    with get_conn() as conn:
        conn.execute(
            "INSERT INTO products (name, description, is_active, created_at) VALUES (?,?,?,?)",
            (name, description, 1, iso_now()),
        )
        product_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
        conn.commit()

    return jsonify({"ok": True, "product_id": product_id})


# -----------------------------
# API: Variants
# -----------------------------
@app.get("/api/cities")
def get_city_info():
    data=city_info()
    print(data['data'])
    return jsonify(data['data'])
@app.get("/api/zones")
def get_zone_info():
    city_id = request.args.get("city_id", type=int)

    if not city_id:
        return jsonify({"error": "city_id is required"}), 400

    data = zone_info(city_id)  # your function
    print(data)
    return jsonify(data["data"])

@app.get("/api/variants")
def api_variants_list():
    with get_conn() as conn:
        rows = fetch_all(
            conn,
            """
            SELECT
              v.id,
              v.product_id,
              p.name AS product_name,
              v.sku,
              v.size,
              v.color,
              v.weight_per_unit,
              v.reorder_point_default,
              v.is_active
            FROM product_variants v
            JOIN products p ON p.id = v.product_id
            ORDER BY v.id DESC
            """
        )
    return jsonify({"variants": [dict(r) for r in rows]})


@app.post("/api/variants")
def api_variants_create():
    data = request.get_json(silent=True) or {}

    try:
        product_id = int(data.get("product_id"))
    except Exception:
        return json_error("product_id must be a number.")

    sku = (data.get("sku") or "").strip()
    size = (data.get("size") or "").strip() or None
    color = (data.get("color") or "").strip() or None

    try:
        weight_per_unit = float(data.get("weight_per_unit"))
    except Exception:
        return json_error("weight_per_unit must be a number > 0.")

    try:
        reorder_point_default = int(data.get("reorder_point_default", 0))
    except Exception:
        return json_error("reorder_point_default must be an integer >= 0.")

    if not sku:
        return json_error("SKU is required.")
    if weight_per_unit <= 0:
        return json_error("weight_per_unit must be > 0.")
    if reorder_point_default < 0:
        return json_error("reorder_point_default must be >= 0.")

    with get_conn() as conn:
        # ensure product exists
        p = fetch_one(conn, "SELECT id FROM products WHERE id = ?", (product_id,))
        if not p:
            return json_error("product_id does not exist.", 404)

        try:
            conn.execute(
                """
                INSERT INTO product_variants
                  (product_id, sku, size, color, weight_per_unit, reorder_point_default, is_active)
                VALUES (?,?,?,?,?,?,?)
                """,
                (product_id, sku, size, color, weight_per_unit, reorder_point_default, 1),
            )
            variant_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
            conn.commit()
        except sqlite3.IntegrityError as e:
            # SKU unique constraint
            return json_error(f"DB error: {str(e)}", 409)

    return jsonify({"ok": True, "variant_id": variant_id})


# -----------------------------
# API: Stock (computed from ledger)
# -----------------------------
@app.get("/api/stock")
def api_stock():
    with get_conn() as conn:
        rows = fetch_all(
            conn,
            """
            SELECT
              v.id AS variant_id,
              v.sku,
              p.name AS product_name,
              v.size,
              v.color,
              v.reorder_point_default AS reorder_point,
              COALESCE(SUM(m.qty_delta), 0) AS on_hand
            FROM product_variants v
            JOIN products p ON p.id = v.product_id
            LEFT JOIN stock_movements m ON m.variant_id = v.id
            GROUP BY v.id
            ORDER BY on_hand ASC, v.sku ASC
            """
        )

    def label(r: sqlite3.Row) -> str:
        parts = []
        if r["size"]:
            parts.append(r["size"])
        if r["color"]:
            parts.append(r["color"])
        return " / ".join(parts)

    out = []
    for r in rows:
        d = dict(r)
        d["variant_label"] = label(r)
        out.append(d)

    return jsonify({"rows": out})


# -----------------------------
# API: Sales (create + list)
# -----------------------------
@app.get("/api/sales")
def api_sales_list():
    with get_conn() as conn:
        rows = fetch_all(
            conn,
            """
            SELECT
              id, created_at, occurred_at, status, consignment_id,
              sku, variant_id, qty,
              name, address, phone,
              mode_of_payment, initial_payment, paid_to, total_amount, delivered_by, final_payment,
              delivery_fee, cod_fee, discount, promo_discount, additional_charge,
              note
            FROM sales
            ORDER BY occurred_at DESC, id DESC
            LIMIT 500
            """
        )
    return jsonify({"sales": [dict(r) for r in rows]})


def get_on_hand(conn: sqlite3.Connection, variant_id: int) -> int:
    r = fetch_one(conn, "SELECT COALESCE(SUM(qty_delta),0) AS on_hand FROM stock_movements WHERE variant_id = ?", (variant_id,))
    return int(r["on_hand"] if r else 0)
@app.post("/api/create_order")
def api_sales_order():
    print("posting api")
    data = request.get_json(silent=True) or {}
    print(data)
    # Required fields in your schema
    required = [
        "occurred_at", "status", "variant_id", "qty",
        "name", "address", "phone",
        "mode_of_payment", "initial_payment", "paid_to",
  "weight_per_unit","final_payment","city_id","zone_id"
    ]
    missing = [k for k in required if (data.get(k) is None or str(data.get(k)).strip() == "")]
    if missing:
        return json_error(f"Missing required fields: {', '.join(missing)}")

    try:
        occurred_at = normalize_dt(str(data["occurred_at"]))
    except Exception as e:
        return json_error(str(e))

    status = str(data["status"]).strip()
    consignment_id = (data.get("consignment_id") or "").strip() or None

    try:
        variant_id = int(data["variant_id"])
    except Exception:
        return json_error("variant_id must be a number.")

    try:
        qty = int(data["qty"])
    except Exception:
        return json_error("qty must be an integer > 0.")
    if qty <= 0:
        return json_error("qty must be > 0.")

    customer_name = str(data["name"]).strip()
    address = str(data["address"]).strip()
    phone = str(data["phone"]).strip()

    mode_of_payment = str(data["mode_of_payment"]).strip()
    paid_to = str(data["paid_to"]).strip()
    delivered_by = str(data["delivered_by"]).strip()

    def to_num(x, field: str, allow_null: bool) -> Optional[float]:
        if x is None or x == "":
            return None if allow_null else 0.0
        try:
            return float(x)
        except Exception:
            raise ValueError(f"{field} must be a number.")

    try:
        initial_payment = to_num(data["initial_payment"], "initial_payment", allow_null=False)
        final_payment = to_num(data["final_payment"], "final_payment", allow_null=False)
        total_amount = to_num(data["total_amount"], "total_amount", allow_null=False)

        delivery_fee = to_num(data.get("delivery_fee"), "delivery_fee", allow_null=True)
        cod_fee = to_num(data.get("cod_fee"), "cod_fee", allow_null=True)
        zone_id = to_num(data.get("zone_id"), "zone_id", allow_null=True)
        city_id = to_num(data.get("city_id"), "city_id", allow_null=False)
        weight_per_unit = to_num(data.get("weight_per_unit"), "weight_per_unit", allow_null=True)
        discount = to_num(data.get("discount"), "discount", allow_null=True)
        promo_discount = to_num(data.get("promo_discount"), "promo_discount", allow_null=True)
        additional_charge = to_num(data.get("additional_charge"), "additional_charge", allow_null=True)
    except ValueError as e:
        return json_error(str(e))

    if initial_payment < 0 or final_payment < 0 or total_amount < 0:
        return json_error("initial_payment/final_payment/total_amount must be >= 0.")

    note = (data.get("note") or "").strip() or None

    # SECURITY / DATA INTEGRITY NOTE:
    # You send sku from frontend, but trusting that is dumb.
    # We will derive sku from variant_id to prevent mismatched SKU/variant.
    with get_conn() as conn:
        v = fetch_one(
            conn,
            """
            SELECT v.id, v.sku
            FROM product_variants v
            WHERE v.id = ? AND v.is_active = 1
            """,
            (variant_id,),
        )
        if not v:
            return json_error("Variant not found or inactive.", 404)

        sku = v["sku"]

        # Prevent negative stock (you should do this; otherwise your system lies)
        on_hand = get_on_hand(conn, variant_id)
        if on_hand - qty < 0:
            return json_error(f"Not enough stock. On-hand={on_hand}, requested={qty}.", 409)

        created_at = iso_now()
        
        # Insert sale
        conn.execute(
            """
            INSERT INTO sales (
            created_at, occurred_at, status, consignment_id,
            sku, variant_id, qty,
            name, address, phone,
            mode_of_payment, initial_payment, paid_to, total_amount,
            delivered_by, final_payment,
            delivery_fee, cod_fee, discount, promo_discount, additional_charge,
            note
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                created_at, occurred_at,status, consignment_id,
                sku, variant_id,qty,
                customer_name, address, phone,
                mode_of_payment, initial_payment, paid_to, total_amount, 
                delivered_by, final_payment,
                delivery_fee, cod_fee, discount, promo_discount, additional_charge,
                note
            ),
        )
        order_dict = {
    "store_id": 130903,                 # mapping variant_id → store_id
    "recipient_name": customer_name,
    "recipient_phone": phone,
    "recipient_address": address,
    "recipient_city": city_id,                 # not in your variable list, set manually or default
    "recipient_zone": zone_id,                 # same as above
    "delivery_type": mode_of_payment,
    "item_weight": weight_per_unit*qty,                    # could be derived if you have weight info
    "amount_to_collect": total_amount-initial_payment,
    "item_description": sku,
    "item_quantity": qty,
    "delivery_type":48,
    "item_type": 2,                         # default
    "special_instruction": note
}
        sale_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]

        # Insert stock movement (must satisfy your CHECK constraint)
        conn.execute(
            """
            INSERT INTO stock_movements (
                occurred_at, created_at,
                variant_id, qty_delta,
                batch_cost, reason, sales_id,
                note, created_by
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                occurred_at, created_at,
                variant_id, -qty,
                None, "SALES_AUTO", sale_id,
                note, "system"
            ),
        )

        conn.commit()
        reponse=create_order_from_pathao(order_dict)
        print(reponse)
    return jsonify(reponse['data'])


@app.post("/api/sales")
def api_sales_create():
    data = request.get_json(silent=True) or {}
    print('chardyu kl yar',final_payment)
    # Required fields in your schema
    required = [
        "occurred_at", "status", "variant_id", "qty",
        "name", "address", "phone",
        "mode_of_payment", "initial_payment", "paid_to",
        "total_amount", "delivered_by", "final_payment",
    ]
    missing = [k for k in required if (data.get(k) is None or str(data.get(k)).strip() == "")]
    if missing:
        return json_error(f"Missing required fields: {', '.join(missing)}")

    try:
        occurred_at = normalize_dt(str(data["occurred_at"]))
    except Exception as e:
        return json_error(str(e))

    status = str(data["status"]).strip()
    consignment_id = (data.get("consignment_id") or "").strip() or None

    try:
        variant_id = int(data["variant_id"])
    except Exception:
        return json_error("variant_id must be a number.")

    try:
        qty = int(data["qty"])
    except Exception:
        return json_error("qty must be an integer > 0.")
    if qty <= 0:
        return json_error("qty must be > 0.")

    customer_name = str(data["name"]).strip()
    address = str(data["address"]).strip()
    phone = str(data["phone"]).strip()

    mode_of_payment = str(data["mode_of_payment"]).strip()
    paid_to = str(data["paid_to"]).strip()
    delivered_by = str(data["delivered_by"]).strip()

    def to_num(x, field: str, allow_null: bool) -> Optional[float]:
        if x is None or x == "":
            return None if allow_null else 0.0
        try:
            return float(x)
        except Exception:
            raise ValueError(f"{field} must be a number.")

    try:
        initial_payment = to_num(data["initial_payment"], "initial_payment", allow_null=False)
        final_payment = to_num(data["final_payment"], "final_payment", allow_null=False)
        total_amount = to_num(data["total_amount"], "total_amount", allow_null=False)

        delivery_fee = to_num(data.get("delivery_fee"), "delivery_fee", allow_null=True)
        cod_fee = to_num(data.get("cod_fee"), "cod_fee", allow_null=True)
        discount = to_num(data.get("discount"), "discount", allow_null=True)
        promo_discount = to_num(data.get("promo_discount"), "promo_discount", allow_null=True)
        additional_charge = to_num(data.get("additional_charge"), "additional_charge", allow_null=True)
    except ValueError as e:
        return json_error(str(e))

    if initial_payment < 0 or final_payment < 0 or total_amount < 0:
        return json_error("initial_payment/final_payment/total_amount must be >= 0.")

    note = (data.get("note") or "").strip() or None

    # SECURITY / DATA INTEGRITY NOTE:
    # You send sku from frontend, but trusting that is dumb.
    # We will derive sku from variant_id to prevent mismatched SKU/variant.
    with get_conn() as conn:
        v = fetch_one(
            conn,
            """
            SELECT v.id, v.sku
            FROM product_variants v
            WHERE v.id = ? AND v.is_active = 1
            """,
            (variant_id,),
        )
        if not v:
            return json_error("Variant not found or inactive.", 404)

        sku = v["sku"]

        # Prevent negative stock (you should do this; otherwise your system lies)
        on_hand = get_on_hand(conn, variant_id)
        if on_hand - qty < 0:
            return json_error(f"Not enough stock. On-hand={on_hand}, requested={qty}.", 409)

        created_at = iso_now()

        # Insert sale
        conn.execute(
            """
            INSERT INTO sales (
                created_at, occurred_at,
                status, consignment_id,
                sku, variant_id, qty,
                name, address, phone,
                mode_of_payment, initial_payment, paid_to, total_amount, delivered_by, final_payment,
                delivery_fee, cod_fee, discount, promo_discount, additional_charge,
                note
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                created_at, occurred_at,
                status, consignment_id,
                sku, variant_id, qty,
                customer_name, address, phone,
                mode_of_payment, initial_payment, paid_to, total_amount, delivered_by, final_payment,
                delivery_fee, cod_fee, discount, promo_discount, additional_charge,
                note
            ),
        )
        sale_id = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]

        # Insert stock movement (must satisfy your CHECK constraint)
        conn.execute(
            """
            INSERT INTO stock_movements (
                occurred_at, created_at,
                variant_id, qty_delta,
                batch_cost, reason, sales_id,
                note, created_by
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                occurred_at, created_at,
                variant_id, -qty,
                None, "SALES_AUTO", sale_id,
                note, "system"
            ),
        )

        conn.commit()

    return jsonify({"ok": True, "sale_id": sale_id})


# -----------------------------
# API: Dashboard
# -----------------------------
@app.get("/api/dashboard")
def api_dashboard():
    now = datetime.now()
    dt7 = now - timedelta(days=7)
    cutoff = dt7.strftime("%Y-%m-%d %H:%M:%S")

    with get_conn() as conn:
        kpi_products = fetch_one(conn, "SELECT COUNT(*) AS c FROM products WHERE is_active = 1")
        kpi_variants = fetch_one(conn, "SELECT COUNT(*) AS c FROM product_variants WHERE is_active = 1")

        kpi_onhand = fetch_one(
            conn,
            """
            SELECT COALESCE(SUM(x.on_hand),0) AS c
            FROM (
              SELECT v.id, COALESCE(SUM(m.qty_delta),0) AS on_hand
              FROM product_variants v
              LEFT JOIN stock_movements m ON m.variant_id = v.id
              WHERE v.is_active = 1
              GROUP BY v.id
            ) x
            """
        )

        kpi_sales7 = fetch_one(conn, "SELECT COUNT(*) AS c FROM sales WHERE occurred_at >= ?", (cutoff,))

        low_rows = fetch_all(
            conn,
            """
            SELECT
              v.sku,
              p.name AS product_name,
              v.size,
              v.color,
              v.reorder_point_default AS reorder_point,
              COALESCE(SUM(m.qty_delta), 0) AS on_hand
            FROM product_variants v
            JOIN products p ON p.id = v.product_id
            LEFT JOIN stock_movements m ON m.variant_id = v.id
            WHERE v.is_active = 1
            GROUP BY v.id
            HAVING on_hand <= reorder_point
            ORDER BY on_hand ASC, v.sku ASC
            LIMIT 20
            """
        )

        recent_sales = fetch_all(
            conn,
            """
            SELECT occurred_at, sku, qty, total_amount
            FROM sales
            ORDER BY occurred_at DESC, id DESC
            LIMIT 10
            """
        )

    def vlabel(r: sqlite3.Row) -> str:
        parts = []
        if r["size"]:
            parts.append(r["size"])
        if r["color"]:
            parts.append(r["color"])
        return " / ".join(parts)

    low_stock = []
    for r in low_rows:
        d = dict(r)
        d["variant_label"] = vlabel(r)
        low_stock.append(d)

    return jsonify({
        "kpis": {
            "active_products": int(kpi_products["c"]),
            "active_variants": int(kpi_variants["c"]),
            "on_hand_units": int(kpi_onhand["c"]),
            "sales_last_7_days": int(kpi_sales7["c"]),
        },
        "low_stock": low_stock,
        "recent_sales": [dict(r) for r in recent_sales],
    })


# -----------------------------
# Boot
# -----------------------------
if __name__ == "__main__":
    init_db(silent=False)
    app.run(debug=True)
