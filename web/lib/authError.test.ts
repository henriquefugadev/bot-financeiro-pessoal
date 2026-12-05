import { describe, expect, it } from "vitest";
import { loginErrorMessage } from "./authError";

describe("loginErrorMessage", () => {
  it("separa cada causa", () => {
    expect(loginErrorMessage(null)).toBeNull();
    expect(loginErrorMessage({ code: "invalid_credentials", message: "Invalid login credentials" })).toBe(
      "E-mail ou senha incorretos.",
    );
    expect(loginErrorMessage({ code: "email_not_confirmed", message: "Email not confirmed" })).toMatch(/confirmado/);
    expect(loginErrorMessage({ message: "Invalid API key" })).toMatch(/chave do Supabase/);
    expect(loginErrorMessage({ code: "email_provider_disabled", message: "Email logins are disabled" })).toMatch(/desligado/);
    expect(loginErrorMessage({ status: 429, message: "rate" })).toMatch(/Muitas tentativas/);
    expect(loginErrorMessage({ message: "algo novo" })).toBe("Não foi possível entrar: algo novo");
  });
});
