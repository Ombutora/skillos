import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AuthSession } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, ErrorBox, Field, fmtDate, inputCls, Loading, PageHeader } from "../components/ui";
import { useApi } from "../hooks/useApi";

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
