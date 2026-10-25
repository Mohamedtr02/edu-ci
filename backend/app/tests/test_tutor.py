"""Phase 3 : tuteur en cascade (leçon, titre, blocs, documents), citations, cache, coûts, quotas et budget."""
import pytest

from app.services.ai_providers import ChatText
from app.tests.test_library import chapter

LESSON = r"""\documentclass{educi}
\matiere{Mathématiques}\niveau{3e}\chapitre{Calcul littéral}
\lecon{Équations du premier degré}
\titresalternatifs{Résolution d'une équation à une inconnue}
\motscles{équation, inconnue}
\begin{document}
\section{Cours}
\begin{definition}
Une équation du premier degré à une inconnue s'écrit $ax + b = 0$ avec $a \neq 0$.
\end{definition}
\begin{methode}[Résoudre]
On isole le terme en $x$ en ajoutant ou soustrayant, puis on divise les deux membres par $a$.
\end{methode}
\begin{exemple}
$2x + 3 = 11$ donne $2x = 8$ puis $x = 4$.
\end{exemple}
\begin{remarque}
Une équation peut n'avoir aucune solution.
\end{remarque}
\end{document}
"""


def library_lesson(admin, source=LESSON):
    cid = chapter(admin, title="Calcul littéral")
    lid = admin.post(f"/chapters/{cid}/lessons", {"title": "Équations"}).json()["id"]
    admin.put(f"/lessons/{lid}/draft", {"source": source})
    assert admin.post(f"/lessons/{lid}/validate", {}).status_code == 200
    return lid


@pytest.fixture
def generative(monkeypatch):
    """Fournisseur actif simulé : enregistre les appels, renvoie une réponse avec sa consommation."""
    import app.services.ai_tutor as tutor_module

    calls = []

    def fake_chat(cfg, *, provider, model, system, messages, max_tokens=16000):
        calls.append({"system": system, "messages": messages})
        return ChatText.of("Réponse du tuteur [1].", 1000, 500)

    monkeypatch.setattr(tutor_module, "chat", fake_chat)
    return calls


def enable_ai(admin, **limits):
    admin.put("/admin/ai/keys/openai", {"api_key": "sk-test-0123456789abcdef"})
    admin.put("/admin/ai", {"chat_provider": "openai", "chat_model": "un-modele", "daily_limit": 30})
    admin.put("/admin/ai/limits", {"prices": {"un-modele": [1.0, 2.0]}, **limits})


# --- Recherche en cascade ------------------------------------------------------------------------


def test_lesson_is_found_by_its_title_and_alternative_titles(seeded, make_admin, make_user):
    lid = library_lesson(make_admin())
    student = make_user("student")
    for question in ("Je ne comprends pas les équations du premier degré", "Comment faire la résolution d'une équation à une inconnue ?"):
        r = student.post("/ai/chat", {"message": question, "mode": "comprendre"}).json()
        assert r["strategy"] == "titre", question
        assert r["sources"][0]["lesson_id"] == lid and r["sources"][0]["url"] == f"/lessons/{lid}"
        assert r["sources"][0]["origin"] == "edu-ci" and r["general"] is False


def test_only_the_useful_blocks_are_sent_never_the_whole_lesson(seeded, make_admin, make_user, generative):
    admin = make_admin()
    lid = library_lesson(admin)
    enable_ai(admin)
    student = make_user("student")
    r = student.post("/ai/chat", {"message": "Comment on isole le terme en x ?", "lesson_id": lid, "mode": "exercice"}).json()
    assert r["strategy"] == "lecon_ouverte" and 1 <= len(r["sources"]) <= 3
    system = generative[-1]["system"]
    assert "isole le terme" in system and "aucune solution" not in system  # la remarque hors sujet n'est pas envoyée
    assert r["sources"][0]["section"].startswith("Méthode")


def test_teacher_published_course_has_priority_and_does_not_leak(seeded, make_admin, make_user):
    admin = make_admin()
    lid = library_lesson(admin)
    teacher, student, outsider = make_user("teacher"), make_user("student"), make_user("student")
    k = teacher.post("/classes", {"name": "3ème A", "level": "3e"}).json()
    student.post("/classes/join", {"code": k["join_code"]})
    copy_id = teacher.post(f"/lessons/{lid}/copy").json()["id"]
    teacher.put(f"/lessons/{copy_id}/draft", {"source": LESSON.replace("puis on divise", "puis, comme vu en classe avec M. Koné, on divise")})
    teacher.post(f"/classes/{k['id']}/publications", {"lesson_id": copy_id})

    r = student.post("/ai/chat", {"message": "Explique les équations du premier degré", "mode": "comprendre"}).json()
    ids = {s["lesson_id"] for s in r["sources"]}
    assert ids == {copy_id}  # la version du professeur remplace l'original (pas de mélange)
    assert r["sources"][0]["origin"] == "enseignant" and r["sources"][0]["teacher"] == teacher.user["full_name"]
    other = outsider.post("/ai/chat", {"message": "Explique les équations du premier degré", "mode": "comprendre"}).json()
    assert {s["lesson_id"] for s in other["sources"]} == {lid}  # un élève d'une autre classe n'y a pas accès
    assert outsider.post("/ai/chat", {"message": "Aide", "lesson_id": copy_id}).status_code == 404


