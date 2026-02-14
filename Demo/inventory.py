import sqlite3
from db import ensure_db, get_conn, now_iso
from typing import Optional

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
    """    Calculates the current stock for a variant by summing movements.    """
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

def get_low_stock_variants(conn):
    return conn.execute(
        """
        SELECT pv.*, 
               COALESCE(SUM(sm.qty_delta),0) AS stock
        FROM product_variants pv
        LEFT JOIN stock_movements sm ON sm.variant_id = pv.id
        GROUP BY pv.id
        HAVING stock <= pv.reorder_point_default
        """
    ).fetchall()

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


        ALLOWED_REASONS = {
            "PURCHASE_IN",
            "RETURN_IN",
            "DAMAGED_OUT",
            "ADJUSTMENT_IN",
            "ADJUSTMENT_OUT",
        }

        while True:
            reason = prompt_nonempty(
                "Reason (PURCHASE_IN, RETURN_IN, DAMAGED_OUT, ADJUSTMENT_IN, ADJUSTMENT_OUT): "
            ).upper() 

            if reason in ALLOWED_REASONS:
                break
            print("Invalid Reason. Please enter a valid option.")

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
