# Lição 6 — Retry seguro

## Objetivo

Resolver o estado inconsistente da Lição 5 com **duas correções combinadas**:
1. **Transação atômica** — UM commit no final; rollback no erro. Nada de pedido órfão.
2. **Endpoint `POST /retry/<execution_id>`** — recomeçar uma execução falhada de forma controlada.

## O que muda em relação à Lição 5

- **Removidos os `conn.commit()` intermediários**. Apenas um commit no final, depois dos 3 INSERTs.
- **`conn.rollback()`** explícito no `except`.
- **`update_execution()` agora usa conexão própria** (`get_db()` separado). Por quê? Para que o status FAILED seja gravado **mesmo após rollback** da transação principal. Dados de negócio são atômicos; dados de observabilidade precisam sobreviver ao rollback.
- **Função `process_payment()`** extraída — reusada pelo `/webhook` e pelo `/retry`.
- **Endpoint `POST /retry/<execution_id>`** que cria uma nova execução com `step="retry_of:<id_antigo>"`.

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Como testar

**Teste 1 — sucesso normal:**
```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_ok","customer_id":"cus_001","amount":100.0}'
```

**Teste 2 — falha SEM pedido órfão:**
```bash
curl -i -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_retry","customer_id":"cus_002","amount":200.0,"fail_after_order":true}'
```

Resultado: 500 FAILED. **Anote o `execution_id`.**

Confira que **não tem pedido órfão**:
```bash
sqlite3 -header -column lab.db "SELECT * FROM orders WHERE payment_id='pay_retry';"
```

Resultado esperado: **zero linhas**. O rollback desfez o INSERT.

```bash
sqlite3 -header -column lab.db "SELECT execution_id, payment_id, status, step FROM executions;"
```

A execução de `pay_retry` está em **FAILED** — status sobreviveu porque foi gravado em conexão separada.

**Teste 3 — retry da execução falhada:**
```bash
curl -X POST http://localhost:8000/retry/exec_xxxxxxxx \
  -H "Content-Type: application/json" \
  -d '{"customer_id":"cus_002","amount":200.0}'
```

(Substitua `exec_xxxxxxxx` pelo ID que você anotou.)

Resultado: 201 SUCCESS com `"retried_from":"exec_xxxxxxxx"`. Único pedido criado para `pay_retry`.

**Teste 4 — retry idempotente (segurança):**

Mande o mesmo retry de novo. Agora retorna SUCCESS com `idempotent_replay:true`. A idempotência da Lição 3 entra em ação e impede duplicação.

**Teste 5 — tentar retentar algo que já deu certo:**
```bash
curl -X POST http://localhost:8000/retry/<id_do_pay_ok> \
  -H "Content-Type: application/json" \
  -d '{}'
```

Resultado: 200 com `"message":"execution already succeeded, nothing to retry"`.

## O que aprender

- **Transação atômica**: tudo ou nada. Entre BEGIN (implícito) e `commit()` (explícito) tudo é rascunho. `rollback()` desfaz.
- **Dois tipos de dado, duas conexões**:
  - Dados de **negócio** (pedido, lançamento, processado) — transação atômica.
  - Dados de **observabilidade** (status, logs) — conexão separada, sobrevive a rollback.
- **Retry seguro = transação atômica + idempotência**. Nenhum dos dois sozinho resolve.
- **Endpoint explícito de retry** é melhor que confiar no cliente reenviar o webhook — você ganha rastreabilidade (`retried_from`) e controle.
- Em sistemas reais com múltiplos bancos ou sistemas externos, transação atômica fica impossível. Aí entram patterns como **outbox** e **saga**.

## Próxima lição

`licao_07_concorrencia` — disparar várias requisições paralelas e descobrir como a constraint única salva o dia.
