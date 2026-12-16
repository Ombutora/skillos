import { Link, Navigate } from "react-router-dom";
import type { Competency, LearningSession, Page, Skill } from "../api/types";
import { homeFor, useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, Empty, ErrorBox, fmtDate, LEVEL_TONE, Loading, PageHeader, Stat } from "../components/ui";
import { useApi } from "../hooks/useApi";

const DONE = new Set(["COMPLETED", "ABANDONED"]);

export function LearnerDashboard() {
  const { user } = useAuth();
  const sessions = useApi<Page<LearningSession>>(user?.role === "learner" ? "/sessions?limit=50" : null);
  const comps = useApi<Competency[]>(user?.role === "learner" ? `/users/${user.id}/competencies` : null);
  const skills = useApi<Page<Skill>>(user?.role === "learner" ? "/skills" : null);
  if (user && user.role !== "learner") return <Navigate to={homeFor(user)} replace />;
  if (sessions.loading || comps.loading || skills.loading) return <Loading />;
  const err = sessions.error ?? comps.error ?? skills.error;
  if (err) return <ErrorBox message={err} onRetry={() => { sessions.reload(); comps.reload(); skills.reload(); }} />;

  const all = sessions.data!.items;
  const active = all.filter((s) => !DONE.has(s.state));
  const title = (id: string) => skills.data!.items.find((k) => k.id === id)?.title ?? "Skill";
  const proficient = comps.data!.filter((c) => ["PROFICIENT", "EXPERT"].includes(c.level)).length;

  return (
    <>
      <PageHeader title={`Welcome back, ${user!.full_name.split(" ")[0]}`} subtitle="Your practical training at a glance." />
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Sessions" value={all.length} sub={`${active.length} in progress`} />
        <Stat label="Completed" value={all.filter((s) => s.state === "COMPLETED").length} />
        <Stat label="Proficient skills" value={`${proficient} / ${skills.data!.total}`} sub="Proficient needs an independent assessment" />
      </div>

      <h2 className="mb-3 mt-8 font-semibold">Continue</h2>
      {active.length === 0 ? (
        <Empty title="No sessions in progress" hint="Pick a skill from the library to start practising." action={<Link to="/app/skills"><Button>Browse skills</Button></Link>} />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {active.map((s) => (
            <Link key={s.id} to={`/app/sessions/${s.id}`}>
              <Card className="p-4 transition hover:border-accent">
                <div className="flex items-center justify-between gap-2"><p className="font-medium">{title(s.skill_id)}</p>
                  <Badge tone={s.state === "BLOCKED_BY_SAFETY" ? "failed" : s.state === "AWAITING_EVIDENCE" || s.state === "NEEDS_HUMAN_REVIEW" ? "uncertain" : "accent"}>{s.state.replace(/_/g, " ").toLowerCase()}</Badge></div>
                <p className="mt-1 text-sm text-muted">{s.mode} · {s.verified_steps.length} steps verified · started {fmtDate(s.started_at ?? s.created_at)}</p>
              </Card>
            </Link>
          ))}
        </div>
      )}

      <h2 className="mb-3 mt-8 font-semibold">Competency</h2>
      {comps.data!.length === 0 ? <Empty title="No assessed skills yet" hint="Complete a session to build your competency profile." /> : (
        <div className="grid gap-3 md:grid-cols-3">
          {comps.data!.map((c) => (
            <Card key={c.skill_id} className="p-4"><p className="text-sm font-medium">{title(c.skill_id)}</p>
              <div className="mt-2"><Badge tone={LEVEL_TONE[c.level]}>{c.level}</Badge></div>
              <p className="mt-2 text-xs text-muted">{c.completions} of {c.attempts} attempts completed</p></Card>
          ))}
        </div>
      )}
    </>
  );
}
