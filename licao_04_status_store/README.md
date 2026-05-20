# Lição 4 — Status store

## Objetivo

Registrar o **estado de cada tentativa** de processamento em uma tabela dedicada, com IDs distintos para "tentativa" e "jornada de negócio".

## O que muda em relação à Lição 3

- Nova tabela **`executions`** com `status` (PENDING/RUNNING/SUCCESS/FAILED), `step` (em qual passo), `error_message`.
- Nova tabela **`financial_entries`** — agora processamos em 2 passos (pedido + lançamento financeiro), preparando o terreno para a Lição 5.
- Dois IDs novos:
  - `execution_id` — esta tentativa específica.
  - `correlation_id` — a jornada de negócio inteira (pode atravessar várias tentativas e sistemas).
- Novo endpoint `GET /executions/<id>` para consultar status.
- Códigos HTTP corretos: **201 Created** para pedido novo, **200 OK** para replay.
- Bloco `try/except` envolvendo o processamento (esqueleto que vai segurar a falha simulada da Lição 5).

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Como testar

**Pagamento novo:**
```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_123","customer_id":"cus_001","amount":100.0}'
```

Resposta vai trazer `execution_id`, `correlation_id`, `order_id`, `financial_entry_id`, status 201. **Anote o `execution_id`**.

**Consultar estado:**
```bash
curl http://localhost:8000/executions/exec_xxxxxxxx
```

Vai mostrar a execução com `status: SUCCESS`, `step: done`.

**Replay (mesmo payload):** outro `execution_id`, mas `idempotent_replay:true` e mesmo `order_id`.

**Passar correlation_id explícito** (simulando o n8n):
```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_456","customer_id":"cus_002","amount":50.0,"correlation_id":"corr_workflow_42"}'
```

A resposta vai ter `"correlation_id":"corr_workflow_42"` — propagado do cliente.

**Inspecione tudo:**
```bash
sqlite3 -header -column lab.db "SELECT execution_id, payment_id, status, step FROM executions;"
sqlite3 -header -column lab.db "SELECT * FROM orders;"
sqlite3 -header -column lab.db "SELECT * FROM financial_entries;"
```

## O que aprender

- **Máquina de estados** PENDING → RUNNING → SUCCESS/FAILED. Como semáforo: vermelho → amarelo → verde.
- **`execution_id` vs `correlation_id`**: tentativa vs jornada de negócio. Crucial para debugar.
- **`step`** registra em qual passo estamos — vai ser ouro na Lição 5 para entender "onde parou".
- **Status code 201** é mais correto que 200 quando se cria um recurso. Em replay (não criou nada), 200.
- **GET para consultar estado** é o complemento natural do POST que cria.

## Próxima lição

`licao_05_falha_no_meio` — provocar uma falha entre os dois passos e ver o estado inconsistente que sobra.
