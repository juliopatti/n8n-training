import os
from flask import Flask, jsonify
from dotenv import load_dotenv

# Lê o .env e injeta as chaves em os.environ.
# Se o .env não existir, load_dotenv() não levanta erro — só não carrega nada.
load_dotenv()

# Lê do ambiente com default. int() é importante: env vars são sempre strings.
APP_PORT = int(os.environ.get("APP_PORT", 8000))
APP_HOST = os.environ.get("APP_HOST", "127.0.0.1")

app = Flask(__name__)


@app.get("/health")
def health():
    # Endpoint bobo de "estou vivo" — útil pra confirmar que tudo subiu.
    # Devolve a porta que lemos do .env pra provar que load_dotenv funcionou.
    return jsonify({"status": "ok", "port": APP_PORT}), 200


if __name__ == "__main__":
    print(f"[startup] subindo em http://{APP_HOST}:{APP_PORT}")
    app.run(host=APP_HOST, port=APP_PORT, debug=True)