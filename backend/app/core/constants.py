LEVELS = {
    "6e": "6ème",
    "5e": "5ème",
    "4e": "4ème",
    "3e": "3ème",
    "2nde": "2nde",
    "1ere": "1ère",
    "Tle": "Terminale",
}

# Séries de l'enseignement général (pas de série au collège). Le technique viendra plus tard.
SERIES = {
    "2nde": ("A", "C"),
    "1ere": ("A1", "A2", "C", "D"),
    "Tle": ("A1", "A2", "C", "D"),
}


def level_label(level: str | None, serie: str | None = None) -> str:
    label = LEVELS.get(level or "", level or "")
    return f"{label} {serie}" if serie else label


SELF_REGISTER_ROLES = ("student", "parent", "teacher")
ALL_ROLES = ("student", "parent", "teacher", "school_admin", "admin")

# Contraintes de planning : « available » = créneau où l'élève peut travailler,
# les autres types sont des plages occupées.
BUSY_KINDS = ("school", "activity", "rest")
CONSTRAINT_KINDS = ("available",) + BUSY_KINDS

SESSION_SOURCES = ("self", "parent", "teacher", "auto", "assignment")
OFFICIAL_EXAMS = ("BEPC", "BAC", "CEPE")
