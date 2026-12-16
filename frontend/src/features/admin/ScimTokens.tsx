import { useState, type FormEvent } from "react";
import { api } from "../../api/client";
import type { ScimToken } from "../../api/types";
import { Button, Card, ErrorBox, fmtDate, inputCls, Loading } from "../../components/ui";
import { useApi } from "../../hooks/useApi";

export function ScimTokens() {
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
