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
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,
            payment_id   TEXT NOT NULL,
            customer_id  TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS financial_entries (
            entry_id     TEXT PRIMARY KEY,
            order_id     TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS payments_processed (
            payment_id         TEXT PRIMARY KEY,
            order_id           TEXT NOT NULL,
            financial_entry_id TEXT,
            created_at         TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS executions (
            execution_id    TEXT PRIMARY KEY,
            correlation_id  TEXT NOT NULL,
            payment_id      TEXT NOT NULL,
            status          TEXT NOT NULL,
            step            TEXT,
            error_message   TEXT,
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix):
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def update_execution(execution_id, status, step=None, error_message=None):
    aux = get_db()
    aux.execute(
        "UPDATE executions SET status = ?, step = ?, error_message = ?, updated_at = ? "
        "WHERE execution_id = ?",
        (status, step, error_message, now_iso(), execution_id)
    )
    aux.commit()
    aux.close()


def process_payment(execution_id, correlation_id, payload, fail_after_order=False):
    payment_id  = payload.get("payment_id")
    customer_id = payload.get("customer_id")
    amount      = payload.get("amount")

    conn = get_db()

    existing = conn.execute(
        "SELECT order_id, financial_entry_id FROM payments_processed WHERE payment_id = ?",
        (payment_id,)
    ).fetchone()

    if existing:
        conn.close()
        update_execution(execution_id, status="SUCCESS", step="idempotent_replay")
        print(f"[{execution_id}] replay de {payment_id} -> {existing['order_id']}")
        return 200, {
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "order_id": existing["order_id"],
            "financial_entry_id": existing["financial_entry_id"],
            "idempotent_replay": True,
            "status": "SUCCESS"
        }

    update_execution(execution_id, status="RUNNING", step="start")

    try:
        update_execution(execution_id, status="RUNNING", step="create_order")
        order_id = new_id("ord")
        conn.execute(
            "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (order_id, payment_id, customer_id, amount, now_iso())
        )

        if fail_after_order:
            raise RuntimeError("falha simulada após criar pedido")

        update_execution(execution_id, status="RUNNING", step="create_financial_entry")
        entry_id = new_id("fin")
        conn.execute(
            "INSERT INTO financial_entries (entry_id, order_id, amount, created_at) "
            "VALUES (?, ?, ?, ?)",
            (entry_id, order_id, amount, now_iso())
        )

        update_execution(execution_id, status="RUNNING", step="mark_processed")
        conn.execute(
            "INSERT INTO payments_processed (payment_id, order_id, financial_entry_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (payment_id, order_id, entry_id, now_iso())
        )

        conn.commit()
        conn.close()

        update_execution(execution_id, status="SUCCESS", step="done")
        print(f"[{execution_id}] SUCCESS: {payment_id} -> {order_id} + {entry_id}")
        return 201, {
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "order_id": order_id,
            "financial_entry_id": entry_id,
            "idempotent_replay": False,
            "status": "SUCCESS"
        }

    except sqlite3.IntegrityError as e:
        # Constraint única violada: outra requisição ganhou a corrida e já
        # processou esse payment_id. Tratamos como replay idempotente.
        conn.rollback()
        conn.close()
        existing = get_db().execute(
            "SELECT order_id, financial_entry_id FROM payments_processed WHERE payment_id = ?",
            (payment_id,)
        ).fetchone()
        if existing:
            update_execution(execution_id, status="SUCCESS", step="idempotent_race_loser")
            print(f"[{execution_id}] race loser de {payment_id} -> {existing['order_id']}")
            return 200, {
                "execution_id": execution_id,
                "correlation_id": correlation_id,
                "order_id": existing["order_id"],
                "financial_entry_id": existing["financial_entry_id"],
                "idempotent_replay": True,
                "race_loser": True,
                "status": "SUCCESS"
            }
        # Outra violação de constraint qualquer (não esperada)
        update_execution(execution_id, status="FAILED", error_message=f"integrity error: {e}")
        return 500, {
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "status": "FAILED",
            "error": f"integrity error: {e}"
        }

    except Exception as e:
        conn.rollback()
        conn.close()
        update_execution(execution_id, status="FAILED", error_message=str(e))
        print(f"[{execution_id}] FAILED (rolled back): {e}")
        return 500, {
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "status": "FAILED",
            "error": str(e)
        }


@app.post("/webhook")
def webhook():
    payload = request.get_json(silent=True)
    if not payload:
        return jsonify({"error": "missing JSON"}), 400

    payment_id = payload.get("payment_id")
    if not payment_id:
        return jsonify({"error": "missing payment_id"}), 400

    execution_id   = new_id("exec")
    correlation_id = payload.get("correlation_id") or new_id("corr")

    conn = get_db()
    conn.execute(
        "INSERT INTO executions (execution_id, correlation_id, payment_id, status, step, created_at, updated_at) "
        "VALUES (?, ?, ?, 'PENDING', NULL, ?, ?)",
        (execution_id, correlation_id, payment_id, now_iso(), now_iso())
    )
    conn.commit()
    conn.close()

    status_code, body = process_payment(
        execution_id, correlation_id, payload,
        fail_after_order=payload.get("fail_after_order", False)
    )
    return jsonify(body), status_code


@app.post("/retry/<execution_id>")
def retry_execution(execution_id):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM executions WHERE execution_id = ?", (execution_id,)
    ).fetchone()
    conn.close()

    if not row:
        return jsonify({"error": "execution not found"}), 404

    if row["status"] == "SUCCESS":
        return jsonify({
            "execution_id": execution_id,
            "message": "execution already succeeded, nothing to retry",
            "status": "SUCCESS"
        }), 200

    payload = request.get_json(silent=True) or {}
    payload["payment_id"] = row["payment_id"]

    new_exec_id = new_id("exec")
    conn = get_db()
    conn.execute(
        "INSERT INTO executions (execution_id, correlation_id, payment_id, status, step, created_at, updated_at) "
        "VALUES (?, ?, ?, 'PENDING', ?, ?, ?)",
        (new_exec_id, row["correlation_id"], row["payment_id"],
         f"retry_of:{execution_id}", now_iso(), now_iso())
    )
    conn.commit()
    conn.close()

    status_code, body = process_payment(
        new_exec_id, row["correlation_id"], payload, fail_after_order=False
    )
    body["retried_from"] = execution_id
    return jsonify(body), status_code


@app.get("/executions/<execution_id>")
def get_execution(execution_id):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM executions WHERE execution_id = ?", (execution_id,)
    ).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "not found"}), 404
    return jsonify(dict(row)), 200


if __name__ == "__main__":
    init_db()
    app.run(port=8000, debug=True)
