"""
Script para disparar N requisições paralelas com o mesmo payment_id.
Esta versão envia o bearer token (lê do .env via python-dotenv).

Uso:
    python concurrent_test.py                  # 10 req com payment_id="pay_race"
    python concurrent_test.py pay_foo 20       # 20 req com payment_id="pay_foo"
"""
import concurrent.futures
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()

URL = f"http://localhost:{os.environ.get('APP_PORT', 8000)}/webhook"
TOKEN = os.environ.get("WEBHOOK_TOKEN")

if not TOKEN:
    print("WEBHOOK_TOKEN não definido. Copie .env.example para .env primeiro.")
    sys.exit(1)

PAYMENT_ID = sys.argv[1] if len(sys.argv) > 1 else "pay_race"
NUM_REQUESTS = int(sys.argv[2]) if len(sys.argv) > 2 else 10

payload = {
    "payment_id": PAYMENT_ID,
    "customer_id": "cus_race",
    "amount": 99.0
}
headers = {"Authorization": f"Bearer {TOKEN}"}


def send():
    try:
        r = requests.post(URL, json=payload, headers=headers, timeout=5)
        return r.status_code, r.json()
    except Exception as e:
        return None, str(e)


with concurrent.futures.ThreadPoolExecutor(max_workers=NUM_REQUESTS) as pool:
    futures = [pool.submit(send) for _ in range(NUM_REQUESTS)]
    results = [f.result() for f in futures]

print(f"\n=== {NUM_REQUESTS} requisições paralelas com payment_id={PAYMENT_ID} ===\n")
order_ids = set()
for i, (status, body) in enumerate(results):
    if isinstance(body, dict):
        order_id = body.get("order_id", "—")
        replay = body.get("idempotent_replay", False)
        race = body.get("race_loser", False)
        tag = "RACE_LOSER" if race else ("REPLAY" if replay else "CREATED")
        order_ids.add(order_id)
        print(f"[{i:02}] HTTP {status} | {tag:11} | order={order_id}")
    else:
        print(f"[{i:02}] ERROR: {body}")

print(f"\n>>> order_ids distintos: {len(order_ids)} -> {order_ids}")
