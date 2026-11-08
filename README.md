# Edu-CI — plateforme éducative pour la Côte d'Ivoire

MVP web : **Next.js + TypeScript** (frontend), **FastAPI + SQLAlchemy** (API), **PostgreSQL**, migrations **Alembic**.
Android (Expo) viendra ensuite en réutilisant la même API.

## Ce que fait le MVP

| Espace | Fonctions |
|---|---|
| **Élève** | cours par niveau/matière, exercices corrigés, tuteur IA à indices progressifs, planning manuel et automatique, devoirs avec parcours de préparation J-5 → J, examens blancs chronométrés, progression, calendrier des examens officiels |
| **Parent** | association à un enfant (acceptée par l'enfant), résultats, devoirs à venir, créneaux de travail imposés, objectif hebdomadaire, disponibilités |
| **Enseignant** | **une matière par enseignant, un enseignant par matière dans chaque classe** ; classes avec code élèves et code enseignants (les collègues des autres matières rejoignent la classe pour leur discipline), devoirs et examens blancs dans sa matière (préparation obligatoire ou non, recalcul à la modification, historique), résultats de sa matière, création de cours/leçons/exercices |
| **Administrateur** | comptes (dont la matière des enseignants), **bibliothèque de documents pédagogiques** (cours, sujets d'examen, corrigés) exploitée par le tuteur IA (RAG), **choix du fournisseur d'IA à tout moment** (Anthropic, OpenAI, Mistral, Gemini, DeepSeek, Groq, ou toute API compatible OpenAI), validation des cours, calendrier officiel (une date n'est « officielle » qu'avec une source citée), rappels, statistiques |

Règles de conception respectées : droits vérifiés côté serveur, jamais de suppression silencieuse d'une séance importante (conflits signalés), préparation obligatoire qui ne bloque pas l'accès aux cours, clés d'IA uniquement côté serveur (chiffrées en base), limite quotidienne de messages IA, aucune réponse d'examen blanc accessible pendant l'épreuve.

**Mise en ligne gratuite pour tester (Render + Neon) : voir [docs/DEPLOIEMENT.md](docs/DEPLOIEMENT.md).**

## Démarrage rapide (Windows PowerShell)

Prérequis : Python 3.11+, Node.js 20.9+, Docker Desktop.

```powershell
cd $HOME\edu-ci

# 1. Base de données
docker compose -f infra/docker-compose.yml up -d

# 2. API (première fenêtre)
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # si bloqué : Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
pip install -e ".[dev]"
Copy-Item .env.example .env
alembic upgrade head                   # crée les tables
python -m app.cli seed                 # données de démonstration
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 3. Site (deuxième fenêtre)
cd $HOME\edu-ci\apps\web
npm install
npm run dev
```

Ouvrir <http://localhost:3000>. Documentation interactive de l'API : <http://127.0.0.1:8000/docs>.

macOS / Linux : mêmes commandes, avec `source .venv/bin/activate` et `cp` à la place de `Copy-Item`.

### Comptes de démonstration

Mot de passe commun : `Demo12345!` (démo uniquement ; le seed refuse de s'exécuter si `ENVIRONMENT=production`).

| Profil | E-mail |
|---|---|
| Élève (3ème) | `eleve@example.com` |
| Parent (déjà associé à l'élève) | `parent@example.com` |
| Enseignant de mathématiques (professeur principal de la classe démo) | `prof@example.com` |
| Enseignante de français (même classe) | `prof.francais@example.com` |
| Administrateur | `admin@example.com` |

Code élèves de la classe de démonstration : `DEMO3A`. Le code enseignants est affiché par `python -m app.cli seed` et dans la page de la classe.

## Architecture

```
navigateur ── http://localhost:3000 ──▶ Next.js ── /api/* (proxy) ──▶ FastAPI :8000 ──▶ PostgreSQL (127.0.0.1:5433)
                                                                        └──▶ fournisseur d'IA choisi par l'administrateur
```

Le navigateur ne parle qu'à Next.js : `/api/*` est relayé vers FastAPI (`apps/web/next.config.mjs`). La session est un cookie `httpOnly` same-origin (pas de jeton dans `localStorage`, pas de CORS en usage normal). L'API accepte aussi `Authorization: Bearer` pour les clients mobiles.

```
backend/app/
  api/v1/        routes (auth, catalog, assignments, planning, mock_exams, classes, links, ai, official, admin…)
  services/      règles métier : planner (moteur de planning), preparation (parcours J-5→J), progress, access,
                 ai_tutor (tuteur), ai_config + ai_providers (fournisseurs d'IA), documents + retrieval (RAG)
                 ai_authoring (exercices et import de documents par l'IA), exam_pdf (évaluation imprimable),
                 revision (révisions conseillées)
  models/        modèles SQLAlchemy        migrations/   Alembic
  core/          config, sécurité (argon2, JWT), dépendances d'autorisation
  tests/         222 tests (pytest)
services/latex-compiler/  service de compilation LaTeX isolé (Tectonic) + classe educi.cls
apps/web/src/
  app/           pages (App Router) : publiques + groupe (app) authentifié
  components/    AppShell, UI, TutorChat      lib/  api, auth, hooks, formats
```

Heures : la Côte d'Ivoire est en UTC+0 sans heure d'été ; l'API stocke des dates « naïves » en UTC et le frontend les affiche toujours en UTC.

## Commandes utiles

```powershell
# Tests backend (SQLite en mémoire par défaut)
cd backend; python -m pytest -q
# … ou contre PostgreSQL
docker exec edu-ci-db createdb -U edu_user edu_ci_test   # une fois
$env:TEST_DATABASE_URL="postgresql+psycopg://edu_user:edu_dev_password@127.0.0.1:5433/edu_ci_test"; python -m pytest -q

# Migrations
alembic revision --autogenerate -m "description"; alembic upgrade head; alembic check

# Frontend
cd apps/web; npm run typecheck; npm run build

# Administration
python -m app.cli create-admin vous@domaine.ci      # crée un administrateur
python -m app.cli reminders                          # rappels du jour (à planifier 1×/jour)
```

## Leçons en LaTeX (éditeur intégré)

Les leçons s'écrivent en LaTeX directement dans Edu-CI (*Bibliothèque & éditeur*), sans outil extérieur :
code à gauche (coloration, complétion, barre d'insertion), **aperçu instantané** à droite (formules affichées
par KaTeX, tel que l'élève le voit sur téléphone), bouton **Compiler le PDF** pour la mise en page exacte et les
figures TikZ. Une leçon = un fichier, avec la classe `educi` :

```latex
\documentclass{educi}
\matiere{Mathématiques} \niveau{3e} \chapitre{Calcul littéral}
\lecon{Équations du premier degré}
\titresalternatifs{Résolution d'une équation à une inconnue}
\motscles{équation, inconnue}
\begin{document}
\begin{definition} … $ax + b = 0$ … \end{definition}
\begin{methode}[Résoudre] … \end{methode}
\begin{qcm}{Résoudre $2x + 3 = 11$} \bonne{$x = 4$} \mauvaise{$x = 7$} \indice{…} \end{qcm}
\numerique{Résoudre $3x = 12$.}{4}{0}
\end{document}
```

La plateforme lit ces blocs : titre et mots-clés pour la recherche, blocs pour le tuteur, QCM transformés en
exercices corrigés automatiquement (réponses jamais envoyées à l'élève avant sa tentative). Images : onglet
*Fichiers* de l'éditeur. Cycle de vie : brouillon (enregistré automatiquement) → **version figée** → validée par
un administrateur (bibliothèque Edu-CI) ou publiée par un enseignant à sa classe. Un enseignant ne modifie jamais
une leçon Edu-CI : il la publie telle quelle ou la **copie** pour l'adapter. Niveaux de la 6e à la Terminale ;
séries 2nde A/C, 1ère et Terminale A1/A2/C/D.

**Figures, courbes et tableaux.** La classe charge TikZ (figures géométriques, diagrammes), **PGFPlots** (courbes de
fonctions : `\begin{axis}` dans un `tikzpicture`) et **tkz-tab** (tableaux de signes et de variations) : rien à ajouter
au préambule, et des modèles sont proposés dans la barre d'insertion de l'éditeur. Ces figures sont compilées en images
— dans l'aperçu de l'éditeur **quelques secondes après la frappe**, sans compiler le PDF (seules les figures
nouvelles ou modifiées sont recompilées ; une figure fautive affiche son erreur) — pour l'aperçu, la page de l'élève et le tuteur, qui reçoit aussi leur contenu lu dans le code (« courbe de y = x^2 - 1
sur [-2 ; 3] », « variations de f(x) : +∞ ↘ -1 ↗ +∞ ») pour pouvoir les expliquer. Packages préinstallés en plus :
multicol, siunitx, booktabs, mathrsfs, cancel, tabularx, wrapfig, float, caption, subcaption, fancyhdr, lastpage,
stmaryrd, esvect, mathtools, amsthm, multirow, colortbl, xlop (opérations posées), icomma, ulem. Un autre package reste
possible, mais l'aperçu prévient qu'il sera téléchargé pendant la compilation (plus lent, peut échouer sur l'hébergement
gratuit).

### Questions corrigées automatiquement et indices

**Exercices et sous-questions.** Un exercice s'écrit `\begin{exercice}[id=ex1, titre={…}, niveau=fixation]`, ses
sous-questions `\begin{question}[id=a]` (ou `[id=b, type=demonstration]`) avec la réponse attendue `\reponse{…}`, des
critères `\critere{…}` et, si le format s'y prête, un QCM. Les identifiants donnent à chaque question une clé stable
(`ex1.a`) : on peut insérer ou déplacer des questions sans perdre les réponses des élèves ; le bouton « Numéroter » de
l'éditeur ajoute ceux qui manquent. L'onglet *Exercices* montre la couverture (✅ QCM, 📝 démonstration en
auto-évaluation, 🔴 aucun QCM) ; l'aperçu signale, sans IA, une bonne réponse de QCM qui ne correspond pas à
`\reponse`, une sous-question sans réponse ni correction, un identifiant en double (erreur : la version ne peut pas
être créée). `\reponse` et `\critere` ne sont jamais envoyés aux élèves ni imprimés dans leur PDF.

**Choix des QCM mélangés.** La plateforme présente les choix d'un QCM dans un ordre mélangé, le même pour tous
les élèves et à chaque visite (la bonne réponse n'est donc pas toujours en A même si `\bonne` est écrit en premier),
y compris dans le PDF de la leçon. `\begin{qcm}[fixe]{…}` garde l'ordre écrit (« Aucune de ces réponses » en
dernier, valeurs croissantes…).

**Démonstrations.** Deux formats, sans IA :
- *démonstration à étapes* : `\begin{etapes}{Consigne} \etape{…} \etape{…} \end{etapes}`, étapes écrites dans le bon
  ordre ; l'élève les reçoit mélangées (toujours dans le même ordre pour une question) et les remet en place avec
  ↑ ↓ ; note partielle = part des étapes à la bonne place ; le bon ordre ne quitte le serveur qu'après la tentative ;
- *auto-évaluation guidée* (`\begin{question}[type=demonstration]` avec `\reponse` et `\critere`) : l'élève rédige sur
  son cahier, révèle la réponse attendue et les critères, coche ceux qu'il a atteints ; enregistré pour le suivi,
  sans note.
  L'enseignant voit, dans la page de sa classe, la part d'élèves qui ont atteint chaque critère (l'étape à
  reprendre en classe) et le détail par élève ; l'élève et ses parents les retrouvent dans le suivi.

**Évaluations par exercice.** Dans la banque, « Tout l'exercice » sélectionne toutes ses questions. Dans l'évaluation,
elles restent groupées dans l'ordre de la leçon, avec l'énoncé commun (texte, figures, images) affiché une fois et le
texte de chaque sous-question ; c'est figé à la création et repris dans le sujet et le corrigé PDF. La correction
détaillée suit les règles de visibilité de l'évaluation.

**Corrections détaillées.** Une `\correction{…}` peut se placer dans la question, ou **après** les questions d'un
exercice : elle corrige alors toutes les questions écrites depuis le dernier titre (`\subsection`…). Elle reste sur
le serveur : l'élève voit un cadenas, et ne la reçoit (texte et figures) qu'après avoir répondu à toutes ces
questions. Une correction sans question avant elle est consultable à la demande. Les indices restent proposés avant
la réponse ; le tuteur ne lit jamais une correction avant la tentative.

Cinq types de questions, corrigés par le serveur de façon déterministe (sans IA, voir `backend/app/services/grading.py`) :

```latex
\begin{qcm}{Résoudre $2x + 3 = 11$} \bonne{$x = 4$} \mauvaise{$x = 7$} \indice{Isole le terme en $x$.} \end{qcm}
\begin{qcm}[partiel, difficulte=2]{Quels nombres sont pairs ?} \bonne{2} \bonne{4} \mauvaise{3} \end{qcm}
\begin{vraifaux}{Tout carré est un rectangle.}{vrai} \correction{…} \end{vraifaux}
\begin{numerique}[unite=cm]{Calculer $AC$.}{4,5}{0,01} \end{numerique}
\begin{courte}{Capitale politique de la Côte d'Ivoire ?}{Yamoussoukro ; Yakro} \end{courte}
```

QCM à plusieurs réponses : « tout ou rien » par défaut, `[partiel]` pour (bonnes cochées − mauvaises cochées) / bonnes,
jamais négatif. Réponse numérique : virgule ou point, fraction `a/b` acceptée, tolérance absolue. Réponse courte :
comparaison sans accents, casse ni ponctuation finale. Les réponses ne sont jamais envoyées au navigateur avant la
tentative, ni pendant un examen blanc.

**Indices (3 niveaux : orientation, méthode, déblocage).** Écrits dans la leçon (`\indice{…}`) ou générés **une seule
fois** par l'IA depuis la *Banque d'exercices* (à l'unité ou par lot). Un indice qui semble contenir la réponse est
signalé ; un humain relit, corrige et valide. Ensuite, les élèves les reçoivent **sans aucun appel à l'IA**, un niveau
après l'autre, et leur utilisation est suivie. Si l'énoncé change, les indices repassent « à revoir ». L'aide
personnalisée du tuteur n'est proposée qu'une fois les indices épuisés.

### Évaluations

Menu *Évaluations* : interrogation, devoir, examen blanc, évaluation de chapitre ou entraînement, créée par
l'enseignant pour sa classe (questions tirées au hasard par chapitre et difficulté, ou choisies dans la banque
d'exercices). Paramètres : dates d'ouverture et de fermeture (le sujet reste caché avant l'ouverture, le temps de
composition s'arrête à la fermeture), nombre de tentatives, barème par question (modifiable tant qu'aucune copie n'est
rendue), **visibilité de la note** (dès la copie rendue, après la fermeture, ou quand l'enseignant publie les notes — les
parents sont alors prévenus) et **des corrections** (avec la note, après la fermeture, ou jamais), indices autorisés ou
non (oui par défaut pour un entraînement, jamais la correction directe d'une question pendant l'épreuve). Les questions
sont **figées à la création** : modifier ensuite une leçon ou un exercice ne change ni l'évaluation ni les notes déjà
obtenues. Sont enregistrés : réponses, note, durée, date, tentatives, retards, notions à revoir.

**Version papier** : l'enseignant télécharge le **sujet** (en-tête nom et classe, barème, cases à cocher, lignes de
réponse) et le **corrigé** (réponses et corrections) en PDF, compilés par le service LaTeX ci-dessous. Le corrigé
n'est accessible qu'à l'auteur de l'évaluation et à l'administrateur.

### Rédaction assistée par l'IA (onglet *IA* de l'éditeur)

- **Générer des exercices** à partir du contenu de la leçon : nombre (10 au plus), types (QCM, vrai/faux, réponse
  numérique, réponse courte), difficulté, consignes. L'IA écrit des questions LaTeX educi avec indice et correction ;
  la plateforme les relit aussitôt et signale les questions inutilisables. Rien n'est enregistré : l'auteur relit puis
  insère les questions dans la leçon (Ctrl+Z pour annuler).
- **Convertir un document en leçon** : PDF contenant du texte, Word ou texte (fichier envoyé, ou document déjà déposé
  pour l'administrateur). L'IA recopie fidèlement le cours en LaTeX educi ; un exercice dont le corrigé figure dans le
  document devient une question corrigée automatiquement, les autres restent en texte ; les figures sont signalées
  `% FIGURE` à refaire. Au-delà de 60 000 caractères (environ 25 pages), seul le début est converti.
- Chaque demande est **un seul appel**, compté dans le suivi des coûts et bloqué si le budget mensuel est atteint ; une
  conversion déjà faite (même document, même modèle) est reprise du cache sans nouvel appel.

### Révisions conseillées et fonctions orales

Le tableau de bord de l'élève propose les leçons à revoir en priorité, **avec la raison** : exercices dont la dernière
réponse est fausse, réussis seulement avec des indices, erreurs aux évaluations (seulement si la note est déjà visible),
évaluation de classe à venir sur le chapitre, leçon non pratiquée depuis 3 semaines. Calcul sans IA (`GET /revision`,
aussi pour les parents et enseignants qui suivent l'élève).

Oral, gratuit et sans serveur (synthèse et reconnaissance vocales du navigateur) : bouton **Écouter** sur les leçons et
les réponses du tuteur (formules simples lues en français : « x au carré », « a sur b »…), **dictée** de la question au
tuteur (micro, Chrome et Edge, Android compris ; non disponible sur certains navigateurs comme Firefox).

La compilation PDF passe par un service isolé (`services/latex-compiler`, moteur Tectonic en mode `--untrusted`) :

```powershell
docker compose -f infra/docker-compose.yml up -d latex   # première fois : 10 à 15 minutes (packages LaTeX mis en cache)
```

avec `COMPILER_URL` et `COMPILER_TOKEN` dans `backend/.env` (voir `.env.example`). Sans ce service, tout fonctionne
sauf le bouton « Compiler le PDF » et les figures TikZ de l'aperçu.

### Images, figures et projets LaTeX

- **Import** (onglet *Fichiers* de l'éditeur) : un `.tex` seul ou une archive `.zip` (export d'un autre outil, dossier
  compressé) avec le fichier principal, ses images (PNG, JPG, SVG, PDF), ses fichiers inclus (`\input`, `\include`) et
  ses packages (`.sty`), sous-dossiers compris. Refusés : chemins dangereux (`../`, absolus), liens symboliques, fichiers
  de plus de 5 Mo, archives de plus de 40 Mo décompressées ou anormalement compressées, contenu qui ne correspond pas à
  l'extension, SVG avec script. Le compte rendu liste les fichiers importés, ignorés, et les images ou inclusions manquantes.
- **Fichiers inclus** lus par l'aperçu ; une erreur dans un fichier inclus indique ce fichier et sa ligne.
- **Images** : dimensions mesurées, **description** (texte alternatif) modifiable ; une image remplacée reste dans les
  versions déjà validées ou publiées.
- **Figures TikZ** : compilées en SVG par le service de compilation (aussi dans les fichiers inclus), affichées dans
  l'aperçu, sur la page de l'élève et par le tuteur.
- **Tuteur** : il montre les images et figures voisines des passages utilisés (ou dont la légende correspond à la
  question). Le modèle n'en reçoit que la légende et la description et ne prétend pas voir l'image.

**Stockage des fichiers.** Par défaut dans PostgreSQL (`STORAGE_BACKEND=db`). Pour un volume plus important, un stockage
compatible S3 (Cloudflare R2, Supabase Storage, Backblaze B2…) : `pip install -e ".[s3]"`, puis `STORAGE_BACKEND=s3` et
les variables `S3_*` de `backend/.env.example`. Les fichiers restent privés : l'API les sert après avoir vérifié les droits.
Les fichiers déjà enregistrés en base restent lisibles (pas de migration automatique de l'un vers l'autre).

## Tuteur IA et documents pédagogiques (RAG)

**Documents.** L'administrateur dépose des cours, des sujets d'examen et leurs corrigés (PDF contenant du texte, Word, TXT, Markdown ; 25 Mo max) dans *Administration → Documents pédagogiques*, avec matière, niveau, examen et année. Le texte est extrait, découpé en passages et indexé en tâche de fond. Les PDF scannés (images sans texte) sont refusés avec un message explicite : la reconnaissance de caractères n'est pas prise en charge. Les fichiers sont stockés dans `backend/storage/` (`STORAGE_DIR`), à sauvegarder avec la base.

**Recherche en cascade (sans IA, du moins cher au plus cher)** — `backend/app/services/tutor_retrieval.py` :

1. la leçon ouverte par l'élève (ou celle de l'exercice en cours) ;
2. le **titre de leçon** : titre, titres alternatifs, mots-clés et chapitre, parmi les leçons auxquelles l'élève a accès,
   dans sa matière, son niveau et sa série — d'abord le cours **publié par son professeur** (qui remplace alors
   l'original de la bibliothèque, sans mélange), puis la bibliothèque Edu-CI ;
3. dans la leçon trouvée, seulement les 2 ou 3 blocs utiles selon le mode (définition, méthode, exemple…) ;
4. en dernier recours (et en complément pour une correction ou une préparation d'examen) : les documents déposés,
   par mots-clés, puis par le sens (embeddings) **seulement** si les mots-clés ne suffisent pas.
   Les vecteurs sont gardés en mémoire après la première lecture : la recherche par le sens reste rapide jusqu'à
   plusieurs dizaines de milliers de passages, sans extension PostgreSQL (pgvector ne serait utile qu'au-delà).

Le modèle ne reçoit que ces extraits, jamais un cours entier, avec un historique condensé (6 derniers messages). Chaque
réponse affiche ses sources (leçon, section, lien, origine). Sans cours correspondant, la réponse est signalée
« explication générale ». Modes : Comprendre, Réviser, Exercice, Correction, Préparer un examen.

**Maîtrise des coûts** (*Administration → Intelligence artificielle*) : consommation par modèle et par usage (tuteur,
indices, tests), coût estimé (prix des modèles Claude intégrés, autres prix à renseigner), cache des réponses pour une
même première question dans le même contexte, quota par élève et quota global quotidien, au plus 4 appels simultanés,
budget mensuel avec alerte à 80 % et passage automatique en mode local (gratuit) à 100 %.

**Fournisseur d'IA, modifiable à tout moment.** Dans *Administration → Intelligence artificielle* : saisir les clés API (chiffrées en base avec une clé dérivée de `SECRET_KEY` — si elle change, il faut ressaisir les clés), choisir le fournisseur et le modèle (bouton « Charger » pour lister les modèles, « Tester » pour vérifier), le modèle d'embeddings et la limite de messages par élève et par jour. Le changement s'applique au message suivant. Fournisseurs : Anthropic (SDK officiel), OpenAI, Mistral, Gemini, DeepSeek, Groq, et « Autre » pour toute API compatible OpenAI (OpenRouter, Ollama en local…). Les variables `*_API_KEY` de `backend/.env` restent possibles comme valeurs initiales ; une clé saisie dans l'interface est prioritaire.

Sans fournisseur (`local`, par défaut), le tuteur fonctionne quand même : indices progressifs sur les exercices et citation des passages des documents. Si le fournisseur actif tombe en panne, le tuteur repasse automatiquement en mode local pour ne pas laisser l'élève sans réponse. Changer de modèle d'embeddings impose de réindexer les documents (bouton prévu).

## Comptes et e-mails

- **Vérification de l'adresse** à l'inscription : lien valable 48 h, à usage unique, renvoyable depuis le bandeau (3 fois par heure). Un compte non vérifié peut se connecter, mais pas rejoindre une classe ni associer un parent. Les comptes créés avant cette fonction sont considérés comme vérifiés.
- **Mot de passe oublié** : lien valable 60 min, à usage unique. La réponse est la même que l'adresse existe ou non. Une réinitialisation ou un changement de mot de passe déconnecte toutes les autres sessions (`token_version`).
- **Mon compte** : changement de mot de passe et d'adresse e-mail. La nouvelle adresse doit être confirmée, et l'ancienne est prévenue.
- **Assistance** : formulaire public sur `/assistance`, envoyé à `SUPPORT_EMAIL`, avec l'expéditeur en « Répondre à ».
- Seule l'empreinte SHA-256 des liens est enregistrée (table `account_tokens`).
- Configuration : variables `EMAIL_BACKEND`, `SMTP_*`, `SUPPORT_EMAIL` et `APP_URL` (voir `backend/.env.example`). En développement, `console` écrit les e-mails dans le journal de l'API. Si l'hébergeur bloque le SMTP, utiliser `EMAIL_BACKEND=brevo` avec `BREVO_API_KEY`.

## Relations et administration des comptes

- **Compte enfant** : un parent crée le compte d'un enfant sans adresse e-mail (*Mes enfants*). L'enfant se connecte avec un identifiant (ex. `aya.4821`). Le parent peut changer son mot de passe tant que l'enfant n'a pas ajouté sa propre adresse dans *Mon compte*.
- **Retrait d'un parent** : l'élève ne peut pas retirer seul un parent associé (il peut seulement refuser une demande en attente). Il envoie une demande de retrait, que l'assistance traite dans *Administration → Comptes & demandes*.
  - Une demande **confidentielle** (danger signalé) passe en priorité et le parent n'est jamais prévenu.
  - Un parent peut retirer son propre accès, jamais celui d'un autre responsable.
- **Suspension** : motif obligatoire. Les sessions sont fermées immédiatement. À la connexion, la personne voit pourquoi l'accès est fermé, seulement si son mot de passe est correct.
- **Suppression différée** : motif, vérification des rattachements (enfants, classes, devoirs…) et saisie de l'adresse du compte pour confirmer.
  - Le compte est bloqué, puis effacé au bout de 30 jours. Il reste récupérable d'ici là (« Annuler la suppression »).
  - À la fin du délai, les élèves et les parents sont **effacés** avec leurs données personnelles. Les enseignants et les administrateurs sont **anonymisés**, pour garder les classes, devoirs et cours qui servent à d'autres.
  - La purge a lieu au démarrage de l'API et à l'ouverture de l'administration.
- **Suppression par l'utilisateur** : *Mon compte → Supprimer mon compte*, avec le même délai de 30 jours. Les parents d'un élève sont prévenus. Le dernier administrateur actif ne peut pas partir.
- **Adresse perdue** : après vérification de l'identité, l'administration envoie un lien de confirmation vers la nouvelle adresse. L'adresse ne change qu'une fois ce lien ouvert.
- **Journal d'audit** (table `audit_logs`) : chaque opération sensible est tracée (qui, quoi, quel compte, motif). Le nom et l'adresse du compte y restent lisibles même après sa suppression.

## Établissements

- **Inscription** : la direction (proviseur, directeur, secrétariat) remplit le formulaire public *Inscrire mon établissement* (`/inscrire-etablissement`), qui crée un compte **administrateur d'établissement** (profil distinct, sans matière) ; un enseignant peut aussi inscrire son établissement depuis *Mon établissement*. L'administration Edu-CI vérifie la demande (adresse confirmée, appel au numéro de l'établissement), puis l'active dans *Administration → Établissements*. Le demandeur en devient l'administrateur.
- **Enseignants** : ils demandent à rejoindre avec le code de l'établissement, et un administrateur de l'établissement valide chaque demande. Un code divulgué se remplace : l'ancien cesse de fonctionner.
- **Classes** : les classes existantes restent indépendantes. Le professeur principal, s'il est membre de l'établissement, peut y rattacher sa classe avec l'accord de l'administrateur de l'établissement. La détacher ne fait rien perdre.
- **Élèves** : rien ne change. Rejoindre une classe rattachée avec son code inscrit l'élève dans l'établissement.
- **Gestion par l'administrateur d'établissement** (*Mon établissement*) :
  - statistiques : effectifs, élèves actifs sur 7 jours, réussite par classe et par matière, moyenne aux évaluations ;
  - classes : il les crée et les confie à un enseignant membre (professeur principal), qu'il peut changer ;
  - élèves : comptes créés par liste (identifiant + mot de passe, fiche à imprimer ; les mots de passe ne sont affichés qu'une fois), changement de classe, retrait, nouveau mot de passe pour un compte de l'établissement sans adresse e-mail ;
  - parents : code parent par élève, à usage unique, valable 30 jours (seule l'empreinte est enregistrée). Le parent le saisit dans *Mes enfants* et l'association est créée ; l'établissement ne voit pas le compte du parent.
  - Un enseignant peut toujours être nommé co-administrateur.
- **Ce que voit l'administrateur d'établissement** : les classes, les enseignants, les effectifs et les résultats de chaque classe (toutes matières). Il ne voit pas le suivi individuel détaillé, ni le tuteur IA, ni les informations familiales. Il n'a jamais accès à un autre établissement.
- **Corbeille (30 jours)** :
  - Une classe supprimée disparaît partout (devoirs, évaluations, tuteur, rappels), mais elle est restaurable avec ses élèves et ses devoirs. Ensuite, elle est effacée.
  - Un établissement suspendu ou supprimé perd sa gestion, mais ses classes continuent de fonctionner. À l'effacement définitif, elles redeviennent indépendantes : **aucun compte ni aucune classe n'est supprimé avec un établissement**.

## Autorisations parentales

Le parent règle chaque enfant associé dans *Mes enfants → Autorisations*. L'élève voit ces règles dans *Parents*.

- **Plage horaire**, en heure de Côte d'Ivoire (temps universel). Elle peut passer minuit, par exemple 20:00 → 07:00.
- **Durée maximale par jour**, de 15 à 720 minutes. Seul le temps actif compte : un écart de plus de 5 minutes entre deux actions n'est pas compté, et le simple rafraîchissement des notifications non plus.
- **Contrôle côté serveur** : hors plage, ou une fois la durée atteinte, l'API répond 423. Restent ouverts : le compte, les notifications, les liens avec les parents (dont la demande de retrait) et la remise d'une évaluation commencée.
- **Résultats vus par l'établissement** : si un parent refuse, l'administrateur d'établissement ne voit plus l'élève dans les résultats, les auto-évaluations ni les moyennes. Les enseignants de la classe le voient toujours.
- **Plusieurs parents** : la règle la plus stricte s'applique. Seuls les liens acceptés comptent.

## Super administrateur

C'est un rôle interne (`admin`), sans inscription publique, avec double authentification obligatoire.

- **Comptes & demandes** : filtres par profil et **« Indépendants »**, c'est-à-dire les enseignants sans établissement, les élèves sans classe d'établissement et les parents dont aucun enfant n'en a.
- **Assistance** : chaque message du formulaire est enregistré et signalé. La réponse part par e-mail et reste attachée à la demande. Une demande peut être classée ou rouverte.
- **Sauvegardes** :
  - affiche les dernières exécutions de la sauvegarde GitHub Actions ;
  - demande `BACKUP_REPO` et `BACKUP_STATUS_TOKEN` : un jeton fine-grained limité au dépôt, avec la seule permission *Actions : read* ;
  - la restauration reste manuelle, selon `docs/SAUVEGARDES.md`.

## Sécurité

- **Double authentification** (*Mon compte*) : code à 6 chiffres d'une application d'authentification (TOTP, RFC 6238) et 10 codes de secours à usage unique.
  - Elle est **obligatoire pour les administrateurs** (`REQUIRE_ADMIN_MFA=true`) : tant qu'elle n'est pas activée, l'administration est refusée.
  - Un code déjà utilisé est refusé, et les essais sont limités (5 par 15 min).
  - Le secret est chiffré en base.
  - Téléphone perdu : un autre administrateur la réinitialise depuis la fiche du compte. Pour le seul administrateur, il faut effacer les colonnes `totp_*` de son compte dans Neon → SQL Editor.
- **Isolation des données** : des tests automatiques (`test_security.py`) vérifient que :
  - chaque route privée exige une connexion et chaque route d'administration refuse les autres profils (toutes les routes sont parcourues) ;
  - les vues d'un élève ne sont visibles que par lui, ses parents acceptés et ses enseignants ;
  - un enseignant n'atteint jamais la classe d'un autre ;
  - les champs de recherche ne sont pas injectables.
- **Fichiers téléversés** : le contenu réel est vérifié, pas seulement l'extension (PDF, Word, texte, images). Les SVG avec contenu actif (scripts, `onload=`, `foreignObject`, entités) sont refusés. Les archives Word anormalement volumineuses une fois décompressées sont refusées.
- **En-têtes** :
  - côté site : politique de sécurité du contenu (rien ne se charge depuis un autre site, pas d'affichage dans le cadre d'un site tiers), `nosniff`, `Referrer-Policy`, `Permissions-Policy`, et HSTS en production ;
  - côté API : `nosniff`, `X-Frame-Options`, et `Cache-Control: no-store` sur les réponses.

## Avant toute mise en production

Voir [docs/MVP.md](docs/MVP.md) (section « Avant la production »). En résumé : `SECRET_KEY` long et aléatoire, `ENVIRONMENT=production`, `COOKIE_SECURE=true` derrière HTTPS, mot de passe PostgreSQL propre, sauvegardes testées (quotidiennes et chiffrées : voir [docs/SAUVEGARDES.md](docs/SAUVEGARDES.md)), limitation de débit partagée (la limite de connexion actuelle est en mémoire), relecture juridique de la confidentialité (données de mineurs) et validation pédagogique des cours.
