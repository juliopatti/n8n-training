import os
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()

APP_PORT = int(os.environ.get("APP_PORT", 8000))
APP_HOST = os.environ.get("APP_HOST", "127.0.0.1")
DB_PATH  = os.environ.get("DB_PATH", "lab.db")

app = Flask(__name__)


def get_db():
    """
    Abre conexão com o arquivo SQLite.
    row_factory = Row faz cada linha se comportar como dicionário —
    permite row["coluna"] em vez de row[0].
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Cria as tabelas se ainda não existem. Idempotente."""
    conn = get_db()
    conn.executescript("""
        -- 'orders' = pedidos. O registro principal do negócio.
        -- Nasce uma linha aqui cada vez que um pagamento é processado pela primeira vez.
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,   -- nosso id técnico (gerado por nós, prefixo 'ord_')
            payment_id   TEXT NOT NULL,      -- id de negócio (vem do payload externo)
            customer_id  TEXT NOT NULL,      -- quem comprou
            amount       REAL NOT NULL,      -- valor (REAL = ponto flutuante no SQLite)
            created_at   TEXT NOT NULL       -- timestamp ISO 8601 em UTC
        );

        -- 'financial_entries' = lançamentos financeiros / contábeis.
        -- É o segundo passo: o reflexo contábil do pedido.
        -- Em produção real, seria uma chamada a um ERP, a uma API
        -- de banco, ou um INSERT numa tabela própria como aqui.
        CREATE TABLE IF NOT EXISTS financial_entries (
            entry_id     TEXT PRIMARY KEY,   -- prefixo 'fin_'
            order_id     TEXT NOT NULL,      -- liga ao pedido que originou
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        -- 'payments_processed' = "pagamentos já processados".
        -- A tabela que faz a idempotência funcionar.
        -- Se um payment_id já está aqui, NÃO processamos de novo;
        -- devolvemos o resultado armazenado.
        CREATE TABLE IF NOT EXISTS payments_processed (
            payment_id          TEXT PRIMARY KEY,  -- chave de idempotência
            order_id            TEXT NOT NULL,
            financial_entry_id  TEXT,
            created_at          TEXT NOT NULL
        );

        -- 'executions' = uma linha por TENTATIVA de processar.
        -- Se o cliente reenvia 3 vezes o mesmo pagamento, são 3 linhas
        -- aqui (3 execution_ids), mas só 1 pedido em 'orders'.
        CREATE TABLE IF NOT EXISTS executions (
            execution_id    TEXT PRIMARY KEY,   -- prefixo 'exec_'
            correlation_id  TEXT NOT NULL,      -- a jornada de negócio inteira
            payment_id      TEXT NOT NULL,
            status          TEXT NOT NULL,      -- PENDING / RUNNING / SUCCESS / FAILED
            step            TEXT,               -- em qual passo está (debug)
            error_message   TEXT,               -- se falhou, por quê
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def now_iso():
    """Timestamp em UTC, formato ISO 8601 ('2026-05-20T18:30:00+00:00').
    SEMPRE armazene timestamps em UTC. Conversão pra fuso local
    é problema da camada de apresentação."""
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix):
    """Gera id aleatório com prefixo, ex.: 'ord_a3f9b2c1'.
    uuid4 dá ~122 bits de aleatoriedade — colisão é matematicamente
    improvável. Pegamos só 8 chars pra ficar legível em log."""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def update_execution(conn, execution_id, status, step=None, error_message=None):
    """Atualiza o registro de execução (status, step, mensagem de erro)."""
    conn.execute(
        "UPDATE executions "
        "SET status = ?, step = ?, error_message = ?, updated_at = ? "
        "WHERE execution_id = ?",
        (status, step, error_message, now_iso(), execution_id)
    )
    conn.commit()


@app.get("/health")
def health():
    return jsonify({"status": "ok", "port": APP_PORT}), 200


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

    execution_id   = new_id("exec")
    correlation_id = payload.get("correlation_id") or new_id("corr")

    conn = get_db()

    # Cria execução em PENDING (aceitei, ainda não comecei).
    conn.execute(
        "INSERT INTO executions "
        "(execution_id, correlation_id, payment_id, status, step, created_at, updated_at) "
        "VALUES (?, ?, ?, 'PENDING', NULL, ?, ?)",
        (execution_id, correlation_id, payment_id, now_iso(), now_iso())
    )
    conn.commit()

    # Verifica idempotência (caminho rápido: já processei esse payment_id?)
    existing = conn.execute(
        "SELECT order_id, financial_entry_id "
        "FROM payments_processed WHERE payment_id = ?",
        (payment_id,)
    ).fetchone()

    if existing:
        update_execution(conn, execution_id,
                         status="SUCCESS", step="idempotent_replay")
        conn.close()
        print(f"[{execution_id}] replay de {payment_id} -> {existing['order_id']}")
        return jsonify({
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "order_id": existing["order_id"],
            "financial_entry_id": existing["financial_entry_id"],
            "idempotent_replay": True,
            "status": "SUCCESS"
        }), 200

    update_execution(conn, execution_id, status="RUNNING", step="start")

    try:
        # ===== PASSO 1: criar pedido =====
        update_execution(conn, execution_id,
                         status="RUNNING", step="create_order")
        order_id = new_id("ord")
        conn.execute(
            "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (order_id, payment_id, customer_id, amount, now_iso())
        )
        conn.commit()    # ATENÇÃO: já commitou o pedido. Não tem volta.

        # ===== A FALHA SIMULADA MORA AQUI =====
        # Se o payload trouxer "fail_after_order": true, a gente explode
        # de propósito. O try/except lá embaixo captura e devolve 500.
        # MAS o INSERT em 'orders' já foi commitado dois passos atrás.
        # É exatamente o tipo de inconsistência que produção odeia.
        if payload.get("fail_after_order"):
            raise RuntimeError("falha simulada após criar pedido")

        # ===== PASSO 2: criar lançamento financeiro =====
        update_execution(conn, execution_id,
                         status="RUNNING", step="create_financial_entry")
        entry_id = new_id("fin")
        conn.execute(
            "INSERT INTO financial_entries (entry_id, order_id, amount, created_at) "
            "VALUES (?, ?, ?, ?)",
            (entry_id, order_id, amount, now_iso())
        )
        conn.commit()

        # ===== PASSO 3: marcar como processado (fecha a idempotência) =====
        update_execution(conn, execution_id,
                         status="RUNNING", step="mark_processed")
        conn.execute(
            "INSERT INTO payments_processed (payment_id, order_id, financial_entry_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (payment_id, order_id, entry_id, now_iso())
        )
        conn.commit()

        update_execution(conn, execution_id, status="SUCCESS", step="done")
        conn.close()
        print(f"[{execution_id}] SUCCESS: {payment_id} -> {order_id} + {entry_id}")
        return jsonify({
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "order_id": order_id,
            "financial_entry_id": entry_id,
            "idempotent_replay": False,
            "status": "SUCCESS"
        }), 201

    except Exception as e:
        # Capturou a exceção. Marca a execução como FAILED.
        # NOTA: NÃO faz rollback. O que já foi commitado, ficou.
        # No Bloco 6 isso muda.
        update_execution(conn, execution_id,
                         status="FAILED", error_message=str(e))
        conn.close()
        print(f"[{execution_id}] FAILED: {e}")
        return jsonify({
            "execution_id": execution_id,
            "correlation_id": correlation_id,
            "status": "FAILED",
            "error": str(e)
        }), 500


@app.get("/executions/<execution_id>")
def get_execution(execution_id):
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM executions WHERE execution_id = ?",
        (execution_id,)
    ).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "not found"}), 404
    return jsonify(dict(row)), 200


if __name__ == "__main__":
    init_db()
    print(f"[startup] subindo em http://{APP_HOST}:{APP_PORT}")
    app.run(host=APP_HOST, port=APP_PORT, debug=True)