import type { Metadata, Viewport } from "next";
import "katex/dist/katex.min.css";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";
import { ChildProvider } from "@/lib/child";

export const metadata: Metadata = {
  title: { default: "Edu-CI — Apprendre, s'organiser, réussir", template: "%s · Edu-CI" },
  description: "Plateforme éducative pour les élèves, parents et enseignants de Côte d'Ivoire : cours, planning intelligent, devoirs et examens blancs.",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body>
        <a className="skip" href="#contenu">Aller au contenu</a>
        <AuthProvider>
          <ChildProvider>{children}</ChildProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
