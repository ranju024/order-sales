import sqlite3
from datetime import datetime
from typing import Optional

from patho_reqest import calculate_price, create_order_from_pathao

DB_PATH = "inventory.db"
MERCHANT_STORE_ID=130903

# -------------------------
# DB helpers
# -------------------------
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn


def now_iso() -> str:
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


def ensure_db():
    init_db(silent=True)


# -------------------------
# Input utils
# -------------------------
def prompt_nonempty(msg: str) -> str:
    while True:
        s = input(msg).strip()
        if s:
            return s
        print("Required. Cannot be blank.")


def prompt_int(msg: str, allow_zero: bool = False) -> int:
    while True:
        s = input(msg).strip()
        try:
            v = int(s)
            if not allow_zero and v == 0:
                print("0 is not allowed here.")
                continue
            return v
        except ValueError:
            print("Enter an integer.")


def prompt_required_float(msg: str) -> float:
    while True:
        s = input(msg).strip()
        try:
            v = float(s)
            if v < 0:
                print("Cannot be negative.")
                continue
            return v
        except ValueError:
            print("Enter a valid number.")


def prompt_optional_float(msg: str) -> Optional[float]:
    s = input(msg).strip()
    if s == "":
        return None
    try:
        v = float(s)
        if v < 0:
            print("Negative not allowed. Saved as NULL.")
            return None
        return v
    except ValueError:
        print("Invalid number. Saved as NULL.")
        return None


def prompt_bool(msg: str, default: bool = True) -> bool:
    s = input(f"{msg} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    if s == "":
        return default
    return s in ("y", "yes", "1", "true")


# -------------------------
# Inventory helpers
# -------------------------
def compute_stock(conn, variant_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(qty_delta), 0) AS stock FROM stock_movements WHERE variant_id = ?",
        (variant_id,),
    ).fetchone()
    return int(row["stock"])


def get_variant_by_sku(conn, sku: str):
    return conn.execute("SELECT * FROM product_variants WHERE sku = ?", (sku.strip(),)).fetchone()


def require_stock_before_anything(conn, variant_id: int, qty: int):
    onhand = compute_stock(conn, variant_id)
    if onhand - qty < 0:
        raise ValueError(f"Not enough stock. Onhand={onhand}, trying={qty}")


# -------------------------
# Inventory actions
# -------------------------
def add_product():
    ensure_db()
    name = prompt_nonempty("Product name: ")
    desc = input("Description (optional): ").strip() or None
    active = 1 if prompt_bool("Active?", True) else 0
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO products (name, description, is_active, created_at) VALUES (?, ?, ?, ?)",
            (name, desc, active, now_iso()),
        )
    print("Product added.")


def list_products():
    ensure_db()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, name, is_active, created_at FROM products ORDER BY id DESC"
        ).fetchall()
    if not rows:
        print("No products.")
        return
    print("\nProducts:")
    for r in rows:
        print(f"  [{r['id']}] {r['name']} | active={r['is_active']} | created={r['created_at']}")


def add_variant():
    ensure_db()
    with get_conn() as conn:
        products = conn.execute("SELECT id, name FROM products ORDER BY id DESC").fetchall()
        if not products:
            print("Add a product first.")
            return
        for p in products:
            print(f"[{p['id']}] {p['name']}")

        product_id = prompt_int("Pick product_id: ")
        if not conn.execute("SELECT 1 FROM products WHERE id=?", (product_id,)).fetchone():
            print("Invalid product_id.")
            return

        sku = prompt_nonempty("SKU (unique): ")
        size = input("Size (optional): ").strip() or None
        color = input("Color (optional): ").strip() or None

        weight_per_unit = prompt_required_float("Weight per unit (MANDATORY, >0): ")
        if weight_per_unit <= 0:
            print("Denied: weight must be > 0.")
            return

        reorder_point = prompt_int("Reorder point (default 0): ", allow_zero=True)
        active = 1 if prompt_bool("Active?", True) else 0

        try:
            conn.execute(
                """
                INSERT INTO product_variants
                (product_id, sku, size, color, weight_per_unit, reorder_point_default, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (product_id, sku, size, color, weight_per_unit, reorder_point, active),
            )
        except sqlite3.IntegrityError as e:
            print(f"DB error: {e}")
            return

    print("Variant added.")

def get_info_by_sku(sku: str, info:str) -> float:
    """
    Returns weight_per_unit for the given SKU.
    Raises ValueError if SKU does not exist or is inactive.
    """
    ensure_db()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT weight_per_unit, is_active
            FROM product_variants
            WHERE sku = ?
            """,
            (sku.strip(),)
        ).fetchone()

        if not row:
            raise ValueError(f"SKU not found: {sku}")

        if row["is_active"] == 0:
            raise ValueError(f"SKU is inactive: {sku}")

        return float(row[info])

