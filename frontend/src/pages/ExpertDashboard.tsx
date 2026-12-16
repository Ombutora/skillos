import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { LearningSession, Page, Skill, User } from "../api/types";
import { Badge, Button, Card, Empty, ErrorBox, fmtDate, inputCls, Loading, PageHeader, Stat } from "../components/ui";
import { useApi } from "../hooks/useApi";

export function ExpertDashboard() {
  const skills = useApi<Page<Skill>>("/skills?limit=100");
  const review = useApi<Page<LearningSession>>("/sessions?state=NEEDS_HUMAN_REVIEW&limit=50");
  const blocked = useApi<Page<LearningSession>>("/sessions?state=BLOCKED_BY_SAFETY&limit=50");
  const learners = useApi<Page<User>>("/users?role=learner&limit=200");
  if (skills.loading || review.loading || blocked.loading || learners.loading) return <Loading />;
  const err = skills.error ?? review.error ?? blocked.error ?? learners.error;
  if (err) return <ErrorBox message={err} />;
  const drafts = skills.data!.items.filter((s) => !s.published_version_id);
  const name = (id: string) => learners.data!.items.find((u) => u.id === id)?.full_name ?? "Learner";
  const title = (id: string) => skills.data!.items.find((s) => s.id === id)?.title ?? "Skill";

  return (
    <>
      <PageHeader title="Expert dashboard" subtitle="Review generated skills and support learners who need you."
        actions={<Link to="/app/capture"><Button>Capture new skill</Button></Link>} />
      <div className="grid gap-4 sm:grid-cols-4">
        <Stat label="Published skills" value={skills.data!.items.length - drafts.length} />
        <Stat label="Drafts to review" value={drafts.length} />
        <Stat label="Awaiting sign-off" value={review.data!.total} />
        <Stat label="Blocked for safety" value={blocked.data!.total} />
      </div>
      <div className="mt-8 grid gap-6 lg:grid-cols-2">
        <section>
          <h2 className="mb-3 font-semibold">Learners waiting for you</h2>
          {review.data!.items.length === 0 ? <Empty title="Nobody is waiting" hint="Sessions escalated to an instructor appear here." /> : (
            <div className="space-y-3">{review.data!.items.map((s) => <SignoffCard key={s.id} s={s} who={name(s.learner_id)} skill={title(s.skill_id)} onDone={review.reload} />)}</div>
          )}
          {blocked.data!.items.length > 0 && (
            <>
              <h3 className="mb-2 mt-6 text-sm font-semibold text-failed">Blocked for safety right now</h3>
              <Card className="divide-y divide-line">{blocked.data!.items.map((s) => (
                <div key={s.id} className="flex items-center justify-between gap-3 p-3 text-sm">
                  <span>{name(s.learner_id)} · {title(s.skill_id)}</span><span className="font-mono text-xs text-muted">{s.current_step}</span>
                </div>))}</Card>
            </>
          )}
        </section>
        <section>
          <h2 className="mb-3 font-semibold">Drafts needing review</h2>
          {drafts.length === 0 ? <Empty title="No drafts" hint="Skills extracted from videos land here before publication." /> : (
            <Card className="divide-y divide-line">{drafts.map((s) => (
              <Link key={s.id} to={`/app/skills/${s.id}/review`} className="flex items-center justify-between gap-3 p-4 hover:bg-surface-2">
                <div><p className="text-sm font-medium">{s.title}</p><p className="text-xs text-muted">created {fmtDate(s.created_at)}</p></div>
                <Badge tone="uncertain">review</Badge>
              </Link>))}</Card>
          )}
        </section>
      </div>
    </>
  );
}

function SignoffCard({ s, who, skill, onDone }: { s: LearningSession; who: string; skill: string; onDone: () => void }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<boolean | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const act = async (approved: boolean) => {
    setBusy(approved);
    setErr(null);
    try {
      await api(`/sessions/${s.id}/signoff`, { method: "POST", json: { approved, comment } });
      onDone();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  return (
    <Card className="p-4">
      <p className="text-sm font-medium">{who} · {skill}</p>
      <p className="mt-0.5 text-xs text-muted">Step <span className="font-mono">{s.current_step}</span> · {s.mode}</p>
      <input className={`${inputCls} mt-3`} placeholder="What you checked in person" value={comment} onChange={(e) => setComment(e.target.value)} />
      <div className="mt-3 flex gap-2">
        <Button busy={busy === true} disabled={!comment.trim()} onClick={() => act(true)}>Sign off step</Button>
        <Button variant="secondary" busy={busy === false} onClick={() => act(false)}>Reject</Button>
      </div>
      <p className="mt-2 text-xs text-muted">Sign-offs are recorded as instructor-verified, not camera-verified, and appear in the learner's report.</p>
      {err && <p className="mt-2 text-xs text-failed">{err}</p>}
    </Card>
  );
}
