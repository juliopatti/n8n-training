# Lição 8 — Logs estruturados

## Objetivo

Sair dos `print()` improvisados e construir **rastreabilidade real** — uma tabela `logs` com campos pesquisáveis (passo, status, duração, evidência) e um endpoint para consultar.

## O que muda em relação à Lição 7

- Nova tabela **`logs`** com `log_id` auto-incrementado, `execution_id`, `correlation_id`, `payment_id`, `step`, `status`, `duration_ms`, `message`, `evidence_json`.
- Nova classe **`Logger`** com:
  - `logger.event(step, status, ...)` — log avulso de evento.
  - `with logger.step(name, evidence):` — **context manager** que mede duração e loga START + SUCCESS/FAILED automaticamente.
- Cada passo do processamento agora roda dentro de `with logger.step("create_order"): ...`.
- Novo endpoint **`GET /logs`** com filtros via query string (`execution_id`, `correlation_id`, `payment_id`, `status`, `limit`).
- `Logger` usa conexão própria (mesmo padrão de `update_execution`): logs sobrevivem ao rollback.

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Como testar

**1. Pagamento normal:**
```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_log_ok","customer_id":"cus_001","amount":100.0,"correlation_id":"corr_demo"}'
```

No terminal do servidor você vê logs detalhados:
```
[exec_xxxx] received: INFO | evidence={'payment_id': 'pay_log_ok', ...}
[exec_xxxx] create_order: START | evidence={'customer_id': 'cus_001', 'amount': 100.0}
[exec_xxxx] create_order: SUCCESS | 2ms
[exec_xxxx] create_financial_entry: START | evidence={'order_id': 'ord_xxxx', ...}
[exec_xxxx] create_financial_entry: SUCCESS | 1ms
[exec_xxxx] mark_processed: START | ...
[exec_xxxx] mark_processed: SUCCESS | 1ms
[exec_xxxx] done: SUCCESS | evidence={...}
```

**2. Pagamento com falha:**
```bash
curl -i -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_log_fail","amount":50,"customer_id":"cus_002","fail_after_order":true}'
```

**3. Consultar logs por filtros:**
```bash
# por payment_id
curl "http://localhost:8000/logs?payment_id=pay_log_ok"

# por correlation_id (jornada de negócio inteira)
curl "http://localhost:8000/logs?correlation_id=corr_demo"

# só falhas
curl "http://localhost:8000/logs?status=FAILED"
```

**4. Análise SQL direta:**
```bash
# tempo médio de cada passo
sqlite3 -header -column lab.db \
  "SELECT step, AVG(duration_ms) as avg_ms, COUNT(*) as runs
   FROM logs WHERE status='SUCCESS' AND duration_ms IS NOT NULL
   GROUP BY step;"

# linha do tempo de um pagamento
sqlite3 -header -column lab.db \
  "SELECT created_at, step, status, duration_ms, message
   FROM logs WHERE payment_id='pay_log_fail' ORDER BY log_id;"
```

**5. Teste de concorrência com logs:**
```bash
python concurrent_test.py pay_log_race 10
sqlite3 -header -column lab.db \
  "SELECT execution_id, step, status FROM logs WHERE payment_id='pay_log_race' ORDER BY log_id;"
```

## O que aprender

- **Log estruturado** = campos definidos por entrada, não texto livre. Permite filtros e análise SQL.
- **`evidence_json`** transforma "falhou" em "falhou ao criar order para customer_id=cus_002 amount=50". Diferença entre log decente e log inútil.
- **Context manager** (`with`) garante setup/teardown automático — aqui mede tempo na entrada e saída do bloco, mesmo se der erro.
- **`execution_id`** agrupa logs de uma tentativa; **`correlation_id`** agrupa logs de uma jornada de negócio.
- **Conexão separada** para logs (mesmo padrão de status) — sobrevive a rollback da transação.
- Em produção: Loki, Datadog, Splunk fazem isso; aqui fizemos a versão "à mão" para entender o conceito.

## Próxima lição

`licao_09_secrets_e_n8n` — `.env`, bearer token, Docker, n8n. O fechamento.
