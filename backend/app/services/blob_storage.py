"""Stockage des fichiers (images de leçon, documents pédagogiques).

- « db » (par défaut) : contenu dans PostgreSQL. Simple, rien à configurer ; adapté aux tests et aux petits volumes.
- « s3 » : stockage compatible S3 (Cloudflare R2, Supabase Storage, Backblaze B2, MinIO…). PostgreSQL ne garde
  que la clé du fichier. Les fichiers restent privés : ils sont toujours servis par l'API, qui vérifie les droits.
"""
import uuid
from typing import Protocol

from app.core.config import settings


class Backend(Protocol):
    def put(self, key: str, data: bytes, mime: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class S3Backend:
    def __init__(self) -> None:
        try:
            import boto3  # dépendance facultative : pip install -e ".[s3]"
        except ImportError as e:
            raise RuntimeError("STORAGE_BACKEND=s3 demande le paquet boto3 (pip install -e \".[s3]\").") from e
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3", endpoint_url=settings.s3_endpoint, region_name=settings.s3_region or "auto",
            aws_access_key_id=settings.s3_access_key, aws_secret_access_key=settings.s3_secret_key,
        )

    def put(self, key: str, data: bytes, mime: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime)

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


_backend: Backend | None = None


def backend() -> Backend | None:
    """None : stockage en base."""
    global _backend
    if settings.storage_backend != "s3":
        return None
    if _backend is None:
        _backend = S3Backend()
    return _backend


def set_backend(b: Backend | None) -> None:
    """Pour les tests (stockage simulé)."""
    global _backend
    _backend = b


def save(obj, data: bytes, mime: str, prefix: str) -> None:
    """Enregistre le contenu d'un objet qui a les colonnes `data` et `storage_key`."""
    b = backend()
    if b is None:
        obj.data, obj.storage_key = data, None
        return
    key = f"{prefix}/{uuid.uuid4().hex}"
    b.put(key, data, mime)
    obj.data, obj.storage_key = None, key


def load(obj) -> bytes | None:
    if getattr(obj, "storage_key", None):
        b = backend()
        if b is None:
            raise RuntimeError("Fichier stocké hors de la base mais STORAGE_BACKEND n'est plus « s3 ».")
        return b.get(obj.storage_key)
    return obj.data


def delete(obj) -> None:
    if getattr(obj, "storage_key", None) and backend() is not None:
        backend().delete(obj.storage_key)
