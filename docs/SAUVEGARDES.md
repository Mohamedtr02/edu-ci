# Sauvegardes de la base Edu-CI

Chaque nuit à 02 h 30 (heure d'Abidjan), une tâche GitHub Actions (`.github/workflows/sauvegarde.yml`) :

1. exporte toute la base de production Neon, y compris les PDF et images, qui sont stockés en base ;
2. **restaure l'export dans une base temporaire** et compare le nombre de comptes. Une sauvegarde inutilisable fait échouer la tâche ;
3. **chiffre** le fichier (AES-256) avec une phrase secrète que GitHub ne peut pas lire en clair ;
4. le conserve **30 jours**, puis GitHub le supprime automatiquement.

La sauvegarde est stockée chez GitHub, hors de Render et de Neon. Un problème chez l'hébergeur ou une suppression accidentelle dans la base ne l'atteint pas. En cas d'échec, GitHub envoie un e-mail au propriétaire du dépôt.

Coût : gratuit dans les limites d'un dépôt privé, soit 2 000 minutes d'Actions par mois (environ 3 min par sauvegarde) et 500 Mo de stockage. La taille de chaque sauvegarde s'affiche dans le résumé de la tâche. Si 30 sauvegardes dépassent 500 Mo, réduis `retention-days` ou passe à un stockage externe : l'envoi échouerait, sans frais.

## Mise en place (une seule fois)

### 1. Un accès en lecture seule à la base (recommandé)

La sauvegarde n'a pas besoin de modifier la base. Dans Neon → SQL Editor, crée un rôle qui ne peut que lire. Remplace `MOT_DE_PASSE` par un mot de passe long, et `neondb_owner` par le propriétaire affiché dans Neon → Roles.

```sql
CREATE ROLE sauvegarde WITH LOGIN PASSWORD 'MOT_DE_PASSE';
GRANT CONNECT ON DATABASE neondb TO sauvegarde;
GRANT USAGE ON SCHEMA public TO sauvegarde;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO sauvegarde;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO sauvegarde;
-- tables créées plus tard par les migrations
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public GRANT SELECT ON TABLES TO sauvegarde;
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public GRANT SELECT ON SEQUENCES TO sauvegarde;
```

L'adresse de connexion est celle de Neon, avec `sauvegarde:MOT_DE_PASSE` à la place de l'utilisateur et du mot de passe :
`postgresql://sauvegarde:MOT_DE_PASSE@ep-xxxx.eu-central-1.aws.neon.tech/neondb?sslmode=require`

### 2. La phrase secrète de chiffrement

- Choisis une phrase longue (20 caractères au minimum, par exemple 5 ou 6 mots au hasard).
- **Garde-la aussi hors de GitHub** : gestionnaire de mots de passe, et une copie sur papier en lieu sûr.
- Sans elle, les sauvegardes sont illisibles, même pour toi. Si GitHub est compromis, elles restent illisibles pour l'attaquant.

### 3. Les deux secrets GitHub

Dans GitHub → dépôt `edu-ci` → Settings → Secrets and variables → Actions → *New repository secret* :

| Nom | Valeur |
|---|---|
| `BACKUP_DATABASE_URL` | l'adresse de connexion de l'étape 1 |
| `BACKUP_PASSPHRASE` | la phrase secrète de l'étape 2 |

### 4. Premier essai

GitHub → Actions → *Sauvegarde quotidienne* → *Run workflow*. Au bout de 2 à 4 minutes, la tâche doit être verte. Son résumé indique la taille et le nombre de comptes restaurés. Le fichier apparaît en bas de la page, dans *Artifacts*.

## Restaurer une sauvegarde

> Ne restaure **jamais** directement par-dessus la base de production. Restaure d'abord dans une base neuve, vérifie, puis bascule ou recopie seulement ce qui manque.

### 1. Récupérer et déchiffrer

1. GitHub → Actions → *Sauvegarde quotidienne* → la tâche du jour voulu → *Artifacts* → télécharge `sauvegarde-AAAA-MM-JJ_HHMM`, puis décompresse le `.zip`.
2. Vérifie le fichier, puis déchiffre-le (Git Bash sous Windows contient `gpg`) :

```bash
sha256sum -c edu-ci_*.sha256
gpg --decrypt --output edu-ci.dump edu-ci_*.dump.gpg   # demande la phrase secrète
```

### 2. Restauration complète, dans une base neuve

- Dans Neon, crée une branche ou une base vide (Neon → Branches → *Create branch*, ou une nouvelle base).
- Il faut un client PostgreSQL de la même version que le serveur, par exemple l'image Docker `postgres:17`.

```bash
pg_restore --no-owner --no-privileges --dbname "postgresql://…/base_neuve?sslmode=require" edu-ci.dump
```

- Vérifie dans la base neuve : comptes, classes, leçons.
- Ensuite, soit Render pointe vers cette base (changer `DATABASE_URL`), soit tu ne recopies que ce qui manque.

### 3. Restauration partielle (une seule table, sans écraser le reste)

Exemple : des leçons supprimées par erreur.

1. Restaure **toute la sauvegarde dans une base temporaire** (étape 2).
2. Recopie seulement les lignes manquantes vers la production, par exemple les leçons de tel identifiant.

Les modifications faites depuis par les autres utilisateurs ne sont pas écrasées.

Lister le contenu d'une sauvegarde : `pg_restore --list edu-ci.dump`. Extraire une seule table en SQL lisible : `pg_restore --table=lessons --data-only --file=lecons.sql edu-ci.dump`.

## En complément : l'historique de Neon

Neon garde aussi un historique court de la base, qui permet de revenir quelques heures en arrière (durée selon l'offre ; voir Neon → Settings → *History retention*). C'est le moyen le plus rapide pour une erreur qui vient d'arriver. Les sauvegardes GitHub couvrent les 30 derniers jours et les problèmes chez Neon lui-même.

## Règles

- Tester une restauration complète à la main **au moins une fois par trimestre**, dans une base temporaire. Le test automatique vérifie déjà chaque sauvegarde, mais pas la procédure humaine.
- Si la phrase secrète est changée, les anciennes sauvegardes restent chiffrées avec l'ancienne. Garde-la jusqu'à leur expiration (30 jours).
- Les sauvegardes contiennent des données de mineurs : ne pas les déchiffrer sur un ordinateur partagé, et supprimer le fichier déchiffré après usage.
