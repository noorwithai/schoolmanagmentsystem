import { useQuery } from "@tanstack/react-query";
import { Download, Printer } from "lucide-react";
import { toast } from "sonner";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { Badge, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { errMsg, useSectionOptions } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { fmtDate, isoToday, money } from "@/lib/utils";

export default function DefaultersPage() {
  const { me, can } = useAuth();
  const { t } = useI18n();
  const cur = me?.school.currency ?? "PKR";
  const nav = useNavigate();
  const { options } = useSectionOptions();
  const [asOf, setAsOf] = useState(isoToday());
  const [section, setSection] = useState("");
  const { data, isLoading } = useQuery({
    queryKey: ["defaulters", asOf, section],
    queryFn: () => api<any>(`/fees/reports/defaulters?as_of=${asOf}${section ? `&section_id=${section}` : ""}`),
  });
  return (
    <>
      <PageHeader title={t("Defaulters")} subtitle={data ? `${data.count} students · ${money(data.total, cur)} overdue` : undefined}
        actions={<>
          {can("fees.export") && <Button variant="outline" onClick={() => openFile(`/fees/reports/defaulters?as_of=${asOf}${section ? `&section_id=${section}` : ""}&format=xlsx`, { download: `defaulters_${asOf}.xlsx` }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel</Button>}
          <Button variant="outline" onClick={() => window.print()}><Printer /> Print list</Button>
        </>} />
      <div className="mb-4 flex flex-wrap gap-3 no-print">
        <Field label="Overdue as of"><Input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} /></Field>
        <Field label="Section"><Select className="w-48" value={section} onChange={(e) => setSection(e.target.value)}>
          <option value="">All sections</option>{options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</Select></Field>
      </div>
      <DataTable rows={data?.students} loading={isLoading} rowKey={(r: any) => r.student_id} pageSize={100}
        onRowClick={(r: any) => nav(`/fees/students/${r.student_id}`)} empty="No defaulters — every overdue voucher is paid"
        columns={[
          { key: "name", header: t("Name"), cell: (r: any) => <div><p className="font-medium">{r.full_name}</p><p className="text-xs text-muted">{r.admission_no}</p></div>, sortValue: (r: any) => r.full_name },
          { key: "father", header: t("Father name"), cell: (r: any) => r.father_name },
          { key: "sec", header: t("Class"), cell: (r: any) => r.section ?? "—", sortValue: (r: any) => r.section },
          { key: "phone", header: "Phone", cell: (r: any) => <span className="num">{r.parent_phone ?? "—"}</span> },
          { key: "v", header: "Vouchers", align: "center", cell: (r: any) => r.overdue_vouchers, sortValue: (r: any) => r.overdue_vouchers },
          { key: "since", header: "Oldest due", cell: (r: any) => <span className="num">{fmtDate(r.oldest_due)}</span> },
          { key: "days", header: "Days late", align: "right", cell: (r: any) => <Badge tone={r.days_overdue > 60 ? "danger" : r.days_overdue > 30 ? "warning" : "neutral"}>{r.days_overdue}</Badge>, sortValue: (r: any) => r.days_overdue },
          { key: "amt", header: "Overdue", align: "right", cell: (r: any) => <b>{money(r.overdue_amount, cur)}</b>, sortValue: (r: any) => Number(r.overdue_amount) },
        ]} />
    </>
  );
}
