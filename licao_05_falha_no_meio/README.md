# Lição 5 — Falha no meio do processamento

## Objetivo

**Provocar** uma falha entre os passos do processamento e observar o estado inconsistente que sobra no banco. Esta lição é "de propósito ruim" — o objetivo é ver o problema, não corrigi-lo (isso é Lição 6).

## O que muda em relação à Lição 4

Apenas 2 linhas adicionadas, entre o passo 1 (criar pedido) e o passo 2 (criar lançamento financeiro):

```python
if payload.get("fail_after_order"):
    raise RuntimeError("falha simulada após criar pedido")
```

Quando o payload trouxer `"fail_after_order": true`, o servidor levanta uma exceção logo depois de criar o pedido. O `try/except` captura, marca a execução como FAILED, e o servidor devolve 500. Mas o **pedido já está commitado**.

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Como testar

**Caso de controle (sem falha):**
```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_ok","customer_id":"cus_001","amount":100.0}'
```

Resultado: 201 SUCCESS. Tudo normal.

**Provocar a falha:**
```bash
curl -i -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_fail","customer_id":"cus_002","amount":200.0,"fail_after_order":true}'
```

(O `-i` mostra o status HTTP da resposta.)

Resultado: **500 FAILED** com `"error":"falha simulada após criar pedido"`.

**Inspecione a bagunça:**
```bash
sqlite3 -header -column lab.db "SELECT execution_id, payment_id, status, step FROM executions;"
sqlite3 -header -column lab.db "SELECT * FROM orders;"
sqlite3 -header -column lab.db "SELECT * FROM financial_entries;"
sqlite3 -header -column lab.db "SELECT * FROM payments_processed;"
```

O que você vai ver:
- `executions`: `pay_fail` em **FAILED** com `step="create_order"`.
- `orders`: **DOIS pedidos** — `pay_ok` E `pay_fail`. **O pedido órfão de `pay_fail` está lá**.
- `financial_entries`: só `pay_ok`. Nada para `pay_fail`.
- `payments_processed`: só `pay_ok`. Nada para `pay_fail`.

## A reviravolta — retentar agora duplica

Mande o mesmo pagamento sem a flag (simulando retry do cliente):

```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_fail","customer_id":"cus_002","amount":200.0}'
```

Resultado: SUCCESS com **`order_id` NOVO** (diferente do órfão).

```bash
sqlite3 -header -column lab.db "SELECT * FROM orders WHERE payment_id='pay_fail';"
```

**Dois pedidos para `pay_fail`**. A idempotência da Lição 3 não te salvou — porque ela só protege depois que `payments_processed` é escrito. Como a falha aconteceu antes, esse registro nunca existiu.

## O que aprender

- **Falha parcial** é o caso comum em sistemas distribuídos, não a exceção.
- **Estado inconsistente**: pedido sem lançamento financeiro = produto entregue sem registro contábil. Pesadelo de produção.
- **Idempotência sozinha não basta**. Precisa de transação atômica (Lição 6) para o caso de cair no meio.
- O **`step` em `executions`** é a pista: "essa execução parou em `create_order`". Em sistemas avançados, dá para retentar continuando de onde parou — mas o caminho mais limpo é fazer tudo atômico, que é a Lição 6.
- **500 é o sinal correto para retry** (vs 400, que pede o cliente consertar o payload).

## Próxima lição

`licao_06_retry_seguro` — transação atômica + endpoint `/retry` para resolver tudo isso.