def list_variants_with_stock():
    ensure_db()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                pv.id AS variant_id,
                p.name AS product_name,
                pv.sku, pv.size, pv.color,
                pv.weight_per_unit,
                pv.reorder_point_default,
                pv.is_active
            FROM product_variants pv
            JOIN products p ON p.id = pv.product_id
            ORDER BY p.name, pv.sku
            """
        ).fetchall()

        if not rows:
            print("No variants.")
            return

        print("\nVariants:")
        for r in rows:
            stock = compute_stock(conn, int(r["variant_id"]))
            low = "LOW!" if stock <= int(r["reorder_point_default"]) else ""
            print(
                f"  SKU={r['sku']} | {r['product_name']} ({r['color'] or '-'}, {r['size'] or '-'}) "
                f"| wt/unit={r['weight_per_unit']} | stock={stock} | reorder={r['reorder_point_default']} {low}"
            )


def record_manual_movement():
    """
    Manual ledger entry.
    - Allows PURCHASE_IN (requires batch_cost)
    - Allows adjustments/returns/damaged/etc.
    - Blocks SALES_AUTO / SALES_MANUAL (must come from Sales menu to keep sales_id FK clean)
    """
    ensure_db()
    sku = prompt_nonempty("SKU: ")
    with get_conn() as conn:
        v = get_variant_by_sku(conn, sku)
        if not v:
            print("SKU not found.")
            return
        if v["is_active"] == 0:
            print("SKU is inactive.")
            return

        current = compute_stock(conn, int(v["id"]))
        print(f"Current stock for {sku}: {current}")

        qty_delta = prompt_int("qty_delta (+in / -out): ")

        reason = prompt_nonempty(
            "Reason (PURCHASE_IN, RETURN_IN, DAMAGED_OUT, ADJUSTMENT_IN, ADJUSTMENT_OUT): "
        ).upper()

        if reason in ("SALES_AUTO", "SALES_MANUAL"):
            print("Denied: SALES_* must be created through Sales menu.")
            return

        batch_cost = None
        if reason == "PURCHASE_IN":
            if qty_delta <= 0:
                print("Denied: PURCHASE_IN must be positive qty_delta.")
                return
            batch_cost = prompt_required_float("Batch cost TOTAL (required for PURCHASE_IN): ")
            if batch_cost <= 0:
                print("Denied: batch cost must be > 0.")
                return

        if current + qty_delta < 0:
            print("Denied: stock cannot go negative.")
            return

        occurred_at = input("occurred_at (ISO, blank=now): ").strip() or now_iso()
        note = input("note (optional): ").strip() or None
        created_by = input("created_by (optional): ").strip() or None

        conn.execute(
            """
            INSERT INTO stock_movements
            (occurred_at, created_at, variant_id, qty_delta, batch_cost, reason, sales_id, note, created_by)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (occurred_at, now_iso(), int(v["id"]), qty_delta, batch_cost, reason, note, created_by),
        )

    print("Manual stock movement recorded.")


