"""Commandes d'administration : python -m app.cli <commande>

  seed                 données de démonstration (interdit en production)
  reminders            génère les rappels du jour (à planifier une fois par jour)
  create-admin EMAIL   crée un compte administrateur (mot de passe demandé au clavier)
"""
import argparse
import getpass
import sys

from sqlalchemy import select

from app.core.security import hash_password
from app.core.time import utcnow
from app.db.session import SessionLocal
from app.models import User


def main() -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed")
    sub.add_parser("reminders")
    adm = sub.add_parser("create-admin")
    adm.add_argument("email")
    adm.add_argument("--name", default="Administrateur")
    args = parser.parse_args()

    with SessionLocal() as db:
        if args.cmd == "seed":
            from app.core.config import settings
            from app.seed import DEMO_PASSWORD, seed

            info = seed(db, settings.seed_password or DEMO_PASSWORD)
            print("Données de démonstration prêtes.")
            print("Comptes :", ", ".join(info["users"]))
            print("Mot de passe (démo uniquement) :", "défini par SEED_PASSWORD" if settings.seed_password else info["password"])
            print("Code de classe (élèves) :", info["class_code"])
            print("Code enseignant (collègues) :", info["teacher_code"])
        elif args.cmd == "reminders":
            from app.services.reminders import run_reminders

            print(run_reminders(db))
        elif args.cmd == "create-admin":
            email = args.email.lower()
            if db.scalar(select(User.id).where(User.email == email)):
                print("Cette adresse existe déjà.", file=sys.stderr)
                return 1
            pwd = getpass.getpass("Mot de passe (12 caractères minimum) : ")
            if len(pwd) < 12:
                print("Mot de passe trop court.", file=sys.stderr)
                return 1
            db.add(User(email=email, full_name=args.name, role="admin", password_hash=hash_password(pwd), email_verified_at=utcnow()))
            db.commit()
            print("Administrateur créé.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
