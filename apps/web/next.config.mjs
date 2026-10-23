/** @type {import('next').NextConfig} */
// Lu au moment du build : après un changement d'API_ORIGIN, il faut reconstruire le site.
const rawOrigin = (process.env.API_ORIGIN || "http://127.0.0.1:8000").trim().replace(/\/+$/, "");
const API_ORIGIN = /^https?:\/\//.test(rawOrigin) ? rawOrigin : `https://${rawOrigin}`;

const nextConfig = {
  reactStrictMode: true,
  // Dépôt de documents pédagogiques (25 Mo max côté API) : la limite par défaut du proxy est de 10 Mo.
  experimental: { middlewareClientMaxBodySize: "30mb" },
  // Le navigateur ne parle qu'à Next.js : /api/* est relayé vers FastAPI.
  // Cookie de session same-origin, pas de CORS, l'URL de l'API reste privée.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` }];
  },
};

export default nextConfig;
