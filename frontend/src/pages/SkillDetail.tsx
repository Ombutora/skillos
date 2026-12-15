import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { LearningSession, SkillDetail } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useApi } from "../hooks/useApi";

export function SkillDetailPage() {
  const { id } = useParams();
  const { user } = useAuth();
  const nav = useNavigate();
  const { data, error, loading, reload } = useApi<SkillDetail>(`/skills/${id}`);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  if (loading) return <Loading />;
  if (error || !data) return <ErrorBox message={error ?? "Not found"} onRetry={reload} />;

  const published = data.versions.find((v) => v.id === data.published_version_id);
  const latest = data.versions[data.versions.length - 1];
  const g = (published ?? latest).graph;
  const start = async (mode: "guided" | "assessment") => {
    setBusy(mode);
    setErr(null);
    try {
      const s = await api<LearningSession>("/sessions", { method: "POST", json: { skill_id: data.id, mode } });
      nav(`/app/sessions/${s.id}`);
    } catch (e) {
      setErr((e as Error).message);
      setBusy(null);
    }
  };

  return (
    <>
      <PageHeader title={data.title} subtitle={`${g.difficulty} · about ${g.estimated_duration} min · ${g.steps.length} steps`}
        actions={<>
          {user?.role !== "learner" && <Link to={`/app/skills/${data.id}/review`}><Button variant="secondary">Review &amp; edit</Button></Link>}
          {published && <><Button variant="secondary" busy={busy === "guided"} onClick={() => start("guided")}>Practise (guided)</Button>
            <Button busy={busy === "assessment"} onClick={() => start("assessment")}>Take assessment</Button></>}
        </>} />
      {err && <div className="mb-4"><ErrorBox message={err} /></div>}
      {!published && <div className="mb-4 rounded-lg bg-uncertain-soft p-3 text-sm text-uncertain">Not published yet. An expert must review and approve it before learners can use it.</div>}
      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <p className="text-sm text-muted">{g.summary}</p>
          <h2 className="mt-5 text-sm font-semibold">Procedure</h2>
          <ol className="mt-3 space-y-2">
            {g.steps.map((s, i) => (
              <li key={s.step_id} className="flex gap-3 rounded-lg border border-line p-3">
                <span className="font-mono text-xs text-muted">{String(i + 1).padStart(2, "0")}</span>
                <div className="min-w-0">
                  <p className="text-sm font-medium">{s.title} {s.safety.critical && <Badge tone="failed">safety</Badge>}</p>
                  <p className="mt-0.5 text-xs text-muted">Checked by: {s.validation.methods.map((m) => m.type.replace(/_/g, " ")).join(" + ")}
                    {s.transitions.some((t) => t.condition.type !== "verified" && t.condition.type !== "always") && " · branches"}</p>
                </div>
              </li>
            ))}
          </ol>
        </Card>
        <div className="space-y-4">
          <Card className="p-5"><h3 className="text-sm font-semibold">Tools</h3>
            <div className="mt-2 flex flex-wrap gap-1.5">{g.required_tools.map((t) => <Badge key={t}>{t.replace(/_/g, " ")}</Badge>)}</div>
            <h3 className="mt-4 text-sm font-semibold">Components</h3>
            <div className="mt-2 flex flex-wrap gap-1.5">{g.required_components.map((t) => <Badge key={t}>{t.replace(/_/g, " ")}</Badge>)}</div></Card>
          <Card className="p-5 text-sm"><h3 className="font-semibold">Guided vs assessment</h3>
            <p className="mt-2 text-muted">Guided practice lets you ask for help. An assessment must be done without help, and it is the only way to reach Proficient.</p></Card>
        </div>
      </div>
    </>
  );
}
