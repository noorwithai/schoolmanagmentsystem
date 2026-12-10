import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const WEEKDAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export type EmployeeLite = { id: number; full_name: string; employee_no: string; designation: string; employee_type: string; status: string; user_id: number | null };
export type LeaveTypeT = { id: number; code: string; name: string; name_ur: string | null; days_per_year: number; is_paid: boolean; is_active: boolean };
export type BalanceT = { leave_type_id: number; code: string; name: string; is_paid: boolean; entitled: number | null; used: number; pending: number; remaining: number | null };
export type LeaveT = {
  id: number; leave_no: string; employee_id: number; employee_name: string; employee_no: string; designation: string;
  leave_type_id: number; leave_type: string; is_paid: boolean; start_date: string; end_date: string; days: number; reason: string;
  status: "pending" | "approved" | "rejected" | "cancelled"; applied_at: string; applied_by: string | null; reviewed_by: string | null;
  reviewed_at: string | null; review_note: string | null; is_mine: boolean;
};
/** Student checks recorded in inspection (notebooks, homework, uniform, …). */
export const CATEGORIES: [string, string][] = [["notebook", "Notebook checking"], ["homework", "Homework checking"], ["uniform", "Uniform"], ["discipline", "Discipline"], ["cleanliness", "Cleanliness"], ["progress", "Individual progress"]];
export const LEAVE_TONE = { pending: "warning", approved: "success", rejected: "danger", cancelled: "neutral" } as const;

export type BellT = { id: number; seq: number; label: string; kind: "assembly" | "period" | "break"; start_time: string; end_time: string };
export type EntryT = {
  id: number; weekday: number; period_id: number; section_id: number; section: string; subject_id: number; subject: string;
  subject_code: string; employee_id: number | null; teacher: string | null; room_id: number | null; room: string | null; locked: boolean;
};
export type RoomT = { id: number; name: string; kind: string; capacity: number; is_active: boolean };

/** Active employees (teaching first) for pickers. */
export function useEmployees(enabled = true, status = "active") {
  return useQuery({
    queryKey: ["employees-lite", status],
    queryFn: () => api<{ items: EmployeeLite[] }>(`/employees?page_size=500&status=${status}`).then((r) => r.items),
    staleTime: 60_000,
    enabled,
  });
}

export function useLeaveTypes() {
  return useQuery({ queryKey: ["leave-types"], queryFn: () => api<LeaveTypeT[]>("/leave-types"), staleTime: 300_000 });
}

export function useRooms(enabled = true) {
  return useQuery({ queryKey: ["rooms"], queryFn: () => api<RoomT[]>("/timetable/rooms"), staleTime: 60_000, enabled });
}

export function useTimetableSettings(enabled = true) {
  return useQuery({
    queryKey: ["tt-settings"],
    queryFn: () => api<{ bell: BellT[]; working_days: number[] }>("/timetable/settings"),
    staleTime: 60_000,
    enabled,
  });
}

/** ISO date n days after another (local calendar, no time-zone shift). */
export function addDays(iso: string, n: number) {
  const d = new Date(iso + "T00:00:00");
  d.setDate(d.getDate() + n);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Monday of the week containing an ISO date. */
export function mondayOf(iso: string) {
  const d = new Date(iso + "T00:00:00");
  return addDays(iso, -((d.getDay() + 6) % 7));
}
