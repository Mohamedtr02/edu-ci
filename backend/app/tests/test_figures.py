"""Courbes (PGFPlots), tableaux de signes et de variations (tkz-tab), packages préinstallés, figures expliquées par le tuteur."""
import re
from pathlib import Path

from app.services.ai_tutor import TutorRequest, build_system
from app.services.latex_lesson import CLASS_PACKAGES, PRELOADED_PACKAGES, figure_summary, parse_lesson

COMPILER = Path(__file__).resolve().parents[3] / "services" / "latex-compiler"

CURVE = r"""\begin{tikzpicture}
\begin{axis}[axis lines=middle, domain=-2:3, xlabel={$x$}, title={Fonction carré}]
  \addplot[blue, thick] {x^2 - 1};
  \addlegendentry{$f(x) = x^2 - 1$}
  \addplot[red, domain=0:3] {2*x + 1};
  \addplot coordinates {(0,1) (1,3)};
\end{axis}
\end{tikzpicture}"""

TABLE = r"""\begin{tikzpicture}
\tkzTabInit{$x$/1, $f'(x)$/1, $f(x)$/2}{$-\infty$, $0$, $+\infty$}
\tkzTabLine{, -, z, +, }  % signe de la dérivée
\tkzTabVar{+/ $+\infty$, -/ $-1$, +/ $+\infty$}
\end{tikzpicture}"""

GEOMETRY = r"""\begin{tikzpicture}
\draw (0,0) node[below left]{$A$} -- (4,0) node[below right]{$B$} -- (1,3) node[above]{$C$} -- cycle;
\node[below] (I) at (2,0) {$I$};
\end{tikzpicture}"""


def test_figure_summaries():
    assert figure_summary(CURVE) == (
        "courbe de y = x^2 - 1 sur [-2 ; 3] ; courbe de y = 2*x + 1 sur [0 ; 3] ; points (0,1) (1,3) ; "
        "xlabel : x ; title : Fonction carré ; légende : f(x) = x^2 - 1"
    )
    assert figure_summary(TABLE) == "tableau : x = -∞, 0, +∞ ; signe de f'(x) : - 0 + ; variations de f(x) : +∞ ↘ -1 ↗ +∞"
    assert figure_summary(GEOMETRY) == "étiquettes : A, B, C, I ; 1 tracé(s)"
    assert len(figure_summary(CURVE * 20, limit=100)) == 100


def test_curves_and_tables_are_figures_in_the_preview():
    src = "\\documentclass{educi}\n\\lecon{Fonctions}\n\\begin{document}\n" + CURVE + "\n" + TABLE + "\n\\end{document}\n"
    parsed = parse_lesson(src)
    assert [b["type"] for b in parsed.blocks] == ["tikz", "tikz"] and len(parsed.figure_sources) == 2
    assert not parsed.warnings  # pgfplots et tkz-tab sont chargés par la classe : rien à déclarer


def test_packages_outside_the_preinstalled_list_are_flagged():
    src = "\\documentclass{educi}\n\\usepackage{pgfplots,lipsum}\n\\usepackage[french]{babel}\n\\usepackage{xlop}\n\\lecon{x}\n\\begin{document}\nx\n\\end{document}\n"
    warnings = parse_lesson(src).warnings
    assert len(warnings) == 1 and "« lipsum » non préinstallé" in warnings[0]["message"] and warnings[0]["line"] == 2
    assert warnings[0]["level"] == "warning"  # signalé, pas bloquant


def test_preinstalled_packages_match_the_compiler_image():
    cls = (COMPILER / "educi.cls").read_text(encoding="utf-8")
    warm = (COMPILER / "warmup.tex").read_text(encoding="utf-8")
    required = {p.strip() for m in re.finditer(r"^\\RequirePackage(?:\[[^\]]*\])?\{([^}]+)\}", cls, re.M) for p in m.group(1).split(",")}
    warmed = {p.strip() for m in re.finditer(r"^\\usepackage(?:\[[^\]]*\])?\{([^}]+)\}", warm, re.M) for p in m.group(1).split(",")}
    assert required == CLASS_PACKAGES
    assert PRELOADED_PACKAGES == CLASS_PACKAGES | warmed | {"inputenc", "fontenc"}
    app = (COMPILER / "app.py").read_text(encoding="utf-8")
    assert "\\usepackage{pgfplots}" in app and "\\usepackage{tkz-tab}" in app  # figures compilées seules


def test_tutor_prompt_explains_figures_from_their_code():
    req = TutorRequest(history=[], message="Que montre le tableau ?", lesson=None, exercise=None, exercise_attempted=False, level="1re",
                       illustrations=[{"label": "Figure A", "caption": "Variations de f", "alt": "", "summary": figure_summary(TABLE)}])
    system = build_system(req)
    assert "[Figure A] Variations de f ; contenu lu dans le code de la figure : tableau : x = -∞, 0, +∞" in system
    assert "variations de f(x) : +∞ ↘ -1 ↗ +∞" in system and "Tu ne vois pas les images" in system


def test_tutor_shows_matching_tables(seeded, make_admin, make_user, monkeypatch):
    """Une question sur le « tableau de variations » retrouve la figure grâce à son contenu, même sans légende."""
    import app.services.tutor_retrieval as tr
    from app.models import LatexBuild
    from app.tests.test_library import chapter

    admin = make_admin()
    cid = chapter(admin, title="Fonctions")
    lid = admin.post(f"/chapters/{cid}/lessons", {"title": "Dérivation"}).json()["id"]
    src = ("\\documentclass{educi}\n\\matiere{Mathématiques}\\niveau{3e}\\chapitre{Fonctions}\n\\lecon{Dérivation et variations}\n"
           "\\begin{document}\n\\section{Sens de variation}\n\\begin{propriete}\nSi $f'(x) > 0$ alors $f$ est croissante.\n\\end{propriete}\n"
           + TABLE + "\n\\end{document}\n")
    admin.put(f"/lessons/{lid}/draft", {"source": src})
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    from app.db.session import SessionLocal
    from app.models import Lesson, LessonVersion

    with SessionLocal() as s:  # compilation simulée : la figure existe
        lesson = s.get(Lesson, lid)
        version = s.get(LessonVersion, lesson.current_version_id)
        build = s.query(LatexBuild).filter_by(lesson_id=lid, source_hash=version.source_hash).one_or_none()
        if build is None:
            build = LatexBuild(lesson_id=lid, source_hash=version.source_hash)
            s.add(build)
        build.status, build.figures = "ready", ["<svg xmlns='http://www.w3.org/2000/svg'/>"]
        s.commit()
    student = make_user("student")
    r = student.post("/ai/chat", {"message": "Comment lire le tableau de variations de la dérivation ?", "mode": "comprendre"}).json()
    figs = [i for i in r["illustrations"] if i["type"] == "tikz"]
    assert figs and figs[0]["summary"].startswith("tableau : x = -∞, 0, +∞")
