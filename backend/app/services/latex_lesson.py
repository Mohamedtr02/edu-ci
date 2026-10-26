"""Lecture des leçons LaTeX écrites avec la classe Edu-CI (`\\documentclass{educi}`).

Le source LaTeX reste la référence (il est compilé tel quel en PDF). Ce module en extrait, sans
compilateur :
- les métadonnées (matière, niveau, série, chapitre, titre, titres alternatifs, mots-clés, source) ;
- une suite de blocs typés pour l'aperçu instantané et la version téléphone (formules affichées par
  KaTeX côté navigateur), pour la recherche par titre et pour les extraits envoyés au tuteur IA ;
- les questions (QCM, réponse numérique) corrigées automatiquement par la plateforme.

Tout ce qui n'est pas reconnu est conservé tel quel (bloc « raw ») et signalé : rien n'est perdu,
le PDF compilé reste fidèle.
"""
import bisect
import hashlib
import re
from dataclasses import dataclass, field

META_COMMANDS = ("matiere", "niveau", "serie", "chapitre", "lecon", "titresalternatifs", "motscles", "source")
BLOCK_KINDS = {
    "definition": "Définition",
    "propriete": "Propriété",
    "theoreme": "Théorème",
    "methode": "Méthode",
    "exemple": "Exemple",
    "remarque": "Remarque",
}
# Environnements rendus dans le texte par l'afficheur (listes, formules, tableaux).
TEXT_ENVS = {
    "itemize", "enumerate", "equation", "equation*", "align", "align*", "gather", "gather*",
    "multline", "multline*", "eqnarray", "eqnarray*", "tabular", "array", "cases", "flushleft", "flushright", "quote",
}
# Commandes de mise en page sans contenu, ignorées dans l'aperçu.
LAYOUT_RE = re.compile(
    r"\\(medskip|bigskip|smallskip|newpage|clearpage|noindent|centering|maketitle|hfill|vfill|par|tableofcontents)\b\s*"
    r"|\\(vspace|hspace)\*?\{[^{}]*\}"
)
SECTION_RE = re.compile(r"\\(section|subsection|subsubsection)\*?\s*\{")
BEGIN_RE = re.compile(r"\\begin\s*\{([^{}]+)\}")


# Environnements de questions et leur nombre d'arguments obligatoires.
QUESTION_ENVS = {"qcm": 1, "vraifaux": 2, "numerique": 3, "courte": 2, "etapes": 1}
QUESTION_TYPES = ("qcm", "vraifaux", "numerique", "courte", "etapes")

# Packages chargés par la classe educi ou préinstallés dans le service de compilation
# (services/latex-compiler/educi.cls et warmup.tex : garder les trois listes en accord).
CLASS_PACKAGES = {"babel", "amsmath", "amssymb", "graphicx", "tikz", "xcolor", "tcolorbox", "geometry", "enumitem", "array", "pgfplots", "tkz-tab"}
PRELOADED_PACKAGES = CLASS_PACKAGES | {
    "multicol", "siunitx", "booktabs", "mathrsfs", "cancel", "tabularx", "wrapfig", "float", "caption", "subcaption",
    "fancyhdr", "lastpage", "stmaryrd", "esvect", "mathtools", "amsthm", "multirow", "colortbl", "xlop", "icomma", "ulem",
    "inputenc", "fontenc",  # noyau LaTeX
}
# Figures, ou correction détaillée (qui ne doit pas rester dans le texte du bloc envoyé à l'élève).
FIGURE_IN_BLOC_RE = re.compile(r"\\begin\s*\{tikzpicture\}|\\includegraphics|\\correction\b")


def shuffled_order(key: str, n: int, salt: str = "etapes") -> list[int]:
    """Ordre de présentation mélangé, mais toujours le même pour une question (déterministe) : étapes d'une
    démonstration (jamais déjà dans le bon ordre) ou choix d'un QCM (salt="qcm")."""
    import random

    order = list(range(n))
    random.Random(int(hashlib.sha256(f"{salt}:{key}".encode()).hexdigest()[:12], 16)).shuffle(order)
    if salt == "etapes" and n > 1 and order == list(range(n)):
        order = order[1:] + order[:1]  # jamais déjà dans le bon ordre
    return order


def shuffle_qcm_block(b: dict) -> bool:
    """Mélange une fois les choix d'un QCM (la bonne réponse n'est plus toujours en A), sauf option « fixe ».
    b["order"][k] = position dans le source du choix affiché en k-ième. Renvoie True si le bloc a changé."""
    if b["type"] != "qcm" or "order" in b or b.get("fixed") or len(b.get("choices", [])) < 2:
        return False
    order = shuffled_order(b["key"], len(b["choices"]), salt="qcm")
    b["choices"], b["order"] = [b["choices"][i] for i in order], order
    return True


def shuffle_stored_blocks(blocks: list) -> bool:
    """Versions enregistrées avant le mélange des QCM : même ordre que celui que donne le lecteur aujourd'hui."""
    changed = False
    for _, b in iter_blocks(blocks, include_corrections=True):
        changed = shuffle_qcm_block(b) or changed
    return changed


HIDDEN_CMD_RE = re.compile(r"\\(reponse|critere)\s*(?=\{)")
ID_RE = re.compile(r"[A-Za-z0-9_.\-]{1,64}")


def parse_keyvals(text: str) -> dict:
    """[id=ex1, titre={Somme, différence}, niveau=fixation] -> dict (virgules entre accolades respectées)."""
    out: dict = {}
    for part in _split_top(text):
        if "=" in part:
            k, v = part.split("=", 1)
            v = v.strip()
            if v.startswith("{") and v.endswith("}"):
                v = v[1:-1].strip()
            out[normalize_word(k)] = v
        elif part.strip():
            out[normalize_word(part)] = True
    return out


def normalize_answer(text: str) -> str:
    """Forme comparable d'une réponse courte : sans $, espaces ni mise en forme, virgule décimale -> point."""
    t = text.strip().strip("$").replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")
    t = re.sub(r"\\(left|right|displaystyle|,|;|!|quad)", "", t)
    t = re.sub(r"(?<=\d),(?=\d)", ".", t)
    t = re.sub(r"[\s$]", "", t).rstrip(".")
    return normalize_word(t)


def _number(text: str) -> float | None:
    t = normalize_answer(text)
    m = re.fullmatch(r"\\frac\{(-?[\d.]+)\}\{(-?[\d.]+)\}", t) or re.fullmatch(r"(-?[\d.]+)/(-?[\d.]+)", t)
    try:
        if m:
            return float(m.group(1)) / float(m.group(2))
        return float(t)
    except (ValueError, ZeroDivisionError):
        return None


