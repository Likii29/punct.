"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Plus } from "lucide-react";
import { Page } from "@/components/app-shell";
import { MARKS, StatusMark } from "@/components/brand";
import { CommitmentDialog } from "@/components/ledger/commitment-dialog";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { Empty, LoadError, LoadingRows, Tag } from "@/components/ui/misc";
import { useCommitments, useDepartments, useMembers, useScoped } from "@/lib/queries";
import type { Stats } from "@/lib/types";
import { cn, overdueBy, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export default function LedgerPage() {
  const { company, can, me, viewer } = useWorkspace();
  const router = useRouter();
  const params = useSearchParams();
  const team = can("commitments.view_all") || can("commitments.view_department");
  const get = (k: string) => params.get(k) ?? "";
  const scope = get("scope") || "mine";
  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    router.replace(`/w/${company.slug}/ledger?${next}`, { scroll: false });
  };
  const [q, setQ] = useState(get("q"));
  const query = new URLSearchParams({ scope });
  for (const k of ["status", "member_id", "department_id", "q"]) if (get(k)) query.set(k, get(k));
  const { data, error, refetch } = useCommitments(query.toString());
  const stats = useScoped<Stats>(["stats", scope === "all" ? "all" : "mine"], `/commitments/stats?days=90&scope=${scope === "all" ? "all" : "mine"}`);
  const members = useMembers();
  const departments = useDepartments();
  const scopes = [["mine", "Mine"], ["waiting", "Waiting on others"], ["made", "I asked for"], ...(team ? [["all", can("commitments.view_all") ? "Everyone" : "My department"]] : [])];
  const filtered = ["status", "member_id", "department_id", "q"].some(get);

  return (
    <Page title="Promise Ledger" actions={<Button onClick={() => set({ new: "1" })}><Plus /> Add commitment</Button>}>
      <nav aria-label="Whose commitments" className="flex flex-wrap gap-2">
        {scopes.map(([k, label]) => (
          <button key={k} type="button" aria-pressed={scope === k} onClick={() => set({ scope: k, member_id: "", department_id: "" })}
            className={cn("rounded-full px-4 py-2 font-semibold", scope === k ? "bg-foreground text-background" : "bg-muted hover:bg-primary-soft")}>{label}</button>
        ))}
      </nav>
      {stats.data && stats.data.total > 0 && (scope === "mine" || scope === "all") && <Summary s={stats.data} />}
      <div className="mt-6 flex flex-wrap gap-3">
        <form className="w-full sm:w-64" onSubmit={(e) => { e.preventDefault(); set({ q }); }}>
          <Input type="search" aria-label="Search commitments" placeholder="Search, then press Enter" value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value) set({ q: "" }); }} />
        </form>
        <Select aria-label="Status" className="w-auto" value={get("status")} onChange={(e) => set({ status: e.target.value })}>
          <option value="">Any status</option>
          {Object.entries(MARKS).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
        </Select>
        {scope === "all" && (
          <>
            <Select aria-label="Person" className="w-auto" value={get("member_id")} onChange={(e) => set({ member_id: e.target.value })}>
              <option value="">Anyone</option>{members.data?.map((m) => <option key={m.id} value={m.id}>{m.full_name || m.email}</option>)}
            </Select>
            {can("commitments.view_all") && !!departments.data?.length && (
              <Select aria-label="Department" className="w-auto" value={get("department_id")} onChange={(e) => set({ department_id: e.target.value })}>
                <option value="">Any department</option>{departments.data.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </Select>
            )}
          </>
        )}
      </div>
      <div className="mt-5">
        {error ? <LoadError error={error} retry={() => refetch()} /> : !data ? <LoadingRows /> : !data.length ? (
          filtered ? <Empty title="Nothing matches" action={<Button variant="outline" onClick={() => { setQ(""); set({ status: "", member_id: "", department_id: "", q: "" }); }}>Clear filters</Button>} />
            : <Empty title={scope === "waiting" ? "Nobody owes you anything" : "No commitments here yet"} action={<Button onClick={() => set({ new: "1" })}>Add commitment</Button>} />
        ) : (
          <ul>
            {data.map((c) => {
              const done = c.status === "completed" || c.status === "cancelled";
              const who = c.responsible_id === viewer.member_id ? "You" : c.responsible_name ?? "No one yet";
              return (
                <li key={c.id} className="border-b last:border-0">
                  <Link href={`/w/${company.slug}/ledger/${c.id}`} className="-mx-3 flex items-center gap-4 rounded-lg px-3 py-3.5 hover:bg-muted">
                    <StatusMark status={c.status} />
                    <span className="min-w-0 flex-1">
                      <span className={cn("font-semibold", done && "text-muted-foreground")}>{c.title}</span>
                      {!done && (c.priority === "high" || c.priority === "urgent") && <span className="ml-2"><Tag tone={c.priority === "urgent" ? "danger" : "warning"}>{c.priority === "urgent" ? "Urgent" : "High priority"}</Tag></span>}
                      <span className="block text-sm text-muted-foreground">{who}{c.expected_by_name && ` for ${c.expected_by_name}`}{c.department_name && scope === "all" && ` in ${c.department_name}`}</span>
                    </span>
                    <span className={cn("shrink-0 text-right text-sm", c.status === "overdue" ? "font-semibold text-destructive" : "text-muted-foreground")}>
                     {c.completed_at ? `Done ${when(c.completed_at, me.timezone).split(",")[0].replace(/^(Today|Yesterday)$/, (d) => d.toLowerCase())}` : c.status === "overdue" && c.due_at ? overdueBy(c.due_at) : c.due_at ? when(c.due_at, me.timezone) : "No deadline"}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <CommitmentDialog open={get("new") === "1"} onOpenChange={(o) => set({ new: o ? "1" : "" })} />
    </Page>
  );
}

function Summary({ s }: { s: Stats }) {
  const parts = [["completed", s.completed, "completed"], ["in_progress", s.open - s.overdue, "open"], ["pending_confirmation", s.pending, "to confirm"], ["overdue", s.overdue, "overdue"]] as const;
  const tone = { completed: "bg-success", in_progress: "bg-sun", pending_confirmation: "bg-primary", overdue: "bg-destructive" };
  return (
    <section aria-label="Last 90 days" className="mt-6 rounded-xl bg-muted p-5 sm:p-6">
      <p className="font-display text-2xl font-bold">{Math.round((s.completion_rate ?? 0) * 100)}% of {s.total} commitments from the last 90 days are done</p>
      <div aria-hidden className="mt-4 flex h-3 gap-0.5 overflow-hidden rounded-full">
        {parts.filter(([, n]) => n > 0).map(([k, n]) => <span key={k} className={tone[k]} style={{ flexGrow: n }} />)}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-7 gap-y-2">
        {parts.map(([k, n, label]) => <li key={k} className="flex items-center gap-2"><span aria-hidden className={cn("size-2.5 rounded-[38%]", tone[k])} /><b className="tabular-nums">{n}</b><span className="text-muted-foreground">{label}</span></li>)}
      </ul>
    </section>
  );
}
