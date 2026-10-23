import PublicShell from "@/components/PublicShell";

export const metadata = { title: "Confidentialité" };

export default function Page() {
  return (
    <PublicShell>
      <h1>Confidentialité</h1>
      <div className="alert info">Version de travail du MVP : ce texte doit être relu par un juriste avant tout lancement public (protection des données des mineurs).</div>
      <div className="stack mt">
        <p>Nous collectons le minimum nécessaire : nom, adresse e-mail, niveau scolaire, et les données d&apos;apprentissage (tentatives d&apos;exercices, séances, résultats).</p>
        <p>Un parent ne voit les données d&apos;un enfant qu&apos;après acceptation de l&apos;association par l&apos;élève. Un enseignant ne voit que les élèves de ses classes.</p>
        <p>Les mots de passe sont stockés sous forme hachée. Les questions posées au tuteur IA ne doivent pas contenir d&apos;informations personnelles.</p>
        <p>Les enregistrements vocaux ne font pas partie de cette version. Leur durée de conservation sera définie avant leur introduction.</p>
      </div>
    </PublicShell>
  );
}
