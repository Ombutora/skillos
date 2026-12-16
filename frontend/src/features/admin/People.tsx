import { useState, type FormEvent } from "react";
import { api } from "../../api/client";
import type { Page, Role, User } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, fmtDate, inputCls, Loading } from "../../components/ui";
import { useApi } from "../../hooks/useApi";

export function People() {
  const { user } = useAuth();
  const [q, setQ] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const path = `/users?limit=100&include_inactive=${showInactive}${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ""}`;
  const { data, error, loading, reload } = useApi<Page<User>>(path);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setErr(null);
    setNotice(null);
    try {
      await fn();
      if (done) setNotice(done);
      reload();
    } catch (x) {
      setErr((x as Error).message);
    }
  };
  const patch = (u: User, body: Partial<User>) => act(() => api(`/users/${u.id}`, { method: "PATCH", json: body }));

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <section>
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <input className={cx(inputCls, "max-w-xs")} placeholder="Search name or email" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search people" />
          <label className="flex items-center gap-2 text-sm text-muted"><input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />Show deactivated</label>
          {data && <span className="ml-auto text-xs text-muted">{data.total} {data.total === 1 ? "person" : "people"}</span>}
        </div>
        {err && <div className="mb-3"><ErrorBox message={err} /></div>}
        {notice && <p className="mb-3 rounded-lg bg-verified/10 px-3 py-2 text-sm text-verified">{notice}</p>}
        {loading && !data ? <Loading /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data?.items.length ? <Empty title="No one matches" /> : (
          <Card className="divide-y divide-line">
            {data.items.map((u) => (
              <div key={u.id} className={cx("flex flex-wrap items-center justify-between gap-3 p-4", u.is_active === false && "opacity-60")}>
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{u.full_name} {u.is_active === false && <Badge tone="failed">deactivated</Badge>}</p>
                  <p className="truncate text-xs text-muted">{u.email} · {u.source === "sso" ? "SSO" : u.source === "scim" ? "provisioned" : "password"} · last sign-in {fmtDate(u.last_login_at ?? null)}</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <select className={cx(inputCls, "w-auto py-1")} value={u.role} disabled={u.id === user?.id} aria-label={`Role for ${u.full_name}`}
                    onChange={(e) => patch(u, { role: e.target.value as Role })}>
                    <option value="learner">Learner</option><option value="expert">Expert</option><option value="admin">Admin</option>
                  </select>
                  {u.id !== user?.id && (u.is_active === false
                    ? <Button variant="ghost" onClick={() => patch(u, { is_active: true })}>Reactivate</Button>
                    : <>
                        <Button variant="ghost" onClick={() => act(() => api(`/users/${u.id}/sign-out`, { method: "POST" }), `${u.full_name} was signed out on every device.`)}>Sign out</Button>
                        <Button variant="ghost" onClick={() => act(() => api(`/users/${u.id}/unlock`, { method: "POST" }), `${u.full_name} can sign in again.`)}>Unlock</Button>
                        <Button variant="ghost" onClick={() => window.confirm(`Deactivate ${u.full_name}? They are signed out immediately and can't sign in.`) && patch(u, { is_active: false })}>Deactivate</Button>
                      </>)}
                </div>
              </div>
            ))}
          </Card>
        )}
      </section>
      <AddPerson onAdded={reload} />
    </div>
  );
}

function AddPerson({ onAdded }: { onAdded: () => void }) {
  const [f, setF] = useState({ full_name: "", email: "", password: "", role: "learner" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const create = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await api("/users", { method: "POST", json: { ...f, password: f.password || null } });
      setF({ full_name: "", email: "", password: "", role: "learner" });
      onAdded();
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card className="h-fit p-5">
      <h2 className="mb-4 text-sm font-semibold">Add a person</h2>
      <form onSubmit={create} className="space-y-3">
        <Field label="Name"><input className={inputCls} required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><input className={inputCls} type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Temporary password" hint="At least 12 characters. Leave empty if they sign in with SSO."><input className={inputCls} type="password" minLength={12} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
        <Field label="Role">
          <select className={inputCls} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
            <option value="learner">Learner</option><option value="expert">Expert / instructor</option><option value="admin">Admin</option>
          </select>
        </Field>
        {err && <ErrorBox message={err} />}
        <Button type="submit" className="w-full" busy={busy}>Add person</Button>
      </form>
    </Card>
  );
}
