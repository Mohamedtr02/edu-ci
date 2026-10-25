"""Évaluation imprimable : sujet (à distribuer) et corrigé (pour l'enseignant), en LaTeX educi.

Le PDF est produit par le même service de compilation isolé que les leçons. Les énoncés viennent des
questions figées de l'évaluation : modifier ensuite une leçon ne change pas le sujet imprimé.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.constants import LEVELS
from app.models import Exercise, MockExam, MockExamQuestion, Subject
from app.services.evaluations import KINDS, frozen
from app.services.latex_lesson import escape_text
from app.services.lessons import active_assets

VARIANTS = {"sujet": "Sujet", "corrige": "Corrigé"}


def points_label(points: float) -> str:
    value = f"{points:g}".replace(".", ",")
    return f"{value} pt" if points <= 1 else f"{value} pts"


def _answer_line(q, tex) -> str:
    """Bonne réponse en LaTeX, pour le corrigé."""
    answer = q.answer or {}
    if q.kind in ("qcm", "vrai_faux") and q.correct_index is not None and q.choices:
        letter = chr(65 + q.correct_index) if q.kind == "qcm" else ""
        return (f"{letter}. " if letter else "") + tex(q.choices[q.correct_index])
    if q.kind == "qcm_multi":
        return " ; ".join(f"{chr(65 + i)}. {tex(q.choices[i])}" for i in sorted(answer.get("correct", [])) if i < len(q.choices))
    if q.kind == "numerique":
        tol = str(answer.get("tolerance", 0) or 0)
        value = str(answer.get("value", "")).replace(".", "{,}")
        unit = escape_text(answer.get("unit", ""))
        return f"${value}$ {unit}".strip() + (f" (à ${tol.replace('.', '{,}')}$ près)" if tol not in ("0", "0.0") else "")
    if q.kind == "courte":
        return " ; ".join(escape_text(a) for a in answer.get("accepted", []))
    return ""


def exam_latex(db: Session, exam: MockExam, variant: str) -> tuple[str, dict[str, int]]:
    """Source LaTeX et fichiers (images des leçons d'origine) d'une évaluation."""
    subject = db.get(Subject, exam.subject_id)
    rows = db.execute(
        select(MockExamQuestion, Exercise).join(Exercise, Exercise.id == MockExamQuestion.exercise_id)
        .where(MockExamQuestion.exam_id == exam.id).order_by(MockExamQuestion.position)
    ).all()
    total = sum(mq.points for mq, _ in rows)
    title = escape_text(exam.title) + (" -- Corrigé" if variant == "corrige" else "")
    out = [
        "\\documentclass{educi}",
        f"\\matiere{{{escape_text(subject.name if subject else '')}}}",
        f"\\niveau{{{escape_text(LEVELS.get(exam.level, exam.level))}}}",
        f"\\chapitre{{{escape_text(KINDS.get(exam.kind, exam.kind))}}}",
        f"\\lecon{{{title}}}",
        "\\begin{document}",
    ]
    if variant == "sujet":
        out.append("\\noindent Nom et prénoms : \\rule{8cm}{0.4pt}\\hfill Classe : \\rule{2.5cm}{0.4pt}\\par\\medskip")
    out.append(f"\\noindent Durée : {exam.duration_minutes} minutes\\hfill Noté sur {points_label(total).split(' ')[0]}\\par")
    out.append("\\smallskip\\hrule\\medskip")

    assets: dict[str, int] = {}
    for n, (mq, ex) in enumerate(rows, start=1):
        q = frozen(mq, ex)
        # Les leçons LaTeX fournissent des énoncés en LaTeX ; les anciennes questions sont du texte brut.
        tex = (lambda s: str(s)) if ex.latex_key else (lambda s: escape_text(str(s)))
        if ex.latex_key and q.lesson_id:
            for path, asset_id in active_assets(db, q.lesson_id).items():
                assets.setdefault(path, asset_id)
        out.append(f"\\par\\bigskip\\noindent\\textbf{{Question {n}}}\\hfill\\textit{{({points_label(mq.points)})}}\\par\\nopagebreak")
        out.append("\\noindent " + tex(q.question))
        if q.kind in ("qcm", "qcm_multi"):
            if q.kind == "qcm_multi":
                out.append("\\par\\textit{Plusieurs réponses possibles.}")
            out.append("\\begin{enumerate}[label=$\\square$~\\Alph*.,itemsep=1pt]")
            out.extend(f"  \\item {tex(c)}" for c in q.choices or [])
            out.append("\\end{enumerate}")
        elif q.kind == "vrai_faux":
            out.append("\\par\\medskip\\noindent\\hspace{1.5em}$\\square$ Vrai\\qquad $\\square$ Faux\\par")
        elif q.kind == "numerique":
            unit = escape_text((q.answer or {}).get("unit", ""))
            out.append(f"\\par\\medskip\\noindent Réponse : \\rule{{4cm}}{{0.4pt}} {unit}\\par")
        else:
            out.append("\\par\\medskip\\noindent Réponse : \\rule{10cm}{0.4pt}\\par")
        if variant == "corrige":
            body = f"\\textbf{{Réponse :}} {_answer_line(q, tex)}"
            if q.explanation:
                body += f"\\par {tex(q.explanation)}"
            out.append(f"\\begin{{tcolorbox}}[colback=educivert!6,colframe=educivert,boxrule=0.5pt]\n{body}\n\\end{{tcolorbox}}")
    out.append("\\end{document}")
    return "\n".join(out) + "\n", assets
