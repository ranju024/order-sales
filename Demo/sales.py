import re
from db import ensure_db, get_conn, now_iso
import inventory as inv
from pathao_request import calculate_price, create_pathao_order, cancel_pathao_order, select_city_and_zone
MERCHANT_STORE_ID = 130903
DELIVERY_TYPE = 48 

def prompt_nepal_phone():
    pattern = r"^(98|97)\d{8}$"

    while True:
        phone = input("PHONE (98XXXXXXXX): ").strip()
        if re.match(pattern, phone):
            return phone
        else:
            print("Invalid phone. Must be 10 digits and start with 98 or 97.")

# -------------------------
# Sales (both reduce stock; only reason differs)
# -------------------------

def _collect_sales_order(conn) -> dict:
    """
    Collect order data from CLI.
    NO Pathao API calls here.
    Only user input + validation.
    """

    d = {}

    # -------------------------
    # SKU Validation
    # -------------------------
    sku = inv.prompt_nonempty("SKU: ")
    v = inv.get_variant_by_sku(conn, sku)

    if not v:
        print("❌ SKU not found.")
        return None
    if v["is_active"] == 0:
        print("❌ SKU is inactive.")
        return None

    d["sku"] = sku
    d["variant_id"] = int(v["id"])

    # -------------------------
    # Quantity
    # -------------------------
    while True:
        qty_in = input("QTY (blank=1): ").strip()
        if qty_in == "":
            d["qty"] = 1
            break
        try:
            q = int(qty_in)
            if q <= 0:
                raise ValueError
            d["qty"] = q
            break
        except ValueError:
            print("Invalid quantity. Must be integer > 0.")

    # -------------------------
    # Delivery Mode
    # -------------------------
    while True:
        mode = input("Delivery mode (PATHAO / SELF / INSIDE_CITY): ").strip().upper()
        if mode in ("PATHAO", "SELF", "INSIDE_CITY"):
            d["delivery_mode"] = mode
            break
        print("Invalid delivery mode.")

    # -------------------------
    # Customer Info
    # -------------------------
    d["name"] = inv.prompt_nonempty("NAME: ")
    d["address"] = inv.prompt_nonempty("ADDRESS: ")

    d["phone"] = prompt_nepal_phone()

    # -------------------------
    # Payment Info
    # -------------------------
    ALLOWED_PAYMENT_MODES = ("CASH", "FONEPAY", "BANK", "COD")

    while True:
        mop = input("MODE OF PAYMENT (CASH/FONEPAY/BANK/COD): ").strip().upper()
        if mop in ALLOWED_PAYMENT_MODES:
            d["mode_of_payment"] = mop
            break
        print("Invalid payment mode.")

    d["initial_payment"] = inv.prompt_required_float("INITIAL PAYMENT: ")
    d["paid_to"] = inv.prompt_nonempty("PAID TO: ")
    d["total_amount"] = inv.prompt_required_float("TOTAL AMOUNT: ")
    # d["delivered_by"] = inv.prompt_nonempty("Delivered by: ")
    d["note"] = input("Note (optional): ").strip() or None

    # default financial fields
    d["delivery_fee"] = 0
    d["cod_fee"] = 0
    d["discount"] = 0
    d["promo_discount"] = 0
    d["additional_charge"] = 0
    d["consignment_id"] = None

    # Pathao-specific input only (NO API call yet)
    if d["delivery_mode"] == "PATHAO":

        weight = (
            inv.prompt_optional_float("Weight (kg, blank=auto): ")
            or (v["weight_per_unit"] * d["qty"])
        )

        d["item_weight"] = weight

        city_id, zone_id = select_city_and_zone()
        if not city_id or not zone_id:
            print("City/Zone selection failed.")
            return None

        d["recipient_city"] = city_id
        d["recipient_zone"] = zone_id

    # Occurred time
    d["occurred_at"] = input(
        "occurred_at (ISO, blank=now): "
    ).strip() or now_iso()

    return d


