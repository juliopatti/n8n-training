import os
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()

APP_PORT    = int(os.environ.get("APP_PORT", 8000))
APP_HOST    = os.environ.get("APP_HOST", "127.0.0.1")
# Dois bancos separados: um para negócio, outro para observabilidade.
DB_PATH     = os.environ.get("DB_PATH", "lab.db")
DB_OPS_PATH = os.environ.get("DB_OPS_PATH", "lab_ops.db")

app = Flask(__name__)


def get_db():
    """
    Conexão com o banco de NEGÓCIO (lab.db).
    Aqui moram: orders, financial_entries, payments_processed.
    Transações atômicas acontecem aqui.
    """
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def get_ops_db():
    """
    Conexão com o banco de OBSERVABILIDADE (lab_ops.db).
    Aqui mora: executions. No Bloco 8, vai morar 'logs' também.

    Como é um ARQUIVO SEPARADO, escritas aqui nunca competem
    com a transação principal do banco de negócio.
    """
    conn = sqlite3.connect(DB_OPS_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """
    Inicializa OS DOIS bancos.

    Cada arquivo SQLite recebe seu próprio PRAGMA. WAL é uma
    configuração do arquivo, não da conexão.
    """
    # ---------- Banco de negócio ----------
    conn = get_db()
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript("""
        -- 'orders' = pedidos. Registro mestre do negócio.
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,   -- id técnico, prefixo 'ord_'
            payment_id   TEXT NOT NULL,      -- id de negócio (vem do payload)
            customer_id  TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        -- 'financial_entries' = lançamentos contábeis.
        -- Reflexo financeiro do pedido. Segundo passo do processamento.
        CREATE TABLE IF NOT EXISTS financial_entries (
            entry_id     TEXT PRIMARY KEY,   -- prefixo 'fin_'
            order_id     TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        -- 'payments_processed' = chave de idempotência.
        -- payment_id como PRIMARY KEY: garantia estrutural do banco
        -- contra duplicação. Não permite duas linhas com o mesmo
        -- payment_id, independente do que o código tente.
        CREATE TABLE IF NOT EXISTS payments_processed (
            payment_id          TEXT PRIMARY KEY,
            order_id            TEXT NOT NULL,
            financial_entry_id  TEXT,
            created_at          TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()

    # ---------- Banco de observabilidade ----------
    ops = get_ops_db()
    ops.execute("PRAGMA journal_mode=WAL")
    ops.execute("PRAGMA busy_timeout=30000")
    ops.executescript("""
        -- 'executions' = uma linha por TENTATIVA de processar.
        -- Status PENDING -> RUNNING -> SUCCESS/FAILED.
        -- step = onde estamos agora (atualizado em tempo real!).
        CREATE TABLE IF NOT EXISTS executions (
            execution_id    TEXT PRIMARY KEY,   -- prefixo 'exec_'
            correlation_id  TEXT NOT NULL,      -- jornada de negócio
            payment_id      TEXT NOT NULL,
            status          TEXT NOT NULL,
            step            TEXT,
            error_message   TEXT,
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        );
    """)
    ops.commit()
    ops.close()


def now_iso():
    """Timestamp UTC em ISO 8601."""
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix):
    """Gera id aleatório com prefixo, ex.: 'ord_a3f9b2c1'."""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def update_execution(execution_id, status, step=None, error_message=None):
    """
    Atualiza status/step da execução no banco de OBSERVABILIDADE.

    Como é arquivo separado do banco de negócio, esta função pode
    ser chamada A QUALQUER MOMENTO, incluindo DENTRO da transação
    principal — sem nenhum risco de lock.

    Isso é importante: o 'step' fica granular DE VERDADE, refletindo
    em tempo real onde o processamento está. Em produção, se a
    requisição demora 2 segundos, você consegue dar um
    GET /executions/<id> no meio e ver o passo atual.
    """
    ops = get_ops_db()
    ops.execute(
        "UPDATE executions "
        "SET status = ?, step = ?, error_message = ?, updated_at = ? "
        "WHERE execution_id = ?",
        (status, step, error_message, now_iso(), execution_id)
    )
    ops.commit()
    ops.close()


def process_payment(execution_id, correlation_id, payload, fail_after_order=False):
    """
    Processa o pagamento. Reusado por /webhook e /retry.
    Devolve (http_status_code, response_body_dict).

    Estrutura:
      - Idempotência (caminho rápido).
      - Transação atômica em lab.db (3 INSERTs + commit no fim).
      - Updates de status em lab_ops.db, livres durante a transação.
    """
    payment_id  = payload.get("payment_id")
    customer_id = payload.get("customer_id")
    amount      = payload.get("amount")

    conn = get_db()

    # Caminho rápido de idempotência: já processei esse payment_id?
    existing = conn.execute(
        "SELECT order_id, financial_entry_id "
        "FROM payments_processed WHERE payment_id = ?",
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

    # Marca RUNNING antes da transação.
    update_execution(execution_id, status="RUNNING", step="start")

    try:
        # ===== TRANSAÇÃO ATÔMICA: 3 INSERTs, 1 commit no final =====

        # ----- Passo 1: criar pedido -----
        # Note: update_execution chamado DENTRO da transação principal!
        # Funciona porque ops está em outro arquivo, sem competir.
        update_execution(execution_id, status="RUNNING", step="create_order")
        order_id = new_id("ord")
        conn.execute(
            "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (order_id, payment_id, customer_id, amount, now_iso())
        )

        # Falha simulada (continua aqui, como no Bloco 5).
        if fail_after_order:
            raise RuntimeError("falha simulada após criar pedido")

        # ----- Passo 2: lançamento financeiro -----
        update_execution(execution_id, status="RUNNING", step="create_financial_entry")
        entry_id = new_id("fin")
        conn.execute(
            "INSERT INTO financial_entries (entry_id, order_id, amount, created_at) "
            "VALUES (?, ?, ?, ?)",
            (entry_id, order_id, amount, now_iso())
        )

        # ----- Passo 3: marcar como processado -----
        update_execution(execution_id, status="RUNNING", step="mark_processed")
        conn.execute(
            "INSERT INTO payments_processed (payment_id, order_id, financial_entry_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (payment_id, order_id, entry_id, now_iso())
        )

        # UM commit no final faz tudo virar real ao mesmo tempo.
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

    except Exception as e:
        # rollback desfaz qualquer INSERT em rascunho no banco de negócio.
        conn.rollback()
        conn.close()

        # Marca FAILED no banco de observabilidade. O step que estava
        # ANTES da chamada do FAILED já está gravado em executions
        # (pelo update_execution anterior — aquele que rolou junto
        # com cada passo).
        update_execution(execution_id, status="FAILED", error_message=str(e))
        print(f"[{execution_id}] FAILED (rolled back): {e}")
        return 500, {
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "status": "FAILED",
            "error": str(e)
        }


@app.get("/health")
def health():
    return jsonify({"status": "ok", "port": APP_PORT}), 200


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

    # Cria execução em PENDING no banco de observabilidade.
    ops = get_ops_db()
    ops.execute(
        "INSERT INTO executions "
        "(execution_id, correlation_id, payment_id, status, step, created_at, updated_at) "
        "VALUES (?, ?, ?, 'PENDING', NULL, ?, ?)",
        (execution_id, correlation_id, payment_id, now_iso(), now_iso())
    )
    ops.commit()
    ops.close()

    status_code, body = process_payment(
        execution_id, correlation_id, payload,
        fail_after_order=payload.get("fail_after_order", False)
    )
    return jsonify(body), status_code


@app.post("/retry/<execution_id>")
def retry_execution(execution_id):
    """
    Retenta execução que falhou.
    Cria execução NOVA, mantém o correlation_id original.
    """
    # Busca a execução original no banco de observabilidade.
    ops = get_ops_db()
    row = ops.execute(
        "SELECT * FROM executions WHERE execution_id = ?",
        (execution_id,)
    ).fetchone()
    ops.close()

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
    ops = get_ops_db()
    ops.execute(
        "INSERT INTO executions "
        "(execution_id, correlation_id, payment_id, status, step, created_at, updated_at) "
        "VALUES (?, ?, ?, 'PENDING', ?, ?, ?)",
        (new_exec_id, row["correlation_id"], row["payment_id"],
         f"retry_of:{execution_id}", now_iso(), now_iso())
    )
    ops.commit()
    ops.close()

    status_code, body = process_payment(
        new_exec_id, row["correlation_id"], payload, fail_after_order=False
    )
    body["retried_from"] = execution_id
    return jsonify(body), status_code


@app.get("/executions/<execution_id>")
def get_execution(execution_id):
    """Consulta uma execução pelo id (no banco de observabilidade)."""
    ops = get_ops_db()
    row = ops.execute(
        "SELECT * FROM executions WHERE execution_id = ?",
        (execution_id,)
    ).fetchone()
    ops.close()
    if not row:
        return jsonify({"error": "not found"}), 404
    return jsonify(dict(row)), 200


if __name__ == "__main__":
    init_db()
    print(f"[startup] subindo em http://{APP_HOST}:{APP_PORT}")
    print(f"[startup] banco de negócio: {DB_PATH}")
    print(f"[startup] banco de observabilidade: {DB_OPS_PATH}")
    app.run(host=APP_HOST, port=APP_PORT, debug=True)