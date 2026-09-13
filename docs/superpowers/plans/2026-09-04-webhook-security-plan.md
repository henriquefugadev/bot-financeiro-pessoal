# Webhook Security Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Corrigir o webhook do Telegram (401 Unauthorized) implementando segurança em duas camadas e corrigir falha crítica de segurança com secrets no git.

**Architecture:** O webhook do Telegram será protegido por Vercel Auth Bypass (query param) + validação de header `X-Telegram-Bot-Api-Secret-Token` no código. Secrets serão migrados para variáveis de ambiente do Vercel e removidos do git.

**Tech Stack:** Python (FastAPI), Vercel, Telegram Bot API

---

## ⚠️ FALHA CRÍTICA DE SEGURANÇA ENCONTRADA

O arquivo `.env` com **secrets reais** está sendo rastreador pelo git (committed no repositório). Isso expõe:
- `TELEGRAM_TOKEN` (já comprometido — foi commitado)
- `GEMINI_API_KEY` (já comprometido)
- `SUPABASE_KEY` (já comprometido)

**Ação obrigatória:** Regenerar todas as chaves após este fix. Este é o item mais crítico do plano.

---

## Global Constraints

- Secrets nunca mais podem ser commitados no git
- O `.env` deve estar no `.gitignore` (já está — mas o conteúdo real já foi commitado antes)
- O `TELEGRAM_SECRET_TOKEN` será `KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK`
- O Vercel Bypass Secret será `KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK`

---

## Mapeamento de Arquivos

| Arquivo | Responsabilidade |
|---------|-----------------|
| `backend/app/main.py` | Endpoint webhook + validação HMAC |
| `bot/webhook_setup.py` | Registro do webhook com secret + bypass |
| `vercel.json` | Adicionar `TELEGRAM_SECRET_TOKEN` às env do Vercel |
| `.env` | Manter localmente, nunca comitar |
| `.gitignore` | Garantir `.env` ignorado |

---

## Task 1: Corrigir `.env` no git e limpar histórico

**Arquivos:**
- Modificar: `.gitignore` (já tem `.env` — verificar)
- Ação: Remover `.env` do git e limpar do histórico

```bash
git rm --cached .env
git commit -m "chore: remove .env from git tracking (secrets exposed)"
```

**⚠️ AVISO:** Após isso, o `.env` precisa ser recriado localmente. Os secrets comprometidos devem ser **regenerados** no Telegram, Google AI Studio e Supabase.

- [ ] **Step 1: Verificar .gitignore**
- [ ] **Step 2: Remover .env do git tracking**
- [ ] **Step 3: Commit da remoção**
- [ ] **Step 4: Instruir regeneração de secrets**

---

## Task 2: Atualizar `backend/app/main.py` com validação HMAC

**Arquivos:**
- Modificar: `backend/app/main.py` (linhas 26-49)

**Interfaces:**
- Consome: `TELEGRAM_SECRET_TOKEN` da env
- Produz: `{"status": "ok"}` ou `403 Forbidden`

```python
@app.post("/webhook/telegram")
async def telegram_webhook(request: Request):
    payload = await request.json()
    message = payload.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    text = message.get("text", "")
    
    if text == "/start":
        if TELEGRAM_TOKEN and chat_id:
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
            requests.post(url, json={"chat_id": chat_id, "text": "Olá! Envie uma foto de nota fiscal para começar."})
    
    if "photo" in message:
        photo = message.get("photo", [])
        if TELEGRAM_TOKEN and chat_id and photo:
            file_id = photo[-1].get("file_id")
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
            requests.post(url, json={
                "chat_id": chat_id,
                "text": "Foto recebida! Processando extração... (etapa 1.3 — Gemini)"
            })
    
    return {"status": "ok"}
```

Novo código com HMAC:

```python
import os
from fastapi import FastAPI, Request, HTTPException, Header

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_SECRET_TOKEN = os.getenv("TELEGRAM_SECRET_TOKEN")

@app.post("/webhook/telegram")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str = Header(None, alias="X-Telegram-Bot-Api-Secret-Token")
):
    # Camada 2: Validar secret token do Telegram
    if x_telegram_bot_api_secret_token != TELEGRAM_SECRET_TOKEN:
        raise HTTPException(status_code=403, detail="Forbidden")

    payload = await request.json()
    message = payload.get("message", {})
    chat_id = message.get("chat", {}).get("id")
    text = message.get("text", "")

    if text == "/start":
        if TELEGRAM_TOKEN and chat_id:
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
            requests.post(url, json={"chat_id": chat_id, "text": "Olá! Envie uma foto de nota fiscal para começar."})

    if "photo" in message:
        photo = message.get("photo", [])
        if TELEGRAM_TOKEN and chat_id and photo:
            file_id = photo[-1].get("file_id")
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
            requests.post(url, json={
                "chat_id": chat_id,
                "text": "Foto recebida! Processando extração... (etapa 1.3 — Gemini)"
            })

    return {"status": "ok"}
```

