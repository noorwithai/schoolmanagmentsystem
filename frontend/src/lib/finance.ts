import { useQuery } from "@tanstack/react-query";
import { api } from "./api";

export const METHODS: [string, string][] = [
  ["cash", "Cash"],
  ["bank", "Bank deposit"],
  ["easypaisa", "Easypaisa"],
  ["jazzcash", "JazzCash"],
  ["cheque", "Cheque"],
  ["online", "Online transfer"],
];

export type MoneyAccountT = {
  id: number;
  code: string;
  name: string;
  account_type: string;
  bank_name: string | null;
  account_number: string | null;
  opening_balance: string;
  balance: string;
  is_active: boolean;
  receives_methods: string[];
};

export type CategoryT = {
  id: number;
  code: string;
  name: string;
  name_ur: string | null;
  category_type: "income" | "expense" | "balance";
  is_system: boolean;
  is_active: boolean;
};

export type EntryT = {
  id: number;
  voucher_no: string;
  date: string;
  kind: string;
  account_id: number | null;
  account: string | null;
  category_id: number | null;
  category: string | null;
  amount_in: string;
  amount_out: string;
  party: string | null;
  method: string | null;
  reference: string | null;
  description: string;
  source_type: string | null;
  source_id: number | null;
  status: string;
  reversal_reason: string | null;
  bill_id: number | null;
  balance?: string;
};

export function useMoneyAccounts(enabled = true) {
  return useQuery({ queryKey: ["fin-accounts"], queryFn: () => api<MoneyAccountT[]>("/finance/accounts"), enabled });
}

export function useCategories(enabled = true) {
  return useQuery({ queryKey: ["fin-categories"], queryFn: () => api<CategoryT[]>("/finance/categories"), enabled, staleTime: 60_000 });
}

/** Where an entry came from, in words a school accountant uses. */
export const SOURCE_LABEL: Record<string, string> = {
  fee_payment: "Fee receipt",
  fee_refund: "Fee refund",
  salary_payment: "Salary",
  staff_advance: "Staff advance",
  salary_recovery: "Advance recovered",
  advance_recovered: "Advance recovered",
  reversal: "Reversal",
};

export function monthStart() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`;
}
