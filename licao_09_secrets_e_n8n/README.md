# Lição 9 — Secrets, env vars e integração com n8n

## Objetivo

Fechar o laboratório com (A) configuração via `.env`, (B) autenticação por bearer token, (C) n8n no Docker disparando o webhook com retry automático.

## O que muda em relação à Lição 8

- Configurações lidas de `os.environ`, carregadas via **`python-dotenv`**.
- **`WEBHOOK_TOKEN`** obrigatório — se faltar na inicialização, a aplicação se recusa a subir.
- Função **`check_auth()`** valida o header `Authorization: Bearer <token>` em `/webhook` e `/retry`. Sem token ou token errado → 401.
- Arquivos novos: `.env.example`, `docker-compose.yml`, `n8n_workflow.json`.
- `concurrent_test.py` atualizado para enviar o token.

## Estrutura desta pasta

```
licao_09_secrets_e_n8n/
├── app.py
├── concurrent_test.py
├── docker-compose.yml       # sobe o n8n
├── n8n_workflow.json        # workflow pronto para importar
├── requirements.txt
├── .env.example             # template público (vai no git)
├── .gitignore               # garante que .env NÃO vá no git
└── README.md
```

---

## Bloco A — Env vars e bearer token

### Preparação

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
```

Edite o `.env` e troque o `WEBHOOK_TOKEN` por uma string aleatória sua. Por exemplo:

```
WEBHOOK_TOKEN=meu-token-secreto-do-lab-abc123
```

### Rodar

```bash
python app.py
```

Se você deletar a linha do `WEBHOOK_TOKEN` do `.env` e tentar subir, a aplicação falha com mensagem clara — proposital, melhor não subir do que subir sem auth.

### Testar autenticação

**Sem token (deve falhar com 401):**
```bash
curl -i -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_auth_001","customer_id":"cus_x","amount":10}'
```

**Com token errado (401):**
```bash
curl -i -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer token-errado" \
  -d '{"payment_id":"pay_auth_001","customer_id":"cus_x","amount":10}'
```

**Com token correto (201):**
```bash
curl -i -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer meu-token-secreto-do-lab-abc123" \
  -d '{"payment_id":"pay_auth_001","customer_id":"cus_x","amount":10}'
```

---

## Bloco B — Subir n8n local no Docker

### Pré-requisito

```bash
sudo apt update
sudo apt install docker.io docker-compose-v2
sudo usermod -aG docker $USER
# faça logout/login para o grupo entrar em vigor
```

Confirme: `docker run hello-world`.

### Preparar a API para receber o n8n

O n8n roda dentro de um container Docker. Para que ele consiga falar com a API Python que está fora do container, mude o `.env`:

```
APP_HOST=0.0.0.0
```

Pare o servidor e suba de novo:

```bash
python app.py
```

> **Atenção em produção**: `0.0.0.0` expõe a porta em todas as interfaces de rede. No lab local em casa, ok. Em servidor real, é o bearer token que segura.

### Subir o n8n

```bash
docker compose up -d
docker ps   # confirma que n8n-lab está rodando
```

Acesse: http://localhost:5678. Primeira vez pede cadastro local (use qualquer email/senha).

**Comandos úteis:**
- `docker compose down` — para o n8n.
- `docker compose logs -f n8n` — vê logs em tempo real.
- `docker compose restart` — reinicia.

---

## Bloco C — Workflow n8n

### Opção 1: importar o workflow pronto

1. No n8n, clique no menu de workflows → "Import from File" (ou cole o JSON).
2. Selecione `n8n_workflow.json` desta pasta.
3. Abra o nó **POST /webhook** e atualize o header `Authorization` com seu token real (do `.env`). O JSON exportado vem com `change-me` como placeholder.
4. Salve o workflow.

### Opção 2: montar do zero (recomendado para aprender)

Três nós em sequência:

1. **Manual Trigger** (para disparar com o botão Execute Workflow).
2. **Code** — Mode: "Run Once for All Items". JavaScript:
   ```javascript
   const randomHex = (n) => Array.from({length: n}, () =>
     Math.floor(Math.random() * 16).toString(16)).join('');

   return [{
     json: {
       payment_id: "pay_n8n_" + randomHex(6),
       customer_id: "cus_n8n_001",
       amount: 250.00,
       correlation_id: "corr_n8n_" + randomHex(8)
     }
   }];
   ```
3. **HTTP Request**:
   - Method: `POST`
   - URL: `http://host.docker.internal:8000/webhook`
   - Send Headers: ON
     - `Authorization`: `Bearer <seu token do .env>`
     - `Content-Type`: `application/json`
   - Send Body: ON, Body Content Type: JSON, Specify Body: Using JSON
     - Body: `{{ JSON.stringify($json) }}` (use o botão de "expressão")
   - **Settings → Retry On Fail: ON, Max Tries: 3, Wait Between Tries: 1000ms**

### Testar

Clique em **Execute Workflow**. Os 3 nós devem ficar verdes. Veja a resposta no nó HTTP Request — vai trazer `execution_id`, `correlation_id`, `order_id`.

**Anote o `correlation_id`** e consulte os logs:

```bash
curl "http://localhost:8000/logs?correlation_id=corr_n8n_xxxxxxxx" | python -m json.tool
```

Você vai ver TODOS os passos da execução. **Aqui está a ponte n8n ↔ API**: o `correlation_id` que o n8n gerou foi propagado e gravado nos logs.

---

## O experimento decisivo: timeout curto + idempotência

Este é o teste que amarra todo o curso.

1. No nó HTTP Request → Settings → **Timeout: `100` (ms)**.
2. Execute o workflow.

O servidor processa normal (alguns ms), mas o n8n desiste em 100ms e retenta. As 3 tentativas chegam à API:

```bash
sqlite3 -header -column lab.db \
  "SELECT execution_id, payment_id, status, step FROM executions
   WHERE payment_id LIKE 'pay_n8n_%' ORDER BY created_at DESC LIMIT 5;"
```

Você vai ver várias execuções, mas:

```bash
sqlite3 -header -column lab.db "SELECT COUNT(*) FROM orders;"
```

**Apenas um pedido** por `payment_id` — graças à idempotência. **Esse é o cenário real de produção**: cliente desistiu, servidor terminou; a idempotência segura.

Devolva o **Timeout** para valor razoável (vazio ou `10000`).

---

## O que aprender

- **`.env` no `.gitignore` é regra de ouro.** Primeiro reflexo em todo projeto novo.
- **`.env.example`** é público; documenta as variáveis sem os valores.
- **Configuração vem de fora do código**. Mesmo binário roda em qualquer ambiente; só env vars mudam.
- **Falha rápida na inicialização** se var crítica estiver faltando — melhor não subir do que subir mal configurado.
- **Bearer token** é o esquema mínimo para proteger APIs internas. Para usuários finais existem coisas mais sofisticadas (OAuth, JWT); para integração entre sistemas (n8n ↔ API), bearer simples basta.
- **n8n é só um cliente HTTP sofisticado.** Tudo que você aprendeu sobre HTTP, idempotência e retry vale igual.
- **Retry no cliente + idempotência no servidor = sistema resiliente.** Nenhum dos dois sozinho basta.
- **`correlation_id` propagado** é o cimento da observabilidade entre sistemas.

## Próximos passos (fora do escopo)

- Postgres no lugar do SQLite (pool de conexões, locks granulares).
- Fila (Redis + RQ ou Celery) — webhook só enfileira, worker processa.
- Outbox pattern para múltiplos sistemas.
- Migrar para FastAPI (validação automática via Pydantic).
- Métricas Prometheus (histogramas de `duration_ms`).
