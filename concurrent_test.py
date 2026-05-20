"""
Dispara N requisições paralelas com o MESMO payment_id pra provocar
race condition. Lê o token do .env.

Em código bem feito, todas devolvem o mesmo order_id, mas com tags:
  - CREATED    = essa requisição venceu e criou (HTTP 201)
  - REPLAY     = chegou depois, achou no SELECT inicial (HTTP 200)
  - RACE_LOSER = perdeu no INSERT, tratada como replay (HTTP 200)

Uso:
    python concurrent_test.py                  # 10 req, "pay_race"
    python concurrent_test.py pay_foo          # 10 req, "pay_foo"
    python concurrent_test.py pay_foo 20       # 20 req, "pay_foo"
"""
import concurrent.futures
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()

URL   = f"http://localhost:{os.environ.get('APP_PORT', 8000)}/webhook"
TOKEN = os.environ.get("WEBHOOK_TOKEN")
if not TOKEN:
    print("WEBHOOK_TOKEN não definido no .env")
    sys.exit(1)

PAYMENT_ID   = sys.argv[1] if len(sys.argv) > 1 else "pay_race"
NUM_REQUESTS = int(sys.argv[2]) if len(sys.argv) > 2 else 10

payload = {"payment_id": PAYMENT_ID, "customer_id": "cus_race", "amount": 99.0}
headers = {"Authorization": f"Bearer {TOKEN}"}


def send():
    try:
        r = requests.post(URL, json=payload, headers=headers, timeout=10)
        return r.status_code, r.json()
    except Exception as e:
        return None, str(e)


# ThreadPoolExecutor roda N funções em paralelo. max_workers=N faz
# todas começarem ao mesmo tempo — exatamente o que provoca a corrida.
with concurrent.futures.ThreadPoolExecutor(max_workers=NUM_REQUESTS) as pool:
    futures = [pool.submit(send) for _ in range(NUM_REQUESTS)]
    results = [f.result() for f in futures]

print(f"\n=== {NUM_REQUESTS} req paralelas com payment_id={PAYMENT_ID} ===\n")
order_ids = set()
for i, (status, body) in enumerate(results):
    if isinstance(body, dict):
        order_id   = body.get("order_id", "—")
        replay     = body.get("idempotent_replay", False)
        race_loser = body.get("race_loser", False)
        tag = "RACE_LOSER" if race_loser else ("REPLAY" if replay else "CREATED")
        order_ids.add(order_id)
        print(f"[{i:02}] HTTP {status} | {tag:11} | order={order_id}")
    else:
        print(f"[{i:02}] ERRO: {body}")

print(f"\n>>> order_ids distintos: {len(order_ids)} -> {order_ids}")