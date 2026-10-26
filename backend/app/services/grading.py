"""Correction automatique, déterministe, sans IA.

Types de questions (Exercise.kind) :
- qcm         : une seule bonne réponse (correct_index) ; réponse = index choisi
- qcm_multi   : plusieurs bonnes réponses (answer.correct) ; réponse = liste d'index.
                Notation answer.scoring : « tout_ou_rien » (par défaut) ou « partiel » :
                (bonnes cochées - mauvaises cochées) / nombre de bonnes, jamais négatif
- vrai_faux   : choices = ["Vrai", "Faux"], correct_index ; réponse = 0 ou 1
- numerique   : answer.value, answer.tolerance (écart absolu) ; réponse = nombre (virgule ou point, fraction a/b acceptée)
- courte      : answer.accepted = réponses acceptées ; comparaison sans accents, casse, espaces ni ponctuation finale
- ordre       : étapes d'une démonstration ; choices = étapes dans le BON ordre (jamais envoyé tel quel à l'élève),
                answer.display = ordre de présentation (indices de choices). Réponse = positions présentées, dans
                l'ordre choisi par l'élève. Note partielle : part des étapes à la bonne place.
"""
import re
import unicodedata
from dataclasses import dataclass

KINDS = ("qcm", "qcm_multi", "vrai_faux", "numerique", "courte", "ordre")
KIND_LABELS = {
    "qcm": "QCM", "qcm_multi": "QCM à plusieurs réponses", "vrai_faux": "Vrai ou faux",
    "numerique": "Réponse numérique", "courte": "Réponse courte", "ordre": "Étapes à remettre dans l'ordre",
}


def presented_choices(exercise) -> list:
    """Choix tels que l'élève les voit : pour une démonstration à étapes, dans l'ordre mélangé (le bon ordre reste
    sur le serveur). À utiliser partout où des choix partent vers un élève ou le tuteur avant la tentative."""
    choices = list(exercise.choices or [])
    if (exercise.kind or "qcm") == "ordre":
        display = (exercise.answer or {}).get("display") or list(range(len(choices)))
        return [choices[i] for i in display if 0 <= i < len(choices)]
    return choices


@dataclass
class Grade:
    score: float  # 0 à 1
    is_correct: bool
    valid: bool = True  # False : réponse mal formée (rien n'est enregistré)


def parse_number(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    s = value.strip().replace(" ", "").replace(" ", "").replace(",", ".")
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)/([+-]?\d+(?:\.\d+)?)", s)
    if m:
        den = float(m.group(2))
        return float(m.group(1)) / den if den else None
    try:
        return float(s)
    except ValueError:
        return None


def normalize_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s).lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[\s ]+", " ", s).strip()
    return s.rstrip(".!?;:").strip()


def grade(exercise, response) -> Grade:
    kind = exercise.kind or "qcm"
    answer = exercise.answer or {}
    if kind in ("qcm", "vrai_faux"):
        if not isinstance(response, int) or isinstance(response, bool) or not 0 <= response < len(exercise.choices):
            return Grade(0, False, valid=False)
        ok = response == exercise.correct_index
        return Grade(1.0 if ok else 0.0, ok)
    if kind == "qcm_multi":
        if not isinstance(response, list) or not all(isinstance(i, int) and 0 <= i < len(exercise.choices) for i in response):
            return Grade(0, False, valid=False)
        chosen, correct = set(response), set(answer.get("correct", []))
        if not correct:
            return Grade(0, False, valid=False)
        if answer.get("scoring") == "partiel":
            score = max(0.0, (len(chosen & correct) - len(chosen - correct)) / len(correct))
        else:
            score = 1.0 if chosen == correct else 0.0
        return Grade(round(score, 4), chosen == correct)
    if kind == "numerique":
        x = parse_number(response)
        value = parse_number(answer.get("value"))
        if x is None or value is None:
            return Grade(0, False, valid=False)
        tol = abs(parse_number(answer.get("tolerance", 0)) or 0.0)
        ok = abs(x - value) <= tol + 1e-9
        return Grade(1.0 if ok else 0.0, ok)
    if kind == "ordre":
        display = answer.get("display") or []
        n = len(display)
        if not isinstance(response, list) or sorted(response) != list(range(n)) or any(isinstance(i, bool) or not isinstance(i, int) for i in response):
            return Grade(0, False, valid=False)
        chosen = [display[p] for p in response]  # indices des étapes, dans l'ordre choisi
        right = sum(1 for i, step in enumerate(chosen) if step == i)
        return Grade(round(right / n, 4) if n else 0.0, right == n)
    if kind == "courte":
        if not isinstance(response, str) or not response.strip():
            return Grade(0, False, valid=False)
        accepted = {normalize_text(a) for a in answer.get("accepted", []) if str(a).strip()}
        ok = normalize_text(response) in accepted
        return Grade(1.0 if ok else 0.0, ok)
    return Grade(0, False, valid=False)


def solution(exercise) -> dict:
    """Ce qui est révélé après la tentative (jamais avant)."""
    kind = exercise.kind or "qcm"
    answer = exercise.answer or {}
    if kind in ("qcm", "vrai_faux"):
        return {"correct_index": exercise.correct_index}
    if kind == "qcm_multi":
        return {"correct_indexes": sorted(answer.get("correct", [])), "scoring": answer.get("scoring", "tout_ou_rien")}
    if kind == "numerique":
        return {"value": answer.get("value"), "tolerance": answer.get("tolerance", 0), "unit": answer.get("unit", "")}
    if kind == "courte":
        return {"accepted": answer.get("accepted", [])[:1]}
    if kind == "ordre":  # positions présentées, dans le bon ordre
        display = answer.get("display") or []
        return {"correct_order": [display.index(i) for i in range(len(display)) if i in display]}
    return {}


def answer_text(exercise) -> str:
    """Bonne réponse en clair (pour le prompt de génération d'indices et la vérification des fuites)."""
    kind = exercise.kind or "qcm"
    answer = exercise.answer or {}
    if kind in ("qcm", "vrai_faux") and exercise.correct_index is not None and exercise.choices:
        return str(exercise.choices[exercise.correct_index])
    if kind == "qcm_multi":
        return " ; ".join(str(exercise.choices[i]) for i in answer.get("correct", []) if i < len(exercise.choices))
    if kind == "numerique":
        return f"{answer.get('value')} {answer.get('unit', '')}".strip()
    if kind == "courte":
        return " ; ".join(answer.get("accepted", []))
    if kind == "ordre":
        return " → ".join(str(c) for c in exercise.choices or [])
    return ""
