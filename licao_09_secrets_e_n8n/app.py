import json
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()  # carrega o .env para os os.environ

app = Flask(__name__)

# Configuração vinda do ambiente, com defaults seguros para dev
APP_PORT       = int(os.environ.get("APP_PORT", 8000))
APP_HOST       = os.environ.get("APP_HOST", "127.0.0.1")
DB_PATH        = os.environ.get("DB_PATH", "lab.db")
WEBHOOK_TOKEN  = os.environ.get("WEBHOOK_TOKEN")

if not WEBHOOK_TOKEN:
    raise RuntimeError(
        "WEBHOOK_TOKEN não definido. Copie .env.example para .env e defina o token."
    )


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

        CREATE TABLE IF NOT EXISTS logs (
            log_id          INTEGER PRIMARY KEY AUTOINCREMENT,
            execution_id    TEXT NOT NULL,
            correlation_id  TEXT NOT NULL,
            payment_id      TEXT,
            step            TEXT NOT NULL,
            status          TEXT NOT NULL,
            duration_ms     INTEGER,
            message         TEXT,
            evidence_json   TEXT,
            created_at      TEXT NOT NULL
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


class Logger:
    def __init__(self, execution_id, correlation_id, payment_id=None):
        self.execution_id = execution_id
        self.correlation_id = correlation_id
        self.payment_id = payment_id

    def _write(self, step, status, duration_ms=None, message=None, evidence=None):
        aux = get_db()
        aux.execute(
            "INSERT INTO logs (execution_id, correlation_id, payment_id, step, status, "
            "duration_ms, message, evidence_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (self.execution_id, self.correlation_id, self.payment_id, step, status,
             duration_ms, message,
             json.dumps(evidence) if evidence else None,
             now_iso())
        )
        aux.commit()
        aux.close()
        ev = f" | evidence={evidence}" if evidence else ""
        dur = f" | {duration_ms}ms" if duration_ms is not None else ""
        msg = f" | {message}" if message else ""
        print(f"[{self.execution_id}] {step}: {status}{dur}{msg}{ev}")

    def event(self, step, status, message=None, evidence=None):
        self._write(step, status, message=message, evidence=evidence)

    @contextmanager
    def step(self, name, evidence=None):
        start = time.perf_counter()
        self._write(name, "START", evidence=evidence)
        try:
            yield
            duration_ms = int((time.perf_counter() - start) * 1000)
            self._write(name, "SUCCESS", duration_ms=duration_ms)
        except Exception as e:
            duration_ms = int((time.perf_counter() - start) * 1000)
            self._write(name, "FAILED", duration_ms=duration_ms, message=str(e))
            raise


def check_auth():
    """Retorna None se autorizado, ou um (response, status) para devolver."""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return jsonify({"error": "missing Authorization header"}), 401
    token = auth[len("Bearer "):]
    if token != WEBHOOK_TOKEN:
        return jsonify({"error": "invalid token"}), 401
    return None


def process_payment(execution_id, correlation_id, payload, fail_after_order=False):
    payment_id  = payload.get("payment_id")
    customer_id = payload.get("customer_id")
    amount      = payload.get("amount")

    logger = Logger(execution_id, correlation_id, payment_id)
    logger.event("received", "INFO", evidence={"payment_id": payment_id, "amount": amount})

    conn = get_db()

    existing = conn.execute(
        "SELECT order_id, financial_entry_id FROM payments_processed WHERE payment_id = ?",
        (payment_id,)
    ).fetchone()

    if existing:
        conn.close()
        update_execution(execution_id, status="SUCCESS", step="idempotent_replay")
        logger.event("idempotent_replay", "SUCCESS",
                     message=f"already processed -> {existing['order_id']}",
                     evidence={"order_id": existing["order_id"]})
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
        with logger.step("create_order", evidence={"customer_id": customer_id, "amount": amount}):
            update_execution(execution_id, status="RUNNING", step="create_order")
            order_id = new_id("ord")
            conn.execute(
                "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (order_id, payment_id, customer_id, amount, now_iso())
            )

        if fail_after_order:
            raise RuntimeError("falha simulada após criar pedido")

        with logger.step("create_financial_entry", evidence={"order_id": order_id, "amount": amount}):
            update_execution(execution_id, status="RUNNING", step="create_financial_entry")
            entry_id = new_id("fin")
            conn.execute(
                "INSERT INTO financial_entries (entry_id, order_id, amount, created_at) "
                "VALUES (?, ?, ?, ?)",
                (entry_id, order_id, amount, now_iso())
            )

        with logger.step("mark_processed", evidence={"payment_id": payment_id, "order_id": order_id}):
            update_execution(execution_id, status="RUNNING", step="mark_processed")
            conn.execute(
                "INSERT INTO payments_processed (payment_id, order_id, financial_entry_id, created_at) "
                "VALUES (?, ?, ?, ?)",
                (payment_id, order_id, entry_id, now_iso())
            )

        conn.commit()
        conn.close()

        update_execution(execution_id, status="SUCCESS", step="done")
        logger.event("done", "SUCCESS",
                     evidence={"order_id": order_id, "financial_entry_id": entry_id})

        return 201, {
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "order_id": order_id,
            "financial_entry_id": entry_id,
            "idempotent_replay": False,
            "status": "SUCCESS"
        }

    except sqlite3.IntegrityError as e:
        conn.rollback()
        conn.close()
        existing = get_db().execute(
            "SELECT order_id, financial_entry_id FROM payments_processed WHERE payment_id = ?",
            (payment_id,)
        ).fetchone()
        if existing:
            update_execution(execution_id, status="SUCCESS", step="idempotent_race_loser")
            logger.event("race_loser", "SUCCESS",
                         message=f"lost race, returning existing order {existing['order_id']}",
                         evidence={"order_id": existing["order_id"]})
            return 200, {
                "execution_id": execution_id,
                "correlation_id": correlation_id,
                "order_id": existing["order_id"],
                "financial_entry_id": existing["financial_entry_id"],
                "idempotent_replay": True,
                "race_loser": True,
                "status": "SUCCESS"
            }
        update_execution(execution_id, status="FAILED", error_message=f"integrity error: {e}")
        logger.event("integrity_error", "FAILED", message=str(e))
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
        logger.event("fatal", "FAILED", message=str(e))
        return 500, {
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "status": "FAILED",
            "error": str(e)
        }


@app.post("/webhook")
def webhook():
    auth_error = check_auth()
    if auth_error:
        return auth_error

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
    auth_error = check_auth()
    if auth_error:
        return auth_error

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


@app.get("/logs")
def list_logs():
    execution_id   = request.args.get("execution_id")
    correlation_id = request.args.get("correlation_id")
    payment_id     = request.args.get("payment_id")
    status         = request.args.get("status")
    limit          = int(request.args.get("limit", 50))

    sql = "SELECT * FROM logs WHERE 1=1"
    params = []
    if execution_id:
        sql += " AND execution_id = ?"
        params.append(execution_id)
    if correlation_id:
        sql += " AND correlation_id = ?"
        params.append(correlation_id)
    if payment_id:
        sql += " AND payment_id = ?"
        params.append(payment_id)
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY log_id DESC LIMIT ?"
    params.append(limit)

    conn = get_db()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows]), 200


if __name__ == "__main__":
    init_db()
    app.run(host=APP_HOST, port=APP_PORT, debug=True)
