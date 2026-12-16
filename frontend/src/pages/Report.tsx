import { useParams } from "react-router-dom";
import type { Report } from "../api/types";
import { Badge, Button, Card, ErrorBox, fmtDate, LEVEL_TONE, Loading, PageHeader, Stat } from "../components/ui";
import { useApi } from "../hooks/useApi";

export function ReportPage() {
  const { id } = useParams();
  const { data: r, error, loading, reload } = useApi<Report>(`/assessments/${id}`);
  if (loading) return <Loading />;
  if (error || !r) return <ErrorBox message={error ?? "Not found"} onRetry={reload} />;
  const m = r.metrics;
  const ratio = (x: { numerator: number; denominator: number; value: number | null }) =>
    x.value === null ? "not assessed" : `${Math.round(x.value * 100)}%`;
  const sub = (x: { numerator: number; denominator: number }) => x.denominator ? `${x.numerator} of ${x.denominator}` : "no evidence for this metric";

  return (
    <>
      <PageHeader title="Competency report" subtitle={`${r.mode === "assessment" ? "Independent assessment" : "Guided practice"} · ${fmtDate(r.created_at)}`}
        actions={<Button variant="secondary" onClick={() => window.print()}>Print</Button>} />
      <Card className="mb-5 flex flex-wrap items-center justify-between gap-4 p-5">
        <div><p className="text-xs font-medium uppercase tracking-wider text-muted">Result for this session</p>
          <p className="mt-1 text-2xl font-semibold">{r.session_level}</p></div>
        <Badge tone={LEVEL_TONE[r.session_level]}>{m.completed ? "Completed" : "Not completed"}</Badge>
      </Card>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Task completion" value={ratio(m.task_completion)} sub={sub(m.task_completion)} />
        <Stat label="Correct sequence" value={ratio(m.correct_sequence)} sub={`${m.out_of_sequence_attempts} out-of-order attempts`} />
        <Stat label="Safety compliance" value={ratio(m.safety_compliance)} sub={`${m.safety_violations} safety violations`} />
        <Stat label="Tool use" value={ratio(m.tool_selection)} sub={sub(m.tool_selection)} />
        <Stat label="Failed checks" value={m.mistakes} sub={m.mistake_ids.length ? m.mistake_ids.join(", ").replace(/_/g, " ") : "none identified"} />
        <Stat label="Recovered" value={ratio(m.recovery)} sub="failed steps later corrected" />
        <Stat label="Assistance" value={m.assistance_requests + m.instructor_signoffs} sub={`${m.assistance_requests} questions · ${m.instructor_signoffs} sign-offs`} />
        <Stat label="Time" value={m.duration_minutes !== null ? `${m.duration_minutes} min` : "n/a"} sub={`estimate ${m.estimated_minutes} min`} />
      </div>
      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="text-sm font-semibold">How this level was decided</h2>
          <ul className="mt-3 space-y-2">
            {r.rule_trace.map((t) => (
              <li key={t.criterion} className="flex items-start gap-2 text-sm">
                <span className={t.passed ? "text-verified" : "text-failed"}>{t.passed ? "✓" : "✕"}</span>
                <span><span className="font-medium">{t.criterion.replace(/_/g, " ")}</span> <span className="text-muted">· {t.detail}</span></span>
              </li>
            ))}
          </ul>
        </Card>
        <Card className="p-5">
          <h2 className="text-sm font-semibold">Path taken</h2>
          <ol className="mt-3 flex flex-wrap gap-1.5 text-xs">{m.path.map((p, i) => <li key={i} className="rounded-md bg-surface-2 px-2 py-1 font-mono">{p}</li>)}</ol>
          {m.branches_taken.length > 0 && <p className="mt-3 text-sm text-muted">Branches: {m.branches_taken.join(", ")}</p>}
          <p className="mt-4 text-xs text-muted">Every number on this page is calculated from the evidence and validation events recorded in the session. {m.uncertain_validations} checks were inconclusive and needed more evidence.</p>
        </Card>
      </div>
    </>
  );
}
