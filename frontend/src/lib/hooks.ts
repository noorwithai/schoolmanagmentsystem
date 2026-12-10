import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export type SectionT = { id: number; class_id: number; name: string; capacity: number; room: string | null; class_teacher_id: number | null; class_teacher_name: string | null; student_count: number; is_active: boolean };
export type ClassT = { id: number; name: string; name_ur: string | null; display_order: number; is_active: boolean; sections: SectionT[]; subject_ids: number[] };

export function useClasses() {
  return useQuery({ queryKey: ["classes"], queryFn: () => api<ClassT[]>("/classes"), staleTime: 60_000 });
}

/** Flat list of sections labelled "Class 3 - A". */
export function useSectionOptions() {
  const q = useClasses();
  const options = (q.data ?? []).flatMap((c) => c.sections.map((s) => ({ id: s.id, classId: c.id, label: `${c.name} - ${s.name}`, section: s })));
  return { ...q, options };
}

export function useSessions() {
  return useQuery({
    queryKey: ["sessions"],
    queryFn: () => api<{ id: number; name: string; start_date: string; end_date: string; is_current: boolean }[]>("/sessions"),
    staleTime: 300_000,
  });
}

export function errMsg(e: unknown) {
  return e instanceof Error ? e.message : "Something went wrong";
}
