"""Textos que o bot manda (HTML do Telegram)."""
from __future__ import annotations

import os
from datetime import datetime
from decimal import Decimal
from html import escape
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from app.models import Receipt
from app.repository import MonthSummary
from app.schemas import ReceiptExtraction
from app.services.validation import ValidationResult

MAX_ITEMS_SHOWN = 30

MONTHS_PT = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]


def brl(value: Optional[Decimal]) -> str:
    if value is None:
        return "—"
    text = f"{Decimal(value):,.2f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_qty(value: Decimal) -> str:
    text = f"{Decimal(value).normalize():f}"
    return text.replace(".", ",")


DISPLAY_TZ = ZoneInfo(os.environ.get("APP_TIMEZONE", "America/Sao_Paulo"))


def local(value: datetime) -> datetime:
    return value.astimezone(DISPLAY_TZ) if value.tzinfo else value


def fmt_date(value: datetime) -> str:
    return local(value).strftime("%d/%m/%Y %H:%M")


WELCOME = (
    "Olá! 👋 Eu acompanho o consumo de mercado e de combustível.\n\n"
    "📸 <b>Mande uma foto da nota fiscal</b> (mercado ou posto). Eu leio os itens e os preços.\n"
    "⛽ Ou escreva: <code>abasteci 40L a 6,19</code>\n"
    "💬 E pergunte: <i>quanto tempo dura uma cartela de ovo?</i>\n\n"
    "Comandos:\n"
    "/semana e /mes — quanto gastou e com o quê\n"
    "/combustivel — preço do litro e posto mais barato\n"
    "/ultimas — últimas notas salvas\n"
    "/ajuda — dicas e todos os comandos\n\n"
    "💰 <b>Investimentos</b>: /aporte 1500 diz onde colocar o aporte, segundo a política de vocês."
)

HELP = (
    "<b>Dicas pra leitura funcionar bem</b>\n"
    "• Enquadre só a nota, do nome do mercado até o TOTAL.\n"
    "• Nota muito comprida? Mande como <i>arquivo</i> (📎 → Arquivo) pra não perder resolução.\n"
    "• Evite sombra e reflexo; papel amassado atrapalha.\n\n"
    "Se a soma dos itens não bater com o total, eu te mostro o que li e você decide se salva.\n\n"
    "<b>Combustível</b>\n"
    "Foto do cupom do posto, ou uma mensagem:\n"
    "• <code>abasteci 40L a 6,19</code> (litros e preço do litro)\n"
    "• <code>abasteci 250 a 6,19 no Shell Centro</code> (total pago, preço e posto)\n"
    "• <code>abasteci 40L 247,60 ontem</code> (litros e total)\n"
    "/combustivel — preço do litro ao longo do tempo e posto mais barato\n\n"
    "<b>Consumo</b>\n"
    "/semana, /mes — quanto gastou e com o quê\n"
    "Pergunte em texto livre: <i>quando comprei café?</i>, <i>onde o leite saiu mais barato?</i>, "
    "<i>quanto tempo dura uma cartela de ovo?</i>\n\n"
    "<b>Investimentos</b>\n"
    "/aporte 1500 — onde colocar o aporte, segundo a política de vocês (1500+87,30 = com proventos)\n"
    "/carteira — valor por objetivo e % por classe vs meta\n"
    "/metas — progresso de cada objetivo\n"
    "/pos CODIGO QTD ou /pos CODIGO R$VALOR — corrige uma posição (Inter Global, cripto, RF)\n"
    "📊 Mande a planilha de posição da B3 (.xlsx) pra atualizar a carteira."
)

NOT_ALLOWED = (
    "🔒 Este bot é privado.\n"
    "Seu chat_id é <code>{chat_id}</code> — se este bot é seu, coloque esse número na "
    "variável <code>ALLOWED_CHAT_IDS</code> do Vercel e faça um novo deploy."
)

CHAT_SEM_CASA = "Este Telegram ainda não está ligado a uma conta. Peça ao titular da casa para vincular o seu chat."

UNKNOWN_TEXT = (
    "Não entendi. Mande a foto de uma nota, escreva <code>abasteci 40L a 6,19</code> "
    "ou veja os comandos em /ajuda."
)

