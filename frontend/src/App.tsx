import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { lazy, Suspense, useEffect, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppShell } from "./components/layout/AppShell";
import { Empty } from "./components/ui/primitives";
import { useAuth } from "./lib/auth";
import { ActivateGate, LICENSE_USABLE, useLicense } from "./pages/LicensePage";
import LoginPage from "./pages/LoginPage";
import SetupPage from "./pages/SetupPage";

const Dashboard = lazy(() => import("./pages/DashboardPage"));
const Students = lazy(() => import("./pages/students/StudentsPage"));
const StudentForm = lazy(() => import("./pages/students/StudentFormPage"));
const StudentProfile = lazy(() => import("./pages/students/StudentProfilePage"));
const Classes = lazy(() => import("./pages/ClassesPage"));
const Attendance = lazy(() => import("./pages/attendance/AttendancePage"));
const StaffAttendance = lazy(() => import("./pages/attendance/StaffAttendancePage"));
const Collect = lazy(() => import("./pages/fees/CollectPage"));
const Vouchers = lazy(() => import("./pages/fees/VouchersPage"));
const Defaulters = lazy(() => import("./pages/fees/DefaultersPage"));
const StudentAccount = lazy(() => import("./pages/fees/StudentAccountPage"));
const Staff = lazy(() => import("./pages/StaffPage"));
const Users = lazy(() => import("./pages/admin/UsersPage"));
const Roles = lazy(() => import("./pages/admin/RolesPage"));
const Audit = lazy(() => import("./pages/admin/AuditPage"));
const Settings = lazy(() => import("./pages/admin/SettingsPage"));
const Backups = lazy(() => import("./pages/admin/BackupsPage"));
const Calendar = lazy(() => import("./pages/CalendarPage"));
const Account = lazy(() => import("./pages/AccountPage"));
const Accounts = lazy(() => import("./pages/accounts/AccountsPage"));
const Bills = lazy(() => import("./pages/accounts/BillsPage"));
const FinanceReports = lazy(() => import("./pages/accounts/FinanceReportsPage"));
const Payroll = lazy(() => import("./pages/payroll/PayrollPage"));
const PayrollRun = lazy(() => import("./pages/payroll/PayrollRunPage"));
const SalaryStructure = lazy(() => import("./pages/payroll/SalaryStructurePage"));
const Loans = lazy(() => import("./pages/payroll/LoansPage"));
const Bonus = lazy(() => import("./pages/payroll/BonusPage"));
const Exams = lazy(() => import("./pages/exams/ExamsPage"));
const ExamDetail = lazy(() => import("./pages/exams/ExamDetailPage"));
const AnnualResult = lazy(() => import("./pages/exams/AnnualResultPage"));
const ExamSettings = lazy(() => import("./pages/exams/ExamSettingsPage"));
const Documents = lazy(() => import("./pages/documents/DocumentsPage"));
const Verify = lazy(() => import("./pages/VerifyPage"));
const StaffProfile = lazy(() => import("./pages/staff/StaffProfilePage"));
const Leave = lazy(() => import("./pages/staff/LeavePage"));
const Timetable = lazy(() => import("./pages/timetable/TimetablePage"));
const Homework = lazy(() => import("./pages/homework/HomeworkPage"));
const Inspection = lazy(() => import("./pages/inspection/InspectionPage"));
const Library = lazy(() => import("./pages/library/LibraryPage"));
const Transport = lazy(() => import("./pages/transport/TransportPage"));
const Inventory = lazy(() => import("./pages/inventory/InventoryPage"));
const Communication = lazy(() => import("./pages/communication/CommunicationPage"));
const License = lazy(() => import("./pages/LicensePage"));

function FullLoader() {
  return (
    <div className="grid h-full place-items-center">
      <Loader2 className="size-6 animate-spin text-primary" />
    </div>
  );
}

function Guard({ perm, children }: { perm?: string; children: ReactNode }) {
  const { can } = useAuth();
  if (perm && !perm.split("|").some((x) => can(x)))
    return <Empty title="You do not have access to this page" hint="Ask an administrator if you need this permission." />;
  return <>{children}</>;
}

