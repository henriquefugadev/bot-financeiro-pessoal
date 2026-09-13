# Design — Webhook Security (Telegram)

## Problema

O deploy Vercel está com **Vercel Auth habilitado**, bloqueando requisições externas (incluindo o Telegram). Isso causa:
- 401 Unauthorized em todas as chamadas ao webhook
- 9 updates pendentes no Telegram

## Solução — Segurança em Duas Camadas

### Camada 1: Vercel Auth Bypass (query param)

URL registrada com `?x-vercel-protection-bypass=<BYPASS_SECRET>` no parâmetro de query.

- Bypass secret: `KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK`
- URL final: `https://personal-finance-mhnw3itw2-henrique-fuga-s-team.vercel.app/webhook/telegram?x-vercel-protection-bypass=KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK`

### Camada 2: Telegram HMAC Validation (header)

Validação do header `X-Telegram-Bot-Api-Secret-Token` no código do webhook.

- Secret token: `KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK`
- Validado em `backend/app/main.py` antes de processar qualquer mensagem

## Arquitetura

```
Telegram
   ↓ (POST com header X-Telegram-Bot-Api-Secret-Token)
Vercel (reconhece query param, libera 401)
   ↓
backend/app/main.py
   ↓ (valida header)
   ├─ inválido → 403 Forbidden
   └─ válido   → processa mensagem
```

## Arquivos Modificados

| Arquivo | Mudança |
|---------|---------|
| `bot/webhook_setup.py` | Adicionar `secret_token` + query param na URL do `setWebhook` |
| `backend/app/main.py` | Validar `X-Telegram-Bot-Api-Secret-Token` no endpoint `/webhook/telegram` |

## Segurança

- Se alguém descobrir a URL: precisa do bypass secret E do Telegram token válido
- Se alguém descobrir só o bypass: não consegue sem o secret_token do Telegram
- Se alguém fingir ser Telegram: bloqueado pelo header obrigatório

## Alternativas Consideradas e Descartadas

- **Protection Bypass for Automation com header** (inviableis): o Telegram não permite custom headers
- **Desativar Vercel Auth globalmente**: expõe todos os endpoints desnecessariamente
- **BotFather `/setwebhooksecret`**: não existe esse comando
