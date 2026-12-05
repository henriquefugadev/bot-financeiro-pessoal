"""Registra (ou consulta) o webhook do bot no Telegram.

Uso (na raiz do repositório, com o .env preenchido):
    python backend/scripts/set_webhook.py                 # registra o webhook + menu de comandos
    python backend/scripts/set_webhook.py --info          # só mostra o status atual
    python backend/scripts/set_webhook.py --drop-pending  # registra e descarta updates antigos na fila

Variáveis usadas: TELEGRAM_TOKEN, TELEGRAM_SECRET_TOKEN, WEBHOOK_BASE_URL
(ex.: https://SEU-PROJETO.vercel.app — use o domínio de PRODUÇÃO, que
não fica atrás do Vercel Authentication; não precisa de bypass na URL).
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys

import _path  # noqa: F401

from app.config import get_settings
from app.telegram_api import TelegramAPI, TelegramError

COMMANDS = [
    ("ultimas", "Últimas notas salvas"),
    ("mes", "Total gasto no mês"),
    ("aporte", "Onde colocar o aporte (ex: /aporte 1500)"),
    ("carteira", "Carteira por objetivo e classe"),
    ("metas", "Progresso dos objetivos"),
    ("pos", "Corrige posição: /pos CODIGO QTD ou R$VALOR"),
    ("ajuda", "Dicas e todos os comandos"),
    ("id", "Mostra seu chat_id"),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--info", action="store_true", help="só mostra o status do webhook")
    parser.add_argument("--drop-pending", action="store_true", help="descarta updates pendentes")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.telegram_token:
        print("ERRO: TELEGRAM_TOKEN não configurado no .env")
        return 1
    tg = TelegramAPI(settings.telegram_token)

    if not args.info:
        base = os.environ.get("WEBHOOK_BASE_URL", "").strip().rstrip("/")
        if not base.startswith("https://"):
            print("ERRO: defina WEBHOOK_BASE_URL=https://<seu-projeto>.vercel.app no .env")
            return 1
        if not settings.telegram_secret_token:
            print("ERRO: defina TELEGRAM_SECRET_TOKEN no .env e no Vercel. Sugestão de valor:")
            print("  " + secrets.token_urlsafe(32))
            return 1
        url = f"{base}/webhook/telegram"
        try:
            tg.set_webhook(url, settings.telegram_secret_token, drop_pending_updates=args.drop_pending)
            tg.set_my_commands(COMMANDS)
        except TelegramError as exc:
            print(f"ERRO ao registrar webhook: {exc}")
            return 1
        print(f"Webhook registrado em {url}")

    info = tg.get_webhook_info()
    if info.get("url"):
        info["url"] = info["url"].split("?")[0]  # nunca imprime segredo de query string
    print(json.dumps(info, indent=2, ensure_ascii=False))
    if info.get("last_error_message"):
        print("\nATENÇÃO: o Telegram registrou erro na última entrega:", info["last_error_message"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
