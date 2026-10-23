"use client";
import { useEffect, useRef, useState } from "react";
import { api, errorText } from "@/lib/api";
import type { Source } from "@/lib/types";
import RichText from "./RichText";
import { ErrorBox } from "./ui";

interface Msg {
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
}

const KIND_SHORT: Record<string, string> = { cours: "cours", examen: "sujet", corrige: "corrigé", exercices: "exercices", autre: "document" };

function Sources({ sources }: { sources?: Source[] }) {
  if (!sources?.length) return null;
  return (
    <div className="small muted" style={{ marginTop: 6 }}>
      Sources :{" "}
      {sources.map((s, i) => (
        <span key={i}>
          [{i + 1}] {s.title}
          {s.page ? `, p. ${s.page}` : ""} ({KIND_SHORT[s.kind] ?? s.kind}){i < sources.length - 1 ? " · " : ""}
        </span>
      ))}
    </div>
  );
}

export default function TutorChat({
  lessonId,
  exerciseId,
  subjectId,
  mode = "aide",
  conversationId,
  onConversation,
  placeholder = "Pose ta question…",
}: {
  lessonId?: number;
  exerciseId?: number;
  subjectId?: number;
  mode?: string;
  conversationId?: number | null;
  onConversation?: (id: number) => void;
  placeholder?: string;
}) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [convId, setConvId] = useState<number | null>(conversationId ?? null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [remaining, setRemaining] = useState<number | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (conversationId) {
      if (conversationId === convId && messages.length) return; // conversation qu'on vient de créer : déjà affichée
      setConvId(conversationId);
      api<{ messages: Msg[] }>(`/ai/conversations/${conversationId}`)
        .then((c) => setMessages(c.messages))
        .catch((e) => setError(errorText(e)));
    } else {
      setConvId(null);
      setMessages([]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId]);

  useEffect(() => {
    api<{ remaining: number }>("/ai/status").then((s) => setRemaining(s.remaining)).catch(() => {});
  }, []);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "nearest" });
  }, [messages, busy]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true);
    setError(null);
    setMessages((m) => [...m, { role: "user", content: message }]);
    setText("");
    try {
      const res = await api<{ conversation_id: number; reply: string; remaining: number; sources: Source[] }>("/ai/chat", {
        body: { message, conversation_id: convId, lesson_id: lessonId, exercise_id: exerciseId, subject_id: subjectId, mode },
      });
      setConvId(res.conversation_id);
      setRemaining(res.remaining);
      setMessages((m) => [...m, { role: "assistant", content: res.reply, sources: res.sources }]);
      onConversation?.(res.conversation_id);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <div className="chat" aria-live="polite">
        {messages.length === 0 && <p className="muted small">Le tuteur s&apos;appuie sur les cours, sujets et corrigés de la bibliothèque. Il peut se tromper : vérifie avec ton cours et ton enseignant.</p>}
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            {m.role === "assistant" ? <RichText text={m.content} /> : m.content}
            {m.role === "assistant" && <Sources sources={m.sources} />}
          </div>
        ))}
        {busy && <div className="bubble assistant muted">Le tuteur réfléchit…</div>}
        <div ref={bottom} />
      </div>
      <ErrorBox message={error} />
      <form className="row" onSubmit={send} style={{ flexWrap: "nowrap" }}>
        <input aria-label="Ton message" value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} maxLength={2000} />
        <button className="btn primary" disabled={busy || !text.trim()}>Envoyer</button>
      </form>
      {remaining !== null && <span className="small muted">{remaining} message(s) restant(s) aujourd&apos;hui</span>}
    </div>
  );
}
