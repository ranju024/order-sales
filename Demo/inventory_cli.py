from db import ensure_db, init_db, get_conn
# from inventory import add_product, add_variant, list_variants_with_stock, record_manual_movement, get_low_stock_variants
from sales import sales_menu
import inventory as inv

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
5) Inventory: Get Low Stock Variants
6) Inventory: Manual stock movement
7) Sales
0) Exit
"""
def main():
    ensure_db()
    try:
        while True:
            print(MENU)
            c = input("Choose: ").strip()

            if c == "1":
                init_db(silent=False)
            elif c == "2":
                inv.add_product()
            elif c == "3":
                inv.add_variant()
            elif c == "4":
                inv.list_variants_with_stock()
            elif c == "5":
                with get_conn() as conn:
                    rows = inv.get_low_stock_variants(conn)

                    if not rows:
                        print("No low stock variants.")
                    else:
                        print("\nLow Stock Variants:")
                        for r in rows:
                            print(
                                f"SKU={r['sku']} | "
                                f"Stock={r['stock']} | "
                                f"Reorder={r['reorder_point_default']}"
                            )
            elif c == "6":
                inv.record_manual_movement()
            elif c == "7":
                sales_menu()
            elif c == "0":
                print("Bye.")
                break
            else:
                print("Invalid choice.")
    except KeyboardInterrupt:
        print("\nExiting safely. Bye.")


if __name__ == "__main__":
    main()
