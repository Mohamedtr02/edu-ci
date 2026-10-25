"use client";
import katex from "katex";
import { Fragment, createContext, useContext } from "react";

/**
 * Affiche un fragment de LaTeX (texte d'un bloc de leçon) dans le navigateur :
 * formules par KaTeX, listes, tableaux simples et commandes de texte courantes.
 * Ce n'est pas un compilateur : le PDF compilé reste la référence exacte de la mise en page.
 */

export const MacrosContext = createContext<Record<string, string>>({});

const DEFAULT_MACROS: Record<string, string> = {
  "\\R": "\\mathbb{R}", "\\N": "\\mathbb{N}", "\\Z": "\\mathbb{Z}", "\\Q": "\\mathbb{Q}", "\\C": "\\mathbb{C}",
};
const DISPLAY_ENVS = ["equation", "equation*", "align", "align*", "gather", "gather*", "multline", "multline*", "eqnarray", "eqnarray*"];

function Math({ tex, display }: { tex: string; display: boolean }) {
  const macros = useContext(MacrosContext);
  // KaTeX produit du HTML sûr (trust désactivé par défaut) ; une erreur s'affiche en rouge au lieu de casser la page.
  const html = katex.renderToString(tex, { displayMode: display, throwOnError: false, strict: "ignore", macros: { ...DEFAULT_MACROS, ...macros } });
  return display ? <div className="lx-display" dangerouslySetInnerHTML={{ __html: html }} /> : <span dangerouslySetInnerHTML={{ __html: html }} />;
}

/** Contenu d'un groupe {…} équilibré commençant à s[i] ; renvoie [contenu, index après]. */
function group(s: string, i: number, open = "{", close = "}"): [string, number] | null {
  while (i < s.length && /\s/.test(s[i])) i++;
  if (s[i] !== open) return null;
  let depth = 0;
  for (let j = i; j < s.length; j++) {
    const c = s[j];
    if (c === "\\") { j++; continue; }
    if (c === open) depth++;
    else if (c === close && --depth === 0) return [s.slice(i + 1, j), j + 1];
  }
  return null;
}

function envEnd(s: string, name: string, from: number): [number, number] | null {
  const re = new RegExp(`\\\\(begin|end)\\s*\\{${name.replace(/[*]/g, "\\*")}\\}`, "g");
  re.lastIndex = from;
  let depth = 1;
  for (let m = re.exec(s); m; m = re.exec(s)) {
    depth += m[1] === "begin" ? 1 : -1;
    if (depth === 0) return [m.index, m.index + m[0].length];
  }
  return null;
}

/** Découpe au niveau supérieur (hors accolades et formules). */
function splitTop(s: string, sep: RegExp): string[] {
  const out: string[] = [];
  let depth = 0, inMath = false, last = 0;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (c === "\\") {
      if (depth === 0 && !inMath) {
        sep.lastIndex = 0;
        const m = sep.exec(s.slice(i));
        if (m && m.index === 0) { out.push(s.slice(last, i)); i += m[0].length - 1; last = i + 1; continue; }
      }
      i++;
      continue;
    }
    if (c === "{") depth++;
    else if (c === "}") depth--;
    else if (c === "$") inMath = !inMath;
    else if (depth === 0 && !inMath && sep.source === "&" && c === "&") { out.push(s.slice(last, i)); last = i + 1; }
  }
  out.push(s.slice(last));
  return out;
}

const TEXT_SYMBOLS: Record<string, string> = {
  "\\og": "« ", "\\fg": " »", "\\ldots": "…", "\\dots": "…", "\\quad": "  ", "\\qquad": "    ", "\\%": "%", "\\&": "&",
  "\\#": "#", "\\_": "_", "\\$": "$", "\\{": "{", "\\}": "}", "\\,": " ", "\\;": " ", "\\ ": " ", "\\textbackslash": "\\",
  "\\euro": "€", "\\degres": "°", "\\LaTeX": "LaTeX", "\\TeX": "TeX",
};
const WRAPPERS: Record<string, (c: React.ReactNode, k: string) => React.ReactNode> = {
  textbf: (c, k) => <strong key={k}>{c}</strong>,
  emph: (c, k) => <em key={k}>{c}</em>,
  textit: (c, k) => <em key={k}>{c}</em>,
  underline: (c, k) => <u key={k}>{c}</u>,
  texttt: (c, k) => <code key={k}>{c}</code>,
  textsc: (c, k) => <span key={k} style={{ fontVariant: "small-caps" }}>{c}</span>,
  textcolor: (c, k) => <span key={k}>{c}</span>,
};

