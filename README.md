# Laboratório de Pagamento Fake — Lições

Cada pasta é um **snapshot funcional** do projeto ao final daquela lição. Você pode entrar em qualquer uma, criar um venv, instalar as deps e rodar — está exatamente no estado dessa etapa.

## Pré-requisitos

- Python 3.10+
- `curl` (para testar)
- `sqlite3` CLI (para inspecionar o banco): `sudo apt install sqlite3`
- Docker + docker-compose (só para a Lição 9): `sudo apt install docker.io docker-compose-v2`

## Como usar

```bash
cd licao_01_setup_minimo   # ou qualquer outra
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

Cada pasta tem um `README.md` com:
- Objetivo da lição
- O que muda em relação à anterior
- Comandos para testar (curl)
- Resultado esperado
- O que aprender

## Índice das lições

| # | Pasta | Conceito principal |
|---|-------|--------------------|
| 1 | `licao_01_setup_minimo` | Flask + venv + curl: o esqueleto |
| 2 | `licao_02_persistencia_errada` | SQLite + INSERT cego = duplicação |
| 3 | `licao_03_idempotencia` | `payments_processed` resolve o duplo |
| 4 | `licao_04_status_store` | `executions` + `correlation_id` |
| 5 | `licao_05_falha_no_meio` | Falha entre passos = estado inconsistente |
| 6 | `licao_06_retry_seguro` | Transação atômica + endpoint `/retry` |
| 7 | `licao_07_concorrencia` | Race condition + constraint única |
| 8 | `licao_08_logs_estruturados` | Tabela `logs` + context manager |
| 9 | `licao_09_secrets_e_n8n` | `.env` + bearer token + Docker + n8n |

## Ordem sugerida de estudo

1. Leia o README da lição.
2. Veja o `app.py` e compare mentalmente com a lição anterior.
3. Rode e teste com os curls do README.
4. Inspecione o banco SQLite para ver o efeito.
5. Tente quebrar (mande payloads errados, repita, mude valores).
6. Só então avance para a próxima.

## Dica para comparar lições

De qualquer pasta, para ver exatamente o que mudou em relação à lição anterior:

```bash
diff ../licao_02_persistencia_errada/app.py app.py
```

## Limpeza

Cada lição cria um `lab.db` na própria pasta. Para zerar o estado de uma lição:

```bash
rm lab.db
```
