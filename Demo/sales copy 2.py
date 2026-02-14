# from db import ensure_db, get_conn, now_iso
# import inventory as inv
# from patho_reqest import calculate_price, create_order_from_pathao

from db import ensure_db, get_conn, now_iso
import inventory as inv
from pathao_request import calculate_price, create_order_from_pathao
MERCHANT_STORE_ID = 130903


# -------------------------
# Sales (both reduce stock; only reason differs)
# -------------------------
def _collect_sales_order(conn) -> dict:
    d = {}

    sku = inv.prompt_nonempty("SKU: ")
    v = inv.get_variant_by_sku(conn, sku)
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

    d["name"] = inv.prompt_nonempty("NAME: ")
    d["address"] = inv.prompt_nonempty("ADDRESS: ")
    d["phone"] = inv.prompt_nonempty("PHONE: ")

    d["mode_of_payment"] = inv.prompt_nonempty("MODE OF PAYMENT: ")
    d["initial_payment"] = inv.prompt_required_float("INITIAL PAYMENT: ")
    d["paid_to"] = inv.prompt_nonempty("PAID TO: ")
    d["total_amount"] = inv.prompt_required_float("TOTAL AMOUNT: ")
    d["delivered_by"] = inv.prompt_nonempty("Delivered by: ")

    weight = (
        inv.prompt_optional_float("Weight: ")
        or inv.get_info_by_sku(sku, "weight_per_unit") * d["qty"]
    )

    city_id = inv.prompt_int("City_id")
    zone_id = inv.prompt_int("Zone_id")

    cost_data = calculate_price(
        merchant_store_id=MERCHANT_STORE_ID,
        city_id=city_id,
        zone_id=zone_id,
        item_wt=weight,
        delivery_type=48,
    )

    if cost_data["type"] != "success":
        raise RuntimeError(str(cost_data))

    cost_info = cost_data["data"]

    print("\nOptional fields (Press Enter to skip):")
    d["delivery_fee"] = cost_info["price"]
    d["cod_fee"] = cost_info["cod_percentage"]
    d["discount"] = cost_info["discount"]
    d["promo_discount"] = cost_info["promo_discount"]
    d["additional_charge"] = cost_info["additional_charge"]

    d["note"] = input("note (optional): ").strip() or None

    order_data = create_order_from_pathao(
        store_id=MERCHANT_STORE_ID,
        recipient_name=d["name"],
        recipient_phone=d["phone"],
        recipient_address=d["address"],
        recipient_city=city_id,
        recipient_zone=zone_id,
        delivery_type=48,
        item_weight=weight,
        amount_to_collect=d["total_amount"],
        item_description=d["note"],
        item_quantity=d["qty"],
        item_type=2,
        special_instruction=None,
    )

    if order_data["type"] != "success":
        raise RuntimeError(str(order_data))

    order_info = order_data["data"]

    d["consignment_id"] = order_info["consignment_id"]
    d["final_payment"] = d["total_amount"] - order_info["delivery_fee"]
    # d["status"] = order_info["order_status"].upper()
    d["occurred_at"] = input("occurred_at (ISO, blank=now): ").strip() or now_iso()

    return d