def _collect_sales_done(conn) -> dict:
    """
    Collect data for a direct completed sale.
    This is for walk-in / already delivered sales.
    No Pathao API is triggered here.
    """

    d = {}

    # -------------------------
    # Product Validation
    # -------------------------
    sku = inv.prompt_nonempty("SKU: ")
    v = inv.get_variant_by_sku(conn, sku)

    if not v:
        raise ValueError("SKU not found.")
    if v["is_active"] == 0:
        raise ValueError("SKU is inactive.")

    d["sku"] = sku
    d["variant_id"] = int(v["id"])

    # -------------------------
    # Quantity
    # -------------------------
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

    # -------------------------
    # Delivery Mode
    # -------------------------
    d["delivery_mode"] = input(
        "Delivery mode (SELF / INSIDE_CITY / PATHAO): "
    ).strip().upper()

    if d["delivery_mode"]  not in ("SELF", "INSIDE_CITY", "PATHAO"):
        d["delivery_mode"] = "SELF"

    # -------------------------
    # Customer Info
    # -------------------------
    d["name"] = inv.prompt_nonempty("NAME: ")
    d["address"] = inv.prompt_nonempty("ADDRESS: ")
    d["phone"] = inv.prompt_nonempty("PHONE: ")

    # -------------------------
    # Payment Info
    # -------------------------
    d["mode_of_payment"] = inv.prompt_nonempty("MODE OF PAYMENT: ")
    d["initial_payment"] = inv.prompt_required_float("INITIAL PAYMENT: ")
    d["paid_to"] = inv.prompt_nonempty("PAID TO: ")
    d["total_amount"] = inv.prompt_required_float("TOTAL AMOUNT: ")
    d["delivered_by"] = inv.prompt_nonempty("Delivered by: ")

    # DO NOT ask final_payment
    # Let system auto-calc
    # d["final_payment"] = inv.prompt_required_float("Final Payment: ")

    # Status is system-controlled
    d["status"] = "SALE_COMPLETE"

    # -------------------------
    # Pathao (optional for manual entry)
    # -------------------------
    if d["delivery_mode"] == "PATHAO":
        d["consignment_id"] = inv.prompt_nonempty(
            "Consignment ID (Pathao): "
        )
    else:
        d["consignment_id"] = None

    # -------------------------
    # Optional Charges
    # -------------------------
    print("\nOptional fields (press Enter to skip):")

    d["delivery_fee"] = inv.prompt_optional_float("Delivery Fee: ") or 0
    d["cod_fee"] = inv.prompt_optional_float("COD Fee: ") or 0
    d["discount"] = inv.prompt_optional_float("Discount: ") or 0
    d["promo_discount"] = inv.prompt_optional_float("Promo Discount: ") or 0
    d["additional_charge"] = inv.prompt_optional_float("Additional Charge: ") or 0

    # -------------------------
    # Notes & Timestamp
    # -------------------------
    d["note"] = input("Note (optional): ").strip() or None
    d["occurred_at"] = input(
        "occurred_at (ISO, blank=now): "
    ).strip() or now_iso()

    return d


