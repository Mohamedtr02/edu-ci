"use client";
import { autocompletion, type CompletionContext } from "@codemirror/autocomplete";
import { StreamLanguage } from "@codemirror/language";
import { stex } from "@codemirror/legacy-modes/mode/stex";
import { EditorView, keymap } from "@codemirror/view";
import { basicSetup } from "codemirror";
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";

export interface LatexEditorHandle {
  insert: (snippet: string) => void;
  gotoLine: (line: number) => void;
  focus: () => void;
  /** Remplace tout le contenu (après un import). */
  setValue: (text: string) => void;
}

// Complétion des commandes de la classe educi et des plus courantes.
const COMMANDS: [string, string][] = [
  ["\\begin{definition}", "\\begin{definition}\n\n\\end{definition}"],
  ["\\begin{propriete}", "\\begin{propriete}\n\n\\end{propriete}"],
  ["\\begin{theoreme}", "\\begin{theoreme}\n\n\\end{theoreme}"],
  ["\\begin{methode}", "\\begin{methode}\n\n\\end{methode}"],
  ["\\begin{exemple}", "\\begin{exemple}\n\n\\end{exemple}"],
  ["\\begin{remarque}", "\\begin{remarque}\n\n\\end{remarque}"],
  ["\\begin{exercice}", "\\begin{exercice}[id=, titre={}]\n\n\\end{exercice}"],
  ["\\begin{question}", "\\begin{question}[id=]\n  \n  \\reponse{}\n\\end{question}"],
  ["\\reponse", "\\reponse{}"], ["\\critere", "\\critere{}"],
  ["\\begin{qcm}","\\begin{qcm}{Énoncé}\n  \\bonne{}\n  \\mauvaise{}\n  \\mauvaise{}\n  \\indice{}\n\\end{qcm}"],
  ["\\numerique", "\\numerique{Énoncé}{réponse}{tolérance}"],
  ["\\begin{numerique}", "\\begin{numerique}[unite=]{Énoncé}{réponse}{tolérance}\n  \\indice{}\n\\end{numerique}"],
  ["\\begin{vraifaux}", "\\begin{vraifaux}{Affirmation}{vrai}\n  \\correction{}\n\\end{vraifaux}"],
  ["\\begin{courte}", "\\begin{courte}{Question}{réponse ; variante}\n\\end{courte}"],
  ["\\begin{itemize}", "\\begin{itemize}\n  \\item \n\\end{itemize}"],
  ["\\begin{enumerate}", "\\begin{enumerate}\n  \\item \n\\end{enumerate}"],
  ["\\begin{tikzpicture}", "\\begin{tikzpicture}\n  \\draw (0,0) -- (2,0);\n\\end{tikzpicture}"],
  ["\\begin{axis}", "\\begin{axis}[axis lines=middle, domain=-3:3]\n  \\addplot {x^2};\n\\end{axis}"],
  ["\\addplot", "\\addplot[thick] {x^2};"],
  ["\\tkzTabInit", "\\tkzTabInit{$x$/1, $f(x)$/1}{$-\\infty$, $0$, $+\\infty$}"],
  ["\\tkzTabLine", "\\tkzTabLine{, -, z, +, }"],
  ["\\tkzTabVar", "\\tkzTabVar{+/ $+\\infty$, -/ $-1$, +/ $+\\infty$}"],
  ["\\begin{tabular}","\\begin{tabular}{|c|c|}\n\\hline\n a & b \\\\ \\hline\n\\end{tabular}"],
  ["\\includegraphics", "\\includegraphics[width=0.6\\linewidth]{images/}"],
  ["\\section", "\\section{}"], ["\\subsection", "\\subsection{}"], ["\\frac", "\\frac{}{}"], ["\\dfrac", "\\dfrac{}{}"],
  ["\\sqrt", "\\sqrt{}"], ["\\vec", "\\vec{}"], ["\\overrightarrow", "\\overrightarrow{}"], ["\\textbf", "\\textbf{}"], ["\\emph", "\\emph{}"],
  ["\\bonne", "\\bonne{}"], ["\\mauvaise", "\\mauvaise{}"], ["\\indice", "\\indice{}"], ["\\correction", "\\correction{}"],
  ["\\titresalternatifs", "\\titresalternatifs{}"], ["\\motscles", "\\motscles{}"], ["\\source", "\\source{}"],
];

function complete(ctx: CompletionContext) {
  const word = ctx.matchBefore(/\\[a-zA-Z{]*/);
  if (!word || (word.from === word.to && !ctx.explicit)) return null;
  return { from: word.from, options: COMMANDS.map(([label, apply]) => ({ label, apply, type: "keyword" })) };
}

const LatexEditor = forwardRef<LatexEditorHandle, { value: string; onChange: (v: string) => void; readOnly?: boolean }>(
  function LatexEditor({ value, onChange, readOnly }, ref) {
    const host = useRef<HTMLDivElement>(null);
    const view = useRef<EditorView | null>(null);
    const changeRef = useRef(onChange);
    changeRef.current = onChange;

    useEffect(() => {
      if (!host.current) return;
      const v = new EditorView({
        doc: value,
        parent: host.current,
        extensions: [
          basicSetup,
          StreamLanguage.define(stex),
          EditorView.lineWrapping,
          autocompletion({ override: [complete] }),
          EditorView.editable.of(!readOnly),
          keymap.of([]),
          EditorView.updateListener.of((u) => {
            if (u.docChanged) changeRef.current(u.state.doc.toString());
          }),
        ],
      });
      view.current = v;
      return () => v.destroy();
      // L'éditeur est créé une fois ; le contenu évolue ensuite par la frappe.
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    useImperativeHandle(ref, () => ({
      insert(snippet: string) {
        const v = view.current;
        if (!v) return;
        const { from, to } = v.state.selection.main;
        v.dispatch({ changes: { from, to, insert: snippet }, selection: { anchor: from + snippet.length }, scrollIntoView: true });
        v.focus();
      },
      gotoLine(line: number) {
        const v = view.current;
        if (!v) return;
        const l = v.state.doc.line(Math.max(1, Math.min(line, v.state.doc.lines)));
        v.dispatch({ selection: { anchor: l.from, head: l.to }, scrollIntoView: true });
        v.focus();
      },
      focus() {
        view.current?.focus();
      },
      setValue(text: string) {
        const v = view.current;
        if (!v) return;
        v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: text } });
      },
    }));

    return <div ref={host} className="editor-code" aria-label="Code LaTeX de la leçon" />;
  },
);

export default LatexEditor;
