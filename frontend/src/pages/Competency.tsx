import { Link } from "react-router-dom";
import type { Competency, Page, Report, Skill } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Card, Empty, ErrorBox, fmtDate, LEVEL_TONE, Loading, PageHeader } from "../components/ui";
import { useApi } from "../hooks/useApi";

export function CompetencyProfile() {
  const { user } = useAuth();
  const comps = useApi<Competency[]>(user ? `/users/${user.id}/competencies` : null);
  const reports = useApi<Page<Report>>("/assessments?limit=50");
  const skills = useApi<Page<Skill>>("/skills");
  if (comps.loading || reports.loading || skills.loading) return <Loading />;
  const err = comps.error ?? reports.error ?? skills.error;
  if (err) return <ErrorBox message={err} />;
  const title = (id: string) => skills.data!.items.find((k) => k.id === id)?.title ?? "Skill";
  const criteria = comps.data![0]?.evidence.criteria;

  return (
    <>
      <PageHeader title="Competency profile" subtitle="Levels come from explicit criteria, not from how many courses you finished." />
      {comps.data!.length === 0 ? <Empty title="No competency data yet" hint="Complete a practical session to start your profile." /> : (
        <div className="grid gap-4 md:grid-cols-2">
          {comps.data!.map((c) => (
            <Card key={c.skill_id} className="p-5">
              <div className="flex items-center justify-between"><p className="font-medium">{title(c.skill_id)}</p><Badge tone={LEVEL_TONE[c.level]}>{c.level}</Badge></div>
              <dl className="mt-4 grid grid-cols-3 gap-2 text-center text-sm">
                <div className="rounded-lg bg-surface-2 p-2"><dt className="text-xs text-muted">Guided</dt><dd className="font-semibold">{c.evidence.guided_completions}</dd></div>
                <div className="rounded-lg bg-surface-2 p-2"><dt className="text-xs text-muted">Independent</dt><dd className="font-semibold">{c.evidence.independent_completions}</dd></div>
                <div className="rounded-lg bg-surface-2 p-2"><dt className="text-xs text-muted">Attempts</dt><dd className="font-semibold">{c.attempts}</dd></div>
              </dl>
              <p className="mt-3 text-xs text-muted">{c.evidence.basis}</p>
            </Card>
          ))}
        </div>
      )}
      {criteria && (
        <Card className="mt-5 p-5"><h2 className="text-sm font-semibold">Level criteria</h2>
          <dl className="mt-3 space-y-2 text-sm">{Object.entries(criteria).map(([k, v]) => <div key={k}><dt className="inline font-medium">{k}: </dt><dd className="inline text-muted">{v}</dd></div>)}</dl></Card>
      )}
      <h2 className="mb-3 mt-8 font-semibold">Reports</h2>
      {reports.data!.items.length === 0 ? <Empty title="No reports yet" /> : (
        <Card className="divide-y divide-line">
          {reports.data!.items.map((r) => (
            <Link key={r.id} to={`/app/reports/${r.id}`} className="flex items-center justify-between gap-3 p-4 hover:bg-surface-2">
              <div><p className="text-sm font-medium">{title(r.skill_id)}</p><p className="text-xs text-muted">{r.mode} · {fmtDate(r.created_at)}</p></div>
              <Badge tone={LEVEL_TONE[r.session_level]}>{r.session_level}</Badge>
            </Link>
          ))}
        </Card>
      )}
    </>
  );
}
