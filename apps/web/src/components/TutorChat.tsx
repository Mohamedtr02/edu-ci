"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, errorText } from "@/lib/api";
import { SpeakButton, useDictation } from "@/lib/speech";
import type { Source } from "@/lib/types";
import RichText from "./RichText";
import { ErrorBox } from "./ui";

interface Msg {
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
  general?: boolean;
  illustrations?: Illustration[];
}

interface Illustration {
  label: string;
  type: "image" | "tikz";
  url: string;
  caption: string;
  alt: string;
  lesson_title: string;
}

function Illustrations({ items }: { items?: Illustration[] }) {
  if (!items?.length) return null;
  return (
    <div className="row" style={{ marginTop: 8, alignItems: "flex-start" }}>
      {items.map((ill) => (
        <figure key={ill.url} className="lx-figure" style={{ maxWidth: "min(260px, 100%)" }}>
          <img src={ill.url} alt={ill.alt || ill.caption || ill.label} style={{ maxHeight: 200, maxWidth: "100%" }} />
          <figcaption><strong>{ill.label}</strong>{ill.caption ? ` — ${ill.caption}` : ""} <span className="muted">({ill.lesson_title})</span></figcaption>
        </figure>
      ))}
    </div>
  );
}

const ORIGIN: Record<string, string> = { enseignant: "cours de ton professeur", "edu-ci": "Edu-CI", document: "document" };

function Sources({ sources, general }: { sources?: Source[]; general?: boolean }) {
  if (general) return <div className="small" style={{ marginTop: 6 }}><span className="badge warn">Explication générale</span> <span className="muted">Pas tirée d&apos;un cours Edu-CI : vérifie avec ton professeur.</span></div>;
  if (!sources?.length) return null;
  return (
    <div className="small muted" style={{ marginTop: 6 }}>
      Sources :
      <ol style={{ margin: "2px 0 0", paddingLeft: "1.2rem" }}>
        {sources.map((s, i) => (
          <li key={i}>
            {s.url ? <Link href={s.url}>{s.title}</Link> : s.title}
            {s.section ? ` — ${s.section}` : ""} <span>({ORIGIN[s.origin] ?? s.origin}{s.teacher ? `, ${s.teacher}` : ""}{s.page ? `, p. ${s.page}` : ""})</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export default function TutorChat({
  lessonId,
  exerciseId,
  subjectId,
  mode = "exercice",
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
  const dictation = useDictation((spoken) => setText((t) => (t ? `${t} ${spoken}` : spoken)));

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
      const res = await api<{ conversation_id: number; reply: string; remaining: number; sources: Source[]; general: boolean; illustrations: Illustration[] }>("/ai/chat", {
        body: { message, conversation_id: convId, lesson_id: lessonId, exercise_id: exerciseId, subject_id: subjectId, mode },
      });
      setConvId(res.conversation_id);
      setRemaining(res.remaining);
      setMessages((m) => [...m, { role: "assistant", content: res.reply, sources: res.sources, general: res.general, illustrations: res.illustrations }]);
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
        {messages.length === 0 && <p className="muted small">Le tuteur s&apos;appuie d&apos;abord sur les cours de ton professeur et de la bibliothèque Edu-CI, puis sur les sujets et corrigés. Il peut se tromper : vérifie avec ton cours et ton enseignant.</p>}
        {messages.map((m, i) => (
          <div key={i} className={`bubble ${m.role}`}>
            {m.role === "assistant" ? <RichText text={m.content} /> : m.content}
            {m.role === "assistant" && <Illustrations items={m.illustrations} />}
            {m.role === "assistant" && <Sources sources={m.sources} general={m.general} />}
            {m.role === "assistant" && <div style={{ marginTop: 4 }}><SpeakButton text={m.content} /></div>}
          </div>
        ))}
        {busy && <div className="bubble assistant muted">Le tuteur réfléchit…</div>}
        <div ref={bottom} />
      </div>
      <ErrorBox message={error} />
      <form className="chat-composer" onSubmit={send}>
        <input aria-label="Ton message" enterKeyHint="send" value={text} onChange={(e) => setText(e.target.value)} placeholder={dictation.listening ? "Je t'écoute…" : placeholder} maxLength={2000} />
        {dictation.supported && (
          <button type="button" className={`btn ${dictation.listening ? "accent" : ""}`} onClick={() => (dictation.listening ? dictation.stop() : dictation.start())}
            aria-label={dictation.listening ? "Arrêter la dictée" : "Dicter ma question"} title="Dicter ma question">
            {dictation.listening ? "■" : "🎤"}
          </button>
        )}
        <button className="btn primary" disabled={busy || !text.trim()} aria-label="Envoyer"><span className="chat-send-label">Envoyer</span><span className="chat-send-icon" aria-hidden>➤</span></button>
      </form>
      {dictation.error && <span className="small" style={{ color: "var(--danger)" }}>{dictation.error}</span>}
      {remaining !== null && <span className="small muted">{remaining} message(s) restant(s) aujourd&apos;hui</span>}
    </div>
  );
}
