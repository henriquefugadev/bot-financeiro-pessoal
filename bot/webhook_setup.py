#!/usr/bin/env python3
"""
Bot do Telegram — Webhook setup
Registra a URL pública do Vercel como webhook com:
1. Vercel Auth Bypass (query param) — libera a chamada do Telegram
2. Telegram Secret Token (header) — validado pelo backend

Uso seguro: TELEGRAM_TOKEN=<seu_token> python bot/webhook_setup.py
NUNCA comite o token — use .env ou variável de ambiente (ver CLAUDE.md).
"""
import os, sys, requests
from dotenv import load_dotenv
load_dotenv()

TOKEN = os.getenv("TELEGRAM_TOKEN")
if not TOKEN:
    print("ERRO: configure TELEGRAM_TOKEN no .env ou como variável de ambiente")
    sys.exit(1)

# Bypass do Vercel Auth e segredo do Telegram — mesmos valores para simplicidade
BYPASS_SECRET = "KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK"
TELEGRAM_SECRET = "KWvAwxiS8BRCovSchj7cVEHyDWnf9lxK"

# Query param ?x-vercel-protection-bypass=<SECRET> libera a chamada do Telegram
WEBHOOK_URL = (
    f"https://personal-finance-bot-phi.vercel.app"
    f"/webhook/telegram?x-vercel-protection-bypass={BYPASS_SECRET}"
)

# setWebhook com secret_token faz o Telegram enviar X-Telegram-Bot-Api-Secret-Token
url = f"https://api.telegram.org/bot{TOKEN}/setWebhook"
resp = requests.post(
    url,
    json={
        "url": WEBHOOK_URL,
        "secret_token": TELEGRAM_SECRET,
    },
    timeout=15,
)
print(f"Status: {resp.status_code}")
print(f"Resposta: {resp.json()}")
