"""Texto da sugestão de aporte (terminal e Telegram). Sem dependências do resto do app."""
from __future__ import annotations

from decimal import Decimal
from html import escape
from typing import Optional

from app.invest.engine import GoalResult, Suggestion
from app.invest.policy import CLASS_NAMES


def brl(value: Optional[Decimal]) -> str:
    if value is None:
        return "—"
    text = f"{Decimal(value):,.2f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def pct(value: Decimal) -> str:
    return f"{Decimal(value) * 100:.0f}%"


def qty(value: Decimal) -> str:
    if value == value.to_integral_value():
        return f"{int(value)}"
    return f"{value.normalize():f}".replace(".", ",")


def _goal_status(g: GoalResult) -> list[str]:
    """Linhas de situação do objetivo (abaixo do título)."""
    if g.kind == "reserva" and g.target_amount:
        if not g.needed:
            return [f"   completa ({brl(g.current_value)})"]
        done = g.current_value / g.target_amount
        eta = f"; nesse ritmo, ~{g.months_to_target} meses" if g.months_to_target else ""
        return [f"   faltam {brl(g.needed)} ({pct(done)} da meta de {brl(g.target_amount)}){eta}"]

    if g.kind == "mensal":
        if not g.needed:
            return [f"   meta atingida ({brl(g.current_value)})"]
        if g.waiting:
            return [f"   ⏸ aguardando a reserva; depois volta a receber {brl(g.needed)}/mês"]
        if g.at_risk:
            return [f"   ⚠ recebeu menos que os {brl(g.needed)}/mês combinados"]
        saved = f" · guardado: {brl(g.current_value)}" if g.current_value else ""
        return [f"   valor fixo de {brl(g.needed)}/mês{saved}"]

    if g.kind == "datada":
        if not g.needed:
            return ["   no ritmo certo, não precisa de aporte este mês"]
        if g.waiting:
            later = f"; depois vai precisar de ~{brl(g.needed_later)}/mês" if g.needed_later else ""
            return [f"   ⏸ aguardando a reserva{later} pra bater {brl(g.target_amount)} na data"]
        if g.at_risk:
            return [f"   ⚠ precisa de {brl(g.needed)}/mês pra bater {brl(g.target_amount)} na data — meta em risco"]
        return [f"   aporte necessário pra bater {brl(g.target_amount)} na data: {brl(g.needed)}/mês"]

    lines = []
    if g.kind == "longo_prazo" and g.target_amount:
        progress = g.current_value / g.target_amount
        lines.append(f"   patrimônio {brl(g.current_value)} de {brl(g.target_amount)} ({pct(progress)})")
        if g.income_yield_aa:
            income_now = g.current_value * g.income_yield_aa / 12
            income_goal = g.target_amount * g.income_yield_aa / 12
            lines.append(f"   renda que isso já pagaria: ~{brl(income_now)}/mês de {brl(income_goal)}/mês")
    if g.waiting and g.reinvested:
        lines.append(f"   ⏸ aporte novo aguardando a reserva; aqui entram só os proventos ({brl(g.reinvested)})")
    elif g.waiting:
        lines.append("   ⏸ aguardando a reserva completar")
    elif g.reinvested:
        lines.append(f"   inclui {brl(g.reinvested)} de proventos reinvestidos")
    return lines


def format_suggestion(s: Suggestion, html: bool = False) -> str:
    b = (lambda t: f"<b>{escape(t)}</b>") if html else (lambda t: t)
    e = escape if html else (lambda t: t)
    header = f"Aporte de {brl(s.amount)}"
    if s.reinvested:
        header += f" ({brl(s.new_money)} novos + {brl(s.reinvested)} de proventos)"
    lines = [b(header), ""]

    for i, g in enumerate(s.goals, start=1):
        lines.append(b(f"{i}. {g.name} — {brl(g.amount)}"))
        lines += [e(line) for line in _goal_status(g)]

        classes = [c for c in s.classes if c.goal_code == g.code]
        if classes and g.amount > 0:
            lines.append("   classe: agora → depois (meta)")
            for c in sorted(classes, key=lambda c: -c.amount):
                name = CLASS_NAMES.get(c.class_code, c.class_code)
                extra = f"  + {brl(c.amount)}" if c.amount > 0 else ""
                lines.append(f"   {name}: {pct(c.before_pct)} → {pct(c.after_pct)} ({pct(c.target_pct)}){extra}")

        for o in (o for o in s.orders if o.goal_code == g.code):
            if o.quantity is None:
                lines.append(f"   • {e(o.asset_code)}: {brl(o.amount)}")
            else:
                lines.append(f"   • {e(o.asset_code)}: {qty(o.quantity)} × {brl(o.price)} = {brl(o.amount)}")
        lines.append("")

    if s.leftover > 0:
        lines.append(f"Sobra (fica pro próximo aporte): {brl(s.leftover)}")
    lines.append("Sugestão calculada a partir da sua política. A decisão é sempre de vocês.")
    return "\n".join(lines)


# ------------------------------------------------------------ planilha da B3
def _position(quantity: Optional[Decimal], value: Optional[Decimal]) -> str:
    parts = []
    if quantity is not None:
        parts.append(qty(Decimal(quantity)))
    if value is not None:
        parts.append(f"({brl(value)})" if parts else brl(value))
    return " ".join(parts) or "0"