def _collect_sales_done(conn) -> dict:
    d = {}

    sku = inv.prompt_nonempty("SKU: ")
    v = inv.get_variant_by_sku(conn, sku)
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

    d["name"] = inv.prompt_nonempty("NAME: ")
    d["address"] = inv.prompt_nonempty("ADDRESS: ")
    d["phone"] = inv.prompt_nonempty("PHONE: ")

    d["mode_of_payment"] = inv.prompt_nonempty("MODE OF PAYMENT: ")
    d["initial_payment"] = inv.prompt_required_float("INITIAL PAYMENT: ")
    d["paid_to"] = inv.prompt_nonempty("PAID TO: ")
    d["total_amount"] = inv.prompt_required_float("TOTAL AMOUNT: ")
    d["delivered_by"] = inv.prompt_nonempty("Delivered by: ")
    d["final_payment"] = inv.prompt_required_float("Final Payment: ")
    d["status"] = inv.prompt_nonempty(
        "status (e.g., PENDING/DELIVERED/CANCELLED): "
    ).upper()

    d["consignment_id"] = input("consignmentid (optional): ").strip() or None

    print("\nOptional fields (press Enter to skip):")
    d["delivery_fee"] = inv.prompt_optional_float("Delivery Fee: ")
    d["cod_fee"] = inv.prompt_optional_float("COD Fee: ")
    d["discount"] = inv.prompt_optional_float("Discount: ")
    d["promo_discount"] = inv.prompt_optional_float("Promo Discount: ")
    d["additional_charge"] = inv.prompt_optional_float("Additional Charge: ")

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
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_iso(), d["occurred_at"], d["status"], d["consignment_id"],
            d["sku"], d["variant_id"], d["qty"],
            d["name"], d["address"], d["phone"],
            d["mode_of_payment"], d["initial_payment"], d["paid_to"], d["total_amount"],
            d["delivered_by"], d["final_payment"],
            d["delivery_fee"], d["cod_fee"], d["discount"],
            d["promo_discount"], d["additional_charge"],
            d["note"],
        ),
    )
    return int(cur.lastrowid)


def _insert_sales_movement(
    conn,
    d: dict,
    sales_id: int,
    reason: str,
    qty_delta: int,
    note: str = None,
):
    conn.execute(
        """
        INSERT INTO stock_movements
        (occurred_at, created_at, variant_id, qty_delta,
         batch_cost, reason, sales_id, note, created_by)
        VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)
        """,
        (
            d["occurred_at"],
            now_iso(),
            d["variant_id"],
            qty_delta,
            reason,
            sales_id,
            note or f"{reason} sales_id={sales_id}",
            "sales_module",
        ),
    )

# Mark Order as Delivered; No stock change here
def mark_order_delivered(sales_id: int):
    ensure_db()
    with get_conn() as conn:
        sale = conn.execute(
            "SELECT status FROM sales WHERE id=?",
            (sales_id,)
        ).fetchone()

        if not sale:
            raise ValueError("Order not found")

        if sale["status"] != "PENDING":
            raise ValueError("Only PENDING orders can be delivered")

        conn.execute(
            "UPDATE sales SET status='DELIVERED' WHERE id=?",
            (sales_id,)
        )

    print("Order marked as DELIVERED")


# def create_order():
#     ensure_db()
#     with get_conn() as conn:
#         try:
#             d = _collect_sales_order(conn)

#             inv.require_stock_before_anything(conn, d["variant_id"], d["qty"])

#             with conn:
#                 sales_id = _insert_sales_row(conn, d)
#                 _insert_sales_movement(conn, d, sales_id, "SALES_MANUAL")
#         except ValueError as e:
#             print(f"Denied: {e}")
#             return

#     print(f"ORDER saved + stock reduced. sales_id={sales_id} (reason=SALES_MANUAL)")

def create_order():  
    ensure_db()
    with get_conn() as conn:
        d = _collect_sales_order(conn)

        # IMS controls status
        d["status"] = "PENDING"

        inv.require_stock_before_anything(conn, d["variant_id"], d["qty"])

        with conn:
            sales_id = _insert_sales_row(conn, d)

            _insert_sales_movement(
                conn,
                d,
                sales_id,
                reason="ORDER_RESERVE",
                qty_delta=-d["qty"],
                note="order created"
            )


    print(f"Order created (PENDING). sales_id={sales_id}")


# def create_sale():
#     ensure_db()
#     with get_conn() as conn:
#         try:
#             d = _collect_sales_done(conn)

#             inv.require_stock_before_anything(conn, d["variant_id"], d["qty"])

#             with conn:
#                 sales_id = _insert_sales_row(conn, d)
#                 _insert_sales_movement(conn, d, sales_id, "SALES_AUTO")
#         except ValueError as e:
#             print(f"Denied: {e}")
#             return

