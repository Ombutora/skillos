import { useState, type FormEvent } from "react";
import { accessToken, api, ApiError } from "../api/client";
import type { AuditEntry, AuthSession, IdentityProvider, Page, Role, ScimToken, User } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, cx, Empty, ErrorBox, Field, fmtDate, inputCls, Loading, PageHeader } from "../components/ui";
import { useApi } from "../hooks/useApi";

type Tab = "people" | "sso" | "audit";

export function AdminPage() {
  const [tab, setTab] = useState<Tab>("people");
  const tabs: [Tab, string][] = [["people", "People"], ["sso", "Single sign-on & provisioning"], ["audit", "Audit log"]];
  return (
    <>
      <PageHeader title="Administration" subtitle="People, company sign-in and the record of who did what." />
      <div role="tablist" className="mb-6 flex gap-1 border-b border-line">
        {tabs.map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
            className={cx("-mb-px border-b-2 px-4 py-2 text-sm font-medium transition", tab === id ? "border-accent text-ink-900" : "border-transparent text-muted hover:text-ink-900")}>
            {label}
          </button>
        ))}
      </div>
      {tab === "people" && <People />}
      {tab === "sso" && <SsoSettings />}
      {tab === "audit" && <AuditLog />}
    </>
  );
}

// ---------- people ----------

function People() {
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

// ---------- single sign-on & SCIM ----------

const list = (s: string) => s.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);

function SsoSettings() {
  const { data: idp, loading, error, reload } = useApi<IdentityProvider | null>("/org/sso");
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <SsoForm key={idp ? "edit" : "new"} idp={idp} onSaved={reload} />
      <ScimTokens />
    </div>
  );
}