def answer_mismatch(q: dict, answer: str | None) -> str | None:
    """Message si la bonne réponse d'un QCM ne correspond pas à la réponse attendue de la sous-question.
    Seulement pour une réponse courte : une réponse rédigée (démonstration) ne se compare pas."""
    if not answer or len(normalize_answer(answer)) > 40:
        return None
    expected = [a for a in (x.strip() for x in answer.split(";")) if a]

    def same(a: str, b: str) -> bool:
        na, nb = _number(a), _number(b)
        return normalize_answer(a) == normalize_answer(b) or (na is not None and nb is not None and abs(na - nb) < 1e-9)

    if q["type"] == "qcm":
        good = [c["text"] for c in q.get("choices", []) if c["correct"]]
        if good and not all(any(same(g, e) for e in expected) for g in good):
            return f"la bonne réponse du QCM (« {' ; '.join(good)} ») ne correspond pas à la réponse attendue (« {answer} ») : vérifie."
    elif q["type"] == "numerique":
        value, tol = _number(q.get("answer", "")), _number(q.get("tolerance", "0") or "0") or 0
        target = _number(expected[0]) if expected else None
        if value is not None and target is not None and abs(value - target) > tol + 1e-9:
            return f"la réponse numérique ({q['answer']}) ne correspond pas à la réponse attendue ({answer}) : vérifie."
    elif q["type"] == "vraifaux":
        if normalize_answer(expected[0]) in ("vrai", "faux") and normalize_answer(expected[0]) != q.get("answer"):
            return f"le vrai/faux attend « {q.get('answer')} » mais la réponse attendue est « {answer} » : vérifie."
    elif q["type"] == "courte":
        if not any(same(a, e) for a in q.get("accepted", []) for e in expected):
            return f"aucune réponse acceptée ne correspond à la réponse attendue (« {answer} ») : vérifie."
    return None


def _bloc_text(b: dict) -> str:
    """Texte d'un élément de bloc illustré (les figures n'en ont pas, sauf leur légende)."""
    if b["type"] == "paragraph":
        return b["content"]
    if b["type"] == "bloc":
        return f"{b['label']} : {b['content']}"
    if b["type"] == "heading":
        return b["text"]
    return ""


def iter_blocks(blocks: list, top: int | None = None, *, include_corrections: bool = False):
    """(indice du bloc de premier niveau, bloc) pour tous les blocs, y compris ceux placés dans un bloc illustré.
    Le contenu des corrections n'est parcouru que sur demande (il ne doit pas fuiter vers les élèves ou le tuteur)."""
    for j, b in enumerate(blocks):
        index = j if top is None else top
        yield index, b
        if b["type"] != "correction" or include_corrections:
            yield from iter_blocks(b.get("items") or [], index, include_corrections=include_corrections)


def correction_figures(blocks: list) -> dict[int, int]:
    """Figure TikZ -> numéro de la correction qui la contient (figures à ne pas servir avant la tentative)."""
    out = {}
    for _, b in iter_blocks(blocks, include_corrections=True):
        if b["type"] == "correction":
            for _, item in iter_blocks(b.get("items") or [], include_corrections=True):
                if item["type"] == "tikz":
                    out.setdefault(item["figure"], b["index"])
    return out


USEPACKAGE_RE = re.compile(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}")


def parse_options(text: str) -> dict:
    """[partiel, difficulte=2, unite=cm] -> {"partiel": True, "difficulte": "2", "unite": "cm"}"""
    out: dict = {}
    for part in text.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[normalize_word(k)] = v.strip()
        elif part.strip():
            out[normalize_word(part)] = True
    return out


