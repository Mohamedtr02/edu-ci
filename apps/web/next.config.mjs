/** @type {import('next').NextConfig} */
// Lu au moment du build : après un changement d'API_ORIGIN, il faut reconstruire le site.
const rawOrigin = (process.env.API_ORIGIN || "http://127.0.0.1:8000").trim().replace(/\/+$/, "");
const API_ORIGIN = /^https?:\/\//.test(rawOrigin) ? rawOrigin : `https://${rawOrigin}`;

const dev = process.env.NODE_ENV !== "production";

// Politique de sécurité du contenu : rien ne se charge depuis un autre site, le site ne peut pas être affiché dans le
// cadre d'un site tiers (clickjacking), pas de plugins. 'unsafe-inline' reste nécessaire aux scripts de démarrage de
// Next.js et aux styles de KaTeX ; 'unsafe-eval' et ws: ne servent qu'au rechargement à chaud en développement.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  `connect-src 'self'${dev ? " ws: wss:" : ""}`,
  "frame-src 'self' blob:",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'self'",
  ...(dev ? [] : ["upgrade-insecure-requests"]),
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Frame-Options", value: "SAMEORIGIN" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
  ...(dev ? [] : [{ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" }]),
];

const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  // Dépôt de documents pédagogiques (25 Mo max côté API) : la limite par défaut du proxy est de 10 Mo.
  experimental: { middlewareClientMaxBodySize: "30mb" },
  // Le navigateur ne parle qu'à Next.js : /api/* est relayé vers FastAPI.
  // Cookie de session same-origin, pas de CORS, l'URL de l'API reste privée.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` }];
  },
};

export default nextConfig;
