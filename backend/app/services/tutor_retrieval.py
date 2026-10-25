"""Recherche en cascade pour le tuteur, de la moins chère à la plus chère (aucune IA avant l'étape 4).

1. Leçon ouverte par l'élève (ou leçon de l'exercice en cours).
2. Titre de leçon : titre, titres alternatifs, mots-clés et chapitre, parmi les leçons auxquelles l'élève a
   accès, dans sa matière, son niveau et sa série. Priorité au cours publié par son enseignant ; une copie
   d'enseignant remplace l'original de la bibliothèque (jamais les deux mélangés).
3. Dans la leçon trouvée : seulement les 2 ou 3 blocs utiles (définition, propriété, méthode, exemple…).
4. En dernier recours : documents déposés par l'administrateur (mots-clés, puis embeddings si nécessaire).
"""
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import LEVELS
from app.models import ClassMembership, Course, LatexBuild, Lesson, LessonAsset, LessonVersion, Publication, Subject, User
from app.services.latex_lesson import figure_summary, iter_blocks
from app.services.lessons import visible_version
from app.services.retrieval import normalize, search

MAX_LESSON_PASSAGES = 3
MAX_ILLUSTRATIONS = 2
MAX_PASSAGE_CHARS = 1200
TITLE_THRESHOLD = 3.0
# Blocs à privilégier selon le mode du tuteur.
MODE_BOOST = {
    "comprendre": {"definition": 3, "propriete": 3, "theoreme": 3, "methode": 2, "exemple": 1},
    "reviser": {"definition": 2, "propriete": 2, "theoreme": 2, "methode": 2, "exemple": 1},
    "exercice": {"methode": 3, "exemple": 2, "definition": 1, "propriete": 1, "theoreme": 1},
    "correction": {"exemple": 3, "methode": 2, "propriete": 1, "theoreme": 1},
    "examen": {"exemple": 2, "methode": 2, "definition": 1, "propriete": 1, "theoreme": 1},
}
DOC_KINDS = {"correction": ["corrige", "examen"], "examen": ["examen", "corrige", "exercices"]}


@dataclass
class TutorSource:
    type: str  # lecon | document
    title: str
    section: str
    content: str
    origin: str  # enseignant | edu-ci | document
    ref: str  # identifiant stable du passage (clé de cache)
    lesson_id: int | None = None
    subject: str = ""
    level: str = ""
    teacher: str | None = None
    page: int | None = None
    document_id: int | None = None
    kind: str = ""

    def public(self) -> dict:
        """Citation montrée à l'élève : jamais de contenu, et un lien seulement vers une leçon accessible."""
        return {
            "type": self.type, "title": self.title, "section": self.section, "origin": self.origin, "subject": self.subject,
            "level": self.level, "teacher": self.teacher, "page": self.page, "kind": self.kind,
            "lesson_id": self.lesson_id, "url": f"/lessons/{self.lesson_id}" if self.lesson_id else None,
            "document_id": self.document_id,
        }


@dataclass
class Retrieval:
    sources: list[TutorSource] = field(default_factory=list)
    strategy: str = "aucune"  # lecon_ouverte | titre | documents | aucune
    lesson_id: int | None = None
    # Images et figures de la leçon montrées avec la réponse : le modèle n'en reçoit que la légende et la description.
    illustrations: list[dict] = field(default_factory=list)

    @property
    def refs(self) -> list[str]:
        return [s.ref for s in self.sources]


@dataclass
class _Candidate:
    lesson: Lesson
    course: Course
    version: LessonVersion | None
    origin: str
    teacher: str | None


