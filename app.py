"""
Laboratório de Pagamento Fake — versão final.

Arquitetura:
  - Banco de NEGÓCIO (lab.db): orders, financial_entries, payments_processed.
    Transações atômicas acontecem aqui.
  - Banco de OBSERVABILIDADE (lab_ops.db): executions.
    Status sobrevive ao rollback do banco de negócio.

Segurança:
  - Endpoints /webhook e /retry exigem header
    'Authorization: Bearer <token>'.
  - Token vem do .env (variável WEBHOOK_TOKEN).
  - Sem token correto: 401. App nem sobe se WEBHOOK_TOKEN não estiver
    configurado.

Resiliência:
  - Idempotência por payment_id (PRIMARY KEY em payments_processed).
  - Transação atômica: 1 commit no final, rollback no erro.
  - IntegrityError tratado como replay idempotente (race condition).
  - Endpoint /retry/<execution_id> pra retentar falhas.
  - SQLite em WAL mode pra concorrência saudável.

Endpoints:
  GET  /health                       — liveness
  POST /webhook                      — recebe pagamento
  POST /retry/<execution_id>         — retenta execução
  GET  /executions/<execution_id>    — consulta status
"""
import os
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import Flask, request, jsonify
from dotenv import load_dotenv

# Carrega o .env. Se a variável já estiver no ambiente do SO, ela vence
# (útil em produção, onde a config vem do cofre, não do arquivo).
load_dotenv()

APP_PORT      = int(os.environ.get("APP_PORT", 8000))
APP_HOST      = os.environ.get("APP_HOST", "127.0.0.1")
DB_PATH       = os.environ.get("DB_PATH", "lab.db")
DB_OPS_PATH   = os.environ.get("DB_OPS_PATH", "lab_ops.db")
WEBHOOK_TOKEN = os.environ.get("WEBHOOK_TOKEN")

# Falha rápido: melhor não subir do que subir mal configurado.
# 'change-me' é o placeholder do .env.example — se ainda está lá,
# significa que o operador esqueceu de trocar.
if not WEBHOOK_TOKEN or WEBHOOK_TOKEN == "change-me":
    raise RuntimeError(
        "WEBHOOK_TOKEN não definido (ou ainda é 'change-me'). "
        "Edite o .env e defina um token aleatório."
    )

app = Flask(__name__)


# =====================================================================
# Conexões
# =====================================================================

