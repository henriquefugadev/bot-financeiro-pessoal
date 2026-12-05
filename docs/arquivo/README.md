# Arquivo

Planos e specs gerados em set/2026 por agentes (superpowers). **Já foram executados
ou substituídos** — ficam aqui só como histórico. Não use como referência do código atual.

- `2026-09-04-webhook-security-*`: abordagem de bypass do Vercel na URL do webhook.
  Substituída: o webhook agora usa o domínio de produção (sem bypass) + header
  `X-Telegram-Bot-Api-Secret-Token`. O segredo que estava escrito aqui foi removido —
  ele vazou no repositório público e precisa ser trocado.
- `2026-09-06-etapa1.4-receipt-flow-logging.md`: reescrito na refatoração da Fase 1 (out/2026).
- `2026-09-04-fase3-dashboard-*`: dashboard começado antes da hora; retomar na Fase 3.
