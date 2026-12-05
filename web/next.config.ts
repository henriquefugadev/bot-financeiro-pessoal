import type { NextConfig } from "next";

// O backend (FastAPI, projeto Vercel do bot) responde em /api/*. O rewrite deixa tudo na
// mesma origem: sem CORS e sem expor outra URL no navegador.
const backend = (process.env.BACKEND_URL || "http://localhost:8000").replace(/\/$/, "");

const config: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
  poweredByHeader: false,
};

export default config;
