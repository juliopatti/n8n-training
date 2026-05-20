# Lição 2 — Persistência no SQLite (versão errada)

## Objetivo

Mostrar o bug: o mesmo `payment_id` enviado duas vezes cria dois pedidos diferentes.

## O que muda em relação à Lição 1

- Adiciona tabela `orders` no SQLite.
- Cada chamada faz `INSERT` sem verificar se o `payment_id` já chegou antes.
- O `lab.db` aparece automaticamente na primeira execução.

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Como testar

Mande o mesmo curl **3 vezes**:

```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_123","customer_id":"cus_001","amount":100.0}'
```

Cada resposta vai trazer um `order_id` diferente. Veja o banco:

```bash
sqlite3 -header -column lab.db "SELECT * FROM orders;"
```

## Resultado esperado

3 linhas em `orders`, **todas com o mesmo `payment_id`** (pay_123) e `order_id` distintos:

```
order_id      payment_id  customer_id  amount  created_at
------------- ----------- ------------ ------- -------------------------
ord_a3f9b2c1  pay_123     cus_001      100.0   2026-...
ord_5e7d1c80  pay_123     cus_001      100.0   2026-...
ord_2bc9f4a1  pay_123     cus_001      100.0   2026-...
```

**Esse é o bug**: em produção, seria o cliente cobrado 3 vezes pelo mesmo pagamento.

## O que aprender

- **`INSERT` cego** aceita qualquer coisa, inclusive duplicidades semânticas.
- **Identificador técnico** (`order_id`, gerado por nós) vs **identificador de negócio** (`payment_id`, vindo do mundo externo).
- **Placeholders `?` em SQL** protegem contra SQL injection — o valor é tratado como dado puro, nunca como comando.
- **`PRIMARY KEY`** garante unicidade do `order_id`, mas só dele. Não impede dois pedidos com o mesmo `payment_id`.
- O servidor precisa **se defender**. Retry no cliente (n8n, navegador, app) sem proteção no servidor = duplicação.

## Limpeza

```bash
rm lab.db
```

## Próxima lição

`licao_03_idempotencia` — adicionar `payments_processed` para reconhecer pagamentos repetidos.