#     print(f"SALE saved + stock reduced. sales_id={sales_id} (reason=SALES_AUTO)")
def create_sale():
    ensure_db()
    with get_conn() as conn:
        d = _collect_sales_done(conn)
        d["status"] = "DELIVERED"
        inv.require_stock_before_anything(conn, d["variant_id"], d["qty"])

    with conn:
        sales_id = _insert_sales_row(conn, d)

        _insert_sales_movement(
            conn,
            d,
            sales_id,
            reason="SALE_COMPLETE",
            qty_delta=-d["qty"],
            note="direct sale"
        )

    print(f"Sale completed. sales_id={sales_id}")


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
             AND sm.reason IN ('ORDER_RESERVE','SALE_COMPLETE','ORDER_CANCEL','SALE_CANCEL')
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
            f"pay={r['mode_of_payment']} | total={r['total_amount']} | "
            f"init={r['initial_payment']} | final={r['final_payment']} | "
            f"delivered_by={r['delivered_by']} | consignment={r['consignment_id'] or '-'}"
        )

def cancel_sale(sales_id: int): # Cancel sale (Stock Rollback)
    ensure_db()
    with get_conn() as conn:
        sale = conn.execute(
            "SELECT * FROM sales WHERE id=?",
            (sales_id,)
        ).fetchone()

        if not sale:
            raise ValueError("Sale not found")
        
        if sale["status"] != "DELIVERED":
            raise ValueError("Only DELIVERED sales can be cancelled")

        with conn:
            conn.execute(
                "UPDATE sales SET status='CANCELLED' WHERE id=?",
                (sales_id,)
            )

            _insert_sales_movement(
                conn,
                {
                    "occurred_at": now_iso(),
                    "variant_id": sale["variant_id"],
                },
                sales_id,
                reason="SALE_CANCEL",
                qty_delta=sale["qty"],
                note="sale cancelled"
            )


def cancel_order(sales_id: int):
    ensure_db()
    with get_conn() as conn:
        sale = conn.execute(
            "SELECT * FROM sales WHERE id=?",
            (sales_id,)
        ).fetchone()

        if not sale:
            raise ValueError("Order not found")

        # if sale["status"] in ("DELIVERED", "CANCELLED"):
        #     raise ValueError("Cannot cancel delivered or cancelled order")
        if sale["status"] != "PENDING":
            raise ValueError("Only PENDING orders can be cancelled")

        if sale["status"] == "CANCELLED":  #prevent double cancellation
            raise ValueError("Order already cancelled")

        with conn:
            # 1) cancel Pathao order if exists
            if sale["consignment_id"]:
                # optional: API call
                # cancel_pathao_order(sale["consignment_id"])
                pass

            # 2) mark cancelled
            conn.execute(
                "UPDATE sales SET status='CANCELLED' WHERE id=?",
                (sales_id,)
            )

            # 3️) rollback stock
            _insert_sales_movement(
                conn,
                {
                    "occurred_at": now_iso(),
                    "variant_id": sale["variant_id"],
                },
                sales_id,
                reason="ORDER_CANCEL",
                qty_delta=sale["qty"],  # positive → stock back
                note="order cancelled"
            )



def daily_sales_report(date_iso: str):   # Print sales report
    ensure_db()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT
                COUNT(*) AS orders,
                SUM(total_amount) AS total_sales,
                SUM(final_payment) AS net_received
            FROM sales
            WHERE DATE(occurred_at) = DATE(?)
            """,
            (date_iso,)
        ).fetchone()
    return rows


def sales_menu():
    while True:
        print(
            """
Sales
-----
1) Create order   (PENDING - ORDER_RESERVE)
2) Create sale    (DELIVERED - SALE_COMPLETE)
3) Sales history  (all)
4) Daily Sales Report
5) Cancel Sale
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
        elif c == "4":
            print(daily_sales_report(now_iso()))
        elif c == "5":
            sale_ID = int(input("Enter Sales ID: "))
            cancel_sale(sale_ID)
        elif c == "0":
            return
        else:
            print("Invalid choice.")
