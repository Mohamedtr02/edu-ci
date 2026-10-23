# Edu-CI — périmètre du MVP, décisions et suite

## 1. Ce qui est livré (phases 1 à 5 du rapport de conception, version web)

| Phase | Contenu | État |
|---|---|---|
| 1 Socle | monorepo, Next.js, FastAPI, PostgreSQL, Alembic, tests, proxy same-origin | ✅ |
| 2 Comptes | inscription/connexion, 4 rôles, association parent-enfant avec accord de l'élève, classes à code d'invitation, contrôle d'accès serveur | ✅ |
| 3 Parcours pédagogique | matières, cours, leçons, exercices corrigés, tentatives, progression, notions à revoir | ✅ |
| 4 Planning et devoirs | planning manuel (détection de conflits), disponibilités, objectif hebdo, planning automatique vérifié par règles, créneaux imposés par le parent, devoirs, parcours J-5 → J, recalcul à la modification, notifications et rappels | ✅ |
| 5 Examens et IA | calendrier officiel sourcé, examens blancs (élève et enseignant), correction et notions à revoir, tuteur à indices, bibliothèque de documents (cours, sujets, corrigés) exploitée par RAG, fournisseur d'IA modifiable à chaud par l'administrateur | ✅ (IA générative : désactivée tant qu'aucune clé n'est saisie) |
| 6 Android | Expo, stockage local, synchronisation hors ligne | ⏳ non commencé |
| 7 Oral et lancement | anglais oral, tests vocaux, durcissement | ⏳ non commencé |

## 2. Choix de conception à connaître

- **Planning** : le moteur de règles (`services/planner.py`) place d'abord les préparations de devoirs, puis les révisions des matières les plus fragiles, uniquement dans les plages « disponible », sans chevaucher une plage occupée ni une séance existante. L'utilisateur voit une proposition et la valide : rien n'est enregistré sans accord. Un conflit manuel renvoie la liste des chevauchements et demande une confirmation explicite.
- **Priorités** (section 4.6 du rapport, à valider) : obligations fixes > devoirs/examens > contraintes parent/enseignant > objectifs > préférences de l'élève. Un créneau imposé par un parent ne peut pas être déplacé par l'élève, qui peut le marquer fait ou demander un changement (notification au parent).
- **Dates officielles** : une entrée « confirmée » exige une date de début et une URL de source ; sinon elle est affichée « À confirmer ». Aucune date n'est préremplie : les entrées de démonstration (BEPC et BAC de l'année suivante) sont volontairement non confirmées. À saisir par un administrateur depuis une source officielle.
- **Vie privée** : un parent ne voit les données d'un enfant qu'après acceptation ; un enseignant ne voit que ses classes ; la réponse à une demande d'association est identique que le compte existe ou non (pas d'énumération d'e-mails).
- **Enseignants** : un enseignant = une matière ; dans une classe, une matière = un enseignant. Le créateur de la classe en est le professeur principal (il gère les élèves et l'équipe) ; ses collègues la rejoignent avec le code enseignants. Chacun crée devoirs, examens blancs et cours dans sa seule matière et voit les résultats de sa matière.
- **Tuteur IA** : mode local par défaut. Il s'appuie sur les documents déposés par l'administrateur (RAG) et cite ses sources. Pour un exercice de la plateforme pas encore tenté, il guide sans donner la réponse ; pendant un examen blanc, il refuse d'aider sur ses questions. Le fournisseur et le modèle se changent à tout moment dans l'administration. Les contenus non validés sont signalés dans l'interface.
- **Authentification** : mots de passe hachés avec Argon2, JWT en cookie `httpOnly` (`SameSite=Lax`), limite de 5 échecs de connexion par 15 min et par e-mail.

## 3. Avant la production (non fait volontairement)

1. `ENVIRONMENT=production`, `SECRET_KEY` aléatoire (l'API refuse de démarrer avec la valeur par défaut), `COOKIE_SECURE=true`, HTTPS.
2. Remplacer les mots de passe d'exemple ; ne jamais lancer `seed` en production (bloqué par le code).
3. Limite de débit partagée (Redis ou reverse proxy) : la limite actuelle est en mémoire du processus.
4. Sauvegardes PostgreSQL et **test de restauration**.
5. Relecture juridique : confidentialité et conditions sont des textes de travail ; données de mineurs, consentement parental, durée de conservation.
6. Relecture pédagogique : les cours fournis sont des exemples (niveau 3ème, maths/français/anglais) marqués « à valider » tant qu'un administrateur ne les a pas validés.
7. Planifier `python -m app.cli reminders` une fois par jour (cron / tâche planifiée).
8. Protection CSRF supplémentaire si l'API est un jour exposée sur un domaine différent du site (aujourd'hui same-origin + `SameSite=Lax`).
9. Sauvegarder `backend/storage/` (fichiers des documents pédagogiques) avec la base. Vérifier les droits de diffusion des sujets et corrigés déposés.
10. Au-delà de quelques dizaines de milliers de passages, passer la recherche sémantique sur `pgvector` (aujourd'hui : vecteurs en JSON, calcul en mémoire).

## 4. Points à confirmer (section 18.2 du rapport)

Nom et identité visuelle définitifs · niveaux et matières prioritaires · règles de priorité parent/enseignant/élève · degré d'automatisation des préparations obligatoires · fournisseur d'IA et budget · modèle économique · conservation des données et des enregistrements vocaux · calendrier de lancement et équipe.

## 5. Suite recommandée

1. Faire relire les cours de démonstration par un enseignant, puis étendre le contenu (niveaux et matières prioritaires).
2. Test avec un petit groupe (élèves, un parent, un enseignant) avant d'élargir.
3. Phase 6 : application Expo réutilisant l'API (`Authorization: Bearer` déjà supporté), contenus téléchargeables avec identifiant et version (`courses.version` existe), file de synchronisation idempotente.
4. Phase 7 : oral/anglais, une fois la politique de conservation des enregistrements décidée.