FUEL_USAGE = (
    "Não entendi o abastecimento. Exemplos:\n"
    "• <code>abasteci 40L a 6,19</code>\n"
    "• <code>abasteci 250 a 6,19 no Shell Centro</code>\n"
    "• <code>abasteci 40L 247,60 ontem</code>"
)

ASSISTANT_OFF = "As perguntas em texto livre estão desligadas (falta a GEMINI_API_KEY). Use /semana, /mes ou /combustivel."

READING = "🔎 Lendo a nota…"


def _items_block(extraction: ReceiptExtraction, limit: int = MAX_ITEMS_SHOWN) -> str:
    lines = []
    for idx, item in enumerate(extraction.items[:limit], start=1):
        qty = "" if item.quantity == 1 else f"{fmt_qty(item.quantity)}{(item.unit or '').lower()} "
        lines.append(f"{idx:>2}. {escape(item.description)} — {qty}{brl(item.total_price)}")
    if len(extraction.items) > limit:
        lines.append(f"… e mais {len(extraction.items) - limit} itens")
    return "\n".join(lines)


def saved(receipt: Receipt, extraction: ReceiptExtraction, line_issues: Iterable[str] = ()) -> str:
    store = escape(receipt.store.name if receipt.store else extraction.display_store_name)
    text = (
        f"✅ <b>Nota salva!</b>\n\n"
        f"🛒 {store}\n"
        f"🗓️ {fmt_date(receipt.purchased_at)}\n"
        f"📦 {len(receipt.items)} itens\n"
        f"💰 <b>{brl(receipt.total_amount)}</b>"
    )
    if receipt.confirmation_mode == "user_sum":
        text += " <i>(soma dos itens)</i>"
    issues = list(line_issues)
    if issues:
        text += "\n\n⚠️ Confira estas linhas:\n" + "\n".join(f"• {escape(i)}" for i in issues[:5])
    if extraction.warnings:
        text += "\n\nℹ️ " + escape("; ".join(extraction.warnings[:3]))
    return text


def needs_confirmation(extraction: ReceiptExtraction, result: ValidationResult) -> str:
    store = escape(extraction.display_store_name)
    when = fmt_date(extraction.purchased_at) if extraction.purchased_at else "data não lida"
    head = f"⚠️ <b>A soma não bateu</b> — {store}, {when}\n\n"
    if result.reason == "no_total":
        summary = f"Não consegui ler o TOTAL da nota. Soma dos itens: <b>{brl(result.items_sum)}</b>\n"
    else:
        summary = (
            f"Total da nota: <b>{brl(result.total_amount)}</b>\n"
            f"Soma dos itens: <b>{brl(result.items_sum)}</b>\n"
            f"Diferença: {brl(result.difference)}\n"
        )
    body = f"\n<b>Itens lidos ({len(extraction.items)}):</b>\n{_items_block(extraction)}"
    if result.line_issues:
        body += "\n\n🔍 Linhas suspeitas:\n" + "\n".join(f"• {escape(i)}" for i in result.line_issues[:5])
    tail = "\n\nO que faço? Se faltou item, descarte e mande uma foto mais nítida."
    return head + summary + body + tail


def unreadable(reason: str) -> str:
    return f"❌ {escape(reason)}"


def no_items() -> str:
    return (
        "❌ Não encontrei itens nessa imagem. Confira se a foto mostra a nota inteira e "
        "está nítida — ou mande como arquivo (📎 → Arquivo)."
    )


def duplicate(receipt: Receipt) -> str:
    store = escape(receipt.store.name if receipt.store else "mercado")
    return (
        f"♻️ Essa nota já está salva: {store}, {fmt_date(receipt.purchased_at)}, "
        f"{brl(receipt.total_amount)}. Não salvei de novo."
    )


def discarded() -> str:
    return "🗑️ Nota descartada. Pode mandar outra foto quando quiser."


