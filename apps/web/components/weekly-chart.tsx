"use client";

import { useState } from "react";
import type { Stats } from "@/lib/types";
import { cn } from "@/lib/utils";

const SERIES = [["completed_on_time", "On time", "bg-chart-1"], ["completed_late", "Late", "bg-chart-2"]] as const;
const date = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString("en-GB", { timeZone: "UTC", day: "numeric", month: "short" });

/** Stacked weekly columns with a legend, a tooltip on hover or focus, and the same numbers as a table. */
export function WeeklyChart({ weeks }: { weeks: Stats["weeks"] }) {
  const [at, setAt] = useState<number | null>(null);
  const top = Math.max(4, ...weeks.map((w) => w.completed_on_time + w.completed_late));
  const step = Math.ceil(top / 4);
  const max = step * 4;
  return (
    <figure className="mt-4">
      <figcaption className="mb-4 flex gap-5 text-sm">{SERIES.map(([k, label, color]) => <span key={k} className="flex items-center gap-2"><span aria-hidden className={cn("size-3 rounded-[4px]", color)} />{label}</span>)}</figcaption>
      <div className="flex gap-3">
        <div aria-hidden className="relative h-56 w-6 text-right text-xs text-muted-foreground tabular-nums">{[4, 3, 2, 1, 0].map((n) => <span key={n} className="absolute right-0 -translate-y-1/2" style={{ top: `${100 - n * 25}%` }}>{n * step}</span>)}</div>
        <div className="min-w-0 flex-1">
          <div className="relative h-56" onMouseLeave={() => setAt(null)}>
            {[1, 2, 3, 4].map((n) => <span key={n} aria-hidden className="absolute inset-x-0 border-t border-border" style={{ bottom: `${n * 25}%` }} />)}
            <span aria-hidden className="absolute inset-x-0 bottom-0 border-t border-input" />
            <div className="absolute inset-0 flex">
              {weeks.map((w, i) => (
                <button key={w.week} type="button" className="relative flex h-full flex-1 flex-col items-center justify-end gap-0.5 outline-offset-0" onMouseEnter={() => setAt(i)} onFocus={() => setAt(i)} onBlur={() => setAt(null)}
                  aria-label={`Week of ${date(w.week)}: ${w.completed_on_time} on time, ${w.completed_late} late`}>
                  {w.completed_late > 0 && <span className="w-full max-w-6 rounded-t-[4px] bg-chart-2" style={{ height: `${(w.completed_late / max) * 100}%` }} />}
                  {w.completed_on_time > 0 && <span className={cn("w-full max-w-6 bg-chart-1", !w.completed_late && "rounded-t-[4px]")} style={{ height: `${(w.completed_on_time / max) * 100}%` }} />}
                </button>
              ))}
            </div>
            {at !== null && (
              <div role="presentation" className="pointer-events-none absolute top-0 z-10 rounded-md border bg-popover px-3 py-2 text-sm shadow-md" style={at < weeks.length / 2 ? { left: `${((at + 1) / weeks.length) * 100}%` } : { right: `${((weeks.length - at) / weeks.length) * 100}%` }}>
                <p className="font-semibold whitespace-nowrap">Week of {date(weeks[at].week)}</p>
                {SERIES.map(([k, label, color]) => <p key={k} className="flex items-center gap-2"><span className={cn("size-2.5 rounded-[3px]", color)} />{label}<b className="ml-auto pl-4 tabular-nums">{weeks[at][k]}</b></p>)}
                <p className="text-muted-foreground">{weeks[at].created} new</p>
              </div>
            )}
          </div>
          <div aria-hidden className="mt-2 flex text-xs text-muted-foreground">{weeks.map((w, i) => <span key={w.week} className="flex-1 text-center whitespace-nowrap">{(weeks.length - 1 - i) % 3 === 0 ? date(w.week) : ""}</span>)}</div>
        </div>
      </div>
      <details className="mt-4 text-sm"><summary className="cursor-pointer font-semibold text-primary">Show as a table</summary>
        <table className="mt-2 w-full max-w-lg text-left tabular-nums"><thead><tr className="border-b text-muted-foreground"><th className="py-1.5 font-medium">Week of</th><th className="font-medium">On time</th><th className="font-medium">Late</th><th className="font-medium">New</th></tr></thead><tbody>{weeks.map((w) => <tr key={w.week} className="border-b"><td className="py-1.5">{date(w.week)}</td><td>{w.completed_on_time}</td><td>{w.completed_late}</td><td>{w.created}</td></tr>)}</tbody></table>
      </details>
    </figure>
  );
}
