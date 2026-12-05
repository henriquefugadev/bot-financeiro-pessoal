// Erro do Supabase Auth -> mensagem pro usuário. Cada causa com a sua frase, pra não
// confundir "senha errada" com "e-mail não confirmado" ou "chave do site errada".

export function loginErrorMessage(err: { code?: string; message?: string; status?: number } | null): string | null {
  if (!err) return null;
  const code = err.code ?? "";
  const msg = (err.message ?? "").toLowerCase();
  if (code === "invalid_credentials" || msg === "invalid login credentials") return "E-mail ou senha incorretos.";
  if (code === "email_not_confirmed" || msg.includes("email not confirmed")) {
    return "Este e-mail ainda não foi confirmado. No Supabase, recrie a conta marcando \"Auto Confirm User\".";
  }
  if (code === "email_provider_disabled" || msg.includes("email logins are disabled")) {
    return "O login por e-mail está desligado no Supabase (Authentication → Sign In / Providers → Email).";
  }
  if (code === "user_banned") return "Esta conta está bloqueada no Supabase.";
  if (code === "over_request_rate_limit" || code === "over_email_send_rate_limit" || err.status === 429) {
    return "Muitas tentativas seguidas. Espere um minuto e tente de novo.";
  }
  if (msg.includes("invalid api key") || msg.includes("no api key")) {
    return "O site está com a chave do Supabase errada (NEXT_PUBLIC_SUPABASE_ANON_KEY no Vercel).";
  }
  if (msg.includes("failed to fetch") || msg.includes("network")) {
    return "Sem conexão com o Supabase. Confira a internet e tente de novo.";
  }
  return `Não foi possível entrar: ${err.message ?? "erro desconhecido"}`;
}
