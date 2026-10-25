"""Recherche dans les documents pédagogiques (le « R » du RAG).

Deux signaux combinés par fusion de rangs (RRF) :
- BM25 sur des mots normalisés (sans accents ni mots vides) : fonctionne toujours, sans clé API ;
- similarité cosinus des embeddings, si un modèle d'embeddings est configuré et que les documents
  ont été indexés avec ce même modèle.
"""
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk
from app.services.ai_config import get_ai_config
from app.services.ai_providers import ProviderError, embed

STOPWORDS = set(
    """a au aux avec ce ces dans de des du elle en et eux il ils je la le les leur lui ma mais me meme mes moi mon ne nos
    notre nous on ou par pas pour qu que qui sa se ses son sur ta te tes toi ton tu un une vos votre vous c d j l m n s t y
    est sont etre avoir ai as avons avez ont etait comme plus tout tous toute toutes cette cet si sans sous entre donc alors
    quel quelle quels quelles comment pourquoi quoi faut peux peut veux explique expliquer aide aider moi stp svp merci""".split()
)
# Clé = (id, empreinte du texte) : un identifiant peut être réutilisé après suppression d'un document.
_token_cache: dict[tuple[int, int], Counter] = {}
_CACHE_MAX = 60_000
K1, B = 1.5, 0.75


def normalize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    out = []
    for w in re.findall(r"[a-z0-9]+", text):
        if w in STOPWORDS or (len(w) < 2 and not w.isdigit()):
            continue
        if len(w) > 4 and w.endswith(("s", "x")):
            w = w[:-1]
        out.append(w)
    return out


def _tokens(chunk_id: int, content: str) -> Counter:
    key = (chunk_id, hash(content))
    tok = _token_cache.get(key)
    if tok is None:
        if len(_token_cache) > _CACHE_MAX:
            _token_cache.clear()
        tok = _token_cache[key] = Counter(normalize(content))
    return tok


# Vecteurs déjà lus, avec leur norme : la base n'est relue que pour les passages nouveaux.
# Clé = (id, empreinte du texte, modèle) : un identifiant peut être réutilisé, un modèle peut changer.
_vector_cache: dict[tuple[int, int, str], tuple[list[float], float]] = {}
_VECTOR_CACHE_MAX = 50_000


def _vectors(db: Session, ids: dict[int, int], model_id: str) -> dict[int, tuple[list[float], float]]:
    """ids : {identifiant du passage: empreinte de son texte}."""
    missing = [cid for cid, h in ids.items() if (cid, h, model_id) not in _vector_cache]
    if missing:
        if len(_vector_cache) + len(missing) > _VECTOR_CACHE_MAX:
            _vector_cache.clear()
            missing = list(ids)
        for i in range(0, len(missing), 1000):
            batch = missing[i : i + 1000]
            for cid, v in db.execute(select(DocumentChunk.id, DocumentChunk.embedding).where(DocumentChunk.id.in_(batch))).all():
                if v:
                    _vector_cache[(cid, ids[cid], model_id)] = (v, math.sqrt(sum(x * x for x in v)) or 1.0)
    return {cid: _vector_cache[(cid, h, model_id)] for cid, h in ids.items() if (cid, h, model_id) in _vector_cache}


@dataclass
class Passage:
    chunk_id: int
    document_id: int
    title: str
    kind: str
    page: int | None
    content: str
    score: float

    def source(self) -> dict:
        return {"document_id": self.document_id, "title": self.title, "kind": self.kind, "page": self.page}


def search(
    db: Session,
    query: str,
    *,
    subject_id: int | None = None,
    level: str | None = None,
    kinds: list[str] | None = None,
    k: int = 6,
    semantic: str = "auto",
) -> list[Passage]:
    """semantic : « auto » = embeddings (payants) seulement si les mots-clés ne suffisent pas ; « always » ; « never »."""
    terms = normalize(query)
    q = (
        select(DocumentChunk.id, DocumentChunk.document_id, DocumentChunk.page, DocumentChunk.content, Document.title, Document.kind, Document.embedding_model)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.status == "ready")
    )
    if subject_id:
        q = q.where(or_(Document.subject_id == subject_id, Document.subject_id.is_(None)))
    if level:
        q = q.where(or_(Document.level == level, Document.level.is_(None)))
    if kinds:
        q = q.where(Document.kind.in_(kinds))
    rows = db.execute(q).all()
    if not rows or not query.strip():
        return []

    # --- BM25 ---
    docs = {r.id: _tokens(r.id, r.content) for r in rows}
    avg_len = sum(sum(t.values()) for t in docs.values()) / len(docs) or 1
    df = Counter(term for t in docs.values() for term in set(t) if term in set(terms))
    n = len(docs)
    bm25: dict[int, float] = {}
    for cid, tf in docs.items():
        length = sum(tf.values()) or 1
        s = 0.0
        for term in set(terms):
            f = tf.get(term, 0)
            if f:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                s += idf * f * (K1 + 1) / (f + K1 * (1 - B + B * length / avg_len))
        if s > 0:
            bm25[cid] = s
    ranks: dict[int, float] = {}
    for rank, cid in enumerate(sorted(bm25, key=bm25.get, reverse=True)):
        ranks[cid] = 1 / (60 + rank)

    # --- Embeddings (facultatif, et seulement si utile) ---
    # Un appel d'embedding par question coûte : on s'en passe quand le meilleur passage trouvé par mots-clés
    # contient déjà l'essentiel des mots de la question.
    distinct = set(terms)
    best = max(bm25, key=bm25.get) if bm25 else None
    coverage = len(distinct & set(docs[best])) / len(distinct) if best and distinct else 0.0
    want_semantic = semantic == "always" or (semantic == "auto" and coverage < 0.6)
    cfg = get_ai_config(db)
    model_id = cfg.embedding_id
    if want_semantic and cfg.embeddings_active and any(r.embedding_model == model_id for r in rows):
        try:
            qv = embed(cfg, [query])[0]
        except ProviderError:
            qv = None
        if qv:
            ids = {r.id: hash(r.content) for r in rows if r.embedding_model == model_id}
            vectors = _vectors(db, ids, model_id)
            qn = math.sqrt(sum(x * x for x in qv)) or 1
            sims = {}
            for cid, (v, vn) in vectors.items():
                if len(v) == len(qv):
                    sims[cid] = sum(a * b for a, b in zip(qv, v)) / (qn * vn)
            for rank, cid in enumerate(sorted(sims, key=sims.get, reverse=True)[: max(k * 4, 20)]):
                if sims[cid] > 0.2:
                    ranks[cid] = ranks.get(cid, 0) + 1 / (60 + rank)

    by_id = {r.id: r for r in rows}
    best = sorted(ranks, key=ranks.get, reverse=True)[:k]
    return [
        Passage(cid, by_id[cid].document_id, by_id[cid].title, by_id[cid].kind, by_id[cid].page, by_id[cid].content, round(ranks[cid], 5))
        for cid in best
    ]
