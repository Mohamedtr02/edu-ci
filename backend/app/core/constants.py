LEVELS = {
    "6e": "6ème",
    "5e": "5ème",
    "4e": "4ème",
    "3e": "3ème",
    "2nde": "2nde",
    "1ere": "1ère",
    "Tle": "Terminale",
}

SELF_REGISTER_ROLES = ("student", "parent", "teacher")
ALL_ROLES = ("student", "parent", "teacher", "admin")

# Contraintes de planning : « available » = créneau où l'élève peut travailler,
# les autres types sont des plages occupées.
BUSY_KINDS = ("school", "activity", "rest")
CONSTRAINT_KINDS = ("available",) + BUSY_KINDS

SESSION_SOURCES = ("self", "parent", "teacher", "auto", "assignment")
OFFICIAL_EXAMS = ("BEPC", "BAC", "CEPE")