export function App() {
  const { me, loading } = useAuth();
  const loc = useLocation();
  const qc = useQueryClient();
  const license = useLicense();
  const licensed = !!license.data && (!license.data.required || LICENSE_USABLE.has(license.data.state));
  const setup = useQuery({
    queryKey: ["setup-status"],
    queryFn: () =>
      fetch("/api/v1/system/setup-status").then((r) => {
        if (!r.ok) throw new Error(`setup-status ${r.status}`);
        return r.json();
      }),
    staleTime: Infinity,
    enabled: licensed, // asked only once the license lets the server answer
  });
  useEffect(() => {
    const recheck = () => qc.invalidateQueries({ queryKey: ["license"] });
    window.addEventListener("sms:license-required", recheck);
    return () => window.removeEventListener("sms:license-required", recheck);
  }, [qc]);

  // QR codes on certificates and report cards open this page; it needs no sign-in
  if (loc.pathname.startsWith("/verify/"))
    return <Suspense fallback={<FullLoader />}><Routes><Route path="/verify/:code" element={<Verify />} /></Routes></Suspense>;
  if (license.isLoading) return <FullLoader />;
  // installed copies: nothing else works until a valid license key is entered
  if (license.data?.required && !LICENSE_USABLE.has(license.data.state)) return <ActivateGate status={license.data} />;
  if (loading || setup.isLoading) return <FullLoader />;
  if (setup.data && !setup.data.initialized) return <SetupPage />;
  if (!me) {
    return (
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="*" element={<Navigate to="/login" replace state={{ from: loc.pathname }} />} />
      </Routes>
    );
  }
  if (me.roles.every((r) => r === "parent" || r === "student")) {
    return (
      <Empty
        title="Parent & student portal"
        hint="The portal (attendance, results, fee status for your children) is scheduled for Phase 8 and is not available yet."
      />
    );
  }
  return (
    <Suspense fallback={<FullLoader />}>
      <Routes>
        <Route path="/login" element={<Navigate to="/" replace />} />
        <Route element={<AppShell />}>
          <Route index element={<Guard perm="dashboard.view"><Dashboard /></Guard>} />
          <Route path="students" element={<Guard perm="students.view"><Students /></Guard>} />
          <Route path="students/new" element={<Guard perm="students.create"><StudentForm /></Guard>} />
          <Route path="students/:id" element={<Guard perm="students.view"><StudentProfile /></Guard>} />
          <Route path="students/:id/edit" element={<Guard perm="students.edit"><StudentForm /></Guard>} />
          <Route path="classes" element={<Guard perm="classes.view"><Classes /></Guard>} />
          <Route path="attendance" element={<Guard perm="attendance.view"><Attendance /></Guard>} />
          <Route path="staff/attendance" element={<Guard perm="staff_attendance.view"><StaffAttendance /></Guard>} />
          <Route path="fees/collect" element={<Guard perm="fee_payments.create"><Collect /></Guard>} />
          <Route path="fees/vouchers" element={<Guard perm="fees.view"><Vouchers /></Guard>} />
          <Route path="fees/defaulters" element={<Guard perm="fees.view"><Defaulters /></Guard>} />
          <Route path="fees/students/:id" element={<Guard perm="fees.view"><StudentAccount /></Guard>} />
          <Route path="accounts" element={<Guard perm="finance.view"><Accounts /></Guard>} />
          <Route path="accounts/bills" element={<Guard perm="finance.view"><Bills /></Guard>} />
          <Route path="accounts/reports" element={<Guard perm="finance.view"><FinanceReports /></Guard>} />
          <Route path="payroll" element={<Guard perm="payroll.view"><Payroll /></Guard>} />
          <Route path="payroll/runs/:id" element={<Guard perm="payroll.view"><PayrollRun /></Guard>} />
          <Route path="payroll/structure" element={<Guard perm="payroll.view"><SalaryStructure /></Guard>} />
          <Route path="payroll/loans" element={<Guard perm="payroll.view"><Loans /></Guard>} />
          <Route path="payroll/bonus" element={<Guard perm="payroll.view"><Bonus /></Guard>} />
          <Route path="exams" element={<Guard perm="exams.view|marks.view"><Exams /></Guard>} />
          <Route path="exams/annual" element={<Guard perm="exams.view"><AnnualResult /></Guard>} />
          <Route path="exams/settings" element={<Guard perm="settings.edit"><ExamSettings /></Guard>} />
          <Route path="exams/:id" element={<Guard perm="exams.view|marks.view"><ExamDetail /></Guard>} />
          <Route path="documents" element={<Guard perm="documents.view"><Documents /></Guard>} />
          <Route path="staff" element={<Guard perm="employees.view"><Staff /></Guard>} />
          <Route path="staff/:id" element={<Guard perm="employees.view"><StaffProfile /></Guard>} />
          <Route path="leave" element={<Guard perm="dashboard.view|employees.view"><Leave /></Guard>} />
          <Route path="timetable" element={<Guard perm="timetable.view"><Timetable /></Guard>} />
          <Route path="homework" element={<Guard perm="homework.view"><Homework /></Guard>} />
          <Route path="inspection" element={<Guard perm="inspection.view|homework.view"><Inspection /></Guard>} />
          <Route path="library" element={<Guard perm="library.view"><Library /></Guard>} />
          <Route path="transport" element={<Guard perm="transport.view"><Transport /></Guard>} />
          <Route path="inventory" element={<Guard perm="inventory.view"><Inventory /></Guard>} />
          <Route path="messages" element={<Guard perm="communication.view"><Communication /></Guard>} />
          <Route path="users" element={<Guard perm="users.view"><Users /></Guard>} />
          <Route path="roles" element={<Guard perm="roles.view"><Roles /></Guard>} />
          <Route path="audit" element={<Guard perm="audit.view"><Audit /></Guard>} />
          <Route path="settings" element={<Guard perm="settings.view"><Settings /></Guard>} />
          <Route path="backups" element={<Guard perm="backup.view"><Backups /></Guard>} />
          <Route path="license" element={<Guard perm="settings.view"><License /></Guard>} />
          <Route path="calendar" element={<Guard perm="calendar.view"><Calendar /></Guard>} />
          <Route path="account" element={<Account />} />
          <Route path="*" element={<Empty title="Page not found" />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
