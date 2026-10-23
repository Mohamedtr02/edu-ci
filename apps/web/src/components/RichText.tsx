"use client";
import { Fragment } from "react";

/**
 * Affiche le Markdown simple des réponses de l'IA (titres, listes, gras, italique) sans HTML injecté :
 * tout est rendu en éléments React, donc aucun risque d'exécuter du contenu venant du modèle.
 * Les délimiteurs LaTeX ($…$) sont retirés pour garder une formule lisible.
 */
function inline(text: string, key: string) {
  const clean = text.replace(/\$\$?([^$]+)\$\$?/g, "$1").replace(/\\(times|cdot)/g, "×").replace(/\\(frac)\{([^}]*)\}\{([^}]*)\}/g, "$2/$3");
  const parts = clean.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g);
  return parts.map((p, i) => {
    if (p.startsWith("**") && p.endsWith("**") && p.length > 4) return <strong key={`${key}-${i}`}>{p.slice(2, -2)}</strong>;
    if (p.startsWith("*") && p.endsWith("*") && p.length > 2) return <em key={`${key}-${i}`}>{p.slice(1, -1)}</em>;
    return <Fragment key={`${key}-${i}`}>{p}</Fragment>;
  });
}

export default function RichText({ text }: { text: string }) {
  const blocks: React.ReactNode[] = [];
  let list: React.ReactNode[] = [];
  const flush = () => {
    if (list.length) {
      blocks.push(<ul key={`ul-${blocks.length}`} style={{ margin: "0.3rem 0", paddingLeft: "1.2rem" }}>{list}</ul>);
      list = [];
    }
  };
  text.split("\n").forEach((line, i) => {
    const bullet = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/);
    const heading = line.match(/^\s*#{1,6}\s+(.*)$/);
    if (bullet) {
      list.push(<li key={i}>{inline(bullet[1], `l${i}`)}</li>);
      return;
    }
    flush();
    if (heading) blocks.push(<strong key={i} style={{ display: "block", marginTop: "0.4rem" }}>{inline(heading[1], `h${i}`)}</strong>);
    else if (line.trim() === "---") blocks.push(<hr key={i} style={{ border: 0, borderTop: "1px solid var(--line)" }} />);
    else if (line.trim()) blocks.push(<div key={i}>{inline(line, `p${i}`)}</div>);
    else blocks.push(<div key={i} style={{ height: "0.4rem" }} />);
  });
  flush();
  return <div style={{ whiteSpace: "normal" }}>{blocks}</div>;
}