# -------------------------
# Sales (both reduce stock; only reason differs)
# -------------------------
def _collect_sales_order(conn) -> dict:
    d = {}

    sku = prompt_nonempty("SKU: ")
    v = get_variant_by_sku(conn, sku)
    if not v:
        raise ValueError("SKU not found.")
    if v["is_active"] == 0:
        raise ValueError("SKU is inactive.")

    d["sku"] = sku
    d["variant_id"] = int(v["id"])

    qty_in = input("QTY (blank=1): ").strip()
    if qty_in == "":
        d["qty"] = 1
    else:
        try:
            q = int(qty_in)
            if q <= 0:
                raise ValueError
            d["qty"] = q
        except ValueError:
            raise ValueError("Invalid QTY. Must be integer > 0.")

    d["name"] = prompt_nonempty("NAME: ")
    d["address"] = prompt_nonempty("ADDRESS: ")
    d["phone"] = prompt_nonempty("PHONE: ")

    d["mode_of_payment"] = prompt_nonempty("MODE OF PAYMENT: ")
    d["initial_payment"] = prompt_required_float("INITIAL PAYMENT: ")
    d["paid_to"] = prompt_nonempty("PAID TO: ")
    d["total_amount"] = prompt_required_float("TOTAL AMOUNT: ")
    d["delivered_by"] = prompt_nonempty("Delivered by: ")
    weight=prompt_optional_float("Weight: ") or get_info_by_sku(sku,'weight_per_unit')
    city_id=prompt_int("City_id")
    Zone_id=prompt_int("Zone_id")
    cost_data=calculate_price(merchant_store_id=MERCHANT_STORE_ID,city_id=city_id,zone_id=Zone_id,item_wt=weight,delivery_type=48)
    if cost_data['type']!='success':
        raise RuntimeError(str(cost_data))
    else:
        cost_info=cost_data['data']
    print("\nOptional fields (press Enter to skip):")
    d["delivery_fee"] = cost_info['price']
    d["cod_fee"] = cost_info['cod_percentage']
    d["discount"] = cost_info['discount']
    d["promo_discount"] = cost_info['promo_discount']
    d["additional_charge"] = cost_info['additional_charge']
    d["note"] = input("note (optional): ").strip() or None
    order_data=create_order_from_pathao(
    store_id=MERCHANT_STORE_ID,
    recipient_name=d["name"],
    recipient_phone=d["phone"],
    recipient_address=d["address"],
    recipient_city=city_id,
    recipient_zone=Zone_id,
    delivery_type=48,
    item_weight=weight,
    amount_to_collect=d["total_amount"],
    item_description=d['note'],
    item_quantity=1,
    item_type=2,
    special_instruction=None
)

    if order_data['type']!='success':
        raise RuntimeError(str(order_data))
    else:
        order_info=order_data['data']
    d["consignment_id"]=order_info['consignment_id']    
    d["final_payment"] = d['total_amount']-order_info['delivery_fee']
    d["status"] = order_info['order_status'].upper()
    d["occurred_at"] = input("occurred_at (ISO, blank=now): ").strip() or now_iso()

    return d
def _collect_sales_done(conn) -> dict:
    d = {}

    sku = prompt_nonempty("SKU: ")
    v = get_variant_by_sku(conn, sku)
    if not v:
        raise ValueError("SKU not found.")
    if v["is_active"] == 0:
        raise ValueError("SKU is inactive.")

    d["sku"] = sku
    d["variant_id"] = int(v["id"])

    qty_in = input("QTY (blank=1): ").strip()
    if qty_in == "":
        d["qty"] = 1
    else:
        try:
            q = int(qty_in)
            if q <= 0:
                raise ValueError
            d["qty"] = q
        except ValueError:
            raise ValueError("Invalid QTY. Must be integer > 0.")

    d["name"] = prompt_nonempty("NAME: ")
    d["address"] = prompt_nonempty("ADDRESS: ")
    d["phone"] = prompt_nonempty("PHONE: ")

    d["mode_of_payment"] = prompt_nonempty("MODE OF PAYMENT: ")
    d["initial_payment"] = prompt_required_float("INITIAL PAYMENT: ")
    d["paid_to"] = prompt_nonempty("PAID TO: ")
    d["total_amount"] = prompt_required_float("TOTAL AMOUNT: ")
    d["delivered_by"] = prompt_nonempty("Delivered by: ")
    d["final_payment"] = prompt_required_float("Final Payment: ")
    d["status"] = prompt_nonempty("status (e.g., PENDING/DELIVERED/CANCELLED): ").upper()

    d["consignment_id"] = input("consignmentid (optional): ").strip() or None
    print("\nOptional fields (press Enter to skip):")
    d["delivery_fee"] = prompt_optional_float("Delivery Fee: ")
    d["cod_fee"] = prompt_optional_float("COD Fee: ")
    d["discount"] = prompt_optional_float("Discount: ")
    d["promo_discount"] = prompt_optional_float("Promo Discount: ")
    d["additional_charge"] = prompt_optional_float("Additional Charge: ")

    d["note"] = input("note (optional): ").strip() or None
    d["occurred_at"] = input("occurred_at (ISO, blank=now): ").strip() or now_iso()

    return d


def _insert_sales_row(conn, d: dict) -> int:
    cur = conn.execute(
        """
        INSERT INTO sales (
            created_at, occurred_at, status, consignment_id,
            sku, variant_id, qty,
            name, address, phone,
            mode_of_payment, initial_payment, paid_to, total_amount,
            delivered_by, final_payment,
            delivery_fee, cod_fee, discount, promo_discount, additional_charge,
            note
        ) VALUES (
            ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?,
            ?, ?, ?, ?, ?,
            ?
        )
        """,
        (
            now_iso(), d["occurred_at"], d["status"], d["consignment_id"],
            d["sku"], d["variant_id"], d["qty"],
            d["name"], d["address"], d["phone"],
            d["mode_of_payment"], d["initial_payment"], d["paid_to"], d["total_amount"],
            d["delivered_by"], d["final_payment"],
            d["delivery_fee"], d["cod_fee"], d["discount"], d["promo_discount"], d["additional_charge"],
            d["note"],
        ),
    )
    return int(cur.lastrowid)