def test_documents_come_last_and_embeddings_are_skipped_when_keywords_suffice(seeded, make_admin, make_user, monkeypatch, tmp_path):
    import io

    import app.services.retrieval as retrieval_module
    from app.core.config import settings
    from app.tests.conftest import subject_id_for

    monkeypatch.setattr(settings, "storage_dir", str(tmp_path))
    admin = make_admin()
    text = "Corrigé BEPC 2022 : le volume d'un cylindre est V = π r² h. Ici V = 3,14 × 4 × 10."
    admin.client.post("/api/v1/documents", data={"title": "BEPC 2022 corrigé", "kind": "corrige", "subject_id": str(subject_id_for("maths")), "level": "3e"},
                      files={"file": ("c.txt", io.BytesIO(text.encode()))}, headers=admin.headers)
    embed_calls = []
    monkeypatch.setattr(retrieval_module, "embed", lambda *a, **k: embed_calls.append(1) or [[1.0]])
    r = make_user("student").post("/ai/chat", {"message": "Comment calculer le volume d'un cylindre ?"}).json()
    assert r["strategy"] == "documents" and r["sources"][0]["type"] == "document" and r["sources"][0]["url"] is None
    assert embed_calls == []  # les mots-clés suffisent : aucun embedding payant


def test_general_explanation_is_flagged_when_no_course_matches(seeded, make_admin, make_user, generative):
    admin = make_admin()
    enable_ai(admin)
    r = make_user("student").post("/ai/chat", {"message": "Qui a peint la Joconde ?"}).json()
    assert r["general"] is True and r["sources"] == [] and r["strategy"] == "aucune"
    assert "Je n'ai pas trouvé ce point dans les cours" in generative[-1]["system"]


# --- Coûts : cache, consommation, quotas, budget --------------------------------------------------------


def test_same_first_question_is_served_from_cache(seeded, make_admin, make_user, generative):
    admin = make_admin()
    library_lesson(admin)
    enable_ai(admin)
    a, b = make_user("student"), make_user("student")
    q = {"message": "Explique les équations du premier degré", "mode": "comprendre"}
    first = a.post("/ai/chat", q).json()
    second = b.post("/ai/chat", q).json()
    assert first["cached"] is False and second["cached"] is True and second["reply"] == first["reply"]
    assert len(generative) == 1
    # suite de conversation : pas de cache (le contexte dépend de l'échange)
    a.post("/ai/chat", {**q, "conversation_id": first["conversation_id"]})
    assert len(generative) == 2
    usage = admin.get("/admin/ai/usage").json()
    row = next(r for r in usage["by_model"] if r["purpose"] == "tuteur")
    assert row["calls"] == 3 and row["cached"] == 1 and row["input_tokens"] == 2000 and row["cost_usd"] == pytest.approx(0.004)


def test_history_sent_to_the_model_is_condensed(seeded, make_admin, make_user, generative):
    admin = make_admin()
    enable_ai(admin)
    student = make_user("student")
    conv = student.post("/ai/chat", {"message": "Bonjour"}).json()["conversation_id"]
    for i in range(6):
        student.post("/ai/chat", {"message": f"Question {i} " + "x" * 2000, "conversation_id": conv})
    last = generative[-1]["messages"]
    assert len(last) <= 7 and all(len(m["content"]) <= 2001 for m in last[:-1]) and last[0]["role"] == "user"


def test_global_daily_limit(seeded, make_admin, make_user, generative):
    admin = make_admin()
    enable_ai(admin, global_daily_limit=2)
    a, b = make_user("student"), make_user("student")
    assert a.post("/ai/chat", {"message": "Un"}).status_code == 200
    assert b.post("/ai/chat", {"message": "Deux"}).status_code == 200
    r = b.post("/ai/chat", {"message": "Trois"})
    assert r.status_code == 429 and "toute la plateforme" in r.json()["detail"]


def test_budget_alert_and_automatic_switch_to_local_mode(seeded, make_admin, make_user, generative, db):
    from sqlalchemy import select

    from app.models import Notification

    admin = make_admin()
    enable_ai(admin, monthly_budget_usd=0.003)
    student = make_user("student")
    student.post("/ai/chat", {"message": "Bonjour"})  # 0,002 $ : 67 % du budget
    assert not db.scalar(select(Notification).where(Notification.user_id == admin.id, Notification.title.like("Budget IA%")))
    student.post("/ai/chat", {"message": "Encore"})  # 0,004 $ : budget dépassé
    titles = [n.title for n in db.scalars(select(Notification).where(Notification.user_id == admin.id))]
    assert "Budget IA : 100 % atteint" in titles
    assert student.get("/ai/status").json()["provider"] == "local"
    assert student.post("/ai/chat", {"message": "Et maintenant ?"}).json()["provider"] == "local"
    assert len(generative) == 2  # plus aucun appel payant
    assert admin.get("/admin/ai/usage").json()["budget_exceeded"] is True


def test_limits_validation_and_admin_only(seeded, make_admin, make_user):
    admin = make_admin()
    assert admin.put("/admin/ai/limits", {"prices": {"m": [1.0]}}).status_code == 422
    assert make_user("teacher").get("/admin/ai/usage").status_code == 403
    assert admin.post("/admin/ai/cache/clear").json() == {"deleted": 0}


def test_tutor_still_works_when_the_provider_fails(seeded, make_admin, make_user, monkeypatch):
    import app.services.ai_tutor as tutor_module
    from app.services.ai_providers import ProviderError

    admin = make_admin()
    lid = library_lesson(admin)
    enable_ai(admin)

    def down(*a, **k):
        raise ProviderError("panne")

    monkeypatch.setattr(tutor_module, "chat", down)
    student = make_user("student")
    r = student.post("/ai/chat", {"message": "Explique les équations du premier degré"}).json()
    assert r["provider"] == "local" and r["sources"] and "Voici les passages" in r["reply"]
    assert student.get(f"/lessons/{lid}").status_code == 200  # les cours restent accessibles