def format_import_diff(diff) -> str:
    """Diferenças entre a planilha da B3 e a posição salva (HTML do Telegram)."""
    if diff.empty:
        return "📊 <b>Planilha da B3</b>\nNada mudou: a posição já bate com a planilha. ✔️"
    lines = ["📊 <b>Planilha da B3</b>", ""]
    sections = [
        ("Alteradas", diff.changed, True),
        ("Novas na carteira", diff.new, False),
        ("Zeradas (sumiram da planilha)", diff.zeroed, True),
    ]
    for title, items, show_old in sections:
        if not items:
            continue
        lines.append(f"<b>{title} ({len(items)}):</b>")
        for c in items:
            new = _position(c.new_quantity, c.new_value)
            if show_old:
                lines.append(f"• {escape(c.code)}: {_position(c.old_quantity, c.old_value)} → {new}")
            else:
                lines.append(f"• {escape(c.code)}: {new}")
        lines.append("")
    if diff.outside:
        lines.append(f"<b>Fora da política ({len(diff.outside)}):</b> entram na posição, mas só recebem aporte "
                     "depois de cadastrados no politica.yaml")
        for c in diff.outside:
            lines.append(f"• {escape(c.code)}: {_position(c.new_quantity, c.new_value)}")
        lines.append("")
    if diff.unchanged:
        lines.append(f"Sem mudança: {diff.unchanged}")
    lines.append("Aplico essas mudanças?")
    return "\n".join(lines)


def format_import_applied(diff) -> str:
    parts = [
        f"{len(diff.changed)} alteradas",
        f"{len(diff.new)} novas",
        f"{len(diff.zeroed)} zeradas",
        f"{len(diff.outside)} fora da política",
    ]
    return "✅ <b>Posição atualizada</b> com a planilha da B3: " + ", ".join(parts) + "."


# ------------------------------------------------------------ /carteira e /metas
def _class_lines(goal) -> list[str]:
    total = goal.current_value
    lines = []
    for cls, target in goal.class_targets.items():
        value = sum((a.value for a in goal.assets if a.class_code == cls), Decimal(0))
        share = value / total if total else Decimal(0)
        lines.append(f"   {CLASS_NAMES.get(cls, cls)}: {brl(value)} · {pct(share)} (meta {pct(target)})")
    return lines


def format_portfolio(policy, outside: list[tuple[str, Optional[Decimal]]]) -> str:
    """Valor por objetivo e % por classe vs meta. `outside`: posições sem objetivo (código, valor em R$)."""
    goals = sorted(policy.goals, key=lambda g: (g.priority, g.code))
    total = sum((g.current_value for g in goals), Decimal(0)) + sum((v for _, v in outside if v), Decimal(0))
    lines = [f"💼 <b>Carteira — {brl(total)}</b>", ""]
    for i, g in enumerate(goals, start=1):
        meta = f" (meta {brl(g.target_amount)})" if g.target_amount else ""
        lines.append(f"<b>{i}. {escape(g.name)}</b>: {brl(g.current_value)}{meta}")
        if g.class_targets:
            lines += _class_lines(g)
    if outside:
        lines += ["", "<b>Fora da política</b> (não recebem aporte até entrarem no politica.yaml):"]
        for code, value in outside:
            lines.append(f"• {escape(code)}: {brl(value) if value is not None else 'sem cotação'}")
    return "\n".join(lines)


def format_goals(policy, today) -> str:
    """Progresso de cada objetivo e o aporte mensal que as metas pedem."""
    from app.invest.engine import months_until, required_monthly

    lines = ["🎯 <b>Metas</b>", ""]
    monthly_total = Decimal(0)
    for g in sorted(policy.goals, key=lambda g: (g.priority, g.code)):
        lines.append(f"<b>{escape(g.name)}</b>")
        current = g.current_value
        if g.kind == "reserva":
            missing = max(Decimal(0), g.target_amount - current)
            if missing:
                lines.append(f"   faltam {brl(missing)} ({pct(current / g.target_amount)} de {brl(g.target_amount)})")
            else:
                lines.append(f"   completa ({brl(current)})")
        elif g.kind == "mensal":
            done = g.target_amount is not None and current >= g.target_amount
            goal = f" · meta {brl(g.target_amount)}" if g.target_amount else ""
            if done:
                lines.append(f"   meta atingida ({brl(current)})")
            else:
                monthly_total += g.monthly_amount
                lines.append(f"   {brl(g.monthly_amount)}/mês · guardado {brl(current)}{goal}")
        elif g.kind == "datada":
            months = months_until(today, g.target_date)
            needed = required_monthly(g.target_amount, current, months, g.expected_real_return_aa)
            monthly_total += needed
            when = f"{g.target_date:%m/%Y}"
            if needed:
                lines.append(f"   {brl(current)} de {brl(g.target_amount)} · precisa de {brl(needed)}/mês até {when}")
            else:
                lines.append(f"   {brl(current)} de {brl(g.target_amount)} · no ritmo pra {when}")
        else:
            if g.target_amount:
                lines.append(f"   patrimônio {brl(current)} de {brl(g.target_amount)} ({pct(current / g.target_amount)})")
            else:
                lines.append(f"   patrimônio {brl(current)}")
            if g.income_yield_aa and g.target_amount:
                income_now = current * g.income_yield_aa / 12
                income_goal = g.target_amount * g.income_yield_aa / 12
                lines.append(f"   renda que isso já pagaria: ~{brl(income_now)}/mês de {brl(income_goal)}/mês")
        lines.append("")
    lines.append(f"Metas mensais e datadas pedem {brl(monthly_total)}/mês (fora a reserva e o longo prazo).")
    return "\n".join(lines)
