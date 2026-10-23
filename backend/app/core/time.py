"""Gestion du temps.

La Côte d'Ivoire est à UTC+0 (GMT, sans heure d'été) : l'heure locale est
l'heure UTC. L'application stocke donc des datetimes « naïfs » exprimés en UTC.
"""
from datetime import date, datetime, timezone
from typing import Annotated

from pydantic import AfterValidator


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def today() -> date:
    return utcnow().date()


def naive_utc(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


# Type pydantic : accepte des datetimes avec ou sans fuseau, renvoie du UTC naïf.
NaiveDT = Annotated[datetime, AfterValidator(naive_utc)]