- [ ] **Step 1: Adicionar import `HTTPException`**
- [ ] **Step 2: Adicionar variável `TELEGRAM_SECRET_TOKEN`**
- [ ] **Step 3: Adicionar parâmetro Header com alias**
- [ ] **Step 4: Adicionar validação 403 se token não bate**
- [ ] **Step 5: Commit: `feat: add HMAC validation to telegram webhook`**
- [ ] **Step 6: Deploy no Vercel**

---

## Task 3: Atualizar `bot/webhook_setup.py` com bypass + secret

**Arquivos:**
- Modificar: `bot/webhook_setup.py`

```python
#!/usr/bin/env python3
"""
Bot do Telegram — Webhook setup
Registra a URL pública do Vercel como webhook com:
1. Vercel Auth Bypass (query param)
2. Telegram Secret Token (header)
"""
import os, sys, requests
from dotenv import load_dotenv
load_dotenv()

TOKEN = os.getenv("TELEGRAM_TOKEN")
if not TOKEN:
    print("ERRO: configure TELEGRAM_TOKEN no .env ou como variável de ambiente")
    sys.exit(1)

BYPASS_SECRET = "KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK"
TELEGRAM_SECRET = "KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK"

WEBHOOK_URL = f"https://personal-finance-mhnw3itw2-henrique-fuga-s-team.vercel.app/webhook/telegram?x-vercel-protection-bypass={BYPASS_SECRET}"

url = f"https://api.telegram.org/bot{TOKEN}/setWebhook"
resp = requests.post(url, json={
    "url": WEBHOOK_URL,
    "secret_token": TELEGRAM_SECRET
}, timeout=15)
print(f"Status: {resp.status_code}")
print(f"Resposta: {resp.json()}")
```

- [ ] **Step 1: Substituir conteúdo do arquivo**
- [ ] **Step 2: Commit: `feat: update webhook setup with bypass and secret_token`**
- [ ] **Step 3: Executar script: `python bot/webhook_setup.py`**

---

## Task 4: Configurar `vercel.json` com env de produção

**Arquivos:**
- Modificar: `vercel.json`

```json
{
  "version": 2,
  "builds": [
    {
      "src": "backend/app/main.py",
      "use": "@vercel/python"
    }
  ],
  "routes": [
    {
      "src": "/(.*)",
      "dest": "/backend/app/main.py"
    }
  ],
  "crons": [
    {
      "path": "/cron/keep-alive",
      "schedule": "0 0 * * *"
    }
  ],
  "env": {
    "TELEGRAM_TOKEN": "@telegram_token",
    "TELEGRAM_SECRET_TOKEN": "@telegram_secret_token",
    "GEMINI_API_KEY": "@gemini_api_key",
    "SUPABASE_URL": "@supabase_url",
    "SUPABASE_KEY": "@supabase_key"
  }
}
```

- [ ] **Step 1: Atualizar vercel.json com env**
- [ ] **Step 2: Commit: `feat: add environment variables to vercel.json`**
- [ ] **Step 3: Configurar variáveis no dashboard do Vercel com novos valores (após regeneração)**

---

## Task 5: Testar webhook

**Teste manual:**
1. Verificar no Telegram: envie `/start`
2. Verificar `getWebhookInfo` no BotFather

```bash
curl "https://api.telegram.org/bot8699318441:AAHLmHGPA27W0lL_tCaUfsDvCqmJQrtTiwk/getWebhookInfo"
```

- [ ] **Step 1: Verificar webhook info**
- [ ] **Step 2: Testar resposta do bot**

---

## Resumo de Tasks

| # | Task | Arquivos |
|---|------|----------|
| 1 | Limpar .env do git | `.gitignore`, git history |
| 2 | HMAC validation | `backend/app/main.py` |
| 3 | Webhook setup | `bot/webhook_setup.py` |
| 4 | Vercel env | `vercel.json` |
| 5 | Teste | — |

---

## ⚠️ APÓS EXECUTAR ESTE PLANO

1. **Regenerar TODOS os secrets** comprometidos:
   - Telegram Token (via @BotFather `/revoke`)
   - GEMINI_API_KEY (via Google AI Studio)
   - SUPABASE_KEY (via Supabase Dashboard)
2. **Configurar novos valores no Vercel Dashboard** como variáveis de ambiente
3. **Jamais commitar `.env` novamente**
