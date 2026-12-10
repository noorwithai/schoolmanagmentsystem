import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export type ExamTypeT = { id: number; code: string; name: string; name_ur: string | null; display_order: number; is_system: boolean; is_active: boolean };
export type BandT = { id?: number; min_percent: string; grade: string; gpa: string | null; remark: string | null; is_fail: boolean };
export type ScaleT = { id: number; name: string; is_default: boolean; is_active: boolean; used_by: number; gpa: boolean; bands: BandT[] };
export type PaperT = {
  id: number; class_id: number; subject_id: number; subject: string | null; paper_date: string | null;
  start_time: string | null; end_time: string | null; venue: string | null;
  theory_max: string; practical_max: string; oral_max: string; total_max: string; pass_marks: string;
};
export type ExamStatus = "open" | "compiled" | "approved" | "published";
export type ExamT = {
  id: number; name: string; exam_type_id: number; exam_type: string; session_id: number; grading_scale_id: number;
  start_date: string; end_date: string; attendance_from: string | null; pass_percent: string; max_grace_marks: string;
  rank_failed: boolean; status: ExamStatus; notes: string | null; classes: number; papers: number;
  compiled_at: string | null; approved_at: string | null; published_at: string | null;
  compiled_by_id: number | null; approved_by_id: number | null; results?: number; passed?: number;
};
export type ExamDetailT = ExamT & {
  grading_scale: string | null;
  classes_detail: { id: number; name: string; display_order: number }[];
  sections: { id: number; class_id: number; label: string }[];
  papers_detail: PaperT[];
};

export const STATUS: Record<ExamStatus, { label: string; tone: "neutral" | "info" | "warning" | "success" }> = {
  open: { label: "Marks entry", tone: "neutral" },
  compiled: { label: "Compiled · awaiting approval", tone: "warning" },
  approved: { label: "Approved · not published", tone: "info" },
  published: { label: "Published", tone: "success" },
};

export function useExamTypes() {
  return useQuery({ queryKey: ["exam-types"], queryFn: () => api<ExamTypeT[]>("/exams/types"), staleTime: 300_000 });
}

export function useScales(enabled = true) {
  return useQuery({ queryKey: ["grading-scales"], queryFn: () => api<ScaleT[]>("/exams/grading-scales"), staleTime: 300_000, enabled });
}

export function useExams(sessionId?: number | string) {
  return useQuery({
    queryKey: ["exams", sessionId ?? "current"],
    queryFn: () => api<ExamT[]>(`/exams${sessionId ? `?session_id=${sessionId}` : ""}`),
  });
}

export function useSubjects() {
  return useQuery({ queryKey: ["subjects"], queryFn: () => api<{ id: number; name: string; code: string; is_active: boolean }[]>("/subjects"), staleTime: 300_000 });
}

/** "86.00" -> "86", "72.50" -> "72.5" */
export function num(v: string | number | null | undefined) {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  return Number.isInteger(n) ? String(n) : String(Number(n.toFixed(2)));
}

export function ordinal(n: number | null | undefined) {
  if (!n) return "—";
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${s}`;
}
