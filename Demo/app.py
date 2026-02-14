from flask import Flask, render_template, request, jsonify
from db import get_conn
from sales import create_order_web, create_sale_web, get_quote_web

app = Flask(__name__)
# no. of routes till now = 6 

# ===============================
# Page Routes
# ===============================

@app.route("/", methods=["GET"])
def index():
    mode = request.args.get("mode", "order")
    products = get_products_list()
    return render_template("order_create.html", mode=mode, products=products)


# ===============================
# API Routes
# ===============================

@app.post("/api/create-order")
def api_create_order():
    return jsonify(create_order_web(request.json))


@app.post("/api/create-sale")
def api_create_sale():
    return jsonify(create_sale_web(request.json))


@app.post("/api/get-quote")
def api_get_quote():
    return jsonify(get_quote_web(request.json))


@app.get("/api/products")
def api_products_list():
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT id, name, description, is_active, created_at
            FROM products
            ORDER BY id DESC
        """).fetchall()

    return jsonify({"products": [dict(r) for r in rows]})


@app.get("/api/variants/<int:product_id>")
def api_variants(product_id):
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT id, size, sku, stock, weight
            FROM variants
            WHERE product_id = ?
            ORDER BY size
        """, (product_id,)).fetchall()

    return jsonify({"variants": [dict(r) for r in rows]})


# ===============================
# Helpers
# ===============================

def get_products_list():
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT id, name
            FROM products
            ORDER BY id DESC
        """).fetchall()

    return [dict(r) for r in rows]


# ===============================
# Run
# ===============================

if __name__ == "__main__":
    app.run(debug=True)