def normalize_word(s: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFKD", s.strip().lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


@dataclass
class Parsed:
    meta: dict
    blocks: list
    warnings: list = field(default_factory=list)  # [{line, message, level}]
    images: list = field(default_factory=list)  # chemins utilisés par \includegraphics
    figure_sources: list = field(default_factory=list)  # sources TikZ, dans l'ordre
    includes: list = field(default_factory=list)  # fichiers inclus (\input) effectivement utilisés
    exercises: list = field(default_factory=list)  # exercices et sous-questions : couverture par les QCM (éditeur)
    main_qcm_orders: list = field(default_factory=list)  # ordre affiché des choix de chaque QCM du fichier principal

    @property
    def questions(self) -> list:
        """Questions corrigées automatiquement, où qu'elles soient (dans un exercice, une sous-question…)."""
        return [b for _, b in iter_blocks(self.blocks) if b["type"] in QUESTION_TYPES]


def strip_comments(src: str) -> str:
    """Retire les commentaires % (sauf \\%) en gardant les sauts de ligne, pour des numéros de ligne exacts."""
    return "\n".join(re.sub(r"(?<!\\)%.*$", "", line) for line in src.split("\n"))


def read_group(s: str, i: int, open_c: str = "{", close_c: str = "}") -> tuple[str, int] | None:
    """Lit un groupe équilibré qui commence à s[i] (après espaces). Renvoie (contenu, index après)."""
    n = len(s)
    while i < n and s[i] in " \t\n":
        i += 1
    if i >= n or s[i] != open_c:
        return None
    depth, j = 0, i
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == open_c:
            depth += 1
        elif c == close_c:
            depth -= 1
            if depth == 0:
                return s[i + 1 : j], j + 1
        j += 1
    return None


def find_env_end(s: str, name: str, start: int) -> tuple[int, int] | None:
    """Trouve le \\end{name} correspondant (imbrication gérée). Renvoie (début du \\end, fin)."""
    pat = re.compile(r"\\(begin|end)\s*\{" + re.escape(name) + r"\}")
    depth = 1
    for m in pat.finditer(s, start):
        depth += 1 if m.group(1) == "begin" else -1
        if depth == 0:
            return m.start(), m.end()
    return None


def latex_to_text(s: str) -> str:
    """Texte brut pour la recherche : commandes retirées, arguments conservés."""
    s = re.sub(r"\\(begin|end)\s*\{[^{}]*\}", " ", s)
    s = re.sub(r"\\[a-zA-Z@]+\*?(\[[^\]]*\])?", " ", s)
    s = re.sub(r"[{}$&\\~^_]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _split_list(value: str, seps: str = ";,") -> list[str]:
    return [p.strip() for p in re.split(f"[{re.escape(seps)}]", value) if p.strip()]


INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
MAX_INPUT_DEPTH = 3


def _resolve(name: str, includes: dict[str, str]) -> str | None:
    name = name.strip()
    for candidate in (name, f"{name}.tex"):
        if candidate in includes:
            return candidate
    return None


def expand_inputs(src: str, includes: dict[str, str], *, file: str = "", main_line: int | None = None, depth: int = 0,
                  missing: list | None = None, used: set | None = None) -> tuple[str, list[tuple[str, int, int]]]:
    """Insère le contenu des \\input / \\include connus. Renvoie le texte et, pour chaque ligne produite,
    (fichier d'origine, ligne dans ce fichier, ligne correspondante du fichier principal)."""
    out_lines: list[str] = []
    out_map: list[tuple[str, int, int]] = []
    for i, line in enumerate(strip_comments(src).split("\n"), start=1):
        ml = main_line if main_line is not None else i
        here = (file, i, ml)
        cur, cur_map, pos = "", here, 0
        for m in INPUT_RE.finditer(line):
            cur += line[pos : m.start()]
            pos = m.end()
            target = _resolve(m.group(1), includes)
            if target is None or depth >= MAX_INPUT_DEPTH:
                if missing is not None and target is None:
                    missing.append((ml, m.group(1).strip()))
                cur += m.group(0)
                continue
            if used is not None:
                used.add(target)
            text, tmap = expand_inputs(includes[target], includes, file=target, main_line=ml, depth=depth + 1, missing=missing, used=used)
            parts = text.split("\n")
            cur += parts[0]
            for k, part in enumerate(parts[1:], start=1):
                out_lines.append(cur)
                out_map.append(cur_map)
                cur, cur_map = part, tmap[k] if k < len(tmap) else (target, k + 1, ml)
        cur += line[pos:]
        out_lines.append(cur)
        out_map.append(cur_map)
    return "\n".join(out_lines), out_map


class _Parser:
    def __init__(self, src: str, known_assets: set[str] | None, includes: dict[str, str] | None = None):
        self.linemap: list[tuple[str, int, int]] | None = None
        missing: list = []
        used: set = set()
        if includes is not None:
            src, self.linemap = expand_inputs(src, includes, missing=missing, used=used)
        self.src = strip_comments(src)
        self.line_starts = [0] + [m.end() for m in re.finditer(r"\n", self.src)]
        self.known_assets = known_assets
        self.result = Parsed(meta={}, blocks=[])
        self.result.includes = sorted(used)
        self.q_index = 0
        # Questions écrites depuis le dernier titre ou la dernière correction : une \correction{…} placée
        # après elles (hors de leur environnement) les corrige toutes.
        self.pending_questions: list[str] = []
        self.questions_by_key: dict[str, dict] = {}
        self.correction_index = 0
        # Identifiants des questions : celles d'un exercice dérivent de son id (ex1.a), stables quand on insère ou
        # déplace des questions ; les questions libres gardent leur numéro d'ordre (q1, q2…) comme avant.
        self.legacy_index = 0
        self.exercise: dict | None = None  # exercice en cours : {uid, number, direct, letters}
        self.subq: dict | None = None  # sous-question en cours : {uid, qcm, answer, criteria, count}
        self.exercise_count = 0
        self.structure_ids: dict[str, int] = {}  # id d'exercice ou de sous-question -> ligne
        self.question_ids: dict[str, int] = {}  # clé de question -> ligne
        for line, name in missing:
            self.result.warnings.append({"line": line, "message": f"Fichier inclus introuvable : « {name} ». Ajoute-le dans les fichiers de la leçon.", "level": "error"})

    def _origin(self, idx: int) -> tuple[str, int, int]:
        raw = bisect.bisect_right(self.line_starts, idx)
        if self.linemap and 0 < raw <= len(self.linemap):
            return self.linemap[raw - 1]
        return ("", raw, raw)

    def line(self, idx: int) -> int:
        """Ligne du fichier principal (pour aller à la bonne ligne dans l'éditeur)."""
        return self._origin(idx)[2]

    def warn(self, idx: int, message: str, level: str = "warning") -> None:
        file, file_line, main_line = self._origin(idx)
        if file:
            message += f" (fichier {file}, ligne {file_line})"
        self.result.warnings.append({"line": main_line, "message": message, "level": level})

    # --- Métadonnées -------------------------------------------------------------------------
    def parse_meta(self, preamble: str) -> None:
        meta: dict = {}
        for cmd in META_COMMANDS:
            m = re.search(r"\\" + cmd + r"\s*(?=\{)", preamble)
            if m:
                g = read_group(preamble, m.end())
                if g:
                    meta[cmd] = g[0].strip()
        self.result.meta = {
            "matiere": meta.get("matiere", ""),
            "niveau": meta.get("niveau", ""),
            "serie": meta.get("serie", ""),
            "chapitre": meta.get("chapitre", ""),
            "lecon": meta.get("lecon", ""),
            "titres_alternatifs": _split_list(meta.get("titresalternatifs", ""), ";"),
            "mots_cles": _split_list(meta.get("motscles", "")),
            "source": meta.get("source", ""),
            "macros": self.parse_macros(preamble),
        }

    @staticmethod
    def parse_macros(preamble: str) -> dict:
        """Macros du préambule (\\newcommand, \\DeclareMathOperator) pour que l'aperçu KaTeX les connaisse."""
        macros: dict = {}
        for m in re.finditer(r"\\(?:re)?newcommand\*?\s*\{?\s*(\\[A-Za-z]+)\s*\}?\s*(\[\d\])?\s*(?=\{)", preamble):
            g = read_group(preamble, m.end())
            if g:
                macros[m.group(1)] = g[0]
        for m in re.finditer(r"\\DeclareMathOperator\*?\s*\{\s*(\\[A-Za-z]+)\s*\}\s*(?=\{)", preamble):
            g = read_group(preamble, m.end())
            if g:
                macros[m.group(1)] = "\\operatorname{" + g[0] + "}"
        return macros

    # --- Corps -------------------------------------------------------------------------------
    def parse(self) -> Parsed:
        s = self.src
        m_doc = re.search(r"\\documentclass\s*(\[[^\]]*\])?\s*\{([^{}]*)\}", s)
        if m_doc and m_doc.group(2).strip() != "educi":
            self.warn(m_doc.start(), f"Classe « {m_doc.group(2)} » : utilise \\documentclass{{educi}} pour que la plateforme lise les blocs.")
        b = re.search(r"\\begin\s*\{document\}", s)
        e = re.search(r"\\end\s*\{document\}", s)
        if b:
            self.parse_meta(s[: b.start()])
            body_start, body_end = b.end(), e.start() if e else len(s)
            if not e:
                self.warn(len(s) - 1, "\\end{document} manquant.", "error")
        else:
            self.parse_meta(s)
            body_start, body_end = 0, len(s)
            self.warn(0, "\\begin{document} manquant : tout le fichier est lu comme le corps de la leçon.")
        if not self.result.meta.get("lecon"):
            self.warn(0, "Titre de la leçon manquant : ajoute \\lecon{…} dans le préambule.")
        self.check_packages(body_start if b else 0)
        self.result.blocks = self.parse_body(body_start, body_end)
        self.check_exercises()
        return self.result

    def check_packages(self, preamble_end: int) -> None:
        """Signale (sans bloquer) les packages non préinstallés : téléchargés pendant la compilation, lents ou en échec."""
        for m in USEPACKAGE_RE.finditer(self.src, 0, preamble_end):
            for name in (p.strip() for p in m.group(1).split(",")):
                if name and name not in PRELOADED_PACKAGES:
                    self.warn(m.start(), f"Package « {name} » non préinstallé : il sera téléchargé pendant la compilation du PDF "
                                         "(plus lent, peut échouer sur l'hébergement gratuit). L'aperçu ne change pas.")

    def parse_body(self, start: int, end: int) -> list:
        s, blocks, text_start, i = self.src, [], start, start

        def flush(upto: int) -> None:
            chunk = s[text_start:upto]
            pos = text_start
            for para in re.split(r"\n\s*\n", chunk):
                clean = LAYOUT_RE.sub("", para).strip()
                if clean:
                    blocks.append({"type": "paragraph", "content": clean, "line": self.line(s.find(para, pos) if para else pos)})
                pos += len(para) + 1

        while i < end:
            c = s.find("\\", i, end)
            if c < 0:
                break
            m_sec = SECTION_RE.match(s, c)
            m_beg = BEGIN_RE.match(s, c)
            if m_sec:
                g = read_group(s, m_sec.end() - 1)
                if g:
                    flush(c)
                    level = {"section": 1, "subsection": 2, "subsubsection": 3}[m_sec.group(1)]
                    blocks.append({"type": "heading", "level": level, "text": g[0].strip(), "line": self.line(c)})
                    self.pending_questions = []  # nouvel exercice
                    i = text_start = g[1]
                    continue
            elif m_beg:
                name = m_beg.group(1).strip()
                if name not in TEXT_ENVS:
                    found = find_env_end(s, name, m_beg.end())
                    if not found:
                        self.warn(c, f"\\begin{{{name}}} sans \\end{{{name}}}.", "error")
                        i = m_beg.end()
                        continue
                    flush(c)
                    self.env_block(name, c, m_beg.end(), found[0], blocks)
                    i = text_start = found[1]
                    continue
                found = find_env_end(s, name, m_beg.end())
                i = found[1] if found else m_beg.end()
                continue
            elif s.startswith("\\includegraphics", c):
                flush(c)
                j = c + len("\\includegraphics")
                opts = read_group(s, j, "[", "]")
                if opts:
                    j = opts[1]
                g = read_group(s, j)
                if g:
                    blocks.append(self.image_block(g[0].strip(), opts[0] if opts else "", c))
                    i = text_start = g[1]
                    continue
            elif s.startswith("\\correction", c) and not s[c + len("\\correction"):c + len("\\correction") + 1].isalpha():
                brace = c + len("\\correction")
                while brace < end and s[brace] in " \t\n":
                    brace += 1
                g = read_group(s, brace)
                if g:
                    flush(c)
                    blocks.append(self.correction_block(c, brace + 1, g[1] - 1))
                    i = text_start = g[1]
                    continue
            elif hidden := HIDDEN_CMD_RE.match(s, c):
                g = read_group(s, hidden.end())
                if g:  # \reponse, \critere : jamais dans le texte affiché
                    flush(c)
                    self.hidden_command(hidden.group(1), g[0].strip(), c)
                    i = text_start = g[1]
                    continue
            elif s.startswith("\\numerique", c):
                args, j = [], c + len("\\numerique")
                for _ in range(3):
                    g = read_group(s, j)
                    if not g:
                        break
                    args.append(g[0].strip())
                    j = g[1]
                if len(args) == 3:
                    flush(c)
                    blocks.append(self.make_question("numerique", c, args, {}, [], None, []))
                    i = text_start = j
                    continue
                self.warn(c, "\\numerique attend 3 arguments : {énoncé}{réponse}{tolérance}.", "error")
            i = c + 2 if c + 1 < end else end
        flush(end)
        return blocks

    def _nested(self, start: int, end: int) -> list:
        """Contenu d'un bloc (bloc illustré, correction) : les questions qui s'y trouveraient sont ignorées et ne
        changent ni la numérotation des questions (donc leurs exercices) ni l'exercice en cours."""
        q_index, legacy, pending = self.q_index, self.legacy_index, list(self.pending_questions)
        items = []
        for item in self.parse_body(start, end):
            if item["type"] in QUESTION_TYPES:
                self.result.warnings.append({"line": item["line"], "level": "warning",
                                             "message": "Question placée dans un bloc : sors-la du bloc pour qu'elle soit corrigée automatiquement."})
                self.questions_by_key.pop(item["key"], None)
                self.question_ids.pop(item["key"], None)
                if self.subq is not None and item["key"] in self.subq["qcm"]:
                    self.subq["qcm"].remove(item["key"])
            else:
                items.append(item)
        self.q_index, self.legacy_index, self.pending_questions = q_index, legacy, pending
        return items

    # --- Exercices et sous-questions ------------------------------------------------------------
    def _options(self, inner_start: int) -> tuple[dict, int]:
        s = self.src
        opt = read_group(s, inner_start, "[", "]")
        if opt and s[inner_start:opt[1]].lstrip().startswith("["):
            return parse_keyvals(opt[0]), opt[1]
        return {}, inner_start

    def _check_id(self, registry: dict, ident: str, at: int, what: str) -> None:
        if not ID_RE.fullmatch(ident):
            self.warn(at, f"Identifiant « {ident} » invalide ({what}) : lettres, chiffres, « - » et « _ » seulement.", "error")
        elif ident in registry:
            self.warn(at, f"Identifiant « {ident} » déjà utilisé ligne {registry[ident]} ({what}) : chaque identifiant doit être unique.", "error")
        else:
            registry[ident] = self.line(at)

    def exercise_block(self, at: int, inner_start: int, inner_end: int) -> dict:
        """\\begin{exercice}[id=ex1, titre={…}, niveau=…] énoncé, sous-questions, QCM, correction \\end{exercice}"""
        options, inner_start = self._options(inner_start)
        if self.exercise is not None:
            self.warn(at, "Exercice placé dans un autre exercice : ferme d'abord le premier (\\end{exercice}).", "error")
        self.exercise_count += 1
        number = self.exercise_count
        uid = options.get("id") or f"ex{number}"
        if "id" not in options:
            self.warn(at, f"Exercice {number} sans identifiant : clique sur « Numéroter » pour l'ajouter (sinon ses réponses suivent sa position dans la leçon).")
        self._check_id(self.structure_ids, uid, at, "exercice")
        saved = self.exercise
        self.exercise = {"uid": uid, "number": number, "direct": 0, "letters": 0}
        self.pending_questions = []  # un exercice = une unité de correction
        items = self.parse_body(inner_start, inner_end)
        self.exercise, self.pending_questions = saved, []
        return {"type": "exercice", "uid": uid, "number": number, "title": options.get("titre") or None,
                "level": options.get("niveau") or None, "auto_id": "id" not in options, "items": items, "line": self.line(at)}

    def subquestion_block(self, at: int, inner_start: int, inner_end: int) -> dict:
        """\\begin{question}[id=a, type=demonstration] texte, \\reponse{…}, \\critere{…}, QCM \\end{question}"""
        options, inner_start = self._options(inner_start)
        ex = self.exercise
        if ex is None:
            self.warn(at, "\\begin{question} s'utilise dans un \\begin{exercice} … \\end{exercice}.")
            ex = {"uid": "", "letters": 0}
        ex["letters"] += 1
        letter = chr(96 + ex["letters"]) if ex["letters"] <= 26 else str(ex["letters"])
        ident = options.get("id") or letter
        if "id" not in options and self.exercise is not None and not self.exercise.get("warned"):
            self.exercise["warned"] = True
            self.warn(at, "Sous-questions sans identifiant : clique sur « Numéroter » pour les figer.")
        uid = f"{ex['uid']}.{ident}" if ex["uid"] else ident
        self._check_id(self.structure_ids, uid, at, "sous-question")
        saved_subq, saved_pending = self.subq, self.pending_questions
        self.subq = {"uid": uid, "qcm": [], "answer": None, "criteria": [], "count": 0}
        self.pending_questions = []
        items = self.parse_body(inner_start, inner_end)
        sq = self.subq
        # Les QCM de la sous-question non corrigés ici le seront par la correction de l'exercice.
        self.subq, self.pending_questions = saved_subq, saved_pending + self.pending_questions
        kind = normalize_word(str(options.get("type", "")))
        fmt = "autoeval" if kind in ("demonstration", "ouverte", "redaction") else "qcm"
        return {"type": "sousquestion", "uid": uid, "label": letter, "format": fmt, "bareme": options.get("bareme") or None,
                "items": items, "answer": sq["answer"], "criteria": sq["criteria"], "qcm_keys": sq["qcm"],
                "auto_id": "id" not in options, "line": self.line(at)}

    def hidden_command(self, name: str, text: str, at: int) -> None:
        if self.subq is None:
            self.warn(at, f"\\{name} s'utilise dans une sous-question (\\begin{{question}} … \\end{{question}}) : ignoré ici.")
        elif name == "reponse":
            self.subq["answer"] = f"{self.subq['answer']} ; {text}" if self.subq["answer"] else text
        else:
            self.subq["criteria"].append(text)

    def check_exercises(self) -> None:
        """Couverture des sous-questions par les QCM et cohérence avec la réponse attendue (sans IA)."""
        for _, ex in iter_blocks(self.result.blocks):
            if ex["type"] != "exercice":
                continue
            ex_corrected = any(b["type"] == "correction" for b in ex["items"])
            summary = {"uid": ex["uid"], "number": ex["number"], "title": ex["title"], "line": ex["line"], "auto_id": ex["auto_id"], "questions": []}
            for _, sq in iter_blocks(ex["items"]):
                if sq["type"] != "sousquestion":
                    continue
                qcms = [self.questions_by_key[k] for k in sq["qcm_keys"] if k in self.questions_by_key]
                corrected = ex_corrected or any(b["type"] == "correction" for b in sq["items"]) or any(q.get("correction") for q in qcms)
                where = f"Exercice {ex['number']}, question {sq['label']})"
                if sq["format"] == "qcm" and not qcms:
                    status = "aucun"
                    self.result.warnings.append({"line": sq["line"], "level": "warning",
                                                 "message": f"{where} : aucune question corrigée automatiquement. Ajoute un QCM, ou indique type=demonstration pour une auto-évaluation."})
                else:
                    status = "qcm" if qcms else "autoeval"
                if not sq["answer"] and not corrected:
                    self.result.warnings.append({"line": sq["line"], "level": "warning",
                                                 "message": f"{where} : ni réponse attendue (\\reponse{{…}}) ni correction."})
                for q in qcms:
                    problem = answer_mismatch(q, sq["answer"])
                    if problem:
                        self.result.warnings.append({"line": q["line"], "level": "warning", "message": f"{where} : {problem}"})
                first = next((b["content"] for b in sq["items"] if b["type"] == "paragraph"), "")
                summary["questions"].append({
                    "uid": sq["uid"], "label": sq["label"], "format": sq["format"], "status": status, "line": sq["line"],
                    "qcm": len(qcms), "answer": bool(sq["answer"]), "correction": corrected, "statement": first[:300],
                })
            self.result.exercises.append(summary)

    def correction_block(self, at: int, inner_start: int, inner_end: int) -> dict:
        """\\correction{…} hors d'une question : correction détaillée des questions de l'exercice en cours.
        Gardée sur le serveur ; l'élève ne la reçoit qu'après avoir répondu à toutes ces questions."""
        items = self._nested(inner_start, inner_end)
        self.correction_index += 1
        content = "\n\n".join(t for t in (_bloc_text(i) for i in items) if t)
        block = {"type": "correction", "index": self.correction_index, "questions": list(self.pending_questions),
                 "items": items, "content": content, "line": self.line(at)}
        for key in self.pending_questions:
            q = self.questions_by_key.get(key)
            if q is not None and not q.get("correction"):
                # Texte de la correction (sans les figures) : explication de l'exercice, montrée après la tentative
                # et dans les corrigés d'évaluations.
                q["correction"], q["shared_correction"] = content, self.correction_index
        if not self.pending_questions:
            self.warn(at, "Correction sans question avant elle dans cet exercice : l'élève pourra l'afficher quand il le souhaite.")
        self.pending_questions = []
        return block

    def env_block(self, name: str, at: int, inner_start: int, inner_end: int, blocks: list) -> None:
        s = self.src
        if name in BLOCK_KINDS:
            title = None
            opt = read_group(s, inner_start, "[", "]")
            if opt and s[inner_start:opt[1]].strip().startswith("["):
                title, inner_start = opt[0].strip(), opt[1]
            bloc = {
                "type": "bloc", "kind": name, "label": BLOCK_KINDS[name], "title": title,
                "content": LAYOUT_RE.sub("", s[inner_start:inner_end]).strip(), "line": self.line(at),
            }
            if FIGURE_IN_BLOC_RE.search(s, inner_start, inner_end):
                # Figure dans le bloc (exemple illustré, définition avec schéma) : le bloc garde son texte seul
                # (recherche, tuteur) et reçoit ses éléments dans l'ordre, figures comprises, pour l'affichage.
                items = self._nested(inner_start, inner_end)
                bloc["items"] = items
                bloc["content"] = "\n\n".join(_bloc_text(i) for i in items if _bloc_text(i))
            blocks.append(bloc)
        elif name in QUESTION_ENVS:
            blocks.append(self.question_block(name, at, inner_start, inner_end))
        elif name == "exercice":
            blocks.append(self.exercise_block(at, inner_start, inner_end))
        elif name == "question":
            blocks.append(self.subquestion_block(at, inner_start, inner_end))
        elif name == "tikzpicture":
            source = s[at : inner_end] + "\\end{tikzpicture}"
            self.result.figure_sources.append(source)
            blocks.append({"type": "tikz", "figure": len(self.result.figure_sources) - 1, "source": source, "caption": None, "line": self.line(at)})
        elif name in ("center", "figure", "figure*", "table", "table*", "minipage"):
            if name == "minipage":
                g = read_group(s, inner_start)
                inner_start = g[1] if g else inner_start
            opt = read_group(s, inner_start, "[", "]")
            if opt and name.startswith(("figure", "table")):
                inner_start = opt[1]
            inner = self.parse_body(inner_start, inner_end)
            cap = re.search(r"\\caption\s*(?=\{)", s[inner_start:inner_end])
            if cap:
                g = read_group(s, inner_start + cap.end())
                caption = g[0].strip() if g else None
                for b in inner:
                    if b["type"] in ("image", "tikz", "table"):
                        b["caption"] = caption
                        break
                inner = [b for b in inner if not (b["type"] == "paragraph" and b["content"].startswith("\\caption"))]
            blocks.extend(inner)
        else:
            self.warn(at, f"Environnement « {name} » non lu par l'aperçu : il apparaît tel quel ici et normalement dans le PDF.")
            blocks.append({"type": "raw", "env": name, "content": s[at : inner_end] + f"\\end{{{name}}}", "line": self.line(at)})

    def question_block(self, name: str, at: int, inner_start: int, inner_end: int) -> dict:
        """\\begin{qcm|vraifaux|numerique|courte}[options]{énoncé}{…} … \\indice{…} \\correction{…} \\end{…}"""
        s = self.src
        options: dict = {}
        opt = read_group(s, inner_start, "[", "]")
        if opt and s[inner_start:opt[1]].lstrip().startswith("["):
            options, inner_start = parse_options(opt[0]), opt[1]
        args, j = [], inner_start
        for _ in range(QUESTION_ENVS[name]):
            g = read_group(s, j)
            if not g:
                break
            args.append(g[0].strip())
            j = g[1]
        if len(args) < QUESTION_ENVS[name]:
            usage = {"qcm": "{Énoncé}", "vraifaux": "{Énoncé}{vrai ou faux}", "numerique": "{Énoncé}{réponse}{tolérance}", "courte": "{Énoncé}{réponse ; variante}", "etapes": "{Consigne}"}[name]
            self.warn(at, f"\\begin{{{name}}} attend {usage}.", "error")
            args += [""] * (QUESTION_ENVS[name] - len(args))
        choices, hints, correction, steps = [], [], None, []
        for m in re.finditer(r"\\(bonne|mauvaise|indice|correction|etape)\s*(?=\{)", s[j:inner_end]):
            arg = read_group(s, j + m.end())
            if not arg:
                continue
            what, text = m.group(1), arg[0].strip()
            if what in ("bonne", "mauvaise"):
                choices.append({"text": text, "correct": what == "bonne"})
            elif what == "indice":
                hints.append(text)
            elif what == "etape":
                steps.append(text)
            else:
                correction = text
        if name == "etapes":
            choices = steps  # dans l'ordre du source = le bon ordre
        return self.make_question(name, at, args, options, choices, correction, hints)

    def make_question(self, name: str, at: int, args: list, options: dict, choices: list, correction, hints: list) -> dict:
        self.q_index += 1
        try:
            difficulty = min(3, max(1, int(options.get("difficulte", 1))))
        except ValueError:
            difficulty = 1
        b = {
            "type": name, "index": self.q_index, "key": self.question_key(str(options.get("id", "")).strip(), at), "statement": args[0],
            "hints": hints[:3], "correction": correction, "difficulty": difficulty, "line": self.line(at),
            "exercise": self.exercise["uid"] if self.exercise else None, "subquestion": self.subq["uid"] if self.subq else None,
        }
        self.pending_questions.append(b["key"])
        self.questions_by_key[b["key"]] = b
        if name == "qcm":
            n_correct = sum(c["correct"] for c in choices)
            if len(choices) < 2:
                self.warn(at, "Un QCM doit proposer au moins deux réponses (\\bonne{…} et \\mauvaise{…}).", "error")
            elif n_correct == 0:
                self.warn(at, "QCM sans bonne réponse : ajoute \\bonne{…}.", "error")
            b.update(choices=choices, multi=n_correct > 1, scoring="partiel" if "partiel" in options else "tout_ou_rien", fixed=bool(options.get("fixe")))
            shuffle_qcm_block(b)
            if self._origin(at)[0] == "":  # QCM du fichier principal : même ordre dans le PDF (voir shuffle_qcm_source)
                self.result.main_qcm_orders.append(b.get("order"))
        elif name == "vraifaux":
            value = normalize_word(args[1])
            if value not in ("vrai", "faux"):
                self.warn(at, "Vrai ou faux : le deuxième argument doit être « vrai » ou « faux ».", "error")
            b["answer"] = value
        elif name == "numerique":
            value, tol = args[1].replace(",", ".").strip(), (args[2].replace(",", ".").strip() or "0")
            if not _is_number(value) or not _is_number(tol):
                self.warn(at, "Réponse numérique : la réponse et la tolérance doivent être des nombres (ex. {4}{0,01}).", "error")
            b.update(answer=value, tolerance=tol, unit=options.get("unite", ""))
        elif name == "courte":
            accepted = [a.strip() for a in args[1].split(";") if a.strip()]
            if not accepted:
                self.warn(at, "Réponse courte : indique au moins une réponse acceptée.", "error")
            b["accepted"] = accepted
        elif name == "etapes":
            if len(choices) < 2:
                self.warn(at, "Démonstration à étapes : écris au moins deux \\etape{…}, dans le bon ordre.", "error")
            display = shuffled_order(b["key"], len(choices))
            b.update(steps=choices, display=display, choices=[{"text": choices[i]} for i in display])  # choices : ordre présenté
        return b

    def question_key(self, explicit: str, at: int) -> str:
        """Identifiant d'une question (clé de son exercice en base, à laquelle les réponses des élèves sont rattachées)."""
        if self.subq is not None:  # QCM d'une sous-question : ex1.a, puis ex1.a.2 s'il y en a plusieurs
            self.subq["count"] += 1
            n = self.subq["count"]
            key = f"{self.subq['uid']}.{explicit}" if explicit else (self.subq["uid"] if n == 1 else f"{self.subq['uid']}.{n}")
            self.subq["qcm"].append(key)
        elif self.exercise is not None:  # QCM directement dans l'exercice : ex1.q1…
            self.exercise["direct"] += 1
            key = f"{self.exercise['uid']}.{explicit or 'q' + str(self.exercise['direct'])}"
        elif explicit:
            key = explicit
        else:  # question libre : numéro d'ordre, comme avant (les leçons existantes gardent leurs clés)
            self.legacy_index += 1
            key = f"q{self.legacy_index}"
        self._check_id(self.question_ids, key, at, "question")
        return key

    def image_block(self, path: str, options: str, at: int) -> dict:
        self.result.images.append(path)
        if self.known_assets is not None and path not in self.known_assets:
            candidates = [a for a in self.known_assets if a.rsplit(".", 1)[0] == path]  # \includegraphics{fig} sans extension
            if candidates:
                path = candidates[0]
            else:
                self.warn(at, f"Image manquante : « {path} ». Ajoute ce fichier dans les fichiers de la leçon.", "error")
        width = re.search(r"width\s*=\s*([^,\]]+)", options)
        return {"type": "image", "path": path, "width": width.group(1).strip() if width else None, "caption": None, "line": self.line(at)}


def parse_lesson(src: str, known_assets: set[str] | None = None, includes: dict[str, str] | None = None) -> Parsed:
    """includes : contenu des fichiers .tex de la leçon (pour \\input) ; None = ne pas les résoudre."""
    return _Parser(src, known_assets, includes).parse()


def shuffle_qcm_source(src: str, includes: dict[str, str] | None = None) -> str:
    """Source envoyé au compilateur : les choix de chaque QCM y sont dans l'ordre affiché sur la plateforme, pour que
    les lettres du PDF correspondent à celles des élèves en ligne. Le source de l'auteur n'est pas modifié."""
    orders = parse_lesson(src, includes=includes).main_qcm_orders
    masked = "\n".join(re.sub(r"(?<!\\)%.*$", lambda m: " " * len(m.group(0)), line) for line in src.split("\n"))
    envs = list(re.finditer(r"\\begin\s*\{qcm\}", masked))
    if len(envs) != len(orders):  # structure inattendue : on ne touche à rien plutôt que de se tromper
        return src
    edits = []
    for m, order in zip(envs, orders):
        found = find_env_end(masked, "qcm", m.end())
        if not order or not found:
            continue
        slots = []
        for c in re.finditer(r"\\(bonne|mauvaise)\s*(?=\{)", masked[m.end():found[0]]):
            start = m.end() + c.start()
            g = read_group(masked, m.end() + c.end())
            if g:
                slots.append((start, g[1]))
        if len(slots) != len(order):
            continue
        texts = [src[a:b] for a, b in slots]
        edits.extend((a, b, texts[order[k]]) for k, (a, b) in enumerate(slots))
    for a, b, text in sorted(edits, reverse=True):
        src = src[:a] + text + src[b:]
    return src


def stamp_ids(src: str) -> tuple[str, int]:
    """Ajoute dans le source les identifiants manquants : id=exN aux exercices, id=a, b… aux sous-questions.
    Écrits une fois, ils ne changent plus quand on insère ou déplace des questions. Renvoie (source, nombre ajouté)."""
    # Commentaires masqués à longueur égale : les positions restent celles du source.
    masked = "\n".join(re.sub(r"(?<!\\)%.*$", lambda m: " " * len(m.group(0)), line) for line in src.split("\n"))
    begin = lambda name: re.compile(r"\\begin\s*\{" + name + r"\}")  # noqa: E731

    def option_id(end: int) -> tuple[str | None, int | None]:
        """(id existant, position où insérer) pour l'environnement dont \\begin{…} se termine en end."""
        j = end
        while j < len(masked) and masked[j] in " \t":
            j += 1
        if j < len(masked) and masked[j] == "[":
            g = read_group(masked, j, "[", "]")
            ident = parse_keyvals(g[0]).get("id") if g else None
            return (str(ident) if ident else None), j + 1
        return None, None

    edits: list[tuple[int, str]] = []
    exercises = [(m, find_env_end(masked, "exercice", m.end())) for m in begin("exercice").finditer(masked)]
    used_ex = {option_id(m.end())[0] for m, _ in exercises} - {None}
    for n, (m, found) in enumerate(exercises, start=1):
        ident, at = option_id(m.end())
        if ident is None:
            k = n
            while f"ex{k}" in used_ex:
                k += 1
            used_ex.add(f"ex{k}")
            edits.append((at, f"id=ex{k}, ") if at is not None else (m.end(), f"[id=ex{k}]"))
        end = found[0] if found else len(masked)
        questions = [q for q in begin("question").finditer(masked, m.end(), end)]
        used_q = {option_id(q.end())[0] for q in questions} - {None}
        for pos, q in enumerate(questions, start=1):
            qid, qat = option_id(q.end())
            if qid is None:
                k = pos
                while (chr(96 + k) if k <= 26 else str(k)) in used_q:
                    k += 1
                letter = chr(96 + k) if k <= 26 else str(k)
                used_q.add(letter)
                edits.append((qat, f"id={letter}, ") if qat is not None else (q.end(), f"[id={letter}]"))
    for pos, text in sorted(edits, reverse=True):
        src = src[:pos] + text + src[pos:]
    return src, len(edits)


def search_text(parsed: Parsed) -> str:
    m = parsed.meta
    parts = [m.get("lecon", ""), " ".join(m.get("titres_alternatifs", [])), " ".join(m.get("mots_cles", [])), m.get("chapitre", "")]
    for b in parsed.blocks:
        if b["type"] == "heading":
            parts.append(b["text"])
        elif b["type"] in ("bloc", "paragraph"):
            parts.append(((b.get("label") or "") + " " + (b.get("title") or "") + " " + latex_to_text(b["content"])).strip())
        elif b["type"] in QUESTION_TYPES:
            parts.append(latex_to_text(b["statement"]))
    return "\n".join(p for p in parts if p)


def _split_top(s: str, sep: str = ",") -> list[str]:
    """Découpe sur les virgules hors accolades et hors formules $…$."""
    parts, depth, math, cur = [], 0, False, ""
    for i, ch in enumerate(s):
        if ch == "$" and (i == 0 or s[i - 1] != "\\"):
            math = not math
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == sep and depth == 0 and not math:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _math_text(s: str) -> str:
    s = s.strip().strip("$").strip()
    s = s.replace("\\infty", "∞").replace("\\,", " ").replace("\\dfrac", "\\frac")
    return re.sub(r"\s+", " ", s)


def _command_args(src: str, name: str, count: int) -> list[list[str]]:
    """Arguments {…} (après un éventuel […]) de chaque occurrence de \\name."""
    out = []
    for m in re.finditer(r"\\" + name + r"\b", src):
        j = m.end()
        opt = read_group(src, j, "[", "]")
        if opt:
            j = opt[1]
        args = []
        for _ in range(count):
            g = read_group(src, j)
            if not g:
                break
            args.append(g[0])
            j = g[1]
        if len(args) == count:
            out.append(args)
    return out


def figure_summary(source: str, limit: int = 400) -> str:
    """Ce que montre une figure TikZ, lu dans son code : courbes (pgfplots), tableau de signes ou de variations
    (tkz-tab), étiquettes. Donné au tuteur pour qu'il puisse expliquer la figure sans la voir."""
    src = strip_comments(source)
    parts: list[str] = []

    # Tableau de signes / de variations (tkz-tab)
    init = _command_args(src, "tkzTabInit", 2)
    if init:
        rows = [_math_text(r.split("/")[0]) for r in _split_top(init[0][0])]
        xs = [_math_text(v) for v in _split_top(init[0][1])]
        parts.append(f"tableau : {rows[0] if rows else 'x'} = {', '.join(xs)}")
        lines = [(m.start(), "line", a[0]) for m, a in zip(re.finditer(r"\\tkzTabLine\b", src), _command_args(src, "tkzTabLine", 1))]
        lines += [(m.start(), "var", a[0]) for m, a in zip(re.finditer(r"\\tkzTabVar\b", src), _command_args(src, "tkzTabVar", 1))]
        for k, (_, kind, arg) in enumerate(sorted(lines)):
            label = rows[k + 1] if k + 1 < len(rows) else f"ligne {k + 2}"
            items = _split_top(arg)
            if kind == "line":
                signs = [{"z": "0", "d": "||", "t": "|", "h": "interdit"}.get(i.strip(), _math_text(i)) for i in items if i.strip()]
                parts.append(f"signe de {label} : {' '.join(signs)}")
            else:
                values, arrows = [], {"+": "↗", "-": "↘"}
                prev = None
                for item in items:
                    pos, _, val = item.partition("/")
                    pos = pos.strip()
                    if prev is not None and pos in ("+", "-"):
                        values.append("↗" if pos == "+" else "↘")
                    values.append(_math_text(val) or "?")
                    prev = pos if pos in arrows else prev
                parts.append(f"variations de {label} : {' '.join(values)}")

    # Courbes (pgfplots)
    axis = re.search(r"\\begin\{axis\}\s*(\[[^\]]*\])?", src)
    if axis:
        opts = axis.group(1) or ""
        domain = re.search(r"domain\s*=\s*([^,\]]+)", opts)
        for m in re.finditer(r"\\addplot\+?\s*(\[[^\]]*\])?\s*(?=\{|coordinates|table|\()", src):
            popt = m.group(1) or ""
            j = m.end()
            g = read_group(src, j)
            pd = re.search(r"domain\s*=\s*([^,\]]+)", popt) or domain
            where = f" sur [{pd.group(1).replace(':', ' ; ')}]" if pd else ""
            if g and not src[j:].lstrip().startswith(("coordinates", "table")):
                parts.append(f"courbe de y = {_math_text(g[0])}{where}")
            elif src[j:].lstrip().startswith("coordinates"):
                pts = read_group(src, src.index("coordinates", j) + len("coordinates"))
                parts.append(f"points {pts[0].strip()[:120]}" if pts else "nuage de points")
        for key in ("xlabel", "ylabel", "title"):
            km = re.search(key + r"\s*=\s*\{?([^,\]}]+)", opts)
            if km:
                parts.append(f"{key} : {_math_text(km.group(1))}")
        legends = [_math_text(a[0]) for a in _command_args(src, "addlegendentry", 1)]
        if legends:
            parts.append("légende : " + ", ".join(legends))

    # Étiquettes des autres figures (points, noms, valeurs)
    if not parts:
        labels = []
        # \node[…] (nom) at (x,y) {texte}, ou node[…]{texte} au milieu d'un \draw
        for m in re.finditer(r"\bnode\b(?:\s*\[[^\]]*\]|\s*\([^)]*\)|\s*at\s*\([^)]*\))*\s*\{([^{}]*)\}", src):
            t = _math_text(m.group(1))
            if t and t not in labels:
                labels.append(t)
        n_draw = len(re.findall(r"\\draw\b", src))
        if labels:
            parts.append("étiquettes : " + ", ".join(labels[:12]))
        if n_draw:
            parts.append(f"{n_draw} tracé(s)")
    text = " ; ".join(parts)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def source_hash(src: str, assets: dict[str, int] | None = None) -> str:
    h = hashlib.sha256(src.encode("utf-8"))
    for path, asset_id in sorted((assets or {}).items()):
        h.update(f"\0{path}={asset_id}".encode())
    return h.hexdigest()


def public_blocks(blocks: list, reveal_answers: bool) -> list:
    """Blocs envoyés au navigateur. Pour un élève : ni bonnes réponses, ni corrections, ni indices."""
    if reveal_answers:
        return blocks
    hidden = {"correction", "hints", "answer", "tolerance", "accepted", "scoring", "steps", "display", "order", "fixed"}  # order : où était le choix dans le source (le \bonne est souvent écrit en premier)
    out = []
    for b in blocks:
        if b["type"] == "correction":  # contenu ajouté par le serveur seulement après la tentative
            out.append({"type": "correction", "index": b["index"], "questions": b["questions"], "locked": True, "line": b["line"]})
        elif b["type"] in QUESTION_TYPES:
            q = {k: v for k, v in b.items() if k not in hidden}
            if "choices" in b and b["type"] == "qcm":
                q["choices"] = [{"text": c["text"]} for c in b["choices"]]
            if b["type"] == "etapes":  # étapes mélangées : le bon ordre reste sur le serveur
                q["choices"] = [{"text": b["steps"][i]} for i in b["display"]]
            out.append(q)
        elif b["type"] == "sousquestion":  # réponse attendue et critères : sur le serveur seulement
            out.append({**{k: v for k, v in b.items() if k not in ("answer", "criteria")}, "items": public_blocks(b["items"], reveal_answers)})
        elif b.get("items"):  # bloc illustré, exercice : questions et corrections peuvent s'y trouver
            out.append({**b, "items": public_blocks(b["items"], reveal_answers)})
        else:
            out.append(b)
    return out


# --- Modèles de départ et conversion des anciennes leçons --------------------------------------

_SPECIAL = {"\\": r"\textbackslash{}", "%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "$": r"\$"}


def escape_text(s: str) -> str:
    return "".join(_SPECIAL.get(c, c) for c in s)


def template(*, matiere: str, niveau: str, serie: str = "", chapitre: str = "", lecon: str = "Titre de la leçon") -> str:
    serie_line = f"\\serie{{{serie}}}\n" if serie else ""
    return f"""\\documentclass{{educi}}
\\matiere{{{escape_text(matiere)}}}
\\niveau{{{escape_text(niveau)}}}
{serie_line}\\chapitre{{{escape_text(chapitre)}}}
\\lecon{{{escape_text(lecon)}}}
\\titresalternatifs{{}}  % autres titres, séparés par des points-virgules
\\motscles{{}}          % mots-clés, séparés par des virgules
\\source{{}}            % origine du contenu (auteur, manuel, site…)

\\begin{{document}}

\\section{{Introduction}}
Écris ici le contenu. Les formules s'écrivent entre dollars : $ax + b = 0$.

\\begin{{definition}}
…
\\end{{definition}}

\\begin{{methode}}
…
\\end{{methode}}

\\begin{{exemple}}
…
\\end{{exemple}}

\\section{{Exercices}}
\\begin{{qcm}}{{Énoncé de la question}}
  \\bonne{{bonne réponse}}
  \\mauvaise{{réponse fausse}}
  \\mauvaise{{autre réponse fausse}}
  \\indice{{un premier indice (facultatif)}}
\\end{{qcm}}

\\end{{document}}
"""


def legacy_to_latex(*, matiere: str, niveau: str, serie: str, chapitre: str, lecon: str, content: str, exercises: list) -> str:
    """Convertit une leçon d'avant LaTeX (texte + QCM en base) en source educi, pour pouvoir la copier et la modifier."""
    paras = "\n\n".join(escape_text(p.strip()) for p in re.split(r"\n\s*\n", content or "") if p.strip())
    qcms = []
    for ex in exercises:
        lines = [f"\\begin{{qcm}}{{{escape_text(ex.question)}}}"]
        for k, choice in enumerate(ex.choices or []):
            lines.append(f"  \\{'bonne' if k == ex.correct_index else 'mauvaise'}{{{escape_text(str(choice))}}}")
        lines += [f"  \\indice{{{escape_text(h)}}}" for h in (ex.hints or [])[:3]]
        if ex.explanation:
            lines.append(f"  \\correction{{{escape_text(ex.explanation)}}}")
        lines.append("\\end{qcm}")
        qcms.append("\n".join(lines))
    head = template(matiere=matiere, niveau=niveau, serie=serie, chapitre=chapitre, lecon=lecon).split("\\begin{document}")[0]
    body = f"\\section{{Cours}}\n{paras}\n"
    if qcms:
        body += "\n\\section{Exercices}\n" + "\n\n".join(qcms) + "\n"
    return f"{head}\\begin{{document}}\n\n{body}\n\\end{{document}}\n"
