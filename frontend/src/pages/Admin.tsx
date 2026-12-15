import { useState } from "react";
import { cx, PageHeader } from "../components/ui";
import { AuditLog } from "../features/admin/AuditLog";
import { People } from "../features/admin/People";
import { SsoSettings } from "../features/admin/SsoSettings";

type Tab = "people" | "sso" | "audit";

export function AdminPage() {
  const [tab, setTab] = useState<Tab>("people");
  const tabs: [Tab, string][] = [["people", "People"], ["sso", "Single sign-on & provisioning"], ["audit", "Audit log"]];
  return (
    <>
      <PageHeader title="Administration" subtitle="People, company sign-in and the record of who did what." />
      <div role="tablist" className="mb-6 flex gap-1 border-b border-line">
        {tabs.map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
            className={cx("-mb-px border-b-2 px-4 py-2 text-sm font-medium transition", tab === id ? "border-accent text-ink-900" : "border-transparent text-muted hover:text-ink-900")}>
            {label}
          </button>
        ))}
      </div>
      {tab === "people" && <People />}
      {tab === "sso" && <SsoSettings />}
      {tab === "audit" && <AuditLog />}
    </>
  );
}
