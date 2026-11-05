import PublicShell from "@/components/PublicShell";
import Link from "next/link";

const PILLARS = [
  ["Apprendre", "Cours par niveau, matière et chapitre, exercices corrigés et tuteur qui guide avec des indices plutôt que de donner la réponse."],
  ["S'organiser", "Un emploi du temps de révision manuel ou automatique, qui tient compte de tes cours, de tes disponibilités et de tes échéances."],
  ["Se préparer", "Chaque devoir génère un parcours J-5 à J, et les examens blancs chronométrés révèlent les notions à revoir."],
  ["Progresser", "Un suivi clair des résultats, des difficultés récurrentes et des séances réalisées, pour l'élève, ses parents et ses enseignants."],
];

const ROLES = [
  ["Élève", "Cours, exercices, planning, devoirs, examens blancs, progression."],
  ["Parent", "Résultats, planning et créneaux de travail imposés, objectifs hebdomadaires."],
  ["Enseignant", "Classes, devoirs avec préparation obligatoire, examens blancs, résultats collectifs."],
  ["Établissement", "Classes et enseignants, comptes élèves, codes pour les parents, statistiques de l'établissement."],
];

export default function Home() {
  return (
    <PublicShell>
      <section className="hero">
        <p className="badge warn">Côte d&apos;Ivoire · BEPC · Baccalauréat</p>
        <h1>Apprendre, s&apos;organiser, réussir ses examens.</h1>
        <p className="lead">
          Edu-CI réunit cours, planning de révision intelligent, devoirs préparés à l&apos;avance et examens blancs, avec un espace pour
          l&apos;élève, ses parents et ses enseignants.
        </p>
        <div className="row">
          <Link className="btn primary" href="/register">Commencer gratuitement</Link>
          <Link className="btn" href="/login">J&apos;ai déjà un compte</Link>
        </div>
      </section>
      <section className="grid cols-2" aria-label="Fonctionnalités">
        {PILLARS.map(([t, d]) => (
          <article className="card" key={t}>
            <h2>{t}</h2>
            <p className="muted">{d}</p>
          </article>
        ))}
      </section>
      <section className="mt" aria-label="Profils">
        <h2>Un espace pour chaque profil</h2>
        <div className="grid cols-2">
          {ROLES.map(([t, d]) => (
            <article className="card soft" key={t}>
              <h3>{t}</h3>
              <p className="small">{d}</p>
            </article>
          ))}
        </div>
        <p className="mt"><Link href="/inscrire-etablissement">Vous dirigez un établissement ? Inscrivez-le sur Edu-CI →</Link></p>
      </section>
      <section className="card mt">
        <h2>Pensé pour la réalité du terrain</h2>
        <p className="muted">
          Interface légère, adaptée aux téléphones et aux connexions limitées. Les dates d&apos;examens ne sont présentées comme officielles
          que lorsqu&apos;une source officielle est citée. Le planning est toujours vérifié par des règles : il ne supprime jamais
          silencieusement une séance importante.
        </p>
      </section>
    </PublicShell>
  );
}
