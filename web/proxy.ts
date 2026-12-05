import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

// Sem sessão, toda página manda pro /login. É só a porta da frente: quem protege os dados
// de verdade é o backend, que valida o token em cada chamada de /api.
export async function proxy(request: NextRequest) {
  // só no `next dev` com o backend fictício (backend/scripts/dev_web.py)
  if (process.env.NODE_ENV === "development" && process.env.DEV_NO_AUTH === "1") return NextResponse.next();
  let response = NextResponse.next({ request });
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  const isLogin = request.nextUrl.pathname.startsWith("/login");
  if (!url || !key) {
    return isLogin ? response : NextResponse.redirect(new URL("/login?erro=config", request.url));
  }

  const supabase = createServerClient(url, key, {
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (cookies) => {
        cookies.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        cookies.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
      },
    },
  });
  const { data } = await supabase.auth.getUser();

  if (!data.user && !isLogin) {
    const to = new URL("/login", request.url);
    return NextResponse.redirect(to);
  }
  if (data.user && isLogin) return NextResponse.redirect(new URL("/", request.url));
  return response;
}

export const config = {
  // /api vai direto pro backend (que tem o próprio login); arquivos estáticos ficam de fora
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico|icon.svg|manifest.webmanifest).*)"],
};
