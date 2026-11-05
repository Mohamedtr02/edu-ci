import os

# Variables d'environnement AVANT l'import de l'application.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ["SECRET_KEY"] = "test-secret-key-test-secret-key-0123456789"
os.environ["ENVIRONMENT"] = "test"
# Les tests ne dépendent pas du backend/.env local : pas de service de compilation, stockage en base.
os.environ["COMPILER_URL"] = ""
os.environ["STORAGE_BACKEND"] = "db"
# Les tests de la double authentification la réactivent eux-mêmes.
os.environ["REQUIRE_ADMIN_MFA"] = "false"

import itertools

import pytest
from fastapi.testclient import TestClient

from app import models as _models  # noqa: F401  (enregistre les tables)
from app.api.v1.auth import reset_rate_limits
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app as fastapi_app
from app.seed import seed

_counter = itertools.count(1)


@pytest.fixture(autouse=True)
def database():
    Base.metadata.create_all(engine)
    reset_rate_limits()
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client():
    return TestClient(fastapi_app)


@pytest.fixture
def seeded(db):
    seed(db)
    return db


class Actor:
    """Un utilisateur de test : envoie ses requêtes avec son jeton Bearer."""

    def __init__(self, client: TestClient, user: dict, token: str):
        self.client = client
        self.user = user
        self.id = user["id"]
        self.headers = {"Authorization": f"Bearer {token}"}

    def get(self, url, **kw):
        return self.client.get(f"/api/v1{url}", headers=self.headers, **kw)

    def post(self, url, json=None, **kw):
        return self.client.post(f"/api/v1{url}", json=json, headers=self.headers, **kw)

    def patch(self, url, json=None, **kw):
        return self.client.patch(f"/api/v1{url}", json=json, headers=self.headers, **kw)

    def put(self, url, json=None, **kw):
        return self.client.put(f"/api/v1{url}", json=json, headers=self.headers, **kw)

    def delete(self, url, **kw):
        return self.client.delete(f"/api/v1{url}", headers=self.headers, **kw)


def subject_id_for(code: str) -> int:
    """Identifiant d'une matière, créée si besoin (les tests sans jeu de démo n'en ont pas)."""
    from sqlalchemy import select

    from app.models import Subject

    names = {"maths": "Mathématiques", "francais": "Français", "anglais": "Anglais", "svt": "SVT"}
    with SessionLocal() as session:
        s = session.scalar(select(Subject).where(Subject.code == code))
        if s is None:
            s = Subject(code=code, name=names.get(code, code))
            session.add(s)
            session.commit()
        return s.id


@pytest.fixture
def make_user(client):
    def factory(role: str, level: str | None = None, name: str | None = None, subject: str = "maths", serie: str | None = None, verified: bool = True) -> Actor:
        from app.core.constants import SERIES

        n = next(_counter)
        level = level if level is not None else ("3e" if role == "student" else None)
        if role == "student" and serie is None and level in SERIES:
            serie = SERIES[level][-1]  # lycée : une série est obligatoire
        payload = {
            "email": f"{role}{n}@example.com",
            "password": "motdepasse-solide-1",
            "full_name": name or f"{role.title()} {n}",
            "role": role,
            "level": level,
            "serie": serie,
            "subject_id": subject_id_for(subject) if role == "teacher" else None,
        }
        r = client.post("/api/v1/auth/register", json=payload)
        assert r.status_code == 201, r.text
        body = r.json()
        if verified:
            from app.core.time import utcnow
            from app.models import User

            with SessionLocal() as session:
                session.get(User, body["user"]["id"]).email_verified_at = utcnow()
                session.commit()
            body["user"]["email_verified"] = True
        return Actor(client, body["user"], body["access_token"])

    return factory


@pytest.fixture
def make_admin(client, db):
    from app.core.security import hash_password
    from app.core.time import utcnow
    from app.models import User

    def factory() -> Actor:
        n = next(_counter)
        u = User(email=f"admin{n}@example.com", full_name="Admin", role="admin", password_hash=hash_password("motdepasse-solide-1"), email_verified_at=utcnow())
        db.add(u)
        db.commit()
        r = client.post("/api/v1/auth/login", json={"email": u.email, "password": "motdepasse-solide-1"})
        body = r.json()
        return Actor(client, body["user"], body["access_token"])

    return factory