def _insert_sales_row(conn, d: dict) -> int:
    delivered_by = d.get("delivered_by")
    initial_payment = float(d.get("initial_payment", 0))
    total_amount = float(d.get("total_amount", 0))

    if initial_payment > total_amount:
        raise ValueError("Initial payment cannot exceed total amount.")
    final_payment = total_amount - initial_payment
    if final_payment < 0:
        final_payment = 0

    delivery_mode = d.get("delivery_mode") or "SELF"
    status = d.get("status") or "CREATED"

    # force delivered status for SALE_COMPLETE
    if status == "SALE_COMPLETE":
        status = "DELIVERED"

    cur = conn.execute(
        """
        INSERT INTO sales (
            created_at, occurred_at, status, consignment_id,
            sku, variant_id, qty,
            name, address, phone,
            mode_of_payment, initial_payment, paid_to, total_amount,
            delivered_by, delivery_mode, final_payment,
            delivery_fee, cod_fee, discount, promo_discount, additional_charge,
            note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_iso(), d["occurred_at"], status, d.get("consignment_id"),
            d["sku"], d["variant_id"], d["qty"],
            d["name"], d["address"], d["phone"],
            d.get("mode_of_payment"), initial_payment, d.get("paid_to"), total_amount,
            delivered_by, delivery_mode, final_payment,  
            d.get("delivery_fee", 0),
            d.get("cod_fee", 0),
            d.get("discount", 0),
            d.get("promo_discount", 0),
            d.get("additional_charge", 0),
            d.get("note"),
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


def create_order():
    """
    Create customer order (PENDING).
    - Collect order data
    - Validate stock
    - Insert sales row
    - Reserve stock (ORDER_RESERVE)
    """

    ensure_db()
    try:
        with get_conn() as conn:
            # 1️. Collect order data (includes Pathao logic if needed)
            d = _collect_sales_order(conn)
            if not d:
                return

            # 2️. System controls status (not user)
            d["status"] = "PENDING"

            # 3️. Validate stock BEFORE writing anything
            inv.require_stock_before_anything(
                conn,
                d["variant_id"],
                d["qty"]
            )

            # 4️. If PATHAO → calculate + create courier order
            if d["delivery_mode"] == "PATHAO":

                # Calculate delivery cost
                print("Calculating delivery cost...")
                cost_data = calculate_price({
                    "merchant_store_id": MERCHANT_STORE_ID,
                    "city_id": d["recipient_city"],
                    "zone_id": d["recipient_zone"],
                    "item_wt": d["item_weight"],
                    "delivery_type": 48,
                })

                if not cost_data.get("ok"):
                    print("❌ Delivery price calculation failed.")
                    print(cost_data)
                    return

                cost_info = cost_data["data"]["data"]

                d["delivery_fee"] = cost_info.get("price", 0)
                cod_percent = float(cost_info.get("cod_percentage") or 0)
                d["cod_fee"] = (d["total_amount"] * cod_percent) / 100
                d["discount"] = cost_info.get("discount", 0)
                d["promo_discount"] = cost_info.get("promo_discount", 0)
                d["additional_charge"] = cost_info.get("additional_charge", 0)

                d["final_payment"] = (
                    d["total_amount"]
                    - d["delivery_fee"]
                    - d["cod_fee"]
                )

                # Create Pathao order
                print("Creating Pathao order...")
                order_data = create_pathao_order({
                    "store_id": MERCHANT_STORE_ID,
                    "recipient_name": d["name"],
                    "recipient_phone": d["phone"],
                    "recipient_address": d["address"],
                    "recipient_city": d["recipient_city"],
                    "recipient_zone": d["recipient_zone"],
                    "delivery_type": 48,
                    "item_weight": d["item_weight"],
                    "amount_to_collect": d["total_amount"],
                    "item_description": d["note"] or "Order from IMS",
                    "item_quantity": d["qty"],
                    "item_type": 2,
                })

                if not order_data.get("ok"):
                    print("❌ Pathao order creation failed.")
                    print(order_data)
                    return

                try:
                    d["consignment_id"] = order_data["data"]["data"]["consignment_id"]
                except KeyError:
                    print("Unexpected Pathao response structure:")
                    print(order_data)
                    return

            # 5. Atomic transaction
            with conn:
                # Insert into sales table
                sales_id = _insert_sales_row(conn, d)

                # Reserve stock (reduce immediately)
                _insert_sales_movement(
                    conn,
                    d,
                    sales_id,
                    reason="ORDER_RESERVE",
                    qty_delta=-d["qty"],   # negative = stock reserved
                    note="order created"
                )
        print(f"Order created successfully (PENDING). sales_id={sales_id}")
    except ValueError as e:
        return {"success": False, "error": str(e)}

def create_sale():
    """
    Create sale OR convert existing order to delivered.
    """
    ensure_db()
    try:
        order_id = input(
            "Convert existing order? Enter Order ID or press Enter for new sale: "
        ).strip()

        with get_conn() as conn:
            # ==========================================================
            # CASE 1: Convert existing PENDING order to DELIVERED
            # ==========================================================
            if order_id:
                row = conn.execute(
                    "SELECT * FROM sales WHERE id=? AND status='PENDING'",
                    (order_id,)
                ).fetchone()
                if not row:
                    print("Order not found or already completed.")
                    return
                delivered_by = input("Delivered by: ").strip()
                final_payment = float(input("Final Payment: ").strip())
                occurred_at = input("occurred_at (ISO, blank=now): ").strip() \
                            or now_iso()

                with conn:
                    # Update sale row
                    conn.execute(
                        """
                        UPDATE sales
                        SET status='DELIVERED',
                            delivered_by=?,
                            final_payment=?,
                            occurred_at=?
                        WHERE id=?
                        """,
                        (
                            delivered_by,
                            final_payment,
                            occurred_at,
                            order_id,
                        )
                    )

                    # Insert stock movement
                    conn.execute(
                        """
                        INSERT INTO stock_movements
                        (occurred_at, created_at, variant_id, qty_delta, reason, sales_id, note, created_by)
                        VALUES (?, ?, ?, -5, 'SALE_COMPLETE', ?, ?, ?)
                        """,
                        (
                            occurred_at,
                            now_iso(),
                            row["variant_id"],
                            order_id,
                            "order delivered",
                            delivered_by
                        )
                    )
                print(f"Order {order_id} marked as DELIVERED.")
                return

            # ==========================================================
            # CASE 2: Direct completed sale (your original logic)
            # ==========================================================

            d = _collect_sales_done(conn)

            if d["initial_payment"] > d["total_amount"]:
                raise ValueError("Initial payment cannot exceed total amount.")

            d["status"] = "DELIVERED"

            # Check stock first
            inv.require_stock_before_anything(
                conn,
                d["variant_id"],
                d["qty"]
            )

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

            print(f"Sale completed successfully. sales_id={sales_id}")
    
    except ValueError as e:
        print(f"❌ Error: {e}")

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
                s.delivery_mode,
                s.consignment_id,
                (
                    SELECT sm.reason
                    FROM stock_movements sm
                    WHERE sm.sales_id = s.id
                    ORDER BY sm.occurred_at DESC
                    LIMIT 1
                ) AS movement_reason
            FROM sales s
            ORDER BY s.occurred_at DESC, s.id DESC
            """
        ).fetchall()

    if not rows:
        print("No sales history yet.")
        return

    print("\nSales History:")
    for r in rows:
        print(
            f"- sales_id={r['sales_id']} | {r['occurred_at']} | "
            f"{r['movement_reason'] or '-'} | {r['status']} | "
            f"SKU={r['sku']} x{r['qty']} | {r['name']} ({r['phone']}) | "
            f"pay={r['mode_of_payment']} | total={r['total_amount']} | "
            f"init={r['initial_payment']} | final={r['final_payment']} | "
            f"delivered_by={r['delivered_by'] or '-'} | "
            f"mode={r['delivery_mode']} | "
            f"consignment={r['consignment_id'] or '-'}"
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

        if sale["status"] != "PENDING":
            raise ValueError("Only PENDING orders can be cancelled")

        with conn:
            # 1) cancel Pathao order if exists
            if sale["delivery_mode"] == "PATHAO" and sale["consignment_id"]:
                cancel_pathao_order(sale["consignment_id"])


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

# web Order
def create_order_web(data):
    data["status"] = "CREATED"
    data["delivery_mode"] = data.get("delivery_mode") or "SELF"
    try:
        with get_conn() as conn:
            with conn:
                sales_id = _insert_sales_row(conn, data)
                _insert_sales_movement(
                    conn,
                    data,
                    sales_id,
                    reason="ORDER_RESERVE",
                    qty_delta=-int(data["qty"]),
                    note="web order"
                )
        return {"success": True, "sales_id": sales_id}

    except ValueError as e:
        return {"success": False, "error": str(e)}

# Web Direct Sale
def create_sale_web(data):
    data["status"] = "SALE_COMPLETE"
    data["delivery_mode"] = data.get("delivery_mode") or "SELF"
    try:
        with get_conn() as conn:
            with conn:
                inv.require_stock_before_anything(
                    conn,
                    data["variant_id"],
                    int(data["qty"])
                )
                sales_id = _insert_sales_row(conn, data)
                _insert_sales_movement(
                    conn,
                    data,
                    sales_id,
                    reason="SALE_COMPLETE",
                    qty_delta=-int(data["qty"]),
                    note="web sale"
                )
        return {"success": True, "sales_id": sales_id}
    except ValueError as e:
        return {"success": False, "error": str(e)}
    
def get_quote_web(data: dict):
    """
    Used by frontend to preview delivery + pricing
    WITHOUT creating order.
    """
    try:
        variant_id = int(data["variant_id"])
        qty = int(data["qty"])
        city_id = int(data["city_id"])
        zone_id = int(data["zone_id"])
        total_weight = float(data["weight_per_unit"]) * qty

        # 1️. Check stock first
        with get_conn() as conn:
            inv.require_stock_before_anything(conn, variant_id, qty)

        # 2️. Call Pathao delivery cost
        pathao_response = calculate_price({
            "merchant_store_id": MERCHANT_STORE_ID,
            "city_id": city_id,
            "zone_id": zone_id,
            "item_wt": total_weight,
            "delivery_type": DELIVERY_TYPE,
        })
        print(pathao_response["data"])
        if not pathao_response["ok"]:
            return {
                "success": False,
                "error": pathao_response.get("error") or "Failed to fetch delivery price"
            }
        
        pathao_data= pathao_response["data"]

        delivery_fee = float(pathao_data.get("delivery_fee", 0))
        cod_fee = float(pathao_data.get("cod_fee", 0))

        total_cost = delivery_fee + cod_fee

        additional_charge = 0
        discount = 0
        promo_discount = 0

        total_cost = (
            delivery_fee
            + cod_fee
            + additional_charge
            - discount
            - promo_discount
        )

        return {
            "success": True,
            "delivery_fee": delivery_fee,
            "cod_fee": cod_fee,
            "additional_charge": additional_charge,
            "discount": discount,
            "promo_discount": promo_discount,
            "total_cost": total_cost,
        }

    except Exception as e:
        return {
            "success": False,
            "error": str(e)
        }

# def daily_sales_report(date_iso: str):   # Print sales report
#     ensure_db()
#     with get_conn() as conn:
#         rows = conn.execute(
#             """
#             SELECT
#                 COUNT(*) AS orders,
#                 SUM(total_amount) AS total_sales,
#                 SUM(final_payment) AS net_received
#             FROM sales
#             WHERE DATE(occurred_at) = DATE(?)
#             """,
#             (date_iso,)
#         ).fetchone()
#     return rows

def daily_sales_report(date_iso: str):
    ensure_db()
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT date(occurred_at) as day,
                   COUNT(*) as total_sales,
                   SUM(total_amount) as gross
            FROM sales
            WHERE status='DELIVERED'
            GROUP BY date(occurred_at)
            ORDER BY day DESC
            """
        ).fetchall()

    if not rows:
        print("No sales yet.")
        return

    print("\nDaily Sales Report:")
    for r in rows:
        print(
            f"{r['day']} | Sales: {r['total_sales']} | Gross: {r['gross']}"
        )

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
6) Cancel Order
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
        elif c == "6":
            order_ID = int(input("Enter Order ID: "))
            cancel_order(order_ID)
        elif c == "0":
            return
        else:
            print("Invalid choice.")

