# Lição 7 — Concorrência, lock e constraint única

## Objetivo

Disparar várias requisições **ao mesmo tempo** com o mesmo `payment_id` e confirmar que ainda assim só **um pedido** é criado.

## O que muda em relação à Lição 6

Apenas um bloco `except sqlite3.IntegrityError` antes do `except Exception`. Quando a constraint única é violada (a `PRIMARY KEY` em `payments_processed.payment_id` rejeita um INSERT duplicado), capturamos a exceção, consultamos o registro recém-criado por outro processo, e devolvemos como replay idempotente — chamado de **race loser**.

Também adicionei um `concurrent_test.py` para disparar N requisições paralelas.

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

## Como testar

**Em outro terminal**, rode o script de concorrência:

```bash
source venv/bin/activate     # ative o mesmo venv (ou um novo com requests)
python concurrent_test.py pay_race 10
```

Isso dispara 10 requisições paralelas, todas com `payment_id="pay_race"`.

## Resultado esperado

```
=== 10 requisições paralelas com payment_id=pay_race ===

[00] HTTP 201 | CREATED     | order=ord_a3f9b2c1
[01] HTTP 200 | REPLAY      | order=ord_a3f9b2c1
[02] HTTP 200 | RACE_LOSER  | order=ord_a3f9b2c1
[03] HTTP 200 | REPLAY      | order=ord_a3f9b2c1
...

>>> order_ids distintos: 1 -> {'ord_a3f9b2c1'}
```

- **Apenas 1 requisição criou** (CREATED).
- As outras 9 ou foram REPLAY (chegaram após o commit; o SELECT inicial achou) ou RACE_LOSER (chegaram antes do commit; tropeçaram na constraint e foram tratadas).
- **Todas devolvem o mesmo `order_id`**.

Confira no banco:
```bash
sqlite3 -header -column lab.db "SELECT COUNT(*) AS total_orders FROM orders;"
sqlite3 -header -column lab.db "SELECT execution_id, status, step FROM executions;"
```

`total_orders = 1`. As 10 execuções estão lá, com mistura de `step="done"`, `step="idempotent_replay"`, `step="idempotent_race_loser"`.

## Experimento "armadilha"

Para ver o problema do `INSERT OR IGNORE`, edite o `app.py` e troque a linha:

```python
"INSERT INTO payments_processed (payment_id, ..."
```

por:

```python
"INSERT OR IGNORE INTO payments_processed (payment_id, ..."
```

`rm lab.db`, suba de novo, rode `python concurrent_test.py pay_race2 10`. Agora **vários `order_id` distintos** aparecem — `INSERT OR IGNORE` esconde a violação silenciosamente em vez de tratar, e você cria pedidos órfãos. **Reverta a mudança antes de continuar.**

## O que aprender

- **Race condition**: duas execuções correm pelo mesmo recurso simultaneamente; o resultado depende de quem chega primeiro.
- **Lock**: SQLite serializa escritas (lock de banco inteiro). Postgres tem locks por linha — race conditions ficam mais visíveis.
- **Constraint única é a última linha de defesa**: garantia estrutural do banco, não depende de o código fazer a coisa certa.
- **Tratar `sqlite3.IntegrityError`** transforma uma race em comportamento correto: cliente vê 200, vê `idempotent_replay:true`, segue a vida.
- **`INSERT OR IGNORE` é armadilha**: esconde violações em vez de tratar.
- **Race winner cria; race losers viram replays**. Em código bem feito, todas as paralelas convergem para o mesmo resultado.

## Próxima lição

`licao_08_logs_estruturados` — sair dos `print()` e construir rastreabilidade real.
