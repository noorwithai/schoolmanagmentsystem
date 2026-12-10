import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowRightLeft, Bus, CircleStop, Download, Fuel, MapPin, Pencil, Plus, Printer, Trash2, UserPlus, Users, Wallet } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/data-table";
import { ConfirmDialog, Dialog } from "@/components/ui/dialog";
import { Badge, Card, CardContent, CardHeader, CardTitle, Empty, Field, Input, PageHeader, Select, StatCard } from "@/components/ui/primitives";
import { api, openFile } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useCategories } from "@/lib/finance";
import { errMsg } from "@/lib/hooks";
import { fmtDate, isoToday, money, titleCase } from "@/lib/utils";
import { tabCls } from "@/pages/exams/ExamDetailPage";

type Stop = { id?: number; seq?: number; name: string; pickup_time: string | null; drop_time: string | null; monthly_fee: string | null; riders?: number };
type Route = { id: number; name: string; vehicle_id: number | null; vehicle: string | null; capacity: number | null; driver_name: string | null; driver_phone: string | null;
  monthly_fee: string; morning_departure: string | null; afternoon_departure: string | null; notes: string | null; is_active: boolean; riders: number; stops: Stop[] };
type Assignment = { id: number; student_id: number; student: string; admission_no: string; father_name: string; parent_phone: string | null; class: string | null;
  route_id: number; route: string; stop_id: number | null; stop: string | null; pickup_time: string | null; drop_time: string | null; pickup: boolean; drop: boolean;
  start_date: string; end_date: string | null; monthly_fee: string; status: string; end_reason: string | null };

const VEHICLE_TYPES = ["bus", "coaster", "van", "car", "rickshaw", "other"];
const EXPENSE_KINDS = ["fuel", "maintenance", "repair", "tyres", "token_tax", "insurance", "fitness", "other"];

