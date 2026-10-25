"""Service de compilation LaTeX d'Edu-CI (isolé de l'API et de la base de données).

POST /compile : source principal + fichiers (images) + figures TikZ
             -> PDF, erreurs avec numéro de ligne, journal, figures en SVG.
POST /figures : figures TikZ seules (aperçu de l'éditeur) -> SVG ou message d'erreur pour chacune.

Sécurité : Tectonic en mode --untrusted (pas de \\write18 ni de chemins de recherche externes),
dossier temporaire par compilation, chemins de fichiers vérifiés, durée limitée, une seule
compilation à la fois, aucun secret dans l'environnement des processus, jeton exigé.
"""
import base64
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

TOKEN = os.environ.get("COMPILER_TOKEN", "")
TIMEOUT = int(os.environ.get("COMPILE_TIMEOUT", "240"))
FIGURES_TIMEOUT = int(os.environ.get("FIGURES_TIMEOUT", "300"))  # aperçu : au-delà, les figures restantes sont signalées
MAX_FILES_BYTES = 30 * 1024 * 1024
CLS = Path(__file__).with_name("educi.cls")
SAFE_PATH = re.compile(r"^[A-Za-z0-9_\-. /]+$")
ERROR_RE = re.compile(r"error: ([^:\n]+?):(\d+): (.+)")
FIGURE_HEADER = r"""\documentclass[tikz,border=3pt]{standalone}
\usepackage{amsmath,amssymb,xcolor}
\usetikzlibrary{calc,arrows.meta,positioning,patterns,angles,quotes,intersections}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\usepackage{tkz-tab}
\definecolor{educivert}{HTML}{0B6B3A}
\definecolor{educiorange}{HTML}{E8730C}
"""

app = FastAPI(title="Edu-CI — compilation LaTeX", docs_url=None, redoc_url=None)
_lock = threading.BoundedSemaphore(1)  # offre gratuite : un seul processeur partiel


class InFile(BaseModel):
    path: str = Field(max_length=200)
    data_b64: str


class FiguresIn(BaseModel):
    """Figures TikZ seules, pour l'aperçu de l'éditeur (sans compiler toute la leçon)."""

    files: list[InFile] = Field(default_factory=list, max_length=60)
    figures: list[str] = Field(default_factory=list, max_length=40)
    figure_preamble: str = Field(default="", max_length=20_000)


class CompileIn(BaseModel):
    main: str = Field(max_length=500_000)
    files: list[InFile] = Field(default_factory=list, max_length=60)
    figures: list[str] = Field(default_factory=list, max_length=40)
    figure_preamble: str = Field(default="", max_length=20_000)


def _safe(path: str) -> PurePosixPath:
    p = PurePosixPath(path)
    if not path or not SAFE_PATH.match(path) or p.is_absolute() or ".." in p.parts or p.name in ("main.tex", "educi.cls"):
        raise HTTPException(status_code=422, detail=f"Chemin de fichier refusé : {path!r}")
    return p


def _run(args: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", "/root"), "LANG": "C.UTF-8"}
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)


def _tectonic(cwd: Path, name: str, timeout: int) -> tuple[bool, str, list[dict]]:
    try:
        proc = _run(["tectonic", "--untrusted", "--keep-logs", "--chatter", "minimal", name], cwd, timeout)
    except subprocess.TimeoutExpired:
        return False, "", [{"line": None, "message": f"Compilation trop longue (plus de {timeout} s) : document trop lourd ou boucle infinie."}]
    log_file = cwd / (Path(name).stem + ".log")
    log = log_file.read_text(errors="replace") if log_file.exists() else ""
    output = (proc.stdout or "") + (proc.stderr or "")
    errors = []
    for m in ERROR_RE.finditer(output):
        file = m.group(1).strip()
        main = file in (name, Path(name).stem)
        # Erreur dans un fichier inclus (\input) : on indique le fichier, la ligne est celle de ce fichier.
        errors.append({"line": int(m.group(2)), "message": m.group(3).strip(), "file": None if main else (file if file.endswith(".tex") else f"{file}.tex")})
    if proc.returncode != 0 and not errors:
        tail = [line for line in output.splitlines() if line.strip()][-3:]
        errors = [{"line": None, "message": " ".join(tail) or "Échec de la compilation."}]
    return proc.returncode == 0, (output + "\n" + log)[-20_000:], errors


@app.get("/health")
def health():
    return {"status": "ok", "tectonic": shutil.which("tectonic") is not None}


def _check_token(token: str) -> None:
    if not TOKEN or token != TOKEN:
        raise HTTPException(status_code=401, detail="Jeton de compilation invalide.")


