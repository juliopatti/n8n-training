import os
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import Flask, request, jsonify
from dotenv import load_dotenv

load_dotenv()

APP_PORT = int(os.environ.get("APP_PORT", 8000))
APP_HOST = os.environ.get("APP_HOST", "127.0.0.1")
# DB_PATH vem do .env. Default: lab.db no diretório atual.
DB_PATH  = os.environ.get("DB_PATH", "lab.db")

app = Flask(__name__)


def get_db():
    """
    Abre uma conexão com o arquivo SQLite e devolve.

    row_factory = sqlite3.Row faz com que cada linha de resultado se
    comporte como um dicionário: row["coluna"] em vez de row[0].
    Sem isso, você acessa por índice numérico, o que é horrível de ler.

    Lembre-se: SQLite é um arquivo. A "conexão" é uma referência a esse
    arquivo. Cada chamada de get_db() abre uma conexão NOVA. Não é caro
    pra SQLite, mas em outros bancos (Postgres) você usa pool.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """
    Cria as tabelas se ainda não existem.

    'CREATE TABLE IF NOT EXISTS' é idempotente — pode rodar 100 vezes sem
    quebrar. (Não confundir com a idempotência da Lição 3, que é um
    conceito de negócio. Aqui é só a semântica do SQL.)
    """
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id     TEXT PRIMARY KEY,   -- nosso id técnico (gerado por nós)
            payment_id   TEXT NOT NULL,      -- id de negócio (vem do payload)
            customer_id  TEXT NOT NULL,
            amount       REAL NOT NULL,
            created_at   TEXT NOT NULL
        )
    """)
    conn.commit()   # toda escrita no SQLite só vale depois do commit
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

    # >>> VERSÃO ERRADA <
    # Cria pedido sem verificar se esse payment_id já chegou antes.
    # Vamos consertar no Bloco 3.
    order_id = new_id("ord")
    conn = get_db()

    # Os '?' são placeholders. Eles fazem o driver tratar cada valor como
    # DADO PURO, nunca como código SQL.
    #
    # NUNCA, jamais, em hipótese alguma, concatene strings de SQL com
    # dado externo (ex.: f"INSERT ... VALUES ('{payment_id}')"). Isso é
    # SQL injection esperando pra acontecer. Se alguém mandar
    # payment_id = "'); DROP TABLE orders; --", você perde a tabela.
    # Com placeholders, isso vira só uma string esquisita armazenada.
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
    init_db()   # garante que as tabelas existem antes de aceitar requisições
    print(f"[startup] subindo em http://{APP_HOST}:{APP_PORT}")
    app.run(host=APP_HOST, port=APP_PORT, debug=True)