function useTransportRefresh() {
  const qc = useQueryClient();
  return () => ["tr-summary", "tr-routes", "tr-vehicles", "tr-assign", "tr-expenses"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
}
function useRoutes() {
  return useQuery({ queryKey: ["tr-routes"], queryFn: () => api<Route[]>("/transport/routes") });
}

export default function TransportPage() {
  const { me, can } = useAuth();
  const cur = me?.school.currency ?? "PKR";
  const s = useQuery({ queryKey: ["tr-summary"], queryFn: () => api<any>("/transport/summary") });
  return (
    <>
      <PageHeader title="Transport" subtitle="Routes, vehicles and the students who ride. A student's transport fee is added to their monthly fee voucher."
        actions={<>
          {can("transport.print") && <Button variant="outline" onClick={() => openFile("/transport/riders.pdf").catch((e) => toast.error(errMsg(e)))}><Printer /> Rider lists</Button>}
          {can("transport.export") && <Button variant="outline" onClick={() => openFile("/transport/riders.xlsx", { download: "transport-riders.xlsx" }).catch((e) => toast.error(errMsg(e)))}><Download /> Excel</Button>}
        </>} />
      <div className="mb-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard loading={s.isLoading} label="Students using transport" value={s.data?.riders ?? 0} icon={<Users />} hint={`${s.data?.seats ?? 0} seats on ${s.data?.routes ?? 0} routes`} />
        <StatCard loading={s.isLoading} label="Vehicles" value={s.data?.vehicles ?? 0} icon={<Bus />} tone="info" />
        <StatCard loading={s.isLoading} label="Transport fees a month" value={money(s.data?.monthly_fees, cur)} icon={<Wallet />} tone="success" />
        <StatCard loading={s.isLoading} label="Vehicle expenses this month" value={money(s.data?.expenses_this_month, cur)} icon={<Fuel />} tone="warning" />
      </div>
      {s.data?.expiring?.length > 0 && (
        <Card className="mb-4 border-amber-500/40">
          <CardContent className="flex flex-wrap items-center gap-2 pt-4 text-sm">
            <AlertTriangle className="size-4 text-amber-600" />
            {s.data.expiring.map((x: any) => <Badge key={`${x.vehicle_id}${x.document}`} tone={x.expired ? "danger" : "warning"}>{x.reg_no}: {x.document} {x.expired ? `expired ${fmtDate(x.expires_on)}` : `expires in ${x.days_left} days`}</Badge>)}
          </CardContent>
        </Card>
      )}
      <Tabs.Root defaultValue="routes">
        <Tabs.List className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
          <Tabs.Trigger value="routes" className={tabCls}>Routes</Tabs.Trigger>
          <Tabs.Trigger value="riders" className={tabCls}>Students</Tabs.Trigger>
          <Tabs.Trigger value="vehicles" className={tabCls}>Vehicles</Tabs.Trigger>
          <Tabs.Trigger value="expenses" className={tabCls}>Expenses</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="routes"><RoutesTab /></Tabs.Content>
        <Tabs.Content value="riders"><RidersTab /></Tabs.Content>
        <Tabs.Content value="vehicles"><VehiclesTab /></Tabs.Content>
        <Tabs.Content value="expenses"><ExpensesTab /></Tabs.Content>
      </Tabs.Root>
    </>
  );
}

// ---------------------------------------------------------------- routes
function RoutesTab() {
  const { can } = useAuth();
  const routes = useRoutes();
  const [edit, setEdit] = useState<Partial<Route> | null>(null);
  return (
    <>
      {can("transport.create") && <div className="mb-3 flex justify-end"><Button onClick={() => setEdit({ stops: [] })}><Plus /> New route</Button></div>}
      {routes.data?.length === 0 && <Card><Empty icon={<MapPin />} title="No routes yet" hint="Add a vehicle first, then a route with its stops." /></Card>}
      <div className="grid gap-4 lg:grid-cols-2">
        {routes.data?.map((r) => {
          const full = r.capacity !== null && r.riders >= r.capacity;
          return (
            <Card key={r.id}>
              <CardHeader>
                <div className="min-w-0">
                  <CardTitle>{r.name}</CardTitle>
                  <p className="mt-0.5 text-xs text-muted">{r.vehicle ? `${r.vehicle} · ${r.driver_name ?? "no driver"} ${r.driver_phone ?? ""}` : "No vehicle assigned"} · morning {r.morning_departure ?? "—"} · afternoon {r.afternoon_departure ?? "—"}</p>
                </div>
                <div className="flex items-center gap-1">
                  <Badge tone={full ? "danger" : "primary"}>{r.riders}{r.capacity !== null ? ` / ${r.capacity}` : ""} students</Badge>
                  {can("transport.print") && <Button size="icon-sm" variant="ghost" aria-label="Print rider list" onClick={() => openFile(`/transport/riders.pdf?route_id=${r.id}`).catch((e) => toast.error(errMsg(e)))}><Printer /></Button>}
                  {can("transport.edit") && <Button size="icon-sm" variant="ghost" aria-label="Edit route" onClick={() => setEdit(r)}><Pencil /></Button>}
                </div>
              </CardHeader>
              <CardContent>
                <p className="mb-2 text-sm">Monthly fee <b className="num">{money(r.monthly_fee)}</b></p>
                <ol className="relative ms-2 border-s border-border">
                  {r.stops.map((s) => (
                    <li key={s.id} className="mb-2 ms-4 text-sm last:mb-0">
                      <CircleStop className="absolute -start-[7px] mt-0.5 size-3.5 bg-surface text-primary" />
                      <span className="font-medium">{s.name}</span>
                      <span className="text-xs text-muted"> · {s.pickup_time ?? "—"} / {s.drop_time ?? "—"}{s.monthly_fee ? ` · ${money(s.monthly_fee)}` : ""} · {s.riders} student(s)</span>
                    </li>
                  ))}
                  {r.stops.length === 0 && <li className="ms-4 text-sm text-muted">No stops listed</li>}
                </ol>
              </CardContent>
            </Card>
          );
        })}
      </div>
      {edit && <RouteDialog route={edit} onClose={() => setEdit(null)} />}
    </>
  );
}

function RouteDialog({ route, onClose }: { route: Partial<Route>; onClose: () => void }) {
  const refresh = useTransportRefresh();
  const vehicles = useQuery({ queryKey: ["tr-vehicles"], queryFn: () => api<any[]>("/transport/vehicles") });
  const [f, setF] = useState({ name: route.name ?? "", vehicle_id: route.vehicle_id ? String(route.vehicle_id) : "", monthly_fee: route.monthly_fee ?? "",
    morning_departure: route.morning_departure ?? "", afternoon_departure: route.afternoon_departure ?? "", notes: route.notes ?? "", is_active: route.is_active ?? true });
  const [stops, setStops] = useState<Stop[]>(route.stops ?? []);
  const [busy, setBusy] = useState(false);
  const setStop = (i: number, k: keyof Stop, v: string) => setStops(stops.map((s, j) => (j === i ? { ...s, [k]: v } : s)));
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="xl" title={route.id ? `Edit ${route.name}` : "New route"}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={f.name.trim().length < 2 || f.monthly_fee === ""} onClick={async () => {
        setBusy(true);
        const body = { ...f, vehicle_id: f.vehicle_id ? Number(f.vehicle_id) : null, morning_departure: f.morning_departure || null, afternoon_departure: f.afternoon_departure || null, notes: f.notes || null,
          stops: stops.filter((s) => s.name.trim()).map((s) => ({ id: s.id, name: s.name, pickup_time: s.pickup_time || null, drop_time: s.drop_time || null, monthly_fee: s.monthly_fee === "" || s.monthly_fee === null ? null : s.monthly_fee })) };
        try { await api(route.id ? `/transport/routes/${route.id}` : "/transport/routes", { method: route.id ? "PUT" : "POST", body }); toast.success("Route saved"); refresh(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save route</Button></>}>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Route name" required className="sm:col-span-2"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Route 1 – Model Town" /></Field>
        <Field label="Vehicle"><Select value={f.vehicle_id} onChange={(e) => setF({ ...f, vehicle_id: e.target.value })}><option value="">—</option>{vehicles.data?.map((v) => <option key={v.id} value={v.id}>{v.reg_no} ({v.capacity} seats)</option>)}</Select></Field>
        <Field label="Monthly fee" required hint="Stops can charge differently"><Input type="number" min="0" value={f.monthly_fee} onChange={(e) => setF({ ...f, monthly_fee: e.target.value })} /></Field>
        <Field label="Morning departure"><Input type="time" value={f.morning_departure} onChange={(e) => setF({ ...f, morning_departure: e.target.value })} /></Field>
        <Field label="Afternoon departure"><Input type="time" value={f.afternoon_departure} onChange={(e) => setF({ ...f, afternoon_departure: e.target.value })} /></Field>
      </div>
      <p className="mb-2 mt-4 text-sm font-medium">Stops, in order</p>
      <div className="grid gap-2">
        {stops.map((s, i) => (
          <div key={s.id ?? `n${i}`} className="grid grid-cols-[2rem_1fr_7rem_7rem_8rem_2.25rem] items-center gap-2">
            <span className="num text-center text-xs text-muted">{i + 1}</span>
            <Input aria-label="Stop name" placeholder="Stop name" value={s.name} onChange={(e) => setStop(i, "name", e.target.value)} />
            <Input aria-label="Pick-up time" type="time" value={s.pickup_time ?? ""} onChange={(e) => setStop(i, "pickup_time", e.target.value)} />
            <Input aria-label="Drop time" type="time" value={s.drop_time ?? ""} onChange={(e) => setStop(i, "drop_time", e.target.value)} />
            <Input aria-label="Fee at this stop" type="number" min="0" placeholder="Route fee" value={s.monthly_fee ?? ""} onChange={(e) => setStop(i, "monthly_fee", e.target.value)} />
            <Button size="icon-sm" variant="ghost" aria-label="Remove stop" disabled={!!s.riders} title={s.riders ? "Students use this stop" : undefined} onClick={() => setStops(stops.filter((_, j) => j !== i))}><Trash2 /></Button>
          </div>
        ))}
        <div className="grid grid-cols-[2rem_1fr_7rem_7rem_8rem_2.25rem] gap-2 text-xs text-muted"><span /><span /><span>Pick-up</span><span>Drop</span><span>Fee (optional)</span></div>
        <div><Button size="sm" variant="soft" onClick={() => setStops([...stops, { name: "", pickup_time: null, drop_time: null, monthly_fee: null }])}><Plus /> Add stop</Button></div>
      </div>
      {route.id && <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Route is running</label>}
    </Dialog>
  );
}

// ---------------------------------------------------------------- riders
function RidersTab() {
  const { can } = useAuth();
  const routes = useRoutes();
  const refresh = useTransportRefresh();
  const [route, setRoute] = useState("");
  const [status, setStatus] = useState("active");
  const [q, setQ] = useState("");
  const [assign, setAssign] = useState(false);
  const [edit, setEdit] = useState<Assignment | null>(null);
  const [change, setChange] = useState<Assignment | null>(null);
  const [end, setEnd] = useState<Assignment | null>(null);
  const params = new URLSearchParams({ status, page_size: "500", ...(route && { route_id: route }), ...(q && { q }) });
  const rows = useQuery({ queryKey: ["tr-assign", params.toString()], queryFn: () => api<{ items: Assignment[]; total: number }>(`/transport/assignments?${params}`), placeholderData: (p) => p });
  return (
    <>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <Field label="Route"><Select className="w-60" value={route} onChange={(e) => setRoute(e.target.value)}><option value="">All routes</option>{routes.data?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select></Field>
        <Field label="Show"><Select className="w-36" value={status} onChange={(e) => setStatus(e.target.value)}><option value="active">Current</option><option value="ended">Ended</option><option value="all">All</option></Select></Field>
        <Field label="Search"><Input className="w-56" placeholder="Student, admission no., father" value={q} onChange={(e) => setQ(e.target.value)} /></Field>
        {can("transport.create") && <Button className="ms-auto" onClick={() => setAssign(true)}><UserPlus /> Add student</Button>}
      </div>
      <DataTable rows={rows.data?.items} loading={rows.isLoading} rowKey={(r) => r.id} empty="No students on transport"
        columns={[
          { key: "s", header: "Student", cell: (r) => <div><p className="font-medium">{r.student}</p><p className="text-xs text-muted">{r.admission_no} · {r.class ?? "—"} · {r.father_name}</p></div>, sortValue: (r) => r.student },
          { key: "r", header: "Route / stop", cell: (r) => <div><p>{r.route}</p><p className="text-xs text-muted">{r.stop ?? "No stop"} · {r.pickup ? `pick-up ${r.pickup_time ?? ""}` : "no pick-up"} · {r.drop ? `drop ${r.drop_time ?? ""}` : "no drop"}</p></div>, sortValue: (r) => r.route },
          { key: "p", header: "Parent phone", cell: (r) => <span className="num">{r.parent_phone ?? "—"}</span> },
          { key: "d", header: "Since", cell: (r) => <div>{fmtDate(r.start_date)}{r.end_date && <p className="text-xs text-muted">until {fmtDate(r.end_date)}</p>}</div> },
          { key: "f", header: "Monthly fee", align: "right", cell: (r) => <span className="num">{money(r.monthly_fee, "")}</span>, sortValue: (r) => Number(r.monthly_fee) },
          { key: "x", header: "", align: "right", cell: (r) => r.status === "active" && can("transport.edit") && <div className="flex justify-end gap-1">
            <Button size="icon-sm" variant="ghost" aria-label="Edit" onClick={() => setEdit(r)}><Pencil /></Button>
            <Button size="icon-sm" variant="ghost" aria-label="Change route" onClick={() => setChange(r)}><ArrowRightLeft /></Button>
            <Button size="sm" variant="ghost" onClick={() => setEnd(r)}>Stop</Button></div> },
        ]} />
      {assign && <AssignDialog routes={routes.data ?? []} onClose={() => setAssign(false)} />}
      {edit && <EditAssignmentDialog a={edit} route={routes.data?.find((r) => r.id === edit.route_id)} onClose={() => setEdit(null)} />}
      {change && <AssignDialog routes={(routes.data ?? []).filter((r) => r.id !== change.route_id)} change={change} onClose={() => setChange(null)} />}
      {end && <EndDialog a={end} onClose={() => setEnd(null)} onDone={refresh} />}
    </>
  );
}

export function StudentPicker({ value, onChange }: { value: any; onChange: (s: any) => void }) {
  const [q, setQ] = useState("");
  const [deb, setDeb] = useState("");
  useEffect(() => { const t = setTimeout(() => setDeb(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  const res = useQuery({ queryKey: ["tr-students", deb], queryFn: () => api<any>(`/students?q=${encodeURIComponent(deb)}&page_size=10`), enabled: deb.length >= 2 });
  if (value) return <div className="flex items-center justify-between rounded-lg border border-border bg-surface-2 px-3 py-2 text-sm"><span><b>{value.full_name}</b> <span className="text-xs text-muted">{value.admission_no} · {value.class_name ?? ""} {value.section_name ?? ""}</span></span><Button size="sm" variant="ghost" onClick={() => onChange(null)}>Change</Button></div>;
  return (
    <div>
      <Input placeholder="Search by name or admission no." value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
      {res.data && <div className="mt-1 max-h-56 overflow-y-auto rounded-lg border border-border">
        {res.data.items.length === 0 && <p className="p-3 text-sm text-muted">No students found</p>}
        {res.data.items.map((s: any) => <button key={s.id} className="block w-full border-b border-border px-3 py-2 text-start text-sm last:border-0 hover:bg-surface-2" onClick={() => onChange(s)}>
          <b className="font-medium">{s.full_name}</b> <span className="text-xs text-muted">{s.admission_no} · s/o {s.father_name} · {s.class_name ?? ""} {s.section_name ?? ""}</span></button>)}
      </div>}
    </div>
  );
}

function AssignDialog({ routes, change, onClose }: { routes: Route[]; change?: Assignment; onClose: () => void }) {
  const refresh = useTransportRefresh();
  const [student, setStudent] = useState<any>(null);
  const [f, setF] = useState({ route_id: "", stop_id: "", on: change ? isoToday() : isoToday().slice(0, 8) + "01", monthly_fee: "", pickup: true, drop: true });
  const [busy, setBusy] = useState(false);
  const route = routes.find((r) => String(r.id) === f.route_id);
  const stop = route?.stops.find((s) => String(s.id) === f.stop_id);
  const suggested = stop?.monthly_fee ?? route?.monthly_fee;
  const full = route && route.capacity !== null && route.riders >= route.capacity;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={change ? `Change route for ${change.student}` : "Add a student to transport"}
      description={change ? `Now on ${change.route}. The current route ends the day before the change date.` : "The fee is charged on the student's monthly vouchers from this month."}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={(!change && !student) || !f.route_id || !!full} onClick={async () => {
        setBusy(true);
        const common = { route_id: Number(f.route_id), stop_id: f.stop_id ? Number(f.stop_id) : null, monthly_fee: f.monthly_fee === "" ? null : f.monthly_fee, pickup: f.pickup, drop: f.drop };
        try {
          if (change) await api(`/transport/assignments/${change.id}/change`, { body: { ...common, on: f.on } });
          else await api("/transport/assignments", { body: { ...common, student_id: student.id, start_date: f.on } });
          toast.success("Saved"); refresh(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        {!change && <Field label="Student" required className="sm:col-span-2"><StudentPicker value={student} onChange={setStudent} /></Field>}
        <Field label="Route" required error={full ? "This route's vehicle is full" : undefined}><Select value={f.route_id} onChange={(e) => setF({ ...f, route_id: e.target.value, stop_id: "" })}><option value="">Select…</option>
          {routes.map((r) => <option key={r.id} value={r.id}>{r.name} ({r.riders}{r.capacity !== null ? `/${r.capacity}` : ""})</option>)}</Select></Field>
        <Field label="Stop"><Select value={f.stop_id} onChange={(e) => setF({ ...f, stop_id: e.target.value })} disabled={!route}><option value="">—</option>{route?.stops.map((s) => <option key={s.id} value={s.id}>{s.name} {s.pickup_time ?? ""}</option>)}</Select></Field>
        <Field label={change ? "Change from" : "Starts"} required><Input type="date" value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} /></Field>
        <Field label="Monthly fee" hint={suggested ? `Leave empty for ${money(suggested)}` : undefined}><Input type="number" min="0" value={f.monthly_fee} onChange={(e) => setF({ ...f, monthly_fee: e.target.value })} /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.pickup} onChange={(e) => setF({ ...f, pickup: e.target.checked })} /> Morning pick-up</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.drop} onChange={(e) => setF({ ...f, drop: e.target.checked })} /> Afternoon drop-off</label>
      </div>
    </Dialog>
  );
}

function EditAssignmentDialog({ a, route, onClose }: { a: Assignment; route?: Route; onClose: () => void }) {
  const refresh = useTransportRefresh();
  const [f, setF] = useState({ stop_id: a.stop_id ? String(a.stop_id) : "", monthly_fee: a.monthly_fee, pickup: a.pickup, drop: a.drop });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="sm" title={a.student} description={a.route}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={async () => {
        try { await api(`/transport/assignments/${a.id}`, { method: "PUT", body: { ...f, stop_id: f.stop_id ? Number(f.stop_id) : null } }); toast.success("Saved"); refresh(); onClose(); }
        catch (e) { toast.error(errMsg(e)); }
      }}>Save</Button></>}>
      <div className="grid gap-3">
        <Field label="Stop"><Select value={f.stop_id} onChange={(e) => setF({ ...f, stop_id: e.target.value })}><option value="">—</option>{route?.stops.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select></Field>
        <Field label="Monthly fee" hint="Applies to vouchers generated from now on"><Input type="number" min="0" value={f.monthly_fee} onChange={(e) => setF({ ...f, monthly_fee: e.target.value })} /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.pickup} onChange={(e) => setF({ ...f, pickup: e.target.checked })} /> Morning pick-up</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.drop} onChange={(e) => setF({ ...f, drop: e.target.checked })} /> Afternoon drop-off</label>
      </div>
    </Dialog>
  );
}

function EndDialog({ a, onClose, onDone }: { a: Assignment; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ end_date: isoToday(), reason: "" });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="sm" title={`Stop transport for ${a.student}?`} description="The month of the last day is still charged in full."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button variant="danger" onClick={async () => {
        try { await api(`/transport/assignments/${a.id}/end`, { body: { end_date: f.end_date, reason: f.reason || null } }); toast.success("Transport stopped"); onDone(); onClose(); }
        catch (e) { toast.error(errMsg(e)); }
      }}>Stop transport</Button></>}>
      <div className="grid gap-3">
        <Field label="Last day"><Input type="date" min={a.start_date} value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} /></Field>
        <Field label="Reason"><Input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- vehicles
function VehiclesTab() {
  const { can } = useAuth();
  const vehicles = useQuery({ queryKey: ["tr-vehicles"], queryFn: () => api<any[]>("/transport/vehicles?include_inactive=true") });
  const [edit, setEdit] = useState<any>(null);
  return (
    <>
      {can("transport.create") && <div className="mb-3 flex justify-end"><Button onClick={() => setEdit({})}><Plus /> Add vehicle</Button></div>}
      <DataTable rows={vehicles.data} loading={vehicles.isLoading} rowKey={(r: any) => r.id} empty={<Empty icon={<Bus />} title="No vehicles yet" />}
        onRowClick={can("transport.edit") ? (r: any) => setEdit(r) : undefined}
        columns={[
          { key: "r", header: "Vehicle", cell: (r: any) => <div><p className="font-medium">{r.reg_no} {!r.is_active && <Badge>inactive</Badge>}</p><p className="text-xs text-muted">{titleCase(r.vehicle_type)} · {r.make_model ?? "—"} · {r.ownership === "contract" ? "contract" : "school-owned"}</p></div> },
          { key: "d", header: "Driver", cell: (r: any) => <div><p>{r.driver_name ?? "—"}</p><p className="num text-xs text-muted">{r.driver_phone ?? ""}</p></div> },
          { key: "s", header: "Seats used", align: "right", cell: (r: any) => <span className="num">{r.riders} / {r.capacity}</span> },
          { key: "rt", header: "Routes", cell: (r: any) => r.routes.join(", ") || "—" },
          { key: "doc", header: "Documents", cell: (r: any) => r.documents.length ? <div className="flex flex-wrap gap-1">{r.documents.map((d: any) => <Badge key={d.document} tone={d.expired ? "danger" : "warning"}>{d.document} {d.expired ? "expired" : `${d.days_left}d`}</Badge>)}</div> : <Badge tone="success">up to date</Badge> },
        ]} />
      {edit && <VehicleDialog v={edit} onClose={() => setEdit(null)} />}
    </>
  );
}

function VehicleDialog({ v, onClose }: { v: any; onClose: () => void }) {
  const refresh = useTransportRefresh();
  const keys = ["reg_no", "vehicle_type", "make_model", "capacity", "ownership", "driver_name", "driver_phone", "driver_cnic", "driver_license_no", "driver_license_expiry",
    "conductor_name", "conductor_phone", "fitness_expiry", "insurance_expiry", "route_permit_expiry", "notes"];
  const [f, setF] = useState<any>({ vehicle_type: "van", ownership: "school", is_active: true, ...Object.fromEntries(keys.map((k) => [k, v[k] ?? ""])), ...(v.id ? { is_active: v.is_active } : {}) });
  const [busy, setBusy] = useState(false);
  const inp = (k: string, label: string, type = "text", extra: any = {}) => <Field label={label} {...extra}><Input type={type} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} size="lg" title={v.id ? `Vehicle ${v.reg_no}` : "Add vehicle"}
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!f.reg_no || !Number(f.capacity)} onClick={async () => {
        setBusy(true);
        const body = Object.fromEntries(Object.entries(f).map(([k, val]) => [k, val === "" ? null : val]));
        body.capacity = Number(f.capacity);
        try { await api(v.id ? `/transport/vehicles/${v.id}` : "/transport/vehicles", { method: v.id ? "PUT" : "POST", body }); toast.success("Vehicle saved"); refresh(); onClose(); }
        catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-3">
        {inp("reg_no", "Registration no.", "text", { required: true })}
        <Field label="Type"><Select value={f.vehicle_type} onChange={(e) => setF({ ...f, vehicle_type: e.target.value })}>{VEHICLE_TYPES.map((t) => <option key={t} value={t}>{titleCase(t)}</option>)}</Select></Field>
        {inp("capacity", "Seats", "number", { required: true })}
        {inp("make_model", "Make & model")}
        <Field label="Ownership"><Select value={f.ownership} onChange={(e) => setF({ ...f, ownership: e.target.value })}><option value="school">School-owned</option><option value="contract">Contract / hired</option></Select></Field>
        <span />
        {inp("driver_name", "Driver")}
        {inp("driver_phone", "Driver phone")}
        {inp("driver_cnic", "Driver CNIC", "text", { hint: "35202-1234567-1" })}
        {inp("driver_license_no", "Licence no.")}
        {inp("driver_license_expiry", "Licence expiry", "date")}
        <span />
        {inp("conductor_name", "Conductor / attendant")}
        {inp("conductor_phone", "Conductor phone")}
        <span />
        {inp("fitness_expiry", "Fitness certificate expiry", "date")}
        {inp("insurance_expiry", "Insurance expiry", "date")}
        {inp("route_permit_expiry", "Route permit expiry", "date")}
        <Field label="Notes" className="sm:col-span-3"><Input value={f.notes ?? ""} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
        {v.id && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> In service</label>}
      </div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- expenses
function ExpensesTab() {
  const { can } = useAuth();
  const refresh = useTransportRefresh();
  const vehicles = useQuery({ queryKey: ["tr-vehicles"], queryFn: () => api<any[]>("/transport/vehicles?include_inactive=true") });
  const [vehicle, setVehicle] = useState("");
  const [page, setPage] = useState(1);
  const [add, setAdd] = useState(false);
  const [cancel, setCancel] = useState<any>(null);
  const params = new URLSearchParams({ page: String(page), ...(vehicle && { vehicle_id: vehicle }) });
  const rows = useQuery({ queryKey: ["tr-expenses", params.toString()], queryFn: () => api<any>(`/transport/expenses?${params}`), placeholderData: (p) => p });
  return (
    <>
      <div className="mb-3 flex flex-wrap items-end gap-2">
        <Field label="Vehicle"><Select className="w-48" value={vehicle} onChange={(e) => { setVehicle(e.target.value); setPage(1); }}><option value="">All</option>{vehicles.data?.map((v) => <option key={v.id} value={v.id}>{v.reg_no}</option>)}</Select></Field>
        <div className="flex flex-wrap gap-1.5 self-center">{Object.entries(rows.data?.by_kind ?? {}).map(([k, v]) => <Badge key={k}>{titleCase(k)} {money(v as string, "")}</Badge>)}</div>
        {can("transport.create") && <Button className="ms-auto" onClick={() => setAdd(true)}><Fuel /> Record expense</Button>}
      </div>
      <DataTable rows={rows.data?.items} loading={rows.isLoading} rowKey={(r: any) => r.id} total={rows.data?.total} page={page} onPage={setPage} pageSize={50} empty="No expenses recorded"
        columns={[
          { key: "d", header: "Date", cell: (r: any) => fmtDate(r.expense_date) },
          { key: "v", header: "Vehicle", cell: (r: any) => r.reg_no },
          { key: "k", header: "Expense", cell: (r: any) => <div><p>{titleCase(r.kind)} · {r.description}</p><p className="text-xs text-muted">{[r.vendor, r.litres && `${r.litres} L`, r.odometer_km && `${r.odometer_km} km`, r.account].filter(Boolean).join(" · ")}</p></div> },
          { key: "a", header: "Amount", align: "right", cell: (r: any) => <span className={`num ${r.status === "cancelled" ? "text-muted line-through" : "font-medium"}`}>{money(r.amount, "")}</span> },
          { key: "x", header: "", align: "right", cell: (r: any) => r.status === "cancelled" ? <Badge title={r.cancel_reason}>cancelled</Badge> : can("transport.delete") && <Button size="sm" variant="ghost" onClick={() => setCancel(r)}>Cancel</Button> },
        ]} />
      {add && <ExpenseDialog vehicles={(vehicles.data ?? []).filter((v) => v.is_active)} onClose={() => setAdd(false)} onDone={refresh} />}
      <ConfirmDialog open={!!cancel} onOpenChange={(o) => !o && setCancel(null)} danger requireReason title="Cancel this expense?" confirmLabel="Cancel expense"
        message="A reversing entry is added in Accounts; the original stays on record."
        onConfirm={async (reason) => { try { await api(`/transport/expenses/${cancel.id}/cancel`, { body: { reason } }); toast.success("Expense cancelled"); refresh(); } catch (e) { toast.error(errMsg(e)); throw e; } }} />
    </>
  );
}

function ExpenseDialog({ vehicles, onClose, onDone }: { vehicles: any[]; onClose: () => void; onDone: () => void }) {
  const { can } = useAuth();
  const accounts = useQuery({ queryKey: ["tr-accounts"], queryFn: () => api<any[]>("/transport/accounts") });
  const cats = useCategories(can("finance.view"));
  const [f, setF] = useState({ vehicle_id: vehicles[0] ? String(vehicles[0].id) : "", expense_date: isoToday(), kind: "fuel", description: "", amount: "", litres: "", odometer_km: "", vendor: "", account_id: "", category_id: "" });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  useEffect(() => { if (!f.account_id && accounts.data?.[0]) setF((x) => ({ ...x, account_id: String(accounts.data![0].id) })); }, [accounts.data, f.account_id]);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Record vehicle expense" description="Posted to Accounts as an expense (Transport & fuel unless you choose otherwise)."
      footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button loading={busy} disabled={!f.vehicle_id || !Number(f.amount) || f.description.trim().length < 2 || !f.account_id} onClick={async () => {
        setBusy(true);
        try {
          await api("/transport/expenses", { body: { ...f, vehicle_id: Number(f.vehicle_id), account_id: Number(f.account_id), category_id: f.category_id ? Number(f.category_id) : null,
            litres: f.litres || null, odometer_km: f.odometer_km ? Number(f.odometer_km) : null, vendor: f.vendor || null } });
          toast.success("Expense recorded"); onDone(); onClose();
        } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
      }}>Save</Button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Vehicle" required><Select value={f.vehicle_id} onChange={set("vehicle_id")}>{vehicles.map((v) => <option key={v.id} value={v.id}>{v.reg_no}</option>)}</Select></Field>
        <Field label="Date" required><Input type="date" max={isoToday()} value={f.expense_date} onChange={set("expense_date")} /></Field>
        <Field label="Type"><Select value={f.kind} onChange={set("kind")}>{EXPENSE_KINDS.map((k) => <option key={k} value={k}>{titleCase(k)}</option>)}</Select></Field>
        <Field label="Amount" required><Input type="number" min="1" value={f.amount} onChange={set("amount")} /></Field>
        <Field label="Description" required className="sm:col-span-2"><Input value={f.description} onChange={set("description")} placeholder="Diesel, oil change, tyre…" /></Field>
        {f.kind === "fuel" && <Field label="Litres"><Input type="number" min="0" step="0.01" value={f.litres} onChange={set("litres")} /></Field>}
        <Field label="Odometer (km)"><Input type="number" min="0" value={f.odometer_km} onChange={set("odometer_km")} /></Field>
        <Field label="Paid to"><Input value={f.vendor} onChange={set("vendor")} /></Field>
        <Field label="Paid from" required><Select value={f.account_id} onChange={set("account_id")}>{accounts.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
        {can("finance.view") && <Field label="Expense category"><Select value={f.category_id} onChange={set("category_id")}><option value="">Transport & fuel</option>{cats.data?.filter((c) => c.category_type === "expense" && !c.is_system && c.is_active && c.code !== "TRANSPORT_EXP").map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>}
      </div>
    </Dialog>
  );
}