def candidate_lessons(db: Session, student: User, subject_id: int | None) -> list[_Candidate]:
    """Leçons accessibles à l'élève : publiées à ses classes (prioritaires), puis bibliothèque de son niveau et de sa série."""
    class_ids = list(db.scalars(select(ClassMembership.class_id).where(ClassMembership.student_id == student.id)))
    out: list[_Candidate] = []
    superseded: set[int] = set()
    if class_ids:
        rows = db.execute(
            select(Publication, Lesson, Course, User)
            .join(Lesson, Lesson.id == Publication.lesson_id)
            .join(Course, Course.id == Lesson.course_id)
            .join(User, User.id == Publication.teacher_id)
            .where(Publication.class_id.in_(class_ids), Lesson.status != "archived")
            .order_by(Publication.id.desc())
        ).all()
        seen: set[int] = set()
        for pub, lesson, course, teacher in rows:
            if lesson.id in seen or (subject_id and course.subject_id != subject_id):
                continue
            seen.add(lesson.id)
            out.append(_Candidate(lesson, course, db.get(LessonVersion, pub.version_id), "enseignant", teacher.full_name))
            superseded.add(lesson.id)
            if lesson.origin_lesson_id:
                superseded.add(lesson.origin_lesson_id)  # la version du professeur remplace l'original
    q = (
        select(Lesson, Course)
        .join(Course, Course.id == Lesson.course_id)
        .where(Lesson.owner_id.is_(None), Lesson.status == "validated", Course.published.is_(True))
    )
    if student.level:
        q = q.where(Course.level == student.level)
    if subject_id:
        q = q.where(Course.subject_id == subject_id)
    for lesson, course in db.execute(q):
        if lesson.id in superseded or (student.serie and course.series and student.serie not in course.series):
            continue
        version = db.get(LessonVersion, lesson.current_version_id) if lesson.current_version_id else None
        out.append(_Candidate(lesson, course, version, "edu-ci", None))
    return out


def _title_score(terms: set[str], phrase: str, c: _Candidate) -> float:
    titles = [c.lesson.title, *(c.lesson.alt_titles or [])]
    if c.version and c.version.meta.get("lecon"):
        titles.append(c.version.meta["lecon"])
    best = 0.0
    for t in titles:
        tt = normalize(t)
        if not tt:
            continue
        if " ".join(tt) in phrase:
            best = max(best, 10.0)  # le titre entier figure dans la question
        overlap = len(set(tt) & terms) / len(set(tt))
        if overlap >= 0.5:
            best = max(best, 6.0 * overlap)
    keywords = set(normalize(" ".join(c.lesson.keywords or [])))
    best += min(4.5, 1.5 * len(keywords & terms))
    chapter = set(normalize(c.course.title))
    if chapter:
        best += len(chapter & terms) / len(chapter)
    return best


def _units(c: _Candidate) -> list[tuple[str, str, str, str]]:
    """(section, kind, texte, ref) pour chaque bloc utile d'une leçon."""
    units = []
    if c.version is not None:
        heading = ""
        for i, b in enumerate(c.version.blocks):
            if b["type"] == "heading":
                heading = b["text"]
            elif b["type"] == "bloc":
                section = b["label"] + (f" — {b['title']}" if b.get("title") else "")
                units.append((section, b["kind"], b["content"], f"v{c.version.id}:{i}"))
            elif b["type"] == "paragraph":
                units.append((heading or "Cours", "paragraph", b["content"], f"v{c.version.id}:{i}"))
    else:
        for i, para in enumerate(p for p in (c.lesson.content or "").split("\n\n") if p.strip()):
            units.append(("Cours", "paragraph", para.strip(), f"l{c.lesson.id}:{i}"))
    return units


def lesson_sources(c: _Candidate, terms: set[str], mode: str, subject: str) -> list[TutorSource]:
    boost = MODE_BOOST.get(mode, MODE_BOOST["exercice"])
    scored = []
    for order, (section, kind, text, ref) in enumerate(_units(c)):
        overlap = len(set(normalize(text + " " + section)) & terms)
        scored.append((overlap * 2 + boost.get(kind, 0), overlap, -order, section, kind, text, ref))
    scored.sort(reverse=True)
    # Des passages qui répondent à la question ; à défaut (question générale), les blocs clés de la leçon.
    chosen = [s for s in scored if s[1] > 0][:MAX_LESSON_PASSAGES] or scored[:MAX_LESSON_PASSAGES]
    chosen.sort(key=lambda s: -s[2])  # ordre de la leçon
    return [
        TutorSource(
            type="lecon", title=c.lesson.title, section=section, content=text[:MAX_PASSAGE_CHARS], origin=c.origin, ref=ref,
            lesson_id=c.lesson.id, subject=subject, level=LEVELS.get(c.course.level, c.course.level), teacher=c.teacher, kind=kind,
        )
        for _, _, _, section, kind, text, ref in chosen
    ]


