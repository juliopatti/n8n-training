import sqlite3
import uuid
from datetime import datetime, timezone
from flask import Flask, request, jsonify

app = Flask(__name__)
DB_PATH = "lab.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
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
    conn.execute("""
        CREATE TABLE IF NOT EXISTS payments_processed (
            payment_id   TEXT PRIMARY KEY,
            order_id     TEXT NOT NULL,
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

    if not payment_id:
        return jsonify({"error": "missing payment_id"}), 400

    conn = get_db()

    # 1) Já processamos esse pagamento antes?
    existing = conn.execute(
        "SELECT order_id FROM payments_processed WHERE payment_id = ?",
        (payment_id,)
    ).fetchone()

    if existing:
        conn.close()
        print(f"[webhook] payment {payment_id} JÁ processado, devolvendo {existing['order_id']}")
        return jsonify({
            "order_id": existing["order_id"],
            "payment_id": payment_id,
            "idempotent_replay": True
        }), 200

    # 2) Não foi processado. Cria pedido novo.
    order_id = "ord_" + uuid.uuid4().hex[:8]
    conn.execute(
        "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (order_id, payment_id, customer_id, amount, now_iso())
    )

    # 3) Registra que esse payment_id foi processado.
    conn.execute(
        "INSERT INTO payments_processed (payment_id, order_id, created_at) "
        "VALUES (?, ?, ?)",
        (payment_id, order_id, now_iso())
    )

    conn.commit()
    conn.close()

    print(f"[webhook] criei pedido {order_id} para payment {payment_id}")
    return jsonify({
        "order_id": order_id,
        "payment_id": payment_id,
        "idempotent_replay": False
    }), 200


if __name__ == "__main__":
    init_db()
    app.run(port=8000, debug=True)
