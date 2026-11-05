export type Role = "student" | "parent" | "teacher" | "school_admin" | "admin";

export interface User {
  id: number;
  email: string | null;
  username: string | null;
  full_name: string;
  role: Role;
  level: string | null;
  serie: string | null;
  subject_id: number | null;
  email_verified: boolean;
  mfa_enabled: boolean;
}

export interface Level {
  code: string;
  label: string;
}

export interface Subject {
  id: number;
  code: string;
  name: string;
}

export interface Course {
  id: number;
  title: string;
  description: string;
  level: string;
  level_label: string;
  subject_id: number;
  subject_name: string;
  version: number;
  author_id?: number | null;
  validated: boolean;
  lesson_count: number;
  exercise_count: number;
}

export interface Session {
  id: number;
  student_id: number;
  title: string;
  note: string;
  subject_name: string | null;
  prep_id: number | null;
  start_at: string;
  end_at: string;
  status: "planned" | "done";
  source: string;
  mandatory: boolean;
  late: boolean;
}

export interface Prep {
  id: number;
  assignment_id: number;
  assignment_title: string;
  subject_id: number | null;
  course_id: number | null;
  step_key: string;
  title: string;
  description: string;
  minutes: number;
  scheduled_date: string;
  mandatory: boolean;
  status: "pending" | "done";
  overdue: boolean;
}

export interface Assignment {
  id: number;
  class_id: number;
  class_name: string;
  subject_id: number;
  subject_name: string;
  course_id: number | null;
  title: string;
  description: string;
  kind: string;
  due_at: string;
  estimated_minutes: number;
  mandatory_prep: boolean;
  success_criteria: string;
  prep_total: number;
  prep_done: number;
}

export interface Progress {
  student: { id: number; full_name: string; level: string | null };
  subjects: { subject_id: number; name: string; total_exercises: number; attempted: number; correct: number; success_rate: number | null }[];
  weak_lessons: { lesson_id: number; lesson_title: string; course_title: string; errors: number }[];
  sessions: { week_planned: number; week_done: number; late: number };
  preparations: { done: number; pending: number; overdue: number };
  mock_exams: { attempt_id: number; title: string; score: number; max_score: number; date: string }[];
  /** Auto-évaluations des démonstrations (suivi, pas une note). */
  self_checks?: { lesson_id: number; lesson_title: string; label: string; statement: string; checked: number; total: number; date: string }[];
}

export interface OfficialExam {
  id: number;
  exam: string;
  label: string;
  session_year: number;
  date_start: string | null;
  date_end: string | null;
  is_official: boolean;
  status: string;
  status_label: string;
  source_name: string;
  source_url: string;
  updated_at: string;
}

export interface ClassTeacher {
  teacher_id: number;
  full_name: string;
  subject_id: number;
  subject_name: string;
}

export interface SchoolClass {
  id: number;
  name: string;
  level: string;
  level_label: string;
  serie?: string | null;
  teacher_name: string;
  owner_id: number;
  teachers: ClassTeacher[];
  member_count: number;
  join_code?: string;
  teacher_code?: string;
  is_owner?: boolean;
  my_subject_id?: number | null;
  can_manage?: boolean;
  /** Établissement de rattachement : « pending » tant que son administrateur n'a pas accepté. */
  school?: { id: number; name: string; status: "pending" | "approved" } | null;
}

/** Source citée par le tuteur : leçon (avec lien) ou document déposé. */
export interface Source {
  type: "lecon" | "document";
  title: string;
  section: string;
  origin: "enseignant" | "edu-ci" | "document";
  subject: string;
  level: string;
  teacher: string | null;
  page: number | null;
  kind: string;
  lesson_id: number | null;
  url: string | null;
  document_id: number | null;
}

export interface LibraryDocument {
  id: number;
  title: string;
  kind: string;
  kind_label: string;
  subject_id: number | null;
  subject_name: string | null;
  level: string | null;
  level_label: string | null;
  exam: string | null;
  year: number | null;
  description: string;
  related_id: number | null;
  related_title: string | null;
  filename: string;
  size: number;
  page_count: number | null;
  status: "processing" | "ready" | "error";
  error: string | null;
  chunk_count: number;
  embedding_model: string | null;
  created_at: string;
}

export interface Notice {
  id: number;
  title: string;
  body: string;
  link: string | null;
  read: boolean;
  created_at: string;
}
