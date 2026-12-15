import { useState } from "react";
import { accessToken, ApiError } from "../../api/client";
import type { AuditEntry, Page } from "../../api/types";
import { Button, Card, Empty, ErrorBox, Field, fmtDate, inputCls, Loading } from "../../components/ui";
import { useApi } from "../../hooks/useApi";

const ACTIONS: [string, string][] = [["", "All events"], ["auth.", "Sign-ins"], ["user.", "People"], ["sso.", "Single sign-on"], ["scim.", "Provisioning tokens"], ["skill.", "Skills"], ["session.", "Sessions"], ["audit.", "Audit exports"]];

export function AuditLog() {
  const [action, setAction] = useState("");
  const [since, setSince] = useState("");
  const [offset, setOffset] = useState(0);
  const filters = new URLSearchParams();
  if (action) filters.set("action", action);
  if (since) filters.set("since", new Date(since).toISOString());
  const { data, error, loading, reload } = useApi<Page<AuditEntry>>(`/audit-logs?limit=50&offset=${offset}&${filters}`);
  const [err, setErr] = useState<string | null>(null);

  const download = async (format: "csv" | "jsonl") => {
    setErr(null);
    try {
      // Fetched with the auth header (a plain link can't send it), then saved as a file.
      const res = await fetch(`/api/v1/audit-logs/export?format=${format}&${filters}`, { headers: { Authorization: `Bearer ${accessToken()}` } });
      if (!res.ok) throw new ApiError(res.status, `Export failed (${res.status})`, null);
      const url = URL.createObjectURL(await res.blob());
      const a = Object.assign(document.createElement("a"), { href: url, download: `skillos-audit.${format}` });
      a.click();
      URL.revokeObjectURL(url);
    } catch (x) {
      setErr((x as Error).message);
    }
  };

  return (
    <section>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <Field label="Events">
          <select className={inputCls} value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }}>
            {ACTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </Field>
        <Field label="Since"><input className={inputCls} type="date" value={since} onChange={(e) => { setSince(e.target.value); setOffset(0); }} /></Field>
        <div className="ml-auto flex gap-2">
          <Button variant="ghost" onClick={() => download("csv")}>Download CSV</Button>
          <Button variant="ghost" onClick={() => download("jsonl")}>Download JSON Lines</Button>
        </div>
      </div>
      {err && <div className="mb-3"><ErrorBox message={err} /></div>}
      {loading && !data ? <Loading /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data?.items.length ? <Empty title="No events" hint="Nothing matches these filters." /> : (
        <>
          <Card className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-line text-xs uppercase tracking-wider text-muted">
                <tr><th className="px-4 py-2 font-medium">When</th><th className="px-4 py-2 font-medium">Event</th><th className="px-4 py-2 font-medium">By</th><th className="px-4 py-2 font-medium">Details</th><th className="px-4 py-2 font-medium">IP</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.items.map((e) => (
                  <tr key={e.id} className="align-top">
                    <td className="whitespace-nowrap px-4 py-2 text-xs text-muted">{fmtDate(e.created_at)}</td>
                    <td className="px-4 py-2 font-mono text-xs">{e.action}</td>
                    <td className="px-4 py-2 text-xs">{e.actor_email ?? (e.details.via ? `via ${String(e.details.via)}` : "system")}</td>
                    <td className="max-w-md px-4 py-2 font-mono text-xs text-muted"><span className="line-clamp-2 break-all" title={JSON.stringify(e.details)}>{e.target_type ? `${e.target_type} ${e.target_id ?? ""} ` : ""}{Object.keys(e.details).length ? JSON.stringify(e.details) : ""}</span></td>
                    <td className="whitespace-nowrap px-4 py-2 font-mono text-xs text-muted">{e.ip ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <div className="mt-3 flex items-center justify-between text-sm text-muted">
            <span>{offset + 1}–{offset + data.items.length} of {data.total}</span>
            <div className="flex gap-2">
              <Button variant="ghost" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>Newer</Button>
              <Button variant="ghost" disabled={offset + 50 >= data.total} onClick={() => setOffset(offset + 50)}>Older</Button>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
