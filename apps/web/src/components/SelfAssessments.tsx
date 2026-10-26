"use client";
import Link from "next/link";
import { useApi } from "@/lib/hooks";
import { fmtDate } from "@/lib/format";
import LatexText from "./LatexText";
import { Empty, ErrorBox, Loading, Progress } from "./ui";

type Demo = {
  lesson_id: number; lesson_title: string; uid: string; label: string; statement: string;
  exercise: { number: number; title: string | null };
  criteria: { text: string; count: number; percent: number | null }[];
  submitted: number; revealed: number;
  students: { id: number; full_name: string; checked: number[]; total: number; submitted_at: string | null; revealed_at: string }[];
  not_started: { id: number; full_name: string }[];
};

/** Enseignant : auto-évaluations des démonstrations de la classe (réussite par critère, détail par élève). */
export default function ClassSelfAssessments({ classId }: { classId: string }) {
  const { data, error, loading, reload } = useApi<{ demonstrations: Demo[] }>(`/classes/${classId}/self-assessments`);
  return (
    <section className="card" style={{ gridColumn: "1 / -1" }}>
      <h2>Auto-évaluations des démonstrations</h2>
      <p className="small muted" style={{ marginTop: 0 }}>
        Après avoir rédigé sur leur cahier, les élèves cochent les critères qu&apos;ils pensent avoir atteints. Ce n&apos;est pas une note :
        un critère peu coché signale une étape à reprendre en classe.
      </p>
      <ErrorBox message={error} onRetry={reload} />
      {loading && !data ? <Loading /> : !data?.demonstrations.length ? (
        <Empty>Aucune démonstration en auto-évaluation dans les leçons de cette classe pour l&apos;instant.</Empty>
      ) : (
        <div className="stack">
          {data.demonstrations.map((d) => (
            <article key={`${d.lesson_id}-${d.uid}`} className="card flat stack tight">
              <div className="small muted">
                <Link href={`/lessons/${d.lesson_id}`}>{d.lesson_title}</Link> › Exercice {d.exercise.number}{d.exercise.title ? ` — ${d.exercise.title}` : ""} › {d.label})
              </div>
              {d.statement && <div className="clamp2"><LatexText text={d.statement} /></div>}
              <div className="small">
                <strong>{d.submitted}</strong> auto-évaluation(s) enregistrée(s){d.revealed > d.submitted ? ` · ${d.revealed - d.submitted} en cours` : ""} · {d.not_started.length} élève(s) pas encore
              </div>
              {d.criteria.length > 0 && (
                <ul className="list small">
                  {d.criteria.map((c, k) => (
                    <li key={k}>
                      <div className="row between" style={{ flexWrap: "nowrap", gap: 8 }}>
                        <span><LatexText text={c.text} /></span>
                        <strong style={{ whiteSpace: "nowrap", color: c.percent !== null && c.percent < 50 ? "var(--danger)" : undefined }}>
                          {c.percent === null ? "—" : `${c.percent} %`}
                        </strong>
                      </div>
                      <Progress value={c.percent === null ? 0 : c.percent / 100} />
                    </li>
                  ))}
                </ul>
              )}
              {(d.students.length > 0 || d.not_started.length > 0) && (
                <details>
                  <summary className="small">Détail par élève</summary>
                  {d.students.length > 0 && (
                    <div className="table-wrap"><table className="small">
                      <thead><tr><th>Élève</th><th>Critères atteints</th><th>Date</th></tr></thead>
                      <tbody>
                        {d.students.map((s) => (
                          <tr key={s.id}>
                            <td>{s.full_name}</td>
                            <td>{s.submitted_at ? `${s.checked.length}/${s.total}` : <span className="muted">réponse vue, pas encore évaluée</span>}</td>
                            <td>{fmtDate(s.submitted_at ?? s.revealed_at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table></div>
                  )}
                  {d.not_started.length > 0 && <p className="small muted">Pas encore : {d.not_started.map((s) => s.full_name).join(", ")}</p>}
                </details>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
