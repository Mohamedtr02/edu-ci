import PublicShell from "@/components/PublicShell";
import SupportForm from "@/components/SupportForm";

export const metadata = { title: "Assistance" };

export default function Page() {
  return (
    <PublicShell>
      <h1>Assistance</h1>
      <div className="stack">
        <p><strong>Je n&apos;arrive pas à me connecter.</strong> Vérifie l&apos;adresse e-mail et le mot de passe. Après 5 essais échoués, attends quelques minutes. Mot de passe oublié ? Utilise le lien « Mot de passe oublié » de la page de connexion.</p>
        <p><strong>Je n&apos;ai plus accès à mon adresse e-mail.</strong> Écris-nous avec le formulaire ci-dessous : l&apos;assistance vérifiera ton identité avant toute modification.</p>
        <p><strong>Mon parent veut suivre ma progression.</strong> Il envoie une demande depuis son compte ; tu l&apos;acceptes dans « Parents ».</p>
        <p><strong>Comment rejoindre la classe de mon enseignant ?</strong> Saisis le code à 6 caractères donné par l&apos;enseignant dans « Ma classe ».</p>
        <p><strong>Une erreur dans un cours ?</strong> Signale-la à ton enseignant ; les contenus sont relus et corrigés par l&apos;équipe pédagogique.</p>
      </div>
      <div style={{ marginTop: "1.5rem" }}>
        <SupportForm />
      </div>
    </PublicShell>
  );
}
