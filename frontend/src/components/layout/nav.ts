import {
  Award,
  Boxes,
  Bus,
  Library,
  MessagesSquare,
  BadgeDollarSign,
  BookOpenCheck,
  ChartColumn,
  FileSpreadsheet,
  HandCoins,
  Landmark,
  ReceiptText,
  CalendarDays,
  CalendarClock,
  CalendarOff,
  BookMarked,
  SearchCheck,
  ClipboardCheck,
  FileBadge,
  NotebookPen,
  Contact,
  DatabaseBackup,
  GraduationCap,
  LayoutDashboard,
  Layers,
  ListChecks,
  Receipt,
  ScrollText,
  Settings,
  ShieldCheck,
  UserPlus,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";

export type NavItem = { to: string; label: string; icon: LucideIcon; perm?: string; shortcut?: string };
export type NavGroup = { label: string; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    label: "Overview",
    items: [{ to: "/", label: "Dashboard", icon: LayoutDashboard, perm: "dashboard.view", shortcut: "g d" }],
  },
  {
    label: "Academics",
    items: [
      { to: "/students", label: "Students", icon: GraduationCap, perm: "students.view", shortcut: "g s" },
      { to: "/students/new", label: "New admission", icon: UserPlus, perm: "students.create", shortcut: "g n" },
      { to: "/classes", label: "Classes", icon: BookOpenCheck, perm: "classes.view" },
      { to: "/attendance", label: "Attendance", icon: ClipboardCheck, perm: "attendance.view", shortcut: "g a" },
      { to: "/timetable", label: "Timetable", icon: CalendarClock, perm: "timetable.view", shortcut: "g t" },
      { to: "/homework", label: "Homework & diary", icon: BookMarked, perm: "homework.view", shortcut: "g h" },
      { to: "/inspection", label: "Inspection", icon: SearchCheck, perm: "inspection.view|homework.view", shortcut: "g i" },
      { to: "/calendar", label: "Calendar", icon: CalendarDays, perm: "calendar.view" },
    ],
  },
  {
    label: "Examinations",
    items: [
      { to: "/exams", label: "Exams & results", icon: NotebookPen, perm: "exams.view|marks.view", shortcut: "g e" },
      { to: "/exams/annual", label: "Annual result", icon: Layers, perm: "exams.view" },
      { to: "/documents", label: "Documents", icon: FileBadge, perm: "documents.view", shortcut: "g o" },
    ],
  },
  {
    label: "Finance",
    items: [
      { to: "/fees/collect", label: "Collect fee", icon: Wallet, perm: "fee_payments.create", shortcut: "g f" },
      { to: "/fees/vouchers", label: "Vouchers", icon: Receipt, perm: "fees.view" },
      { to: "/fees/defaulters", label: "Defaulters", icon: ListChecks, perm: "fees.view" },
      { to: "/accounts", label: "Accounts", icon: Landmark, perm: "finance.view", shortcut: "g c" },
      { to: "/accounts/bills", label: "Bills & payables", icon: ReceiptText, perm: "finance.view" },
      { to: "/accounts/reports", label: "Financial reports", icon: ChartColumn, perm: "finance.view" },
    ],
  },
  {
    label: "Payroll",
    items: [
      { to: "/payroll", label: "Payroll", icon: BadgeDollarSign, perm: "payroll.view", shortcut: "g p" },
      { to: "/payroll/structure", label: "Salary structure", icon: FileSpreadsheet, perm: "payroll.view" },
      { to: "/payroll/loans", label: "Advances & loans", icon: HandCoins, perm: "payroll.view" },
      { to: "/payroll/bonus", label: "Performance bonus", icon: Award, perm: "payroll.view" },
    ],
  },
  {
    label: "Services",
    items: [
      { to: "/library", label: "Library", icon: Library, perm: "library.view", shortcut: "g b" },
      { to: "/transport", label: "Transport", icon: Bus, perm: "transport.view", shortcut: "g r" },
      { to: "/inventory", label: "Inventory", icon: Boxes, perm: "inventory.view", shortcut: "g k" },
      { to: "/messages", label: "Messages", icon: MessagesSquare, perm: "communication.view", shortcut: "g m" },
    ],
  },
  {
    label: "People",
    items: [
      { to: "/staff", label: "Staff", icon: Contact, perm: "employees.view" },
      { to: "/staff/attendance", label: "Staff attendance", icon: ClipboardCheck, perm: "staff_attendance.view" },
      { to: "/leave", label: "Leave", icon: CalendarOff, perm: "dashboard.view|employees.view", shortcut: "g l" },
      { to: "/users", label: "Users", icon: Users, perm: "users.view" },
    ],
  },
  {
    label: "System",
    items: [
      { to: "/audit", label: "Audit log", icon: ScrollText, perm: "audit.view" },
      { to: "/roles", label: "Roles", icon: ShieldCheck, perm: "roles.view" },
      { to: "/backups", label: "Backups", icon: DatabaseBackup, perm: "backup.view" },
      { to: "/settings", label: "Settings", icon: Settings, perm: "settings.view" },
    ],
  },
];
