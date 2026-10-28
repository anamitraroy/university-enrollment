// Mirrors backend/app/api/schemas.py. Day 3: generate from /api/openapi.json instead.

export type TermStatus = "Closed" | "Active" | "Planning";

export interface Term {
  term_id: number;
  term_name: string;
  season: string;
  term_seq: number;
  start_date: string;
  end_date: string;
  status: TermStatus;
}

export interface Department {
  department_id: number;
  department_code: string;
  department_name: string;
  college_name: string;
}

export type SearchType = "all" | "course" | "program";

export interface SearchResult {
  type: "course" | "program";
  id: number;
  code: string;
  name: string;
  context: string;
  detail: string;
  status: string;
  score: number;
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
}

export interface CourseDetail {
  course_id: number;
  code: string;
  subject_code: string;
  course_number: number;
  course_title: string;
  credits: number;
  course_level: string;
  course_type: string;
  status: string;
  department: Department;
}

export interface TermEnrollment {
  term_id: number;
  term_name: string;
  season: string;
  term_seq: number;
  term_status: TermStatus;
  offered: boolean;
  sections: number;
  capacity: number;
  enrolled: number;
  completed: number;
  waitlisted: number;
  dropped: number;
  seats_taken: number;
  demand: number;
  fill_rate: number | null;
  drop_rate: number | null;
}

export interface CourseEnrollment {
  course_id: number;
  terms: TermEnrollment[];
}

export interface SectionSummary {
  section_id: number;
  section_code: string;
  term_id: number;
  term_name: string;
  term_status: TermStatus;
  instructor_name: string;
  delivery_mode: string;
  meeting_pattern: string;
  status: string;
  capacity: number;
  seats_taken: number;
  waitlisted: number;
  dropped: number;
  fill_rate: number | null;
}

export interface ProgramDetail {
  program_id: number;
  program_code: string;
  program_name: string;
  degree_level: string;
  required_credits: number;
  status: string;
  department: Department;
  students_by_status: Record<string, number>;
}

export interface ProgramTermEnrollment {
  term_id: number;
  term_name: string;
  season: string;
  term_seq: number;
  term_status: TermStatus;
  active_students: number;
  seats_taken: number;
  waitlisted: number;
  dropped: number;
  demand: number;
  credit_hours: number;
}

export interface ProgramEnrollment {
  program_id: number;
  terms: ProgramTermEnrollment[];
}
