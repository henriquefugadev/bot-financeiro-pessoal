"use client";

import { Card, ErrorBox, SectionTitle, Skeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import { brl, longDate, num, pct } from "@/lib/format";
import type { ClassRow, GoalPortfolio, GoalProgress, Goals, Portfolio } from "@/lib/types";

export default function PortfolioPage() {
  const { data, error, mutate } = useApi<Portfolio>("/api/portfolio");
  const { data: goals } = useApi<Goals>("/api/goals");
  const progress = new Map((goals?.goals ?? []).map((g) => [g.code, g]));

  if (error) return <ErrorBox error={error} retry={() => mutate()} />;
  if (!data) return <Skeleton lines={6} />;
  if (data.error) return <Card className="p-5">{data.error}</Card>;

  return (
    <>
      <header className="mb-6">
        <p className="text-muted">Carteira</p>
        <p className="text-4xl font-semibold">{brl(data.total)}</p>
        {data.prices_to && (
          <p className="mt-1 text-sm text-muted">
            Cotações de {data.prices_from && data.prices_from !== data.prices_to ? `${longDate(data.prices_from)} a ` : ""}
            {longDate(data.prices_to)}
          </p>
        )}
      </header>

      <div className="grid gap-4 lg:grid-cols-2">
        {data.goals.map((g) => <GoalCard key={g.code} goal={g} progress={progress.get(g.code)} />)}
      </div>

      {goals && num(goals.monthly_total) > 0 && (
        <p className="mt-6 px-1 text-muted">
          As metas mensais e com data pedem <span className="font-semibold text-ink">{brl(goals.monthly_total)}/mês</span>, fora a reserva e o longo prazo.
        </p>
      )}

      {data.outside.length > 0 && (
        <>
          <SectionTitle>Fora da política</SectionTitle>
          <Card className="p-4">
            <p className="mb-3 text-sm text-muted">Estão na carteira, mas não recebem aporte até entrarem no politica.yaml.</p>
            <ul className="space-y-1">
              {data.outside.map((o) => (
                <li key={o.code} className="flex justify-between"><span>{o.code}</span>
                  <span className="font-semibold">{o.value === null ? "sem cotação" : brl(o.value)}</span></li>
              ))}
            </ul>
          </Card>
        </>
      )}
      <p className="mt-8 px-1 text-sm text-muted">
        Situação calculada a partir da política de vocês. Pra saber onde aportar, use /aporte no Telegram.
      </p>
    </>
  );
}

function GoalCard({ goal, progress }: { goal: GoalPortfolio; progress?: GoalProgress }) {
  return (
    <Card className="p-5">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="font-semibold">{goal.name}</h2>
        <p className="font-semibold">{brl(goal.value)}</p>
      </div>
      <GoalStatus goal={goal} progress={progress} />
      {goal.classes.length > 0 && (
        <div className="mt-4 space-y-3">
          {goal.classes.map((c) => <ClassBar key={c.code} c={c} />)}
        </div>
      )}
    </Card>
  );
}

function GoalStatus({ goal, progress: p }: { goal: GoalPortfolio; progress?: GoalProgress }) {
  const share = goal.progress ? Math.min(1, num(goal.progress)) : null;
  let text = "";
  if (p?.kind === "reserva") text = num(p.missing) > 0 ? `Faltam ${brl(p.missing)} de ${brl(p.target_amount)}` : "Reserva completa";
  else if (p?.kind === "mensal") text = p.done ? "Meta atingida" : `${brl(p.monthly_amount)}/mês${p.target_amount ? ` até ${brl(p.target_amount)}` : ""}`;
  else if (p?.kind === "datada")
    text = num(p.needed_monthly) > 0
      ? `Precisa de ${brl(p.needed_monthly)}/mês pra ${brl(p.target_amount)} até ${p.target_date?.slice(5, 7)}/${p.target_date?.slice(0, 4)}`
      : "No ritmo certo pra data";
  else if (p?.kind === "longo_prazo" && p.income_goal)
    text = `Já pagaria ~${brl(p.income_now, { cents: false })}/mês de ${brl(p.income_goal, { cents: false })}/mês`;
  return (
    <div className="mt-1">
      {text && <p className="text-sm text-muted">{text}</p>}
      {share !== null && (
        <div className="mt-2 flex items-center gap-2">
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line" aria-hidden>
            <div className="h-full rounded-full bg-gain" style={{ width: `${share * 100}%` }} />
          </div>
          <span className="text-sm text-muted">{pct(goal.progress)}</span>
        </div>
      )}
    </div>
  );
}

/** Classe: barra cheia = % atual dentro do objetivo; o risco vertical marca a meta. */
function ClassBar({ c }: { c: ClassRow }) {
  const share = Math.min(1, num(c.share));
  const target = Math.min(1, num(c.target));
  const diff = num(c.share) - num(c.target);
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span>{c.name}</span>
        <span>
          <span className="font-semibold">{pct(c.share)}</span>
          <span className="text-muted"> de {pct(c.target)} {Math.abs(diff) >= 0.01 ? (diff < 0 ? "(abaixo)" : "(acima)") : ""}</span>
        </span>
      </div>
      <div className="relative mt-1 h-2 rounded-full bg-line" role="img" aria-label={`${c.name}: ${pct(c.share)} de meta ${pct(c.target)}`}>
        <div className="h-full rounded-full bg-pen" style={{ width: `${share * 100}%` }} />
        <div className="absolute -top-1 h-4 w-0.5 bg-ink" style={{ left: `calc(${target * 100}% - 1px)` }} />
      </div>
    </div>
  );
}
