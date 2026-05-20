# Lição 1 — Setup mínimo

## Objetivo

Confirmar que Flask + venv + curl funcionam juntos antes de adicionar qualquer lógica.

## O que tem aqui

Um único endpoint `POST /webhook` que recebe um JSON e devolve em formato eco.

## Como rodar

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

O servidor sobe em `http://localhost:8000`.

## Como testar

Em **outro terminal**:

```bash
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{"payment_id":"pay_123","customer_id":"cus_001","amount":100.0}'
```

## Resultado esperado

Resposta:
```json
{"received":{"amount":100.0,"customer_id":"cus_001","payment_id":"pay_123"}}
```

No terminal do servidor, aparece:
```
[webhook] recebi: {'payment_id': 'pay_123', ...}
127.0.0.1 - - "POST /webhook HTTP/1.1" 200 -
```

## O que aprender

- **Cliente x servidor**: quem inicia a conversa é o cliente (curl); o servidor (Flask) fica parado esperando.
- **Endpoint**: um endereço dentro do servidor que faz uma coisa específica (`/webhook`).
- **Payload**: a carga útil no corpo da requisição (o JSON).
- **HTTP POST**: método usado para enviar dados ao servidor.
- **`jsonify`**: converte um dicionário Python em resposta HTTP com Content-Type correto.
- **venv**: caixa de ferramentas isolada por projeto — dependências não vazam para o sistema.

## Próxima lição

`licao_02_persistencia_errada` — adicionar SQLite e descobrir o problema da duplicação.
