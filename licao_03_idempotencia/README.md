# Lição 3 — Idempotência

## Objetivo

Garantir que o mesmo `payment_id` enviado N vezes resulta em **um único pedido**.

## O que muda em relação à Lição 2

- Nova tabela `payments_processed` com `payment_id` como `PRIMARY KEY`.
- Antes de criar o pedido, faz um `SELECT` para ver se já foi processado.
- Se já existe, devolve o `order_id` antigo com `idempotent_replay: true`.
- Senão, cria o pedido **E** marca como processado num único commit.

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Como testar

**Primeira chamada:**
```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_123","customer_id":"cus_001","amount":100.0}'
```

Resposta: `{"order_id":"ord_xxxxxxxx","payment_id":"pay_123","idempotent_replay":false}`.

**Segunda chamada (mesmo payload):**

Mesmo `order_id`, mas agora `"idempotent_replay":true`.

**Pagamento diferente:**
```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_456","customer_id":"cus_002","amount":50.0}'
```

Cria pedido novo (outro `order_id`, `idempotent_replay:false`).

**Verifique:**
```bash
sqlite3 -header -column lab.db "SELECT * FROM orders;"
sqlite3 -header -column lab.db "SELECT * FROM payments_processed;"
```

Mesmo que você tenha mandado o curl de `pay_123` 50 vezes, só existe **1 pedido** para ele.

## O que aprender

- **Idempotência** = repetir N vezes tem o mesmo efeito que repetir 1 vez. Analogia: botão do elevador.
- **Chave de idempotência**: o `payment_id` vem do payload. É responsabilidade do cliente fornecer.
- **`PRIMARY KEY` em `payments_processed.payment_id`** garante que não pode haver duplicatas (constraint estrutural).
- **Check-then-act**: SELECT antes do INSERT. Funciona, mas tem uma janela de corrida quando há concorrência — vamos resolver na Lição 7.

## Limitação conhecida

Se duas requisições com o mesmo `payment_id` chegam **ao mesmo tempo**, ambas podem fazer o SELECT, ambas não acham nada, ambas tentam INSERT. A PRIMARY KEY barra a segunda, mas isso vira erro 500 hoje. Lição 7 trata isso com elegância.

## Próxima lição

`licao_04_status_store` — registrar status PENDING/RUNNING/SUCCESS/FAILED de cada execução.
