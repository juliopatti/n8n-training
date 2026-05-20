"""
Script para disparar N requisições paralelas com o mesmo payment_id
e ver a race condition / race loser em ação.

Uso:
    python concurrent_test.py                  # 10 req com payment_id="pay_race"
    python concurrent_test.py pay_foo          # 10 req com payment_id="pay_foo"
    python concurrent_test.py pay_foo 20       # 20 req com payment_id="pay_foo"
"""
import concurrent.futures
import sys

import requests

URL = "http://localhost:8000/webhook"
PAYMENT_ID = sys.argv[1] if len(sys.argv) > 1 else "pay_race"
NUM_REQUESTS = int(sys.argv[2]) if len(sys.argv) > 2 else 10

payload = {
    "payment_id": PAYMENT_ID,
    "customer_id": "cus_race",
    "amount": 99.0
}


def send():
    try:
        r = requests.post(URL, json=payload, timeout=5)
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
