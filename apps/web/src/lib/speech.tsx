"use client";
/**
 * Fonctions orales, gratuites : synthèse vocale et dictée du navigateur (Web Speech API).
 * Rien n'est envoyé à un serveur Edu-CI ; la dictée dépend du navigateur (Chrome et Edge, Android compris).
 */
import { useEffect, useRef, useState } from "react";

const SPOKEN: [RegExp, string][] = [
  [/\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}/g, " $1 sur $2 "],
  [/\\sqrt\s*\{([^{}]*)\}/g, " racine carrée de $1 "],
  [/\^\s*\{?2\}?/g, " au carré "],
  [/\^\s*\{?3\}?/g, " au cube "],
  [/\^\s*\{([^{}]*)\}/g, " puissance $1 "],
  [/\^\s*(\S)/g, " puissance $1 "],
  [/_\s*\{([^{}]*)\}/g, " indice $1 "],
  [/\\times|\\cdot/g, " fois "],
  [/\\div/g, " divisé par "],
  [/\\leq?\b|≤/g, " inférieur ou égal à "],
  [/\\geq?\b|≥/g, " supérieur ou égal à "],
  [/\\neq|≠/g, " différent de "],
  [/\\approx/g, " environ égal à "],
  [/\\infty/g, " l'infini "],
  [/\\pi\b/g, " pi "],
  [/\\alpha\b/g, " alpha "],
  [/\\beta\b/g, " bêta "],
  [/\\Delta\b|\\delta\b/g, " delta "],
  [/\\in\b/g, " appartient à "],
  [/\\overrightarrow\s*\{([^{}]*)\}|\\vec\s*\{([^{}]*)\}/g, " vecteur $1$2 "],
  [/\\(mathbb|mathrm|text|textbf|emph|mathbf|operatorname)\s*\{([^{}]*)\}/g, " $2 "],
  [/\\(begin|end)\s*\{[^{}]*\}/g, " "],
  [/\\[a-zA-Z]+\*?/g, " "],
];

/** Texte lisible à voix haute : formules LaTeX simples dites en français, mise en forme retirée. */
export function speakable(text: string): string {
  let s = text.replace(/\*\*|__|`/g, "").replace(/^#+\s*/gm, "");
  // Dans une formule, « - », « + », « = » et « < » se prononcent.
  s = s.replace(/\$\$?([^$]+)\$\$?|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)/g, (_m, a, b, c) => {
    let f: string = a ?? b ?? c ?? "";
    for (const [re, rep] of SPOKEN) f = f.replace(re, rep);
    return " " + f.replace(/=/g, " égale ").replace(/\+/g, " plus ").replace(/-/g, " moins ").replace(/</g, " inférieur à ").replace(/>/g, " supérieur à ") + " ";
  });
  for (const [re, rep] of SPOKEN) s = s.replace(re, rep);
  return s.replace(/[{}\\&~]/g, " ").replace(/\s+/g, " ").trim();
}

function frenchVoice(): SpeechSynthesisVoice | undefined {
  const voices = window.speechSynthesis.getVoices();
  return voices.find((v) => v.lang === "fr-FR" && v.localService) ?? voices.find((v) => v.lang.startsWith("fr"));
}

/** Lecture à voix haute ; une seule lecture à la fois dans la page. */
export function useSpeech() {
  const [supported, setSupported] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  useEffect(() => {
    setSupported(typeof window !== "undefined" && "speechSynthesis" in window);
    return () => { if ("speechSynthesis" in window) window.speechSynthesis.cancel(); };
  }, []);
  const stop = () => {
    window.speechSynthesis.cancel();
    setSpeaking(false);
  };
  const speak = (text: string) => {
    if (!supported) return;
    window.speechSynthesis.cancel();
    // Phrase par phrase : certains navigateurs coupent les lectures longues.
    const parts = speakable(text).match(/[^.!?;:]+[.!?;:]*/g) ?? [];
    if (!parts.length) return;
    setSpeaking(true);
    parts.forEach((part, i) => {
      const u = new SpeechSynthesisUtterance(part.trim());
      u.lang = "fr-FR";
      u.rate = 0.95;
      const voice = frenchVoice();
      if (voice) u.voice = voice;
      if (i === parts.length - 1) u.onend = u.onerror = () => setSpeaking(false);
      window.speechSynthesis.speak(u);
    });
  };
  return { supported, speaking, speak, stop };
}

export function SpeakButton({ text, label = "Écouter" }: { text: string; label?: string }) {
  const { supported, speaking, speak, stop } = useSpeech();
  if (!supported) return null;
  return (
    <button type="button" className="btn sm ghost" onClick={() => (speaking ? stop() : speak(text))} aria-label={speaking ? "Arrêter la lecture" : label}>
      {speaking ? "■ Arrêter" : `🔊 ${label}`}
    </button>
  );
}

type Recognition = { lang: string; interimResults: boolean; continuous: boolean; start: () => void; stop: () => void; onresult: ((e: any) => void) | null; onend: (() => void) | null; onerror: ((e: any) => void) | null };

/** Dictée (reconnaissance vocale du navigateur, en français). */
export function useDictation(onText: (text: string) => void) {
  const [supported, setSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rec = useRef<Recognition | null>(null);
  const cb = useRef(onText);
  cb.current = onText;
  useEffect(() => {
    const w = window as any;
    setSupported(Boolean(w.SpeechRecognition || w.webkitSpeechRecognition));
    return () => rec.current?.stop();
  }, []);
  const start = () => {
    const w = window as any;
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Ctor) return;
    const r: Recognition = new Ctor();
    r.lang = "fr-FR";
    r.interimResults = false;
    r.continuous = false;
    r.onresult = (e: any) => cb.current(Array.from(e.results as ArrayLike<any>).map((res: any) => res[0].transcript).join(" ").trim());
    r.onerror = (e: any) => setError(e?.error === "not-allowed" ? "Autorise le micro dans ton navigateur pour dicter." : "Dictée interrompue, réessaie.");
    r.onend = () => setListening(false);
    rec.current = r;
    setError(null);
    setListening(true);
    r.start();
  };
  const stop = () => rec.current?.stop();
  return { supported, listening, error, start, stop };
}
