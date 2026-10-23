import PublicShell from "@/components/PublicShell";

export const metadata = { title: "Conditions d'utilisation" };

export default function Page() {
  return (
    <PublicShell>
      <h1>Conditions d&apos;utilisation</h1>
      <div className="alert info">Version de travail du MVP : à faire valider avant le lancement public.</div>
      <div className="stack mt">
        <p>Edu-CI est un outil d&apos;accompagnement scolaire. Il ne remplace ni l&apos;enseignant ni les sources officielles.</p>
        <p>Les contenus de démonstration doivent être validés par un enseignant avant usage réel. Un cours porte la mention « validé » lorsqu&apos;un administrateur l&apos;a relu.</p>
        <p>Les réponses du tuteur IA peuvent contenir des erreurs : vérifie-les avec ton cours et ton enseignant.</p>
        <p>Les dates d&apos;examens ne sont officielles que lorsqu&apos;une source est citée ; sinon elles sont marquées « à confirmer ».</p>
      </div>
    </PublicShell>
  );
}
