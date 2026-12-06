"""Stand-in client service for the AI SRE MVP. Healthy by default."""
import logging
import os
import sys

from flask import Flask, jsonify, request

logging.basicConfig(stream=sys.stdout, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")
checkout_log = logging.getLogger("checkout")

app = Flask(__name__)
USERS = {"demo": "demo-pass"}
CART = []  # in-memory, single process


def cart_total(items):
    return round(sum(i["price"] * i["qty"] for i in items), 2)


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.post("/login")
def login():
    d = request.get_json(silent=True) or {}
    if USERS.get(d.get("username")) == d.get("password"):
        log.info("login ok user=%s", d["username"])
        return jsonify(token="demo-session-token")
    log.warning("login failed user=%s", d.get("username"))
    return jsonify(error="invalid credentials"), 401


@app.route("/cart", methods=["GET", "POST"])
def cart():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        CART.append({"sku": d["sku"], "price": float(d["price"]), "qty": int(d.get("qty", 1))})
        log.info("cart add sku=%s", d["sku"])
        return jsonify(items=CART), 201
    return jsonify(items=CART, total=cart_total(CART))


@app.post("/checkout")
def checkout():
    # Incident C: this env var silences the checkout logger (read per request).
    checkout_log.disabled = os.environ.get("LOG_CHECKOUT_DISABLED", "").lower() == "true"
    if not CART:
        return jsonify(error="cart is empty"), 400
    try:
        # Incident A: TAX_RATE env var, read per request so a bad value breaks checkout only.
        tax_rate = float(os.environ.get("TAX_RATE", "0.08"))
        subtotal = cart_total(CART)
        tax = round(subtotal * tax_rate, 2)
        total = round(subtotal + tax, 2)
    except Exception:
        checkout_log.exception("checkout failed (TAX_RATE=%r)", os.environ.get("TAX_RATE"))
        return jsonify(error="checkout failed"), 500
    CART.clear()
    checkout_log.info("checkout ok total=%s", total)
    return jsonify(subtotal=subtotal, tax=tax, total=total)


@app.post("/feedback")
def feedback():
    # Used to plant fake secrets in the logs for AC-7.
    d = request.get_json(silent=True) or {}
    log.info("feedback: %s", d.get("message", ""))
    return jsonify(status="logged")
