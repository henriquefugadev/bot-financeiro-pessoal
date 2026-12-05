"""Logging sempre no stdout: o Vercel captura e mostra em Logs.

Nunca gravar log em arquivo: o disco das funções serverless é somente leitura
(e efêmero).
"""
from __future__ import annotations

import logging
import os
import sys

_configured = False


def setup_logging() -> None:
    global _configured
    if _configured:
        return
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # O httpx loga a URL completa em INFO — e a URL do Telegram contém o token do bot.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    _configured = True
