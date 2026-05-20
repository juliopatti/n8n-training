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
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    # executescript permite múltiplos comandos numa só chamada.
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,   -- nosso id técnico (gerado por nós)
            payment_id   TEXT NOT NULL,      -- id de negócio (vem do payload)
            customer_id  TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        );

        -- A MÁGICA DO BLOCO 3 MORA AQUI.
        -- payment_id como PRIMARY KEY = garantia ESTRUTURAL do banco.
        -- Não pode haver duas linhas com o mesmo payment_id.
        -- Mesmo que nosso código tente, o SQLite recusa (vamos usar isso
        -- como rede de segurança no Bloco 7).
        CREATE TABLE IF NOT EXISTS payments_processed (
            payment_id   TEXT PRIMARY KEY,
            order_id     TEXT NOT NULL,
            created_at   TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def now_iso():
    """
    Timestamp em UTC, formato ISO 8601.
    Regra de ouro: SEMPRE armazene timestamps em UTC.
    Conversão pra fuso local é problema da camada de apresentação.
    """
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix):
    """
    Gera id como 'ord_a3f9b2c1'.
    uuid4 é aleatório (~122 bits) — colisão praticamente impossível.
    Pegamos só os primeiros 8 chars do hex pra ficar legível no log.
    Em produção, pode usar o uuid completo.
    """
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


@app.get("/health")
def health():
    return jsonify({"status": "ok", "port": APP_PORT}), 200


@app.post("/webhook")
def webhook():
    # request.get_json() faz parse do corpo da requisição como JSON.
    # silent=True devolve None em vez de levantar exceção se o JSON for
    # inválido. É mais elegante que envolver em try/except.
    payload = request.get_json(silent=True)
    if not payload:
        return jsonify({"error": "missing JSON"}), 400

    payment_id  = payload.get("payment_id")
    customer_id = payload.get("customer_id")
    amount      = payload.get("amount")

    if not payment_id:
        return jsonify({"error": "missing payment_id"}), 400

    conn = get_db()

    # ===== PASSO 1: VERIFICAR SE JÁ FOI PROCESSADO =====
    # fetchone() retorna a primeira linha ou None.
    # Atenção à tupla com 1 elemento: (payment_id,) — a vírgula é
    # OBRIGATÓRIA. Sem ela, vira string, não tupla.
    existing = conn.execute(
        "SELECT order_id FROM payments_processed WHERE payment_id = ?",
        (payment_id,)
    ).fetchone()

    if existing:
        # Já processamos. Devolvemos o order_id antigo.
        # idempotent_replay=True ajuda o cliente entender o que
        # aconteceu — útil em logs/dashboards.
        conn.close()
        print(f"[webhook] replay de {payment_id} -> {existing['order_id']}")
        return jsonify({
            "order_id": existing["order_id"],
            "payment_id": payment_id,
            "idempotent_replay": True
        }), 200

    # ===== PASSO 2: PAGAMENTO NOVO. CRIA PEDIDO. =====
    order_id = new_id("ord")
    conn.execute(
        "INSERT INTO orders (order_id, payment_id, customer_id, amount, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (order_id, payment_id, customer_id, amount, now_iso())
    )

    # ===== PASSO 3: MARCA O PAGAMENTO COMO PROCESSADO =====
    # Os dois INSERTs compartilham um único commit no final.
    # Isso já é uma mini-transação atômica: se um deles falhar antes
    # do commit, nenhum vale (vamos explorar isso a fundo no Bloco 6).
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
    }), 201   # 201 Created — convenção HTTP pra "criei algo novo"


if __name__ == "__main__":
    init_db()
    print(f"[startup] subindo em http://{APP_HOST}:{APP_PORT}")
    app.run(host=APP_HOST, port=APP_PORT, debug=True)