# Mettre Edu-CI en ligne gratuitement (pour les tests)

Deux comptes gratuits, tous deux ouverts avec ton compte GitHub :

| Service | Rôle | Gratuit |
|---|---|---|
| [Neon](https://neon.com) | base de données PostgreSQL | oui, sans date d'expiration |
| [Render](https://render.com) | le site (Next.js) et l'API (FastAPI), déployés depuis GitHub | oui |

À savoir sur l'offre gratuite de Render : un service sans visite pendant 15 minutes **s'endort**. La première visite
suivante prend alors **environ 1 minute** (le site, puis l'API, se réveillent). Ensuite tout est normal. C'est fait pour
tester, pas pour des élèves en production.

## Étape 1 — La base de données (Neon), 3 minutes

1. Va sur <https://neon.com>, clique **Sign up**, choisis **Continue with GitHub**.
2. Crée un projet : nom `edu-ci`, région **Europe (Frankfurt)** (la plus proche de la Côte d'Ivoire), version Postgres proposée par défaut.
3. Sur la page du projet, clique **Connect**. Copie l'adresse qui commence par `postgresql://…` (garde-la de côté :
   c'est un mot de passe, ne la publie nulle part).

## Étape 2 — Le site et l'API (Render), 10 minutes

1. Va sur <https://render.com>, **Get Started**, **GitHub**. Autorise Render à lire le dépôt `edu-ci`.
2. Dans le tableau de bord : **New +** → **Blueprint**. Choisis le dépôt `Mohamedtr02/edu-ci`.
   Render lit le fichier `render.yaml` et propose trois services : `edu-ci-api`, `edu-ci-web` et `edu-ci-latex`
   (compilation PDF des leçons LaTeX ; son jeton est généré et partagé automatiquement avec l'API).
3. Render demande deux valeurs :
   - **DATABASE_URL** : colle l'adresse Neon de l'étape 1.
   - **SEED_PASSWORD** : invente le mot de passe des comptes de démonstration (au moins 10 caractères).
     Il remplace `Demo12345!`, qui est public : sans cela, n'importe qui pourrait entrer en administrateur
     et consommer tes crédits d'IA.
4. Clique **Apply**. Le premier déploiement prend 5 à 10 minutes (jusqu'à 20 minutes pour `edu-ci-latex`, qui met en
   cache les packages LaTeX). Sur l'offre gratuite, une compilation PDF prend environ 1 minute.
5. Quand les deux services sont **Live**, ouvre `edu-ci-api` et regarde son adresse en haut (ex. `https://edu-ci-api.onrender.com`).
   - Si elle est exactement `https://edu-ci-api.onrender.com` : rien à faire.
   - Sinon (Render ajoute un suffixe quand le nom est déjà pris) : ouvre `edu-ci-web` → **Environment** →
     modifie **API_ORIGIN** avec la bonne adresse → **Save, rebuild and deploy**.
6. Ouvre l'adresse de `edu-ci-web` (ex. `https://edu-ci-web.onrender.com`) : c'est ton site.

## Étape 3 — Premiers pas sur le site en ligne

Comptes créés automatiquement, avec le mot de passe choisi à l'étape 2 (SEED_PASSWORD) :

| Profil | E-mail |
|---|---|
| Administrateur | `admin@example.com` |
| Enseignant de maths (professeur principal) | `prof@example.com` |
| Enseignante de français | `prof.francais@example.com` |
| Élève (3ème) | `eleve@example.com` |
| Parent | `parent@example.com` |

1. Connecte-toi en **administrateur** → **Intelligence artificielle** : colle tes clés API (elles sont chiffrées dans
   la base Neon), choisis le fournisseur et le modèle, clique **Tester**, puis **Enregistrer**.
   Les clés saisies sur ton PC ne sont pas copiées : la base en ligne est une autre base.
2. **Documents pédagogiques** : dépose des cours, sujets et corrigés (PDF avec du texte, Word, TXT).
3. Connecte-toi en **élève** → **Tuteur IA** pour tester.

## Mettre à jour le site en ligne

Chaque fois que du code est envoyé sur la branche `main` du dépôt GitHub, Render redéploie automatiquement
les deux services (les migrations de la base s'appliquent toutes seules au démarrage de l'API).

## Si quelque chose ne marche pas

| Symptôme | Que faire |
|---|---|
| Page blanche ou erreur à la connexion juste après une longue pause | attendre 1 minute (réveil des services), recharger |
| « Connexion impossible » permanente | Render → `edu-ci-web` → **Environment** : vérifier **API_ORIGIN** (adresse exacte de l'API), puis redéployer |
| L'API ne démarre pas (`edu-ci-api` → **Logs**) | vérifier **DATABASE_URL** (adresse Neon complète, avec `?sslmode=require`) |
| « Compiler le PDF » échoue avec « injoignable » | le service `edu-ci-latex` se réveille : réessayer une minute plus tard ; sinon vérifier **COMPILER_URL** de `edu-ci-api` (adresse exacte de `edu-ci-latex`) |
| Le tuteur répond « mode local » | administrateur → Intelligence artificielle : saisir une clé et activer un fournisseur |

Important : ne change jamais **SECRET_KEY** dans Render (il chiffre les clés d'IA enregistrées) ;
si cela arrive, il suffit de ressaisir les clés.