function SsoForm({ idp, onSaved }: { idp: IdentityProvider | null; onSaved: () => void }) {
  const [f, setF] = useState({
    issuer: idp?.issuer ?? "", client_id: idp?.client_id ?? "", client_secret: "",
    enabled: idp?.enabled ?? true, enforce_sso: idp?.enforce_sso ?? false, auto_provision: idp?.auto_provision ?? true,
    default_role: idp?.default_role ?? "learner", domains: (idp?.allowed_domains ?? []).join(", "),
    claim: idp?.role_mapping.claim ?? "", admins: (idp?.role_mapping.admin ?? []).join(", "), experts: (idp?.role_mapping.expert ?? []).join(", "),
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const set = <K extends keyof typeof f>(k: K, v: (typeof f)[K]) => { setSaved(false); setF({ ...f, [k]: v }); };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await api("/org/sso", {
        method: "PUT",
        json: {
          issuer: f.issuer, client_id: f.client_id, client_secret: f.client_secret || null, enabled: f.enabled,
          enforce_sso: f.enforce_sso, auto_provision: f.auto_provision, default_role: f.default_role,
          allowed_domains: list(f.domains),
          role_mapping: f.claim.trim() ? { claim: f.claim.trim(), admin: list(f.admins), expert: list(f.experts) } : {},
        },
      });
      setSaved(true);
      onSaved();
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!window.confirm("Remove single sign-on? People who only sign in with SSO won't be able to sign in until it's set up again.")) return;
    try {
      await api("/org/sso", { method: "DELETE" });
      onSaved();
    } catch (x) {
      setErr((x as Error).message);
    }
  };

  return (
    <Card className="p-5">
      <h2 className="text-sm font-semibold">Single sign-on (OpenID Connect)</h2>
      <p className="mt-1 text-xs text-muted">Works with Microsoft Entra ID, Okta, Google Workspace, Auth0, Ping and other OIDC providers. Register SkillOS as a web application there, then paste the details below.</p>
      {idp && (
        <dl className="mt-4 space-y-2 rounded-lg bg-surface-2 p-3 text-xs">
          <div><dt className="font-medium">Redirect URI (give this to your identity provider)</dt><dd className="mt-0.5 select-all break-all font-mono">{idp.redirect_uri}</dd></div>
          <div><dt className="font-medium">Sign-in link for your intranet or app launcher</dt><dd className="mt-0.5 select-all break-all font-mono">{window.location.origin}{idp.login_url}</dd></div>
        </dl>
      )}
      <form onSubmit={save} className="mt-4 space-y-3">
        <Field label="Issuer URL" hint="e.g. https://login.microsoftonline.com/<tenant-id>/v2.0 or https://acme.okta.com"><input className={inputCls} required value={f.issuer} onChange={(e) => set("issuer", e.target.value)} /></Field>
        <Field label="Client ID"><input className={inputCls} required value={f.client_id} onChange={(e) => set("client_id", e.target.value)} /></Field>
        <Field label="Client secret" hint={idp?.has_client_secret ? "Stored encrypted. Leave empty to keep the current secret." : "Stored encrypted."}><input className={inputCls} type="password" required={!idp} value={f.client_secret} onChange={(e) => set("client_secret", e.target.value)} autoComplete="off" /></Field>
        <Field label="Company email domains" hint="Comma separated, e.g. acme.com, acme.co.uk. Only these can sign in this way."><input className={inputCls} value={f.domains} onChange={(e) => set("domains", e.target.value)} /></Field>
        <Field label="Role for new people">
          <select className={inputCls} value={f.default_role} onChange={(e) => set("default_role", e.target.value as Role)}>
            <option value="learner">Learner</option><option value="expert">Expert</option><option value="admin">Admin</option>
          </select>
        </Field>
        <details className="rounded-lg border border-line p-3">
          <summary className="cursor-pointer text-sm font-medium">Roles from identity provider groups (optional)</summary>
          <div className="mt-3 space-y-3">
            <Field label="Claim to read" hint="Usually groups or roles. Must be included in the ID token."><input className={inputCls} value={f.claim} onChange={(e) => set("claim", e.target.value)} placeholder="groups" /></Field>
            <Field label="Values that make someone an admin"><input className={inputCls} value={f.admins} onChange={(e) => set("admins", e.target.value)} /></Field>
            <Field label="Values that make someone an expert"><input className={inputCls} value={f.experts} onChange={(e) => set("experts", e.target.value)} /></Field>
          </div>
        </details>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={f.enabled} onChange={(e) => set("enabled", e.target.checked)} /><span>Enabled</span></label>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={f.auto_provision} onChange={(e) => set("auto_provision", e.target.checked)} /><span>Create an account the first time someone signs in<span className="block text-xs text-muted">Turn off if accounts come from SCIM provisioning.</span></span></label>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={f.enforce_sso} onChange={(e) => set("enforce_sso", e.target.checked)} /><span>Require single sign-on<span className="block text-xs text-muted">Password sign-in is refused for everyone except admins, who keep it as a backup if the identity provider is down.</span></span></label>
        {err && <ErrorBox message={err} />}
        {saved && <p className="text-sm text-verified">Saved. The issuer was checked and is reachable.</p>}
        <div className="flex gap-2">
          <Button type="submit" busy={busy}>{idp ? "Save changes" : "Turn on single sign-on"}</Button>
          {idp && <Button type="button" variant="ghost" onClick={remove}>Remove</Button>}
        </div>
      </form>
    </Card>
  );
}