def _insert_sales_movement(conn, d: dict, sales_id: int, reason: str):
    conn.execute(
        """
        INSERT INTO stock_movements
        (occurred_at, created_at, variant_id, qty_delta, batch_cost, reason, sales_id, note, created_by)
        VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)
        """,
        (
            d["occurred_at"], now_iso(), d["variant_id"], -d["qty"],
            reason, sales_id, f"sales_id={sales_id}", "sales_module"
        ),
    )


def create_order():
    ensure_db()
    with get_conn() as conn:
        try:
            d = _collect_sales_order(conn)

            # stock check BEFORE inserting anything
            require_stock_before_anything(conn, d["variant_id"], d["qty"])

            sales_id = _insert_sales_row(conn, d)
            _insert_sales_movement(conn, d, sales_id, reason="SALES_MANUAL")
        except ValueError as e:
            print(f"Denied: {e}")
            return

    print(f"ORDER saved + stock reduced. sales_id={sales_id} (reason=SALES_MANUAL)")


def create_sale():
    ensure_db()
    with get_conn() as conn:
        try:
            d = _collect_sales_done(conn)

            # stock check BEFORE inserting anything
            require_stock_before_anything(conn, d["variant_id"], d["qty"])

            sales_id = _insert_sales_row(conn, d)
            _insert_sales_movement(conn, d, sales_id, reason="SALES_AUTO")
        except ValueError as e:
            print(f"Denied: {e}")
            return

    print(f"SALE saved + stock reduced. sales_id={sales_id} (reason=SALES_AUTO)")


def sales_history():
    ensure_db()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                s.id AS sales_id,
                s.occurred_at,
                s.status,
                s.sku,
                s.qty,
                s.name,
                s.phone,
                s.mode_of_payment,
                s.total_amount,
                s.initial_payment,
                s.final_payment,
                s.delivered_by,
                s.consignment_id,
                sm.reason AS movement_reason
            FROM sales s
            LEFT JOIN stock_movements sm
                ON sm.sales_id = s.id
               AND sm.reason IN ('SALES_AUTO','SALES_MANUAL')
            ORDER BY s.occurred_at DESC, s.id DESC
            """
        ).fetchall()

    if not rows:
        print("No sales history yet.")
        return

    print("\nSales History:")
    for r in rows:
        print(
            f"- sales_id={r['sales_id']} | {r['occurred_at']} | {r['movement_reason'] or '-'} | {r['status']} | "
            f"SKU={r['sku']} x{r['qty']} | {r['name']} ({r['phone']}) | "
            f"pay={r['mode_of_payment']} | total={r['total_amount']} | init={r['initial_payment']} | final={r['final_payment']} | "
            f"delivered_by={r['delivered_by']} | consignment={r['consignment_id'] or '-'}"
        )


def sales_menu():
    while True:
        print(
            """
Sales
-----
1) Create order   (writes stock movement: SALES_MANUAL)
2) Create sales   (writes stock movement: SALES_AUTO)
3) Sales history (all)
0) Back
"""
        )
        c = input("Choose: ").strip()
        if c == "1":
            create_order()
        elif c == "2":
            create_sale()
        elif c == "3":
            sales_history()
        elif c == "0":
            return
        else:
            print("Invalid choice.")


# -------------------------
# Main CLI
# -------------------------
MENU = """
Main Menu
---------
1) Init DB
2) Inventory: Add product
3) Inventory: Add variant (SKU)
4) Inventory: List variants + stock
5) Inventory: Manual stock movement
6) Sales
0) Exit
"""


def main():
    ensure_db()

    while True:
        print(MENU)
        c = input("Choose: ").strip()

        if c == "1":
            init_db(silent=False)
        elif c == "2":
            add_product()
        elif c == "3":
            add_variant()
        elif c == "4":
            list_variants_with_stock()
        elif c == "5":
            record_manual_movement()
        elif c == "6":
            sales_menu()
        elif c == "0":
            print("Bye.")
            break
        else:
            print("Invalid choice.")


if __name__ == "__main__":
    main()
