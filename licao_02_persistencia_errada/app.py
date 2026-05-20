import sqlite3
import uuid
from datetime import datetime, timezone
from flask import Flask, request, jsonify

app = Flask(__name__)
DB_PATH = "lab.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # deixa ler resultados como dict
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,
            payment_id   TEXT NOT NULL,
            customer_id  TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


@app.post("/webhook")
def webhook():
    payload = request.get_json(silent=True)
    if not payload:
        return jsonify({"error": "missing JSON"}), 400

    payment_id  = payload.get("payment_id")
    customer_id = payload.get("customer_id")
    amount      = payload.get("amount")

    # >>> VERSÃO ERRADA: cria pedido sem verificar duplicidade <<<
    order_id = "ord_" + uuid.uuid4().hex[:8]
    conn = get_db()
    conn.execute(
        "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (order_id, payment_id, customer_id, amount, now_iso())
    )
    conn.commit()
    conn.close()

    print(f"[webhook] criei pedido {order_id} para payment {payment_id}")
    return jsonify({"order_id": order_id, "payment_id": payment_id}), 200


if __name__ == "__main__":
    init_db()
    app.run(port=8000, debug=True)
