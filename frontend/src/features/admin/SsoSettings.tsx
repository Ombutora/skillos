import { useState, type FormEvent } from "react";
import { api } from "../../api/client";
import type { IdentityProvider, Role } from "../../api/types";
import { Button, Card, ErrorBox, Field, inputCls, Loading } from "../../components/ui";
import { useApi } from "../../hooks/useApi";
import { ScimTokens } from "./ScimTokens";

const list = (s: string) => s.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);

export function SsoSettings() {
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
