"""Testa a extração do Gemini com fotos locais, sem passar pelo bot (Etapa 1.3).

Uso (na raiz do repositório, com GEMINI_API_KEY no .env):
    python backend/scripts/test_extraction.py "notas fiscais/nota1.jpeg" "notas fiscais/nota2.jpeg"
    python backend/scripts/test_extraction.py --save "notas fiscais/*.jpeg"   # grava <foto>.extraction.json

Mostra os itens lidos, a validação por soma e as linhas suspeitas. Use isso pra
medir a taxa de acerto antes de usar o bot no dia a dia.
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
from pathlib import Path

import _path  # noqa: F401

from app.config import get_settings
from app.messages import brl
from app.services.extractor import ExtractionError, GeminiExtractor
from app.services.images import prepare_image
from app.services.validation import validate_extraction


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("images", nargs="+")
    parser.add_argument("--save", action="store_true", help="salva o JSON extraído ao lado da foto")
    parser.add_argument("--model", help="força um modelo (ex.: gemini-3.5-flash-lite)")
    args = parser.parse_args()

    settings = get_settings()
    models = [args.model] if args.model else list(settings.gemini_models)
    extractor = GeminiExtractor(settings.gemini_api_key, models)

    paths = [p for pattern in args.images for p in (glob.glob(pattern) or [pattern])]
    ok_count = 0
    for path in paths:
        print("=" * 70)
        print(path)
        raw = Path(path).read_bytes()
        mime = "application/pdf" if path.lower().endswith(".pdf") else "image/jpeg"
        content = raw if mime == "application/pdf" else prepare_image(raw)
        started = time.time()
        try:
            result = extractor.extract(content, mime)
        except ExtractionError as exc:
            print(f"  ERRO: {exc}")
            continue
        ex = result.extraction
        v = validate_extraction(ex, settings.sum_tolerance)
        print(f"  modelo: {result.model}  ({time.time() - started:.1f}s)")
        print(f"  mercado: {ex.display_store_name}  cnpj: {ex.cnpj or '-'}")
        print(f"  data: {ex.purchased_at}  chave: {ex.access_key or '-'}")
        for i, item in enumerate(ex.items, 1):
            print(
                f"  {i:>2}. {item.description[:38]:<38} {item.quantity:>8} {item.unit or '':<3}"
                f" {item.unit_price or '':>8} {brl(item.total_price):>12}"
            )
        print(f"  soma itens: {brl(v.items_sum)}   total nota: {brl(v.total_amount)}")
        print(f"  RESULTADO: {'OK — salvaria direto' if v.ok else 'PEDIRIA CONFIRMAÇÃO (' + str(v.reason) + ')'}")
        for issue in v.line_issues:
            print(f"  ! {issue}")
        for warning in ex.warnings:
            print(f"  i {warning}")
        ok_count += v.ok
        if args.save:
            out = Path(path).with_suffix(".extraction.json")
            out.write_text(json.dumps(result.raw, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  salvo em {out}")

    print("=" * 70)
    print(f"{ok_count}/{len(paths)} notas bateram a soma")
    return 0


if __name__ == "__main__":
    sys.exit(main())