def recent(receipts: list[Receipt]) -> str:
    if not receipts:
        return "Nenhuma nota salva ainda. Mande a foto da primeira! 📸"
    lines = ["🧾 <b>Últimas notas</b>\n"]
    for r in receipts:
        store = escape(r.store.name if r.store else "—")
        lines.append(f"• {local(r.purchased_at).strftime('%d/%m')} — {store} — <b>{brl(r.total_amount)}</b> ({len(r.items)} itens)")
    return "\n".join(lines)


def month(summary: MonthSummary, year: int, month_number: int) -> str:
    label = f"{MONTHS_PT[month_number - 1]} de {year}"
    if summary.count == 0:
        return f"📅 Nenhuma nota registrada em {label}."
    lines = [
        f"📅 <b>{label.capitalize()}</b>",
        f"Total: <b>{brl(summary.total)}</b> em {summary.count} nota(s)",
    ]
    if summary.top_stores:
        lines.append("\nOnde mais gastou:")
        lines += [f"• {escape(name)} — {brl(total)}" for name, total in summary.top_stores]
    return "\n".join(lines)


# ------------------------------------------------------------------ consumo
def fmt_day(value) -> str:
    return value.strftime("%d/%m/%Y")


def fuel_saved(fill) -> str:
    station = f"\n⛽ {escape(fill.station_name)}" if fill.station_name else ""
    kind = f" de {fill.fuel_type}" if fill.fuel_type else ""
    return (
        f"✅ <b>Abastecimento{kind} salvo</b> em {fmt_day(fill.filled_on)}{station}\n"
        f"{fmt_qty(Decimal(fill.liters))} L × {brl3(fill.price_per_liter)}/L = <b>{brl(fill.total)}</b>"
    )


def brl3(value) -> str:
    """Preço do litro com 3 casas, como na bomba."""
    text = f"{Decimal(value):,.3f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def _delta(now: Decimal, before: Decimal) -> str:
    if not before:
        return ""
    pct = (now - before) / before * 100
    arrow = "▲" if pct > 0 else "▼"
    return f" ({arrow} {abs(pct):.0f}% vs anterior)"


def consumo(summary: dict) -> str:
    label = "Semana" if summary["period"] == "semana" else "Mês"
    head = f"📊 <b>{label}: {fmt_day(summary['start'])} a {fmt_day(summary['end'])}</b>"
    if not summary["total"]:
        return head + "\nNada registrado nesse período."
    prev = summary["previous"]
    lines = [
        head,
        f"Total: <b>{brl(summary['total'])}</b>{_delta(summary['total'], prev['total'])}",
        f"🛒 Mercado: {brl(summary['mercado'])}",
        f"⛽ Combustível: {brl(summary['combustivel'])}"
        + (f" ({fmt_qty(summary['fuel_liters'])} L)" if summary["fuel_liters"] else ""),
    ]
    cats = [c for c in summary["by_item_category"] if c["total"]]
    if cats:
        lines.append("\n<b>Mercado por categoria</b>")
        lines += [f"• {escape(c['category'])} — {brl(c['total'])}" for c in cats[:6]]
    if summary["top_items"]:
        lines.append("\n<b>Itens que mais pesaram</b>")
        lines += [f"• {escape(i['name'])} — {brl(i['total'])}" for i in summary["top_items"][:5]]
    return "\n".join(lines)


def fuel_report(summary: dict) -> str:
    if not summary["fillups"]:
        return "⛽ Nenhum abastecimento registrado ainda. Mande a foto do cupom ou <code>abasteci 40L a 6,19</code>."
    lines = ["⛽ <b>Combustível</b>"]
    last = summary["fillups"][-5:]
    lines.append("\n<b>Últimos abastecimentos</b>")
    lines += [f"• {fmt_day(f['date'])} — {brl3(f['price_per_liter'])}/L — {escape(f['station'])}" for f in reversed(last)]
    lines.append("\n<b>Postos (preço médio do litro)</b>")
    lines += [f"• {escape(s['station'])} — {brl3(s['avg_price'])} (mín. {brl3(s['min_price'])}, {s['count']}x)"
              for s in summary["stations"][:5]]
    best = summary["cheapest_station"]
    if best and len(summary["stations"]) > 1:
        lines.append(f"\n🏆 Mais barato em média: <b>{escape(best['station'])}</b>")
    return "\n".join(lines)