def get_db():
    """
    Conexão com o banco de NEGÓCIO.
    timeout=30: espera até 30s por um lock antes de desistir.
    row_factory=Row: linhas se comportam como dicionário.
    """
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def get_ops_db():
    """
    Conexão com o banco de OBSERVABILIDADE.
    Arquivo separado = lock independente = nunca compete com o banco
    de negócio durante uma transação atômica.
    """
    conn = sqlite3.connect(DB_OPS_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


# =====================================================================
# Inicialização do schema
# =====================================================================

def init_db():
    """
    Cria tabelas e liga WAL nos dois bancos.

    PRAGMA journal_mode=WAL: Write-Ahead Logging. Em vez de bloquear
    o banco inteiro durante escrita, usa um arquivo de log paralelo.
    Permite mais concorrência. É config persistente do arquivo.

    PRAGMA busy_timeout=30000: espera 30 segundos por lock.
    """
    # ------- Banco de negócio -------
    conn = get_db()
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript("""
        -- pedidos: o registro mestre do negócio.
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,   -- id técnico, 'ord_xxxxxxxx'
            payment_id   TEXT NOT NULL,      -- id de negócio (do payload)
            customer_id  TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        -- lançamentos contábeis: o reflexo financeiro do pedido.
        CREATE TABLE IF NOT EXISTS financial_entries (
            entry_id     TEXT PRIMARY KEY,   -- 'fin_xxxxxxxx'
            order_id     TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        -- chave de idempotência: payment_id como PRIMARY KEY garante
        -- que o banco refuta duplicação, independente do código.
        CREATE TABLE IF NOT EXISTS payments_processed (
            payment_id          TEXT PRIMARY KEY,
            order_id            TEXT NOT NULL,
            financial_entry_id  TEXT,
            created_at          TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()

    # ------- Banco de observabilidade -------
    ops = get_ops_db()
    ops.execute("PRAGMA journal_mode=WAL")
    ops.execute("PRAGMA busy_timeout=30000")
    ops.executescript("""
        -- uma linha por TENTATIVA de processar.
        -- step granular reflete em tempo real onde a execução está.
        CREATE TABLE IF NOT EXISTS executions (
            execution_id    TEXT PRIMARY KEY,   -- 'exec_xxxxxxxx'
            correlation_id  TEXT NOT NULL,      -- jornada de negócio
            payment_id      TEXT NOT NULL,
            status          TEXT NOT NULL,      -- PENDING/RUNNING/SUCCESS/FAILED
            step            TEXT,
            error_message   TEXT,
            created_at      TEXT NOT NULL,
            updated_at      TEXT NOT NULL
        );
    """)
    ops.commit()
    ops.close()


# =====================================================================
# Helpers
# =====================================================================

def now_iso():
    """Timestamp UTC em ISO 8601 ('2026-05-20T18:30:00+00:00').
    SEMPRE armazene em UTC; conversão é problema da apresentação."""
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix):
    """Gera id aleatório, ex: 'ord_a3f9b2c1'.
    uuid4 dá colisão praticamente impossível."""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def update_execution(execution_id, status, step=None, error_message=None):
    """
    Atualiza status da execução no banco de OBSERVABILIDADE.
    Pode ser chamado a qualquer momento — banco separado, sem
    risco de competir com a transação de negócio.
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


# =====================================================================
# Autenticação
# =====================================================================

def check_auth():
    """
    Valida header 'Authorization: Bearer <token>'.
    Retorna None se autorizado, ou (response, status) pra devolver.
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return jsonify({"error": "missing Authorization header"}), 401
    # auth[7:] pula os 7 chars de "Bearer "
    token = auth[7:]
    if token != WEBHOOK_TOKEN:
        return jsonify({"error": "invalid token"}), 401
    return None


# =====================================================================
# Núcleo do processamento
# =====================================================================

def process_payment(execution_id, correlation_id, payload, fail_after_order=False):
    """
    Processa o pagamento em transação atômica.

    Fluxo:
      1. Checa idempotência (caminho rápido).
      2. Abre transação de negócio (3 INSERTs, 1 commit).
      3. Em qualquer erro: rollback (apaga rascunho do negócio),
         e atualiza execution com FAILED em conexão separada.
      4. IntegrityError especificamente vira replay idempotente
         (race loser).

    Retorna (http_status_code, body_dict).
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

    update_execution(execution_id, status="RUNNING", step="start")

    try:
        # ===== TRANSAÇÃO ATÔMICA: 3 INSERTs, 1 commit no final =====

        update_execution(execution_id, status="RUNNING", step="create_order")
        order_id = new_id("ord")
        conn.execute(
            "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (order_id, payment_id, customer_id, amount, now_iso())
        )

        # Falha simulada (útil pra testar retry).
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

    # ORDEM CRÍTICA: IntegrityError ANTES de Exception genérico.
    # IntegrityError é subclasse de Exception; se a ordem invertesse,
    # Exception engoliria tudo.
    except sqlite3.IntegrityError as e:
        # Race condition: outra thread venceu a corrida.
        # Rollback desfaz nosso rascunho; consulta o que a vencedora
        # gravou e devolve como replay idempotente (race loser).
        conn.rollback()
        conn.close()

        aux = get_db()
        existing = aux.execute(
            "SELECT order_id, financial_entry_id "
            "FROM payments_processed WHERE payment_id = ?",
            (payment_id,)
        ).fetchone()
        aux.close()

        if existing:
            update_execution(execution_id,
                             status="SUCCESS", step="idempotent_race_loser")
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

        # Improvável: violação de constraint mas o registro não está lá.
        update_execution(execution_id,
                         status="FAILED", error_message=f"integrity error: {e}")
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


# =====================================================================
# Endpoints
# =====================================================================

@app.get("/health")
def health():
    """Liveness probe. Aberto (sem auth) — convenção comum."""
    return jsonify({"status": "ok", "port": APP_PORT}), 200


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
    # correlation_id vem do cliente (n8n) ou geramos um.
    # Mesma jornada → mesmo correlation_id em todas as tentativas.
    correlation_id = payload.get("correlation_id") or new_id("corr")

    # Cria execução em PENDING.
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
    Retenta uma execução que falhou.
    Cria execução NOVA, mantém correlation_id original.
    Cliente reenvia customer_id/amount no body.
    """
    auth_error = check_auth()
    if auth_error:
        return auth_error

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
    payload["payment_id"] = row["payment_id"]   # força mesmo payment_id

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

    # No retry NÃO passamos fail_after_order — se a falha era simulada,
    # iria entrar em loop. Em produção real, retry assume que a falha
    # foi transitória.
    status_code, body = process_payment(
        new_exec_id, row["correlation_id"], payload, fail_after_order=False
    )
    body["retried_from"] = execution_id
    return jsonify(body), status_code


@app.get("/executions/<execution_id>")
def get_execution(execution_id):
    """Consulta status de uma execução. Aberto (sem auth)."""
    ops = get_ops_db()
    row = ops.execute(
        "SELECT * FROM executions WHERE execution_id = ?",
        (execution_id,)
    ).fetchone()
    ops.close()
    if not row:
        return jsonify({"error": "not found"}), 404
    return jsonify(dict(row)), 200


# =====================================================================
# Entrada
# =====================================================================

if __name__ == "__main__":
    init_db()
    print(f"[startup] subindo em http://{APP_HOST}:{APP_PORT}")
    print(f"[startup] banco de negócio: {DB_PATH}")
    print(f"[startup] banco de observabilidade: {DB_OPS_PATH}")
    app.run(host=APP_HOST, port=APP_PORT, debug=True)