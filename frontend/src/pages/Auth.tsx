import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { SsoDiscovery } from "../api/types";
import { homeFor, useAuth } from "../auth/AuthContext";
import { Logo } from "../components/Logo";
import { Button, ErrorBox, Field, inputCls, Loading } from "../components/ui";

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center bg-ink-900 px-4 py-12">
      <div className="w-full max-w-sm">
        <Link to="/" className="mb-8 flex justify-center"><Logo dark /></Link>
        <div className="rounded-2xl bg-surface p-6 shadow-xl">
          <h1 className="mb-5 text-lg font-semibold">{title}</h1>
          {children}
        </div>
      </div>
    </div>
  );
}

function usePublicConfig() {
  const [cfg, setCfg] = useState<{ self_registration: boolean } | null>(null);
  useEffect(() => {
    api<{ self_registration: boolean }>("/system/public-config").then(setCfg).catch(() => setCfg({ self_registration: true }));
  }, []);
  return cfg;
}

/** Send the browser to the organization's identity provider. */
function goToSso(d: SsoDiscovery, email: string, next?: string) {
  const params = new URLSearchParams();
  if (email.includes("@")) params.set("login_hint", email);
  if (next) params.set("next", next);
  window.location.assign(`${d.login_url}?${params}`);
}

export function Login() {
  const { user, login } = useAuth();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const from = (useLocation().state as { from?: string } | null)?.from;
  const cfg = usePublicConfig();
  const [mode, setMode] = useState<"password" | "sso">("password");
  const [email, setEmail] = useState("");
  const [org, setOrg] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(params.get("sso_error"));
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to={from ?? homeFor(user)} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const u = await login(email, password);
      nav(from ?? homeFor(u), { replace: true });
    } catch (x) {
      setErr((x as Error).message);
      // The organization requires SSO: offer it straight away.
      if ((x as { status?: number }).status === 403) setMode("sso");
    } finally {
      setBusy(false);
    }
  };

  const sso = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const q = org.trim() ? `org=${encodeURIComponent(org.trim().toLowerCase())}` : `email=${encodeURIComponent(email)}`;
      const d = await api<SsoDiscovery>(`/auth/sso/discover?${q}`);
      if (!d.sso_enabled || !d.login_url) throw new Error(`${d.organization} hasn't set up single sign-on. Sign in with your password.`);
      goToSso(d, email, from);
    } catch (x) {
      const status = (x as { status?: number }).status;
      setErr(status === 404 ? "No organization with single sign-on matches that. Check the email, or enter your organization ID." : (x as Error).message);
      setBusy(false);
    }
  };

  return (
    <Frame title="Sign in">
      {mode === "password" ? (
        <form onSubmit={submit} className="space-y-4">
          <Field label="Email"><input className={inputCls} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          <Field label="Password"><input className={inputCls} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          {err && <ErrorBox message={err} />}
          <Button type="submit" className="w-full" busy={busy}>Sign in</Button>
        </form>
      ) : (
        <form onSubmit={sso} className="space-y-4">
          <Field label="Work email" hint="We'll send you to your company's sign-in page."><input className={inputCls} type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required={!org} /></Field>
          <Field label="Organization ID (optional)" hint="Only if your email isn't recognized, e.g. acme-corp."><input className={inputCls} value={org} onChange={(e) => setOrg(e.target.value)} /></Field>
          {err && <ErrorBox message={err} />}
          <Button type="submit" className="w-full" busy={busy}>Continue with SSO</Button>
        </form>
      )}
      <div className="my-4 flex items-center gap-3 text-xs text-muted"><span className="h-px flex-1 bg-line" />or<span className="h-px flex-1 bg-line" /></div>
      <Button variant="ghost" className="w-full" onClick={() => { setErr(null); setMode(mode === "password" ? "sso" : "password"); }}>
        {mode === "password" ? "Sign in with SSO" : "Sign in with a password"}
      </Button>
      {cfg?.self_registration !== false && (
        <p className="mt-5 text-center text-sm text-muted">New organization? <Link to="/register" className="font-medium text-accent">Create one</Link></p>
      )}
      <details className="mt-4 rounded-lg bg-surface-2 p-3 text-xs text-muted">
        <summary className="cursor-pointer font-medium">Demo accounts</summary>
        <p className="mt-2">learner@, expert@ or admin@demo.skillos.dev, password <span className="font-mono">skillos-demo-2026</span></p>
      </details>
    </Frame>
  );
}

/** Where the API sends the browser after a successful SSO sign-in: /sso/callback#code=...&next=... */
export function SsoCallback() {
  const { completeSso } = useAuth();
  const nav = useNavigate();
  const [err, setErr] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return; // StrictMode runs effects twice; the code is single-use.
    started.current = true;
    const hash = new URLSearchParams(window.location.hash.slice(1));
    const code = hash.get("code");
    const next = hash.get("next");
    history.replaceState(null, "", window.location.pathname); // drop the code from the address bar
    if (!code) {
      setErr("The sign-in link is incomplete. Please sign in again.");
      return;
    }
    completeSso(code)
      .then((u) => nav(next && next.startsWith("/") && next !== "/" ? next : homeFor(u), { replace: true }))
      .catch((x) => setErr((x as Error).message));
  }, [completeSso, nav]);

  return (
    <Frame title="Signing you in">
      {err ? (
        <>
          <ErrorBox message={err} />
          <Link to="/login" className="mt-4 block text-center text-sm font-medium text-accent">Back to sign in</Link>
        </>
      ) : <Loading label="Finishing single sign-on…" />}
    </Frame>
  );
}

export function Register() {
  const { user, register } = useAuth();
  const nav = useNavigate();
  const cfg = usePublicConfig();
  const [f, setF] = useState({ full_name: "", email: "", password: "", organization_name: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (user) return <Navigate to={homeFor(user)} replace />;
  if (cfg && !cfg.self_registration) {
    return (
      <Frame title="Sign-up is by invitation">
        <p className="text-sm text-muted">Accounts on this SkillOS server are created by your organization's administrator, or automatically when you sign in with your company account.</p>
        <Link to="/login" className="mt-5 block text-center text-sm font-medium text-accent">Go to sign in</Link>
      </Frame>
    );
  }
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const u = await register(f);
      nav(homeFor(u), { replace: true });
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Frame title="Create your organization">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Organization" hint="Your institution or company. You'll be its administrator."><input className={inputCls} required minLength={2} value={f.organization_name} onChange={set("organization_name")} /></Field>
        <Field label="Your name"><input className={inputCls} required autoComplete="name" value={f.full_name} onChange={set("full_name")} /></Field>
        <Field label="Email"><input className={inputCls} type="email" required autoComplete="email" value={f.email} onChange={set("email")} /></Field>
        <Field label="Password" hint="At least 12 characters."><input className={inputCls} type="password" required minLength={12} autoComplete="new-password" value={f.password} onChange={set("password")} /></Field>
        {err && <ErrorBox message={err} />}
        <Button type="submit" className="w-full" busy={busy}>Create organization</Button>
      </form>
      <p className="mt-5 text-center text-sm text-muted">Already have an account? <Link to="/login" className="font-medium text-accent">Sign in</Link></p>
    </Frame>
  );
}
