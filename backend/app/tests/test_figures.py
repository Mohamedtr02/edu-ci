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


APPLICATIONS = r"""\documentclass{educi}
\lecon{Applications}
\begin{document}
\begin{qcm}{Avant}
  \bonne{a} \mauvaise{b}
\end{qcm}
\begin{exemple}
On définit : $f(1)=a$, $f(2)=b$, $f(3)=c$.

Cette correspondance est une application.

\begin{center}
\begin{tikzpicture}[>=Stealth, every node/.style={font=\small}]
  \draw[thick] (0,0) ellipse (0.85 and 2);
  \draw[thick] (4,0) ellipse (0.85 and 2);
  \node at (0,2.3) {$E$}; \node at (4,2.3) {$F$};
  \node (e1) at (0,1.2) {$1$}; \node (f1) at (4,1.35) {$a$};
  \draw[->,thick,blue] (e1) -- (f1);
\end{tikzpicture}
\end{center}

L'élément $d$ ne possède aucun antécédent.
\end{exemple}
\begin{exemple}
Soient $a, b \in [0;+\infty[$. L'application est injective.

\begin{tikzpicture}
\begin{axis}[axis lines=middle, xmin=0, xmax=8, samples=150]
\addplot[blue, thick, domain=0:8] {sqrt(x+1)};
\end{axis}
\end{tikzpicture}

La courbe est strictement croissante.
\begin{vraifaux}{Dans le bloc}{vrai}
\end{vraifaux}
\end{exemple}
\begin{qcm}{Après}
  \bonne{a} \mauvaise{b}
\end{qcm}
\end{document}
"""


def test_figures_inside_blocks_are_figures():
    """Une figure placée dans un exemple ou une définition s'affiche comme figure, pas comme code TikZ."""
    from app.services.latex_lesson import iter_blocks

    parsed = parse_lesson(APPLICATIONS)
    blocs = [b for b in parsed.blocks if b["type"] == "bloc"]
    assert len(blocs) == 2 and len(parsed.figure_sources) == 2
    first, second = blocs
    assert [i["type"] for i in first["items"]] == ["paragraph", "paragraph", "tikz", "paragraph"]
    assert first["items"][2]["figure"] == 0 and figure_summary(first["items"][2]["source"]).startswith("étiquettes : E, F, 1, a")
    # le texte du bloc (recherche, tuteur, indices) ne contient plus le code de la figure
    assert "tikzpicture" not in first["content"] and "ellipse" not in first["content"]
    assert "Cette correspondance est une application." in first["content"] and "antécédent" in first["content"]
    assert [i["type"] for i in second["items"]] == ["paragraph", "tikz", "paragraph"]
    assert figure_summary(second["items"][1]["source"]) == "courbe de y = sqrt(x+1) sur [0 ; 8]"
    # une question dans un bloc illustré est signalée et ne décale pas les numéros des autres questions
    assert [q["key"] for q in parsed.questions] == ["q1", "q2"]
    assert any("Question placée dans un bloc illustré" in w["message"] for w in parsed.warnings)
    assert [b["type"] for _, b in iter_blocks(parsed.blocks)].count("tikz") == 2
    # sans figure, un bloc reste tel quel (pas d'éléments)
    plain = parse_lesson("\\documentclass{educi}\n\\lecon{x}\n\\begin{document}\n\\begin{definition}\nTexte $x$.\n\\end{definition}\n\\end{document}\n")
    assert "items" not in plain.blocks[0] and plain.blocks[0]["content"] == "Texte $x$."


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