def _write_files(work: Path, files: list[InFile]) -> None:
    if sum(len(f.data_b64) * 3 // 4 for f in files) > MAX_FILES_BYTES:
        raise HTTPException(status_code=413, detail="Fichiers trop volumineux.")
    shutil.copy(CLS, work / "educi.cls")
    for f in files:
        target = work / _safe(f.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(f.data_b64))


def _figures_doc(preamble: str, figures: list[str]) -> str:
    return FIGURE_HEADER + preamble + "\n\\begin{document}\n" + "\n".join(figures) + "\n\\end{document}\n"


def _svgs(work: Path, name: str, count: int) -> list[str | None]:
    """Une page du PDF par figure (classe standalone) -> un SVG par page."""
    out: list[str | None] = [None] * count
    if not (work / f"{name}.pdf").exists():
        return out
    try:
        _run(["mutool", "draw", "-q", "-F", "svg", "-o", f"{name}-%d.svg", f"{name}.pdf"], work, 60)
    except subprocess.TimeoutExpired:
        return out
    for i in range(count):
        svg = work / f"{name}-{i + 1}.svg"
        if svg.exists():
            out[i] = svg.read_text(errors="replace")
    return out


def _figure_starts(preamble: str, figures: list[str]) -> list[int]:
    """Première ligne de chaque figure dans le document produit par _figures_doc."""
    line = (FIGURE_HEADER + preamble + "\n\\begin{document}\n").count("\n") + 1
    starts = []
    for fig in figures:
        starts.append(line)
        line += fig.count("\n") + 1
    return starts


def _render_figures(work: Path, figures: list[str], preamble: str, deadline: float) -> tuple[list[str | None], list[str | None], list[bool]]:
    """Compile les figures en un seul document. Si l'une est fautive, la ligne de l'erreur la désigne : on la met de
    côté avec son message et on recompile les autres ensemble (deux passes pour une figure fautive, au lieu d'une
    compilation par figure : important sur un processeur lent).
    Renvoie, pour chaque figure : SVG ou None, message d'erreur ou None, et « à réessayer » (temps dépassé)."""
    n = len(figures)
    svgs: list[str | None] = [None] * n
    messages: list[str | None] = [None] * n
    retry = [False] * n
    remaining = list(range(n))
    attempt = 0
    while remaining:
        budget = int(deadline - time.monotonic())
        if budget < 5:
            for i in remaining:
                messages[i], retry[i] = "Temps de compilation dépassé.", True
            break
        attempt += 1
        batch = [figures[i] for i in remaining]
        name = f"figures{attempt}"
        (work / f"{name}.tex").write_text(_figures_doc(preamble, batch), encoding="utf-8")
        ok, _, errors = _tectonic(work, f"{name}.tex", budget)
        if ok:
            for i, svg in zip(remaining, _svgs(work, name, len(batch))):
                svgs[i], messages[i] = svg, None if svg else "Conversion en image impossible."
            break
        if errors and errors[0]["line"] is None and "trop longue" in errors[0]["message"]:
            for i in remaining:  # pas une erreur de la figure : elle sera redemandée
                messages[i], retry[i] = "Temps de compilation dépassé.", True
            break
        starts = _figure_starts(preamble, batch)
        culprit = None
        for e in errors:
            if e.get("line") and not e.get("file") and e["line"] >= starts[0]:
                k = max(j for j, s in enumerate(starts) if s <= e["line"])
                culprit, message = remaining[k], e["message"]
                break
        if culprit is None:  # erreur non localisée (préambule…) : toutes les figures restantes la partagent
            for i in remaining:
                messages[i] = _first_error(errors)
            break
        messages[culprit] = message
        remaining.remove(culprit)
    return svgs, messages, retry


def _first_error(errors: list[dict]) -> str:
    if not errors:
        return "Erreur de compilation."
    e = errors[0]
    # Ligne comptée dans le document des figures : peu parlante pour l'auteur, on ne garde que le message.
    return e["message"]


@app.post("/compile")
def compile_latex(data: CompileIn, x_compiler_token: str = Header(default="")):
    _check_token(x_compiler_token)
    if not _lock.acquire(timeout=TIMEOUT + 30):
        raise HTTPException(status_code=503, detail="Service de compilation occupé, réessaie dans un instant.")
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="educi-") as tmp:
            work = Path(tmp)
            _write_files(work, data.files)
            (work / "main.tex").write_text(data.main, encoding="utf-8")
            ok, log, errors = _tectonic(work, "main.tex", TIMEOUT)
            pdf = (work / "main.pdf").read_bytes() if ok and (work / "main.pdf").exists() else None
            figures: list[str | None] = [None] * len(data.figures)
            if data.figures and ok:
                figures, _, _ = _render_figures(work, data.figures, data.figure_preamble, started + TIMEOUT)
            return {
                "ok": ok and pdf is not None,
                "pdf_b64": base64.b64encode(pdf).decode() if pdf else None,
                "errors": errors,
                "log": log,
                "figures": figures,
                "seconds": round(time.monotonic() - started, 1),
            }
    finally:
        _lock.release()


@app.post("/figures")
def compile_figures(data: FiguresIn, x_compiler_token: str = Header(default="")):
    """Figures seules (aperçu de l'éditeur) : SVG et message d'erreur pour chacune."""
    _check_token(x_compiler_token)
    if not _lock.acquire(timeout=TIMEOUT + 30):
        raise HTTPException(status_code=503, detail="Service de compilation occupé, réessaie dans un instant.")
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="educi-fig-") as tmp:
            work = Path(tmp)
            _write_files(work, data.files)
            svgs, messages, retry = _render_figures(work, data.figures, data.figure_preamble, started + FIGURES_TIMEOUT)
            return {"figures": svgs, "errors": messages, "retry": retry, "seconds": round(time.monotonic() - started, 1)}
    finally:
        _lock.release()