function ScimTokens() {
  const { data, error, loading, reload } = useApi<ScimToken[]>("/org/scim-tokens");
  const [name, setName] = useState("");
  const [created, setCreated] = useState<ScimToken | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      setCreated(await api<ScimToken>("/org/scim-tokens", { method: "POST", json: { name } }));
      setName("");
      reload();
    } catch (x) {
      setErr((x as Error).message);
    }
  };
  const revoke = async (t: ScimToken) => {
    if (!window.confirm(`Revoke "${t.name}"? Provisioning that uses it stops immediately.`)) return;
    try {
      await api(`/org/scim-tokens/${t.id}`, { method: "DELETE" });
      reload();
    } catch (x) {
      setErr((x as Error).message);
    }
  };

  return (
    <Card className="h-fit p-5">
      <h2 className="text-sm font-semibold">User provisioning (SCIM 2.0)</h2>
      <p className="mt-1 text-xs text-muted">Let your identity provider create, update and deactivate SkillOS accounts automatically. Removing someone there signs them out here at once.</p>
      <dl className="mt-4 rounded-lg bg-surface-2 p-3 text-xs">
        <dt className="font-medium">SCIM base URL</dt><dd className="mt-0.5 select-all break-all font-mono">{window.location.origin}/scim/v2</dd>
      </dl>
      {created?.token && (
        <div className="mt-4 rounded-lg border border-uncertain/40 bg-uncertain/10 p-3 text-xs">
          <p className="font-medium">Copy this token now. It won't be shown again.</p>
          <p className="mt-1 select-all break-all font-mono">{created.token}</p>
          <button className="mt-2 font-medium text-accent" onClick={() => setCreated(null)}>Done</button>
        </div>
      )}
      <form onSubmit={create} className="mt-4 flex gap-2">
        <input className={inputCls} required placeholder="Token name, e.g. Okta" value={name} onChange={(e) => setName(e.target.value)} aria-label="Token name" />
        <Button type="submit">Create token</Button>
      </form>
      {err && <div className="mt-3"><ErrorBox message={err} /></div>}
      <div className="mt-4">
        {loading ? <Loading /> : error ? <ErrorBox message={error} onRetry={reload} /> : !data?.length ? <p className="text-sm text-muted">No tokens yet.</p> : (
          <ul className="divide-y divide-line text-sm">
            {data.map((t) => (
              <li key={t.id} className="flex items-center justify-between gap-3 py-2">
                <div className="min-w-0"><p className="truncate font-medium">{t.name} <span className="font-mono text-xs text-muted">{t.prefix}…</span></p>
                  <p className="text-xs text-muted">{t.revoked_at ? `revoked ${fmtDate(t.revoked_at)}` : `last used ${fmtDate(t.last_used_at)}`}</p></div>
                {!t.revoked_at && <Button variant="ghost" onClick={() => revoke(t)}>Revoke</Button>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

// ---------- audit log ----------

const ACTIONS: [string, string][] = [["", "All events"], ["auth.", "Sign-ins"], ["user.", "People"], ["sso.", "Single sign-on"], ["scim.", "Provisioning tokens"], ["skill.", "Skills"], ["session.", "Sessions"], ["audit.", "Audit exports"]];

function AuditLog() {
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

// ---------- my account ----------

export function AccountPage() {
  const { user, logout } = useAuth();
  const { data, error, loading, reload } = useApi<AuthSession[]>("/auth/sessions");
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const change = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await api("/auth/password", { method: "POST", json: pw });
      setPw({ current_password: "", new_password: "" });
      setMsg({ ok: true, text: "Password changed. Your other devices were signed out." });
      reload();
    } catch (x) {
      setMsg({ ok: false, text: (x as Error).message });
    } finally {
      setBusy(false);
    }
  };
  const end = async (s: AuthSession) => {
    if (s.current) return void logout();
    await api(`/auth/sessions/${s.id}`, { method: "DELETE" }).catch(() => undefined);
    reload();
  };

  return (
    <>
      <PageHeader title="Your account" subtitle={user ? `${user.full_name} · ${user.email}` : undefined}
        actions={<Button variant="ghost" onClick={() => window.confirm("Sign out on every device, including this one?") && logout(true)}>Sign out everywhere</Button>} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <Card className="p-5">
          <h2 className="text-sm font-semibold">Where you're signed in</h2>
          {loading ? <Loading /> : error ? <ErrorBox message={error} onRetry={reload} /> : (
            <ul className="mt-3 divide-y divide-line">
              {data!.map((s) => (
                <li key={s.id} className="flex items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm">{describeAgent(s.user_agent)} {s.current && <Badge tone="accent">this device</Badge>}</p>
                    <p className="text-xs text-muted">{s.method === "sso" ? "SSO" : "Password"} · {s.ip ?? "unknown IP"} · active {fmtDate(s.last_used_at)}</p>
                  </div>
                  <Button variant="ghost" onClick={() => end(s)}>Sign out</Button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        {user?.source !== "sso" && user?.source !== "scim" ? (
          <Card className="h-fit p-5">
            <h2 className="mb-4 text-sm font-semibold">Change password</h2>
            <form onSubmit={change} className="space-y-3">
              <Field label="Current password"><input className={inputCls} type="password" autoComplete="current-password" required value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
              <Field label="New password" hint="At least 12 characters."><input className={inputCls} type="password" autoComplete="new-password" required minLength={12} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
              {msg && (msg.ok ? <p className="text-sm text-verified">{msg.text}</p> : <ErrorBox message={msg.text} />)}
              <Button type="submit" className="w-full" busy={busy}>Change password</Button>
            </form>
          </Card>
        ) : (
          <Card className="h-fit p-5 text-sm text-muted">You sign in with your company account. Change your password with your company's identity provider.</Card>
        )}
      </div>
    </>
  );
}

function describeAgent(ua: string | null): string {
  if (!ua) return "Unknown device";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Browser";
  const os = /Windows/.test(ua) ? "Windows" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Mac OS/.test(ua) ? "macOS" : /Linux/.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}
