import { useState } from "react";
import { Link } from "react-router-dom";
import type { Page, Skill } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Button, Card, Empty, ErrorBox, inputCls, Loading, PageHeader } from "../components/ui";
import { useApi } from "../hooks/useApi";

export function SkillLibrary() {
  const { user } = useAuth();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const { data, error, loading, reload } = useApi<Page<Skill>>(`/skills?limit=100${query ? `&q=${encodeURIComponent(query)}` : ""}`);
  return (
    <>
      <PageHeader title="Skill library" subtitle="Approved procedures you can practise and be assessed on."
        actions={user?.role !== "learner" && <Link to="/app/capture"><Button>Capture new skill</Button></Link>} />
      <form className="mb-5 flex max-w-md gap-2" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); }}>
        <input className={inputCls} placeholder="Search skills" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search skills" />
        <Button variant="secondary" type="submit">Search</Button>
      </form>
      {loading ? <Loading /> : error ? <ErrorBox message={error} onRetry={reload} /> : data!.items.length === 0 ? (
        <Empty title={query ? "No skills match your search" : "No skills yet"} hint={user?.role === "learner" ? "Your instructors haven't published any skills yet." : "Upload a demonstration video to create one."} />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {data!.items.map((s) => (
            <Link key={s.id} to={`/app/skills/${s.id}`}>
              <Card className="flex h-full flex-col p-5 transition hover:border-accent">
                <div className="flex gap-1.5"><Badge>{s.domain}</Badge><Badge>{s.difficulty}</Badge>{!s.published_version_id && <Badge tone="uncertain">draft</Badge>}</div>
                <h3 className="mt-3 font-semibold">{s.title}</h3>
                <p className="mt-1 line-clamp-3 text-sm text-muted">{s.summary}</p>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </>
  );
}