def lesson_illustrations(db: Session, c: _Candidate, sources: list[TutorSource], terms: set[str]) -> list[dict]:
    """Images et figures TikZ voisines des passages retenus, ou dont la légende / description correspond à la question."""
    if c.version is None:
        return []
    chosen = {int(s.ref.split(":")[1]) for s in sources if s.ref.startswith(f"v{c.version.id}:")}
    build = db.scalar(select(LatexBuild).where(LatexBuild.lesson_id == c.lesson.id, LatexBuild.source_hash == c.version.source_hash, LatexBuild.status == "ready"))
    found = []
    for j, b in iter_blocks(c.version.blocks):  # figures placées dans un bloc comprises
        if b["type"] not in ("image", "tikz"):
            continue
        description = summary = ""
        if b["type"] == "image":
            asset_id = (c.version.assets or {}).get(b["path"])
            if not asset_id:
                continue
            asset = db.get(LessonAsset, asset_id)
            description = asset.description if asset else ""
            url = f"/api/v1/lesson-assets/{asset_id}"
        else:
            if build is None or b["figure"] >= len(build.figures or []) or not build.figures[b["figure"]]:
                continue  # figure TikZ pas encore compilée
            url = f"/api/v1/builds/{build.id}/figures/{b['figure']}"
            summary = figure_summary(b.get("source", ""))
        near = any(i - 1 <= j <= i + 2 for i in chosen)
        matches = bool(set(normalize(f"{b.get('caption') or ''} {description} {summary}")) & terms)
        if near or matches:
            found.append({"type": b["type"], "url": url, "caption": b.get("caption") or "", "alt": description, "summary": summary,
                          "lesson_id": c.lesson.id, "lesson_title": c.lesson.title, "_score": 2 * matches + near})
    found.sort(key=lambda x: -x["_score"])
    return [{k: v for k, v in f.items() if k != "_score"} for f in found]


def retrieve(db: Session, student: User, query: str, *, subject_id: int | None, lesson_id: int | None, mode: str) -> Retrieval:
    terms = set(normalize(query))
    phrase = " ".join(normalize(query))
    subjects = {s.id: s.name for s in db.scalars(select(Subject))}
    result = Retrieval()

    # Étape 1 : la leçon ouverte (droits vérifiés : version publiée pour la classe, ou version validée).
    if lesson_id:
        lesson = db.get(Lesson, lesson_id)
        if lesson is not None:
            version = visible_version(db, student, lesson)
            course = db.get(Course, lesson.course_id)
            origin = "enseignant" if lesson.owner_id else "edu-ci"
            c = _Candidate(lesson, course, version, origin, None)
            result.sources = lesson_sources(c, terms, mode, subjects.get(course.subject_id, ""))
            result.strategy, result.lesson_id = "lecon_ouverte", lesson.id
            result.illustrations = lesson_illustrations(db, c, result.sources, terms)

    # Étapes 2 et 3 : recherche par titre, puis blocs de la ou des leçons trouvées.
    if not result.sources and terms:
        cands = candidate_lessons(db, student, subject_id)
        ranked = sorted(((_title_score(terms, phrase, c), c) for c in cands), key=lambda x: (-x[0], x[1].origin != "enseignant"))
        found = [c for score, c in ranked if score >= TITLE_THRESHOLD][:2]
        if len(found) == 2 and ranked[0][0] - ranked[1][0] > 2:
            found = found[:1]  # une leçon nettement plus pertinente : on n'en ajoute pas une seconde
        for c in found:
            picked = lesson_sources(c, terms, mode, subjects.get(c.course.subject_id, ""))[: 3 if len(found) == 1 else 2]
            result.sources += picked
            result.illustrations += lesson_illustrations(db, c, picked, terms)
        if found:
            result.strategy, result.lesson_id = "titre", found[0].lesson.id

    # Étape 4 : documents déposés (et toujours en complément pour une correction ou une préparation d'examen).
    if not result.sources or mode in DOC_KINDS:
        kinds = DOC_KINDS.get(mode)
        passages = search(db, query, subject_id=subject_id, level=student.level, kinds=kinds, k=4)
        if not passages and kinds:
            passages = search(db, query, subject_id=subject_id, level=student.level, k=4)
        limit = 4 if not result.sources else 2
        for p in passages[:limit]:
            result.sources.append(TutorSource(
                type="document", title=p.title, section=f"page {p.page}" if p.page else "", content=p.content[:MAX_PASSAGE_CHARS],
                origin="document", ref=f"c{p.chunk_id}", page=p.page, document_id=p.document_id, kind=p.kind,
            ))
        if passages and result.strategy == "aucune":
            result.strategy = "documents"
    result.illustrations = [{**ill, "label": f"Figure {chr(65 + i)}"} for i, ill in enumerate(result.illustrations[:MAX_ILLUSTRATIONS])]
    return result
