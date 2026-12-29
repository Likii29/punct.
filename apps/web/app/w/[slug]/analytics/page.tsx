"use client";

import Link from "next/link";
import { useState } from "react";
import { Page } from "@/components/app-shell";
import { WeeklyChart } from "@/components/weekly-chart";
import { Select } from "@/components/ui/field";
import { Empty, LoadError, LoadingRows } from "@/components/ui/misc";
import { useScoped } from "@/lib/queries";
import type { Stats } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const percent = (n: number | null) => (n === null ? "No data" : `${Math.round(n * 100)}%`);

export default function AnalyticsPage() {
  const { can, company } = useWorkspace();
  const all = can("analytics.view");
  const [days, setDays] = useState(90);
  const { data: s, error, refetch } = useScoped<Stats>(["stats", "analytics", String(days)], `/commitments/stats?days=${days}&scope=all`);
  return (
    <Page title="Analytics" actions={<Select aria-label="Period" className="w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[30, 90, 180, 365].map((d) => <option key={d} value={d}>Last {d} days</option>)}</Select>}>
      <p className="-mt-3 mb-7 max-w-prose text-muted-foreground">{all ? "Counts the commitments you're allowed to see." : "Your own commitments. Managers can see their team's."}</p>
      {error ? <LoadError error={error} retry={() => refetch()} /> : !s ? <LoadingRows /> : !s.total ? <Empty title="No commitments in this period">Numbers appear once people start making commitments.</Empty> : (
        <div className="space-y-12">
          <dl className="grid gap-3 sm:grid-cols-3">
            {[["Finished", percent(s.completion_rate), `${s.completed} of ${s.total} commitments`], ["Finished on time", percent(s.on_time_rate), "Of finished commitments with a deadline"], ["Average delay", s.average_days_late === null ? "None" : `${s.average_days_late.toFixed(1)} days`, "When something finished late"]].map(([k, v, note]) => (
              <div key={k} className="rounded-xl bg-muted p-6"><dt className="font-semibold">{k}</dt><dd className="mt-1 font-display text-5xl font-extrabold">{v}</dd><dd className="mt-2 text-sm text-muted-foreground">{note}</dd></div>
            ))}
          </dl>
          <section><h2 className="text-2xl font-bold">Finished each week</h2><WeeklyChart weeks={s.weeks} /></section>
          {s.recurring_delays.length > 0 && (
            <section>
              <h2 className="text-2xl font-bold">Where delays repeat</h2>
              <p className="text-muted-foreground">People and clients with at least two late or rescheduled commitments.</p>
              <ul className="mt-3 divide-y border-y">{s.recurring_delays.map((d) => <li key={d.kind + d.label} className="flex justify-between gap-4 py-3"><span className="font-semibold">{d.label}<span className="font-normal text-muted-foreground"> ({d.kind === "client" ? "client" : "teammate"})</span></span><span>{d.late} of {d.total} late or moved</span></li>)}</ul>
            </section>
          )}
          {all && [["By person", s.people, "member_id"], ["By department", s.departments, "department_id"]].map(([title, rows, key]) => (
            <section key={title as string}>
              <h2 className="text-2xl font-bold">{title as string}</h2>
              <div className="mt-2 overflow-x-auto">
                <table className="w-full min-w-md text-left tabular-nums">
                  <thead><tr className="border-b text-sm text-muted-foreground"><th className="py-2 font-medium">Name</th>{["Finished", "Open", "Overdue"].map((h) => <th key={h} className="w-24 py-2 text-right font-medium">{h}</th>)}</tr></thead>
                  <tbody>{(rows as Stats["people"]).map((r) => (
                    <tr key={r.id ?? "none"} className="border-b last:border-0">
                      <td className="py-3 font-semibold">{r.id ? <Link className="hover:underline" href={`/w/${company.slug}/ledger?scope=all&${key}=${r.id}`}>{r.name}</Link> : r.name}</td>
                      <td className="text-right">{r.completed}</td><td className="text-right">{r.open}</td><td className={r.overdue ? "text-right font-semibold text-destructive" : "text-right"}>{r.overdue}</td>
                    </tr>))}</tbody>
                </table>
              </div>
            </section>
          ))}
        </div>
      )}
    </Page>
  );
}
