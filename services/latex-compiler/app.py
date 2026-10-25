"""Service de compilation LaTeX d'Edu-CI (isolé de l'API et de la base de données).

POST /compile : source principal + fichiers (images) + figures TikZ
             -> PDF, erreurs avec numéro de ligne, journal, figures en SVG.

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


@app.post("/compile")
def compile_latex(data: CompileIn, x_compiler_token: str = Header(default="")):
    if not TOKEN or x_compiler_token != TOKEN:
        raise HTTPException(status_code=401, detail="Jeton de compilation invalide.")
    total = sum(len(f.data_b64) * 3 // 4 for f in data.files)
    if total > MAX_FILES_BYTES:
        raise HTTPException(status_code=413, detail="Fichiers trop volumineux.")
    if not _lock.acquire(timeout=TIMEOUT + 30):
        raise HTTPException(status_code=503, detail="Service de compilation occupé, réessaie dans un instant.")
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="educi-") as tmp:
            work = Path(tmp)
            shutil.copy(CLS, work / "educi.cls")
            (work / "main.tex").write_text(data.main, encoding="utf-8")
            for f in data.files:
                target = work / _safe(f.path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(base64.b64decode(f.data_b64))
            ok, log, errors = _tectonic(work, "main.tex", TIMEOUT)
            pdf = (work / "main.pdf").read_bytes() if ok and (work / "main.pdf").exists() else None

            figures: list[str | None] = [None] * len(data.figures)
            if data.figures and ok:
                doc = FIGURE_HEADER + data.figure_preamble + "\n\\begin{document}\n" + "\n".join(data.figures) + "\n\\end{document}\n"
                (work / "figures.tex").write_text(doc, encoding="utf-8")
                fig_ok, _, _ = _tectonic(work, "figures.tex", max(30, TIMEOUT - int(time.monotonic() - started)))
                if fig_ok and (work / "figures.pdf").exists():
                    try:
                        _run(["mutool", "draw", "-q", "-F", "svg", "-o", "fig-%d.svg", "figures.pdf"], work, 60)
                    except subprocess.TimeoutExpired:
                        pass
                    for i in range(len(data.figures)):
                        svg = work / f"fig-{i + 1}.svg"
                        if svg.exists():
                            figures[i] = svg.read_text(errors="replace")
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
