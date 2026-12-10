import { useQuery } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleX, ShieldQuestion } from "lucide-react";
import { useParams } from "react-router-dom";
import { Card } from "@/components/ui/primitives";

type Result = {
  found: boolean; kind?: "document" | "result"; status?: "valid" | "revoked" | "not_published"; document?: string; serial_no?: string;
  issued_on?: string; name?: string; father_name?: string; detail?: string; revoked_reason?: string | null; school_name?: string | null;
  percentage?: string; grade?: string; result?: string;
};

function fmt(d?: string) {
  if (!d) return "";
  const [y, m, day] = d.slice(0, 10).split("-");
  return `${day}-${m}-${y}`;
}

/** Public page behind the QR code on certificates, ID cards and result cards. No sign-in needed. */
export default function VerifyPage() {
  const { code = "" } = useParams();
  const q = useQuery({
    queryKey: ["verify", code], retry: false,
    queryFn: async () => {
      const r = await fetch(`/api/v1/verify/${encodeURIComponent(code)}`);
      if (!r.ok) throw new Error("Verification service is not reachable");
      return (await r.json()) as Result;
    },
  });
  const d = q.data;
  const state = !d ? null : !d.found ? "unknown" : d.status === "valid" ? "valid" : d.status === "revoked" ? "revoked" : "pending";
  const tone = { valid: "text-green-600", revoked: "text-danger", pending: "text-amber-600", unknown: "text-danger" } as const;
  const Icon = { valid: CircleCheck, revoked: CircleX, pending: CircleAlert, unknown: ShieldQuestion } as const;
  const heading = { valid: "Genuine document", revoked: "This document has been revoked", pending: "Result not published yet", unknown: "No document found with this code" } as const;
  return (
    <main className="flex min-h-screen items-center justify-center bg-surface-2 p-4">
      <Card className="w-full max-w-md p-6">
        <p className="mb-4 text-center text-xs uppercase tracking-wide text-muted">Document verification</p>
        {q.isLoading && <p className="text-center text-sm text-muted">Checking…</p>}
        {q.error && <p className="text-center text-sm text-danger">{(q.error as Error).message}</p>}
        {state && (() => { const I = Icon[state]; return (
          <>
            <div className="mb-4 flex flex-col items-center gap-2 text-center">
              <I className={`size-12 ${tone[state]}`} />
              <h1 className="text-lg font-semibold">{heading[state]}</h1>
              {d?.school_name && <p className="text-sm text-muted">{d.school_name}</p>}
            </div>
            {state === "unknown" && <p className="text-center text-sm text-muted">Check the code on the document. If it was copied correctly, the document was not issued by this school system.</p>}
            {state === "pending" && <p className="text-center text-sm text-muted">The school has not yet published this result. A printed card is provisional until then.</p>}
            {(state === "valid" || state === "revoked") && (
              <dl className="grid grid-cols-[8rem_1fr] gap-x-3 gap-y-1.5 text-sm">
                <dt className="text-muted">Document</dt><dd className="font-medium">{d!.document}</dd>
                {d!.serial_no && <><dt className="text-muted">Serial no.</dt><dd className="num">{d!.serial_no}</dd></>}
                <dt className="text-muted">Issued to</dt><dd>{d!.name}</dd>
                {d!.father_name && <><dt className="text-muted">Father's name</dt><dd>{d!.father_name}</dd></>}
                {d!.detail && <><dt className="text-muted">{d!.kind === "result" ? "Class" : "Class / post"}</dt><dd>{d!.detail}</dd></>}
                {d!.issued_on && <><dt className="text-muted">{d!.kind === "result" ? "Published" : "Issued on"}</dt><dd className="num">{fmt(d!.issued_on)}</dd></>}
                {d!.kind === "result" && <><dt className="text-muted">Result</dt><dd><span className="num">{d!.percentage}%</span> · grade {d!.grade} · {d!.result?.toUpperCase()}</dd></>}
                {state === "revoked" && <><dt className="text-muted">Reason</dt><dd className="text-danger">{d!.revoked_reason}</dd></>}
              </dl>
            )}
            <p className="mt-5 text-center font-mono text-xs text-muted">Code {code.toUpperCase()}</p>
          </>); })()}
      </Card>
    </main>
  );
}