function Table({ spec, body }: { spec: string; body: string }) {
  const rows = splitTop(body.replace(/\\hline|\\cline\{[^}]*\}|\\toprule|\\midrule|\\bottomrule/g, ""), /\\\\/g)
    .map((r) => r.trim())
    .filter(Boolean);
  const aligns = spec.replace(/[|\s]|p\{[^}]*\}/g, (m) => (m.startsWith("p") ? "l" : "")).split("");
  return (
    <div className="table-wrap lx-table">
      <table>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {splitTop(r, /&/g).map((cell, j) => (
                <td key={j} style={{ textAlign: aligns[j] === "c" ? "center" : aligns[j] === "r" ? "right" : "left" }}>
                  <LatexText text={cell.trim()} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function render(s: string, key = "k"): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let buf = "";
  const flush = () => {
    if (buf) out.push(<Fragment key={`${key}-t${out.length}`}>{buf.replace(/---/g, "—").replace(/--/g, "–").replace(/~/g, " ")}</Fragment>);
    buf = "";
  };
  let i = 0;
  while (i < s.length) {
    const c = s[i];
    const k = `${key}-${out.length}`;
    if (c === "$") {
      const display = s[i + 1] === "$";
      const end = display ? s.indexOf("$$", i + 2) : s.indexOf("$", i + 1);
      if (end > i) {
        flush();
        out.push(<Math key={k} tex={s.slice(i + (display ? 2 : 1), end)} display={display} />);
        i = end + (display ? 2 : 1);
        continue;
      }
    }
    if (c === "\\") {
      const rest = s.slice(i);
      const open = rest.match(/^\\([[(])/);
      if (open) {
        const closeTok = open[1] === "[" ? "\\]" : "\\)";
        const end = s.indexOf(closeTok, i + 2);
        if (end > 0) {
          flush();
          out.push(<Math key={k} tex={s.slice(i + 2, end)} display={open[1] === "["} />);
          i = end + 2;
          continue;
        }
      }
      const env = rest.match(/^\\begin\s*\{([^}]+)\}/);
      if (env) {
        const name = env[1];
        const found = envEnd(s, name, i + env[0].length);
        if (found) {
          flush();
          const inner = s.slice(i + env[0].length, found[0]);
          if (DISPLAY_ENVS.includes(name)) {
            const tex = name.startsWith("equation") ? inner : `\\begin{${name.replace("eqnarray", "align")}}${inner}\\end{${name.replace("eqnarray", "align")}}`;
            out.push(<Math key={k} tex={tex} display />);
          } else if (name === "itemize" || name === "enumerate") {
            const items = splitTop(inner, /\\item\b/g).slice(1);
            const List = name === "itemize" ? "ul" : "ol";
            out.push(<List key={k} className="lx-list">{items.map((it, n) => <li key={n}>{render(it.replace(/^\s*\[[^\]]*\]/, "").trim(), `${k}-${n}`)}</li>)}</List>);
          } else if (name === "tabular" || name === "array") {
            const spec = group(inner, 0);
            out.push(<Table key={k} spec={spec ? spec[0] : ""} body={spec ? inner.slice(spec[1]) : inner} />);
          } else if (name === "center" || name === "flushleft" || name === "flushright" || name === "quote") {
            out.push(<div key={k} style={{ textAlign: name === "center" ? "center" : name === "flushright" ? "right" : "left" }}>{render(inner, k)}</div>);
          } else {
            out.push(<code key={k} className="lx-raw">{s.slice(i, found[1])}</code>);
          }
          i = found[1];
          continue;
        }
      }
      if (rest.startsWith("\\\\")) {
        flush();
        out.push(<br key={k} />);
        i += 2;
        continue;
      }
      const sym = Object.keys(TEXT_SYMBOLS).find((t) => rest.startsWith(t) && !/[a-zA-Z]/.test(rest[t.length] ?? "") );
      if (sym) {
        buf += TEXT_SYMBOLS[sym];
        i += sym.length;
        continue;
      }
      const cmd = rest.match(/^\\([a-zA-Z]+)\*?/);
      if (cmd) {
        let j = i + cmd[0].length;
        const name = cmd[1];
        if (name === "textcolor") { const g = group(s, j); if (g) j = g[1]; }
        const g = group(s, j);
        if (g && WRAPPERS[name]) {
          flush();
          out.push(WRAPPERS[name](render(g[0], k), k));
          i = g[1];
          continue;
        }
        if (g) { buf += ""; flush(); out.push(<Fragment key={k}>{render(g[0], k)}</Fragment>); i = g[1]; continue; }
        i = j; // commande de mise en page inconnue, sans argument : ignorée dans l'aperçu
        continue;
      }
    }
    if (c === "{" || c === "}") { i++; continue; }
    buf += c;
    i++;
  }
  flush();
  return out;
}

export default function LatexText({ text, block = false }: { text: string; block?: boolean }) {
  const paragraphs = text.split(/\n\s*\n/);
  if (!block || paragraphs.length === 1) return <>{render(text.replace(/\n/g, " "))}</>;
  return <>{paragraphs.map((p, n) => <p key={n} className="lx-p">{render(p.replace(/\n/g, " "), `p${n}`)}</p>)}</>;
}
