"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Badge, ErrorBox, Loading, PageHead } from "@/components/ui";
import { useApi } from "@/lib/hooks";

export default function CourseDetail() {
  const { id } = useParams<{ id: string }>();
  const { data, error, loading, reload } = useApi<any>(`/courses/${id}`);
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;
  return (
    <>
      <PageHead title={data.title} subtitle={`${data.subject_name} · ${data.level_label}`} actions={data.validated ? <Badge kind="ok">Validé</Badge> : <Badge kind="warn">Contenu non validé</Badge>} />
      {data.description && <p className="muted">{data.description}</p>}
      <ol className="list card" style={{ paddingLeft: 0 }}>
        {data.lessons.map((l: any, i: number) => (
          <li key={l.id} className="row between" style={{ padding: "0.8rem 1.2rem" }}>
            <Link href={`/lessons/${l.id}`}><strong>{i + 1}. {l.title}</strong></Link>
            <span className="small muted">{l.exercise_count} exercice(s)</span>
          </li>
        ))}
      </ol>
      <p className="mt"><Link href="/courses">← Tous les cours</Link></p>
    </>
  );
}
