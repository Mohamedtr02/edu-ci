"use client";
import LessonBlocks, { type Block } from "./LessonBlocks";

/** Contexte d'une question d'évaluation issue d'un exercice : énoncé commun (texte, figures, images), affiché une fois
 * par exercice, et texte de la sous-question. Figé à la création de l'évaluation. */
export type ExerciseCtx = {
  exercise: { uid: string; number: number; title: string | null };
  statement: Block[];
  subquestion: { label: string; items: Block[] } | null;
  build: { id: number; figures: boolean[] } | null;
};

export function ExerciseHeader({ ctx }: { ctx: ExerciseCtx }) {
  return (
    <section className="lx-exercice">
      <div className="lx-exo-title">Exercice{ctx.exercise.title ? ` — ${ctx.exercise.title}` : ""}</div>
      {ctx.statement.length > 0 && <LessonBlocks blocks={ctx.statement} build={ctx.build} />}
    </section>
  );
}

export function SubquestionText({ ctx }: { ctx: ExerciseCtx }) {
  if (!ctx.subquestion) return null;
  return (
    <div className="lx-subq">
      <strong>{ctx.subquestion.label})</strong>
      {ctx.subquestion.items.length > 0 && <LessonBlocks blocks={ctx.subquestion.items} build={ctx.build} />}
    </div>
  );
}

/** Vrai si l'énoncé de l'exercice doit être affiché avant cette question (première question de l'exercice). */
export function startsExercise(questions: { context?: ExerciseCtx | null }[], n: number): boolean {
  const ctx = questions[n].context;
  return !!ctx && (n === 0 || questions[n - 1].context?.exercise.uid !== ctx.exercise.uid);
}
