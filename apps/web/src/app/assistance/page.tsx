import PublicShell from "@/components/PublicShell";

export const metadata = { title: "Assistance" };

export default function Page() {
  return (
    <PublicShell>
      <h1>Assistance</h1>
      <div className="stack">
        <p><strong>Je n&apos;arrive pas à me connecter.</strong> Vérifie l&apos;adresse e-mail et le mot de passe. Après 5 essais échoués, attends quelques minutes.</p>
        <p><strong>Mon parent veut suivre ma progression.</strong> Il envoie une demande depuis son compte ; tu l&apos;acceptes dans « Parents ».</p>
        <p><strong>Comment rejoindre la classe de mon enseignant ?</strong> Saisis le code à 6 caractères donné par l&apos;enseignant dans « Ma classe ».</p>
        <p><strong>Une erreur dans un cours ?</strong> Signale-la à ton enseignant ; les contenus sont relus et corrigés par l&apos;équipe pédagogique.</p>
      </div>
    </PublicShell>
  );
}
